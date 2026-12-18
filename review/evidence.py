"""Somente texto local de uma pasta vinculada a um único engajamento."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .domain import Problem, clean, digest

DEMO = {"D01": "O relatório foi revisado em dezembro.\nO documento contém duas seções.\nO parecer final foi aprovado.",
        "D02": "A equipe registrou a revisão em dezembro.\nO parecer final aguarda aprovação."}


def example_claims(role):
    """Exemplo determinístico para exercitar as diferentes relações do mapa."""
    statements = [
        dict(claim="A revisão ocorreu em dezembro.", doc="D01", start=1, end=1,
             quote=DEMO["D01"].splitlines()[0], status="sustentada")]
    if role == "auditor2_shadow":
        statements.append(dict(claim="O parecer final foi aprovado.", doc="D02", start=2, end=2,
                               quote=DEMO["D02"].splitlines()[1], status="contradita"))
    elif role == "reviewer":
        statements.append(dict(claim="O parecer final foi aprovado.", doc="D01", start=3, end=3,
                               quote=DEMO["D01"].splitlines()[2], status="sustentada"))
    else:
        statements.append(dict(claim="Há uma data de publicação definida.", doc="", quote="",
                               status="inconclusiva"))
    return json.dumps({"claims": statements})


LEGACY = ("SCOPE.md", "recon/vulns/review_exemplo/PIPELINE_REVIEW.md",
          "recon/nuclei/exposures_findings.txt", "recon/nuclei/all_findings.txt",
          "recon/nuclei/cve_takeover_findings.txt", "recon/nuclei/misconfiguration_findings.txt",
          "recon/nuclei/exposure_findings.txt", "recon/headers/cors_findings.txt",
          "recon/vulns/manual/options.txt", "recon/takeover/candidates.txt")


def read_registry(path):
    """A ausência de um registro válido nunca seleciona um engajamento de exemplo."""
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
        rows = registry["scopes"]
        if not isinstance(rows, list) or not all(
                isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"] for s in rows):
            raise ValueError()
        ids = {s["id"] for s in rows}
        if len(ids) != len(rows):
            raise ValueError()
        if registry.get("active") not in ids:
            registry["active"] = None
        return registry
    except (OSError, ValueError, KeyError, TypeError):
        return {"active": None, "scopes": []}


def current(root: Path):
    try:
        registry = read_registry(root / "scopes.json")
        rows = [s for s in registry["scopes"] if s["id"] == registry.get("active")]
        if len(rows) != 1 or not rows[0]["id"]:
            raise ValueError()
        item = rows[0]
        code = item["source_code"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
            raise ValueError()
        path = root / "scope" / "snapshots" / "bugcrowd" / code / "latest.json"
        if not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > 8_000_000:
            raise ValueError()
        raw = path.read_bytes()
        snapshot = json.loads(raw)
        if (snapshot["engagement"]["code"] != code or not snapshot["scope"]["in_scope"]
                or not isinstance(snapshot["scope"]["in_scope"], list)
                or not isinstance(snapshot["scope"]["out_of_scope"], list)):
            raise ValueError()
        return dict(name=clean(str(item.get("name") or code))[:100], code=code,
                    id=item["id"], snapshot=digest(raw))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        raise Problem("Selecione um engajamento com registro e snapshot correspondentes.",
                      "scope", 409) from None


def inventory(root, demo=False):
    if demo:
        source = {"id": "demo", "code": "demo", "name": "Demonstração", "snapshot": "local"}
        files = [(k + ".txt", v.encode()) for k, v in DEMO.items()]
    else:
        source = current(root)
        code = source["code"]
        folder = root / "data" / "engagements" / code / "evidence"
        if folder.resolve() != folder.absolute():
            raise Problem("Pasta de documentos inválida.", "scope", 409)
        if folder.is_dir():
            paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".txt", ".md"})
        elif code == "programa-autorizado":
            folder = Path.home() / "bugbounty" / "bugcrowd-programa-autorizado"
            paths = [folder / f for f in LEGACY if (folder / f).is_file()]
        else:
            paths = []
        if len(paths) > 100:
            raise Problem("Separe no máximo 100 documentos por revisão.")
        files = []
        total = 0
        for path in paths:
            if (not path.is_file() or path.is_symlink() or path.resolve() != path.absolute()
                    or not path.resolve().is_relative_to(folder.resolve())):
                raise Problem("Documento fora da pasta permitida.", "scope", 409)
            total += path.stat().st_size
            if total > 20_000_000:
                raise Problem("Os documentos excedem o limite de leitura local de 20 MB.")
            files.append((str(path.relative_to(folder)), path.read_bytes()))
    docs, manifest, remaining = {}, [], 40_000
    for idx, (name, raw) in enumerate(files, 1):
        key = f"D{idx:02}"
        text = clean(raw.decode("utf-8", errors="replace"))
        excerpt = text[:min(20_000, remaining)]
        if excerpt.strip():
            docs[key] = excerpt
            remaining -= len(excerpt)
        state = ("omitido" if key not in docs else
                 "parcial" if len(excerpt) < len(text) else "incluído")
        manifest.append(dict(id=key, name=clean(name), hash=digest(raw), state=state,
                             lines=len(excerpt.splitlines()), chars=len(excerpt), total=len(text),
                             reason=("sem texto" if not text.strip() else "limite de contexto")
                             if state != "incluído" else ""))
    if not docs:
        raise Problem("Não há documentos de texto disponíveis para este engajamento.",
                      "no_documents", 409)
    return source, manifest, docs
