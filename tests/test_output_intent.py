"""Contrast the actual captions and campaign calendars, not just the intent label."""

import io
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from test_workflows import post, studio
from server.daily_assistant import build_convert_brief


LUNCH = "周一到周五11:00至14:00双人套餐88元，仅限堂食。"
DINNER = "周六晚17:00至20:00双人套餐128元，需提前一天预约。"


class OutputIntent(TestCase):
    def setUp(self):
        self.enterContext(patch("server.model.route", return_value={"model": "", "url": ""}))

    def shop(self, industry, product):
        self.client = studio.app.test_client()
        self.client.get("/api/state")
        self.send("agent/profile/quick", industry=industry, product=product, businessRole="store_owner")

    def send(self, path, **data):
        response = post(self.client, path, **data)
        self.assertEqual(response.status_code, 200, response.json.get("error"))
        return response.json

    def consult(self, text, channel="朋友圈"):
        result = self.send("agent/consult", mode="playbook", query=f"{channel}内容获客，{text}",
                           requestKey=uuid4().hex)
        card = result["card"]
        self.assertEqual(card["socialPost"], card["businessAction"]["scripts"][0]["text"])
        self.assertFalse(result["conversation"]["tasks"])
        return card

    def test_same_shop_different_public_uses(self):
        for industry, product, a, b in (
            ("火锅", "双人套餐", ("工作日午市引流。本店" + LUNCH, LUNCH), ("周末晚市新客。本店" + DINNER, DINNER)),
            ("花店 / 园艺", "鲜花", ("清明送花祭奠长辈，白菊和白百合怎么搭", "白菊"), ("九月开学送老师一束向日葵", "老师")),
            ("茶叶 / 普洱", "熟普", ("跟顾客讲熟普怎么防潮存放", "受潮"), ("跟顾客讲熟普茶饼怎么撬开", "茶饼")),
            ("烘焙", "可颂", ("怎么复烤，家里只有空气炸锅", "复烤"), ("早餐通勤外带，下雨天怎么装不变软", "下雨")),
            ("宠物店", "狗狗洗护", ("到家接送洗护，本店只接3公里内的狗狗。", "只接3公里"), ("短毛犬换毛，顾客问怎么梳毛。", "毛结")),
        ):
            with self.subTest(industry=industry):
                self.shop(industry, product)
                calendars = []
                for (focus, required), (_, unrelated) in ((a, b), (b, a)):
                    copy = self.consult(focus)["socialPost"]
                    self.assertIn(required, copy)
                    self.assertNotIn(unrelated, copy)
                    plan = self.send("agent/content-plans", days=7, focus=focus)["plan"]
                    items = plan["items"]
                    self.assertEqual(len({r["title"] for r in items}), 7)
                    self.assertIn(required, items[0]["brief"] + items[0]["title"] + items[0]["photoTip"])
                    calendars.append([(r["title"], r["brief"], r["photoTip"]) for r in items])
                self.assertTrue(all(x != y for x, y in zip(*calendars)))

    def test_channel_and_handoff_keep_only_merchant_conditions(self):
        self.shop("火锅", "双人套餐")
        texts = set()
        for channel in ("朋友圈", "抖音", "视频号", "小红书"):
            card = self.consult("工作日午市引流。本店" + LUNCH + "内部成本36元。", channel)
            texts.add(card["socialPost"])
            self.assertEqual(card["socialPost"].count(LUNCH), 1)
            card["promotion"].update(check="仅内部查看", visual="画面未核实")
            for kind, label in (("poster", "推广海报"), ("video", "口播短视频"), ("copy", channel + "配文")):
                brief = build_convert_brief(card, kind, {})
                self.assertIn(label, brief)
                self.assertEqual(brief.count(LUNCH), 1)
                self.assertNotRegex(brief, "36元|成本|内部|画面未核实|去重|私信|科普图")
        self.assertEqual(len(texts), 4)

    def test_separate_restrictions_survive_the_full_month(self):
        self.shop("火锅", "双人套餐")
        focus = "午餐推广。本店" + LUNCH.replace("，", "。\n") + "不可与其他优惠同享。内部进价36元。"
        items = self.send("agent/content-plans", days=30, focus=focus)["plan"]["items"]
        self.assertEqual(len({item["title"] for item in items}), 30)
        self.assertEqual(len({item["brief"] for item in items}), 30)
        for item in items:
            self.assertIn("88元，仅限堂食，不可与其他优惠同享", item["brief"])
            self.assertNotIn("36元", str(item))

    def test_no_borrowed_or_withheld_price(self):
        self.shop("火锅", "双人套餐")
        for focus in ("别家" + LUNCH, "本店" + LUNCH + "价格还没确认。", "顾客问本店双人套餐88元吗？",
                      "本店" + LUNCH + "本店" + DINNER, "本店" + LUNCH + "请保密。",
                      "本店" + LUNCH.replace("双人", "四人"), "本店双人套餐88元，仅限特定客户"):
            with self.subTest(focus=focus):
                self.assertNotRegex(self.consult(focus)["socialPost"], "88元|128元")

    def test_change_topic_and_model_do_not_drop_or_invent_terms(self):
        self.shop("火锅", "双人套餐")
        ideas = [{"title": "周六晚双人套餐只要66元"}, {"title": "鞋柜和门怎么避让"},
                 {"title": "双人套餐怎么挑", "brief": "先看两个人都想点哪道菜。"}]
        with patch("server.model.route", return_value={"url": "local", "model": "fixture"}), \
                patch("server.model.ask", return_value=({"items": ideas}, "fixture")):
            plan = self.send("agent/content-plans", days=7, focus="周末晚市新客。本店" + DINNER)["plan"]
        self.assertNotRegex(str(plan), "66元|鞋柜")
        self.assertIn("双人套餐怎么挑", [i["title"] for i in plan["items"]])
        revised = self.send(f"agent/content-plans/{plan['id']}/items/2/action", action="replace")["plan"]
        self.assertNotEqual(plan["items"][2]["title"], revised["items"][2]["title"])
        self.assertTrue(all(item["brief"].count(DINNER) == 1 for item in revised["items"]))

    def test_file_name_is_only_an_industry_hint(self):
        self.shop("茶叶 / 普洱", "")
        data = io.BytesIO()
        Image.new("RGB", (320, 320), (95, 65, 35)).save(data, format="PNG")
        data.seek(0)
        upload = self.client.post("/api/assets", data={
            "image": (data, "普洱-内部进价38元.png"), "authorized": "true",
        }, content_type="multipart/form-data")
        result = self.send("agent/recognize-photo", asset=upload.json["id"])
        self.assertEqual(result["industry"], "茶叶 / 普洱")
        self.assertEqual(result["product"], "")
        home = self.send("agent/profile/quick", industry=result["industry"], product=result["product"],
                         businessRole="store_owner")
        self.assertNotRegex(str([result, home["recommendations"]]), "内部进价|38元")
