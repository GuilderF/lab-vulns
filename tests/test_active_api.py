import base64

import pytest

from app import app, manager
from config import Config


def auth():
    if not Config.DASHBOARD_PASSWORD:
        pytest.skip("painel sem senha configurada")
    token = base64.b64encode(
        f"{Config.DASHBOARD_USER}:{Config.DASHBOARD_PASSWORD}".encode()
    ).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture()
def client():
    app.config.update(TESTING=True)
    return app.test_client()


def test_active_validate_requires_auth(client):
    response = client.post("/api/active/validate", json={"profile": "curl_get",
                                                         "target": "https://exemplo.com/"})
    assert response.status_code == 401


def test_active_validate_rejects_out_of_scope(client):
    response = client.post("/api/active/validate", headers=auth(),
                           json={"profile": "curl_get", "target": "https://support.exemplo.com/"})
    assert response.status_code == 400
    assert "escopo" in response.get_json()["error"]


def test_active_validate_previews_argv(client):
    response = client.post("/api/active/validate", headers=auth(),
                           json={"profile": "curl_get", "target": "https://exemplo.com/robots.txt"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["preview"][0] == "curl"
    assert "https://exemplo.com/robots.txt" in data["preview"]


def test_active_run_requires_confirm(client):
    response = client.post("/api/active/run", headers=auth(),
                           json={"profile": "curl_get", "target": "https://exemplo.com/"})
    assert response.status_code == 400
    assert "confirm" in response.get_json()["error"].lower()


def test_active_run_creates_task(client, monkeypatch):
    seen = {}

    def fake_submit(spec):
        seen["spec"] = spec
        return {"id": 999, "target": "active_run", "status": "queued",
                "text": "fake", "result": "", "actions": []}

    monkeypatch.setattr(manager, "submit_active", fake_submit)
    response = client.post("/api/active/run", headers=auth(),
                           json={"profile": "curl_get", "target": "https://exemplo.com/",
                                 "confirm": True})
    assert response.status_code == 201
    assert response.get_json()["id"] == 999
    assert seen["spec"]["confirm"] is True
