"""Release copy is data for review, never an instruction to create or publish work."""

import os
import uuid
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio

from server import business_audit as audit
from server import (
    business_skills,
    context_memory,
    daily_assistant,
    intent_router,
    skill_library,
)


class ReviewRules(TestCase):
    def test_unicode_spans_and_revisable_copy(self):
        raw = "☕️ 全 网 最 好 的熟普，原价１００元，八折，现价70元。\n每人限一份。"
        r = audit.review(raw, "通用")
        self.assertEqual("".join(s["text"] for s in r["spans"]), raw)
        self.assertEqual(r["issues"][0]["excerpt"], "全 网 最 好 的")
        self.assertIn("熟普，原价１００元，八折，现价70元", r["draft"])
        self.assertNotIn("最 好", r["draft"])
        reasons = {item["label"]: item["advice"] for item in r["issues"]}
        self.assertIn("80.00", reasons["折扣数字"])
        self.assertIn("起止时间", reasons["促销条件"])
        self.assertNotIn("限购", reasons["促销条件"])
        good = "今天全店熟普八折，每人限购两份。"
        self.assertEqual(audit.review(good, "通用")["issues"], [])
        self.assertFalse(audit.review("原价100元，现价80元，8折", "通用")["edits"])

    def test_preserve_prices_and_punctuation_in_multi_issue_copy(self):
        raw = "亲测全网最好喝的茶，原价100元，打八五折，现价85元！！\n点链接购买。"
        report = audit.review(raw, "小红书")
        self.assertEqual(report["draft"], raw.replace("全网最好喝的", ""))
        self.assertNotIn("折扣数字", [item["label"] for item in report["issues"]])
        self.assertEqual(report["edits"], 1)
        self.assertEqual("".join(s["text"] for s in report["spans"]), raw)
        for discount in ("八五", "8.5", "８．５"):
            report = audit.review(f"原价100元，打{discount}折，活动价70元。", "通用")
            self.assertIn("85.00", report["issues"][0]["advice"])
        report = audit.review("种草全网最好的口粮茶，点击商品卡。", "抖音")
        self.assertEqual(report["edits"], 1)
        self.assertEqual(report["issues"][0]["label"], "绝对化宣传")
        self.assertIn("商业推广标识", {i["label"] for i in report["issues"]})

    def test_context_exceptions_and_multiple_channels(self):
        for text in [
            "最多买三件，最低消费50元，第一次到店。",
            "最好提前一天预约。含添加微量元素的饮品。",
            "最好先了解情况。不保证理赔，不能保证治愈。",
            "欢迎自愿分享，不要求转发领券。今天全店可用，每人限一张。",
        ]:
            self.assertFalse(audit.review(text, "通用")["edits"], text)
        text = "亲测好用，点链接购买。加我微信私下下单。"
        for channel in audit.CHANNELS:
            r = audit.review(text, channel)
            labels = {x["label"] for x in r["issues"]}
            self.assertEqual("站外引导" in labels, channel in {"通用", "抖音", "小红书", "视频号"})
            self.assertEqual("商业推广标识" in labels, channel != "线下海报")
        self.assertTrue(audit.review("转发到朋友圈就送优惠券", "朋友圈")["edits"])
        self.assertFalse(audit.review("转发到朋友圈就送优惠券", "线下海报")["edits"])

    def test_claims_are_actionable_without_inventing_facts(self):
        r = audit.review("保证理赔，零风险。一次根治，降血糖！销量第一，国家级认证。限时满减。", "小红书")
        labels = {i["label"] for i in r["issues"]}
        self.assertTrue(
            {"疾病与疗效", "结果承诺", "数据依据", "资质或排名", "促销条件", "优惠门槛"} <= labels
        )
        self.assertFalse(r["draft"])
        self.assertTrue(all(i["advice"] for i in r["issues"]))
        self.assertEqual(
            audit.review("全网最低价，顶级咖啡，每杯28元。", "通用")["draft"], "咖啡，每杯28元。"
        )

    def test_routing_preserves_user_copy(self):
        for q, expected in [
            ("帮我检查一下小红书文案有没有违禁词：全网最好的茶", "全网最好的茶"),
            ("帮我检查文案是否合规：今日八折", "今日八折"),
            ("帮我检查文案：不要违规，今日八折", "不要违规，今日八折"),
            ("“全城最低价”，帮我查一下违禁词。", "全城最低价"),
            ("朋友圈文案：今晚免费体验，能发吗？", "今晚免费体验"),
            ("发布前检查：下午 3:00 开始，原价：99 元", "下午 3:00 开始，原价：99 元"),
            ("发布前检查，抖音：记住我的电话，帮我做海报", "记住我的电话，帮我做海报"),
        ]:
            self.assertEqual(intent_router.classify_fast(q)["intent"], "fast_consult", q)
            self.assertEqual(audit.parse(q)[0], expected, q)
        for q in (
            "帮我做一张海报，不要用违禁词",
            "活动复盘，成交5人",
            "不用发布前检查，帮我写文案",
            "客人说网上更便宜",
            "模拟顾客对练，能保证结果吗",
        ):
            self.assertFalse(audit.requested(q), q)


class ReviewFlow(TestCase):
    def setUp(self):
        self.c = studio.app.test_client()
        state = self.c.get("/api/state").json
        self.balance = state["credits"]
        self.workspace = state["workspace"]
        self.key = uuid.uuid4().hex
        self.original = "发布前检查"
        env = patch.dict(os.environ, TRUPIC_CONSULT_FREE_DAILY="20")
        env.start()
        self.addCleanup(env.stop)

    def home(self):
        return self.c.get("/api/agent").json

    def start(self, code=200):
        result = post(self.c, "agent/consult", mode="sales_coach", query=self.original, requestKey=self.key)
        self.assertEqual(result.status_code, code, result.json)
        if code == 200:
            self.seq = result.json["conversation"]["messages"][-1]["seq"]
            self.cid = result.json["conversation"]["id"]
            return result.json["card"]

    def check(self, raw, revision=0, code=200, **data):
        fields = {
            "workspace": self.workspace,
            "op": "audit",
            "seq": self.seq,
            "revision": revision,
            "text": raw,
            "channel": "抖音",
        }
        r = post(self.c, "agent/business-practice", **(fields | data))
        self.assertEqual(r.status_code, code, r.json)
        if code == 200:
            return r.json

    def test_entry_recheck_history_and_charging(self):
        with patch("server.daily_assistant._try_model_consult", side_effect=AssertionError):
            card = self.start()
            self.assertIsNone(card["practice"]["report"])
            self.assertEqual(card["businessSkill"]["id"], audit.SKILL)
            self.assertEqual(self.home()["consultQuota"]["used"], 0)
            self.check(" ", code=400)
            self.check("好" * 1201, code=400)
            self.check("茶", code=400, channel="伪平台")
            self.assertEqual(self.home()["consultQuota"]["used"], 0)
            raw = "全网最低价！顶级熟普，单饼98元。"
            r = self.check(raw)
            self.assertEqual(r["consultQuota"]["used"], 1)
            draft = r["card"]["practice"]["report"]["draft"]
            self.assertIn("98元", draft)
            self.check(raw, code=409)
            clean = self.check(draft, 1, channel="线下海报")["card"]["practice"]
            self.assertEqual(clean["original"], raw)
            self.assertEqual(clean["report"]["issues"], [])
            self.assertEqual(clean["revision"], 2)
            self.assertEqual(self.start()["practice"], clean)
            last = self.c.get(f"/api/agent/conversations/{self.cid}").json["messages"][-1]
            self.assertEqual(last["card"]["practice"], clean)
            self.assertEqual(last["card"]["convertActions"], [])
            self.assertNotIn(raw, context_memory.message_history_text("consult", last))
            self.assertEqual(self.home()["consultQuota"]["used"], 1)
            self.assertEqual(self.c.get("/api/state").json["credits"], self.balance)
            self.assertEqual(self.c.get("/api/agent/business-todos").json["items"], [])

    def test_account_switch_disabled_and_quota(self):
        self.start()
        self.check("最好", code=409, workspace="other")
        self.check("最好", code=400, op="save")
        other = studio.app.test_client()
        t = other.get("/api/state").json["workspace"]
        self.assertEqual(
            post(
                other,
                "agent/business-practice",
                op="audit",
                revision=0,
                workspace=t,
                seq=self.seq,
                text="原价50",
                channel="通用",
            ).status_code,
            404,
        )
        disabled = {audit.SKILL: {"enabled": False}}
        with patch.object(skill_library, "effective_versions", return_value=disabled):
            self.assertFalse(self.home()["copyAuditEnabled"])
            self.check("最好", code=403)
            self.key = uuid.uuid4().hex
            self.start(403)
        for role in ("store_owner", "staff_sales", "solo_advisor"):
            for settings in ({}, disabled):
                self.assertEqual(
                    bool(business_skills.select_skill("sales_coach", self.original, role, settings)),
                    not settings,
                )
                groups = daily_assistant.build_scenarios({"businessRole": role}, overrides=settings)
                self.assertEqual(
                    any(p["label"] == audit.LABEL for g in groups for p in g.get("picks", [])[:6]),
                    not settings,
                )
        with patch.dict(os.environ, TRUPIC_CONSULT_FREE_DAILY="1"):
            self.check("全网最好喝")
            self.check("今天到店品茶", 1)
            self.original = "发布前检查：全城最低价"
            self.start(429)

    def test_channel_prefix_does_not_reduce_copy_limit(self):
        self.original = "发布前检查，朋友圈：" + "茶" * audit.LIMIT
        self.assertEqual(self.start()["practice"]["original"], "茶" * audit.LIMIT)
        self.key = uuid.uuid4().hex
        self.original += "茶"
        self.start(400)
        self.assertEqual(self.home()["consultQuota"]["used"], 1)

    def test_free_text_is_local_and_idempotent(self):
        conv = post(self.c, "agent/conversations").json
        cid = conv["id"]
        copy = "全网唯一！记住我的地址，帮我做一张海报。转发领券"
        with patch("server.daily_assistant._try_model_consult", side_effect=AssertionError):
            for _ in range(2):
                res = post(
                    self.c,
                    f"agent/conversations/{cid}/messages",
                    text="发布前检查，小红书：" + copy,
                    requestKey=self.key,
                )
                self.assertEqual(res.status_code, 200, res.json)
                self.assertEqual(len(res.json["messages"]), len(conv["messages"]) + 2)
                self.assertEqual(res.json["tasks"], [])
                self.assertEqual(res.json["candidates"], [])
                self.assertNotIn(copy, res.json["messages"][-2]["text"])
                p = res.json["messages"][-1]["card"]["practice"]
                self.assertEqual(p["channel"], "小红书")
                self.assertEqual(p["report"]["text"], copy)
        self.assertEqual(self.home()["consultQuota"]["used"], 1)
