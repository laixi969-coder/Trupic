"""Calendar and training workflows share a tenant-scoped, revisioned consult turn."""

import datetime as dt
import os
import uuid
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio

from server import business_practice as practice
from server import (
    business_skills,
    context_memory,
    daily_assistant,
    intent_router,
    skill_library,
)


class BusinessPractice(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.client.get("/api/state")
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
        self.workspace = self.home()["workspace"]

    def home(self):
        return self.client.get("/api/agent").json

    def board(self):
        return self.client.get("/api/agent/business-todos").json["items"]

    def ask(self, query):
        route = intent_router.classify_fast(query)
        self.assertEqual(route["intent"], "fast_consult", query)
        with patch("server.daily_assistant._try_model_consult", side_effect=AssertionError):
            self.original = {"mode": route["mode"], "query": query, "requestKey": uuid.uuid4().hex}
            r = post(self.client, "agent/consult", **self.original)
        self.assertEqual(r.status_code, 200, r.json)
        self.cid = r.json["conversation"]["id"]
        self.seq = r.json["conversation"]["messages"][-1]["seq"]
        return r.json["card"]

    def reopen(self):
        return self.client.get(f"/api/agent/conversations/{self.cid}").json["messages"][-1]["card"]

    def submit(self, op, rev, code=200, **kw):
        res = post(
            self.client,
            "agent/business-practice",
            **({"op": op, "revision": rev, "seq": self.seq, "workspace": self.workspace} | kw),
        )
        self.assertEqual(res.status_code, code, res.json)
        if code == 200:
            return res.json["card"]

    def test_calendar_boundaries_and_copy(self):
        start = dt.date(2026, 12, 24)  # Thursday
        for i in range(14):
            today = start + dt.timedelta(days=i)
            plan = business_skills.compute_seasonal_plan(today=today)
            dates = [dt.date.fromisoformat(item["due"][:10]) for item in plan["items"]]
            self.assertTrue(today <= dates[0] < dates[1] < dates[2] < today + dt.timedelta(days=14))
            self.assertEqual(dates[2].weekday(), 5)
            self.assertNotRegex(plan["preheatCopy"], "限量|免费|福利|发薪")
        for q, day in [
            ("1月1日", "2027-01-01"),
            ("下月初", "2027-01-01"),
            ("明天", "2026-12-25"),
            ("这周六", "2026-12-26"),
            ("下周五", "2027-01-01"),
        ]:
            c = practice.calendar_card("服务", "保险", "solo_advisor", q + "复购", today=start)
            self.assertEqual(c["practice"]["date"], day)
            self.assertEqual(c["practice"]["goal"], "复购")
            self.assertIn("除外条款", c["shareTemplate"])
            self.assertNotIn("到店", str(c))
            self.assertTrue(all(str(start) <= row["due"][:10] <= day for row in c["calendarPlan"]))
        c = practice.calendar_card("茶", "茶", "store_owner", "2月30日", today=start)
        self.assertTrue(c["practice"]["warning"])

    def test_late_start_invalid_date_and_new_day(self):
        clock = dt.datetime(2026, 12, 30, 20, 10, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        with patch("server.business_todos.current_time", return_value=clock):
            c = self.ask("生意日历，今天做活动")
            due = [row["due"] for row in c["calendarPlan"]]
            self.assertEqual(due, sorted(set(due)))
            self.assertGreaterEqual(due[0], "2026-12-30T20:10")
            self.assertIn("冬天选茶", c["shareTemplate"])
        with patch("server.business_todos.current_time", return_value=clock + dt.timedelta(days=1)):
            self.submit("save", 0, 400)
            self.assertEqual(self.reopen()["practice"]["dates"][0]["date"], "2026-12-31")
            self.ask("生意日历，2月30日做活动")
            self.submit("save", 0, 400)
            self.assertEqual(self.board(), [])

    def test_all_examples_and_solo_drill(self):
        for row in practice.DRILLS.values():
            card = practice.drill_card("模拟顾客对练，" + row.label, "保障方案", "solo_advisor")
            self.assertEqual(card["drillPack"]["scenarioTitle"], row.label)
            practice._assess(card, card["sayDirectly"])
            self.assertEqual(card["practice"]["feedback"]["score"], 3)
            self.assertNotIn(
                card["sayDirectly"], context_memory.message_history_text("consult", {"card": card})
            )
        self.assertEqual(self.ask("新人带教，客户说回去再想想")["practice"]["scenario"], "think")

    def test_plan_save_replan_and_atomic_conflict(self):
        c = self.ask("生意日历，提前预热新品")
        self.assertEqual(c["practice"]["goal"], "上新")
        self.assertIn("克重", c["shareTemplate"])
        self.assertTrue(c["selectableMaterials"])
        quota = self.home()["consultQuota"]
        dates = c["practice"]["dates"]
        self.submit("plan", 0, 400, date="2001-01-01", goal="复购")
        self.submit("plan", 0, 400, date=dates[6]["date"], goal="乱填")
        planned = self.submit("plan", 0, date=dates[6]["date"], goal="复购")
        self.assertEqual(self.board(), [])
        self.assertEqual(self.reopen()["calendarPlan"], planned["calendarPlan"])
        self.assertNotEqual(planned["shareTemplate"], c["shareTemplate"])
        saved = self.submit("save", 1, calendarPlan=[])
        self.assertTrue(saved["practice"]["saved"])
        self.submit("save", 1, 409)
        ids = {row["id"] for row in self.board()}
        self.assertEqual(len(ids), 3)
        self.submit("plan", 2, date=dates[10]["date"], goal="补空档")
        self.submit("save", 3)
        self.assertEqual({row["id"] for row in self.board()}, ids)
        self.assertTrue(all("补空档" in row["title"] for row in self.board()))
        item = self.board()[-1]
        self.assertEqual(item["due"][:10], dates[10]["date"])
        post(
            self.client,
            "agent/business-todos",
            workspace=self.workspace,
            **(item | {"title": "保留手工修改"}),
        )
        before = self.board()
        self.submit("plan", 4, date=dates[12]["date"], goal="拉新")
        self.submit("save", 5, 409)
        self.assertEqual(before, self.board())
        self.assertEqual(quota, self.home()["consultQuota"])

    def test_drill_replay_questions_and_privacy(self):
        c = self.ask("模拟顾客对练，顾客拿手机比价说网上便宜一半怎么接？")
        self.assertEqual(c["practice"]["scenario"], "compare")
        quota = self.home()["consultQuota"]
        self.submit("answer", 0, 400, answer="  ")
        self.submit("answer", 0, 400, answer="答" * 301)
        bad = self.submit("answer", 0, answer="理解，网上全是假货！我保证退款，方便看规格吗？")
        fb = bad["practice"]["feedback"]
        self.assertTrue(fb["warning"])
        self.assertLess(fb["score"], 3)
        self.submit("answer", 0, 409, answer="再试")
        answer = "理解您想多比较，方便一起看看这款的克重和规格吗？"
        better = self.submit("answer", 1, answer=answer)
        latest = self.reopen()
        self.assertEqual(latest["practice"], better["practice"])
        self.assertEqual(latest["convertActions"], [])
        self.assertNotIn(answer, str(latest))
        self.assertEqual(better["practice"]["feedback"]["score"], 3)
        self.assertEqual(better["practice"]["feedback"]["previous"], fb["score"])
        self.assertEqual(quota, self.home()["consultQuota"])
        replay = post(self.client, "agent/consult", **self.original)
        self.assertEqual(replay.json["conversation"]["messages"][-1]["card"]["practice"], better["practice"])
        for question in c["drillPack"]["drillQuestions"]:
            nxt = self.ask(question["query"])
            self.assertEqual(nxt["businessSkill"]["id"], practice.DRILL)
            self.assertEqual(nxt["drillPack"]["scenarioTitle"], question["label"])
            self.assertEqual(nxt["practice"]["revision"], 0)
            fb = self.submit("answer", 0, answer=nxt["sayDirectly"])["practice"]["feedback"]
            self.assertEqual(fb["score"], 3, (question, fb))

    def test_switches_and_ownership(self):
        c = self.ask("生意日历，明天拉新")
        self.submit("answer", 0, 400, answer="练习")
        self.submit("save", 0, 409, workspace="other")
        self.submit("save", 0, 404, seq=self.seq - 1)
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(
            post(
                other,
                "agent/business-practice",
                workspace=other.get("/api/agent").json["workspace"],
                op="save",
                seq=self.seq,
                revision=0,
            ).status_code,
            404,
        )
        disabled = {name: {"enabled": False} for name in (practice.CALENDAR, practice.DRILL)}
        with patch.object(skill_library, "effective_versions", return_value=disabled):
            self.submit("save", 0, 403)
        with patch.object(
            skill_library, "effective_versions", return_value={"business_daily_todos": {"enabled": False}}
        ):
            self.submit("save", 0, 403)
        self.assertEqual(self.board(), [])
        for role in ("solo_advisor", "staff_sales", "store_owner"):
            for overrides in ({}, disabled):
                picks = [
                    p["label"]
                    for sc in daily_assistant.build_scenarios({"businessRole": role}, overrides=overrides)
                    for p in sc.get("picks", [])
                ]
                self.assertEqual("生意日历" in picks, not overrides)
                self.assertEqual(any(v in picks for v in ("模拟对练", "高难模拟练")), not overrides)
        self.assertEqual(c["practice"]["kind"], "calendar")
