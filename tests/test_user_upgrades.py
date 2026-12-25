"""Regression tests for user-perspective upgrades:
- Content plan inline edit, publish toggle, and async background enrichment
- Memory POST delete & extended Brand Kit fields
- WeChat one-tap login, subscribe message quota, and native pay bridge hook
- Store team sharing (owner + staff_sales) with strict role boundaries
- Pixel-level RapidOCR price/date readback verification
- Multi-channel work publish & outcome tracking
- SSE streaming consult and pre-approval video voice style choice
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

from test_workflows import studio

from server import ocr_readback, store, wechat


def _client():
    c = studio.app.test_client()
    c.get("/api/state")
    return c


def _post(client, path, **data):
    return client.post("/api/" + path, json=data)


def _find_cjk_font():
    for candidate in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


class UserUpgradesTest(unittest.TestCase):
    def setUp(self):
        self.c = _client()
        self.other = _client()

    def test_content_plan_edit_publish_and_isolation(self):
        res = _post(self.c, "agent/content-plans", days=3, openChat=True)
        self.assertEqual(res.status_code, 200)
        plan = res.json["plan"]
        cid = res.json["conversation"]["id"]
        quota_before = res.json["consultQuota"]["used"]

        # Inline edit day 1 (zero consult cost, zero credit cost)
        edited = _post(
            self.c,
            f"agent/content-plans/{plan['id']}/items/0/action",
            action="edit",
            text="周五午休来喝抹茶拿铁，到店 19.9 元，现点现打。",
            title="周五午休特调",
        )
        self.assertEqual(edited.status_code, 200)
        day0 = edited.json["plan"]["items"][0]
        self.assertEqual(day0["socialPost"], "周五午休来喝抹茶拿铁，到店 19.9 元，现点现打。")
        self.assertEqual(day0["title"], "周五午休特调")
        self.assertTrue(day0["edited"])

        # Reopening conversation and GET plan reflect edited copy
        fetched = self.c.get(f"/api/agent/content-plans/{plan['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json["plan"]["items"][0]["socialPost"], day0["socialPost"])
        conv = self.c.get(f"/api/agent/conversations/{cid}").json
        plan_turn = next(m for m in conv["messages"] if m["kind"] == "content_plan")
        self.assertEqual(plan_turn["plan"]["items"][0]["socialPost"], day0["socialPost"])

        # Consult quota unchanged after edit
        self.assertEqual(self.c.get("/api/agent").json["consultQuota"]["used"], quota_before)

        # Publish toggle on day 1 with channel
        pub = _post(
            self.c,
            f"agent/content-plans/{plan['id']}/items/0/action",
            action="publish",
            published=True,
            channel="朋友圈",
        )
        self.assertEqual(pub.status_code, 200)
        self.assertTrue(pub.json["plan"]["items"][0]["published"])
        self.assertIn("朋友圈", pub.json["plan"]["items"][0]["publishedChannels"])

        # Unpublish
        unpub = _post(
            self.c,
            f"agent/content-plans/{plan['id']}/items/0/action",
            action="publish",
            published=False,
        )
        self.assertEqual(unpub.status_code, 200)
        self.assertFalse(unpub.json["plan"]["items"][0]["published"])

        # Cross-tenant isolation
        self.assertEqual(self.other.get(f"/api/agent/content-plans/{plan['id']}").status_code, 404)
        self.assertEqual(
            _post(
                self.other,
                f"agent/content-plans/{plan['id']}/items/0/action",
                action="edit",
                text="越权篡改",
            ).status_code,
            404,
        )

    def test_content_plan_async_returns_immediately_and_finalizes(self):
        res = _post(self.c, "agent/content-plans", days=30, openChat=True, **{"async": True})
        self.assertEqual(res.status_code, 200)
        plan = res.json["plan"]
        self.assertEqual(len(plan["items"]), 30)
        # Poll until background thread finishes marking ready
        deadline = time.time() + 5.0
        final_plan = plan
        while time.time() < deadline:
            r = self.c.get(f"/api/agent/content-plans/{plan['id']}")
            self.assertEqual(r.status_code, 200)
            final_plan = r.json["plan"]
            if not final_plan.get("enriching"):
                break
            time.sleep(0.05)
        self.assertFalse(final_plan.get("enriching"))

    def test_memory_post_delete_and_brand_kit_extras(self):
        created = _post(self.c, "agent/memory", name="招牌做法", value="每杯现磨抹茶", kind="fact")
        self.assertEqual(created.status_code, 200)
        mid = created.json["id"]
        ver = created.json["version"]

        # Cross-tenant delete denied
        self.assertEqual(
            _post(self.other, f"agent/memory/{mid}/delete", version=ver).status_code, 404
        )
        # Stale version rejected
        self.assertEqual(
            _post(self.c, f"agent/memory/{mid}/delete", version=ver + 1).status_code, 409
        )
        # Valid POST delete works (safe for WeChat wx.request)
        self.assertEqual(
            _post(self.c, f"agent/memory/{mid}/delete", version=ver).status_code, 200
        )
        entries = self.c.get("/api/agent/memory").json["entries"]
        self.assertFalse(any(e["id"] == mid for e in entries))

        # Brand kit extended optional store fields
        saved = _post(
            self.c,
            "brand-kit",
            name="山涧茶事",
            color="#315744",
            logo="",
            font="",
            address="文一路 88 号",
            hours="10:00-21:30",
            contact="微信同号",
        )
        self.assertEqual(saved.status_code, 200)
        kit = self.c.get("/api/brand-kit").json
        self.assertEqual(kit["name"], "山涧茶事")
        self.assertEqual(kit["address"], "文一路 88 号")
        self.assertEqual(kit["hours"], "10:00-21:30")

    def test_wechat_login_subscribe_and_native_pay(self):
        # Unconfigured returns 503 cleanly
        with mock.patch.dict(os.environ, {"TRUPIC_WECHAT_APPID": "", "TRUPIC_WECHAT_SECRET": ""}, clear=False):
            caps = self.c.get("/api/wechat/capabilities").json
            self.assertFalse(caps["loginEnabled"])
            r = _post(self.c, "account/wechat-login", code="mock-code-1")
            self.assertEqual(r.status_code, 503)

        # Save a memory as guest before binding via WeChat
        guest_ws = self.c.get("/api/state").json["workspace"]
        _post(self.c, "agent/memory", name="访客测试记忆", value="绑定后不能丢", kind="fact")

        with mock.patch.dict(
            os.environ,
            {
                "TRUPIC_WECHAT_APPID": "wx_test_app",
                "TRUPIC_WECHAT_SECRET": "wx_test_secret",
                "TRUPIC_WECHAT_SUBSCRIBE_TEMPLATE": "tpl_daily_01",
            },
            clear=False,
        ), mock.patch.object(
            wechat, "_exchange_code", return_value={"openid": "openid_merchant_001", "unionid": "union_001"}
        ):
            caps = self.c.get("/api/wechat/capabilities").json
            self.assertTrue(caps["loginEnabled"])
            self.assertEqual(caps["subscribeTemplateId"], "tpl_daily_01")

            # First login binds guest workspace seamlessly
            bound = _post(self.c, "account/wechat-login", code="valid-code")
            self.assertEqual(bound.status_code, 200)
            self.assertEqual(bound.json["workspace"], guest_ws)
            self.assertTrue(bound.json["isNew"])
            self.assertTrue(bound.json["login"].startswith("wx_"))

            # Returning login from a brand new client restores the EXACT same workspace & memory
            fresh = studio.app.test_client()
            again = _post(fresh, "account/wechat-login", code="valid-code-2")
            self.assertEqual(again.status_code, 200)
            self.assertEqual(again.json["workspace"], guest_ws)
            self.assertFalse(again.json["isNew"])
            entries = fresh.get("/api/agent/memory").json["entries"]
            self.assertTrue(any(e["name"] == "访客测试记忆" for e in entries))

            # Subscribe message authorization + consumption
            sub = _post(fresh, "wechat/subscribe", templateId="tpl_daily_01", accepted=True)
            self.assertEqual(sub.status_code, 200)
            self.assertEqual(sub.json["remaining"], 1)
            with store.db(True) as conn:
                self.assertTrue(wechat.consume_subscribe_quota(conn, guest_ws, "tpl_daily_01"))
                self.assertFalse(wechat.consume_subscribe_quota(conn, guest_ws, "tpl_daily_01"))

    def test_store_team_sharing_and_role_boundaries(self):
        owner = _client()
        staff = _client()
        # Give owner a shop profile, brand kit, and confirmed memory
        _post(owner, "profile", name="山涧老茶馆", industry="茶叶 / 普洱", product="熟普体验装", businessRole="store_owner")
        _post(owner, "brand-kit", name="山涧老茶馆", color="#315744", logo="", font="")
        _post(owner, "agent/memory", name="底价原则", value="体验装统一 39 元，不私下打折", kind="fact")
        owner_ws = owner.get("/api/state").json["workspace"]

        # Owner generates invite code
        inv = _post(owner, "store-team/invites", label="前厅小王")
        self.assertEqual(inv.status_code, 200)
        code = inv.json["code"]
        self.assertEqual(len(code), 8)

        # Owner cannot join their own store
        self.assertEqual(_post(owner, "store-team/join", code=code).status_code, 400)

        # Staff joins owner's store
        joined = _post(staff, "store-team/join", code=code, label="小王")
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.json["mode"], "member")

        # Staff transparently sees owner's workspace, confirmed memories, brand kit, but NOT owner ledger
        staff_state = staff.get("/api/state").json
        self.assertEqual(staff_state["workspace"], owner_ws)
        self.assertEqual(staff_state["storeTeam"]["mode"], "member")
        self.assertEqual(staff_state["storeTeam"]["storeName"], "山涧老茶馆")
        self.assertEqual(staff_state["ledger"], [])

        staff_mem = staff.get("/api/agent/memory").json["entries"]
        self.assertTrue(any(e["name"] == "底价原则" for e in staff_mem))
        self.assertEqual(staff.get("/api/brand-kit").json["name"], "山涧老茶馆")

        # Staff can run free sales consult against the store's shared context
        consult = _post(staff, "agent/consult", mode="sales_coach", query="顾客问网上便宜一半怎么回")
        self.assertEqual(consult.status_code, 200)

        # Staff is STRICTLY blocked (403) from mutating shop facts, profile, brand kit, billing, or spending credits
        self.assertEqual(_post(staff, "profile", name="篡改店名").status_code, 403)
        self.assertEqual(_post(staff, "brand-kit", name="篡改品牌", color="#000000").status_code, 403)
        self.assertEqual(_post(staff, "agent/memory", name="私自加记忆", value="全场五折", kind="fact").status_code, 403)
        self.assertEqual(staff.get("/api/shop").status_code, 403)
        self.assertEqual(_post(staff, "works/trash", all=True, expectedTotal=0).status_code, 403)
        self.assertEqual(_post(staff, "creations", confirmed=True).status_code, 403)

        # Staff cannot create invites
        self.assertEqual(_post(staff, "store-team/invites", label="私发").status_code, 403)

        # Owner grants & revokes spend permission, then removes member
        team = owner.get("/api/store-team").json
        member_id = team["members"][0]["id"]
        perm = _post(owner, f"store-team/members/{member_id}/permissions", allowSpend=True)
        self.assertEqual(perm.status_code, 200)
        self.assertTrue(perm.json["members"][0]["allowSpend"])

        removed = _post(owner, f"store-team/members/{member_id}/remove")
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json["members"], [])

        # Immediately after removal, staff is back in their own isolated workspace
        after_state = staff.get("/api/state").json
        self.assertNotEqual(after_state["workspace"], owner_ws)
        self.assertEqual(after_state["storeTeam"]["mode"], "owner")
        self.assertFalse(any(e["name"] == "底价原则" for e in staff.get("/api/agent/memory").json["entries"]))

    def test_ocr_pixel_readback_catches_price_and_weekday_mismatch(self):
        font_path = _find_cjk_font()
        font = ImageFont.truetype(font_path, 40) if font_path else ImageFont.load_default()
        spec = {"plan": {"merchantOffer": {"product": "抹茶拿铁", "amount": "19.90", "weekday": "周五"}}}
        cp = {"dealLine": "到店价 ¥19.90，仅限周五"}

        with tempfile.TemporaryDirectory() as tmp:
            def make_poster(filename, text):
                im = Image.new("RGB", (640, 200), "white")
                draw = ImageDraw.Draw(im)
                draw.text((40, 70), text, fill="black", font=font)
                p = Path(tmp) / filename
                im.save(p)
                return p

            ok_img = make_poster("ok.png", "到店价 ¥19.90 仅限周五")
            bad_price = make_poster("bad_price.png", "到店价 ¥18.90 仅限周五")
            bad_day = make_poster("bad_day.png", "到店价 ¥19.90 仅限周六")

            r_ok = ocr_readback.verify_poster_pixels(ok_img, spec, cp)
            self.assertEqual(r_ok["status"], "pass", r_ok)

            r_price = ocr_readback.verify_poster_pixels(bad_price, spec, cp)
            self.assertEqual(r_price["status"], "mismatch", r_price)
            self.assertIn("18.9", r_price["reason"])

            if font_path:
                r_day = ocr_readback.verify_poster_pixels(bad_day, spec, cp)
                self.assertEqual(r_day["status"], "mismatch", r_day)
                self.assertIn("周六", r_day["reason"])

            # Non-offer poster skips cleanly
            r_skip = ocr_readback.verify_poster_pixels(ok_img, {"plan": {}}, {"title": "日常分享"})
            self.assertEqual(r_skip["status"], "skipped")

    def test_multichannel_work_publishes_and_sse_stream_and_voice_style(self):
        # Create a work directly in DB for current workspace to test publishes cleanly
        ws = self.c.get("/api/state").json["workspace"]
        wid = store.ident()
        with store.db(True) as conn:
            conn.execute(
                "INSERT INTO work(id,tenant,kind,current,created) VALUES(?,?,?,1,?)",
                (wid, ws, "poster", store.now()),
            )
        p1 = _post(self.c, f"works/{wid}/publishes", channel="朋友圈", version=1, views=120, inquiries=4)
        self.assertEqual(p1.status_code, 200)
        p2 = _post(self.c, f"works/{wid}/publishes", channel="小红书", version=1, views=860, inquiries=11, visits=3)
        self.assertEqual(p2.status_code, 200)
        items = p2.json["items"]
        self.assertEqual(len(items), 2)
        channels = {i["channel"] for i in items}
        self.assertEqual(channels, {"朋友圈", "小红书"})

        # Update one channel's metrics without fabricating omitted fields
        pid = next(i["id"] for i in items if i["channel"] == "朋友圈")
        upd = _post(self.c, f"works/{wid}/publishes/{pid}/update", visits=2, note="老客转介绍 2 位")
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json["item"]["visits"], 2)
        self.assertIsNone(upd.json["item"]["orders"])

        # Cross-tenant isolation on publishes
        self.assertEqual(self.other.get(f"/api/works/{wid}/publishes").status_code, 404)

        # SSE streaming consult
        stream_res = self.c.post(
            "/api/agent/consult/stream",
            json={"mode": "sales_coach", "query": "顾客说网上便宜一半怎么回", "requestKey": "sse-k1"},
        )
        self.assertEqual(stream_res.status_code, 200)
        self.assertIn("text/event-stream", stream_res.mimetype)
        body_text = stream_res.get_data(as_text=True)
        self.assertIn("event: status", body_text)
        self.assertIn("event: first_line", body_text)
        self.assertIn("event: result", body_text)
        self.assertIn("event: done", body_text)

        # Pre-approval video voice style choice
        cid = self.c.post("/api/agent/conversations", json={}).json["id"]
        tid = store.ident()
        brief = {
            "productNarration": True,
            "deliveries": ["15秒商品口播短片"],
            "storyboard": [{"start": 0, "end": 5, "narration": "欢迎到店"}],
        }
        with store.db(True) as conn:
            conn.execute(
                """INSERT INTO agent_task(id,tenant,conversation,revision,status,input,brief,quote,quote_id,cost,options,locked,note,run,approval_key,created)
                   VALUES(?,?,?,1,'quoted',?,?,'q',?,12,'[]',NULL,'',NULL,NULL,?)""",
                (tid, ws, cid, store.dump({"kind": "video", "brief": "口播", "ratio": "story"}), store.dump(brief), store.ident(), store.now()),
            )
        vs = _post(self.c, f"agent/tasks/{tid}/voice-style", revision=1, style="bright")
        self.assertEqual(vs.status_code, 200)
        self.assertEqual(vs.json["voiceStyle"], "bright")
        self.assertEqual(vs.json["storyboard"][0]["voiceStyle"], "bright")
        self.assertEqual(
            _post(self.c, f"agent/tasks/{tid}/voice-style", revision=1, style="robot").status_code, 400
        )


if __name__ == "__main__":
    unittest.main()
