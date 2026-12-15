"""Integração do novo painel com o aplicativo Flask original."""
import pytest


@pytest.fixture
def panel(tmp_path,monkeypatch):
    import app
    from agents import engagements, reports
    from review.store import Store
    monkeypatch.setattr(app.Config,"DASHBOARD_USER","tester")
    monkeypatch.setattr(app.Config,"DASHBOARD_PASSWORD","local-test")
    monkeypatch.setattr(app.reviews,"root",tmp_path)
    monkeypatch.setattr(app.reviews,"store",Store(tmp_path/"data"))
    monkeypatch.setattr(engagements,"REGISTRY",tmp_path/"scopes.json")
    monkeypatch.setattr(engagements,"SNAPSHOT_ROOT",tmp_path/"scope/snapshots/bugcrowd")
    monkeypatch.setattr(reports,"REPORTS_DIR",tmp_path/"reports")
    monkeypatch.setattr(reports,"ATTACH_DIR",tmp_path/"reports/attachments")
    return app.app.test_client()


def test_old_and_new_routes(panel):
    auth=("tester","local-test")
    for url in ("/","/reports","/review-assets/panel.js","/api/presets","/api/state","/api/reviews/overview"):
        assert panel.get(url).status_code==401
        assert panel.get(url,auth=auth).status_code==200
    assert panel.get("/api/state",auth=auth).get_json()=={"tasks":[],"source":None}
    assert panel.get("/api/scopes",auth=auth).get_json()=={"active":None,"scopes":[]}
    assert panel.get("/api/engagements",auth=auth).get_json()["active"] is None
    assert panel.post("/api/scopes/active",json={"id":"outro"},auth=auth).status_code==400
    assert panel.post("/api/tasks",json={"agent":"review_pipeline","text":"teste"},auth=auth).status_code==400
    assert panel.get("/api/reports",auth=auth).get_json()==[]


def test_interrupted_task_is_not_replayed(tmp_path):
    from review.store import Store
    db=Store(tmp_path)
    with db.session() as conn:
        conn.execute("INSERT INTO reviews(body,status) VALUES(?,?)", ('{"id":1,"status":"running"}','running'))
    reopened=Store(tmp_path)
    with reopened.session() as conn:
        assert reopened.get(conn,1)["code"]=="interrupted"
