import json
from pathlib import Path

import pytest

from agents.scope_rules import load_scope_rules

SNAPSHOT = {
    "engagement": {"code": "programa-autorizado"},
    "checked_at": "2026-12-11T15:33:20Z",
    "scope": {
        "in_scope": [
            {"type": "website", "value": "EXEMPLO.COM"},
            {"type": "website", "value": "console.EXEMPLO.COM"},
            {"type": "api", "value": "api.EXEMPLO.COM"},
            {"type": "other", "value": "host-de-exemplo.e.exemplo.com"},
            {"type": "other", "value": "programa-autorizado for Clickhouse"},
            {"type": "other", "value": "github.com/exemplo"},
            {"type": "other", "value": "*.example.com"},
        ],
        "out_of_scope": [
            {"type": "website", "value": "support.EXEMPLO.COM"},
            {"type": "website", "value": "EXEMPLO.COM/community"},
            {"type": "website", "value": "EXEMPLO.COM/contact"},
            {"type": "other", "value": "*.bad.example"},
            {"type": "other", "value": "Customer services you did not create"},
        ],
    },
}


@pytest.fixture()
def rules(tmp_path: Path):
    snapshot = tmp_path / "latest.json"
    snapshot.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
    manual = tmp_path / "manual.txt"
    manual.write_text("# criados pelo pesquisador\nmy-own-instance.exemplo.com\n", encoding="utf-8")
    return load_scope_rules(snapshot, manual)


def test_exact_host_allowed(rules):
    assert rules.is_allowed("https://EXEMPLO.COM/")[0]
    assert rules.is_allowed("https://console.EXEMPLO.COM/login")[0]
    assert rules.is_allowed("https://api.EXEMPLO.COM/v1/projects")[0]


def test_subdomain_of_allowed_host_is_blocked(rules):
    allowed, reason = rules.is_allowed("https://qualquer.EXEMPLO.COM/")
    assert not allowed
    assert "escopo" in reason


def test_out_of_scope_host_blocked(rules):
    assert not rules.is_allowed("https://support.EXEMPLO.COM/")[0]


def test_type_other_hostname_allowed(rules):
    assert rules.is_allowed(
        "https://host-de-exemplo.e.exemplo.com/"
    )[0]


def test_non_host_values_ignored(rules):
    values = {entry.value for entry in rules.allowed_hosts.values()}
    assert "programa-autorizado for Clickhouse" not in values
    assert "github.com/exemplo" not in values


def test_path_denies_block_prefix_only(rules):
    assert not rules.is_allowed("https://EXEMPLO.COM/community")[0]
    assert not rules.is_allowed("https://EXEMPLO.COM/community/post")[0]
    assert rules.is_allowed("https://EXEMPLO.COM/community2")[0]
    assert rules.is_allowed("https://EXEMPLO.COM/")[0]


def test_wildcard_in_scope(rules):
    assert rules.is_allowed("https://x.example.com/")[0]
    assert rules.is_allowed("https://example.com/")[0]


def test_wildcard_out_of_scope_wins(rules):
    assert not rules.is_allowed("https://x.bad.example/")[0]


def test_scheme_and_userinfo(rules):
    assert not rules.is_allowed("http://EXEMPLO.COM/")[0]
    assert not rules.is_allowed("https://user:pass@EXEMPLO.COM/")[0]


def test_manual_host_allowed(rules):
    assert rules.is_allowed("https://my-own-instance.exemplo.com/")[0]


def test_port_is_recorded_not_restricted(rules):
    assert rules.is_allowed("https://EXEMPLO.COM:8443/")[0]


def test_denied_host_removed_even_if_listed(rules, tmp_path):
    data = json.loads(json.dumps(SNAPSHOT))
    data["scope"]["in_scope"].append({"type": "website", "value": "support.EXEMPLO.COM"})
    snapshot = tmp_path / "both.json"
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_scope_rules(snapshot, tmp_path / "no-manual.txt")
    assert "support.EXEMPLO.COM" not in loaded.allowed_hosts
    assert not loaded.is_allowed("https://support.EXEMPLO.COM/")[0]
