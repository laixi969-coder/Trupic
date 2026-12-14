"""Regression tests for read-only QA routing, grounded account/work diagnostics,
conversation history context across consults, active-task protection, out-of-scope
boundaries, and enriched searchable conversation history."""

import json
import uuid
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio

from server import daily_assistant, intent_router
from server.store import db, dump, now


class AgentQaAndHistoryTests(TestCase):
    def setUp(self):
        self.c = studio.app.test_client()
        self.state = self.c.get("/api/state").json
        self.tenant = self.state["workspace"]
        self.cid = self.conversation()

    def conversation(self, client=None):
        return post(client or self.c, "agent/conversations", project=None).json["id"]

    def send(self, text, cid=None, client=None, **params):
        res = post(
            client or self.c,
            "agent/conversations/" + (cid or self.cid) + "/messages",
            **{"requestKey": uuid.uuid4().hex, "text": text, **params},
        )
        self.assertEqual(res.status_code, 200, res.json)
        return res.json

    def test_all_eight_non_production_questions_never_spawn_tasks_or_spend_credits(self):
        initial_credits = self.c.get("/api/state").json["credits"]
        expectations = [
            ("积分怎么充值", "account_help"),
            ("能开发票吗", "account_help"),
            ("怎么退款", "account_help"),
            ("你们和美图秀秀有什么不同", "account_help"),
            ("上次那条视频为什么没声音", "work_status"),
            ("我刚才问的那个问题再说详细点", "general_qa"),
            ("帮我算下这个月利润", "out_of_scope"),
            ("今天天气怎样", "out_of_scope"),
            ("周末店里想搞点新花样", "general_qa"),
        ]
        for question, expected_cat in expectations:
            cid = self.conversation()
            chat = self.send(question, cid=cid)
            self.assertEqual(chat["tasks"], [], f"Should not create task for: {question}")
            last = chat["messages"][-1]
            self.assertEqual(last["kind"], "qa", f"Expected qa message for: {question}")
            self.assertEqual(last["category"], expected_cat, f"Wrong category for: {question}")
            self.assertTrue(last["text"].strip())

        # Weather marketing & explicit store recharge poster still route properly
        play = self.send("下雨没人进店怎么办", cid=self.conversation())
        self.assertEqual(play["tasks"], [])
        self.assertEqual(play["messages"][-1]["kind"], "consult")
        self.assertEqual(play["messages"][-1]["card"]["mode"], "playbook")

        poster = self.send("帮我做一张会员充值活动海报", cid=self.conversation())
        self.assertEqual(len(poster["tasks"]), 1)

        after_credits = self.c.get("/api/state").json["credits"]
        self.assertEqual(after_credits, initial_credits)

    def test_product_questions_use_current_brand_without_creating_a_task(self):
        for question in (
            "你叫什么名字？", "小行家能做什么", "Minipro 和美图秀秀有什么不同",
            "minipro怎么用", "响指出片怎么用", "TruPic 有什么功能",
        ):
            with self.subTest(question=question):
                chat = self.send(question, cid=self.conversation())
                self.assertEqual(chat["tasks"], [])
                answer = chat["messages"][-1]
                self.assertEqual(answer["category"], "account_help")
                self.assertIn("小行家（Minipro）", answer["text"])
        self.assertEqual(self.c.get("/api/state").json["credits"], self.state["credits"])

    def test_account_help_grounded_in_real_tenant_data_and_isolated(self):
        with db(True) as c:
            c.execute(
                """INSERT OR REPLACE INTO purchase(id,tenant,request_key,offer,snapshot,cents,state,created,paid)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    "ord-inv-998877",
                    self.tenant,
                    "rk-inv-1",
                    "pro",
                    dump({"name": "季度营销版"}),
                    29900,
                    "paid",
                    now(),
                    now(),
                ),
            )
            c.execute(
                "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
                (self.tenant, None, 200, "季度套餐到账", now()),
            )

        inv = self.send("能开发票吗", cid=self.conversation())
        last_inv = inv["messages"][-1]
        self.assertEqual(last_inv["category"], "account_help")
        self.assertIn("ord-inv-99", last_inv["text"])
        self.assertIn("季度营销版", last_inv["text"])
        self.assertTrue(any(a["type"] == "open_credits" for a in last_inv["actions"]))

        bill = self.send("积分怎么充值", cid=self.conversation())
        last_bill = bill["messages"][-1]
        self.assertEqual(last_bill["category"], "account_help")
        self.assertIn(str(self.state["credits"]), last_bill["text"])
        self.assertIn("季度套餐到账", last_bill["text"])

        # Stranger tenant MUST NOT see our order or ledger
        stranger = studio.app.test_client()
        stranger.get("/api/state")
        s_cid = self.conversation(client=stranger)
        s_inv = self.send("能开发票吗", cid=s_cid, client=stranger)
        self.assertNotIn("ord-inv-99", s_inv["messages"][-1]["text"])
        self.assertNotIn("季度营销版", s_inv["messages"][-1]["text"])

    def test_work_status_diagnoses_silent_video_narrated_video_and_failed_refund(self):
        # 1) Silent video (no narration in version.copy)
        with db(True) as c:
            c.execute(
                "INSERT INTO work(id,tenant,kind,current,created) VALUES(?,?,?,?,?)",
                ("wk-vid-silent", self.tenant, "video", 1, now()),
            )
            c.execute(
                "INSERT INTO version(work,n,spec,copy,quality,created) VALUES(?,?,?,?,?,?)",
                (
                    "wk-vid-silent",
                    1,
                    dump({"kind": "video", "ratio": "9:16"}),
                    dump({"title": "抹茶拿铁特写"}),
                    dump([{"label": "短片检查", "detail": "已核实画面轨道"}]),
                    now(),
                ),
            )
            c.execute(
                "INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,error,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    "job-vid-silent",
                    self.tenant,
                    "rk-vid-silent",
                    dump({"kind": "video"}),
                    "complete",
                    12,
                    "wk-vid-silent",
                    1,
                    None,
                    now(),
                ),
            )

        res1 = self.send("上次那条视频为什么没声音", cid=self.conversation())
        msg1 = res1["messages"][-1]
        self.assertEqual(msg1["category"], "work_status")
        self.assertIn("抹茶拿铁特写", msg1["text"])
        self.assertIn("未生成逐镜口播", msg1["text"])
        self.assertTrue(any(a["type"] == "revise_work" for a in msg1["actions"]))
        self.assertTrue(any(a["type"] == "open_work" and a["workId"] == "wk-vid-silent" for a in msg1["actions"]))

        # 2) Failed job with refund
        with db(True) as c:
            c.execute(
                "INSERT INTO work(id,tenant,kind,current,created) VALUES(?,?,?,?,?)",
                ("wk-vid-fail", self.tenant, "video", 1, now()),
            )
            c.execute(
                "INSERT INTO version(work,n,spec,copy,quality,created) VALUES(?,?,?,?,?,?)",
                (
                    "wk-vid-fail",
                    1,
                    dump({"kind": "video", "ratio": "9:16"}),
                    dump({"title": "新品果茶短片"}),
                    dump([]),
                    now(),
                ),
            )
            c.execute(
                "INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,error,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    "job-vid-fail",
                    self.tenant,
                    "rk-vid-fail",
                    dump({"kind": "video"}),
                    "failed",
                    12,
                    "wk-vid-fail",
                    1,
                    "配音接口超时",
                    now(),
                ),
            )
            c.execute(
                "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
                (self.tenant, "job-vid-fail", 12, "失败退回积分", now()),
            )

        res2 = self.send("上次那条视频为什么失败了", cid=self.conversation())
        msg2 = res2["messages"][-1]
        self.assertEqual(msg2["category"], "work_status")
        self.assertIn("配音接口超时", msg2["text"])
        self.assertIn("自动退回", msg2["text"])

        # Stranger tenant cannot see our video diagnosis
        stranger = studio.app.test_client()
        stranger.get("/api/state")
        s_res = self.send("上次那条视频为什么没声音", cid=self.conversation(client=stranger), client=stranger)
        self.assertNotIn("抹茶拿铁特写", s_res["messages"][-1]["text"])
        self.assertNotIn("新品果茶短片", s_res["messages"][-1]["text"])

    def test_consult_and_followup_share_conversation_history(self):
        # Turn 1: sales consult
        chat1 = self.send("顾客嫌贵怎么回")
        self.assertEqual(chat1["messages"][-1]["kind"], "consult")

        # Context packet now includes the consult turn
        ctx = self.c.get(f"/api/agent/conversations/{self.cid}/context").json
        recent = ctx["layers"]["ephemeral"]["recent"]
        self.assertTrue(any(r.get("kind") == "consult" for r in recent), recent)

        # Turn 2: follow-up question references Turn 1 cleanly without spawning a task
        chat2 = self.send("我刚才问的那个问题再说详细点")
        self.assertEqual(chat2["tasks"], [])
        msg2 = chat2["messages"][-1]
        self.assertEqual(msg2["kind"], "qa")
        self.assertEqual(msg2["category"], "general_qa")
        self.assertIn("顾客嫌贵怎么回", msg2["text"])

        # Turn 3: another consult passes recentConversation into _try_model_consult
        captured = {}

        def fake_ask(rules, payload, max_tokens=650):
            captured["payload"] = payload
            return {
                "title": "接着回顾客",
                "sayDirectly": "您可以先尝一小杯，满意再买整罐。",
                "whyExplain": "降低决策门槛",
                "followUp": "您平时喝清淡点还是浓一点？",
                "caution": "不要承诺最低价",
            }, "mock"

        with patch("server.daily_assistant.model.route", return_value={"url": "http://mock", "model": "mock"}), \
             patch("server.daily_assistant.model.ask", side_effect=fake_ask):
            chat3 = self.send("顾客还是犹豫怎么回")
        self.assertEqual(chat3["messages"][-1]["kind"], "consult")
        self.assertTrue(captured.get("payload", {}).get("recentConversation"))
        self.assertGreaterEqual(len(captured["payload"]["recentConversation"]), 2)

    def test_questions_during_active_quoted_task_do_not_mutate_or_requote(self):
        first = self.send("为茶店做一张海报，文案用「下班来喝茶」")
        task = first["tasks"][-1]
        self.assertEqual(task["status"], "quoted")
        rev0 = task["revision"]
        quote0 = task["quoteId"]

        for q in [
            "这个画幅适合发朋友圈吗？",
            "为什么要扣这么多积分？",
            "积分怎么充值",
            "能开发票吗",
            "今天天气怎样",
            "我刚才问的那个问题再说详细点",
        ]:
            after = self.send(q)
            self.assertEqual(len(after["tasks"]), 1)
            t_now = after["tasks"][0]
            self.assertEqual(t_now["revision"], rev0, f"Question mutated task revision: {q}")
            self.assertEqual(t_now["quoteId"], quote0, f"Question invalidated quote: {q}")
            self.assertEqual(t_now["status"], "quoted")
            self.assertEqual(after["messages"][-1]["kind"], "qa")

        # Explicit revision still updates the task properly
        revised = self.send("把文案改成「周末来喝茶」，售价改为28元")
        self.assertGreater(revised["tasks"][0]["revision"], rev0)

    def test_enriched_conversation_history_search_and_work_filter(self):
        # Conversation 1: pure QA
        c1 = self.conversation()
        self.send("你们和美图秀秀有什么不同", cid=c1)

        # Conversation 2: produces a knowledge card (counts as work output)
        c2 = self.conversation()
        self.send(
            "画一张科普漫画，主题：抹茶怎么保存？；要点：避光密封；冷藏保存；尽快喝完",
            cid=c2,
        )

        home = self.c.get("/api/agent").json
        by_id = {x["id"]: x for x in home["conversations"]}
        self.assertIn(c1, by_id)
        self.assertIn(c2, by_id)
        self.assertTrue(by_id[c1]["updated"])
        self.assertTrue(by_id[c1]["preview"])
        self.assertFalse(by_id[c1]["hasWork"])
        self.assertTrue(by_id[c2]["hasWork"])
        self.assertGreaterEqual(by_id[c2]["workCount"], 1)

        # Filter by search query matching message content
        searched = self.c.get("/api/agent?q=美图秀秀").json["conversations"]
        self.assertTrue(any(x["id"] == c1 for x in searched))
        self.assertFalse(any(x["id"] == c2 for x in searched))

        # Filter by hasWork=1
        with_work = self.c.get("/api/agent?hasWork=1").json["conversations"]
        self.assertTrue(any(x["id"] == c2 for x in with_work))
        self.assertFalse(any(x["id"] == c1 for x in with_work))
