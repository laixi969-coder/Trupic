"""Behaviour of merchant outputs with no network-backed image generator."""
import json
import io
from unittest.mock import patch
from PIL import Image, ImageDraw
from unittest import TestCase
from uuid import uuid4
from xml.etree import ElementTree as ET

from test_workflows import studio, post
from server import creative, knowledge_visuals as kv, knowledge_film, posters
from server.store import DATA
from server.typography import Typesetter


def plan(brief, **profile):
    return creative.prepare(brief, profile, [], dict(method="invite", name="邀请", id="local"))


class LocalDelivery(TestCase):
    def test_never_assume_the_merchant_sells_a_different_item(self):
        for brief, product in [
            ("做一张抹茶蛋糕海报", "抹茶拿铁"),
            ("这次推巧克力生日蛋糕", "黄油可颂"),
            ("鲜橙果篮上新", "鲜橙"),
            ("给美甲店做一张预约海报", "美甲"),
            ("主推火锅底料包装", "双人火锅"),
        ]:
            with self.subTest(brief=brief):
                self.assertFalse(plan(brief, product=product)["scenePhoto"])
        self.assertFalse(plan("招牌新品", product="黄油可颂")["scenePhoto"])
        self.assertFalse(plan("双人火锅，满100元减20元")["scenePhoto"])

    def test_product_requires_a_real_source_before_charging(self):
        client = studio.app.test_client()
        before = client.get("/api/state").json
        brief = "给抹茶蛋糕做商品海报"
        result = post(client, "preview", kind="poster", brief=brief)
        self.assertEqual(result.status_code, 400)
        self.assertIn("上传", result.json["error"])
        result = post(client, "creations/plan", brief=brief, deliveryMode="image", ratio="portrait")
        self.assertFalse(result.json["ready"])
        self.assertIn("上传", result.json["message"])
        self.assertNotIn("quote", result.json)
        self.assertEqual(before["credits"], client.get("/api/state").json["credits"])


    def test_upload_and_cutout_reach_poster_pdf_and_history_without_stock(self):
        # A geometric test target lets us check foreground pixels and transparent margins.
        art = Image.new("RGBA", (1200, 1500), (255, 255, 255, 0))
        draw = ImageDraw.Draw(art)
        draw.rectangle((270, 250, 929, 1249), "#234a3b")
        draw.ellipse((380, 530, 820, 970), "#d84428")
        source = io.BytesIO()
        art.save(source, "PNG")
        c = studio.app.test_client()
        c.get("/api/state")
        source.seek(0)
        asset = c.post("/api/assets", data={"image": (source, "门店原图.png")}).json
        self.assertEqual(asset["file"], "subject.png")
        for mode, label in (("original", "商家原图"), ("cutout", "原图抠图")):
            with self.subTest(mode=mode):
                args = dict(asset=asset["id"], assetMode=mode, assetConfirmed=True)
                quote = post(c, "preview", kind="poster", recipeId="industry-tea",
                             brief="做一张新品海报，标题用「山间一杯茶」，活动价16元，每人限购两份。",
                             promotedItem="山间一杯茶", **args).json
                with patch.object(studio.pool, "submit"):
                    job = post(c, "jobs", quote=quote["quote"], confirmedCost=quote["cost"],
                               confirmed=True, copyChoice=quote["recipeChoice"]["token"],
                               requestKey=uuid4().hex).json
                studio.produce(job["id"])
                version = c.get("/api/works/" + job["work"]).json["versions"][0]
                self.assertEqual(version["sourceLabel"], label)
                with c.get(version["download"]) as download, Image.open(io.BytesIO(download.data)) as im:
                    colors = im.convert("RGB").getcolors(100000)
                    self.assertGreater(sum(n for n, rgb in colors if rgb == (216, 68, 40)), 4000)
                    white = sum(n for n, rgb in colors if rgb == (255, 255, 255))
                    self.assertEqual(white > 50000, mode == "original")

                q = post(c, "agent/materials/quote", specKind="table_card",
                         title="山间一杯茶", subtitle="满100元减20元", **args).json
                self.assertIn(label, q["preflight"]["sourceLabel"])
                material = post(c, "agent/materials/produce", quote=q["quote"],
                                confirmedCost=q["cost"], requestKey=uuid4().hex).json["material"]
                self.assertIn(label, material["report"]["sourceLabel"])
                with c.get(material["pdfUrl"]) as result:
                    self.assertIn(b"/Photo", result.data)
                groups = c.get("/api/agent/promotions").json["groups"]
                labels = {f["sourceLabel"] for g in groups for f in g["items"]}
                self.assertIn(label, labels)
                self.assertIn(material["report"]["sourceLabel"], labels)

        low = post(c, "agent/materials/quote", specKind="board", widthMm=1000, heightMm=1800,
                   title="试饮", **args).json
        self.assertFalse(low["preflight"]["imageResolutionOk"])
        self.assertEqual(low["preflight"]["sourceLabel"], "纯文字排版")
        before = c.get("/api/state").json["credits"]
        rejected = post(c, "agent/materials/produce", quote=low["quote"],
                        confirmedCost=low["cost"], requestKey=uuid4().hex)
        self.assertGreaterEqual(rejected.status_code, 400)
        self.assertEqual(c.get("/api/state").json["credits"], before)

    def test_private_prices_stay_off_poster_and_storyboard(self):
        from server.campaign import storyboard
        p = plan("做一张可颂海报，活动价16元，限每人两份", name="南街面包房", product="黄油可颂",
                 facts="进货价6元，内部底价10元。上午十点出炉")
        cp = creative.draft_copy(p)
        ts = Typesetter()
        ts.editable_text = []
        posters.poster(p, cp, None, (1080,1440), typesetter=ts)
        poster_text = "".join(chunk for row in ts.editable_text for _,chunk,_,_ in row)
        for words in (poster_text, json.dumps(storyboard(p,cp),ensure_ascii=False)):
            self.assertNotRegex(words, "进货价|底价|10元")
            self.assertIn("16元",words)
            self.assertIn("限每人两份",words)
        self.assertIn("上午十点出炉",poster_text)

    def test_qualified_discount_is_not_a_price_or_a_weekend_special(self):
        from PIL import Image
        from server.layout_engine import ALL_ARCHITECTURES, compose_editorial_poster
        copy = dict(title="两人开锅", body="两位一起用", offer="满100元减20元",
                    terms="仅限堂食，每桌限一次", cta="到店出示")
        with Image.open(posters.SCENES / "hotpot.webp") as scene:
            for arch in ALL_ARCHITECTURES:
                for size in ((1080, 1440), (1080, 1080), (1920, 1080)):
                    with self.subTest(arch=arch, size=size):
                        ts = Typesetter()
                        ts.editable_text = []
                        compose_editorial_poster(size, scene, ts, "南街小馆", copy, architecture=arch)
                        text = "".join(chunk for row in ts.editable_text for _, chunk, _, _ in row)
                        self.assertIn(copy["offer"], text)
                        self.assertEqual(text.count("100元"), 1)
                        self.assertIn(copy["terms"], text)
                        self.assertNotRegex(text, "本周主打|尝鲜价|特惠|NO[.]")

    def test_mobile_minimum_size_and_no_tiny_legal_copy(self):
        card = dict(headline="满减能叠加吗？", keyPoints=["每桌仅限一次。"] * 3,
                    complianceNotice="仅限堂食，每桌限一次。" * 26)
        with self.assertRaisesRegex(ValueError,"精简|拆分|缩短"):
            kv.render_card("typeproof",card,kv.STORY_COMIC)

    def test_card_has_a_relevant_illustration_without_changing_claims(self):
        for word,subject in [("可颂","croissant"),("手冲咖啡","coffee"),("茶匙","spoon"),("水果称重","scale"), ("称咖啡粉","coffee-scale"), ("拍下参数","camera")]:
            with self.subTest(word=word):
                card=dict(headline=word+"怎么选？",keyPoints=[word+"先看哪一步？","确认可选规格。","对照实际价格。"])
                art=kv.render_card("typeproof",card,kv.STORY_SINGLE)
                svg=ET.parse(DATA/"typeproof"/"knowledge_cards"/(art["id"]+".svg"))
                self.assertIn(subject, [n.get("data-illustration") for n in svg.iter()])
                for point in card['keyPoints']:
                    self.assertIn(point,"".join(svg.getroot().itertext()))

    def test_shot_durations_and_subtitles_preserve_conditions(self):
        content=kv.card_content(dict(headline="双人午餐",keyPoints=["两位一起用。","满100元减20元。","仅限堂食。"]))
        cp=dict(title=content["title"],body="\n".join(content["points"]),cta="",terms="每桌限一次")
        cp["storyboard"]=kv.storyboard(content,cp,15)
        folder=DATA/"video-proof"/uuid4().hex
        knowledge_film.render(folder,dict(output=dict(width=540,height=960,duration=15,dpi=72),knowledgeVisual=content),cp)
        srt=(folder/"captions.srt").read_text()
        self.assertIn("每桌限一次",srt)
        self.assertIn("满100元减20元",srt)
        self.assertIn("00:00:15,000",srt)
