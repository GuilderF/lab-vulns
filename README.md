# VulnLab

Painel web para orquestrar agentes de IA no Kali, com **um único engajamento
ativo: programa autorizado Managed Bug Bounty (Bugcrowd `programa-autorizado`)**.

## Rodar

    cd /lab/vulnlab
    .venv/bin/python app.py          # http://<ip-do-kali>:5000

## Autenticação (obrigatória)

O painel exige HTTP Basic em todas as rotas. A checagem falha **fechada**: sem
`DASHBOARD_PASSWORD` no `.env`, nenhuma rota responde.

    DASHBOARD_USER=seu-usuario
    DASHBOARD_PASSWORD=<defina no .env>

Basic sobre HTTP trafega em base64. Para uso fora da LAN, prefira túnel SSH ou
Tailscale, ou coloque TLS na frente.

## Escopo

Fonte de verdade: `scope/snapshots/bugcrowd/programa-autorizado/latest.json`
(sincronizado pela Hacker API com `scope/bugcrowd_snapshot.py`).

- Host exato, sem inferir subdomínio (regra do brief da programa autorizado).
- `out_of_scope` vence; entradas `host/caminho` viram exclusão de path.
- Hosts que você mesmo provisionar entram em `data/manual_scope_hosts.txt`
  (um por linha, nunca wildcard).
- Nada é adicionado à allowlist em runtime (sem H1, sem SCOPE.md, sem inscope.txt).

## Executor de coleta tipada

O caminho operacional é a tarefa `external_plan`: o Orquestrador devolve JSON
com ações declarativas (método, URL, headers permitidos, corpo opcional e
justificativa). Cada ação é validada contra o snapshot, aprovada individualmente
no painel e só então executada.

Limites: 12 ações por plano, 64 KB de corpo por requisição, headers sem
`Cookie`/`Authorization`, HTTPS, redirect só dentro do escopo (máx. 5 hops),
1 req/s por host, IP fixado na conexão (sem segundo DNS), 200 KB de resposta.

Evidência por ação em `data/external_evidence/task-N/`: `<id>.body` e `<id>.json`
com timestamp UTC, request headers, IPs resolvidos, certificado TLS, status,
headers de resposta, SHA-256 do corpo, truncamento e cadeia de redirects.

## Lane ativa (teste com ferramenta)

CLI, com validação de escopo e confirmação explícita:

    .venv/bin/python scripts/active_run.py --profile nmap_tcp \
        --target <ip-do-alvo-autorizado> --ports 1-10000 --rate 300 --host-timeout 300 --yes

    .venv/bin/python scripts/active_run.py --profile curl_get \
        --target https://exemplo.com/robots.txt --yes

Perfis: `nmap_tcp` (lane raw, só IP dedicado), `curl_get` e `nuclei_web` (via
proxy). A validação é feita duas vezes: no app e no wrapper root.

Enforcement de rede (não é regex):

- netns `vulnlab-egress` com veth e default drop; só alcança o proxy em
  `10.200.0.1:3128` e os IPs de `/etc/vulnlab/raw_targets.txt`;
- proxy CONNECT valida o hostname contra `/etc/vulnlab/scope_hosts.txt`;
- wrapper `/usr/local/sbin/vulnlab-run` reconstrói o argv (nunca aceita argv
  cru), roda como `nobody` dentro do netns e grava a saída em
  `/var/lib/vulnlab/spool/`;
- `sudoers.d/vulnlab-run` libera só o wrapper, não sudo livre.

O IP do sandbox é dedicado; os quatro hosts públicos estão atrás de Cloudflare,
com IP compartilhado — por isso eles só existem na lane web (proxy), nunca na raw.

## Executor de shell (desativado)

O antigo Executor de shell continua no código mas está travado em três camadas,
por decisão de segurança: `EXECUTOR_ALLOW_COMMANDS` é `False` literal em
`config.py`, `submit()` não aceita `pipeline`/`executor` e `/api/play` devolve
403. O guard antigo tem bypasses conhecidos (subshell, `eval`, `xargs`,
`python3`, `--resolve`, listas de alvo não validadas) — não religue sem trocar o
enforcement por rede/eafe (namespace + nftables).

## Testes

    .venv/bin/python -m pytest

## Relatórios

Ao fim do pipeline o Orquestrador devolve achados em JSON e o VulnLab grava um
Markdown por vulnerabilidade em `reports/YYYYMMDD_HHMMSS_<asset>_<severity>.md`,
com Description, Impact e Attachments. A saída de cada comando vira evidência em
`reports/attachments/`.

- Painel: `/reports` lista tudo, com download do `.md` ou de um `.zip` com anexos.
- API: `GET /api/reports` lista; `POST /api/reports` cria manualmente.
