"""Tests for automatic high-aesthetic blueprint routing, visual vocabulary, and prompt/OCR parity."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from test_workflows import post, studio

from server import model, model_poster, poster_blueprint, visual_vocabulary
from server.formats import output_spec
from server.prompt_agent import full_poster_prompt, optimize, poster_words
from server.revisions import change_picture


class PosterBlueprintTests(unittest.TestCase):
    def test_every_blueprint_artwork_exists_and_matches_domain(self):
        self.assertGreaterEqual(len(poster_blueprint.BLUEPRINTS), 15)
        for bp in poster_blueprint.BLUEPRINTS:
            path = poster_blueprint.artwork_path(bp["id"])
            self.assertIsNotNone(path, bp["id"])
            self.assertTrue(path.is_file(), path)

        tea = poster_blueprint.select_blueprint(
            dict(original="给午后乌龙奶茶做一张海报", subject="乌龙奶茶", profile={"industry": "茶饮"}, posterOutput="model")
        )
        self.assertIn(tea["id"], ("industry-tea", "coffee-macro", "doodle-cup", "heritage-vertical", "duck-release"))

        promo = poster_blueprint.select_blueprint(
            dict(original="鲜切牛排限时特惠29.9元/斤，做一张促销海报", subject="鲜切牛排", profile={"industry": "生鲜"}, posterOutput="model")
        )
        self.assertIn(promo["id"], ("market-cut", "mega-discount", "food-motion"))

        beauty = poster_blueprint.select_blueprint(
            dict(original="为典藏木质调香水做一张极简高级海报", subject="香水", profile={"industry": "美妆"}, posterOutput="model")
        )
        self.assertEqual(beauty["id"], "industry-beauty")
        self.assertTrue(beauty["fullBleed"])

        tech = poster_blueprint.select_blueprint(
            dict(original="给旗舰降噪耳机做一张专业参数海报，突出45小时续航", subject="耳机", profile={"industry": "数码"}, posterOutput="model")
        )
        self.assertIn(tech["id"], ("industry-commerce", "swiss-spec"))

    def test_archaic_couplet_guard_and_multiscale_ocr_fallback(self):
        from server import wenan

        self.assertTrue(wenan.archaic_couplet_error("乌龙入喉 回甘自来", "给乌龙奶茶做海报", "brand_kv"))
        self.assertTrue(wenan.archaic_couplet_error("半盏清茶 一口冰爽", "给乌龙奶茶做海报", "brand_kv"))
        self.assertFalse(wenan.archaic_couplet_error("先别搅", "给乌龙奶茶做海报", "brand_kv"))
        self.assertFalse(wenan.archaic_couplet_error("一口入夏", "给乌龙奶茶做海报", "brand_kv"))
        self.assertFalse(wenan.archaic_couplet_error("午后，来杯乌龙奶茶", "给乌龙奶茶做海报", "brand_kv"))
        self.assertFalse(wenan.archaic_couplet_error("乌龙入喉 回甘自来", "请写八字对仗标题", "brand_kv"))

        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "poster.png"
            Image.new("RGB", (1080, 1440), "white").save(img)
            # Full-res OCR misreads 一 as - and misses oversized 先别搅; 0.5x pass recovers 先别搅.
            full_rows = [dict(text="-口冰爽", box=[100, 100, 300, 160], confidence=0.95)]
            half_rows = [dict(text="先别搅", box=[50, 50, 200, 120], confidence=0.92)]
            with patch("server.merchant_offer._ocr", side_effect=[[full_rows], [half_rows]]):
                report = model_poster.review_words(img, None, ["先别搅", "一口冰爽"])
            self.assertEqual(report["status"], "matched", report)
            # Benign editorial issue metadata (e.g. NEW SEASON · 01) passes when English accent is enabled.
            mag_rows = [
                dict(text="OOLONG LATTE", box=[20, 20, 220, 48], confidence=0.95),
                dict(text="NEW SEASON·01", box=[820, 20, 1020, 48], confidence=0.95),
                dict(text="回甘慢一点", box=[180, 140, 880, 320], confidence=0.96),
            ]
            with patch("server.merchant_offer._ocr", return_value=[mag_rows]):
                mag_report = model_poster.review_words(img, None, ["回甘慢一点", "OOLONG LATTE"])
            self.assertEqual(mag_report["status"], "matched", mag_report)

    def test_direct_photo_poster_passes_side_by_side_blueprint_and_protects_graphic_craft(self):
        plan = dict(
            original="给乌龙奶茶做一张清透商业海报",
            subject="乌龙奶茶",
            profile={"name": "茶铺"},
            output=output_spec("poster", "portrait", 720),
            posterOutput="model",
            visualSource="photograph",
        )
        bp = poster_blueprint.ensure_blueprint(plan)
        self.assertIsNotNone(bp)
        copy = dict(title="午后，来杯乌龙奶茶", englishAccent="OOLONG MILK TEA")
        copy["fullPosterPrompt"] = full_poster_prompt(plan, copy)

        # Prompt must use the concise blueprint path (no passive abdication, consistent English accent)
        self.assertIn(bp["name"], copy["fullPosterPrompt"])
        self.assertNotIn("由你决定摄影、构图、字形和阅读节奏", copy["fullPosterPrompt"])
        self.assertIn("OOLONG MILK TEA", copy["fullPosterPrompt"])
        self.assertIn("OOLONG MILK TEA", poster_words(plan, copy))

        sample = poster_blueprint.artwork_path(bp["id"])

        def fake_render(stage, selection, prompt, combined, output):
            # Must receive the side-by-side sheet: left = product photo, right = curated blueprint artwork
            with Image.open(combined) as sheet:
                self.assertEqual(sheet.getpixel((10, sheet.height // 2)), (90, 50, 30))
                with Image.open(sample) as ref:
                    ref.thumbnail((850, 1100), Image.Resampling.LANCZOS)
                    self.assertEqual(
                        sheet.getpixel((sheet.width - 10, 10)),
                        ref.convert("RGB").getpixel((ref.width - 10, 10)),
                    )
            stage.mkdir()
            Image.new("RGB", (540, 720), "white").save(stage / "model-poster.png")

        with tempfile.TemporaryDirectory() as tmp, patch.object(
            model_poster, "render_draft", side_effect=fake_render
        ) as draws, patch.object(
            model_poster, "review_words", return_value=dict(status="matched", reason="定稿一致")
        ), patch.object(
            model_poster.model, "route", return_value={"model": "vision-test"}
        ), patch.object(
            model_poster.model, "routed_chat", return_value=({"status": "pass", "reason": "字重与构图清晰"}, "vision-test")
        ) as checked:
            product = Path(tmp) / "original.png"
            Image.new("RGB", (120, 180), (90, 50, 30)).save(product)
            report = model_poster.deliver(Path(tmp), {}, plan, copy, product)

        self.assertEqual(report["attempts"], 1)
        self.assertIn("右图为高审美商业海报版式参考", draws.call_args.args[2])
        system_msg = checked.call_args.args[1][0]["content"]
        self.assertIn("不得以「多余装饰」为由要求移除", system_msg)
        user_content = checked.call_args.args[1][-1]["content"]
        # 4 images: original photo + curated blueprint + thumbnail + generated poster
        self.assertEqual(sum(item.get("type") == "image_url" for item in user_content), 4)

    def test_change_picture_rotates_direct_poster_to_a_fresh_blueprint(self):
        plan = dict(
            original="给冰乌龙奶茶做一张商业海报",
            subject="乌龙奶茶",
            profile={},
            output=output_spec("poster", "portrait", 720),
            posterOutput="model",
            visualSource="photograph",
        )
        first = poster_blueprint.ensure_blueprint(plan)
        change_picture(dict(kind="poster", plan=plan), dict(title="午后来一杯"), keep_sample=True)
        second = plan["autoBlueprint"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertIn(first["id"], plan["usedBlueprints"])
        self.assertIn(second["name"], plan["revisionInstruction"])

    def test_english_accent_never_contradicts_poster_words_when_forbidden_or_headline_only(self):
        base = dict(
            subject="乌龙奶茶",
            profile={},
            output=output_spec("poster", "portrait", 720),
            posterOutput="model",
            visualSource="concept",
        )
        copy = dict(title="午后，来杯乌龙奶茶", englishAccent="OOLONG TEA")
        for brief in ("给乌龙奶茶做海报，只要主标题", "给乌龙奶茶做海报，不要加英文"):
            plan = {**base, "original": brief}
            self.assertNotIn("OOLONG TEA", poster_words(plan, copy))
            self.assertNotIn("OOLONG TEA", full_poster_prompt(plan, copy))

    def test_planner_accepts_rich_concrete_direction_beyond_240_chars(self):
        rich_image_dir = (
            "采用略高于杯沿的斜前微距机位，左后方柔和窗光擦亮透明玻璃杯沿并拉出冷雾水珠，"
            "台面为温润浅燕麦色石材，杯影短短落向右后方；上半三分之一连续暖白留白区排两行超粗深茶黑体主标题，"
            "右侧配一条极细深绿分割线与极小号无衬线眉标，下半圆角主图区突出乌龙茶与厚乳的自然挂壁分层，"
            "冰块与奶白保持中性白平衡不偏黄，整体呈现出杂志封面级别的字重反差与商业设计完成度，"
            "同时确保在手机列表缩略图尺度下第一眼就能同时看清主标题和茶饮杯体轮廓；"
            "底边保留克制留白与极细深茶色底线收束版面，所有包装外缘与玻璃折射保持真实自然，无杂物抢焦点。"
        )
        self.assertGreater(len(rich_image_dir), 240)
        spec = dict(
            kind="poster",
            asset="",
            plan=dict(
                original="给乌龙奶茶做一张安静松弛的海报",
                subject="乌龙奶茶",
                profile={"product": "乌龙奶茶", "industry": "茶饮"},
                method="moment",
                angle="展示细节",
                goal="品牌种草",
                audience="年轻白领",
                output=output_spec("poster", "portrait"),
                design={"id": "product", "selection": "auto", "name": "全幅商品主视觉"},
                posterOutput="model",
            ),
        )
        poster_blueprint.ensure_blueprint(spec["plan"])
        with patch.object(model, "engine_name", return_value="writer"), patch.object(
            model,
            "ask",
            side_effect=[
                ({"directions": {"image": rich_image_dir, "copy": "围绕午后松弛感写短标题"}}, "writer"),
                ({"ok": True}, "reviewer"),
            ],
        ) as asked:
            optimize(spec, infer=True)
        self.assertEqual(spec["plan"]["posterArt"]["modelConcept"], rich_image_dir)
        self.assertIn(visual_vocabulary.PLANNER_VISUAL_CRAFT, asked.call_args_list[0].args[0])

    def test_preview_and_quick_creation_surface_auto_blueprint_and_rotate_alternate(self):
        client = studio.app.test_client()
        cfg = dict(provider="test", model="gpt-image-1", url="https://model.example/v1/images/generations", key="")
        with patch.object(model_poster, "connection", return_value=("image", cfg)), patch.object(
            model, "engine_name", return_value=""
        ):
            preview = post(client, "preview", kind="poster", brief="给午后乌龙奶茶做一张商业海报").json
            self.assertEqual(preview["plan"]["posterOutput"], "model")
            self.assertIn("autoBlueprint", preview["plan"])
            self.assertTrue(preview["plan"]["autoBlueprint"]["name"])
            self.assertNotIn("structure", preview["plan"]["autoBlueprint"])

            bundle = post(
                client, "creations/plan", brief="给午后乌龙奶茶做两张商业海报", deliveryMode="image", imageCount=2, ratio="portrait"
            ).json
            self.assertTrue(bundle.get("ready"), bundle)
            self.assertTrue(bundle.get("autoBlueprint"), bundle)
            self.assertTrue(any("已自动匹配商业版式" in n for n in bundle.get("notes", [])))
            items = studio.quotes.loads(bundle["quote"])["items"]
            bps = [i["spec"]["plan"]["autoBlueprint"]["id"] for i in items if i["spec"]["kind"] == "poster"]
            self.assertEqual(len(bps), 2)
            self.assertNotEqual(bps[0], bps[1])

    def test_hiccai_wenan_copy_options_receive_auto_blueprint_direction(self):
        from server import wenan

        client = studio.app.test_client()
        cfg = dict(provider="test", model="gpt-image-1", url="https://model.example/v1/images/generations", key="")
        empty = dict(provider="", model="", url="", key="")
        with patch.object(model_poster, "connection", return_value=("image", cfg)), patch.object(
            model, "engine_name", return_value=""
        ):
            preview = post(
                client, "preview", kind="poster", brief="给冰乌龙奶茶做一张下午茶上新海报，突出清爽回甘的口感。"
            ).json
        bp = preview["plan"]["autoBlueprint"]
        self.assertIn(poster_blueprint.BY_ID[bp["id"]]["copyDirection"], preview["plan"]["promptBrief"]["prompts"]["copy"])

        replies = [
            dict(
                title="先别急，让茶香慢慢落",
                body="",
                cta="",
                visualIdea="暖午后窗光侧打透明杯壁，冰块与奶纹清晰分层。",
                emphasis="茶香",
                englishAccent="OOLONG TEA",
            ),
            dict(
                title="一口清爽，把午后拉长",
                body="",
                cta="",
                visualIdea="浅燕麦台面配柔光折射，留出顶部暖白大字区。",
                emphasis="清爽",
                englishAccent="AFTERNOON BREW",
            ),
        ]
        with patch.object(
            model, "route", side_effect=lambda kind: {"provider": "fixture", "model": "writer"} if kind == "text" else empty
        ), patch.object(
            model, "ask", side_effect=[({"options": replies}, "writer"), ({"approved": [0, 1]}, "reviewer")]
        ) as asked:
            res = post(client, "copy-options", quote=preview["quote"])
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(len(res.json["options"]), 2)
        self.assertIn(wenan.CORE, asked.call_args_list[0].args[0])
        payload = asked.call_args_list[0].args[1]
        self.assertEqual(payload["自动匹配版式创意参考"]["版式名称"], bp["name"])
        self.assertEqual(payload["自动匹配版式创意参考"]["文案切口"], poster_blueprint.BY_ID[bp["id"]]["copyDirection"])
        for opt in res.json["options"]:
            self.assertIn(opt["title"], opt["fullPosterPrompt"])
            self.assertIn(opt["englishAccent"], opt["fullPosterPrompt"])
            proof = studio.quotes.loads(opt["token"], salt="trupic-copy-choice")["draft"]
            self.assertEqual(proof["writingSkill"]["name"], "hiccai-wenan")


if __name__ == "__main__":
    unittest.main()
