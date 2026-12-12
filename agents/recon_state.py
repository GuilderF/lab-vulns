"""Gerencia o estado persistente de recon do laboratório.

Lê e grava os arquivos em ~/bugbounty/bugcrowd-programa-autorizado/recon/ para que cada ciclo
de pipeline construa sobre o trabalho anterior, como uma equipe real de pesquisa.

Escopo ativo: programa-autorizado (Bugcrowd — programa-autorizado)
  *.exemplo.com | *.exemplo.com | console.exemplo.com | api.exemplo.com | app.exemplo.com
"""
import re
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = Path.home() / "bugbounty" / "bugcrowd-programa-autorizado"

RECON_DIR = WORKSPACE_DIR / "recon"
SUBS_FILE = RECON_DIR / "subdomains" / "all_subs.txt"
LIVE_FILE = RECON_DIR / "subdomains" / "live_http.txt"
DNS_FILE = RECON_DIR / "dns" / "dns_records.txt"
PORTS_FILE = RECON_DIR / "fingerprint" / "open_ports.txt"
TECH_FILE = RECON_DIR / "fingerprint" / "tech_fingerprint.txt"
TAKEOVER_FILE = RECON_DIR / "takeover" / "candidates.txt"
PROGRESS_FILE = WORKSPACE_DIR / "PROGRESS.md"
ENVIRONMENT_FILE = WORKSPACE_DIR / "ENVIRONMENT.md"

# Padrões para extrair subdomínios de saídas de ferramentas (escopo programa-autorizado)
_SUB_RE = re.compile(
    r"(?:^|\s|,)([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
    r"\.(?:exemplo\.com|exemplo\.com))\b",
    re.MULTILINE,
)


def _ensure_dirs():
    for d in [RECON_DIR / "subdomains", RECON_DIR / "dns", RECON_DIR / "certs",
              RECON_DIR / "fingerprint", RECON_DIR / "takeover",
              WORKSPACE_DIR / "endpoints", WORKSPACE_DIR / "reports"]:
        d.mkdir(parents=True, exist_ok=True)


def _read_set(path: Path) -> set:
    if not path.exists():
        return set()
    return {line.strip() for line in path.read_text(errors="ignore").splitlines()
            if line.strip() and not line.startswith("#")}


def _append_new(path: Path, items: set):
    existing = _read_set(path)
    new_items = sorted(items - existing)
    if new_items:
        _ensure_dirs()
        with path.open("a") as f:
            for item in new_items:
                f.write(item + "\n")
    return new_items


def extract_subdomains_from_output(text: str) -> set:
    """Extrai subdomínios válidos do escopo de uma saída de ferramenta."""
    return set(_SUB_RE.findall(text))


def save_subdomains(subs: set) -> list:
    """Salva subdomínios novos em all_subs.txt. Retorna lista dos adicionados."""
    _ensure_dirs()
    return _append_new(SUBS_FILE, subs)


def save_live_hosts(hosts: set) -> list:
    """Salva hosts HTTP ativos em live_http.txt."""
    _ensure_dirs()
    return _append_new(LIVE_FILE, hosts)


def get_state_summary() -> dict:
    """Retorna um dict com métricas do estado atual de recon."""
    subs = _read_set(SUBS_FILE)
    live = _read_set(LIVE_FILE)
    dns = _read_set(DNS_FILE)
    ports = _read_set(PORTS_FILE)
    tech = _read_set(TECH_FILE)
    takeover = _read_set(TAKEOVER_FILE)
    return {
        "subdomains_total": len(subs),
        "subdomains_sample": sorted(subs)[:10],
        "live_http_total": len(live),
        "live_http_sample": sorted(live)[:10],
        "dns_records": len(dns),
        "open_ports": len(ports),
        "tech_fingerprints": len(tech),
        "takeover_candidates": len(takeover),
    }


def _get_environment_notes() -> str:
    """Lê ENVIRONMENT.md se existir; retorna string resumida para o contexto."""
    if ENVIRONMENT_FILE.exists():
        content = ENVIRONMENT_FILE.read_text(errors="ignore")
        lines = content.splitlines()[:60]
        return "\n".join(lines)
    return ""


def format_context_for_orchestrator() -> str:
    """Formata o estado atual como contexto estruturado para o Orquestrador."""
    s = get_state_summary()

    lines = [
        "## RESTRIÇÕES DO AMBIENTE (nunca ignorar)",
        "- nmap: sempre `sudo nmap` OU `nmap --unprivileged -sT -Pn`",
        "- masscan: requer sudo; sem sudo → substituir por nmap",
        "- Comandos multi-linha com \\\\ NÃO funcionam → usar && ou ; em linha única",
        "- Verificar exit code: [ $? -eq 0 ] || echo \"FALHOU: <descrição>\"",
        "- Saída vazia = falha silenciosa (permissão, instalação ou escopo)",
        "- git: INSTALADO (v2.53.0) → git clone funciona normalmente",
        "",
        "## FERRAMENTAS — STATUS VERIFICADO (preflight 2026-12-09)",
        "- subfinder: AUSENTE (não instalado) → usar amass ou dnsrecon no lugar",
        "- seclists DNS (/usr/share/seclists/): AUSENTE → usar /usr/share/dnsrecon/dnsrecon/data/subdomains-top1mil-5000.txt",
        "- nuclei tags -tags idor,jwt: INVÁLIDAS → usar: -t ~/.local/nuclei-templates/http/exposures/ -t ~/.local/nuclei-templates/http/misconfiguration/ -t ~/.local/nuclei-templates/cves/ -t ~/.local/nuclei-templates/takeovers/",
        "- amass, dnsrecon, gobuster, theHarvester, whatweb, nuclei, dig, ffuf, git: INSTALADOS",
        "",
        "## FONTES EXTERNAS — CONECTIVIDADE VERIFICADA (preflight 2026-12-09)",
        "- crt.sh: ACESSÍVEL (HTTP 200) → curl -s 'https://crt.sh/?q=%.exemplo.com&output=json' | jq -r '.[].name_value' | sort -u",
        "- otx.alienvault.com: ACESSÍVEL (HTTP 200) → passive recon disponível",
        "- raw.githubusercontent.com: ACESSÍVEL (redireciona) → wordlists via wget/curl",
        "- shodan.io: REQUER API KEY (HTTP 404 sem key)",
        "",
        "## PATH DOS NUCLEI TEMPLATES (verificado 2026-12-09)",
        "- CORRETO: ~/.local/nuclei-templates/http/exposures/ (contém: apis, backups, configs, files, logs, tokens)",
        "- ERRADO (não existe): ~/.local/nuclei-templates/exposures/ (sem subdir http/)",
        "- Outros válidos: ~/.local/nuclei-templates/http/misconfiguration/ | ~/.local/nuclei-templates/cves/ | ~/.local/nuclei-templates/takeovers/",
        "",
        "## REGRA ANTI-FABRICAÇÃO (crítico — viola integridade do programa)",
        "- Se um comando falhar, retornar vazio ou dar 'command not found': reportar EXATAMENTE o erro",
        "  Formato: `ERRO: <ferramenta> — <mensagem de erro ou 'saída vazia'> (exit $?)`",
        "- NUNCA inventar subdomínios, hosts, ports, tecnologias ou findings",
        "- Sem resultados reais = ciclo sem achados (normal e aceitável)",
        "- Resultados fabricados INVALIDAM o relatório e desperdiçam crédito de API",
        "- Regra de ouro: se não executou, não reportou",
        "",
        "---",
        "",
        "## Estado atual do recon (programa-autorizado Bug Bounty — Bugcrowd)",
        "Programa: bugcrowd.com/engagements/programa-autorizado",
        "Escopo: *.exemplo.com | *.exemplo.com | console.exemplo.com | api.exemplo.com | app.exemplo.com",
        "OUT-OF-SCOPE: aquarium.exemplo.com | uptime.exemplo.com | *.exemplo.com | *.exemplo.com | support.exemplo.com",
        f"Workspace: {WORKSPACE_DIR}",
        "",
        f"**Subdomínios descobertos**: {s['subdomains_total']}",
    ]
    if s["subdomains_sample"]:
        lines.append(f"  Exemplos: {', '.join(s['subdomains_sample'][:5])}" +
                     (" …" if s["subdomains_total"] > 5 else ""))

    lines += [
        f"**Hosts HTTP ativos confirmados**: {s['live_http_total']}",
    ]
    if s["live_http_sample"]:
        lines.append(f"  Exemplos: {', '.join(s['live_http_sample'][:5])}")

    lines += [
        f"**Registros DNS**: {s['dns_records']}",
        f"**Portas abertas mapeadas**: {s['open_ports']}",
        f"**Fingerprints de tecnologia**: {s['tech_fingerprints']}",
        f"**Candidatos a subdomain takeover**: {s['takeover_candidates']}",
        "",
    ]

    # Determina a fase atual
    if s["subdomains_total"] == 0:
        phase = "FASE 1 — ENUMERAÇÃO DE SUBDOMÍNIOS (nada encontrado ainda)"
        lines.append(f"**Fase recomendada**: {phase}")
        lines.append("→ Foco: amass enum -passive -d exemplo.com (subfinder AUSENTE — não usar)")
        lines.append("→ Também: curl -s 'https://crt.sh/?q=%.exemplo.com&output=json' | jq -r '.[].name_value' | sort -u")
        lines.append("→ Também enumerar: exemplo.com")
        lines.append("→ Wordlist DNS: /usr/share/dnsrecon/dnsrecon/data/subdomains-top1mil-5000.txt")
    elif s["live_http_total"] == 0:
        phase = "FASE 2 — VALIDAÇÃO DE HOSTS HTTP (subdomínios achados, mas não validados)"
        lines.append(f"**Fase recomendada**: {phase}")
        lines.append(f"→ Foco: for sub in $(cat {SUBS_FILE}); do curl -so /dev/null -w \"%{{http_code}} $sub\\n\" --max-time 5 \"https://$sub\"; done")
        lines.append(f"→ Arquivo de entrada: {SUBS_FILE}")
    elif s["tech_fingerprints"] == 0:
        phase = "FASE 3 — FINGERPRINT DE TECNOLOGIA (hosts ativos, sem fingerprint)"
        lines.append(f"**Fase recomendada**: {phase}")
        lines.append(f"→ Foco: whatweb em {LIVE_FILE} ; nuclei -t ~/.local/nuclei-templates/http/technologies/ em {LIVE_FILE}")
    elif s["open_ports"] < 20:
        phase = "FASE 4 — MAPEAMENTO DE PORTAS (fingerprint parcial)"
        lines.append(f"**Fase recomendada**: {phase}")
        lines.append(f"→ Foco: nmap --unprivileged -sT -Pn -sV nos hosts de {LIVE_FILE}")
    else:
        phase = "FASE 5 — SCAN DE VULNERABILIDADES (dados de recon completos)"
        lines.append(f"**Fase recomendada**: {phase}")
        lines.append(f"→ Foco: nuclei -t ~/.local/nuclei-templates/http/exposures/ -t ~/.local/nuclei-templates/http/misconfiguration/ -t ~/.local/nuclei-templates/cves/ em {LIVE_FILE}")

    lines += [
        "",
        "**Caminhos de saída para esta fase**:",
        f"  Subdomínios → {SUBS_FILE}",
        f"  Hosts ativos → {LIVE_FILE}",
        f"  DNS → {DNS_FILE}",
        f"  Portas → {PORTS_FILE}",
        f"  Tecnologias → {TECH_FILE}",
        f"  Takeover → {TAKEOVER_FILE}",
    ]
    return "\n".join(lines)


def update_from_command_outputs(outputs: list):
    """Extrai e persiste subdomínios de uma lista de saídas de comandos."""
    all_subs = set()
    for out in outputs:
        all_subs.update(extract_subdomains_from_output(out))
    if all_subs:
        added = save_subdomains(all_subs)
        return added
    return []


def write_progress(cycle_num: int, summary: str):
    """Atualiza PROGRESS.md com o resultado do ciclo."""
    _ensure_dirs()
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = f"\n## Ciclo {cycle_num} — {timestamp}\n\n{summary}\n"
    with PROGRESS_FILE.open("a") as f:
        f.write(entry)
