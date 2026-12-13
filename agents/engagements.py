"""Registro de engajamentos Bugcrowd (multi-programa).

O lab opera QUALQUER programa da Bugcrowd; o engajamento de exemplo é apenas um placeholder inicial.
Fonte remota: Hacker API (/v1/engagements). Fonte local: scopes.json (id, code,
plataforma) + snapshots por código.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REGISTRY = PROJECT_ROOT / "scopes.json"
SNAPSHOT_ROOT = PROJECT_ROOT / "scope" / "snapshots" / "bugcrowd"
ENGAGEMENT_DATA = PROJECT_ROOT / "data" / "engagements"
API_BASE = os.getenv("BUGCROWD_API_BASE", "https://hacker-api.bugcrowd.com").rstrip("/")

DEFAULT_CODE = "programa-autorizado"


def _read_registry() -> dict:
    if REGISTRY.is_file():
        try:
            data = json.loads(REGISTRY.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("scopes"), list):
                return data
        except (OSError, ValueError):
            pass
    return {"active": "programa-autorizado", "scopes": [{"id": "programa-autorizado", "source_code": DEFAULT_CODE,
                                           "name": "Programa de bug bounty autorizado (exemplo fictício)",
                                           "platform": "Bugcrowd"}]}


def _write_registry(data: dict) -> None:
    REGISTRY.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")


def load_registry() -> dict:
    return _read_registry()


def scopes() -> list[dict]:
    return list(_read_registry().get("scopes", []))


def get(scope_id: str) -> dict:
    for scope in scopes():
        if scope.get("id") == scope_id:
            return scope
    raise KeyError(f"engajamento não registrado: {scope_id}")


def active_scope() -> dict:
    data = _read_registry()
    active_id = data.get("active")
    for scope in data.get("scopes", []):
        if scope.get("id") == active_id:
            return scope
    raise KeyError("nenhum engajamento ativo no scopes.json")


def active_code() -> str:
    scope = active_scope()
    return str(scope.get("source_code") or scope.get("id") or DEFAULT_CODE).strip().lower()


def code_of(scope_id: str) -> str:
    scope = get(scope_id)
    return str(scope.get("source_code") or scope.get("id")).strip().lower()


def snapshot_path(code: str | None = None) -> Path:
    code = (code or active_code()).strip().lower()
    return SNAPSHOT_ROOT / code / "latest.json"


def manual_hosts_path(code: str | None = None) -> Path:
    code = (code or active_code()).strip().lower()
    preferred = ENGAGEMENT_DATA / code / "manual_hosts.txt"
    if preferred.is_file():
        return preferred
    legacy = PROJECT_ROOT / "data" / "manual_scope_hosts.txt"
    if code == DEFAULT_CODE and legacy.is_file():
        return legacy
    return preferred


def raw_hosts_path(code: str | None = None) -> Path:
    code = (code or active_code()).strip().lower()
    preferred = ENGAGEMENT_DATA / code / "raw_lane_hosts.txt"
    if preferred.is_file():
        return preferred
    legacy = PROJECT_ROOT / "data" / "raw_lane_hosts.txt"
    if code == DEFAULT_CODE and legacy.is_file():
        return legacy
    return preferred


def evidence_root(code: str | None = None) -> Path:
    code = (code or active_code()).strip().lower()
    return ENGAGEMENT_DATA / code / "evidence"


def register(scope_id: str, code: str, name: str = "", platform: str = "Bugcrowd") -> dict:
    """Adiciona/atualiza um engajamento sem ativá-lo."""
    if not scope_id or not code:
        raise ValueError("scope_id e code são obrigatórios")
    data = _read_registry()
    for scope in data["scopes"]:
        if scope.get("id") == scope_id:
            scope.update({"source_code": code, "name": name or scope.get("name") or code,
                          "platform": platform})
            _write_registry(data)
            return scope
    scope = {"id": scope_id, "source_code": code, "name": name or code,
             "platform": platform, "created": ""}
    data["scopes"].append(scope)
    _write_registry(data)
    return scope


def activate(scope_id: str) -> dict:
    data = _read_registry()
    if not any(scope.get("id") == scope_id for scope in data["scopes"]):
        raise KeyError(f"engajamento não registrado: {scope_id}")
    data["active"] = scope_id
    _write_registry(data)
    return active_scope()


def list_remote() -> list[dict]:
    """Lista engajamentos da conta via Hacker API (somente leitura)."""
    token = (os.getenv("BUGCROWD_HACKER_API_TOKEN") or "").strip()
    if not token.startswith("Token ") or not token[6:].strip():
        raise RuntimeError("BUGCROWD_HACKER_API_TOKEN ausente ou sem prefixo 'Token '")
    request = urllib.request.Request(
        API_BASE + "/v1/engagements",
        headers={"Accept": "application/json", "Authorization": token},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Bugcrowd respondeu HTTP {exc.code}") from None
    except urllib.error.URLError:
        raise RuntimeError("não foi possível conectar à Hacker API") from None
    result = []
    for item in payload.get("data", []):
        attrs = item.get("attributes") or {}
        result.append({
            "id": item.get("id"),
            "code": attrs.get("code"),
            "name": attrs.get("name"),
            "state": attrs.get("state") or attrs.get("status"),
        })
    return sorted(result, key=lambda row: str(row.get("code") or ""))


def sync_snapshot(code: str) -> dict:
    """Baixa escopo/brief/anúncios do código informado (grava snapshot versionado)."""
    from scope.bugcrowd_snapshot import sync_snapshot as _sync

    return _sync(code)
