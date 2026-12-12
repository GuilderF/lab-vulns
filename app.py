"""VulnLab: painel web para orquestrar agentes de IA no Kali Linux."""
import hmac
import io
import threading
import time
import zipfile
from functools import wraps
import os
import re

from flask import (Flask, Response, abort, jsonify, render_template, request,
                   send_file, send_from_directory)
from flask_socketio import SocketIO

from agents import AgentManager
from agents import engagements as engagement_registry
from agents import reports
from agents.active_lane import preview_argv
from config import Config
from pathlib import Path
import json

app = Flask(__name__)
app.config.from_object(Config)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")
manager = AgentManager(socketio)


def _authorized():
    """HTTP Basic obrigatório. Falha fechada se a senha não estiver configurada."""
    if not Config.DASHBOARD_PASSWORD:
        return False
    auth = request.authorization
    if not auth or not auth.username or auth.password is None:
        return False
    user_ok = hmac.compare_digest(str(auth.username), str(Config.DASHBOARD_USER))
    pass_ok = hmac.compare_digest(str(auth.password), str(Config.DASHBOARD_PASSWORD))
    return user_ok and pass_ok


@app.after_request
def _security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.path.startswith("/api/") or request.path in ("/", "/reports"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def protected(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not _authorized():
            return Response("Autenticação necessária", 401,
                            {"WWW-Authenticate": 'Basic realm="VulnLab"'})
        return view(*args, **kwargs)
    return wrapper


@app.route("/")
@protected
def index():
    scopes = _load_scopes()
    active = next((s for s in scopes["scopes"] if s["id"] == scopes.get("active")), None)
    return render_template("index.html", agents=manager.agents.values(), active_scope=active)


@app.route("/api/state")
@protected
def state():
    return jsonify(manager.snapshot())


def _bugcrowd_code(scope):
    if not scope:
        return ""
    if scope.get("source_code"):
        return str(scope["source_code"]).strip().lower()
    if scope.get("id") == "programa autorizado":
        return "programa-autorizado"
    return str(scope.get("target") or "").strip().lower()


def _bugcrowd_snapshot_path(scope):
    code = _bugcrowd_code(scope)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
        return Path(__file__).parent / "scope" / "snapshots" / "bugcrowd" / "__invalid__" / "latest.json"
    return Path(__file__).parent / "scope" / "snapshots" / "bugcrowd" / code / "latest.json"


@app.route("/api/scope_status")
@protected
def scope_status():
    """Metadados do snapshot oficial; nunca altera a allowlist."""
    scopes = _load_scopes()
    active = next((s for s in scopes["scopes"] if s["id"] == scopes.get("active")), None)
    if not active or active.get("platform", "").lower() != "bugcrowd":
        return jsonify(available=False, source="Nenhum snapshot Bugcrowd para o engajamento ativo")
    path = _bugcrowd_snapshot_path(active)
    if not path.is_file():
        return jsonify(available=False, source="Bugcrowd Hacker API", engagement_code=_bugcrowd_code(active))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        scope = data["scope"]
        return jsonify(available=True, source="Bugcrowd Hacker API",
                       engagement_code=_bugcrowd_code(active),
                       checked_at=data.get("checked_at"),
                       published_at=scope.get("last_updated_at"),
                       in_scope_count=len(scope["in_scope"]),
                       out_of_scope_count=len(scope["out_of_scope"]))
    except (OSError, KeyError, ValueError, TypeError):
        return jsonify(available=False, source="Bugcrowd Hacker API",
                       engagement_code=_bugcrowd_code(active))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        scope = data["scope"]
        return jsonify(available=True, source="Bugcrowd Hacker API",
                       checked_at=data.get("checked_at"),
                       published_at=scope.get("last_updated_at"),
                       in_scope_count=len(scope["in_scope"]),
                       out_of_scope_count=len(scope["out_of_scope"]))
    except (OSError, KeyError, ValueError, TypeError):
        return jsonify(available=False, source="Bugcrowd Hacker API")


@app.route("/api/tasks", methods=["POST"])
@protected
def create_task():
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    target = (data.get("agent") or "reviewer").strip()
    if not text:
        return jsonify(error="Descreva a tarefa."), 400
    try:
        return jsonify(manager.submit(text, target)), 201
    except ValueError as exc:
        return jsonify(error=str(exc)), 403


@app.route("/api/tasks/<int:task_id>/approve", methods=["POST"])
@protected
def approve_guided_task(task_id):
    data = request.get_json(silent=True) or {}
    if data.get("confirm_local_review") is not True:
        return jsonify(error="Confirme expressamente a revisão dos arquivos locais."), 400
    if engagement_registry.active_code() != engagement_registry.DEFAULT_CODE:
        return jsonify(error="O pipeline documental é específico da programa autorizado (T8 pendente)."), 409
    try:
        return jsonify(manager.approve_guided(task_id))
    except (ValueError, RuntimeError, OSError) as exc:
        return jsonify(error=str(exc)), 409


@app.route("/api/tasks/<int:task_id>/decision", methods=["POST"])
@protected
def decide_guided_task(task_id):
    data = request.get_json(silent=True) or {}
    note = data.get("note") or ""
    if not isinstance(note, str):
        return jsonify(error="Nota inválida."), 400
    try:
        return jsonify(manager.decide_guided(task_id, data.get("decision"), note))
    except ValueError as exc:
        return jsonify(error=str(exc)), 409


@app.route("/api/tasks/<int:task_id>/approve-actions", methods=["POST"])
@protected
def approve_external_actions(task_id):
    data = request.get_json(silent=True) or {}
    if data.get("confirm_passive_collection") is not True:
        return jsonify(error="Confirme explicitamente a aprovação ação por ação."), 400
    try:
        task = manager.approve_external_actions(task_id, data.get("action_ids"), data.get("note"))
        return jsonify(task)
    except ValueError as exc:
        return jsonify(error=str(exc)), 409


@app.route("/api/tasks/<int:task_id>/execute-actions", methods=["POST"])
@protected
def execute_external_actions(task_id):
    """Executa somente a coleta passiva tipada já aprovada."""
    data = request.get_json(silent=True) or {}
    if data.get("confirm_execute") is not True:
        return jsonify(error="Confirme explicitamente a execução da coleta passiva aprovada."), 400
    try:
        return jsonify(manager.execute_external_actions(task_id))
    except ValueError as exc:
        return jsonify(error=str(exc)), 409




@app.route("/api/recon/state", methods=["GET"])
@protected
def recon_state():
    from agents.recon_state import get_state_summary, format_context_for_orchestrator
    return jsonify({
        "summary": get_state_summary(),
        "context": format_context_for_orchestrator(),
    })
# ─────────────────────────────────────────────────────────────────────────────


# ---------- relatórios ----------
def _report_path(filename):
    if "/" in filename or "\\" in filename or not filename.endswith(".md"):
        abort(404)
    path = reports.REPORTS_DIR / filename
    if not path.is_file():
        abort(404)
    return path


@app.route("/reports")
@protected
def reports_page():
    return render_template("reports.html", reports=reports.list_reports(),
                           severities=reports.SEVERITIES)


@app.route("/api/reports", methods=["GET"])
@protected
def reports_list():
    return jsonify(reports.list_reports())


@app.route("/api/reports", methods=["POST"])
@protected
def reports_create():
    data = request.get_json(silent=True) or request.form
    missing = [f for f in ("title", "asset", "weakness", "severity") if not (data.get(f) or "").strip()]
    if missing:
        return jsonify(error=f"Campos obrigatórios: {', '.join(missing)}"), 400
    files = [reports.save_upload(f) for f in request.files.getlist("attachments") if f.filename]
    try:
        name = reports.save_report(data.get("title"), data.get("asset"), data.get("weakness"),
                                   data.get("severity"), data.get("description"),
                                   data.get("impact"), files)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(reports.read_report(reports.REPORTS_DIR / name)), 201


@app.route("/reports/download/<filename>")
@protected
def report_download(filename):
    _report_path(filename)
    return send_from_directory(reports.REPORTS_DIR, filename, as_attachment=True,
                               mimetype="text/markdown")


@app.route("/reports/view/<filename>")
@protected
def report_view(filename):
    path = _report_path(filename)
    return Response(path.read_text(encoding="utf-8", errors="replace"),
                    mimetype="text/plain; charset=utf-8")


@app.route("/reports/bundle/<filename>")
@protected
def report_bundle(filename):
    path = _report_path(filename)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(path, path.name)
        for att in reports.read_report(path)["attachments"]:
            zf.write(reports.ATTACH_DIR / att, f"attachments/{att}")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=path.stem + ".zip")


@app.route("/reports/attachments/<filename>")
@protected
def report_attachment(filename):
    return send_from_directory(reports.ATTACH_DIR, filename, as_attachment=True)


@app.route("/health")
def health():
    return jsonify(status="ok")


@socketio.on("connect")
def on_connect(auth=None):
    if not _authorized():
        return False
    socketio.emit("snapshot", manager.snapshot(), to=request.sid)
    return None




# ── PLAY / STOP ──────────────────────────────────────────────────────────────────

@app.route("/api/lab_status", methods=["GET"])
@protected
def api_lab_status():
    return jsonify({"running": manager.is_running(), "operational_enabled": False})


@app.route("/api/active/validate", methods=["POST"])
@protected
def api_active_validate():
    """Valida uma ação da lane ativa sem executar (preview do argv real)."""
    body = request.get_json(silent=True) or {}
    try:
        action = manager.prepare_active(body)
    except (ValueError, RuntimeError) as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(action=action, preview=preview_argv(action))


@app.route("/api/active/run", methods=["POST"])
@protected
def api_active_run():
    """Executa a ação aprovada pelo clique do operador (confirm=true)."""
    body = request.get_json(silent=True) or {}
    if body.get("confirm") is not True:
        return jsonify(error="Confirmação explícita (confirm=true) é obrigatória."), 400
    try:
        task = manager.submit_active(body)
    except (ValueError, RuntimeError) as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(task), 201


@app.route("/api/play", methods=["POST"])
@protected
def api_play():
    """Execução externa aguarda validação de escopo e aprovação por tarefa."""
    return jsonify({"error": "Execução operacional suspensa até existir validação de escopo e aprovação por tarefa."}), 403


# ── SCOPE / ENGAGEMENT MANAGEMENT ───────────────────────────────────────────
import json as _json_scope
from datetime import datetime as _dt_scope

_SCOPES_FILE = __import__("pathlib").Path(__file__).parent / "scopes.json"


def _load_scopes():
    if _SCOPES_FILE.exists():
        try:
            return _json_scope.loads(_SCOPES_FILE.read_text())
        except Exception:
            pass
    return {"active": "default", "scopes": [{"id": "default", "name": "Geral", "description": "", "created": ""}]}


def _save_scopes(data):
    _SCOPES_FILE.write_text(_json_scope.dumps(data, indent=2, ensure_ascii=False))


@app.route("/api/scopes", methods=["GET"])
@protected
def api_scopes_list():
    data = _load_scopes()
    return jsonify(data)


@app.route("/api/scopes", methods=["POST"])
@protected
def api_scopes_create():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    data = _load_scopes()
    scope_id = re.sub(r"[^a-z0-9_-]", "_", name.lower())[:40]
    # garante id unico
    existing_ids = {s["id"] for s in data["scopes"]}
    base_id = scope_id
    counter = 2
    while scope_id in existing_ids:
        scope_id = base_id + "_" + str(counter)
        counter += 1
    new_scope = {
        "id": scope_id,
        "name": name,
        "description": str(body.get("description", "")),
        "platform": str(body.get("platform", "")),
        "target": str(body.get("target", "")),
        "source_code": str(body.get("source_code", "")).strip().lower(),
        "created": _dt_scope.now().strftime("%Y-%m-%d %H:%M")
    }
    data["scopes"].append(new_scope)
    _save_scopes(data)
    # Ativação nunca acontece na criação: exige snapshot e confirmação no
    # endpoint /api/engagements/<id>/activate.
    warning = None
    if body.get("activate") is True:
        warning = ("Engajamento criado, mas não ativado. Use "
                   "/api/engagements/<id>/activate (snapshot + confirmação).")
    return jsonify({"ok": True, "scope": new_scope, "active": data.get("active"),
                    "warning": warning})


@app.route("/api/scopes/active", methods=["GET"])
@protected
def api_scopes_get_active():
    data = _load_scopes()
    active_id = data.get("active", "default")
    scope = next((s for s in data["scopes"] if s["id"] == active_id), None)
    return jsonify({"active": active_id, "scope": scope})


@app.route("/api/scopes/active", methods=["POST"])
@protected
def api_scopes_set_active():
    body = request.get_json(silent=True) or {}
    scope_id = str(body.get("id", "")).strip()
    data = _load_scopes()
    if not any(s["id"] == scope_id for s in data["scopes"]):
        return jsonify({"error": "scope not found"}), 404
    failure = _activation_failure(scope_id)
    if failure is not None:
        return failure
    data["active"] = scope_id
    _save_scopes(data)
    return jsonify({"ok": True, "active": scope_id, "egress": _egress_state()})


@app.route("/api/scopes/<scope_id>/sync", methods=["POST"])
@protected
def api_scope_sync(scope_id):
    """Atualiza o snapshot oficial do engajamento escolhido, sem ativá-lo."""
    data = _load_scopes()
    scope = next((s for s in data["scopes"] if s["id"] == scope_id), None)
    if not scope:
        return jsonify(error="scope not found"), 404
    if scope.get("platform", "").strip().lower() != "bugcrowd":
        return jsonify(error="A sincronização oficial disponível é Bugcrowd."), 409
    code = _bugcrowd_code(scope)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
        return jsonify(error="Informe o código do programa Bugcrowd antes de sincronizar."), 400
    if manager.is_running():
        return jsonify(error="Aguarde as tarefas em andamento antes de atualizar o snapshot."), 409
    try:
        from scope.bugcrowd_snapshot import sync_snapshot
        result = sync_snapshot(code)
        scope["source_code"] = code
        scope["last_scope_sync"] = result["checked_at"]
        scope["snapshot_sha256"] = result["content_sha256"]
        _save_scopes(data)
        official = result["scope"]
        return jsonify(ok=True, scope_id=scope_id, engagement_code=code,
                       changed=result["changed"], checked_at=result["checked_at"],
                       content_sha256=result["content_sha256"],
                       in_scope_count=len(official["in_scope"]),
                       out_of_scope_count=len(official["out_of_scope"]),
                       active=data.get("active") == scope_id)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
        return jsonify(error=str(exc)), 502


@app.route("/api/scopes/<scope_id>", methods=["DELETE"])
@protected
def api_scopes_delete(scope_id):
    data = _load_scopes()
    if not any(s["id"] == scope_id for s in data["scopes"]):
        return jsonify({"error": "scope not found"}), 404
    if len(data["scopes"]) <= 1:
        return jsonify({"error": "nao e possivel remover o ultimo engajamento"}), 400
    data["scopes"] = [s for s in data["scopes"] if s["id"] != scope_id]
    if data.get("active") == scope_id:
        data["active"] = data["scopes"][0]["id"]
    _save_scopes(data)
    return jsonify({"ok": True, "active": data["active"]})


# ── MULTI-ENGAGEMENT (Bugcrowd) ─────────────────────────────────────────────
_EGRESS_MARKER = Path("/etc/vulnlab/active_engagement")
_EGRESS_COMMAND = "sudo bash scripts/egress_setup.sh"


def _egress_state():
    """Compara a allowlist em produção com o engajamento ativo."""
    try:
        code = _EGRESS_MARKER.read_text(encoding="utf-8").strip().lower() or None
    except OSError:
        code = None
    try:
        active = engagement_registry.active_code()
    except (KeyError, ValueError, OSError):
        active = ""
    return {"code": code, "active_code": active,
            "in_sync": bool(code and active and code == active),
            "command": _EGRESS_COMMAND}


def _activation_failure(scope_id):
    """None se a ativação é segura; (response, status) caso contrário."""
    try:
        scope = engagement_registry.get(scope_id)
    except KeyError:
        return jsonify(error="Engajamento não registrado."), 404
    code = str(scope.get("source_code") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
        return jsonify(error="Defina o código Bugcrowd do engajamento antes de ativar."), 400
    if not engagement_registry.snapshot_path(code).is_file():
        return jsonify(error=f"Snapshot ausente para {code}. Sincronize antes de ativar.",
                       code=code, needs_sync=True), 409
    if manager.is_running():
        return jsonify(error="Aguarde as tarefas em andamento antes de trocar o engajamento."), 409
    return None


@app.route("/api/engagements", methods=["GET"])
@protected
def api_engagements_list():
    try:
        active = engagement_registry.active_scope()
    except (KeyError, ValueError, OSError):
        active = None
    payload = {"active": active, "local": engagement_registry.scopes(),
               "egress": _egress_state()}
    if request.args.get("remote") in ("1", "true", "yes"):
        try:
            payload["remote"] = {"ok": True, "items": engagement_registry.list_remote()}
        except RuntimeError as exc:
            payload["remote"] = {"ok": False, "items": [], "error": str(exc)}
    return jsonify(payload)


@app.route("/api/engagements/register", methods=["POST"])
@protected
def api_engagements_register():
    body = request.get_json(silent=True) or {}
    code = str(body.get("code") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", code):
        return jsonify(error="Código Bugcrowd inválido."), 400
    scope_id = re.sub(r"[^a-z0-9_-]", "-",
                      str(body.get("id") or code).strip().lower())[:40].strip("-")
    if not scope_id:
        return jsonify(error="id inválido."), 400
    name = str(body.get("name") or code).strip()[:120]
    try:
        scope = engagement_registry.register(scope_id, code, name)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(ok=True, scope=scope), 201


@app.route("/api/engagements/<scope_id>/activate", methods=["POST"])
@protected
def api_engagements_activate(scope_id):
    body = request.get_json(silent=True) or {}
    if body.get("confirm") is not True:
        return jsonify(error="Confirmação explícita (confirm=true) é obrigatória."), 400
    failure = _activation_failure(scope_id)
    if failure is not None:
        return failure
    engagement_registry.activate(scope_id)
    egress = _egress_state()
    warning = None
    if not egress["in_sync"]:
        warning = (f"Allowlist do egress ainda aponta para {egress['code'] or 'nenhum programa'}. "
                   f"Rode: {_EGRESS_COMMAND}")
    return jsonify(ok=True, active=engagement_registry.active_scope(),
                   egress=egress, warning=warning)


# ── MODEL PRESETS ────────────────────────────────────────────────────────────
from pathlib import Path as _Path_presets
import json as _json_presets

_PRESETS_FILE = _Path_presets(__file__).parent / "presets.json"

_SLOT_NAMES = ["orchestrator", "executor", "auditor1", "auditor2", "auditor3"]


def _load_presets():
    if _PRESETS_FILE.exists():
        try:
            return _json_presets.loads(_PRESETS_FILE.read_text())
        except Exception:
            pass
    return {"active": None, "presets": []}


def _save_presets(data):
    _PRESETS_FILE.write_text(_json_presets.dumps(data, indent=2, ensure_ascii=False))


def _get_current_models():
    """
    Lê configuração ativa de modelos.
    Tenta: presets ativo → variáveis de ambiente → fallback vazio.
    """
    data = _load_presets()
    active_id = data.get("active")
    if active_id:
        preset = next((p for p in data["presets"] if p["id"] == active_id), None)
        if preset:
            return preset.get("models", {})
    # fallback: lê do ambiente
    models = {}
    for slot in _SLOT_NAMES:
        env_key = slot.upper() + "_MODEL"
        env_api = slot.upper() + "_API"
        m = os.environ.get(env_key, "")
        a = os.environ.get(env_api, "refuseless")
        if m:
            models[slot] = {"model": m, "api": a}
    return models


@app.route("/api/presets", methods=["GET"])
@protected
def api_presets_list():
    data = _load_presets()
    return jsonify(data)


@app.route("/api/presets/apply", methods=["POST"])
@protected
def api_presets_apply():
    body = request.get_json(silent=True) or {}
    preset_id = str(body.get("id", "")).strip()
    data = _load_presets()
    preset = next((p for p in data["presets"] if p["id"] == preset_id), None)
    if not preset:
        return jsonify({"error": "preset not found"}), 404
    data["active"] = preset_id
    _save_presets(data)
    # Propaga para variáveis de ambiente em tempo de execução (sem reiniciar)
    models = preset.get("models", {})
    for slot, cfg in models.items():
        os.environ[slot.upper() + "_MODEL"] = cfg.get("model", "")
        os.environ[slot.upper() + "_API"]   = cfg.get("api", "refuseless")
    return jsonify({"ok": True, "active": preset_id, "models": models})


@app.route("/api/presets/save", methods=["POST"])
@protected
def api_presets_save():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    # Pega modelos enviados no body OU lê o estado atual
    models = body.get("models") or _get_current_models()
    if not models:
        return jsonify({"error": "no model config found"}), 400
    data = _load_presets()
    preset_id = re.sub(r"[^a-z0-9_-]", "-", name.lower())[:40]
    # garante id único
    existing = {p["id"] for p in data["presets"]}
    base_id  = preset_id
    counter  = 2
    while preset_id in existing:
        preset_id = base_id + "-" + str(counter)
        counter  += 1
    new_preset = {
        "id":          preset_id,
        "name":        name,
        "description": str(body.get("description", "")),
        "models":      models
    }
    data["presets"].append(new_preset)
    data["active"] = preset_id
    _save_presets(data)
    return jsonify({"ok": True, "preset": new_preset, "active": preset_id})

if __name__ == "__main__":
    socketio.run(app, host=Config.HOST, port=Config.PORT, debug=Config.DEBUG,
                 allow_unsafe_werkzeug=True)
