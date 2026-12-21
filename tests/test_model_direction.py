"""Exercise approved words and source pixels through the real compositor."""
import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageDraw

from test_workflows import post, studio
from server import (background, copy_choices, creative, creative_display, media,
                    model, model_poster, prompt_agent, revisions, visual_review, wenan)
from server.design import choose_style
from server.formats import output_spec


class CreativeDelivery(TestCase):
    def test_promotional_candidates_are_shareable_and_blind_review_ranks_them(self):
        p = creative.prepare("陶瓷手冲滤杯宣传海报", {}, [], dict(method="invite", name="邀请", id="t"))
        p.update(kind="poster", autoCreation=True)
        self.assertIn(wenan.SHARING, wenan.sections(p))
        for brief in ("只列规格，容量89ml", "营业时间通知", "手冲步骤图", "主标题用「第一杯」", "不用社交货币，直接介绍商品"):
            self.assertFalse(wenan.social_headline(dict(p, original=brief)), brief)
        first = dict(title="下次你请，得是你冲的。", body="手冲滤杯", cta="",
                     shareTo="总说下次请我的室友", reply="那你负责洗滤杯。")
        second = dict(first, title="你折滤纸，我来倒水。", reply="我先折一张试试。")
        for bad in (dict(first, title="手冲体验", shareTo="朋友", reply="好呀"),
                    dict(first, title="这白瓷滤杯看着就温润"),
                    dict(first, title="想学手冲吗，今天正好有空位。"),
                    dict(first, title="你带豆子了吗？", cta="进店找吧台领滤纸"),
                    dict(first, title="下次几点来？", body="进店预约体验")):
            with patch.object(model, "route", return_value=dict(provider="test", model="writer", url="")), \
                    patch.object(model, "ask", side_effect=[({"options": [bad, first, second]}, "writer"),
                                                            ({"approved": [1, 0]}, "review")]) as asked:
                rows = copy_choices.write_options({"plan": p, "asset": "", "kind": "poster"}, "local")
            self.assertEqual([r["title"] for r in rows], [second["title"], first["title"]])
            self.assertEqual(rows[0]["sharingReview"]["reply"], second["reply"])
            self.assertNotIn("shareTo", json.dumps(asked.call_args.args[1]["候选"]))
            self.assertNotIn(first["reply"], prompt_agent.poster_words(p, rows[1]))

    def test_copy_guards_distinguish_an_invitation_from_a_fake_visit(self):
        facts = "到店可以自己压一杯。注水计时，到 1 分 15 秒搅匀后慢压。"
        for bad in ("这周末去店里试了下，推荐你也来。", "我刚买了这款", "亲测好用",
                    "保证不翻车", "拿铁杯比浓缩杯胖三圈", "计时2分15秒慢压", "等30秒", "限时免费"):
            self.assertTrue(creative.unsupported_copy(bad, facts), bad)
        for supported in ("这周末去店里试试？", "计时1分15秒搅匀后慢压", "你来压，我来计时。"):
            self.assertFalse(creative.unsupported_copy(supported, facts), supported)
        self.assertFalse(creative.unsupported_copy("我刚买了这款", "用户原话：我刚买了这款"))

    def test_photo_subtitle_keeps_public_product_evidence_only(self):
        p = creative.prepare("给陶瓷滤杯做品牌海报", {"product": "陶瓷滤杯"}, [],
                             dict(method="invite", name="邀请", id="t"), facts="先润纸。进货价30元。暂不提供试用。")
        p.update(kind="poster", autoCreation=True)
        row = dict(title="你折滤纸，我来倒水。", body="先润纸", cta="",
                   shareTo="一起学手冲的同学", reply="那你也要负责洗滤杯。")
        rows = [row, dict(row, title="借你一张滤纸，换我一杯咖啡。", body="提供试用"),
                dict(row, title="说好请我喝咖啡，得是你冲的。", body="聚拢香气，导流稳定")]
        with patch.object(copy_choices, "preflight"), patch.object(
                model, "route", return_value=dict(provider="test", model="writer", url="")), patch.object(
                model, "ask", side_effect=[({"options": rows}, "writer"),
                    ({"lines": {str(i): r for i, r in enumerate(rows)}}, "editor"),
                    ({"approved": [0, 1, 2]}, "review")]):
            result = copy_choices.write_options(dict(plan=p, kind="poster", asset="sku"), "local")
        self.assertEqual([r["body"] for r in result], ["陶瓷滤杯 · 先润纸", "陶瓷滤杯", "陶瓷滤杯"])

    def test_confirmed_visit_survives_a_model_suggestion_to_book(self):
        p = creative.prepare("给陶瓷滤杯做门店海报", {"product": "陶瓷滤杯"}, [],
                             dict(method="invite", name="邀请", id="t"), facts="陶瓷滤杯，可到店跟咖啡师学折滤纸。")
        p.update(kind="poster", autoCreation=True)
        row = dict(title="你折滤纸，我来倒水。", body="陶瓷滤杯", cta="进店预约",
                   shareTo="一起学手冲的同学", reply="那你也要负责洗滤杯。")
        rows = [row, dict(row, title="说好请我喝咖啡，得是你冲的。"), dict(row, title="今天你来折。")]
        exchanges = [
            dict(index=0, quote="折到第几张", shareTo="教我手冲的同学", reply="明天就教，先练折纸。"),
            dict(index=1, quote="泡茶的手", shareTo="爱泡茶的室友", reply="那你来温杯。"),
            dict(index=2, quote="稿子里没有这句", shareTo="上次同游的朋友", reply="你记得带豆子。"),
        ]
        hooks = [dict(index=i, hookFact="错摘了标题", hookLine="跟咖啡师学折滤纸") for i in range(2)]
        with patch.object(copy_choices, "preflight"), patch.object(
                model, "route", return_value=dict(provider="test", model="writer", url="")), patch.object(
                model, "ask", side_effect=[({"options": rows}, "writer"),
                    ({"lines": {"1": dict(row, title="你泡茶的手，借我冲一次。", body="免费试用", cta="无需预约"),
                                "0": dict(row, title="折到第几张，你才肯教我？"), "2": rows[2]}}, "editor"),
                    ({"approved": [2, 1, 0], "hooks": hooks, "exchanges": exchanges}, "review")]) as asked:
            result = copy_choices.write_options(dict(plan=p, kind="poster", asset="sku"), "local")
        self.assertEqual([r["cta"] for r in result], ["可到店跟咖啡师学折滤纸"] * 2)
        self.assertEqual([r["title"] for r in result], ["你泡茶的手，借我冲一次。", "折到第几张，你才肯教我？"])
        self.assertEqual(result[0]["body"], "陶瓷滤杯")
        self.assertEqual(result[0]["reply"], "那你来温杯。")
        self.assertEqual(result[0]["closingReview"]["hookFact"], result[0]["cta"])
        reader = str(asked.call_args.args[1]["候选"])
        self.assertIn("折到第几张", reader)
        self.assertNotIn(row["title"], reader)
        self.assertNotIn(row["reply"], reader)
        self.assertEqual(set(asked.call_args.args[1]["候选"][0]), {"title", "body", "cta"})
        self.assertEqual(result[0]["writingSkill"]["version"], "4.4.0")

    def test_photo_plan_survives_review_and_prints_only_the_real_sku(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sku = Image.new("RGBA", (820, 930), (255, 255, 255))
            ImageDraw.Draw(sku).rectangle((130, 130, 689, 799), "#c83219")
            original = root / "original.png"
            sku.convert("RGB").save(original)
            sku.putalpha(sku.getchannel("G").point(lambda n: 255 if n < 200 else 0))
            sku.save(root / "subject.png")
            for mode, edge, ratio in (("cutout", "top", "portrait"), ("photograph", "right", "landscape")):
                with self.subTest(mode=mode):
                    p = creative.prepare("给咖啡器具做门店海报", {}, [], dict(method="invite", name="邀请", id="t"))
                    p.update(kind="poster", visualSource=mode, output=output_spec("poster", ratio))
                    p["design"] = choose_style(p)
                    spec = dict(kind="poster", plan=p, asset="sku", ratio=ratio)
                    model_poster.plan_draft(spec)
                    draft = dict(title="你掐表，我来压。", body="爱乐压", cta="", offer="", terms="",
                                 visualIdea="借窗影指向壶身", writingSkill={"posterHeadings": True})
                    layout = dict(textEdge=edge, align="left", scale=.88, paper="#173123", ink="#FFFFFF",
                                  face="book-song", light="window", surface="oak")
                    choice = dict(photoDirection=layout, directions={"image": "商业场景，放置另一只杯子。"})
                    with patch.object(model, "engine_name", return_value="fixture"), patch.object(
                            model, "ask", side_effect=[(choice, "director"), ({"ok": True}, "critic")]) as asks:
                        self.assertTrue(prompt_agent.elevate_for_production(spec, draft))
                        self.assertIn(draft["title"], asks.call_args_list[0].args[1]["上图定稿"])
                        self.assertFalse(prompt_agent.elevate_for_production(spec, draft))
                    prompt_agent.apply_poster_layout(p, draft)
                    self.assertNotIn("modelPoster", p)
                    dest = root / mode
                    photo = root / "subject.png" if mode == "cutout" else original
                    bg = None
                    if mode == "cutout":
                        plate = io.BytesIO()
                        Image.new("RGB", (480, 640), "#f6ecd3").save(plate, "PNG")
                        cfg = dict(model="test", url="https://example.invalid/images/generations", key="")
                        with patch.object(background, "request_generation", return_value=plate.getvalue()) as gen:
                            bg, _ = background.generate_scene(cfg, dest, p, photo, "poster", True, True)
                            self.assertEqual(background.generate_scene(cfg, dest, p, photo, "poster", False, True)[0], bg)
                            gen.assert_called_once()
                            prompt = gen.call_args.args[2]["prompt"]
                            self.assertIn("oak", prompt)
                            self.assertNotIn("另一只杯子", prompt)
                            self.assertNotIn(draft["title"], prompt)
                    result = media.render(dest, p, draft, "poster", photo, ratio, 0, background=bg)
                    issues = visual_review.inspect_export(dest, result, original, photo, None, draft, p["output"])
                    self.assertEqual(issues, [])
                    self.assertIn("模型构图", creative_display.visual_label(spec, draft, bg))
                    with Image.open(dest / "poster.png") as poster:
                        self.assertGreater(sum(n for n, pixel in poster.convert("RGB").getcolors(2000000) if pixel == (200, 50, 25)), 5000)
                    frame = result["frames"][0]
                    x, y, r, b = frame["subjectBounds"]
                    if edge == "top":
                        self.assertLess(max(box[3] for box, *_ in frame["text"]), y)
                    else:
                        self.assertGreater(min(box[0] for box, *_ in frame["text"]), r)
                    if edge == "top":
                        revisions.prepare(spec, draft, "ratio", ratio="landscape")
                        self.assertEqual(p["photoDirection"]["textEdge"], "left")
                        wide = media.render(dest, p, draft, "poster", photo, "landscape", 0, background=bg)["frames"][0]
                        self.assertLess(max(box[2] for box, *_ in wide["text"]), wide["subjectBounds"][0])

    def test_invalid_model_geometry_and_unsupported_styles_are_not_applied(self):
        valid = dict(textEdge="top", align="left", scale=.9, paper="#FFFFFF", ink="#152315", face="book-song")
        for malformed in (None, [], dict(valid, scale=True), dict(valid, scale=1.01), dict(valid, face=[]),
                          dict(valid, paper="transparent"), dict(valid, textEdge="left")):
            self.assertIsNone(prompt_agent.photo_direction(malformed, False))

    def test_print_draft_does_not_rewrite_confirmed_terms_or_create_a_job(self):
        c = studio.app.test_client()
        before = c.get("/api/state").json["credits"]
        args = dict(specKind="table_card", title="手冲体验", subtitle="陶瓷手冲滤杯", details="周末到店，进货价30元")
        valid = dict(title="说好请我喝咖啡，得是你冲的。", style="clean_paper",
                     shareTo="一直说下次请我的同学", reply="那你来洗滤杯？")
        with patch.object(model, "engine_name", return_value="writer"), patch.object(
                model, "ask", side_effect=[(valid, "writer"), ({"ok": True}, "reviewer")]) as ask:
            flags = {s["kind"]: s["canSuggest"] for s in c.get("/api/agent/materials/specs").json["specs"]}
            self.assertTrue(flags["table_card"])
            self.assertFalse(flags["menu"])
            r = post(c, "agent/materials/suggest", **args)
            self.assertEqual(r.json, dict(title=valid["title"], style="clean_paper"))
            self.assertNotIn("进货价", str(ask.call_args_list))
            self.assertNotIn("reply", ask.call_args.args[1])
            self.assertEqual(post(c, "agent/materials/suggest", **dict(args, specKind="menu")).status_code, 400)
        with patch.object(model, "engine_name", return_value="writer"), patch.object(
                model, "ask", return_value=(dict(valid, title="到店免费领取"), "writer")):
            self.assertEqual(post(c, "agent/materials/suggest", **args).status_code, 400)
        with patch.object(model, "engine_name", return_value="writer"), patch.object(
                model, "ask", return_value=(valid, "writer")):
            price = dict(args, title="周末手冲 28 元")
            self.assertEqual(post(c, "agent/materials/suggest", **price).status_code, 400)
        self.assertEqual(c.get("/api/state").json["credits"], before)
