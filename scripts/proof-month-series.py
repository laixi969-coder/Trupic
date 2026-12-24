"""Opt-in integration test. Never import a real merchant workspace into the fixture."""
import argparse
import contextlib
import datetime as dt
import json
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from test_workflows import post, studio
from server import daily_assistant, owner_editor, shop_stories, model, providers, sealing
from server.industries import INDUSTRY_PRESETS
from server.store import db

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "docs" / "owner-month" / "inputs.json"
OFF = dict(provider="local-rules", model="", url="")


def connected(name="qwen3.8-flash"):
    source = ROOT / ".trupic" / "studio.sqlite3"
    with contextlib.closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        sealing.register(c)
        with patch.object(providers, "db", lambda: contextlib.nullcontext(c)):
            cfg = model.route("text")
        expected = ("https","dashscope.aliyuncs.com","bailian","qwen3.8-flash")
    url = urlsplit(cfg.get("url",""))
    if (url.scheme, url.hostname, cfg.get("provider"), cfg.get("model")) != expected or not cfg.get("key"):
        raise RuntimeError("Active route differs from the approved benchmark route.")
    if name not in ("qwen3.8-flash", "deepseek-v4.1-flash"):
        raise ValueError("Unapproved model")
    cfg = dict(cfg, model=name)
    return {k: cfg[k] for k in ("model", "url", "key", "provider", "protocol") if k in cfg}


def seed(key, shop):
    client = studio.app.test_client()
    client.get("/api/state")
    preset = next(r for r in INDUSTRY_PRESETS if r["id"] == key)

    def send(path, **body):
        response = post(client, path, **body)
        assert response.status_code == 200, (path, response.status_code)
        return response.json

    def accept(conv):
        for entry in conv["candidates"]:
            if entry["name"].startswith("本店特色"):
                send("agent/memory/"+entry["id"]+"/confirm", version=entry["version"])

    def consult(query, mode="knowledge"):
        accept(send("agent/consult", query=query, mode=mode, requestKey=uuid4().hex)["conversation"])

    send("agent/profile/quick", industry=preset["label"], businessRole=preset["defaultRole"], product=shop["product"])
    for text in shop["episodes"]:
        consult("今天店里发生了什么：" + text)
    cid = send("agent/conversations")["id"]
    accept(send("agent/conversations/"+cid+"/messages", text=shop["chat"], requestKey=uuid4().hex))
    consult("分段复盘，咨询30人，到店18人，成交6单。" + shop["review"], "playbook")
    send("agent/memory", name="服务流程", value=shop["note"])
    consult("今天发啥")
    assert len(client.get("/api/agent").json["shopHabits"]) == 9
    return client, send


def generate(client, send, cfg):
    with db() as c:
        start = c.execute("SELECT COUNT(*) FROM model_call").fetchone()[0]
    count = client.get("/api/agent").json["consultQuota"]["used"]
    credits = client.get("/api/state").json["credits"]
    clock = time.monotonic()
    with patch("server.model.route",side_effect=lambda k: cfg if k == "text" else OFF):
        result = send("agent/content-plans", days=30, openChat=True)
    elapsed = round(time.monotonic()-clock, 2)
    plan = result["plan"]
    items = plan["items"]
    saved = client.get("/api/agent/content-plans").json["plans"][0]
    conv = client.get("/api/agent/conversations/" + result["conversation"]["id"]).json
    assert items == saved["items"] == next(m["plan"]["items"] for m in conv["messages"] if m["kind"]=="content_plan")
    assert len(items) == 30 and credits == client.get("/api/state").json["credits"]
    assert client.get("/api/agent").json["consultQuota"]["used"] == count + 1
    with db() as c:
        calls = [dict(r) for r in c.execute("""SELECT platform,model,ok,error,input_tokens,output_tokens,ms
            FROM model_call ORDER BY rowid LIMIT -1 OFFSET ?""", (start,))]
    if not any(r["ok"] for r in calls):
        raise RuntimeError("No successful provider calls: "+str([r["error"] for r in calls]))
    assert all(r["model"] == cfg["model"] for r in calls)
    fields = ("day","angle","title","socialPost","photoTip","author","reviewHint","direction","feedbackUsed")
    return plan,dict(seconds=elapsed,calls=calls,days=[{k:r[k] for k in fields if k in r} for r in items])


def editorial(client, send, cfg):
    """Observe real requests and selections in the synthetic fixture only."""
    batch = owner_editor.editorial_batch
    trace = {}

    def observe(prompt, payload, label, *args, **kwargs):
        output = batch(prompt, payload, label, *args, **kwargs)
        for row in payload[label]:
            day = row["day"]
            value = output.get(day) or {}
            record = trace.setdefault(day, dict(source=row["证据"]))
            if label in ("系列", "改稿", "补稿"):
                record["笔记" if label == "系列" else label] = value.get("body")
                if "栏目" in row:
                    record["栏目"] = row["栏目"]
                if "改稿要求" in row:
                    record["改稿要求"] = row["改稿要求"]
            elif label == "待校对":
                record[label] = value.get("issue")
            else:
                record[label] = value.get("picks")
                if label == "复核":
                    record["候选"] = {k: row[k][1] for k in "ABCD" if k in row}
        return output

    with patch.object(owner_editor, "editorial_batch", observe):
        plan, entry = generate(client, send, cfg)
    for row in entry["days"]:
        row.update(trace[row["day"]])
    return plan, entry


def followup(client, send, plan, entry, cfg):
    from types import SimpleNamespace

    with db() as c:
        tenant, profile = c.execute("""SELECT tenant,profile FROM content_plan
            JOIN merchant ON merchant.id=content_plan.tenant WHERE content_plan.id=?""", (plan["id"],)).fetchone()
        notes = shop_stories.portfolio(c, tenant, json.loads(profile))
        past = owner_editor.history(c, tenant, notes)
    labels = {n.ref: n.choice.action for n in notes}
    controls = Counter(n.ref for n, *_ in owner_editor.schedule(notes,30,past))

    def annotate(rows, output):
        for item, exported in zip(rows, output["days"]):
            exported["source"] = labels[item["shopRef"]]
            if item.get("alsoRef"):
                exported["partner"] = labels[item["alsoRef"]]
    annotate(plan["items"],entry)
    experiment = []
    for source, signal in zip(notes[:2], ("成交","没回应")):
        picks = [r for r in plan["items"] if r["shopRef"] == source.ref and not r.get("alsoRef")][:2]
        assert len(picks) == 2
        for i in picks:
            endpoint = f"agent/content-plans/{plan['id']}/items/{i['day']-1}/action"
            send(endpoint, action="feedback", itemKey=i["itemKey"], outcome=signal)
        experiment.append(dict(source=labels[source.ref],days=[r["day"] for r in picks],
                               outcome=signal,control=controls[source.ref]))

    class NextMonth(dt.date):
        @classmethod
        def today(cls):
            return super().today() + dt.timedelta(days=30)

    # Move only the scheduling clock. Never alter the database, provider clock or billing period.
    calendar = SimpleNamespace(date=NextMonth,timedelta=dt.timedelta,datetime=dt.datetime,timezone=dt.timezone)
    with patch.object(daily_assistant, "dt", calendar), patch.object(owner_editor,"dt",calendar):
        second, output = generate(client,send,cfg)
    assert second["items"][0]["date"] > plan["items"][-1]["date"]
    annotate(second["items"],output)
    for exp in experiment:
        exp["adjusted"] = sum(r["source"] == exp["source"] for r in output["days"])
    entry.update(feedback=experiment, next=output)


def check_saved(cfg, out):
    """Run only the private fact check against the fixed, already generated synthetic series."""
    # Replay the historical single-pass check with its original prompt and protocol.
    old = subprocess.check_output(["git", "show", "3d46b24:server/owner_editor.py"], cwd=ROOT)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "historical_editor.py"
        path.write_bytes(old)
        spec = spec_from_file_location("server.historical_editor", path)
        historical = module_from_spec(spec)
        spec.loader.exec_module(historical)
    data = json.loads((FIXTURES.parent.parent/"month-series"/"series.json").read_text())
    client = studio.app.test_client()
    client.get("/api/state")
    annotations = {}
    for key, store in data.items():
        annotations[key] = {}
        for month, entry in (("first",store),("next",store["next"])):
            assert len(entry["days"]) == 30 and all(r["model"] == cfg["model"] for r in entry["calls"])
            evidence = {r["day"]: "。".join(filter(None,(r["source"],r.get("partner")))) for r in entry["days"]}
            with db() as c:
                start = c.execute("SELECT COUNT(*) FROM model_call").fetchone()[0]
            with patch("server.model.route", return_value=cfg):
                hints = historical.fact_check(entry["days"], evidence, time.monotonic()+20)
            with db() as c:
                call, = c.execute("""SELECT platform,model,ok,error,input_tokens,output_tokens,ms
                    FROM model_call ORDER BY rowid LIMIT -1 OFFSET ?""",(start,)).fetchall()
            annotations[key][month] = dict(hints=hints,call=dict(call))
            print(key,month,call["ok"],sorted(hints),flush=True)
    out.write_text(json.dumps(annotations,ensure_ascii=False,indent=2)+"\n")


def previous_planner():
    """Same provider, request mode and fixtures. Load the original planner and editor from git."""
    with tempfile.TemporaryDirectory() as folder:
        def load(module):
            path = Path(folder)/(module+".py")
            path.write_bytes(subprocess.check_output(["git", "show", f"5d7bab3:server/{module}.py"], cwd=ROOT))
            spec = spec_from_file_location("server."+module+"_before",path)
            old = module_from_spec(spec)
            spec.loader.exec_module(old)
            return old

        planner = load("daily_assistant")
        planner.owner_editor = load("owner_editor")
        daily_assistant.create_content_plan = planner.create_content_plan
        daily_assistant.finish_content_plan = planner.finish_content_plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true",required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--followup",action="store_true")
    mode.add_argument("--before",action="store_true")
    mode.add_argument("--check-saved",action="store_true")
    mode.add_argument("--editorial",choices=["qwen3.8-flash","deepseek-v4.1-flash"])
    parser.add_argument("out",type=Path)
    args = parser.parse_args()
    if args.before:
        previous_planner()
    cfg = connected(args.editorial or "qwen3.8-flash")
    if args.check_saved:
        check_saved(cfg,args.out)
        raise SystemExit()
    data = {}
    with patch("server.model.route",return_value=OFF):
        for key,shop in json.loads(FIXTURES.read_text()).items():
            client,send = seed(key,shop)
            if args.editorial:
                plan,entry = editorial(client,send,cfg)
            else:
                plan,entry = generate(client,send,cfg)
            data[key] = entry
            if args.followup:
                args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
                followup(client,send,plan,entry,cfg)
                print(key,entry["feedback"],Counter(i["author"] for i in entry["next"]["days"]),flush=True)
            args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
            print(key,len(entry["calls"]),Counter(i["author"] for i in entry["days"]),flush=True)
