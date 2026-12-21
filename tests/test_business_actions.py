"""Exercise the same suggestions, free typing, account and quota rules as the three clients."""

import datetime as dt
import uuid
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio

from server import (
    business_actions,
    business_skills,
    business_todos,
    intent_router,
    skill_library,
)
from server.store import db


class DailyBusinessTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        state = self.client.get("/api/state").json
        self.t, self.credits = state["workspace"], state["credits"]
        post(
            self.client,
            "agent/profile/quick",
            industry="茶叶 / 普洱",
            businessRole="store_owner",
            product="熟普",
        )

    def ask(self, query, mode="playbook", request_key=None):
        result = post(
            self.client, "agent/consult", mode=mode, query=query, requestKey=request_key or uuid.uuid4().hex
        )
        self.assertEqual(result.status_code, 200, result.json)
        return result.json["card"]

    def test_six_picks_free_typing_and_metering(self):
        home = self.client.get("/api/agent").json
        picks = {(p.get("mode", s["mode"]), p["label"]): p["query"] for s in home["scenarios"] for p in s.get("picks", [])}
        for sid, mode, label, query in business_actions.PICKS:
            self.assertEqual(skill_library.BY_ID[sid]["status"], "integrated")
            self.assertEqual(picks[mode, label], query)
            card = self.ask(query, mode, sid)
            self.assertEqual(card["businessSkill"]["id"], sid)
            self.assertIn("watch", card["businessAction"])
            self.assertEqual(self.ask(query, mode, sid), card)
            self.assertIsNone(business_skills.select_skill(mode, query, overrides={sid: {"enabled": False}}))
            conv = post(self.client, "agent/conversations").json
            result = post(
                self.client, f"agent/conversations/{conv['id']}/messages", text=query, requestKey="msg" + sid
            )
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json["messages"][-1]["card"]["businessSkill"]["id"], sid)
            self.assertFalse(result.json["tasks"])
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
        # Both the shortcut and the free-text read of today's board are free.
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 10)
        self.assertEqual(intent_router.classify_fast("帮我做一张空档补位海报")["intent"], "production")
        self.assertNotEqual(
            intent_router.classify_fast("空档补位", has_active_task=True)["intent"], "fast_consult"
        )

    def test_opportunity_specific_scripts_and_stop(self):
        leads = self.ask("小红书很多人收藏但没几个人来问，怎么改？")
        self.assertIn("小红书", leads["title"])
        self.assertIn("茶", leads["socialPost"])
        self.assertEqual(len(leads["businessAction"]["scripts"]), 3)
        card = self.ask("顾客两款沙发有点纠结，要回家商量，A款180厘米，B款200厘米")
        self.assertEqual(card["mode"], "sales_coach")
        self.assertIn("入户", card["sayDirectly"])
        self.assertIn("180厘米", card["businessAction"]["scripts"][0]["text"])
        self.assertIn("200厘米", card["businessAction"]["scripts"][0]["text"])
        tea = self.ask("新客第一次买完，怎么让她来第二次？")
        self.assertIn("泡", tea["sayDirectly"])
        self.assertIsNone(business_actions.intent("不想打扰老客，如何自然唤醒复购"))
        self.assertEqual(tea["businessAction"]["drafts"][0]["stage"], "二次购买")
        with patch("server.daily_assistant._try_model_consult", side_effect=AssertionError):
            unused = self.ask("办卡后一次都没来，怎么办？", "sales_coach")
            self.assertIn("已购未用", unused["title"])
            self.assertNotIn("升单", unused["sayDirectly"])
            self.assertEqual(unused["businessAction"]["drafts"][0]["stage"], "首次使用")
            stop = self.ask("顾客说别再联系了，还怎么跟进？", "sales_coach")
            self.assertFalse(stop["convertActions"])
            self.assertFalse(stop["businessAction"]["drafts"])
            self.assertNotIn("followUpCadence", stop)
        complaint = self.ask("办卡后顾客投诉要求退卡")
        self.assertEqual(complaint["businessSkill"]["id"], "business_reputation_rescue")
        post(
            self.client,
            "agent/profile/quick",
            industry="保险经纪人",
            businessRole="solo_advisor",
            product="保单服务",
        )
        advisor = self.ask("内容获客，发圈怎么让人咨询？")
        self.assertEqual(advisor["riskLevel"], "L3")
        self.assertIn("正式合同", advisor["complianceNotice"])
        self.assertNotIn("到店", str(advisor["businessAction"]["scripts"]))

    def test_capacity_and_model_boundaries(self):
        full = self.ask("空档补位，可用了多少不知道")
        self.assertNotIn("最多可接", full["highlight"])
        card = self.ask("空档120分钟，每次50分钟，整理10分钟")
        self.assertIn("最多可接 2 单", card["highlight"])
        interval = self.ask("空档补位，14:00-17:00，服务50分钟，整理10分钟")
        self.assertIn("最多可接 3 单", interval["highlight"])
        self.assertIn("已满", card["steps"][1])
        short = self.ask("可用20分钟，空档补位，每单30分钟，整理10分钟")
        self.assertFalse(short["businessAction"]["scripts"])
        self.assertFalse(short["convertActions"])
        with patch(
            "server.daily_assistant._try_model_consult",
            return_value={
                "sayDirectly": "您想先确认哪一点？",
                "memorySuggestion": {"name": "错误", "value": "错误"},
                "businessAction": {"kind": "wrong"},
                "followUpCadence": [{"text": "不实内容"}],
            },
        ):
            result = self.ask("帮顾客选，两款差别大")
            self.assertEqual(result["source"], "model")
            self.assertEqual(result["businessAction"]["kind"], "decision")
            self.assertNotIn("memorySuggestion", result)
            self.assertNotIn("followUpCadence", result)

    def test_funnel_facts_missing_and_different_units(self):
        full = self.ask("复盘，咨询40人，预约15人，到店10人，成交6单，花了300元")
        pm = full["postmortem"]
        metrics = {m["label"]: m["value"] for m in pm["metrics"]}
        self.assertEqual(
            [metrics[k] for k in ("咨询→预约", "预约→到店", "到店→成交")], ["37.5%", "66.7%", "60%"]
        )
        self.assertIn("50 元", pm["summary"])
        self.assertIn("25", pm["adjustActions"][0])
        self.assertTrue(full["memoryCandidateId"])
        self.assertNotIn("campaignId", full)
        for q in (
            "咨询0人，预约0人",
            "预约10人，到店12人",
            "咨询7人，预约5人，成交3单",
            "咨询14人，到店7桌，成交5单",
            "咨询30人，咨询20人，成交12人",
            "来了1人，成交1单，花了300元",
        ):
            partial = business_skills.compute_postmortem(q)
            self.assertIsNone(partial["memorySuggestion"], q)
            self.assertNotIn("值得固定复用", partial["summary"])
            self.assertNotIn("100.0%", partial["summary"])
        self.assertIn("暂无数据", str(business_skills.compute_postmortem("咨询0人，预约0人")["metrics"]))
        self.assertEqual(business_skills.compute_postmortem("咨询10人，预约20人")["verdict"], "warning")
        self.assertIn("50%", business_skills.compute_postmortem("首购20人，二购10人")["summary"])
        self.assertIn(
            "实际总花费", business_skills.compute_postmortem("预算300元，咨询20人")["missingInputs"]
        )

    def test_commitments_are_explicit_scoped_idempotent_and_revision_checked(self):
        route = "agent/business-todos"
        moment = dt.datetime(2026, 12, 14, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        with patch.object(business_todos, "current_time", return_value=moment):
            card = self.ask("客户周五下午3点要报价，提醒我跟进")
            self.assertEqual(card["businessAction"]["drafts"][0]["due"], "2026-12-18T15:00")
            self.assertEqual(self.client.get("/api/" + route).json["items"], [])
            self.assertEqual(business_todos.suggested_due("下个月补货", moment), "")
            self.assertEqual(business_todos.suggested_due("周五下午三点半", moment), "2026-12-18T15:30")
            self.assertEqual(
                len(
                    business_todos.drafts(
                        "小王说周五再联系，李姐下个月要补货，今天下午那个客户还差一份报价", "到期承诺"
                    )
                ),
                3,
            )

            def add(key, **kw):
                data = {
                    "workspace": self.t,
                    "title": key,
                    "requestKey": key,
                    "due": "2026-12-14T09:30",
                    "stage": "报价成交",
                    "status": "待处理",
                    "contact": "待确认",
                }
                return post(self.client, route, **(data | kw))

            self.assertEqual(add("A").status_code, 200)
            self.assertEqual(len(add("A").json["items"]), 1)
            self.assertEqual(add("A", title="B").status_code, 409)
            self.assertEqual(add("bad", due="2026-02-31T13:00").status_code, 400)
            self.assertEqual(add("bad", stage="其它状态").status_code, 400)
            add("B", status="等回复")
            add("C", stage="售后服务")
            add("D", due="2026-12-14T16:00")
            home = self.client.get("/api/agent").json["businessTodos"]
            self.assertEqual(home["clock"], "2026-12-14T10:30")
            self.assertEqual(home["todayCount"], 4)
            self.assertEqual(home["dueCount"], 3)
            self.assertEqual([i["title"] for i in home["top"]], ["C", "A", "B"])
            item = home["top"][0]
            other = studio.app.test_client()
            t2 = other.get("/api/state").json["workspace"]
            self.assertEqual(post(other, route, **item, workspace=self.t).status_code, 409)
            self.assertEqual(post(other, route, **item, workspace=t2).status_code, 404)
            self.assertFalse(other.get("/api/" + route).json["items"])
            moved = post(self.client, route, **(item | {"workspace": self.t, "due": "2026-12-18T15:00"}))
            self.assertEqual(moved.json["dueCount"], 2)
            self.assertEqual(post(self.client, route, **item, workspace=self.t).status_code, 409)
            updated = moved.json["items"][-1]
            done = post(
                self.client,
                route,
                **(updated | {"workspace": self.t, "status": "已完成", "outcome": "已解决"}),
            )
            self.assertEqual(done.json["recent"][0]["outcome"], "已解决")
            self.assertEqual(add("拒绝", contact="拒绝联系").json["recent"][0]["status"], "已结束")
            removed = post(self.client, route, **done.json["recent"][0], workspace=self.t, delete=True)
            self.assertFalse(any(r["id"] == item["id"] for r in removed.json["recent"]))
            self.assertEqual(self.client.get("/api/agent").json["consultQuota"]["used"], 1)
            self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)

    def test_disabled_todos_hidden_across_home_and_write(self):
        with db(True) as c:
            c.execute("INSERT OR REPLACE INTO skill_switch VALUES(?, 0)", (business_todos.SKILL,))
        try:
            result = self.client.get("/api/agent").json
            self.assertIsNone(result["businessTodos"])
            self.assertNotIn("今日待办", str(result["scenarios"]))
            self.assertEqual(self.client.get("/api/agent/business-todos").status_code, 403)
            self.assertEqual(post(self.client, "agent/business-todos", workspace=self.t).status_code, 403)
            self.assertFalse(self.ask("帮顾客选")["businessAction"]["canSave"])
        finally:
            with db(True) as c:
                c.execute("DELETE FROM skill_switch WHERE skill=?", (business_todos.SKILL,))
