import hashlib
import http.server
import json
import shutil
import ssl
import subprocess
import threading
from pathlib import Path

import pytest

from agents.external_gate import HostRateLimiter, execute_passive_actions
from agents.scope_rules import ScopeEntry, ScopeRules

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl ausente")


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/redir":
            self._send(302, b"", {"Location": "/final"})
        elif self.path == "/out":
            self._send(302, b"", {"Location": "https://evil.example/x"})
        elif self.path.startswith("/final"):
            self._send(200, b"final-body", {"X-Test": "1"})
        elif self.path == "/big":
            self._send(200, b"x" * 250_000)
        else:
            self._send(200, b"hello-body", {"X-Body": "yes"})

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        self._send(201, b"created")

    def log_message(self, *args):
        pass


@pytest.fixture()
def server(tmp_path: Path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key),
         "-out", str(cert), "-days", "1", "-nodes", "-subj", "/CN=127.0.0.1"],
        check=True, capture_output=True,
    )
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cert), str(key))
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_address[1], tmp_path
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture()
def client_ctx():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # somente no teste local
    return ctx


def rules_for(host="127.0.0.1"):
    rules = ScopeRules()
    rules.allowed_hosts[host] = ScopeEntry(host, "exact", "list")
    return rules


def test_get_evidence_complete(server, client_ctx, tmp_path):
    port, _ = server
    out = tmp_path / "ev"
    results = execute_passive_actions(
        [{"id": "a1", "method": "GET", "url": f"https://127.0.0.1:{port}/hello"}],
        rules_for(), out, ssl_context=client_ctx, limiter=HostRateLimiter(0), timeout=5,
    )
    rec = results[0]
    assert rec["status"] == 200
    assert rec["error"] is None
    assert rec["connected_ip"] == "127.0.0.1"
    assert rec["resolved_ips"] == ["127.0.0.1"]
    assert rec["body_bytes"] == len(b"hello-body")
    assert rec["body_sha256"] == hashlib.sha256(b"hello-body").hexdigest()
    assert len(rec["tls"]["cert_sha256"]) == 64
    assert rec["timestamp_utc"].endswith("Z")
    assert rec["elapsed_ms"] >= 0
    assert (out / "a1.body").read_bytes() == b"hello-body"
    stored = json.loads((out / "a1.json").read_text())
    assert stored["request_headers"]["user-agent"]
    assert "body" not in stored


def test_head_has_no_body(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "HEAD", "url": f"https://127.0.0.1:{port}/hello"}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
    )
    assert results[0]["status"] == 200
    assert results[0]["body_bytes"] == 0


def test_post_body_len(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "POST", "url": f"https://127.0.0.1:{port}/login",
          "headers": {"content-type": "application/json"}, "body": '{"u":"x"}'}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
    )
    assert results[0]["status"] == 201
    assert results[0]["action"]["body_len"] == 9


def test_redirect_followed(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "GET", "url": f"https://127.0.0.1:{port}/redir"}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
    )
    rec = results[0]
    assert rec["status"] == 200
    assert rec["body_bytes"] == len(b"final-body")
    assert len(rec["redirect_chain"]) == 1
    assert rec["redirect_chain"][0]["location"] == "/final"


def test_redirect_to_out_of_scope_blocked(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "GET", "url": f"https://127.0.0.1:{port}/out"}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
    )
    rec = results[0]
    assert "redirect bloqueado" in (rec["error"] or "")
    assert len(rec["redirect_chain"]) == 1
    assert rec["status"] == 302


def test_redirect_disabled(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "GET", "url": f"https://127.0.0.1:{port}/redir"}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
        follow_redirects=False,
    )
    rec = results[0]
    assert rec["status"] == 302
    assert "não seguido" in (rec["error"] or "")


def test_response_truncated(server, client_ctx, tmp_path):
    port, _ = server
    results = execute_passive_actions(
        [{"id": "a1", "method": "GET", "url": f"https://127.0.0.1:{port}/big"}],
        rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
    )
    assert results[0]["truncated"] is True
    assert results[0]["body_bytes"] == 200_000


def test_out_of_scope_action_rejected(server, client_ctx, tmp_path):
    with pytest.raises(ValueError, match="escopo"):
        execute_passive_actions(
            [{"id": "a1", "method": "GET", "url": "https://evil.example/x"}],
            rules_for(), tmp_path / "ev", ssl_context=client_ctx, limiter=HostRateLimiter(0),
        )
