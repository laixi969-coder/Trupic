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
