import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageColor, ImageDraw

from test_workflows import post, studio, submit_with_copy
from server import background, model_poster, reference_style
from server.photo_grid import grid_layout
from server.typography import Typesetter


def png(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    stream.seek(0)
    return stream


def reference():
    image = Image.new("RGB", (360, 360), "#E8E0D0")
    draw = ImageDraw.Draw(image)
    for x in range(0, 360, 8):
        draw.rectangle((x, 220, x + 3, 359), fill="#25211A")
    draw.rectangle((0, 335, 89, 359), fill="#BE221F")
    return image


class ReferenceStyleTests(unittest.TestCase):
    def setUp(self):
        self.c = studio.app.test_client()
        self.c.get("/api/state")

    def upload(self, image, **fields):
        with patch.dict(os.environ, {"TRUPIC_CUTOUT": "/missing"}):
            return self.c.post("/api/assets", data={"image": (png(image), "隔壁品牌限时99元.png"), **fields})

    def test_measured_palette_and_quiet_side_control_actual_geometry(self):
        style = reference_style.extract(png(reference()))
        self.assertEqual(style["palette"][0]["hex"], "#E8E0D0")
        self.assertEqual(style["accent"], "#BE221F")
        self.assertAlmostEqual(sum(s["percent"] for s in style["palette"]), 100)
        self.assertEqual(style["quietY"], "top")
        copy = {"title": "新款到了", "body": "店内可试", "cta": ""}
        for mode in ("bleed", "framed"):
            photo, entries = grid_layout((400, 520), Typesetter(), "", copy, "", mode, "title", style=style)
            self.assertLess(entries[-1][-1][3], photo[1])
        flat = Image.new("RGBA", (100, 100), (255, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "可辨认"):
            reference_style.extract(png(flat))
        ImageDraw.Draw(flat).rectangle((40, 40, 59, 59), fill="#303030")
        mono = reference_style.extract(png(flat))
        self.assertEqual(mono["palette"], [{"hex": "#303030", "percent": 100}])
        self.assertIsNone(mono["accent"])
        self.assertIsNone(mono["quietY"])

    def test_saved_style_is_scoped_reused_and_visible_on_both_exports(self):
        image = reference()
        self.assertEqual(self.upload(image, purpose="style").status_code, 400)
        asset = self.upload(image, purpose="style", authorized="true").json
        style = asset["styleProfile"]
        ref = {"role": "style", "id": asset["id"], "authorized": True}
        req = dict(brief="给茶店做两张海报", deliveryMode="image", imageCount=2, ratio="portrait", references=[ref])
        self.assertEqual(post(studio.app.test_client(), "creations/plan", **req).status_code, 404)
        for bad in ([{**ref, "authorized": False}], [ref, {**ref, "role": "color"}]):
            self.assertEqual(post(self.c, "creations/plan", **{**req, "references": bad}).status_code, 400)
        with Image.open("server/scenes/matcha.webp") as product:
            product_id = self.upload(product).json["id"]
        with patch.object(reference_style, "extract", side_effect=AssertionError("should use saved profile")):
            q = post(self.c, "creations/plan", **req, asset=product_id, assetMode="original").json
            replan = post(self.c, "creations/plan", **{**req, "brief": "给新到的书做海报"}).json
        for quote in (q, replan):
            self.assertTrue(quote["ready"], quote)
            for row in studio.quotes.loads(quote["quote"])["items"]:
                plan = row["spec"]["plan"]
                self.assertNotIn("隔壁品牌", json.dumps(plan, ensure_ascii=False))
                self.assertNotIn("参考图色板", plan["promptBrief"]["prompts"]["copy"])
                if row["role"] != "copy":
                    self.assertEqual(reference_style.from_plan(plan), style)
                    self.assertIn(style["accent"], plan["promptBrief"]["prompts"]["image"])
        with patch.object(studio.pool, "submit"):
            run = submit_with_copy(self.c, "creations", quote=q["quote"], confirmedCost=q["cost"], requestKey="style-test").json
            for item in run["items"]:
                studio.produce(item["job"])
        for item in self.c.get("/api/creations/" + run["id"]).json["items"]:
            self.assertEqual(item["state"], "complete", item["error"])
            if item["kind"] != "poster":
                continue
            version = self.c.get("/api/works/" + item["work"]).json["versions"][0]
            self.assertEqual(version["asset"], product_id)
            self.assertIn(style["accent"], version["fullPosterPrompt"])
            with self.c.get(version["poster"]) as response, Image.open(io.BytesIO(response.data)) as poster:
                self.assertEqual(poster.getpixel((0, 0)), ImageColor.getrgb(style["palette"][0]["hex"]))
                colors = poster.getcolors(poster.width * poster.height)
                self.assertGreater(next((n for n, rgb in colors if rgb == ImageColor.getrgb(style["accent"])), 0), 100)

    def test_existing_upload_can_be_saved_without_a_migration(self):
        asset = self.upload(reference()).json
        self.assertNotIn("styleProfile", asset)
        q = post(self.c, "creations/plan", brief="给花店做海报",
                 references=[{"id": asset["id"], "role": "style", "authorized": True}]).json
        saved = self.c.get("/api/state").json["assets"][0]["styleProfile"]
        self.assertEqual(saved, reference_style.from_plan(studio.quotes.loads(q["quote"])["items"][-1]["spec"]["plan"]))

    def test_cloud_background_and_model_review_receive_the_same_style(self):
        style = reference_style.extract(png(reference()))
        plan = dict(subject="茶杯", goal="到店", angle="日常分享", shot="杯口", profile={}, original="茶杯海报",
                    posterArt={"composition": "photo-grid"}, autoCreation=True, output={"width": 360, "height": 360},
                    references=[{"role": "style", "styleProfile": style}])
        config = dict(url="https://example.invalid/images/generations", model="fixture", key="")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            product = folder / "original.png"
            reference().save(product)
            with patch.object(background, "request_generation", return_value=png(reference()).getvalue()) as generate:
                background.generate_scene(config, folder / "work/1", plan, product, "poster", True, True)
            self.assertIn(style["accent"], generate.call_args.args[2]["prompt"])
            self.assertNotIn("image", generate.call_args.args[2])

            def render(stage, selection, prompt, original, output):
                self.assertEqual(original, product)
                stage.mkdir()
                reference().save(stage / "model-poster.png")

            with patch.object(model_poster, "render_draft", side_effect=render), patch.object(
                model_poster, "review_words", return_value={"status": "matched", "reason": "已核对"}
            ), patch.object(model_poster, "review_appearance", return_value={"status": "pass", "reason": "一致"}) as review:
                model_poster.deliver(folder, {}, plan, {"title": "茶杯", "fullPosterPrompt": "茶杯海报"}, product)
            self.assertEqual(review.call_args.args[1], product)
            self.assertIn(style["accent"], review.call_args.args[2]["visual"])
