import base64
import io
import json
import os
from collections import Counter
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from test_workflows import post, studio
from server import background, creative, haibao, model, model_poster, qwen_image, wallet, wenan
from server.design import DIRECTIONS, GALLERY, visual_sector
from server.poster_faces import FACES


class GalleryTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.state = self.client.get("/api/state").json
        with studio.db(True) as c:
            wallet.grant(c, self.state["workspace"], "同款测试", "gallery-test:" + self.state["workspace"], 160)

    def upload(self, name="matcha"):
        with Path("server/scenes", name + ".webp").open("rb") as photo:
            asset = self.client.post("/api/assets", data={"image": (photo, "门店原图.webp")}).json
        return dict(asset=asset["id"], assetMode="original", assetConfirmed=True)

    def test_art_title_png_is_a_separate_owned_layer_and_svg_uses_the_verified_ink(self):
        from PIL import ImageDraw, ImageFont
        from server.typography import SANS

        row = next(r for r in self.state["posterRecipes"] if r["id"] == "style-product")
        def generate(folder, selection, instruction, original, output):
            self.assertIsNone(original)
            self.assertIn("压出第一道油脂", instruction)
            folder.mkdir(exist_ok=True, parents=True)
            page = Image.new("RGB", (1024, 1024))
            pen = ImageDraw.Draw(page)
            for center, phrase in ((256,"压出第一道"), (768,"油脂")):
                pen.text((512,center), phrase, font=ImageFont.truetype(str(SANS),96), anchor="mm", fill="white")
            page.save(folder/"model-poster.png")
        with patch.object(model_poster, "connection", return_value=("image",dict(provider="test",model="title"))), \
             patch.object(model_poster, "render_draft", side_effect=generate), \
             patch.object(model_poster, "review_words", side_effect=lambda tile, ref, words: {"status": "matched", "readback": words}):
            preview = post(self.client, "preview", brief=row["brief"], recipeId=row["id"], kind="poster",fontId="art-title", **self.upload("gallery/style-product")).json
            self.assertEqual(preview["plan"]["posterOutput"], "art-title")
            self.assertIn("黑纸", preview["recipeChoice"]["fullPosterPrompt"])
            with patch.object(studio.pool, "submit"):
                job = post(self.client,"jobs",quote=preview["quote"],copyChoice=preview["recipeChoice"]["token"],
                           confirmedCost=preview["cost"],confirmed=True,requestKey="art-title-test").json
            studio.produce(job["id"])
        status = self.client.get("/api/jobs/"+job["id"]).json
        self.assertEqual(status["state"],"complete",status.get("error"))
        v = self.client.get("/api/works/"+job["work"]).json["versions"][0]
        self.assertEqual(v["titleArtReview"]["status"],"matched",v["titleArtReview"])
        with self.client.get(v["titleLayer"]) as data, Image.open(io.BytesIO(data.data)) as image:
            self.assertEqual((image.mode,image.size),("RGBA",(1080,1440)))
            self.assertEqual(image.getchannel("A").getextrema(),(0,255))
        with self.client.get(v["designSource"]) as svg:
            self.assertIn(b'id="title-art"',svg.data)
        run = studio.ident()
        with studio.db(True) as c:
            items = studio.dump([{"job":job["id"], "label":"海报"}])
            c.execute("INSERT INTO creative_run VALUES(?,?,?,?,?,?,?,?)",
                      (run, self.state["workspace"], run, "艺术标题", "", "{}", items, studio.now()))
        result = self.client.get("/api/creations/" + run)
        self.assertEqual(result.json["items"][0]["titleLayer"], v["titleLayer"])
        from zipfile import ZipFile
        with self.client.get(result.json["download"]) as response, ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(set(archive.namelist()), {"01-海报.png", "01-海报-透明标题.png"})
        outsider = studio.app.test_client()
        outsider.get("/api/state")
        self.assertIn(outsider.get(v["titleLayer"]).status_code,(403,404))

    def test_art_readback_rejects_extra_or_missing_characters_and_preserves_copy(self):
        from server.title_art import TitleArt
        from server.gallery_layout import compose
        from server.poster_recipes import RECIPES
        from server.typography import Typesetter
        from tempfile import TemporaryDirectory
        row = RECIPES["style-product"]
        plan = dict(artTitleModel={"model":"fixture"},posterRecipe=row,scenePhoto="gallery/style-product")
        draft = dict(title=row["sampleTitle"],cta=row["sampleClosing"])
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "title-draft"
            folder.mkdir()
            Image.new("RGB",(512,512),"white").save(folder/"model-poster.png")
            maker = TitleArt(tmp,plan)
            with patch.object(model_poster,"render_draft"), patch.object(model_poster,"review_words", return_value={"status":"matched","readback":["多了一个字"]}):
                _,overlay,_ = compose((540,720),plan,draft,Path("server/scenes/matcha.webp"),None,Typesetter(),maker)
            self.assertEqual(maker.receipt["status"],"typeset")
            self.assertTrue(maker.layer.getbbox())
            self.assertNotEqual(overlay.tobytes(),maker.layer.tobytes())
            self.assertEqual(draft["title"],row["sampleTitle"])

    def test_selective_print_and_portrait_treatments_preserve_source_coordinates(self):
        from server.gallery_layout import compose, measure_surface, safe_zones
        from server.poster_recipes import RECIPES
        from server.typography import Typesetter
        from server.visual_studies import prepare, portrait_light
        photo = Path("server/scenes/gallery/style-product.webp")
        row = RECIPES["style-product"]
        with Image.open(photo) as raw:
            original = raw.convert("RGB")
            surface = measure_surface(original, protected=[.1,.2,.35,.6])
        self.assertTrue(safe_zones(surface["zones"], [.1,.2,.35,.6]))
        outputs = []
        for request,mode in (("新品极简小志","zine"),("手作市集双色解构","duotone"),("门店人像氛围","portrait")):
            plan = {"original":request}
            prepare(plan, str(photo))
            self.assertEqual(plan["posterStudy"],mode)
            model_poster.plan_draft({"kind":"poster", "asset":str(photo), "plan":plan})
            self.assertEqual(plan["posterOutput"], "layered")
            scene,overlay,box = compose((540,720),plan,{"title":row["sampleTitle"],"cta":row["sampleClosing"]},photo,None,Typesetter())
            self.assertTrue(overlay.getbbox())
            x,y,r,b = box
            reference = portrait_light(original) if mode == "portrait" else original
            self.assertEqual(scene.crop(box).tobytes(),reference.resize((r-x,b-y),Image.Resampling.LANCZOS).tobytes())
            outputs.append(scene.tobytes())
        self.assertEqual(len(set(outputs)),3)

    def test_reopened_layout_proves_only_recorded_ink_changed_the_photo(self):
        from tempfile import TemporaryDirectory
        from server import region_edit, visual_review
        from server.visual_studies import portrait_light

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = folder / "original.png"
            with Image.open("server/scenes/gallery/style-product.webp") as source:
                source.convert("RGB").resize((240, 320)).save(original)
            with Image.open(original) as photo:
                canvas = portrait_light(photo)
            ink = Image.new("RGBA", canvas.size)
            ink.paste("white", (8, 8, 14, 14))
            canvas.paste(ink, mask=ink.getchannel("A"))
            canvas.save(folder / "poster.png", dpi=(96, 96))
            source_layout = dict(frames=[dict(text=[], size=canvas.size, product=(0, 0, *canvas.size),
                                               photoInk=ink, portraitLight=True)], fonts=[], fallback=[])
            region_edit.save_layout(folder, source_layout)
            copy = {"title":"", "body":"", "cta":""}
            dest = folder / "reopened"
            layout = region_edit.original_layout(folder, dest, copy)
            output = dict(width=240, height=320, dpi=96)

            def issues(region=None):
                canvas.save(dest / "poster.png", dpi=(96, 96))
                return visual_review.inspect_export(dest, layout, original, original, region, copy, output)

            self.assertEqual(issues(), [])
            self.assertIn("海报 · 文字遮住指定保真区域", issues([0, 0, .1, .1]))
            canvas.putpixel((120, 170), (1, 2, 3))
            self.assertIn("海报 · 商品原图像素发生改动", issues())

    def test_merchant_photo_frames_keep_the_whole_product_and_reserve_distinct_copy_areas(self):
        from itertools import combinations
        from server.gallery_layout import compose
        from server.typography import Typesetter

        # The same neutral upload must keep its actual pixels in every style, even a
        # merchant shot with a different aspect ratio from the gallery background.
        photo = Path("server/scenes/matcha.webp")
        with Image.open(photo) as source:
            original = source.convert("RGB")
        for recipe in self.state["posterRecipes"]:
            layout = recipe["typesetting"]
            if "merchantFrame" not in layout:
                self.assertEqual(recipe["id"], "style-product")
                continue
            with self.subTest(recipe=recipe["id"]):
                self.assertIn(layout["leadFace"], FACES)
                frame = layout["merchantFrame"]
                for variant in (frame, frame.get("portrait") or frame):
                    zones = [variant["box"], variant["body"], variant["closing"],
                             *variant.get("title", layout["title"])]
                    for a, b in combinations(zones, 2):
                        self.assertFalse(max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3]))
                plan = {"posterRecipe":recipe}
                scene, overlay, box = compose((540, 720), plan, {"title":recipe["sampleTitle"],
                    "cta":recipe["sampleClosing"]}, photo, None, Typesetter())
                self.assertIsNone(overlay.crop(box).getbbox())
                placed = scene.crop(box)
                self.assertEqual(placed.tobytes(), original.resize(placed.size, Image.Resampling.LANCZOS).tobytes())

    def test_incompatible_photo_omits_old_sample_copy_and_keeps_merchant_approved_words(self):
        from server.copy_choices import recipe_draft
        recipe = self.state["posterRecipes"][0]
        q = post(self.client, "preview", kind="poster", recipeId=recipe["id"], brief=recipe["brief"], **self.upload()).json
        spec = studio.quotes.loads(q["quote"])["spec"]
        spec["plan"]["sourceReview"] = {"sampleCopyFits":False}
        self.assertIsNone(recipe_draft(spec))
        from server.poster_recipes import adapt_sample_brief
        adapt_sample_brief(spec["plan"])
        self.assertEqual(spec["plan"]["galleryBrief"], recipe["brief"])
        self.assertNotEqual(spec["plan"]["original"], recipe["brief"])
        spec["plan"]["original"] +=  "主标题用「车窗这道线」，收尾用「沿着玻璃边，看线条在哪里转弯。」"
        merchant_brief = spec["plan"]["original"]
        adapt_sample_brief(spec["plan"])
        self.assertEqual(spec["plan"]["original"], merchant_brief)
        approved = recipe_draft(spec)
        self.assertEqual((approved["title"], approved["cta"]), ("车窗这道线", "沿着玻璃边，看线条在哪里转弯。"))

    def test_every_cover_has_a_printable_recipe_and_signed_visual_prompt(self):
        rows = self.client.get("/api/poster-recipes").json
        self.assertEqual(rows, self.state["posterRecipes"])
        self.assertEqual(Counter(r["group"] for r in rows), {"行业海报": 7, "海报版式": 9, "创意案例": 4})
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        self.assertEqual({r["id"] for r in rows}, set(GALLERY["photos"]))
        with Path("server/scenes/gallery/style-ipscene.webp").open("rb") as photo:
            asset = self.client.post("/api/assets", data={"image": (photo, "角色.webp")}).json
        for row in rows:
            with self.subTest(recipe=row["id"]):
                photo = GALLERY["photos"][row["id"]]
                title = photo.get("titleFallback", row["sampleTitle"])
                closing = photo["closingFallback"]
                with self.client.get(row["image"]) as cover, Image.open(io.BytesIO(cover.data)) as image:
                    self.assertEqual(image.format, "WEBP")
                self.assertIn(GALLERY["photos"][row["id"]]["prompt"], row["photoPrompt"])
                self.assertTrue((Path("server/scenes/gallery") / (row["id"] + ".webp")).is_file())
                options = dict(brief=row["brief"], kind="poster", recipeId=row["id"])
                if row["style"] == "ipscene":
                    self.assertEqual(post(self.client, "preview", **options).status_code, 400)
                    options.update(asset=asset["id"], assetMode="original", assetConfirmed=True)
                else:
                    blocked = post(self.client, "preview", **options)
                    self.assertIn("上传", blocked.json["error"])
                    options.update(asset=asset["id"], assetMode="original", assetConfirmed=True)
                response = post(self.client, "preview", **options)
                self.assertEqual(response.status_code, 200, response.json.get("error"))
                preview = response.json
                combined = post(self.client, "creations/plan", **{k: v for k, v in options.items() if k != "kind"}).json
                self.assertTrue(combined["ready"], combined.get("message"))
                self.assertEqual(combined["recipeChoice"]["title"], title)
                self.assertEqual(combined["recipeChoice"]["cta"], closing)
                self.assertEqual([r["spec"]["kind"] for r in studio.quotes.loads(combined["quote"])["items"]], ["copy", "poster"])
                plan = studio.quotes.loads(preview["quote"])["spec"]["plan"]
                self.assertEqual(plan["design"]["id"], row["style"])
                self.assertEqual(plan["posterRecipe"]["id"], row["id"])
                self.assertEqual(plan["skillPlan"]["posterDesign"]["id"], haibao.ID)
                self.assertIn(plan["skillPlan"]["posterDesign"]["image"], preview["fullPosterPrompt"])
                self.assertIn(row["prompt"], plan["promptBrief"]["prompts"]["image"])
                self.assertIn(row["prompt"], preview["fullPosterPrompt"])
                self.assertFalse(plan["scenePhoto"])
                self.assertNotIn("photoPrompt", plan["posterRecipe"])
                self.assertEqual(plan["visualSource"], "photograph")
                choice = preview["recipeChoice"]
                self.assertEqual(choice["title"], title)
                self.assertEqual(choice["cta"], closing)
                self.assertIn(row["sampleClosing"], row["samplePrompt"])
                self.assertIn(choice["cta"], choice["fullPosterPrompt"])
                self.assertIn(choice["title"], choice["fullPosterPrompt"])
                proof = studio.quotes.loads(choice["token"], salt="trupic-copy-choice")["draft"]
                self.assertEqual(proof["writingSkill"]["name"], "hiccai-wenan")
                with patch.object(studio.pool, "submit"):
                    job = post(self.client, "jobs", quote=preview["quote"], copyChoice=choice["token"],
                               confirmed=True, confirmedCost=preview["cost"], requestKey=row["id"])
                self.assertEqual(job.status_code, 200, job.json)
                studio.produce(job.json["id"])
                task = self.client.get("/api/jobs/" + job.json["id"]).json
                self.assertEqual(task["state"], "complete", task.get("error"))
                version = self.client.get("/api/works/" + job.json["work"]).json["versions"][0]
                self.assertEqual(version["title"], title)
                self.assertIn(closing, version["fullPosterPrompt"])
                with self.client.get(version["download"]) as download, Image.open(io.BytesIO(download.data)) as rendered:
                    self.assertEqual((rendered.format, rendered.size), ("PNG", (1080, 1440)))

    def test_gallery_offer_requires_the_merchants_terms_before_reuse(self):
        for recipe, facts, claim in (("case-pool", "球杆保养服务享8折。", "8折"),
                                     ("style-swiss", "上个月的灯架售价 ¥299。", "¥299"),
                                     ("case-matcha", "使用鲜奶。", "第二杯半价")):
            with self.subTest(recipe=recipe):
                row = next(r for r in self.state["posterRecipes"] if r["id"] == recipe)
                params = dict(brief=row["brief"], kind="poster", recipeId=recipe, **self.upload())
                unrelated = post(self.client, "preview", **params, facts=facts).json
                self.assertNotIn(claim, unrelated["recipeChoice"]["cta"])
                confirmed = post(self.client, "preview", **params, facts=row["sampleClosing"]).json
                self.assertEqual(confirmed["recipeChoice"]["cta"], row["sampleClosing"])

    def test_type_preview_and_selected_font_reach_actual_layout_and_prompt(self):
        from server.gallery_layout import compose
        from server.typography import Typesetter, face as load_face, FONT_DIR
        row = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-beauty")
        previews = [self.client.get(f"/api/poster-recipes/{row['id']}/type/{key}.webp") for key in ("oblique", "fine-song")]
        self.assertTrue(all(r.status_code == 200 and r.mimetype == "image/webp" for r in previews))
        self.assertNotEqual(previews[0].data, previews[1].data)
        self.assertEqual(self.client.get("/api/poster-recipes/industry-tea/type/missing.webp").status_code, 404)
        params = dict(kind="poster", brief=row["brief"], recipeId=row["id"], fontId="face:oblique", **self.upload())
        quote = post(self.client, "preview", **params).json
        plan = studio.quotes.loads(quote["quote"])["spec"]["plan"]
        self.assertEqual((plan["design"]["titleFace"], plan["posterOutput"]), ("oblique", "layered"))
        self.assertIn("得意黑", quote["recipeChoice"]["fullPosterPrompt"])
        compound = post(self.client, "creations/plan", **params).json
        specs = studio.quotes.loads(compound["quote"])["items"]
        self.assertEqual(next(i["spec"]["plan"]["design"]["titleFace"] for i in specs if i["spec"]["kind"] == "poster"), "oblique")
        ts = Typesetter()
        ts.audit_text = []
        compose((540,720), plan, quote["recipeChoice"], Path("server/scenes/matcha.webp"), None, ts)
        self.assertIn(" ".join(load_face(FONT_DIR / FACES["oblique"][1], 20).getname()), ts.used)
        first = ts.audit_text[0][0]
        self.assertGreater(first[3]-first[1], first[2]-first[0])
        self.assertEqual(ts.audit_text[0][3], row["sampleTitle"])
        ts.audit_text = []
        two_phrases = {**quote["recipeChoice"], "title": "玻璃一转，光先落下来"}
        compose((540,720), plan, two_phrases, Path("server/scenes/matcha.webp"), None, ts)
        self.assertGreater(ts.audit_text[0][0][0], ts.audit_text[1][0][0])
        self.assertEqual("".join(s[3] for s in ts.audit_text[:2]), two_phrases["title"])
        self.assertEqual(post(self.client, "preview", **{**params, "fontId":"face:missing"}).status_code, 400)
        moved = post(self.client, "preview", kind="poster", recipeId=row["id"],
                     brief=row["brief"]+"标题放在照片下方，用得意黑。", **self.upload()).json
        self.assertEqual(moved["recipeChoice"]["title"], row["sampleTitle"])
        relocated = studio.quotes.loads(moved["quote"])["spec"]["plan"]
        self.assertEqual(relocated["posterRecipe"]["typePosition"], "top")
        self.assertEqual(relocated["design"]["titleFace"], "oblique")
        moved_types = Typesetter()
        moved_types.audit_text = []
        _, _, picture = compose((720,540), relocated, moved["recipeChoice"], Path("server/scenes/matcha.webp"), None, moved_types)
        self.assertGreater(moved_types.audit_text[0][0][1], picture[3])

    def test_changed_subject_uses_the_selected_art_and_new_merchant_copy(self):
        params = dict(brief="给陶瓷茶杯做一张海报，主标题用「把春色盛在手里」", recipeId="industry-beauty",
                      deliveryMode="image", ratio="portrait", **self.upload())
        result = post(self.client, "creations/plan", **params)
        self.assertEqual(result.status_code, 200, result.json.get("error"))
        quote = result.json
        with patch.object(studio.pool, "submit"):
            run = post(self.client, "creations", quote=quote["quote"], confirmedCost=quote["cost"],
                       copyChoice=quote["recipeChoice"]["token"], requestKey="ceramic-poster").json
        for item in run["items"]:
            studio.produce(item["job"])
        poster = next(i for i in self.client.get("/api/creations/" + run["id"]).json["items"] if i["kind"] == "poster")
        self.assertEqual(poster["state"], "complete", poster.get("error"))
        version = self.client.get("/api/works/" + poster["work"]).json["versions"][0]
        plan = version["plan"]
        self.assertEqual(version["title"], "把春色盛在手里")
        self.assertEqual(plan["sector"], "home")
        self.assertFalse(plan["scenePhoto"])
        self.assertNotIn("photoPrompt", plan["posterRecipe"])
        self.assertEqual(visual_sector(plan), "beauty")
        self.assertEqual(plan["design"]["id"], "editorial")
        self.assertNotIn(DIRECTIONS["beauty"]["example"]["brand"], version["fullPosterPrompt"])
        self.assertNotIn("香水瓶", plan["posterRecipe"]["prompt"])
        self.assertIn(plan["posterRecipe"]["prompt"], version["fullPosterPrompt"])
        self.assertEqual(studio.app.test_client().get(version["download"]).status_code, 404)
        with self.client.get(version["download"]) as response, Image.open(io.BytesIO(response.data)) as image:
            self.assertEqual((image.format, image.size), ("PNG", (1080, 1440)))

    def test_switching_the_product_does_not_reuse_the_original_goods_or_title(self):
        row = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-tea")
        args = dict(brief=row["brief"], kind="poster", recipeId=row["id"])
        switched = post(self.client, "preview", **args, promotedItem="陶瓷茶杯", **self.upload()).json
        plan = studio.quotes.loads(switched["quote"])["spec"]["plan"]
        self.assertIsNone(switched.get("recipeChoice"))
        self.assertFalse(plan["scenePhoto"])
        self.assertNotIn("抹茶", plan["original"])
        unknown = post(self.client, "preview", **args, promotedItem="抹茶饼干")
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("上传", unknown.json["error"])
        with Path("server/scenes/gallery/case-bakery.webp").open("rb") as source:
            asset = self.client.post("/api/assets", data={"image": (source, "商品实拍.webp")}).json
        own = post(self.client, "preview", **args, promotedItem="抹茶饼干", asset=asset["id"],
                   assetMode="original", assetConfirmed=True).json
        spec = studio.quotes.loads(own["quote"])["spec"]
        self.assertEqual(spec["asset"], asset["id"])
        self.assertFalse(spec["plan"]["scenePhoto"])
        self.assertNotIn("photoPrompt", spec["plan"]["posterRecipe"])

    def test_writing_and_independent_review_receive_the_selected_recipe(self):
        row = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-tea")
        quote = post(self.client, "preview", kind="poster", brief=row["brief"] + "邀请顾客到店体验。",
                     recipeId=row["id"], fontId="face:oblique", **self.upload()).json["quote"]
        replies = [dict(title=title, body="杯壁的两种颜色还没混开。", cta="转一下杯子，看看奶纹绕到哪儿。",
                        shareTo="每次喝抹茶都先拍照的同事", reply="先别动，我拍下那圈绿。",
                        visualIdea="把杯壁分界线放到标题下方。", emphasis=title[:3], englishAccent="MATCHA LATTE")
                   for title in ("慢点搅，还有一层绿", "牛奶绕了个弯", "先看看杯壁，再喝一口")]
        hooks = [{"index": i, "hookFact": "杯壁" if i != 1 else "没有依据的赠品", "hookLine": "转一下杯子"} for i in range(3)]
        with patch.object(model, "route", side_effect=lambda channel: {"provider": "fixture", "model": "" if channel == "vision" else "writer"}), \
             patch.object(model, "ask", side_effect=[({"options": replies}, "writer"), ({"approved": [0, 1, 2], "hooks": hooks}, "reviewer")]) as asked:
            result = post(self.client, "copy-options", quote=quote)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual([r["title"] for r in result.json["options"]], [replies[i]["title"] for i in (0, 2)])
        self.assertIn(wenan.CORE, asked.call_args_list[0].args[0])
        self.assertIn("独立审稿", asked.call_args_list[1].args[0])
        for call in asked.call_args_list:
            self.assertEqual(call.args[1]["同款创意参考"], {"文案切口": row["copyDirection"], "图文关系": row["layout"]})
        for option in result.json["options"]:
            self.assertIn(option["title"], option["fullPosterPrompt"])
            self.assertIn(option["cta"], option["fullPosterPrompt"])
            self.assertNotIn("englishAccent", option)
            self.assertNotIn("MATCHA LATTE", option["fullPosterPrompt"])
            self.assertEqual(option["archetype"], "promotion")
            record = studio.quotes.loads(option["token"], salt="trupic-copy-choice")["draft"]
            self.assertEqual(record["closingReview"]["hookFact"], "杯壁")
            self.assertEqual(record["writingSkill"]["projectRevision"], wenan.PROJECT_REVISION)

    def test_brand_kv_keeps_real_product_and_passes_copy_design_handoff(self):
        row = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-tea")
        with Path("server/scenes/matcha.webp").open("rb") as photo:
            asset = self.client.post("/api/assets", data={"image": (photo, "抹茶实拍.webp")}).json
        cfg = dict(provider="test", model="gpt-image-1", url="https://model.example/v1/images/generations", key="")
        empty = dict(provider="", model="", url="", key="")
        with patch.object(model, "route", side_effect=lambda kind: cfg if kind == "image" else empty), \
             patch.object(model, "engine_name", return_value=""):
            res = post(self.client, "preview", kind="poster", brief=row["brief"], recipeId=row["id"],
                       asset=asset["id"], assetMode="original", assetConfirmed=True)
            self.assertEqual(res.status_code, 200, res.json)
            preview = res.json
        spec = studio.quotes.loads(preview["quote"])["spec"]
        self.assertEqual(spec["plan"]["posterOutput"], "layered")
        self.assertNotIn("modelPoster", spec["plan"])
        self.assertIn("按所选版式", preview["fullPosterPrompt"])
        self.assertNotIn("所附样张底图", preview["fullPosterPrompt"])
        self.assertNotIn("满版出血商业摄影", preview["fullPosterPrompt"])
        replies = [
            dict(title="先别搅", body="宇治初摘抹茶", cta="", visualIdea="满版微距侧逆光，呈现深绿抹茶坠入厚乳的云雾感。",
                 emphasis="别搅", englishAccent="FIRST POUR", shareTo="喝前先拍照的闺蜜", reply="知道了，等你拍完。"),
            dict(title="一口入夏", body="", cta="", visualIdea="高对比冷暖光影，杯身凝结水珠，上方留白排大字。",
                 emphasis="入夏", englishAccent="MATCHA", shareTo="怕热的室友", reply="一人一杯去树下坐坐？"),
        ]
        with patch.object(model, "route", side_effect=lambda kind: {"provider": "fixture", "model": "writer"} if kind == "text" else empty), \
             patch.object(model, "ask", side_effect=[({"options": replies}, "writer"), ({"approved": [0, 1]}, "reviewer")]):
            choices = post(self.client, "copy-options", quote=preview["quote"]).json["options"]
        self.assertEqual(len(choices), 2)
        self.assertEqual(choices[0]["archetype"], "brand_kv")
        self.assertEqual(choices[0]["cta"], "")
        self.assertEqual(choices[0]["emphasis"], "别搅")
        self.assertNotIn("englishAccent", choices[0])
        self.assertNotIn("FIRST POUR", choices[0]["fullPosterPrompt"])
        self.assertIn("别搅", choices[0]["fullPosterPrompt"])
        self.assertIn("克制留白", choices[0]["fullPosterPrompt"])

    def test_commercial_closings_are_specific_and_respect_an_explicit_headline_only_request(self):
        row = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-tea")
        plan = {"original": row["brief"], "posterRecipe": row, "profile": {"product": "抹茶拿铁"}}
        for generic in ("到店点一杯。", "心动了吗？到店点一杯抹茶拿铁。", "立即下单！"):
            self.assertTrue(wenan.generic_closing(generic, plan))
        self.assertFalse(wenan.generic_closing(row["sampleClosing"], plan))
        request = "给抹茶拿铁做海报，只要主标题，主标题用「喝之前，先转半圈」"
        choice = post(self.client, "preview", kind="poster", brief=request, recipeId=row["id"], **self.upload()).json["recipeChoice"]
        self.assertEqual(choice["cta"], "")
        self.assertNotIn(row["sampleClosing"], choice["fullPosterPrompt"])

    def test_copy_without_a_gallery_recipe_reviews_the_reason_for_the_closing(self):
        photo = {"sourceReview": {"surface": {"relation": "手柄压下后，咖啡落进玻璃杯。"}}}
        self.assertIn("咖啡落进玻璃杯", wenan.photo_observation(photo))
        draft = dict(title="窗边这一抹青", body="光落在青瓷杯壁上。", cta="转半圈杯子，看窗光往哪边走。")
        with patch.object(model, "engine_name", return_value="writer"):
            for brief in ("给青瓷杯写一条闭环文案", "给青瓷杯写一段邀请顾客到店的文案"):
                plan = creative.prepare(brief + "，杯壁能映出窗光。", {}, [], dict(id="test", name="实稿", method="moment"))
                plan["kind"] = "copy"
                self.assertIn(wenan.CLOSING, wenan.sections(plan))
                for evidence, accepted in (({}, False), ({"hookFact": "窗光", "hookLine": "看窗光往哪边走"}, True)):
                    review = {"ok": True, "closingOk": True, **evidence}
                    with patch.object(model, "ask", side_effect=[(dict(draft), "writer"), (review, "reviewer")]):
                        result = creative.generate_copy(plan)
                    self.assertEqual(bool(result.get("closingReview")), accepted, result)

    def test_recipe_model_uses_only_the_reviewed_prompt_without_a_photo(self):
        recipe = next(r for r in self.state["posterRecipes"] if r["id"] == "industry-tea")
        cfg = dict(provider="test", model="gpt-image-1", url="https://model.example/v1/images/generations", key="")
        with patch.object(model, "route", return_value=cfg), patch.object(model, "engine_name", return_value=""):
            result = post(self.client, "preview", kind="poster", brief=recipe["brief"], recipeId=recipe["id"]).json
            spec = studio.quotes.loads(result["quote"])["spec"]
            plan = spec["plan"]
            self.assertEqual(plan["posterOutput"], "model")
            prompt = result["recipeChoice"]["fullPosterPrompt"]
            stream = io.BytesIO()
            Image.new("RGB", (480, 640), "white").save(stream, "PNG")
            with patch.object(model_poster, "request_generation", return_value=stream.getvalue()) as generate:
                model_poster.render_draft(studio.DATA / self.state["workspace"] / "test-draft",
                                          plan["modelPoster"], prompt, None, plan["output"])
            url, _, sent, _ = generate.call_args.args
            self.assertTrue(url.endswith("/generations"))
            self.assertNotIn("image", sent)
            instruction = sent["prompt"]
            self.assertIn(recipe["sampleTitle"], instruction)
            self.assertIn(result["recipeChoice"]["cta"], instruction)
            self.assertNotIn(recipe["sampleClosing"], instruction)
            self.assertIn(recipe["layout"], instruction)

    def test_model_poster_reads_parallel_columns_and_rejects_duplicate_closings(self):
        target = Path("server/scenes/gallery/industry-tea.webp")
        def line(value, x, y):
            return dict(text=value, box=[x, y, x + 100, y + 22], confidence=.99)
        rows = [line("菱纹杯底", 180, 130), line("转半圈杯子", 12, 135),
                line("的大理石纹", 180, 155), line("看看绿和白", 12, 160)]
        words = ["菱纹杯底的大理石纹", "转半圈杯子看看绿和白"]
        for detected, status in ((rows, "matched"), (rows[:-1], "review"),
                                 (rows + [line(words[1], 15, 250)], "review")):
            with self.subTest(size=len(detected)), patch("server.merchant_offer._ocr", return_value=[detected]):
                report = model_poster.review_words(target, None, words)
                self.assertEqual(report["status"], status, report["reason"])
                if len(detected) > len(rows):
                    self.assertIn("重复", report["reason"])

    def test_model_credentials_are_bound_to_the_configured_request(self):
        stream = io.BytesIO()
        Image.new("RGB", (512, 512)).save(stream, "PNG")
        response = json.dumps({"data": [{"b64_json": base64.b64encode(stream.getvalue()).decode()}]}).encode()
        cfg = dict(provider="test", model="writer", key="test-only", url="https://model.example/v1/chat/completions")
        calls = []
        def transport(request, timeout):
            calls.append(request)
            if request.full_url == cfg["url"]:
                return io.BytesIO(b'{"choices":[{"message":{"content":"{}"}}]}')
            return io.BytesIO(response)
        endpoint = "https://model.example/v1/images/generations"
        with patch("urllib.request.urlopen", side_effect=transport):
            model.chat_request(cfg, "writer", [], 10, "text")
            background.request_generation(endpoint, cfg["key"], {})
            qwen_image.generate(dict(imageUrl=endpoint, imageKey=cfg["key"], imageModel=qwen_image.MODELS[0]), "test", "512x512")
        self.assertEqual(len(calls), 3)
        for request in calls:
            self.assertEqual(request.get_header("Authorization"), "Bearer test-only")
            self.assertNotIn("Authorization", request.headers)

    def test_recipe_and_browser_origin_are_validated_before_production(self):
        for key in ("missing", {"style": "riso"}):
            response = post(self.client, "preview", kind="poster", brief="给茶店做张海报", recipeId=key)
            self.assertEqual(response.status_code, 400)
        url = "https://studio.example:8443"
        path = "/api/preview"
        body = dict(kind="poster", brief="给茶店做张纯文字营业通知")
        for origin, status in ((url, 200), ("https://studio.example", 403), ("http://studio.example:8443", 403)):
            response = self.client.post(path, base_url=url, headers={"Origin": origin}, json=body)
            self.assertEqual(response.status_code, status, response.json)
        with patch.dict(os.environ, {"TRUPIC_TRUST_PROXY": "1"}):
            response = self.client.post(path, base_url="http://studio.example", headers={
                "Origin": "https://studio.example", "X-Forwarded-Proto": "https"}, json=body)
            self.assertEqual(response.status_code, 200)
        for raw in (b"null", b"[]", b"{"):
            self.assertEqual(self.client.post(path, content_type="application/json", data=raw).status_code, 400)

    def test_legacy_material_reservations_settle_only_the_current_merchants_lots(self):
        first = self.state["workspace"]
        second = studio.app.test_client().get("/api/state").json["workspace"]
        with studio.db(True) as c:
            for tenant in (first, second):
                wallet.grant(c, tenant, "测试", "shared-key-" + tenant, 8)
                wallet.reserve(c, tenant, "mat:weekly-poster", 4)
            wallet.finish(c, first, "mat:weekly-poster", True)
            other = c.execute("""SELECT h.amount FROM credit_hold h JOIN credit_lot l ON l.id=h.lot
                               WHERE l.tenant=? AND h.job=?""", (second, "mat:weekly-poster")).fetchall()
            self.assertEqual(sum(row["amount"] for row in other), 4)
            wallet.finish(c, second, "mat:weekly-poster", False)
            self.assertEqual(c.execute("SELECT SUM(amount) FROM credit_event WHERE tenant=? AND job=? AND action='release'",
                                      (second, "mat:weekly-poster")).fetchone()[0], 4)

    def test_only_the_current_producer_can_publish_and_settle_a_poster(self):
        row = self.state["posterRecipes"][0]
        q = post(self.client, "preview", kind="poster", brief=row["brief"], recipeId=row["id"], **self.upload()).json
        with patch.object(studio.pool, "submit"):
            job = post(self.client, "jobs", quote=q["quote"], confirmedCost=q["cost"], confirmed=True,
                       copyChoice=q["recipeChoice"]["token"], requestKey="claimed-poster").json
        with studio.db(True) as c:
            c.execute("UPDATE job SET state='running',worker_pid=? WHERE id=?", (os.getppid(), job["id"]))
            claimed = c.execute("SELECT * FROM job WHERE id=?", (job["id"],)).fetchone()
        studio.finish_version(claimed, json.loads(claimed["spec"]), {}, [], studio.DATA / claimed["tenant"])
        with studio.db(True) as c:
            self.assertFalse(c.execute("SELECT 1 FROM version WHERE work=?", (job["work"],)).fetchone())
            self.assertFalse(c.execute("SELECT 1 FROM ledger WHERE job=?", (job["id"],)).fetchone())
            c.execute("UPDATE job SET state='queued' WHERE id=?", (job["id"],))
        studio.produce(job["id"])
        studio.produce(job["id"])
        with studio.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM version WHERE work=?", (job["work"],)).fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT SUM(delta) FROM ledger WHERE job=?", (job["id"],)).fetchone()[0], -q["cost"])
