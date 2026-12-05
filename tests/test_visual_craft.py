"""Tests for the 6 visual craft skills: tutorial clarity, poster style, and infographic logic."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image
from test_workflows import post, studio

from server import auto_creation, design, intent_router, knowledge_visuals, model_poster
from server.prompt_agent import full_poster_prompt
from server.skill_library import VISUAL_CRAFT_METHODS, attach, catalog, knowledge_methods


class VisualCraftSkillTests(unittest.TestCase):
    def test_all_six_visual_craft_skills_are_cataloged_and_routable(self):
        by_id = {item["id"]: item for item in catalog()}
        expected = {
            "guizang_social_card": "用真实截图，把文章做成3张 Swiss 风图文，先确认每页文案。",
            "poster_style_explore": "把内容做成日式留白海报，突出主标题，减少装饰。",
            "epic_infographics": "把数据做成蓝图信息图，注明来源并核对图表比例。",
            "baoyu_xhs_cards": "用 minimal 风格，把文章拆成3张知识卡，每张一个重点。",
            "canvas_design_art": "围绕主题先写视觉理念，再决定色彩、形态和留白，做概念海报。",
            "yingzao_photo_redesign": "把建筑照片做成编辑海报，保留主体特征与已核实的地点信息。",
        }
        self.assertEqual(set(VISUAL_CRAFT_METHODS), set(expected))
        for sid, brief in expected.items():
            with self.subTest(skill=sid):
                self.assertIn(sid, by_id)
                self.assertEqual(by_id[sid]["status"], "integrated")
                self.assertTrue(by_id[sid]["source"]["url"].startswith("https://github.com/"))
                selected = attach({"original": brief}, "poster")
                self.assertEqual(selected["visualCraft"]["id"], sid)
                self.assertIn(sid, [s["id"] for s in selected["skills"]])
                # Disabling in Admin switches turns routing off cleanly.
                disabled = attach({"original": brief}, "poster", overrides={sid: {"enabled": False}})
                self.assertNotIn("visualCraft", disabled)
                self.assertNotIn(sid, [s["id"] for s in disabled["skills"]])

    def test_negation_blocks_excluded_craft_skill_and_style(self):
        negated = attach({"original": "给新店做张海报，不要日式留白，也不要蓝图信息图。"}, "poster")
        self.assertNotIn("visualCraft", negated)
        self.assertIsNone(design.requested_style("做一张海报，不要日式留白，不要Swiss风"))
        self.assertEqual(design.requested_style("把内容做成日式留白海报"), "quiet-light")
        self.assertEqual(design.requested_style("把建筑照片做成编辑海报"), "photo-grid")
        self.assertEqual(design.requested_style("围绕主题先写视觉理念，做概念海报"), "editorial")
        self.assertEqual(design.requested_style("把文章做成3张 Swiss 风图文"), "swiss")

    def test_full_poster_prompt_and_model_review_apply_craft_guards(self):
        cases = [
            ("把内容做成日式留白海报，突出主标题，减少装饰。", "严禁把文字画成网页按钮"),
            ("围绕主题先写视觉理念，再决定色彩、形态和留白。", "90% 视觉表达"),
            ("把建筑照片做成编辑海报，保留主体特征与已核实的地点信息。", "地点文字仅限已核实信息"),
            ("用真实截图，把文章做成3张 Swiss 风图文，先确认每页文案。", "真实截图按原比例装框"),
        ]
        for brief, expected_phrase in cases:
            with self.subTest(brief=brief):
                plan = {
                    "original": brief,
                    "subject": "示例主题",
                    "profile": {},
                    "output": {"width": 1080, "height": 1440, "ratio": "portrait"},
                    "visualSource": "photograph",
                }
                attach(plan, "poster")
                prompt = full_poster_prompt(plan, {"title": "秋日茶会"})
                self.assertIn(expected_phrase, prompt)
                self.assertIn("「秋日茶会」", prompt)

        # Even without commercialVisuals, visualCraft triggers appearance review in model_poster.deliver.
        plan = {
            "original": "给家人做一张日式留白生日请柬，突出主标题，减少装饰，不要广告海报。",
            "profile": {},
            "output": {"width": 400, "height": 480},
        }
        attached = attach(plan, "poster")
        self.assertNotIn("commercialVisuals", attached)
        self.assertEqual(attached["visualCraft"]["id"], "poster_style_explore")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            def fake_render(stage, selection, prompt, original, output):
                stage.mkdir()
                Image.new("RGB", (400, 480), "#f8f5ee").save(stage / "model-poster.png")

            with patch.object(model_poster, "render_draft", side_effect=fake_render), patch.object(
                model_poster, "review_words", return_value={"status": "matched", "reason": "文字齐全。"}
            ), patch.object(model_poster.model, "route", return_value={"model": "reviewer"}), patch.object(
                model_poster.model, "routed_chat", return_value=({"status": "pass", "reason": "留白克制，主标题突出。"}, "reviewer")
            ) as reviewed:
                report = model_poster.deliver(folder, {}, plan, {"title": "秋日小聚", "fullPosterPrompt": "prompt"}, None)
            self.assertEqual(report["appearance"]["status"], "pass")
            self.assertIn(attached["visualCraft"]["qa"], reviewed.call_args.args[1][-1]["content"][0]["text"])

    def test_auto_creation_routes_swiss_series_to_three_page_social_workflow(self):
        route = auto_creation.route_request("用真实截图，把文章做成3张 Swiss 风图文，先确认每页文案。")
        self.assertEqual(route["workflow"], "social")
        self.assertEqual(route["roles"], ["copy", "cover", "detail", "closing"])

    def test_blueprint_and_minimal_series_render_and_api_convert(self):
        client = studio.app.test_client()
        cid = post(client, "agent/conversations").json["id"]

        # Legacy blueprint/series phrases and new story phrases route cleanly into story-driven formats
        r_bp = intent_router.classify_fast("把生普和熟普的数据做成蓝图信息图，注明来源并核对图表比例")
        self.assertEqual((r_bp["intent"], r_bp["visualFormat"]), ("fast_consult", knowledge_visuals.STORY_CONTRAST))
        r_ser = intent_router.classify_fast("用胶片感把文章拆成3张连环故事图")
        self.assertEqual((r_ser["intent"], r_ser["visualFormat"]), ("fast_consult", knowledge_visuals.STORY_SERIES))
        self.assertEqual(knowledge_visuals.default_theme(knowledge_visuals.STORY_SERIES, "用实拍剧照感做3张连环故事图"), "photo")
        self.assertEqual(knowledge_visuals.default_theme(knowledge_visuals.STORY_SERIES, "用胶片感做3张连环故事图"), "film")
        self.assertEqual(knowledge_visuals.default_theme(knowledge_visuals.STORY_CONTRAST), "illustration")
        self.assertEqual(knowledge_visuals.default_theme(knowledge_visuals.STORY_SINGLE), "illustration")

        self.assertIn("knowledge_drawing", [s["id"] for s in knowledge_methods(False, {}, knowledge_visuals.STORY_CONTRAST)["skills"]])
        self.assertIn("knowledge_drawing", [s["id"] for s in knowledge_methods(False, {}, knowledge_visuals.STORY_SERIES)["skills"]])

        card = {
            "mode": "knowledge",
            "title": "生普与熟普喝起来为什么差别这么大",
            "painPoint": "第一次买普洱总分不清生普和熟普，怕买错不合胃口？",
            "keyPoints": [
                "生普茶气鲜爽带微涩，更适合喜欢回甘层次的老茶客。",
                "熟普经渥堆发酵温和醇厚，饭后或晚上喝更顺口。",
                "新手先从试泡对比入手，一口就能分清自己偏爱哪一种。",
            ],
            "sourceCaption": "来源：门店日常品茶笔记",
        }
        # Legacy targetKind="knowledge_blueprint" transparently upgrades to story_contrast (illustration comic default)
        bp_res = post(client, "agent/consult/convert", card=card, targetKind="knowledge_blueprint", conversation=cid)
        self.assertEqual(bp_res.status_code, 200, bp_res.json)
        bp = bp_res.json["knowledgeCard"]
        self.assertEqual(bp["format"], "story_contrast")
        self.assertEqual(bp["theme"], "illustration")

        with client.get(bp["imageUrl"], headers={"X-Trupic-Native": "1"}) as resp:
            self.assertEqual(resp.status_code, 200)
            with Image.open(io.BytesIO(resp.data)) as im:
                self.assertEqual(im.size, (900, 1200))
        with client.get(bp["svgUrl"], headers={"X-Trupic-Native": "1"}) as resp:
            self.assertEqual(resp.status_code, 200)
            svg_root = ElementTree.fromstring(resp.data)
            svg_text = "".join(svg_root.itertext())
            self.assertIn("门店日常品茶笔记", svg_text)
        with client.get(bp["drawingUrl"], headers={"X-Trupic-Native": "1"}) as resp:
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(json.loads(resp.data)["type"], "excalidraw")

        # 3-slide sequential story series & style switch to film
        ser_res = post(client, "agent/consult/convert", card=card, targetKind="story_series", conversation=cid)
        self.assertEqual(ser_res.status_code, 200, ser_res.json)
        series = ser_res.json["knowledgeCard"]
        self.assertEqual(series["format"], "story_series")
        self.assertEqual(series["theme"], "illustration")
        self.assertEqual(len(series["pages"]), 3)
        for p in series["pages"]:
            with client.get(p["imageUrl"], headers={"X-Trupic-Native": "1"}) as resp:
                self.assertEqual(resp.status_code, 200)
                with Image.open(io.BytesIO(resp.data)) as im:
                    self.assertEqual(im.size, (900, 1200))

        film_res = post(client, "agent/consult/convert", card=card, targetKind="story_series", theme="film", conversation=cid)
        self.assertEqual(film_res.status_code, 200, film_res.json)
        self.assertEqual(film_res.json["knowledgeCard"]["theme"], "film")
        self.assertEqual(len(film_res.json["knowledgeCard"]["pages"]), 3)


if __name__ == "__main__":
    unittest.main()
