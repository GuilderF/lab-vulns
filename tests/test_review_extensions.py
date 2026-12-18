"""Fases 5 a 7. Dados descartáveis, sem conexão a modelos reais."""
import io
import json
import sqlite3
import time

import pytest
from cryptography.fernet import Fernet

from review import providers, reporting
from review.domain import Problem, destination
from review.store import Store
from test_reviews import AUTH, approve, create, get, lab, policy, reply

PRIVACY = "/api/reviews/privacy"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in ("REVIEW_DATA_KEY", "REVIEW_LOCAL_ONLY", "REVIEW_LOCAL_PORT"):
        monkeypatch.delenv(name, raising=False)


def use_local(c):
    models = get(c, "/api/presets")["presets"][0]["models"]
    for spec in models.values():
        spec.update(provider="local", model="exemplo:3b")
    saved = c.post("/api/presets/save", auth=AUTH, json={"name":"offline","models":models})
    assert saved.status_code == 201
    assert c.post("/api/presets/apply", auth=AUTH, json={"id":"2"}).status_code == 200


def test_all_local_without_secrets(lab, monkeypatch):
    monkeypatch.setenv("REVIEW_LOCAL_ONLY", "1")
    monkeypatch.setenv("REVIEW_LOCAL_PORT", "12345")
    monkeypatch.delenv("CUSTOM_API_KEY")
    assert create(lab, "unavailable").get_json()["code"] == "local_only"
    use_local(lab)
    assert policy(lab, review=0.0001, month=0.0001).status_code == 200
    seen = []
    def local_post(url, headers, payload, timeout):
        seen.append((url, headers, payload["model"]))
        response = reply()
        response.pop("usage")
        return 200, None, response
    lab.svc.post = local_post
    preview = create(lab, version="2").get_json()
    assert not seen
    assert {s["provider"] for s in preview["models"].values()} == {"local"}
    out = approve(lab, preview).get_json()
    assert out["status"] == "awaiting_decision"
    assert seen == [("http://127.0.0.1:12345/v1/chat/completions", {}, "exemplo:3b")]*3
    totals = get(lab, "/api/reviews/usage")
    assert (totals["attempts"], totals["usd"], totals["unknown"]) == (3, 0, 0)
    assert all(m["usd"] == 0 for m in out["metrics"])


def test_local_port_change_requires_consent(lab, monkeypatch):
    use_local(lab)
    t = create(lab, version="2").get_json()
    monkeypatch.setenv("REVIEW_LOCAL_PORT", "12347")
    assert approve(lab, t).status_code == 409 and not lab.calls


def test_local_transport_is_loopback_only(monkeypatch):
    seen = []
    class Local:
        def __init__(self, host, port, timeout):
            seen.append((host,port,timeout))
        def request(self, method, path, body, headers):
            seen.append((method,path,headers))
        def getresponse(self):
            return self
        status = 200
        def getheader(self, name):
            return None
        def read(self, count):
            return b'{"ok":true}'
        def close(self):
            pass
    monkeypatch.setattr(providers.http.client,"HTTPConnection",Local)
    url = destination("local")[0]
    assert providers.transport(url, {}, {"model":"modelo"}, 7)[2] == {"ok":True}
    assert seen == [("127.0.0.1",11434,7), ("POST","/v1/chat/completions",{"Content-Type":"application/json"})]
    for bad, headers in [(url,{"Authorization":"secret"}),(url.replace("127.0.0.1","example.invalid"),{}),
                         (url+"?a=1",{}),(url.replace("11434","12345"),{})]:
        with pytest.raises(Problem):
            providers.transport(bad,headers,{},1)
    assert len(seen) == 2


@pytest.mark.parametrize("invalid",["0","65536","-1","443","localhost:11434","9876/v1",""])
def test_invalid_local_port(monkeypatch, invalid):
    monkeypatch.setenv("REVIEW_LOCAL_PORT", invalid)
    with pytest.raises(Problem):
        destination("local")


def test_no_fallback_or_external_replay(lab, monkeypatch):
    external = create(lab, "remote").get_json()
    monkeypatch.setenv("REVIEW_LOCAL_ONLY", "1")
    assert approve(lab, external).status_code == 409
    use_local(lab)
    def unavailable(*args):
        lab.calls.append(args[0])
        return 503,None,{}
    lab.svc.post = unavailable
    out = approve(lab, create(lab,version="2").get_json()).get_json()
    assert out["status"] == "error" and lab.calls == [destination("local")[0]]


def test_encryption_migrates_old_and_new_and_fails_closed(lab, monkeypatch):
    original = create(lab).get_json()
    path = lab.svc.store.path
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("REVIEW_DATA_KEY", key)
    lab.svc.store = Store(path.parent)
    assert get(lab, PRIVACY)["encrypted"] is True
    assert get(lab,"/api/tasks/1")["documents"] == original["documents"]
    assert create(lab).get_json()["id"] == 1
    assert approve(lab,original).get_json()["status"] == "awaiting_decision"
    assert create(lab,"next").status_code == 201
    assert get(lab,"/api/reviews/comparison")[0]["count"] == 1
    with sqlite3.connect(path) as db:
        rows = list(db.execute("SELECT body FROM reviews"))
        assert len(rows) == 2 and all(type(row[0]) is bytes for row in rows)
        assert all(b"Entrega em dezembro" not in raw and b"Confira o texto" not in raw for raw, in rows)
        assert all(json.loads(Fernet(key).decrypt(raw))["id"] in (1,2) for raw, in rows)
    assert key.encode() not in path.read_bytes()
    for bad in ["", "invalid", Fernet.generate_key().decode()]:
        monkeypatch.setenv("REVIEW_DATA_KEY",bad)
        lab.svc.store=Store(path.parent)
        result=lab.get("/api/tasks/1",auth=AUTH)
        assert result.status_code==503 and result.get_json()["code"]=="data_key"
    monkeypatch.setenv("REVIEW_DATA_KEY",key)
    lab.svc.store=Store(path.parent)
    assert get(lab,"/api/tasks/2")["documents"]==original["documents"]
    with sqlite3.connect(path) as db:
        db.execute("UPDATE reviews SET body=? WHERE id=1", (b"damaged",))
    assert lab.get("/api/tasks/1",auth=AUTH).get_json()["code"]=="data_integrity"


def privacy_payload(c, **extra):
    src = get(c,PRIVACY)["source"]
    return {"project":src["code"],"snapshot":src["snapshot"],"closed_days":15,"preview_days":2,**extra}


def age(c, ids):
    with c.svc.store.session() as db:
        for key in ids:
            task=c.svc.store.get(db,key)
            task["updated"]=time.time()-30*86400
            c.svc.store.save(db,task)


def test_preview_and_expiry_preserve_decisions_pending_and_usage(lab):
    t=approve(lab,create(lab).get_json()).get_json()
    assert lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"arquivar","note":"privada"}).status_code==200
    preview=create(lab,"preview").get_json()
    approve(lab,create(lab,"pending").get_json())
    create(lab,"demo",demo=True)
    age(lab,[1,2,3,4])
    before=get(lab,"/api/reviews/usage")
    body=privacy_payload(lab)
    result=lab.post(PRIVACY,json=body,auth=AUTH).get_json()
    assert result["count"]==2 and "confirmation" in result
    assert get(lab,"/api/tasks/1")["note"]=="privada"
    assert lab.post(PRIVACY,json={**body,"confirm":True},auth=AUTH).status_code==409
    body.update(confirm=True,confirmation=result["confirmation"])
    assert lab.post(PRIVACY,json={**body,"closed_days":3},auth=AUTH).status_code==409
    assert lab.post(PRIVACY,json=body,auth=AUTH).get_json()["count"]==2
    for n in (1,2):
        task=get(lab,f"/api/tasks/{n}")
        assert task["status"]=="expired" and not task["results"] and not task["text"]
        assert not ({"approval_id","documents","note","agreement","evidence_map"} & task.keys())
        assert task["events"][-1]["kind"]=="expired"
        assert lab.get(f"/api/tasks/{n}/export/pdf",auth=AUTH).status_code==409
    assert get(lab,"/api/tasks/3")["status"]=="awaiting_decision"
    assert get(lab,"/api/tasks/4")["status"]=="awaiting_approval"
    assert get(lab,"/api/reviews/usage")==before
    assert approve(lab,preview).status_code==409
    assert create(lab).get_json()["status"]=="expired"
    assert len(lab.calls)==6
    assert t["status"]=="awaiting_decision"
    create(lab,"later")
    age(lab,[5])
    assert get(lab,"/api/tasks/5")["status"]=="expired"
    assert get(lab,"/api/reviews/history?status=expired")["total"]==3


@pytest.mark.parametrize("invalid",[-1,0,False,1.5,"1",3651])
def test_retention_requires_valid_days(lab, invalid):
    assert lab.post(PRIVACY,json=privacy_payload(lab,closed_days=invalid),auth=AUTH).status_code==400


def test_stale_preview_and_project_change(lab):
    assert lab.get(PRIVACY).status_code==401
    body=privacy_payload(lab)
    first=lab.post(PRIVACY,json=body,auth=AUTH).get_json()
    assert first["count"]==0
    create(lab)
    age(lab,[1])
    assert lab.post(PRIVACY,json={**body,"confirm":True,"confirmation":first["confirmation"]},auth=AUTH).status_code==409
    assert lab.post(PRIVACY,json={**body,"project":"outro"},auth=AUTH).status_code==409
    assert get(lab,"/api/tasks/1")["status"]=="awaiting_approval"


def test_map_and_all_downloads_are_based_on_same_statements(lab):
    t=create(lab,demo=True).get_json()
    path="/api/tasks/1/export/"
    assert lab.get(path+"pdf").status_code==401
    assert lab.get(path+"json",auth=AUTH).status_code==409
    final=approve(lab,t,confirm_demo=True).get_json()
    rows=final["evidence_map"]
    assert [s["state"] for s in rows]==["match","conflict","gap"]
    assert {o["doc"] for o in rows[1]["opinions"]}=={"D01","D02"}
    assert all(o["doc"] is None for o in rows[2]["opinions"])
    assert lab.get(path+"html",auth=AUTH).status_code==404
    for ext,mime in reporting.FORMATS.items():
        r=lab.get(path+ext,auth=AUTH)
        assert r.status_code==200 and r.mimetype==mime
        assert r.headers["Cache-Control"]=="no-store"
        assert f'revisao-1-demonstracao.{ext}' in r.headers["Content-Disposition"]
        if ext=="json":
            assert r.get_json()["statements"]==rows
        elif ext=="pdf":
            assert r.data.startswith(b"%PDF") and b"%%EOF" in r.data
        else:
            assert "Divergência" in r.get_data(as_text=True)
    assert not lab.calls


def test_exports_omit_local_notes_and_provider_details(lab):
    text="Projeto <script>comentário</script> [link](https://exemplo.invalid)"
    task=approve(lab,create(lab,text=text).get_json()).get_json()
    lab.post("/api/tasks/1/decision",auth=AUTH,json={"decision":"arquivar","note":"OBSERVACAO_LOCAL"})
    for kind in ("txt","md","json"):
        raw=lab.get("/api/tasks/1/export/"+kind,auth=AUTH).get_data(as_text=True)
        for value in ["OBSERVACAO_LOCAL","fake-secret","privado.txt","documentos.invalid",task["approval_id"]]:
            assert value not in raw
        if kind=="md":
            assert "<script>" not in raw and "[link](" not in raw
    lab.svc.post=lambda *a:(200,None,reply())
    diagnostic=create(lab,"diagnostic",agent="diagnostic",test_role="reviewer",confirm_test=True).get_json()
    approve(lab,diagnostic)
    assert lab.get("/api/tasks/2/export/json",auth=AUTH).status_code==409


def test_pdf_paginates_and_escapes_long_content(lab):
    task=approve(lab,create(lab,demo=True).get_json(),confirm_demo=True).get_json()
    task["text"]="m"*3000
    task["results"]["reviewer"]=[dict(task["results"]["reviewer"][0],claim=str(i)+" ç<>& "*185,
                                      quote="Texto literal\n"*80) for i in range(5)]
    pdf=reporting.export(task,"pdf")
    assert pdf.count(b"/Type /Page")>3
    pdf_reader=pytest.importorskip("pypdf")
    reader=pdf_reader.PdfReader(io.BytesIO(pdf))
    assert all(f"Página {i}" in p.extract_text() for i,p in enumerate(reader.pages,1))
    assert "Documentos de origem" in reader.pages[-1].extract_text()
