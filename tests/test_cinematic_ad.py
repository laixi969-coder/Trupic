"""Verify commercial cinematic ad skill, sub-pixel motion, BT.709 export, and I2V hybrid rendering."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw


def _sample_product_photo(path: Path) -> Path:
    img = Image.new("RGB", (540, 720), "#ebe5d8")
    draw = ImageDraw.Draw(img)
    # Draw a distinct textured beverage cup so visual_review feature checks have rich contrast.
    draw.rounded_rectangle((170, 150, 370, 560), radius=28, fill="#355e3b", outline="#1d3822", width=6)
    draw.rectangle((185, 250, 355, 390), fill="#f5efe0", outline="#244028", width=4)
    draw.ellipse((215, 280, 325, 360), fill="#c79545", outline="#1d3822", width=3)
    draw.rectangle((160, 125, 380, 155), fill="#d8cbb3", outline="#6c5e47", width=3)
    img.save(path, format="PNG")
    return path


class CinematicAdTests(unittest.TestCase):
    def test_skill_routing_presets_negation_and_switch(self):
        from server import cinematic_ad
        from server.skill_library import attach, catalog

        ids = {item["id"] for item in catalog()}
        self.assertIn(cinematic_ad.SKILL_ID, ids)

        # Ordinary video brief must NOT trigger cinematic ad skill.
        plain = attach({"original": "给新品做一段产品介绍视频"}, "video")
        self.assertNotIn(cinematic_ad.SKILL_ID, [s["id"] for s in plain["skills"]])
        self.assertNotIn("cinematicAd", plain)

        cases = (
            ("用这张抹茶拿铁图做一段液体流动和挂壁水珠的广告大片", "liquid_flow"),
            ("给香水瓶做商业扫光大片感短片，突出玻璃光泽", "light_sweep"),
            ("用新品礼盒做 3D 环绕运镜的广告大片", "orbit_hero"),
            ("刚出炉烘焙牛排热气腾腾蒸汽升腾的微距大片", "sensory_steam"),
            ("高端普洱茶叶深胡桃木影棚大片，低调极简质感", "studio_minimal"),
        )
        for brief, expected_id in cases:
            with self.subTest(brief=brief):
                chosen = attach({"original": brief}, "video")
                self.assertIn(cinematic_ad.SKILL_ID, [s["id"] for s in chosen["skills"]])
                self.assertEqual(chosen["cinematicAd"]["id"], expected_id)
                self.assertTrue(any(chosen["cinematicAd"]["label"] in line for line in chosen["instructions"]["video"]))

        # Negation prevents unintended trigger.
        negated = attach({"original": "不要大片感，不要扫光，普通商品介绍视频"}, "video")
        self.assertNotIn(cinematic_ad.SKILL_ID, [s["id"] for s in negated["skills"]])

        # Explicit admin disable switch honors opt-out.
        disabled = attach(
            {"original": "抹茶拿铁液体流动广告大片", "videoMotion": "cinematic"},
            "video",
            overrides={cinematic_ad.SKILL_ID: {"enabled": False}},
        )
        self.assertNotIn(cinematic_ad.SKILL_ID, [s["id"] for s in disabled["skills"]])
        self.assertNotIn("cinematicAd", disabled)

    def test_subpixel_camera_motion_and_specular_sweep(self):
        from server.campaign_frame import camera_window_float, moving_frame

        windows = [camera_window_float((720, 1280), 1, tick, "steady", "orbit_hero") for tick in range(1, 20)]
        # Verify continuous floating-point progression without zero-step integer plateaus.
        deltas = [abs(b[0] - a[0]) + abs((b[2] - b[0]) - (a[2] - a[0])) for a, b in zip(windows, windows[1:])]
        self.assertTrue(all(d > 0.01 for d in deltas))
        self.assertTrue(any(abs(w[0] - round(w[0])) > 1e-3 for w in windows))

        plate = Image.new("RGB", (360, 640), "#2c3a32")
        fg = Image.new("RGBA", (360, 640), (0, 0, 0, 0))
        ImageDraw.Draw(fg).rounded_rectangle((100, 180, 260, 460), radius=20, fill=(195, 160, 105, 255))
        sweep = {"angle": 32, "width": 0.24, "strength": 0.22, "tint": [255, 248, 232]}
        edge = np.asarray(moving_frame(plate, fg, 1, 0, style="light_sweep", sweep=sweep, progress=0.0), dtype=float)
        mid = np.asarray(moving_frame(plate, fg, 1, 0, style="light_sweep", sweep=sweep, progress=0.5), dtype=float)
        self.assertGreater(mid.mean(), edge.mean() + 1.5)
        self.assertLess(mid.mean(), 240.0)

    def test_local_cinematic_export_has_bt709_tags_high_audio_bitrate_and_passes_review(self):
        from server import media, visual_review
        from server.skill_library import attach

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = _sample_product_photo(root / "original.png")
            folder = root / "work"
            folder.mkdir()
            plan = {
                "kind": "video",
                "original": "抹茶拿铁 19.9 元，做液体流动与商业扫光广告大片",
                "subject": "抹茶拿铁",
                "profile": {"name": "青林茶社", "product": "抹茶拿铁", "industry": "茶饮"},
                "coordination": {"product": "抹茶拿铁", "concept": "清晨窗光与冷萃层次"},
                "output": {"width": 360, "height": 640, "dpi": 72, "duration": 9},
                "videoMotion": "cinematic",
                "design": {"id": "product"},
                "promptBrief": {"reading": {"pace": "steady", "product": "抹茶拿铁"}, "prompts": {}},
            }
            attach(plan, "video")
            copy = {
                "title": "抹茶拿铁现磨上市",
                "body": "宇治抹茶搭配鲜奶，现场现打。",
                "cta": "到店立享 19.9 元",
                "offer": "19.9 元/杯",
                "terms": "每日限 50 杯",
                "storyboard": [
                    {"start": 0, "end": 3, "camera": "缓慢推进", "line": "现磨抹茶拿铁", "caption": "鲜奶分层看得见"},
                    {"start": 3, "end": 6, "camera": "微距扫光", "line": "一口清甜回甘", "caption": "每日现打不隔夜"},
                    {"start": 6, "end": 9, "camera": "清晰定版", "line": "到店 19.9 元", "caption": "青林茶社今日供应"},
                ],
            }
            layout = media.render(folder, plan, copy, "video", photo, "story", 0)
            video_path = folder / "video.mp4"
            self.assertTrue(video_path.is_file())

            probe = json.loads(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_streams",
                        "-of",
                        "json",
                        str(video_path),
                    ],
                    timeout=15,
                )
            )
            vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
            astream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
            self.assertEqual(vstream.get("color_space"), "bt709")
            self.assertEqual(vstream.get("color_primaries"), "bt709")
            self.assertEqual(vstream.get("color_transfer"), "bt709")
            self.assertEqual(int(vstream.get("nb_frames")), 9 * 24)
            self.assertEqual(astream.get("codec_name"), "aac")
            self.assertGreater(int(astream.get("bit_rate", 0)), 40000)

            issues = visual_review.inspect_export(folder, layout, photo, photo, None, copy, plan["output"])
            self.assertEqual(issues, [])

    def test_i2v_payloads_across_all_three_video_protocols(self):
        from server import video_api as video

        data_uri = "data:image/png;base64,AAAA"
        # Ark / Seedance I2V
        ark_cfg = {"protocol": "ark-video", "url": "https://ark.invalid/tasks", "model": "doubao-seedance-2-0", "key": "k"}
        with patch.object(video, "request_json", return_value={"id": "ark-1"}) as req:
            self.assertEqual(video.submit(ark_cfg, "扫光环绕", "9:16", image_data_url=data_uri), "ark-1")
            payload = req.call_args.args[2]
            self.assertEqual(payload["content"][0], {"type": "text", "text": "扫光环绕"})
            self.assertEqual(payload["content"][1], {"type": "image_url", "image_url": {"url": data_uri}})

        # DashScope / Wan I2V
        ds_cfg = {"protocol": "dashscope-video", "url": "https://ds.invalid/synth", "model": "wan2.7-i2v", "key": "k"}
        with patch.object(video, "request_json", return_value={"output": {"task_id": "ds-1"}}) as req:
            self.assertEqual(video.submit(ds_cfg, "液体流动", "9:16", image_data_url=data_uri), "ds-1")
            payload = req.call_args.args[2]
            self.assertEqual(payload["input"]["img_url"], data_uri)
            self.assertEqual(payload["input"]["prompt"], "液体流动")

        # Atlas Cloud / Seedance & Kling I2V
        atlas_cfg = {"protocol": "atlas-video", "url": video.providers.DEFAULT_URLS["atlas", "video"], "model": "bytedance/seedance-2.5/image-to-video", "key": "k"}
        with patch.object(video, "request_json", return_value={"data": {"id": "atlas-1"}}) as req:
            self.assertEqual(video.submit(atlas_cfg, "3D环绕", "9:16", image_data_url=data_uri), "atlas-1")
            payload = req.call_args.args[2]
            self.assertEqual(payload["image"], data_uri)
            self.assertEqual(payload["aspect_ratio"], "9:16")

    def test_cinematic_i2v_hero_hybrid_cut_keeps_final_packshot_fidelity(self):
        from server import media, video_api as video, visual_review
        from server.skill_library import attach

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = _sample_product_photo(root / "original.png")
            folder = root / "work"
            folder.mkdir()
            source_mp4 = root / "i2v-provider.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=s=360x640:r=24",
                    "-t",
                    "5",
                    "-pix_fmt",
                    "yuv420p",
                    str(source_mp4),
                ],
                check=True,
            )
            cfg = {
                "provider": "atlas",
                "protocol": "atlas-video",
                "url": video.providers.DEFAULT_URLS["atlas", "video"],
                "model": "bytedance/seedance-2.5/image-to-video",
                "key": "k",
            }
            plan = {
                "kind": "video",
                "original": "抹茶拿铁 3D 环绕运镜广告大片",
                "subject": "抹茶拿铁",
                "profile": {"name": "青林茶社", "product": "抹茶拿铁", "industry": "茶饮"},
                "coordination": {"product": "抹茶拿铁", "concept": "3D 环绕与光影扫过"},
                "output": {"width": 360, "height": 640, "dpi": 72, "duration": 9},
                "videoMotion": "cinematic",
                "design": {"id": "product"},
                "promptBrief": {"reading": {"pace": "steady", "product": "抹茶拿铁"}, "prompts": {}},
            }
            attach(plan, "video")
            copy = {
                "title": "抹茶拿铁大片上新",
                "body": "宇治抹茶鲜奶分层。",
                "cta": "到店 19.9 元",
                "offer": "19.9 元",
                "terms": "本周有效",
                "storyboard": [
                    {"start": 0, "end": 3, "camera": "弧线环绕", "line": "抹茶拿铁上新", "caption": "立体光泽"},
                    {"start": 3, "end": 6, "camera": "扫光微距", "line": "绵密鲜奶层", "caption": "真实质感"},
                    {"start": 6, "end": 9, "camera": "原图定版", "line": "到店 19.9 元", "caption": "本周有效"},
                ],
            }
            with (
                patch.object(video, "submit", return_value="i2v-task-1") as mock_submit,
                patch.object(video, "poll_task", return_value=("completed", "https://fixture.invalid/hero.mp4")),
                patch.object(video, "download", side_effect=lambda _, path: shutil.copyfile(source_mp4, path)),
                patch.object(video.model, "reserve_provider_call") as reserve,
                patch.object(video, "db"),
            ):
                hero_dir = video.prepare_cinematic_hero(folder, plan, copy, photo, cfg=cfg)
                # Second call must reuse cached decoded frames idempotently without re-submitting.
                self.assertEqual(video.prepare_cinematic_hero(folder, plan, copy, photo, cfg=cfg), hero_dir)
                mock_submit.assert_called_once()
                self.assertTrue(mock_submit.call_args.kwargs["image_data_url"].startswith("data:image/png;base64,"))
                reserve.assert_called_once_with("video")

            plan["videoHeroFrames"] = str(hero_dir)
            layout = media.render(folder, plan, copy, "video", photo, "story", 0)
            self.assertTrue(layout["frames"][1].get("cinematicI2V"))
            self.assertTrue(layout["frames"][2].get("cinematicI2V"))
            self.assertFalse(layout["frames"][3].get("cinematicI2V"))
            issues = visual_review.inspect_export(folder, layout, photo, photo, None, copy, plan["output"])
            self.assertEqual(issues, [])

    def test_agent_planner_supports_cinematic_motion_and_natural_language(self):
        from server.agent_planner import task_input

        explicit = task_input("做一段抹茶短片", {"kind": "video", "videoMotion": "cinematic"})
        self.assertEqual(explicit["videoMotion"], "cinematic")

        auto = task_input("帮我做一条带液体流动和扫光的广告大片视频", {"kind": "video"})
        self.assertEqual(auto["videoMotion"], "cinematic")

        with self.assertRaisesRegex(ValueError, "广告大片"):
            task_input("做视频", {"kind": "video", "videoMotion": "invalid"})


if __name__ == "__main__":
    unittest.main()
