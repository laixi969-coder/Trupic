"""Regression checks for omissions found while inspecting real skill exports."""

import tempfile
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from server.campaign import storyboard
from server.skill_render import render_product
from server.typography import Typesetter


class SkillLayoutTests(unittest.TestCase):
    def test_all_published_course_methods_are_selectable_for_their_media(self):
        from server.skill_library import STUDIES, study_for

        guide = (Path(__file__).resolve().parents[1] / "docs/research/super-i-commercial-visuals.md").read_text()
        index = guide.split("## 逐课索引", 1)[1]
        documented = set(re.findall(r"super-i\.cn/info-(\d+)\.html", index))
        self.assertEqual({s["id"] for s in STUDIES}, documented - {"2735"})
        self.assertEqual(len(STUDIES), 97)
        for study in STUDIES:
            self.assertIn(study["observation"], index)
            self.assertIn(study["source"], index)
            for kind, media in (("poster", "image"), ("video", "video")):
                if study["media"] in (media, "both"):
                    with self.subTest(study=study["id"], kind=kind):
                        for brief in ("照课程" + study["id"] + "的做法", "借鉴「" + study["title"] + "」"):
                            self.assertEqual(study_for({"original": brief}, kind)["id"], study["id"])

    def test_course_changes_the_production_direction_and_respects_visual_constraints(self):
        from server.art_direction import product_light
        from server.skill_library import attach, study_for
        from server.prompt_agent import full_poster_prompt

        plan = dict(original="为耳机做一张海报，请参考课例2747。", subject="耳机", profile={},
                    output={"width": 1080, "height": 1440}, visualSource="photograph")
        selected = attach(plan, "poster")
        self.assertEqual(product_light(plan), "rim")
        direction = selected["study"]["direction"]
        self.assertIn(direction, selected["instructions"]["image"])
        self.assertTrue(any(direction in s for s in selected["instructions"]["qa"]))
        approved = "把耳机递给桌对面的同事，让两个人的视线落在耳罩上。"
        prompt = full_poster_prompt(plan, {"title": "听听这一段", "visualIdea": approved})
        self.assertIn(approved, prompt)
        self.assertEqual(prompt.count(direction), 1)
        self.assertEqual(full_poster_prompt(plan, {"title": "听听这一段", "visualIdea": direction}).count(direction), 1)
        self.assertEqual(study_for(dict(original="请做商品详情长页，商品是磁吸充电宝。"), "poster")["id"], "2780")
        self.assertIsNone(study_for(dict(original="耳机新品预热，不要逆光剪影。"), "poster"))
        self.assertIsNone(study_for(dict(original="参考课程2747，但不要逆光。"), "poster"))
        self.assertIsNone(study_for(dict(original="请给耳机做张海报。"), "poster"))
        self.assertIsNone(study_for(dict(original="参考穿搭快切"), "poster"))
        self.assertIsNone(study_for(dict(original="这件商品标价2747元。"), "poster"))
        plan["original"] += "只用原片光。"
        self.assertEqual(product_light(plan), "")

    def test_whole_product_photo_uses_its_own_light_and_keeps_source_pixels(self):
        from PIL import ImageChops
        from server.art_direction import first_draft_treatment, product_light
        from server.campaign_frame import photograph
        from server.media import photo_layout_features
        from server.skill_library import attach

        photo = Path(__file__).resolve().parents[1] / "server/scenes/auto.webp"
        plan = dict(original="给轿车做新品预热海报，要看见车漆和车身线条。", visualSource="photograph",
                    design={"selection": "auto"}, photoFeatures=photo_layout_features(photo))
        attach(plan, "poster")
        self.assertEqual(product_light(plan), "gloss")
        style, mode, _ = first_draft_treatment(plan, {"first": "product"})
        self.assertEqual((style, mode), ("photo-grid", "bleed"))
        plan["design"]["photoLayout"] = mode
        plan["posterArt"] = {"composition": style, "productLight": "gloss"}
        scene, box = photograph(plan, photo, None, (405,540), 0, [], False, None,
                                photo_area=(0,0,405,400))
        left, top, right, bottom = box
        with Image.open(photo) as original:
            placed = original.convert("RGB").resize((right-left, bottom-top), Image.Resampling.LANCZOS)
            self.assertIsNone(ImageChops.difference(placed, scene.crop(box)).getbbox())
        self.assertGreater(right - left, scene.width * .6)
        y = top + (bottom - top) // 6
        inner = scene.getpixel((left, y))
        outer = scene.getpixel((left-1, y))
        self.assertLess(max(abs(a-b) for a, b in zip(inner, outer)), 8)

    def test_visible_product_defect_repairs_the_model_export_even_when_ocr_matches(self):
        from server import model_poster
        from server.skill_library import attach

        plan = {"original": "汽车棚拍，要能看清车漆。", "profile": {}, "output": {"width": 400, "height": 480}}
        method = attach(plan, "poster")["commercialVisuals"]
        copy = {"title": "看侧影猜车", "fullPosterPrompt": method["visual"]}
        feedback = "前轮上方多出标记，请恢复原图连续的车漆面。"
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            photo = folder / "original.png"
            Image.new("RGB", (400, 480), "silver").save(photo)

            def render(stage, selection, prompt, original, output):
                stage.mkdir()
                Image.new("RGB", (400, 480), "blue").save(stage / "model-poster.png")

            with patch.object(model_poster, "render_draft", side_effect=render) as rendered, patch.object(
                model_poster, "review_words", side_effect=lambda *args: {"status": "matched", "reason": "文字齐全。"}
            ), patch.object(model_poster.model, "route", return_value={"model": "reviewer"}), patch.object(
                model_poster.model, "routed_chat", side_effect=[
                    ({"status": "repair", "reason": feedback}, "reviewer"),
                    ({"status": "pass", "reason": "车漆面连续。"}, "reviewer"),
                ]
            ) as reviewed:
                report = model_poster.deliver(folder, {}, plan, copy, photo)
            content = reviewed.call_args.args[1][-1]["content"]
            self.assertEqual(len([v for v in content if v["type"] == "image_url"]), 4)
            self.assertTrue(any("返修前首稿" in v.get("text", "") for v in content))
            self.assertTrue(any("手机列表缩略图" in v.get("text", "") for v in content))
            self.assertIn(plan["skillPlan"]["posterAesthetic"]["qa"], content[0]["text"])
            self.assertIn(method["qa"], content[0]["text"])
            self.assertIn(feedback, rendered.call_args.args[2])
            self.assertEqual((report["attempts"], report["appearance"]["status"]), (2, "pass"))
            self.assertTrue((folder / "model-poster.png").is_file())

    def test_confirmed_information_is_visible_in_each_applicable_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "subject.png"
            source = Image.new("RGBA", (800, 800))
            ImageDraw.Draw(source).rectangle((240, 160, 560, 640), fill="#45613d")
            source.save(path)
            cp = dict(
                title="春山抹茶粉",
                body="11月25日 19:30开播 · 100g罐装 · 48元/罐",
                terms="11月25日至30日，仅限单罐装",
            )
            for role, dims in (
                ("hero", (1080, 1080)),
                ("livecover", (1080, 1920)),
                ("announcement", (1080, 1920)),
                ("detail", (1080, 1440)),
                ("banner", (1920, 1080)),
                ("price", (1080, 1080)),
            ):
                with self.subTest(role=role):
                    ts = Typesetter()
                    ts.audit_text = []
                    render_product(dict(bundleRole=role), cp, path, dims, ts)
                    text = "".join(row[3] for row in ts.audit_text)
                    self.assertIn(cp["title"], text)
                    normalize = lambda v: re.sub(r"[\s·]+", "", v)
                    self.assertIn(normalize(cp["body"]), normalize(text))
                    if role in ("banner", "price"):
                        self.assertIn(cp["terms"], text)
                    self.assertGreaterEqual(min(row[2] for row in ts.audit_text), 27)

    def test_first_draft_changes_reading_order_with_the_merchants_goal(self):
        from server.art_direction import poster_reading

        from server.photo_grid import grid_layout
        cp = dict(title="给牛奶加一点春山", offer="第二件半价", terms="本周末；仅限到店",
                  body="第二件半价；本周末；仅限到店；净含量100g", cta="")
        for dims in ((540, 720), (720, 405)):
            for role, brief, first, mode in (("hero", "抹茶新品上架", "product", "bleed"),
                                             ("campaign", "做周末促销海报", "offer", "framed")):
                plan = dict(original=brief, bundleRole=role, visualSource="photograph")
                reading = poster_reading(plan, cp)
                self.assertEqual(reading["first"], first)
                area, entries = grid_layout(dims, Typesetter(), "", cp, "", mode, first, body=cp["body"])
                for _, _, _, (l, t, r, b) in entries:
                    self.assertTrue(r <= area[0] or b <= area[1] or l >= area[2] or t >= area[3])
                if first == "offer":
                    self.assertEqual([entry[0] for entry in entries[:2]], [cp["offer"], cp["terms"]])
                    self.assertGreater(entries[0][2], entries[1][2])
                    self.assertIn("净含量100g", [entry[0] for entry in entries])
        self.assertEqual(poster_reading(dict(original="新品上架，使用照片编排"), cp)["first"], "product")
        self.assertEqual(poster_reading(dict(original="促销海报，不要突出价格"), cp)["first"], "title")

    def test_transparent_margins_do_not_shrink_the_visible_product(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "subject.png"
            source = Image.new("RGBA", (1000, 1000))
            ImageDraw.Draw(source).rectangle((400, 300, 600, 700), fill="#345a32")
            source.save(path)
            ts = Typesetter()
            ts.audit_text = []
            image, box = render_product(
                dict(bundleRole="white"),
                dict(title="", body="", terms=""),
                path,
                (1080, 1080),
                ts,
            )
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
            # Visible source bounds map to a product 80% of the output's height.
            height = (701 - 300) / 1000 * (box[3] - box[1])
            self.assertAlmostEqual(height, 864, delta=2)

    def test_video_middle_shot_uses_approved_facts_not_example_copy(self):
        plan = dict(
            bundleRole="motion",
            profile={"name": "春山"},
            posterArt={"detail": "不相关的旧示例"},
        )
        cp = dict(
            title="春山抹茶粉",
            body="100g罐装 · 搭配牛奶冲调",
            cta="查看规格",
            offer="48元/罐",
            terms="仅限单罐装",
        )
        shots = storyboard(plan, cp)
        self.assertEqual(shots[1]["line"], cp["body"])
        self.assertEqual(shots[2]["line"], cp["cta"])
        self.assertIn(cp["terms"], shots[2]["caption"])

    def test_middle_shot_frames_off_center_detail_and_separate_identity_mark(self):
        from server.campaign_frame import camera_window, photograph, moving_frame
        from server.visual_review import map_box

        mark = [0.2, 0.70, 0.32, 0.79]
        detail = dict(label="红色拨盘", region=[0.72, 0.15, 0.84, 0.26], source="商家框选")
        plan = dict(bundleRole="motion", profile={}, markedDetail=detail, identityRegion=mark)
        cp = dict(title="看这一处", body="前一代为黑色；活动价129元", cta="查看商品")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "original.png"
            im = Image.new("RGB", (500, 400), "#315d66")
            ImageDraw.Draw(im).rectangle((360, 60, 420, 104), fill="#ef200a")
            im.save(path)
            shot = storyboard(plan, cp, path)[1]
            self.assertEqual((shot["start"], shot["end"], shot["line"]), (3, 6, "红色拨盘"))
            for size in ((288, 512), (512, 288), (360, 360)):
                plate, box = photograph(plan, path, None, size, 2, None, False, None, shot["evidence"])
                for tick in (0, 36, 71):
                    frame = moving_frame(plate, None, 2, tick, "brisk")
                    l, t, r, b = map_box(box, camera_window(size, 2, tick, "brisk"), size)
                    for left, top, right, bottom in (mark, detail["region"]):
                        self.assertTrue(0 <= l + left * (r-l) < l + right * (r-l) <= size[0])
                        self.assertTrue(0 <= t + top * (b-t) < t + bottom * (b-t) <= size[1])
                    pixel = frame.getpixel((round(l + .78 * (r-l)), round(t + .20 * (b-t))))
                    self.assertEqual(pixel, (239, 32, 10))

    def test_local_texture_comes_from_inside_the_visible_product(self):
        from server.shot_detail import product_detail

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "subject.png"
            im = Image.new("RGBA", (400, 300))
            draw = ImageDraw.Draw(im)
            draw.rectangle((170, 75, 360, 249), fill="navy")
            for x in range(190, 271, 5):
                draw.line((x, 105, x, 211), fill="white", width=2)
            im.save(path)
            detail = product_detail({}, path)
            self.assertEqual(detail["label"], "表面纹理")
            x, y, r, b = detail["region"]
            self.assertTrue(.425 < x < r < .9 and .25 < y < b < .84)
            self.assertIsNone(product_detail({"visualSource": "concept"}))

    def test_promotional_price_and_terms_share_a_mobile_reading_area(self):
        from server.visual_review import mobile_offer_check
        cp = dict(title="周末来听一首", body="黑色头戴耳机", offer="周末到店价99元",
                  terms="仅限到店；周日闭店前", cta="到店试听。")
        photo = Path(__file__).resolve().parents[1] / "server/scenes/commerce.webp"
        for role, dims in (("campaign",(1080,1440)), ("price",(1080,1080)), ("banner",(1920,1080))):
            with self.subTest(role=role):
                ts = Typesetter()
                ts.audit_text = []
                render_product(dict(bundleRole=role), cp, photo, dims, ts)
                self.assertEqual(ts.offer_group, (cp["offer"], cp["terms"]))
                self.assertIsNone(mobile_offer_check(ts.audit_text, dims[0], *ts.offer_group))
                missing_terms = [entry for entry in ts.audit_text if entry[3] != cp["terms"]]
                self.assertIsNotNone(mobile_offer_check(missing_terms, dims[0], *ts.offer_group))
