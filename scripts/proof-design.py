"""Run the seven design examples against an isolated TruPic and loopback Qwen only."""

import argparse
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(opts, sandbox):
    url = f"http://127.0.0.1:{opts.port}/v1/chat/completions"
    name = "Qwen3-VL-2B-Instruct"
    os.environ.update(
        TRUPIC_DATA=sandbox,
        TRUPIC_MODEL_URL=url,
        TRUPIC_VISION_URL=url,
        TRUPIC_MODEL=name,
        TRUPIC_VISION_MODEL=name,
        TRUPIC_MODEL_KEY="",
        TRUPIC_VISION_KEY="",
        TRUPIC_DAILY_TEXT_CALLS="4",
        TRUPIC_DAILY_VISION_CALLS="1",
        TRUPIC_DAILY_IMAGE_CALLS="0",
        TRUPIC_DAILY_VIDEO_CALLS="0",
        TRUPIC_CONSULT_FREE_DAILY="8",
        NO_PROXY="127.0.0.1",
        no_proxy="127.0.0.1",
    )
    from server import app, design_review, model, store
    from server import design_methods as dm

    for kind in ("text", "vision"):
        cfg = model.route(kind)
        if cfg["url"] != url or cfg["model"] != name or cfg.get("key") or cfg.get("backup"):
            raise RuntimeError("仅允许本机无密钥、无备用路由的 Qwen 实测。")

    out = ROOT / ".trupic/proofs"
    out.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="design-", dir=out))
    print(dest, flush=True)
    client = app.app.test_client()
    credits = client.get("/api/state").json["credits"]
    home = client.get("/api/agent").json
    examples = [p for s in home["scenarios"] for p in s.get("picks", []) if p.get("draft")]
    assert len(examples) == 7
    notes = ["# 设计校样实测", "", f"本机 {name}，独立测试空间。", ""]
    for item in examples:
        query = item["query"]
        (key,) = dm.review_request(query)
        response = client.post("/api/agent/consult", json={"query": query, "mode": "playbook", "requestKey": key})
        assert response.status_code == 200, response.json
        card = response.json["card"]
        result = card["design"]
        assert result["methods"] == [key] and not card["convertActions"]
        assert card["source"] == ("model" if key in design_review.FIELDS else "local"), card
        values = dict(result["sections"])
        if key == design_review.HIERARCHY:
            assert "品名" in values["目标路径"] and "角标" in values["唯一改单"]
        elif key == dm.CJK:
            assert "220 px" in values["最窄版"] and "¥32" in values["价格"]
        elif key == dm.GRID:
            assert "136 px" in str(values) and "456 px" in str(values) and "876 px" in str(values)
        elif key == design_review.DIRECTION:
            assert all(k in values for k in ["结构秩序", "情绪色彩", "东方留白", "唯一主方向", "画面简报"])
        elif key == design_review.MATERIAL:
            assert "#123F39" in values["颜色建议"] and values["材质禁区"] and values["双场景示范"]
        elif key == dm.UI:
            assert len(result["states"]) == 6 and result["states"][5]["button"] == "重新导出失败项"
            assert "键盘验收" in dict(result["checks"]) and "窄屏验收" in dict(result["checks"])
        elif key == dm.TYPE:
            nodes = ET.fromstring(result["svg"]).findall("{http://www.w3.org/2000/svg}text")
            assert [n.text for n in nodes] == ["北岸咖啡", "冰拿铁", "¥28"]
            (dest / "proof.svg").write_text(result["svg"])
            (dest / "layers.json").write_text(json.dumps(result["layout"], ensure_ascii=False, indent=2))
        notes.extend(["## " + card["title"], "", query, ""])
        notes.extend(f"**{title}**　{text}\n" for title, text in result["sections"])
        if result.get("states"):
            notes.extend(["|状态|触发|按钮|重复操作|焦点与内容|", "|---|---|---|---|---|"])
            for row in result["states"]:
                notes.append(
                    "|" + "|".join(row[k] for k in ("name", "trigger", "button", "repeat", "focus")) + "|"
                )
            notes.append("")
            notes.extend(f"**{title}**　{text}\n" for title, text in result["checks"])
        print(item["label"], card["source"], flush=True)
    if opts.screen:
        with opts.screen.open("rb") as f:
            asset = client.post("/api/assets", data={"image": (f, "screen.png")}).json["id"]
        r = client.post(
            "/api/agent/consult/screenshot",
            json={
                "asset": asset,
                "requestKey": "screen",
                "note": "界面状态审查，用户从首页新增经营待办，输入内容后保存。",
            },
        )
        card = r.json["card"]
        seen = dict(card["design"]["sections"])["截图观察"]
        assert card["source"] == "vision" and "待办" in seen and len(card["design"]["states"]) == 6, card
        notes.extend(["## 经营待办页截图复核", "", seen, ""])
    with store.db() as c:
        calls = [dict(r) for r in c.execute("SELECT model,kind,ok,input_tokens,output_tokens FROM model_call")]
    assert len(calls) == 4 + bool(opts.screen) and all(r["ok"] and r["model"] == name for r in calls)
    assert client.get("/api/state").json["credits"] == credits
    (dest / "calls.json").write_text(json.dumps(calls, indent=2))
    notes.append(f"共 {len(calls)} 次本机推理，外部 API 调用 0 次。未扣制作积分。")
    (dest / "report.md").write_text("\n".join(notes) + "\n")
    print(calls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7395)
    parser.add_argument("--screen", type=Path, help="可选的经营待办表单测试截图")
    with tempfile.TemporaryDirectory() as workspace:
        run(parser.parse_args(), workspace)
