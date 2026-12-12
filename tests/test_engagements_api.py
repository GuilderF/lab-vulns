import base64
import json

import pytest

from agents import engagements


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import app as app_module

    monkeypatch.setattr(engagements, "REGISTRY", tmp_path / "scopes.json")
    monkeypatch.setattr(engagements, "SNAPSHOT_ROOT", tmp_path / "snapshots")
    monkeypatch.setattr(engagements, "ENGAGEMENT_DATA", tmp_path / "data")
    monkeypatch.setattr(app_module, "_EGRESS_MARKER", tmp_path / "active_engagement")
    monkeypatch.setattr(app_module.manager, "is_running", lambda: False)
    monkeypatch.setattr(app_module.Config, "DASHBOARD_USER", "tester")
    monkeypatch.setattr(app_module.Config, "DASHBOARD_PASSWORD", "secret")
    monkeypatch.setenv("BUGCROWD_HACKER_API_TOKEN", "")
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as test_client:
        yield test_client


def auth():
    token = base64.b64encode(b"tester:secret").decode()
    return {"Authorization": "Basic " + token}


def json_auth():
    headers = auth()
    headers["Content-Type"] = "application/json"
    return headers


def make_snapshot(tmp_path, code):
    path = tmp_path / "snapshots" / code / "latest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scope": {"in_scope": [], "out_of_scope": []}}), encoding="utf-8")


def test_requires_auth(client):
    assert client.get("/api/engagements").status_code == 401


def test_lists_local_and_egress(client):
    response = client.get("/api/engagements", headers=auth())
    assert response.status_code == 200
    body = response.get_json()
    assert body["active"]["source_code"] == "programa-autorizado"
    assert [scope["id"] for scope in body["local"]] == ["programa-autorizado"]
    assert body["egress"]["in_sync"] is False
    assert "egress_setup.sh" in body["egress"]["command"]


def test_register_validates_code(client):
    bad = client.post("/api/engagements/register", headers=json_auth(),
                      json={"code": "../etc"})
    assert bad.status_code == 400

    good = client.post("/api/engagements/register", headers=json_auth(),
                       json={"code": "foo-og", "name": "Foo Program"})
    assert good.status_code == 201
    assert good.get_json()["scope"]["source_code"] == "foo-og"


def test_activate_without_snapshot_is_blocked(client):
    client.post("/api/engagements/register", headers=json_auth(),
                json={"code": "foo-og", "name": "Foo"})
    response = client.post("/api/engagements/foo-og/activate", headers=json_auth(),
                           json={"confirm": True})
    assert response.status_code == 409
    body = response.get_json()
    assert body["needs_sync"] is True
    assert engagements.active_code() == "programa-autorizado"


def test_activate_requires_confirm(client):
    client.post("/api/engagements/register", headers=json_auth(),
                json={"code": "foo-og", "name": "Foo"})
    response = client.post("/api/engagements/foo-og/activate", headers=json_auth(), json={})
    assert response.status_code == 400


def test_activate_with_snapshot_warns_about_egress(client, tmp_path):
    client.post("/api/engagements/register", headers=json_auth(),
                json={"code": "foo-og", "name": "Foo"})
    make_snapshot(tmp_path, "foo-og")
    (tmp_path / "active_engagement").write_text("programa-autorizado\n", encoding="utf-8")

    response = client.post("/api/engagements/foo-og/activate", headers=json_auth(),
                           json={"confirm": True})
    assert response.status_code == 200
    body = response.get_json()
    assert body["active"]["source_code"] == "foo-og"
    assert body["egress"]["in_sync"] is False
    assert "egress_setup.sh" in body["warning"]
    assert engagements.active_code() == "foo-og"

    (tmp_path / "active_engagement").write_text("foo-og\n", encoding="utf-8")
    listing = client.get("/api/engagements", headers=auth()).get_json()
    assert listing["egress"]["in_sync"] is True


def test_unknown_scope_is_404(client):
    response = client.post("/api/engagements/nope/activate", headers=json_auth(),
                           json={"confirm": True})
    assert response.status_code == 404
