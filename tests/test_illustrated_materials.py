"""New print and education formats are usable from the same APIs as both clients."""

import io
import json
import uuid
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image
from test_workflows import post, studio

from server import intent_router
from server.material_formats import PAPER_FORMATS


class IllustratedMaterialTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.credits = self.client.get("/api/state").json["credits"]
        self.cid = post(self.client, "agent/conversations").json["id"]

    def call(self, path, **args):
        res = post(self.client, path, **args)
        self.assertEqual(res.status_code, 200, res.json)
        return res.json

    def file(self, url):
        with self.client.get(url, headers={"X-Trupic-Native": "1"}) as response:
            self.assertEqual(response.status_code, 200)
            return response.data

    def test_physical_catalog_through_campaign_and_pdf(self):
        home = self.client.get("/api/agent").json
        places = next(
            s["placements"] for s in home["scenarios"] if s["id"] == "material"
        )
        catalog = self.client.get("/api/agent/materials/specs").json["specs"]
        self.assertEqual(
            {k for p in places for k in p["kinds"]}, {s["kind"] for s in catalog}
        )
        for kind, (name, w, h, *_) in PAPER_FORMATS.items():
            with self.subTest(kind=kind):
                classified = intent_router.classify_fast(
                    "帮我做一张" + name + "，给到店的客人"
                )
                self.assertEqual(classified["materialKind"], kind)
                q = self.call(
                    "agent/materials/quote",
                    specKind=kind,
                    title="今日茶席",
                    subtitle="春茶试饮",
                    details="店内试饮；每人一杯",
                    qrUrl="https://example.com/shop",
                )
                self.assertTrue(q["previewDataUrl"].startswith("data:image/jpeg"))
                result = self.call(
                    "agent/materials/produce",
                    quote=q["quote"],
                    confirmedCost=q["cost"],
                    requestKey=uuid.uuid4().hex,
                )["material"]
                self.assertTrue(result["report"]["qrVerified"])
                self.assertTrue(result["report"]["safeZonePassed"])
                pdf = self.file(result["pdfUrl"])
                self.assertIn(b"/TrimBox", pdf)
                self.assertIn(b"/BleedBox", pdf)
                with Image.open(io.BytesIO(self.file(result["previewUrl"]))) as im:
                    self.assertAlmostEqual(
                        im.width / im.height, (w + 6) / (h + 6), places=2
                    )
        play = self.call(
            "agent/consult",
            mode="playbook",
            query="门店引流活动",
            conversation=self.cid,
        )["card"]
        self.assertTrue(
            set(PAPER_FORMATS) <= {m["id"] for m in play["selectableMaterials"]}
        )
        campaign = self.call(
            "agent/campaigns/" + play["campaignId"] + "/confirm",
            title="试饮",
            rules={
                "discountCap": "每人一杯",
                "timeWindow": "本周六",
                "safetyConfirmed": True,
            },
            selectedMaterials=["coupon", "coupon", "flyer"],
            conversation=self.cid,
        )
        self.assertEqual(
            [q["spec"]["kind"] for q in campaign["materialQuotes"]], ["coupon", "flyer"]
        )
        self.assertFalse(campaign["createdTaskIds"])
        for text in ("做张海报宣传优惠券", "做一张电子优惠券", "做一张菜单海报"):
            self.assertIsNone(intent_router.classify_fast(text)["materialKind"])

    def test_drawings_keep_facts_sources_and_tenant(self):
        card = {
            "mode": "knowledge",
            "title": "怎样读合同？",
            "keyPoints": ["先看责任范围。", "核对除外条款。", "查看生效日期。"],
            "isFictionalCase": True,
            "riskLevel": "L3",
            "complianceNotice": "具体以合同条款为准。",
        }
        exports = []
        for kind in ("story_comic", "story_single", "story_contrast", "story_dialogue"):
            result = self.call(
                "agent/consult/convert",
                card=card,
                targetKind=kind,
                conversation=self.cid,
                theme="film",
            )
            output = result["knowledgeCard"]
            self.assertEqual(output["format"], kind)
            self.assertEqual(output["theme"], "film")
            self.assertEqual(output["sourceCard"], card)
            svg = ElementTree.fromstring(self.file(output["svgUrl"]))
            scene = json.loads(self.file(output["drawingUrl"]))
            self.assertEqual(scene["type"], "excalidraw")
            self.assertTrue(any(el["type"] == "line" for el in scene["elements"]))
            words = "".join(svg.itertext())
            self.assertIn("虚构情景示例", words)
            self.assertIn(card["complianceNotice"], words)
            exports.append(self.file(output["imageUrl"]))
            with studio.app.test_client().get(output["svgUrl"]) as other:
                self.assertEqual(other.status_code, 404)
        self.assertEqual(len(set(exports)), 4)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
        self.assertEqual(
            intent_router.classify_fast("用图解科普介绍商品")["visualFormat"],
            "story_single",
        )
        self.assertEqual(
            intent_router.classify_fast("做张科普漫画讲讲怎么读价签")["visualFormat"],
            "story_comic",
        )
        self.assertEqual(
            intent_router.classify_fast("画一张门店对话小剧场讲清区别")["visualFormat"],
            "story_dialogue",
        )
        self.assertEqual(
            intent_router.classify_fast("做一个反差对比剧情图")["visualFormat"],
            "story_contrast",
        )
        self.assertNotIn(
            "visualFormat", intent_router.classify_fast("不要漫画科普，只写一份文案")
        )

    def test_chat_drawing_replay_and_animation_confirm_to_delivery(self):
        path = "agent/conversations/" + self.cid + "/messages"
        key = uuid.uuid4().hex
        text = "画一张科普漫画，主题：开封绿茶怎么收？；要点：取完封好袋口；避光干燥存放；香料分开放"
        chat = self.call(path, text=text, requestKey=key)
        self.assertEqual(chat, self.call(path, text=text, requestKey=key))
        image = chat["messages"][-1]["knowledgeCard"]
        self.assertEqual(image["headline"], "开封绿茶怎么收？")
        quote = self.call(
            path, text="把这张漫画做成科普动画", requestKey=uuid.uuid4().hex
        )["tasks"][-1]
        self.assertEqual(quote["status"], "quoted")
        self.assertEqual(
            [s["line"] for s in quote["storyboard"]],
            [image["headline"], *image["sourceCard"]["keyPoints"]],
        )
        before = self.client.get("/api/state").json["credits"]
        approve = "agent/tasks/" + quote["id"] + "/approve"
        fields = {
            "quoteId": quote["quoteId"],
            "confirmedCost": quote["cost"],
            "revision": quote["revision"],
            "approvalType": "production",
            "requestKey": uuid.uuid4().hex,
        }
        with patch.object(studio.pool, "submit"):
            self.call(approve, **fields)
            self.call(approve, **fields)
        with studio.db() as db:
            rows = db.execute(
                "SELECT id FROM job WHERE json_extract(spec,'$.plan.agentTask')=?",
                (quote["id"],),
            ).fetchall()
        self.assertEqual(len(rows), 2)
        for row in rows:
            studio.produce(row["id"])
        task = self.client.get("/api/agent/conversations/" + self.cid).json["tasks"][-1]
        self.assertEqual(
            task["status"],
            "delivered",
            [(i["label"], i["error"]) for i in task["items"]],
        )
        self.assertEqual(
            self.client.get("/api/state").json["credits"], before - quote["cost"]
        )
        item = next(i for i in task["items"] if i["kind"] == "video")
        self.assertIn(b"ftyp", self.file(item["video"])[:20])
        captions = self.file(item["subtitles"]).decode()
        self.assertIn("00:00:15,000", captions)
        for s in quote["storyboard"]:
            self.assertIn(s["line"], captions)
        with ZipFile(io.BytesIO(self.file(task["download"]))) as bundle:
            edit = next(n for n in bundle.namelist() if n.endswith("edit.zip"))
            with ZipFile(io.BytesIO(bundle.read(edit))) as project:
                self.assertIn("src/scene.ts", project.namelist())
                shots = json.loads(project.read("src/timeline.json"))["shots"]
                self.assertEqual(len(shots), 4)
                self.assertTrue(all(s["paths"] for s in shots))

    def test_super_admin_image_model_renders_comic_and_charges_credits_atomically(self):
        from server import daily_assistant, knowledge_model_art, model_poster

        fake_route = (
            "image",
            {"provider": "atlas", "model": "bytedance/seedream-v5.5/text-to-image", "url": "https://api.atlascloud.ai/v1/images/generations", "key": "k"},
        )
        prompts = []

        def fake_render_draft(folder, selection, prompt, original, output):
            prompts.append((selection, prompt))
            folder.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (output["width"], output["height"]), (245, 238, 224)).save(
                folder / "model-poster.png", format="PNG"
            )

        card = {
            "mode": "knowledge",
            "title": "喝错酒，再好的烤肉也白搭",
            "keyPoints": [
                "重口味选烈啤：黑啤或高浓度IPA能压住焦糊味，解腻效果好。",
                "清淡串选拉格：普通淡色拉格气泡足，清爽解渴，不抢戏。",
                "温度是关键：冰镇到4-6度最佳，太温苦味重，太冰冻牙又麻木。",
            ],
        }
        def approved(**params):
            before_quote = self.client.get("/api/state").json["credits"]
            result = self.call("agent/consult/convert", requestKey=uuid.uuid4().hex, **params)
            self.assertEqual(result["credits"], before_quote)
            self.assertNotIn("knowledgeCard", result)
            q = result["quote"]
            self.assertEqual(q["cost"], 4)
            return self.call(f"agent/knowledge-images/{q['id']}/approve", quoteId=q["quoteId"],
                             requestKey=q["requestKey"], confirmedCost=q["cost"])

        with patch.object(knowledge_model_art, "active_image_route", return_value=fake_route):
            actions = daily_assistant.convert_actions_for("knowledge", "store_owner", {"copy": 0, "poster": 4, "video": 12})
            by_kind = {a["kind"]: a for a in actions}
            story_kinds = ("story_single", "story_comic", "story_series", "story_contrast", "story_dialogue")
            for sk in story_kinds:
                self.assertIn(sk, by_kind)
                self.assertEqual(by_kind[sk]["cost"], 4)
                self.assertIn("4 积分", by_kind[sk]["label"])
            for legacy in ("knowledge_card", "knowledge_blueprint", "knowledge_diagram", "poster"):
                self.assertNotIn(legacy, by_kind)
            self.assertIn("knowledge_animation", by_kind)
            self.assertIn("video", by_kind)
            self.assertIn("sales_coach", by_kind)

            before = self.client.get("/api/state").json["credits"]
            with patch.object(model_poster, "render_draft", fake_render_draft):
                res = approved(
                    card=card,
                    targetKind="story_comic",
                    conversation=self.cid,
                    theme="film",
                )
            kc = res["knowledgeCard"]
            self.assertEqual(kc["renderMode"], "model")
            self.assertEqual(kc["model"], "bytedance/seedream-v5.5/text-to-image")
            self.assertEqual(kc["cost"], 4)
            self.assertEqual(kc["theme"], "film")
            self.assertEqual(res["credits"], before - 4)
            self.assertEqual(self.client.get("/api/state").json["credits"], before - 4)
            self.assertEqual(len(prompts), 1)
            self.assertIn("四格小故事", prompts[0][1])
            self.assertIn("严禁画成信息图", prompts[0][1])
            self.assertIn("喝错酒，再好的烤肉也白搭", prompts[0][1])
            with Image.open(io.BytesIO(self.file(kc["imageUrl"]))) as im:
                self.assertEqual(im.size, (1080, 1440))

            # 3-slide sequential story series generates 3 images for the same unified single-image cost (4 credits)
            prompts.clear()
            before_series = self.client.get("/api/state").json["credits"]
            with patch.object(model_poster, "render_draft", fake_render_draft):
                ser_res = approved(
                    card=card,
                    targetKind="story_series",
                    conversation=self.cid,
                )
            skc = ser_res["knowledgeCard"]
            self.assertEqual(skc["format"], "story_series")
            self.assertEqual(skc["theme"], "illustration")
            self.assertEqual(skc["cost"], 4)
            self.assertEqual(ser_res["credits"], before_series - 4)
            self.assertEqual(len(skc["pages"]), 3)
            self.assertEqual(len(prompts), 3)
            for idx, (_, prm) in enumerate(prompts, start=1):
                self.assertIn(f"第 {idx}/3 幕", prm)
                self.assertIn("严禁画成信息图", prm)

            # Contrast & Dialogue default to clean hand-drawn comic style ("illustration"),
            # and opt-in "photo" (清新生活感) strictly enforces clean/tidy environment rules.
            prompts.clear()
            with patch.object(model_poster, "render_draft", fake_render_draft):
                con_res = approved(
                    card=card,
                    targetKind="story_contrast",
                    conversation=self.cid,
                )
                dlg_res = approved(
                    card=card,
                    targetKind="story_dialogue",
                    conversation=self.cid,
                )
                clean_photo_res = approved(
                    card=card,
                    targetKind="story_dialogue",
                    theme="photo",
                    conversation=self.cid,
                )
            self.assertEqual(con_res["knowledgeCard"]["theme"], "illustration")
            self.assertEqual(dlg_res["knowledgeCard"]["theme"], "illustration")
            self.assertEqual(clean_photo_res["knowledgeCard"]["theme"], "photo")
            self.assertIn("反差对比剧情图", prompts[0][1])
            self.assertIn("门店对话小剧场", prompts[1][1])
            self.assertIn("严禁出现破损破洞衣物", prompts[0][1])
            self.assertIn("整洁卫生一尘不染", prompts[2][1])

            # Failure must release credit reservation with zero balance loss.
            after_ok = self.client.get("/api/state").json["credits"]
            with patch.object(model_poster, "render_draft", side_effect=ValueError("模拟生图超时")):
                fail_res = approved(
                    card=card,
                    targetKind="story_single",
                    conversation=self.cid,
                )
            self.assertEqual(fail_res["quote"]["status"], "failed")
            self.assertEqual(self.client.get("/api/state").json["credits"], after_ok)

    def test_commercial_poster_prompts_enforce_clean_scene_unless_distressed_requested(self):
        from server import prompt_agent

        base_plan = {
            "original": "给老味烧烤做一张有生活感的夜宵啤酒推广海报",
            "subject": "冰镇精酿啤酒",
            "profile": {"name": "老味烧烤", "industry": "烧烤夜宵"},
            "output": {"width": 1080, "height": 1440, "ratio": "portrait"},
            "design": {"id": "editorial", "selection": "auto"},
        }
        base_copy = {"title": "今晚烤串配冰啤", "body": "现烤现配", "cta": "到店尝鲜"}
        clean_prompt = prompt_agent.full_poster_prompt(base_plan, base_copy)
        self.assertIn("严禁出现破损破洞衣物", clean_prompt)

        vintage_plan = {**base_plan, "original": "做一张复古斑驳做旧工业风海报"}
        vintage_prompt = prompt_agent.full_poster_prompt(vintage_plan, base_copy)
        self.assertNotIn("严禁出现破损破洞衣物", vintage_prompt)
