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
    assert len(t["metrics"])==2 and t["status"]=="awaiting_decision"
    assert t["results"]["reviewer"][0]["support"]=="review"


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
    assert {r["target"]:r["attempts"] for r in rows}=={"guided_review":3,"conditional":2}
    assert all(r["verified"]==r["claims"] and r["p95"]>=0 for r in rows)
    assert "Entrega" not in json.dumps(rows)



def policy(c, calls=6, review=None, month=None, **extra):
    src = get(c, "/api/reviews/overview")["source"]
    return c.post("/api/reviews/limits", auth=AUTH, json={
        "project":src["code"], "snapshot":src["snapshot"], "calls":calls,
        "review_usd":review, "month_usd":month, **extra})


@pytest.mark.parametrize("quote", ["30","O prazo passou de 30 para 60 dias."])
def test_quote_does_not_prove_meaning(lab,quote):
    (lab.directory/"privado.txt").write_text("O prazo passou de 30 para 60 dias.",encoding="utf-8")
    fake=dict(CLAIM,claim="O prazo atual é de 30 dias.",quote=quote)
    seen=[]
    def post(*args):
        seen.append(args[2])
        row = dict(fake, status="contradita") if len(seen)==2 else fake
        return 200,None,reply(json.dumps({"claims":[row]}))
    lab.svc.post=post
    task=approve(lab,create(lab,agent="conditional").get_json()).get_json()
    c=task["results"]["reviewer"][0]
    assert c["verified"] and c["model_status"]=="sustentada"
    assert (c["support"],c["status"])==("review","inconclusiva")
    assert len(seen)==2 and "opinions" not in seen[1]["messages"][-1]["content"]
    assert task["agreement"]["divergences"]==[fake["claim"]]
    assert task["status"]=="awaiting_decision"
    assert lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"reportar"}).status_code==409
    accepted=lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"reportar","confirm_evidence":True})
    assert accepted.get_json()["evidence_confirmed"] and accepted.get_json()["events"][-1]["kind"]=="done"


def test_only_verbatim_can_skip_auditor(lab):
    exact=dict(CLAIM,claim=CLAIM["quote"])
    lab.svc.post=lambda *a:(200,None,reply(json.dumps({"claims":[exact]})))
    t=approve(lab,create(lab,agent="conditional").get_json()).get_json()
    assert len(t["metrics"])==1 and t["results"]["reviewer"][0]["support"]=="literal"
    assert "skipped" in [e["kind"] for e in t["events"]]
    (lab.directory/"z.txt").write_text("Outro documento sem referência.")
    t=approve(lab,create(lab,"two",agent="conditional").get_json()).get_json()
    assert len(t["metrics"])==2


def test_missing_evidence_cannot_be_confirmed(lab):
    (lab.directory/"privado.txt").write_text("Texto diferente.")
    approve(lab,create(lab,agent="reviewer").get_json())
    result=lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"reportar","confirm_evidence":True})
    assert result.status_code==409 and result.get_json()["code"]=="evidence"


def test_pending_beyond_first_hundred_and_migration(lab):
    t=create(lab).get_json()
    with lab.svc.store.session() as db:
        for i in range(2,102):
            old=dict(t,id=i,status="cancelled",stage="cancelled")
            db.execute("INSERT INTO reviews(id,body,status) VALUES(?,?,?)",(i,json.dumps(old),"cancelled"))
    lab.svc.store=Reviews(lab.svc.root).store
    summary=get(lab,"/api/reviews/overview")
    assert summary["total"]==101 and summary["pending"]==1
    assert len(summary["tasks"])==100
    assert len(get(lab,"/api/reviews/overview?compact=1")["tasks"])==6
    assert len(summary["recent"])==6 and sum(d["count"] for d in summary["days"])==101
    route="/api/reviews/history?"
    for q in ("status=pending","page=6&size=20","q=%231","status=awaiting_approval&project=a&target=guided_review"):
        result=get(lab,route+q)
        assert [row["id"] for row in result["tasks"]]==[1]
        assert "documents" not in json.dumps(result) and "Entrega" not in json.dumps(result)
    assert get(lab,route+"q=GUIADA")["total"]==101
    for q in ("size=-1","page=0","status=x","target=unknown","page=abc","size=101"):
        assert lab.get(route+q,auth=AUTH).status_code==400
    assert len(get(lab,"/api/tasks/101")["events"])==1


def test_live_stream_is_authenticated_and_does_not_replay_contents(lab):
    path="/api/reviews/events"
    assert lab.get(path).status_code==401
    assert lab.get(path+"?after=x",auth=AUTH).status_code==400
    client=lab.application.test_client()
    stream=client.get(path,auth=AUTH,buffered=False)
    assert stream.mimetype=="text/event-stream" and stream.headers["X-Accel-Buffering"]=="no"
    iterator=iter(stream.response)
    assert b"retry:" in next(iterator)
    t=create(lab).get_json()
    event=next(iterator)
    assert event==b"id: 1\nevent: change\ndata: 1\n\n"
    stream.close()
    final=approve(lab,t).get_json()
    latest=get(lab,"/api/reviews/overview")["cursor"]
    assert [e["kind"] for e in final["events"]]==["awaiting_approval","queued"]+[
        "running","attempt","completed"]*3+["awaiting_decision"]
    assert latest==final["events"][-1]["id"]
    stream=client.get(path+"?after="+str(latest),headers={"Last-Event-ID":"1"},auth=AUTH,buffered=False)
    iterator=iter(stream.response)
    next(iterator)
    assert next(iterator).decode()==f"id: {latest}\nevent: change\ndata: {latest}\n\n"
    stream.close()


@pytest.mark.parametrize("args",[{"calls":0},{"calls":True},{"calls":7},{"month":-1},{"review":"0.1"},
                                {"review":float("nan")},{"review":0.00001},{"snapshot":"old"},{"project":"unknown"}])
def test_invalid_limits(lab,args):
    assert policy(lab,**args).status_code in (400,409)
    assert not lab.calls


def test_calls_limit_counts_429_and_is_pinned(lab):
    assert policy(lab,calls=1).status_code==200
    assert create(lab,"too-many").status_code==409
    t=create(lab,agent="reviewer").get_json()
    assert policy(lab,calls=6).status_code==200
    seen=[]
    def limited(*args):
        seen.append(1)
        return 429,"0",{}
    lab.svc.post=limited
    r=approve(lab,t).get_json()
    assert r["code"]=="budget" and len(seen)==1
    assert r["metrics"][0]["attempts"]==1


def test_limits_fail_closed_and_monthly_accounting(lab,monkeypatch):
    assert policy(lab,review=0.01,month=0.01).status_code==200
    t=approve(lab,create(lab,agent="reviewer").get_json()).get_json()
    assert t["code"]=="budget_unknown" and not lab.calls
    monkeypatch.setenv("REVIEW_PRICES_JSON",json.dumps({"custom/"+k:{"input":1,"output":2}
                                                      for k in ("servido","modelo-inicial")}))
    for n in range(2):
        t=approve(lab,create(lab,"ok"+str(n),agent="reviewer").get_json()).get_json()
        assert t["status"]=="awaiting_decision"
    usage=get(lab,"/api/reviews/usage?project=a")
    assert usage["attempts"]==2 and usage["usd"]==pytest.approx(0.000248)
    assert usage["models"][0]["located"]==2 and usage["models"][0]["input"]==200
    assert get(lab,"/api/reviews/usage?month=2020-01")["attempts"]==0
    assert get(lab,"/api/reviews/usage?project=other")["attempts"]==0
    assert lab.get("/api/reviews/usage?month=invalid",auth=AUTH).status_code==400
    pending=create(lab,"pending",agent="reviewer").get_json()
    assert policy(lab,month=0.0002).status_code==200
    r=approve(lab,pending).get_json()
    assert r["code"]=="budget" and len(lab.calls)==2
    assert policy(lab,review=0.0001).status_code==200
    r=approve(lab,create(lab,"tiny",agent="reviewer").get_json()).get_json()
    assert r["code"]=="budget" and len(lab.calls)==2


def test_missing_usage_blocks_next_stage_and_demo_is_free(lab,monkeypatch):
    monkeypatch.setenv("REVIEW_PRICES_JSON",'{"custom/modelo-inicial":{"input":1,"output":2}}')
    assert policy(lab,review=1).status_code==200
    r=approve(lab,create(lab).get_json()).get_json()
    assert r["code"]=="budget_unknown" and len(lab.calls)==1
    approve(lab,create(lab,"demo",demo=True).get_json(),confirm_demo=True)
    data=get(lab,"/api/reviews/usage")
    assert (data["unknown"],data["attempts"])==(1,1)
    assert not any(x in json.dumps(data) for x in ("Entrega","fake-secret","privado"))
    assert get(lab,"/api/reviews/overview")["month"]["unknown"]==1


def test_diagnostic_never_reads_private_documents_or_sends_before_consent(lab):
    (lab.directory/"privado.txt").unlink()
    assert create(lab,agent="diagnostic").status_code==400
    assert create(lab,agent="diagnostic",confirm_test=True,test_role="other").status_code==400
    task=create(lab,agent="diagnostic",test_role="reviewer",confirm_test=True,
                text="valor que deve ser ignorado").get_json()
    assert not lab.calls and task["status"]=="awaiting_approval"
    assert list(task["documents"])==["D01","D02"]
    assert list(task["models"])==["reviewer"]
    assert "ignorado" not in task["text"]
    out=approve(lab,task).get_json()
    assert out["status"]=="checked" and len(lab.calls)==1
    assert "ignorado" not in json.dumps(lab.calls)
    assert get(lab,"/api/reviews/usage")["attempts"]==1
    assert get(lab,"/api/reviews/comparison")==[]
    assert get(lab,"/api/reviews/history?status=reports")["total"]==0
    assert lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"arquivar"}).status_code==409


def test_diagnostic_in_demo_is_blocked(lab):
    app=create_app(lab.svc.root,*AUTH,service=lab.svc,demo_only=True)
    c=app.test_client()
    for demo in [True,False]:
        r=create(c,"check",agent="diagnostic",demo=demo,test_role="reviewer",confirm_test=True)
        assert r.status_code in (400,403)
    assert policy(c).status_code==403
    assert b'id="testConnection"' not in c.get("/",auth=AUTH).data and not lab.calls


def test_comparison_requires_matching_source_prompt_and_objective(lab):
    url="/api/reviews/comparison?matched=1"
    approve(lab,create(lab,"A",agent="reviewer").get_json())
    approve(lab,create(lab,"B",agent="conditional",text="outro objetivo").get_json())
    assert get(lab,url)==[]
    approve(lab,create(lab,"C",agent="conditional").get_json())
    matched=get(lab,url)
    assert len(matched)==2 and all(r["cohort"]==1 and r["count"]==1 for r in matched)
    (lab.directory/"privado.txt").write_text("Entrega em dezembro. Edição 2.")
    approve(lab,create(lab,"D",agent="conditional").get_json())
    assert get(lab,url)==matched
    assert "Entrega" not in json.dumps(matched)


def test_event_stream_isolation_and_interruption_cleanup(lab):
    t=create(lab).get_json()
    with lab.svc.store.session() as db:
        item=lab.svc.store.get(db,t["id"])
        item.update(status="running",stage="reviewer")
        lab.svc.store.save(db,item)
    restarted=Reviews(lab.svc.root)
    task=restarted.get(1)
    assert "documents" not in task and task["code"]=="interrupted"
    assert task["events"][-1]["kind"]=="error"
    assert not lab.calls
