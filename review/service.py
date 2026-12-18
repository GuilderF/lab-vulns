"""Casos de uso do painel. Uma fila local, sem compartilhamento com agentes operacionais."""
from __future__ import annotations

import hmac
import json
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import privacy, reporting, tracking
from .domain import (DECISIONS, MODES, PROVIDERS, ROLES, Problem, clean, compare_opinions,
                     destination, digest, field, local_only, needs_audit, validate_claims, validate_models)
from .evidence import current, example_claims, inventory
from .providers import DEADLINE, MAX_ATTEMPTS, MAX_OUTPUT, PROMPT_VERSION, consult, transport
from .store import Store


def bindings(profile, mode, demo, diagnostic_role=None):
    return {role: {**profile["models"][role],
                   "url": "Demonstração local" if demo else
                   destination(profile["models"][role]["provider"])[0]}
            for role in MODES[mode] if not diagnostic_role or role == diagnostic_role}


def material(root, mode, demo):
    if mode == "diagnostic":
        _, manifest, docs = inventory(root, demo=True)
        return current(root), manifest, docs
    return inventory(root, demo)


def signature(task):
    return digest({key: task[key] for key in (
        "id", "source", "text", "demo", "target", "manifest", "models", "version",
        "budget", "prompt_version", "documents")})


class Reviews:
    def __init__(self, root, post=transport, pool=None):
        self.root = root
        self.store = Store(root / "data" / "reviews")
        self.post = post
        self.pool = pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="documental")

    def profiles(self):
        with self.store.session() as db:
            rows = self.store.profiles(db)
        return {"active": next(r["id"] for r in rows if r["active"]), "presets": rows,
                "providers": list(PROVIDERS), "roles": ROLES, "local_only": local_only()}

    def privacy(self, data=None):
        with self.store.session() as db:
            if data is not None:
                return privacy.configure(db, current(self.root), data, self.store)
            try:
                source = current(self.root)
            except Problem:
                source = None
            return dict(encrypted=bool(self.store.vault.cipher), local_only=local_only(), source=source,
                        policy=privacy.settings(db, source["code"]) if source else None)

    def save_profile(self, data):
        name = field(data.get("name"), 60, "Nome")
        models = validate_models(data.get("models"))
        with self.store.session() as db:
            if db.execute("SELECT 1 FROM profiles WHERE name=? COLLATE NOCASE", (name,)).fetchone():
                raise Problem("Já existe um perfil com este nome.", "conflict", 409)
            key = db.execute("INSERT INTO profiles(name,models,active) VALUES(?,?,0)",
                             (name, json.dumps(models))).lastrowid
        return dict(ok=True, id=str(key), name=name, models=models)

    def apply_profile(self, data):
        with self.store.session() as db:
            profile = next((r for r in self.store.profiles(db) if r["id"] == data.get("id")), None)
            if not profile:
                raise Problem("Perfil não encontrado.", "not_found", 404)
            validate_models(profile["models"])
            bindings(profile, "guided_review", False)
            db.execute("UPDATE profiles SET active=(id=?)", (int(profile["id"]),))
            tracking.event(db, None, "profile")
        return dict(ok=True, active=profile["id"], models=profile["models"])

    def overview(self, *, dashboard=False, compact=False):
        with self.store.session() as db:
            tasks = tracking.listing(db, {"size": 6 if compact else 100})["tasks"]
            extra = tracking.overview(db) if dashboard else {}
            if dashboard:
                totals = tracking.usage(db)
                extra["month"] = {k: totals[k] for k in ("usd", "unknown", "period", "attempts")}
                extra["profile"] = str(db.execute("SELECT id FROM profiles WHERE active=1").fetchone()[0])
        try:
            source = current(self.root)
        except Problem:
            source = None
        return dict(tasks=tasks, source=source, **extra)

    def policy(self, data):
        source = current(self.root)
        if source["code"] != data.get("project") or source["snapshot"] != data.get("snapshot"):
            raise Problem("O projeto ativo mudou. Atualize o painel.", "changed", 409)
        with self.store.session() as db:
            return tracking.set_limits(db, source["code"], data)

    def busy(self):
        with self.store.session() as db:
            return bool(db.execute("SELECT 1 FROM reviews WHERE status IN ('queued','running')").fetchone())

    def comparison(self, matched=False):
        """Agregados de revisões reais, sem texto, separados por versão e tipo."""
        groups, cohorts = {}, {}
        with self.store.session() as db:
            rows = db.execute("SELECT body FROM reviews WHERE status IN ('awaiting_decision','done','error') ORDER BY id")
            for row, in rows:
                task = self.store.vault.decode(row)
                if task["demo"] or task["target"] == "diagnostic" or "approved_at" not in task:
                    continue
                cohort = None
                if matched:
                    fingerprint = digest([task["source"], task["manifest"], task["prompt_version"], task["text"]])
                    cohort = cohorts.setdefault(fingerprint, task["id"])
                key = (task["version"], task["target"], cohort)
                group = groups.setdefault(key, dict(version=key[0], target=key[1], count=0, errors=0,
                                                   cohort=cohort, attempts=0, usd=0, times=[], verified=0,
                                                   claims=0, disagreements=0, compared=0))
                group["count"] += 1
                for metric in task["metrics"]:
                    group["attempts"] += metric["attempts"]
                    if metric["usd"] is None:
                        group["usd"] = None
                    elif group["usd"] is not None:
                        group["usd"] += metric["usd"]
                if task["status"] == "error":
                    group["errors"] += 1
                    group["usd"] = None
                    continue
                group["times"].append(max(0, task.get("completed_at",task["updated"])-task["approved_at"]))
                if task.get("agreement"):
                    group["compared"] += 1
                    group["disagreements"] += bool(task["agreement"]["divergences"])
                for claims in task["results"].values():
                    group["claims"] += len(claims)
                    group["verified"] += sum(c["verified"] for c in claims)
        for group in groups.values():
            times = sorted(group.pop("times"))
            group["p95"] = round(times[math.ceil(len(times)*.95)-1], 2) if times else None
        if matched:
            sizes = Counter(g["cohort"] for g in groups.values())
            return sorted((g for g in groups.values() if sizes[g["cohort"]] > 1),
                          key=lambda g: g["cohort"])
        return list(groups.values())

    def get(self, key):
        with self.store.session() as db:
            task = self.store.get(db, key)
            return self.present(db, task)

    @staticmethod
    def present(db, task):
        task["events"] = tracking.timeline(db, task["id"])
        if task["status"] in reporting.READY:
            task["evidence_map"] = reporting.evidence_map(task)
        return task

    def create(self, data, idem):
        mode = data.get("agent", "guided_review")
        demo = data.get("demo", False)
        if not isinstance(mode, str) or mode not in MODES or type(demo) is not bool:
            raise Problem("Modo de revisão inválido.")
        diagnostic_role = None
        if mode == "diagnostic":
            diagnostic_role = data.get("test_role")
            if (demo or not isinstance(diagnostic_role, str) or diagnostic_role not in ROLES
                    or data.get("confirm_test") is not True):
                raise Problem("Confirme o teste de conexão com dados fictícios.")
            text = "Confira se a revisão do relatório ocorreu em dezembro."
        else:
            text = clean(field(data.get("text"), 3000, "Objetivo"))
        if data.get("confirm_local_review") is not True:
            raise Problem("Autorize a leitura local antes de continuar.")
        idem = field(idem, 120, "Idempotency-Key")
        fingerprint = digest(data)
        with self.store.session() as db:
            previous = db.execute("SELECT fingerprint,body FROM reviews WHERE idem=?", (idem,)).fetchone()
            if previous:
                if previous[0] != fingerprint:
                    raise Problem("A chave de envio já identifica outro pedido.", "conflict", 409)
                saved = self.store.vault.decode(previous[1])
                return self.present(db, saved), False
            profile = next(r for r in self.store.profiles(db) if r["active"])
            if data.get("version") != profile["id"]:
                raise Problem("O perfil mudou. Atualize a tela.", "changed", 409)
            models = bindings(profile, mode, demo, diagnostic_role)
            source, manifest, docs = material(self.root, mode, demo)
            if not demo and source["snapshot"] != data.get("snapshot"):
                raise Problem("Engajamento ou escopo alterado. Confira novamente.", "changed", 409)
            policy = tracking.limits(db, source["code"]) if not demo else tracking.DEFAULT_LIMITS
            if not demo and policy["calls"] < (1 if mode == "conditional" else len(models)):
                raise Problem("O limite de chamadas é menor que as etapas deste modo.", "budget", 409)
            key = db.execute("INSERT INTO reviews(idem,fingerprint) VALUES(?,?)", (idem, fingerprint)).lastrowid
            now = time.time()
            task = dict(id=key, target=mode, demo=demo, status="awaiting_approval", stage="preview",
                        text=text, created=now, updated=now, version=profile["id"], profile=profile["name"],
                        models=models, source=source, manifest=manifest, documents=docs, metrics=[],
                        results={}, prompt_version=PROMPT_VERSION,
                        budget={"seconds": DEADLINE, "attempts": MAX_ATTEMPTS,
                                "output": MAX_OUTPUT, "stages": len(models), "limits": policy})
            task["approval_id"] = signature(task)
            self.store.save(db, task)
        return self.get(key), True

    def verify(self, task):
        if task["prompt_version"] != PROMPT_VERSION or signature(task) != task["approval_id"]:
            raise Problem("Revisão alterada. Faça uma nova conferência.", "changed", 409)
        if task["demo"]:
            return
        source, manifest, docs = material(self.root, task["target"], False)
        if source != task["source"] or docs != task["documents"] or manifest != task["manifest"]:
            raise Problem("Escopo ou documentos alterados. Crie uma nova revisão.", "changed", 409)
        for spec in task["models"].values():
            if destination(spec["provider"])[0] != spec["url"]:
                raise Problem("Destino alterado. Confirme uma nova revisão.", "changed", 409)

    def approve(self, key, data):
        with self.store.session() as db:
            task = self.store.get(db, key)
            token = data.get("approval_id")
            if (task["status"] != "awaiting_approval" or not isinstance(token, str)
                    or not token.isascii() or not hmac.compare_digest(token, task["approval_id"])):
                raise Problem("A confirmação não corresponde à prévia pendente.", "conflict", 409)
            if data.get("confirm_demo" if task["demo"] else "confirm_send") is not True:
                raise Problem("Confirme explicitamente o modo e o destino.")
            self.verify(task)
            task.update(status="queued", stage="queued", approved_at=time.time(), updated=time.time())
            self.store.save(db, task)
        self.pool.submit(self.run, key)
        return self.get(key)

    def change(self, key, data, cancel=False):
        with self.store.session() as db:
            task = self.store.get(db, key)
            if task["status"] != ("awaiting_approval" if cancel else "awaiting_decision"):
                raise Problem("A tarefa não aguarda esta ação.", "conflict", 409)
            if cancel:
                task.update(status="cancelled", stage="cancelled")
            else:
                decision = data.get("decision")
                note = data.get("note", "")
                if (not isinstance(decision, str) or decision not in DECISIONS
                        or not isinstance(note, str) or len(note) > 2000):
                    raise Problem("Informe uma decisão válida e uma nota de até 2.000 caracteres.")
                confirmed = data.get("confirm_evidence") is True
                if decision == "reportar":
                    if not confirmed or not any(c["verified"] for rows in task["results"].values() for c in rows):
                        raise Problem("Para preparar o relatório, confira e confirme o apoio das citações.",
                                      "evidence", 409)
                task.update(decision=decision, note=clean(note), status="done", stage="done",
                            evidence_confirmed=decision == "reportar" and confirmed)
            task.update(updated=time.time())
            task.pop("documents", None)
            self.store.save(db, task)
        return self.get(key)

    def update(self, task):
        task["updated"] = time.time()
        with self.store.session() as db:
            self.store.save(db, task)

    def run(self, key):
        with self.store.session() as db:
            task = self.store.get(db, key)
        if task["status"] != "queued":
            return
        deadline = time.monotonic() + DEADLINE - max(0, time.time() - task["approved_at"])
        try:
            for role, spec in task["models"].items():
                if task["target"] == "conditional" and role == "auditor2_shadow" and not needs_audit(task):
                    with self.store.session() as db:
                        tracking.event(db, key, "skipped", role)
                    continue
                task.update(status="running", stage=role)
                self.update(task)
                start = time.monotonic()
                entry = dict(role=role, provider=spec["provider"], requested=spec["model"],
                             attempts=0, served="", input=None, output=None, usd=None)
                try:
                    if task["demo"]:
                        claims = validate_claims(example_claims(role), task["documents"])
                    else:
                        content = {"objective": task["text"], "documents": task["documents"]}
                        if role == "consolidator":
                            content["opinions"] = task["results"]
                        def before(params, attempt):
                            with self.store.session() as db:
                                tracking.reserve(db, task, entry, params, attempt)
                        claims = consult(role, spec, content, entry, deadline,
                                         lambda: self.verify(task), self.post, before)
                    task["results"][role] = claims
                    task["agreement"] = compare_opinions(task["results"])
                finally:
                    entry["ms"] = round(1000*(time.monotonic()-start))
                    task["metrics"].append(entry)
                    succeeded = role in task["results"]
                    task["updated"] = time.time()
                    with self.store.session() as db:
                        tracking.record_usage(db, task, entry, "ok" if succeeded else "error")
                        tracking.event(db, key, "completed" if succeeded else "failed", role)
                        self.store.save(db, task)
            final = "checked" if task["target"] == "diagnostic" else "awaiting_decision"
            task.update(status="simulated" if task["demo"] else final, stage="complete",
                        completed_at=time.time())
        except Problem as exc:
            task.update(status="error", code=exc.code, message=str(exc))
        except Exception:
            task.update(status="error", code="internal", message="Revisão interrompida. Confira a configuração.")
        finally:
            task.pop("documents", None)
            self.update(task)
