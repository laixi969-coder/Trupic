"""Exercise the public chat and inline follow-up APIs, including offline mode."""
import csv
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio
from server import intent_router
from server.industries import INDUSTRY_PRESETS
from server.sales_cases import CASES


LABELS = {p["id"]: p["label"] for p in INDUSTRY_PRESETS}


class CustomerThreads(TestCase):
    def setUp(self):
        route = patch("server.model.route", return_value={"url": "", "model": ""})
        route.start()
        self.addCleanup(route.stop)

    def start(self, industry):
        self.client = studio.app.test_client()
        self.switch(industry)
        self.fresh()

    def switch(self, industry):
        result = post(self.client, "agent/profile/quick", industry=LABELS[industry], businessRole="staff_sales")
        self.assertEqual(result.status_code, 200)

    def fresh(self):
        self.cid = post(self.client, "agent/conversations").json["id"]
        self.seq = None

    def inline(self, text, seq, key):
        return post(self.client, "agent/consult", mode="sales_coach", conversation=self.cid,
                    query=text, replyTo=seq, requestKey=key)

    def ask(self, text, inline=False):
        key = f"{self.cid}-{self.seq}"
        if inline:
            response = self.inline(text, self.seq, key)
        else:
            response = post(self.client, f"agent/conversations/{self.cid}/messages", text=text, requestKey=key)
        self.assertEqual(response.status_code, 200, (text, response.json.get("error")))
        result = response.json
        message = result.get("conversation", result)["messages"][-1]
        self.seq = message["seq"]
        self.assertEqual(message.get("card", {}).get("mode"), "sales_coach", (text, message.get("kind")))
        card = message["card"]
        if inline:
            self.assertEqual(result["card"]["sayDirectly"], card["sayDirectly"])
        return card

    def test_industry_threads(self):
        with Path(__file__).with_name("customer_turns.tsv").open(encoding="utf-8") as source:
            rows = list(csv.DictReader(source, delimiter="\t"))
        self.assertCountEqual([row["industry"] for row in rows], list(LABELS))
        for row in rows:
            key = row["industry"]
            self.start(key)
            for question, expected, continuation, update, last, final in (
                (row["question"], row["expect"], row["continuation"], row["expect_next"],
                 row["last_question"], row["expect_last"]),
                (row["other_question"], CASES[key].reply, row["new_information"], row["expect_update"],
                 "那你能给个准话保证吗？", "保证"),
            ):
                results = []
                for inline in (False, True):
                    with self.subTest(industry=key, question=question, inline=inline):
                        self.fresh()
                        replies = [self.ask(text, inline)["sayDirectly"] for text in (
                            question, continuation, last
                        )]
                        self.assertIn(expected, replies[0])
                        self.assertIn(update, replies[1])
                        self.assertIn(final, replies[2])
                        self.assertEqual(len(set(replies)), 3)
                        self.assertNotRegex("".join(replies), "保证可以|肯定能|保证没问题|最在意什么|关键条件讲清楚")
                        if results:
                            self.assertEqual(replies, results)
                        results = replies

    def test_replay_retries_and_expired_context(self):
        self.start("fresh_food")
        first = self.ask("这把菜是有机的吗？")
        seq = self.seq
        count = len(self.client.get(f"/api/agent/conversations/{self.cid}").json["messages"])
        choice = first["nextReplies"][0]
        before = self.client.get("/api/agent").json["consultQuota"]
        for _ in range(2):
            result = self.inline(choice["label"], seq, "option").json
            self.assertEqual(result["consultQuota"], before)
            self.assertEqual(result["card"]["sayDirectly"], choice["text"])
            self.assertEqual(len(result["conversation"]["messages"]), count + 2)
        self.assertEqual(self.inline("那查不到呢", seq, "stale").status_code, 409)
        seq = result["conversation"]["messages"][-1]["seq"]
        for _ in range(2):
            result = self.inline("那查不到呢", seq, "detail").json
            self.assertIn("认证", result["card"]["sayDirectly"])
            self.assertEqual(len(result["conversation"]["messages"]), count + 4)
        self.assertNotEqual(before, result["consultQuota"])
        seq = result["conversation"]["messages"][-1]["seq"]
        self.switch("coffee")
        self.assertEqual(self.inline("能保证吗", seq, "moved").status_code, 409)
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"], result["consultQuota"])
        self.fresh()
        self.assertEqual(self.inline("能保证吗", seq, "different").status_code, 409)
        self.assertEqual(self.inline("能保证吗", True, "invalid").status_code, 400)

    def test_change_subject_and_decline(self):
        self.start("coffee")
        self.assertIn("燕麦", self.ask("拿铁能换成燕麦奶吗")["sayDirectly"])
        self.assertIn("低因", self.ask("那有没有低因的")["sayDirectly"])
        self.assertIn("咖啡因", self.ask("那是不是一点咖啡因都没了")["sayDirectly"])
        self.assertIn("豆袋", self.ask("那查不到呢")["sayDirectly"])
        self.assertIn("保证", self.ask("还能保证吗")["sayDirectly"])
        self.assertIn("优惠", self.ask("那还有优惠吗")["sayDirectly"])
        for end in ("算了", "算了，暂时不用了", "先考虑一下吧"):
            self.fresh()
            self.ask("能换燕麦奶吗")
            closed = self.ask(end)
            self.assertTrue(closed["salesClosed"])
            self.assertFalse(closed.get("nextReplies"))
            self.assertNotRegex(closed["sayDirectly"], "预算|推荐|优惠|什么|[？?]")

    def test_shared_shopping_questions_without_a_speaker_prefix(self):
        self.start("fresh_food")
        examples = [
            ("有现货没", "库存", "想要三盒", "可售"),
            ("今天能送到吗", "送达", "送到海淀区", "配送时段"),
            ("能便宜些吗", "优惠", "能和券一起用吗", "叠加"),
            ("这个多少钱啊", "总价", "我要两份", "单价"),
            ("买了可以退吗", "退货", "昨天才收到的", "签收"),
            ("现在能约吗", "时段", "下周六上午两位", "空位"),
            ("周六开门吗", "营业", "晚上八点到", "接待"),
            ("这能试吃吗", "试", "不买也可以吗", "收费"),
            ("你们店在哪啊", "定位", "我开车来", "停车"),
            ("售后找谁", "保修", "小票丢了", "凭证"),
        ]
        for i, (question, opening, reply, detail) in enumerate(examples):
            if i == 5:
                self.start("books")
            with self.subTest(question=question):
                self.fresh()
                self.assertIn(opening, self.ask(question)["sayDirectly"])
                self.assertIn(detail, self.ask(reply)["sayDirectly"])
                self.assertIn("保证", self.ask("你能保证吗？", inline=True)["sayDirectly"])

    def test_shipping_followup_after_order_merge(self):
        self.start("online_store")
        self.assertIn("合单", self.ask("两笔订单能一起发吗？")["sayDirectly"])
        self.assertIn("发货时间", self.ask("那什么时候发货啊")["sayDirectly"])
        detail = self.ask("要几天能发货？", inline=True)["sayDirectly"]
        self.assertIn("出库", detail)
        self.assertIn("在途", detail)

    def test_limits_and_boundaries(self):
        self.start("fresh_food")
        self.ask("这菜打过药吗？")
        self.assertIn("没法确认", self.ask("没报告怎么办？")["sayDirectly"])
        self.assertIn("不能保证", self.ask("能保证零农残吗？")["sayDirectly"])
        self.assertIn("到货", self.ask("这菜是今天到的吗？")["sayDirectly"])
        self.assertIn("办理", self.ask("顾客问可以退订金吗")["sayDirectly"])
        for end in ("顾客说别再给我发消息了", "以后别再给我发了", "不用联系了"):
            self.fresh()
            self.ask("这把菜有机吗？")
            stopped = self.ask(end)
            self.assertNotRegex(stopped["sayDirectly"], "预算|推荐|优惠|[？?]")
            self.assertFalse(stopped.get("nextReplies"))
        first = self.ask("这把菜有机吗？")
        for text in ("帮我做张有机菜的海报", "怎么写有机菜的科普文案？", "我的咨询次数还有多少？"):
            decision = intent_router.classify_fast(text, industry=LABELS["fresh_food"], previous_sales=first)
            self.assertNotEqual(decision["mode"], "sales_coach")
