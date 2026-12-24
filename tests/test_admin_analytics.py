"""Regression checks for cohort, attribution, model and cash reporting boundaries."""

from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode
import datetime as dt

from test_workflows import studio

from server.analytics import PAGES
from server.reports import create_app, report_connection
from contextlib import closing
import sqlite3
from server.store import model_origin


class AdminAnalyticsTests(TestCase):
    def setUp(self):
        self.admin = studio.app.test_client()
        response = self.admin.post(
            "/api/admin/login", json={"password": studio.ADMIN}
        )
        self.assertEqual(response.status_code, 200, response.json)

        def authorize(cookie):
            verify = studio.app.test_client()
            verify.set_cookie("trupic_staff", cookie, path="/api/admin")
            return verify.get("/api/admin/session").json["superuser"]

        self.reports = create_app(authorize=authorize).test_client()
        self.reports.set_cookie("trupic_staff", self.admin.get_cookie("trupic_staff", path="/api/admin").value,
                                path="/api/admin")

    def report(self, page, **query):
        result = self.reports.get("/api/admin/analytics/" + page + "?" + urlencode(query))
        self.assertEqual(result.status_code, 200, result.json)
        return result.json

    def test_repetition_only_compares_visible_current_copies_within_each_shop(self):
        day = "2018-05-16"
        shop, other, demo = (self.account(studio.app.test_client()) for _ in range(3))
        with studio.db(True) as c:
            def deliver(tenant, copy, kind="copy", previous=None, hidden=False, date=day, spec="{}"):
                work = studio.ident()
                versions = [previous, copy] if previous else [copy]
                c.execute("INSERT INTO work VALUES(?,?,?,?,?)", (work, tenant, kind, len(versions), date))
                for n, value in enumerate(versions, 1):
                    c.execute("INSERT INTO version VALUES(?,?,?,?,?,?)",
                              (work, n, spec, studio.dump(value), "[]", date))
                if hidden:
                    c.execute("INSERT INTO work_trash VALUES(?,?,?,?)", (work, tenant, "batch", date))

            first = {"body": "明天一起吃？", "offer": "双人套餐88元", "terms": "仅限堂食"}
            deliver(shop, first)
            deliver(shop, dict(first, body="明天\n一起吃？"), previous=first)
            deliver(shop, dict(first, terms="需提前一天预约"))
            deliver(shop, dict(first, offer="双人套餐8.8元"))
            deliver(shop, first, kind="poster")
            deliver(shop, first, hidden=True)
            deliver(shop, first, date="2018-05-15")
            deliver(shop, {"body": " \n"})
            deliver(other, first)
            deliver(demo, first)
            deliver(demo, first)
            for heading in ("内部题目甲", "内部题目乙"):
                deliver(other, dict(first, title=heading), kind="video", spec='{"plan":{"moment":{}}}')
        with patch.dict("os.environ", TRUPIC_DEMO_WORKSPACES=demo, TRUPIC_USAGE_MODE="merchant"):
            report = self.report("delivery", start=day, end=day)["copyRepetition"]
        results = {row["kind"]: row for row in report}
        self.assertEqual(results["copy"], dict(kind="copy", merchants=1, works=4, repeats=1, rate=0.25))
        self.assertEqual(results["poster"], dict(kind="poster", merchants=0, works=0, repeats=0, rate=None))
        self.assertEqual(results["video"], dict(kind="video", merchants=1, works=2, repeats=1, rate=0.5))
        self.assertNotIn("一起吃", str(report))
        self.assertNotIn(shop, str(report))

    def account(self, client, surface="web", **extras):
        who = studio.ident()
        headers = (
            {"X-Trupic-Native": "1"}
            if surface == "native"
            else {"X-Trupic-Surface": surface}
        )
        response = client.post(
            "/api/account/register",
            json=dict(login=who, password="analytics-fixture", **extras),
            headers=headers,
        )
        self.assertEqual(response.status_code, 200, response.json)
        return client.get("/api/state").json["workspace"]

    def test_access_and_date_validation(self):
        ordinary = studio.app.test_client()
        tenant = self.account(ordinary)
        guest_reports = self.reports.application.test_client()
        for page in PAGES:
            self.assertEqual(
                guest_reports.get("/api/admin/analytics/" + page).status_code, 403
            )
            self.assertIn("trackingSince", self.report(page))
        with studio.db(True) as c:
            c.execute("INSERT INTO staff_role VALUES(?,'finance')", (tenant,))
        ordinary.post("/api/admin/login", json={"login": ordinary.get("/api/state").json["login"],
                                                   "password": "analytics-fixture"})
        guest_reports.set_cookie("trupic_staff", ordinary.get_cookie("trupic_staff", path="/api/admin").value,
                                 path="/api/admin")
        self.assertEqual(guest_reports.get("/api/admin/analytics/models").status_code, 403)
        self.assertEqual(self.admin.get("/api/admin/analytics/models").status_code, 404)
        self.assertEqual(self.reports.post("/api/admin/analytics/models").status_code, 405)
        self.assertEqual(self.reports.post("/api/admin/merchant-followup").status_code, 404)
        with closing(report_connection(studio.DATA / "studio.sqlite3")) as c:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                c.execute("UPDATE merchant SET credits=0")

        self.assertEqual(
            self.reports.get("/api/admin/analytics/models?start=broken").status_code, 400
        )
        self.assertEqual(
            self.reports.get(
                "/api/admin/analytics/operations?end=2999-01-01"
            ).status_code,
            400,
        )
        self.assertIsNone(
            self.report("merchants", start="2002-01-01", end="2002-01-01")["registered"]
        )

    def test_followups_renewals_snooze_and_read_permissions(self):
        industry = studio.ident()
        trial, cold, renewal, extended = [
            self.account(studio.app.test_client()) for _ in range(4)
        ]
        with studio.db(True) as c:
            for tenant in (trial, cold, renewal, extended):
                c.execute(
                    "UPDATE merchant SET bound_at=datetime('now','-5 days'),profile=? WHERE id=?",
                    (studio.dump({"industry": industry}), tenant),
                )
            for tenant in (cold, renewal):
                c.execute(
                    """INSERT INTO purchase(id,tenant,request_key,offer,snapshot,cents,state,created,paid)
                    VALUES(?,?,'order','pack','{}',300,'paid',date('now','-20 days'),date('now','-20 days'))""",
                    (studio.ident(), tenant),
                )
            for tenant in (renewal, extended):
                c.execute(
                    """INSERT INTO subscription VALUES(?,?,date('now','-27 days'),date('now','+3 days'),1,10)""",
                    (studio.ident(), tenant),
                )
            c.execute(
                """INSERT INTO subscription VALUES(?,?,date('now','+3 days'),date('now','+33 days'),1,10)""",
                (studio.ident(), extended),
            )
            c.execute(
                """INSERT INTO merchant_signal(id,tenant,signal_type,kind,meta,created)
                         VALUES(?,?,'copy','knowledge','{}',date('now'))""",
                (studio.ident(), extended),
            )
        followups = self.report("merchants", industry=industry)["followups"]
        self.assertEqual(
            {r["tenant"]: r["segment"] for r in followups},
            {trial: "activate", cold: "inactive", renewal: "renew"},
        )
        future = (dt.datetime.now(dt.UTC).date() + dt.timedelta(days=3)).isoformat()
        payload = dict(
            tenant=trial,
            segment="activate",
            nextDay=future,
            note="下次协助首作",
            revision=0,
        )
        url = "/api/admin/merchant-followup"
        self.assertEqual(
            studio.app.test_client().post(url, json=payload).status_code, 403
        )
        self.assertEqual(self.admin.post(url, json=payload).status_code, 200)
        self.assertEqual(self.admin.post(url, json=payload).status_code, 200)
        self.assertEqual(
            self.admin.post(url, json=dict(payload, note="过期修改")).status_code, 409
        )
        row = next(
            r
            for r in self.report("merchants", industry=industry)["followups"]
            if r["tenant"] == trial
        )
        self.assertEqual(
            (row["deferred"], row["revision"], row["note"]), (1, 1, payload["note"])
        )
        with studio.db(True) as c:
            c.execute(
                "UPDATE merchant_followup SET next_day=date('now') WHERE tenant=?",
                (trial,),
            )
        row = next(
            r
            for r in self.report("merchants", industry=industry)["followups"]
            if r["tenant"] == trial
        )
        self.assertEqual(row["deferred"], 0)

    def test_merchant_costs_show_missing_jobs_and_net_cash_without_fanout(self):
        tenant, industry = self.account(studio.app.test_client()), studio.ident()
        with studio.db(True) as c:
            c.execute(
                "UPDATE merchant SET profile=? WHERE id=?",
                (studio.dump({"industry": industry}), tenant),
            )
            for state in ("complete", "failed", "queued"):
                job = studio.ident()
                c.execute(
                    """INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,created)
                            VALUES(?,?,?,'{}',?,0,?,1,'2007-05-02')""",
                    (job, tenant, job, state, job),
                )
                if state == "complete":
                    c.execute(
                        "INSERT INTO job_bill VALUES(?,0,'零费用凭证',?)",
                        (job, studio.now()),
                    )
                if state == "failed":
                    missing = job
            for cents in (150, 300):
                oid = studio.ident()
                c.execute(
                    """INSERT INTO purchase(id,tenant,request_key,offer,snapshot,cents,state,created,paid)
                          VALUES(?,?,?,'pack','{}',?,'paid','2007-05-02','2007-05-02')""",
                    (oid, tenant, oid, cents),
                )
        result = self.report(
            "merchants", start="2007-05-01", end="2007-05-03", industry=industry
        )["customers"][0]
        self.assertEqual(
            [result[k] for k in ("jobs", "delivered", "billed", "cost", "netCents")],
            [2, 1, 1, 0, 450],
        )
        pending = self.admin.get(
            "/api/admin/task-costs?pending=1&start=2007-05-01&end=2007-05-03"
        )
        self.assertEqual([r["id"] for r in pending.json], [missing])

    def test_cost_change_matches_same_currency_period_and_distinguishes_unknown(self):
        platform = studio.ident()
        with studio.db(True) as c:
            for day, model, currency, amount in [
                ("2007-06-02", "a", "USD", 0),
                ("2007-06-04", "a", "USD", 15),
                ("2007-06-04", "a", "CNY", 100),
                ("2007-06-01", "b", "USD", 76),
                ("2007-06-05", "b", "USD", -5),
            ]:
                c.execute(
                    "INSERT INTO provider_bill VALUES(?,?,?,'text',?,?,'fixture',?)",
                    (day, platform, model, currency, amount, studio.now()),
                )
        result = self.report(
            "models", platform=platform, start="2007-06-03", end="2007-06-04"
        )
        self.assertEqual(
            (result["previousStart"], result["previousEnd"]),
            ("2007-06-01", "2007-06-02"),
        )
        lookup = {
            (r["model"], r["currency"]): (r["previous"], r["current"])
            for r in result["billChanges"]
        }
        self.assertEqual(
            lookup,
            {
                ("a", "CNY"): (None, 100),
                ("a", "USD"): (0, 15),
                ("b", "USD"): (76, None),
            },
        )
        self.assertEqual(
            [(r["currency"], r["amount"]) for r in result["dailyBills"]],
            [("CNY", 100), ("USD", 15)],
        )

    def test_binding_dedup_and_joint_acquisition(self):
        owner, guest = studio.app.test_client(), studio.app.test_client()
        promoter = self.account(owner)
        with studio.db(True) as c:
            c.execute(
                "INSERT INTO channel_agent(tenant,kind,enabled) VALUES(?,'个人推广员',1)",
                (promoter,),
            )
        codes = owner.get("/api/promotion").json["codes"]
        link = {"invite": codes["merchant"], "channel": codes["agent"]}
        for surface in ("web", "preview"):
            for _ in range(2):
                self.assertEqual(
                    owner.post(
                        "/api/promotion/touch",
                        json=dict(event="copy", **link),
                        headers={"X-Trupic-Surface": surface},
                    ).status_code,
                    200,
                )
        guest.get("/api/state")
        opened = dict(event="open", **link)
        for _ in range(2):
            guest.post(
                "/api/promotion/touch", json=opened, headers={"X-Trupic-Native": "1"}
            )
        tenant = self.account(guest, "native", **link)
        industry = studio.ident()
        with studio.db(True) as c:
            c.execute(
                "UPDATE merchant SET profile=? WHERE id=?",
                (studio.dump({"industry": industry}), tenant),
            )
            state = c.execute(
                "SELECT bound_at,bound_surface FROM merchant WHERE id=?", (tenant,)
            ).fetchone()
            self.assertTrue(state["bound_at"])
            self.assertEqual(state["bound_surface"], "native")
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM promotion_touch WHERE code=?",
                    (link["invite"],),
                ).fetchone()[0],
                3,
            )
            c.execute(
                "INSERT INTO work VALUES(?,?, 'poster',1,?)",
                (studio.ident(), tenant, studio.now()),
            )
        group = self.report("growth", industry=industry, channel="both")["channels"]
        self.assertEqual([(r["bound"], r["activated"]) for r in group], [(1, 1)])
        metrics = self.report("merchants", industry=industry)
        self.assertEqual(metrics["registered"], 1)
        self.assertEqual(metrics["activation"]["delivered"], 1)
        # A later ownership transfer does not change initial acquisition or create a new member.
        with studio.db(True) as c:
            c.execute(
                "UPDATE attribution SET created='2030-01-01' WHERE guest=?", (tenant,)
            )
        self.assertEqual(
            self.report("growth", industry=industry)["channels"][0]["bound"], 1
        )

    def test_calls_with_missing_tokens_currency_and_retry(self):
        platform = studio.ident()
        job = studio.ident()
        with studio.db(True) as c:
            c.execute(
                """INSERT INTO job(id,tenant,request_key,spec,state,cost,work,version,created)
                VALUES(?,'fixture',?,'{"kind":"video"}','queued',0,?,1,?)""",
                (job, job, job, studio.now()),
            )
            for state in ("running", "failed", "queued", "running"):
                c.execute("UPDATE job SET state=? WHERE id=?", (state, job))
            token = model_origin.set("test")
            try:
                for ms in (10, 30):
                    c.execute(
                        """INSERT INTO model_call(origin,day,kind,platform,model,ok,ms,job)
                        VALUES(current_model_origin(),date('now'),'video',?,'sample',1,?,?)""",
                        (platform, ms, job),
                    )
            finally:
                model_origin.reset(token)
            c.execute("UPDATE job SET state='complete' WHERE id=?", (job,))
            for currency, amount in (("CNY", 200000), ("USD", 10000)):
                c.execute(
                    "INSERT INTO provider_bill VALUES(date('now'),?,'sample','video',?,?, 'fixture',?)",
                    (platform, currency, amount, studio.now()),
                )
        data = self.report("models", platform=platform)
        use = data["usage"][0]
        self.assertEqual(
            (use["calls"], use["medianMs"], use["p95Ms"], use["retry"]), (2, 20, 30, 2)
        )
        self.assertIsNone(use["inputTokens"])
        self.assertEqual(data["purposes"][0]["origin"], "test")
        self.assertEqual(
            {r["currency"]: r["amount"] for r in data["bills"]},
            {"CNY": 200000, "USD": 10000},
        )
        self.assertIsNone(data["jobs"][0]["cost"])

    def test_multisector_retention_counts_a_return_once(self):
        tenant = self.account(studio.app.test_client())
        industry = studio.ident()
        with studio.db(True) as c:
            c.execute(
                "UPDATE merchant SET profile=? WHERE id=?",
                (studio.dump({"industry": industry + "、餐饮"}), tenant),
            )
            for stamp in ("2004-03-01", "2004-03-08", "2004-03-09", "2004-03-26"):
                c.execute(
                    """INSERT INTO merchant_signal(id,tenant,signal_type,kind,meta,created)
                          VALUES(?,?,'copy','knowledge','{}',?)""",
                    (studio.ident(), tenant, stamp),
                )
        data = self.report(
            "merchants", industry=industry, start="2004-03-01", end="2004-03-01"
        )
        self.assertEqual(data["advice"], 1)
        self.assertEqual(
            data["retention"],
            [
                {
                    "week": "2004-03-01",
                    "activated": 1,
                    "eligible2": 1,
                    "eligible4": 1,
                    "retained2": 1,
                    "retained4": 1,
                }
            ],
        )
        self.assertEqual(
            {r["industry"] for r in data["industries"]}, {industry, "餐饮"}
        )

    def test_refund_belongs_to_refund_day(self):
        oid = studio.ident()
        with studio.db(True) as c:
            c.execute(
                """INSERT INTO purchase(id,tenant,request_key,offer,snapshot,cents,state,created,paid)
                VALUES(?,?,?,'fixture','{"cycle":"month"}',1234,'refunded','2001-01-30','2001-01-31')""",
                (oid, oid, oid),
            )
            c.execute(
                """INSERT INTO audit(actor,action,target,created) VALUES(
                'payment-bridge','原单全额退款并冲回权益',?,'2001-02-01')""",
                (oid,),
            )
        for day, expected in (("2001-01-31", 1234), ("2001-02-01", -1234)):
            self.assertEqual(
                self.report("overview", start=day, end=day)["netCents"], expected
            )
            self.assertEqual(
                self.report("finance", start=day, end=day)["sales"][0]["net"], expected
            )
