"""Merchant orders, calendar-month entitlement and signed settlement from a payment bridge."""

import calendar
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import time
from urllib.parse import urlsplit

from flask import abort, jsonify, request

from . import wallet, growth, coupons, payment_sync
from .store import audit, db, dump, ident, now


def month_after(value, n):
    stamp = dt.datetime.fromisoformat(value)
    year, month = divmod(stamp.year * 12 + stamp.month - 1 + n, 12)
    return stamp.replace(
        year=year,
        month=month + 1,
        day=min(stamp.day, calendar.monthrange(year, month + 1)[1]),
    ).isoformat(timespec="seconds")


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS plan_offer(id TEXT PRIMARY KEY,name TEXT NOT NULL,cycle TEXT NOT NULL,
        cents INTEGER NOT NULL,credits INTEGER NOT NULL,bonus INTEGER NOT NULL,enabled INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS purchase(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,request_key TEXT NOT NULL,
        offer TEXT NOT NULL,snapshot TEXT NOT NULL,cents INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
        created TEXT NOT NULL,paid TEXT,receipt TEXT UNIQUE,UNIQUE(tenant,request_key));
    CREATE TABLE IF NOT EXISTS payment_review(order_id TEXT PRIMARY KEY,reason TEXT NOT NULL,state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS subscription_cursor(order_id TEXT PRIMARY KEY,months_issued INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS subscription(order_id TEXT PRIMARY KEY,tenant TEXT NOT NULL,starts TEXT NOT NULL,
        ends TEXT NOT NULL,months INTEGER NOT NULL,credits INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS purchase_tenant_created ON purchase(tenant, created);
    CREATE INDEX IF NOT EXISTS purchase_state_created ON purchase(state, created);
    """)
    payment_sync.initialize(c)
    c.execute("BEGIN IMMEDIATE")
    if "carry_cap" not in {
        r["name"] for r in c.execute("PRAGMA table_info(plan_offer)")
    }:
        c.execute(
            "ALTER TABLE plan_offer ADD COLUMN carry_cap INTEGER NOT NULL DEFAULT 0"
        )
    if "payer" not in {r["name"] for r in c.execute("PRAGMA table_info(purchase)")}:
        c.execute("ALTER TABLE purchase ADD COLUMN payer TEXT")
        c.execute("ALTER TABLE purchase ADD COLUMN payer_login TEXT")


def subscription(c, t):
    return c.execute(
        "SELECT * FROM subscription WHERE tenant=? AND starts<=? AND ends>? ORDER BY ends DESC LIMIT 1",
        (t, now(), now()),
    ).fetchone()


def issue_due(c, t):
    at = now()
    rows = c.execute(
        """SELECT s.*,COALESCE(p.months_issued,0) issued,
            COALESCE(json_extract(o.snapshot,'$.carry_cap'),0) carry_cap FROM subscription s JOIN purchase o ON o.id=s.order_id
        LEFT JOIN subscription_cursor p ON p.order_id=s.order_id
        WHERE s.tenant=? AND s.starts<=? AND COALESCE(p.months_issued,0)<s.months""",
        (t, at),
    ).fetchall()
    for s in rows:
        issued = s["issued"]
        for i in range(issued, s["months"]):
            starts, ends = month_after(s["starts"], i), month_after(s["starts"], i + 1)
            if starts > at:
                break
            wallet.grant(
                c, t, "套餐月度积分", s["order_id"] + f":month:{i}", s["credits"], ends
            )
            if s["carry_cap"]:
                c.execute(
                    """INSERT OR IGNORE INTO carry_policy(tenant,ref,remaining,until_at,order_id)
                    VALUES(?,?,?,?,?)""",
                    (
                        t,
                        s["order_id"] + f":month:{i}",
                        s["carry_cap"],
                        month_after(s["starts"], i + 2),
                        s["order_id"],
                    ),
                )
            issued = i + 1
        if issued != s["issued"]:
            c.execute(
                "INSERT INTO subscription_cursor VALUES(?,?) ON CONFLICT(order_id) DO UPDATE SET months_issued=excluded.months_issued",
                (s["order_id"], issued),
            )
    wallet.expire(c, t)


def checkout_url(order):
    base = os.environ.get("TRUPIC_CHECKOUT_URL", "").rstrip("/")
    return (
        base + "/" + order
        if urlsplit(base).scheme == "https"
        and urlsplit(base).netloc
        and os.getenv("TRUPIC_PAYMENT_SECRET")
        else None
    )


def verify_bridge(message):
    secret = os.getenv("TRUPIC_PAYMENT_SECRET")
    stamp = request.headers.get("X-Payment-Timestamp", "")
    signature = request.headers.get("X-Payment-Signature", "")
    if (
        not secret
        or not re.fullmatch(r"[0-9]{10}", stamp)
        or abs(time.time() - int(stamp)) > 300
    ):
        abort(403)
    digest = hmac.new(
        secret.encode(), stamp.encode() + b"." + message, hashlib.sha256
    ).hexdigest()
    if not re.fullmatch("[a-f0-9]{64}", signature) or not hmac.compare_digest(
        digest, signature
    ):
        abort(403)


def fulfill(c, row, receipt, payer=None, payer_login=None):
    t, oid = row["tenant"], row["id"]
    offer = json.loads(row["snapshot"])
    previous = c.execute(
        "SELECT id FROM purchase WHERE receipt=?", (receipt,)
    ).fetchone()
    if previous and previous["id"] != oid:
        raise ValueError("支付凭证已关联其他订单。")
    if payer is not None and (
        not isinstance(payer, str) or not 1 <= len(payer.strip()) <= 180
    ):
        raise ValueError("付款人凭据无效。")
    if payer_login is not None and (
        not payer
        or not isinstance(payer_login, str)
        or not 1 <= len(payer_login.strip()) <= 64
    ):
        raise ValueError("付款人账号须关联支付渠道的付款凭据。")
    if payer:
        payer = payer.strip()
    if payer_login:
        payer_login = payer_login.strip().lower()
    if row["state"] == "paid":
        if (payer and payer != row["payer"]) or (
            payer_login and payer_login != row["payer_login"]
        ):
            raise ValueError("付款人凭据与已支付订单不符。")
        if row["receipt"] != receipt:
            raise ValueError("支付凭证与已结算订单不同。")
        return
    if row["state"] not in ("pending", "cancelled"):
        raise ValueError("订单状态不支持结算。")
    # Money that arrives after the cashier closed an order still buys what was ordered.
    reopened = row["state"] == "cancelled"
    if offer["cycle"] == "pack":
        wallet.grant(c, t, "购买积分包", oid + ":pack", offer["credits"])
        expiry = None
    else:
        last = c.execute(
            "SELECT MAX(ends) FROM subscription WHERE tenant=?", (t,)
        ).fetchone()[0]
        start = max(last or "", now())
        months = {"month": 1, "year": 12}[offer["cycle"]]
        expiry = month_after(start, months)
        c.execute(
            "INSERT INTO subscription VALUES(?,?,?,?,?,?)",
            (oid, t, start, expiry, months, offer["credits"]),
        )
        issue_due(c, t)
    if offer["bonus"]:
        wallet.grant(c, t, "订单赠送积分", oid + ":bonus", offer["bonus"], expiry)
    c.execute(
        "UPDATE purchase SET state='paid',paid=?,receipt=?,payer=?,payer_login=? WHERE id=?",
        (now(), receipt, payer, payer_login, oid),
    )
    c.execute("UPDATE redemption SET status='paid' WHERE order_id=?", (oid,))
    reasons = []
    initiator = offer.get("initiator", t)
    if initiator != t and (not payer or not payer_login):
        reasons.append("代付订单待核实付款人")
    if payer_login:
        payer_account = c.execute(
            "SELECT id FROM merchant WHERE login=?", (payer_login,)
        ).fetchone()
        attribution = offer.get("attribution") or {}
        if payer_account and payer_account[0] in attribution.values():
            reasons.append("推广方代付")
    if (
        payer
        and c.execute(
            "SELECT 1 FROM purchase WHERE payer=? AND tenant<>? AND paid IS NOT NULL LIMIT 1",
            (payer, t),
        ).fetchone()
    ):
        reasons.append("同一付款凭据用于多个商户")
    if reopened:
        reasons.append("订单关闭后收到付款")
    if reasons:
        c.execute(
            "INSERT INTO payment_review VALUES(?,?,'pending')",
            (oid, "、".join(reasons)),
        )
    growth.milestone(
        c,
        t,
        "paid",
        oid,
        row["cents"],
        offer.get("attribution"),
        offer.get("growthRules"),
    )
    if reasons:
        c.execute(
            "UPDATE commission SET status='payer_review' WHERE order_id=?", (oid,)
        )
    audit(c, "payment-bridge", "收款核对并发放权益", oid)


def refund(c, row, receipt):
    oid, t = row["id"], row["tenant"]
    if row["state"] not in ("paid", "refunded") or row["receipt"] != receipt:
        raise ValueError("退款须关联已支付的原凭证。")
    if row["state"] == "refunded":
        return
    c.execute("UPDATE purchase SET state='refunded' WHERE id=?", (oid,))
    removed = c.execute("SELECT * FROM subscription WHERE order_id=? AND tenant=?", (oid, t)).fetchone()
    c.execute("DELETE FROM subscription WHERE order_id=?", (oid,))
    if removed:
        c.execute("DELETE FROM subscription_cursor WHERE order_id=?", (oid,))
        c.execute("DELETE FROM carry_policy WHERE order_id=?", (oid,))
        # Consecutive renewals start immediately after the remaining paid term.
        # Do not move already-active periods or bridge a separately scheduled gap.
        instant = now()
        start = max(instant, removed["starts"])
        old_end = removed["ends"]
        future = c.execute("""SELECT * FROM subscription WHERE tenant=? AND starts>=?
                            ORDER BY starts,order_id""", (t, old_end)).fetchall()
        for term in future:
            if term["starts"] != old_end or start >= term["starts"]:
                break
            end = month_after(start, term["months"])
            c.execute("UPDATE subscription SET starts=?,ends=? WHERE order_id=?", (start, end, term["order_id"]))
            c.execute("UPDATE credit_lot SET expires=? WHERE tenant=? AND ref=?",
                      (end, t, term["order_id"] + ":bonus"))
            old_end, start = term["ends"], end
        issue_due(c, t)
    c.execute("UPDATE payment_review SET state='refunded' WHERE order_id=?", (oid,))
    # Revoke only this order's remaining lots. Held credits expire if their job releases them.
    c.execute(
        "UPDATE credit_lot SET expires=? WHERE tenant=? AND substr(ref,1,?)=?",
        (now(), t, len(oid) + 1, oid + ":"),
    )
    wallet.expire(c, t)
    reward = c.execute(
        "SELECT snapshot FROM reward_stage WHERE guest=? AND stage='paid' AND reference=?",
        (t, oid),
    ).fetchone()
    if reward:
        rule = json.loads(reward["snapshot"])
        for recipient, key in ((t, "Guest"), (rule.get("owner"), "Owner")):
            if recipient:
                c.execute(
                    "UPDATE credit_lot SET expires=? WHERE tenant=? AND ref=?",
                    (now(), recipient, "invite:" + t + ":paid:" + key),
                )
                wallet.expire(c, recipient)
    c.execute("UPDATE redemption SET status='refunded' WHERE order_id=?", (oid,))
    c.execute(
        """UPDATE commission SET status=CASE status WHEN 'settled' THEN 'recovery_due' ELSE 'reversed' END
        WHERE order_id=?""",
        (oid,),
    )
    audit(c, "payment-bridge", "原单全额退款并冲回权益", oid)


ORDER_MINUTES = int(os.getenv("TRUPIC_ORDER_TTL_MINUTES") or 120)


def close_stale(c):
    """Close unpaid orders after the cashier's payment window and give their coupons back."""
    cutoff = (
        dt.datetime.now(dt.UTC) - dt.timedelta(minutes=ORDER_MINUTES)
    ).isoformat(timespec="seconds")
    c.execute("UPDATE purchase SET state='cancelled' WHERE state='pending' AND created<?", (cutoff,))
    c.execute(
        """UPDATE redemption SET status='cancelled' WHERE status='reserved'
        AND order_id IN (SELECT id FROM purchase WHERE state='cancelled')"""
    )


def apply_payment(c, row, v):
    """Use identical amount, receipt, grant and refund checks for push and pull."""
    if (
        v.get("status") not in ("paid", "refunded", "cancelled")
        or v.get("currency") != "CNY"
        or type(v.get("cents")) is not int
        or v["cents"] != row["cents"]
        or not isinstance(v.get("receipt"), str)
        or not re.fullmatch(r"[\w.-]{1,100}", v["receipt"])
    ):
        raise ValueError("支付状态、金额或凭证不符。")
    if v["status"] == "cancelled":
        if row["state"] not in ("cancelled", "pending"):
            raise ValueError("只能关闭未支付订单。")
        c.execute(
            "UPDATE purchase SET state='cancelled' WHERE id=?", (row["id"],)
        )
        c.execute(
            "UPDATE redemption SET status='cancelled' WHERE order_id=?",
            (row["id"],),
        )
    elif v["status"] == "refunded":
        if row["state"] in ("pending", "cancelled"):
            # A signed full refund can arrive before the payment. Record the terminal
            # receipt without issuing credits, rewards or a subscription even briefly.
            if c.execute("SELECT 1 FROM purchase WHERE receipt=?", (v["receipt"],)).fetchone():
                raise ValueError("支付凭证已关联其他订单。")
            c.execute("UPDATE purchase SET state='refunded',receipt=? WHERE id=?", (v["receipt"],row["id"]))
            c.execute("UPDATE redemption SET status='refunded' WHERE order_id=?", (row["id"],))
            audit(c, "payment-bridge", "先收到全额退款，未发放权益", row["id"])
        else:
            refund(c, row, v["receipt"])
    elif row["state"] == "refunded" and row["receipt"] == v["receipt"]:
        # The earlier payment notification arrived late. Never reverse a full refund.
        audit(c, "payment-bridge", "已退款订单收到迟到支付通知", row["id"])
    else:
        fulfill(
            c, row, v["receipt"], v.get("payerReference"), v.get("payerLogin")
        )


def register(app, services):
    with db() as c:
        initialize(c)

    def beneficiary(c, actor, login):
        if not login:
            return actor
        m = c.execute("SELECT id FROM merchant WHERE login=?", (login,)).fetchone()
        if not m or not growth.can_assist(c, actor, m[0]):
            abort(403)
        return m[0]

    @app.get("/api/shop")
    def shop():
        t = services["reqtenant"]()
        with db() as c:
            actor = t
            t = beneficiary(c, actor, request.args.get("merchant"))
            active = subscription(c, t)
            offers = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM plan_offer WHERE enabled=1 AND cycle!='quarter' ORDER BY cents"
                )
                if active or r["cycle"] != "pack"
            ]
            orders = [
                dict(r)
                for r in c.execute(
                    "SELECT id,snapshot,cents,state,created,paid FROM purchase WHERE tenant=? AND (?=tenant OR json_extract(snapshot,'$.initiator')=?) ORDER BY created DESC,rowid DESC",
                    (t, actor, actor),
                )
            ]
            for order in orders:
                order["name"] = json.loads(order.pop("snapshot"))["name"]
                order["checkout"] = (
                    checkout_url(order["id"]) if order["state"] == "pending" else None
                )
            return jsonify(
                offers=offers,
                orders=orders,
                subscription=dict(active) if active else None,
                canPay=bool(checkout_url("order")),
                canCheck=payment_sync.enabled() and t == actor,
            )

    @app.post("/api/orders")
    def order():
        t, v = services["reqtenant"](), services["body"]()
        key = services["string"](v.get("requestKey"), 90)
        if not key:
            raise ValueError("请重新打开订单。")
        with db(True) as c:
            actor = t
            t = beneficiary(c, actor, v.get("merchant"))
            old = c.execute(
                "SELECT * FROM purchase WHERE tenant=? AND request_key=?", (t, key)
            ).fetchone()
            if old:
                snapshot = json.loads(old["snapshot"])
                if (
                    snapshot.get("initiator", t) != actor
                    or old["offer"] != v.get("offer")
                    or snapshot.get("coupon", "")
                    != services["string"](v.get("coupon"), 64)
                    or old["cents"] != v.get("cents")
                ):
                    raise ValueError("请求编号已用于另一笔订单。")
                return jsonify(
                    id=old["id"],
                    checkout=checkout_url(old["id"])
                    if old["state"] == "pending"
                    else None,
                )
            if not checkout_url("order"):
                raise ValueError("支付通道尚未开通。")
            if not c.execute("SELECT login FROM merchant WHERE id=?", (t,)).fetchone()[
                0
            ]:
                raise ValueError("购买前请先绑定商家账号。")
            offer = c.execute(
                "SELECT * FROM plan_offer WHERE id=? AND enabled=1", (v.get("offer"),)
            ).fetchone()
            if (
                not offer
                or offer["cycle"] == "quarter"
                or offer["cycle"] == "pack"
                and not subscription(c, t)
            ):
                raise ValueError("此商品当前不可购买。")
            code = services["string"](v.get("coupon"), 64)
            total = coupons.calculate(c, t, offer, code)
            if (
                type(v.get("cents")) is not int
                or total != v["cents"]
                or v.get("credits") != offer["credits"]
                or v.get("bonus") != offer["bonus"]
            ):
                raise ValueError("套餐权益已更新，请刷新后确认。")
            oid = ident()
            c.execute(
                "INSERT INTO purchase(id,tenant,request_key,offer,snapshot,cents,created) VALUES(?,?,?,?,?,?,?)",
                (
                    oid,
                    t,
                    key,
                    offer["id"],
                    dump(
                        {
                            **dict(offer),
                            "coupon": code,
                            "initiator": actor,
                            "attribution": growth.attribution(c, t),
                            "growthRules": growth.rules(c),
                        }
                    ),
                    total,
                    now(),
                ),
            )
            if code:
                c.execute(
                    "INSERT INTO redemption VALUES(?,?,?,'reserved')", (oid, code, t)
                )
            from . import wechat
            wx_pay = wechat.native_pay_params(c, t, oid, total, offer["name"])
            resp = {"id": oid, "checkout": checkout_url(oid)}
            if wx_pay:
                resp["wxPay"] = wx_pay
            return jsonify(resp)

    @app.get("/api/payments/orders/<oid>")
    def invoice(oid):
        verify_bridge(("GET " + request.path).encode())
        with db() as c:
            row = c.execute(
                "SELECT id,cents,snapshot,state FROM purchase WHERE id=?", (oid,)
            ).fetchone()
            if not row:
                abort(404)
            return jsonify(
                order=row["id"],
                cents=row["cents"],
                currency="CNY",
                name=json.loads(row["snapshot"])["name"],
                status=row["state"],
            )

    @app.post("/api/payments/webhook")
    def paid():
        verify_bridge(request.get_data())
        v = services["body"]()
        oid = services["string"](v.get("order"), 90)
        try:
            with db(True) as c:
                row = c.execute("SELECT * FROM purchase WHERE id=?", (oid,)).fetchone()
                if not row:
                    abort(404)
                apply_payment(c, row, v)
                payment_sync.success(c, oid, "webhook", "refunded" if row["state"] == "refunded" else v["status"])
        except ValueError:
            with db(True) as c:
                payment_sync.record(c, oid, "webhook", "回调不一致")
                c.execute("UPDATE payment_check SET issue='回调不一致',due=0,lease=NULL WHERE order_id=?", (oid,))
            raise
        return jsonify(ok=True)

    @app.post("/api/orders/<oid>/check")
    def request_check(oid):
        t = services["reqtenant"]()
        with db(True) as c:
            services["owner"](c, "purchase", oid, t)
            return jsonify(queued=payment_sync.schedule(c, oid, t))

    @app.route("/api/admin/payment-checks", methods=["GET","POST"])
    def exceptions():
        group = services["require_admin"]()
        if request.method == "POST":
            oid = services["string"](services["body"]().get("order"),90)
            with db(True) as c:
                if not c.execute("SELECT 1 FROM purchase WHERE id=?", (oid,)).fetchone():
                    abort(404)
                from flask import session
                actor = session.get("tenant") or group
                queued = payment_sync.schedule(c,oid,actor)
                if queued:
                    payment_sync.record(c,oid,"finance","财务已申请复核")
                return jsonify(queued=queued)
        with db() as c:
            rows = c.execute("""SELECT q.order_id,p.cents,p.state,q.issue,q.attempts,q.checked,q.requested
              FROM payment_check q JOIN purchase p ON p.id=q.order_id
              WHERE q.issue IS NOT NULL ORDER BY q.checked DESC LIMIT 100""")
            total = c.execute("SELECT count(*) FROM payment_check WHERE issue IS NOT NULL").fetchone()[0]
            return jsonify(enabled=payment_sync.enabled(), total=total, items=[dict(r) for r in rows])

    @app.route("/api/admin/offers", methods=["POST", "GET"])
    def offers():
        services["require_admin"]()
        t = services["reqtenant"]()
        with db(request.method == "POST") as c:
            if request.method == "POST":
                v = services["body"]()
                v.setdefault("carry_cap", 0)
                if (
                    not isinstance(v.get("name"), str)
                    or not v["name"].strip()
                    or v.get("cycle") not in ("month", "year", "quarter", "pack")
                    or any(
                        type(v.get(k)) is not int or not 0 <= v[k] <= 10_000_000
                        for k in ("cents", "credits", "bonus", "carry_cap")
                    )
                    or min(v["cents"], v["credits"]) < 1
                    or v["carry_cap"] > v["credits"]
                    or (v["cycle"] == "pack" and v["carry_cap"])
                ):
                    raise ValueError("请填写套餐名称、周期、正整数价格（分）和积分。")
                oid = ident()
                c.execute(
                    "INSERT INTO plan_offer(id,name,cycle,cents,credits,bonus,enabled,carry_cap) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        oid,
                        v["name"].strip()[:60],
                        v["cycle"],
                        v["cents"],
                        v["credits"],
                        v["bonus"],
                        int(v["cycle"] != "quarter"),
                        v["carry_cap"],
                    ),
                )
                audit(c, t, "上架套餐或积分包", oid)
            return jsonify(
                [
                    dict(r)
                    for r in c.execute("SELECT * FROM plan_offer ORDER BY rowid DESC")
                ]
            )

    @app.post("/api/admin/offers/<oid>/disable")
    def disable(oid):
        services["require_admin"]()
        t = services["reqtenant"]()
        with db(True) as c:
            if not c.execute(
                "UPDATE plan_offer SET enabled=0 WHERE id=?", (oid,)
            ).rowcount:
                abort(404)
            audit(c, t, "下架套餐或积分包", oid)
        return jsonify(ok=True)

    @app.post("/api/admin/offers/<oid>/enable")
    def enable(oid):
        services["require_admin"]()
        t = services["reqtenant"]()
        with db(True) as c:
            offer = c.execute("SELECT cycle FROM plan_offer WHERE id=?", (oid,)).fetchone()
            if not offer:
                abort(404)
            if offer["cycle"] == "quarter":
                raise ValueError("季付方案暂不对商家开放。")
            if c.execute("UPDATE plan_offer SET enabled=1 WHERE id=?", (oid,)).rowcount:
                audit(c, t, "重新上架套餐或积分包", oid)
        return jsonify(ok=True)
