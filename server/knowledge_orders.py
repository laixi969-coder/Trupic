"""Static knowledge images. Only the server's stored snapshot can be approved."""

import fcntl
import json
import logging
import time
from contextlib import contextmanager

from flask import abort

from . import daily_assistant, pricing, skill_library, wallet
from . import knowledge_model_art as art
from . import knowledge_visuals as visuals
from .agent_store import message
from .creative_display import method_names
from .store import DATA, db, dump, ident, now

QUOTE_SECONDS = 3600


def _price(c):
    rates = pricing.current(c)
    route = art.active_image_route()
    return rates["version"], rates["poster"] if route else 0, route


def _order(c, tenant, oid):
    row = c.execute("SELECT * FROM knowledge_order WHERE id=? AND tenant=?", (oid, tenant)).fetchone()
    if not row:
        abort(404, description="找不到这份科普图报价。")
    return row


def replay(c, tenant, key, cid, card, kind, theme):
    row = c.execute(
        "SELECT * FROM knowledge_order WHERE tenant=? AND request_key=?", (tenant, key)
    ).fetchone()
    if row:
        spec = json.loads(row["spec"])
        if (cid and cid != row["conversation"]) or (card, kind, theme) != (
            spec["card"],
            spec["kind"],
            spec["theme"],
        ):
            abort(409, description="请求编号已用于其他科普图，请重新选择。")
    return row


def _publish(c, row, status, notice="", price=None):
    # A fresh nonce makes all previously displayed approvals unusable, even at the same price.
    if price:
        c.execute(
            """UPDATE knowledge_order SET quote_id=?,tariff=?,cost=?,expires=? WHERE id=?""",
            (ident(), price[0], price[1], time.time() + QUOTE_SECONDS, row["id"]),
        )
        row = _order(c, row["tenant"], row["id"])
    spec = json.loads(row["spec"])
    card, kind, theme = spec["card"], spec["kind"], spec["theme"]
    quote = {
        "id": row["id"],
        "quoteId": row["quote_id"],
        "requestKey": row["request_key"],
        "status": status,
        "cost": row["cost"],
        "tariffVersion": row["tariff"],
        "notice": notice,
        "headline": card.get("headline") or card.get("title"),
        "format": kind,
        "formatLabel": visuals.format_label(kind),
        "theme": theme,
        "styleLabel": visuals.STYLE_LABELS[theme],
        "count": 3 if kind == visuals.STORY_SERIES else 1,
    }
    total = f"{row['cost']} 积分" if row["cost"] else "免费"
    text = {
        "quoted": f"{quote['formatLabel']}，共 {quote['count']} 张，合计{total}。请在卡片上确认制作。",
        "running": "正在绘制科普图，请稍候。",
        "failed": "科普图制作未完成，未扣制作积分。请重新获取报价。",
        "cancelled": "已取消制作，未扣制作积分。",
    }[status]
    c.execute("UPDATE knowledge_order SET status=? WHERE id=?", (status, row["id"]))
    c.execute(
        "UPDATE agent_message SET content=? WHERE seq=?",
        (dump({"quote": quote, "text": text}), row["message_seq"]),
    )


def prepare(c, tenant, cid, card, kind, profile, theme, key):
    visuals.card_content(card)
    kind = visuals.normalize_format(kind)
    theme = visuals.normalize_theme(kind, theme)
    version, cost, _ = _price(c)
    oid = ident()
    message(c, cid, "assistant", "knowledge_quote", {})
    seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    profile = {k: profile.get(k, "") for k in ("name", "industry")}
    spec = dump({"card": card, "kind": kind, "theme": theme, "profile": profile})
    c.execute(
        """INSERT INTO knowledge_order
        (id,tenant,conversation,request_key,message_seq,spec,status,quote_id,tariff,cost,expires)
        VALUES(?,?,?,?,?,?,'quoted',?,?,?,?)""",
        (oid, tenant, cid, key, seq, spec, ident(), version, cost, time.time() + QUOTE_SECONDS),
    )
    _publish(c, _order(c, tenant, oid), "quoted")
    return oid, cost


def result(c, tenant, oid):
    row = _order(c, tenant, oid)
    return json.loads(
        c.execute("SELECT content FROM agent_message WHERE seq=?", (row["message_seq"],)).fetchone()[0]
    )


@contextmanager
def _lock(tenant, wait=True):
    # Separate from the consult lock. Never hold SQLite's write lock over model I/O.
    folder = DATA / tenant
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / ".knowledge.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def _release_interrupted(c, tenant):
    # The merchant lock proves no live renderer owns any of these reservations.
    for row in c.execute(
        "SELECT * FROM knowledge_order WHERE tenant=? AND status='running'", (tenant,)
    ).fetchall():
        wallet.finish(c, tenant, "kcard:" + row["id"], False)
        _publish(c, row, "failed")


def recover():
    with db() as c:
        tenants = c.execute("SELECT DISTINCT tenant FROM knowledge_order WHERE status='running'").fetchall()
    for (tenant,) in tenants:
        with _lock(tenant, wait=False) as acquired:
            if acquired:
                with db(True) as c:
                    _release_interrupted(c, tenant)


def _render(tenant, row, route):
    spec = json.loads(row["spec"])
    card, kind, theme, profile = (spec[k] for k in ("card", "kind", "theme", "profile"))
    if route:
        payload = art.render_with_model(
            tenant, card, kind, profile=profile, theme=theme, cost=row["cost"], route=route
        )
        if not payload:
            raise ValueError("当前生图模型连接不可用。")
    else:
        with db() as c:
            methods = skill_library.knowledge_methods(
                False, skill_library.effective_versions(c, tenant), format_kind=kind
            )
        payload = visuals.render_card(tenant, card, kind, profile, theme)
        payload.update(skills=method_names(methods["skills"]), renderMode="local")
    payload.update(
        cost=row["cost"],
        socialPost=card.get("socialPost") or "",
        photoPairing=card.get("photoPairing") or [],
        sourceCard=card,
    )
    return payload


def decide(tenant, oid, action, data):
    """Automatic submission is private to zero-cost requests. HTTP callers must approve explicitly."""
    with _lock(tenant):
        with db(True) as c:
            _release_interrupted(c, tenant)
            row = _order(c, tenant, oid)
            if not c.execute(
                "SELECT 1 FROM conversation WHERE id=? AND tenant=? AND archived=0",
                (row["conversation"], tenant),
            ).fetchone():
                abort(404, description="对话已移入历史归档。")
            if action != "free" and (
                data.get("requestKey") != row["request_key"]
                or data.get("quoteId") != row["quote_id"]
                or type(data.get("confirmedCost")) is not int
                or data["confirmedCost"] != row["cost"]
            ):
                abort(409, description="科普图报价不一致，请刷新对话后核对。")
            if action == "retry" and row["status"] == "failed":
                _publish(c, row, "quoted", "已重新报价，请核对后制作。", _price(c))
                return
            if row["status"] != "quoted" or action == "retry":
                return
            if action == "cancel":
                _publish(c, row, "cancelled")
                return
            if action != "approve" and (action != "free" or row["cost"]):
                abort(400)
            version, cost, route = _price(c)
            expired = row["expires"] <= time.time()
            if (version, cost) != (row["tariff"], row["cost"]) or expired:
                notice = "报价已过期，请重新确认。" if expired else "计价已更新，本次未扣分，请重新确认。"
                _publish(c, row, "quoted", notice, (version, cost))
                return
            job = "kcard:" + oid
            if cost:
                wallet.reserve(c, tenant, job, cost)
            _publish(c, row, "running")

        try:
            payload = _render(tenant, row, route)
            with db(True) as c:
                if cost:
                    wallet.finish(c, tenant, job, True)
                    c.execute("UPDATE merchant SET credits=credits-? WHERE id=?", (cost, tenant))
                    label = visuals.format_label(payload["format"])
                    c.execute(
                        "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
                        (tenant, job, -cost, f"生成{label}（{payload.get('model') or '生图模型'}）", now()),
                    )
                daily_assistant.record_signal(
                    c,
                    tenant,
                    "knowledge_card",
                    kind="knowledge",
                    meta={
                        "theme": payload["theme"],
                        "format": payload["format"],
                        "model": payload.get("model"),
                    },
                )
                c.execute(
                    "UPDATE agent_message SET kind='knowledge_card',content=? WHERE seq=?",
                    (dump({"knowledgeCard": payload}), row["message_seq"]),
                )
                c.execute("UPDATE knowledge_order SET status='delivered' WHERE id=?", (oid,))
        except Exception:
            logging.getLogger(__name__).exception("Knowledge image %s failed", oid)
            with db(True) as c:
                _release_interrupted(c, tenant)
