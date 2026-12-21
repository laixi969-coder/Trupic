"""Acceptance coverage for billing, isolation, authenticity, revisions and rule rollout."""

import datetime as dt
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from unittest.mock import patch

from pathlib import Path

from PIL import Image

workspace = tempfile.TemporaryDirectory()
os.environ["TRUPIC_DATA"] = workspace.name
from server.store import DATA

if str(DATA) != os.path.realpath(workspace.name):
    raise RuntimeError("Workflow tests require an isolated temporary database.")

from server import app as studio
from server.creative import generate_copy, prepare


def post(client, path, **data):
    return client.post("/api/" + path, json=data)


def submit_revision(client, path, **data):
    quote = post(client, path.removesuffix("/revise")+"/revision-quote", **data)
    assert quote.status_code == 200, quote.json
    return post(client, path, **data, quote=quote.json["quote"], confirmed=True, confirmedCost=quote.json["cost"])


def with_text_model(test):
    """Supply a deterministic text provider to tests of billing, rendering and revisions."""
    def answer(prompt, inputs, *args):
        if "writingBrief" in inputs:
            title = "换个角度和你再见面" if "上一稿" in prompt else "留一段好时光等你来"
            cta = "问问详情。"
            if inputs["plan"]["profile"].get("product") == "台球桌":
                cta = "站在台球桌边，你想从哪边开球？"
            return dict(title=title, body="把今天的这一刻留给你。", cta=cta), "fixture-writer"
        if "draft" in inputs:
            review = dict(ok=True, headlineOk=True, closingOk=True, shareTo="周末一起出门的朋友", reply="还是老地方见？")
            if "台球桌" in inputs.get("source", "") and "从哪边开球" in inputs["draft"].get("cta", ""):
                review.update(hookFact="台球桌", hookLine="从哪边开球")
            return review, "fixture-writer"
        return {}, "fixture-writer"

    @wraps(test)
    def run(*args, **kwargs):
        with patch("server.model.engine_name", return_value="fixture-writer"), patch("server.model.ask", side_effect=answer):
            return test(*args, **kwargs)
    return run


def submit_with_copy(client, path, **data):
    """Select a deterministic fixture when testing the downstream rendering pipeline."""
    from server.copy_choices import proposal_specs

    token = data.get("quote")
    if token and "copyChoice" not in data:
        q = studio.quotes.loads(token)
        spec = next((s for s in proposal_specs(q) if s["kind"] == "poster"), None)
        if spec:
            base = studio.draft_copy(spec["plan"])
            if q.get("bundle"):
                base.update(spec.get("replacement", {}))
            else:
                base.update({k:v for k,v in spec.get("replacement", {}).items() if v})
                base["body"] = base["body"] or "一起看看今天的新发现。"
            base["engine"] = "fixture-writer"
            import hashlib
            data["copyChoice"] = studio.quotes.dumps(
                {"quoteId": hashlib.sha256(token.encode()).hexdigest(), "draft": base},
                salt="trupic-copy-choice",
            )
    return post(client, path, **data)


class WorkflowTests(unittest.TestCase):
    def test_moment_reference_edit_passes_the_photo_and_reuses_the_scene(self):
        import base64
        from pathlib import Path
        from server.background import generate_scene
        selected = dict(provider="custom", url="https://images.example/v1/images/generations",
                        model="gpt-image-2", key="")
        plan = dict(subject="水杯", goal="日常分享", angle="喝水提醒", shot="杯盖",
                    moment={"headline": "收到，请回「吨」。"}, design={"photoLayout": "reply", "scene": "实拍"},
                    output={"width": 1080, "height": 1920})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (300, 650), "green").save(root / "original.png")
            rendered = io.BytesIO()
            Image.new("RGB", (400, 640), "cyan").save(rendered, format="PNG")
            response = json.dumps({"data": [{"b64_json": base64.b64encode(rendered.getvalue()).decode()}]})
            with patch("server.region_edit.urllib.request.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(response.encode())
                args = selected, root / "works" / "1", plan, root / "subject.png", "poster"
                first = generate_scene(*args, fresh=True, strict=False)
                self.assertEqual(first[1], selected["model"])
                self.assertTrue(first[0].is_file())
                self.assertEqual(generate_scene(*args, fresh=False, strict=False), first)
                opener.return_value.open.assert_called_once()
                req = opener.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url, "https://images.example/v1/images/edits")
                self.assertIn(plan["moment"]["headline"].encode(), req.data)
                self.assertIn(b"\x89PNG", req.data)
                self.assertIn(b"1008x1792", req.data)

    def test_matte_fringe_and_measured_text_do_not_imply_clipping(self):
        from pathlib import Path
        from server.product_bundle import qualified_cutout
        from server.visual_review import measured_separation
        from PIL import ImageDraw
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "subject.png"
            photo = Image.new("RGBA", (300, 300))
            pen = ImageDraw.Draw(photo)
            pen.rectangle((30, 60, 298, 230), fill=(30, 30, 30, 255))
            info = dict(path=path, risk=False, file=path.name)
            for alpha, intact in ((124, True), (255, False)):
                pen.line((299, 90, 299, 120), fill=(30, 30, 30, alpha))
                photo.save(path)
                self.assertEqual(qualified_cutout(info, True), intact)
        frame = dict(subjectBounds=(30, 125, 260, 270), size=(300, 300))
        for box, separate in (((15, 12, 220, 80), True), ((15, 12, 220, 160), False),
                              ((-8, 12, 220, 80), False)):
            self.assertEqual(measured_separation({**frame, "text": [(box, None, 20, "标题")]}), separate)

    def test_phone_mpo_jpeg_uses_primary_image(self):
        image = Image.new("RGB", (250, 260), "red")
        upload = io.BytesIO()
        image.save(upload, format="MPO", save_all=True,
                   append_images=[Image.new("RGB", image.size, "blue")])
        upload.seek(0)
        from pathlib import Path
        from server.media import inspect_upload
        with tempfile.TemporaryDirectory() as folder:
            inspect_upload(upload, Path(folder))
            with Image.open(Path(folder) / "original.png") as primary:
                self.assertEqual(primary.size, image.size)
                self.assertGreater(primary.getpixel((100, 100))[0], 250)

    def setUp(self):
        self.c = studio.app.test_client()
        self.c.get("/api/state")

    def state(self):
        return self.c.get("/api/state").json

    def plan(self, kind="poster"):
        req = dict(brief="请帮我宣传台球室，邀请朋友下班来组局。", kind=kind)
        quote = post(self.c, "preview", **req).json
        return {
            **req,
            "quote": quote["quote"],
            "confirmed": True,
            "confirmedCost": quote["cost"],
            "requestKey": uuid.uuid4().hex,
        }

    def finish(self, job):
        for _ in range(360):
            s = self.c.get("/api/jobs/" + job).json
            if s["state"] in ("complete", "failed"):
                return s
            time.sleep(0.1)
        self.fail("Generation did not finish")

    def admin(self):
        self.assertEqual(
            post(self.c, "admin/login", password=studio.ADMIN).status_code, 200
        )

    def bundle_plan(self, cutout=False):
        with Image.open("server/scenes/matcha.webp") as source:
            photo = source.convert("RGBA").resize((500, 500))
        if cutout:
            canvas = Image.new("RGBA", (700, 700))
            canvas.paste(photo, (100, 100))
            photo = canvas
        stream = io.BytesIO()
        photo.save(stream, format="PNG")
        stream.seek(0)
        with patch.dict(os.environ, {"TRUPIC_CUTOUT": "/missing"}):
            asset = self.c.post("/api/assets", data={"image": (stream, "product.png")}).json
        response = post(self.c, "bundles/preview", title="抹茶饮品", benefits="抹茶与牛奶搭配", asset=asset["id"], assetConfirmed=True, ratio="square", resolution=720)
        self.assertEqual(response.status_code, 200, response.json)
        q = response.json
        return q, dict(quote=q["quote"], confirmed=True, confirmedCost=q["cost"], requestKey=uuid.uuid4().hex)

    def test_auto_creation_original_photo_and_actionable_cutout_review(self):
        photo = io.BytesIO()
        Image.new("RGB", (400, 400), "green").save(photo, format="PNG")
        photo.seek(0)
        with patch.dict(os.environ, {"TRUPIC_CUTOUT": "/missing"}):
            asset = self.c.post("/api/assets", data={"image": (photo, "firstLook.png")}).json
        with studio.db(True) as c:
            info = json.loads(c.execute("SELECT info FROM asset WHERE id=?", (asset["id"],)).fetchone()[0])
            info.update(action="主体抠图", suppliedTransparency=False, risk=False)
            c.execute("UPDATE asset SET info=? WHERE id=?", (json.dumps(info), asset["id"]))
        for mode in ("image", "video"):
            with self.subTest(mode=mode):
                payload = dict(brief="电影：猫和老鼠 电影票 9.9元", asset=asset["id"], assetConfirmed=False,
                               deliveryMode=mode, ratio="portrait", imageCount=1, duration=15)
                blocked = post(self.c, "creations/plan", **payload, assetMode="processed")
                self.assertEqual(blocked.status_code, 200, blocked.json)
                self.assertFalse(blocked.json["ready"])
                self.assertEqual(blocked.json["action"], "review-asset")
                self.assertTrue(blocked.json["allowOriginal"])
                ready = post(self.c, "creations/plan", **payload, assetMode="original")
                self.assertEqual(ready.status_code, 200, ready.json)
                self.assertTrue(ready.json["ready"], ready.json)
                with patch.object(studio.pool, "submit"):
                    self.assertEqual(ready.json["requiresCopyChoice"], mode == "image")
                    if mode == "image":
                        rejected = post(self.c, "creations", quote=ready.json["quote"], confirmedCost=ready.json["cost"], requestKey="no-choice")
                        self.assertEqual(rejected.status_code, 400)
                    result = submit_with_copy(self.c, "creations", quote=ready.json["quote"], confirmedCost=ready.json["cost"],
                                  requestKey=uuid.uuid4().hex)
                self.assertEqual(result.status_code, 200, result.json)
                with studio.db() as c:
                    specs = [json.loads(c.execute("SELECT spec FROM job WHERE id=?", (item["job"],)).fetchone()[0])
                             for item in result.json["items"]]
                self.assertTrue(all(spec["assetMode"] == "original" for spec in specs))
                self.assertIn("video" if mode == "video" else "poster", [spec["kind"] for spec in specs])
                region = dict(x=.1, y=.1, w=.5, h=.5)
                blocked = post(self.c, "creations/plan", **payload, assetMode="original", identityRegion=region)
                self.assertEqual(blocked.json["action"], "review-asset")
                self.assertNotIn("allowOriginal", blocked.json)
                confirmed = post(self.c, "creations/plan", **{**payload, "assetConfirmed":True}, assetMode="processed")
                self.assertTrue(confirmed.json["ready"], confirmed.json)

    @with_text_model
    def test_v3_signed_specs_balance_reservations_and_trash(self):
        self.admin()
        self.assertEqual(post(self.c,"profile",industryTags=["台球","休闲"],name="").status_code,200)
        q = post(self.c,"creations/plan",brief="宣传周末台球组局",promotedItem="双人台球",deliveryMode="image",imageCount=2,ratio="square").json
        self.assertEqual([i["kind"] for i in q["deliveries"]],["copy","poster","poster"])
        rates=self.c.get("/api/admin/pricing").json
        try:
            post(self.c,"admin/pricing",**{**rates,"poster":9})
            with patch.object(studio.pool,"submit"):
                run=submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=8,requestKey="v3").json
                self.assertEqual(self.state()["credits"],112)
                for i in run["items"]:
                    studio.produce(i["job"])
            self.assertEqual(self.state()["credits"],112)
            works=self.state()["works"]
            poster=next(w for w in works if w["kind"]=="poster")
            path="works/"+poster["id"]
            v=self.c.get("/api/"+path).json["versions"][0]
            self.assertEqual(v["plan"]["industryTags"],["台球","休闲"])
            self.assertEqual(v["plan"]["promotedItem"],"双人台球")
            self.assertEqual(v["plan"]["output"]["width"],v["plan"]["output"]["height"])
            self.assertEqual(post(self.c,path+"/revise",requestKey="no-quote").status_code,400)
            quote=post(self.c,path+"/revision-quote",action="ratio",ratio="landscape").json
            with patch.object(studio.pool,"submit"):
                j=post(self.c,path+"/revise",quote=quote["quote"],confirmedCost=quote["cost"],confirmed=True,requestKey="resize").json
                studio.produce(j["id"])
            self.assertNotEqual(j["work"],poster["id"])
            self.assertEqual(self.c.get("/api/jobs/"+j["id"]).json["state"],"complete")
            self.assertEqual(self.c.get("/api/"+path).json["current"],1)
            other=studio.app.test_client()
            self.assertEqual(post(other,"works/trash",ids=[poster["id"]]).status_code,404)
            batch=post(self.c,"works/trash",ids=[poster["id"]]).json["batch"]
            self.assertEqual(self.c.get("/api/"+path).status_code,404)
            group=self.c.get("/api/creations/"+run["id"]).json
            self.assertNotIn(poster["id"],[i["work"] for i in group["items"]])
            self.assertEqual(post(other,"works/trash/"+batch+"/undo").json["count"],0)
            self.assertEqual(post(self.c,"works/trash/"+batch+"/undo").json["count"],1)
            self.assertEqual(self.c.get("/api/"+path).status_code,200)
        finally:
            post(self.c,"admin/pricing",**{**rates,"version":self.c.get("/api/admin/pricing").json["version"]})

    def test_trial_credits_are_capped_per_network_and_loopback_is_not_pooled(self):
        from server import store

        def opened(headers=None):
            client = studio.app.test_client()
            state = client.get("/api/state", headers=headers or {}).json
            return client, state["credits"], state["trialNote"]

        with patch.dict(os.environ, {"TRUPIC_TRUST_PROXY": "1"}), patch.object(store, "TRIAL_LIMIT", 2):
            net = {"X-Forwarded-For": "203.0.113.9"}
            first = [opened(net) for _ in range(3)]
            self.assertEqual([c for _, c, _ in first], [120, 120, 0])
            self.assertEqual([bool(n) for _, _, n in first], [False, False, True])
            # Another network, and an unforwarded same-host proxy, keep their own quota.
            self.assertEqual(opened({"X-Forwarded-For": "203.0.113.10"})[1], 120)
            self.assertEqual(opened()[1], 120)
            # Registering a withheld workspace does not bypass the cap.
            blocked, _, _ = first[2]
            who = uuid.uuid4().hex
            self.assertEqual(blocked.post("/api/account/register", json=dict(login=who, password="fixture-account"), headers=net).status_code, 200)
            self.assertEqual(blocked.get("/api/state", headers=net).json["credits"], 0)
            with studio.db(True) as c:
                c.execute("UPDATE trial_grant SET created='2000-01-01T00:00:00'")
            self.assertEqual(opened(net)[1], 120)
            # A withheld account receives its trial at the next sign-in once the quota recovers.
            sign_in = dict(login=who, password="fixture-account")
            post(blocked, "account/logout")
            blocked.post("/api/account/login", json=sign_in, headers=net)
            self.assertEqual(blocked.get("/api/state", headers=net).json["credits"], 120)
            post(blocked, "account/logout")
            blocked.post("/api/account/login", json=sign_in, headers=net)
            self.assertEqual(blocked.get("/api/state", headers=net).json["credits"], 120)

    def test_restart_preserves_deferred_trials_and_spent_legacy_balances(self):
        from server import store, wallet

        net = {"REMOTE_ADDR": "192.0.2.36"}
        devices = [studio.app.test_client() for _ in range(3)]
        with patch.object(store, "TRIAL_LIMIT", 1):
            states = [device.get("/api/state", environ_overrides=net).json for device in devices]
            self.assertEqual([s["credits"] for s in states], [120, 0, 0])
            waiting = [s["workspace"] for s in states[1:]]
            spent = studio.ident()
            with studio.db(True) as c:
                # One waiting guest has already been through startup on the old release.
                c.execute("INSERT INTO credit_lot(tenant,source,ref,remaining) VALUES(?,'历史余额','opening',0)",
                          (waiting[0],))
                # A pre-lot merchant spent the entire original trial before upgrading.
                c.execute("INSERT INTO merchant(id,profile,credits,created) VALUES(?,'{}',0,?)", (spent, studio.now()))
                c.executemany("INSERT INTO ledger(tenant,delta,note,created) VALUES(?,?,?,?)", [
                    (spent, 120, "开通工作室体验积分", studio.now()), (spent, -120, "已完成作品", studio.now())])

            for _ in range(2):
                with studio.db() as c:
                    wallet.initialize(c)
            for device in devices[1:]:
                state = device.get("/api/state", environ_overrides=net).json
                self.assertTrue(state["trialNote"])
                self.assertEqual(state["credits"], 0)
            with studio.db(True) as c:
                self.assertTrue(store.grant_trial(c, spent, "127.0.0.1"))
                self.assertEqual(c.execute("SELECT credits FROM merchant WHERE id=?", (spent,)).fetchone()[0], 0)
                self.assertEqual(c.execute("SELECT ref FROM credit_lot WHERE tenant=?", (spent,)).fetchone()[0], "opening")
            for device in devices[1:]:
                with studio.db(True) as c:
                    c.execute("UPDATE trial_grant SET created='2000-01-01' WHERE source=?", (net["REMOTE_ADDR"],))
                for _ in range(2):
                    state = device.get("/api/state", environ_overrides=net).json
                    self.assertEqual((state["credits"], state["trialNote"]), (120, ""))

    @with_text_model
    def test_v3_signed_payments_and_invite_milestones(self):
        import hashlib,hmac
        self.admin()
        who=uuid.uuid4().hex
        post(self.c,"account/register",login=who,password="fixture-account")
        rules=self.c.get("/api/admin/growth").json["rules"]
        post(self.c,"admin/growth",**{**rules,"action":"rules","paidOwner":7,"generateGuest":3})
        code=self.c.get("/api/promotion").json["codes"]["merchant"]
        guest=studio.app.test_client()
        login=uuid.uuid4().hex
        post(guest,"account/register",login=login,password="fixture-account",invite=code)
        for name in (who,login):
            post(self.c,"admin/growth",action="verify",login=name,identity=name)
        q=post(guest,"creations/plan",brief="周末台球组局",deliveryMode="image",ratio="square").json
        with patch.object(studio.pool,"submit"):
            run=submit_with_copy(guest,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey="first").json
            for item in run["items"]:
                studio.produce(item["job"])
        self.assertEqual(guest.get("/api/state").json["credits"],119)
        offer=post(self.c,"admin/offers",cycle="year",name="测试年费",cents=1000,credits=50,bonus=5).json[0]
        with patch.dict(os.environ,{"TRUPIC_CHECKOUT_URL":"https://checkout.invalid","TRUPIC_PAYMENT_SECRET":"test-key"}):
            oid=post(guest,"orders",offer=offer["id"],cents=1000,credits=50,bonus=5,requestKey="order1").json["id"]
            data=json.dumps(dict(order=oid,status="paid",currency="CNY",cents=1000,receipt=uuid.uuid4().hex)).encode()
            stamp=str(int(time.time()))
            sig=hmac.new(b"test-key",stamp.encode()+b"."+data,hashlib.sha256).hexdigest()
            self.assertEqual(guest.post("/api/payments/webhook",data=data,content_type="application/json").status_code,403)
            for _ in range(3):
                self.assertEqual(guest.post("/api/payments/webhook",data=data,content_type="application/json",headers={"X-Payment-Timestamp":stamp,"X-Payment-Signature":sig}).status_code,200)
        self.assertEqual(guest.get("/api/state").json["credits"],174)
        self.assertEqual(self.state()["credits"],127)
        self.assertEqual(guest.get("/api/state").json["videoDurations"],[15,30,45])
        self.assertEqual(post(self.c,"creations/plan",brief="周末组局",deliveryMode="video",ratio="square",duration=45).status_code,400)
        post(self.c,"admin/growth",action="rules",**rules)

    def test_v3_channel_coupon_refund_and_staff_isolation(self):
        from server import commerce, coupons, growth
        self.admin()
        login=uuid.uuid4().hex
        agent=studio.app.test_client()
        post(agent,"account/register",login=login,password="channel-fixture")
        post(self.c,"admin/growth",action="agent",login=login,role="区县代理")
        rule=self.c.get("/api/admin/growth").json["rules"]
        post(self.c,"admin/growth",action="rules",**{**rule,"firstBps":1000})
        promo=agent.get("/api/promotion").json
        code=promo["codes"]["agent"]
        with agent.get("/api/promotion/"+code+"/qr") as qr:
            self.assertEqual(qr.mimetype,"image/png")
        guest=studio.app.test_client()
        guest_login=uuid.uuid4().hex
        post(guest,"account/register",login=guest_login,password="guest-fixture",invite=code)
        self.assertEqual(agent.get("/api/promotion").json["clients"][0]["login"],guest_login)
        self.assertEqual(agent.get("/api/admin/merchants").status_code,403)
        self.assertEqual(self.c.get("/api/promotion").json["clients"],[])
        offer=post(self.c,"admin/offers",name="测试套餐",cycle="month",cents=1000,credits=10,bonus=2).json[0]
        coupon=post(self.c,"admin/coupons",offer=offer["id"],discount=120,threshold=500,quantity=1,per_user=1,
                    starts=studio.now()[:10],ends=studio.now()[:10],agent=login).json[0]["code"]
        self.assertEqual(post(agent,"orders/price",offer=offer["id"],coupon=coupon).status_code,400)
        self.assertEqual(post(guest,"orders/price",offer=offer["id"],coupon=coupon).json["cents"],880)
        with patch.dict(os.environ,{"TRUPIC_CHECKOUT_URL":"https://pay.invalid","TRUPIC_PAYMENT_SECRET":"test"}):
            oid=post(guest,"orders",offer=offer["id"],credits=10,bonus=2,cents=880,coupon=coupon,requestKey="first").json["id"]
            self.assertEqual(post(guest,"orders/price",offer=offer["id"],coupon=coupon).status_code,400)
        with studio.db(True) as c:
            row=c.execute("SELECT * FROM purchase WHERE id=?",(oid,)).fetchone()
            commerce.fulfill(c,row,"receipt-"+oid)
        sale=agent.get("/api/promotion").json["commissions"][0]
        self.assertEqual(sale["amount"],88)
        self.assertEqual(guest.get("/api/state").json["credits"],132)
        self.assertEqual(post(agent,"admin/growth",action="settle",order=oid).status_code,403)
        post(self.c,"admin/growth",action="settle",order=oid)
        with studio.db(True) as c:
            for _ in range(2):
                row=c.execute("SELECT * FROM purchase WHERE id=?",(oid,)).fetchone()
                commerce.refund(c,row,"receipt-"+oid)
        self.assertEqual(guest.get("/api/state").json["credits"],120)
        self.assertEqual(agent.get("/api/promotion").json["commissions"][0]["status"],"recovery_due")
        post(self.c,"admin/staff",login=login,role="support")
        self.assertEqual(post(agent, "admin/login", login=login, password="channel-fixture").status_code, 200)
        self.assertEqual(agent.get("/api/admin").json["allowedTabs"],["merchants"])
        self.assertEqual(agent.get("/api/admin/merchants").status_code,200)
        self.assertEqual(agent.get("/api/admin/pricing").status_code,403)
        post(self.c,"admin/growth",action="rules",**rule)

    def test_growth_joint_source_rules_history_and_settlement(self):
        from server import commerce, growth

        self.admin()
        original = self.c.get("/api/admin/growth").json["rules"]

        def admin(action, **values):
            response = post(self.c, "admin/growth", action=action, **values)
            self.assertEqual(response.status_code, 200, response.json)
            return response.json

        def merchant(**params):
            client = studio.app.test_client()
            login = uuid.uuid4().hex
            response = post(
                client,
                "account/register",
                login=login,
                password="test-merchant",
                **params,
            )
            self.assertEqual(response.status_code, 200, response.json)
            admin("verify", login=login, identity=login)
            return client, login

        def promo(client):
            return client.get("/api/promotion").json

        team, team_login = merchant()
        other, other_login = merchant()
        agent, agent_login = merchant()
        for name in (team_login, other_login):
            admin("agent", login=name, role="团队负责人")
        admin("agent", login=agent_login, parent=team_login, role="个人推广员")
        self.assertEqual(promo(team)["team"][0]["login"], agent_login)
        rep = promo(agent)["codes"]["agent"]
        inviter, owner_login = merchant(invite=rep)
        invite = promo(inviter)["codes"]["merchant"]
        self.assertEqual(promo(inviter)["channel"], rep)
        self.assertEqual(
            inviter.get(f"/api/promotion/{invite}/qr?channel={rep}").mimetype,
            "image/png",
        )
        offer = post(
            self.c,
            "admin/offers",
            name="联合推广验收",
            cycle="month",
            cents=1000,
            credits=10,
            bonus=0,
        ).json[0]

        def order(client, **kwargs):
            result = post(
                client,
                "orders",
                offer=offer["id"],
                credits=10,
                bonus=0,
                cents=1000,
                requestKey=uuid.uuid4().hex,
                **kwargs,
            )
            self.assertEqual(result.status_code, 200, result.json)
            return result.json["id"]

        def pay(oid, **kwargs):
            with studio.db(True) as c:
                row = c.execute("SELECT * FROM purchase WHERE id=?", (oid,)).fetchone()
                commerce.fulfill(c, row, "r-" + oid, **kwargs)

        try:
            with patch.dict(
                os.environ,
                {
                    "TRUPIC_CHECKOUT_URL": "https://checkout.invalid",
                    "TRUPIC_PAYMENT_SECRET": "fixture",
                },
            ):
                for policy, reward, amount in [
                    ("both", 7, 100),
                    ("agent", 0, 100),
                    ("merchant", 7, 0),
                ]:
                    config = {
                        **original,
                        "overlap": policy,
                        "firstBps": 1000,
                        "paidOwner": 7,
                        "paidGuest": 5,
                    }
                    admin("rules", **config)
                    guest, login = merchant(invite=invite, channel=rep)
                    before = inviter.get("/api/state").json["credits"]
                    oid = order(guest)
                    admin("rules", **{**config, "paidOwner": 99, "firstBps": 8000})
                    pay(oid)
                    pay(oid)
                    self.assertEqual(
                        inviter.get("/api/state").json["credits"], before + reward
                    )
                    self.assertEqual(
                        guest.get("/api/state").json["credits"],
                        130 + (5 if reward else 0),
                    )
                    commissions = [
                        r for r in promo(team)["commissions"] if r["order_id"] == oid
                    ]
                    self.assertEqual(sum(r["amount"] for r in commissions), amount)
                    self.assertEqual(bool(commissions), bool(amount))
                admin("rules", **{**config, "overlap": "both", "settleDays": 2})
                first, _ = merchant(invite=invite, channel=rep)
                first_order = order(first)
                pay(first_order, payer="gateway-shared-test")
                self.assertEqual(
                    post(
                        self.c, "admin/growth", action="settle", order=first_order
                    ).status_code,
                    400,
                )
                second, _ = merchant(invite=invite, channel=rep)
                second_order = order(second)
                before = inviter.get("/api/state").json["credits"]
                pay(second_order, payer="gateway-shared-test")
                self.assertEqual(inviter.get("/api/state").json["credits"], before)
                admin("reject-payer", order=second_order, reference="重复付款身份复核")
                self.assertEqual(inviter.get("/api/state").json["credits"], before)
                self.assertEqual(
                    next(
                        r["status"]
                        for r in promo(agent)["commissions"]
                        if r["order_id"] == second_order
                    ),
                    "disqualified",
                )
                admin("rules", **{**config, "ends": "2000-01-01"})
                guest, login = merchant(invite=invite, channel=rep)
                before = inviter.get("/api/state").json["credits"]
                oid = order(agent, merchant=login)
                self.assertEqual(
                    post(
                        other, "orders/price", merchant=login, offer=offer["id"]
                    ).status_code,
                    403,
                )
                admin("agent", login=agent_login, parent=other_login, role="个人推广员")
                pay(oid, payer="verified-gateway-id", payer_login=agent_login)
                self.assertEqual(inviter.get("/api/state").json["credits"], before)
                self.assertIn(oid, [r["id"] for r in promo(team)["orders"]])
                self.assertNotIn(oid, [r["id"] for r in promo(other)["orders"]])
                self.assertIn(login, [r["login"] for r in promo(other)["clients"]])
                self.assertNotIn(login, [r["login"] for r in promo(team)["clients"]])
                self.assertEqual(
                    post(
                        self.c, "admin/growth", action="settle", order=oid
                    ).status_code,
                    400,
                )
                admin("verify-payer", order=oid, reference="线下核对凭据")
                admin("settle", order=oid)
                with studio.db(True) as c:
                    commerce.refund(
                        c,
                        c.execute(
                            "SELECT * FROM purchase WHERE id=?", (oid,)
                        ).fetchone(),
                        "r-" + oid,
                    )
                admin("recover", order=oid, reference="到账凭据")
                self.assertEqual(
                    next(r for r in promo(team)["commissions"] if r["order_id"] == oid)[
                        "status"
                    ],
                    "recovered",
                )
                # Approving a channel claim must also check the invitation ancestry.
                admin("agent", login=login, role="个人推广员")
                code = promo(guest)["codes"]["agent"]
                post(inviter, "promotion/claim", code=code)
                pending = next(
                    r
                    for r in self.c.get("/api/admin/growth").json["reviews"]
                    if r["guest"] == owner_login
                )
                self.assertEqual(
                    post(
                        self.c,
                        "admin/growth",
                        action="approve-transfer",
                        id=pending["id"],
                    ).status_code,
                    400,
                )
        finally:
            admin("rules", **original)

    def test_growth_legacy_schema_migration(self):
        import sqlite3
        from server import growth

        with sqlite3.connect(":memory:") as c:
            c.row_factory = sqlite3.Row
            c.execute(
                "CREATE TABLE attribution(guest TEXT PRIMARY KEY,owner TEXT,kind TEXT,code TEXT,created TEXT)"
            )
            c.execute(
                "INSERT INTO attribution VALUES('g','m','merchant','legacy','2026-01-01')"
            )
            c.commit()
            growth.initialize(c)
            c.commit()
            growth.initialize(c)
            self.assertEqual(growth.attribution(c, "g"), {"merchant": "m"})
            c.execute("INSERT INTO channel_agent(tenant,kind) VALUES('a','个人推广员')")
            c.execute(
                "INSERT INTO attribution VALUES('g','a','agent','new','2026-11-23')"
            )
            self.assertEqual(growth.attribution(c, "g")["agent"], "a")

    def test_v3_imported_skill_and_model_fallback(self):
        from server import model, skill_library

        self.admin()
        rules = dict(
            id="custom_weekend_test",
            name="周末邀约",
            kind="poster",
            match=["周末邀约"],
            requires=["poster_design"],
            instructions=dict(
                copy="逐条核对条件。",
                image="在活动标题四周留白。",
                video="",
                qa="复核海报。",
            ),
            reason="首次验收",
        )
        self.assertEqual(
            post(
                self.c, "admin/skill-import", **{**rules, "requires": ["unknown"]}
            ).status_code,
            400,
        )
        self.assertEqual(post(self.c, "admin/skill-import", **rules).status_code, 200)

        def planned():
            with studio.db() as c:
                return skill_library.attach(
                    {"original": "夏季周末邀约"},
                    "poster",
                    overrides=skill_library.effective_versions(c, "trial"),
                )["skills"]

        self.assertNotIn(rules["id"], [r["id"] for r in planned()])
        self.assertEqual(
            post(
                self.c, "admin/skill-version", id=rules["id"], action="release", n=1
            ).status_code,
            200,
        )
        self.assertEqual(planned()[-1]["id"], rules["id"])
        for action, active in [("disable", False), ("enable", True)]:
            self.assertEqual(
                post(
                    self.c, "admin/skill-version", id="poster_design", action=action
                ).status_code,
                200,
            )
            self.assertEqual(rules["id"] in [r["id"] for r in planned()], active)
        self.assertEqual(
            post(
                self.c, "admin/skill-version", id=rules["id"], action="rollback", n=0
            ).status_code,
            200,
        )
        self.assertNotIn(rules["id"], [r["id"] for r in planned()])
        ids = ["custom-" + uuid.uuid4().hex for _ in range(2)]
        try:
            for i, platform in enumerate(ids):
                res = post(
                    self.c,
                    "admin/model-platform",
                    id=platform,
                    label="验收连接",
                    capability="text",
                    model="model-" + str(i),
                    url="https://fixture.invalid/chat",
                )
                self.assertEqual(res.status_code, 200)
            self.assertEqual(
                post(
                    self.c, "admin/model-routes", text=ids[0], backups={"text": ids[0]}
                ).status_code,
                400,
            )
            self.assertEqual(
                post(
                    self.c, "admin/model-routes", text=ids[0], backups={"text": ids[1]}
                ).status_code,
                200,
            )
            version = self.c.get("/api/admin").json["modelPlatforms"]["routeVersion"]
            self.assertEqual(
                post(
                    self.c, "admin/model-routes", text="", expectedVersion=version - 1
                ).status_code,
                400,
            )
            with studio.db() as c:
                saved = c.execute(
                    "SELECT after_json FROM model_route_version WHERE n=?", (version,)
                ).fetchone()
                self.assertEqual(
                    json.loads(saved[0])["text"]["backup"],
                    {"platform": ids[1], "model": "model-1"},
                )
            with patch.object(
                model, "chat_request", side_effect=[OSError(), {"ok": True}]
            ) as ask:
                self.assertEqual(model.ask("任务", {}), ({"ok": True}, "model-1"))
                self.assertEqual(
                    [r.args[0]["provider"] for r in ask.call_args_list], ids
                )
            with patch.dict(os.environ, {"TRUPIC_MODEL_STAGE": "production"}):
                self.assertFalse(model.route("text")["model"])
        finally:
            post(self.c, "admin/model-routes", text="", backups={"text": ""})

    def test_v3_video_reference_cuts_and_private_access(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "reference.mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=64x64:d=2",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=64x64:d=2",
                    "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                    "-map",
                    "[v]",
                    "-c:v",
                    "libx264",
                    path,
                ],
                check=True,
            )
            with open(path, "rb") as stream:
                res = self.c.post(
                    "/api/video-references",
                    data={"video": (stream, "参考.mp4"), "authorized": "true"},
                )
        self.assertEqual(res.status_code, 200, res.json)
        self.assertEqual(res.json["cuts"], [2])
        payload = dict(
            brief="周末台球组局",
            deliveryMode="video",
            ratio="story",
            videoReference=res.json["id"],
        )
        self.assertEqual(
            post(studio.app.test_client(), "creations/plan", **payload).status_code, 404
        )
        q = post(self.c, "creations/plan", **payload).json
        spec = next(
            i["spec"]
            for i in studio.quotes.loads(q["quote"])["items"]
            if i["spec"]["kind"] == "video"
        )
        self.assertTrue(spec["plan"]["videoReference"]["authorized"])
        self.assertEqual(spec["replacement"]["storyboard"][1]["end"], 8)

    @with_text_model
    def test_openmontage_authorized_cut_and_export(self):
        from server.montage import validator

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pour.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x160:r=24:d=1",
                            "-f", "lavfi", "-i", "color=blue:s=160x160:r=24:d=1", "-filter_complex",
                            "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(path)], check=True)
            def upload(route, **form):
                with path.open("rb") as src:
                    return self.c.post("/api/" + route, data={"video": (src, path.name), **form})
            self.assertEqual(upload("film-clips", authorized="true").status_code, 400)
            result = upload("film-clips", use="include-in-film")
            self.assertEqual(result.status_code, 200, result.json)
            clip = result.json
            self.assertEqual(clip["frames"], 48)
            rhythm = upload("video-references", authorized="true").json["id"]
        payload = dict(brief="做一条门店商品展示短片", deliveryMode="video", ratio="square", duration=15)
        binding = dict(shot=2, id=clip["id"], start=1.25)
        def plan(client, bindings):
            return post(client, "creations/plan", shotClips=bindings, **payload)
        self.assertEqual(plan(studio.app.test_client(), [binding]).status_code, 404)
        self.assertEqual(plan(self.c, [{**binding, "id": rhythm}]).status_code, 404)
        for invalid in ([binding, binding], [{**binding, "shot": 4}], [{**binding, "start": 2}]):
            self.assertEqual(plan(self.c, invalid).status_code, 400)
        response = plan(self.c, [{**binding, "shot": 1, "start": 0}, binding])
        self.assertEqual(response.status_code, 200, response.json)
        quote = response.json
        self.assertTrue(quote["ready"], quote)
        signed = studio.quotes.loads(quote["quote"])["items"]
        shot = next(s["spec"] for s in signed if s["spec"]["kind"] == "video")["replacement"]["storyboard"][1]
        self.assertEqual((shot["footage"]["startFrame"], shot["footage"]["frames"]), (30, 18))
        with patch.object(studio.pool, "submit"), patch.dict(os.environ, {"TRUPIC_VIDEO_RENDERER": "ffmpeg"}):
            run = post(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
            for item in run["items"]:
                studio.produce(item["job"])
        run = self.c.get("/api/creations/" + run["id"]).json
        self.assertTrue(run["complete"], [(i["state"], i["error"]) for i in run["items"]])
        work = next(i["work"] for i in run["items"] if i["kind"] == "video")
        delivered = self.c.get(f"/api/works/{work}/v/1/edit-source")
        self.assertEqual(delivered.status_code, 200)
        with delivered, zipfile.ZipFile(io.BytesIO(delivered.data)) as archive:
            for name in ("scene_plan", "asset_manifest", "edit_decisions", "source_media_review"):
                validator(name).validate(json.loads(archive.read(name + ".json")))
            reviewed = json.loads(archive.read("source_media_review.json"))["files"][0]
            self.assertEqual(reviewed["technical_probe"]["resolution"], "160x160")
            self.assertEqual(reviewed["path"], f"sources/{clip['id']}.mp4")
            edl = json.loads(archive.read("edit_decisions.json"))
            cuts = edl["cuts"]
            self.assertEqual([c["id"] for c in cuts], ["shot-1-footage", "shot-1-picture", "shot-2-footage", "shot-2-picture", "shot-3-picture"])
            self.assertEqual([(c["in_seconds"], c["out_seconds"]) for c in cuts[2:4]],
                             [(1.25, 2), (shot["start"] + 0.75, shot["end"])])
            self.assertEqual(edl["audio"]["music"]["asset_id"], "mix")
            self.assertEqual([item["asset_id"] for item in edl["overlays"]], ["title-1", "title-2", "title-3"])
            for a in json.loads(archive.read("asset_manifest.json"))["assets"]:
                self.assertIn(a["path"], archive.namelist())
            self.assertEqual(archive.namelist().count(reviewed["path"]), 1)
        with self.c.session_transaction() as session:
            path = studio.DATA / session["tenant"] / "works" / work / "1" / "video.mp4"
        streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))["streams"]
        self.assertEqual([(s["nb_frames"], s["r_frame_rate"]) for s in streams if s["codec_type"] == "video"], [("360", "24/1")])
        self.assertTrue(any(s["codec_type"] == "audio" for s in streams))
        def blue_fraction(tick):
            rgb = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(tick / 24), "-i", str(path),
                                           "-frames:v", "1", "-vf", "scale=64:64", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
            return sum(b > 160 and r < 75 and g < 75 for r, g, b in zip(rgb[::3], rgb[1::3], rgb[2::3])) / (64*64)
        from scripts.shot_reuse import inspect_package
        manifest = inspect_package(path.parent, path.parents[3], work, 1)
        self.assertEqual(manifest["totalFrames"], 360)
        first = shot["start"] * 24
        second = manifest["shots"][1]
        self.assertEqual(second["key"], f"{work}:v1:shot-2:{first}-{shot['end']*24}")
        self.assertEqual((second["start"], second["used"]), (30, 18))
        self.assertEqual(manifest["shots"][0]["source"], second["source"])
        self.assertIn("captions.srt", manifest["locks"])
        self.assertIn("soundtrack.wav", manifest["locks"])
        for tick in (first, first + 17):
            self.assertGreater(blue_fraction(tick), .5)
        for tick in (first - 1, first + 18):
            self.assertLess(blue_fraction(tick), .25)
        # Reject changed source bytes without mutating the original work or its archive.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "film-clips" / clip["id"] / "clip.mp4"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "素材版本不符"):
                inspect_package(path.parent, Path(tmp), work, 1)

    @with_text_model
    def test_v3_poster_region_preserves_pixels_and_task_margin(self):
        from PIL import ImageChops

        self.admin()
        q = post(
            self.c,
            "creations/plan",
            brief="周末台球组局",
            deliveryMode="image",
            ratio="square",
            imageCount=1,
        ).json
        with patch.object(studio.pool, "submit"):
            run = submit_with_copy(
                self.c,
                "creations",
                quote=q["quote"],
                confirmedCost=q["cost"],
                requestKey="base",
            ).json
            item = run["items"][-1]
            studio.produce(item["job"])
            work = "works/" + item["work"]
            v = self.c.get("/api/" + work).json["versions"][0]
            region = None
            for y in (0.02, 0.94, 0.2, 0.7):
                for x in (0.02, 0.94, 0.2, 0.7):
                    box = [x, y, x + 0.035, y + 0.035]
                    if not any(
                        x < b[2] and box[2] > b[0] and y < b[3] and box[3] > b[1]
                        for b in v["protectedAreas"]
                    ):
                        region = box
                        break
                if region:
                    break
            self.assertIsNotNone(region)
            quote = post(
                self.c,
                work + "/revision-quote",
                base=1,
                action="region",
                instruction="压暗",
                region=region,
            )
            self.assertEqual(quote.status_code, 200, quote.json)
            job = post(
                self.c,
                work + "/revise",
                quote=quote.json["quote"],
                confirmed=True,
                confirmedCost=1,
                requestKey="patch",
            ).json
            studio.produce(job["id"])
            state = self.c.get("/api/jobs/" + job["id"]).json
            self.assertEqual(state["state"], "complete", state)
        versions = self.c.get("/api/" + work).json["versions"]
        self.assertEqual(len(versions), 2)
        with (
            self.c.get(versions[1]["poster"]) as first,
            self.c.get(versions[0]["poster"]) as second,
        ):
            before = Image.open(io.BytesIO(first.data)).convert("RGB")
            after = Image.open(io.BytesIO(second.data)).convert("RGB")
        bounds = ImageChops.difference(before, after).getbbox()
        self.assertIsNotNone(bounds)
        selected = tuple(round(n * before.size[i % 2]) for i, n in enumerate(region))
        self.assertTrue(
            bounds[0] >= selected[0]
            and bounds[1] >= selected[1]
            and bounds[2] <= selected[2]
            and bounds[3] <= selected[3]
        )
        row = self.c.get("/api/admin/task-costs?job=" + job["id"]).json[0]
        self.assertIsNone(row["margin"])
        response = post(
            self.c, "admin/task-costs", job=job["id"], amount="0.12", source="测试账单"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.c.get("/api/admin/task-costs?job=" + job["id"]).json[0]["margin"],
            "-0.120000",
        )

    def test_v3_region_edit_protocol_uses_only_selected_patch(self):
        import base64
        from email import policy
        from email.parser import BytesParser
        from unittest.mock import Mock
        from server import region_edit

        crop = Image.new("RGB", (36, 24), "red")
        output = io.BytesIO()
        Image.new("RGB", crop.size, "blue").save(output, "PNG")
        response = json.dumps(
            {"data": [{"b64_json": base64.b64encode(output.getvalue()).decode()}]}
        ).encode()
        transport = Mock()
        transport.open.return_value = io.BytesIO(response)
        cfg = {
            "model": "fixture-edit",
            "provider": "fixture",
            "url": "https://model.invalid/edits",
        }
        with patch.object(
            region_edit.urllib.request, "build_opener", return_value=transport
        ):
            result = region_edit.cloud_patch(cfg, crop, "换成蓝色")
        self.assertEqual(result.getpixel((2, 2)), (0, 0, 255))
        request = transport.open.call_args.args[0]
        body = BytesParser(policy=policy.default).parsebytes(
            (
                "Content-Type: " + request.get_header("Content-type") + "\r\n\r\n"
            ).encode()
            + request.data
        )
        parts = {
            p.get_param("name", header="content-disposition"): p
            for p in body.iter_parts()
        }
        self.assertEqual(parts["prompt"].get_payload(decode=True).decode(), "换成蓝色")
        with Image.open(io.BytesIO(parts["image"].get_payload(decode=True))) as sent:
            self.assertEqual(sent.size, crop.size)
            self.assertEqual(sent.getpixel((2, 2)), (255, 0, 0))

    def test_v3_storage_outbox_and_download_scope(self):
        from server import object_storage
        from unittest.mock import Mock

        self.admin()
        run = submit_with_copy(self.c, "jobs", **self.plan())
        self.assertEqual(self.finish(run.json["id"])["state"], "complete")
        work = run.json["work"]
        path = f"/api/works/{work}/v/1/download"
        config = {
            "TRUPIC_COS_BUCKET": "test-000",
            "TRUPIC_COS_REGION": "test-region",
            "COS_SECRET_ID": "fixture",
            "COS_SECRET_KEY": "fixture",
        }
        fake = Mock()
        fake.get_presigned_download_url.return_value = "https://object.invalid/test"
        with (
            patch.dict(os.environ, config),
            patch.object(object_storage, "client", return_value=fake),
        ):
            with self.c.get(path) as local:
                self.assertEqual(local.status_code, 200)
            self.assertEqual(object_storage.drain(), 1)
            self.assertEqual(object_storage.drain(), 0)
            self.assertEqual(fake.upload_file.call_args.kwargs["ACL"], "private")
            self.assertEqual(self.c.get(path).location, "https://object.invalid/test")
            self.assertEqual(studio.app.test_client().get(path).status_code, 404)
            self.assertEqual(fake.get_presigned_download_url.call_count, 1)
            with self.c.get(path, headers={"X-Trupic-Native": "1"}) as local:
                self.assertEqual(local.mimetype, "image/png")

    def test_developer_feedback_is_private_and_does_not_require_a_work(self):
        workspace = self.state()["workspace"]
        text = "希望能保存配文草稿 " + uuid.uuid4().hex
        before = self.state()["credits"]
        for invalid in ("   ", None, ["message"], "长" * 501):
            self.assertEqual(post(self.c, "feedback", workspace=workspace, message=invalid).status_code, 400)
        self.assertEqual(post(self.c, "feedback", workspace="stale", message=text).status_code, 409)
        for _ in range(2):
            result = self.c.post("/api/feedback", headers={"X-Trupic-Surface": "preview"},
                                 json={"workspace": workspace, "message": "  " + text, "source": "native"})
            self.assertEqual(result.json, {"ok": True})
        self.assertEqual(self.state()["credits"], before)
        self.assertEqual(self.c.get("/api/admin/feedback").status_code, 403)
        self.admin()
        inbox = self.c.get("/api/admin/feedback?unread=1").json
        matches = [r for r in inbox["items"] if r["message"] == text]
        self.assertEqual(len(matches), 1)
        row = matches[0]
        self.assertEqual(row["source"], "preview")
        self.assertNotIn("tenant", row)
        self.assertNotIn("login", row)
        self.assertIsNone(row["read_at"])
        path = "admin/feedback/" + str(row["id"]) + "/read"
        other = studio.app.test_client()
        self.assertEqual(post(other, path).status_code, 403)
        stamp = post(self.c, path).json["read_at"]
        self.assertTrue(stamp)
        self.assertEqual(post(self.c, path).json["read_at"], stamp)
        after = self.c.get("/api/admin/feedback?unread=1").json
        self.assertEqual(after["unread"], inbox["unread"] - 1)
        self.assertNotIn(text, [r["message"] for r in after["items"]])
        self.assertIn(text, [r["message"] for r in self.c.get("/api/admin/feedback").json["items"]])
        earlier = self.c.get("/api/admin/feedback?before=" + str(row["id"])).json
        self.assertNotIn(text, [r["message"] for r in earlier["items"]])

    def test_feedback_photos_are_private_atomic_and_reply_reaches_only_owner(self):
        import base64
        workspace = self.state()["workspace"]
        raw = io.BytesIO()
        image = Image.new("RGB", (80, 60), "red")
        exif = image.getexif()
        exif[0x010e] = "private-photo-description"
        image.save(raw, "JPEG", exif=exif)
        jpg = base64.b64encode(raw.getvalue()).decode()
        args = dict(workspace=workspace, category="功能异常", version=uuid.uuid4().hex, contact="demo@example.test")
        for images in ([jpg] * 10, [jpg, "bad"], [base64.b64encode(b"not an image").decode()], "bad"):
            self.assertEqual(post(self.c, "feedback", images=images, **args).status_code, 400)
        self.assertEqual(self.c.get("/api/feedback").json["items"], [])
        for _ in range(2):
            self.assertEqual(post(self.c, "feedback", images=[jpg] * 9, **args).json, {"ok": True})
        mine = self.c.get("/api/feedback").json["items"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["photos"], 9)
        self.assertNotIn("contact", mine[0])
        path = "feedback/" + str(mine[0]["id"])
        picture = path + "/image/8"
        photo = self.c.get("/api/" + picture)
        self.assertEqual(photo.mimetype, "image/jpeg")
        self.assertNotIn(b"private-photo-description", photo.data)
        self.assertIn("no-store", photo.headers["Cache-Control"])
        self.assertEqual(self.c.get("/api/" + path + "/image/9").status_code, 404)
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(other.get("/api/" + picture).status_code, 404)
        self.assertEqual(other.get("/api/admin/" + picture).status_code, 403)
        self.assertEqual(post(other, "admin/" + path, reply="bad").status_code, 403)
        admin = studio.app.test_client()
        self.assertEqual(post(admin, "admin/login", password=studio.ADMIN).status_code, 200)
        self.assertEqual(admin.get("/api/admin/" + picture).data, photo.data)
        change = "admin/" + path
        for invalid in ({"status": "bad"}, {"reply": "a" * 1001}, {"improve": "no"}):
            self.assertEqual(post(admin, change, **invalid).status_code, 400)
        for status in ("处理中", "暂不采纳", "已解决"):
            self.assertEqual(post(admin, change, status=status, reply="处理说明", improve=True).status_code, 200)
            result = self.c.get("/api/feedback").json["items"][0]
            self.assertEqual((result["status"], result["reply"]), (status, "处理说明"))
            self.assertEqual(other.get("/api/feedback").json["items"], [])
        query = {"version": args["version"], "status": "已解决", "category": "功能异常", "improve": "1",
                 "from": "2000-01-01T00:00:00Z", "until": "2099-01-01T00:00:00Z"}
        item, = admin.get("/api/admin/feedback", query_string=query).json["items"]
        self.assertEqual(item["contact"], args["contact"])
        self.assertTrue(item["read_at"])
        for key, value in (("status", "待处理"), ("industry", "不存在"), ("until", "2001-01-01T00:00:00Z")):
            self.assertEqual(admin.get("/api/admin/feedback", query_string={**query, key: value}).json["items"], [])

    def test_feedback_links_only_owned_deliveries_and_groups_similar_reports(self):
        workspace = self.state()["workspace"]
        run = submit_with_copy(self.c, "jobs", **self.plan())
        self.assertEqual(self.finish(run.json["id"])["state"], "complete")
        target = dict(work=run.json["work"], n=1)
        other = studio.app.test_client()
        foreign = other.get("/api/state").json["workspace"]
        self.assertEqual(post(other, "feedback", workspace=foreign, message="x", target=target).status_code, 404)
        self.assertEqual(post(self.c, "feedback", workspace=workspace, message="x", target={**target, "n": 3}).status_code, 404)
        version = uuid.uuid4().hex
        args = dict(workspace=workspace, category="出品不满意", version=version)
        for message in ("海报保存失败", "无法保存图片"):
            self.assertEqual(post(self.c, "feedback", message=message, target=target, **args).status_code, 200)
        self.assertEqual(post(self.c, "feedback", reason="商品变形、失真", target=target, **args).status_code, 200)
        self.assertEqual(post(self.c, "feedback", reason="随便", **args).status_code, 400)
        self.assertEqual(len(self.c.get("/api/feedback").json["items"]), 3)
        self.admin()
        inbox = self.c.get("/api/admin/feedback", query_string={"version": version}).json
        self.assertEqual(inbox["frequent"], [{"topic": "保存或下载失败", "total": 2}])
        item = inbox["items"][0]
        self.assertEqual(item["result"]["work"], target["work"])
        self.assertIn("fixture-writer", item["result"]["models"])
        self.assertTrue(item["result"]["skills"])
        self.assertNotIn("brief", item["result"])
        path = f"/api/admin/feedback/{item['id']}/result"
        self.assertEqual(other.get(path).status_code, 403)
        with self.c.get(path) as response:
            self.assertEqual(response.mimetype, "image/png")

    def test_feedback_only_links_selected_assistant_output_and_page(self):
        workspace = self.state()["workspace"]
        post(self.c, "profile", industry="茶叶 / 普洱", product="普洱茶")
        private = "不要发送这句顾客资料" + uuid.uuid4().hex
        consult = post(self.c, "agent/consult", requestKey=uuid.uuid4().hex, mode="knowledge",
                       query="茶叶如何储存？" + private).json["conversation"]
        user_turn = next(m for m in consult["messages"] if m["role"] == "user")
        response = consult["messages"][-1]
        args = dict(workspace=workspace, category="出品不满意", reason="答非所问", version=uuid.uuid4().hex)
        self.assertEqual(post(self.c, "feedback", target={"seq": user_turn["seq"]}, **args).status_code, 404)
        self.assertEqual(post(self.c, "feedback", target={"seq": response["seq"]}, **args).status_code, 200)
        visual = post(self.c, "agent/consult/convert", conversation=consult["id"],
                      card={"title": "茶怎么存", "keyPoints": ["避光"]}, targetKind="story_series",
                      theme="film", requestKey=uuid.uuid4().hex).json
        seq = visual["conversation"]["messages"][-1]["seq"]
        page2 = visual["knowledgeCard"]["pages"][1]
        post(self.c, "profile", industry="其他")
        self.assertEqual(post(self.c, "feedback", target={"seq": seq, "page": 99}, **args).status_code, 400)
        for page in (1, 2):
            self.assertEqual(post(self.c, "feedback", target={"seq": seq, "page": page}, **args).status_code, 200)
        with self.c.get(page2["imageUrl"]) as img:
            expected = img.data
        quote = post(self.c, "agent/materials/quote", specKind="x_stand", title="茶叶品鉴会", openChat=True).json
        material = post(self.c, "agent/materials/produce", conversation=quote["conversation"]["id"], quote=quote["quote"],
                        confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
        target = {"seq": material["conversation"]["messages"][-1]["seq"]}
        self.assertEqual(post(self.c, "feedback", target=target, **args).status_code, 200)
        other = studio.app.test_client()
        other_id = other.get("/api/state").json["workspace"]
        self.assertEqual(post(other, "feedback", target=target, workspace=other_id, message="a").status_code, 404)
        self.admin()
        items = self.c.get("/api/admin/feedback", query_string={"version": args["version"]}).json["items"]
        self.assertEqual([r["result"]["kind"] for r in items], ["material_result", "knowledge_card", "knowledge_card", "consult"])
        self.assertNotIn(private, json.dumps(items, ensure_ascii=False))
        self.assertEqual(items[1]["result"]["page"], 2)
        self.assertEqual(items[1]["industry"], "茶叶 / 普洱")
        self.assertIn("本地绘制", items[1]["result"]["models"][0])
        self.assertTrue(items[0]["result"]["models"])
        with self.c.get(f"/api/admin/feedback/{items[1]['id']}/result") as img:
            self.assertEqual(img.data, expected)
        with self.c.get(f"/api/admin/feedback/{items[0]['id']}/result") as img:
            self.assertEqual(img.mimetype, "image/png")

    def test_v3_private_work_feedback_and_support_reply(self):
        run = submit_with_copy(self.c, "jobs", **self.plan())
        self.assertEqual(self.finish(run.json["id"])["state"], "complete")
        work = run.json["work"]
        for _ in range(2):
            result = post(self.c, "complaints", work=work, message="请核对标题字号")
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(len(result.json), 1)
        complaint = result.json[0]["id"]
        support = studio.app.test_client()
        login = uuid.uuid4().hex
        post(support, "account/register", login=login, password="test-support")
        self.assertEqual(
            support.get("/api/complaints", query_string={"work": work}).status_code, 404
        )
        self.assertEqual(support.get("/api/admin/complaints").status_code, 403)
        self.admin()
        post(self.c, "admin/staff", login=login, role="support")
        self.assertEqual(post(support, "admin/login", login=login, password="test-support").status_code, 200)
        self.assertEqual(support.get("/api/admin/complaints").status_code, 200)
        self.assertEqual(support.get("/api/admin/feedback").status_code, 403)
        self.assertEqual(post(support, "admin/feedback/1/read").status_code, 403)
        self.assertEqual(support.get("/api/admin/task-costs").status_code, 403)
        self.assertEqual(
            post(
                support, "admin/complaints", id=complaint, reply="字号已核对"
            ).status_code,
            200,
        )
        self.assertEqual(
            post(support, "admin/complaints", id=complaint, reply="覆盖").status_code,
            400,
        )
        self.assertEqual(
            self.c.get("/api/complaints", query_string={"work": work}).json[0]["reply"],
            "字号已核对",
        )

    def test_v3_capped_rollover_refund_and_quarter_visibility(self):
        from server import commerce, wallet

        self.admin()
        post(
            self.c,
            "account/register",
            login=uuid.uuid4().hex,
            password="merchant-fixture",
        )
        quarter = post(
            self.c,
            "admin/offers",
            cycle="quarter",
            name="季付储备",
            cents=3000,
            credits=12,
            bonus=0,
        ).json[0]
        self.assertNotIn(
            quarter["id"], [o["id"] for o in self.c.get("/api/shop").json["offers"]]
        )
        offer = post(
            self.c,
            "admin/offers",
            cycle="month",
            name="结转验收",
            cents=1000,
            credits=12,
            bonus=0,
            carry_cap=5,
        ).json[0]
        with patch.dict(
            os.environ,
            {
                "TRUPIC_CHECKOUT_URL": "https://pay.invalid",
                "TRUPIC_PAYMENT_SECRET": "test",
            },
        ):
            oid = post(
                self.c,
                "orders",
                offer=offer["id"],
                credits=12,
                bonus=0,
                cents=1000,
                requestKey="carry",
            ).json["id"]
        with studio.db(True) as c:
            row=c.execute("SELECT * FROM purchase WHERE id=?",(oid,)).fetchone()
            tenant=row["tenant"]
            commerce.fulfill(c,row,"receipt-"+oid)
            end=c.execute("SELECT ends FROM subscription WHERE order_id=?",(oid,)).fetchone()[0]
            with patch.object(wallet,"now",return_value=end):
                wallet.expire(c,tenant)
                wallet.expire(c,tenant)
            lots=c.execute("SELECT remaining FROM credit_lot WHERE tenant=? AND source='套餐积分结转'",(tenant,)).fetchall()
            self.assertEqual([r[0] for r in lots],[5])
            commerce.refund(c,c.execute("SELECT * FROM purchase WHERE id=?",(oid,)).fetchone(),"receipt-"+oid)
            self.assertEqual(c.execute("SELECT SUM(remaining) FROM credit_lot WHERE tenant=? AND ref LIKE ?",(tenant,oid+"%")).fetchone()[0],0)

    def test_formal_model_review_requires_verified_release_and_version(self):
        from server import model_tools as mt, providers
        self.admin()
        cfg=dict(id="custom-"+uuid.uuid4().hex,capability="text",label="fixture",url="https://model.invalid/v1/chat/completions",model="opaque-id",protocol="chat")
        post(self.c,"admin/model-platform",**cfg)
        with patch.object(mt.PROBES,"submit",side_effect=lambda fn,*args: fn(*args)), patch.object(mt.model,"chat_request",return_value={"ok":True}):
            probe=post(self.c,"admin/probes",**cfg).json["id"]
        meta=dict(**cfg,probe=probe,family="v3-test",version="2.10",minimum="2.2",released="2026-01-01",source="https://model.invalid/release",review="隔离测试记录")
        with patch.dict(os.environ,{"TRUPIC_MODEL_STAGE":"production"}):
            self.assertEqual(post(self.c,"admin/model-routes",text=cfg["id"]).status_code,400)
            for changes in (dict(released="invalid"),dict(minimum="2.11"),dict(probe="0"*32)):
                self.assertEqual(post(self.c,"admin/model-admission",**{**meta,**changes}).status_code,400)
            for changes in (dict(released="2025-01-01"),dict(released=""),dict(source=""),dict(released="9999-12-31")):
                self.assertEqual(post(self.c,"admin/model-admission",**{**meta,**changes}).status_code,400)
            self.assertEqual(post(self.c,"admin/model-admission",**meta).status_code,200)
            self.assertEqual(post(self.c,"admin/model-routes",text=cfg["id"]).status_code,200)
            self.assertEqual(studio.model.route("text")["model"],"opaque-id")
            post(self.c,"admin/model-routes",text="local-rules")
        post(self.c,"admin/model-routes",text="")

    def test_v3_expiry_reserve_release_uses_same_lot(self):
        from server import wallet
        with self.c.session_transaction() as sess: tenant=sess["tenant"]
        with studio.db(True) as c:
            wallet.grant(c,tenant,"付费积分包","paid-"+tenant,20)
            wallet.reserve(c,tenant,"hold",5)
            c.execute("UPDATE credit_lot SET expires='2020-01-01' WHERE tenant=? AND source='开通工作室体验积分'",(tenant,))
            wallet.finish(c,tenant,"hold",False)
            wallet.finish(c,tenant,"hold",False)
            self.assertEqual(c.execute("SELECT credits FROM merchant WHERE id=?",(tenant,)).fetchone()[0],20)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM credit_event WHERE tenant=? AND action='release'",(tenant,)).fetchone()[0],1)

    @with_text_model
    def test_longer_films_open_and_close_differently_when_the_text_model_is_usable(self):
        from server import campaign

        self.admin()
        with self.c.session_transaction() as sess: tenant=sess["tenant"]
        with studio.db(True) as c:
            starts=studio.now()
            c.execute("INSERT INTO subscription VALUES(?,?,?,?,?,?)",(uuid.uuid4().hex,tenant,starts,studio.commerce.month_after(starts,1),1,100))
        brief=dict(brief="给台球室做活动短片",facts="店里有大桌；可借球杆；提供巧粉；前台登记；可自带球杆；周五可预约",
                   deliveryMode="video",ratio="portrait",duration=30)
        routed=dict(model="fixture-writer",url="https://text.invalid/v1/chat/completions",key="",provider="fixture")
        asked, routed_kind = studio.model.ask, studio.model.route
        def route(kind):
            return routed if kind == "text" else routed_kind(kind)
        for draft, opening in (
            ({"opening":"下班后想松一松筋骨？","closing":"周五来打一局"}, "下班后想松一松筋骨？"),
            # An unconfirmed price is dropped; the shared title stays as the opening.
            ({"opening":"全场只要 9 元","closing":"周五来打一局"}, None),
        ):
            def ask(prompt, inputs, *args, **kwargs):
                if isinstance(inputs, dict) and "商家已确认的信息" in inputs: return draft, "fixture-writer"
                return asked(prompt, inputs, *args, **kwargs)
            with self.subTest(draft=draft), patch.object(studio.model,"route",side_effect=route), \
                    patch.object(studio.model,"ask",side_effect=ask), patch.object(studio.pool,"submit"):
                q=post(self.c,"creations/plan",**brief).json
                row=post(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey=uuid.uuid4().hex).json
                for item in row["items"]: studio.produce(item["job"])
                result=self.c.get("/api/creations/"+row["id"]).json
                self.assertTrue(result["complete"],[(i["state"],i["error"]) for i in result["items"]])
                video=result["items"][-1]
                with studio.db() as c:
                    cp=json.loads(c.execute("SELECT copy FROM version WHERE work=? AND n=1",(video["work"],)).fetchone()[0])
                self.assertEqual(cp["storyboard"][-1]["line"], "周五来打一局")
                self.assertEqual(cp["storyboard"][0]["line"], opening or cp["title"])
                self.assertEqual(cp["longForm"]["opening"] if opening else None, opening)
        self.assertEqual(campaign.long_form({"output":{"duration":15}}, {}), {})

    @with_text_model
    def test_swap_image_on_a_scene_only_poster_draws_a_new_scene_and_keeps_the_copy(self):
        import base64
        with self.c.session_transaction() as sess: tenant=sess["tenant"]
        calls = []
        def urlopen(req, timeout=None):
            calls.append(json.loads(req.data)["prompt"])
            rendered = io.BytesIO()
            Image.new("RGB", (1024, 1365), (30 * len(calls) % 255, 90, 120)).save(rendered, format="PNG")
            return io.BytesIO(json.dumps({"data": [{"b64_json": base64.b64encode(rendered.getvalue()).decode()}]}).encode())
        image_env = {"TRUPIC_IMAGE_URL": "https://images.example/v1/images/generations", "TRUPIC_IMAGE_MODEL": "fixture-image"}
        with patch.dict(os.environ, image_env), patch("server.background.urllib.request.urlopen", side_effect=urlopen):
            q = post(self.c,"creations/plan",brief="宣传周末台球组局，制作分层海报",deliveryMode="image",imageCount=1,ratio="portrait").json
            with patch.object(studio.pool,"submit"):
                run = submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey="scene").json
                for item in run["items"]: studio.produce(item["job"])
            poster = next(i for i in run["items"] if i["kind"] == "poster")
            path = "works/" + poster["work"]
            first = (studio.DATA/tenant/"works"/poster["work"]/"1"/"poster.png").read_bytes()
            before = self.c.get("/api/"+path).json["versions"][0]
            self.assertEqual(len(calls), 1)
            quote = post(self.c,path+"/revision-quote",action="layout").json
            with patch.object(studio.pool,"submit"):
                job = post(self.c,path+"/revise",quote=quote["quote"],confirmedCost=quote["cost"],confirmed=True,requestKey="swap").json
                studio.produce(job["id"])
            self.assertEqual(self.c.get("/api/jobs/"+job["id"]).json["state"], "complete")
            second = (studio.DATA/tenant/"works"/poster["work"]/"2"/"poster.png").read_bytes()
            self.assertNotEqual(first, second)
            self.assertEqual(len(calls), 2)
            after = self.c.get("/api/"+path).json["versions"][0]
            self.assertEqual((after["title"], after["body"], after["cta"]), (before["title"], before["body"], before["cta"]))
            self.assertNotEqual(after["plan"]["design"]["id"], before["plan"]["design"]["id"])

    def test_breaker_rests_a_failing_platform_on_its_backup_until_the_cooldown_passes(self):
        self.admin()
        ids = ["custom-" + uuid.uuid4().hex for _ in range(2)]
        for i, platform in enumerate(ids):
            self.assertEqual(post(self.c, "admin/model-platform", id=platform, label="验收连接", capability="text",
                                  model="model-" + str(i), url="https://fixture.invalid/chat").status_code, 200)
        self.assertEqual(post(self.c, "admin/model-routes", text=ids[0], backups={"text": ids[1]}).status_code, 200)
        self.assertEqual(studio.model.route("text")["provider"], ids[0])
        self.assertEqual(studio.model.route("text")["backup"]["provider"], ids[1])

        def history(rows):
            with studio.db(True) as c:
                c.execute("DELETE FROM model_call WHERE platform IN (?,?)", ids)
                for ok, age in rows:
                    stamp = (dt.datetime.now(dt.UTC) - dt.timedelta(seconds=age)).strftime("%Y-%m-%d %H:%M:%S")
                    c.execute("INSERT INTO model_call(day,kind,platform,model,ok,ms,created) VALUES(?,?,?,?,?,?,?)",
                              (studio.now()[:10], "text", ids[0], "model-0", ok, 10, stamp))

        history([(0, 5), (0, 20)])
        self.assertEqual(studio.model.route("text")["provider"], ids[0], "two failures are not enough")
        history([(0, 5), (0, 20), (0, 30)])
        self.assertEqual(studio.model.route("text")["provider"], ids[1])
        self.assertNotIn("backup", studio.model.route("text"))
        self.assertEqual(self.c.get("/api/admin").json["modelPlatforms"]["resting"], {"text": ids[0]})
        history([(0, 5), (0, 20), (1, 30)])
        self.assertEqual(studio.model.route("text")["provider"], ids[0], "one success resets the count")
        history([(0, 200), (0, 230), (0, 260)])
        self.assertEqual(studio.model.route("text")["provider"], ids[0], "the platform is tried again after resting")
        history([(0, 5), (0, 20), (0, 30)])
        with studio.db(True) as c:
            c.execute("DELETE FROM model_backup")
        self.assertEqual(studio.model.route("text")["provider"], ids[0], "without a backup the main connection stays")
        # Leave the shared test database routed as the other tests expect.
        post(self.c, "admin/model-routes", text="")
        with studio.db(True) as c:
            c.execute("DELETE FROM model_call WHERE platform IN (?,?)", ids)

    def test_provider_keys_are_sealed_on_disk_only_when_a_secret_key_is_set(self):
        import sqlite3
        from server import sealing

        self.admin()
        platform = "custom-" + uuid.uuid4().hex
        plain = "sk-live-secret-123"
        with patch.dict(os.environ, {"TRUPIC_SECRET_KEY": "first-key"}):
            self.assertEqual(post(self.c,"admin/model-platform",id=platform,label="加密连接",capability="text",
                                  model="model-x",url="https://fixture.invalid/chat",key=plain).status_code,200)
            # The whole-platform form goes through the second write path.
            whole = post(self.c,"admin/model-platform",id=platform,label="加密连接",url="https://fixture.invalid/chat",
                                  text="model-x",vision="",key=plain)
            self.assertEqual(whole.status_code,200, whole.json)
            self.assertEqual(post(self.c,"admin/model-routes",text=platform).status_code,200)
            with studio.db() as c:
                raw = dict(c.execute("SELECT key,connections FROM model_provider_sealed WHERE id=?",(platform,)).fetchone())
            self.assertTrue(all(value.startswith("sealed:") for value in raw.values()), raw)
            self.assertNotIn(plain, " ".join(raw.values()))
            self.assertEqual(studio.model.route("text")["key"], plain)
            shown = self.c.get("/api/admin").json["modelPlatforms"]
            self.assertNotIn(plain, json.dumps(shown))
            self.assertTrue(next(p for p in shown["platforms"] if p["id"] == platform)["hasKey"])
            # The default connection's file is sealed as well.
            with tempfile.TemporaryDirectory() as folder:
                with patch.object(studio.model,"SETTINGS",Path(folder)/"integrations.json"):
                    studio.model.save_settings({"url":"https://fixture.invalid/chat","key":plain,"imageKey":"sk-image-9"})
                    self.assertNotIn(plain, (Path(folder)/"integrations.json").read_text())
                    self.assertNotIn("sk-image-9", (Path(folder)/"integrations.json").read_text())
                    self.assertEqual(studio.model.saved_settings()["key"], plain)
                    self.assertEqual(studio.model.saved_settings()["imageKey"], "sk-image-9")
        with patch.dict(os.environ, {"TRUPIC_SECRET_KEY": "another-key"}):
            with self.assertRaisesRegex(ValueError, "TRUPIC_SECRET_KEY"):
                studio.model.route("text")
            refused = self.c.get("/api/admin")
            self.assertEqual(refused.status_code, 400, refused.json)
            self.assertIn("TRUPIC_SECRET_KEY", refused.json["error"])
        with patch.dict(os.environ), patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TRUPIC_SECRET_KEY", None)
            with self.assertRaisesRegex(ValueError, "未设置 TRUPIC_SECRET_KEY"):
                studio.model.route("text")
        post(self.c, "admin/model-routes", text="")
        with studio.db(True) as c:
            # Sealed rows need the key; the shared database must stay readable for the other tests.
            c.execute("DELETE FROM model_provider_sealed WHERE id=?", (platform,))
        # A database written before sealing existed keeps working, and is sealed from then on.
        with sqlite3.connect(":memory:") as old:
            old.row_factory = sqlite3.Row
            sealing.register(old)
            old.executescript("""CREATE TABLE model_provider(id TEXT PRIMARY KEY,url TEXT NOT NULL,key TEXT NOT NULL,
                text TEXT NOT NULL,vision TEXT NOT NULL,label TEXT NOT NULL DEFAULT '',connections TEXT NOT NULL DEFAULT '{}');
                INSERT INTO model_provider(id,url,key,text,vision) VALUES('legacy','https://legacy.invalid/chat','legacy-plain','m','');""")
            old.commit()
            sealing.open_provider_table(old)
            sealing.open_provider_table(old)
            old.commit()
            self.assertEqual(old.execute("SELECT key FROM model_provider WHERE id='legacy'").fetchone()[0], "legacy-plain")
            with patch.dict(os.environ, {"TRUPIC_SECRET_KEY": "first-key"}):
                old.execute("UPDATE model_provider SET label='改名' WHERE id='legacy'")
                old.commit()
                stored = old.execute("SELECT key FROM model_provider_sealed WHERE id='legacy'").fetchone()[0]
                self.assertTrue(stored.startswith("sealed:"))
                self.assertEqual(old.execute("SELECT key,label FROM model_provider WHERE id='legacy'").fetchone()[0], "legacy-plain")
                old.execute("INSERT INTO model_provider(id,url,key,text,vision,label) VALUES('new','https://n.invalid/chat','new-plain','','','')")
                old.commit()
                self.assertTrue(old.execute("SELECT key FROM model_provider_sealed WHERE id='new'").fetchone()[0].startswith("sealed:"))

    @with_text_model
    def test_v3_export_all_advertised_durations(self):
        with self.c.session_transaction() as sess: tenant=sess["tenant"]
        with studio.db(True) as c:
            starts=studio.now()
            c.execute("INSERT INTO subscription VALUES(?,?,?,?,?,?)",(uuid.uuid4().hex,tenant,starts,studio.commerce.month_after(starts,1),1,100))
        for duration in (15,30,45):
            with self.subTest(duration=duration), patch.dict(os.environ,{"TRUPIC_VIDEO_RENDERER":"ffmpeg"}):
                q=post(self.c,"creations/plan",brief="给台球室做活动短片",facts="店里有大桌；可借球杆；提供巧粉；前台登记；可自带球杆；周五可预约",
                       deliveryMode="video",ratio="portrait",duration=duration).json
                with patch.object(studio.pool,"submit"):
                    row=post(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey=uuid.uuid4().hex).json
                    for item in row["items"]: studio.produce(item["job"])
                result=self.c.get("/api/creations/"+row["id"]).json
                self.assertTrue(result["complete"],[(i["state"],i["error"]) for i in result["items"]])
                video=result["items"][-1]
                folder=studio.DATA/tenant/"works"/video["work"]/"1"
                meta=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v","-show_entries","stream=duration,nb_frames","-of","json",str(folder/"video.mp4")]))
                self.assertEqual(float(meta["streams"][0]["duration"]),duration)
                self.assertEqual(int(meta["streams"][0]["nb_frames"]),duration*24)
                with zipfile.ZipFile(folder/"edit.zip") as z:
                    shots=json.loads(z.read("timeline.json"))["shots"]
                    self.assertEqual(shots[-1]["endFrameExclusive"],duration*24)
                    self.assertEqual(len(shots),{15:3,30:5,45:7}[duration])
                    self.assertIn(f"00:00:{duration:02d},000",z.read("captions.srt").decode())

    @with_text_model
    def test_v3_reference_assets_and_scoped_edit(self):
        ids=[]
        for name in ("matcha","hotpot","retail"):
            with Image.open("server/scenes/"+name+".webp") as image:
                stream=io.BytesIO(); image.convert("RGB").save(stream,"PNG"); stream.seek(0)
                with patch.dict(os.environ,{"TRUPIC_CUTOUT":"/missing"}):
                    ids.append(self.c.post("/api/assets",data={"image":(stream,name+".png")}).json["id"])
        proposal=post(self.c,"assets/suggest-sources",ids=ids,brief="周末上新",authorized=True)
        self.assertEqual(proposal.status_code,200,proposal.json)
        self.assertEqual({proposal.json["asset"],*(r["id"] for r in proposal.json["references"])},set(ids))
        self.assertEqual(post(studio.app.test_client(),"assets/suggest-sources",ids=ids,authorized=True).status_code,404)
        refs=[dict(id=ids[1],role="color",authorized=True),dict(id=ids[2],role="layout",authorized=True)]
        payload=dict(brief="抹茶饮品周末到店尝鲜",facts="抹茶拿铁48元；仅限周末",deliveryMode="image",ratio="portrait",imageCount=1,
                     asset=ids[0],assetConfirmed=True,assetMode="original",references=refs)
        self.assertEqual(post(self.c,"creations/plan",**{**payload,"references":[{**refs[0],"authorized":False}]}).status_code,400)
        q=post(self.c,"creations/plan",**payload).json
        with patch.object(studio.pool,"submit"):
            run=submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey="reference").json
            for item in run["items"]: studio.produce(item["job"])
        work="works/"+run["items"][-1]["work"]
        v=self.c.get("/api/"+work).json["versions"][0]
        self.assertEqual(v["asset"],ids[0])
        self.assertEqual(v["plan"]["posterArt"]["composition"],"photo-grid")
        self.assertEqual([r["id"] for r in v["plan"]["references"]],ids[1:])
        self.assertEqual(self.c.delete("/api/assets/"+ids[2]).status_code,400)
        revision=post(self.c,work+"/revision-quote",base=1,action="edit",instruction="48元改成38元；标题改为周末来一杯").json
        self.assertEqual(revision["cost"],1)
        self.assertIn("38元",revision["changes"]["offer"])
        self.assertIn("仅限周末", revision["changes"]["terms"])
        with patch.object(studio.pool,"submit"):
            job=post(self.c,work+"/revise",quote=revision["quote"],confirmed=True,confirmedCost=1,requestKey="edit").json
            studio.produce(job["id"])
        latest=self.c.get("/api/"+work).json["versions"]
        self.assertEqual(len(latest),2)
        self.assertEqual(latest[0]["title"],"周末来一杯")
        self.assertIn("38元",latest[0]["offer"])
        self.assertIn("48元",latest[1]["offer"])

    @with_text_model
    def test_home_brief_without_photo_revision_and_adoption(self):
        q = post(self.c, "creations/plan", brief="帮我宣传台球室").json
        self.assertTrue(q["ready"], q)
        self.assertEqual(q["cost"], 4)
        post(self.c, "profile", industry="台球室", product="台球桌")
        topic = self.state()["recs"][0]
        q = post(self.c, "creations/plan", brief=topic["brief"], topicId=topic["topicId"]).json
        run = submit_with_copy(self.c, "creations", confirmedCost=q["cost"], quote=q["quote"], requestKey=uuid.uuid4().hex).json
        for item in run["items"]:
            self.assertEqual(self.finish(item["job"])["state"], "complete")
        poster = run["items"][1]["work"]
        initial = self.c.get("/api/works/" + poster).json["versions"][0]
        self.assertEqual(initial["plan"]["topic"]["id"], topic["topicId"])
        self.assertNotIn("商品规格", initial["cta"])
        for action in ("revision", "layout", "redesign"):
            result = submit_revision(self.c, "works/" + poster + "/revise", base=1, action=action, requestKey=uuid.uuid4().hex)
            done = self.finish(result.json["id"])
            self.assertEqual(done["state"], "complete", done)
            latest = self.c.get("/api/works/" + poster).json["versions"][0]
            if action == "revision":
                self.assertEqual(latest["title"], "换个角度和你再见面")
            if action == "layout":
                self.assertEqual(latest["body"], initial["body"])
        self.assertTrue(next(r for r in self.state()["recs"] if r["topicId"] == topic["topicId"])["adopted"])
        with self.c.get(run["download"]) as downloaded:
            self.assertEqual(downloaded.status_code, 200)
        with studio.db() as c:
            self.assertTrue(all(c.execute("SELECT count FROM downloads WHERE work=?", (i["work"],)).fetchone()[0] == 1 for i in run["items"]))
        self.assertEqual(self.state()["credits"], 113)

    def test_dense_poster_can_apply_layout_without_losing_original_or_copy(self):
        brief = "给台球室做一张满屏字海报，约朋友下班组局。"
        quote = post(self.c, "creations/plan", brief=brief).json
        run = submit_with_copy(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
        poster = next(item for item in run["items"] if item["role"] == "poster")
        self.assertEqual(self.finish(poster["job"])["state"], "complete")
        url = "works/" + poster["work"]
        version = self.c.get("/api/" + url).json["versions"][0]
        with self.c.get(version["poster"]) as response:
            before = response.data
        revision = submit_revision(self.c, url + "/revise", base=1, action="layout", requestKey=uuid.uuid4().hex).json
        self.assertEqual(self.finish(revision["id"])["state"], "complete")
        latest, original = self.c.get("/api/" + url).json["versions"]
        self.assertEqual((latest["title"], latest["body"]), (original["title"], original["body"]))
        with self.c.get(latest["poster"]) as response:
            self.assertNotEqual(response.data, before)
        self.assertEqual(post(self.c, url + "/restore/1").status_code, 200)

    def test_home_hotpot_preview_has_no_industry_copy(self):
        def draft(brief):
            plan = post(self.c, "creations/plan", brief=brief).json
            return studio.quotes.loads(plan["quote"])["items"][0]["spec"]["replacement"]
        new = draft("给首次到店的顾客写一份菌菇火锅推广文案")
        returning = draft("给回头客写一份菌菇火锅邀约文案")
        for preview in (new, returning):
            self.assertEqual((preview["title"], preview["cta"]), ("", ""))
            self.assertFalse(preview["engine"])

    def test_home_fidelity_uses_merchant_region_and_preflight_before_jobs(self):
        bundle, _ = self.bundle_plan(cutout=True)
        asset = studio.quotes.loads(bundle["quote"])["specs"][0]["asset"]
        req = dict(brief="做一张抹茶海报，保留包装文字", asset=asset)
        self.assertFalse(post(self.c, "creations/plan", **req).json["ready"])
        self.assertFalse(post(self.c, "creations/plan", **req, assetConfirmed=True).json["ready"])
        region = [0.2,0.2,0.8,0.8]
        q = post(self.c, "creations/plan", **req, assetConfirmed=True, identityRegion=region).json
        self.assertTrue(q["ready"],q)
        self.assertEqual(studio.quotes.loads(q["quote"])["items"][-1]["spec"]["identityRegion"],region)
        with patch.object(studio,"preflight",side_effect=ValueError("关键标识已遮挡")):
            response = submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey=uuid.uuid4().hex)
        self.assertEqual(response.status_code,400)
        self.assertFalse(self.state()["jobs"])
        self.assertEqual(self.state()["credits"],120)

    def test_hk_handshake_retry_only_for_the_official_feed_and_active_http_proxy(self):
        import ssl
        import urllib.error
        from server import event_sources as feeds

        with (
            patch("urllib.request.build_opener") as opener,
            patch("urllib.request.getproxies", return_value={"https": "http://localhost:8080"}),
            patch("urllib.request.proxy_bypass", return_value=False) as bypass,
            patch.object(feeds, "read_hk_via_resolved_proxy", return_value=b'{"vcalendar": []}') as retry,
        ):
            opener.return_value.open.side_effect = urllib.error.URLError(ssl.SSLEOFError("EOF"))
            self.assertEqual(feeds.read_calendar(feeds.HK_URL), {"vcalendar": []})
            self.assertEqual(retry.call_args.args[0].port, 8080)
            retry.reset_mock()
            with self.assertRaises(urllib.error.URLError):
                feeds.read_calendar(feeds.APPLE_NEWS)
            bypass.return_value = True
            with self.assertRaises(urllib.error.URLError):
                feeds.read_calendar(feeds.HK_URL)
            bypass.return_value = False
            opener.return_value.open.side_effect = urllib.error.URLError(ssl.SSLCertVerificationError("certificate"))
            with self.assertRaises(urllib.error.URLError):
                feeds.read_calendar(feeds.HK_URL)
            opener.return_value.open.side_effect = urllib.error.HTTPError(feeds.HK_URL, 403, "Forbidden", {}, None)
            with self.assertRaises(urllib.error.HTTPError):
                feeds.read_calendar(feeds.HK_URL)
            retry.assert_not_called()

    def test_hk_proxy_connects_by_public_address_and_verifies_official_hostname(self):
        from urllib.parse import urlsplit
        from server import event_sources as feeds

        with (
            patch("urllib.request.urlopen") as dns,
            patch("http.client.HTTPConnection") as connection,
            patch("ssl.create_default_context") as tls,
        ):
            dns_body = dns.return_value.__enter__.return_value.read
            records = [{"type": 1, "data": "127.0.0.1"}, {"type": 1, "data": "45.119.93.185"}]
            dns_body.return_value = json.dumps({"Status": 0, "Answer": records}).encode()
            conn = connection.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            response.status, response.read.return_value = 200, b"calendar"
            proxy = urlsplit("http://localhost:1082")
            self.assertEqual(feeds.read_hk_via_resolved_proxy(proxy), b"calendar")
            conn.set_tunnel.assert_called_once_with("45.119.93.185", 443, headers={})
            self.assertEqual(tls.return_value.wrap_socket.call_args.kwargs["server_hostname"], "www.1823.gov.hk")
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Host"], "www.1823.gov.hk")
            response.read.assert_called_once_with(2_000_001)
            response.status = 302
            with self.assertRaisesRegex(ValueError, "HTTP 302"):
                feeds.read_hk_via_resolved_proxy(proxy)
            dns_body.return_value = json.dumps({"Status": 0, "Answer": records[:1]}).encode()
            with self.assertRaisesRegex(ValueError, "公网地址"):
                feeds.read_hk_via_resolved_proxy(proxy)

    def test_event_discovery_filters_refreshes_and_withdraws(self):
        from server import event_sources
        self.admin()
        city = "杭州" + uuid.uuid4().hex[:4]
        post(self.c,"profile",name="澄月",city=city,industry="餐饮火锅")
        source = dict(name="主办方活动", category="公开热点",url="https://example.org/"+uuid.uuid4().hex,
                      city=city,keywords="餐饮",verified=True)
        sid = post(self.c, "admin/event-feed", **source).json["id"]
        today = studio.beijing_today().isoformat()
        event = {"@type":"Event", "@id":"one", "name":"餐饮交流会", "startDate":today, "endDate":today,
                 "url":"https://example.org/food", "location":{"address":{"addressLocality":city}}}
        with patch.object(event_sources,"read_calendar",return_value=[event]):
            self.assertEqual(post(self.c,"admin/event-sync",id=sid).json["count"],1)
            self.assertEqual(post(self.c,"admin/event-sync",id=sid).json["count"],1)
        topic = self.state()["recs"][0]
        self.assertEqual(topic["title"], event["name"])
        self.assertEqual(topic["source"], event["url"])
        outsider = studio.app.test_client()
        outsider.get("/api/state")
        post(outsider,"profile",name="书店",industry="图书",city=city)
        self.assertNotIn(event["name"], [r["title"] for r in outsider.get("/api/topics").json])
        q = post(self.c,"creations/plan",brief=topic["brief"],topicId=topic["topicId"]).json
        with patch.object(event_sources,"read_calendar",side_effect=OSError()):
            self.assertEqual(post(self.c,"admin/event-sync",id=sid).status_code,400)
        self.assertEqual(self.state()["recs"][0]["topicId"],topic["topicId"])
        with patch.object(event_sources,"read_calendar",return_value=[{**event,"eventStatus":"EventCancelled"}]):
            self.assertEqual(post(self.c,"admin/event-sync",id=sid).json["count"],0)
        self.assertNotIn(event["name"],[r["title"] for r in self.state()["recs"]])
        self.assertEqual(submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey=uuid.uuid4().hex).status_code,400)
        self.assertEqual(post(self.c,"creations/plan",brief=topic["brief"],topicId=topic["topicId"]).status_code,400)
        self.assertEqual(post(outsider,"admin/event-sync",id=sid).status_code,403)
        self.assertEqual(self.state()["credits"],120)

    def test_skill_revisions_are_tested_scoped_and_reversible(self):
        from server.skill_library import BY_ID, effective_versions
        from server.creative import uidnum
        self.admin()
        skill = "poster_design"
        method = {**BY_ID[skill]["instructions"], "image":"让标题与商品之间留一个字宽。"}
        def change(action, **more):
            return post(self.c,"admin/skill-version",id=skill,action=action,**more)
        def revisions():
            return next(s for s in self.c.get("/api/admin").json["skills"] if s["id"]==skill)["versions"]
        self.assertEqual(change("test",instructions=method,reason="核对标题留白").status_code,200)
        n = revisions()[0]["n"]
        try:
            change("pilot",n=n)
            with studio.db() as c:
                for pilot in (True,False):
                    tenant = next(str(i) for i in range(300) if (uidnum(str(i))%100<10) == pilot)
                    self.assertEqual(skill in effective_versions(c,tenant),pilot)
            change("release",n=n)
            req = dict(brief="为台球室做海报")
            q = post(self.c,"creations/plan",**req).json
            saved = studio.quotes.loads(q["quote"])["items"][-1]["spec"]["plan"]
            self.assertIn(method["image"],saved["promptBrief"]["prompts"]["image"])
            self.assertEqual(change("rollback",n=0).status_code,200)
            again = post(self.c,"creations/plan",**req).json
            self.assertNotIn(method["image"],studio.quotes.loads(again["quote"])["items"][-1]["spec"]["plan"]["promptBrief"]["prompts"]["image"])
            change("test",instructions={**method,"copy":"编造优惠价格"},reason="固定测试")
            failed = revisions()[0]
            self.assertEqual(failed["status"],"failed")
            self.assertEqual(change("release",n=failed["n"]).status_code,400)
        finally:
            change("rollback",n=0)

    def test_provider_money_budget_and_sourced_bill(self):
        self.admin()
        with patch.dict(os.environ,{"TRUPIC_DAILY_BUDGET_CNY":"0.25","TRUPIC_VIDEO_RESERVE_CNY":"0.2"}):
            studio.model.reserve_provider_call("video")
            with self.assertRaisesRegex(ValueError,"金额预算"):
                studio.model.reserve_provider_call("video")
            self.assertEqual(self.c.get("/api/admin").json["modelCosts"]["reserved"],0.2)
        bill = dict(platform="billing-fixture",model="video",kind="video",day=studio.now()[:10],source="核对账单",amount="0.180003",currency="CNY")
        for _ in range(2):
            self.assertEqual(post(self.c,"admin/provider-bill",**bill).status_code,200)
        rows = [r for r in self.c.get("/api/admin").json["modelCosts"]["bills"] if r["platform"]=="billing-fixture"]
        self.assertEqual([r["amount"] for r in rows],["0.180003"])
        self.assertEqual(post(self.c,"admin/provider-bill",**{**bill,"amount":"nan"}).status_code,400)
        self.assertEqual(self.state()["credits"],120)

    def test_atlas_and_dashscope_task_protocols(self):
        from server import video_api as video
        self.admin()
        for platform,protocol,submitted,completed,poll in [
            ("atlas","atlas-video",{"data":{"id":"abc"}},{"data":{"status":"completed","outputs":["https://cdn.example/clip.mp4"]}},"/api/v1/model/prediction/abc"),
            ("bailian","dashscope-video",{"output":{"task_id":"abc"}},{"output":{"task_status":"SUCCEEDED","video_url":"https://cdn.example/clip.mp4"}},"/api/v1/tasks/abc")]:
            config = next(p for p in self.c.get("/api/admin").json["modelPlatforms"]["platforms"] if p["id"]==platform)["connections"]["video"]
            self.assertEqual(config["protocol"],protocol)
            config.update(key="test",model="wan2.7-t2v")
            with patch.object(video,"request_json",side_effect=[submitted,completed]) as remote:
                self.assertEqual(video.submit(config,"test","9:16"),"abc")
                self.assertEqual(video.poll_task(config,"abc")[1],"https://cdn.example/clip.mp4")
                self.assertTrue(remote.call_args.args[1].endswith(poll))
                payload = remote.call_args_list[0].args[2]
                self.assertEqual(payload.get("prompt") or payload["input"]["prompt"],"test")

    def test_publisher_news_dates_scoping_and_expiry(self):
        from xml.etree import ElementTree as ET
        from server import event_sources
        self.admin()
        today = studio.beijing_today()
        with studio.db() as c:
            feed = c.execute("SELECT * FROM event_feed WHERE id='apple-developer'").fetchone()
        def item(slug, date, link):
            return f"<entry><title>{slug}</title><published>{date}T10:00:00+08:00</published><link href='{link}'/></entry>"
        publisher = "https://developer.apple.com/news/"
        atom = ET.fromstring("<feed xmlns='http://www.w3.org/2005/Atom'>" +
                             item("近期公告", today, publisher+"a") +
                             item("过期公告", today-dt.timedelta(days=8), publisher+"b") +
                             item("外部转载", today, "https://elsewhere.example/x") + "</feed>")
        with patch.object(event_sources,"read_calendar",return_value=atom):
            self.assertEqual(post(self.c,"admin/event-sync",id=feed["id"]).json["count"],2)
        post(self.c,"profile",name="课程工作室",industry="编程培训",city="上海")
        first = self.state()["recs"][0]
        self.assertEqual(first["title"],"近期公告")
        self.assertIn("发布",first["brief"])
        self.assertNotIn("举行",first["brief"])
        with studio.db(True) as c:
            c.execute("UPDATE event_feed SET checked=datetime('now','-3 days') WHERE id=?", (feed["id"],))
        self.assertNotIn(first["title"],[r["title"] for r in self.state()["recs"]])

    def test_cross_industry_intent_only_uses_approved_methods(self):
        from server.governance import retrieve_method
        method_id = uuid.uuid4().hex
        with studio.db(True) as c:
            c.execute("""INSERT INTO cases(id,title,kind,category,status,tags,scenario,lesson)
                         VALUES(?, '饮品试饮邀请','视频','创意方法','approved','新客','午休','先提问，再展示选择。')""",(method_id,))
            c.execute("""INSERT INTO rules(id,case_id,method,retrievable) VALUES(?,?,'question',1)""",(method_id,method_id))
            for brief in ("火锅店首次到店怎么点菜", "台球室第一次来怎么组局", "午间书店海报"):
                self.assertEqual(retrieve_method(c,brief,{})["id"],method_id)
            c.execute("UPDATE cases SET status='pending' WHERE id=?", (method_id,))
            self.assertIsNone(retrieve_method(c,"给首次到店的顾客做一张展览海报",{}))
            c.execute("DELETE FROM rules WHERE id=?", (method_id,))
            c.execute("DELETE FROM cases WHERE id=?", (method_id,))

    def test_omni_review_retries_truncation_without_accepting_a_bad_poster(self):
        from pathlib import Path
        from server import model, visual_review
        cfg = dict(model="qwen3.8-omni-flash", provider="bailian", key="",
                   url="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
        responses = [
            {"finish_reason": "length", "message": {"content": '{"status":'}},
            {"finish_reason": "stop", "message": {"content": '{"status":"repair","reason":"价格有误"}'}},
        ]
        def fetch(request, timeout):
            self.assertEqual(json.loads(request.data)["reasoning_effort"], "none")
            return io.BytesIO(json.dumps({"choices": [responses.pop(0)]}).encode())

        spec = {"kind": "poster", "plan": {"original": "电影票9.9元", "angle": "票价", "profile": {}}}
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            Image.new("RGB", (640, 640)).save(dest / "poster.png")
            with patch.object(model, "route", return_value=cfg), patch("urllib.request.urlopen", side_effect=fetch):
                audit = visual_review.content_review(dest, None, spec, {"title": "电影票", "body": "", "cta": ""})
        self.assertEqual(audit["status"], "repair")
        self.assertFalse(responses)

    def test_malformed_model_content_is_distinct_from_connection_failure(self):
        from server import model

        quote = post(self.c, "creations/plan", brief="给台球室写一条邀约文案").json
        plan = studio.quotes.loads(quote["quote"])["items"][0]["spec"]["plan"]
        with patch.object(model, "engine_name", return_value="test-model"):
            with patch.object(model, "ask", side_effect=lambda *args: model.response_object("无效格式")):
                self.assertEqual(generate_copy(plan)["reviewFlag"], "模型回复格式异常")
            with patch.object(model, "ask", side_effect=TimeoutError()):
                failed = generate_copy(plan)
                self.assertEqual(failed["reviewFlag"], "模型调用未完成")
                self.assertIn("超时", failed["callError"])

    def test_rejected_shared_draft_is_rewritten_and_never_silently_replaced(self):
        from server import providers
        platform = 'custom-' + uuid.uuid4().hex
        try:
            with studio.db(True) as c:
                providers.save(c,"test",dict(id=platform,label="固定模型",capability="text",model="text-proof",url="https://example.org/chat"))
                providers.select(c,"test",dict(text=platform))
            q = post(self.c,"creations/plan",brief="给台球室写一条邀约文案").json
            rejected = dict(title="虚构的标题",reviewFlag="模型草稿复核未通过")
            with patch.object(studio, "optimize"), patch("server.auto_pipeline.generate_copy",return_value=rejected) as writer:
                run = submit_with_copy(self.c,"creations",quote=q["quote"],confirmedCost=q["cost"],requestKey=uuid.uuid4().hex).json
                done = self.finish(run["items"][0]["job"])
            self.assertEqual(done["state"],"failed",done)
            self.assertIn("模型草稿复核未通过",done["error"])
            self.assertEqual(writer.call_count, 2)
        finally:
            with studio.db(True) as c:
                c.execute("DELETE FROM model_route WHERE platform=?",(platform,))
                c.execute("DELETE FROM model_provider WHERE id=?",(platform,))

    def test_reference_sources_cannot_overwrite_model_configuration(self):
        from pathlib import Path
        from server import model
        self.assertEqual(post(self.c,'admin/reference-settings',feed='').status_code,403)
        self.admin()
        with tempfile.TemporaryDirectory() as directory, patch.object(model,'SETTINGS',Path(directory)/'integrations.json'):
            original=model.settings() | dict(url='https://text.example/v1/chat/completions',model='legacy-text',key='keep-text-secret',imageUrl='https://image.example/v1/images/generations',imageModel='legacy-image',imageKey='keep-image-secret',visionModel='legacy-vision',visionUrl='https://vision.example/v1/chat/completions',visionKey='keep-vision-secret')
            model.save_settings(original)
            with studio.db() as c:
                routes_before=[tuple(r) for r in c.execute('SELECT * FROM model_route')]
            response=post(self.c,'admin/reference-settings',feed='https://references.example/feed.xml',license='已获授权',url='',model='',key='replacement',imageUrl='',imageModel='',visionModel='')
            self.assertEqual(response.status_code,200,response.json)
            saved=model.settings()
            for key in ('url','model','key','imageUrl','imageModel','imageKey','visionUrl','visionModel','visionKey'):
                self.assertEqual(saved[key],original[key])
            self.assertEqual(saved['feed'],'https://references.example/feed.xml')
            self.assertEqual(post(self.c,'admin/reference-settings',feed='http://insecure.example/feed').status_code,400)
            self.assertEqual(model.settings()['feed'],saved['feed'])
            with studio.db() as c:
                self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM model_route')],routes_before)
            admin=self.c.get('/api/admin')
            self.assertEqual(admin.json['modelPlatforms']['defaults']['image']['model'],'legacy-image')
            for key in ('keep-text-secret','keep-image-secret','keep-vision-secret'):
                self.assertNotIn(key,admin.text)

    def test_pinterest_board_can_be_saved_before_authorization(self):
        from server import model

        self.admin()
        board = "1234567890123456789"
        with tempfile.TemporaryDirectory() as directory, patch.object(model, "SETTINGS", Path(directory) / "integrations.json"):
            for action in ("settings", "reference-settings"):
                saved = post(self.c, "admin/" + action, board=board, pinToken="")
                self.assertEqual(saved.status_code, 200, saved.json)
            dashboard = self.c.get("/api/admin").json
            self.assertEqual(dashboard["settings"]["board"], board)
            self.assertFalse(dashboard["settings"]["hasPinToken"])
            self.assertFalse(dashboard["feedConfigured"])
            with patch("urllib.request.urlopen") as remote:
                self.assertEqual(post(self.c, "admin/discover").status_code, 400)
                remote.assert_not_called()

            feed = "https://www.pinterest.com/example/feed.rss"
            saved = post(self.c, "admin/reference-settings", feed=feed, license="内部参考", board=board, pinToken="")
            self.assertEqual(saved.status_code, 200, saved.json)
            self.assertFalse(self.c.get("/api/admin").json["feedConfigured"])
            with patch("urllib.request.urlopen", return_value=io.BytesIO(b"<rss><channel/></rss>")) as remote:
                self.assertEqual(post(self.c, "admin/discover").status_code, 400)
                self.assertEqual(post(self.c, "admin/pinterest-preview", source="feed").json["items"], [])
                self.assertEqual(remote.call_count, 1)
                self.assertEqual(remote.call_args.args[0].full_url, feed)

            self.assertEqual(post(self.c, "admin/reference-settings", board="invalid-id").status_code, 400)
            self.assertEqual(post(self.c, "admin/reference-settings", pinToken="fixture").status_code, 400)
            self.assertEqual(model.settings()["board"], board)
            self.assertFalse(model.settings()["pinToken"])
            self.assertEqual(post(self.c, "admin/reference-settings", pinToken="fixture", pinRights="内部参考").status_code, 200)
            self.assertEqual(post(self.c, "admin/reference-settings", pinToken="").status_code, 200)
            self.assertTrue(self.c.get("/api/admin").json["settings"]["hasPinToken"])
            self.assertEqual(post(self.c, "admin/reference-settings", clearPinToken=True).status_code, 200)
            self.assertFalse(model.settings()["pinToken"])


    def test_four_independent_capabilities_and_secret_retention(self):
        from server import model, providers
        self.admin()
        platform = 'custom-' + uuid.uuid4().hex
        try:
            for kind in providers.KINDS:
                payload = dict(id=platform,label='独立连接测试',capability=kind,url=f'https://{kind}.example/v1/chat/completions',model='fixture-'+kind,key='private-'+kind,protocol=providers.PROTOCOLS[kind][0])
                self.assertEqual(post(self.c,'admin/model-platform',**payload).status_code,200)
                self.assertEqual(post(self.c,'admin/model-platform',**{**payload,'key':''}).status_code,200)
            self.assertEqual(post(self.c,'admin/model-routes',**dict.fromkeys(providers.KINDS,platform)).status_code,200)
            for kind in providers.KINDS:
                self.assertEqual(model.route(kind)['key'],'private-'+kind)
                self.assertEqual(model.route(kind)['url'],f'https://{kind}.example/v1/chat/completions')
                self.assertNotIn('private-'+kind,self.c.get('/api/admin').text)
            self.assertEqual(post(self.c,'admin/model-platform',**{**payload,'url':'https://changed.example/v1/tasks','key':''}).status_code,400)
            self.assertEqual(post(self.c,'admin/model-platform',id='deepseek',capability='image',url='https://example.com/images/generations',model='deepseek-chat').status_code,400)
            self.assertEqual(post(self.c,'admin/model-platform',**{**payload,'capability':'image','protocol':'images','model':'deepseek-chat'}).status_code,400)
            post(self.c,'admin/model-routes',**dict.fromkeys(providers.KINDS,'local-rules'))
            self.assertTrue(all(model.route(k)['model']=='' for k in providers.KINDS))
        finally:
            with studio.db(True) as c:
                c.execute('DELETE FROM model_route')
                c.execute('DELETE FROM model_provider WHERE id=?',(platform,))

    def test_catalog_optional_release_dates_prices_and_cached_enforcement(self):
        from server import model_tools as mt, model_catalog as catalog, providers
        self.admin()
        platform = "custom-" + uuid.uuid4().hex
        payload = dict(id=platform, capability="text", baseUrl="https://release.example/v1", key="fixture")
        rows = [
            dict(id="old", release_date="2025-12-31"),
            dict(id="boundary", release_date="2026-01-01"),
            dict(id="unknown"),
            dict(id="created-only", created=1790000000),
            dict(id="future", release_date="9999-01-01"),
            dict(id="invalid", release_date="invalid"),
        ]
        with patch.object(mt, "request_json", return_value=dict(data=rows)):
            result = post(self.c, "admin/sync-models", **payload)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual({m["id"] for m in result.json["models"]}, {r["id"] for r in rows})
        self.assertNotIn("releaseCutoff", result.json)
        with patch.object(mt.PROBES, "submit"):
            for name in ("old", "unknown", "created-only", "future", "invalid"):
                self.assertEqual(post(self.c, "admin/probes", **payload, model=name).status_code, 200)
        self.assertEqual(post(self.c, "admin/model-platform", **payload, model="not-in-catalog").status_code, 400)
        try:
            self.assertEqual(post(self.c, "admin/model-platform", **payload, model="boundary").status_code, 200)
            overview = self.c.get("/api/admin").json["modelPlatforms"]
            connection = next(p for p in overview["platforms"] if p["id"] == platform)["connections"]["text"]
            self.assertEqual({m["id"] for m in connection["catalog"]["models"]}, {r["id"] for r in rows})
            self.assertTrue(connection["selectable"])
            with studio.db(True) as c:
                c.execute("UPDATE model_catalog SET data=? WHERE platform=?",
                          (json.dumps([dict(id="boundary", known=False, kinds=[], created=1790000000)]), platform))
            self.assertEqual(post(self.c, "admin/model-routes", text=platform).status_code, 200)
            with studio.db(True) as c:
                c.execute("UPDATE model_catalog SET data='[]' WHERE platform=?", (platform,))
            self.assertEqual(post(self.c, "admin/model-routes", text=platform).status_code, 400)
        finally:
            with studio.db(True) as c:
                c.execute("DELETE FROM model_route WHERE platform=?", (platform,))
                c.execute("DELETE FROM model_provider WHERE id=?", (platform,))
        verified = catalog.catalog_view([dict(id="bytedance/seedream-v5.5/text-to-image"),
                                         dict(id="bytedance/seedream-v5.5-unverified")])
        self.assertEqual(len(verified["models"]), 2)
        self.assertEqual(catalog.release_metadata(dict(id="created-only", created=1790000000), "https://example.com/models"), {})
        self.assertIn("USD 0.016/张", catalog.atlas_price(dict(type="Image", price=dict(actual=dict(base_price="0.016", unit="image"))))["priceLabel"])
        text_price = catalog.atlas_price(dict(type="Text", price=dict(tiered_price=True,
            actual=dict(input_price="0", output_price="1.2"))))
        self.assertIn("输入 USD 0/百万 tokens", text_price["priceLabel"])
        self.assertIn("阶梯", text_price["priceNote"])
        self.assertIn("单位待核实", catalog.atlas_price(dict(type="Video", price=dict(actual=dict(base_price="0.134"))))["priceLabel"])
        self.assertEqual(catalog.atlas_price(dict(type="Image", price=dict(actual=dict(base_price="NaN")))), {})

    def test_atlas_catalog_and_base_url_protocols(self):
        from server import model_tools as mt, providers
        self.admin()
        for base in ("https://api.atlascloud.ai", "https://api.atlascloud.ai/v1",
                     "https://api.atlascloud.ai/api/v1"):
            for kind, path in [("text", "/v1/chat/completions"), ("vision", "/v1/chat/completions"),
                               ("image", "/v1/images/generations"), ("video", "/api/v1/model/generateVideo")]:
                cfg = providers.resolve_base(dict(id="atlas", capability=kind, baseUrl=base), None)
                self.assertEqual(cfg["url"], "https://api.atlascloud.ai" + path)
                self.assertEqual(mt.models_endpoint(cfg), "https://api.atlascloud.ai/api/v1/models")
        rows = [
            dict(model="writer", type="Text", input_modalities=["text"], supported_protocols=["openai.chat.completions"]),
            dict(model="review", type="Text", input_modalities=["text", "image"], supported_protocols=["openai.chat.completions"]),
            dict(model="image", type="Image", categories=["TEXT-TO-IMAGE"]),
            dict(model="video", type="Video", categories=["TEXT-TO-VIDEO"]),
            dict(model="hidden", type="Image", categories=["TEXT-TO-IMAGE"], display_console=False),
            dict(model="audio", type="Audio"),
        ]
        rows = [{**row, "release_date":"2026-01-01"} for row in rows]
        payload = dict(id="atlas", capability="image", baseUrl="https://api.atlascloud.ai/api/v1", key="secret")
        with patch.object(mt, "request_json", return_value=dict(code=200, data=rows)) as remote:
            result = post(self.c, "admin/sync-models", **payload)
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(remote.call_args.args[0]["key"], "")
        self.assertEqual(remote.call_args.args[1], "https://api.atlascloud.ai/api/v1/models")
        indexed = {m["id"]: m for m in result.json["models"]}
        self.assertEqual(indexed["review"]["kinds"], ["text", "vision"])
        self.assertEqual(indexed["image"]["kinds"], ["image"])
        self.assertEqual(indexed["video"]["kinds"], ["video"])
        self.assertNotIn("hidden", indexed)
        self.assertTrue(indexed["audio"]["known"])
        self.assertEqual(indexed["audio"]["kinds"], [])
        with patch.object(mt.PROBES, "submit") as queue:
            result = post(self.c, "admin/probes", **payload, model="image")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(queue.call_args.args[-1]["url"], "https://api.atlascloud.ai/v1/images/generations")
        self.assertEqual(queue.call_args.args[-1]["key"], "secret")

    def test_platform_catalog_reused_across_categories_and_multiple_platforms(self):
        from server import model_tools as mt, providers
        self.admin()
        platforms = ["custom-" + uuid.uuid4().hex for _ in range(2)]
        models = [dict(id="writer", domain="LLM"), dict(id="picture", domain="ImageGeneration"),
                  dict(id="reviewer", domain="VLM"), dict(id="movie", domain="VideoGeneration"),
                  dict(id="other", capabilities=["vendor-specific"])]
        models = [{**row, "release_date":"2026-01-01"} for row in models]
        try:
            for index, platform in enumerate(platforms):
                payload = dict(id=platform, label="平台 " + str(index), capability="text",
                               baseUrl=f"https://platform-{index}.example/v1", key=f"private-{index}")
                with patch.object(mt, "request_json", return_value=dict(data=models)):
                    self.assertEqual(post(self.c, "admin/sync-models", **payload).status_code, 200)
                self.assertEqual(post(self.c, "admin/model-platform", **payload, model="writer").status_code, 200)
                overview = self.c.get("/api/admin").json["modelPlatforms"]
                saved = next(p for p in overview["platforms"] if p["id"] == platform)
                for kind, name in [("image", "picture"), ("vision", "reviewer"), ("video", "movie")]:
                    connection = saved["connections"][kind]
                    self.assertTrue(connection["hasKey"])
                    self.assertEqual(connection["baseUrl"], payload["baseUrl"])
                    self.assertEqual(len(connection["catalog"]["models"]), 5)
                    pick = {**payload, "capability":kind, "key":"", "model":name}
                    with patch.object(mt.PROBES, "submit") as queue:
                        result = post(self.c, "admin/probes", **pick)
                        self.assertEqual(result.status_code, 200, result.json)
                        self.assertEqual(queue.call_args.args[-1]["key"], payload["key"])
                        self.assertEqual(queue.call_args.args[-1]["model"], name)
                    self.assertEqual(post(self.c, "admin/model-platform", **pick).status_code, 200)
                self.assertFalse(next(m for m in saved["connections"]["image"]["catalog"]["models"] if m["id"] == "other")["known"])
            self.assertEqual(post(self.c, "admin/model-routes", text=platforms[0], image=platforms[1],
                                  vision=platforms[0], video=platforms[1]).status_code, 200)
            self.assertEqual(providers.connection("image")["provider"], platforms[1])
            self.assertEqual(providers.connection("video")["model"], "movie")
            self.assertEqual(providers.connection("text")["provider"], platforms[0])
            self.assertNotIn("private-", self.c.get("/api/admin").text)
            with patch.object(mt, "request_json") as remote:
                result = post(self.c, "admin/probes", id=platforms[0], capability="image",
                              baseUrl="https://changed.example/v1", model="picture", key="")
                self.assertEqual(result.status_code, 400)
                remote.assert_not_called()
        finally:
            with studio.db(True) as c:
                for platform in platforms:
                    c.execute("DELETE FROM model_route WHERE platform=?", (platform,))
                    c.execute("DELETE FROM model_provider WHERE id=?", (platform,))

    def test_base_url_model_selection_and_activation(self):
        from server import model_tools as mt, providers
        self.admin()
        platform = "custom-" + uuid.uuid4().hex
        base = "https://gateway.example/proxy/v1"
        payload = dict(id=platform, capability="text", baseUrl=base + "/", key="test-private")
        version = self.c.get("/api/admin").json["modelPlatforms"]["routeVersion"]
        save = dict(**payload, model="chosen", expectedVersion=version, activate=True)
        try:
            self.assertEqual(post(self.c, "admin/model-platform", **save).status_code, 400)
            with patch.object(mt, "request_json", return_value=dict(data=[dict(id="chosen", release_date="2026-01-01"), dict(id="newer", release_date="2026-01-01")])) as remote:
                result = post(self.c, "admin/sync-models", **payload)
                self.assertEqual(result.status_code, 200, result.json)
                self.assertEqual(remote.call_args.args[1], base + "/models")
            for change in [dict(key="other"), dict(baseUrl="https://other.example/v1"), dict(model="removed")]:
                self.assertEqual(post(self.c, "admin/probes", **{**save, **change}).status_code, 400)
            with patch.object(mt.PROBES, "submit") as queue:
                self.assertEqual(post(self.c, "admin/probes", **save).status_code, 200)
                cfg = queue.call_args.args[-1]
                self.assertEqual((cfg["url"], cfg["key"], cfg["model"]), (base + "/chat/completions", payload["key"], "chosen"))
            self.assertEqual(post(self.c, "admin/model-platform", **save).status_code, 200)
            self.assertEqual(providers.connection("text")["model"], "chosen")
            self.assertEqual(post(self.c, "admin/model-platform", **{**save, "model":"newer"}).status_code, 400)
            self.assertEqual(providers.connection("text")["model"], "chosen")
            with patch.object(mt, "request_json", return_value=dict(data=[dict(id="newer", release_date="2026-01-01")])) as remote:
                self.assertEqual(post(self.c, "admin/sync-models", **{**payload, "key":""}).status_code, 200)
                self.assertEqual(remote.call_args.args[0]["key"], payload["key"])
            self.assertEqual(post(self.c, "admin/probes", **save).status_code, 400)
        finally:
            with studio.db(True) as c:
                c.execute("DELETE FROM model_route WHERE platform=?", (platform,))
                c.execute("DELETE FROM model_provider WHERE id=?", (platform,))

    def test_base_url_expands_capability_endpoints_and_preserves_legacy_settings(self):
        from server import model_tools as mt, providers
        for platform, kind, base, endpoint, catalog in [
            ("custom", "edit", "/proxy/v1", "/proxy/v1/images/edits", "/proxy/v1/models"),
            ("ark", "video", "/api/v3", "/api/v3/contents/generations/tasks", "/api/v3/models"),
            ("atlas", "video", "/v1", "/api/v1/model/generateVideo", "/v1/models"),
            ("bailian", "video", "/compatible-mode/v1", "/api/v1/services/aigc/video-generation/video-synthesis", "/api/v1/models"),
        ]:
            host = "https://gateway.example"
            with self.subTest(platform=platform):
                cfg = providers.resolve_base(dict(id=platform, capability=kind, baseUrl=host + base), None)
                self.assertEqual(cfg["url"], host + endpoint)
                self.assertEqual(mt.models_endpoint(cfg), host + catalog)
        old = dict(url="https://gateway.example/legacy", protocol="chat", modelsUrl="https://gateway.example/catalog")
        cfg = providers.resolve_base(dict(id="custom", capability="text", baseUrl=providers.connection_base(old)), old)
        self.assertEqual((cfg["url"], cfg["modelsUrl"]), (old["url"], old["modelsUrl"]))

    def test_live_model_catalog_pagination_capabilities_and_failed_sync(self):
        from server import model_tools as mt
        from urllib.error import HTTPError
        self.admin()
        payload = dict(id='custom-'+uuid.uuid4().hex,capability='image',url='https://catalog.example/v1/images/generations',key='catalog-private',model='')
        self.assertEqual(post(studio.app.test_client(),'admin/sync-models',**payload).status_code,403)
        replies = [dict(data=[dict(id='text-only',domain='LLM'),dict(id='image-model',modalities=dict(input_modalities=['text'],output_modalities=['image']))],has_more=True,last_id='image-model'),dict(data=[dict(id='manual-model')],has_more=False)]
        for reply in replies:
            for row in reply['data']:
                row['release_date'] = "2026-01-01"
        with patch.object(mt,'request_json',side_effect=replies) as remote:
            response = post(self.c,'admin/sync-models',**payload)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(remote.call_args_list[1].args[1],'https://catalog.example/v1/models?after=image-model')
        self.assertEqual(remote.call_args.args[0]['key'],'catalog-private')
        rows = {r['id']:r for r in response.json['models']}
        self.assertEqual(rows['text-only']['kinds'],['text'])
        self.assertEqual(rows['image-model']['kinds'],['image'])
        self.assertFalse(rows['manual-model']['known'])
        self.assertNotIn('catalog-private',response.text)
        with patch.object(mt,'request_json',side_effect=HTTPError(payload['url'],403,'denied',{},None)):
            self.assertEqual(post(self.c,'admin/sync-models',**payload).status_code,400)
        with studio.db() as c:
            self.assertEqual(len(json.loads(c.execute('SELECT data FROM model_catalog WHERE platform=?',(payload['id'],)).fetchone()[0])),3)
        with patch.object(mt,'request_json') as remote:
            self.assertEqual(post(self.c,'admin/sync-models',**{**payload,'modelsUrl':'https://elsewhere.example/models'}).status_code,400)
            remote.assert_not_called()
        with patch.object(mt,'request_json',side_effect=[dict(output=dict(total=2,models=[dict(model='qwen-text',release_date='2026-01-01',capabilities=['TG'])])),dict(output=dict(total=2,models=[dict(model='qwen-vision',release_date='2026-01-01',capabilities=['TG','VU'])]))]) as remote:
            result = mt.sync_models('text',dict(provider='custom',url='https://workspace.cn-beijing.maas.aliyuncs.com/api/v1/chat/completions',key='',model=''))
        self.assertEqual(next(r for r in result['models'] if r['id']=='qwen-vision')['kinds'],['text','vision'])
        self.assertIn('page_no=2',remote.call_args.args[1])

    def test_capability_probes_validate_actual_outputs_and_authentication(self):
        import base64
        from server import model_tools as mt
        self.admin()
        payload = dict(id='custom-'+uuid.uuid4().hex,capability='text',url='https://probe.example/v1/chat/completions',model='probe-text',key='probe-private')
        def inline(fn,*args): fn(*args)
        with patch.object(mt.PROBES,'submit',side_effect=inline), patch.object(mt.model,'chat_request',return_value=dict(ok=True)) as request:
            created = post(self.c,'admin/probes',**payload).json
        result = self.c.get('/api/admin/probes/'+created['id'])
        self.assertEqual(result.json['state'],'complete',result.json)
        self.assertEqual(request.call_args.args[0]['key'],'probe-private')
        self.assertNotIn('probe-private',result.text)
        self.assertNotIn('signature',result.json)
        self.assertEqual(studio.app.test_client().get('/api/admin/probes/'+created['id']).status_code,403)
        with patch.object(mt.PROBES,'submit',side_effect=inline), patch.object(mt.model,'chat_request',return_value=dict(color='wrong')):
            created = post(self.c,'admin/probes',**{**payload,'capability':'vision'}).json
        failed = self.c.get('/api/admin/probes/'+created['id']).json
        self.assertEqual(failed['state'],'failed')
        def recognize(cfg,name,messages,*args):
            raw=messages[0]['content'][1]['image_url']['url'].split(',')[1]
            pixel=Image.open(io.BytesIO(base64.b64decode(raw))).getpixel((20,20))
            colors={'red':(255,0,0),'green':(0,128,0),'blue':(0,0,255),'yellow':(255,255,0)}
            return dict(color=min(colors,key=lambda color:sum((a-b)**2 for a,b in zip(pixel,colors[color]))))
        with patch.object(mt.PROBES,'submit',side_effect=inline), patch.object(mt.model,'chat_request',side_effect=recognize):
            self.assertEqual(post(self.c,'admin/probes/'+created['id']+'/retry',**{**payload,'capability':'vision'}).status_code,200)
        self.assertEqual(self.c.get('/api/admin/probes/'+created['id']).json['state'],'complete')
        image = io.BytesIO();Image.new('RGB',(512,512),'green').save(image,format='PNG')
        with patch.object(mt.PROBES,'submit',side_effect=inline), patch.object(mt,'request_json',return_value=dict(data=[dict(b64_json=base64.b64encode(image.getvalue()).decode())])):
            created=post(self.c,'admin/probes',**{**payload,'capability':'image','url':'https://probe.example/v1/images/generations'}).json
        result=self.c.get('/api/admin/probes/'+created['id']).json
        self.assertEqual(result['state'],'complete',result)
        with self.c.get(result['preview']) as media:
            self.assertEqual(media.mimetype,'image/png')
        self.assertEqual(studio.app.test_client().get(result['preview']).status_code,403)

    def test_cloud_video_task_resume_and_actual_decoding(self):
        import shutil
        from pathlib import Path
        from server import video_api as video
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            source=root/'fixture.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x320:rate=24','-t','1','-pix_fmt','yuv420p',str(source)],check=True)
            cfg=dict(provider='custom',url='https://video.example/tasks',model='fixture-video',key='video-private',protocol='ark-video')
            plan=dict(output=dict(width=320,height=320),coordination=dict(product='茶饮',concept='测试'))
            folder=root/'probe'
            with patch.dict(os.environ,{'TRUPIC_DAILY_VIDEO_CALLS':'0'}):
                with self.assertRaisesRegex(ValueError,'上限'):
                    video.prepare_background(folder,plan,dict(storyboard=[]),cfg)
            self.assertFalse((folder/'video-task.json').exists())
            with patch.object(video,'request_json',side_effect=[dict(id='task-1')]+[dict(status='running')]*120) as remote, patch.object(video.time,'sleep'):
                with self.assertRaisesRegex(ValueError,'同一任务'):
                    video.prepare_background(folder,plan,dict(storyboard=[]),cfg)
            self.assertEqual(sum(len(c.args)>2 for c in remote.call_args_list),1)
            with patch.object(video.time, 'sleep'), patch.object(video,'request_json',side_effect=[TimeoutError(),dict(status='succeeded',content=dict(video_url='https://cdn.example/video.mp4'))]) as remote, patch.object(video,'download',side_effect=lambda url,dest:shutil.copy(source,dest)):
                frames=video.prepare_background(folder,plan,dict(storyboard=[]),cfg)
            self.assertEqual(len(list(frames.glob('*.jpg'))),216)
            self.assertEqual(remote.call_count,2)
            self.assertEqual(remote.call_args_list[0],remote.call_args_list[1])
            self.assertEqual(remote.call_args.args[1],cfg['url']+'/task-1')
            self.assertNotIn('video-private',(folder/'video-task.json').read_text())

    def test_auto_creation_uses_shared_text_and_selected_image_service(self):
        import base64
        from server import providers, model
        self.admin()
        q,_=self.bundle_plan()
        asset=studio.quotes.loads(q['quote'])['specs'][0]['asset']
        q=post(self.c,'creations/plan',asset=asset,brief='抹茶新品上新组图，48元/罐').json
        text_id,image_id=('custom-'+uuid.uuid4().hex for _ in range(2))
        try:
            with studio.db(True) as c:
                for kind,platform in [('text',text_id),('image',image_id)]:
                    providers.save(c,'test',dict(id=platform,label=kind,capability=kind,url=f'https://{kind}.example/v1/'+('chat/completions' if kind=='text' else 'images/generations'),model='fixture-'+kind,key='private-'+kind))
                providers.select(c,'test',dict(text=text_id,image=image_id,vision='local-rules',video='local-rules'))
            stream=io.BytesIO();Image.new('RGB',(720,720),'#aabb99').save(stream,format='PNG')
            def remote(request,timeout):
                payload=json.loads(request.data)
                if payload['model'] == 'fixture-text':
                    return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps({'method': 'moment'})}}]}).encode())
                self.assertEqual(request.get_header('Authorization'),'Bearer private-image')
                self.assertEqual(payload['model'],'fixture-image')
                return io.BytesIO(json.dumps(dict(data=[dict(b64_json=base64.b64encode(stream.getvalue()).decode())])).encode())
            draft=dict(title='一口清新',body='抹茶饮品，48元/罐',cta='试试这杯',engine='fixture-text',review={})
            reference = studio.quotes.loads(q["quote"])["items"][0]["spec"]["replacement"]
            with patch("server.copy_choices.write_options", return_value=[{**reference, **draft}, reference]):
                chosen = post(self.c, "copy-options", quote=q["quote"]).json["options"][0]["token"]
            with patch('server.auto_pipeline.generate_copy',side_effect=AssertionError("selected copy must be reused")) as text_call, patch('urllib.request.urlopen',side_effect=remote) as images:
                response=post(self.c,'creations',copyChoice=chosen,quote=q['quote'],confirmedCost=q['cost'],requestKey=uuid.uuid4().hex)
                self.assertEqual(response.status_code,200,response.json)
                group=response.json
                for item in group['items']:
                    finished=self.finish(item['job'])
                    self.assertEqual(finished['state'],'complete',finished)
            text_call.assert_not_called()
            models = [json.loads(call.args[0].data)["model"] for call in images.call_args_list]
            self.assertEqual(models.count("fixture-image"), 3)
            self.assertIn("fixture-text", models)
            result=self.c.get('/api/creations/'+group['id']).json
            self.assertEqual(result['title'],'一口清新')
        finally:
            with studio.db(True) as c:
                c.execute('DELETE FROM model_route')
                c.execute('DELETE FROM model_provider WHERE id IN (?,?)',(text_id,image_id))

    def test_cloud_video_creation_composites_and_reviews_all_frames(self):
        import shutil
        from pathlib import Path
        from server import video_api as video, providers
        q,_=self.bundle_plan()
        asset=studio.quotes.loads(q['quote'])['specs'][0]['asset']
        q=post(self.c,'creations/plan',asset=asset,brief='抹茶饮品上新，只要9秒短视频，48元/罐').json
        platform='custom-'+uuid.uuid4().hex
        try:
            with studio.db(True) as c:
                providers.save(c,'test',dict(id=platform,label='视频测试',capability='video',url='https://video.example/tasks',model='fixture-video',key='video-private'))
                providers.select(c,'test',dict(video=platform,text='local-rules',image='local-rules',vision='local-rules'))
            with tempfile.TemporaryDirectory() as directory:
                source=Path(directory)/'source.mp4'
                subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=0xadbfa3:size=360x640:rate=24','-vf',"drawbox=x=20:y=100:w=50:h=50:color=white:t=fill",'-t','1','-pix_fmt','yuv420p',str(source)],check=True)
                def respond(cfg,url,payload=None):
                    return dict(id='task-render') if payload else dict(status='succeeded',content=dict(video_url='https://cdn.example/video.mp4'))
                with patch.object(video,'request_json',side_effect=respond), patch.object(video,'download',side_effect=lambda url,dest:shutil.copy(source,dest)):
                    group=submit_with_copy(self.c,'creations',quote=q['quote'],confirmedCost=q['cost'],requestKey=uuid.uuid4().hex).json
                    for item in group['items']:
                        done=self.finish(item['job'])
                        self.assertEqual(done['state'],'complete',done)
                item=next(i for i in group['items'] if i['role']=='motion')
                result=self.c.get('/api/jobs/'+item['job']).json
                work=self.c.get('/api/works/'+result['work']).json['versions'][0]
                self.assertFalse(work.get('openDesignSource'))
                self.assertEqual(len(work['storyboard']),3)
                with self.c.get(work['download']) as download:
                    self.assertGreater(len(download.data),10000)
        finally:
            with studio.db(True) as c:
                c.execute('DELETE FROM model_route')
                c.execute('DELETE FROM model_provider WHERE id=?',(platform,))

    def test_admin_password_change_and_session_revocation(self):
        payload = dict(currentPassword=studio.ADMIN, newPassword="测试管理密码2026", confirmPassword="测试管理密码2026")
        self.assertEqual(post(self.c, "admin/password", **payload).status_code, 403)
        self.admin()
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(post(other, "admin/login", password=studio.ADMIN).status_code, 200)
        try:
            self.assertEqual(post(self.c, "admin/password", **{**payload, "currentPassword": "wrong"}).status_code, 403)
            self.assertEqual(post(self.c, "admin/password", **{**payload, "confirmPassword": "different"}).status_code, 400)
            self.assertEqual(post(self.c, "admin/password", **{**payload, "newPassword": "short", "confirmPassword": "short"}).status_code, 400)
            self.assertEqual(post(self.c, "admin/password", **payload).status_code, 200)
            self.assertTrue(self.c.get("/api/admin/session").json["superuser"])
            self.assertFalse(other.get("/api/admin/session").json["superuser"])
            self.assertEqual(other.get("/api/admin").status_code, 403)
            self.assertEqual(post(other, "admin/login", password=studio.ADMIN).status_code, 403)
            self.assertEqual(post(other, "admin/login", password=payload["newPassword"]).status_code, 200)
            with studio.db() as c:
                stored = c.execute("SELECT password_hash FROM admin_auth WHERE id=1").fetchone()[0]
                self.assertNotIn(payload["newPassword"], stored)
                self.assertTrue(studio.check_password_hash(stored, payload["newPassword"]))
                logs = str([tuple(row) for row in c.execute("SELECT action,target FROM audit")])
                self.assertNotIn(payload["newPassword"], logs)
            with patch.dict(os.environ, {"TRUPIC_ADMIN_KEY": "test-deployment-managed-key"}):
                self.assertFalse(self.c.get("/api/admin/session").json["superuser"])
                self.assertEqual(post(self.c, "admin/login", password="test-deployment-managed-key").status_code, 200)
                self.assertTrue(self.c.get("/api/admin").json["adminAuth"]["environmentManaged"])
                self.assertEqual(post(self.c, "admin/password", **payload).status_code, 400)
        finally:
            with studio.db(True) as c:
                c.execute("DELETE FROM admin_auth")

    def test_merchant_selects_reviewed_poster_copy_before_any_job(self):
        brief = "给璟澜院厨房发朋友圈，周末想看样板间可以找我约个时间，做张海报。"
        q = post(self.c, "creations/plan", brief=brief).json
        self.assertTrue(q["requiresCopyChoice"])
        payload = dict(quote=q["quote"], confirmedCost=q["cost"], requestKey=uuid.uuid4().hex)
        options = [
            dict(title="今天你切菜，我来摆盘", body="璟澜院样板间厨房。", cta="周末约着来厨房，比比两个人并肩站在哪儿最顺手。", shareTo="一起做饭的人", reply="那洗碗归谁？"),
            dict(title="晚饭做好前，先陪我聊会儿", body="璟澜院的厨房。", cta="约个时间带做饭搭子来，看看从切菜到摆盘要走几步。", shareTo="伴侣", reply="我正好想跟你说件事。"),
            dict(title="免费送厨房", body="不实的优惠", cta="", shareTo="朋友", reply="真的？"),
        ]
        def ask(prompt, inputs, tokens):
            self.assertIn("社交货币", prompt)
            self.assertIn("高端、奢侈品、地产", prompt)
            if "独立审稿人" in prompt:
                self.assertEqual(len(inputs["候选"]), 2)
                return {"approved": [0, 1], "hooks": [
                    {"index": 0, "hookFact": "厨房", "hookLine": "两个人并肩站在哪儿最顺手"},
                    {"index": 1, "hookFact": "厨房", "hookLine": "从切菜到摆盘要走几步"},
                ]}, "test-writer"
            return {"options": options}, "test-writer"
        with patch("server.model.route", return_value=dict(model="test-writer", url="", provider="test")), patch("server.model.ask", side_effect=ask) as writer:
            choices = post(self.c, "copy-options", quote=q["quote"]).json["options"]
        self.assertEqual(writer.call_count, 2)
        self.assertEqual(len(choices), 2)
        self.assertEqual(post(self.c, "creations", **payload).status_code, 400)
        self.assertEqual(post(self.c, "creations", **payload, copyChoice="invented").status_code, 400)
        other = post(self.c, "creations/plan", brief=brief + "用横版。").json
        self.assertEqual(post(self.c, "creations", **{**payload, "quote":other["quote"]}, copyChoice=choices[1]["token"]).status_code, 400)
        self.assertFalse(self.state()["jobs"])
        self.assertEqual(self.state()["credits"], 120)
        with patch("server.auto_pipeline.generate_copy", side_effect=AssertionError("selection must be final")):
            group = post(self.c, "creations", **payload, copyChoice=choices[1]["token"]).json
            for item in group["items"]:
                self.assertEqual(self.finish(item["job"])["state"], "complete")
                version = self.c.get("/api/works/" + item["work"]).json["versions"][0]
                for field in ("title", "body", "cta"):
                    self.assertEqual(version[field], choices[1][field])
        repeat = post(self.c, "creations", **payload, copyChoice=choices[1]["token"]).json
        self.assertEqual(repeat["id"], group["id"])

    def test_auto_creation_routing_and_shared_facts(self):
        from server.auto_creation import route_request, factual_lines
        self.assertEqual(route_request('只要文案，不要视频')['roles'], ['copy'])
        self.assertEqual(route_request('只要视频')['roles'], ['copy', 'motion'])
        self.assertEqual(route_request('只要主图和卖点图')['roles'], ['copy', 'hero', 'benefit'])
        self.assertEqual(route_request('做图片和视频')['roles'], ['copy', 'poster', 'motion'])
        self.assertEqual(route_request('一张海报，不要视频')['roles'], ['copy', 'poster'])
        self.assertEqual(route_request('新品上新组图，配一个短视频')['roles'], ['copy', 'hero', 'benefit', 'scene', 'motion'])
        self.assertIn('unsupported', route_request('做一个网站'))
        self.assertEqual(factual_lines('净含量100g，9秒短视频，主标题写成「春山」', '', {}), ['净含量100g'])
        q, _ = self.bundle_plan(cutout=True)
        asset = studio.quotes.loads(q['quote'])['specs'][0]['asset']
        with patch.object(studio.model, 'chat_request', side_effect=AssertionError('No API')):
            result = post(self.c, 'creations/plan', asset=asset, brief='抹茶新品上新组图，48元/罐，净含量100g，可搭配牛奶冲调。再配一条9秒短视频。主标题写成「给牛奶加一点春山」').json
        self.assertTrue(result['ready'], result)
        self.assertEqual(result['cost'], 28)
        specs = studio.quotes.loads(result['quote'])['items']
        self.assertEqual([i['role'] for i in specs], ['copy', 'hero', 'benefit', 'scene', 'white', 'motion'])
        shared = specs[0]['spec']['plan']['coordination']
        for item in specs:
            s = item['spec']
            self.assertEqual(s['plan']['coordination'], shared)
            self.assertEqual(s['replacement']['body'], '48元/罐；净含量100g；可搭配牛奶冲调')
            self.assertEqual(s['assetMode'], 'cutout')
        missing = post(self.c, 'creations/plan', asset=asset, brief='帮我做促销海报').json
        self.assertFalse(missing['ready'])
        self.assertEqual(len(missing['questions']), 3)
        completed = post(self.c, 'creations/plan', asset=asset, brief='帮我做促销海报', facts='买一送一，本周末，全场适用，无其他限制').json
        self.assertTrue(completed['ready'], completed)
        other = studio.app.test_client()
        other.get('/api/state')
        self.assertEqual(post(other, 'creations/plan', asset=asset, brief='上新组图').status_code, 404)

    def test_auto_creation_retry_billing_and_zip(self):
        q, _ = self.bundle_plan()
        asset = studio.quotes.loads(q['quote'])['specs'][0]['asset']
        q = post(self.c, 'creations/plan', asset=asset, brief='抹茶新品上新组图，48元/罐').json
        self.assertEqual(q['cost'], 12)  # opaque input cannot gain an unreviewed white image
        payload = dict(quote=q['quote'], confirmedCost=q['cost'], requestKey=uuid.uuid4().hex)
        real = studio.render
        def fail_benefit(folder, plan, *args, **kwargs):
            if plan.get('bundleRole') == 'benefit':
                raise ValueError('测试独立重试')
            return real(folder, plan, *args, **kwargs)
        with patch.object(studio, 'render', side_effect=fail_benefit), patch.object(studio.model, 'chat_request', side_effect=AssertionError('No API')):
            pack = submit_with_copy(self.c, 'creations', **payload).json
            self.assertEqual(pack['requestKey'], payload['requestKey'])
            self.assertEqual(submit_with_copy(self.c, 'creations', **payload).json['id'], pack['id'])
            states = [self.finish(item['job'])['state'] for item in pack['items']]
        self.assertEqual(states, ['complete', 'complete', 'failed', 'complete'])
        self.assertEqual(self.state()['credits'], 112)
        self.assertEqual(self.c.get(pack['download']).status_code, 400)
        failed = pack['items'][2]['job']
        with patch.object(studio.model, 'chat_request', side_effect=AssertionError('No API')):
            post(self.c, 'jobs/' + failed + '/retry')
            self.assertEqual(self.finish(failed)['state'], 'complete')
        post(self.c, 'jobs/' + failed + '/retry')
        self.assertEqual(self.state()['credits'], 108)
        finished = self.c.get('/api/creations/' + pack['id']).json
        self.assertTrue(finished['complete'])
        self.assertIn('48元/罐', finished['items'][0]['text'])
        with zipfile.ZipFile(io.BytesIO(self.c.get(pack['download']).data)) as z:
            self.assertEqual(len(z.namelist()), 4)
        other = studio.app.test_client()
        other.get('/api/state')
        self.assertEqual(other.get(pack['download']).status_code, 404)

    def test_bundle_atomic_creation_retry_and_zip(self):
        q, payload = self.bundle_plan()
        self.assertEqual(q["roles"], ["主图", "卖点图", "场景图"])
        real_render = studio.render
        def fail_benefit(folder, plan, *args, **kwargs):
            if plan.get("bundleRole") == "benefit":
                raise ValueError("测试单张失败")
            return real_render(folder, plan, *args, **kwargs)
        with patch.object(studio, "render", side_effect=fail_benefit), patch.object(studio.model, "chat_request", side_effect=AssertionError("素材包不应调用 API")):
            pack = submit_with_copy(self.c, "bundles", **payload).json
            self.assertEqual(submit_with_copy(self.c, "bundles", **payload).json["id"], pack["id"])
            states = [self.finish(i["job"]) for i in pack["items"]]
        self.assertEqual([s["state"] for s in states], ["complete", "failed", "complete"], states)
        self.assertEqual(self.state()["credits"], 112)
        self.assertEqual(self.c.get(pack["download"]).status_code, 400)
        failed = pack["items"][1]["job"]
        post(self.c, "jobs/" + failed + "/retry")
        self.assertEqual(self.finish(failed)["state"], "complete")
        post(self.c, "jobs/" + failed + "/retry")
        self.assertEqual(self.state()["credits"], 108)
        finished = self.c.get('/api/bundles/' + pack['id']).json
        self.assertTrue(finished['complete'])
        with zipfile.ZipFile(io.BytesIO(self.c.get(pack['download']).data)) as z:
            self.assertEqual(z.namelist(), ['01-主图.png','02-卖点图.png','03-场景图.png'])
            images = [z.read(name) for name in z.namelist()]
            self.assertEqual(len(set(images)), 3)
        other = studio.app.test_client()
        self.assertEqual(other.get('/api/bundles/' + pack['id']).status_code, 404)
        self.assertEqual(other.get(pack['download']).status_code, 404)
        self.assertEqual(submit_with_copy(other, 'bundles', **{**payload, 'requestKey': uuid.uuid4().hex}).status_code, 403)

    def test_bundle_cutout_white_background(self):
        q, payload = self.bundle_plan(cutout=True)
        self.assertEqual(q['roles'][-1], '白底图')
        self.assertEqual(q['cost'], 16)
        pack = submit_with_copy(self.c, 'bundles', **payload).json
        for item in pack['items']:
            result = self.finish(item['job'])
            self.assertEqual(result['state'], 'complete', result)
        finished = self.c.get('/api/bundles/' + pack['id']).json
        white = self.c.get(finished['items'][-1]['preview']).data
        with Image.open(io.BytesIO(white)) as im:
            self.assertEqual(im.getpixel((0, 0)), (255,255,255))
        self.assertEqual(self.state()['credits'], 104)

    def test_all_creative_skill_deliveries(self):
        for skill in ("promotion", "social", "live", "brand", "mockup", "angles", "motion"):
            with self.subTest(skill=skill):
                self.setUp()
                q, _ = self.bundle_plan()
                asset = studio.quotes.loads(q["quote"])["specs"][0]["asset"]
                if skill == "brand":
                    response = post(self.c, "brand-kit", name="春山",color="#315744",logo=asset,font="")
                    self.assertEqual(response.status_code,200,response.json)
                request = dict(skill=skill,title="抹茶饮品",benefits="抹茶与牛奶搭配，28元",terms="11月25日至30日，仅限堂食",asset=asset,assetConfirmed=True,ratio="square",resolution=720,sideAsset=asset,backAsset=asset)
                q = post(self.c,"bundles/preview",**request).json
                self.assertIn("quote",q,q)
                with patch.object(studio.model,"chat_request",side_effect=AssertionError("技能不应调用 API")):
                    pack = submit_with_copy(self.c,"bundles",quote=q["quote"],confirmed=True,confirmedCost=q["cost"],requestKey=uuid.uuid4().hex).json
                    for item in pack["items"]:
                        result=self.finish(item["job"])
                        self.assertEqual(result["state"],"complete",(skill,item,result))
                finished=self.c.get('/api/bundles/'+pack['id']).json
                self.assertTrue(finished['complete'])
                response=self.c.get(pack['download'])
                with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
                    self.assertGreaterEqual(len(archive.namelist()),len(pack['items']))
                response.close()
                if skill == "live":
                    response=self.c.get(finished['items'][-1]['preview'])
                    with Image.open(io.BytesIO(response.data)) as im:
                        self.assertEqual(im.mode,"RGBA")
                        self.assertEqual(im.getpixel((0,0))[3],0)
                    response.close()
                if skill == "motion":
                    source=self.c.get('/api/jobs/'+pack['items'][-1]['job']).json['work']
                    q=post(self.c,'bundles/preview',**{**request,'skill':'remake','template':source}).json
                    repack=submit_with_copy(self.c,'bundles',quote=q['quote'],confirmed=True,confirmedCost=q['cost'],requestKey=uuid.uuid4().hex).json
                    result=self.finish(repack['items'][0]['job'])
                    self.assertEqual(result['state'],'complete',result)

    def test_poster_skill_is_executed_and_library_is_admin_only(self):
        self.assertEqual(self.c.get('/api/admin').status_code, 403)
        request = dict(brief='为春山抹茶粉做一张封面海报，标题写成「给牛奶加一点春山」', kind='poster')
        with patch.object(studio.model, 'chat_request', side_effect=AssertionError('不能调用外部 API')):
            response = post(self.c, 'preview', **request)
            self.assertEqual(response.status_code, 200, response.json)
            q = response.json
            plan = studio.quotes.loads(q['quote'])['spec']['plan']
            selected = {s['id'] for s in plan['skillPlan']['skills']}
            self.assertIn('poster_design', selected)
            self.assertIn('cover_design', selected)
            for stage in ('copy', 'image'):
                for instruction in plan['skillPlan']['instructions'][stage]:
                    self.assertIn(instruction, plan['promptBrief']['prompts'][stage])
            job = submit_with_copy(self.c, 'jobs', quote=q['quote'], confirmed=True, confirmedCost=q['cost'], requestKey=uuid.uuid4().hex).json
            result = self.finish(job['id'])
            self.assertEqual(result['state'], 'complete', result)
        with studio.db() as c:
            saved = json.loads(c.execute('SELECT spec FROM version WHERE work=?', (result['work'],)).fetchone()[0])
        self.assertEqual(saved['plan']['skillPlan'], plan['skillPlan'])
        public = self.c.get('/api/works/'+result['work']).json['versions'][0]
        self.assertEqual(public['plan']['skillPlan'], q['plan']['skillPlan'])
        for visible in (q['plan'], public['quality']):
            encoded = json.dumps(visible, ensure_ascii=False)
            for credit in ('审美外挂', 'hiccai-', 'Lovart', ' · 4.1.0'):
                self.assertNotIn(credit, encoded)
        self.admin()
        library = self.c.get('/api/admin').json['skills']
        self.assertTrue(all('source' not in s and 'version' not in s for s in library))
        self.assertTrue(any(s['id']=='poster_design' and s['status']=='integrated' for s in library))
        self.assertTrue(any(s['status']=='reserve' for s in library))
        self.assertNotIn('web_visual', [s['id'] for s in self.c.get('/api/creative-skills').json])

    def test_consent_and_concurrent_replay(self):
        payload = self.plan()
        self.assertEqual(
            submit_with_copy(self.c, "jobs", **{**payload, "confirmed": False}).status_code, 400
        )
        cookie = self.c.get_cookie("trupic_workspace").value

        def submit(_):
            c = studio.app.test_client()
            c.set_cookie("trupic_workspace", cookie)
            return submit_with_copy(c, "jobs", **payload).json["id"]

        with ThreadPoolExecutor(max_workers=3) as ex:
            ids = list(ex.map(submit, range(3)))
        self.assertEqual(len(set(ids)), 1)
        state = self.finish(ids[0])
        self.assertEqual(state["state"], "complete", state)
        self.assertEqual(self.state()["credits"], 116)
        self.assertEqual(len(self.state()["works"]), 1)
        other = studio.app.test_client()
        other.get("/api/state")
        self.assertEqual(other.get("/api/works/" + state["work"]).status_code, 404)
        self.assertEqual(submit_with_copy(other, "jobs", **payload).status_code, 403)

    def test_failure_retry_only_charges_on_success(self):
        with patch.object(studio, "render", side_effect=ValueError("测试制作中断")):
            j = submit_with_copy(self.c, "jobs", **self.plan()).json
            self.assertEqual(self.finish(j["id"])["state"], "failed")
        self.assertEqual(self.state()["credits"], 120)
        with patch.object(
            studio, "generate_copy", side_effect=AssertionError("重试应复用已审文案")
        ):
            post(self.c, "jobs/" + j["id"] + "/retry")
            self.assertEqual(self.finish(j["id"])["state"], "complete")
        post(self.c, "jobs/" + j["id"] + "/retry")
        self.assertEqual(self.state()["credits"], 116)

    @with_text_model
    def test_suggestion_and_versions(self):
        job = submit_with_copy(self.c, "jobs", **self.plan()).json
        self.finish(job["id"])
        url = "works/" + job["work"]
        one = self.c.get("/api/" + url).json["versions"][0]
        j = submit_revision(self.c, url + "/revise", base=1, requestKey=uuid.uuid4().hex).json
        self.assertEqual(self.finish(j["id"])["state"], "complete")
        versions = self.c.get("/api/" + url).json["versions"]
        self.assertEqual(versions[0]["title"], "换个角度和你再见面")
        self.assertNotEqual(versions[0]["title"], versions[1]["title"])
        post(self.c, url + "/restore/1")
        self.assertEqual(self.state()["works"][0]["current"], 1)
        self.assertEqual(self.state()["credits"], 115)

    def test_unclear_material_and_private_access(self):
        stream = io.BytesIO()
        Image.new("RGB", (48, 48), "gray").save(stream, "PNG")
        stream.seek(0)
        r = self.c.post("/api/assets", data={"image": (stream, "blur.png")})
        a = r.json
        self.assertTrue(a["risk"])
        self.assertEqual(
            post(
                self.c,
                "preview",
                brief="为原图制作奶茶海报",
                kind="poster",
                asset=a["id"],
                assetConfirmed=True,
            ).status_code,
            400,
        )
        self.assertEqual(studio.app.test_client().get(a["url"]).status_code, 404)
        self.assertEqual(
            post(
                self.c, "preview", brief="帮我编造优惠价格", kind="poster"
            ).status_code,
            400,
        )
        self.assertEqual(self.state()["credits"], 120)

    @with_text_model
    def test_export_real_video_and_text(self):
        for kind in ["video", "copy"]:
            j = submit_with_copy(self.c, "jobs", **self.plan(kind)).json
            self.assertEqual(self.finish(j["id"])["state"], "complete")
            w = self.c.get("/api/works/" + j["work"]).json["versions"][0]
            out = self.c.get(w["download"])
            self.assertGreater(len(out.data), 30)
            if kind == "video":
                self.assertIn(
                    next(item["detail"] for item in w["quality"] if item["label"] == "短片渲染引擎"),
                    {"HyperFrames", "FFmpeg"},
                )
                source = self.c.get(w["openDesignSource"])
                self.assertEqual(source.status_code, 200)
                self.assertIn("OpenDesign.zip", source.headers["Content-Disposition"])
                with zipfile.ZipFile(io.BytesIO(source.data)) as project:
                    self.assertEqual(project.read("video.mp4"), out.data)
                    html = project.read("index.html").decode("utf-8")
                    self.assertIn('href="video.mp4"', html)
                    self.assertIn('data-fps="24"', html)
                    self.assertIn('id="soundtrack"', html)
                    self.assertIn(w["storyboard"][1]["line"], project.read("captions.srt").decode())
                    for shot in range(1, 4):
                        self.assertIn(f'id="picture-{shot}"', html)
                        self.assertIn(f'id="title-{shot}"', html)
                        self.assertIn(f"assets/title-{shot}.svg", project.namelist())
                source.close()
                other = studio.app.test_client()
                other.get("/api/state")
                self.assertEqual(other.get(w["openDesignSource"]).status_code, 404)
                with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                    f.write(out.data)
                    f.flush()
                    info = json.loads(
                        subprocess.check_output(
                            [
                                "ffprobe",
                                "-v",
                                "error",
                                "-show_streams",
                                "-show_format",
                                "-of",
                                "json",
                                f.name,
                            ]
                        )
                    )
                    self.assertEqual(
                        {s["codec_type"] for s in info["streams"]}, {"audio", "video"}
                    )
                    self.assertAlmostEqual(
                        float(info["format"]["duration"]), 9, places=1
                    )
            else:
                self.assertIn(w["title"], out.data.decode())
            out.close()
        self.assertEqual(self.state()["credits"], 108)

    def test_one_click_auto_grid_and_layout_revision_share_the_same_renderer(self):
        quote, _ = self.bundle_plan(cutout=True)
        asset = studio.quotes.loads(quote["quote"])["specs"][0]["asset"]
        for brief, facts, first, mode in (
            ("抹茶粉新品上新，做一张海报", "净含量100g", "product", "bleed"),
            ("抹茶粉促销，做一张海报", "第二件半价，本周末，仅限到店", "offer", "bleed"),
        ):
            with self.subTest(brief=brief):
                quote = post(self.c, "creations/plan", asset=asset, brief=brief, facts=facts).json
                group = submit_with_copy(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"],
                             requestKey=uuid.uuid4().hex).json
                item = next(i for i in group["items"] if i["kind"] == "poster")
                self.assertEqual(self.finish(item["job"])["state"], "complete")
                url = "works/" + item["work"]
                old = self.c.get("/api/" + url).json["versions"][0]
                self.assertEqual(old["plan"]["design"]["photoLayout"], mode)
                self.assertEqual(old["plan"]["design"]["readingOrder"]["first"], first)
                job = submit_revision(self.c, url + "/revise", base=1, action="layout", requestKey=uuid.uuid4().hex).json
                self.assertEqual(self.finish(job["id"])["state"], "complete")
                new = self.c.get("/api/" + url).json["versions"][0]
                self.assertNotEqual(new["plan"]["design"]["photoLayout"], mode)
                self.assertEqual(new["plan"]["design"]["readingOrder"], old["plan"]["design"]["readingOrder"])
                for version in (old, new):
                    self.assertEqual(version["plan"]["posterArt"]["composition"], "photo-grid")
                    with self.c.get(version["designSource"]) as svg:
                        self.assertIn(b'id="source-photo"', svg.data)
                        self.assertEqual(b'id="picture-frame"' in svg.data, version["plan"]["design"]["photoLayout"] == "framed")
                for field in ("title", "body", "cta", "offer", "terms", "asset"):
                    self.assertEqual(old[field], new[field])

    def test_first_draft_uses_both_photo_and_business_intent(self):
        # Real renderable fixtures; hold the words fixed, then hold the photo fixed.
        assets = {}
        for name in ("hotpot", "beauty", "retail"):
            path = studio.ROOT / "server" / "scenes" / (name + ".webp")
            with path.open("rb") as f, patch.dict(os.environ, TRUPIC_CUTOUT="/missing"):
                assets[name] = self.c.post("/api/assets", data={"image": (f, path.name)}).json["id"]
        ordinary = "店里刚上新了，帮我做一张海报发朋友圈。"
        for name, brief, style, mode in (
            ("hotpot", ordinary, "photo-grid", "bleed"),
            ("beauty", ordinary, "quiet-light", None),
            ("retail", ordinary, "photo-grid", "bleed"),
            ("hotpot", "这款上新了，周末去市集摆摊，路过就能看见，做一张海报。", "riso", None),
            ("hotpot", "这款上新了，周末去市集摆摊，做一张海报，不要孔版。", "photo-grid", "bleed"),
            ("hotpot", "周末去市集，做一张全图海报。", "photo-grid", "bleed"),
            ("hotpot", "周末去市集，做一张海报，不要取景框。", "riso", None),
            ("beauty", "新品上架，要一张取景框海报。", "photo-grid", "framed"),
        ):
            with self.subTest(name=name, brief=brief):
                quote = post(self.c, "creations/plan", asset=assets[name], assetMode="original",
                             assetConfirmed=True, brief=brief).json
                self.assertTrue(quote["ready"], quote)
                spec = next(item["spec"] for item in studio.quotes.loads(quote["quote"])["items"]
                            if item["spec"]["kind"] == "poster")
                design = spec["plan"]["design"]
                self.assertEqual((design["id"], design.get("photoLayout")), (style, mode))
                self.assertIn(design["readingOrder"]["layoutReason"], spec["plan"]["promptBrief"]["prompts"]["image"])
                if style == "riso":
                    group = submit_with_copy(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"],
                                 requestKey=uuid.uuid4().hex).json
                    item = next(row for row in group["items"] if row["kind"] == "poster")
                    self.assertEqual(self.finish(item["job"])["state"], "complete")
                    version = self.c.get("/api/works/" + item["work"]).json["versions"][0]
                    self.assertEqual(version["plan"]["design"], design)
                    with self.c.get(version["designSource"]) as svg:
                        self.assertIn(b'id="primary-ink"', svg.data)

    def test_reference_poster_layouts_export_editable_photos_and_copy(self):
        for style, brief, photo, ratio in (
            ("food-motion", "为牛肉火锅制作日式美食海报，居酒屋暗调。", "hotpot", "portrait"),
            ("quiet-light", "为木质香水做留白光影海报，标题写「闻见安静」。", "beauty", "square"),
            ("photo-grid", "用取景框照片编排展示试驾，标题写「照片里，握不到方向盘」。", "auto", "landscape"),
        ):
            with self.subTest(style=style):
                original = studio.ROOT / "server" / "scenes" / f"{photo}.webp"
                asset = self.c.post(
                    "/api/assets", data={"image": (io.BytesIO(original.read_bytes()), original.name)}
                ).json
                req = dict(
                    brief=brief, kind="poster", asset=asset["id"], assetMode="original",
                    assetConfirmed=True, ratio=ratio, resolution=720,
                )
                quote = post(self.c, "preview", **req).json
                self.assertEqual(quote["plan"]["design"]["id"], style)
                self.assertEqual(quote["plan"]["posterArt"]["composition"], style)
                if style == "food-motion":
                    self.assertEqual(quote["plan"]["posterArt"]["lighting"], "dark")
                job = submit_with_copy(
                    self.c, "jobs", **req, confirmed=True, confirmedCost=quote["cost"],
                    quote=quote["quote"], requestKey=uuid.uuid4().hex,
                ).json
                status = self.finish(job["id"])
                self.assertEqual(status["state"], "complete", status)
                version = self.c.get(f"/api/works/{job['work']}").json["versions"][0]
                with self.c.get(version["designSource"]) as svg:
                    self.assertEqual(svg.status_code, 200)
                    self.assertIn(b'id="source-photo"', svg.data)
                    self.assertIn(b'id="typography"', svg.data)
                    if style == "photo-grid":
                        self.assertIn(b'id="picture-frame"', svg.data)
                if style == "photo-grid":
                    url = "works/" + job["work"]
                    for base, mode in ((1, "bleed"), (2, "framed")):
                        j = submit_revision(self.c, url + "/revise", base=base, action="layout", requestKey=uuid.uuid4().hex).json
                        done = self.finish(j["id"])
                        self.assertEqual(done["state"], "complete", done)
                        versions = self.c.get("/api/" + url).json["versions"]
                        latest = versions[0]
                        self.assertEqual(len(versions), base + 1)
                        self.assertEqual(latest["plan"]["design"]["id"], style)
                        self.assertEqual(latest["plan"]["design"]["photoLayout"], mode)
                        for field in ("title", "offer", "terms", "body", "cta", "asset", "ratio"):
                            self.assertEqual(latest[field], version[field])
                        with self.c.get(latest["designSource"]) as svg:
                            self.assertIn(b'id="source-photo"', svg.data)
                            self.assertEqual(b'id="picture-frame"' in svg.data, mode == "framed")

    def test_weekly_local_and_free(self):
        self.admin()
        today = studio.beijing_today().isoformat()
        post(
            self.c,
            "profile",
            name="春野",
            city="本地测试区",
            industry="餐饮火锅",
            product="菌菇火锅",
        )
        r = post(
            self.c,
            "admin/event",
            title="街区周末市集",
            city="本地测试区",
            starts=today,
            ends=today,
            source="https://example.org/calendar",
            verified=True,
        )
        self.assertEqual(r.status_code, 200)
        state = self.state()
        self.assertEqual(state["recs"][0]["title"], "街区周末市集")
        self.assertEqual(len(state["recs"]), 3)
        self.assertEqual(state["credits"], 120)

    @with_text_model
    def test_topic_adoption_only_after_delivery(self):
        post(self.c, "profile", name="春野", product="菌菇火锅", industry="火锅")
        topic = self.c.get("/api/topics").json[0]
        req = {"brief": topic["brief"], "topicId": topic["topicId"], "kind": "copy"}
        other = studio.app.test_client()
        self.assertEqual(post(other, "preview", **req).status_code, 400)
        preview = post(self.c, "preview", **req).json
        self.assertEqual(preview["plan"]["topic"]["title"], topic["title"])

        def adopted():
            return next(
                i["adopted"]
                for i in self.state()["recs"]
                if i["topicId"] == topic["topicId"]
            )

        self.assertFalse(adopted())
        with patch.object(studio, "render", side_effect=ValueError("测试制作中断")):
            job = submit_with_copy(
                self.c, "jobs", quote=preview["quote"], requestKey=uuid.uuid4().hex
            ).json
            self.assertEqual(self.finish(job["id"])["state"], "failed")
        self.assertFalse(adopted())
        post(self.c, "jobs/" + job["id"] + "/retry")
        self.assertEqual(self.finish(job["id"])["state"], "complete")
        self.assertTrue(adopted())
        self.assertEqual(self.state()["credits"], 120)

    def test_visual_preflight_detailed_area_and_semantic_source(self):
        from PIL import ImageDraw

        pic = Image.new("RGB", (540, 400), "white")
        draw = ImageDraw.Draw(pic)
        for x in range(0, 240, 6):
            draw.rectangle((x, 0, x + 2, 399), fill="navy")
        stream = io.BytesIO()
        pic.save(stream, "PNG")
        stream.seek(0)
        asset = self.c.post("/api/assets", data={"image": (stream, "package.png")}).json
        self.assertFalse(asset["risk"])
        req = {
            "asset": asset["id"],
            "assetConfirmed": True,
            "assetMode": "original",
            "brief": "保留包装文字，给商品做海报",
            "kind": "poster",
        }
        self.assertEqual(post(self.c, "preview", **req).status_code, 400)
        self.assertEqual(
            post(
                self.c, "preview", **req, identityRegion=[0.60, 0.24, 0.85, 0.55]
            ).status_code,
            400,
        )
        req["identityRegion"] = [0.05, 0.1, 0.35, 0.5]
        self.assertEqual(post(self.c, "preview", **req).status_code, 200)
        with (
            patch.dict(os.environ, TRUPIC_VISION_MODEL="视觉测试"),
            patch(
                "server.model.chat_request",
                return_value={"ok": False, "reason": "包装被手遮挡"},
            ) as remote,
        ):
            denied = post(self.c, "preview", **req)
            self.assertIn("包装被手遮挡", denied.json["error"])
            self.assertEqual(
                sum(
                    v["type"] == "image_url"
                    for v in remote.call_args.args[2][1]["content"]
                ),
                2,
            )
        self.assertEqual(self.state()["credits"], 120)

    def test_video_preflight_pairs_observed_detail_with_a_supported_short_claim(self):
        q, _ = self.bundle_plan()
        asset = studio.quotes.loads(q["quote"])["specs"][0]["asset"]
        req = dict(kind="video", brief="给抹茶饮品制作商品短片。", facts="杯壁能看到茶奶分层",
                   asset=asset, assetConfirmed=True, assetMode="original")
        detail = dict(region=[0.52, 0.35, 0.78, 0.58], label="茶奶分层", claim=req["facts"])
        for index, (observation, accepted, line) in enumerate((
            (detail, True, req["facts"]),
            ({**detail, "claim": "口感更香浓"}, True, detail["label"]),
            ({**detail, "region": [0.2, 0.1, 0.20001, 0.7]}, False, "商品实拍"),
            ({**detail, "region": [0, 0, 800, 600]}, False, "商品实拍"),
        )):
            # Each fixture represents a different model response. Identical inputs
            # to the same configured model intentionally reuse the preflight result.
            with patch.dict(os.environ, TRUPIC_VISION_MODEL=f"视觉测试-{index}"), patch(
                "server.model.chat_request", return_value=dict(ok=True, reason="饮品可见", visualDetail=observation)
            ):
                plan = post(self.c, "preview", **req).json["plan"]
            self.assertEqual(bool(plan["sourceReview"].get("visualDetail")), accepted)
            shot = studio.storyboard(plan, dict(title="先别搅", body=req["facts"], cta=""))[1]
            self.assertEqual(shot["line"], line)
        for invalid in ({"label": "拨盘", "region": [0, 0, -1, 1]}, {"label": "续航24小时", "region": detail["region"]}):
            self.assertEqual(post(self.c, "preview", **req, visualDetail=invalid).status_code, 400)

    def test_poster_repairs_overwritten_product_and_blocks_failed_recheck(self):
        from pathlib import Path
        from PIL import ImageDraw

        with open(Path(studio.ROOT) / "miniprogram/images/tea.jpg", "rb") as f:
            asset = self.c.post(
                "/api/assets", data={"image": (io.BytesIO(f.read()), "tea.jpg")}
            ).json
        req = {
            "kind": "poster",
            "asset": asset["id"],
            "assetConfirmed": True,
            "assetMode": "original",
            "brief": "为茶饮做一张商品海报",
            "resolution": 720,
        }
        render = studio.render

        def overwrite(*args, **kwargs):
            layout = render(*args, **kwargs)
            if not kwargs.get("repair") or always:
                dest = args[0] / "poster.png"
                with Image.open(dest) as saved:
                    im = saved.copy()
                box = layout["frames"][0]["product"]
                ImageDraw.Draw(im).rectangle(box, fill="red")
                im.save(dest, dpi=(300, 300))
            return layout

        self.admin()
        req["quote"] = post(self.c, "preview", **req).json["quote"]
        for always in (False, True):
            with patch.object(studio, "render", side_effect=overwrite):
                job = submit_with_copy(
                    self.c,
                    "jobs",
                    **req,
                    confirmed=True,
                    confirmedCost=4,
                    requestKey=uuid.uuid4().hex,
                ).json
                result = self.finish(job["id"])
            report = next(
                v["report"]
                for v in self.c.get("/api/admin").json["visualReviews"]
                if v["id"] == job["id"]
            )
            self.assertEqual(len(report["attempts"]), 2)
            self.assertTrue(
                any("商品局部" in i for i in report["attempts"][0]["issues"])
            )
            self.assertEqual(
                report["status"], "blocked" if always else "repaired", report
            )
            self.assertEqual(
                result["state"], "failed" if always else "complete", result
            )
            self.assertEqual(self.state()["credits"], 116)
        self.assertEqual(len(self.state()["works"]), 1)

    def test_print_source_separates_inks_subject_and_editable_copy(self):
        import xml.etree.ElementTree as ET
        from pathlib import Path

        with (Path(studio.ROOT) / "miniprogram/images/tea.jpg").open("rb") as fp:
            asset = self.c.post("/api/assets", data={"image": (fp, "tea.jpg")}).json
        for direction, second_ink in (("蓝墨单色印刷", False), ("蓝墨橙墨双色印刷", True)):
            quote = post(self.c, "preview", kind="poster", brief=direction + "海报，标题「茶与光」。不要行动号召。",
                         asset=asset["id"], assetConfirmed=True, resolution=720, lettering="both").json
            self.assertEqual(quote["plan"]["design"]["id"], "riso")
            job = submit_with_copy(self.c, "jobs", quote=quote["quote"], confirmed=True,
                       confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
            result = self.finish(job["id"])
            self.assertEqual(result["state"], "complete", result)
            version = self.c.get("/api/works/" + job["work"]).json["versions"][0]
            response = self.c.get(version["designSource"])
            self.assertEqual(response.status_code, 200)
            root = ET.fromstring(response.data)
            ids = {el.get("id") for el in root}
            self.assertTrue({"paper", "primary-ink", "subject", "typography", "letterforms"} <= ids)
            self.assertEqual("accent-ink" in ids, second_ink)
            self.assertIn("茶与光", "".join(root.itertext()))
            stranger = studio.app.test_client()
            stranger.get("/api/state")
            self.assertEqual(stranger.get(version["designSource"]).status_code, 404)

    def test_food_title_and_reference_subject_remain_independent(self):
        import xml.etree.ElementTree as ET
        from server.posters import SCENES

        with Image.open(SCENES / "matcha-campaign.webp") as photo, Image.open(SCENES / "masks/matcha-campaign.png") as matte:
            sample = photo.convert("RGBA")
            sample.putalpha(matte.convert("L").resize(sample.size))
            sample = sample.crop(sample.getchannel("A").getbbox())
            sample.thumbnail((600, 600))
        stream = io.BytesIO()
        sample.save(stream, "PNG")
        stream.seek(0)
        asset = self.c.post("/api/assets", data={"image": (stream, "tea.png")}).json
        quote = post(self.c, "preview", kind="poster", posterStyle="product",
                     brief="冰抹茶拿铁，食材大字与实物穿插。标题「把春天搅开」。不要行动号召。",
                     asset=asset["id"], assetMode="processed", assetConfirmed=True, resolution=720).json
        self.assertEqual(quote["plan"]["posterArt"]["composition"], "ingredient")
        job = submit_with_copy(self.c, "jobs", quote=quote["quote"], confirmed=True,
                   confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
        self.assertEqual(self.finish(job["id"])["state"], "complete")
        version = self.c.get("/api/works/" + job["work"]).json["versions"][0]
        svg = ET.fromstring(self.c.get(version["designSource"]).data)
        groups = {g.get("id"):g for g in svg}
        self.assertLess(list(groups).index("model-lettering"), list(groups).index("subject"))
        self.assertEqual("".join(groups["model-lettering"].itertext()), "抹茶")
        self.assertIn("把春天搅开", "".join(groups["typography"].itertext()))

        for mode, expected in (("processed", "material"), ("original", "photograph")):
            q = post(self.c, "preview", kind="poster", posterStyle="product",
                     brief="冰抹茶拿铁，标题「把春天搅开」。不要食材大字。仅限堂食。",
                     asset=asset["id"], assetConfirmed=True, assetMode=mode, resolution=720).json
            art = q["plan"]["posterArt"]
            self.assertEqual(art["composition"], expected)
            self.assertFalse(art["modelMark"])
            task = submit_with_copy(self.c, "jobs", quote=q["quote"], confirmed=True,
                        confirmedCost=q["cost"], requestKey=uuid.uuid4().hex).json
            self.assertEqual(self.finish(task["id"])["state"], "complete")
            result = self.c.get("/api/works/" + task["work"]).json["versions"][0]
            prompt = result["fullPosterPrompt"]
            for literal in ("把春天搅开", "仅限堂食", "720"):
                self.assertIn(literal, prompt)
            self.assertNotIn("只设计空背景", prompt)

    def test_whole_frame_composition_can_reject_a_visible_product(self):
        from pathlib import Path
        from server.visual_review import compact_review

        spec = {"kind": "poster", "plan": {"profile": {"product": "茶杯"}, "subject": "茶杯"}}
        with tempfile.TemporaryDirectory() as dest:
            Image.new("RGB", (180, 240), "green").save(Path(dest) / "poster.png")
            with patch("server.model.chat_request", side_effect=[
                {"status": "pass", "reason": "杯身可辨"},
                {"status": "repair", "reason": "标题盖住杯口标志"},
            ]):
                review = compact_review(Path(dest), spec, {"provider": "local", "model": "test"},
                                        {"frames": [{"product": [20, 25, 140, 205]}]})
            self.assertEqual(review["status"], "repair")
            self.assertIn("标题盖住", review["reason"])

    def test_existing_character_poster_requires_reference(self):
        response = post(self.c, "preview", kind="poster", brief="吉祥物在橘园伸手摘橘子")
        self.assertEqual(response.status_code, 400)
        self.assertIn("角色参考图", response.json["error"])

    @with_text_model
    def test_audio_video_review_uses_actual_middle_shot(self):
        render = studio.render

        def damage(*args, **kwargs):
            layout = render(*args, **kwargs)
            if not kwargs.get("repair"):
                video = args[0] / "video.mp4"
                damaged = video.with_name("damaged.mp4")
                subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-y",
                        "-i",
                        str(video),
                        "-vf",
                        "drawbox=color=black:t=fill:enable='between(t,3,5.99)'",
                        "-c:a",
                        "copy",
                        str(damaged),
                    ],
                    check=True,
                )
                damaged.replace(video)
            return layout

        self.admin()
        with patch.object(studio, "render", side_effect=damage):
            job = submit_with_copy(self.c, "jobs", **self.plan("video")).json
            result = self.finish(job["id"])
        self.assertEqual(result["state"], "complete", result)
        import zipfile
        version = self.c.get("/api/works/" + job["work"]).json["versions"][0]
        response = self.c.get(version["editSource"])
        self.assertEqual(response.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(response.data)) as bundle:
            self.assertIsNone(bundle.testzip())
            timeline = json.loads(bundle.read("timeline.json"))
            self.assertEqual([shot["startFrame"] for shot in timeline["shots"]], [0, 72, 144])
            self.assertEqual(timeline["shots"][-1]["endFrameExclusive"], 216)
            for entry in timeline["shots"]:
                self.assertIn(entry["titleLayer"], bundle.namelist())
            self.assertIn("00:00:06,000 --> 00:00:09,000", bundle.read("captions.srt").decode())
            self.assertGreater(bundle.getinfo("picture.mp4").file_size, 1000)
            self.assertGreater(bundle.getinfo("soundtrack.wav").file_size, 1000)
        report = next(
            x["report"]
            for x in self.c.get("/api/admin").json["visualReviews"]
            if x["id"] == job["id"]
        )
        self.assertEqual(report["status"], "repaired")
        self.assertTrue(
            any(
                "镜头 2" in i and "分镜不符" in i
                for i in report["attempts"][0]["issues"]
            )
        )
        self.assertEqual(report["attempts"][1]["issues"], [])
        self.assertEqual(self.state()["credits"], 108)

    @with_text_model
    def test_semantic_review_checks_frames_and_rechecks_repairs(self):
        self.admin()
        req = self.plan("video")
        replies = [
            {"status": "repair", "reason": "字幕压住商品。"},
            {"status": "pass", "reason": "分镜文字与商品分区清楚。"},
        ]
        with (
            patch.dict(os.environ, TRUPIC_VISION_MODEL="视觉测试"),
            patch("server.model.chat_request", side_effect=replies) as remote,
        ):
            job = submit_with_copy(self.c, "jobs", **req).json
            result = self.finish(job["id"])
        self.assertEqual(result["state"], "complete", result)
        self.assertEqual(remote.call_count, 2)
        for call in remote.call_args_list:
            content = call.args[2][1]["content"]
            self.assertEqual(sum(x["type"] == "image_url" for x in content), 4)
        with (
            patch.dict(os.environ, TRUPIC_VISION_MODEL="视觉测试"),
            patch("server.model.chat_request", side_effect=OSError("offline")),
        ):
            j = submit_with_copy(self.c, "jobs", **{**req, "requestKey": uuid.uuid4().hex}).json
            self.assertEqual(self.finish(j["id"])["state"], "failed")
        self.assertEqual(self.state()["credits"], 108)

    @with_text_model
    def test_weekly_preference_and_observed_response_rates(self):
        from server.creative import recommendations

        profile = {"product": "菌菇火锅"}
        items = recommendations(profile, [])
        favorite = items[-1]["tag"]
        ranked = recommendations(profile, [{"preferredTag": favorite}])
        self.assertEqual(ranked[0]["tag"], favorite)
        self.admin()
        job = submit_with_copy(self.c, "jobs", **self.plan("copy")).json
        self.finish(job["id"])
        resp = post(
            self.c,
            "admin/review",
            id=job["work"],
            n=1,
            rating="合格",
            views=100,
            clicks=7,
            metrics="自有渠道，测试日",
        )
        self.assertEqual(resp.status_code, 200)
        metrics = self.c.get("/api/admin").json["effects"]
        self.assertTrue(any(x["ctr"] == 7 and x["ctrSamples"] >= 1 for x in metrics))

    def test_contrast_is_measured_in_delivered_pixels(self):
        from PIL import ImageDraw
        from server.visual_review import text_check
        from server.typography import Typesetter

        ts = Typesetter()
        ts.audit_text = []
        image = Image.new("RGB", (300, 180), "#aaaaaa")
        ts.draw(
            ImageDraw.Draw(image), "包装文字", (10, 10, 250, 100), 40, "body", "#999999"
        )
        self.assertIn(
            "对比", text_check(image, ts.audit_text, (0, 0, 300, 180), image.size)
        )

    def test_opt_in_method_retrieval_matches_and_can_be_disabled(self):
        self.admin()
        post(
            self.c,
            "admin/case",
            title="近景问题",
            source="https://example.org/" + uuid.uuid4().hex,
            license="测试",
            kind="视频",
            category="创意方法",
            tags="午休",
            scenario="新客",
            lesson="用可见的动作引出问题。",
        )
        case = self.c.get("/api/admin").json["cases"][0]
        post(self.c, "admin/approve", id=case["id"])
        post(
            self.c,
            "admin/rule",
            name="跨媒介方法",
            method="question",
            reason="测试",
            case_id=case["id"],
        )
        rule = self.c.get("/api/admin").json["rules"][0]
        req = {"kind": "poster", "brief": "为午休时的台球室做海报"}
        self.assertNotIn("retrievedMethod", post(self.c, "preview", **req).json["plan"])
        self.assertEqual(
            post(self.c, "admin/retrieval", id=rule["id"], enabled=True).status_code,
            200,
        )
        plan = post(self.c, "preview", **req).json["plan"]
        self.assertEqual(plan["retrievedMethod"]["id"], case["id"])
        self.assertIn("用可见的动作", plan["promptBrief"]["prompts"]["image"])
        post(self.c, "admin/retrieval", id=rule["id"], enabled=False)
        self.assertNotIn("retrievedMethod", post(self.c, "preview", **req).json["plan"])

    def test_review_gate_and_rollback(self):
        self.assertEqual(self.c.get("/api/admin").status_code, 403)
        self.admin()
        r = post(
            self.c,
            "admin/case",
            title="测试案例",
            source="https://example.org/" + uuid.uuid4().hex,
            license="测试引用",
            kind="文案",
            category="创意方法",
            lesson="用全市第一来做承诺",
            tags="新客,开场",
            scenario="新品上市",
        )
        self.assertEqual(r.status_code, 200)
        case = next(
            c["id"]
            for c in self.c.get("/api/admin").json["cases"]
            if c["title"] == "测试案例"
        )
        post(self.c, "admin/approve", id=case)
        stored = next(
            c for c in self.c.get("/api/admin").json["cases"] if c["id"] == case
        )
        self.assertEqual(
            (stored["tags"], stored["scenario"]), ("新客,开场", "新品上市")
        )
        post(
            self.c,
            "admin/rule",
            name="失真测试",
            method="question",
            reason="检验门槛",
            case_id=case,
        )
        invalid = self.c.get("/api/admin").json["rules"][0]
        self.assertEqual(invalid["status"], "failed")
        self.assertEqual(
            post(self.c, "admin/release", id=invalid["id"]).status_code, 400
        )
        post(self.c, "admin/rule", name="有效问句", method="question", reason="测试")
        rule = self.c.get("/api/admin").json["rules"][0]
        self.assertEqual(post(self.c, "admin/pilot", id=rule["id"]).status_code, 200)
        self.assertEqual(post(self.c, "admin/release", id=rule["id"]).status_code, 200)
        self.assertEqual(post(self.c, "admin/rollback", id="baseline").status_code, 200)

    def test_model_facts_and_independent_review(self):
        plan = prepare(
            "帮我宣传台球室", {}, [], dict(name="S1", id="base", method="moment")
        )
        with (
            patch("server.model.engine_name", return_value="test-model"),
            patch(
                "server.model.ask",
                return_value=(
                    {"title": "开局特惠", "body": "现在只要1元", "cta": "来开球"},
                    "test-model",
                ),
            ),
        ):
            self.assertNotIn("1元", generate_copy(plan)["body"])
        result = {
            "title": "球桌边碰头",
            "body": "下班后，喊上朋友来开一局。",
            "cta": "今晚见。",
        }
        with (
            patch("server.model.engine_name", return_value="test-model"),
            patch(
                "server.model.ask",
                side_effect=[
                    (result, "test-model"),
                    (
                        {"ok": True, "headlineOk": True, "closingOk": True, "reason": "创意与资料一致"},
                        "test-model",
                    ),
                ],
            ),
        ):
            self.assertEqual(generate_copy(plan)["engine"], "test-model")

    def test_custom_platforms_can_coexist_and_keep_routes(self):
        from server import model

        self.admin()
        first, second = ("custom-" + uuid.uuid4().hex for _ in range(2))
        for platform, title in ((first, "文本服务 A"), (second, "图像审核 B")):
            result = post(self.c, "admin/model-platform", id=platform, label=title,
                          url="http://localhost:7395/v1/chat/completions",
                          text="text-" + platform, vision="vision-" + platform)
            self.assertEqual(result.status_code, 200, result.json)
        try:
            result = post(self.c, "admin/model-routes", text=first, vision=second)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(model.route("text")["provider"], first)
            self.assertEqual(model.route("vision")["provider"], second)
            config = self.c.get("/api/admin").json["modelPlatforms"]
            labels = {row["id"]: row["label"] for row in config["platforms"]}
            self.assertEqual((labels[first], labels[second]), ("文本服务 A", "图像审核 B"))
            invalid = post(self.c, "admin/model-routes", text=second, vision="unknown")
            self.assertEqual(invalid.status_code, 400)
            self.assertEqual(model.route("text")["provider"], first)
        finally:
            post(self.c, "admin/model-routes", text="", vision="")

    def test_platform_routes_keys_and_usage(self):
        from server import model
        from server.store import db, now

        self.assertEqual(
            post(self.c, "admin/model-platform", id="local").status_code, 403
        )
        self.admin()
        cfg = self.c.get("/api/admin").json["modelPlatforms"]
        self.assertTrue(
            {"atlas", "ark", "bailian", "deepseek"}
            <= {r["id"] for r in cfg["platforms"]}
        )
        try:
            for platform, kind, key in [
                ("deepseek", "text", "test-text-key"),
                ("ark", "vision", "test-vision-key"),
            ]:
                preset = next(p for p in cfg["platforms"] if p["id"] == platform)
                saved = post(
                    self.c,
                    "admin/model-platform",
                    **{**preset, kind: "sample-" + kind, "key": key},
                )
                self.assertEqual(saved.status_code, 200, saved.json)
            routes = {"text": "deepseek", "vision": "ark"}
            self.assertEqual(
                post(self.c, "admin/model-routes", **routes).status_code, 200
            )
            self.assertEqual(
                post(self.c, "admin/model-routes", text="", vision="local").status_code,
                400,
            )
            self.assertEqual(
                self.c.get("/api/admin").json["modelPlatforms"]["routes"], routes
            )
            self.assertNotIn(
                "test-vision-key", self.c.get("/api/admin").get_data(as_text=True)
            )
            self.assertEqual(model.engine_name(), "sample-text")
            self.assertEqual(model.route("vision")["key"], "test-vision-key")

            def respond(request, timeout):
                payload = json.loads(request.data)
                is_vision = payload["model"] == "sample-vision"
                self.assertEqual(
                    request.get_header("Authorization"),
                    "Bearer test-" + ("vision" if is_vision else "text") + "-key",
                )
                self.assertEqual(
                    request.full_url,
                    next(
                        p["url"]
                        for p in cfg["platforms"]
                        if p["id"] == ("ark" if is_vision else "deepseek")
                    ),
                )
                if is_vision:
                    import base64

                    image = payload["messages"][0]["content"][1]["image_url"]["url"]
                    with Image.open(
                        io.BytesIO(base64.b64decode(image.split(",")[1]))
                    ) as card:
                        r, g, b = card.convert("RGB").getpixel((50, 50))
                    color = (
                        "yellow"
                        if min(r, g) > 200
                        else "red"
                        if r > 200
                        else "blue"
                        if b > 200
                        else "green"
                    )
                    reply = {"color": color}
                else:
                    reply = {"ok": True}
                return io.BytesIO(
                    json.dumps(
                        {
                            "choices": [{"message": {"content": json.dumps(reply)}}],
                            "usage": {"prompt_tokens": 30, "completion_tokens": 6},
                        }
                    ).encode()
                )

            with patch("urllib.request.urlopen", side_effect=respond):
                self.assertEqual(post(self.c, "admin/test-model").status_code, 200)
                self.assertEqual(post(self.c, "admin/test-vision").status_code, 200)
            with patch("urllib.request.urlopen", side_effect=OSError("unavailable")):
                self.assertEqual(post(self.c, "admin/test-vision").status_code, 400)
            usage = self.c.get("/api/admin").json["modelUsage"]
            vision = next(r for r in usage if r["model"] == "sample-vision")
            self.assertEqual(
                (
                    vision["calls"],
                    vision["succeeded"],
                    vision["inputTokens"],
                    vision["inputReports"],
                ),
                (2, 1, 30, 1),
            )
            self.assertEqual(
                post(
                    self.c,
                    "admin/model-platform",
                    id="ark",
                    url="https://other.example/v1/chat/completions",
                    vision="sample-vision",
                ).status_code,
                400,
            )
            self.assertEqual(model.route("vision")["key"], "test-vision-key")
            self.assertEqual(
                post(
                    self.c,
                    "admin/model-platform",
                    id="ark",
                    url=model.route("vision")["url"],
                    text="only-text",
                ).status_code,
                400,
            )
        finally:
            with db(True) as c:
                c.execute("DELETE FROM model_route")
                c.execute("DELETE FROM model_provider WHERE id IN ('ark','deepseek')")
                c.execute(
                    "DELETE FROM model_call WHERE day=? AND model IN ('sample-vision','sample-text')",
                    (now()[:10],),
                )

    def test_qwen_image_full_poster_and_reference_free_scene(self):
        import base64
        from pathlib import Path
        from server.qwen_image import generate

        cfg = dict(imageUrl="https://example.invalid/images/generations",
                   imageKey="fixture", imageModel="qwen-image-3.0-pro")
        with tempfile.TemporaryDirectory() as directory:
            reference = Path(directory) / "product.png"
            Image.new("RGB", (512, 512), "green").save(reference)
            png = reference.read_bytes()
            encoded = base64.b64encode(png).decode()
            response = json.dumps({"data": [{"b64_json": encoded}]}).encode()
            for asset in (None, reference):
                with patch("urllib.request.urlopen", return_value=io.BytesIO(response)) as remote:
                    self.assertEqual(generate(cfg, "标题「把春天搅开」", "512x512", asset), png)
                    payload = json.loads(remote.call_args.args[0].data)
                    self.assertEqual(payload["model"], cfg["imageModel"])
                    self.assertEqual(payload["response_format"], "b64_json")
                    self.assertEqual(payload.get("image"), "data:image/png;base64," + encoded if asset else None)
            with patch("urllib.request.urlopen") as remote:
                with self.assertRaises(ValueError):
                    generate({**cfg, "imageKey": ""}, "生成海报", "512x512", reference)
                remote.assert_not_called()

    def test_pinterest_preview_reads_each_time_without_storing_items(self):
        from server.governance import discover_feed

        pin = "https://www.pinterest.com/pin/1234567890123456789/"
        fixture = f"<rss><channel><item><link>{pin}</link></item></channel></rss>".encode()
        cfg = dict(feed="https://www.pinterest.com/example/feed.rss", license="内部参考")
        self.assertEqual(post(self.c, "admin/pinterest-preview", source="feed").status_code, 403)
        self.admin()
        with patch("server.governance.settings", return_value=cfg), patch(
            "urllib.request.urlopen", side_effect=lambda *a, **kw: io.BytesIO(fixture)
        ) as remote:
            with self.assertRaises(ValueError):
                discover_feed()
            remote.assert_not_called()
            for _ in range(2):
                response = post(self.c, "admin/pinterest-preview", source="feed")
                self.assertIn("no-store", response.headers["Cache-Control"])
                self.assertEqual(response.json["items"], [{"url": pin, "title": "Pin 1234567890123456789"}])
            self.assertEqual(remote.call_count, 2)

        mixed = f"<rss><channel><item><title>Pin</title><link>{pin}</link></item><item><title>Story</title><link>https://example.org/original-story</link></item></channel></rss>".encode()
        with patch("server.governance.settings", return_value={**cfg, "feed":"https://example.org/rss"}), patch(
            "urllib.request.urlopen", return_value=io.BytesIO(mixed)
        ):
            self.assertEqual(discover_feed(), 1)
        with studio.db() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM cases WHERE source=?", (pin,)).fetchone())

    def test_provider_and_pinterest_adapters(self):
        import base64
        from server.background import make_scene
        from pathlib import Path

        self.admin()
        options = dict(
            url="http://127.0.0.1:9977/v1/chat/completions",
            model="fixture",
            board="1234",
            pinToken="example-token",
            pinRights="测试素材元数据",
        )
        self.assertEqual(post(self.c, "admin/settings", **options).status_code, 200)
        try:
            with (
                patch.dict(os.environ, TRUPIC_DAILY_TEXT_CALLS="0"),
                patch("urllib.request.urlopen") as remote,
            ):
                plan = prepare(
                    "为台球室写一条周末邀请",
                    {},
                    [],
                    {"name": "测试", "id": "base", "method": "moment"},
                )
                result = generate_copy(plan)
                self.assertFalse(result["engine"])
                self.assertTrue(result["reviewFlag"])
                remote.assert_not_called()
            model_response = io.BytesIO(
                json.dumps(
                    {"choices": [{"message": {"content": '{"ok":true}'}}]}
                ).encode()
            )
            with patch("urllib.request.urlopen", return_value=model_response):
                self.assertEqual(
                    post(self.c, "admin/test-model").json["model"], "fixture"
                )
                self.assertGreaterEqual(
                    self.c.get("/api/admin").json["settings"]["callsToday"]["text"], 1
                )
            pins = io.BytesIO(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "19",
                                "title": "色彩与配色",
                                "description": "方法拆解",
                            }
                        ]
                    }
                ).encode()
            )
            with patch("urllib.request.urlopen", return_value=pins) as remote:
                preview = post(self.c, "admin/pinterest-preview", source="board")
                self.assertEqual(preview.json["items"], [{"title":"色彩与配色","url":"https://www.pinterest.com/pin/19/"}])
                self.assertIn("no-store", preview.headers["Cache-Control"])
                req = remote.call_args.args[0]
                self.assertEqual(req.get_header("Authorization"), "Bearer example-token")
                self.assertNotIn("Authorization", req.headers)
            self.assertFalse(any(c["source"] == "https://www.pinterest.com/pin/19/" for c in self.c.get("/api/admin").json["cases"]))
            buf = io.BytesIO()
            Image.new("RGB", (512, 512), "green").save(buf, "PNG")
            visual = io.BytesIO(
                json.dumps(
                    {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}
                ).encode()
            )
            with (
                tempfile.TemporaryDirectory() as temp,
                patch(
                    "server.model.settings",
                    return_value={
                        "imageUrl": "http://localhost/render",
                        "imageModel": "fixture-image",
                        "imageKey": "",
                    },
                ),
                patch("urllib.request.urlopen", return_value=visual),
            ):
                path, name = make_scene(
                    Path(temp) / "1",
                    {
                        "subject": "花艺",
                        "goal": "相聚",
                        "angle": "邀请",
                        "shot": "送花",
                    },
                    None,
                    "poster",
                    True,
                )
                self.assertTrue(path.is_file())
                self.assertEqual(name, "fixture-image")
        finally:
            post(self.c, "admin/settings", clearKey=True)

    def test_offers_survive_short_copy_and_asset_requirement(self):
        from server.creative import draft_copy

        rule = {"name": "默认", "id": "baseline", "method": "moment"}
        p = prepare(
            "给学生写台球室周末海报，满100减20。",
            {"tone": "简洁直接", "audience": "学生"},
            [],
            rule,
        )
        copy = draft_copy(p)
        self.assertIn("满100减20", copy["offer"])
        self.assertIn("满100减20", copy["body"])
        self.assertEqual(
            post(
                self.c, "preview", brief="帮我还原包装，宣传新上市的商品", kind="poster"
            ).status_code,
            400,
        )

    def test_brand_font_import_preview_and_private_export(self):
        from server.typography import LATIN

        def upload(data):
            return self.c.post(
                "/api/fonts", data={"font": (io.BytesIO(data), "brand.ttf")}
            )

        self.assertEqual(upload(b"not a font").status_code, 400)
        font = upload(LATIN.read_bytes()).json
        self.assertFalse(font["cjk"])
        self.assertTrue(font["latin"])
        self.assertEqual(upload(LATIN.read_bytes()).json["id"], font["id"])
        self.assertEqual([x["id"] for x in self.state()["fonts"]], [font["id"]])
        specimen = "/api/fonts/" + font["id"] + "/sample.png"
        with self.c.get(specimen) as r:
            self.assertEqual(Image.open(io.BytesIO(r.data)).size, (760, 104))
        post(
            self.c,
            "profile",
            name="青屿 AOMA",
            product="抹茶拿铁",
            brandFont=font["id"],
        )
        req = {
            "brief": "抹茶拿铁周末促销，28.50元 / 杯，仅限堂食。",
            "kind": "poster",
            "ratio": "landscape",
        }
        quote = post(self.c, "preview", **req).json
        self.assertEqual(quote["plan"]["brandType"]["id"], font["id"])
        self.assertEqual(quote["plan"]["design"]["id"], "photo-grid")
        self.assertEqual(quote["plan"]["design"]["readingOrder"]["first"], "offer")
        other = studio.app.test_client()
        self.assertEqual(other.get("/api/state").json["fonts"], [])
        self.assertEqual(other.get(specimen).status_code, 404)
        self.assertEqual(
            post(other, "preview", **req, fontId=font["id"]).status_code, 404
        )
        self.assertEqual(
            post(other, "profile", name="另一家", brandFont=font["id"]).status_code, 404
        )
        self.assertNotIn(
            "brandType", post(self.c, "preview", **req, fontId="builtin").json["plan"]
        )
        job = submit_with_copy(
            self.c,
            "jobs",
            **req,
            quote=quote["quote"],
            confirmed=True,
            confirmedCost=quote["cost"],
            requestKey=uuid.uuid4().hex,
        ).json
        status = self.finish(job["id"])
        self.assertEqual(status["state"], "complete", status)
        latest = self.c.get("/api/works/" + job["work"]).json["versions"][0]
        check = next(
            row["detail"] for row in latest["quality"] if row["label"] == "版式与用字"
        )
        self.assertIn("Barlow", check)
        self.assertIn("Source Han", check)
        self.assertIn("未覆盖", check)
        with self.c.get(latest["download"]) as r:
            self.assertEqual(Image.open(io.BytesIO(r.data)).size, (1920, 1080))

    def test_style_routing_and_explicit_choice(self):
        from server.design import choose_style, next_style

        for brief, style in [
            ("新品抹茶拿铁上市", "product"),
            ("街角书店品牌故事", "editorial"),
            ("演出门票28元", "screenprint"),
            ("本周蛋糕优惠", "swiss"),
        ]:
            self.assertEqual(choose_style({"original": brief})["id"], style)
        req = dict(brief="帮我宣传茶室的新品", kind="poster", ratio="feed")
        manual = post(self.c, "preview", **req, posterStyle="editorial").json
        self.assertEqual(manual["plan"]["design"]["selection"], "editorial")
        self.assertEqual(manual["ratio"], "feed")
        self.assertEqual(
            post(self.c, "preview", **req, posterStyle="unknown").status_code, 400
        )
        auto = choose_style({"original": "书店品牌故事"})
        self.assertNotEqual(next_style(auto)["id"], auto["id"])

    @with_text_model
    def test_export_settings_reach_downloaded_files(self):
        from server.formats import RATIOS, SHORT_EDGES, output_spec

        for ratio, (a, b) in RATIOS.items():
            for edge in SHORT_EDGES:
                spec = output_spec("poster", ratio, edge, 150)
                self.assertEqual(spec["width"] * b, spec["height"] * a)
                self.assertEqual(min(spec["width"], spec["height"]), edge)
        brief = "为轿车试驾设计横版商业海报。"
        self.assertEqual(
            post(
                self.c, "preview", kind="poster", brief=brief, resolution=900
            ).status_code,
            400,
        )
        self.assertEqual(
            post(self.c, "preview", kind="poster", brief=brief, dpi=200).status_code,
            400,
        )
        for kind, ratio, edge, expected in [
            ("poster", "feed", 2160, (2160, 2700)),
            ("video", "landscape", 1080, (1920, 1080)),
        ]:
            preview = post(
                self.c,
                "preview",
                brief=brief,
                kind=kind,
                ratio=ratio,
                resolution=edge,
                dpi=150,
            ).json
            job = submit_with_copy(
                self.c,
                "jobs",
                confirmed=True,
                confirmedCost=preview["cost"],
                quote=preview["quote"],
                requestKey=uuid.uuid4().hex,
                ratio="story",
                resolution=720,
            ).json
            result = self.finish(job["id"])
            self.assertEqual(result["state"], "complete", result)
            version = self.c.get("/api/works/" + job["work"]).json["versions"][0]
            response = self.c.get(version["download"])
            if kind == "poster":
                with Image.open(io.BytesIO(response.data)) as image:
                    self.assertEqual(image.size, expected)
                    self.assertAlmostEqual(image.info["dpi"][0], 150, delta=0.1)
            else:
                with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                    f.write(response.data)
                    f.flush()
                    video = json.loads(
                        subprocess.check_output(
                            [
                                "ffprobe",
                                "-v",
                                "error",
                                "-select_streams",
                                "v:0",
                                "-show_streams",
                                "-of",
                                "json",
                                f.name,
                            ]
                        )
                    )["streams"][0]
                    self.assertEqual((video["width"], video["height"]), expected)
                    self.assertEqual(video["avg_frame_rate"], "24/1")
            response.close()

    def test_industry_examples_use_uploaded_images_only(self):
        with Path("server/scenes/matcha.webp").open("rb") as photo:
            asset = self.c.post("/api/assets", data={"image": (photo, "原图.webp")}).json
        examples = self.state()["posterExamples"]
        self.assertEqual(len(examples), 7)
        for row in examples:
            plan = post(
                self.c,
                "preview",
                kind="poster",
                brief=row["brief"],
                posterStyle=row["style"], asset=asset["id"], assetMode="original", assetConfirmed=True,
            ).json["plan"]
            self.assertEqual(plan["sector"], row["id"])
            self.assertFalse(plan["scenePhoto"])
            self.assertEqual(plan["visualSource"], "photograph")
            self.assertNotIn("8折", row["brief"])
        for brief in (
            "给入耳式耳机做电商图",
            "为洗发水做家化上新海报",
            "为台灯做生活用品海报",
        ):
            plan = post(self.c, "preview", kind="poster", brief=brief).json["plan"]
            self.assertFalse(plan["scenePhoto"])

    def test_compositions_keep_terms_and_merchant_photo(self):
        from server.creative import draft_copy
        from server.design import STYLES, choose_style
        from server.media import SIZES
        from server.posters import poster
        from server.typography import Typesetter

        plan = prepare(
            "宣传茶室周末促销，28.50元 / 杯，仅限堂食，不可叠加其他优惠。",
            {"name": "青屿 AOMA", "product": "抹茶拿铁"},
            [],
            {"name": "基础", "id": "baseline", "method": "moment"},
        )
        copy = draft_copy(plan)
        self.assertEqual(copy["offer"], "28.50元 / 杯")
        self.assertIn("不可叠加其他优惠", copy["terms"])
        color = (16, 132, 223)

        class RecordingTypesetter(Typesetter):
            def __init__(self):
                super().__init__()
                self.lines = []

            def draw(self, canvas, text, *args, **kwargs):
                self.lines.append(text)
                return super().draw(canvas, text, *args, **kwargs)

        with tempfile.NamedTemporaryFile(suffix=".png") as source:
            Image.new("RGB", (200, 170), color).save(source.name)
            for style in STYLES:
                plan["design"] = choose_style(plan, style)
                for ratio in SIZES:
                    with self.subTest(style=style, ratio=ratio):
                        ts = RecordingTypesetter()
                        size = tuple(v // 2 for v in SIZES[ratio])
                        out = poster(plan, copy, source.name, size, typesetter=ts)
                        lines = "".join(ts.lines)
                        self.assertIn("28.50", lines)
                        self.assertIn("杯", lines)
                        self.assertIn("仅限堂食", lines)
                        self.assertIn("不可叠加其他优惠", lines)
                        self.assertNotIn("创意场景示意", lines)
                        self.assertIn(
                            color,
                            out.resize((40, 40), Image.Resampling.NEAREST).getdata(),
                        )

    def test_copy_uses_product_evidence_and_film_pays_off_opening(self):
        from server.campaign import storyboard
        from server.creative import draft_copy

        rule = dict(id="baseline", name="基础", method="moment")
        plan = prepare(
            "头戴式耳机，已确认：耳罩可拆洗。活动价129元，仅限本店。", {}, [], rule
        )
        plan["kind"] = "video"
        cp = {**draft_copy(plan), "title":"耳罩焕新", "detailLine":"耳罩可拆洗", "cta":"来看看"}
        shots = storyboard(plan, cp)
        self.assertEqual([s["start"] for s in shots], [0, 3, 6])
        self.assertIn("耳罩", shots[0]["line"])
        self.assertIn("可拆洗", shots[1]["line"])
        self.assertIn("129元", shots[2]["caption"])
        self.assertIn("仅限本店", shots[2]["caption"])
        self.assertEqual(len({s["line"] for s in shots}), 3)
        self.assertEqual(shots[0]["line"], cp["title"])
        restricted = draft_copy(
            prepare("为头戴耳机做宣传，耳罩不可拆洗。", {}, [], rule)
        )
        self.assertNotIn("拆下来洗", restricted["title"])
        locked = draft_copy(
            prepare("为抹茶拿铁做海报，标题用「山色入杯」。", {}, [], rule)
        )
        self.assertEqual(locked["title"], "山色入杯")

    def test_graphic_lettering_respects_silhouette_and_language(self):
        from server.design import DIRECTIONS
        from server.posters import SCENES
        from server.lettering import apply_lettering
        from server.typography import Typesetter
        from PIL import ImageChops

        art = DIRECTIONS["tea"]
        p = dict(sector="tea", original="抹茶拿铁新品", subject="饮品", profile={})
        with (
            Image.open(SCENES / "matcha-campaign.webp") as source,
            Image.open(SCENES / "masks/matcha-campaign.png") as mask,
        ):
            im = source.resize((256, 384)).convert("RGB")
            mask = mask.resize(im.size)
            versions = {
                mode: apply_lettering(
                    im, {**p, "lettering": mode}, Typesetter(), art, "product", mask
                )
                for mode in ("off", "han", "latin", "both")
            }
            self.assertEqual(len({v.tobytes() for v in versions.values()}), 4)
            self.assertIsNone(ImageChops.difference(im, versions["off"]).getbbox())
            delta = ImageChops.difference(im, versions["both"]).convert("L")
            self.assertIsNone(
                ImageChops.multiply(
                    delta, mask.point(lambda n: 255 if n == 255 else 0)
                ).getbbox()
            )
        self.assertEqual(
            post(
                self.c,
                "preview",
                kind="poster",
                brief="新品抹茶拿铁",
                lettering="unknown",
            ).status_code,
            400,
        )

    @with_text_model
    def test_prompt_agent_compiles_per_medium_and_persists_signed_brief(self):
        brief = "为抹茶拿铁做推广，面向午休的上班族，开头抓人，慢一点，28元 / 杯，仅限堂食，标题用「春山入盏」。"
        for kind, channels in (
            ("copy", {"copy"}),
            ("poster", {"copy", "image"}),
            ("video", {"copy", "image", "video"}),
        ):
            with patch("server.model.engine_name", return_value=""):
                q = post(
                    self.c,
                    "preview",
                    kind=kind,
                    brief=brief,
                    ratio="square",
                    posterStyle="product",
                ).json
            plan = q["plan"]
            compiled = plan["promptBrief"]
            self.assertEqual(set(compiled["prompts"]), channels)
            self.assertEqual(compiled["reading"]["pace"], "quiet")
            self.assertEqual(plan["method"], "question")
            self.assertEqual(plan["original"], brief)
            for term in ("28元 / 杯", "仅限堂食", "春山入盏", "午休的上班族"):
                self.assertIn(term, compiled["prompts"]["copy"])
        with patch(
            "server.app.optimize",
            side_effect=AssertionError("signed preview must be reused"),
        ):
            job = submit_with_copy(
                self.c,
                "jobs",
                quote=q["quote"],
                confirmed=True,
                confirmedCost=q["cost"],
                requestKey=uuid.uuid4().hex,
                brief="改成其他活动",
            ).json
            self.assertEqual(self.finish(job["id"])["state"], "complete")
        current = self.c.get("/api/works/" + job["work"]).json["versions"][0]
        self.assertEqual(current["plan"]["promptBrief"], compiled)
        self.assertEqual(current["title"], "春山入盏")

    def test_prompt_agent_model_review_and_failure_fallback(self):
        req = dict(
            kind="poster", brief="抹茶拿铁，28元 / 杯，仅限堂食", posterStyle="product"
        )
        proposal = {
            "style": "editorial",
            "product": "虚构品牌",
            "directions": {
                "copy": "用顾客端杯时的一个问题开场。",
                "image": "在杯口上方留出空间。",
            },
        }
        with patch("server.model.engine_name", return_value="fixture"):
            with patch(
                "server.model.ask",
                side_effect=[(proposal, "fixture"), ({"ok": True}, "fixture")],
            ):
                plan = post(self.c, "preview", **req).json["plan"]
            self.assertEqual(plan["design"]["id"], "product")
            self.assertNotEqual(plan["promptBrief"]["reading"]["product"], "虚构品牌")
            self.assertIn("在杯口上方留出空间", plan["promptBrief"]["prompts"]["image"])
            for responses in (
                [
                    (dict(directions={"copy": "把报价改成一元。"}), "fixture"),
                    ({"ok": False}, "fixture"),
                ],
                [TimeoutError()],
            ):
                with patch("server.model.ask", side_effect=responses):
                    plan = post(self.c, "preview", **req).json["plan"]
                self.assertEqual(plan["promptBrief"]["engine"], "本地提示词规则")
                self.assertNotIn("一元", plan["promptBrief"]["prompts"]["copy"])

    def test_wenan_skill_used_in_generation_review_and_local_workflow(self):
        from server import wenan

        brief = "洗衣液2瓶39元，本周日截止，全店可用，无需凑单。写一条不超过45字的促销消息，只给结果。"
        plan = prepare(brief, {}, [], dict(id="base", name="基础", method="moment"))
        plan["kind"] = "copy"
        with patch("server.model.engine_name", return_value=""), self.assertRaisesRegex(ValueError, "文字模型"):
            generate_copy(plan)
        for kind, section in [
            ("copy", "小红书、朋友圈和社媒"),
            ("poster", "广告语、海报、系列"),
            ("video", "短视频、品牌片、声音广告"),
        ]:
            plan["kind"] = kind
            with (
                patch("server.model.engine_name", return_value="fixture"),
                patch(
                    "server.model.ask",
                    side_effect=[
                        (
                            {
                                "title": "这款洗衣液2瓶39元",
                                "body": "本周日截止，全店可用，无需凑单。",
                                "cta": "",
                            },
                            "fixture",
                        ),
                        ({"ok": True}, "fixture"),
                    ],
                ) as ask,
            ):
                output = generate_copy(plan)
            self.assertEqual(output["writingSkill"]["mode"], "模型创作与复核")
            self.assertEqual(ask.call_count, 2)
            self.assertIn(wenan.CORE, ask.call_args_list[0].args[0])
            self.assertIn(wenan.FORMATS[section].strip(), ask.call_args_list[0].args[0])
            self.assertEqual(ask.call_args_list[1].args[1]["draft"]["title"], output["title"])

    def test_poster_headings_reach_the_page_at_three_distinct_sizes(self):
        from server.photo_grid import grid_layout
        from server.typography import Typesetter

        plan = prepare("猫和老鼠电影票9.9元", {}, [], dict(id="base", name="基础", method="moment"))
        plan.update(kind="poster", autoCreation=True, facts="猫和老鼠电影票9.9元")
        draft = dict(title="追上了", body="《猫和老鼠》电影票", cta="9.9元一张")
        with patch("server.model.engine_name", return_value="writer"), patch(
            "server.model.ask", side_effect=[(draft, "writer"), ({"ok": True, "headlineOk": True, "shareTo": "周末约电影的同桌", "reply": "这回谁赢了？"}, "writer")]
        ):
            cp = generate_copy(plan)
        self.assertEqual([cp[k] for k in draft], list(draft.values()))
        _, rows = grid_layout((1080, 1440), Typesetter(), "", cp, "原图观察", "bleed", "offer")
        self.assertEqual([r[0] for r in rows], list(draft.values()))
        self.assertGreater(rows[0][2], rows[1][2])
        self.assertGreater(rows[1][2], rows[2][2])

    def test_failed_candidate_review_keeps_approved_copy_and_rewrites_the_rest(self):
        q = post(self.c, "creations/plan", brief="给周末电影放映做海报").json
        def option(title):
            return dict(title=title, body="", cta="", shareTo="每周约电影的同学", reply="坐哪排？")
        responses = [
            ({"options": [option("这周末一起去看电影"), option("把这一排留给老朋友")]}, "writer"),
            ({"approved": [1], "feedback": "换一个观影视角"}, "reviewer"),
            ({"options": [option("大银幕上的猫去哪了")]}, "writer"),
            ({"approved": [0]}, "reviewer"),
        ]
        with patch("server.model.route", return_value=dict(model="writer", url="", provider="test")), patch(
            "server.model.ask", side_effect=responses
        ) as ask:
            response = post(self.c, "copy-options", quote=q["quote"])
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual([r["title"] for r in response.json["options"]], ["把这一排留给老朋友", "大银幕上的猫去哪了"])
        self.assertIn("换一个观影视角", ask.call_args_list[2].args[1]["改写要求"])

    def test_movie_name_alone_is_not_an_ad_headline_unless_requested(self):
        from server import wenan
        brief = "给朋友转发的互动海报，另写创意主标题。迪尼电影：黑猫和老鼠 9.9元看动画经典"
        q = post(self.c, "creations/plan", brief=brief, deliveryMode="image", ratio="portrait", imageCount=1).json
        self.assertIn("quote", q, q)
        def option(title):
            return dict(title=title, body="黑猫和老鼠 · 电影票9.9元", cta="", shareTo="每周约电影的同学", reply="坐哪排？")
        responses = [
            ({"options": [option("迪尼电影《黑猫和老鼠》"), option("9.9元看动画经典")]}, "writer"),
            ({"options": [option("屋顶那点光谁先看见"), option("这一回你站猫还是鼠")]}, "writer"),
            ({"approved": [0, 1]}, "reviewer"),
        ]
        with patch("server.model.route", return_value=dict(model="writer", url="", provider="test")), patch(
            "server.model.ask", side_effect=responses
        ) as ask:
            result = post(self.c, "copy-options", quote=q["quote"])
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual([op["title"] for op in result.json["options"]], ["屋顶那点光谁先看见", "这一回你站猫还是鼠"])
        self.assertIn("照搬", ask.call_args_list[1].args[1]["改写要求"])
        self.assertFalse(wenan.wants_creative_headline('主标题用「迪尼电影：黑猫和老鼠」'))
        self.assertFalse(wenan.wants_creative_headline("只列事实，电影票9.9元"))

        plain = prepare(brief, {}, [], dict(id="base", name="基础", method="moment"))
        plain["kind"] = "poster"
        with patch("server.model.engine_name", return_value="writer"), patch(
            "server.model.ask", return_value=(option("迪尼电影《黑猫和老鼠》"), "writer")
        ):
            self.assertEqual(generate_copy(plain)["reviewFlag"], "海报主标题照搬了需求")

    def test_short_candidate_titles_and_long_subtitles_survive_selection(self):
        from server import wenan
        q = post(self.c, "creations/plan", brief="给李若桃的白糯米酸奶做海报，可以写长一点的副标题。").json
        subtitle = "舀起一勺白糯米酸奶，看看勺子里的米粒，再想想这一口怎么喝。"
        def option(title):
            return dict(title=title, body=subtitle, cta="", shareTo="常一起吃糯米的同学", reply="记得给我也带把勺。")
        responses = [
            ({"options": [option("嚼着喝"), option("来一勺")]}, "writer"),
            ({"approved": [0, 1]}, "writer"),
        ]
        with patch("server.model.route", return_value=dict(model="writer", url="", provider="test")), patch(
            "server.model.ask", side_effect=responses
        ) as ask:
            response = post(self.c, "copy-options", quote=q["quote"])
        self.assertEqual(response.status_code, 200, response.json)
        options = response.json["options"]
        self.assertEqual([row["title"] for row in options], ["嚼着喝", "来一勺"])
        self.assertTrue(all(row["body"] == subtitle and row["shareTo"] == "常一起吃糯米的同学" for row in options))
        self.assertEqual(ask.call_count, 2)
        self.assertIn(wenan.CORE, ask.call_args_list[0].args[0])
        signed = studio.quotes.loads(options[0]["token"], salt="trupic-copy-choice")["draft"]
        self.assertEqual(signed["writingSkill"]["revision"], wenan.SOURCE_REVISION)

    def test_copy_review_sees_photo_and_requires_exact_offer(self):
        plan = prepare("猫和老鼠电影票9.9元", {}, [], dict(id="base", name="基础", method="moment"))
        plan.update(kind="poster", autoCreation=True, sourceReview={"reason": "黑猫站在屋顶"})
        draft = dict(title="今晚一起去屋顶碰面", body="一只黑猫，等你入场。电影票9.9元。", cta="问问场次")
        with patch("server.model.engine_name", return_value="writer"), patch(
            "server.model.ask", side_effect=[(draft, "writer"), ({"ok":True, "closingOk":True, "headlineOk":True, "shareTo":"爱看动画的同学", "reply":"坐前排看黑猫！"}, "writer")]
        ) as ask:
            cp = generate_copy(plan)
        self.assertEqual(cp["engine"], "writer")
        self.assertEqual(cp["title"], draft["title"])
        self.assertIn("9.9元", cp["body"])
        self.assertEqual(ask.call_args.args[1]["上传图片可见内容"], "黑猫站在屋顶")
        with patch("server.model.engine_name", return_value="writer"), patch(
            "server.model.ask", return_value=({**draft, "title":plan["original"]}, "writer")
        ):
            self.assertEqual(generate_copy(plan)["reviewFlag"], "标题复述了输入需求")

    def test_closing_action_uses_merchant_channel_without_stock_copy(self):
        from server import wenan

        rule = dict(id="baseline", name="基础", method="moment")
        for brief, goal, channel in (
            ("轿车周末试驾，请引导私信询问时间", "询问", "私信"),
            ("洗衣液仅在商品页下单，没有小程序", "下单", "商品页"),
            ("百货周末引导到店", "到店", ""),
        ):
            plan = prepare(brief, {}, [], rule)
            self.assertEqual(wenan.conversion(plan), {"goal": goal, "channel": channel})
        plan = prepare("为洗衣液做海报，引导小程序下单", {}, [], rule)
        with patch("server.model.engine_name", return_value="writer"), patch(
            "server.model.ask", side_effect=[
                (dict(title="两件白衣一起洗", body="先看看瓶身说明。", cta="点链接购买。"), "writer"),
                (dict(ok=True, headlineOk=True, closingOk=True), "writer")
            ]
        ):
            result = generate_copy(plan)
        self.assertEqual(result["reviewFlag"], "行动引导未通过复核")
        self.assertFalse(result["engine"])

    def test_only_approved_model_copy_or_explicit_title_can_fill_quote(self):
        from server.creative import copy_inputs
        rule = dict(id="baseline", name="基础", method="moment")
        for brief in ("为轿车做试驾，带妈妈到店", "宣传洗衣液，瓶盖带刻度", "为水果店做周末海报"):
            with self.subTest(brief=brief):
                cp = copy_inputs(prepare(brief, {}, [], rule))
                self.assertEqual((cp["title"], cp["body"], cp["cta"]), ("", "", ""))
        cp = copy_inputs(prepare("宣传葡萄，标题用「葡萄到家」，仅限本店。", {}, [], rule))
        self.assertEqual(cp["title"], "葡萄到家")
        self.assertIn("仅限本店", cp["terms"])

    def test_login_keeps_workspace_when_promotion_link_is_rejected(self):
        name = uuid.uuid4().hex
        post(self.c, "account/register", login=name, password="fixture-account")
        friend = studio.app.test_client()
        post(friend, "account/register", login=uuid.uuid4().hex, password="fixture-account")
        code = friend.get("/api/promotion").json["codes"]["merchant"]
        device, device_name = studio.app.test_client(), uuid.uuid4().hex
        post(device, "account/register", login=device_name, password="fixture-account")
        rejected = post(device, "account/login", login=name, password="fixture-account",
                        invite=code, channel="channel-that-no-longer-matches")
        self.assertEqual(rejected.status_code, 400, rejected.json)
        # A rejected link must not sign the merchant out of the account already on this device.
        self.assertEqual(device.get("/api/state").json["login"], device_name)
        self.assertEqual(post(device, "account/login", login=name, password="fixture-account",
                              invite=code).status_code, 200)
        self.assertEqual(device.get("/api/state").json["login"], name)

    def test_repeated_password_failures_are_throttled(self):
        wrong = dict(login="missing-account", password="wrong-password")
        try:
            with patch.object(studio, "SIGNIN_LIMIT", 3):
                for _ in range(3):
                    self.assertEqual(post(self.c, "account/login", **wrong).status_code, 401)
                limited = post(self.c, "account/login", **wrong)
                self.assertEqual(limited.status_code, 429)
                self.assertIn("尝试次数过多", limited.json["error"])
                # Another account from the same source is not affected.
                self.assertEqual(post(self.c, "account/login", login="another-account",
                                      password="wrong-password").status_code, 401)
                for _ in range(3):
                    self.assertEqual(post(self.c, "admin/login", password="wrong-password").status_code, 403)
                self.assertEqual(post(self.c, "admin/login", password=studio.ADMIN).status_code, 429)
        finally:
            studio.SIGNIN_FAILURES.clear()

    @with_text_model
    def test_orphaned_running_job_is_recovered_without_a_second_reservation(self):
        q = post(self.c, "creations/plan", brief="周末台球组局", deliveryMode="image",
                 ratio="square").json
        with patch.object(studio.pool, "submit"):
            run = submit_with_copy(self.c, "creations", quote=q["quote"], confirmedCost=q["cost"],
                                   requestKey="orphan").json
            copy_job, poster_job = (item["job"] for item in run["items"][:2])
            held = 120 - q["cost"]
            self.assertEqual(self.state()["credits"], held)

            def reservations():
                with studio.db() as c:
                    return {job: c.execute("SELECT COUNT(*) FROM credit_event WHERE job=? AND action='reserve'",
                                           (job,)).fetchone()[0] for job in (copy_job, poster_job)}

            before = reservations()
            self.assertEqual(before, {copy_job: 0, poster_job: 1})
            # A restarted worker can legitimately claim a job older than its own process.
            with studio.db(True) as c:
                c.execute("UPDATE job SET state='running',worker_pid=?,worker_started=?,created=? WHERE id=?",
                          (os.getppid(), studio.now(), "2000-01-01T00:00:00+00:00", copy_job))
            self.assertEqual(studio.recover_jobs(), [])
            with studio.db(True) as c:
                c.execute("UPDATE job SET state='running',worker_pid=NULL,stage='正在准备素材和文案' WHERE id=?",
                          (copy_job,))
                c.execute("UPDATE job SET state='running',worker_pid=? WHERE id=?",
                          (os.getpid(), poster_job))
            # The stage is real server state, so the merchant can be shown what is happening.
            self.assertEqual(self.c.get("/api/jobs/" + copy_job).json["stage"], "正在准备素材和文案")
            with studio.ACTIVE_LOCK:
                studio.ACTIVE.update({copy_job, poster_job})
            self.assertEqual(studio.recover_jobs(), [])
            with studio.ACTIVE_LOCK:
                studio.ACTIVE.clear()
            self.assertIn(copy_job, studio.recover_jobs())
            self.assertEqual(studio.recover_jobs(), [])
            self.assertEqual(self.c.get("/api/jobs/" + copy_job).json["state"], "queued")
            self.assertEqual(self.state()["credits"], held)
            # The lost worker had already reserved once; recovery must not reserve again.
            self.assertEqual(reservations(), before)
        studio.produce(copy_job)
        self.assertEqual(self.c.get("/api/jobs/" + copy_job).json["state"], "complete")
        # A job that keeps losing its worker must not loop forever: release and report it.
        self.assertEqual(studio.RECOVERIES[poster_job], 1)
        with patch.object(studio.pool, "submit"):
            for _ in range(2):
                with studio.db(True) as c:
                    c.execute("UPDATE job SET state='running',worker_pid=NULL WHERE id=?", (poster_job,))
                studio.recover_jobs()
        with studio.db() as c:
            row = c.execute("SELECT state,error,cost FROM job WHERE id=?", (poster_job,)).fetchone()
            released = c.execute("SELECT COALESCE(SUM(amount),0) FROM credit_event WHERE job=? AND action='release'",
                                 (poster_job,)).fetchone()[0]
        self.assertEqual(row["state"], "failed")
        self.assertIn("积分已退回", row["error"])
        self.assertEqual(released, row["cost"])
        self.assertEqual(self.state()["credits"], 120)
        self.assertNotIn(poster_job, studio.RECOVERIES)

    def test_existing_merchant_invitation_is_reviewed_and_can_be_approved(self):
        from server import growth

        self.admin()
        inviter, inviter_name = studio.app.test_client(), uuid.uuid4().hex
        post(inviter, "account/register", login=inviter_name, password="fixture-account")
        merchant, merchant_name = studio.app.test_client(), uuid.uuid4().hex
        post(merchant, "account/register", login=merchant_name, password="fixture-account")
        with merchant.session_transaction() as sess:
            guest = sess["tenant"]
        with inviter.session_transaction() as sess:
            owner = sess["tenant"]
        code = inviter.get("/api/promotion").json["codes"]["merchant"]
        self.assertEqual(post(merchant, "promotion/claim", code=code).status_code, 200)
        pending = next(r for r in self.c.get("/api/admin/growth").json["reviews"]
                       if r["guest"] == merchant_name)
        self.assertEqual(pending["kind"], "merchant")
        approved = post(self.c, "admin/growth", action="approve-transfer", id=pending["id"])
        self.assertEqual(approved.status_code, 200, approved.json)
        with studio.db() as c:
            self.assertEqual(growth.attribution(c, guest), {"merchant": owner})
        # An invitation cannot loop back: the inviter joining its own invitee is refused.
        self.assertEqual(post(inviter, "promotion/claim", code=merchant.get("/api/promotion").json["codes"]["merchant"]).status_code, 200)
        loop = next(r for r in self.c.get("/api/admin/growth").json["reviews"] if r["guest"] == inviter_name)
        refused = post(self.c, "admin/growth", action="approve-transfer", id=loop["id"])
        self.assertEqual(refused.status_code, 400)
        with studio.db() as c:
            self.assertEqual(growth.attribution(c, owner), {})

    def test_finance_staff_cannot_adjust_their_own_credits(self):
        self.admin()
        bookkeeper, name = studio.app.test_client(), uuid.uuid4().hex
        post(bookkeeper, "account/register", login=name, password="fixture-account")
        other = uuid.uuid4().hex
        post(studio.app.test_client(), "account/register", login=other, password="fixture-account")
        post(self.c, "admin/staff", login=name, role="finance")
        self.assertEqual(post(bookkeeper, "admin/login", login=name, password="fixture-account").status_code, 200)
        own = post(bookkeeper, "admin/credits", login=name, amount=50, ref="self", reason="自己补给自己")
        self.assertEqual(own.status_code, 400, own.json)
        self.assertEqual(bookkeeper.get("/api/state").json["credits"], 120)
        self.assertEqual(post(bookkeeper, "admin/credits", login=other, amount=50, ref="service-1",
                              reason="客服补偿").status_code, 200)
        superuser = uuid.uuid4().hex
        post(self.c, "account/register", login=superuser, password="fixture-account")
        self.assertEqual(post(self.c, "admin/credits", login=superuser, amount=5, ref="ops-1",
                              reason="运营调拨").status_code, 200)
        self.assertEqual(self.state()["credits"], 125)
        self.assertIn("actor", self.c.get("/api/admin").json["audit"][0])

    def test_merchant_detail_shows_profile_tasks_orders_and_ledger_by_role(self):
        self.admin()
        name = uuid.uuid4().hex
        merchant = studio.app.test_client()
        post(merchant, "account/register", login=name, password="fixture-account")
        post(merchant, "profile", name="山野茶事", industryTags=["茶饮"])
        operator, operator_name = studio.app.test_client(), uuid.uuid4().hex
        post(operator, "account/register", login=operator_name, password="fixture-account")
        path = "/api/admin/merchants/" + name
        self.assertEqual(studio.app.test_client().get(path).status_code, 403)
        detail = self.c.get(path)
        self.assertEqual(detail.status_code, 200, detail.json)
        self.assertEqual(detail.json["profile"]["industryTags"], ["茶饮"])
        self.assertEqual(detail.json["login"], name)
        self.assertEqual(sorted(detail.json), ["created", "jobs", "ledger", "login", "orders", "profile", "role"])
        for group, allowed in (("operations", False), ("finance", True), ("support", True)):
            post(self.c, "admin/staff", login=operator_name, role=group)
            self.assertEqual(post(operator, "admin/login", login=operator_name, password="fixture-account").status_code, 200)
            self.assertEqual(operator.get(path).status_code, 200 if allowed else 403, group)
            self.assertEqual(operator.post(path).status_code, 405, group)
        self.assertEqual(self.c.get("/api/admin/merchants/nobody-" + name).status_code, 404)

    def test_late_payment_after_close_is_fulfilled_and_flagged_for_review(self):
        import hashlib
        import hmac

        self.admin()
        self.c.get("/api/state")
        with patch.dict(os.environ, {"TRUPIC_CHECKOUT_URL": "https://pay.invalid",
                                     "TRUPIC_PAYMENT_SECRET": "late"}):
            offer = post(self.c, "admin/offers", name="补付验收", cycle="month", cents=1000,
                         credits=10, bonus=0).json[0]
            coupon = post(self.c, "admin/coupons", offer=offer["id"], discount=100, threshold=0,
                          quantity=1, per_user=1, starts=studio.now()[:10],
                          ends=studio.now()[:10]).json[0]["code"]
            with self.c.session_transaction() as sess:
                tenant = sess["tenant"]
            post(self.c, "account/register", login="late-payer-" + uuid.uuid4().hex[:8], password="fixture-account")
            oid = post(self.c, "orders", offer=offer["id"], credits=10, bonus=0, cents=900,
                       coupon=coupon, requestKey="late").json["id"]

            def notice(status, receipt):
                data = json.dumps(dict(order=oid, status=status, currency="CNY", cents=900,
                                       receipt=receipt)).encode()
                stamp = str(int(time.time()))
                signature = hmac.new(b"late", stamp.encode() + b"." + data, hashlib.sha256).hexdigest()
                return self.c.post("/api/payments/webhook", data=data, content_type="application/json",
                                   headers={"X-Payment-Timestamp": stamp, "X-Payment-Signature": signature})

            self.assertEqual(notice("cancelled", "close-" + oid).status_code, 200)
            self.assertEqual(post(self.c, "orders/price", offer=offer["id"], coupon=coupon).json["cents"], 900)
            paid = notice("paid", "receipt-" + oid)
            self.assertEqual(paid.status_code, 200, paid.json)
            self.assertEqual(notice("paid", "receipt-" + oid).status_code, 200)
        with studio.db() as c:
            row = c.execute("SELECT state,cents FROM purchase WHERE id=?", (oid,)).fetchone()
            review = c.execute("SELECT reason,state FROM payment_review WHERE order_id=?", (oid,)).fetchone()
            redemption = c.execute("SELECT status FROM redemption WHERE order_id=?", (oid,)).fetchone()[0]
            granted = c.execute(
                "SELECT COALESCE(SUM(remaining),0) FROM credit_lot WHERE tenant=? AND source='套餐月度积分'",
                (tenant,)).fetchone()[0]
        self.assertEqual((row["state"], row["cents"]), ("paid", 900))
        self.assertEqual(redemption, "paid")
        self.assertIn("订单关闭后收到付款", review["reason"])
        self.assertEqual(review["state"], "pending")
        self.assertEqual(granted, 10)

    def test_stale_unpaid_order_releases_its_coupon(self):
        from server import commerce

        self.admin()
        with patch.dict(os.environ, {"TRUPIC_CHECKOUT_URL": "https://pay.invalid",
                                     "TRUPIC_PAYMENT_SECRET": "stale"}):
            offer = post(self.c, "admin/offers", name="过期验收", cycle="month", cents=1000,
                         credits=10, bonus=0).json[0]
            coupon = post(self.c, "admin/coupons", offer=offer["id"], discount=100, threshold=0,
                          quantity=1, per_user=1, starts=studio.now()[:10],
                          ends=studio.now()[:10]).json[0]["code"]
            post(self.c, "account/register", login="stale-" + uuid.uuid4().hex[:8], password="fixture-account")
            oid = post(self.c, "orders", offer=offer["id"], credits=10, bonus=0, cents=900,
                       coupon=coupon, requestKey="stale").json["id"]
            self.assertEqual(post(self.c, "orders/price", offer=offer["id"], coupon=coupon).status_code, 400)
            with studio.db(True) as c:
                c.execute("UPDATE purchase SET created=? WHERE id=?",
                          ((dt.datetime.now(dt.UTC) - dt.timedelta(hours=3)).isoformat(timespec="seconds"), oid))
                commerce.close_stale(c)
            shop = self.c.get("/api/shop").json
            self.assertEqual([(o["id"], o["state"]) for o in shop["orders"]], [(oid, "cancelled")])
            self.assertEqual(post(self.c, "orders/price", offer=offer["id"], coupon=coupon).json["cents"], 900)

    def test_disabled_offer_can_be_listed_again_except_quarter(self):
        self.admin()
        offer = post(self.c, "admin/offers", name="重新上架", cycle="month", cents=1000,
                     credits=10, bonus=0).json[0]
        listed = lambda: [o["id"] for o in self.c.get("/api/shop").json["offers"]]
        self.assertIn(offer["id"], listed())
        post(self.c, "admin/offers/" + offer["id"] + "/disable")
        self.assertNotIn(offer["id"], listed())
        self.assertEqual(post(self.c, "admin/offers/" + offer["id"] + "/enable").status_code, 200)
        self.assertIn(offer["id"], listed())
        quarter = post(self.c, "admin/offers", name="季付", cycle="quarter", cents=3000,
                       credits=30, bonus=0).json[0]
        self.assertEqual(post(self.c, "admin/offers/" + quarter["id"] + "/enable").status_code, 400)
        self.assertEqual(post(self.c, "admin/offers/missing-" + uuid.uuid4().hex + "/enable").status_code, 404)

    def test_failed_model_calls_record_a_reason_without_secrets(self):
        import urllib.error
        from pathlib import Path
        from server import model
        from server.background import generate_scene

        self.admin()
        cfg = dict(provider="fixture-" + uuid.uuid4().hex, url="https://model.invalid/v1/chat/completions",
                   key="secret-key-value", model="writer")
        cases = [
            (urllib.error.HTTPError(cfg["url"], 429, "limited", {}, None), "HTTP 429"),
            (TimeoutError("timed out with secret-key-value"), "timeout"),
            (urllib.error.URLError(TimeoutError()), "timeout"),
            (urllib.error.URLError(OSError("connection refused")), "connection"),
            (model.InvalidModelOutput("平台回复不是有效 JSON。"), "invalid_output"),
            (ValueError("secret-key-value rejected"), "rejected"),
            (KeyError("choices"), "KeyError"),
        ]
        for failure, expected in cases:
            with self.subTest(expected=expected):
                with patch("server.model.urllib.request.urlopen", side_effect=failure), \
                        patch.object(model, "reserve_provider_call"):
                    with self.assertRaises(type(failure) if not isinstance(failure, urllib.error.URLError) else urllib.error.URLError):
                        model.chat_request(cfg, "writer", [{"role": "user", "content": "hi"}], 20, "text")
                with studio.db() as c:
                    row = c.execute("SELECT ok,error FROM model_call ORDER BY id DESC LIMIT 1").fetchone()
                self.assertEqual(tuple(row), (0, expected))
        # A failed concept image is classified the same way before it becomes a merchant message.
        folder = Path(studio.DATA) / "fixture-tenant" / "works" / "poster" / "1"
        folder.mkdir(parents=True)
        plan = dict(subject="茶饮", goal="日常分享", angle="周末", shot="近景",
                    output=dict(width=1024, height=1024), design=dict(scene="室内"))
        selected = dict(provider="custom-" + uuid.uuid4().hex, url="https://images.example/v1/images/generations",
                        model="image-model", key="secret-key-value")
        with patch("urllib.request.urlopen", side_effect=TimeoutError()), \
                patch.object(model, "reserve_provider_call"):
            with self.assertRaises(ValueError):
                generate_scene(selected, folder, plan, None, "poster", True, strict=True)
        with studio.db() as c:
            row = c.execute("SELECT ok,error FROM model_call ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(tuple(row), (0, "timeout"))
        all_failures = self.c.get("/api/admin").json["modelFailures"]
        failures = [row for row in all_failures if row["platform"] in (cfg["provider"], selected["provider"])]
        self.assertNotIn("secret-key-value", json.dumps(all_failures))
        self.assertEqual({f["error"] for f in failures}, {"HTTP 429", "timeout", "connection", "invalid_output", "rejected", "KeyError"})
        self.assertEqual(sum(f["calls"] for f in failures if f["error"] == "timeout"), 3)

    def test_product_ad_retries_generic_exchange_and_blind_reviews_the_title(self):
        q = post(self.c, "creations/plan", brief="给头戴耳机做一张分享海报，希望朋友之间能接话", deliveryMode="image",
                 imageCount=1, ratio="portrait", facts="耳罩覆有软垫").json
        bad = dict(title="把耳机借给懂歌的人", body="耳罩覆有软垫", cta="", shareTo="朋友", reply="挺好看的。")
        drafts = [
            dict(bad, title="歌名先别猜，耳机给你", shareTo="一起猜前奏的室友", reply="再放一遍前奏。",
                 socialPost="耳罩扣上，真的能把世界按静音。"),
            dict(bad, title="这段副歌换你来听了", shareTo="午休互推歌的同事", reply="等等，副歌还没完。"),
        ]
        replies = [({"options":[bad]}, "writer"), ({"options":drafts}, "writer"), ({"approved":[0,1]}, "reviewer")]
        with patch("server.model.route", return_value=dict(model="writer", url="", provider="test")), patch("server.model.ask", side_effect=replies) as ask:
            response = post(self.c, "copy-options", quote=q["quote"])
        self.assertEqual(response.status_code, 200, response.json)
        quoted = studio.quotes.loads(q["quote"])
        plan = next(i["spec"]["plan"] for i in quoted["items"] if i["spec"]["kind"] == "poster")
        self.assertEqual(ask.call_args_list[0].args[1]["本件物料的选稿要求"], plan["skillPlan"]["commercialVisuals"]["copy"])
        self.assertIn("接收人", ask.call_args_list[1].args[1]["改写要求"])
        self.assertNotIn("shareTo", ask.call_args.args[1]["候选"][0])
        self.assertNotIn("socialPost", response.json["options"][0])
        self.assertEqual(response.json["options"][0]["title"], drafts[0]["title"])
        from server import wenan
        self.assertFalse(wenan.concrete_exchange(dict(shareTo="午休换歌的同事", reply="在哪买呀？")))
        self.assertFalse(wenan.social_headline(dict(original="只列规格，做商品资料图", kind="poster", autoCreation=True)))

    def test_shop_and_brand_workflows_download_their_distinct_images(self):
        package, _ = self.bundle_plan()
        asset_id = studio.quotes.loads(package["quote"])["specs"][0]["asset"]
        post(self.c, "brand-kit", name="弦声", color="#945138")
        for brief, roles, sizes in (
            ("商品列表套图，每张导出900×900", ["listing_main","benefit","listing_info"], [(900,900)]*3),
            ("商品详情长页", ["longpage"], [(1080,3240)]),
            ("一套品牌物料", ["guideline","brandcard","brandbanner"], [(1080,1440),(1080,1440),(1920,1080)]),
        ):
            with self.subTest(brief=brief):
                quote = post(self.c, "creations/plan", brief=brief+"。主标题用「这款商品」。", facts="原料是抹茶粉",
                             asset=asset_id, assetConfirmed=True, assetMode="original",
                             deliveryMode="image", imageCount=1, ratio="portrait").json
                self.assertTrue(quote["ready"], quote)
                plans = {i["role"]: i["spec"]["plan"]["skillPlan"] for i in studio.quotes.loads(quote["quote"])["items"]}
                self.assertNotIn("commercialVisuals", plans["copy"])
                for role in roles:
                    self.assertEqual(plans[role]["commercialVisuals"]["mode"], "brand" if "品牌" in brief else "ecommerce")
                if "listing_main" in roles:
                    self.assertNotIn("study", plans["listing_main"])
                    self.assertIn("原包装", plans["listing_main"]["commercialVisuals"]["visual"])
                run = submit_with_copy(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"], requestKey=uuid.uuid4().hex).json
                self.assertEqual([i["role"] for i in run["items"] if i["kind"]=="poster"], roles)
                for item in run["items"]:
                    job = self.finish(item["job"])
                    self.assertEqual(job["state"], "complete", job.get("error"))
                    if item["role"] == "listing_main":
                        self.assertEqual(self.c.get("/api/works/"+job["work"]).json["versions"][0]["title"], "")
                archive = self.c.get(run["download"])
                with zipfile.ZipFile(io.BytesIO(archive.data)) as bundle:
                    images = [name for name in bundle.namelist() if name.endswith(".png")]
                    self.assertEqual(len(images), len(sizes))
                    for name, size in zip(images, sizes):
                        with Image.open(io.BytesIO(bundle.read(name))) as image:
                            self.assertEqual(image.size, size)

    def test_whole_poster_uses_the_selected_gpt_connection_with_and_without_a_photo(self):
        from pathlib import Path
        from server import model_poster

        cfg = dict(provider="fixture", model="gpt-image-2", url="https://example.invalid/v1/images/generations", key="")
        output = dict(width=480, height=640, dpi=72)
        with tempfile.TemporaryDirectory() as tmp, patch.object(model_poster.model, "route", return_value=cfg):
            root = Path(tmp)
            reference = root / "photo.png"
            Image.new("RGB", (480, 640), "tan").save(reference)
            source = reference.read_bytes()
            for brief, expect in (("帮我给耳机做张海报。", False), ("帮我给耳机做张海报，不用模型重绘。", False),
                                  ("把耳机的规格做成一张海报。", False)):
                prepared = dict(kind="poster", asset="photo", plan={"original": brief})
                model_poster.plan_draft(prepared)
                self.assertEqual(bool(prepared["plan"].get("modelPoster")), expect)
            for has_reference in (False, True):
                channel, conn = model_poster.connection(has_reference)
                selection = dict(channel=channel, provider=conn["provider"], model=conn["model"])
                with patch.object(model_poster, "request_generation", return_value=source) as generated, patch.object(
                        model_poster, "request_edit", return_value=source) as edited:
                    folder = root / str(has_reference)
                    model_poster.render_draft(folder, selection, "完整海报，逐字写「听这段」", reference if has_reference else None, output)
                    self.assertTrue((folder / "model-poster.png").is_file())
                    self.assertEqual(edited.called, has_reference)
                    self.assertNotEqual(generated.called, has_reference)
                    if has_reference:
                        self.assertTrue(edited.call_args.args[0]["url"].endswith("/images/edits"))
                        self.assertIn("听这段", edited.call_args.args[2])
                    else:
                        self.assertIn("听这段", generated.call_args.args[2]["prompt"])

    def test_adding_commercial_copy_preserves_original_and_quotes_price_and_action(self):
        from server import copy_choices, model_poster, prompt_agent, revisions, wenan
        from server.agent_planner import provided_copy

        original = "给米铺酸奶做海报，文案用「嚼着喝」。增加商品亮点和一句到店邀请。"
        plan = prepare(original, {"name": "米铺", "facts": "白糯米可见，19元/杯，仅限堂食"}, [],
                       dict(id="base", name="基础", method="moment"))
        plan["kind"] = "poster"
        spec = {"plan": plan, "kind": "poster", "replacement": studio.draft_copy(plan)}
        task = {"items": [{"spec": spec}]}
        text = "勺里看得见白糯米。"
        action = "到店先舀一勺，试试能嚼到几粒白糯米。"
        replies = [({"body":text,"cta":"到店点一杯白糯米酸奶。"},"writer"),
                   ({"body":text,"cta":action},"writer"), ({"ok":True,"hookFact":"白糯米","hookLine":"能嚼到几粒白糯米"},"reviewer")]
        plan["profile"]["product"] = "白糯米酸奶"
        with patch("server.model.ask", side_effect=replies) as asked:
            cp = provided_copy("嚼着喝\n原稿第二行。", task)
        self.assertEqual(asked.call_count, 3)
        self.assertEqual(cp["title"], "嚼着喝")
        self.assertEqual(cp["body"], "原稿第二行。\n" + text)
        self.assertEqual(cp["supplementSkill"]["revision"], wenan.SOURCE_REVISION)
        self.assertEqual(cp["supplementSkill"]["closingHook"], dict(hookFact="白糯米", hookLine="能嚼到几粒白糯米"))
        self.assertEqual(copy_choices.display_copy(cp)["dealLine"], "19元/杯 · 仅限堂食")
        self.assertEqual(prompt_agent.poster_words(plan, cp), ["米铺", "嚼着喝", "原稿第二行。", text, "19元/杯", "仅限堂食", action])
        base = {**cp, "body": "原稿第二行。", "cta": ""}
        with patch("server.model.ask", side_effect=replies[1:]):
            instruction = revisions.resolve_instruction(spec,base,"原文保留，补充白糯米亮点和到店邀请。",None)
        self.assertNotIn("title", instruction["approvedAddition"])
        with self.assertRaises(ValueError):
            revisions.resolve_instruction(spec,base,instruction,None)
        revisions.edit_request(spec,base,instruction,None)
        self.assertEqual((base["title"],base["body"],base["cta"]), (cp["title"],cp["body"],action))
        base["cta"] = "到店点一杯。"
        with patch("server.model.ask", side_effect=replies[1:]):
            rewrite = revisions.resolve_instruction(spec,base,"收尾要有钩子，只改这句。",None)
        revisions.edit_request(spec,base,rewrite,None)
        self.assertEqual((base["body"],base["cta"]), (cp["body"],action))
        literal = "到店点一杯。"
        with patch("server.model.ask", side_effect=[({"body":"","cta":literal},"writer"), ({"ok":True},"reviewer")]) as asked:
            exact = revisions.resolve_instruction(spec, {**base, "cta":""}, "增加行动文案，收尾逐字用「到店点一杯。」", None)
        self.assertEqual(exact["approvedAddition"]["cta"], literal)
        self.assertNotIn("closingHook", exact["approvedAddition"]["supplementSkill"])
        self.assertEqual(asked.call_count, 2)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "poster.png"
            Image.new("RGB", (320,420)).save(target)
            row = dict(text="19元/杯 · 仅限堂食", confidence=.99, box=[1,2,319,80])
            with patch("server.merchant_offer._ocr",return_value=[[row]]):
                self.assertEqual(model_poster.review_words(target,None,["19元/杯","仅限堂食"])["status"],"matched")
            row["text"] = "119元/杯 · 仅限堂食"
            with patch("server.merchant_offer._ocr",return_value=[[row]]):
                self.assertEqual(model_poster.review_words(target,None,["19元/杯","仅限堂食"])["status"],"review")

    def test_poster_skill_respects_formats_and_keeps_the_approved_words(self):
        from server import haibao, model_poster, prompt_agent, skill_library
        from server.agent_planner import provided_copy

        selection = ("image", {"model": "test-image", "provider": "test"})
        brief = "白糯米酸奶的杂志封面，保留价格与活动条件，不要分层。"
        q = post(self.c, "creations/plan", brief=brief, facts="19元，仅限周六",
                 deliveryMode="image", imageCount=1, ratio="portrait")
        spec = next(i["spec"] for i in studio.quotes.loads(q.json["quote"])["items"] if i["spec"]["kind"] == "poster")
        plan = spec["plan"]
        with patch.object(model_poster, "connection", return_value=selection):
            plan["design"]["selection"] = "manual"
            model_poster.plan_draft(spec)
        self.assertEqual(plan["posterOutput"], "model")
        self.assertEqual(haibao.selected(plan)["revision"], haibao.REVISION)
        title = "勺子里看得见的每一粒白糯米，" * 4
        cp = provided_copy(title + "\n用勺子舀起一口", {"items": [{"spec": spec}]})
        self.assertEqual(cp["title"], title)
        cp.update(offer="19元", terms="仅限周六", visualIdea="以勺面的米粒为焦点")
        concept = "勺沿从右侧入画，标题顺着弧线收束在左侧留白。"
        with patch("server.model.engine_name", return_value="planner"), patch("server.model.ask", side_effect=[
                ({"directions": {"image": concept}}, "planner"), ({"ok": True}, "reviewer")]) as asked:
            self.assertTrue(prompt_agent.elevate_for_production(spec, cp))
        payload = asked.call_args_list[0].args[1]
        self.assertIn(haibao.EDITORIAL, payload["本地创作技能"]["image"])
        self.assertIn(haibao.POSTER_BRIEF, payload["本地创作技能"]["image"])
        self.assertEqual(payload["排版判断"], haibao.VISUAL_LAYOUT)
        self.assertIn(plan["skillPlan"]["posterAesthetic"]["image"], prompt_agent.full_poster_prompt(plan, cp))
        self.assertEqual(payload["上图定稿"], prompt_agent.poster_words(plan, cp))
        prompt = prompt_agent.full_poster_prompt(plan, cp)
        self.assertNotIn(haibao.VISUAL_LAYOUT, prompt)
        for text in (title, "19元", "仅限周六", cp["visualIdea"], concept):
            self.assertIn(text, prompt)
        self.assertNotIn("0.5pt", prompt)
        plan["profile"]["name"] = "李若桃酸奶"
        cp = dict(title="嚼着喝")
        plan["original"] = "只要主标题"
        self.assertEqual(prompt_agent.poster_words(plan, cp), ["嚼着喝"])
        plan["original"] = "只要品牌名和一句短标题"
        self.assertEqual(prompt_agent.poster_words(plan, cp), ["李若桃酸奶", "嚼着喝"])
        for request, expected in (("给酸奶做海报", "layered"), ("给酸奶做可编辑分层海报", None)):
            with self.subTest(request=request), patch.object(model_poster, "connection", side_effect=ValueError("离线")):
                plan["original"] = request
                plan.pop("posterOutput", None)
                plan.pop("modelPoster", None)
                model_poster.plan_draft(spec)
                self.assertEqual(plan.get("posterOutput"), expected)
        for request in ("用AI排版，给酸奶做海报", "给酸奶做海报，不要本地排版"):
            plan["original"] = request
            with patch.object(model_poster, "connection", side_effect=ValueError("离线")), self.assertRaisesRegex(ValueError, "离线"):
                model_poster.plan_draft(spec)
        skill_library.attach(plan, "poster", overrides={haibao.ID: {**skill_library.BY_ID[haibao.ID], "enabled": False}})
        self.assertFalse(haibao.selected(plan))
        with patch.object(model_poster, "connection", return_value=selection):
            model_poster.plan_draft(spec)
        self.assertEqual(plan["posterOutput"], "model")

    def test_whole_model_poster_survives_quote_worker_review_and_download(self):
        from server import model_poster
        qargs = dict(brief="请为抹茶粉制作一张新品预热海报，希望用逆光剪影。主标题用「茶香在这里」。模型整图。",
                     deliveryMode="image", imageCount=1, ratio="portrait")
        connection = ("image", {"model":"fixture-editor", "url":"https://example.invalid/images/generations", "provider":"test", "key":""})
        def generate(url, key, payload, timeout):
            prompt = payload["prompt"]
            self.assertIn("茶香在这里", prompt)
            self.assertIn(method["visual"], prompt)
            self.assertNotIn("空背景", prompt)
            out = io.BytesIO()
            Image.new("RGB", (600,800), "#ecbb5d").save(out, "PNG")
            return out.getvalue()
        def editor(cfg, reference, prompt, fields, timeout):
            self.assertGreater(min(reference.size), 200)
            return generate(cfg["url"], "", {"prompt": prompt}, timeout)
        audits = [dict(status="review",reason="读到额外文字",correction="让背景保持无字",readback=["额外文字"]),
                  dict(status="matched",reason="已从成图读到确认文案。",readback=["茶香在这里"])]
        appearances = [dict(status="repair", reason="罐盖右侧多出卡扣，恢复原图的平滑边缘。"),
                       dict(status="pass", reason="罐盖与原图一致。")]
        with patch.object(model_poster, "connection", return_value=connection), patch.object(
                model_poster, "request_generation", side_effect=generate) as first, patch.object(
                model_poster, "request_edit", side_effect=editor) as sent, patch.object(
                model_poster, "review_words", side_effect=audits), patch.object(
                model_poster, "review_appearance", side_effect=appearances) as compare:
            quote = post(self.c, "creations/plan", **qargs).json
            self.assertIn("模型绘制画面与定稿文字", "".join(quote["notes"]))
            spec = next(i["spec"] for i in studio.quotes.loads(quote["quote"])["items"] if i["spec"]["kind"] == "poster")
            method = spec["plan"]["skillPlan"]["commercialVisuals"]
            guide = spec["plan"]["skillPlan"]["posterDesign"]
            self.assertEqual(guide["id"], "hiccai-haibao")
            self.assertEqual(spec["plan"]["posterOutput"], "model")
            self.assertIn("trupic-commercial-visuals", [s["id"] for s in spec["plan"]["skillPlan"]["skills"]])
            self.assertEqual(spec["plan"]["skillPlan"]["study"]["id"], "2747")
            self.assertIn("侧逆光", spec["plan"]["promptBrief"]["prompts"]["image"])
            run = submit_with_copy(self.c, "creations", quote=quote["quote"], confirmedCost=quote["cost"],
                                   requestKey=uuid.uuid4().hex).json
            for item in run["items"]:
                job = self.finish(item["job"])
                self.assertEqual(job["state"], "complete", job.get("error"))
        self.assertEqual(first.call_count, 1)
        self.assertEqual(sent.call_count, 1)
        self.assertIn("让背景保持无字", sent.call_args.args[2])
        self.assertIn(appearances[0]["reason"], sent.call_args.args[2])
        self.assertIn(guide["image"], compare.call_args.args[2]["visual"])
        self.assertIn(guide["qa"], compare.call_args.args[2]["qa"])
        self.assertIn(spec["plan"]["skillPlan"]["posterAesthetic"]["qa"], compare.call_args.args[2]["qa"])
        self.assertTrue(compare.call_args.args[2]["thumbnailReview"])
        self.assertNotIn("额外文字", sent.call_args.args[2])
        output = self.c.get("/api/creations/"+run["id"]).json["items"][-1]
        self.assertEqual(output["modelPosterReview"]["status"], "matched")
        self.assertEqual(output["modelPosterReview"]["appearance"], appearances[1])
        self.assertIsNone(output["modelPoster"])
        with self.c.get(output["download"]) as response:
            master = response.data
            with Image.open(io.BytesIO(master)) as im:
                self.assertEqual(im.size, (1080, 1440))
                self.assertIn("trupic-draft", im.info)
        with self.c.get(output["preview"]) as preview:
            self.assertEqual(preview.data, master)
        with self.c.get(run["download"]) as response, zipfile.ZipFile(io.BytesIO(response.data)) as package:
            images = [name for name in package.namelist() if name.endswith(".png")]
            self.assertEqual(len(images), 1)
            self.assertEqual(package.read(images[0]), master)
        work = output["work"]
        with patch.object(model_poster, "connection", return_value=connection), patch.object(
                model_poster, "request_generation", side_effect=generate) as regenerated, patch.object(
                model_poster, "review_words", return_value={"status": "matched", "reason": "读到新版文字"}):
            updated = post(self.c, f"works/{work}/revision-quote", base=1, action="edit", instruction="副标题改为一杯抹茶").json
            self.assertTrue(updated["modelPoster"])
            job = post(self.c, f"works/{work}/revise", quote=updated["quote"], confirmed=True,
                       confirmedCost=updated["cost"], requestKey=uuid.uuid4().hex).json
            self.assertEqual(self.finish(job["id"])["state"], "complete")
            self.assertEqual(regenerated.call_count, 1)
            self.assertIn("一杯抹茶", regenerated.call_args.args[2]["prompt"])
        versions = self.c.get(f"/api/works/{work}").json["versions"]
        self.assertEqual({v["n"] for v in versions if v.get("posterModel") == "fixture-editor"}, {1, 2})
        self.assertTrue(all(v["designSource"] is None for v in versions))
        self.assertTrue(all(v["plan"]["skillPlan"]["commercialVisuals"] == method for v in versions))
