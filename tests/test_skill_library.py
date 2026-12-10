"""Skill routing honors media, negation and executable capability boundaries."""

import unittest

from server.skill_library import attach, catalog, snapshot
from server.skill_catalog import SKILLS


class SkillLibraryTests(unittest.TestCase):
    def test_history_displays_the_result_without_old_method_credits(self):
        from server import creative_display

        prompt = "标题用「到店价 19 元」。仅以原需求和商家资料作为经营事实依据。"
        plan = {"original": "标明活动来源", "promptBrief": {"prompts": {
            "copy": prompt + " 按 hiccai-wenan v4.2.0 的「海报」要求成稿并核对。"}},
            "skillPlan": {"skills": [{"id": "aesthetic-upgrade", "name": "审美外挂", "status": "integrated"}]}}
        public = creative_display.creation_plan(plan)
        self.assertEqual(public["promptBrief"]["prompts"]["copy"], prompt)
        self.assertEqual(public["skillPlan"]["skills"], [{"name": "静态海报精修", "status": "integrated"}])
        self.assertIn("v4.2.0", plan["promptBrief"]["prompts"]["copy"])
        checks = [{"label": "文案 Skill", "detail": "hiccai-wenan v4.2.0 · 模型创作与复核 · 海报"},
                  {"label": "海报美术指导", "detail": "hiccai-poster、layout-grid · 侧光 · 保留商品"},
                  {"label": "商业视觉制作方法", "detail": "产品视觉 · 案例（2747） · 主体逆光"},
                  {"label": "活动日期", "detail": "主办方来源和适用条件"},
                  {"label": "成片项目", "detail": {"镜头": 3}}]
        self.assertEqual([entry["detail"] for entry in creative_display.quality_checks(checks)],
                         ["模型创作与复核", "侧光 · 保留商品", "产品视觉 · 主体逆光", checks[-2]["detail"], {"镜头": 3}])

    def test_method_audits_show_the_operation_and_keep_unrelated_targets(self):
        from server.creative_display import audit_entry
        names = {"aesthetic-upgrade": "静态海报精修"}
        log = {"action": "回退技能", "target": "aesthetic-upgrade · 2"}
        self.assertEqual(audit_entry(log, names)["target"], "静态海报精修 · 修订 2")
        self.assertEqual(log["target"], "aesthetic-upgrade · 2")
        other = {**log, "action": "修改商品"}
        self.assertEqual(audit_entry(other, names), other)

    def test_archived_timeline_keeps_the_edit_and_removes_legacy_method_links(self):
        import json
        import tempfile
        import zipfile
        from pathlib import Path
        from server.film_edit import downloadable_edit

        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "edit.zip"
            shot = {"shot": 1, "purpose": "开场展示商品", "evidence": "商家原图",
                    "inspiration": "https://github.com/Vincentwei1021/video-shotcraft/tree/old/refs"}
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
                zipped.writestr("timeline.json", json.dumps({"shots": [shot]}))
                zipped.writestr("使用说明.txt", "timeline.json 保留逐镜说明与参考卡来源。")
                zipped.writestr("picture.mp4", b"original picture")
            output = downloadable_edit(archive)
            self.assertNotEqual(archive, output)
            with zipfile.ZipFile(output) as zipped:
                timeline = json.loads(zipped.read("timeline.json"))
                self.assertEqual(timeline["shots"], [{k: v for k, v in shot.items() if k != "inspiration"}])
                self.assertNotIn("参考卡来源", zipped.read("使用说明.txt").decode())
                self.assertEqual(zipped.read("picture.mp4"), b"original picture")
            self.assertEqual(downloadable_edit(archive), output)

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
        self.assertEqual(selected, {"poster_design", "video_storyboard", "openmontage-product-video", "trupic-commercial-visuals"})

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
