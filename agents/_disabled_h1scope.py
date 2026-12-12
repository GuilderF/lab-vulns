"""HackerOne scope middleware.

Detecta URLs de programas H1 na tarefa, consulta a API publica para extrair
ativos in-scope (eligible_for_submission=true) e adiciona-os a
Config.LAB_ALLOWED_TARGETS / Config.LAB_ALLOWED_DOMAINS em tempo de execucao.
Tambem inclui automaticamente as fontes de recon passivo na allowlist.
"""
import ipaddress
import logging
import re
from urllib.parse import urlparse

import requests

from config import Config

log = logging.getLogger(__name__)

# Regex para detectar URLs de programas H1 (ex: hackerone.com/programa-autorizado)
H1_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?hackerone\.com/([a-zA-Z0-9_-]+)",
    re.IGNORECASE,
)

# Fontes de recon passivo sempre adicionadas quando escopo H1 e detectado
PASSIVE_RECON_HOSTS = [
    "api.hackerone.com",
    "crt.sh",
    "web.archive.org",
    "archive.org",
    "securitytrails.com",
]


def extract_h1_slugs(text: str) -> list:
    """Extrai slugs de programas H1 de um texto, sem duplicatas."""
    # ignora slugs genericos da navegacao do site
    skip = {"hacktivity", "leaderboard", "opportunities", "users", "reports",
             "logout", "signin", "settings", "security", "jobs"}
    return [s for s in dict.fromkeys(H1_URL_RE.findall(text)) if s.lower() not in skip]


def fetch_h1_scopes(slug: str) -> list:
    """Consulta a API do HackerOne e retorna asset_identifiers in-scope."""
    url = f"https://api.hackerone.com/v1/hackers/programs/{slug}/structured_scopes"
    headers = {"Accept": "application/json"}
    auth = None
    username = getattr(Config, "H1_USERNAME", "")
    token = getattr(Config, "H1_API_TOKEN", "")
    if username and token:
        auth = (username, token)

    assets = []
    params: dict = {"page[size]": 100}
    while url:
        try:
            resp = requests.get(url, headers=headers, auth=auth, params=params, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as exc:
            log.warning("H1 API erro para %s: %s", slug, exc)
            break
        data = resp.json()
        for item in data.get("data", []):
            attrs = item.get("attributes", {})
            if attrs.get("eligible_for_submission") and attrs.get("asset_identifier"):
                assets.append(attrs["asset_identifier"])
        url = (data.get("links") or {}).get("next")
        params = {}
    return assets


def _ensure_domains():
    if not hasattr(Config, "LAB_ALLOWED_DOMAINS"):
        Config.LAB_ALLOWED_DOMAINS = []


def _add_identifier(identifier: str):
    """Adiciona um asset identifier a LAB_ALLOWED_TARGETS ou LAB_ALLOWED_DOMAINS.
    Retorna o valor normalizado adicionado, ou None se ja existia/ignorado.
    """
    _ensure_domains()
    # Tenta tratar como CIDR / IP
    try:
        net = str(ipaddress.ip_network(identifier, strict=False))
        if net not in Config.LAB_ALLOWED_TARGETS:
            Config.LAB_ALLOWED_TARGETS.append(net)
            return net
        return None
    except ValueError:
        pass

    # Extrai hostname de URL ou wildcard
    raw = identifier
    if "://" not in raw:
        raw = "http://" + raw
    host = urlparse(raw).hostname or identifier

    # Normaliza wildcard: *.example.com -> .example.com (suffix match)
    if host and host.startswith("*."):
        host = host[1:]  # .example.com

    if not host:
        return None

    if host not in Config.LAB_ALLOWED_DOMAINS:
        Config.LAB_ALLOWED_DOMAINS.append(host)
        return host
    return None


def enrich_allowed_targets(task_text: str) -> list:
    """Middleware principal.
    - Detecta URLs de programas H1 no texto da tarefa
    - Adiciona fontes de recon passivo
    - Faz lookup de escopo e popula Config.LAB_ALLOWED_TARGETS / LAB_ALLOWED_DOMAINS
    Retorna lista de itens adicionados (vazia se nenhuma URL H1 encontrada).
    """
    slugs = extract_h1_slugs(task_text)
    if not slugs:
        return []

    _ensure_domains()
    added = []

    # Fontes de recon passivo
    for host in PASSIVE_RECON_HOSTS:
        if host not in Config.LAB_ALLOWED_DOMAINS:
            Config.LAB_ALLOWED_DOMAINS.append(host)
            added.append(f"[recon-passivo] {host}")

    # Escopos dos programas
    for slug in slugs:
        log.info("H1 scope: consultando escopo de %s...", slug)
        assets = fetch_h1_scopes(slug)
        log.info("H1 scope: %d ativos encontrados para %s", len(assets), slug)
        for asset in assets:
            normalized = _add_identifier(asset)
            if normalized is not None:
                added.append(f"[{slug}] {normalized}")

    return added
