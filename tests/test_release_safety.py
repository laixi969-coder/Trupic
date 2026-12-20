"""Isolated functional checks for maintenance, billing and data minimization."""

import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from test_workflows import studio, post
from server import commerce, model, store, daily_assistant, sealing
from scripts import backup_db


class ReleaseSafetyTests(unittest.TestCase):
    def test_cleanup_keeps_old_active_guests_and_immutable_ledger(self):
        for eligible in (True, False):
            client = studio.app.test_client()
            with patch.object(store, "trial_allowed", return_value=eligible):
                tenant = client.get("/api/state").json["workspace"]
                cid = post(client, "agent/conversations").json["id"]
                res = post(client, f"agent/conversations/{cid}/messages",
                           text="这菜打过药吗？", requestKey=store.ident())
                self.assertEqual(res.status_code, 200)
                with store.db(True) as c:
                    c.execute("UPDATE merchant SET created=? WHERE id=?", ("2020-01-01", tenant))
                    before = c.execute("SELECT count(*) FROM ledger WHERE tenant=?", (tenant,)).fetchone()[0]
                self.assertEqual(bool(before), eligible)
                for _ in range(2):
                    backup_db.prune_stale_records(store.DATA / "studio.sqlite3", store.DATA, 30)
                self.assertEqual(client.get("/api/state").json["workspace"], tenant)
                with store.db() as c:
                    self.assertEqual(c.execute("SELECT count(*) FROM ledger WHERE tenant=?", (tenant,)).fetchone()[0], before)
                    self.assertTrue(c.execute("SELECT 1 FROM agent_message WHERE conversation=?", (cid,)).fetchone())

    def test_pages_preserve_scope_and_bulk_count(self):
        client = studio.app.test_client()
        tenant = client.get("/api/state").json["workspace"]
        with store.db(True) as c:
            for n in range(101):
                k, name = store.ident(), f"门店 {n}"
                c.execute("INSERT INTO asset VALUES(?,?,?,?,?)",(k, tenant, name,"{}",store.now()))
                c.execute("INSERT INTO work VALUES(?,?,?,?,?)",(k, tenant, "copy",1,store.now()))
                spec = dict(plan=dict(method="demo", original=name), asset=None, ratio="1:1")
                c.execute("INSERT INTO version VALUES(?,?,?,?,?,?)",
                          (k,1,json.dumps(spec), json.dumps(dict(title=name,body="示例",cta="")), "[]",store.now()))
        first = client.get("/api/state").json
        last = client.get("/api/state?collections=1&worksOffset=100&assetsOffset=100").json
        for key in ("assets","works"):
            self.assertEqual(first[key+"Total"],101)
            self.assertEqual(len({r["id"] for r in first[key]+last[key]}),101)
        self.assertEqual(post(client,"works/trash",all=True,expectedTotal=100).status_code,400)
        hide = post(client,"works/trash",all=True,expectedTotal=101).json
        self.assertEqual(hide["count"],101)
        self.assertEqual(post(client,"works/trash/"+hide["batch"]+"/undo").json["count"],101)

    def test_no_unreviewed_screenshot_leaves_workspace(self):
        import io
        from PIL import Image
        client = studio.app.test_client()
        buf = io.BytesIO()
        Image.new("RGB",(210,180),"white").save(buf,"PNG")
        buf.seek(0)
        up = client.post("/api/assets",data={"image":(buf,"demo.png"),"authorized":"true"})
        with patch("server.model.routed_chat") as outbound:
            res = post(client,"agent/consult/screenshot",asset=up.json["id"])
            self.assertEqual(res.status_code,400)
            outbound.assert_not_called()
        self.assertEqual(daily_assistant.private_note("联系 13812345678 a@b.cn"), "联系 [已隐藏] [已隐藏]")

    def test_background_reservation_has_merchant(self):
        import threading
        client = studio.app.test_client()
        tenant = client.get("/api/state").json["workspace"]
        profile = {"industry":"测试门店"+store.ident(),"businessRole":"staff_sales"}
        with store.db(True) as c:
            c.execute("UPDATE merchant SET profile=? WHERE id=?", (json.dumps(profile), tenant))
        done = threading.Event()
        def provider(*args, **kwargs):
            try:
                model.reserve_provider_call("text")
                return {}, "fixture"
            finally:
                done.set()
        with patch.dict(os.environ, {"TRUPIC_TENANT_DAILY_BUDGET_CNY":"1","TRUPIC_TEXT_RESERVE_CNY":"1"}), \
             patch.object(model,"route",return_value={"url":"fixture","model":"fixture"}), \
             patch.object(model,"ask",side_effect=provider):
            daily_assistant.schedule_industry_assets(tenant,profile)
            self.assertTrue(done.wait(5))
            with store.db() as c:
                self.assertEqual(c.execute("SELECT amount FROM tenant_model_reserve WHERE tenant=?",(tenant,)).fetchone()[0],1000000)

    def order(self, c, tenant, cycle="month"):
        oid = store.ident()
        offer = dict(name="测试订阅", cycle=cycle, credits=10, bonus=2, carry_cap=3)
        c.execute("INSERT INTO purchase(id,tenant,request_key,offer,snapshot,cents,created) VALUES(?,?,?,?,?,?,?)",
                  (oid,tenant,store.ident(),"fixture",json.dumps(offer),100,store.now()))
        return oid

    def test_refund_reflows_only_contiguous_future_periods_once(self):
        tenant = studio.app.test_client().get("/api/state").json["workspace"]
        with store.db(True) as c:
            orders = []
            for cycle in ("month","year","month"):
                oid = self.order(c,tenant,cycle)
                orders.append(oid)
                commerce.fulfill(c,c.execute("SELECT * FROM purchase WHERE id=?", (oid,)).fetchone(),oid)
            for n in (1,0,0):
                oid = orders[n]
                commerce.refund(c, c.execute("SELECT * FROM purchase WHERE id=?", (oid,)).fetchone(),oid)
            term = commerce.subscription(c,tenant)
            self.assertEqual(term["order_id"], orders[-1])
            lots = c.execute("SELECT ref,expires FROM credit_lot WHERE tenant=? AND ref LIKE ?",
                             (tenant,orders[-1]+":%")).fetchall()
            self.assertEqual(len(lots),2)
            self.assertTrue(all(lot["expires"]==term["ends"] for lot in lots))

    def test_payment_probe_unreachable_wrong_amount_then_duplicate_delivery(self):
        from server import payment_sync
        client = studio.app.test_client()
        tenant = client.get("/api/state").json["workspace"]
        with store.db(True) as c:
            oid = self.order(c,tenant)
        def due():
            with store.db(True) as c:
                c.execute("UPDATE payment_check SET due=0 WHERE order_id=?", (oid,))
        event = dict(status="paid", currency="CNY", order=oid, cents=100, receipt=oid)
        with patch.object(payment_sync,"enabled",return_value=True), patch.object(payment_sync,"fetch",
                side_effect=[TimeoutError(),dict(event,cents=101),event,event]) as fetch:
            self.assertEqual(post(client,"orders/"+oid+"/check").status_code,200)
            for count in range(4):
                due()
                self.assertTrue(payment_sync.reconcile_one(commerce.apply_payment))
                self.assertEqual(fetch.call_args.args[0],oid)
                with store.db() as c:
                    check = c.execute("SELECT * FROM payment_check WHERE order_id=?", (oid,)).fetchone()
                    self.assertEqual(bool(check["issue"]),count<2)
                    self.assertEqual(c.execute("SELECT count(*) FROM credit_lot WHERE ref LIKE ?",(oid+":%",)).fetchone()[0],0 if count<2 else 2)
        with store.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM payment_check_log WHERE order_id=?", (oid,)).fetchone()[0],4)

    def test_production_requires_key_and_store_restores_with_isolated_secrets(self):
        from scripts import store_snapshot
        from cryptography.fernet import Fernet
        import subprocess, sys
        with patch.dict(os.environ, {"TRUPIC_ENV":"production","TRUPIC_SECRET_KEY":""}):
            with self.assertRaises(ValueError):
                sealing.seal("placeholder")
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
                "TRUPIC_SECRET_KEY":Fernet.generate_key().decode(),
                "TRUPIC_BACKUP_KEY":Fernet.generate_key().decode(),"TRUPIC_ENV":"production"}):
            data = Path(temp)/"data"
            env = dict(os.environ,TRUPIC_DATA=str(data))
            subprocess.run([sys.executable,"-c",
                "from server import app,model; app.app.test_client().get('/api/state'); model.save_settings({'key':'placeholder'})"],
                env=env,check=True)
            self.assertNotIn("placeholder",(data/"integrations.json").read_text())
            media = data/"example"/"fonts"/"sample.ttf"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"synthetic")
            snap = store_snapshot.backup(data,Path(temp)/"copies")
            recovered = Path(temp)/"restored"
            counts = store_snapshot.restore(snap,recovered)
            self.assertGreaterEqual(counts["merchant"],1)
            self.assertEqual((recovered/media.relative_to(data)).read_bytes(),b"synthetic")
            self.assertEqual(sealing.unseal(json.loads((recovered/"integrations.json").read_text())["key"]), "placeholder")
            rotated = Fernet.generate_key().decode()
            subprocess.run([sys.executable,"-m","server.sealing",str(recovered)],check=True,
                env=dict(env,TRUPIC_SECRET_KEY_PREVIOUS=env["TRUPIC_SECRET_KEY"],TRUPIC_SECRET_KEY=rotated))
            with patch.dict(os.environ,{"TRUPIC_SECRET_KEY":rotated,"TRUPIC_SECRET_KEY_PREVIOUS":""}):
                self.assertEqual(sealing.unseal(json.loads((recovered/"integrations.json").read_text())["key"]), "placeholder")
            with self.assertRaises(ValueError):
                store_snapshot.restore(snap,data)
            (snap/"files"/media.relative_to(data)).write_bytes(b"damaged")
            with self.assertRaises(RuntimeError):
                store_snapshot.restore(snap,Path(temp)/"broken")
            self.assertFalse((Path(temp)/"broken").exists())

    def test_refund_first_late_payment_and_replay_do_not_grant(self):
        import hmac, time
        client = studio.app.test_client()
        tenant = client.get("/api/state").json["workspace"]
        with store.db(True) as c:
            oid = self.order(c,tenant)
        with patch.dict(os.environ, {"TRUPIC_PAYMENT_SECRET":"test-bridge"}):
            for status in ("refunded","paid","refunded"):
                body = json.dumps(dict(order=oid,status=status,currency="CNY",cents=100,receipt=oid)).encode()
                stamp = str(int(time.time()))
                sign = hmac.digest(b"test-bridge",stamp.encode()+b"."+body,"sha256").hex()
                response = client.post("/api/payments/webhook",data=body,content_type="application/json",
                    headers={"X-Payment-Timestamp":stamp,"X-Payment-Signature":sign})
                self.assertEqual(response.status_code,200)
                with store.db() as c:
                    self.assertEqual(c.execute("SELECT state FROM purchase WHERE id=?",(oid,)).fetchone()[0],"refunded")
                    self.assertFalse(c.execute("SELECT 1 FROM credit_lot WHERE ref LIKE ?",(oid+":%",)).fetchone())
                    self.assertFalse(commerce.subscription(c,tenant))

    def test_bridge_checks_order_and_signed_reply(self):
        from server import payment_sync
        import hmac, time
        stamp = str(int(time.time()))
        raw = b'{"order":"test-order","status":"pending","cents":100,"currency":"CNY"}'
        headers = {"X-Payment-Timestamp":stamp,"X-Payment-Signature":hmac.digest(
            b"test-bridge",stamp.encode()+b"."+raw,"sha256").hex()}
        with patch.dict(os.environ,{"TRUPIC_PAYMENT_SECRET":"test-bridge",
               "TRUPIC_PAYMENT_STATUS_URL":"https://bridge.example.invalid/status"}), \
             patch("server.payment_sync.http.client.HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = raw
            response.getheader.side_effect = headers.get
            self.assertEqual(payment_sync.fetch("test-order")["cents"],100)
            self.assertEqual(connect.return_value.request.call_args.args,("GET","/status/test-order"))
            with self.assertRaises(ValueError):
                payment_sync.fetch("other-order")
            response.read.return_value = raw.replace(b"100",b"200")
            with self.assertRaises(ValueError):
                payment_sync.fetch("test-order")

    def test_rejected_calls_do_not_repeat_budget_alerts_or_reserve_funds(self):
        tenant = store.ident()
        token = store.model_tenant.set(tenant)
        try:
            with patch.dict(os.environ,{"TRUPIC_TENANT_DAILY_BUDGET_CNY":"1","TRUPIC_TEXT_RESERVE_CNY":"2"}), \
                    patch("server.costs._dispatch_alert_webhook") as notify:
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError,"额度"):
                        model.reserve_provider_call("text")
                notify.assert_called_once()
                with store.db() as c:
                    self.assertFalse(c.execute("SELECT 1 FROM tenant_model_reserve WHERE tenant=?",(tenant,)).fetchone())
        finally:
            store.model_tenant.reset(token)

    def test_system_and_merchant_attempts_have_separate_costs_with_global_cap(self):
        from server import costs
        day = "2099-02-01"
        with patch.dict(os.environ, {"TRUPIC_DAILY_BUDGET_CNY":"10","TRUPIC_TEXT_RESERVE_CNY":"0.5"}), \
                patch.object(costs,"now",return_value=day+"T00:00:00+00:00"), store.db(True) as c:
            for tenant in (None,"one","one","two"):
                costs.reserve(c, day, "text", tenant=tenant)
            report = costs.overview(c)
            self.assertEqual(report["reserved"],2)
            self.assertEqual({r["tenant"]:r["reserved"] for r in report["allocations"]},
                             {"":"0.5","one":"1","two":"0.5"})
