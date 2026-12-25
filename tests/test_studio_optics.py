"""Verify commercial studio optics, pixel-fidelity invariants, CJK typography禁则,
and empty-scene prompt alignment."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from server import background, creative, print_material, studio_optics
from server.formats import output_spec
from server.typography import CLOSING, OPENING, Typesetter


class StudioOpticsTests(unittest.TestCase):
    def test_decontaminate_preserves_opaque_core_and_removes_fringe_spill(self):
        arr = np.zeros((100, 100, 4), dtype=np.uint8)
        fg = np.array([200, 40, 30], dtype=np.uint8)
        bg = np.array([20, 240, 40], dtype=np.uint8)
        arr[20:80, 20:80, :3] = fg
        arr[20:80, 20:80, 3] = 255
        # Stray segmentation dust (alpha <= 4) should be cleaned to 0.
        arr[5, 5] = (20, 240, 40, 3)
        for ring, alpha_val in ((1, 160), (2, 70)):
            af = alpha_val / 255.0
            blended = np.round(fg * af + bg * (1.0 - af)).astype(np.uint8)
            for y in range(20 - ring, 80 + ring):
                for x in range(20 - ring, 80 + ring):
                    if arr[y, x, 3] == 0:
                        arr[y, x, :3] = blended
                        arr[y, x, 3] = alpha_val

        src = Image.fromarray(arr, mode="RGBA")
        cleaned = studio_optics.decontaminate_cutout(src)
        c_arr = np.asarray(cleaned)

        # Every opaque interior pixel (alpha >= 245) must stay 100% bit-for-bit identical.
        self.assertEqual(
            int(np.abs(c_arr[20:80, 20:80].astype(int) - arr[20:80, 20:80].astype(int)).max()),
            0,
        )
        # Stray dust alpha <= 4 removed.
        self.assertEqual(int(c_arr[5, 5, 3]), 0)
        # Semi-transparent fringe background color spill drops sharply (>= 75%).
        fringe = (arr[:, :, 3] > 4) & (arr[:, :, 3] < 245)
        mae_before = float(np.abs(arr[fringe, :3].astype(float) - fg).mean())
        mae_after = float(np.abs(c_arr[fringe, :3].astype(float) - fg).mean())
        self.assertLess(mae_after, mae_before * 0.25)

    def test_composite_studio_subject_preserves_core_and_anchors_shadow_under_base(self):
        w, h = 360, 480
        subj = Image.new("RGBA", (120, 180), (0, 0, 0, 0))
        ImageDraw.Draw(subj).rectangle((10, 10, 110, 170), fill=(195, 58, 36, 255))
        backdrop = studio_optics.studio_backdrop_set(
            (w, h), subj, subject_bottom_ratio=340 / h, seed_text="cup-anchor"
        )
        pos = (60, 160)
        scene, shadow_rgba, final_placed = studio_optics.composite_studio_subject(
            backdrop, subj, pos
        )

        # Opaque interior pixels in composited scene remain exact (195, 58, 36).
        core_crop = np.asarray(scene.crop((pos[0] + 15, pos[1] + 15, pos[0] + 105, pos[1] + 165)))
        self.assertTrue(np.all(core_crop == np.array([195, 58, 36], dtype=np.uint8)))
        self.assertEqual(final_placed.size, subj.size)

        # Physical contact/cast shadow concentrates right beneath the actual base (y=330),
        # and does not stain the distant upper-left corner.
        sh_a = np.asarray(shadow_rgba.getchannel("A"))
        base_shadow = float(sh_a[325:345, 70:170].mean())
        far_corner = float(sh_a[0:40, 0:40].mean())
        self.assertGreater(base_shadow, 25.0)
        self.assertEqual(far_corner, 0.0)

    def test_studio_backdrop_set_adapts_dark_and_light_brand_harmonies(self):
        green_cup = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
        ImageDraw.Draw(green_cup).rectangle((20, 20, 100, 100), fill=(92, 138, 62, 255))

        # Deep forest brand color -> lush velvety dark studio with true green hue (not grey).
        dark_set = studio_optics.studio_backdrop_set(
            (360, 480), green_cup, brand_color="#2f5a41", seed_text="forest"
        )
        d_arr = np.asarray(dark_set, dtype=float)
        d_mean = d_arr.mean(axis=(0, 1))
        self.assertLess(studio_optics._luma_rgb(d_mean), 0.35)
        self.assertGreater(d_mean[1], d_mean[0] + 8.0)
        self.assertGreater(d_mean[1], d_mean[2] + 5.0)

        # No dark brand override -> bright botanical warm-stone studio with tabletop horizon depth.
        light_set = studio_optics.studio_backdrop_set(
            (360, 480), green_cup, seed_text="travertine"
        )
        l_arr = np.asarray(light_set, dtype=float)
        self.assertGreater(studio_optics._luma_rgb(l_arr.mean(axis=(0, 1))), 0.65)
        # Upper lit wall is brighter than the lower matte tabletop plane.
        self.assertGreater(float(l_arr[:180].mean()), float(l_arr[380:].mean()) + 4.0)

    def test_render_editorial_surface_preserves_luminance_and_adds_grain(self):
        for paper_rgb, is_dark in (((245, 241, 232), False), ((24, 26, 24), True)):
            surf = studio_optics.render_editorial_surface(
                (320, 400), paper_rgb, accent_rgb=(120, 80, 45), seed_text="paper", dark=is_dark
            )
            arr = np.asarray(surf, dtype=float)
            self.assertGreater(float(arr.std()), 0.8)
            drift = abs(studio_optics._luma_rgb(arr.mean(axis=(0, 1))) - studio_optics._luma_rgb(paper_rgb))
            self.assertLess(drift, 0.05)

    def test_draw_photo_elevation_shadow_never_touches_inside_photo_rect(self):
        base = Image.new("RGB", (360, 440), (242, 238, 230))
        rect = (60, 80, 260, 320)
        elevated = studio_optics.draw_photo_elevation_shadow(base, rect, dark_ground=False)

        # 0 pixel difference inside photo_rect.
        self.assertIsNone(ImageChops.difference(base.crop(rect), elevated.crop(rect)).getbbox())
        # Visible soft drop shadow just outside the bottom-right perimeter.
        outside_patch = np.asarray(elevated.crop((70, 322, 264, 334)), dtype=float)
        self.assertLess(float(outside_patch.mean()), 232.0)

    def test_cjk_typography_prevents_orphan_opening_punctuation_and_split_prices(self):
        ts = Typesetter()
        lines_open = ts.wrap("今日特供《春日》限定饮品", 36, "body", 190)
        self.assertTrue(len(lines_open) >= 2)
        for ln in lines_open:
            self.assertNotIn(ln[-1], OPENING, f"Orphan opening punctuation in {lines_open}")
            self.assertNotIn(ln[0], CLOSING, f"Orphan closing punctuation in {lines_open}")

        # Even when a closing bracket triggers pullback, opening bracket must pull with it.
        lines_tight = ts.wrap("推出《春》礼盒", 36, "body", 148)
        for ln in lines_tight:
            self.assertNotIn(ln[-1], OPENING, f"Orphan opening punctuation in {lines_tight}")

        lines_price = ts.wrap("今日到店专享价 ¥19.90/杯 每人限购两杯", 32, "body", 240)
        self.assertTrue(
            any("¥19.90/杯" in ln for ln in lines_price),
            f"Price+unit token split across lines: {lines_price}",
        )

        # Print material _wrap_px shares the same atomic price+unit & opening-punctuation protection.
        font = print_material._pil_font(print_material.SANS_FONT_PATH, 32)
        pm_open = print_material._wrap_px("今日特供《春日》限定饮品", font, 175, max_lines=4)
        for ln in pm_open:
            self.assertNotIn(ln[-1], print_material.NO_LINE_END, pm_open)
            self.assertNotIn(ln[0], print_material.NO_LINE_START, pm_open)
        pm_price = print_material._wrap_px("今日到店专享价 ¥19.90/杯 每人限购两杯", font, 240, max_lines=4)
        self.assertTrue(any("¥19.90/杯" in ln for ln in pm_price), pm_price)

    def test_background_prompt_aligns_upper_left_key_light_and_tabletop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subject = root / "subject.png"
            Image.new("RGBA", (200, 200), (180, 60, 40, 255)).save(subject)
            plan = creative.prepare("咖啡器具海报", {}, [], dict(method="invite", name="邀请", id="t"))
            plan.update(
                kind="poster",
                output=output_spec("poster", "portrait"),
                photoDirection=dict(
                    textEdge="top",
                    align="left",
                    scale=0.88,
                    paper="#173123",
                    ink="#FFFFFF",
                    face="book-song",
                    light="window",
                    surface="oak",
                ),
            )
            plate = io.BytesIO()
            Image.new("RGB", (480, 640), "#f6ecd3").save(plate, "PNG")
            cfg = dict(model="test", url="https://example.invalid/images/generations", key="")
            with patch.object(background, "request_generation", return_value=plate.getvalue()) as gen:
                background.generate_scene(cfg, root / "out", plan, subject, "poster", True, True)
            prompt = gen.call_args.args[2]["prompt"]
            self.assertIn("45 degrees", prompt)
            self.assertIn("oak", prompt)
            self.assertIn("tabletop", prompt)
            self.assertIn("shallow depth of field", prompt)
            self.assertIn("No objects", prompt)


if __name__ == "__main__":
    unittest.main()
