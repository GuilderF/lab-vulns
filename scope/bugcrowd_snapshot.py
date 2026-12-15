"""Snapshot read-only do brief e escopo programa-autorizado na Bugcrowd Hacker API.

Não altera a allowlist, o pipeline ou os alvos do laboratório.
Uso: .venv/bin/python scope/bugcrowd_snapshot.py
"""

import hashlib
import json
import os
import sys
import tempfile
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT_DIR = PROJECT_ROOT / "scope" / "snapshots" / "bugcrowd" / "programa-autorizado"
API_BASE = "https://hacker-api.bugcrowd.com"
ENGAGEMENT_CODE = "programa-autorizado"
MAX_RESPONSE_BYTES = 5_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        return None


def fetch_json(opener, path, token):
    if not path.startswith("/v1/engagements"):
        raise ValueError("Caminho da API não permitido")
    request = Request(
        API_BASE + path,
        headers={"Accept": "application/json", "Authorization": token},
        method="GET",
    )
    try:
        with opener.open(request, timeout=20) as response:
            if response.status != 200:
                raise RuntimeError(f"Bugcrowd retornou HTTP {response.status}")
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        if exc.code == 429:
            raise RuntimeError("Limite da API Bugcrowd atingido; tente mais tarde") from None
        raise RuntimeError(f"Bugcrowd retornou HTTP {exc.code}") from None
    except URLError:
        raise RuntimeError("Não foi possível conectar à Hacker API Bugcrowd") from None
    if len(data) > MAX_RESPONSE_BYTES:
        raise RuntimeError("Resposta da API excede o limite de tamanho")
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        raise RuntimeError("A API não retornou JSON válido") from None


def atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _safe_code(value):
    code = str(value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
        raise ValueError("Código de engagement inválido")
    return code


def sync_snapshot(engagement_code=ENGAGEMENT_CODE, snapshot_dir=None):
    """Baixa escopo, brief e anúncios de um engagement Bugcrowd específico.

    A função é somente leitura na API e grava um snapshot local versionado. Ela
    não altera allowlists nem seleciona o engajamento ativo.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    engagement_code = _safe_code(engagement_code)
    snapshot_dir = Path(snapshot_dir) if snapshot_dir else (
        PROJECT_ROOT / "scope" / "snapshots" / "bugcrowd" / engagement_code
    )
    token = (os.getenv("BUGCROWD_HACKER_API_TOKEN") or "").strip()
    if not token.startswith("Token ") or not token[6:].strip():
        raise RuntimeError("Configure BUGCROWD_HACKER_API_TOKEN com o prefixo 'Token '")

    opener = build_opener(NoRedirect())
    listing = fetch_json(opener, "/v1/engagements", token)
    engagements = listing.get("data")
    if not isinstance(engagements, list):
        raise RuntimeError("Lista de engagements inválida")
    matches = [item for item in engagements
               if (item.get("attributes") or {}).get("code") == engagement_code]
    if len(matches) != 1:
        raise RuntimeError("programa-autorizado não aparece uma única vez entre os engagements acessíveis")

    engagement = matches[0]
    engagement_id = str(UUID(engagement["id"]))
    prefix = f"/v1/engagements/{engagement_id}"
    scope = fetch_json(opener, prefix + "/scope", token)
    brief = fetch_json(opener, prefix + "/brief", token)
    announcements = fetch_json(opener, prefix + "/announcements", token)
    if scope.get("engagement_id") != engagement_id or brief.get("engagement_id") != engagement_id:
        raise RuntimeError("IDs do escopo e do brief não conferem com o engagement")
    if not isinstance(scope.get("in_scope"), list) or not isinstance(scope.get("out_of_scope"), list):
        raise RuntimeError("Escopo sem listas válidas de alvos")
    if not isinstance(announcements.get("data"), list):
        raise RuntimeError("Lista de anúncios inválida")

    content = {
        "engagement": {"id": engagement_id, "code": engagement_code,
                       "name": (engagement.get("attributes") or {}).get("name")},
        "scope": scope,
        "brief": brief,
        "announcements": announcements,
    }
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {"source": API_BASE, "checked_at": checked_at,
              "content_sha256": digest, **content}

    snapshot_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(snapshot_dir, 0o700)
    latest = snapshot_dir / "latest.json"
    if latest.exists():
        previous = json.loads(latest.read_text(encoding="utf-8"))
        if previous.get("content_sha256") == digest:
            return {"changed": False, "path": str(latest), "content_sha256": digest,
                    "checked_at": checked_at, "scope": scope}

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshot = snapshot_dir / f"{timestamp}-{digest[:12]}.json"
    atomic_json(snapshot, record)
    atomic_json(latest, record)
    return {"changed": True, "path": str(latest), "content_sha256": digest,
            "checked_at": checked_at, "scope": scope}


def main():
    result = sync_snapshot(os.getenv("BUGCROWD_ENGAGEMENT_CODE", ENGAGEMENT_CODE))
    if result["changed"]:
        print(f"Snapshot salvo: {result['path']}")
    else:
        print("Escopo e brief sem mudanças desde o último snapshot.")
    scope = result["scope"]
    print(f"Alvos no escopo: {len(scope['in_scope'])}; fora do escopo: {len(scope['out_of_scope'])}.")
    print("A allowlist do pipeline não foi alterada.")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
        print(f"Falha no snapshot: {exc}", file=sys.stderr)
        sys.exit(1)
