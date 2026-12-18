"""Mapa documental e formatos de saída compartilham a mesma projeção pública."""
from __future__ import annotations

from datetime import datetime, timezone
import html
import json
import re

from .domain import DECISIONS, ROLES, Problem
from .tracking import TYPES

READY = {"awaiting_decision", "done", "simulated"}
FORMATS = {"pdf": "application/pdf", "json": "application/json", "md": "text/markdown", "txt": "text/plain"}
LABELS = {"conflict": "Divergência", "gap": "Evidência incompleta", "single": "Sem par independente",
          "match": "Pareceres coincidentes"}
SUPPORT = {"literal": "Transcrição literal", "review": "Citação localizada, conferir sentido",
           "missing": "Sem citação verificável"}
NOTICE = ("As citações indicam correspondência textual. Confira a interpretação no contexto. "
          "As comparações agrupam apenas afirmações com o mesmo texto, ignorando espaços repetidos.")


def evidence_map(task):
    groups = {}
    for role in ROLES:
        for claim in task["results"].get(role, ()):
            key = " ".join(claim["claim"].split())
            group = groups.setdefault(key, dict(id=f"A{len(groups)+1:02}", claim=claim["claim"], opinions=[]))
            located = bool(claim["verified"])
            group["opinions"].append(dict(
                role=role, classification=claim.get("model_status", claim["status"]),
                support=claim.get("support", "review") if located else "missing",
                doc=claim["doc"] if located else None, start=claim["start"] if located else None,
                end=claim["end"] if located else None, quote=claim["quote"] if located else ""))
    for group in groups.values():
        rows = [o for o in group["opinions"] if o["role"] != "consolidator"]
        pair = len({o["role"] for o in rows}) == 2
        positions = {o["classification"] if o["doc"] else "inconclusiva" for o in rows}
        group["missing"] = any(not o["doc"] for o in group["opinions"])
        if pair and len(positions) > 1:
            group["state"] = "conflict"
        elif group["missing"] or "inconclusiva" in positions:
            group["state"] = "gap"
        else:
            group["state"] = "match" if pair else "single"
    return list(groups.values())


def project(task):
    if task["status"] not in READY or task["target"] == "diagnostic":
        raise Problem("Esta revisão não tem um parecer disponível para exportação.", "not_ready", 409)
    decision = DECISIONS.get(task.get("decision"), "Aguardando decisão humana")
    if task["demo"]:
        decision = "Demonstração com dados fictícios"
    # Lista fechada de campos. Não inclui textos integrais, notas locais, nomes de arquivo,
    # credenciais, URLs de provedores, recibos de autorização ou identificadores de requisição.
    return dict(schema="vulnlab.review/1", id=task["id"], demo=task["demo"], status=task["status"],
                created=datetime.fromtimestamp(task["created"], timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
                mode=TYPES[task["target"]], project=task["source"]["name"], objective=task["text"],
                profile_version=task["version"], prompt_version=task["prompt_version"],
                decision=decision, confirmed=bool(task.get("evidence_confirmed")), notice=NOTICE,
                documents=[{k: d[k] for k in ("id", "state", "hash", "lines")} for d in task["manifest"]],
                statements=evidence_map(task))


def reference(opinion):
    if not opinion["doc"]:
        return SUPPORT["missing"]
    start, end = opinion["start"], opinion["end"]
    return f"{opinion['doc']} · " + (f"linha {start}" if start == end else f"linhas {start}-{end}")


def as_text(data, markdown=False):
    def safe(value):
        if not markdown:
            return str(value)
        # Sem HTML, imagens, links ou blocos introduzidos pelo conteúdo de terceiros.
        text = html.escape(" ".join(str(value).split()), quote=False)
        return re.sub(r"([\\\x60*{}\[\]()#+.!_|~:-])", r"\\\1", text)
    heading = "#" if markdown else ""
    sub = "## " if markdown else ""
    lines = [f"{heading} VulnLab · Revisão #{data['id']}".strip(), "",
             data["decision"], data["created"]+" · "+data["mode"],
             safe(data["project"])+f" · Perfil v{data['profile_version']} · "+safe(data["prompt_version"]),
             "Apoio confirmado pelo responsável." if data["confirmed"] else "Sem confirmação humana de apoio.",
             "", sub+"Objetivo", "", safe(data["objective"]), "", data["notice"], "", sub+"Documentos", ""]
    for doc in data["documents"]:
        lines.append(f"- {doc['id']} · {doc['state']} · {doc['lines']} linhas · SHA-256 {doc['hash']}")
    for item in data["statements"]:
        lines += ["", sub+item["id"]+" · "+LABELS[item["state"]], "", safe(item["claim"]), ""]
        for row in item["opinions"]:
            lines.append("- "+ROLES[row["role"]]+" · "+row["classification"]+" · "+reference(row))
            if row["quote"]:
                lines += ["", ("> " if markdown else "")+safe(row["quote"]), "", SUPPORT[row["support"]], ""]
    return ("\n".join(lines).strip()+"\n").encode("utf-8")


def export(task, kind):
    if kind not in FORMATS:
        raise Problem("Formato indisponível.", "not_found", 404)
    data = project(task)
    if kind == "json":
        return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    if kind == "pdf":
        from .pdf_report import render
        return render(data)
    return as_text(data, kind == "md")
