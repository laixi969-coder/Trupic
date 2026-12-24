"""Compare two checkouts using identical isolated inputs and the actual local text provider."""
import json
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from test_workflows import post, studio
from server.industries import INDUSTRY_PRESETS
from server.store import db

ROOT = Path(__file__).resolve().parents[1] / "docs" / "owner-month"
LOCAL = dict(model="Qwen3-VL-2B-Instruct", url="http://127.0.0.1:17495/v1/chat/completions", key="", provider="local")
OFF = dict(provider="local-rules", model="", url="")


def run(key, shop, editorial=False):
    client = studio.app.test_client()
    credits = client.get("/api/state").json["credits"]
    preset = next(r for r in INDUSTRY_PRESETS if r["id"] == key)

    def send(path, **data):
        r = post(client, path, **data)
        assert r.status_code == 200, (path, r.status_code, str(r.json)[:180])
        return r.json

    def confirm(conv):
        for m in conv["candidates"]:
            if m["name"].startswith("本店特色"):
                send("agent/memory/"+m["id"]+"/confirm", version=m["version"])

    def ask(query, mode="knowledge"):
        result = send("agent/consult", query=query, mode=mode, requestKey=uuid4().hex)
        confirm(result["conversation"])
        return result["card"]

    with patch("server.model.route", return_value=OFF):
        send("agent/profile/quick", industry=preset["label"], businessRole=preset["defaultRole"], product=shop["product"])
    for text in shop["episodes"]:
        ask("今天店里发生了什么：" + text)
    # The discussion, review, and memory entries are independent of the story input.
    with patch("server.model.route", return_value=OFF):
        cid = send("agent/conversations")["id"]
        confirm(send("agent/conversations/"+cid+"/messages", text=shop["chat"], requestKey=uuid4().hex))
        ask("分段复盘，咨询30人，到店18人，成交6单。" + shop["review"], "playbook")
    send("agent/memory", name="服务流程", value=shop["note"])
    ask("今天发啥")
    confirmed = [m["value"] for m in client.get("/api/agent/memory").json["entries"]
                 if m["active"] and m["name"].startswith("本店特色")]
    with db() as c:
        start = c.execute("SELECT COUNT(*) FROM model_call").fetchone()[0]
    count = client.get("/api/agent").json["consultQuota"]["used"]
    if editorial:
        # An explicit test double: the edited copy is a calibration set, NOT local model output.
        drafts = json.loads((ROOT/"edited.json").read_text())[key]
        active = iter([d for d in drafts if d["day"] not in (11, 21)])

        def replay(instructions, payload, *args, **kwargs):
            return dict(posts=[next(active) for _ in payload["笔记"]]), "offline-replay"

        with patch("server.model.ask", side_effect=replay), patch("server.model.engine_name", return_value="offline-replay"):
            plan = send("agent/content-plans", days=30, openChat=True)
        assert next(active, None) is None
    else:
        plan = send("agent/content-plans", days=30, openChat=True)
    items = plan["plan"]["items"]
    saved = client.get("/api/agent/content-plans").json["plans"][0]
    conv = client.get("/api/agent/conversations/" + plan["conversation"]["id"]).json
    assert items == saved["items"] == next(m["plan"]["items"] for m in conv["messages"] if m["kind"]=="content_plan")
    assert len(items) == 30 and credits == client.get("/api/state").json["credits"]
    assert client.get("/api/agent").json["consultQuota"]["used"] == count + 1
    with db() as c:
        calls = [dict(row) for row in c.execute("SELECT model,ok,error,input_tokens,output_tokens FROM model_call ORDER BY rowid LIMIT -1 OFFSET ?", (start,))]
    return dict(confirmed=confirmed, calls=calls, days=[{k:r.get(k) for k in
                ("day","angle","title","socialPost","photoTip","author","reviewHint")} for r in items])


if __name__ == "__main__":
    out = Path(sys.argv[1])
    data = {}
    calibration = "--calibrate" in sys.argv
    with patch("server.model.route", return_value=OFF if calibration else LOCAL):
        for key, shop in json.loads((ROOT/"inputs.json").read_text()).items():
            data[key] = run(key, shop, calibration)
            out.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n")
            print(key, len(data[key]["confirmed"]), data[key]["calls"], flush=True)
