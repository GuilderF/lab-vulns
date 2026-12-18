<p align="center"><img src="assets/banner.webp" alt="LabVulns" width="100%"></p>

# LabVulns

O painel 2.0 reúne revisões documentais, mapa de evidências e relatórios em PDF, Markdown, JSON e texto. Consulte o [guia de revisão](REVISAO.md) para configurar modelos locais, proteger o banco, definir prazos de retenção e testar a demonstração.

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-dashboard-000000?logo=flask&logoColor=white)
![Cybersecurity](https://img.shields.io/badge/cybersecurity-lab-00C853)
![Bug Bounty](https://img.shields.io/badge/bug--bounty-autorizado-FF6D00)
![Status](https://img.shields.io/badge/status-laborat%C3%B3rio-blue)

Laboratório de varredura e gestão de vulnerabilidades com dashboard web, gate de escopo autorizado e agentes locais de IA, feito para estudos de segurança ofensiva em ambiente controlado e para um programa de bug bounty autorizado.

> ⚠️ **Aviso de uso:** utilize somente em laboratório próprio ou em alvos com autorização expressa e escopo definido. Nunca execute varreduras contra sistemas de terceiros sem permissão. Os exemplos deste repositório são fictícios e rotulados como exemplo.

## O que é

O LabVulns (VulnLab) é um painel web em Python/Flask que orquestra agentes de IA e ferramentas de reconhecimento com uma regra central: **nada sai do escopo autorizado**. Antes de qualquer ação externa, um gate determinístico valida o alvo contra o snapshot oficial do escopo do engajamento ativo; fora do escopo, a ação é recusada.

## Destaques

- **Gate de escopo (fail-closed):** host exato, sem inferir subdomínios; exclusões vencem inclusões; sem senha configurada, o painel não responde.
- **Coleta tipada:** o orquestrador devolve um plano JSON estruturado e o executor só roda ações tipadas e validadas (sem shell livre).
- **Lane ativa controlada:** perfis fechados de varredura (por exemplo, nmap, curl e nuclei) com validação prévia e confirmação explícita.
- **Dashboard em tempo real:** Flask + Socket.IO, autenticação HTTP Basic em todas as rotas.
- **Agentes de IA configuráveis:** provedores e modelos definidos por variáveis de ambiente, sem segredos no código.
- **Testes automatizados:** suíte pytest cobrindo gate de escopo, lane ativa, proxy de saída e APIs.

## Tecnologias

- Python 3.11+
- Flask e Flask-SocketIO
- Agentes de IA via APIs compatíveis (configuráveis por .env)
- Ferramentas de laboratório: nmap, httpx, nuclei, subfinder e similares
- systemd (units de exemplo em systemd/)

## Como executar

    git clone https://github.com/GuilderF/lab-vulns.git
    cd lab-vulns
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    cp .env.example .env
    .venv/bin/python app.py

Defina DASHBOARD_USER e DASHBOARD_PASSWORD no arquivo .env antes de subir o painel. Depois, acesse o dashboard no endereço local configurado (padrão: http://127.0.0.1:5000).

Para rodar os testes automatizados (dados fictícios):

    .venv/bin/python -m pytest -q

## Estrutura

- app.py — dashboard web e APIs
- agents/ — orquestração, gate de escopo, lane ativa e proxy de saída
- scope/ — sincronização e verificação do escopo autorizado
- scripts/ e systemd/ — exemplos de implantação em laboratório (IPs e caminhos fictícios)
- tests/ — testes automatizados com dados fictícios

Artefatos de execução (logs, snapshots de escopo, resultados de recon e .env) ficam fora do versionamento, conforme o .gitignore.

## Autor

**Victor Sansalone** — [LinkedIn](https://www.linkedin.com/in/victor-sansalone-5137b0140)
