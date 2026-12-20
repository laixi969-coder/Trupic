"""Comprehensive tests for security hardening, session lifecycle, MFA, rate limits, budgets, and backups."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from unittest import TestCase
from unittest.mock import patch

from werkzeug.test import Client
from werkzeug.wrappers import Response

from test_workflows import studio
from server import costs, reports, sealing, security, store, wenan
from server.surfaces import restricted_surface


class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.merchant = Client(restricted_surface(studio.app, staff=False), Response)
        self.admin = Client(restricted_surface(studio.app, staff=True), Response)
        studio.SIGNIN_FAILURES.clear()
        with studio.db(True) as c:
            c.execute("DELETE FROM rate_bucket")
            c.execute("DELETE FROM staff_mfa")
            c.execute("DELETE FROM password_reset")
            c.execute("DELETE FROM tenant_model_reserve")
            c.execute("DELETE FROM budget_alert_sent")

    def _register(self, client=None, password="merchant-password-123"):
        c = client or Client(restricted_surface(studio.app, staff=False), Response)
        login = f"u+{studio.ident()[:8]}@example.com"
        res = c.post("/api/account/register", json={"login": login, "password": password})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        state = c.get("/api/state").json
        return c, login, password, state["workspace"]

    def test_sealing_thread_isolation_and_key_rotation(self):
        with patch.dict(os.environ, {"TRUPIC_SECRET_KEY": "old-master-key-123456"}, clear=False):
            os.environ.pop("TRUPIC_SECRET_KEY_PREVIOUS", None)
            sealed_old = sealing.seal("sk-secret-token-value")
            self.assertTrue(sealed_old.startswith(sealing.PREFIX))

        # Rotate master key with PREVIOUS fallback
        with patch.dict(
            os.environ,
            {
                "TRUPIC_SECRET_KEY": "new-master-key-987654",
                "TRUPIC_SECRET_KEY_PREVIOUS": "old-master-key-123456",
            },
            clear=False,
        ):
            self.assertEqual(sealing.unseal(sealed_old), "sk-secret-token-value")
            sealed_new = sealing.seal("sk-new-secret")
            self.assertEqual(sealing.unseal(sealed_new), "sk-new-secret")

        # Concurrent sealing error isolation across threads (no shared global _pending race)
        def worker(i):
            with patch.dict(os.environ, {"TRUPIC_SECRET_KEY": f"wrong-key-{i}"}, clear=False):
                os.environ.pop("TRUPIC_SECRET_KEY_PREVIOUS", None)
                try:
                    sealing.unseal(sealed_old)
                except ValueError:
                    return True
                return False

        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(worker, range(16)))
        self.assertTrue(all(results))

    def test_security_headers_and_owner_table_allowlist(self):
        with patch.dict(os.environ, {"TRUPIC_COOKIE_SECURE": "1"}):
            res = self.merchant.get("/api/health")
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json["ok"])
            self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
            self.assertIn("frame-ancestors 'none'", res.headers.get("Content-Security-Policy", ""))
            self.assertIn("max-age=31536000", res.headers.get("Strict-Transport-Security", ""))
            self.assertEqual(res.headers.get("Cache-Control"), "private, no-store")

            admin_health = self.admin.get("/api/health")
            self.assertEqual(admin_health.status_code, 200)
            self.assertEqual(admin_health.headers.get("X-Frame-Options"), "DENY")

            rep_client = Client(reports.create_app(database=store.DATA / "studio.sqlite3"), Response)
            rep = rep_client.get("/health")
            self.assertEqual(rep.status_code, 200)
            self.assertEqual(rep.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(rep.headers.get("X-Content-Type-Options"), "nosniff")

        with studio.db() as c:
            with self.assertRaises(ValueError):
                studio.owner(c, "merchant; DROP TABLE merchant--", "x", "t")
            with self.assertRaises(ValueError):
                studio.owner(c, "admin_auth", "1", "t")

    def test_session_version_revocation_and_password_change(self):
        dev1, login, pw, workspace = self._register()
        dev2 = Client(restricted_surface(studio.app, staff=False), Response)
        self.assertEqual(dev2.post("/api/account/login", json={"login": login, "password": pw}).status_code, 200)
        self.assertEqual(dev2.get("/api/state").json["workspace"], workspace)

        # Change password on dev1 -> dev1 remains signed in, dev2 loses access immediately
        res = dev1.post(
            "/api/account/password",
            json={"currentPassword": pw, "newPassword": "new-password-456", "confirmPassword": "new-password-456"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(dev1.get("/api/state").json["workspace"], workspace)
        self.assertEqual(dev1.get("/api/state").json["login"], login)

        dev2_state = dev2.get("/api/state").json
        self.assertNotEqual(dev2_state["workspace"], workspace)
        self.assertIsNone(dev2_state["login"])

        # Revoke all sessions on dev1 -> dev1 also loses access
        self.assertEqual(dev1.post("/api/account/revoke-sessions", json={}).status_code, 200)
        dev1_after = dev1.get("/api/state").json
        self.assertNotEqual(dev1_after["workspace"], workspace)
        self.assertIsNone(dev1_after["login"])

        # Old password rejected, new password works (including plus-sign email login)
        self.assertEqual(dev1.post("/api/account/login", json={"login": login, "password": pw}).status_code, 401)
        self.assertEqual(
            dev1.post("/api/account/login", json={"login": login, "password": "new-password-456"}).status_code,
            200,
        )

    def test_admin_revoke_and_single_use_expiring_password_reset(self):
        dev, login, pw, workspace = self._register()
        self.assertEqual(self.admin.post("/api/admin/login", json={"password": studio.ADMIN}).status_code, 200)

        # Admin revokes merchant sessions
        rev = self.admin.post(f"/api/admin/merchants/{login}/revoke-sessions", json={})
        self.assertEqual(rev.status_code, 200)
        self.assertNotEqual(dev.get("/api/state").json["workspace"], workspace)

        # Re-login merchant, then admin issues one-time reset token
        self.assertEqual(dev.post("/api/account/login", json={"login": login, "password": pw}).status_code, 200)
        issued = self.admin.post(f"/api/admin/merchants/{login}/reset-link", json={})
        self.assertEqual(issued.status_code, 200)
        token = issued.json["token"]
        self.assertTrue(len(token) >= 20)

        # Consume token once -> succeeds
        reset_client = Client(restricted_surface(studio.app, staff=False), Response)
        ok = reset_client.post(
            "/api/account/reset-password",
            json={"token": token, "newPassword": "reset-password-789", "confirmPassword": "reset-password-789"},
        )
        self.assertEqual(ok.status_code, 200)

        # Reusing same token fails
        reuse = reset_client.post(
            "/api/account/reset-password",
            json={"token": token, "newPassword": "another-password-1", "confirmPassword": "another-password-1"},
        )
        self.assertEqual(reuse.status_code, 400)

        # Existing device session invalidated after password reset
        self.assertNotEqual(dev.get("/api/state").json["workspace"], workspace)

        # Expired token fails
        issued2 = self.admin.post(f"/api/admin/merchants/{login}/reset-link", json={}).json["token"]
        with studio.db(True) as c:
            past = (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)).isoformat(timespec="seconds")
            c.execute("UPDATE password_reset SET expires=? WHERE token_hash=?", (past, security.hash_token(issued2)))
        expired = reset_client.post(
            "/api/account/reset-password",
            json={"token": issued2, "newPassword": "expired-try-123", "confirmPassword": "expired-try-123"},
        )
        self.assertEqual(expired.status_code, 400)

        # Login with new reset password works
        self.assertEqual(
            reset_client.post("/api/account/login", json={"login": login, "password": "reset-password-789"}).status_code,
            200,
        )

    def test_admin_totp_mfa_and_single_use_recovery_code(self):
        self.assertEqual(self.admin.post("/api/admin/login", json={"password": studio.ADMIN}).status_code, 200)

        # Setup requires current password
        bad_setup = self.admin.post("/api/admin/mfa/setup", json={"currentPassword": "wrong"})
        self.assertEqual(bad_setup.status_code, 403)

        setup = self.admin.post("/api/admin/mfa/setup", json={"currentPassword": studio.ADMIN})
        self.assertEqual(setup.status_code, 200)
        secret = setup.json["secret"]
        recovery_codes = setup.json["recoveryCodes"]
        self.assertEqual(len(recovery_codes), 8)
        self.assertIn("otpauth://totp/", setup.json["otpauthUrl"])

        # Enable with invalid TOTP fails, valid TOTP succeeds
        self.assertEqual(self.admin.post("/api/admin/mfa/enable", json={"code": "000000"}).status_code, 400)
        code = security.totp_code(secret)
        self.assertEqual(self.admin.post("/api/admin/mfa/enable", json={"code": code}).status_code, 200)
        self.assertTrue(self.admin.get("/api/admin/session").json["mfaEnabled"])

        # Logout and login without TOTP -> 403 with mfaRequired
        self.admin.post("/api/admin/logout")
        challenge = self.admin.post("/api/admin/login", json={"password": studio.ADMIN})
        self.assertEqual(challenge.status_code, 403)
        self.assertTrue(challenge.json.get("mfaRequired"))

        # Login with valid TOTP succeeds
        ok_totp = self.admin.post("/api/admin/login", json={"password": studio.ADMIN, "totp": security.totp_code(secret)})
        self.assertEqual(ok_totp.status_code, 200)

        # Login with recovery code succeeds once, fails on second use
        self.admin.post("/api/admin/logout")
        used_code = recovery_codes[0]
        ok_rec = self.admin.post("/api/admin/login", json={"password": studio.ADMIN, "recoveryCode": used_code})
        self.assertEqual(ok_rec.status_code, 200)
        self.assertEqual(self.admin.get("/api/admin/session").json["mfaRecoveryRemaining"], 7)

        self.admin.post("/api/admin/logout")
        reused = self.admin.post("/api/admin/login", json={"password": studio.ADMIN, "recoveryCode": used_code})
        self.assertEqual(reused.status_code, 403)

        # Re-login with TOTP and disable MFA
        self.assertEqual(
            self.admin.post("/api/admin/login", json={"password": studio.ADMIN, "totp": security.totp_code(secret)}).status_code,
            200,
        )
        dis = self.admin.post(
            "/api/admin/mfa/disable",
            json={"currentPassword": studio.ADMIN, "code": security.totp_code(secret)},
        )
        self.assertEqual(dis.status_code, 200)
        self.assertFalse(self.admin.get("/api/admin/session").json["mfaEnabled"])

    def test_persistent_distributed_signin_and_endpoint_rate_limits(self):
        _, login, pw, _ = self._register()
        # Distributed brute-force across distinct IPs should still trigger global cap
        with patch.object(studio, "SIGNIN_LIMIT", 2), patch.dict(os.environ, {"TRUPIC_TRUST_PROXY": "1"}):
            # global cap = max(limit * 3, 60) = 60 -> test via security.check_signin directly with small rows
            with studio.db(True) as c:
                for i in range(60):
                    security.fail_signin(c, f"10.0.0.{i}", "account", login, limit=2)
            client = Client(restricted_surface(studio.app, staff=False), Response)
            blocked = client.post(
                "/api/account/login",
                json={"login": login, "password": pw},
                headers={"X-Forwarded-For": "192.0.2.99"},
            )
            self.assertEqual(blocked.status_code, 429)

        # Non-loopback anonymous workspace rate limit
        with patch.dict(os.environ, {"TRUPIC_TRUST_PROXY": "1", "TRUPIC_ANON_WORKSPACE_LIMIT": "2"}):
            headers = {"X-Forwarded-For": "198.51.100.7"}
            self.assertEqual(Client(restricted_surface(studio.app, staff=False), Response).get("/api/state", headers=headers).status_code, 200)
            self.assertEqual(Client(restricted_surface(studio.app, staff=False), Response).get("/api/state", headers=headers).status_code, 200)
            third = Client(restricted_surface(studio.app, staff=False), Response).get("/api/state", headers=headers)
            self.assertEqual(third.status_code, 429)

        # Portrait template write-copy rate limit + wenan.write_template_copy uses model.ask
        tpl_id = next(iter(__import__("server.portrait_templates", fromlist=["CATALOG"]).CATALOG))
        with patch("server.model.route", return_value={"model": "m", "url": "http://example"}), patch(
            "server.model.ask", return_value={"title": "夏日冷萃", "subtitle": "现磨直出"}
        ) as mocked_ask:
            c = Client(restricted_surface(studio.app, staff=False), Response)
            res = c.post(f"/api/portrait-templates/{tpl_id}/write-copy", json={"brief": "冰美式 12元"})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(mocked_ask.called)

    def test_per_tenant_budget_cap_and_idempotent_alert(self):
        day = "2099-01-01"  # isolated ledger date, independent of other billing tests
        with patch.dict(
            os.environ,
            {
                "TRUPIC_DAILY_BUDGET_CNY": "10",
                "TRUPIC_TENANT_DAILY_BUDGET_CNY": "2",
                "TRUPIC_TEXT_RESERVE_CNY": "1",
                "TRUPIC_BUDGET_ALERT_RATIO": "0.5",
            },
            clear=False,
        ):
            with studio.db(True) as c:
                costs.reserve(c, day, "text", tenant="tenant-a")
                costs.reserve(c, day, "text", tenant="tenant-a")
                with self.assertRaisesRegex(ValueError, "当前工作室今日模型额度已达上限"):
                    costs.reserve(c, day, "text", tenant="tenant-a")
                # Another tenant still has budget
                costs.reserve(c, day, "text", tenant="tenant-b")
                alerts = c.execute(
                    "SELECT COUNT(*) FROM budget_alert_sent WHERE scope='tenant:tenant-a' AND day=?", (day,)
                ).fetchone()[0]
                self.assertEqual(alerts, 2)  # once per threshold, warning and cap

    def test_state_pagination_and_admin_merchants_filter(self):
        client, login, _, _ = self._register()
        res = client.get("/api/state?worksLimit=5&assetsLimit=5")
        self.assertEqual(res.status_code, 200)
        self.assertIn("worksTotal", res.json)
        self.assertIn("assetsTotal", res.json)

        self.assertEqual(self.admin.post("/api/admin/login", json={"password": studio.ADMIN}).status_code, 200)
        filtered = self.admin.get("/api/admin/merchants?" + urlencode({"q": login[:8], "limit": 10}))
        self.assertEqual(filtered.status_code, 200)
        self.assertIsInstance(filtered.json, list)
        self.assertTrue(any(m["login"] == login for m in filtered.json))

    def test_backup_script_hot_backup_and_verified_restore_drill(self):
        with tempfile.TemporaryDirectory() as out_dir:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).resolve().parent.parent / "scripts" / "backup_db.py"),
                    "--data",
                    str(store.DATA),
                    "--out",
                    out_dir,
                    "--verify",
                    "--retention-days",
                    "7",
                    "--prune-stale-days",
                    "30",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["verified"]["integrity"], "ok")
            self.assertTrue(Path(payload["backup"]).is_file())
            self.assertTrue(Path(payload["backup"] + ".sha256").is_file())
