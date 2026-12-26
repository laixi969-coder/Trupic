"""Exercise the day as the merchant sees it, including prior-day and cross-client edits."""
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_workflows import post, studio
from server import business_todos

MIDNIGHT = "2026-02-16T16:00:00+00:00"


class MerchantDay(unittest.TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        state = self.client.get("/api/state").json
        self.shop, self.credits = state["workspace"], state["credits"]
        self.profile()

    def profile(self, role="store_owner", industry="茶叶 / 普洱"):
        response = post(self.client, "agent/profile/quick", industry=industry, businessRole=role)
        self.assertEqual(response.status_code, 200)
        return response.json

    def today(self, action="open", view=None, *, status=200, **data):
        request = dict(action=action, workspace=self.shop)
        if view:
            request.update(day=view["day"], version=view["version"], key=view["focus"]["key"])
        result = post(self.client, "agent/today", **(request | data))
        self.assertEqual(result.status_code, status, result.json)
        return result.json

    def save(self, **data):
        params = dict(requestKey=uuid4().hex, workspace=self.shop, title="给客人报到货日期",
                      stage="报价成交", due="2020-03-03T10:59", status="待处理", contact="同意联系")
        result = post(self.client, "agent/business-todos", **(params | data))
        self.assertEqual(result.status_code, 200, result.json)
        return result.json

    def ask(self, query, chat=None):
        if chat is None:
            chat = post(self.client, "agent/conversations").json["id"]
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            res = post(self.client, f"agent/conversations/{chat}/messages", text=query, requestKey=uuid4().hex)
        self.assertEqual(res.status_code, 200)
        return res.json["messages"][-1]["card"]

    def test_switch_roles_and_finish_two_distinct_actions(self):
        before = self.client.get("/api/agent").json["consultQuota"]
        for role, kind in (("store_owner", "invite"), ("solo_advisor", "share"), ("staff_sales", "answer")):
            home = self.profile(role)
            view = self.today()
            focus = view["focus"]
            self.assertEqual(focus["kind"], kind)
            self.assertTrue(home["recommendations"][focus["recIndex"]]["copyText"])
        done = self.today("complete", view)
        self.assertEqual(done["completedCount"], 1)
        other = self.today("choose", done, kind="return")
        self.assertIn("同意回访", other["focus"]["step"])
        self.assertEqual(other["focus"]["recIndex"], 2)
        self.assertEqual(self.today(), other)
        second = self.today("complete", other)
        self.assertEqual(second["completedCount"], 2)
        again = self.today("choose", second, kind="answer")
        self.assertTrue(again["focus"]["done"])
        self.assertEqual(self.today("undo", again)["completedCount"], 1)
        self.assertEqual(self.client.get("/api/state").json["credits"], self.credits)
        self.assertEqual(self.client.get("/api/agent").json["consultQuota"], before)

    def test_previous_day_feedback_changes_next_action_without_leaking_between_shops_or_roles(self):
        with patch("server.merchant_day.now", return_value="2026-02-16T15:59:59+00:00"):
            view = self.today("complete", self.today())
            first = self.today("feedback", view, feedback="none")
        with patch("server.merchant_day.now", return_value=MIDNIGHT):
            next_day = self.today()
            self.assertEqual((next_day["day"], next_day["completedCount"]), ("2026-02-17", 0))
            self.assertEqual(next_day["focus"]["kind"], "post")
            self.assertEqual(next_day["review"]["day"], "2026-02-16")
            self.today("undo", first, status=409)
            second = self.today("feedback", next_day, key=first["focus"]["key"], feedback="inquiry")
            self.assertEqual(second["focus"]["kind"], "answer")
            self.assertIn("有人问", second["focus"]["why"])
            other = studio.app.test_client()
            shop = other.get("/api/state").json["workspace"]
            self.assertEqual(post(other, "agent/today", workspace=self.shop, action="open").status_code, 409)
            self.assertIsNone(post(other, "agent/today", workspace=shop, action="open").json["review"])
            self.profile("staff_sales")
            self.assertIsNone(self.today()["review"])
            self.profile(industry="火锅 / 餐饮")
            self.assertIsNone(self.today()["review"])
        with patch("server.merchant_day.now", return_value="2026-02-24T01:00:00+00:00"):
            self.profile()
            self.assertIsNone(self.today()["review"])

    def test_stale_confirmations_never_revive_an_undone_action(self):
        view = self.today()
        self.today("feedback", view, feedback="order", status=400)
        self.today("choose", view, kind="madeup", status=400)
        self.today("complete", view, key="todo:invalid", status=409)
        done = self.today("complete", view)
        self.today("complete", view, status=409)
        self.today("feedback", done, feedback=["order"], status=400)
        self.assertEqual(self.today()["completedCount"], 1)
        self.today("undo", done)
        self.today("complete", view, status=409)
        self.assertEqual(self.today()["completedCount"], 0)
        with patch("server.skill_library.effective_versions", return_value={business_todos.SKILL: {"enabled": False}}):
            self.today(status=403)

    def test_due_priorities_privacy_and_changes_in_existing_todo_editor(self):
        view = self.today()
        self.save(contact="拒绝联系", status="已完成", stage="到期承诺")
        self.save(due="2099-12-20T12:00", stage="到期承诺")
        self.assertEqual(self.today()["completedCount"], 0)
        self.assertEqual(self.today()["focus"]["kind"], "invite")
        self.save()
        board = self.save(title="先修好", stage="售后服务", outcome="客人留下的资料", reason="交通方便")
        self.today("complete", view, status=409)
        focus = self.today()
        self.assertEqual(focus["focus"]["title"], "先修好")
        self.assertEqual(focus["focus"]["todoId"], board["top"][0]["id"])
        self.assertNotIn("客人留下的资料", str(focus))
        self.assertNotIn("交通方便", str(focus))
        self.today("choose", focus, kind="return", status=400)
        changed = self.save(**dict(board["top"][0], title="修好后取件"))
        self.today("complete", focus, status=409)
        finished = self.save(**dict(changed["top"][0], status="已完成"))
        self.assertEqual(self.today()["completedCount"], 1)
        edited = self.save(**dict(finished["recent"][0], outcome="已取"))
        self.assertEqual(self.today()["completedCount"], 1)
        self.save(**dict(edited["recent"][0], delete=True))
        self.assertEqual(self.today()["completedCount"], 0)

    def test_complete_then_undo_restores_exact_waiting_state(self):
        self.save(status="等回复", outcome="还有规格要看")
        task = self.today()
        self.assertIn("别重复催问", task["focus"]["step"])
        finished = self.today("complete", task)
        self.assertEqual(finished["businessTodos"]["recent"][0]["status"], "已完成")
        self.assertEqual(self.today()["completedCount"], 1)
        back = self.today("undo", finished)
        restored = back["businessTodos"]["items"][0]
        self.assertEqual((restored["status"], restored["outcome"]), ("等回复", "还有规格要看"))
        self.assertEqual(self.today()["completedCount"], 0)

    def test_published_plan_counts_once_across_channels_and_only_until_last_revocation(self):
        self.profile(industry="火锅 / 餐饮")
        with patch("server.model.route", return_value={"url": "", "model": ""}):
            plan = post(self.client, "agent/content-plans", days=7).json["plan"]
        endpoint = f"agent/content-plans/{plan['id']}/items/0/action"
        self.assertEqual(self.today()["completedCount"], 0)
        bad = post(self.client, endpoint, action="publish", published="false")
        self.assertEqual(bad.status_code, 400)
        for channel, published, count in (("朋友圈", True, 1), ("朋友圈", True, 1), ("小红书", True, 1),
                                           ("朋友圈", False, 1), ("朋友圈", False, 1), ("小红书", False, 0)):
            res = post(self.client, endpoint, action="publish", published=published, channel=channel)
            self.assertEqual(res.status_code, 200, res.json.get("error"))
            self.assertEqual(self.today()["completedCount"], count)
            self.assertEqual(bool(res.json["plan"]["items"][0]["published"]), bool(count))

    def test_verbatim_answers_to_diagnosis_inform_default_but_never_override_explicit_choice(self):
        self.profile(industry="火锅 / 餐饮")
        for answer, topic, kind in [("来问的人变少", "reach", "invite"), ("问了却没下单。", "conversion", "answer")]:
            chat = post(self.client, "agent/conversations").json["id"]
            self.assertTrue(self.ask("这周生意不好怎么办", chat)["clarification"])
            self.assertEqual(self.ask(answer, chat)["operating"]["topic"], topic)
            self.assertEqual(self.today()["focus"]["kind"], kind)
        self.today("choose", self.today(), kind="return")
        self.ask("最近客流少，怎么办？")
        self.assertEqual(self.today()["focus"]["kind"], "return")

    def test_real_composer_prompts_route_to_useful_answers_and_respect_opt_out(self):
        task = self.today("choose", self.today(), kind="profit")
        prompt = task["focus"]["prompt"]
        for number in ("50", "30", "5"):
            prompt = prompt.replace(" 元", number + "元", 1)
        card = self.ask(prompt.replace(" 份", "10份"))
        self.assertEqual(card["economicsCheck"]["metrics"][-1]["value"], "至少 3 单")
        self.profile("staff_sales")
        reply = self.today()["focus"]["prompt"]
        for q in (reply + "太贵了", "客户说太贵了", "网上便宜一半，为什么买你的？"):
            self.assertTrue(self.ask(q)["sayDirectly"])
        for q in ("不要再给我发任何消息了", "不想再收到促销信息"):
            stopped = self.ask(reply + q)
            self.assertEqual(stopped["businessAction"]["kind"], "stop")
            self.assertFalse(stopped["businessAction"]["drafts"])
            self.assertFalse(stopped["convertActions"])
        self.assertEqual(self.today()["completedCount"], 0)
