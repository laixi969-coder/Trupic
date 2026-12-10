"""Regression checks for project attribution, paging and corrected supplier bills."""

import datetime as dt
import json
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

from test_workflows import studio

from server import provider_billing as billing


class ProviderBillingTests(TestCase):
    def test_connection_is_admin_only_and_secret_is_not_returned_or_stored_in_clear(
        self,
    ):
        user = studio.app.test_client()
        payload = {
            "access": "fixture-access",
            "secret": "fixture-private",
            "keyIds": "id1,id2",
        }
        route = "/api/admin/bailian-billing"
        self.assertEqual(user.post(route, json=payload).status_code, 403)
        user.post("/api/account/admin", json={"password": studio.ADMIN})
        self.assertEqual(
            user.post(
                route, json=dict(payload, keyIds="sk-accidental-secret")
            ).status_code,
            400,
        )
        with patch("threading.Thread.start"):
            response = user.post(route, json=payload)
        self.assertEqual(response.json, {"ok": True})
        with studio.db(True) as c:
            stored = c.execute(
                "SELECT credentials FROM bailian_billing_connection"
            ).fetchone()[0]
            self.assertNotIn(payload["secret"].encode(), stored)
            self.assertEqual(
                billing.bailian_credentials(),
                [payload["access"], payload["secret"], ["id1", "id2"]],
            )
            c.execute("DELETE FROM bailian_billing_connection")

    def test_atlas_only_collects_this_key_across_all_pages(self):
        start, end = dt.date(2026, 1, 1), dt.date(2026, 1, 2)

        def result(key, value):
            return {
                "api_key": {"id": key, "redacted": "apikey-" + key + "********1234"},
                "model": {"name": "sample"},
                "amount": {"value": value, "currency": "usd"},
            }

        def page(request_key, params):
            self.assertEqual(params["group_by[]"], ["model", "api_key"])
            self.assertEqual(params["end_date"], str(end))
            more = "page" not in params
            records = (
                [result("this", "1.000001"), result("away", "500")]
                if more
                else [result("this", "0.02")]
            )
            return {
                "scope": "self",
                "data": [{"date": str(start), "results": records}],
                "has_more": more,
                "next_page": "opaque" if more else None,
            }

        with (
            patch.object(
                billing, "atlas_keys", return_value={"apikey-thisprivate1234"}
            ),
            patch.object(billing, "atlas_page", side_effect=page),
        ):
            (totals,) = billing.atlas_charges(start, end).values()
        self.assertEqual(totals, {(str(start), "sample", "USD"): Decimal("1.020001")})

    def test_bailian_matches_public_key_id_and_adds_payable_meter_lines(self):
        start = dt.date(2026, 1, 1)

        def item(key, amount):
            return {
                "InstanceID": key + ";ws;qwen;input_token;;0",
                "BillingDate": str(start),
                "Currency": "CNY",
                "PretaxAmount": amount,
                "PretaxGrossAmount": 70,
            }

        pages = [
            {
                "Items": [item("selected", 1.03), item("outside", 10)],
                "NextToken": "next",
            },
            {"Items": [item("selected", -0.01)]},
        ]

        def request(req):
            params = req.get_query_params()
            self.assertEqual(params["BillingDate"], str(start))
            if len(pages) == 1:
                self.assertEqual(params["NextToken"], "next")
            return json.dumps({"Success": True, "Data": pages.pop(0)}).encode()

        with (
            patch.dict(
                "os.environ",
                TRUPIC_BAILIAN_BILLING_ACCESS_KEY_ID="id",
                TRUPIC_BAILIAN_BILLING_ACCESS_KEY_SECRET="fixture",
                TRUPIC_BAILIAN_BILLING_KEY_IDS="selected",
            ),
            patch(
                "aliyunsdkcore.client.AcsClient.do_action_with_exception",
                side_effect=request,
            ),
        ):
            totals = billing.bailian_charges(start, start + dt.timedelta(days=1))
        self.assertEqual(
            totals, {"selected": {(str(start), "qwen", "CNY"): Decimal("1.02")}}
        )

    def test_refresh_is_atomic_and_does_not_count_overlapping_manual_totals(self):
        platform, day = "atlas", studio.now()[:10]
        name = studio.ident()

        def refresh(rows=None, failure=None):
            with studio.db(True) as c:
                c.execute(
                    "DELETE FROM provider_bill_sync WHERE platform=?", (platform,)
                )
            with patch.object(
                billing,
                "atlas_charges",
                return_value={"test-ref": rows},
                side_effect=failure,
            ):
                billing.sync_provider(platform)

        def ledger():
            with studio.db() as c:
                return [
                    tuple(r)
                    for r in c.execute(
                        "SELECT currency,amount,origin FROM model_bill_ledger WHERE model=? ORDER BY currency",
                        (name,),
                    )
                ]

        with studio.db(True) as c:
            for currency in ("CNY", "USD"):
                c.execute(
                    "INSERT INTO provider_bill VALUES(?,?,?,?,?,?,?,?)",
                    (
                        day,
                        platform,
                        name,
                        "text",
                        currency,
                        90,
                        "fixture",
                        studio.now(),
                    ),
                )
        refresh({(day, name, "USD"): Decimal("0.000012")})
        with patch.object(
            billing, "atlas_charges", side_effect=AssertionError
        ) as fetch:
            billing.sync_provider(platform)
            fetch.assert_not_called()
        refresh({(day, name, "USD"): Decimal("0.000010")})
        refresh(failure=billing.BillingError("后续页读取失败"))
        self.assertEqual(ledger(), [("CNY", 90, "manual"), ("USD", 10, "api")])
        refresh({(day, name, "USD"): Decimal(0)})
        self.assertEqual(ledger(), [("CNY", 90, "manual"), ("USD", 0, "api")])
        with studio.db(True) as c:
            c.execute("DELETE FROM synced_model_bill WHERE key_ref='test-ref'")
            c.execute("DELETE FROM provider_bill WHERE model=?", (name,))
            c.execute("DELETE FROM provider_bill_sync WHERE platform=?", (platform,))
