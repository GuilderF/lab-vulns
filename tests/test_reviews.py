"""Contratos documentais. Todas as respostas externas são substituídas."""
import json
from pathlib import Path

import pytest

from review import providers
from review.domain import Problem, clean, validate_claims
from review.service import Reviews
from review.web import create_app

AUTH = ("teste", "senha-local")
CLAIM = dict(claim="A entrega ocorreu em dezembro.", doc="D01", start=1, end=1,
             quote="Entrega em dezembro.", status="sustentada")
GOOD = json.dumps({"claims": [CLAIM]})


class Inline:
    def submit(self, fn, *args):
        fn(*args)


def reply(text=GOOD, reason="stop"):
    return {"model": "servido", "id": "mock", "usage": {"prompt_tokens": 100, "completion_tokens": 12},
            "choices": [{"message": {"content": text}, "finish_reason": reason}]}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    for key in ["REVIEWER", "AUDITOR2_SHADOW", "CONSOLIDATOR"]:
        monkeypatch.setenv(f"AGENT_{key}_PROVIDER", "custom")
        monkeypatch.setenv(f"AGENT_{key}_MODEL", "modelo-inicial")
    monkeypatch.setenv("CUSTOM_BASE_URL", "https://documentos.invalid/v1")
    monkeypatch.setenv("CUSTOM_API_KEY", "fake-secret")
    monkeypatch.setenv("REVIEW_PRICES_JSON", '{"custom/servido":{"input":1,"output":2}}')
    for path, value in [
        ("scopes.json", {"active": "a", "scopes": [{"id": "a", "source_code": "a"}]}),
        ("scope/snapshots/bugcrowd/a/latest.json",
         {"engagement": {"code": "a"}, "scope": {"in_scope": ["exemplo"], "out_of_scope": []}}),
    ]:
        p = tmp_path / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value))
    directory = tmp_path / "data/engagements/a/evidence"
    directory.mkdir(parents=True)
    (directory / "privado.txt").write_text(
        "Entrega em dezembro.\nAuthorization: segredo\ncontato@exemplo.invalid\nC:\\Users\\teste\\chave")
    calls = []
    def post(url, headers, payload, timeout):
        calls.append(payload)
        return 200, None, reply()
    svc = Reviews(tmp_path, post=post, pool=Inline())
    app = create_app(tmp_path, *AUTH, service=svc)
    app.testing = True
    c = app.test_client()
    c.auth = AUTH
    c.svc, c.calls, c.directory = svc, calls, directory
    return c


def get(c, route):
    return c.get(route, auth=AUTH).get_json()


def create(c, key="teste", **extra):
    overview = get(c, "/api/reviews/overview")
    args = dict(text="Confira o texto.", agent="guided_review", confirm_local_review=True, version="1",
                snapshot=(overview["source"] or {}).get("snapshot"))
    return c.post("/api/tasks", auth=AUTH, headers={"Idempotency-Key": key}, json={**args, **extra})


def approve(c, t, **extra):
    body = dict(approval_id=t["approval_id"], confirm_send=True)
    return c.post(f"/api/tasks/{t['id']}/approve", auth=AUTH, json={**body, **extra})


def test_auth_origin_and_input(lab):
    assert lab.get("/").status_code == 401
    assert lab.get("/api/tasks/1").get_json()["code"] == "unauthorized"
    assert lab.post("/api/tasks", auth=AUTH, json=[], headers={"Origin": "https://other.invalid"}).status_code == 403
    assert lab.post("/api/tasks", auth=AUTH, json=[]).status_code == 400
    assert create(lab, text=" "*3001).status_code == 400
    assert create(lab, confirm_local_review=False).status_code == 400
    assert create(lab, agent="unknown").status_code == 400
    assert not lab.calls


def test_pinned_private_and_independent(lab):
    r = create(lab)
    assert r.status_code == 201 and r.location == "/api/tasks/1"
    t = r.get_json()
    assert t["status"] == "awaiting_approval"
    assert not lab.calls
    assert create(lab).status_code == 200
    assert create(lab, text="outro").status_code == 409
    assert approve(lab, t, approval_id="outra").status_code == 409
    assert approve(lab, t, confirm_send=False).status_code == 400
    assert not lab.calls
    out = approve(lab, t).get_json()
    assert out["status"] == "awaiting_decision"
    assert approve(lab, t).status_code == 409
    assert len(lab.calls) == 3
    sent = json.dumps(lab.calls)
    for word in ["segredo", "contato@", "privado.txt", "fake-secret", "Users"]:
        assert word not in sent
    assert "opinions" not in lab.calls[1]["messages"][-1]["content"]
    assert "opinions" in lab.calls[2]["messages"][-1]["content"]
    assert out["metrics"][0]["usd"] == 0.000124
    assert out["metrics"][0]["served"] == "servido"
    assert not {"text","results","documents","metrics"} & get(lab, "/api/reviews/overview")["tasks"][0].keys()
    assert "documents" not in get(lab, "/api/tasks/1")
    for expected in [200, 409]:
        assert lab.post("/api/tasks/1/decision", json={"decision":"arquivar"}, auth=AUTH).status_code == expected


@pytest.mark.parametrize("change", ["evidence","snapshot","destination","scope"])
def test_changed_requires_new_consent(lab, change, monkeypatch):
    t = create(lab).get_json()
    if change == "evidence":
        (lab.directory / "privado.txt").write_text("arquivo alterado")
    elif change == "snapshot":
        p = lab.svc.root / "scope/snapshots/bugcrowd/a/latest.json"
        p.write_text(p.read_text() + " ")
    elif change == "destination":
        monkeypatch.setenv("CUSTOM_BASE_URL", "https://outro.invalid/v1")
    else:
        (lab.svc.root / "scopes.json").write_text("{}")
    assert approve(lab,t).status_code == 409
    assert not lab.calls


def test_missing_and_demo(lab,monkeypatch):
    monkeypatch.delenv("CUSTOM_API_KEY")
    assert create(lab).status_code == 409
    t=create(lab,demo=True).get_json()
    assert approve(lab,t).status_code == 400
    assert approve(lab,t,confirm_demo=True).get_json()["status"]=="simulated"
    assert lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"reportar"}).status_code==409
    assert not lab.calls


def test_versions_survive_restart(lab):
    t = create(lab).get_json()
    models = get(lab,"/api/presets")["presets"][0]["models"]
    models["reviewer"]["model"] = "outro"
    assert lab.post("/api/presets/save", auth=AUTH,json={"name":"Novo","models":models}).status_code==201
    assert get(lab,"/api/presets")["active"]=="1"
    assert lab.post("/api/presets/apply",auth=AUTH,json={"id":"2"}).status_code==200
    assert Reviews(lab.svc.root).profiles()["active"]=="2"
    approve(lab,t)
    assert lab.calls[0]["model"]=="modelo-inicial"
    assert create(lab,"novo").status_code==409
    approve(lab,create(lab,"novo",version="2").get_json())
    assert lab.calls[3]["model"]=="outro"


@pytest.mark.parametrize("status,text,reason,code,count", [
    (401,GOOD,"stop","credentials",1), (429,GOOD,"stop","rate_limit",2),
    (200,GOOD,"content_filter","refused",1), (200,"","stop","empty",1),
    (200,GOOD,"length","truncated",1), (200,"not json","stop","invalid",1),
    (200,'{"claims":[]}',"stop","invalid",1), (500,"","stop","provider",1)])
def test_provider_errors(lab,status,text,reason,code,count):
    lab.svc.post=lambda *a:(status, "0", reply(text,reason))
    t=approve(lab,create(lab).get_json()).get_json()
    assert (t["status"],t["code"])==("error",code)
    assert t["metrics"][0]["attempts"]==count and not t["results"]


def test_citation_and_coverage(lab):
    for i in range(3):
        (lab.directory / f"doc{i}.txt").write_text("a"*25000)
    t=create(lab).get_json()
    assert [d["state"] for d in t["manifest"]]==["parcial","parcial","omitido","omitido"]
    assert list(t["documents"])==["D01","D02"]
    assert validate_claims(GOOD,t["documents"])[0]["status"]=="inconclusiva"
    assert clean("email: eu@exemplo.invalid")=="[removido]"


def test_conditional_route(lab):
    t=approve(lab,create(lab, agent="conditional").get_json()).get_json()
    assert len(t["metrics"])==1 and t["status"]=="awaiting_decision"


def test_anthropic_and_refusal(lab,monkeypatch):
    meta={"provider":"anthropic"}
    got=providers.unpack({"content":[{"type":"text","text":GOOD}],"stop_reason":"end_turn"},True,meta)
    assert got==GOOD
    with pytest.raises(Problem,match="recusou"):
        providers.unpack({"stop_reason":"refusal"},True,meta)


def test_cancelled_preview_never_sent(lab):
    t=create(lab).get_json()
    result=lab.post("/api/tasks/1/cancel",auth=AUTH,json={}).get_json()
    assert "documents" not in result and result["status"]=="cancelled"
    assert approve(lab,t).status_code==409 and not lab.calls


def test_comparison_excludes_demos_and_separates_modes(lab):
    approve(lab,create(lab,"demo",demo=True).get_json(),confirm_demo=True)
    assert get(lab,"/api/reviews/comparison")==[]
    for name in ("guided_review","conditional"):
        approve(lab,create(lab,name,agent=name).get_json())
    rows=get(lab,"/api/reviews/comparison")
    assert {r["target"]:r["attempts"] for r in rows}=={"guided_review":3,"conditional":1}
    assert all(r["verified"]==r["claims"] and r["p95"]>=0 for r in rows)
    assert "Entrega" not in json.dumps(rows)
