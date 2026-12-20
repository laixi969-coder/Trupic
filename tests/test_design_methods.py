"""Acceptance checks for the shared design methods and three merchant clients."""

import io
import json
import os
import subprocess
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from test_workflows import post, studio

from server import design_methods as dm
from server import design_proof as proof
from server import design_review, model_poster, skill_library
from server.prompt_agent import full_poster_prompt
from server.store import db


class DesignMethods(unittest.TestCase):
    def test_catalog_media_negation_and_aliases(self):
        self.assertEqual(len(dm.METHODS), 7)
        self.assertEqual(len([s for s in skill_library.catalog() if s.get("designMethods")]), 4)
        for key, item in dm.METHODS.items():
            with self.subTest(key=key):
                text = "请为咖啡店做" + item["name"]
                chosen = skill_library.attach({"original": text}, item["kind"])
                self.assertEqual([m["id"] for m in chosen["designMethods"]], [key])
                ids = [s["id"] for s in chosen["skills"]]
                self.assertIn(item["owner"], ids)
                self.assertEqual("poster_design" in ids, item["kind"] == "poster")
                self.assertNotIn(key, ids)
                self.assertEqual(dm.review_request(item["example"]), [key])
                for word in item["match"]:
                    self.assertIn(key, dm.matches(word + "：需求"))
                    self.assertNotIn(key, dm.matches("这张图不要" + word))
                for kind in {"copy", "poster", "video"} - {item["kind"]}:
                    self.assertNotIn("designMethods", skill_library.attach({"original": text}, kind))
        for text in (
            "帮我设计一张好看的海报",
            "写活动文案",
            "改个配色",
            "不要中文排版，跳过跨幅重排",
            "原文：单点改稿",
            "标题用「界面状态审查」",
            "做一张东方留白海报",
        ):
            self.assertFalse(dm.review_request(text))
        self.assertEqual(dm.matches("中文排版，不用材质转译，做字阶校样"), [dm.CJK])
        self.assertFalse(dm.matches("仅改配色，沿用原来的网格间距"))
        self.assertFalse(dm.review_request("想要一张东方留白海报"))
        self.assertEqual(dm.matches("不要单点改稿但要跨幅重排"), [dm.GRID])
        for key, numeric in [(dm.GRID, "456 px"), (dm.CJK, "220 px")]:
            plan = {"original": "做一张海报，" + dm.METHODS[key]["example"]}
            result = skill_library.attach(plan, "poster")
            self.assertIn(numeric, result["designMethods"][0]["guide"])

    def test_model_prompt_review_and_switch(self):
        plan = {
            "original": "做一张海报，中文排版，跨幅重排",
            "subject": "咖啡",
            "profile": {},
            "visualSource": "photograph",
            "posterOutput": "model",
            "output": {"width": 400, "height": 480},
        }
        chosen = skill_library.attach(plan, "poster")
        prompt = full_poster_prompt(plan, {"title": "秋日茶会"})
        self.assertEqual(len(chosen["designMethods"]), 2)
        for key in [dm.CJK, dm.GRID]:
            self.assertEqual(prompt.count(dm.METHODS[key]["guide"]), 1)
            self.assertEqual(chosen["instructions"]["qa"].count(dm.METHODS[key]["qa"]), 1)

        def render(stage, *_):
            stage.mkdir()
            Image.new("RGB", (400, 480), "#f8f5ee").save(stage / "model-poster.png")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(model_poster, "render_draft", render),
            patch.object(model_poster, "review_words", return_value={"status": "matched", "reason": "齐全"}),
            patch.object(model_poster, "review_appearance", return_value={"status": "pass"}) as check,
        ):
            model_poster.deliver(Path(tmp), {}, plan, {"title": "秋日茶会", "fullPosterPrompt": prompt}, None)
            for key in [dm.CJK, dm.GRID]:
                self.assertIn(dm.METHODS[key]["qa"], check.call_args.args[-1]["qa"])
        off = {"poster_design": {"enabled": False}}
        self.assertNotIn("designMethods", skill_library.attach(plan, "poster", overrides=off))
        self.assertEqual([p["label"] for p in dm.picks(off)], ["界面状态审查"])
        with db(True) as c, self.assertRaisesRegex(ValueError, "无需重复上传"):
            skill_library.import_package(
                c,
                "",
                {
                    "id": dm.TYPE,
                    "name": "排版",
                    "kind": "poster",
                    "match": [],
                    "requires": [],
                    "instructions": {},
                    "reason": "test",
                },
            )

    def test_width_reflow_and_protection(self):
        self.assertEqual(proof.title_width(328, 16, 16, 64, 12), 220)
        self.assertEqual(proof.columns(1080, 72, 72, 6, 24, 3), (136, 456))
        report = proof.cjk_report(dm.METHODS[dm.CJK]["example"])
        self.assertIn("220 px", str(report))
        self.assertIn("¥32", str(report))
        long_price = proof.cjk_report(dm.METHODS[dm.CJK]["example"].replace("¥32", "¥1234.50"))
        self.assertIn("另起一行", dict(long_price)["价格"])
        self.assertIn("¥1234.50", dict(long_price)["价格"])
        report = proof.grid_report(dm.METHODS[dm.GRID]["example"])
        self.assertIn("跨 3 列 456", str(report))
        self.assertIn("跨 3 列 876", str(report))
        self.assertIn(
            "1920", str(proof.grid_report("1080×1440 禁入框[0,900,500,500]，改1920×1080 禁入框[1200,0,600,900]"))
        )
        for query in ["宽1080，六列，跨七列", "1080×1440，禁入框[0,0,1080,1440]", "宽328，沟宽100，六列"]:
            with self.assertRaises(ValueError):
                proof.grid_report(query)

    def test_editable_proof_rejects_tampering_and_preserves_literals(self):
        raw = ["A&B <2", "冰拿铁  套餐（大杯）", "¥28.50元", "AB-200", "限每人一杯。"]
        data = proof.editable("可编辑文字层，1080×1440，禁入框[520,380,500,820]，原文：" + json.dumps(raw))
        layout = data["layout"]
        layers = layout["layers"]
        texts = ET.fromstring(data["svg"]).findall("{http://www.w3.org/2000/svg}text")
        self.assertEqual("".join(n.text for n in texts), "".join(raw))
        self.assertEqual(len(texts), len(layers))
        self.assertIn("¥28.50元", [l["text"] for l in layers])
        self.assertIn("AB-200", [l["text"] for l in layers])
        self.assertEqual(layout["avoid"], [[520, 380, 500, 820]])
        for edit in [
            {"text": "改价"},
            {"color": '" onload="'},
            {"x": 1080},
            {"w": 1},
            {"y": layers[1]["y"]},
            {"x": 520, "y": 380, "w": 450},
        ]:
            bad = dict(layout, layers=[{**layers[0], **edit}, *layers[1:]])
            proc = subprocess.run(
                ["node", str(dm.ROOT / "proof.cjs"), "--stdin"],
                input=json.dumps({"layout": bad, "originals": raw}),
                text=True,
                check=False,
                capture_output=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(proc.stdout)

    def test_price_columns_and_menu_group_spacing(self):
        lines = ["01", "冰拿铁", "¥28", "双份浓缩。", "02", "燕麦冰拿铁", "¥32"]
        output = proof.editable("1200×900，原文：" + json.dumps(lines))
        layers = output["layout"]["layers"]
        self.assertEqual([line["text"] for line in layers], lines)
        self.assertEqual(layers[2]["x"], layers[6]["x"])
        self.assertGreater(layers[4]["y"] - layers[3]["y"], layers[5]["y"] - layers[4]["y"])
        for i in (1, 5):
            self.assertEqual(layers[i]["y"] + layers[i]["size"], layers[i + 1]["y"] + layers[i + 1]["size"])

    def test_bad_layout_input_never_creates_a_file(self):
        for query in [
            "原文：冰拿铁",
            "1080×1440",
            "800×600 禁入框[0,0,800,600] 原文：全满",
            '900×900 原文：["断\\n行"]',
            "900×900 原文：[true]",
            "900×900 原文：" + json.dumps(["字"] * 25),
            "1080×1440 禁入框[500,0,600,20] 原文：越界",
            "99.5×100 原文：小数",
        ]:
            with self.subTest(query=query), self.assertRaises(ValueError):
                proof.editable(query)


class DesignConsults(unittest.TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.state = self.client.get("/api/state").json
        env = patch.dict(os.environ, TRUPIC_CONSULT_FREE_DAILY="24")
        env.start()
        self.addCleanup(env.stop)

    def test_real_conversation_history_and_faults(self):
        cid = post(self.client, "agent/conversations").json["id"]
        path = f"agent/conversations/{cid}/messages"
        query = dm.METHODS[dm.TYPE]["example"]
        invalid = post(self.client, path, text="SVG 排样，原文：冰拿铁", requestKey="bad")
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("像素", invalid.json["error"])
        with (
            patch("server.model.ask", side_effect=AssertionError),
            patch("server.model.routed_chat", side_effect=AssertionError),
        ):
            for key in (dm.CJK, dm.GRID, dm.TYPE):
                for _ in range(2):
                    reply = post(self.client, path, text=dm.METHODS[key]["example"], requestKey=key)
                    self.assertEqual(reply.status_code, 200)
                    self.assertFalse(reply.json["tasks"])
                    self.assertEqual(reply.json["messages"][-1]["card"]["design"]["methods"], [key])
        saved = self.client.get("/api/agent/conversations/" + cid).json["messages"]
        self.assertEqual(sum(m["kind"] == "consult" for m in saved), 3)
        self.assertEqual(sum(m["role"] == "user" for m in saved), 3)
        self.assertEqual(saved[-2]["text"], query)
        self.assertIn("¥28", saved[-1]["card"]["design"]["svg"])
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 3)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.state["credits"])

    def test_interface_with_and_without_photo_and_switch(self):
        query = dm.METHODS[dm.UI]["example"]
        with patch("server.model.ask", side_effect=ValueError):
            card = post(self.client, "agent/consult", query=query, mode="playbook", requestKey="ui").json["card"]
        report = card["design"]
        self.assertIn("未看图", str(report))
        self.assertEqual([s["name"] for s in report["states"]], ["空白", "就绪", "处理中", "成功", "失败", "重试"])
        self.assertIn("保留已选", report["states"][4]["focus"])
        self.assertEqual(report["states"][5]["button"], "重新导出失败项")
        with patch("server.model.ask", side_effect=ValueError):
            explicit = design_review.finish(design_review.prepare([dm.UI], query, {}), query + "等待期间可取消。")
        self.assertIn("「取消」", explicit["design"]["states"][2]["focus"])
        for word in ("键盘", "窄屏", "静态", "撤销"):
            self.assertIn(word, str(report["checks"]))
        img = io.BytesIO()
        Image.new("RGB", (90, 50), "white").save(img, "PNG")
        img.seek(0)
        asset = self.client.post("/api/assets", data={"image": (img, "screen.png")}).json["id"]
        path = "agent/consult/screenshot"
        data = {"note": query, "asset": asset, "requestKey": "img", "reviewedScreenshot": True}
        self.assertEqual(post(studio.app.test_client(), path, **data).status_code, 404)
        response = {"图中可见": "右上有导出按钮", "视觉细节": "已退款", "阻断风险": "是否会重复导出？"}
        with (
            patch("server.model.route", return_value={"model": "fixture", "url": "local"}),
            patch("server.model.routed_chat", return_value=(response, "fixture")) as model,
        ):
            for _ in range(2):
                card = post(self.client, path, **data).json["card"]
                self.assertEqual(card["source"], "vision")
                self.assertIn("右上有导出按钮", str(card))
                self.assertNotIn("已退款", str(card))
            self.assertEqual(model.call_count, 1)
        with db(True) as c:
            c.execute("INSERT INTO skill_switch VALUES('interface_states',0)")
        try:
            self.assertNotIn("界面状态审查", str(self.client.get("/api/agent").json["scenarios"]))
            self.assertEqual(post(self.client, path, **dict(data, requestKey="off")).status_code, 403)
            self.assertEqual(post(self.client, "agent/consult", query=query).status_code, 403)
            self.assertEqual(post(self.client, path, **data).json["card"], card)
        finally:
            with db(True) as c:
                c.execute("DELETE FROM skill_switch WHERE skill='interface_states'")
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 2)

    def test_only_selected_qualitative_fields_and_no_fake_observation(self):
        for key in [design_review.HIERARCHY, design_review.DIRECTION, design_review.MATERIAL]:
            query = dm.METHODS[key]["example"]
            with patch(
                "server.model.ask",
                return_value=(
                    {
                        "唯一改单": ["淡化右上角标"],
                        "图中可见": "猜测",
                        "唯一主方向": "结构秩序",
                        "边界与光向": "底色#123F39 正文#123F39",
                    },
                    "fixture",
                ),
            ) as model:
                card = post(self.client, "agent/consult", query=query, requestKey=uuid.uuid4().hex).json["card"]
                self.assertEqual(model.call_count, 1)
                self.assertNotIn("猜测", str(card))
                self.assertEqual(card["design"]["methods"], [key])
                self.assertNotIn("正文#123F39", str(card))
                self.assertEqual("淡化右上角标" in str(card), key == design_review.HIERARCHY)
