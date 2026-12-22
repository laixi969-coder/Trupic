"""Public output, consent, scoped evidence and counterexamples on the shared merchant API."""

import io
import uuid
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from test_workflows import post, studio
from server import business_audit, campaign, creative, daily_assistant, wenan


class ConsumerDecisions(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.credits = self.client.get("/api/state").json["credits"]
        self.profile("家装", "厨房翻新")
        route = patch("server.model.route", return_value=dict(model="", url="", provider="local"))
        route.start()
        self.addCleanup(route.stop)

    def profile(self, industry, product, role="staff_sales"):
        response = post(
            self.client, "agent/profile/quick", industry=industry, product=product, businessRole=role
        )
        self.assertEqual(response.status_code, 200, response.json)

    def ask(self, query, mode="sales_coach"):
        payload = dict(mode=mode, query=query, requestKey=uuid.uuid4().hex)
        response = post(self.client, "agent/consult", **payload)
        self.assertEqual(response.status_code, 200, response.json)
        retry = post(self.client, "agent/consult", **payload).json
        self.assertEqual(retry["card"], response.json["card"])
        self.assertEqual(retry["consultQuota"], response.json["consultQuota"])
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
        return retry["card"]

    def test_quote_scope_and_decline(self):
        with patch("server.model.ask", side_effect=AssertionError):
            rate = self.ask("我们店厨房翻新基础套餐每平方米680元，仅含室内拆除。顾客问厨房翻新多少钱？")
            self.assertIn("每平方米680元，仅含室内拆除", rate["sayDirectly"])
            self.assertIn(
                "清运费每车300元", self.ask("顾客问清运多少钱？我们店清运费每车300元。")["sayDirectly"]
            )
            quote = self.ask("报价跟进，必选：室内拆除，没写清运。可选：内部成本300元，交付：周五")
            public = quote["businessAction"]["scripts"][0]["text"]
            self.assertIn("室内拆除", public)
            self.assertIn("清运", public)
            self.assertNotRegex(public, "成本|300|待确认|清运免费")
            compare = self.ask("报价跟进，本店总价12万元，对方总价10万元，明细未知。")
            self.assertIn("相差2万元", compare["sayDirectly"])
            stop = self.ask("报价跟进，顾客说别再联系我，清运费用没写。")
            self.assertEqual(stop["businessAction"]["kind"], "stop")
            self.assertFalse(stop["convertActions"])

    def test_untrusted_price_and_promises(self):
        self.profile("家居销售", "藤椅")
        with patch(
            "server.daily_assistant._try_model_consult",
            return_value={
                "title": "报价",
                "sayDirectly": "藤椅是320元。我们包送货。",
                "shareTemplate": "我常去，最后三份。",
                "businessAction": {"scripts": ["内部价"]},
            },
        ) as provider:
            for fact in (
                "我们店木椅售价320元",
                "顾客说别家藤椅320元",
                "我们店藤椅每套320元",
                "我们店藤椅售价320元，仅限会员",
                "我们店藤椅售价320元，还没确认",
            ):
                card = self.ask(fact + "，顾客问藤椅的报价，帮我回一句。")
                self.assertNotRegex(card["sayDirectly"], "320|包送货")
            valid = self.ask("本店藤椅售价320元，顾客问藤椅的报价，帮我回一句。")
            self.assertEqual(provider.call_count, 6)
            self.assertEqual(valid["sayDirectly"], "藤椅是320元。")
            self.assertFalse(valid.get("shareTemplate"))
            self.assertNotIn("businessAction", valid)

    def test_memory_is_not_blanket_permission(self):
        draft = "藤椅是320元。"
        for kind, text, allowed in (
            ("preference", "藤椅320元", False),
            ("fact", "藤椅成本320元", False),
            ("fact", "藤椅320元/套", False),
            ("fact", "藤椅320元", True),
        ):
            result = daily_assistant._ground_sales_text(draft, "", {}, [dict(value=text, kind=kind)])
            self.assertEqual(result, draft if allowed else "")

    def test_compare_only_public_matching_dimensions(self):
        self.profile("家居销售", "沙发")
        base = "帮顾客选，两款沙发，"
        for pairs in (
            "A款成本800元，B款成本1000元",
            "A款包安装未确认，B款周五送达",
            "A款800元，B款1000元，内部保密",
        ):
            scripts = self.ask(base + pairs)["businessAction"]["scripts"]
            self.assertTrue(scripts)
            self.assertNotRegex(str(scripts), "800|1000|周五|包安装")
        measured = self.ask(base + "A款180厘米，B款200厘米，预留190厘米。")
        self.assertIn("A款余10厘米，B款超出10厘米", measured["sayDirectly"])
        mixed = self.ask(base + "A款180厘米，B款200毫米，预留190厘米。")
        self.assertNotIn("超出", mixed["sayDirectly"])

    def test_desire_and_testable_alternative(self):
        self.profile("茶叶 / 普洱", "熟普")
        gift = self.ask("顾客问送家人怎么选茶，喜欢清淡一点的。")
        self.assertIn("清淡", gift["sayDirectly"])
        self.assertNotIn("回去商量", gift["sayDirectly"])
        door = self.ask("我们有两间带门的包间。顾客问隔音好吗？")
        self.assertIn("门外", door["sayDirectly"])
        self.assertNotRegex(door["sayDirectly"], "隔音很好|完全听不到")
        self.assertIn(
            "不用特意", self.ask("顾客说自己在家喝茶也行，为什么到店？本店有两间带门的包间。")["sayDirectly"]
        )

    def test_channel_interest_and_referral_do_not_invent_sales(self):
        self.profile("茶叶 / 普洱", "熟普", "store_owner")
        group = self.ask("老客微信群发完没人说话，推荐一周活跃和群接龙玩法", "playbook")
        self.assertEqual(len(group["groupSchedule"]), 3)
        self.assertIn("清爽", group["shareTemplate"])
        self.assertNotRegex(str(group["groupSchedule"]), "名额|限量|截止|免费|先到先得")
        invite = self.ask("老客自愿转介绍，推荐老带新活动", "playbook")
        self.assertNotRegex(invite["shareTemplate"], "常去|我买|免费|报我名字")
        self.profile("摄影", "毕业照", "solo_advisor")
        leads = self.ask("小红书内容获客，毕业季给同学留个纪念", "playbook")
        self.assertIn("站位", leads["socialPost"])
        self.assertIn("同意", leads["highlight"])

    def test_actual_results_are_not_explanations(self):
        self.profile("家装", "厨房翻新", "store_owner")
        action = self.ask(
            "丢单分析，丢单 原话：周五能装吗；丢单 店员说嫌贵；成交 原话：周五能装吗", "playbook"
        )["businessAction"]
        self.assertIn("成交顾客也提过交期", str(action["checks"]))
        self.assertIn("未知", str(action["metrics"]))
        card = self.ask("分段复盘，咨询40人，成交6单，换了文案又降价，能说明文案有效吗？", "playbook")
        self.assertIn("不能单独归因", card["postmortem"]["summary"])
        self.assertFalse(card.get("memoryCandidateId"))

    def test_screenshot_refusal_disables_follow_ups(self):
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), "white").save(buf, "PNG")
        buf.seek(0)
        asset = self.client.post("/api/assets", data={"image": (buf, "chat.png"), "authorized": "true"}).json[
            "id"
        ]
        with (
            patch("server.model.route", return_value=dict(url="local", model="fixture")),
            patch(
                "server.model.routed_chat", return_value=({"customerConcern": "客户说别再联系我"}, "fixture")
            ) as vision,
        ):
            for note in ("顾客拒绝再联系", ""):
                result = post(
                    self.client,
                    "agent/consult/screenshot",
                    asset=asset,
                    note=note,
                    analysisOnly=True,
                    reviewedScreenshot=True,
                    requestKey=uuid.uuid4().hex,
                )
                self.assertEqual(result.status_code, 200, result.json)
                card = result.json["card"]
                self.assertTrue(card["salesClosed"])
                self.assertFalse(card["replies"] or card["convertActions"] or card["followUp"])
            self.assertEqual(vision.call_count, 1)

    def test_creative_proof_and_explicit_no_action(self):
        for fact, claim in [("包间带门。隔音未确认。", "完全听不到"), ("每盘标了出炉时间", "四小时就下架")]:
            self.assertTrue(creative.unsupported_copy(claim, fact))
            self.assertEqual(business_audit.review(claim, "朋友圈")["issues"][0]["kind"], "verify")
        plan = dict(
            original="给陶杯写一条乔迁文案，不带购买引导。", profile={}, facts="杯底可刻字。费用未确认。"
        )
        self.assertTrue(creative.unsupported_copy("手作的温度", "杯底可刻字"))
        self.assertTrue(creative.unsupported_copy("这里私密而安静", "两间带门的包间。"))
        self.assertFalse(wenan.conversion(plan))
        self.assertEqual(campaign.complete_body(plan, "", "", ""), "杯底可刻字。")
