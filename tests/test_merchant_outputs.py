"""Check the signed deal against the files a customer receives."""
import io
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops

import test_personal_agent
from test_workflows import post, studio
from server import agent_planner, revisions
from server.campaign import offer_and_terms
from server.creative import promotion_terms
from server.layout_engine import PROTECTED_ARCHITECTURES, compose_editorial_poster
from server.typography import Typesetter
from server.visual_review import inspect_export

SCENES = Path(__file__).resolve().parents[1] / "server/scenes"
LUNCH = "为双人套餐做一张促销海报，周一到周五11:00至14:00，双人套餐88元，仅限堂食。标题用「午休够吃一顿火锅」"
DINNER = "为双人套餐做一张促销海报，周六晚17:00至20:00，双人套餐128元，需提前一天预约。标题用「周六这锅，周五约」"


class MerchantOutputs(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("server.model.route", return_value={"url": "", "model": "", "provider": "local"}))
        self.enterContext(patch("server.model.engine_name", return_value=""))
        self.enterContext(patch.object(studio.pool, "submit"))

    def deliver(self, brief, photo, industry, product, ratio="portrait", brand=False, **options):
        x = test_personal_agent.PersonalAgentTests()
        x.setUp()
        post(x.c, "agent/profile/quick", industry=industry, product=product, businessRole="store_owner")
        if brand:
            post(x.c, "brand-kit", name="红巷", color="#72281f")
        with (SCENES / photo).open("rb") as source:
            asset = x.c.post("/api/assets", data={"image": (source, photo)}).json["id"]
        task = x.card(brief, options=dict(asset=asset, assetMode="original", assetConfirmed=True, ratio=ratio, **options))
        self.assertEqual(task["status"], "quoted", task.get("note"))
        if brand:
            post(x.c, "brand-kit", name="新店名", color="#223322")
        self.assertEqual(x.approve(task).status_code, 200)
        delivered = x.produce(task)
        self.assertEqual([i.get("error") for i in delivered["items"] if i["state"] != "complete"], [])
        poster = next(i for i in delivered["items"] if i["kind"] == "poster")
        caption = next(i for i in delivered["items"] if i["kind"] == "copy")
        with x.c.get(caption["download"]) as response:
            self.assertEqual(response.data.decode(), caption["text"])
        folder = studio.DATA / x.tenant / "works" / poster["work"] / str(poster["version"])
        source = studio.DATA / x.tenant / "assets" / asset / "original.png"
        with x.c.get(poster["download"]) as response:
            picture = Image.open(io.BytesIO(response.data)).convert("RGB")
        art = ET.parse(folder / "poster.svg")
        layer = art.find(".//{*}g[@id='source-photo']/{*}image")
        left, top, w, h = (int(layer.get(k)) for k in ("x", "y", "width", "height"))
        with Image.open(source) as original:
            reference = original.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        self.assertIsNone(ImageChops.difference(reference, picture.crop((left, top, left+w, top+h))).getbbox())
        self.assertGreaterEqual(w, picture.width * .59)
        words = "".join(art.getroot().itertext())
        if brand:
            self.assertIn("红巷", words)
            self.assertNotIn("新店名", words)
            self.assertEqual(picture.getpixel((0, picture.height-1)), (114, 40, 31))
        return task["locked"]["dealLine"], caption["text"], words, (folder / "copy.txt").read_text()

    def test_public_terms_survive_approval_copy_png_and_editable_source(self):
        for brief, offer, hours, limit, ratio in (
            (LUNCH, "双人套餐88元", "周一到周五11:00至14:00", "仅限堂食", "portrait"),
            (LUNCH, "双人套餐88元", "周一到周五11:00至14:00", "仅限堂食", "square"),
            (DINNER, "双人套餐128元", "周六晚17:00至20:00", "需提前一天预约", "portrait"),
        ):
            with self.subTest(brief=brief, ratio=ratio):
                surfaces = self.deliver(brief, "hotpot.webp", "火锅 / 餐饮", "双人套餐", ratio, brief == DINNER)
                self.assertEqual(surfaces[0], offer + " · " + hours + "，" + limit)
                for surface in surfaces:
                    for fact in (offer, hours, limit):
                        self.assertEqual(surface.count(fact), 1, surface)

    def test_supplied_deck_is_printed_and_opening_is_not_an_expiry(self):
        headline = "今天吃顿火锅"
        detail = "双人套餐包含锅底和两份小吃。"
        surfaces = self.deliver(LUNCH.split("标题用")[0], "hotpot.webp", "火锅 / 餐饮",
                                "双人套餐", ownCopy=headline + "\n" + detail)
        self.assertEqual(surfaces[0], "双人套餐88元 · 周一到周五11:00至14:00，仅限堂食")
        for surface in surfaces[1:]:
            self.assertIn(headline, surface)
            self.assertIn(detail, surface)

    def test_opaque_photo_and_decimal_amount(self):
        text = "做一张抹茶拿铁海报，周五到店价19.90元，每人限一杯。文案用「这一杯，先别搅」"
        for part in self.deliver(text, "matcha.webp", "咖啡 / 茶饮", "抹茶拿铁"):
            self.assertIn("到店价19.90元", part)
            self.assertIn("周五", part)
            self.assertIn("每人限一杯", part)

    def test_protected_editorial_seams_never_touch_source(self):
        cp = dict(title="这一杯，先别搅", body="", cta="", offer="", terms="")
        with Image.open(SCENES / "matcha.webp") as source:
            for architecture in PROTECTED_ARCHITECTURES:
                for dims in ((540,720), (540,540), (960,540)):
                    with self.subTest(architecture=architecture, dims=dims):
                        scene, ink, box, _ = compose_editorial_poster(
                            dims, source, Typesetter(), "", cp, seed_text="杯壁", architecture=architecture,
                            protected_subject=True,
                        )
                        photo = scene.crop(box)
                        original = source.convert("RGB").resize(photo.size, Image.Resampling.LANCZOS)
                        self.assertIsNone(ImageChops.difference(original, photo).getbbox())
                        self.assertIsNone(ink.crop(box).getchannel("A").getbbox())

    def test_signed_price_and_limits_are_checked_even_if_draft_loses_them(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            cp = dict(title="周六约饭", terms="", offer="")
            output = dict(width=540, height=720, dpi=72)
            plan = dict(original=DINNER, profile={}, posterArt={"composition":"photo-grid"},
                        design={"id":"photo-grid"}, output=output,
                        requiredDeal=dict(offer="88元", terms="需提前一天预约"))
            layout = studio.render(dest, plan, cp, "poster", None, "portrait", 0)
            for text, missing in (("188元，需提前一天预约", "88元"), ("88元", "需提前一天预约")):
                (dest / "copy.txt").write_text(text)
                issues = inspect_export(dest, layout, None, None, None, cp, output)
                self.assertTrue(any("海报" in m and "88元" in m for m in issues), issues)
                self.assertTrue(any("配文" in m and missing in m for m in issues), issues)

    def test_price_edit_changes_only_the_selling_price(self):
        fixed = "满19元包邮，满99元减19元，19元券，优惠券19元，运费19元，定金19元"
        cp = dict(title="茶饮19元", body="售价19元，" + fixed, posterDeck="每杯19元",
                  terms=fixed, offer="19元", cta="")
        for editing in ("quote", "revision"):
            draft = dict(cp)
            values = dict(brief=cp["body"], facts=fixed)
            if editing == "quote":
                agent_planner.correct_price(values, draft, "把19元改成29元")
            else:
                revisions.edit_request({"plan": values}, draft, "把19元改成29元", None)
            self.assertEqual(draft["terms"], fixed)
            self.assertEqual(draft["body"], "售价29元，" + fixed)
            self.assertEqual(draft["posterDeck"], "每杯29元")
            self.assertEqual(draft["offer"], "29元")
            self.assertEqual(values["facts"], fixed)
        with self.assertRaises(ValueError):
            agent_planner.correct_price({"brief": fixed}, {}, "把19元改成29元")

        values = {"brief": "拿铁19元，红茶19元"}
        with self.assertRaisesRegex(ValueError, "相同售价"):
            agent_planner.correct_price(values, {}, "把19元改成29元")
        self.assertEqual(values["brief"], "拿铁19元，红茶19元")

    def test_offer_boundaries_and_unverified_facts(self):
        def extract(brief):
            return offer_and_terms(dict(original=brief, profile={}), promotion_terms)
        self.assertEqual(extract("双人餐88元，周一至周五 11:00–14:00，不含节假日。内部进价38元。"),
                         ("双人餐88元", "周一至周五 11:00–14:00，不含节假日"))
        self.assertEqual(extract("本店周一至周五11:00-14:00双人套餐88元仅限堂食"),
                         ("双人套餐88元", "周一至周五11:00-14:00，仅限堂食"))
        self.assertEqual(extract("周五到店价19.90元，每人限一杯。供货价15元。"),
                         ("到店价19.90元", "周五，每人限一杯"))
        self.assertEqual(extract("顾客问88元吗？比如满100减20，限周末。"), ("", ""))
