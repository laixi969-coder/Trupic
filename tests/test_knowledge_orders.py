"""UP-01. The same conversation and charge must survive replay across clients."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch

from test_workflows import post, studio

from server import knowledge_model_art as art
from server import pricing, wallet
from server.store import db


class KnowledgeOrderTests(TestCase):
    def setUp(self):
        self.c = studio.app.test_client()
        state = self.c.get("/api/state").json
        self.t, self.balance = state["workspace"], state["credits"]
        self.cid = post(self.c, "agent/conversations").json["id"]
        self.params = {
            "conversation": self.cid,
            "card": {"title": "茶怎么存", "keyPoints": ["避光"]},
            "targetKind": "story_series",
            "theme": "film",
            "requestKey": uuid.uuid4().hex,
        }
        self.route = self.enterContext(
            patch.object(art, "active_image_route", return_value=("image", {"model": "fixture"}))
        )
        self.render = self.enterContext(
            patch.object(
                art,
                "render_with_model",
                return_value={
                    "format": "story_series",
                    "theme": "film",
                    "cost": 4,
                    "id": "unique-image",
                },
            )
        )
        with db() as c:
            original = pricing.current(c)
        self.rates = self.enterContext(patch.object(pricing, "current", return_value=original))

    def quote(self):
        result = post(self.c, "agent/consult/convert", **self.params)
        self.assertEqual(result.status_code, 200, result.json)
        return result.json["conversation"]["messages"][-1]["quote"]

    def decide(self, q, action="approve", client=None, **changes):
        args = {"requestKey": q["requestKey"], "quoteId": q["quoteId"], "confirmedCost": q["cost"]}
        return post(client or self.c, f"agent/knowledge-images/{q['id']}/{action}", **{**args, **changes})

    def check_balance(self, cost=0):
        self.assertEqual(self.c.get("/api/state").json["credits"], self.balance - cost)
        with db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM ledger WHERE tenant=? AND job LIKE 'kcard:%'", (self.t,)
                ).fetchone()[0],
                int(cost > 0),
            )
            self.assertFalse(
                c.execute(
                    "SELECT 1 FROM credit_hold h JOIN credit_lot l ON h.lot=l.id WHERE l.tenant=?", (self.t,)
                ).fetchone()
            )

    def test_same_key_two_clients_single_result_and_no_price_bypass(self):
        q = self.quote()
        self.assertEqual(self.quote(), q)
        self.assertEqual((q["cost"], q["count"], q["theme"]), (4, 3, "film"))
        self.check_balance()
        for change in (
            {"confirmedCost": 0},
            {"confirmedCost": True},
            {"requestKey": "wrong"},
            {"quoteId": "wrong"},
        ):
            self.assertNotEqual(self.decide(q, **change).status_code, 200)
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(self.decide(q, client=other).status_code, 404)
        conflict = post(self.c, "agent/consult/convert", **{**self.params, "theme": "photo"})
        self.assertEqual(conflict.status_code, 409)
        self.render.assert_not_called()
        other.set_cookie("trupic_workspace", self.c.get_cookie("trupic_workspace").value)
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda client: self.decide(q, client=client), [self.c, other]))
        for r in replies + [self.decide(q), post(self.c, "agent/consult/convert", **self.params)]:
            self.assertEqual(r.status_code, 200, r.json)
            self.assertEqual(r.json["knowledgeCard"]["id"], "unique-image")
            self.assertEqual(
                [m["kind"] for m in r.json["conversation"]["messages"] if m["kind"] != "topics"],
                ["text", "knowledge_card"],
            )
        self.render.assert_called_once()
        self.check_balance(4)

    def test_unlimited_creator_keeps_confirmation_and_releases_failed_image(self):
        account = dict(login=uuid.uuid4().hex, password="creator-test")
        self.assertEqual(post(self.c, "account/register", **account).status_code, 200)
        self.assertEqual(post(self.c, "admin/login", password=studio.ADMIN).status_code, 200)
        self.assertEqual(post(self.c, "admin/creator", **account, bind=True).status_code, 200)
        self.addCleanup(post, self.c, "admin/creator", login=account["login"], bind=False)
        q = self.quote()
        self.assertEqual(self.decide(q, confirmedCost=0).status_code, 409)
        self.render.side_effect = ValueError("测试制作中断")
        self.decide(q)
        self.check_balance()
        self.render.side_effect = None
        with db() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM admin_production_hold WHERE tenant=?", (self.t,)).fetchone())
        retry = self.decide(q, action="retry").json["conversation"]["messages"][-1]["quote"]
        self.assertEqual(self.decide(retry).status_code, 200)
        state = self.c.get("/api/state").json
        self.assertEqual(state["credits"], self.balance)
        self.assertEqual([r["delta"] for r in state["ledger"] if "不限量" in r["note"]], [0])

    def test_reprice_and_cancel_are_not_payment(self):
        q = self.quote()
        self.rates.return_value = {**self.rates.return_value, "poster": 7, "version": 2}
        q2 = self.decide(q).json["conversation"]["messages"][-1]["quote"]
        self.assertNotEqual(q2["quoteId"], q["quoteId"])
        self.assertEqual(q2["cost"], 7)
        self.assertTrue(q2["notice"])
        self.assertEqual(self.decide(q).status_code, 409)
        self.assertEqual(
            self.decide(q2, "cancel").json["conversation"]["messages"][-1]["quote"]["status"], "cancelled"
        )
        self.decide(q2)
        self.render.assert_not_called()
        self.check_balance()

    def test_free_to_paid_and_zero_tariff(self):
        self.route.return_value = None
        local = post(self.c, "agent/consult/convert", **self.params).json
        self.assertEqual(local["knowledgeCard"]["cost"], 0)
        self.route.return_value = ("image", {"model": "fixture"})
        self.assertEqual(
            post(self.c, "agent/consult/convert", **self.params).json["knowledgeCard"], local["knowledgeCard"]
        )
        self.params["requestKey"] = "after-enable"
        q = self.quote()
        self.assertEqual(q["status"], "quoted")
        self.render.assert_not_called()
        self.rates.return_value = {**self.rates.return_value, "poster": 0, "version": 2}
        self.params["requestKey"] = "free"
        self.render.return_value["cost"] = 0
        self.assertEqual(
            post(self.c, "agent/consult/convert", **self.params).json["knowledgeCard"]["cost"], 0
        )
        self.render.assert_called_once()
        self.check_balance()

    def test_spoken_request_consult_and_followup_only_quote(self):
        text = "画一张科普漫画，主题：开封绿茶怎么收？；要点：取完封好袋口；避光干燥存放；香料分开放"
        path = "agent/conversations/" + self.cid + "/messages"
        for key, query in [("voice", text), ("again", "把上面这条画成科普漫画")]:
            response = post(self.c, path, requestKey=key, text=query).json
            self.assertEqual(response["messages"][-1]["kind"], "knowledge_quote")
            self.assertEqual(response, post(self.c, path, requestKey=key, text=query).json)
        response = post(self.c, "agent/consult", mode="knowledge", query=text, requestKey="new").json
        self.assertEqual(response["conversation"]["messages"][-1]["kind"], "knowledge_quote")
        self.render.assert_not_called()
        self.check_balance()

    def test_failure_does_not_repeat_or_charge(self):
        q = self.quote()
        self.render.side_effect = ValueError("模拟超时")
        for _ in range(2):
            result = self.decide(q).json
            self.assertEqual(result["conversation"]["messages"][-1]["quote"]["status"], "failed")
        self.render.assert_called_once()
        self.check_balance()
        self.render.side_effect = None
        new = self.decide(q, "retry").json["conversation"]["messages"][-1]["quote"]
        self.assertNotEqual(new["quoteId"], q["quoteId"])
        self.assertEqual(new["status"], "quoted")
        self.check_balance()
        self.decide(new)
        self.check_balance(4)

    def test_expiry_same_price_new_version_and_insufficient_credits(self):
        q = self.quote()
        with db(True) as c:
            c.execute("UPDATE knowledge_order SET expires=0 WHERE id=?", (q["id"],))
        newer = self.decide(q).json["quote"]
        self.assertNotEqual(q["quoteId"], newer["quoteId"])
        self.rates.return_value = {**self.rates.return_value, "version": 2}
        latest = self.decide(newer).json["quote"]
        self.assertNotEqual(latest["quoteId"], newer["quoteId"])
        self.rates.return_value = {**self.rates.return_value, "version": 3, "poster": self.balance + 1}
        expensive = self.decide(latest).json["quote"]
        self.assertEqual(self.decide(expensive).status_code, 400)
        self.render.assert_not_called()
        self.check_balance()

    def test_recovery_skips_active_worker_then_releases_orphan(self):
        from server import knowledge_orders

        q = self.quote()
        with db(True) as c:
            wallet.reserve(c, self.t, "kcard:" + q["id"], q["cost"])
            c.execute("UPDATE knowledge_order SET status='running' WHERE id=?", (q["id"],))
        with knowledge_orders._lock(self.t):
            knowledge_orders.recover()
            self.assertEqual(self.c.get("/api/state").json["credits"], self.balance - q["cost"])
        knowledge_orders.recover()
        self.assertEqual(self.decide(q).json["quote"]["status"], "failed")
        self.render.assert_not_called()
        self.check_balance()

    def test_route_changes_while_free_request_is_being_prepared(self):
        # A stale free action may return a quote, never a charged image.
        paid = self.route.return_value
        self.route.side_effect = [None, paid]
        q = self.quote()
        self.assertEqual(q["cost"], 4)
        self.assertTrue(q["notice"])
        self.render.assert_not_called()
        self.check_balance()

    def test_reprice_then_confirm_once_and_replay_after_tariff_changes(self):
        original = self.quote()
        self.rates.return_value = {**self.rates.return_value, "version": 2, "poster": 7}
        q = self.decide(original).json["quote"]
        self.render.assert_not_called()
        self.check_balance()
        self.assertEqual(self.decide(q).json["knowledgeCard"]["cost"], 7)
        self.rates.return_value = {**self.rates.return_value, "version": 3, "poster": 12}
        self.assertEqual(self.decide(q).json["knowledgeCard"]["cost"], 7)
        self.assertEqual(self.render.call_args.kwargs["cost"], 7)
        self.render.assert_called_once()
        self.check_balance(7)

    def test_settlement_rollback_and_account_snapshot_during_render(self):
        from server import agent_qa

        q = self.quote()
        snapshots = []

        def render(*args, **kwargs):
            with db() as c:
                snapshots.append(agent_qa._gather_account_snapshot(c, self.t))
            return self.render.return_value

        self.render.side_effect = render
        with patch("server.daily_assistant.record_signal", side_effect=ValueError("模拟结算中断")):
            self.assertEqual(self.decide(q).json["quote"]["status"], "failed")
        self.assertEqual(snapshots[0]["credits"], self.balance - 4)
        self.assertEqual(snapshots[0]["held"], 4)
        self.check_balance()

    def test_two_tenants_same_key_get_independent_quotes(self):
        other = studio.app.test_client()
        other.get("/api/state")
        q = self.quote()
        other_params = {**self.params, "conversation": None}
        other_quote = post(other, "agent/consult/convert", **other_params).json["quote"]
        self.assertNotEqual(other_quote["id"], q["id"])
        self.assertEqual(post(other, "agent/consult/convert", **other_params).json["quote"], other_quote)
        self.assertEqual(self.decide(q, client=other).status_code, 404)
        self.assertEqual(self.decide(other_quote).status_code, 404)
        self.c.delete(f"/api/agent/conversations/{self.cid}")
        self.assertEqual(self.decide(q).status_code, 404)
        self.render.assert_not_called()
        self.check_balance()
