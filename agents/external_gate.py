"""Executor de coleta tipada: ações HTTP validadas contra o escopo oficial.

Nada aqui interpreta shell. Cada ação é um request declarativo (método, URL,
headers permitidos, corpo opcional), validado contra ScopeRules e executado com
IP fixado (sem segundo DNS), redirect controlado e evidência completa.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from config import Config

from .scope_rules import ScopeEntry, ScopeRules

ALLOWED_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
MAX_ACTIONS = 12
MAX_URL_LEN = 2048
MAX_REQUEST_BODY = 65_536
MAX_RESPONSE_BYTES = 200_000
REQUEST_TIMEOUT = 15
MAX_REDIRECTS = 5
MAX_HEADERS = 10

# Headers que o pesquisador pode declarar na ação. Credenciais NUNCA entram na
# tarefa: Cookie/Authorization ficam fora por construção (fase 2, cofre próprio).
SAFE_HEADER_NAMES = frozenset({
    "accept", "accept-language", "content-type", "origin", "referer",
    "x-requested-with", "x-bugcrowd", "user-agent", "cache-control",
})
FORBIDDEN_HEADER_NAMES = frozenset({
    "authorization", "cookie", "proxy-authorization", "host", "content-length",
})
_ID_RE = re.compile(r"a[0-9]{1,2}\Z")
_HOST_HEADER_VALUE = re.compile(r"[\r\n]")


class NoRedirect(Exception):
    pass


# ---------------------------------------------------------------- rate limit
class HostRateLimiter:
    """Intervalo mínimo por host, compartilhado entre tarefas."""

    def __init__(self, min_interval: float = 1.0):
        self.min_interval = max(0.0, float(min_interval))
        self._lock = threading.Lock()
        self._next_allowed: dict[str, float] = {}

    def wait(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            ready = max(now, self._next_allowed.get(host, 0.0))
            delay = ready - now
            self._next_allowed[host] = ready + self.min_interval
        if delay > 0:
            time.sleep(delay)

    def penalize(self, host: str, seconds: float) -> None:
        with self._lock:
            target = time.monotonic() + max(0.0, float(seconds))
            self._next_allowed[host] = max(self._next_allowed.get(host, 0.0), target)


_LIMITER = HostRateLimiter(float(getattr(Config, "PASSIVE_MIN_INTERVAL", 1.0)))


# ---------------------------------------------------------------- validação
def _as_rules(targets) -> ScopeRules:
    """Aceita ScopeRules ou lista de hosts exatos (compatibilidade/testes)."""
    if isinstance(targets, ScopeRules):
        return targets
    rules = ScopeRules()
    for value in targets or []:
        host = str(value).strip().lower().rstrip(".")
        if host:
            rules.allowed_hosts[host] = ScopeEntry(host, "exact", "list")
    return rules


def parse_plan(text: str) -> dict:
    """Extrai o primeiro objeto JSON com lista `actions` (aceita cerca ```json)."""
    raw = (text or "").strip()
    candidates = [raw]
    if "```" in raw:
        candidates.extend(re.findall(r"```(?:json)?\s*(.*?)```", raw, re.I | re.S))
    for candidate in candidates:
        try:
            data = json.loads(candidate.strip())
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("actions"), list):
            return data
    raise ValueError("O Orquestrador não retornou um plano JSON com actions.")


def _method_of(action: dict) -> str:
    method = str(action.get("method") or "").strip().upper()
    if method:
        return method
    kind = str(action.get("kind") or "").strip().lower()  # compat com plano antigo
    return {"http_head": "HEAD", "http_get": "GET"}.get(kind, "")


def _clean_headers(raw) -> dict:
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("headers deve ser objeto")
    if len(raw) > MAX_HEADERS:
        raise ValueError(f"headers excede {MAX_HEADERS} entradas")
    out = {}
    for name, value in raw.items():
        key = str(name).strip().lower()
        if key in FORBIDDEN_HEADER_NAMES:
            raise ValueError(f"header proibido: {name}")
        if key not in SAFE_HEADER_NAMES:
            raise ValueError(f"header não permitido: {name}")
        text = str(value)
        if len(text) > 512 or _HOST_HEADER_VALUE.search(text):
            raise ValueError(f"valor inválido no header {name}")
        out[key] = text
    return out


def validate_actions(actions, targets, max_actions: int | None = None) -> list[dict]:
    rules = _as_rules(targets)
    limit = int(max_actions or getattr(Config, "PASSIVE_MAX_ACTIONS", MAX_ACTIONS))
    if not isinstance(actions, list) or not actions:
        raise ValueError("O plano não contém ações.")
    if len(actions) > limit:
        raise ValueError(f"O plano excede o limite de {limit} ações.")

    seen: set[str] = set()
    normalized: list[dict] = []
    for index, action in enumerate(actions, 1):
        if not isinstance(action, dict):
            raise ValueError(f"Ação {index} inválida.")
        action_id = str(action.get("id") or f"a{index}").strip()
        if not _ID_RE.match(action_id) or action_id in seen:
            raise ValueError(f"Identificador inválido na ação {index}.")
        seen.add(action_id)

        method = _method_of(action)
        if method not in ALLOWED_METHODS:
            raise ValueError(f"Ação {action_id}: método não permitido.")

        url = str(action.get("url") or "").strip()
        if not url or len(url) > MAX_URL_LEN:
            raise ValueError(f"Ação {action_id}: URL ausente ou longa demais.")
        parsed = urlsplit(url)
        if parsed.fragment:
            raise ValueError(f"Ação {action_id}: fragmento (#) não é enviado ao servidor.")
        allowed, reason = rules.is_allowed(url)
        if not allowed:
            raise ValueError(f"Ação {action_id}: {reason}.")

        headers = _clean_headers(action.get("headers"))
        body = action.get("body")
        if body is not None and not isinstance(body, str):
            raise ValueError(f"Ação {action_id}: body deve ser string.")
        if body and method in ("GET", "HEAD", "OPTIONS"):
            raise ValueError(f"Ação {action_id}: método {method} não aceita corpo.")
        body_bytes = body.encode("utf-8") if body else b""
        if len(body_bytes) > MAX_REQUEST_BODY:
            raise ValueError(f"Ação {action_id}: corpo excede {MAX_REQUEST_BODY} bytes.")

        normalized.append({
            "id": action_id,
            "method": method,
            "url": url,
            "target": (parsed.hostname or "").lower(),
            "headers": headers,
            "body": body or "",
            "body_sha256": hashlib.sha256(body_bytes).hexdigest() if body_bytes else "",
            "body_len": len(body_bytes),
            "reason": str(action.get("reason") or "")[:200],
            "approval": "pending",
            "evidence": str(action.get("evidence") or f"external/{action_id}.json")[:120],
        })
    return normalized


# ---------------------------------------------------------------- transporte
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Conecta no IP resolvido, mantendo SNI e validação no hostname."""

    def __init__(self, host: str, ip: str, port: int, *, context: ssl.SSLContext,
                 timeout: float):
        super().__init__(host=host, port=port, context=context, timeout=timeout)
        self._pinned_ip = ip

    def connect(self):  # noqa: D401
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)
        # O http.client fecha o socket ao ver "Connection: close"; guarda o
        # certificado agora para não perder a evidência TLS.
        self.cached_tls = _tls_info(self.sock)


def _resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips, seen = [], set()
    for info in infos:
        ip = info[4][0]
        if ip not in seen:
            seen.add(ip)
            ips.append(ip)
    ips.sort(key=lambda value: 0 if ":" not in value else 1)  # IPv4 primeiro
    return ips


def _tls_info(sock) -> dict:
    if not hasattr(sock, "getpeercert"):
        return {}
    cert = sock.getpeercert() or {}
    der = sock.getpeercert(binary_form=True) or b""
    return {
        "cert_sha256": hashlib.sha256(der).hexdigest() if der else "",
        "subject": json.dumps(cert.get("subject", ""), ensure_ascii=False),
        "issuer": json.dumps(cert.get("issuer", ""), ensure_ascii=False),
        "not_after": cert.get("notAfter", ""),
    }


def _request_once(method: str, url: str, ip: str, headers: dict, body: str,
                  context: ssl.SSLContext, timeout: float) -> dict:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    port = parsed.port or 443
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query

    conn = _PinnedHTTPSConnection(host, ip, port, context=context, timeout=timeout)
    started = time.monotonic()
    try:
        conn.request(method, path, body=(body.encode("utf-8") if body else None),
                     headers=headers)
        response = conn.getresponse()
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        result = {
            "status": response.status,
            "reason": response.reason,
            "headers": dict(response.getheaders()),
            "location": response.getheader("Location"),
            "body": raw,
            "elapsed_ms": elapsed_ms,
            "tls": getattr(conn, "cached_tls", {}) or _tls_info(conn.sock),
        }
    finally:
        conn.close()
    return result


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute_passive_actions(actions, targets, output_dir, *,
                            ssl_context: ssl.SSLContext | None = None,
                            limiter: HostRateLimiter | None = None,
                            timeout: float | None = None,
                            follow_redirects: bool | None = None) -> list[dict]:
    """Executa apenas ações já aprovadas e validadas. Sem shell, sem credenciais."""
    rules = _as_rules(targets)
    normalized = validate_actions(actions, rules)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    context = ssl_context or ssl.create_default_context()
    limiter = limiter or _LIMITER
    timeout = float(timeout if timeout is not None else getattr(Config, "PASSIVE_TIMEOUT", REQUEST_TIMEOUT))
    follow = bool(follow_redirects if follow_redirects is not None
                  else getattr(Config, "PASSIVE_FOLLOW_REDIRECTS", True))
    user_agent = str(getattr(Config, "PASSIVE_UA", "VulnLab-Research/1.0"))

    results = []
    for action in normalized:
        host = action["target"]
        current_url = action["url"]
        chain: list[dict] = []
        record = {
            "action": {k: action[k] for k in
                       ("id", "method", "url", "target", "headers", "body_sha256", "body_len", "reason")},
            "request_headers": {"user-agent": user_agent, **action["headers"]},
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "resolved_ips": [],
            "connected_ip": "",
            "tls": {},
            "status": None,
            "response_headers": {},
            "body_file": f"{action['id']}.body",
            "body_bytes": 0,
            "body_sha256": "",
            "truncated": False,
            "elapsed_ms": 0,
            "redirect_chain": chain,
            "error": None,
        }
        try:
            for hop in range(MAX_REDIRECTS + 1):
                allowed, reason = rules.is_allowed(current_url)
                if not allowed:
                    record["error"] = f"redirect bloqueado: {reason}"
                    break
                parsed = urlsplit(current_url)
                ips = _resolve(parsed.hostname or "", parsed.port or 443)
                if not ips:
                    record["error"] = "DNS sem resposta"
                    break
                record["resolved_ips"] = ips
                record["connected_ip"] = ips[0]
                limiter.wait((parsed.hostname or "").lower())
                headers = {"user-agent": user_agent, "accept": "*/*", "connection": "close"}
                headers.update(action["headers"])
                response = _request_once(action["method"], current_url, ips[0], headers,
                                         action["body"], context, timeout)
                if hop == 0:
                    record["status"] = response["status"]
                    record["response_headers"] = response["headers"]
                    record["tls"] = response["tls"]
                    record["elapsed_ms"] = response["elapsed_ms"]
                    record["body"] = response["body"]
                location = response["location"]
                is_redirect = response["status"] in (301, 302, 303, 307, 308)
                if is_redirect and location:
                    chain.append({"url": current_url, "status": response["status"],
                                  "location": location})
                    if not follow:
                        record["status"] = response["status"]
                        record["body"] = response["body"]
                        record["error"] = "redirect não seguido (PASSIVE_FOLLOW_REDIRECTS=false)"
                        break
                    current_url = urljoin(current_url, location)
                    if hop == MAX_REDIRECTS:
                        record["error"] = f"mais de {MAX_REDIRECTS} redirects"
                    continue
                record["status"] = response["status"]
                record["response_headers"] = response["headers"]
                record["tls"] = response["tls"] or record["tls"]
                record["body"] = response["body"]
                record["elapsed_ms"] += response["elapsed_ms"]
                break

            if record["status"] == 429:
                retry_after = record["response_headers"].get("Retry-After", "")
                try:
                    penalty = float(retry_after) if retry_after else 30.0
                except ValueError:
                    penalty = 30.0
                limiter.penalize(host, min(penalty, 300.0))
                record["error"] = f"rate limit do alvo (429); backoff {penalty:.0f}s"

            body = record.pop("body", b"") or b""
            truncated = len(body) > MAX_RESPONSE_BYTES
            body = body[:MAX_RESPONSE_BYTES]
            body_path = output_dir / record["body_file"]
            body_path.write_bytes(body)
            record["body_bytes"] = len(body)
            record["body_sha256"] = _file_sha256(body_path)
            record["truncated"] = truncated
        except (OSError, http.client.HTTPException, ssl.SSLError, ValueError) as exc:
            record.pop("body", None)
            record["error"] = f"{type(exc).__name__}: {exc}"[:300]

        (output_dir / f"{action['id']}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        results.append(record)
    return results


# compat: nome antigo usado pela versão anterior do manager
def validate_plan(actions, targets):
    return validate_actions(actions, targets)
