"""Store team sharing: owner manages store facts/budget; staff share confirmed assets & scripts."""

import datetime as dt
import json
import re
import secrets

from flask import abort, jsonify, request

from .store import audit, db, ident, now

INVITE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
MEMBER_ROLES = {"staff_sales": "店长/销售"}

OWNER_ONLY_WRITE_PREFIXES = (
    "/api/profile",
    "/api/brand-kit",
    "/api/agent/memory",
    "/api/works/trash",
    "/api/fonts",
)
OWNER_ONLY_ANY_PREFIXES = (
    "/api/shop",
    "/api/orders",
    "/api/coupons",
    "/api/promotion",
    "/api/growth",
)
SPEND_PATHS_EXACT = {
    "/api/creations",
    "/api/moments",
    "/api/bundles",
    "/api/agent/materials/produce",
}


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS store_invite(
        code TEXT PRIMARY KEY,
        owner_tenant TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'staff_sales',
        label TEXT NOT NULL DEFAULT '',
        expires_at TEXT NOT NULL,
        max_uses INTEGER NOT NULL DEFAULT 10,
        uses INTEGER NOT NULL DEFAULT 0,
        revoked INTEGER NOT NULL DEFAULT 0,
        created TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS store_invite_owner ON store_invite(owner_tenant, created);
    CREATE TABLE IF NOT EXISTS store_member(
        id TEXT PRIMARY KEY,
        owner_tenant TEXT NOT NULL,
        member_tenant TEXT NOT NULL UNIQUE,
        role TEXT NOT NULL DEFAULT 'staff_sales',
        label TEXT NOT NULL DEFAULT '',
        allow_spend INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'active',
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS store_member_owner ON store_member(owner_tenant, status);
    """)


def active_membership(c, actor_tenant):
    row = c.execute(
        """SELECT sm.id, sm.owner_tenant, sm.member_tenant, sm.role, sm.label, sm.allow_spend,
                  m.profile, m.login AS owner_login
           FROM store_member sm
           JOIN merchant m ON m.id = sm.owner_tenant
           WHERE sm.member_tenant=? AND sm.status='active'""",
        (actor_tenant,),
    ).fetchone()
    if not row:
        return None
    profile = json.loads(row["profile"] or "{}")
    return {
        "id": row["id"],
        "ownerTenant": row["owner_tenant"],
        "memberTenant": row["member_tenant"],
        "role": row["role"],
        "roleLabel": MEMBER_ROLES.get(row["role"], "店员"),
        "label": row["label"],
        "allowSpend": bool(row["allow_spend"]),
        "storeName": profile.get("name") or profile.get("industry") or "合作门店",
        "ownerLogin": row["owner_login"] or "",
    }


def _is_spend_request(path, method):
    if method != "POST":
        return False
    if path in SPEND_PATHS_EXACT:
        return True
    if path.startswith("/api/agent/tasks/") and path.endswith("/approve"):
        return True
    if path.startswith("/api/agent/knowledge-images/") and path.endswith("/approve"):
        return True
    if path.startswith("/api/works/") and path.endswith("/revise"):
        return True
    return False


def resolve_workspace(c, actor_tenant, path, method):
    """Map a staff member to their owner's workspace while enforcing strict role boundaries."""
    if path.startswith(("/api/store-team", "/api/account", "/api/wechat", "/api/feedback")):
        return actor_tenant, None
    member = active_membership(c, actor_tenant)
    if not member:
        return actor_tenant, None
    if any(path == p or path.startswith(p + "/") for p in OWNER_ONLY_ANY_PREFIXES):
        abort(403, description="店员账号无权查看或操作门店账务与套餐，请联系门店老板。")
    if method != "GET" and any(path == p or path.startswith(p + "/") for p in OWNER_ONLY_WRITE_PREFIXES):
        abort(403, description="店员账号仅可使用本店已确认内容，修改店铺资料、品牌或记忆需由门店老板操作。")
    if not member["allowSpend"] and _is_spend_request(path, method):
        abort(403, description="店员账号未开启积分消费权限，请联系门店老板确认或开启权限。")
    return member["ownerTenant"], member


def _new_code():
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(8))


def _owner_team_payload(c, owner_t):
    now_iso = now()
    invites = [
        {
            "code": r["code"],
            "role": r["role"],
            "roleLabel": MEMBER_ROLES.get(r["role"], "店员"),
            "label": r["label"],
            "expiresAt": r["expires_at"],
            "maxUses": r["max_uses"],
            "uses": r["uses"],
            "revoked": bool(r["revoked"]),
            "expired": r["expires_at"] < now_iso,
            "created": r["created"],
        }
        for r in c.execute(
            "SELECT * FROM store_invite WHERE owner_tenant=? ORDER BY created DESC LIMIT 20",
            (owner_t,),
        )
    ]
    members = [
        {
            "id": r["id"],
            "role": r["role"],
            "roleLabel": MEMBER_ROLES.get(r["role"], "店员"),
            "label": r["label"] or r["member_login"] or "门店员工",
            "memberLogin": r["member_login"] or "",
            "allowSpend": bool(r["allow_spend"]),
            "created": r["created"],
        }
        for r in c.execute(
            """SELECT sm.*, m.login AS member_login
               FROM store_member sm
               LEFT JOIN merchant m ON m.id = sm.member_tenant
               WHERE sm.owner_tenant=? AND sm.status='active'
               ORDER BY sm.created DESC""",
            (owner_t,),
        )
    ]
    return {"mode": "owner", "invites": invites, "members": members}


def register(app, services):
    with db() as c:
        initialize(c)

    @app.get("/api/store-team")
    def store_team_state():
        actor = services["actor_tenant"]()
        with db() as c:
            member = active_membership(c, actor)
            if member:
                return jsonify(mode="member", membership=member)
            return jsonify(_owner_team_payload(c, actor))

    @app.post("/api/store-team/invites")
    def store_team_create_invite():
        actor = services["actor_tenant"]()
        v = services["body"]()
        label = services["string"](v.get("label"), 40)
        max_uses = v.get("maxUses", 10)
        if type(max_uses) is not int or not 1 <= max_uses <= 50:
            raise ValueError("邀请码可用人数需在 1 到 50 之间。")
        with db(True) as c:
            if active_membership(c, actor):
                abort(403, description="店员账号不能生成门店邀请码。")
            code = _new_code()
            while c.execute("SELECT 1 FROM store_invite WHERE code=?", (code,)).fetchone():
                code = _new_code()
            expires = (dt.datetime.now(dt.UTC) + dt.timedelta(days=7)).isoformat(timespec="seconds")
            ts = now()
            c.execute(
                """INSERT INTO store_invite(code,owner_tenant,role,label,expires_at,max_uses,uses,revoked,created)
                   VALUES(?,?,'staff_sales',?,?,?,0,0,?)""",
                (code, actor, label, expires, max_uses, ts),
            )
            audit(c, actor, "生成店员邀请码", code)
            return jsonify(code=code, expiresAt=expires, **_owner_team_payload(c, actor))

    @app.post("/api/store-team/invites/<code>/revoke")
    def store_team_revoke_invite(code):
        actor = services["actor_tenant"]()
        clean = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
        with db(True) as c:
            res = c.execute(
                "UPDATE store_invite SET revoked=1 WHERE code=? AND owner_tenant=?",
                (clean, actor),
            )
            if not res.rowcount:
                abort(404, description="找不到这个邀请码。")
            audit(c, actor, "停用店员邀请码", clean)
            return jsonify(_owner_team_payload(c, actor))

    @app.post("/api/store-team/join")
    def store_team_join():
        actor = services["actor_tenant"]()
        v = services["body"]()
        code = re.sub(r"[^A-Za-z0-9]", "", services["string"](v.get("code"), 32)).upper()
        label = services["string"](v.get("label"), 40)
        if not code:
            raise ValueError("请输入门店老板分享的邀请码。")
        ts = now()
        with db(True) as c:
            inv = c.execute("SELECT * FROM store_invite WHERE code=?", (code,)).fetchone()
            if not inv or inv["revoked"] or inv["expires_at"] < ts:
                raise ValueError("邀请码无效或已过期，请让老板重新生成。")
            if inv["uses"] >= inv["max_uses"]:
                raise ValueError("这个邀请码已达到使用人数上限。")
            owner_t = inv["owner_tenant"]
            if owner_t == actor:
                raise ValueError("你已经是这家门店的老板，无需再用邀请码加入。")
            if c.execute(
                "SELECT 1 FROM store_member WHERE owner_tenant=? AND status='active' LIMIT 1",
                (actor,),
            ).fetchone():
                raise ValueError("你的工作室已有门店成员，请先移出成员后再加入其他门店。")
            existing = c.execute(
                "SELECT id, owner_tenant, status FROM store_member WHERE member_tenant=?",
                (actor,),
            ).fetchone()
            if existing and existing["status"] == "active" and existing["owner_tenant"] == owner_t:
                return jsonify(ok=True, mode="member", membership=active_membership(c, actor))
            mid = existing["id"] if existing else ident()
            c.execute(
                """INSERT INTO store_member(id,owner_tenant,member_tenant,role,label,allow_spend,status,created,updated)
                   VALUES(?,?,?,?,?,0,'active',?,?)
                   ON CONFLICT(member_tenant) DO UPDATE SET
                     owner_tenant=excluded.owner_tenant, role=excluded.role,
                     label=excluded.label, allow_spend=0, status='active', updated=excluded.updated""",
                (mid, owner_t, actor, inv["role"], label or inv["label"], ts, ts),
            )
            c.execute("UPDATE store_invite SET uses=uses+1 WHERE code=?", (code,))
            audit(c, owner_t, "店员加入门店", f"{actor}:{code}")
            return jsonify(ok=True, mode="member", membership=active_membership(c, actor))

    @app.post("/api/store-team/leave")
    def store_team_leave():
        actor = services["actor_tenant"]()
        with db(True) as c:
            row = c.execute(
                "SELECT id, owner_tenant FROM store_member WHERE member_tenant=? AND status='active'",
                (actor,),
            ).fetchone()
            if not row:
                return jsonify(ok=True, mode="owner")
            c.execute(
                "UPDATE store_member SET status='left', updated=? WHERE id=?",
                (now(), row["id"]),
            )
            audit(c, row["owner_tenant"], "店员主动退出门店", actor)
            return jsonify(ok=True, **_owner_team_payload(c, actor))

    @app.post("/api/store-team/members/<mid>/remove")
    def store_team_remove_member(mid):
        actor = services["actor_tenant"]()
        with db(True) as c:
            res = c.execute(
                "UPDATE store_member SET status='removed', updated=? WHERE id=? AND owner_tenant=? AND status='active'",
                (now(), mid, actor),
            )
            if not res.rowcount:
                abort(404, description="找不到这位门店成员。")
            audit(c, actor, "移出门店成员", mid)
            return jsonify(_owner_team_payload(c, actor))

    @app.post("/api/store-team/members/<mid>/permissions")
    def store_team_member_permissions(mid):
        actor = services["actor_tenant"]()
        v = services["body"]()
        allow_spend = v.get("allowSpend")
        if type(allow_spend) is not bool:
            raise ValueError("请指定是否允许该店员消耗门店积分。")
        with db(True) as c:
            res = c.execute(
                "UPDATE store_member SET allow_spend=?, updated=? WHERE id=? AND owner_tenant=? AND status='active'",
                (int(allow_spend), now(), mid, actor),
            )
            if not res.rowcount:
                abort(404, description="找不到这位门店成员。")
            audit(c, actor, "调整店员权限", f"{mid}:spend={int(allow_spend)}")
            return jsonify(_owner_team_payload(c, actor))
