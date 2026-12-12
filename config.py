"""Configuração central do VulnLab.

Tudo vem de variáveis de ambiente (arquivo .env). Cada agente escolhe um
provedor (anthropic, refuseless, muse ou custom) e um modelo. A Anthropic
usa o SDK oficial; os demais usam a biblioteca openai com base_url próprio.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _env(name, default=""):
    return os.getenv(name, default).strip()


def _bool(name, default=False):
    return _env(name, str(default)).lower() in ("1", "true", "yes", "on")


class Config:
    SECRET_KEY = _env("SECRET_KEY", "troque-esta-chave")
    HOST = _env("HOST", "0.0.0.0")
    PORT = int(_env("PORT", "5000"))
    DEBUG = _bool("DEBUG")

    # Proteção opcional do painel (HTTP Basic). Vazio = sem senha.
    DASHBOARD_USER = _env("DASHBOARD_USER", "admin")
    DASHBOARD_PASSWORD = _env("DASHBOARD_PASSWORD")

    # Provedores de modelos
    ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
    REFUSELESS_BASE_URL = _env("REFUSELESS_BASE_URL", "https://api.refuseless.com/v1")
    REFUSELESS_API_KEY = _env("REFUSELESS_API_KEY")
    # Aceita tanto .../v1 quanto .../v1/responses
    MUSE_BASE_URL = _env("MUSE_BASE_URL").removesuffix("/").removesuffix("/responses")
    MUSE_API_KEY = _env("MUSE_API_KEY")
    # Provedor genérico compatível com OpenAI (OpenRouter, vLLM, Ollama...)
    CUSTOM_BASE_URL = _env("CUSTOM_BASE_URL", "https://openrouter.ai/api/v1")
    CUSTOM_API_KEY = _env("CUSTOM_API_KEY")
    LLM_TIMEOUT = int(_env("LLM_TIMEOUT", "300"))
    # Respostas documentais extensas (Revisor/Consolidador), sem fallback.
    REVIEW_MAX_TOKENS = int(_env("REVIEW_MAX_TOKENS", "12000"))
    # Coleta passiva tipada, sempre atrás de aprovação por ação. Não executa shell.
    PASSIVE_COLLECTOR_ENABLED = _bool("PASSIVE_COLLECTOR_ENABLED", True)
    # Limites do coletor passivo (executor tipado)
    PASSIVE_MAX_ACTIONS = int(_env("PASSIVE_MAX_ACTIONS", "12"))
    PASSIVE_MIN_INTERVAL = float(_env("PASSIVE_MIN_INTERVAL", "1.0"))
    PASSIVE_TIMEOUT = int(_env("PASSIVE_TIMEOUT", "15"))
    PASSIVE_FOLLOW_REDIRECTS = _bool("PASSIVE_FOLLOW_REDIRECTS", True)
    # UA identificável é exigência de programa: configure com seu handle Bugcrowd.
    PASSIVE_UA = _env("PASSIVE_UA", "VulnLab-Research/1.0 (contato nao configurado)")

    # Execução real de ferramentas do Kali pelo Executor (desligado por padrão)
    # Um painel acessível na rede sem autenticação nunca pode executar comandos.
    # Pausado até haver validação determinística de escopo e aprovação por tarefa.
    EXECUTOR_ALLOW_COMMANDS = False
    EXECUTOR_ALLOWED_TOOLS = [t.strip() for t in _env(
        "EXECUTOR_ALLOWED_TOOLS",
        # Ferramentas confirmadas instaladas no Kali em 2026-12-08
        "nmap,masscan,nikto,whatweb,gobuster,feroxbuster,ffuf,sqlmap,dirb,wpscan,"
        "curl,dig,host,nslookup,whois,amass,dnsrecon,fierce,theHarvester,"
        "httpx,nuclei,searchsploit,mkdir,cat,grep,sort,uniq,tee,head,tail",
    ).split(",") if t.strip()]
    # Só alvos dentro destas redes/hosts podem ser tocados
    LAB_ALLOWED_TARGETS = [t.strip() for t in _env(
        "LAB_ALLOWED_TARGETS", "127.0.0.1/32,192.168.0.0/24").split(",") if t.strip()]
    LAB_ALLOWED_DOMAINS = [d.strip() for d in _env(
        "LAB_ALLOWED_DOMAINS",
        ".nubank.com.br,.nu.com.mx,.nu.com.co,.nubank.world,"
        "crt.sh,.crt.sh,otx.alienvault.com,raw.githubusercontent.com,github.com,codeload.github.com,"
        "api.shodan.io,virustotal.com,www.virustotal.com",
    ).split(",") if d.strip()]

    EXECUTOR_CMD_TIMEOUT = int(_env("EXECUTOR_CMD_TIMEOUT", "600"))

    LOG_HISTORY = int(_env("LOG_HISTORY", "500"))

    # HackerOne API (opcional) – usada pelo middleware de scope
    # Suporta tanto H1_USERNAME/H1_API_TOKEN quanto o alias H1_USER/H1_TOKEN
    H1_USERNAME = _env("H1_USERNAME") or _env("H1_USER")
    H1_API_TOKEN = _env("H1_API_TOKEN") or _env("H1_TOKEN")


# Papéis do laboratório: (key, nome exibido, papel, provedor padrão, modelo padrão)
AGENT_ROLES = [
    ("orchestrator", "Orquestrador", "orchestrator", "anthropic", "claude-opus-5-5"),
    ("reviewer", "Revisor · somente leitura", "review", "anthropic", "claude-opus-5"),
    ("auditor2_shadow", "Auditor documental · independente", "evidence_auditor", "refuseless", "minimax-m3.1-flash"),
    ("consolidator", "Consolidador · somente leitura", "consolidator", "anthropic", "claude-sonnet-4-6"),
    ("executor", "Executor", "executor", "refuseless", "kimi-k3.1-pro"),
    ("auditor1", "Auditor 1", "auditor", "refuseless", "deepseek-v4.1-flash-abliterated"),
    ("auditor2", "Auditor 2", "auditor", "anthropic", "claude-sonnet-4-6"),
    ("auditor3", "Auditor 3", "auditor", "refuseless", "qwen4-35b-abliterated"),
]

PROVIDERS = ("anthropic", "refuseless", "muse", "custom")


def provider_credentials(provider):
    """(base_url, api_key) de cada provedor. Anthropic usa o SDK oficial."""
    return {
        "anthropic": (None, Config.ANTHROPIC_API_KEY),
        "refuseless": (Config.REFUSELESS_BASE_URL, Config.REFUSELESS_API_KEY),
        "muse": (Config.MUSE_BASE_URL, Config.MUSE_API_KEY),
        "custom": (Config.CUSTOM_BASE_URL, Config.CUSTOM_API_KEY),
    }[provider]


def agent_settings(key, default_provider, default_model):
    """Lê AGENT_<KEY>_PROVIDER / _MODEL / _EFFORT do .env."""
    prefix = f"AGENT_{key.upper()}_"
    provider = _env(prefix + "PROVIDER", default_provider).lower()
    if provider not in PROVIDERS:
        raise ValueError(f"{prefix}PROVIDER inválido: {provider} (use {', '.join(PROVIDERS)})")
    base_url, api_key = provider_credentials(provider)
    return {
        "provider": provider,
        "model": _env(prefix + "MODEL", default_model),
        "base_url": base_url,
        "api_key": api_key,
        # Vazio = não envia temperature (alguns modelos, como o Kimi K3, rejeitam)
        "temperature": float(t) if (t := _env(prefix + "TEMPERATURE")) else None,
        "effort": _env(prefix + "EFFORT", "high"),
    }
