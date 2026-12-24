"""Check the files a merchant receives, including print proofs before purchase."""

import base64
import io
import json
import shutil
import subprocess
import uuid
from unittest import TestCase
from xml.etree import ElementTree

import numpy as np
from PIL import Image

from test_workflows import post, studio


class DeliveryFormats(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.credits = self.client.get("/api/state").json["credits"]

    def call(self, path, **params):
        response = post(self.client, path, **params)
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def file(self, url):
        with self.client.get(url, headers={"X-Trupic-Native": "1"}) as response:
            self.assertEqual(response.status_code, 200)
            return response.data

    def deliver(self, q):
        return self.call("agent/materials/produce", quote=q["quote"], confirmedCost=q["cost"],
                         requestKey=uuid.uuid4().hex)["material"]

    def test_floor_rules_reach_both_previews_and_pdf(self):
        first = "请等落地区域空出后再起跳\n每人限试一次"
        subtitle = "本店立定跳远活动每人限参加一次，优惠仅适用于当日堂食，不含锅底酒水"
        previous = None
        for count, rules in [(2, first), (3, first + "\n仅周五，不与其他优惠同享")]:
            q = self.call("agent/materials/quote", specKind="floor_sticker", title="立定跳远挑战",
                          subtitle=subtitle, details=rules)
            material = self.deliver(q)
            self.assertIn(subtitle, material["report"]["printedText"])
            self.assertIn(rules, material["report"]["printedText"])
            pdf = self.file(material["pdfUrl"])
            self.assertNotEqual(pdf, previous)
            previous = pdf
            previews = [base64.b64decode(q["previewDataUrl"].split(",")[1]), self.file(material["previewUrl"])]
            if shutil.which("pdftoppm"):
                previews.append(subprocess.check_output(
                    ["pdftoppm", "-singlefile", "-scale-to", "2200", "-png", "-"], input=pdf
                ))
            # Read the actual rows of white text under the yellow takeoff line.
            for preview in previews:
                with Image.open(io.BytesIO(preview)) as im:
                    pixels = np.asarray(im)
                    footer = pixels[round(im.height * .934):round(im.height * .985), :, :3]
                    occupied = np.any(np.min(footer, axis=2) > 160, axis=1)
                    self.assertEqual(np.count_nonzero(occupied & ~np.r_[False, occupied[:-1]]), count)

    def test_floor_rejects_unprintable_conditions_before_payment(self):
        for fields in [
            dict(details="\n".join(["每人限一次"] * 16)),
            dict(qrUrl="https://example.com/shop"),
            dict(tiers=[{"meters": 1.5}, {"meters": 2.6}]),
            dict(tiers=[{"meters": 1.5}, {"meters": 1.51}]),
        ]:
            with self.subTest(fields=fields):
                response = post(self.client, "agent/materials/quote", specKind="floor_sticker",
                                title="立定跳远挑战", **fields)
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("quote", response.json)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)

    def test_print_holds_the_authorized_brand_at_quote_time(self):
        self.call("brand-kit", name="青溪茶铺", color="#086B57")
        q = self.call("agent/materials/quote", specKind="board", title="今日茶席",
                      brandKit={"name": "外来署名", "color": "#000000"})
        self.call("brand-kit", name="新店名", color="#E54137")
        out = self.deliver(q)
        self.assertEqual(out["report"]["printedText"], ["青溪茶铺", "今日茶席"])
        with Image.open(io.BytesIO(self.file(out["previewUrl"]))) as im:
            self.assertEqual(im.getpixel((im.width // 2, 10)), (8, 107, 87))
        other = self.deliver(self.call("agent/materials/quote", specKind="board", title="今日茶席",
                                       style="clean_paper"))
        with Image.open(io.BytesIO(self.file(other["previewUrl"]))) as im:
            self.assertNotEqual(im.getpixel((im.width // 2, 10)), (229, 65, 55))

    def test_comic_keeps_four_illustrated_panels_for_one_to_three_facts(self):
        self.call("brand-kit", name="青溪茶铺", color="#086B57")
        cid = self.call("agent/conversations")["id"]
        for n in (1, 2, 3):
            points = ["取完封好袋口", "避光干燥存放", "香料分开放"][:n]
            card = dict(mode="knowledge", title="开封绿茶怎么收？", keyPoints=points)
            output = self.call("agent/consult/convert", targetKind="story_comic", conversation=cid,
                               card=card)["knowledgeCard"]
            svg = ElementTree.fromstring(self.file(output["svgUrl"]))
            panels = [el for el in svg if el.get("id", "").startswith("panel-")]
            self.assertEqual(len(panels), 4)
            for panel in panels:
                self.assertTrue("".join(panel.itertext()).strip())
                self.assertTrue(any(el.get("data-illustration") for el in panel.iter()))
            words = "".join(svg.itertext())
            self.assertIn("青溪茶铺", words)
            self.assertTrue(any(el.get("fill", "").upper() == "#086B57" for el in svg.iter()))
            for point in points:
                self.assertIn(point, words)
            drawing = json.loads(self.file(output["drawingUrl"]))
            groups = {el["groupIds"][0] for el in drawing["elements"] if el["type"] == "text"}
            self.assertTrue({panel.get("id") for panel in panels} <= groups)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
