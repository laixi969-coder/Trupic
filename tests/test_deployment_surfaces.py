"""Entry points and session boundaries used by both the local and production gateways."""

from unittest import TestCase

from werkzeug.test import Client
from werkzeug.wrappers import Response

from test_workflows import studio
from server.surfaces import restricted_surface


class SurfaceTests(TestCase):
    def setUp(self):
        self.merchant = Client(restricted_surface(studio.app, staff=False), Response)
        self.admin = Client(restricted_surface(studio.app, staff=True), Response)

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
        with studio.db(True) as c:
            c.execute("DELETE FROM staff_role WHERE tenant=?", (tenant,))
        self.assertEqual(self.admin.get("/api/admin/merchants").status_code, 403)
        self.assertFalse(self.admin.get("/api/admin/session").json["authenticated"])
