"""Execução controlada de ferramentas do Kali.

Só roda se EXECUTOR_ALLOW_COMMANDS=true, a ferramenta estiver na lista
permitida e todo IP/host citado estiver dentro de LAB_ALLOWED_TARGETS.
Usa shell=True via bash -c; ';' e '<' são permitidos em comandos de loop controlados.
"""
import ipaddress
import re
import shlex
import shutil
import socket
import subprocess

from config import Config

FORBIDDEN = re.compile(r"[`]|\brm\b|\bmkfs\b|\bdd\b|--os-shell|--os-pwn")
HOST_RE = re.compile(r"(?:https?://)?([a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|\d{1,3}(?:\.\d{1,3}){3})(?:/\d{1,2})?")

# Built-ins e palavras reservadas do bash que não possuem binário em PATH
SHELL_BUILTINS = frozenset({
    "for", "while", "until", "if", "case", "select", "function", "time",
    "do", "done", "then", "else", "elif", "fi", "esac", "in",
    "echo", "cd", "export", "local", "read", "source", ".", "printf",
    "true", "false", "test", "[", "[[",
    "break", "continue", "return", "exit", "shift",
    "set", "unset", "declare", "typeset", "readonly", "eval",
    "let", "mapfile", "readarray", "getopts", "command", "type",
})

# Ferramentas de texto/filtro padrão do shell: argumentos são padrões, dados ou
# caminhos locais — NUNCA alvos de rede.  Passam diretamente ao bash sem checagem
# de escopo nos argumentos.
SHELL_PASSTHROUGH = frozenset({
    "sed", "awk", "grep", "egrep", "fgrep",
    "cut", "sort", "uniq", "wc", "tr", "tee",
    "cat", "head", "tail",
    "xargs", "find", "ls", "stat", "file",
    "cp", "mv", "mkdir", "touch", "chmod", "chown", "ln",
    "diff", "patch", "column", "paste", "join",
    "od", "xxd", "hexdump", "strings",
    "base64", "md5sum", "sha256sum", "sha1sum", "sha512sum",
    "date", "sleep", "which", "basename", "dirname",
    "jq",
})
# Flags que aceitam um valor que NAO eh alvo de rede
# (cabecalhos HTTP, corpo, autenticacao, arquivos locais, etc.)
# O token imediatamente apos essas flags e ignorado na checagem de escopo.
_HEADER_FLAGS = frozenset({
    '-H', '--header',
    '-A', '--user-agent',
    '-b', '--cookie', '--cookie-jar',
    '-u', '--user',
    '-d', '--data', '--data-raw', '--data-binary', '--data-urlencode', '--data-ascii',
    '-F', '--form', '--form-string',
    '-e', '--referer',
    '-o', '--output', '--trace', '--trace-ascii',
    '-T', '--upload-file',
    '--cacert', '--cert', '--cert-type', '--key', '--key-type',
    '--resolve', '--connect-to',
    '-m', '--max-time', '--connect-timeout', '--retry',
    '-w', '--write-out',
    '--proxy-header',
})

def extract_commands(text):
    """Extrai blocos de comandos do texto, incluindo heredocs multiline.

    Linhas começando com '$ ' marcam início de comando. Se o comando contém
    uma abertura de heredoc (<< MARKER), continua acumulando linhas até
    encontrar a linha que contém apenas MARKER.
    """
    lines = text.splitlines()
    commands = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("$ "):
            cmd_first = stripped[2:].strip()
            hdoc_match = re.search(r"<<-?\s*['\"]?(\w+)['\"]?\s*$", cmd_first)
            if hdoc_match:
                marker = hdoc_match.group(1)
                block = [cmd_first]
                i += 1
                while i < len(lines):
                    block.append(lines[i])
                    if lines[i].strip() == marker:
                        i += 1
                        break
                    i += 1
                commands.append("\n".join(block))
            else:
                commands.append(cmd_first)
                i += 1
        else:
            i += 1
    return commands


def _in_scope(token):
    # Paths de arquivo local nunca sao alvos de rede
    if token.startswith(('/', '~', './', '../')):
        return True
    nets = [ipaddress.ip_network(n, strict=False) for n in Config.LAB_ALLOWED_TARGETS]
    allowed_domains = getattr(Config, "LAB_ALLOWED_DOMAINS", [])
    m = HOST_RE.fullmatch(token) or HOST_RE.search(token)
    if not m:
        return True
    host = m.group(1)
    for domain in allowed_domains:
        if domain.startswith("."):
            if host == domain[1:] or host.endswith(domain):
                return True
        elif host == domain:
            return True
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            ips = [ipaddress.ip_address(socket.gethostbyname(host))]
        except OSError:
            return True
    return all(any(ip in n for n in nets) for ip in ips)



def _strip_subshells(text):
    """Remove $(...) constructs so their contents are not parsed as tool names."""
    result = []
    i = 0
    while i < len(text):
        if text[i] == '$' and i + 1 < len(text) and text[i + 1] == '(':
            depth = 1
            i += 2
            while i < len(text) and depth > 0:
                if text[i] == '(':
                    depth += 1
                elif text[i] == ')':
                    depth -= 1
                i += 1
        else:
            result.append(text[i])
            i += 1
    return ''.join(result)


def check_command(cmd):
    """Devolve (ok, motivo)."""
    if not Config.EXECUTOR_ALLOW_COMMANDS:
        return False, "execução desativada (EXECUTOR_ALLOW_COMMANDS=false)"
    # Verifica operadores proibidos apenas na primeira linha (não bloqueia heredoc)
    first_line = cmd.splitlines()[0] if cmd else ""
    if FORBIDDEN.search(first_line):
        return False, "operador proibido no comando"
    # Remover subshells antes de tokenizar evita que ``head -1`` ou um script
    # ``sed`` dentro de ``$(...)`` seja confundido com o nome do executável.
    parse_line = _strip_subshells(first_line)
    try:
        tokens = shlex.split(parse_line, comments=True)
    except ValueError:
        return False, "sintaxe shell inválida"
    if not tokens:
        return False, "comando vazio"

    # A lista é separada por operadores já tokenizados. Isso preserva pipes e
    # caracteres usados dentro de aspas, como ``grep -E 'a|b'``.
    operators = {";", "&&", "||", "|", "&"}
    segments = []
    current = []
    for token in tokens:
        if token in operators:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)

    prefix_words = {
        "for", "while", "until", "if", "then", "else", "elif", "do",
        "in", "case", "select", "time", "function", "{", "}",
    }
    redirect_words = {"<", ">", ">>", "2>", "2>>", "2>&1", "&>", "&>>"}
    allowed_tools = set(getattr(Config, "EXECUTOR_ALLOWED_TOOLS", []) or [])
    for segment in segments:
        if segment and segment[0] in {"for", "while", "until", "if", "case", "select"}:
            # Cabeçalhos de estruturas de controle não executam uma ferramenta.
            # O corpo aparece em um segmento posterior iniciado por ``do``.
            continue
        # Um loop pode começar com ``for``, ``do`` ou uma atribuição. Avance até
        # o primeiro executável real, sem interpretar os argumentos de shell.
        idx = 0
        while idx < len(segment):
            token = segment[idx]
            if token in prefix_words or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", token):
                idx += 1
                continue
            break
        if idx >= len(segment):
            continue
        tool = segment[idx]
        if tool in SHELL_BUILTINS:
            continue
        if tool not in allowed_tools and tool not in SHELL_PASSTHROUGH:
            return False, f"ferramenta '{tool}' não permitida"
        if not shutil.which(tool):
            return False, f"ferramenta '{tool}' não instalada"
        if tool in SHELL_PASSTHROUGH:
            continue

        skip_next = False
        for tok in segment[idx + 1:]:
            if skip_next:
                skip_next = False
                continue
            if tok in redirect_words or tok in _HEADER_FLAGS:
                skip_next = True
                continue
            if not tok.startswith("-") and not _in_scope(tok):
                return False, f"alvo fora do escopo do lab: {tok}"
    return True, "ok"

def run_command(cmd):
    ok, reason = check_command(cmd)
    if not ok:
        return False, reason
    try:
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode='w', suffix='.sh', delete=False) as _tf:
            _tf.write('#!/bin/bash\n')
            _tf.write(cmd + '\n')
            _tmpfile = _tf.name
        os.chmod(_tmpfile, 0o755)
        try:
            proc = subprocess.run(['bash', _tmpfile], capture_output=True, text=True,
                                  timeout=Config.EXECUTOR_CMD_TIMEOUT)
        finally:
            os.unlink(_tmpfile)
        out = (proc.stdout + ("\n" + proc.stderr if proc.stderr else "")).strip()
        status = f"exit={proc.returncode}"
        return proc.returncode == 0, f"{status}\n{out[-8000:] or '(sem saída)'}"
    except subprocess.TimeoutExpired:
        return False, f"TIMEOUT after {Config.EXECUTOR_CMD_TIMEOUT}s"
