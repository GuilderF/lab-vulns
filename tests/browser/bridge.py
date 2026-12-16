"""Executa as rotas Flask em pasta temporária sem abrir portas nem chamar serviços."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from review.web import create_app
from review.service import Reviews

for key in ["REVIEWER", "AUDITOR2_SHADOW", "CONSOLIDATOR"]:
    os.environ[f"AGENT_{key}_PROVIDER"] = "custom"
    os.environ[f"AGENT_{key}_MODEL"] = "modelo-inicial"
os.environ["CUSTOM_API_KEY"] = "ficticia"
os.environ["CUSTOM_BASE_URL"] = "https://mock.invalid/v1"
os.environ["REVIEW_PRICES_JSON"] = '{"custom/modelo-confirmado":{"input":1,"output":2}}'


def fake(*args):
    data = {"claims": [{"doc":"D01", "start":1, "end":1, "claim":"Entrega documentada.",
                         "quote":"Entrega em dezembro.", "status":"sustentada"}]}
    return 200, None, {"model":"modelo-confirmado", "usage":{"prompt_tokens":580,"completion_tokens":210}, "choices":[
        {"message":{"content":json.dumps(data)}, "finish_reason":"stop"}]}


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    for rel, data in [
        ("scopes.json", {"active":"projeto", "scopes":[{"id":"projeto","source_code":"exemplo","name":"Projeto de exemplo"}]}),
        ("scope/snapshots/bugcrowd/exemplo/latest.json", {"engagement":{"code":"exemplo"},
            "scope":{"in_scope":["documento"],"out_of_scope":[]}})]:
        path = root / rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data))
    folder = root / "data/engagements/exemplo/evidence"
    folder.mkdir(parents=True)
    (folder / "relatorio.md").write_text("Entrega em dezembro.",encoding="utf-8")
    app = create_app(root, "demo", "tests", service=Reviews(root,post=fake))
    with app.test_client() as client:
        for line in sys.stdin:
            d = json.loads(line)
            r = client.open(d["path"], method=d["method"], data=d["body"],
                            headers=d["headers"], auth=("demo","tests"), base_url="http://127.0.0.1:51374")
            if r.mimetype == "text/event-stream":
                # Um evento real em resposta finita para o EventSource do navegador.
                chunks = iter(r.response)
                body = next(chunks) + next(chunks)
                r.close()
            else:
                body = r.data
            print(json.dumps(dict(status=r.status_code,body=base64.b64encode(body).decode(),
                                  headers=dict(r.headers))),flush=True)
