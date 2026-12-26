"""Daily outcomes use a merchant's explicit confirmation and Beijing business dates."""

import datetime as dt
import sqlite3
from contextlib import closing
from unittest import TestCase
from unittest.mock import patch

from test_workflows import studio
from server.analytics import daily_outcomes
from server.reports import create_app


class DailyOutcomeTests(TestCase):
    def setUp(self):
        self.reports = create_app(authorize=lambda cookie: cookie == "superuser").test_client()
        self.reports.set_cookie("trupic_staff", "superuser", path="/api/admin")

    def daily(self, **query):
        result = self.reports.get("/api/admin/analytics/overview", query_string=query)
        self.assertEqual(result.status_code, 200, result.json)
        return result.json["dailyOutcomes"]

    @patch.dict("os.environ", TRUPIC_USAGE_MODE="merchant")
    def test_today_across_surfaces_corrections_and_return(self):
        client = studio.app.test_client()
        tenant = client.get("/api/state").json["workspace"]
        day = "2019-07-01"

        def record(action, stamp, previous=None, surface="web", **options):
            body = dict(workspace=tenant, action=action, **options)
            if previous:
                body.update(day=previous["day"], version=previous["version"], key=previous["focus"]["key"])
            headers = {"X-Trupic-Native": "1"} if surface == "native" else {"X-Trupic-Surface": surface}
            with patch("server.merchant_day.now", return_value=stamp + "+00:00"):
                response = client.post("/api/agent/today", json=body, headers=headers)
            self.assertEqual(response.status_code, 200, response.json)
            return response.json

        def result():
            return self.daily(start=day, end=day)[0]

        record("open", "2019-07-01T01:01:00")
        opened = record("open", "2019-07-01T01:02:00", surface="preview")
        # A successful copy is useful, but cannot stand in for finishing the task.
        work = studio.ident()
        with studio.db(True) as c:
            c.execute("INSERT INTO work VALUES(?,?,?,?,?)", (work, tenant, "copy", 1, day))
            c.execute("INSERT INTO version VALUES(?,?,?,?,?,?)", (work, 1, "{}", "{}", "[]", day))
        with patch("server.content_use.now", return_value="2019-07-01T01:02:01+00:00"):
            copied = client.post("/api/agent/content-use", json=dict(
                work=work, version=1, action="copy", attempt=studio.ident(), outcome="success",
            ))
        self.assertEqual(copied.status_code, 200, copied.json)
        self.assertEqual(result()["merchants"], 0)
        done = record("complete", "2019-07-01T01:02:10", opened, surface="native")
        first = record("feedback", "2019-07-01T01:02:15", done, feedback="inquiry")
        self.assertEqual(result()["inquiry"], 1)
        edited = record("feedback", "2019-07-01T01:02:20", first, feedback="order")
        row = result()
        self.assertEqual((row["merchants"], row["tasks"], row["medianSeconds"]), (1, 1, 70))
        self.assertEqual((row["inquiry"], row["order"], row["nextDayRate"]), (0, 1, 0))
        undone = record("undo", "2019-07-01T01:03:00", edited)
        row = result()
        self.assertEqual((row["merchants"], row["tasks"], row["order"]), (0, 0, 0))
        record("complete", "2019-07-01T15:59:59", undone)
        record("open", "2019-07-01T16:00:00")
        self.assertEqual(result()["nextDayRate"], 1)

    def test_day_dedup_elapsed_feedback_and_next_day_outside_range(self):
        day = "2015-06-30"
        with studio.db(True) as c:
            c.executemany("""INSERT INTO merchant_day(tenant,day,opened,source) VALUES(?,?,?,?)""", [
                ("shop-A", day, "2015-06-29T16:00:00+00:00", "merchant"),
                ("shop-B", day, "2015-06-30T01:00:00+00:00", "merchant"),
                ("shop-C", day, "2015-06-30T01:00:01+00:00", "merchant"),
                ("shop-D", day, None, "merchant"),
                ("shop-A", "2015-07-01", "2015-06-30T16:00:00+00:00", "merchant"),
                ("shop-B", "2015-07-01", "2015-07-01T08:15:00+00:00", "test"),
                ("shop-C", "2015-07-01", None, "merchant"),
                ("shop-E", "2015-07-01", "2015-07-01T08:15:00+00:00", "merchant"),
            ])
            c.executemany("""INSERT INTO merchant_completion
                (tenant,action_key,day,completed,source,role,kind,feedback)
                VALUES(?,?,?,?,?,'store_owner',?,?)""", [
                ("shop-A", "todo:private", day, "2015-06-30T03:15:00+00:00", "merchant", "todo", "inquiry"),
                ("shop-A", "invite", day, "2015-06-29T16:00:09+00:00", "merchant", "invite", "order"),
                ("shop-A", "return", day, "2015-06-30T15:59:59+00:00", "merchant", "return", "visit"),
                ("shop-B", "invite", day, "2015-06-30T01:00:00+00:00", "merchant", "invite", "none"),
                ("shop-C", "post", day, "2015-06-30T01:00:00+00:00", "merchant", "post", "unknown"),
                ("shop-D", "todo:x", day, "2015-06-30T01:00:00+00:00", "merchant", "todo", ""),
                ("demo", "post", day, "2015-06-30T01:00:00+00:00", "demo", "post", "order"),
                ("test", "post", day, "2015-06-30T01:00:00+00:00", "test", "post", "visit"),
            ])
        current, empty = self.daily(start="2015-06-29", end=day)
        self.assertEqual(current, dict(
            day=day, merchants=4, tasks=6, medianSeconds=4.5, elapsedSamples=2,
            nextDayMerchants=1, nextDayRate=0.25, known=4, inquiry=1, visit=1, order=1,
            none=1, unknown=1, unreported=1,
        ))
        self.assertEqual((empty["day"], empty["merchants"], empty["tasks"]), ("2015-06-29", 0, 0))
        self.assertIsNone(empty["medianSeconds"])
        self.assertIsNone(empty["nextDayRate"])

    def test_preset_rollover_and_incomplete_next_day(self):
        class AtMidnight(dt.datetime):
            @classmethod
            def now(cls, tz):
                return cls(2017, 1, 31, 16, tzinfo=dt.UTC).astimezone(tz)

        with studio.db(True) as c:
            c.execute("""INSERT INTO merchant_completion
                (tenant,action_key,day,completed,source,role,kind)
                VALUES('past','one','2017-01-31','2017-01-31T15:59:59+00:00','merchant','store_owner','post')""")
            c.execute("""INSERT INTO merchant_day(tenant,day,opened,source)
                VALUES('past','2017-02-01','2017-01-31T16:00:00+00:00','merchant')""")
        with patch("server.analytics.dt.datetime", AtMidnight):
            self.assertEqual(self.daily()[0]["day"], "2017-02-01")
            preset = self.daily(start="2017-01-30", end="2017-01-31", dailyPreset=1)
            self.assertEqual([r["day"] for r in preset], ["2017-02-01", "2017-01-31"])
            previous, = self.daily(start="2017-01-31", end="2017-01-31")
        self.assertEqual(previous["merchants"], 1)
        self.assertIsNone(previous["nextDayMerchants"])
        self.assertIsNone(previous["nextDayRate"])

    def test_restricted_and_not_yet_migrated(self):
        self.reports.set_cookie("trupic_staff", "staff", path="/api/admin")
        self.assertEqual(self.reports.get("/api/admin/analytics/overview").status_code, 403)
        with closing(sqlite3.connect(":memory:")) as c:
            today = dt.date.today()
            self.assertIsNone(daily_outcomes(c, today, today, today))
