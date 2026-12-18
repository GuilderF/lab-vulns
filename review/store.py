"""Armazenamento local de versões de perfil e tarefas. Um processo por painel."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .domain import Problem, initial_models
from . import privacy, tracking


class Store:
    def __init__(self, folder):
        self.path = Path(folder) / "reviews.sqlite3"
        self.lock = threading.RLock()
        self.initialized = False
        self.changed = threading.Condition(self.lock)
        self.vault = None

    @contextmanager
    def session(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            db = sqlite3.connect(self.path, timeout=5)
            try:
                db.execute("PRAGMA secure_delete=ON")
                if not self.initialized:
                    db.executescript("""
                    CREATE TABLE IF NOT EXISTS profiles(
                        id INTEGER PRIMARY KEY, name TEXT UNIQUE, models TEXT, active INTEGER);
                    CREATE TABLE IF NOT EXISTS reviews(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, idem TEXT UNIQUE, fingerprint TEXT,
                        body TEXT, status TEXT);
                    """ + tracking.SCHEMA + privacy.SCHEMA)
                    db.execute("BEGIN IMMEDIATE")
                    self.vault = privacy.Vault(db)
                    tracking.migrate(db, self.vault.decode)
                    if not db.execute("SELECT 1 FROM profiles").fetchone():
                        db.execute("INSERT INTO profiles VALUES(1,?,?,1)",
                                   ("Documental", json.dumps(initial_models())))
                    for key, raw in db.execute(
                            "SELECT id,body FROM reviews WHERE status IN ('queued','running')").fetchall():
                        task = self.vault.decode(raw)
                        task.update(status="error", code="interrupted", updated=time.time(),
                                    message="O painel reiniciou. Confira o histórico antes de repetir.")
                        task.pop("documents", None)
                        db.execute("UPDATE review_usage SET state='error' WHERE review_id=? AND state='pending'", (key,))
                        self.save(db, task)
                    db.commit()
                    self.initialized = True
                before = db.total_changes
                db.execute("BEGIN IMMEDIATE")
                privacy.cleanup(db, self)
                if db.total_changes > before:
                    db.commit()
                    self.changed.notify_all()
                    db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
                if db.total_changes > before:
                    self.changed.notify_all()
            finally:
                db.close()

    @staticmethod
    def profiles(db):
        return [dict(id=str(i), name=name, models=json.loads(raw), active=bool(active))
                for i, name, raw, active in db.execute(
                    "SELECT id,name,models,active FROM profiles ORDER BY id")]

    def get(self, db, key):
        row = db.execute("SELECT body FROM reviews WHERE id=?", (key,)).fetchone()
        if not row:
            raise Problem("Revisão não encontrada.", "not_found", 404)
        task = self.vault.decode(row[0])
        if task["id"] != key:
            raise Problem("O registro não corresponde à revisão solicitada.", "data_integrity", 503)
        return task

    def save(self, db, task):
        last = db.execute("SELECT r.status,i.stage FROM reviews r LEFT JOIN review_index i "
                          "ON r.id=i.id WHERE r.id=?", (task["id"],)).fetchone()
        if last != (task["status"], task.get("stage")):
            tracking.event(db, task["id"], task["status"], task.get("stage", ""),
                           task.get("decision") or task.get("code", ""), task["updated"])
        tracking.index_task(db, task)
        db.execute("UPDATE reviews SET body=?,status=? WHERE id=?",
                   (self.vault.encode(task), task["status"], task["id"]))

    def changes(self, after):
        """Evento de invalidação. Reconectar sempre lê o cursor persistido no SQLite."""
        yield "retry: 2500\n: conectado\n\n"
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            with self.changed:
                with self.session() as db:
                    latest = tracking.cursor(db)
                if latest == after:
                    self.changed.wait(timeout=15)
                    with self.session() as db:
                        latest = tracking.cursor(db)
            # Não manter transação nem bloqueio durante o envio.
            if latest != after:
                after = latest
                yield f"id: {latest}\nevent: change\ndata: {latest}\n\n"
            else:
                yield ": ativo\n\n"
