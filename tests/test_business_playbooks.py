"""End-to-end acceptance for the 18 follow-on merchant situations."""

import io
import os
import uuid
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
from test_workflows import post, studio

from server import business_actions, business_skills, intent_router, skill_library
from server import business_playbooks as plans
from server.store import db

QUESTIONS = {
    "lost_orders": "这周连续丢单，大家都说是价格问题。",
    "shift": "今天两个新人当班，怎么交代主推菜？",
    "weekly_goal": "本周面谈目标还没达成，接下来两天怎么排？",
    "storefront": "门口人很多，进来的人很少。",
    "deal_page": "团购页点开的人多，为什么没人买？",
    "prospecting": "我没有门店，除了发圈还能去哪找客户？",
    "appointment": "顾客说有空过来，怎么往下接？",
    "quote_scope": "报价发过去一周了，客户说贵，降多少合适？",
    "buying_group": "使用部门喜欢，采购还没点头，怎么往前走？",
    "activation": "办卡后一次都没来，怎么办？",
    "segments": "有几百个老客，今天应该找谁？",
    "recovery": "上次等位太久的客人，后来还该联系吗？",
    "campaign_choice": "周末想做活动，试吃、拼团、送券选哪个？",
    "pilot": "新口味怎么上，怕做多了卖不掉。",
    "redemption": "卖了 100 张团购券，只核销 20 张，怎么办？",
    "channels": "短视频订单多，熟客介绍订单少，钱该投哪？",
    "stock": "换季剩了不少尾码，怎么出掉又不影响新款？",
    "collection": "项目交了，尾款还没收到，怎么开口？",
}


class MerchantPlaybooks(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.state = self.client.get("/api/state").json
        post(
            self.client,
            "agent/profile/quick",
            industry="茶叶 / 普洱",
            product="熟普",
            businessRole="store_owner",
        )
        env = patch.dict(os.environ, TRUPIC_CONSULT_FREE_DAILY="100")
        env.start()
        self.addCleanup(env.stop)

    def ask(self, query, mode="playbook", key=None):
        response = post(
            self.client, "agent/consult", mode=mode, query=query, requestKey=key or uuid.uuid4().hex
        )
        self.assertEqual(response.status_code, 200, response.json)
        return response.json["card"]

    def action(self, label, raw):
        return self.ask(label + "，" + raw)["businessAction"]

    def metrics(self, label, raw):
        return {m["label"]: m["value"] for m in self.action(label, raw)["metrics"]}

    def test_catalog_and_all_entry_points(self):
        home = self.client.get("/api/agent").json
        groups = [(p.get("mode", s["mode"]), p) for s in home["scenarios"] for p in s.get("picks", []) if p.get("group") and not p.get("draft")]
        self.assertEqual(len(groups), 18)
        self.assertEqual(set(plans.CASES), set(QUESTIONS))
        self.assertEqual(len(plans.DEDICATED), 10)
        self.assertEqual({c["number"] for c in plans.CASES.values()}, set(range(7, 25)))
        with patch("server.daily_assistant._try_model_consult", side_effect=AssertionError):
            for mode, pick in groups:
                with self.subTest(pick=pick):
                    key = uuid.uuid4().hex
                    card = self.ask(pick["query"], mode, key)
                    self.assertEqual(card, self.ask(pick["query"], mode, key))
                    action = card["businessAction"]
                    kind = action["kind"]
                    meta = plans.CASES[kind]
                    sid = meta["skill"]
                    self.assertEqual(meta["label"], pick["label"])
                    self.assertEqual(meta["group"], pick["group"])
                    self.assertEqual(meta["mode"], mode)
                    self.assertEqual(card["businessSkill"]["id"], sid)
                    self.assertEqual(skill_library.BY_ID[sid]["status"], "integrated")
                    self.assertEqual(len(card.get("steps") or card["actionChecklist"]), 3)
                    self.assertTrue(action["hint"] and action["watch"])
                    self.assertFalse(card.get("memorySuggestion"))
                    self.assertFalse(card.get("campaignId"))
                    self.assertFalse(card["convertActions"])
                    self.assertEqual(action["drafts"][0]["stage"], meta["stage"])
                    self.assertIsNone(
                        business_skills.select_skill(mode, pick["query"], overrides={sid: {"enabled": False}})
                    )
                    conv = post(self.client, "agent/conversations").json
                    result = post(
                        self.client,
                        f"agent/conversations/{conv['id']}/messages",
                        text=QUESTIONS[kind],
                        requestKey=uuid.uuid4().hex,
                    )
                    self.assertEqual(result.status_code, 200, result.json)
                    turn = result.json["messages"][-1]
                    self.assertEqual(turn["kind"], "consult", QUESTIONS[kind])
                    self.assertEqual(turn["card"]["businessAction"]["kind"], kind)
                    self.assertFalse(turn["card"]["convertActions"])
                    self.assertFalse(result.json["tasks"])
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 36)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.state["credits"])
        self.assertFalse(self.client.get("/api/agent/business-todos").json["items"])

    def test_segmentation_lost_orders_and_permission(self):
        data = self.metrics(
            "老客分组",
            "甲 同意联系 询问到货；乙 拒绝联系；丙 刚联系过；丁 售后未解决；戊 补货；己 同意联系 未用",
        )
        self.assertEqual(
            list(data.values()),
            [
                "优先核实主动需求",
                "停止联系",
                "近期联系过，暂停",
                "仅处理服务问题",
                "先确认许可",
                "协助首次使用",
            ],
        )
        lost = self.metrics(
            "丢单分析", "丢单 原话：太贵；丢单 店员说贵；丢单 未回复；丢单 原话：周六能装吗；成交 赶上交付"
        )
        self.assertEqual(lost["成交对照"], "1笔")
        self.assertEqual(lost["丢单记录"], "4笔")
        self.assertEqual(lost["价格"], "1笔")
        self.assertEqual(lost["未知"], "1笔")
        self.assertEqual(lost["交期"], "1笔")
        self.assertEqual(lost["未回复（原因未知）"], "1笔")
        stop = self.action("客诉回访", "顾客已经拒绝联系")
        self.assertEqual(stop["kind"], "stop")
        self.assertFalse(stop["drafts"])
        self.assertFalse(self.action("意向转预约", "已到店")["drafts"])
        self.assertFalse(self.action("客诉回访", "顾客确认已解决")["drafts"])
        self.assertIn("预约步骤", self.ask("首用指导，找不到入口")["sayDirectly"])
        self.assertEqual(self.metrics("首用指导", "观察期已满30人，首次使用12人")["同批首用率"], "40%")

    def test_capacity_decisions_and_stock(self):
        goal = self.metrics("周目标拆解", "目标8次，已完成3次，可用4小时，每次60分钟，已约2次，待确认3次")
        self.assertEqual(goal["可先确认"], "2次")
        self.assertEqual(goal["时间不足的缺口"], "1次")
        self.assertNotIn("剩余容量", self.metrics("周目标拆解", "可用3小时，每次0分钟"))
        campaign = self.metrics("选活动", "二访，预算300元，每份成本10元，限量40份，可接25人")
        self.assertEqual(campaign["执行上限"], "25份")
        self.assertEqual(campaign["按上限支出"], "250元")
        self.assertIn("暂停", self.ask("选活动，拉新，预算100，每份成本2，限量50，可接0人")["highlight"])
        self.assertEqual(
            self.metrics("新品试卖", "产能40件，确认预订15件，容许剩余3件，实做18件，实售16件"),
            {"本批最多可试做": "18件", "未售": "2件", "售出比例": "88.89%"},
        )
        self.assertFalse(self.metrics("新品试卖", "投票20人，产能50，容许剩余2"))
        stock = self.metrics("尾货处理", "期初20件，售出8件，退货1件，售价80元，成本50元，底价70元")
        self.assertEqual(stock["净售出"], "7件")
        self.assertEqual(stock["扣单件成本后"], "210元")
        self.assertFalse(self.action("尾货处理", "售价70，底价70")["scripts"])

    def test_visits_and_deal_denominators(self):
        self.assertEqual(
            self.metrics("门头检查", "路过100人，驻足20人，进店8人"), {"进店率": "8%", "驻足率": "20%"}
        )
        self.assertEqual(self.metrics("团购页检查", "访客100人，下单12人"), {"访客下单率": "12%"})
        self.assertFalse(self.metrics("团购页检查", "访客100人，下单12单"))
        self.assertEqual(
            self.metrics("意向转预约", "有效咨询20人，预约15人，已到约定日10人，实际到店7人"),
            {"预约率": "75%", "到店率": "70%"},
        )
        self.assertEqual(self.metrics("团购核销", "卖了100张，退款5张，核销20张")["核销率"], "21.05%")
        for text in (
            "卖了100张，核销20张",
            "售出2，退款2，核销0",
            "售出10张，退款1张，核销11张",
            "售出20张，退款0张，核销5人",
        ):
            self.assertNotIn("核销率", self.metrics("团购核销", text))

    def test_channel_costs_and_receivables(self):
        row = (
            "短视频 新付费10人 实收800 退款50 商品成本200 履约成本80 平台费20 获客投入100 二购2人 观察期已满"
        )
        channels = self.metrics(
            "渠道算账", row + "；转介绍 新付费0人 实收0 退款0 商品成本0 履约成本0 平台费0 获客投入10"
        )
        self.assertEqual(channels["短视频 · 贡献"], "350元")
        self.assertEqual(channels["短视频 · 人均贡献"], "35元")
        self.assertEqual(channels["短视频 · 获客成本"], "10元/人")
        self.assertEqual(channels["短视频 · 二购率"], "20%")
        self.assertNotIn("转介绍 · 人均贡献", channels)
        self.assertNotIn("短视频 · 贡献", self.metrics("渠道算账", row.replace("平台费20", "")))
        self.assertEqual(self.metrics("验收回款", "到期应收8000元，已到账3000元")["本期未收"], "5000元")
        self.assertFalse(self.metrics("验收回款", "合同总额8000元，已到账3000元"))
        self.assertFalse(self.action("验收回款", "到期应收8000，已到账8000")["drafts"])
        self.assertFalse(self.action("验收回款", "有争议，待协商")["scripts"])

    def test_ambiguous_states_and_units(self):
        segment = self.metrics(
            "老客分组", "甲 退订；乙 勿扰；丙 没有同意联系 补货；丁 尚未允许联系 希望到货提醒"
        )
        self.assertEqual(list(segment.values()), ["停止联系", "停止联系", "先确认许可", "先确认许可"])
        self.assertEqual(self.action("意向转预约", "顾客没来，已经拒绝再联系")["kind"], "stop")
        self.assertEqual(self.action("意向转预约", "顾客退订了提醒，不要再发消息")["kind"], "stop")
        self.assertTrue(self.action("意向转预约", "已完成预约")["drafts"])
        self.assertFalse(self.action("验收回款", "已验收，尾款已经到账")["drafts"])
        self.assertFalse(self.action("验收回款", "已验收，暂时不要催款")["scripts"])
        self.assertNotIn("验收后的款项", self.ask("验收回款，未验收通过")["highlight"])
        self.assertEqual(self.metrics("验收回款", "到期应收8,000元，已到账3,000元")["本期未收"], "5000元")
        self.assertNotIn(
            "目标还差", self.metrics("周目标拆解", "目标8000元，已完成3000元，可用4小时，每单60分钟")
        )
        self.assertFalse(self.action("新品试卖", "产能10份，确认预订20份")["scripts"])
        self.assertNotIn("核销率", self.metrics("团购核销", "卖出100张，退款5张，核销了20人"))
        self.assertEqual(business_actions.intent("团购券买了没来核销怎么办？")[0], "redemption")
        self.assertEqual(business_actions.intent("抖音跟小红书哪个渠道回报高？")[0], "channels")

    def test_consent_and_unresolved_service(self):
        paused = self.action("老客分组", "甲 退订；乙 勿扰；丙 补货未同意联系")
        self.assertFalse(paused["scripts"])
        self.assertFalse(paused["drafts"])
        limited = self.action("老客分组", "甲 拒绝联系；乙 同意联系 首购未用")
        self.assertEqual(len(limited["scripts"]), 1)
        self.assertIn("使用", limited["scripts"][0]["text"])
        self.assertEqual(self.action("首用指导", "客人要求退卡，投诉未解决")["kind"], "recovery")
        self.assertNotIn("同批首用率", self.metrics("首用指导", "观察期已满20人，首次使用5次"))
        self.assertFalse(self.metrics("丢单分析", "丢单了，可能觉得贵"))
        self.assertEqual(
            self.metrics("意向转预约", "有效咨询30人，已预约15人，到期预约10人，到店6人"),
            {"预约率": "50%", "到店率": "60%"},
        )

    def test_contextual_answers_and_precedence(self):
        with patch("server.daily_assistant._try_model_consult", return_value=None):
            legacy = self.ask("有些货想尽快卖掉，推荐一个不硬打折的清库存小活动")
            self.assertTrue(legacy["campaignId"] and legacy["selectableMaterials"])
            self.assertEqual(self.ask("换季清库存，要留住正价")["businessAction"]["kind"],"stock")
        self.assertIn("测量", self.action("报价跟进", "必选 测量，可选 加急")["scripts"][0]["text"])
        self.assertIn("设计部", self.action("多人决策", "使用方 设计部，预算方 采购部")["scripts"][0]["text"])
        self.assertIn("菌汤锅", self.ask("班前会，主推 菌汤锅，可售12份")["highlight"])
        self.assertIn("拍摄准备", self.action("找准客源", "准备上新，缺商品图")["scripts"][0]["text"])
        self.assertEqual(intent_router.classify_fast("给我做一张清库存海报")["intent"], "production")
        self.assertNotEqual(
            intent_router.classify_fast("班前会", has_active_task=True)["intent"], "fast_consult"
        )
        self.assertEqual(business_actions.intent("活动复盘，咨询10人，预约3人")[0], "review")

    def test_photo_inspection_ownership_model_fallback_and_disabled(self):
        buf = io.BytesIO()
        Image.new("RGB", (70, 40), "white").save(buf, "PNG")
        buf.seek(0)
        pic = self.client.post(
            "/api/assets", data={"image": (buf, "entrance.png")}, content_type="multipart/form-data"
        ).json["id"]

        def photo(kind, client=None, key=None):
            return post(
                client or self.client,
                "agent/consult/screenshot",
                asset=pic,
                photoKind=kind,
                requestKey=key or uuid.uuid4().hex,
            )

        self.assertEqual(photo("storefront", studio.app.test_client()).status_code, 404)
        self.assertEqual(photo("invalid").status_code, 400)
        with (
            patch("server.daily_assistant.model.route", return_value={"model": "test", "url": "fixture"}),
            patch(
                "server.daily_assistant.model.routed_chat",
                return_value=(
                    {"主营品类": "清晰", "入口位置": "未见", "适合对象": "假权益", "价格": "免费"},
                    "test",
                ),
            ) as provider,
        ):
            card = photo("storefront", key="photo1").json["card"]
            self.assertEqual(card, photo("storefront", key="photo1").json["card"])
            provider.assert_called_once()
            self.assertEqual(card["source"], "vision")
            self.assertNotIn("假权益", str(card))
            self.assertIn("未见", str(card["businessAction"]["metrics"]))
        with patch("server.daily_assistant.model.route", return_value=None):
            self.assertIn("未能读清", str(photo("deal_page").json["card"]["businessAction"]["checks"]))
        sid = plans.CASES["deal_page"]["skill"]
        with db(True) as c:
            c.execute("INSERT OR REPLACE INTO skill_switch VALUES(?,0)", (sid,))
        try:
            self.assertNotIn("团购页检查", str(self.client.get("/api/agent").json["scenarios"]))
            self.assertEqual(photo("deal_page").status_code, 403)
        finally:
            with db(True) as c:
                c.execute("DELETE FROM skill_switch WHERE skill=?", (sid,))
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 2)
