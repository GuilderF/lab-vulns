"""Modelo determinístico de escopo do engajamento ativo (Bugcrowd).

Fonte de verdade: snapshot oficial (scope/snapshots/bugcrowd/<code>/latest.json).
Regras:
  - host permitido é EXATO (o brief da programa-autorizado proíbe inferir subdomínios);
  - wildcard só existe se o programa listar "*.dominio" explicitamente;
  - host em out_of_scope sempre vence o in_scope;
  - entradas out_of_scope com "host/caminho" viram exclusão de path;
  - valores que não são hostname (categorias, descrições) são ignorados;
  - hosts criados pelo próprio pesquisador entram por arquivo manual, um por linha.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from . import engagements

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT = engagements.snapshot_path(engagements.DEFAULT_CODE)
DEFAULT_MANUAL = PROJECT_ROOT / "data" / "manual_scope_hosts.txt"

_LABEL = r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)"
_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)" + _LABEL + r"(?:\." + _LABEL + r")+$")


def _looks_like_host(value: str) -> bool:
    value = value.strip().lower().rstrip(".")
    if not value or len(value) > 253:
        return False
    if "/" in value or "@" in value or " " in value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        pass
    return bool(_HOSTNAME_RE.match(value))


@dataclass(frozen=True)
class ScopeEntry:
    value: str
    type: str
    source: str = "snapshot"


@dataclass
class ScopeRules:
    allowed_hosts: dict[str, ScopeEntry] = field(default_factory=dict)
    allowed_wildcards: list[str] = field(default_factory=list)
    denied_hosts: set[str] = field(default_factory=set)
    denied_wildcards: list[str] = field(default_factory=list)
    path_denies: list[tuple[str, str]] = field(default_factory=list)
    raw_in_scope: list[dict] = field(default_factory=list)
    raw_out_of_scope: list[dict] = field(default_factory=list)
    snapshot_sha256: str = ""
    checked_at: str = ""
    engagement: str = ""

    # ---------- avaliação ----------
    def is_allowed(self, url: str) -> tuple[bool, str]:
        try:
            parsed = urlsplit(url)
        except ValueError:
            return False, "URL inválida"
        if parsed.scheme != "https":
            return False, "somente https é permitido"
        if parsed.username or parsed.password:
            return False, "credenciais embutidas na URL são proibidas"
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            return False, "URL sem host"
        try:
            port = parsed.port
        except ValueError:
            return False, "porta inválida"
        if port is not None and not (1 <= port <= 65535):
            return False, "porta inválida"

        if host in self.denied_hosts:
            return False, "host listado como fora do escopo pelo programa"
        for suffix in self.denied_wildcards:
            if host == suffix.lstrip(".") or host.endswith(suffix):
                return False, "host coberto por wildcard fora do escopo"

        if host in self.allowed_hosts:
            pass
        elif any(host == w.lstrip(".") or host.endswith(w) for w in self.allowed_wildcards):
            pass
        else:
            return False, "host não consta no escopo oficial"

        path = parsed.path or "/"
        for denied_host, prefix in self.path_denies:
            if host == denied_host and (path == prefix or path.startswith(prefix + "/")
                                        or path.startswith(prefix + "?")):
                return False, f"caminho fora do escopo: {denied_host}{prefix}"
        return True, "ok"

    def describe(self, limit: int = 4000) -> str:
        lines = [
            f"Engajamento: {self.engagement or 'desconhecido'}",
            f"Snapshot: checked_at={self.checked_at or 'n/d'} sha256={self.snapshot_sha256[:16]}",
            "Hosts exatamente autorizados:",
        ]
        for host, entry in sorted(self.allowed_hosts.items()):
            lines.append(f"- {host} ({entry.type}, {entry.source})")
        for wildcard in self.allowed_wildcards:
            lines.append(f"- *{wildcard} (wildcard declarado no programa)")
        if self.denied_hosts:
            lines.append("Hosts explicitamente fora do escopo (nunca tocar):")
            lines.extend(f"- {host}" for host in sorted(self.denied_hosts))
        if self.path_denies:
            lines.append("Caminhos fora do escopo:")
            lines.extend(f"- {host}{prefix}" for host, prefix in self.path_denies)
        return "\n".join(lines)[:limit]

    def hosts(self) -> list[str]:
        return sorted(self.allowed_hosts)


def load_scope_rules(snapshot_path: Path | str | None = None,
                     manual_path: Path | str | None = None,
                     code: str | None = None) -> ScopeRules:
    """Carrega o escopo do engajamento ativo (ou do `code` informado)."""
    # Dados locais explícitos de testes dispensam um registro ativo.
    if snapshot_path is not None and manual_path is not None and code is None:
        resolved_code = ""
    else:
        resolved_code = (code or engagements.active_code()).strip().lower()
    snapshot = Path(snapshot_path) if snapshot_path else engagements.snapshot_path(resolved_code)
    manual = Path(manual_path) if manual_path else engagements.manual_hosts_path(resolved_code)
    if not snapshot.is_file():
        raise RuntimeError(f"Snapshot oficial ausente: {snapshot}")
    raw = snapshot.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    scope = data["scope"]
    if not isinstance(scope.get("in_scope"), list) or not isinstance(scope.get("out_of_scope"), list):
        raise RuntimeError("Snapshot sem listas válidas de escopo")

    rules = ScopeRules(
        raw_in_scope=list(scope["in_scope"]),
        raw_out_of_scope=list(scope["out_of_scope"]),
        snapshot_sha256=hashlib.sha256(raw).hexdigest(),
        checked_at=str(data.get("checked_at") or ""),
        engagement=str((data.get("engagement") or {}).get("code") or ""),
    )

    for item in scope["in_scope"]:
        value = str(item.get("value") or "").strip()
        kind = str(item.get("type") or "other").strip().lower()
        if not value:
            continue
        if value.startswith("*."):
            rules.allowed_wildcards.append(value[1:].lower())
        elif _looks_like_host(value):
            host = value.lower().rstrip(".")
            rules.allowed_hosts.setdefault(host, ScopeEntry(host, kind, "snapshot"))

    for item in scope["out_of_scope"]:
        value = str(item.get("value") or "").strip()
        if not value:
            continue
        if value.startswith("*."):
            rules.denied_wildcards.append(value[1:].lower())
            continue
        if "/" in value:
            host, _, rest = value.partition("/")
            host = host.lower().rstrip(".")
            if _looks_like_host(host):
                rules.path_denies.append((host, "/" + rest.strip("/")))
            continue
        if _looks_like_host(value):
            rules.denied_hosts.add(value.lower().rstrip("."))

    # Hosts criados pelo pesquisador (ex.: instância programa-autorizado própria). Entrada humana.
    if manual.is_file():
        for line in manual.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if not _looks_like_host(line):
                continue
            host = line.lower().rstrip(".")
            rules.allowed_hosts.setdefault(host, ScopeEntry(host, "manual", "manual"))

    # Um host negado não pode permanecer permitido por outra via.
    for host in list(rules.allowed_hosts):
        if host in rules.denied_hosts:
            rules.allowed_hosts.pop(host, None)

    return rules
