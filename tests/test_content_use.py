"""Only confirmed, tenant-bound results are eligible for weekly uptake."""

from unittest import TestCase
from unittest.mock import patch

from test_workflows import studio

from server import analytics


class ContentUseTests(TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.tenant = self.client.get("/api/state").json["workspace"]
        self.work = studio.ident()
        self.attempt = studio.ident()
        self.data = {
            "work": self.work,
            "version": 1,
            "action": "copy",
            "attempt": self.attempt,
        }
        with studio.db(True) as c:
            c.execute(
                "INSERT INTO work VALUES(?,?,?,?,?)",
                (self.work, self.tenant, "copy", 1, studio.now()),
            )
            for n in [1, 2]:
                c.execute(
                    "INSERT INTO version VALUES(?,?,?,?,?,?)",
                    (self.work, n, "{}", "{}", "[]", studio.now()),
                )

    def send(self, outcome, client=None, screen="web", target=None, **options):
        headers = (
            {"X-Trupic-Native": "1"}
            if screen == "native"
            else {"X-Trupic-Surface": screen}
        )
        return (
            (client or self.client)
            .post(
                "/api/agent/content-use",
                json={**(target or self.data), "outcome": outcome, **options},
                headers=headers,
            )
            .status_code
        )

    def test_repeat_merchants_and_role_at_time_of_use(self):
        for day, role, screen in [(5, "store_owner", "web"), (6, "staff_sales", "native")]:
            self.client.post("/api/agent/profile/quick", json={"industry": "茶叶 / 普洱", "businessRole": role})
            with patch("server.content_use.now", return_value=f"2024-02-0{day}T12:00:00+00:00"):
                self.assertEqual(self.send("success", screen=screen, attempt=studio.ident()), 200)
                self.assertEqual(self.send("success", demo=True, attempt=studio.ident()), 200)
        with studio.db() as c:
            report = analytics.report(c, "delivery", {"start": "2024-02-05", "end": "2024-02-06"})
        self.assertEqual(report["weeklyUse"][0]["repeatMerchants"], 1)
        self.assertEqual(report["weeklyUse"][0]["results"], 1)
        self.assertCountEqual([(r["role"], r["copies"]) for r in report["weeklyUseByRole"]],
                              [("store_owner", 1), ("staff_sales", 1)])

    def test_cross_surface_dedup_week_boundary_and_new_version(self):
        with patch("server.content_use.now", return_value="2025-05-04T23:59:59+00:00"):
            for screen in ["web", "preview", "native"]:
                attempt = studio.ident()
                for outcome in ["click", "success", "success", "click"]:
                    self.assertEqual(
                        self.send(
                            outcome,
                            screen=screen,
                            attempt=attempt,
                            entry="work" if screen == "preview" else "task",
                        ),
                        200,
                    )
            self.assertEqual(self.send("success", version=2), 200)
            for outcome in ["failed", "cancelled", "denied", "unknown", "click"]:
                self.assertEqual(
                    self.send(outcome, attempt=studio.ident(), action="save"), 200
                )
            self.assertEqual(
                self.send("success", attempt=studio.ident(), demo=True), 200
            )
            with patch.dict("os.environ", TRUPIC_USAGE_MODE="test"):
                self.assertEqual(self.send("success", attempt=studio.ident()), 200)
        with patch("server.content_use.now", return_value="2025-05-05T00:00:00+00:00"):
            self.assertEqual(self.send("success", attempt=studio.ident()), 200)
        with studio.db() as c:
            report = analytics.report(
                c, "delivery", {"start": "2025-05-04", "end": "2025-05-05"}
            )
            prior = next(r for r in report["weeklyUse"] if r["week"] == "2025-04-28")
            self.assertEqual(
                prior,
                {
                    "week": "2025-04-28",
                    "attempts": 9,
                    "merchants": 1,
                    "repeatMerchants": 0,
                    "results": 2,
                    "successes": 4,
                    "failed": 1,
                    "cancelled": 1,
                    "denied": 1,
                    "unresolved": 2,
                },
            )
            self.assertEqual(report["weeklyUse"][0]["week"], "2025-05-05")
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM merchant_signal WHERE tenant=? AND signal_type='copy'",
                    (self.tenant,),
                ).fetchone()[0],
                5,
            )

    def test_batch_and_plan_delivery_are_checked_against_database(self):
        task, run, job = studio.ident(), studio.ident(), studio.ident()
        with studio.db(True) as c:
            c.execute(
                "INSERT INTO agent_event(task,revision,type,payload,created) VALUES(?,1,'planning',?,?)",
                (task, studio.dump({"origin": "plan"}), studio.now()),
            )
            c.execute(
                "UPDATE version SET spec=? WHERE work=? AND n=1",
                (studio.dump({"plan": {"agentTask": task}}), self.work),
            )
            c.execute(
                """INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,created)
                       VALUES(?,?,?,'{}','complete',0,?,1,?)""",
                (job, self.tenant, job, self.work, studio.now()),
            )
            items = studio.dump([{"job": job}])
            c.execute(
                "INSERT INTO creative_run VALUES(?,?,?,?,?,?,?,?)",
                (run, self.tenant, run, "", "", "{}", items, studio.now()),
            )
            c.execute(
                "INSERT INTO product_bundle VALUES(?,?,?,?,?,?)",
                (run, self.tenant, run, "", items, studio.now()),
            )
        self.assertEqual(self.send("success", entry="task"), 200)
        with studio.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT entry FROM content_use WHERE tenant=?", (self.tenant,)
                ).fetchone()[0],
                "plan",
            )
        for entry in ("bundle", "creation"):
            target = {
                "action": "save",
                "attempt": studio.ident(),
                "batch": run,
                "entry": entry,
            }
            self.assertEqual(self.send("success", target=target), 200)
            self.assertEqual(
                self.send("success", target=target, client=studio.app.test_client()),
                404,
            )
        with studio.db(True) as c:
            c.execute("UPDATE job SET state='failed' WHERE id=?", (job,))
        self.assertEqual(
            self.send("success", target=target, attempt=studio.ident()), 404
        )

    def test_result_cannot_switch_workspaces_versions_or_outcomes(self):
        self.assertEqual(self.send("success", client=studio.app.test_client()), 404)
        self.assertEqual(self.send("success", version=3), 404)
        self.assertEqual(self.send("success", version=True), 400)
        self.assertEqual(self.send("failed", text="私有内容", url="私有地址"), 200)
        self.assertEqual(self.send("success"), 409)
        self.assertEqual(self.send("failed", version=2), 409)
        self.assertEqual(self.send("failed", screen="preview"), 409)
        with studio.db() as c:
            self.assertNotIn(
                "私有",
                str(
                    dict(
                        c.execute(
                            "SELECT * FROM content_use WHERE tenant=?", (self.tenant,)
                        ).fetchone()
                    )
                ),
            )

    def test_recommendations_and_chat_bound_to_workspace(self):
        self.client.post(
            "/api/agent/profile/quick",
            json={"industry": "茶叶 / 普洱", "businessRole": "store_owner"},
        )
        lead = next(
            r
            for r in self.client.get("/api/agent").json["recommendations"]
            if r.get("copyText")
        )
        other = studio.app.test_client()
        target = {
            "action": "copy",
            "attempt": studio.ident(),
            "token": lead["useToken"],
        }
        self.assertEqual(self.send("success", target=target), 200)
        self.assertEqual(self.send("success", target=target, client=other), 404)
        self.assertEqual(self.send("success", target=target, token="bad"), 404)
        with studio.db(True) as c:
            from server.agent_store import message, new_conversation

            cid = new_conversation(c, self.tenant)
            for kind in ["consult", "knowledge_card", "material_result"]:
                message(
                    c,
                    cid,
                    "assistant",
                    kind,
                    {"card": {"mode": "sales_coach"}} if kind == "consult" else {},
                )
        with studio.db() as c:
            messages = c.execute(
                "SELECT seq,kind FROM agent_message WHERE conversation=?", (cid,)
            ).fetchall()
        for seq, kind in messages:
            target = {
                "action": "copy" if kind == "consult" else "save",
                "attempt": studio.ident(),
                "seq": seq,
            }
            self.assertEqual(self.send("success", target=target), 200)
            self.assertEqual(self.send("success", target=target, client=other), 404)
