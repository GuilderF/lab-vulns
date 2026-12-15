"""Armazenamento local de versões de perfil e tarefas. Um processo por painel."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from .domain import Problem, initial_models


class Store:
    def __init__(self, folder):
        self.path = Path(folder) / "reviews.sqlite3"
        self.lock = threading.RLock()
        self.initialized = False

    @contextmanager
    def session(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            db = sqlite3.connect(self.path, timeout=5)
            try:
                if not self.initialized:
                    db.executescript("""
                    CREATE TABLE IF NOT EXISTS profiles(
                        id INTEGER PRIMARY KEY, name TEXT UNIQUE, models TEXT, active INTEGER);
                    CREATE TABLE IF NOT EXISTS reviews(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, idem TEXT UNIQUE, fingerprint TEXT,
                        body TEXT, status TEXT);
                    """)
                    if not db.execute("SELECT 1 FROM profiles").fetchone():
                        db.execute("INSERT INTO profiles VALUES(1,?,?,1)",
                                   ("Documental", json.dumps(initial_models())))
                    for key, raw in db.execute(
                            "SELECT id,body FROM reviews WHERE status IN ('queued','running')").fetchall():
                        task = json.loads(raw)
                        task.update(status="error", code="interrupted",
                                    message="O painel reiniciou. Confira o histórico antes de repetir.")
                        self.save(db, task)
                    db.commit()
                    self.initialized = True
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
            finally:
                db.close()

    @staticmethod
    def profiles(db):
        return [dict(id=str(i), name=name, models=json.loads(raw), active=bool(active))
                for i, name, raw, active in db.execute(
                    "SELECT id,name,models,active FROM profiles ORDER BY id")]

    @staticmethod
    def get(db, key):
        row = db.execute("SELECT body FROM reviews WHERE id=?", (key,)).fetchone()
        if not row:
            raise Problem("Revisão não encontrada.", "not_found", 404)
        return json.loads(row[0])

    @staticmethod
    def save(db, task):
        db.execute("UPDATE reviews SET body=?,status=? WHERE id=?",
                   (json.dumps(task, ensure_ascii=False), task["status"], task["id"]))
