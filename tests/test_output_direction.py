"""Check the actual quote and silent product frames, without any model or audio calls."""

from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

from PIL import Image, ImageChops

from test_workflows import post, studio
from server import creative, merchant_offer
from server.campaign import storyboard
from server.campaign_frame import campaign_frame, moving_frame
from server.film_timing import camera_tick, frame_count, speech_spacing
from server.media import caption_layer
from server.typography import Typesetter
from server.visual_review import camera_at, map_box, package_check, text_check


SOURCE = Path(__file__).resolve().parents[1] / "docs/research/video-integration/merchant-demo/expressive/generated/original.png"


class ProductDirectionTests(unittest.TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.client.get("/api/state")
        with SOURCE.open("rb") as image:
            self.asset = self.client.post("/api/assets", data={"image": (image, "matcha.png")}).json["id"]

    def quote(self, request="", closing="先看杯壁，再搅一搅。", **options):
        conversation = post(self.client, "agent/conversations").json["id"]
        response = post(
            self.client, f"agent/conversations/{conversation}/messages",
            text="用抹茶拿铁的商品图做15秒带货视频。" + request,
            requestKey=uuid.uuid4().hex,
            options=dict(asset=self.asset, promotedItem="抹茶拿铁",
                         ownCopy=f"这一杯，先别搅。\n你看，抹茶和牛奶分层清晰。\n{closing}", **options),
        )
        self.assertEqual(response.status_code, 200, response.json)
        return response.json["tasks"][-1]

    def video_spec(self, card):
        self.assertEqual(card["status"], "quoted", card)
        with studio.db() as c:
            token = c.execute("SELECT quote FROM agent_task WHERE id=?", (card["id"],)).fetchone()[0]
        return next(i["spec"] for i in studio.quotes.loads(token)["items"] if i["spec"]["kind"] == "video")

    def test_single_photo_crop_matches_the_signed_script_and_closes_on_the_product(self):
        card = self.quote()
        spec = self.video_spec(card)
        plan = spec["plan"]
        draft = {**spec["replacement"], **card["locked"], "detailLine": card["locked"]["body"]}
        shots = storyboard(plan, draft, SOURCE)
        self.assertEqual(shots, card["storyboard"])
        self.assertEqual([s["narration"] for s in shots],
                         ["这一杯，先别搅。", "你看，抹茶和牛奶分层清晰。", "先看杯壁，再搅一搅。"])
        self.assertEqual(shots[-1]["caption"], "抹茶拿铁")
        feature = shots[1]["evidence"]["region"]
        self.assertTrue(feature[0] < .5 < feature[2] and feature[1] < .45 < feature[3])
        self.assertLess(feature[2] - feature[0], .75)
        size = (720, 1280)
        with Image.open(SOURCE) as image:
            original = image.convert("RGB")
        widths = []
        for i, shot in enumerate(shots, 1):
            ts = Typesetter()
            ts.audit_text = []
            display = dict(shot, line="" if shot["line"] == shot["narration"] else shot["line"])
            plate, title, box = campaign_frame(plan, draft, display, size, SOURCE, None, ts, i)
            l, t, r, b = box
            if t > 0:
                # The margin joins the source image exactly at its top edge.
                left, right = max(0, l), min(size[0], r)
                self.assertIsNone(ImageChops.difference(plate.crop((left,t-1,right,t)),
                                                       plate.crop((left,t,right,t+1))).getbbox())
            entry = dict(size=size, cameraShot=i, text=ts.audit_text, frameCount=frame_count(shot), subjectBounds=box)
            label, samples = caption_layer(dict(text=shot["narration"]), entry, ts)
            for tick in (0, entry["frameCount"]//2, entry["frameCount"]-1):
                frame = moving_frame(plate, None, i, camera_tick(tick, entry["frameCount"]))
                frame.paste(title, mask=title.getchannel("A"))
                frame.paste(label, mask=label.getchannel("A"))
                region = map_box(box, camera_at(entry, tick), size)
                if tick == 0:
                    widths.append(region[2] - region[0])
                self.assertIsNone(package_check(frame, region, original, None, None, i == 3))
                if i == 2:
                    self.assertIsNone(package_check(frame, region, original, None, feature, True, feature=True))
                self.assertIsNone(text_check(frame, [*entry["text"], *samples], (0,0,*size), size))
        self.assertGreater(widths[1], widths[0] * 1.2)
        self.assertGreater(widths[1], widths[2] * 1.4)

    def test_checked_offer_with_colloquial_day_or_date(self):
        for day, spoken in (("周五", "星期五"), ("本周末", "本周末"), ("12月28日", "十二月二十八号")):
            with self.subTest(day=day):
                request = day + "到店18.90元。"
                bad = self.quote(request, day + "到店19.90元。")
                self.assertEqual(bad["status"], "waiting_input")
                self.assertIn("价格不符", bad["note"])
                good = self.quote(request, day + "到店18.90元。")
                self.assertEqual(good["status"], "quoted", good)
                offer = good["merchantOffer"]
                self.assertIn(day, good["storyboard"][-1]["caption"])
                merchant_offer.require_facts(spoken + "到店十八块九", offer, "口播", audio=True)
                with self.assertRaises(ValueError):
                    merchant_offer.require_facts(spoken + "到店十九块九", offer, "口播", audio=True)
                with self.assertRaises(ValueError):
                    merchant_offer.require_facts("12月27日到店18.90元", offer, "字幕")

    def test_unverified_detail_prompts_for_a_mark_or_a_new_photo_before_payment(self):
        request = "第二镜重点展示杯壁分层。"
        raw = self.quote(request)
        self.assertEqual(raw["status"], "quoted")
        self.assertIn("框选", raw["note"])
        self.assertNotIn("特写", raw["storyboard"][1]["camera"])
        region = [.35, .4, .65, .58]
        marked = self.quote(request, assetConfirmed=True, visualDetail={"region": region, "label": "杯壁分层"})
        self.assertFalse(marked["note"])
        self.assertEqual(marked["storyboard"][1]["evidence"]["region"], region)
        self.assertEqual(marked["storyboard"][1]["narration"], raw["storyboard"][1]["narration"])
        with (Path(__file__).resolve().parents[1] / "miniprogram/images/home.png").open("rb") as thumbnail:
            self.asset = self.client.post("/api/assets", data={"image": (thumbnail, "too-small.png")}).json["id"]
        blocked = self.quote(request)
        self.assertEqual(blocked["status"], "waiting_input")
        self.assertIn("补拍", blocked["note"])
        self.assertFalse(blocked["quoteId"])

    def test_wording_does_not_mistake_a_duration_or_example_for_an_offer(self):
        for request in ("本周末到店拍15秒", "12月28日到店16点", "例如本周末到店19元。", "12月28日12元券",
                        "周五到店18元起。", "12月28日到店价18美元。"):
            self.assertIsNone(merchant_offer.confirmed_offer(request, "", ""), request)
        with self.assertRaisesRegex(ValueError, "核对活动日期"):
            merchant_offer.confirmed_offer("2月30日到店价18元", "", "")
        change = merchant_offer.parse_change("12月28日价从12改到19")
        self.assertEqual(merchant_offer.replace_amount("12月28日价12，满99元减12元。", change),
                         "12月28日价19.00，满99元减12元。")
        self.assertEqual(merchant_offer.replace_amount("12月28日到店12元，另送12元优惠券。", change),
                         "12月28日到店19.00元，另送12元优惠券。")
        self.assertEqual(merchant_offer.replace_amount("12月28日12元券", change), "12月28日12元券")

    def test_regenerate_a_generic_invitation_but_do_not_change_a_supplied_one(self):
        card = self.quote(closing="来店里点一杯。")
        plan = self.video_spec(card)["plan"]
        self.assertEqual(card["storyboard"][-1]["narration"], "来店里点一杯。")
        sample = dict(开场台词="这一杯先别搅。", 细节台词="看杯壁，抹茶和牛奶分了层。",
                      收尾台词="来店里点一杯。", 发布配文="一杯抹茶拿铁，先看杯壁。")
        with patch("server.model.engine_name", return_value="fixture"), patch(
            "server.model.ask", return_value=(sample, "fixture")
        ):
            flagged = creative.generate_copy(plan)
        self.assertIn("收尾", flagged["reviewFlag"])

    def test_speech_spacing_uses_only_unoccupied_time(self):
        self.assertEqual(speech_spacing(0, 1, 2), (0, 0))
        self.assertEqual(speech_spacing(1, 1, -.2), (0, 0))
        for count in (1, 2, 3):
            for spare in (.1, 1, 3):
                lead, gap = speech_spacing(2, count, spare)
                self.assertGreater(lead, 0)
                self.assertLessEqual(lead + gap * (count - 1), spare)
