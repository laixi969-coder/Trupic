"""Run from the repository with PYTHONPATH=tests:. against a local llama-server."""
import json
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from test_workflows import post, studio  # refuses to run outside a temporary DB
from server.industries import INDUSTRY_PRESETS
from server.store import db

LOCAL = dict(model="Qwen3-VL-2B-Instruct", url="http://127.0.0.1:17495/v1/chat/completions", key="", provider="local")
PRESETS = {r["id"]: r for r in INDUSTRY_PRESETS}


def sample(key, product, text, *, series):
    shop = PRESETS[key]
    client = studio.app.test_client()
    before = client.get("/api/state").json["credits"]
    # Isolate the consultation. Industry asset warm-up is a separate background workload.
    with patch("server.model.route", return_value=dict(provider="local-rules", model="", url="")):
        profile = post(client, "agent/profile/quick", businessRole=shop["defaultRole"], industry=shop["label"], product=product)
    assert profile.status_code == 200, profile.json

    def consult(query):
        r = post(client, "agent/consult", mode="knowledge", query=query, requestKey=uuid4().hex)
        if r.status_code != 200:
            return dict(error=r.status_code, detail=r.json), []
        card = r.json["card"]
        return {k: card[k] for k in ("title", "sayDirectly", "socialPost", "shot", "shopInsight", "riskLevel", "consultUnits")
                if card.get(k) is not None}, r.json["conversation"]["candidates"]

    with db() as c:
        seq = c.execute("SELECT COUNT(*) FROM model_call").fetchone()[0]
    event, candidates = consult("今天店里发生了什么：" + text)
    info = dict(industry=key, product=product, input=text, event=event, confirmed=None)
    if candidates:
        candidate = candidates[0]
        r = post(client, "agent/memory/" + candidate["id"] + "/confirm", version=candidate["version"])
        assert r.status_code == 200, r.json
        info["confirmed"] = candidate["value"]
    info["today"] = consult("今天发啥")[0]
    info["creditChange"] = client.get("/api/state").json["credits"] - before
    info["consultUsed"] = client.get("/api/agent").json["consultQuota"]["used"]
    with db() as c:
        info["calls"] = [dict(r) for r in c.execute("SELECT model, ok FROM model_call ORDER BY rowid LIMIT -1 OFFSET ?", (seq,))]
    if series and info["confirmed"] and info["today"]["riskLevel"] == "L1":
        r = post(client, "agent/content-plans", days=7)
        assert r.status_code == 200, r.json
        items = r.json["plan"]["items"]
        assert all("shopRef" in item for item in items)
        info["series"] = [dict(title=i["title"], copy=i["socialPost"], shot=i["photoTip"]) for i in items]
        with db() as c:
            info["seriesCalls"] = [dict(r) for r in c.execute(
                "SELECT model, ok FROM model_call ORDER BY rowid LIMIT -1 OFFSET ?", (seq + len(info["calls"]),))]
    return info


if __name__ == "__main__":
    inputs, output = map(Path, sys.argv[1:])
    data = []
    with patch("server.model.route", return_value=LOCAL):
        for line in inputs.read_text().splitlines():
            record = sample(*line.split("\t"), series=inputs.stem == "cases")
            if inputs.stem == "industries":
                card = record["today"]
                detail = card.get("shopInsight", {})
                record = dict(industry=record["industry"], confirmed=record["confirmed"], risk=card.get("riskLevel"),
                              title=card.get("title"), copy=card.get("socialPost"), cue=detail.get("cue"),
                              assisted=detail.get("assisted"), calls=record["calls"],
                              creditChange=record["creditChange"], consultUsed=record["consultUsed"])
            data.append(record)
            output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            print(len(data), data[-1]["industry"], data[-1]["confirmed"], data[-1]["calls"], flush=True)
