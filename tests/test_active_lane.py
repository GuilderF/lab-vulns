import json
from pathlib import Path

import pytest

from agents.active_lane import (build_job, collect_evidence, preview_argv,
                                run_job, validate_action)
from agents.scope_rules import load_scope_rules

SNAPSHOT = {
    "engagement": {"code": "programa-autorizado"},
    "checked_at": "2026-12-11T15:33:20Z",
    "scope": {
        "in_scope": [
            {"type": "website", "value": "exemplo.com"},
            {"type": "other", "value": "host-de-exemplo.e.exemplo.com"},
        ],
        "out_of_scope": [{"type": "website", "value": "support.exemplo.com"}],
    },
}
RAW = {"203.0.113.10"}


@pytest.fixture()
def rules(tmp_path: Path):
    snapshot = tmp_path / "latest.json"
    snapshot.write_text(json.dumps(SNAPSHOT), encoding="utf-8")
    return load_scope_rules(snapshot, tmp_path / "manual.txt")


def test_nmap_requires_raw_authorization(rules):
    with pytest.raises(ValueError, match="não autorizado"):
        validate_action({"id": "a1", "profile": "nmap_tcp", "target": "8.8.8.8"}, rules, RAW)
    with pytest.raises(ValueError, match="IP literal"):
        validate_action({"id": "a1", "profile": "nmap_tcp",
                         "target": "exemplo.com"}, rules, RAW)


def test_nmap_valid(rules):
    out = validate_action({"id": "a1", "profile": "nmap_tcp", "target": "203.0.113.10",
                           "ports": "1-1000", "rate": 200}, rules, RAW)
    assert out["options"] == {"ports": "1-1000", "rate": 200, "host_timeout": 300}
    assert "-sT" in preview_argv(out)
    assert out["target"] == "203.0.113.10"


def test_revalidate_normalized_keeps_options(rules):
    once = validate_action({"id": "a1", "profile": "nmap_tcp", "target": "203.0.113.10",
                            "ports": "1-1000", "rate": 200, "host_timeout": 45}, rules, RAW)
    twice = validate_action(once, rules, RAW)
    assert twice["options"] == {"ports": "1-1000", "rate": 200, "host_timeout": 45}


def test_nmap_bad_ports_and_rate(rules):
    with pytest.raises(ValueError, match="portas"):
        validate_action({"id": "a1", "profile": "nmap_tcp", "target": "203.0.113.10",
                         "ports": "1; rm -rf /"}, rules, RAW)
    with pytest.raises(ValueError, match="rate"):
        validate_action({"id": "a1", "profile": "nmap_tcp", "target": "203.0.113.10",
                         "rate": 999999}, rules, RAW)


def test_web_requires_scope(rules):
    out = validate_action({"id": "a1", "profile": "curl_get",
                           "target": "https://exemplo.com/robots.txt"}, rules, RAW)
    assert out["profile"] == "curl_get"
    with pytest.raises(ValueError, match="escopo"):
        validate_action({"id": "a1", "profile": "curl_get",
                         "target": "https://support.exemplo.com/"}, rules, RAW)
    with pytest.raises(ValueError, match="https"):
        validate_action({"id": "a1", "profile": "curl_get",
                         "target": "http://exemplo.com/"}, rules, RAW)


def test_free_form_argv_rejected(rules):
    with pytest.raises(ValueError, match="perfil"):
        validate_action({"id": "a1", "profile": "bash", "target": "203.0.113.10"}, rules, RAW)


class FakeProc:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def test_run_job_parses_wrapper_json(tmp_path):
    payload = json.dumps({"ok": True, "exit": 0, "cmd": ["nmap"],
                          "out": "/tmp/o", "err": "/tmp/e"})
    seen = {}

    def fake_runner(argv, **kwargs):
        seen["argv"] = argv
        return FakeProc(0, payload)

    job = build_job({"profile": "nmap_tcp", "target": "203.0.113.10",
                     "options": {"ports": "1-100", "rate": 100}})
    result = run_job(job, job_dir=tmp_path, wrapper="/usr/local/sbin/vulnlab-run",
                     use_sudo=False, runner=fake_runner)
    assert result["exit"] == 0
    assert seen["argv"][0] == "/usr/local/sbin/vulnlab-run"
    assert Path(result["job_path"]).is_file()


def test_collect_evidence(tmp_path):
    out = tmp_path / "o.txt"
    err = tmp_path / "e.txt"
    out.write_text("resultado")
    err.write_text("")
    action = {"id": "a1", "profile": "curl_get", "target": "https://exemplo.com/",
              "options": {}, "reason": "x"}
    ev = collect_evidence(action, {"ok": True, "exit": 0, "out": str(out),
                                   "err": str(err), "cmd": ["curl"]}, root=tmp_path / "ev")
    assert ev["stdout"] == "resultado"
    assert (tmp_path / "ev").exists()
    meta = json.loads((Path(ev["dir"]) / "meta.json").read_text())
    assert meta["profile"] == "curl_get"
