import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from test_workflows import post, studio, submit_with_copy
from server import haibao, media, model_poster, poster_blueprint, poster_reflow, prompt_agent, skill_library
from server.formats import RATIOS, output_spec
from server.agent_planner import revision_request
from server.gallery_layout import compose
from server.poster_recipes import RECIPES, merchant_model_sample
from server.prompt_agent import full_poster_prompt
from server.typography import Typesetter
from server.visual_studies import prepare, requested


class PosterReflowTests(unittest.TestCase):
    def test_same_promotion_responds_to_the_photo_even_without_a_planner(self):
        plan = dict(original="黄油可颂促销，价格优先，中文排版。", profile={}, subject="黄油可颂",
                    posterOutput="model", visualSource="photograph", output=output_spec("poster", "portrait"))
        copy = dict(title="趁热咬一口", posterDeck="黄油可颂", offer="12元", terms="仅限早市")
        skill_library.attach(plan, "poster")
        bp = poster_blueprint.ensure_blueprint(plan, copy)
        for asset, instruction in (("bakery.webp", "局部实色承字"), ("gallery/case-bakery.webp", "上方的平静背景")):
            photo = Path("server/scenes") / asset
            plan["photoFeatures"] = media.photo_layout_features(photo)
            prompt = copy["fullPosterPrompt"] = full_poster_prompt(plan, copy)
            self.assertIn(instruction, prompt)
            self.assertIn("价印" if asset == "bakery.webp" else "投影共边", prompt)
            self.assertNotIn("投影共边" if asset == "bakery.webp" else "价印", prompt)
            self.assertIn(instruction, poster_reflow.review_brief(plan, copy))
            self.assertNotIn(bp["structure"], prompt)
            self.assertIn("12元", prompt)
            self.assertIn("仅限早市", prompt)

            def draw(folder, selection, text, source, output):
                self.assertEqual(source, photo)
                self.assertNotIn("右图为高审美", text)
                folder.mkdir()
                Image.new("RGB", (120, 160)).save(folder / "model-poster.png")

            with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster, "render_draft", side_effect=draw), patch.object(
                model_poster, "review_words", return_value={"status":"matched", "reason":"文案齐全"}
            ), patch.object(model_poster, "review_appearance", return_value={"status":"pass"}):
                model_poster.deliver(Path(tmp), {}, plan, copy, photo)

    def test_same_quiet_area_does_not_decide_the_concept(self):
        plan = dict(original="新品亮相", profile={}, subject="手袋", posterOutput="model",
                    visualSource="photograph", photoFeatures=dict(quietY="top", calmArea=0.6),
                    output=output_spec("poster", "portrait"))
        skill_library.attach(plan, "poster")
        copy = dict(title="在手边")
        for feature, effect in (("透明切面", "折射"), ("拱形提手", "环形"), ("手工编织", "掠射光")):
            plan["markedDetail"] = dict(label=feature)
            prompt = full_poster_prompt(plan, copy)
            self.assertIn(effect, prompt)
            self.assertIn(feature, prompt)
            self.assertNotIn(effect, poster_reflow.review_brief(plan, copy))
        for constraint in ("背景保持不变", "保留原片光影", "不要改光", "只加字"):
            prompt = full_poster_prompt(dict(plan, original=constraint), copy)
            self.assertNotIn("掠射光", prompt)
            self.assertIn("锁定原景", prompt)

    def test_planner_selects_one_concept_without_stacking_the_fallback(self):
        plan = dict(original="新品亮相", profile={}, subject="手袋", posterOutput="model",
                    audience="顾客", goal="新品", markedDetail=dict(label="拱形提手"), method="moment", visualSource="photograph",
                    photoFeatures=dict(quietY="top"), output=output_spec("poster", "portrait"))
        copy = dict(title="在手边")
        skill_library.attach(plan, "poster")
        poster_blueprint.ensure_blueprint(plan, copy)
        concept = "用提手与桌面的投影框住一行标题。"
        with patch.object(prompt_agent.model, "engine_name", return_value="test"), patch.object(
            prompt_agent.model, "ask", side_effect=[({"directions": {"image": concept}}, "test"), ({"ok": True}, "test")]
        ) as asked:
            prompt_agent.optimize(dict(plan=plan, asset="bag", kind="poster"), approved_copy=copy)
        self.assertIn("环形", asked.call_args_list[0].args[1]["从实物出发的候选构思"])
        prompt = full_poster_prompt(plan, copy)
        self.assertEqual(prompt.count(concept), 1)
        self.assertNotIn("环形", prompt)
        copy["fullPosterPrompt"] = prompt

        def draw(folder, *_):
            folder.mkdir()
            Image.new("RGB", (100, 150)).save(folder / "model-poster.png")

        with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster, "render_draft", side_effect=draw), patch.object(
            model_poster, "review_words", return_value={"status": "matched", "reason": "一致"}
        ), patch.object(model_poster, "review_appearance", return_value={"status": "pass"}) as review:
            model_poster.deliver(Path(tmp), {}, plan, copy, None)
        criteria = review.call_args.args[2]
        self.assertNotIn(concept, criteria["visual"])
        self.assertIn(plan["original"], criteria["visual"])
        self.assertIn("拱形提手", criteria["qa"])

    def test_side_space_and_explicit_layout_have_distinct_priority(self):
        plan = dict(original="为耳机做商业海报", profile={}, subject="耳机", posterOutput="model",
                    visualSource="photograph", output=output_spec("poster", "portrait"),
                    photoFeatures=media.photo_layout_features(Path("server/scenes/commerce.webp")))
        skill_library.attach(plan, "poster")
        bp = poster_blueprint.ensure_blueprint(plan)
        copy = dict(title="听见弧度")
        self.assertIn("左侧较空", full_poster_prompt(plan, copy))
        for change in (dict(original="为耳机做商业海报，标题居中"), dict(layoutOverride=True),
                       dict(revisionInstruction="改用指定版式"), dict(photoFeatures={}), dict(original="禁止遮挡")):
            self.assertIn(bp["structure"], full_poster_prompt({**plan, **change}, copy))

    def test_layout_uses_the_same_product_copy_and_style_constraints_through_review(self):
        style = dict(palette=[{"hex": "#F0EEDA", "percent": 100}], quietX="right", quietY=None,
                     calmArea=.6, brightness=190, tonalRange=80, accent=None)
        plan = dict(original="抹茶拿铁促销海报，日式留白，价格优先，中文排版，跨幅重排。不要装饰线。",
                    profile={"product": "抹茶拿铁"}, subject="抹茶拿铁", audience="到店顾客",
                    method="moment", goal="促销", output=output_spec("poster", "portrait"),
                    posterOutput="model", visualSource="photograph", brandKit={"color": "#164B40"},
                    markedDetail={"label": "杯口抹茶泡沫"}, photoFeatures={"quietX": "left", "calmArea": .4},
                    references=[{"role": "style", "styleProfile": style}])
        copy = dict(title="午后抹茶", offer="18元", terms="仅限周五", visualIdea="暖光照杯沿。")
        selected = skill_library.attach(plan, "poster")
        concept = "价格和条件排在左侧同一字组，避开右侧杯口。"
        with patch.object(prompt_agent.model, "engine_name", return_value="test"), patch.object(
            prompt_agent.model, "ask", side_effect=[({"directions": {"image": concept}}, "test"), ({"ok": True}, "test")]
        ) as asked:
            prompt_agent.optimize(dict(plan=plan, asset="tea", kind="poster"), approved_copy=copy)
        inputs = asked.call_args_list[0].args[1]
        self.assertEqual(inputs["原片低纹理区"]["quietX"], "left")
        self.assertIn("#F0EEDA", inputs["参考图配色与留白"])
        self.assertEqual(inputs["排版判断"], haibao.VISUAL_LAYOUT)
        guides = inputs["本地创作技能"]["image"]
        for name in ("commercialVisuals", "visualCraft"):
            self.assertIn(selected[name]["visual"], guides)
        self.assertEqual(len(selected["designMethods"]), 2)
        prompt = copy["fullPosterPrompt"] = full_poster_prompt(plan, copy)
        self.assertNotIn(haibao.VISUAL_LAYOUT, prompt)
        self.assertNotIn("主标题为第一视觉", prompt)
        self.assertIn("不要装饰线", prompt)
        for item in selected["designMethods"]:
            self.assertIn(item["guide"], guides)
            self.assertEqual(prompt.count(item["guide"]), 1)

        def draw(folder, *_):
            folder.mkdir()
            Image.new("RGB", (100, 150)).save(folder / "model-poster.png")

        with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster, "render_draft", side_effect=draw), patch.object(
            model_poster, "review_words", return_value={"status": "matched", "reason": "一致"}
        ), patch.object(model_poster, "review_appearance", return_value={"status": "pass"}) as checked:
            result = model_poster.deliver(Path(tmp), {}, plan, copy, None)
        self.assertEqual(result["attempts"], 1)
        review = checked.call_args.args[2]
        for field in ("杯口抹茶泡沫", "#164B40", "先读已确认的价格"):
            self.assertIn(field, inputs["排版目标"])
            self.assertIn(field, prompt)
            self.assertIn(field, review["qa"])
        for item in [selected[k] for k in ("commercialVisuals", "visualCraft", "posterDesign")] + selected["designMethods"]:
            self.assertIn(item["qa"], review["qa"])
        self.assertIn(concept, prompt)
        self.assertIn(concept, review["visual"])
        self.assertIn("#F0EEDA", review["visual"])

    def test_generation_and_review_share_size_and_first_read(self):
        for ratio in RATIOS:
            with self.subTest(ratio=ratio):
                plan = dict(original="给咖啡店做促销海报", profile={"name": "小店"}, subject="冰拿铁",
                            markedDetail={"label": "玻璃杯壁的分层"}, output=output_spec("poster", ratio))
                copy = dict(title="午后来一杯", offer="18元", terms="限周五")
                prompt = full_poster_prompt(plan, copy)
                review = poster_reflow.review_brief(plan, copy)
                for phrase in (poster_reflow.FRAMING[ratio], "杯壁的分层", "先读已确认的优惠"):
                    self.assertIn(phrase, prompt)
                    self.assertIn(phrase, review)
                self.assertIn("「18元」", prompt)

    def test_photo_and_every_approved_word_survive_both_ratios(self):
        root = Path("docs/research/brand-poster-comparison/reference")
        for key, brand, headline in (
            ("hotpot", "重庆三步梯火锅", "上三步，烫一筷"),
            ("yogurt", "李若桃酸奶", "酸奶，嚼着喝"),
            ("workwear", "Nike 球鞋搭马丁工装", "卷起裤脚，让鞋露脸"),
        ):
            path = root / (key + ".webp")
            for pixel in (False, True):
                plan = dict(original=brand, profile={"name": brand}, posterRecipe=RECIPES["style-editorial"])
                if pixel:
                    plan["original"] += "，使用像素拼贴风格。"
                    prepare(plan, path)
                for size in ((540, 720), (540, 540)):
                    with self.subTest(key=key, size=size, pixel=pixel):
                        types = Typesetter()
                        types.audit_text = []
                        scene, overlay, box = compose(size, plan, {"title": headline}, path, None, types)
                        with Image.open(path) as original:
                            expected = original.convert("RGB").resize((box[2]-box[0], box[3]-box[1]), Image.Resampling.LANCZOS)
                        self.assertEqual(expected.tobytes(), scene.crop(box).tobytes())
                        self.assertIsNone(overlay.getchannel("A").crop(box).getbbox())
                        for (x, y, right, bottom), _, _, _ in types.audit_text:
                            self.assertTrue(0 <= x < right <= size[0] and 0 <= y < bottom <= size[1])
                        actual = "".join(row[3] for row in types.audit_text).replace(" ", "")
                        self.assertEqual(actual, (headline + brand).replace(" ", ""))

    def test_pixel_opt_in_works_without_assets_through_preview_and_quick_creation(self):
        self.assertIsNone(requested("海报不要像素拼贴"))
        c = studio.app.test_client()
        request = dict(brief="给周末独立书市做海报，使用像素拼贴风格。", ratio="square")
        preview = post(c, "preview", **request, kind="poster")
        self.assertEqual(preview.status_code, 200, preview.json)
        plan = preview.json["plan"]
        self.assertEqual(plan["posterStudy"], "pixel-paper")
        self.assertIn("方版重新安排", preview.json["fullPosterPrompt"])
        self.assertNotIn("满版出血商业摄影", preview.json["fullPosterPrompt"])
        with tempfile.TemporaryDirectory() as tmp:
            scene, overlay, box = compose((540, 540), plan, {"title": "来逛书市"}, None, None, Typesetter())
            scene.paste(overlay, mask=overlay.getchannel("A"))
            scene.save(Path(tmp) / "poster.png")
            self.assertIsNone(box)
            self.assertGreater(len(scene.getcolors(540*540)), 3)
        bundle = post(c, "creations/plan", **request, deliveryMode="image", imageCount=1)
        self.assertTrue(bundle.json.get("ready"), bundle.json)
        poster = next(i["spec"] for i in studio.quotes.loads(bundle.json["quote"])["items"] if i["spec"]["kind"] == "poster")
        self.assertEqual(poster["plan"]["posterStudy"], "pixel-paper")
        self.assertEqual(poster["plan"]["output"]["ratio"], "square")

    def test_resize_of_an_existing_concept_uses_its_selected_edition_and_copy(self):
        c = studio.app.test_client()
        config = dict(provider="fixture", model="editor")
        request = dict(kind="poster", brief="为周末书市做一张模型直出海报，主标题用「来逛书市」。")
        sources = []

        def draw(folder, selection, prompt, original, output):
            folder.mkdir()
            sources.append(original)
            Image.new("RGB", (output["width"], output["height"]), "white").save(folder / "model-poster.png")

        with patch.object(studio.pool, "submit"), patch.object(model_poster, "connection", return_value=("image", config)), patch.object(
            model_poster, "render_draft", side_effect=draw
        ), patch.object(model_poster, "review_words", return_value={"status": "matched", "reason": "核对定稿"}) as read:
            quote = post(c, "preview", **request).json
            job = submit_with_copy(c, "jobs", quote=quote["quote"], confirmed=True, confirmedCost=quote["cost"], requestKey="edition-one").json
            studio.produce(job["id"])
            self.assertEqual(c.get("/api/jobs/" + job["id"]).json["state"], "complete")
            edit = revision_request("把这张 3:4 改成方版", 1)
            resize = post(c, f"works/{job['work']}/revision-quote", **edit).json
            self.assertEqual(edit["ratio"], "square")
            other = post(c, f"works/{job['work']}/revise", quote=resize["quote"], confirmed=True,
                         confirmedCost=resize["cost"], requestKey="edition-two").json
            studio.produce(other["id"])
            self.assertEqual(c.get("/api/jobs/" + other["id"]).json["state"], "complete")
            self.assertNotEqual(job["work"], other["work"])
            self.assertIsNone(sources[0])
            self.assertEqual(sources[1].parts[-3:], (job["work"], "1", "poster.png"))
            self.assertIsNone(read.call_args.args[1])
            self.assertEqual(read.call_args_list[0].args[2], read.call_args_list[1].args[2])
            with Image.open(read.call_args.args[0]) as out:
                self.assertEqual(out.size, (1080, 1080))

    def test_selected_gallery_image_reaches_generation_repair_and_review(self):
        from server.revisions import change_picture
        recipe = RECIPES["industry-tea"]
        plan = dict(original="按样张做一张奶茶海报", profile={}, output=output_spec("poster", "portrait", 720),
                    posterOutput="model", visualSource="photograph", posterRecipe=recipe)
        copy = dict(title="午后来杯茶", fullPosterPrompt="沿用样张")
        change_picture(dict(kind="poster", plan=plan), copy, keep_sample=True)
        sample = merchant_model_sample(plan)
        self.assertEqual(sample.name, "industry-tea.webp")

        def render(stage, selection, prompt, combined, output):
            if stage.name == "model-repair":
                self.assertEqual(combined, stage.parent / "model-draft/model-poster.png")
                stage.mkdir()
                Image.new("RGB", (540, 720), "navy").save(stage / "model-poster.png")
                return
            with Image.open(combined) as sheet:
                self.assertEqual(sheet.getpixel((10, sheet.height // 2)), (80, 40, 20))
                with Image.open(sample) as cover:
                    cover.thumbnail((850, 1100), Image.Resampling.LANCZOS)
                    self.assertEqual(sheet.getpixel((sheet.width - 10, 10)), cover.convert("RGB").getpixel((cover.width - 10, 10)))
            stage.mkdir()
            Image.new("RGB", (540, 720)).save(stage / "model-poster.png")

        with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster, "render_draft", side_effect=render) as draws, patch.object(
            model_poster, "review_words", return_value=dict(status="matched", reason="文案一致")
        ), patch.object(model_poster.model, "route", return_value={"model": "test"}), patch.object(
            model_poster.model, "routed_chat", side_effect=[({"status":"repair","reason":"字重不符"}, "test"), ({"status":"pass","reason":"字重与分区一致"}, "test")]
        ) as checked:
            product = Path(tmp) / "original.png"
            Image.new("RGB", (120, 180), (80, 40, 20)).save(product)
            result = model_poster.deliver(Path(tmp), {}, plan, copy, product)
        self.assertEqual(result["attempts"], 2)
        self.assertIn("左图为商品原图", draws.call_args_list[0].args[2])
        self.assertNotIn("左图为商品原图", draws.call_args.args[2])
        self.assertEqual(result["comparison"]["selected"], "repair")
        self.assertIn("字重不符", draws.call_args.args[2])
        content = checked.call_args.args[1][-1]["content"]
        self.assertEqual(sum(v["type"] == "image_url" for v in content), 5)
        self.assertIsNone(merchant_model_sample({**plan, "posterRecipe": {"id": "style-editorial"}}))

    def test_layout_diagnosis_respects_scope_switch_and_historical_snapshots(self):
        for kind, extra, switches in (
            ("copy", {}, {}), ("video", {}, {}), ("poster", {"knowledgeVisual": True}, {}),
            ("poster", {}, {haibao.AESTHETIC: {"enabled": False}}),
        ):
            with self.subTest(kind=kind, extra=extra, switches=switches):
                plan = dict(original="这张画面太挤了", **extra)
                skill_library.attach(plan, kind, overrides=switches)
                self.assertFalse(poster_reflow.layout_guidance(plan))
        old = {"skillPlan": {"posterAesthetic": {"version": "1.0.0"}}}
        self.assertNotIn(haibao.VISUAL_LAYOUT, poster_reflow.review_brief(old, {}))

    def test_photo_keeps_selected_layout_alongside_the_approved_lighting_idea(self):
        layout = "把日期紧贴左侧标题下缘，留出右侧杯身。"
        plan = dict(original="给咖啡店做商品海报，突出杯身原色", subject="拿铁", profile={},
                    visualSource="photograph", posterOutput="model", output=output_spec("poster", "portrait"),
                    posterArt={"modelConcept": layout})
        skill_library.attach(plan, "poster")
        for idea in ("暖光照亮咖啡杯", "暖光照亮咖啡杯。" + layout):
            prompt = full_poster_prompt(plan, {"title": "今日咖啡", "visualIdea": idea})
            self.assertIn(idea, prompt)
            self.assertEqual(prompt.count(layout), 1)
            self.assertNotIn(haibao.VISUAL_LAYOUT, prompt)

    def test_thumbnail_repair_is_actionable_on_a_plain_model_poster(self):
        plan = dict(original="宣传周末书市", profile={}, output=output_spec("poster", "square", 720))
        skill_library.attach(plan, "poster")
        copy = dict(title="来逛书市", fullPosterPrompt="按原图制作。")
        issue = "书市日期分散到右下角，移到展名下方左对齐，保留人物大小。"
        def draw(folder, *args):
            folder.mkdir()
            Image.new("RGB", (720,720), "white").save(folder / "model-poster.png")
        with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster, "render_draft", side_effect=draw) as render, patch.object(
            model_poster, "review_words", return_value=dict(status="matched", reason="逐字核对")
        ), patch.object(model_poster.model, "route", return_value={"model": "test"}), patch.object(
            model_poster.model, "routed_chat", side_effect=[({"status":"repair","reason":issue}, "test"), ({"status":"pass","reason":"先读标题。"}, "test")]
        ) as review:
            result = model_poster.deliver(Path(tmp), {}, plan, copy, None)
        self.assertEqual(result["appearance"]["status"], "pass")
        self.assertEqual(result["attempts"], 2)
        self.assertIn(issue, render.call_args.args[2])
        self.assertNotIn(haibao.VISUAL_LAYOUT, render.call_args.args[2])
        content = review.call_args.args[1][-1]["content"]
        self.assertIn(haibao.VISUAL_LAYOUT, content[0]["text"])
        self.assertIn("第一眼实际落在哪里", content[0]["text"])
        self.assertEqual(sum(item["type"] == "image_url" for item in content), 3)
