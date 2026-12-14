"""Entry points and session boundaries used by both the local and production gateways."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from werkzeug.test import Client
from werkzeug.wrappers import Response

from test_workflows import studio
from server import store
from server.surfaces import restricted_surface


class SurfaceTests(TestCase):
    def setUp(self):
        self.merchant = Client(restricted_surface(studio.app, staff=False), Response)
        self.admin = Client(restricted_surface(studio.app, staff=True), Response)

    def test_concurrent_first_start_uses_one_private_key_and_rejects_an_empty_file(self):
        with TemporaryDirectory() as tmp, patch.object(store, "DATA", Path(tmp)):
            together = Barrier(8)

            def open_key(_):
                together.wait(timeout=5)
                return store.secret("session.key")

            with ThreadPoolExecutor(max_workers=8) as pool:
                keys = set(pool.map(open_key, range(8)))
            path = Path(tmp, "session.key")
            self.assertEqual(keys, {path.read_text()})
            self.assertTrue(store.secret("session.key"))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_text("  \n")
            with self.assertRaisesRegex(RuntimeError, "session.key 为空"):
                store.secret("session.key")
            self.assertEqual(path.read_text(), "  \n")

    def test_account_requests_create_only_the_workspace_being_registered(self):
        credentials = {"login": studio.ident(), "password": "merchant-password"}

        def counts():
            with studio.db() as c:
                return tuple(c.execute("""SELECT (SELECT COUNT(*) FROM merchant),
                    (SELECT COUNT(*) FROM ledger WHERE note='开通工作室体验积分')""").fetchone())

        before, grants = counts()
        account = "/api/account/"
        self.assertEqual(self.merchant.post(account + "logout").status_code, 200)
        self.assertEqual(self.merchant.post(account + "login", json=credentials).status_code, 401)
        rejected = self.merchant.post(account + "register", json={**credentials, "invite": "unknown-code"})
        self.assertEqual(rejected.status_code, 400)
        self.assertIsNone(self.merchant.get_cookie("trupic_workspace"))
        self.assertEqual(counts(), (before, grants))

        self.assertEqual(self.merchant.post(account + "register", json=credentials).status_code, 200)
        workspace = self.merchant.get("/api/state").json["workspace"]
        for headers in ({"X-Trupic-Surface": "web"}, {"X-Trupic-Surface": "preview"}, {"X-Trupic-Native": "1"}):
            with self.subTest(headers=headers):
                device = Client(restricted_surface(studio.app, staff=False), Response)
                self.assertEqual(device.post(account + "register", json=credentials, headers=headers).status_code, 400)
                self.assertEqual(device.post(account + "login", json=credentials, headers=headers).status_code, 200)
                self.assertEqual(device.get("/api/state", headers=headers).json["workspace"], workspace)
                self.assertEqual(device.post(account + "logout", headers=headers).status_code, 200)
                self.assertIsNone(device.get_cookie("trupic_workspace"))
        self.assertEqual(counts(), (before + 1, grants + 1))

    def test_staff_throttling_is_scoped_to_the_account_and_expires(self):
        employee = {"login": studio.ident(), "password": "employee-password"}
        self.merchant.post("/api/account/register", json=employee)
        tenant = self.merchant.get("/api/state").json["workspace"]
        with studio.db(True) as c:
            c.execute("INSERT INTO staff_role VALUES(?,'support')", (tenant,))

        with patch.object(studio, "SIGNIN_LIMIT", 2), patch.dict(studio.SIGNIN_FAILURES, clear=True):
            def login(**data):
                return self.admin.post("/api/admin/login", json=data).status_code

            self.assertEqual(login(password="incorrect"), 403)
            self.assertEqual(login(**employee), 200)
            self.assertEqual(login(password="incorrect"), 403)
            self.assertEqual(login(password=studio.ADMIN), 429)
            self.assertEqual(login(**employee), 200)
            self.assertEqual(self.merchant.post("/api/account/login", json=employee).status_code, 200)
            with patch.object(studio.time, "monotonic", return_value=studio.time.monotonic() + 601):
                self.assertEqual(login(password=studio.ADMIN), 200)

    def test_superuser_email_is_private_and_required_even_for_the_existing_password(self):
        endpoint = "/api/admin/login"
        password = {"password": studio.ADMIN}
        self.assertTrue(self.admin.post(endpoint, json=password).json["superuser"])
        email = "owner@example.com"
        merchant = {"login": email, "password": "merchant-password"}
        self.assertEqual(self.merchant.post("/api/account/register", json=merchant).status_code, 200)
        with patch.object(studio, "ADMIN_EMAIL", email), patch.dict(studio.SIGNIN_FAILURES, clear=True):
            session = self.admin.get("/api/admin/session").json
            self.assertFalse(session["authenticated"])
            self.assertTrue(session["adminEmailRequired"])
            self.assertNotIn(email, str(session))
            for data in (password, dict(password, email="other@example.com"), merchant,
                         {"email": email, "password": merchant["password"]}):
                self.assertEqual(self.admin.post(endpoint, json=data).status_code, 403)
            logged = self.admin.post(endpoint, json=dict(password, email=" Owner@Example.COM "))
            self.assertTrue(logged.json["superuser"])
            self.assertTrue(self.admin.get("/api/admin/session").json["superuser"])
            self.assertFalse(self.merchant.get("/api/state").json["admin"])
        self.assertFalse(self.admin.get("/api/admin/session").json["authenticated"])

    def test_invalid_email_configuration_does_not_enable_password_only_login(self):
        with TemporaryDirectory() as tmp, patch.object(studio, "DATA", Path(tmp)):
            self.assertEqual(studio.read_admin_email(), "")
            path = Path(tmp, "admin.email")
            for value in ("", "owner", "a@example.com\nb@example.com"):
                path.write_text(value)
                with self.assertRaises(RuntimeError):
                    studio.read_admin_email()
            path.write_text("Owner@Example.com\n")
            self.assertEqual(studio.read_admin_email(), "owner@example.com")

    def test_superuser_login_is_independent_and_does_not_create_a_merchant(self):
        self.assertEqual(self.merchant.post("/api/admin/login", json={}).status_code, 404)
        self.assertEqual(self.merchant.post("/api/account/admin", json={}).status_code, 404)
        self.assertEqual(self.admin.get("/api/state").status_code, 404)
        workspace = self.merchant.get("/api/state").json["workspace"]
        with studio.db() as c:
            before = c.execute("SELECT COUNT(*) FROM merchant").fetchone()[0]
        logged = self.admin.post("/api/admin/login", json={"password": studio.ADMIN})
        self.assertTrue(logged.json["superuser"])
        staff_cookie = self.admin.get_cookie("trupic_staff", path="/api/admin")
        self.assertTrue(staff_cookie.http_only)
        self.assertIsNone(self.admin.get_cookie("trupic_workspace"))
        with studio.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM merchant").fetchone()[0], before)
        self.assertEqual(self.merchant.get("/api/state").json["workspace"], workspace)
        self.assertFalse(self.merchant.get("/api/state").json["admin"])
        self.merchant.post("/api/account/logout", json={})
        self.assertTrue(self.admin.get("/api/admin/session").json["authenticated"])
        workspace = self.merchant.get("/api/state").json["workspace"]
        self.admin.post("/api/admin/logout", json={})
        self.assertFalse(self.admin.get("/api/admin/session").json["authenticated"])
        self.assertEqual(self.merchant.get("/api/state").json["workspace"], workspace)

    def test_admin_creator_requires_both_accounts_for_unlimited_credits_and_consults(self):
        owner = {"login": studio.ident(), "password": "creator-password"}
        other = {"login": studio.ident(), "password": "merchant-password"}
        route = "/api/admin/creator"
        self.merchant.post("/api/account/register", json=owner)
        workspace = self.merchant.get("/api/state").json["workspace"]
        self.assertEqual(self.merchant.post(route, json=dict(owner, bind=True)).status_code, 404)
        self.assertEqual(self.admin.post(route, json=dict(owner, bind=True)).status_code, 403)
        self.admin.post("/api/admin/login", json={"password": studio.ADMIN})
        self.assertEqual(self.admin.post(route, json=dict(owner, bind=True, password="bad")).status_code, 403)
        self.assertFalse(self.merchant.get("/api/state").json["unlimitedCredits"])
        self.assertEqual(self.admin.post(route, json=dict(owner, bind=True)).status_code, 200)
        self.addCleanup(self.admin.post, route, json=dict(login=owner["login"], bind=False))
        self.assertEqual(self.admin.post("/api/admin/staff", json=dict(login=owner["login"], role="finance")).status_code, 400)
        for headers in ({"X-Trupic-Surface": "web"}, {"X-Trupic-Surface": "preview"}, {"X-Trupic-Native": "1"}):
            device = Client(restricted_surface(studio.app, staff=False), Response)
            device.post("/api/account/login", json=owner, headers=headers)
            state = device.get("/api/state", headers=headers).json
            self.assertEqual(state["workspace"], workspace)
            self.assertTrue(state["unlimitedCredits"])
            self.assertTrue(state["unlimitedConsults"])
            self.assertTrue(device.get("/api/agent", headers=headers).json["consultQuota"]["unlimited"])
            self.assertFalse(state["admin"] or state["superuser"])
            device.post("/api/account/logout")
            self.assertFalse(device.get("/api/state").json["unlimitedCredits"])
            self.assertFalse(device.get("/api/agent", headers=headers).json["consultQuota"]["unlimited"])
        employee = Client(restricted_surface(studio.app, staff=False), Response)
        employee.post("/api/account/register", json=dict(other, unlimitedCredits=True, unlimitedConsults=True))
        self.assertEqual(self.admin.post(route, json=dict(other, bind=True)).status_code, 400)
        self.assertFalse(employee.get("/api/state").json["unlimitedCredits"])
        self.assertEqual(self.admin.post("/api/admin/staff", json=dict(login=other["login"], role="finance")).status_code, 200)
        self.assertEqual(self.admin.post(route, json=dict(other, bind=True)).status_code, 400)
        staff = Client(restricted_surface(studio.app, staff=True), Response)
        self.assertEqual(staff.post("/api/admin/login", json=other).json["role"], "finance")
        self.assertEqual(staff.post(route, json=dict(login=owner["login"], bind=False)).status_code, 403)
        self.assertFalse(employee.get("/api/agent").json["consultQuota"]["unlimited"])
        for browser, allowed in ((self.admin, True), (staff, False)):
            accounts = browser.get("/api/admin/merchants").json
            selected = [row["login"] for row in accounts if row["unlimitedCredits"]]
            self.assertEqual(selected, [owner["login"]] if allowed else [])
        self.assertEqual(self.admin.post("/api/admin/credits", json=dict(
            login=owner["login"], amount=-999999, ref=studio.ident(), reason="核对真实余额")).status_code, 400)
        before = self.merchant.get("/api/state").json["credits"]
        quote = self.merchant.post("/api/agent/materials/quote", json=dict(specKind="menu", title="今日菜单")).json
        self.assertGreater(quote["cost"], 0)
        payload = dict(quote=quote["quote"], requestKey=studio.ident(), confirmedCost=quote["cost"])
        url = "/api/agent/materials/produce"
        self.assertEqual(self.merchant.post(url, json=dict(payload, confirmedCost=0)).status_code, 400)
        for _ in range(2):
            self.assertEqual(self.merchant.post(url, json=payload).status_code, 200)
        after = self.merchant.get("/api/state").json
        self.assertEqual(after["credits"], before)
        self.assertEqual([l["delta"] for l in after["ledger"] if "不限量" in l["note"]], [0])
        self.assertEqual(self.admin.post(route, json=dict(login=owner["login"], bind=False)).status_code, 200)
        self.assertFalse(self.merchant.get("/api/state").json["unlimitedCredits"])
        self.assertEqual(self.merchant.post(url, json=dict(payload, requestKey=studio.ident())).status_code, 200)
        self.assertEqual(self.merchant.get("/api/state").json["credits"], before - quote["cost"])

    def test_staff_role_requires_separate_credentials_and_honors_revocation(self):
        login = studio.ident()
        credentials = {"login": login, "password": "employee-password"}
        self.merchant.post("/api/account/register", json=credentials)
        self.assertEqual(self.admin.post("/api/admin/login", json=credentials).status_code, 403)
        tenant = self.merchant.get("/api/state").json["workspace"]
        with studio.db(True) as c:
            c.execute("INSERT INTO staff_role VALUES(?,'support')", (tenant,))
        self.assertFalse(self.merchant.get("/api/state").json["admin"])
        # Even an old merchant cookie containing the previous superuser marker cannot enter staff APIs.
        legacy = studio.app.session_interface.get_signing_serializer(studio.app).dumps({
            "tenant": tenant, "admin": studio.admin_token(studio.ADMIN)})
        self.admin.set_cookie("trupic_staff", legacy, path="/api/admin")
        self.assertEqual(self.admin.get("/api/admin").status_code, 403)
        self.assertEqual(self.admin.post("/api/admin/login", json=credentials,
                                        headers={"Origin": "https://shop.example"}).status_code, 403)
        self.assertEqual(self.admin.post("/api/admin/login", json=credentials).json["role"], "support")
        self.assertEqual(self.admin.get("/api/admin/merchants").status_code, 200)
        self.assertEqual(self.admin.get("/api/admin/pricing").status_code, 403)
        read_role = studio.staff.role

        def revoke_after_read(c):
            group = read_role(c)
            with studio.db(True) as writer:
                writer.execute("DELETE FROM staff_role WHERE tenant=?", (tenant,))
            return group

        with patch.object(studio.staff, "role", side_effect=revoke_after_read):
            dashboard = self.admin.get("/api/admin")
            self.assertEqual(dashboard.json, {"allowedTabs": ["merchants"], "role": "support"})
        self.assertEqual(self.admin.get("/api/admin").status_code, 403)
        self.assertEqual(self.admin.get("/api/admin/merchants").status_code, 403)
        self.assertFalse(self.admin.get("/api/admin/session").json["authenticated"])
