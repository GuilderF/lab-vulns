"""API autenticada e interface de revisão documental."""
from __future__ import annotations

import hmac
import secrets
import sqlite3
from pathlib import Path

from flask import Blueprint, Flask, Response, g, jsonify, render_template, request

from .domain import Problem
from . import reporting, tracking
from .service import Reviews


def install(app, authorized, root, *, service=None, demo_only=False, integrated=False):
    service = service or Reviews(Path(root).resolve())
    app.extensions["reviews"] = service
    bp = Blueprint("reviews", __name__, template_folder="templates",
                   static_folder="static", static_url_path="/review-assets")

    @bp.before_request
    def secure():
        g.request_id = secrets.token_hex(8)
        if not authorized():
            raise Problem("Autenticação necessária.", "unauthorized", 401)
        if request.method == "POST":
            if (request.headers.get("Sec-Fetch-Site") == "cross-site" or
                    request.headers.get("Origin", request.host_url.rstrip("/")) != request.host_url.rstrip("/")):
                raise Problem("Origem não autorizada.", "origin", 403)
            if (request.content_length or 0) > 32_768:
                raise Problem("Pedido acima de 32 KB.", "size", 413)
            if not request.is_json or not isinstance(request.get_json(silent=True), dict):
                raise Problem("Envie um objeto JSON.")

    @bp.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = g.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'; connect-src 'self'")
        return response

    @bp.errorhandler(Problem)
    def problem(exc):
        response = jsonify(code=exc.code, error=str(exc), request_id=g.request_id)
        if exc.status == 401:
            response.headers["WWW-Authenticate"] = 'Basic realm="VulnLab"'
        return response, exc.status

    @bp.errorhandler(sqlite3.Error)
    @bp.errorhandler(OSError)
    def storage_error(exc):
        return problem(Problem("Dados locais indisponíveis. Confira a configuração.", "storage", 503))

    @bp.get("/")
    def home():
        return render_template("review_console.html", demo_only=demo_only, integrated=integrated)

    @bp.get("/api/reviews/overview")
    def overview():
        return jsonify(service.overview(dashboard=True, compact=request.args.get("compact")=="1"))

    @bp.get("/api/reviews/history")
    def history():
        with service.store.session() as db:
            return jsonify(tracking.listing(db, request.args))

    @bp.route("/api/reviews/privacy", methods=["GET", "POST"])
    def privacy():
        if request.method == "POST":
            if demo_only:
                raise Problem("A demonstração usa dados temporários.", "demo_only", 403)
            return jsonify(service.privacy(request.get_json()))
        return jsonify(service.privacy())

    @bp.get("/api/reviews/usage")
    def usage():
        with service.store.session() as db:
            return jsonify(tracking.usage(db, request.args.get("project", ""), request.args.get("month")))

    @bp.post("/api/reviews/limits")
    def limits():
        if demo_only:
            raise Problem("A demonstração não altera limites reais.", "demo_only", 403)
        return jsonify(service.policy(request.get_json()))

    @bp.get("/api/reviews/events")
    def events():
        raw = request.headers.get("Last-Event-ID") or request.args.get("after", "0")
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
            raise Problem("Cursor de eventos inválido.")
        return Response(service.store.changes(int(raw)), mimetype="text/event-stream",
                        headers={"X-Accel-Buffering": "no"})

    @bp.get("/api/reviews/comparison")
    def comparison():
        return jsonify(service.comparison(matched=request.args.get("matched")=="1"))

    @bp.get("/api/presets")
    def profiles():
        return jsonify(service.profiles())

    @bp.post("/api/presets/save")
    def save_profile():
        return jsonify(service.save_profile(request.get_json())), 201

    @bp.post("/api/presets/apply")
    def apply_profile():
        if demo_only:
            raise Problem("A demonstração não ativa provedores reais.", "demo_only", 403)
        return jsonify(service.apply_profile(request.get_json()))

    @bp.post("/api/tasks")
    def create():
        data = request.get_json()
        if demo_only and data.get("demo") is not True:
            raise Problem("Esta instância aceita somente demonstrações.", "demo_only", 403)
        task, created = service.create(data, request.headers.get("Idempotency-Key"))
        return jsonify(task), 201 if created else 200, {"Location": f"/api/tasks/{task['id']}"}

    @bp.get("/api/tasks/<int:key>")
    def detail(key):
        return jsonify(service.get(key))

    @bp.get("/api/tasks/<int:key>/export/<kind>")
    def export_review(key, kind):
        task = service.get(key)
        content = reporting.export(task, kind)
        suffix = "-demonstracao" if task["demo"] else ""
        filename = f"revisao-{key}{suffix}.{kind}"
        return Response(content, mimetype=reporting.FORMATS[kind],
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @bp.post("/api/tasks/<int:key>/approve")
    def approve(key):
        if demo_only and not service.get(key)["demo"]:
            raise Problem("Envio externo indisponível.", "demo_only", 403)
        return jsonify(service.approve(key, request.get_json())), 202

    @bp.post("/api/tasks/<int:key>/cancel")
    def cancel(key):
        return jsonify(service.change(key, request.get_json(), cancel=True))

    @bp.post("/api/tasks/<int:key>/decision")
    def decision(key):
        return jsonify(service.change(key, request.get_json()))

    app.register_blueprint(bp)
    return service


def create_app(root, username, password, *, demo_only=False, service=None):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 32_768

    def authorized():
        auth = request.authorization
        return bool(username and password and auth and auth.type == "basic" and
                    hmac.compare_digest((auth.username or "").encode(), username.encode()) and
                    hmac.compare_digest((auth.password or "").encode(), password.encode()))

    install(app, authorized, root, demo_only=demo_only, service=service)
    return app
