import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

import test_workflows  # noqa: F401  Initialize the isolated store before importing server modules.
from server import model_poster, poster_quality, poster_reflow


class PosterRepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = dict(original="价格优先，保留品牌底色", profile={}, brandKit={"color": "#164B40"},
                         output={"width": 600, "height": 800, "dpi": 300})
        self.copy = dict(title="一口新绿", offer="18元", terms="仅限周五", fullPosterPrompt="完整海报")

    def test_repeated_caption_is_removed_without_changing_any_other_pixel(self):
        def render(stage, *args):
            stage.mkdir()
            image = Image.new("RGB", (600, 800), "#164B40")
            draw = ImageDraw.Draw(image)
            draw.rectangle((350, 100, 550, 760), fill="olive")
            for y in (30, 590):
                draw.text((30, y), "ICED MATCHA LATTE", fill="white", font_size=18)
            image.save(stage / "model-poster.png")

        self.copy.update(englishAccent="ICED MATCHA LATTE")
        self.plan.update(posterOutput="model")
        rows = [dict(text=s, confidence=.99, box=box) for s, box in [
            ("ICED MATCHA LATTE", [25, 26, 242, 55]), ("18元", [30, 100, 240, 220]),
            ("仅限周五", [30, 230, 190, 260]), ("一口新绿", [30, 380, 265, 440]),
            ("ICED MATCHA LATTE", [25, 588, 242, 612])]]
        with patch.object(model_poster, "render_draft", side_effect=render) as draw, patch(
            "server.merchant_offer._ocr", side_effect=[[rows], [rows[:-1]]]
        ), patch.object(model_poster, "review_appearance", return_value={"status": "pass"}):
            report = model_poster.deliver(self.folder, {}, self.plan, self.copy, None)
        self.assertEqual(draw.call_count, 1)
        self.assertEqual(report["comparison"]["selected"], "repair")
        with Image.open(self.folder / "model-draft/model-poster.png") as before, Image.open(self.folder / "model-poster.png") as after:
            change = ImageChops.difference(before, after).getbbox()
            self.assertIsNotNone(change)
            self.assertGreaterEqual(change[1], 588)
            self.assertLessEqual(change[3], 612)
            self.assertEqual(after.crop((25, 588, 242, 612)).getcolors(), [(217*24, (22, 75, 64))])

    def test_small_visual_fix_uses_the_draft_and_only_accepts_the_repaired_area(self):
        photo = self.folder / "original.png"
        Image.new("RGB", (600, 800), "red").save(photo)
        def render(stage, selection, prompt, ref, output):
            stage.mkdir()
            if stage.name == "model-repair":
                self.assertEqual(ref, self.folder / "model-draft/model-poster.png")
                self.assertIn("右上", prompt)
            Image.new("RGB", (600, 800), "blue" if ref == photo else "white").save(stage / "model-poster.png")
        with patch.object(model_poster, "render_draft", side_effect=render), patch.object(
            model_poster, "review_words", return_value={"status":"matched", "reason":"ok"}
        ), patch.object(model_poster, "review_appearance", side_effect=[
            {"status":"repair", "reason":"去掉右上污点", "box":[.8, .05, .95, .15]}, {"status":"pass"}
        ]):
            self.plan["original"] = "商品优先"
            result = model_poster.deliver(self.folder, {}, self.plan, self.copy, photo)
        self.assertEqual(result["comparison"]["selected"], "repair")
        with Image.open(self.folder / "model-draft/model-poster.png") as before, Image.open(self.folder / "model-poster.png") as after:
            self.assertEqual(ImageChops.difference(before, after).getbbox(), (480, 40, 570, 120))

    def test_slanted_baseline_does_not_inflate_type_size_or_shrink_the_crop(self):
        path = self.folder / "draft.png"
        Image.new("RGB", (1080, 1440)).save(path)
        # Actual detector measurements from the curved caption and its price.
        rows = [{"text": "趁热咬一口", "box": [17, 404, 451, 642], "lineHeight": 154, "confidence": .99},
                {"text": "12元", "box": [693, 71, 956, 271], "lineHeight": 196, "confidence": .99}]
        copy = dict(title="趁热咬一口", offer="12元")
        for size, should_repair in ((196, False), (130, True)):
            rows[1]["lineHeight"] = size
            with patch("server.merchant_offer._ocr", return_value=[rows]):
                report = model_poster.review_words(path, None, list(copy.values()))
            self.assertAlmostEqual(report["regions"][0]["box"][1], 404/1440, places=5)
            layout = poster_quality.inspect_layout(path, dict(original="价格优先"), copy, report)
            self.assertEqual(bool(layout["issues"]), should_repair)

    def test_a_vision_pass_does_not_override_price_or_color_regressions(self):
        for case in ("price", "color", "terms", "tie"):
            with self.subTest(case=case):
                def render(stage, *args):
                    stage.mkdir(exist_ok=True)
                    color = "#252E13" if case == "color" and stage.name == "model-repair" else "#164B40"
                    Image.new("RGB", (600, 800), color).save(stage / "model-poster.png")
                def report(height, terms_y=.44):
                    return dict(status="matched",reason="文字齐全", regions=[
                        {"text":"18", "box":[.1,.2,.3,.2+height]}, {"text":"一口新绿", "box":[.1,.5,.45,.6]},
                        {"text":"仅限周五", "box":[.1,terms_y,.3,terms_y+.04]}])
                with patch.object(model_poster, "render_draft", side_effect=render), patch.object(
                    model_poster, "review_words", side_effect=[
                        report(.22), report(.1 if case=="price" else .22, .9 if case=="terms" else .44)]
                ), patch.object(model_poster, "review_appearance", side_effect=[
                    dict(status="repair", reason="杯口不清楚"),dict(status="repair" if case=="tie" else "pass",reason="复核")
                ]):
                    self.plan["modelPoster"] = {"model":"test"}
                    _, visual = model_poster.deliver_primary(self.folder, self.plan, self.copy, None)
                self.assertEqual(visual["status"], "blocked")
                self.assertEqual(visual["modelReview"]["comparison"]["selected"], "draft")
                self.assertTrue((self.folder/"model-poster.png").samefile(self.folder/"model-draft/model-poster.png"))

    def test_brand_accent_is_not_a_background_order(self):
        for brief in ("品牌色点缀", "不要品牌底色", "标题「品牌背景」"):
            self.assertIsNone(poster_reflow.brand_background(dict(self.plan, original=brief)))
        for box in (None, [.8,0,.1,.2], [0,0,1,1], ["1",0,1,1], [0,0,1,2]):
            self.assertFalse(poster_quality.local_box(box))

    def test_amount_and_unit_stay_together_across_columns_at_half_scale(self):
        path = self.folder / "proof.png"
        Image.new("RGB", (1080, 1440), "white").save(path)
        for x, expected in ((175, "matched"), (450, "review")):
            rows = [dict(text=t, box=b, confidence=.99) for t, b in (
                ("12", [28, 40, 197, 168]), ("趁热咬一口", [271, 51, 511, 109]),
                ("元", [x, 96, x+73, 160]), ("仅限早市", [42, 162, 228, 219]))]
            with patch("server.merchant_offer._ocr", side_effect=[[[]], [rows]]):
                report = model_poster.review_words(path, None, ["趁热咬一口", "12元", "仅限早市"])
            self.assertEqual(report["status"], expected)

    def test_reframing_the_product_is_not_a_local_patch(self):
        box = [.65, .1, 1., .7]
        self.assertTrue(poster_quality.local_box(box, "清理右侧污渍"))
        self.assertFalse(poster_quality.local_box(box, "右侧耳罩被裁切，整体缩小耳机或向左平移构图"))

    def test_p10_contrast_catches_isoluminant_and_highlight_washout_without_false_positives(self):
        # 1. Isoluminant red text on medium blue backdrop (high RGB diff, ~1.1:1 grayscale luminance).
        iso_path = self.folder / "isoluminant.png"
        iso = Image.new("RGB", (600, 800), "#1E88E5")
        draw = ImageDraw.Draw(iso)
        draw.rectangle((70, 120, 490, 210), fill="#1E88E5")
        for x in range(80, 460, 42):
            draw.rectangle((x, 132, x + 22, 198), fill="#E53935")
        iso.save(iso_path)
        report = dict(status="matched", regions=[{"text": "夏日冰萃", "box": [70 / 600, 120 / 800, 490 / 600, 210 / 800]}])
        layout = poster_quality.inspect_layout(iso_path, dict(original="新品上新"), dict(title="夏日冰萃"), report)
        self.assertTrue(layout["issues"], layout)
        self.assertIn("等明度", layout["issues"][0])
        self.assertLess(layout["contrast"]["minRatio"], poster_quality.MIN_TEXT_CONTRAST)

        # 2. Local highlight washout: white strokes clear on left dark side, washed out on right white glare.
        glare_path = self.folder / "glare.png"
        glare = Image.new("RGB", (600, 800), "#14181F")
        gdraw = ImageDraw.Draw(glare)
        gdraw.rectangle((320, 100, 560, 230), fill="#F2F2F2")
        for x in range(80, 480, 40):
            gdraw.rectangle((x, 130, x + 18, 196), fill="#FFFFFF")
        glare.save(glare_path)
        layout_glare = poster_quality.inspect_layout(glare_path, dict(original="新品上新"), dict(title="夏日冰萃"), report)
        self.assertTrue(layout_glare["issues"], layout_glare)
        self.assertIn("杂纹", layout_glare["issues"][0])

        # 3. Clean dark strokes inside a white card on dark canvas must produce zero false positives.
        card_path = self.folder / "card.png"
        card = Image.new("RGB", (600, 800), "#14181F")
        cdraw = ImageDraw.Draw(card)
        cdraw.rectangle((66, 116, 494, 214), fill="#FAF8F5")
        for x in range(80, 460, 42):
            cdraw.rectangle((x, 132, x + 22, 198), fill="#181818")
        card.save(card_path)
        layout_card = poster_quality.inspect_layout(card_path, dict(original="新品上新"), dict(title="夏日冰萃"), report)
        self.assertEqual(layout_card["issues"], [])
        self.assertGreaterEqual(layout_card["contrast"]["minRatio"], 8.0)

        # 4. choose() blocks a repair that degrades clean draft text contrast.
        draft = dict(status="matched", appearance={"status": "repair"}, layout={"issues": [], "contrast": {"minRatio": 9.5, "label": "主标题"}})
        repaired = dict(status="matched", appearance={"status": "pass"}, layout={"issues": [], "contrast": {"minRatio": 1.6, "label": "主标题"}})
        chosen, why = poster_quality.choose([draft, repaired])
        self.assertEqual(chosen, 0)
        self.assertIn("对比度", why)

    def test_best_p10_ink_handles_mixed_highlight_patches_and_yen_price_prefix(self):
        # Patch with 60% dark background and 40% bright highlight: white ink has low P10 contrast over the glare.
        mixed = Image.new("RGB", (40, 20), "#181818")
        ImageDraw.Draw(mixed).rectangle((24, 0, 40, 20), fill="#F5F5F5")
        self.assertLess(poster_quality.p10_contrast(mixed, "#FFFFFF"), 1.5)
        # Uniform dark patch still picks light ink cleanly; empty candidates fall back safely.
        dark = Image.new("RGB", (20, 20), "#1A1A1A")
        self.assertEqual(poster_quality.best_p10_ink(dark, ["#222222", "#FFF8EE"]), "#FFF8EE")
        self.assertEqual(poster_quality.best_p10_ink(dark, []), "#000000")

        # Price with currency prefix ¥ is recognized for price-to-title ratio check.
        path = self.folder / "yen.png"
        Image.new("RGB", (600, 800), "#FAF7F2").save(path)
        report = dict(status="matched", regions=[
            {"text": "¥18", "box": [0.1, 0.1, 0.35, 0.2], "lineHeight": 0.1},
            {"text": "一口新绿", "box": [0.1, 0.3, 0.5, 0.42], "lineHeight": 0.12},
        ])
        layout = poster_quality.inspect_layout(path, dict(original="价格优先"), dict(title="一口新绿", offer="特价18元"), report)
        self.assertIn("priceToTitle", layout)
        self.assertTrue(layout["issues"])

