import json
from pathlib import Path

import pytest

from agents.external_gate import parse_plan, validate_actions
from agents.scope_rules import load_scope_rules

SNAPSHOT = {
    "engagement": {"code": "programa-autorizado"},
    "checked_at": "2026-12-11T15:33:20Z",
    "scope": {
        "in_scope": [
            {"type": "website", "value": "EXEMPLO.COM"},
            {"type": "website", "value": "console.EXEMPLO.COM"},
        ],
        "out_of_scope": [
            {"type": "website", "value": "EXEMPLO.COM/community"},
            {"type": "website", "value": "support.EXEMPLO.COM"},
        ],
    },
}


@pytest.fixture()
def rules(tmp_path: Path):
    snapshot = tmp_path / "latest.json"
    snapshot.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
    return load_scope_rules(snapshot, tmp_path / "manual.txt")


def test_valid_action_with_query(rules):
    out = validate_actions([{"id": "a1", "method": "GET",
                             "url": "https://EXEMPLO.COM/search?q=test&x=1",
                             "reason": "busca refletida"}], rules)
    assert out[0]["method"] == "GET"
    assert out[0]["target"] == "EXEMPLO.COM"
    assert out[0]["approval"] == "pending"


def test_backwards_compatible_kind(rules):
    out = validate_actions([{"id": "a1", "kind": "http_head", "url": "https://EXEMPLO.COM/"}], rules)
    assert out[0]["method"] == "HEAD"


def test_rejects_more_than_limit(rules):
    actions = [{"id": f"a{i}", "method": "GET", "url": "https://EXEMPLO.COM/"} for i in range(1, 14)]
    with pytest.raises(ValueError, match="limite"):
        validate_actions(actions, rules)


def test_rejects_bad_method(rules):
    with pytest.raises(ValueError, match="método"):
        validate_actions([{"id": "a1", "method": "TRACE", "url": "https://EXEMPLO.COM/"}], rules)


def test_rejects_http(rules):
    with pytest.raises(ValueError, match="https"):
        validate_actions([{"id": "a1", "method": "GET", "url": "http://EXEMPLO.COM/"}], rules)


def test_rejects_out_of_scope_host(rules):
    with pytest.raises(ValueError, match="escopo"):
        validate_actions([{"id": "a1", "method": "GET", "url": "https://support.EXEMPLO.COM/"}], rules)


def test_rejects_denied_path(rules):
    with pytest.raises(ValueError, match="caminho"):
        validate_actions([{"id": "a1", "method": "GET",
                           "url": "https://EXEMPLO.COM/community"}], rules)


def test_rejects_fragment(rules):
    with pytest.raises(ValueError, match="fragmento"):
        validate_actions([{"id": "a1", "method": "GET",
                           "url": "https://EXEMPLO.COM/#x"}], rules)


def test_rejects_bad_id(rules):
    with pytest.raises(ValueError, match="Identificador"):
        validate_actions([{"id": "b1", "method": "GET", "url": "https://EXEMPLO.COM/"}], rules)


def test_rejects_duplicate_id(rules):
    with pytest.raises(ValueError, match="Identificador"):
        validate_actions([
            {"id": "a1", "method": "GET", "url": "https://EXEMPLO.COM/"},
            {"id": "a1", "method": "GET", "url": "https://console.EXEMPLO.COM/"},
        ], rules)


def test_rejects_credentials_header(rules):
    with pytest.raises(ValueError, match="header proibido"):
        validate_actions([{"id": "a1", "method": "GET", "url": "https://EXEMPLO.COM/",
                           "headers": {"Authorization": "Bearer x"}}], rules)


def test_rejects_unknown_header(rules):
    with pytest.raises(ValueError, match="não permitido"):
        validate_actions([{"id": "a1", "method": "GET", "url": "https://EXEMPLO.COM/",
                           "headers": {"X-Evil": "1"}}], rules)


def test_rejects_header_crlf(rules):
    with pytest.raises(ValueError, match="valor inválido"):
        validate_actions([{"id": "a1", "method": "GET", "url": "https://EXEMPLO.COM/",
                           "headers": {"accept": "a\r\nInjected: 1"}}], rules)


def test_rejects_body_on_get(rules):
    with pytest.raises(ValueError, match="corpo"):
        validate_actions([{"id": "a1", "method": "GET", "url": "https://EXEMPLO.COM/",
                           "body": "x"}], rules)


def test_accepts_post_body_and_hashes(rules):
    out = validate_actions([{"id": "a1", "method": "POST",
                             "url": "https://console.EXEMPLO.COM/login",
                             "headers": {"content-type": "application/json"},
                             "body": '{"user":"x"}'}], rules)
    assert out[0]["body_len"] == 12
    assert len(out[0]["body_sha256"]) == 64


def test_rejects_oversized_body(rules):
    with pytest.raises(ValueError, match="corpo excede"):
        validate_actions([{"id": "a1", "method": "POST", "url": "https://EXEMPLO.COM/",
                           "body": "a" * 70_000}], rules)


def test_parse_plan_plain_and_fenced():
    assert parse_plan('{"actions": [{"id": "a1"}]}')["actions"]
    fenced = 'texto\n```json\n{"actions": [{"id": "a2"}]}\n```\nmais texto'
    assert parse_plan(fenced)["actions"][0]["id"] == "a2"
    with pytest.raises(ValueError):
        parse_plan("sem json")
