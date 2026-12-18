"""Índice de consulta, eventos e consumo. Não copia os textos para os índices."""
from __future__ import annotations

import datetime as dt
import json
import re
import time

from .domain import MODES, Problem
from .providers import MAX_OUTPUT, estimate

STATES = ("awaiting_decision", "awaiting_approval", "queued", "running",
          "done", "simulated", "error", "cancelled", "checked", "expired")
GROUPS = {"pending": STATES[:2], "active": STATES[2:4],
          "reports": ("done", "simulated", "awaiting_decision")}
TYPES = {"guided_review": "Revisão guiada", "review_pipeline": "Revisão completa",
         "conditional": "Revisão condicional", "reviewer": "Revisor individual",
         "auditor2_shadow": "Auditoria documental", "diagnostic": "Teste de conexão"}
DEFAULT_LIMITS = {"calls": 6, "review_usd": None, "month_usd": None}
SCHEMA = """
CREATE TABLE IF NOT EXISTS review_index(
    id INTEGER PRIMARY KEY, project TEXT, name TEXT, target TEXT, demo INTEGER,
    created REAL, updated REAL, stage TEXT, search TEXT);
CREATE INDEX IF NOT EXISTS reviews_state ON reviews(status,id);
CREATE INDEX IF NOT EXISTS review_project ON review_index(project,id);
CREATE INDEX IF NOT EXISTS review_activity ON review_index(updated);
CREATE TABLE IF NOT EXISTS review_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, at REAL,
    kind TEXT, stage TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS event_history ON review_events(review_id,id);
CREATE TABLE IF NOT EXISTS review_usage(
    review_id INTEGER, role TEXT, project TEXT, month TEXT, provider TEXT, model TEXT,
    attempts INTEGER, input INTEGER, output INTEGER, usd REAL, ms INTEGER, state TEXT,
    claims INTEGER, located INTEGER, PRIMARY KEY(review_id,role));
CREATE INDEX IF NOT EXISTS usage_period ON review_usage(project,month);
CREATE TABLE IF NOT EXISTS review_limits(project TEXT PRIMARY KEY, body TEXT);
"""


def month(stamp=None):
    return dt.datetime.fromtimestamp(time.time() if stamp is None else stamp, dt.timezone.utc).strftime("%Y-%m")


def index_task(db, t):
    source = t.get("source", {})
    name = source.get("name", "")
    label = TYPES.get(t.get("target"), "")
    db.execute("""INSERT OR REPLACE INTO review_index VALUES (?,?,?,?,?,?,?,?,?)""",
               (t["id"], source.get("code", ""), name, t.get("target"), bool(t.get("demo")),
                t.get("created", 0), t.get("updated", 0), t.get("stage"),
                f"#{t['id']} {label} {name}".casefold()))


def event(db, key, kind, stage="", detail="", at=None):
    db.execute("INSERT INTO review_events(review_id,at,kind,stage,detail) VALUES(?,?,?,?,?)",
               (key, time.time() if at is None else at, kind, stage, detail))


def cursor(db):
    return db.execute("SELECT COALESCE(MAX(id),0) FROM review_events").fetchone()[0]


def timeline(db, key):
    return [dict(id=i, at=at, kind=kind, stage=stage, detail=detail)
            for i, at, kind, stage, detail in db.execute(
                "SELECT id,at,kind,stage,detail FROM review_events WHERE review_id=? ORDER BY id", (key,))]


def record_usage(db, task, entry, state):
    if task.get("demo") or not entry.get("attempts"):
        return
    rows = task.get("results", {}).get(entry["role"], [])
    db.execute("""INSERT OR REPLACE INTO review_usage VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (task["id"], entry["role"], task["source"]["code"],
                entry.get("month") or month(task["approved_at"]),
                entry["provider"], entry.get("served") or entry["requested"],
                entry["attempts"], entry.get("input"), entry.get("output"),
                0.0 if entry["provider"] == "local" else entry.get("usd"),
                entry.get("ms"), state, len(rows), sum(c["verified"] for c in rows)))


def migrate(db, decode):
    # Importação idempotente das revisões 1.x. Não inventa eventos intermediários.
    for raw, in db.execute("""SELECT body FROM reviews r LEFT JOIN review_index i ON r.id=i.id
                            WHERE i.id IS NULL AND r.body IS NOT NULL""").fetchall():
        task = decode(raw)
        index_task(db, task)
        event(db, task["id"], "legacy", task.get("stage", ""), task["status"], task.get("updated", 0))
        for m in task.get("metrics", []):
            record_usage(db, task, m, "ok" if m["role"] in task.get("results", {}) else "error")


def listing(db, args, *, recent=False):
    try:
        page = int(args.get("page", 1))
        size = int(args.get("size", 20))
        if not 1 <= page <= 10**9 or not 1 <= size <= 100:
            raise ValueError()
    except (TypeError, ValueError):
        raise Problem("Página ou tamanho inválido.") from None
    status, target = args.get("status", ""), args.get("target", "")
    project, q = args.get("project", ""), args.get("q", "").strip().casefold()
    if ((status and status not in STATES and status not in GROUPS)
            or (target and target not in MODES) or len(q) > 100 or len(project) > 80):
        raise Problem("Filtro de histórico inválido.")
    filters, values = [], []
    if status:
        states = GROUPS.get(status, (status,))
        filters.append("r.status IN (" + ",".join("?" for _ in states) + ")")
        values.extend(states)
    if project:
        filters.append("i.demo=1" if project == ":demo" else "i.demo=0")
        if project == ":demo":
            project = ""
    for value, column in ((target, "i.target"), (project, "i.project")):
        if value:
            filters.append(column + "=?")
            values.append(value)
    if q:
        if re.fullmatch(r"#?[0-9]{1,18}", q):
            filters.append("r.id=?")
            values.append(int(q.lstrip("#")))
        else:
            filters.append("instr(i.search,?)>0")
            values.append(q)
    query = " FROM reviews r JOIN review_index i ON i.id=r.id"
    if filters:
        query += " WHERE " + " AND ".join(filters)
    total = db.execute("SELECT count(*)" + query, values).fetchone()[0]
    order = "i.updated DESC, r.id DESC" if recent else "r.id DESC"
    rows = db.execute("""SELECT r.id,r.status,i.target,i.created,i.updated,i.demo,i.stage,i.name,i.project"""
                      + query + " ORDER BY " + order + " LIMIT ? OFFSET ?", [*values, size, (page-1)*size])
    return dict(total=total, page=page, size=size, tasks=[
        dict(id=i, status=s, target=t, created=c, updated=u, demo=bool(d), stage=stage, name=n, project=p)
        for i, s, t, c, u, d, stage, n, p in rows])


def overview(db):
    counts = dict(db.execute("SELECT status,COUNT(*) FROM reviews GROUP BY status"))
    projects = [dict(code=p, name=n) for p, n, _ in db.execute(
        "SELECT project,name,MAX(id) FROM review_index WHERE demo=0 GROUP BY project ORDER BY name")]
    today = dt.datetime.now(dt.timezone.utc).date()
    days = [(today - dt.timedelta(days=i)).isoformat() for i in reversed(range(7))]
    histogram = dict(db.execute("""SELECT date(created,'unixepoch'), count(*) FROM review_index
        WHERE created>=unixepoch(?) GROUP BY 1""", (days[0],)))
    return dict(total=sum(counts.values()), counts=counts, projects=projects,
                pending=sum(counts.get(k, 0) for k in GROUPS["pending"]),
                active=sum(counts.get(k, 0) for k in GROUPS["active"]),
                days=[dict(date=day, count=histogram.get(day, 0)) for day in days],
                cursor=cursor(db), recent=listing(db, {"size": 6}, recent=True)["tasks"])


def limits(db, project):
    row = db.execute("SELECT body FROM review_limits WHERE project=?", (project,)).fetchone()
    return json.loads(row[0]) if row else dict(DEFAULT_LIMITS)


def set_limits(db, project, data):
    calls = data.get("calls")
    if type(calls) is not int or not 1 <= calls <= 6:
        raise Problem("Escolha de 1 a 6 chamadas por revisão.")
    policy = dict(calls=calls)
    for key in ("review_usd", "month_usd"):
        if key not in data:
            raise Problem("Informe os dois limites em USD ou use nulo.")
        val = data[key]
        if val is not None and (type(val) not in (int, float) or not 0 < val <= 1_000_000
                                or round(val, 4) != val):
            raise Problem("Use valores positivos em USD com até quatro casas decimais.")
        policy[key] = val
    db.execute("INSERT OR REPLACE INTO review_limits VALUES(?,?)", (project, json.dumps(policy)))
    event(db, None, "limits")
    return policy


def usage(db, project="", period=None):
    period = period or month()
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period) or len(project) > 80:
        raise Problem("Período ou projeto inválido.")
    rows = db.execute("""SELECT provider,model,SUM(attempts),SUM(input),SUM(output),
                      SUM(usd),SUM(usd IS NULL),AVG(ms),SUM(state='error'),SUM(claims),
                      SUM(located),COUNT(*),SUM(state='pending'),SUM(input IS NULL)
                      FROM review_usage WHERE month=? AND (?='' OR project=?)
                      GROUP BY provider,model ORDER BY SUM(attempts) DESC, provider,model""",
                      (period, project, project))
    models = [dict(provider=p, model=m, attempts=a, input=i, output=o, usd=cost,
                   unknown=unknown, ms=round(ms) if ms is not None else None,
                   errors=e, claims=c, located=l, stages=s, pending=w, missing_tokens=missing)
              for p, m, a, i, o, cost, unknown, ms, e, c, l, s, w, missing in rows]
    return dict(period=period, project=project, models=models,
                usd=sum(m["usd"] or 0 for m in models),
                unknown=sum(m["unknown"] for m in models),
                attempts=sum(m["attempts"] for m in models),
                limits=limits(db, project) if project else None)


def reserve(db, task, entry, params, attempt):
    """Uma fila por painel. Registra a tentativa antes do transporte, inclusive se o processo cair."""
    project = task["source"]["code"]
    pinned = task["budget"]["limits"]
    current = limits(db, project)
    used_calls = sum(item["attempts"] for item in task["metrics"]) + attempt
    if used_calls > min(current["calls"], pinned["calls"]):
        raise Problem("Limite de chamadas atingido. Confira o consumo.", "budget", 409)
    entry["month"] = month()
    # Aproximação deliberadamente conservadora, sem enviar o conteúdo para contar tokens.
    size = len(json.dumps(params, ensure_ascii=False).encode("utf-8")) + 256
    price = estimate(entry["provider"] + "/" + entry["requested"], {"input": size, "output": MAX_OUTPUT})
    for key, clause, args in (
            ("review_usd", "review_id=?", [task["id"]]),
            ("month_usd", "project=? AND month=?", [project, entry["month"]])):
        caps = [policy[key] for policy in (pinned, current) if policy[key] is not None]
        if not caps or entry["provider"] == "local":
            continue
        # Uma repetição só é admitida depois de um 429 sem resultado.
        spent, missing = db.execute("SELECT SUM(usd),SUM(usd IS NULL) FROM review_usage WHERE "
                                    + clause + " AND NOT (review_id=? AND role=?)",
                                    [*args, task["id"], entry["role"]]).fetchone()
        if price is None or missing:
            raise Problem("Preço ou consumo indisponível. O limite em USD impede o envio.", "budget_unknown", 409)
        if (spent or 0) + price > min(caps):
            raise Problem("Orçamento estimado insuficiente para a próxima chamada.", "budget", 409)
    record_usage(db, task, {**entry, "attempts": attempt}, "pending")
    event(db, task["id"], "attempt", entry["role"], str(attempt))
