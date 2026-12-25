"""WeChat Mini Program identity, subscribe-message quota, and native payment bridge."""

import hashlib
import hmac
import json
import os
import time

import requests
from flask import abort, jsonify, session

from . import growth, security
from .store import audit, db, ident, now


def app_config():
    appid = (os.getenv("TRUPIC_WECHAT_APPID") or "").strip()
    secret = (os.getenv("TRUPIC_WECHAT_SECRET") or "").strip()
    template_id = (os.getenv("TRUPIC_WECHAT_SUBSCRIBE_TEMPLATE") or "").strip()
    pay_url = (os.getenv("TRUPIC_WECHAT_PAY_URL") or "").strip()
    return {
        "appid": appid,
        "secret": secret,
        "template_id": template_id,
        "pay_url": pay_url,
    }


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS wechat_identity(
        openid TEXT PRIMARY KEY,
        unionid TEXT NOT NULL DEFAULT '',
        tenant TEXT NOT NULL UNIQUE,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wechat_subscribe(
        tenant TEXT NOT NULL,
        template_id TEXT NOT NULL,
        remaining INTEGER NOT NULL DEFAULT 0,
        updated TEXT NOT NULL,
        PRIMARY KEY(tenant, template_id)
    );
    """)


def _exchange_code(code):
    cfg = app_config()
    if not cfg["appid"] or not cfg["secret"]:
        abort(503, description="微信一键登录尚未配置，请先使用账号密码登录。")
    try:
        resp = requests.get(
            "https://api.weixin.qq.com/sns/jscode2session",
            params={
                "appid": cfg["appid"],
                "secret": cfg["secret"],
                "js_code": code,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        data = resp.json()
    except Exception:
        abort(502, description="暂时无法连接微信登录服务，请稍后重试。")
    if not isinstance(data, dict) or data.get("errcode") or not data.get("openid"):
        abort(401, description="微信登录凭证无效或已过期，请重试。")
    return {
        "openid": str(data["openid"]).strip(),
        "unionid": str(data.get("unionid") or "").strip(),
    }


def openid_for(c, tenant):
    row = c.execute(
        "SELECT openid FROM wechat_identity WHERE tenant=?", (tenant,)
    ).fetchone()
    return row["openid"] if row else ""


def native_pay_params(c, tenant, order_id, cents, title):
    """Ask the configured payment bridge for wx.requestPayment parameters; return None on fallback."""
    cfg = app_config()
    pay_url = cfg["pay_url"]
    pay_secret = (os.getenv("TRUPIC_PAYMENT_SECRET") or "").strip()
    openid = openid_for(c, tenant)
    if not (pay_url and pay_secret and openid):
        return None
    payload = json.dumps(
        {"order": order_id, "cents": cents, "title": title, "openid": openid},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    stamp = str(int(time.time()))
    sig = hmac.new(pay_secret.encode(), stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    try:
        resp = requests.post(
            pay_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-Payment-Timestamp": stamp,
                "X-Payment-Signature": sig,
            },
            timeout=8,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None
    required = ("timeStamp", "nonceStr", "package", "signType", "paySign")
    if isinstance(data, dict) and all(isinstance(data.get(k), str) and data[k] for k in required):
        return {k: data[k] for k in required}
    return None


def consume_subscribe_quota(c, tenant, template_id=None):
    tpl = template_id or app_config()["template_id"]
    if not tpl:
        return False
    row = c.execute(
        "SELECT remaining FROM wechat_subscribe WHERE tenant=? AND template_id=?",
        (tenant, tpl),
    ).fetchone()
    if not row or int(row["remaining"]) <= 0:
        return False
    c.execute(
        "UPDATE wechat_subscribe SET remaining=remaining-1, updated=? WHERE tenant=? AND template_id=? AND remaining>0",
        (now(), tenant, tpl),
    )
    return True


def register(app, services):
    with db() as c:
        initialize(c)

    @app.get("/api/wechat/capabilities")
    def wechat_capabilities():
        cfg = app_config()
        subscribed = 0
        t = session.get("tenant")
        if t and cfg["template_id"]:
            with db() as c:
                row = c.execute(
                    "SELECT remaining FROM wechat_subscribe WHERE tenant=? AND template_id=?",
                    (t, cfg["template_id"]),
                ).fetchone()
                subscribed = int(row["remaining"]) if row else 0
        return jsonify(
            loginEnabled=bool(cfg["appid"] and cfg["secret"]),
            subscribeTemplateId=cfg["template_id"],
            nativePayEnabled=bool(cfg["pay_url"]),
            subscribedCount=subscribed,
        )

    @app.post("/api/account/wechat-login")
    def wechat_login():
        v = services["body"]()
        code = services["string"](v.get("code"), 128)
        if not code:
            raise ValueError("缺少微信登录凭证，请重试。")
        source = services["client_source"]()
        if not security.is_loopback(source):
            with db(True) as rc:
                security.hit_rate_limit(
                    rc, f"wxlogin:{source}", 30, 600, message="微信登录过于频繁，请稍后再试。"
                )
        identity = _exchange_code(code)
        openid, unionid = identity["openid"], identity["unionid"]
        ts = now()
        is_new = False
        with db(True) as c:
            existing = c.execute(
                "SELECT tenant FROM wechat_identity WHERE openid=?", (openid,)
            ).fetchone()
            if existing:
                t = existing["tenant"]
                row = c.execute(
                    "SELECT id,login,session_version FROM merchant WHERE id=?", (t,)
                ).fetchone()
                if not row:
                    abort(404, description="该微信绑定的工作室不存在。")
                sv = int(row["session_version"] or 1)
                login = row["login"] or ""
                if unionid:
                    c.execute(
                        "UPDATE wechat_identity SET unionid=?, updated=? WHERE openid=?",
                        (unionid, ts, openid),
                    )
            else:
                is_new = True
                current_t = session.get("tenant")
                t = None
                sv = 1
                if current_t:
                    cur = c.execute(
                        "SELECT id,login,session_version FROM merchant WHERE id=?", (current_t,)
                    ).fetchone()
                    if cur and not cur["login"]:
                        t = cur["id"]
                        sv = int(cur["session_version"] or 1)
                if not t:
                    t = ident()
                    services["tenant_new"](c, t, source)
                digest = hashlib.sha256(openid.encode()).hexdigest()[:10]
                login = f"wx_{digest}"
                if c.execute("SELECT 1 FROM merchant WHERE login=?", (login,)).fetchone():
                    login = f"wx_{ident()[:12]}"
                c.execute(
                    "UPDATE merchant SET login=?,bound_at=?,bound_surface=current_surface() WHERE id=? AND login IS NULL",
                    (login, ts, t),
                )
                row = c.execute("SELECT login FROM merchant WHERE id=?", (t,)).fetchone()
                login = row["login"] or login
                c.execute(
                    "INSERT INTO wechat_identity(openid,unionid,tenant,created,updated) VALUES(?,?,?,?,?)",
                    (openid, unionid, t, ts, ts),
                )
                growth.bind_link(
                    c,
                    t,
                    services["string"](v.get("invite"), 64),
                    services["string"](v.get("channel"), 64),
                    new=True,
                )
                services["grant_trial"](c, t, source)
                audit(c, t, "微信一键绑定工作室", login)
        session.clear()
        session["tenant"] = t
        session["sv"] = sv
        session.permanent = True
        return jsonify(ok=True, workspace=t, login=login, isNew=is_new)

    @app.post("/api/wechat/subscribe")
    def wechat_subscribe():
        t = services["reqtenant"]()
        v = services["body"]()
        template_id = services["string"](v.get("templateId"), 128) or app_config()["template_id"]
        if not template_id:
            raise ValueError("尚未配置微信订阅消息模板。")
        accepted = bool(v.get("accepted"))
        ts = now()
        with db(True) as c:
            if accepted:
                c.execute(
                    """INSERT INTO wechat_subscribe(tenant,template_id,remaining,updated)
                       VALUES(?,?,1,?)
                       ON CONFLICT(tenant,template_id)
                       DO UPDATE SET remaining=MIN(remaining+1, 30), updated=excluded.updated""",
                    (t, template_id, ts),
                )
            row = c.execute(
                "SELECT remaining FROM wechat_subscribe WHERE tenant=? AND template_id=?",
                (t, template_id),
            ).fetchone()
            return jsonify(
                templateId=template_id,
                remaining=int(row["remaining"]) if row else 0,
            )
