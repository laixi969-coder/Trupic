"""Verify commercial studio optics, pixel-fidelity invariants, CJK typography禁则,
and empty-scene prompt alignment."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from test_workflows import post, studio  # noqa: F401 - initializes isolated temp DB before server.store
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

    def test_atomic_science_units_survive_closing_punctuation_pullback(self):
        ts = Typesetter()
        lines_temp = ts.wrap("水温超过 94℃ 容易把深烘豆尾段苦涩味一起拽出来，中深烘建议 88-90℃。", 27, "body", 440)
        self.assertTrue(
            any("88-90℃" in ln for ln in lines_temp),
            f"Temperature range split on pullback: {lines_temp}",
        )
        lines_time = ts.wrap("磨得太细会让水流堵在滤纸里超过 3 分钟，过萃发涩最常见就是磨太细。", 32, "body", 520)
        self.assertTrue(
            any("3 分钟" in ln for ln in lines_time),
            f"Duration unit split across lines: {lines_time}",
        )
        font = print_material._pil_font(print_material.SANS_FONT_PATH, 27)
        pm_lines = print_material._wrap_px("磨得太细会让水流堵在滤纸里超过 3 分钟，建议 88-90℃。", font, 430, max_lines=4)
        self.assertTrue(any("3 分钟" in ln for ln in pm_lines), pm_lines)
        self.assertTrue(any("88-90℃" in ln for ln in pm_lines), pm_lines)

    def test_knowledge_formats_render_highlights_rounded_svg_and_verbatim_copy(self):
        import xml.etree.ElementTree as ET
        from server import knowledge_visuals as kv
        from server.store import DATA

        card = {
            "headline": "手冲咖啡为什么有时发涩？",
            "painPoint": "明明买了精品豆，在家一冲就又苦又涩？",
            "keyPoints": [
                "中深烘建议水温 88-90℃，避免过萃苦涩。",
                "水流堵在滤纸里超过 3 分钟多半是磨太细。",
                "最后 30ml 尾段水杂味重，提前移开更干净。",
            ],
            "sayDirectly": "先把水温降到90℃、研磨调粗一格试试。",
            "sourceCaption": "门店实测整理",
        }
        profile = {"name": "山谷手冲", "industry": "咖啡 / 茶饮", "brandKit": {"name": "山谷手冲", "color": "#2f5a41"}}
        with tempfile.TemporaryDirectory() as tmp:
            tenant = f"test_kv_{Path(tmp).name}"
            try:
                for kind in kv.STORY_FORMATS:
                    res = kv.render_card(tenant, card, kind, profile=profile, theme="illustration")
                    pages = res.get("pages") or [res]
                    all_svg_text = ""
                    has_rounded = False
                    has_highlight = False
                    for pg in pages:
                        svg_path = DATA / tenant / "knowledge_cards" / f"{pg['id']}.svg"
                        png_path = DATA / tenant / "knowledge_cards" / f"{pg['id']}.png"
                        self.assertTrue(png_path.is_file())
                        tree = ET.parse(svg_path)
                        root = tree.getroot()
                        all_svg_text += "".join(root.itertext())
                        for el in root.iter():
                            if el.attrib.get("rx"):
                                has_rounded = True
                            if el.attrib.get("fill-opacity") == "0.54":
                                has_highlight = True
                    for pt in card["keyPoints"]:
                        self.assertIn(pt, all_svg_text, kind)
                    self.assertTrue(has_rounded, f"Missing rounded cards in {kind}")
                    self.assertTrue(has_highlight, f"Missing factual number highlights in {kind}")
                # Offline print_material.render_knowledge_card also works cleanly.
                pm_card = print_material.render_knowledge_card(tenant, card, profile=profile, theme="paper")
                self.assertTrue(Path(pm_card["path"]).is_file())

                # Diverse color worlds: topics across industries must NOT collapse into beige + green.
                worlds = {
                    kv.choose_color_world({"title": t, "question": ""}, "illustration", industry=ind, kind=kv.STORY_SINGLE)[0]
                    for ind, t in (
                        ("摄影 / 数码", "手机拍商品为什么发灰"),
                        ("鲜花 / 花艺", "鲜花回家怎么多开5天"),
                        ("火锅 / 烧烤", "毛肚怎么涮才脆嫩"),
                        ("服装 / 穿搭", "纯棉T恤怎么洗不变形"),
                        ("水果 / 饮品", "怎么挑甜脆脐橙"),
                    )
                }
                self.assertGreaterEqual(len(worlds), 4, f"Expected diverse non-beige worlds, got {worlds}")
                # Dark editorial worlds render cleanly with high contrast and verbatim SVG text.
                for dark_world in ("midnight_cosmos", "obsidian_gold"):
                    res_d = kv.render_card(tenant, card, kv.STORY_CONTRAST, profile=profile, world_id=dark_world)
                    self.assertEqual(res_d["colorWorld"], dark_world)
                    svg_d = ET.parse(DATA / tenant / "knowledge_cards" / f"{res_d['id']}.svg")
                    txt_d = "".join(svg_d.getroot().itertext())
                    for pt in card["keyPoints"]:
                        self.assertIn(pt, txt_d)
            finally:
                import shutil
                shutil.rmtree(DATA / tenant, ignore_errors=True)

    def test_poster_copy_chat_edits_revisions_and_merchant_body_take_effect(self):
        import uuid
        import test_personal_agent
        from test_workflows import post
        from server import campaign_frame, model, revisions
        from server.design import choose_style

        x = test_personal_agent.PersonalAgentTests()
        x.setUp()
        c = x.c
        with (Path(__file__).resolve().parents[1] / "server/scenes/matcha.webp").open("rb") as f:
            asset = c.post("/api/assets", data={"image": (f, "matcha.webp")}).json["id"]
        cid = post(c, "agent/conversations", project="").json["id"]

        def send(text, options=None):
            r = post(
                c,
                f"agent/conversations/{cid}/messages",
                text=text,
                options=options or {},
                requestKey=uuid.uuid4().hex,
            )
            self.assertEqual(r.status_code, 200, r.json)
            return r.json["tasks"][-1]

        with patch.object(model, "engine_name", return_value="qwen3.8-flash"):
            send("帮我做一张抹茶拿铁海报，主标题用「夏日先别搅」", {"kind": "poster", "asset": asset, "assetConfirmed": True})
            t1 = send("使用我的文案", {"kind": "poster", "ownCopy": "夏日先别搅\n周五到店19.9元"})
            self.assertEqual(t1["locked"]["title"], "夏日先别搅")
            self.assertEqual(t1["locked"]["body"], "周五到店19.9元")

            # Field edit in chat must update locked title without dropping body or keeping quotes.
            t2 = send("把标题改成「冰爽一夏」", {"kind": "poster"})
            self.assertEqual(t2["locked"]["title"], "冰爽一夏")
            self.assertEqual(t2["locked"]["body"], "周五到店19.9元")

            # Full copy edit in chat must replace locked title + body.
            t3 = send("把文案改成：这一杯先别搅\n周五到店立减5元", {"kind": "poster"})
            self.assertEqual(t3["locked"]["title"], "这一杯先别搅")
            self.assertEqual(t3["locked"]["body"], "周五到店立减5元")

            # Rewrite request must clear locked copy & return to waiting_copy (not switch to copy-only task).
            t4 = send("重写文案，换个更有梗的", {"kind": "poster"})
            self.assertEqual(t4["status"], "waiting_copy")
            self.assertIsNone(t4.get("locked"))

        # Completed-work revision strips Chinese corner brackets & clears stale fullPosterPrompt/emphasis.
        spec = {"kind": "poster", "plan": {"original": "抹茶拿铁海报", "facts": ""}}
        cp = {"title": "旧标题", "body": "旧正文", "cta": "", "emphasis": "旧标", "fullPosterPrompt": "stale"}
        revisions.edit_request(spec, cp, "把海报标题改成「新主打」", None)
        self.assertEqual(cp["title"], "新主打")
        self.assertNotIn("fullPosterPrompt", cp)
        self.assertNotIn("emphasis", cp)

        # Merchant-supplied body ("商家定稿") must NOT be dropped by offer/detail in studio campaign_frame.
        plan = creative.prepare("抹茶拿铁海报", {"name": "春山茶室", "product": "抹茶拿铁"}, [], {"method": "invite", "name": "新品", "id": "t"})
        plan.update(
            kind="poster",
            subject="抹茶拿铁",
            output=output_spec("poster", "portrait", 720),
            posterArt={"composition": "studio", "detail": "默认细节不应覆盖商家副标题"},
        )
        plan["design"] = choose_style(plan)
        ts = Typesetter()
        ts.editable_text = []
        merchant_cp = {
            "title": "这一杯先别搅",
            "body": "宇治现磨配冰牛乳",
            "offer": "19.9元",
            "terms": "周五专享",
            "cta": "",
            "engine": "商家定稿",
        }
        campaign_frame.campaign_frame(plan, merchant_cp, None, (720, 960), None, None, ts, 0)
        rendered_text = "".join(run for block in ts.editable_text for _, run, _, _ in block)
        self.assertIn("宇治现磨配冰牛乳", rendered_text)
        self.assertIn("19.9元", rendered_text)

    def test_seedream_text_to_image_allows_same_provider_edit_during_repair(self):
        import io
        from unittest.mock import patch
        from server import model_poster

        selection = {
            "channel": "image",
            "provider": "atlas",
            "model": "bytedance/seedream-v5.5/text-to-image",
        }
        edit_cfg = {
            "provider": "atlas",
            "model": model_poster.SEEDREAM_EDIT,
            "url": "https://api.atlascloud.ai/v1/images/generations",
            "key": "k",
        }
        with tempfile.TemporaryDirectory() as tmp:
            draft_path = Path(tmp) / "draft.png"
            Image.new("RGB", (540, 720), (240, 236, 228)).save(draft_path)
            buf = io.BytesIO()
            Image.new("RGB", (540, 720), (235, 232, 224)).save(buf, "PNG")
            repair_dir = Path(tmp) / "model-repair"
            with patch.object(model_poster, "connection", return_value=("edit", edit_cfg)), \
                 patch.object(model_poster.atlas_image, "matches", return_value=True), \
                 patch.object(model_poster.atlas_image, "generate", return_value=buf.getvalue()) as gen_mock:
                model_poster.render_draft(
                    repair_dir,
                    selection,
                    "修补海报文字",
                    draft_path,
                    {"width": 540, "height": 720, "dpi": 150},
                )
            self.assertTrue((repair_dir / "model-poster.png").is_file())
            self.assertEqual(gen_mock.call_count, 1)

    def test_offer_threshold_copy_dedupe_layout_rule_and_1k_model_split(self):
        import io
        from unittest.mock import patch
        from server import atlas_image, campaign, model_poster, prompt_agent
        from server.design import choose_style
        from server.formats import output_spec

        # 1. Spending threshold "满50元送冰豆浆1杯" must not pollute offer as "28元，50元".
        offer, terms = campaign.offer_and_terms(
            {
                "original": "手工黑松露鲜肉小笼28元/笼（8只），堂食满50元送冰豆浆1杯",
                "facts": "",
                "profile": {"facts": ""},
            },
            lambda _: "",
        )
        self.assertEqual(offer, "28元")
        self.assertNotIn("50元", offer)

        # 2. dedupe_poster_deck strips duplicate price/terms clauses from body in poster_words
        # while keeping merchant-locked copy untouched.
        plan = {
            "kind": "poster",
            "subject": "现烤开心果巴斯克",
            "original": "给麦光手作烘焙做新品海报",
            "facts": "切件32元，下午2点出炉，仅限堂食与到店自提",
            "profile": {"name": "麦光手作烘焙"},
            "output": output_spec("poster", "portrait", 1080),
            "design": choose_style({"kind": "poster", "subject": "现烤开心果巴斯克", "original": "新品海报", "profile": {"name": "麦光手作烘焙"}}),
        }
        copy = {
            "title": "别问，问就是开心果脑袋",
            "body": "纯西西里开心果酱调制的浓绿流心，切件32元。仅限堂食与到店自提。",
            "offer": "32元",
            "terms": "下午2点，仅限堂食与到店自提",
            "cta": "下午2点麦光见",
        }
        words = prompt_agent.poster_words(plan, copy)
        self.assertIn("纯西西里开心果酱调制的浓绿流心", words)
        self.assertEqual(sum("仅限堂食与到店自提" in w for w in words), 1)
        # Original copy dict remains intact for text previews.
        self.assertIn("仅限堂食与到店自提", copy["body"])
        # Merchant-locked copy is never stripped.
        merchant_copy = dict(copy, engine="商家定稿")
        self.assertEqual(prompt_agent.dedupe_poster_deck(merchant_copy), copy["body"])

        # 3. Clean layout rule bans fake seals, promo sticker icons, borders, and edge overlap.
        full_prompt = prompt_agent.full_poster_prompt(plan, copy)
        self.assertIn("仿篆刻印章", full_prompt)
        self.assertIn("促销小图标贴纸", full_prompt)
        self.assertIn("严禁压边", full_prompt)

        # 4. All Atlas 1K presets stay strictly <= 2.36M px for Seedream 5.0 Pro.
        for w, h in ((1080, 1440), (1440, 1080), (1080, 1080), (1080, 1920), (1920, 1080), (1000, 1500)):
            chosen = atlas_image.pick_size(atlas_image.SEEDREAM_5_PRO, w, h)
            pw, ph = map(int, chosen.split("*"))
            self.assertLessEqual(pw * ph, atlas_image.PRO_MAX_PIXELS)
        self.assertEqual(atlas_image.pick_size(atlas_image.SEEDREAM_5_PRO, 1080, 1440), "864*1152")
        self.assertEqual(atlas_image.pick_size(atlas_image.SEEDREAM_55, 1080, 1440), "864*1152")
        self.assertEqual(atlas_image.pick_size(atlas_image.MINIMAX_H3_IMAGE, 1080, 1440), "864*1152")

        # 5. Scene split routing: poster -> 5.0 Pro, knowledge -> 5.5, reference -> 5.5/edit.
        base_cfg = {
            "provider": "atlas",
            "model": atlas_image.SEEDREAM_55,
            "url": "https://api.atlascloud.ai/v1/images/generations",
            "key": "k",
        }
        with patch.object(model_poster.providers, "require_catalog_model"), \
             patch.object(model_poster.model_admission, "formal", return_value=False):
            p_cfg = model_poster._split_atlas_seedream(base_cfg, has_reference=False, purpose="poster")
            k_cfg = model_poster._split_atlas_seedream(base_cfg, has_reference=False, purpose="knowledge")
            e_cfg = model_poster._split_atlas_seedream(base_cfg, has_reference=True, purpose="poster")
        self.assertEqual(p_cfg["model"], atlas_image.SEEDREAM_5_PRO)
        self.assertEqual(k_cfg["model"], atlas_image.SEEDREAM_55)
        self.assertEqual(e_cfg["model"], atlas_image.SEEDREAM_EDIT)

        # 6. model-repair allows SEEDREAM_EDIT when primary draft was Seedream 5.0 Pro.
        selection = {"channel": "image", "provider": "atlas", "model": atlas_image.SEEDREAM_5_PRO}
        edit_cfg = {**base_cfg, "model": atlas_image.SEEDREAM_EDIT}
        with tempfile.TemporaryDirectory() as tmp:
            draft_path = Path(tmp) / "draft.png"
            Image.new("RGB", (540, 720), (240, 236, 228)).save(draft_path)
            buf = io.BytesIO()
            Image.new("RGB", (540, 720), (235, 232, 224)).save(buf, "PNG")
            repair_dir = Path(tmp) / "model-repair"
            with patch.object(model_poster, "connection", return_value=("edit", edit_cfg)), \
                 patch.object(model_poster.atlas_image, "matches", return_value=True), \
                 patch.object(model_poster.atlas_image, "generate", return_value=buf.getvalue()) as gen_mock:
                model_poster.render_draft(
                    repair_dir, selection, "修补文字", draft_path, {"width": 540, "height": 720, "dpi": 150}
                )
            self.assertEqual(gen_mock.call_count, 1)

        # 7. OCR vision false-positive guard overrides only when realDefect is explicitly False.
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "poster.png"
            Image.new("RGB", (540, 720), (250, 248, 244)).save(img_path)
            ocr_rep = {"status": "review", "reason": "未完整读到「HAND-WRAPPED」", "correction": "补齐"}
            with patch.object(model_poster.model, "route", return_value={"model": "qwen3.8-omni-flash", "url": "https://x"}), \
                 patch.object(model_poster.model, "routed_chat", return_value=({"realDefect": False, "reason": "弧形英文完整清晰"}, "qwen3.8-omni-flash")):
                passed = model_poster.confirm_ocr_with_vision(img_path, ["HAND-WRAPPED"], ocr_rep)
            self.assertEqual(passed["status"], "matched")
            self.assertIn("ocrGuard", passed)
            with patch.object(model_poster.model, "route", return_value={"model": "qwen3.8-omni-flash", "url": "https://x"}), \
                 patch.object(model_poster.model, "routed_chat", return_value=({"realDefect": True, "reason": "确实缺字"}, "qwen3.8-omni-flash")):
                kept = model_poster.confirm_ocr_with_vision(img_path, ["HAND-WRAPPED"], ocr_rep)
            self.assertEqual(kept["status"], "review")


if __name__ == "__main__":
    unittest.main()
