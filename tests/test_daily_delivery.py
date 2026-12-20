"""Observable in-app delivery, preferences and read receipts on shared accounts."""
import datetime as dt
import unittest
from unittest.mock import patch

from test_workflows import studio, post


class DailyDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.client = studio.app.test_client()
        self.workspace = self.client.get("/api/state").json["workspace"]
        self.clock = patch("server.business_todos.current_time").start()
        self.addCleanup(patch.stopall)
        self.at(8, 29)

    def at(self, hour, minute, day=12):
        self.clock.return_value = dt.datetime(2026, 8, day, hour, minute,
                                              tzinfo=dt.timezone(dt.timedelta(hours=8)))

    def state(self, client=None):
        return (client or self.client).get("/api/agent/reminders").json

    def test_cross_surface_due_acknowledge_next_day_and_disable(self):
        self.assertFalse(self.state()["dailyReminder"])
        prefs = post(self.client, "agent/preferences", dailyReminder=True, reminderTime="08:30",
                     workspace=self.workspace).json
        self.assertEqual(prefs["channel"], "in_app")
        self.assertFalse(prefs["due"])
        ack = dict(workspace=self.workspace, day=prefs["day"])
        self.assertFalse(post(self.client, "agent/reminders/seen", **ack).json["due"])
        self.at(8,30)
        self.assertTrue(self.state()["due"])
        another = studio.app.test_client()
        with another.session_transaction() as session:
            session["tenant"] = self.workspace
            session["sv"] = 1
        self.assertTrue(another.get("/api/agent", headers={"X-Trupic-Native":"1"}).json["reminders"]["due"])
        for _ in range(2):
            self.assertFalse(post(another, "agent/reminders/seen", **ack).json["due"])
        self.assertFalse(self.state()["due"])
        self.at(23,59,13)
        self.assertEqual(post(self.client, "agent/reminders/seen", **ack).status_code,409)
        self.assertTrue(self.state()["due"])
        self.assertFalse(post(self.client, "agent/preferences",dailyReminder=False).json["due"])
        self.at(12,30,14)
        self.assertFalse(self.state()["due"])

    def test_boundaries_and_workspace_isolation(self):
        for fields in ({"dailyReminder":"false"},{"dailyReminder":1},{"reminderTime":None},
                       {"reminderTime":"24:00"},{"reminderTime":"08:60"},{"reminderTime":""}):
            self.assertEqual(post(self.client,"agent/preferences",**fields).status_code,400)
        prefs = post(self.client,"agent/preferences",dailyReminder=True,reminderTime="00:00").json
        self.assertTrue(prefs["due"])
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(post(other,"agent/preferences",workspace=self.workspace,dailyReminder=True).status_code,409)
        self.assertEqual(post(other,"agent/reminders/seen",workspace=self.workspace,day=prefs["day"]).status_code,409)
        self.assertFalse(self.state(other)["due"])
        self.assertTrue(self.state()["due"])
        self.assertFalse(post(self.client,"agent/preferences",reminderTime="09:15").json["due"])
        self.at(9,15)
        self.assertTrue(self.state()["due"])
