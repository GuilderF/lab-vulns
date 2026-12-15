import io
import json
from pathlib import Path

import pytest

from agents import engagements
from agents.scope_rules import load_scope_rules


def snapshot(hosts, out=None):
    return {
        "engagement": {"code": "x"},
        "checked_at": "2026-12-11T00:00:00Z",
        "scope": {
            "in_scope": [{"type": "website", "value": host} for host in hosts],
            "out_of_scope": [{"type": "website", "value": host} for host in (out or [])],
        },
    }


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr(engagements, "REGISTRY", tmp_path / "scopes.json")
    monkeypatch.setattr(engagements, "SNAPSHOT_ROOT", tmp_path / "snapshots")
    monkeypatch.setattr(engagements, "ENGAGEMENT_DATA", tmp_path / "data")
    return tmp_path


def test_register_activate_and_resolve(registry):
    engagements.register("foo", "foo-og", "Foo Program")
    engagements.register("bar", "bar-og", "Bar Program")
    assert engagements.code_of("foo") == "foo-og"

    engagements.activate("bar")
    assert engagements.active_code() == "bar-og"
    assert engagements.snapshot_path().parts[-2:] == ("bar-og", "latest.json")

    with pytest.raises(KeyError):
        engagements.activate("nao-existe")


def test_unknown_scope_raises(registry):
    with pytest.raises(KeyError):
        engagements.get("nao-existe")


def test_scope_rules_use_code_snapshot(registry):
    code = "bar-og"
    path = registry / "snapshots" / code / "latest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(snapshot(["bar.example.com"])), encoding="utf-8")

    engagements.register("bar", code)
    engagements.activate("bar")

    rules = load_scope_rules(code=code)
    assert "bar.example.com" in rules.hosts()
    # o default segue o engajamento ativo, não a programa-autorizado
    default_rules = load_scope_rules()
    assert default_rules.hosts() == rules.hosts()


def test_list_remote_parses_payload(registry, monkeypatch):
    monkeypatch.setenv("BUGCROWD_HACKER_API_TOKEN", "Token abc")

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    payload = {"data": [
        {"id": "1", "attributes": {"code": "b-og", "name": "B", "state": "in_progress"}},
        {"id": "2", "attributes": {"code": "a-og", "name": "A", "state": "in_progress"}},
    ]}
    from scope import bugcrowd_snapshot
    class Opener:
        def open(self, request, **kwargs):
            response = Response(json.dumps(payload).encode())
            response.status = 200
            return response
    monkeypatch.setattr(bugcrowd_snapshot, "build_opener", lambda *args: Opener())
    rows = engagements.list_remote()
    assert [row["code"] for row in rows] == ["a-og", "b-og"]


def test_list_remote_requires_token(registry, monkeypatch):
    monkeypatch.delenv("BUGCROWD_HACKER_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="ausente"):
        engagements.list_remote()
