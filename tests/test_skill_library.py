"""Skill routing honors media, negation and executable capability boundaries."""

import unittest

from server.skill_library import attach, catalog, snapshot
from server.skill_catalog import SKILLS


class SkillLibraryTests(unittest.TestCase):
    def test_moment_method_uses_observed_product_and_an_actual_exchange(self):
        from server.moments import read_photo, concrete_exchange
        plan = {"original": "用实拍商品做今天的朋友圈图文。", "moment": {"note": ""},
                "sourceReview": {"reason": "原图清晰", "visualDetail": {"label": "鼠标按键"}}}
        self.assertIn("moments_poster", [s["id"] for s in attach(plan, "poster")["skills"]])
        read_photo(plan)
        self.assertEqual(plan["subject"], "鼠标")
        self.assertFalse(concrete_exchange({"shareTo": "发给朋友", "reply": "怎么接"}))
        self.assertTrue(concrete_exchange({"shareTo": "每次说再加一列的同事", "reply": "我在 BA 列。"}))

    def test_poster_and_video_methods_are_selected_without_user_skill_choice(self):
        plan = {"original": "给新品做一张封面，不要横幅"}
        result = attach(plan, "poster")
        selected = {item["id"] for item in result["skills"]}
        self.assertIn("poster_design", selected)
        self.assertIn("cover_design", selected)
        self.assertNotIn("banner_design", selected)
        self.assertEqual(attach(plan, "copy")["skills"], [])
        selected = {item["id"] for item in attach(plan, "video")["skills"]}
        self.assertEqual(selected, {"poster_design", "video_storyboard", "trupic-commercial-visuals"})

    def test_commercial_skill_routes_the_requested_output_and_honors_its_switch(self):
        from server.skill_library import COMMERCIAL_SKILL, VISUAL_MODES

        for brief, kind, expected in (
            ("汽车棚拍，想让人看见车漆。", "poster", "product"),
            ("用磁吸充电宝照片做商品详情长页。", "poster", "ecommerce"),
            ("品牌规范卡和应用横幅。", "poster", "brand"),
            ("给门店做一张到店海报。", "poster", "advertising"),
            ("用商品实拍做只拍外观的短片。", "video", "motion"),
        ):
            with self.subTest(brief=brief):
                selected = attach({"original": brief}, kind)
                method = selected["commercialVisuals"]
                self.assertEqual(method["mode"], expected)
                self.assertIn(method["copy"], selected["instructions"]["copy"])
                stage = "image" if kind == "poster" else "video"
                self.assertIn(method["visual"], selected["instructions"][stage])
                self.assertTrue(any(method["qa"] in s for s in selected["instructions"]["qa"]))
        no_case = attach({"original": "给门店做一张到店海报。"}, "poster")
        self.assertEqual(no_case["commercialVisuals"]["visual"], VISUAL_MODES["advertising"]["visual"])
        self.assertNotIn("study", no_case)
        for brief, kind in (("给朋友画一张生日邀请函，不要广告海报。", "poster"), ("汽车棚拍", "copy")):
            self.assertNotIn("commercialVisuals", attach({"original": brief}, kind))
        plan = {"original": "汽车棚拍，要看车漆。"}
        disabled = attach(plan, "poster", overrides={COMMERCIAL_SKILL: {"enabled": False}})
        self.assertNotIn("study", disabled)
        self.assertNotIn("commercialVisuals", disabled)
        self.assertNotIn(COMMERCIAL_SKILL, [s["id"] for s in disabled["skills"]])
        personal = {"original": "给家人做张生日邀请函，不要商品海报。", "profile": {"product": "磁吸充电宝"}}
        self.assertNotIn("commercialVisuals", attach(personal, "poster"))
        original_light = attach({"original": "拍车漆特写，保留原图光。"}, "poster")
        self.assertNotIn("study", original_light)
        self.assertEqual(original_light["commercialVisuals"]["visual"], VISUAL_MODES["product"]["sourceLight"])

    def test_reserves_cannot_be_submitted_as_execution_plans(self):
        for item in catalog():
            if item["status"] == "reserve":
                with self.subTest(skill=item["id"]):
                    with self.assertRaises(ValueError):
                        snapshot([item["id"]])
                    selected = attach({"original": item["name"]}, "poster")
                    self.assertNotIn(item["id"], [s["id"] for s in selected["skills"]])

    def test_snapshots_preserve_revision_and_do_not_mutate_library(self):
        first = snapshot(["poster_design"])
        first["skills"][0]["version"] = "changed"
        first["instructions"]["image"][0] = "changed"
        second = snapshot(["poster_design"])
        self.assertNotEqual(first, second)
        self.assertTrue(second["instructions"]["copy"])
        self.assertTrue(second["instructions"]["image"])
        self.assertFalse(second["skills"][0]["source"]["definitionAvailable"])
        workflows = {
            row["workflow"] for row in catalog() if row["status"] == "workflow"
        }
        self.assertEqual(workflows, set(SKILLS))
