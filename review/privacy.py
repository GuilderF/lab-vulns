"""Proteção opcional dos textos e descarte programado por projeto."""
from __future__ import annotations

import hmac
import json
import os
import time

from cryptography.fernet import Fernet, InvalidToken

from . import tracking
from .domain import Problem, digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_vault(id INTEGER PRIMARY KEY, marker BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS review_retention(
    project TEXT PRIMARY KEY, closed_days INTEGER, preview_days INTEGER);
"""
MARKER = b"VulnLab/review/v1"
CLOSED = ("done", "error", "cancelled", "checked")
FIELDS = ("closed_days", "preview_days")


class Vault:
    """Cifra somente o corpo da revisão. Índices e contabilidade continuam consultáveis."""

    def __init__(self, db):
        key = os.getenv("REVIEW_DATA_KEY", "").strip()
        self.cipher = None
        row = db.execute("SELECT marker FROM review_vault WHERE id=1").fetchone()
        if not key and not row:
            return
        try:
            self.cipher = Fernet(key.encode("ascii"))
            if row:
                if self.cipher.decrypt(row[0]) != MARKER:
                    raise InvalidToken()
                return
        except (ValueError, InvalidToken, TypeError):
            raise Problem("Chave de dados ausente ou inválida. Confira REVIEW_DATA_KEY no servidor.",
                          "data_key", 503) from None
        # Uma transação. Não deixa o marcador ativo se a migração de algum corpo falhar.
        db.execute("INSERT INTO review_vault VALUES(1,?)", (self.cipher.encrypt(MARKER),))
        for key_id, raw in db.execute("SELECT id,body FROM reviews WHERE body IS NOT NULL ORDER BY id"):
            if not isinstance(raw, str):
                raise Problem("Corpo protegido sem marcador. Confira o backup.", "data_key", 503)
            db.execute("UPDATE reviews SET body=? WHERE id=?", (self.encode(json.loads(raw)), key_id))

    def encode(self, task):
        raw = json.dumps(task, ensure_ascii=False)
        return self.cipher.encrypt(raw.encode("utf-8")) if self.cipher else raw

    def decode(self, raw):
        try:
            if self.cipher:
                if not isinstance(raw, bytes):
                    raise InvalidToken()
                raw = self.cipher.decrypt(raw)
            return json.loads(raw)
        except (ValueError, InvalidToken, TypeError):
            raise Problem("Não foi possível verificar os dados da revisão.", "data_integrity", 503) from None


def settings(db, project):
    row = db.execute("SELECT closed_days,preview_days FROM review_retention WHERE project=?",
                     (project,)).fetchone()
    return dict(zip(FIELDS, row or (None, None)))


def candidates(db, project, rule, now):
    for field, states in (("closed_days", CLOSED), ("preview_days", ("awaiting_approval",))):
        if rule[field] is None:
            continue
        marks = ",".join("?" for _ in states)
        rows = db.execute(f"""SELECT i.id, r.status FROM review_index i JOIN reviews r ON r.id=i.id
            WHERE i.project=? AND i.demo=0 AND i.updated>0 AND i.updated<=?
            AND r.status IN ({marks}) ORDER BY i.id""",
            (project, now - rule[field] * 86400, *states))
        yield from rows


def configure(db, source, data, store):
    """Exige nova conferência caso a lista de registros ou a política tenha mudado."""
    project = source["code"]
    if project != data.get("project") or source["snapshot"] != data.get("snapshot"):
        raise Problem("O projeto ou o escopo mudou. Refaça a conferência.", "changed", 409)
    rule = {}
    for key in FIELDS:
        value = data.get(key)
        if key not in data or (value is not None and (type(value) is not int or not 1 <= value <= 3650)):
            raise Problem("Use de 1 a 3.650 dias inteiros ou deixe o prazo em branco.")
        rule[key] = value
    now = time.time()
    affected = list(candidates(db, project, rule, now))
    token = digest([source, settings(db, project), rule, affected])
    if data.get("confirm") is not True:
        return {"confirmation": token, "count": len(affected), **rule}
    if not hmac.compare_digest(token.encode(), str(data.get("confirmation", "")).encode()):
        raise Problem("A lista ou o prazo mudou. Confira novamente.", "changed", 409)
    db.execute("INSERT OR REPLACE INTO review_retention VALUES(?,?,?)",
               (project, rule["closed_days"], rule["preview_days"]))
    tracking.event(db, None, "privacy")
    expire(db, store, affected, now)
    return {"ok": True, "count": len(affected), **rule}


def expire(db, store, affected, now):
    for key, status in affected:
        old = store.get(db, key)
        # Mantém somente metadados, chave de idempotência, histórico de eventos e consumo.
        if old["status"] != status or old.get("demo") or status not in (*CLOSED, "awaiting_approval"):
            continue
        brief = {k: old[k] for k in ("id", "created", "demo", "target", "source", "version")}
        brief.update(status="expired", stage="expired", updated=now, profile="Conteúdo removido",
                     manifest=[], metrics=[], results={}, text="")
        store.save(db, brief)


def cleanup(db, store):
    now = time.time()
    for project, closed, preview in db.execute(
            "SELECT project,closed_days,preview_days FROM review_retention"):
        rule = {"closed_days": closed, "preview_days": preview}
        expire(db, store, list(candidates(db, project, rule, now)), now)
