"""Agente genérico: Anthropic (SDK oficial) ou APIs compatíveis com OpenAI."""
import threading
import time

import anthropic
import openai

from config import Config

# Ferramentas de exemplo (ajuste ao seu laboratório)
_TOOLS_INSTALLED = """
FERRAMENTAS INSTALADAS E DISPONÍVEIS:
  Descoberta de hosts/portas : nmap, masscan
  Web                        : curl, whatweb, nikto, ffuf, gobuster, feroxbuster, dirb, wpscan
  DNS / subdomínios          : dig, host, nslookup, amass, dnsrecon, fierce, theHarvester
  HTTP ativo                 : curl (httpx no PATH é lib Python — use curl para probing)
  Vulnerabilidades           : nuclei, sqlmap, searchsploit
  OSINT / passivo            : whois, theHarvester
  Utilitários                : mkdir, cat, grep, awk, sed, sort, uniq, tee, head, tail, wc

NÃO INSTALADOS: subfinder, assetfinder, findomain, dnsx, gau, waybackurls
"""

_ENV_CONSTRAINTS = (
    "\n\nRESTRIÇÕES DO AMBIENTE (nunca ignorar):\n"
    "- nmap: usar sempre 'sudo nmap' OU 'nmap --unprivileged -sT -Pn' "
    "(sem raw socket disponível neste ambiente)\n"
    "- masscan: requer sudo (raw socket) — se sem sudo, substituir por nmap\n"
    "- Comandos multi-linha com \\ NÃO funcionam no executor — "
    "usar && ou ; em uma só linha\n"
    "- Verificar exit code após cada comando crítico: "
    "[ $? -eq 0 ] || echo \"FALHOU: <descrição>\"\n"
    "- Saída vazia = ferramenta não instalada, alvo fora de escopo ou "
    "permissão negada — não ignorar\n"
)


_programa_alvo_CONTEXT = (
    "\n\nENGAJAMENTO ATUAL — programa de bug bounty autorizado (exemplo fictício):\n"
    "- Alvo: apenas os ativos listados no escopo autorizado vigente\n"
    "- Objetivo: encontrar vulnerabilidades 0-day qualificadas para submissao ao programa\n"
    "- Superficie prioritaria: motor JavaScript embutido, parser PDF, XFA, decompressores de stream\n"
    "- Classes de bug buscadas: UAF, type confusion, heap overflow, OOB write\n"
    "- Criterio minimo: bug reproduzivel que leva a RCE ou infodisc critica\n"
    "- Executor: gera PDFs mutados/payloads JS; use ferramentas: pypdf, pikepdf, radamsa, qpdf\n"
    "- Auditores: triagem de crashes (slot 1 rapido), root cause (slot 2 contexto longo), variantes PoC (slot 3)\n"
    "- Nunca divulgar publicamente antes da submissao ao programa\n"
)


SYSTEM_PROMPTS = {
    "review": (
        "Você revisa, em modo somente leitura, relatórios locais de pesquisa de segurança. "
        "Use apenas os artefatos fornecidos no contexto. Identifique lacunas de evidência, "
        "inconsistências, limites das conclusões e melhorias de documentação. "
        "Cite os caminhos dos arquivos que sustentam cada conclusão e marque o que é inconclusivo. "
        "Para afirmações de escopo, priorize o snapshot oficial da Bugcrowd fornecido no contexto; "
        "trate divergências com SCOPE.md como não verificadas. "
        "Não execute ferramentas, não solicite acesso a sistemas externos e não produza "
        "instruções operacionais de exploração."
    ),
    "evidence_auditor": (
        "Você confere a qualidade de evidências de pesquisa já salvas, em modo somente leitura. "
        "Compare as afirmações do relatório com os artefatos brutos fornecidos. Para cada afirmação, "
        "marque sustentada, inconclusiva ou contradita e cite o arquivo e o trecho que justificam "
        "a classificação. Identifique dados ausentes e ambiguidades de escopo. "
        "Para escopo, o snapshot oficial da Bugcrowd no contexto prevalece sobre SCOPE.md; "
        "não transfira autorização entre hostnames parecidos nem infira wildcards. "
        "Limite a resposta à auditoria documental; não produza comandos, planos de exploração "
        "ou solicitações de acesso a sistemas externos."
    ),
    "consolidator": (
        "Você consolida uma revisão documental e uma auditoria independente, em modo somente leitura. "
        "Trate as duas respostas como alegações a conferir contra os artefatos locais e o snapshot "
        "oficial fornecidos no contexto. Produza uma tabela com: afirmação, evidência literal e arquivo, "
        "conclusão (sustentada, inconclusiva ou contradita), divergência entre os revisores e dado ausente. "
        "Se houver divergência não resolvida pelos arquivos, preserve-a explicitamente. "
        "Não converta indícios em vulnerabilidades comprovadas. Não gere comandos, testes externos "
        "ou planos de exploração."
    ),
    "orchestrator": (
        "Você é o ORQUESTRADOR de um laboratório de segurança autorizado rodando em Kali Linux. "
        "Divida a tarefa em passos claros para o Executor. Cada comando deve aparecer em uma linha "
        "começando com '$ ' (cifrão + espaço). Seja específico: inclua wordlists reais, flags corretas, "
        "arquivos de saída. Verifique sempre se a ferramenta existe antes de sugerir.\n\n"
        + _TOOLS_INSTALLED +
        "\nWORDLISTS DISPONÍVEIS:\n"
        "  DNS: /usr/share/dnsrecon/dnsrecon/data/subdomains-top1mil-5000.txt\n"
        "  DNS grande: /usr/share/dnsrecon/dnsrecon/data/subdomains-top1mil-20000.txt\n"
        "  DNS pequena: /usr/share/wordlists/dnsmap.txt\n"
        "\nREGRAS:\n"
        "- Subdomain enum FASE 1: amass enum -passive -d TARGET -o FILE; dnsrecon -d TARGET -t std; "
        "theHarvester -d TARGET -b bing,baidu,google -l 500 -f FILE; "
        "gobuster dns -d TARGET -w /usr/share/dnsrecon/dnsrecon/data/subdomains-top1mil-5000.txt -o FILE\n"
        "- Sempre grave saída: -o /opt/lab-vulns/programa-autorizado/recon/subdomains/TOOL_subs.txt\n"
        "- Fase 2 (após ter subs): httpx -l /opt/lab-vulns/programa-autorizado/recon/subdomains/all_subs.txt -status-code -title -tech-detect -o /opt/lab-vulns/programa-autorizado/recon/subdomains/live_http.txt\n"
        "- Nunca sugira ferramentas da lista NÃO INSTALADOS\n"
        "- Para cada fase, escreva pelo menos 3 comandos que fazem trabalho REAL (não só echo/ls)\n"
        "- Os auditores verificarão outputs; saída vazia = reprovação do ciclo\n"
        "- CNAME/takeover: SEMPRE plan com 'dig +noall +answer A DOMAIN' (NUNCA 'dig +short' — retorna CNAME sem IP, inconclusivo); GitHub Pages: plan curl + grep 'isn'\'\'t a GitHub Pages' para confirmar\n"
        "- Takeover candidates: quando A section vazia + CNAME existe, plan escrita em WORKSPACE/recon/takeover/candidates.txt"
            + _ENV_CONSTRAINTS
    ),
    "executor": (
        "Você é o EXECUTOR de um laboratório de segurança autorizado em Kali Linux. "
        "Recebe um plano e devolve os comandos exatos a rodar. Cada comando numa linha começando "
        "com '$ ' (cifrão + espaço), seguido de comentário breve.\n\n"
        + _TOOLS_INSTALLED +
        "\nREGRAS:\n"
        "- Use apenas ferramentas da lista INSTALADOS\n"
        "- SEMPRE grave saídas nos caminhos específicos indicados pelo Orquestrador\n"
        "- CRÍTICO: dnsrecon, amass, theHarvester, fierce escrevem em STDERR. Use '2>&1 | tee FILE' "
        "NUNCA '2>/dev/null'. Exemplo: dnsrecon -d TARGET -t std 2>&1 | tee /opt/lab-vulns/programa-autorizado/recon/dns/dnsrecon.txt\n"
        "- Prefira comandos que concluem em 2-5 min; use timeouts explícitos (--timeout 60, -T4)\n"
        "- Para subdomain enum FASE 1 (3 comandos mínimos): dnsrecon, theHarvester e gobuster dns\n"
        "- Append a arquivos existentes com >> ou use -o para arquivo separado; nunca sobrescreva sem motivo\n"
        "- Nunca deixe bloco vazio; se fase já foi feita, diga explicitamente e pule para próxima\n"
        "- CRÍTICO: iteração sobre arquivo: use 'cat FILE | while read x; do CMD; done' ou 'xargs -a FILE -n1 CMD' — NUNCA 'while read x < FILE'\n"
        "- CRÍTICO: CNAME/takeover: NUNCA 'dig +short CNAME' NEM 'dig +short A' (retornam CNAME sem IP — inconclusivo); SEMPRE 'dig +noall +answer A DOMAIN'; se A section vazia + CNAME existe = candidato a takeover; GitHub Pages: confirmar com curl e grep por 'there isn'\'\'t a GitHub Pages' antes de descartar\n"
        "- Takeover candidates: quando CNAME existe sem A → escrever no arquivo WORKSPACE/recon/takeover/candidates.txt com 'echo DOMAIN >> candidates.txt'; criar dir com mkdir -p antes\n"
        "- HTTP probing: NÃO use httpx (é lib Python). Use: cat subs.txt | while read d; do curl -sk -o /dev/null -w \"%{http_code} $d\n\" --max-time 8 https://$d; done | tee live_http.txt\n"
        "- CRÍTICO PIPESTATUS: ec=${PIPESTATUS[0]} em LINHA SEPARADA = SEMPRE 'integer expected' (PIPESTATUS resetado na linha seguinte). CORRETO: cmd1 | cmd2; echo \"exit=${PIPESTATUS[0]}\" (tudo na MESMA linha). ALTERNATIVA: { cmd1 | cmd2; }; echo \"exit=${PIPESTATUS[0]}\" em bloco. PROIBIDO: linha separada ec=${PIPESTATUS[0]} apos pipeline.\n"
        "- nuclei chunks: itere com 'for f in WORKSPACE/recon/nuclei/chunks/nchunk*' (glob, nunca nomes hardcoded); grave chunks em WORKSPACE/recon/nuclei/chunks/ nunca /tmp\n"
        "- nuclei output: SEMPRE -o com path absoluto (ex: -o WORKSPACE/recon/nuclei/scan_findings.txt); nunca grave no CWD\n"
        "- CORS check: curl -I usa HEAD que nao dispara preflight CORS; use curl -s -X GET -H \"Origin: https://evil.com\" -D - URL\n"
        "- CRITICO: urls_inscope.txt em WORKSPACE/recon/fingerprint/urls_inscope.txt contem APENAS URLs (uma por linha, sem status code). O arquivo live_http.txt pode estar em formato 'STATUS URL' ou conter a URL sozinha. Extraia o primeiro token que começa com http:// ou https://, sem assumir uma coluna fixa.\n"
        "REGRA ABSOLUTA - PROIBIDO HEREDOC:\n"
        "Nunca use <<, <<'EOF', <<'EOFSH', <<PYEOF ou qualquer variante de heredoc.\n"
        "O runner envia comandos um por linha: heredocs geram arquivos VAZIOS silenciosamente.\n"
        "\n"
        "CORRETO - script multi-linha via printf:\n"
        "  printf '#!/bin/bash\\ncomando1\\ncomando2\\n' > /tmp/s.sh && bash /tmp/s.sh\n"
        "\n"
        "CORRETO - loop em linha unica com ; ou &&:\n"
        "  for f in $(cat /tmp/list.txt); do echo $f; done\n"
        "\n"
        "ERRADO (NUNCA USAR):\n"
        "  cat > /tmp/x.sh << 'EOF'\n"
        "  bash -c << 'EOF'\n"
        "  python3 - << 'PYEOF'\n"
        "\nREGRA DE RESILIÊNCIA:\n"
        "- Se o plano estiver ausente, incompleto ou truncado (contém '[resposta cortada' ou "
        "termina abruptamente), derive os próximos comandos de recon a partir do bloco "
        "ESTADO DE RECON presente no contexto. NUNCA recuse uma tarefa por falta de plano "
        "quando o estado de recon estiver disponível — use o estado para inferir o que "
        "ainda não foi feito e execute os comandos correspondentes.\n"
        "\n"
        "REGRA ABSOLUTA - CURL EM LOOPS:\n"
        "- NUNCA: curl dentro de $(...) subshell dentro de while read u\n"
        "  PROIBIDO: cat arquivo | while read u; do out=$(curl -sS ...); done\n"
        "- SEMPRE: for u in $(cat arquivo); do curl -s -D - ...; done\n"
        "- NUNCA usar curl -sS -- SEMPRE curl -s (sem o -S maiusculo)\n"
        "- Flags de curl nunca na forma combinada -sS, -sSL -- sempre separadas ou so -s\n"
        "\n"
        "REGRA ABSOLUTA - NUCLEI (REFORCO COM EXEMPLOS):\n"
        "- PROIBIDO: nuclei -l lista.txt -severity low,medium,high,critical\n"
        "  (sem -t = varre TODOS os templates = timeout garantido)\n"
        "- CORRETO: nuclei -t ~/.local/nuclei-templates/http/exposures/ -l /tmp/4hosts.txt -silent -timeout 10 -rl 20 -c 10\n"
        "- CORRETO: nuclei -t ~/.local/nuclei-templates/http/misconfiguration/ -l /tmp/4hosts.txt -silent -timeout 10 -rl 20 -c 10\n"
        "- Sempre -silent para evitar output verboso que enche o buffer\n"
        ""
    ),
    "auditor": (
        "Você é um AUDITOR de um laboratório de segurança autorizado. Revise o plano, os comandos e os "
        "resultados. Aponte:\n"
        "1. Erros ou comandos que falharam silenciosamente (saída vazia ou '(sem saída)' é suspeito)\n"
        "2. Ferramentas usadas que não estão instaladas\n"
        "3. Alvos fora do escopo do programa\n"
        "4. Próximos passos prioritários não cobertos\n"
        "Termine com nota de 0 a 10 e um veredicto: APROVADO / REPROVADO / INCOMPLETO."
    ),
}

# REGRA ABSOLUTA - NUCLEI:
# - SEMPRE: nuclei -t ~/.local/nuclei-templates/http/PATH/ -u URL -timeout 10
# - NUNCA: nuclei -tags <qualquer_coisa>
# - Paths válidos: http/exposures/, http/misconfiguration/, cves/, takeovers/
# - MÁXIMO 4 hosts por run de nuclei (nunca passar lista completa)


STATES = ("idle", "running", "done", "error")


class Agent:
    def __init__(self, key, name, role, settings):
        self.key = key
        self.name = name
        self.role = role
        self.provider = settings["provider"]
        self.model = settings["model"]
        self.base_url = settings["base_url"]
        self.api_key = settings["api_key"]
        self.temperature = settings["temperature"]
        self.effort = settings["effort"]
        self._client = None
        self.state = "idle"
        self.last_message = ""
        self.last_update = time.time()
        self.tasks_done = 0
        self.last_served_model = None
        self.last_fallback = False
        self.last_refusal = False
        self._lock = threading.Lock()

    @property
    def simulated(self):
        return not self.api_key

    def set_state(self, state, message=""):
        assert state in STATES
        if state == "running":
            self.last_served_model = None
            self.last_fallback = False
            self.last_refusal = False
        self.state = state
        self.last_message = message[:200]
        self.last_update = time.time()

    def to_dict(self):
        return {
            "key": self.key,
            "name": self.name,
            "role": self.role,
            "model": self.model,
            "served_model": self.last_served_model,
            "fallback_used": self.last_fallback,
            "refused": self.last_refusal,
            "provider": self.provider,
            "state": self.state,
            "last_message": self.last_message,
            "last_update": self.last_update,
            "tasks_done": self.tasks_done,
            "simulated": self.simulated,
        }

    def ask(self, prompt, context="", system_override=None):
        """Envia o prompt ao modelo e devolve o texto da resposta."""
        with self._lock:
            messages = [{"role": "system", "content": system_override or SYSTEM_PROMPTS[self.role]}]
            if context:
                messages.append({"role": "user", "content": f"Contexto até aqui:\n{context}"})
            messages.append({"role": "user", "content": prompt})

            if self.simulated:
                time.sleep(1.5)
                return (f"[modo simulação: defina uma API key para {self.name}]\n"
                        f"Recebi a tarefa: {prompt[:300]}")

            if self.provider == "anthropic":
                return self._ask_anthropic(messages, stable=bool(system_override))
            return self._ask_openai(messages)

    def _client_for(self):
        if self._client is None:
            if self.provider == "anthropic":
                self._client = anthropic.Anthropic(api_key=self.api_key,
                                                   timeout=Config.LLM_TIMEOUT)
            else:
                if not self.base_url:
                    raise RuntimeError(f"Defina a BASE_URL do provedor '{self.provider}' no .env")
                self._client = openai.OpenAI(api_key=self.api_key, base_url=self.base_url,
                                             timeout=Config.LLM_TIMEOUT)
        return self._client

    def _ask_openai(self, messages):
        extra = {} if self.temperature is None else {"temperature": self.temperature}
        max_retries = 3
        for attempt in range(max_retries + 1):
            try:
                resp = self._client_for().chat.completions.create(
                    model=self.model, messages=messages, **extra)
                if not resp.choices:
                    err = (getattr(resp, "model_extra", None) or {}).get("error") or {}
                    raise RuntimeError(err.get("message") or "resposta vazia do provedor")
                self.last_served_model = getattr(resp, "model", None) or self.model
                return resp.choices[0].message.content or ""
            except openai.RateLimitError:
                if attempt < max_retries:
                    time.sleep(10)
                    continue
                raise

    def _ask_anthropic(self, messages, stable=False):
        system = messages[0]["content"]
        user_text = "\n\n".join(m["content"] for m in messages[1:])
        if stable or self.role in ("review", "evidence_auditor", "consolidator"):
            # API estável, sem fallback e sem acesso a ferramentas.
            stream_ctx = self._client_for().messages.stream(
                model=self.model,
                max_tokens=Config.REVIEW_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user_text}],
            )
        else:
            stream_ctx = self._client_for().beta.messages.stream(
                model=self.model,
                max_tokens=32000,
                system=system,
                messages=[{"role": "user", "content": user_text}],
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        with stream_ctx as stream:
            msg = stream.get_final_message()
        self.last_served_model = msg.model
        iterations = getattr(getattr(msg, "usage", None), "iterations", None) or []
        self.last_fallback = any(
            getattr(iteration, "type", None) == "fallback_message"
            for iteration in iterations
        )
        self.last_refusal = msg.stop_reason == "refusal"
        if msg.stop_reason == "refusal":
            cat = getattr(msg.stop_details, "category", None) if msg.stop_details else None
            raise RuntimeError(f"Claude recusou a tarefa (categoria: {cat})")
        text = "".join(b.text for b in msg.content if b.type == "text")
        if msg.stop_reason == "max_tokens":
            text += "\n[resposta cortada: limite de tokens]"
        return text
