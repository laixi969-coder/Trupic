"""Explicit staff permissions on ordinary authenticated accounts. Superuser stays separate."""

import json

from flask import abort, jsonify, request, session
from . import security, wallet
from .store import audit, db, dump, now, surface

ROLES = {"operations": "运营", "support": "客服", "finance": "财务"}
TABS = {
    "operations": ["works", "visual", "cases", "events", "knowledge"],
    "support": ["merchants"],
    "finance": ["finance", "merchants"],
}


def role(c):
    if not session.get("tenant"):
        return None
    r = c.execute(
        "SELECT s.role, m.session_version FROM staff_role s JOIN merchant m ON m.id=s.tenant WHERE s.tenant=?",
        (session["tenant"],),
    ).fetchone()
    if not r:
        return None
    sv = session.get("sv")
    current_sv = r["session_version"]
    if sv is not None and sv != current_sv:
        return None
    if sv is None and current_sv > 1:
        return None
    return r["role"]


def permitted(group, path, method):
    if group not in ROLES:
        return False
    if path == "/api/admin" or path.startswith("/api/admin/mfa/"):
        return True
    if (
        method == "GET"
        and path.startswith("/api/admin/merchants/")
        and group in ("finance", "support")
    ):
        return True
    if (
        method == "POST"
        and path.startswith("/api/admin/merchants/")
        and path.endswith(("/revoke-sessions", "/reset-link"))
        and group == "support"
    ):
        return True
    if group == "finance":
        return (
            path
            in (
                "/api/admin/pricing",
                "/api/admin/payment-checks",
                "/api/admin/task-costs",
                "/api/admin/offers",
                "/api/admin/coupons",
                "/api/admin/merchants",
                "/api/admin/credits",
            )
            or method == "GET"
            and path.startswith("/api/admin/coupons/")
            and path.endswith("/redemptions")
            or path.startswith("/api/admin/offers/")
            and path.endswith(("/disable", "/enable"))
        )
    if group == "support":
        return (
            path == "/api/admin/complaints"
            or path == "/api/admin/merchants"
            and method == "GET"
        )
    if group == "operations":
        return (
            path.startswith("/api/admin/preview/")
            and method == "GET"
            or path.startswith("/api/admin/knowledge")
            or path
            in {
                "/api/admin/" + v
                for v in ("review", "case", "approve", "event", "event-sync")
            }
        )
    return False


def register(app, services):
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS complaint(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,work TEXT NOT NULL,message TEXT NOT NULL,
            reply TEXT,created TEXT NOT NULL,closed TEXT);
        CREATE UNIQUE INDEX IF NOT EXISTS complaint_pending ON complaint(tenant,work,message) WHERE reply IS NULL;
        CREATE TABLE IF NOT EXISTS product_feedback(
            id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, source TEXT NOT NULL,
            message TEXT NOT NULL, created TEXT NOT NULL, read_at TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS feedback_pending ON product_feedback(tenant,message) WHERE read_at IS NULL;
        CREATE INDEX IF NOT EXISTS feedback_unread ON product_feedback(id) WHERE read_at IS NULL;
        CREATE TABLE IF NOT EXISTS staff_role(tenant TEXT PRIMARY KEY,role TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS credit_adjustment(tenant TEXT,ref TEXT,actor TEXT NOT NULL,amount INTEGER NOT NULL,
            reason TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(tenant,ref));
        """)

    @app.post("/api/feedback")
    def send_feedback():
        tenant = services["reqtenant"]()
        values = services["body"]()
        if values.get("workspace") != tenant:
            abort(409, description="工作空间已切换，请刷新后再提交。")
        message = services["string"](values.get("message"), 501)
        if not message or len(message) > 500:
            raise ValueError("请填写 1 到 500 字的意见。")
        with db(True) as c:
            security.hit_rate_limit(c, "feedback:" + tenant, 10, 60)
            c.execute(
                """INSERT INTO product_feedback(tenant,source,message,created) VALUES(?,?,?,?)
                   ON CONFLICT(tenant,message) WHERE read_at IS NULL DO NOTHING""",
                (tenant, surface() or "unknown", message, now()),
            )
        return jsonify(ok=True)

    @app.get("/api/admin/feedback")
    def feedback_inbox():
        services["require_admin"]()
        before = request.args.get("before", type=int)
        unread = request.args.get("unread") == "1"
        where = ["read_at IS NULL"] if unread else []
        params = []
        if before is not None:
            if not 0 < before < 2**63:
                raise ValueError("无效的分页位置。")
            where.append("id < ?")
            params.append(before)
        sql = "SELECT id,source,message,created,read_at FROM product_feedback"
        if where:
            sql += " WHERE " + " AND ".join(where)
        with db() as c:
            rows = c.execute(sql + " ORDER BY id DESC LIMIT 31", params).fetchall()
            count = c.execute("SELECT count(*) FROM product_feedback WHERE read_at IS NULL").fetchone()[0]
        return jsonify(items=[dict(r) for r in rows[:30]], more=len(rows) > 30, unread=count)

    @app.post("/api/admin/feedback/<int:item_id>/read")
    def read_feedback(item_id):
        services["require_admin"]()
        if not 0 < item_id < 2**63:
            abort(404)
        with db(True) as c:
            row = c.execute("SELECT read_at FROM product_feedback WHERE id=?", (item_id,)).fetchone()
            if not row:
                abort(404)
            stamp = row["read_at"] or now()
            if not row["read_at"]:
                c.execute("UPDATE product_feedback SET read_at=? WHERE id=?", (stamp, item_id))
                audit(c, "superadmin", "已读产品反馈", str(item_id))
        return jsonify(read_at=stamp)

    @app.route("/api/complaints", methods=["GET", "POST"])
    def work_complaints():
        tenant = services["reqtenant"]()
        values = services["body"]() if request.method == "POST" else request.args
        work = services["string"](values.get("work"), 64)
        with db(request.method == "POST") as c:
            services["owner"](c, "work", work, tenant)
            if request.method == "POST":
                message = services["string"](values.get("message"), 500)
                if not message:
                    raise ValueError("请填写需要处理的问题。")
                from .store import ident

                c.execute(
                    "INSERT OR IGNORE INTO complaint(id,tenant,work,message,created) VALUES(?,?,?,?,?)",
                    (ident(), tenant, work, message, now()),
                )
            return jsonify(
                [
                    dict(r)
                    for r in c.execute(
                        "SELECT id,message,reply,created FROM complaint WHERE tenant=? AND work=? ORDER BY rowid DESC",
                        (tenant, work),
                    )
                ]
            )

    @app.route("/api/admin/complaints", methods=["GET", "POST"])
    def complaints():
        services["require_admin"]()
        actor = services["reqtenant"]()
        with db(request.method == "POST") as c:
            if request.method == "POST":
                values = services["body"]()
                reply = services["string"](values.get("reply"), 500)
                if (
                    not reply
                    or not c.execute(
                        "UPDATE complaint SET reply=?,closed=? WHERE id=? AND reply IS NULL",
                        (reply, now(), values.get("id")),
                    ).rowcount
                ):
                    raise ValueError("请填写处理结果并选择尚未处理的反馈。")
                audit(c, actor, "处理商家反馈", values["id"])
            return jsonify(
                [
                    dict(r)
                    for r in c.execute("""SELECT c.id,c.work,c.message,c.reply,c.created,m.login
                FROM complaint c JOIN merchant m ON m.id=c.tenant ORDER BY (c.reply IS NULL) DESC,c.rowid DESC""")
                ]
            )

    @app.get("/api/admin/merchants")
    def merchants():
        group = services["require_admin"]()
        q = services["string"](request.args.get("q"), 64).lower()
        try:
            limit = max(1, min(int(request.args.get("limit", 200)), 500))
            offset = max(0, int(request.args.get("offset", 0)))
        except ValueError:
            limit, offset = 200, 0
        with db() as c:
            params = [group == "superuser"]
            where = "WHERE m.login IS NOT NULL"
            if q:
                where += " AND m.login LIKE ?"
                params.append(f"%{q}%")
            params.extend([limit, offset])
            return jsonify(
                [
                    dict(r)
                    for r in c.execute(
                        f"""SELECT m.login,m.created,m.profile,
                    (? AND EXISTS(SELECT 1 FROM admin_creator a WHERE a.tenant=m.id)) AS unlimitedCredits,
                    m.credits-COALESCE(h.held,0) AS credits,
                    COALESCE(jc.tasks,0) AS tasks,
                    COALESCE(pc.orders,0) AS orders,
                    s.role
                    FROM merchant m
                    LEFT JOIN staff_role s ON s.tenant=m.id
                    LEFT JOIN (
                        SELECT j.tenant, SUM(ch.amount) AS held
                        FROM credit_hold ch JOIN job j ON j.id=ch.job
                        GROUP BY j.tenant
                    ) h ON h.tenant=m.id
                    LEFT JOIN (
                        SELECT tenant, COUNT(*) AS tasks FROM job GROUP BY tenant
                    ) jc ON jc.tenant=m.id
                    LEFT JOIN (
                        SELECT tenant, COUNT(*) AS orders FROM purchase WHERE state='paid' GROUP BY tenant
                    ) pc ON pc.tenant=m.id
                    {where}
                    ORDER BY m.created DESC,m.rowid DESC LIMIT ? OFFSET ?""",
                        tuple(params),
                    )
                ]
            )

    @app.post("/api/admin/merchants/<login>/revoke-sessions")
    def revoke_merchant_sessions(login):
        services["require_admin"]()
        actor = services["reqtenant"]()
        with db(True) as c:
            m = c.execute("SELECT id, session_version FROM merchant WHERE login=?", (login.strip().lower(),)).fetchone()
            if not m:
                abort(404, description="找不到这个商家账号。")
            new_sv = int(m["session_version"] or 1) + 1
            c.execute("UPDATE merchant SET session_version=? WHERE id=?", (new_sv, m["id"]))
            audit(c, actor, "强制商家退出全部设备", m["id"])
        return jsonify(ok=True, sessionVersion=new_sv)

    @app.post("/api/admin/merchants/<login>/reset-link")
    def issue_merchant_reset(login):
        services["require_admin"]()
        actor = services["reqtenant"]()
        with db(True) as c:
            m = c.execute("SELECT id FROM merchant WHERE login=?", (login.strip().lower(),)).fetchone()
            if not m:
                abort(404, description="找不到这个商家账号。")
            token, expires = security.issue_reset_token(c, m["id"], actor, ttl_minutes=30)
            audit(c, actor, "签发密码重置码", m["id"])
        return jsonify(ok=True, token=token, expires=expires, ttlMinutes=30)

    @app.get("/api/admin/merchants/<login>")
    def merchant_detail(login):
        services["require_admin"]()
        with db() as c:
            m = c.execute(
                "SELECT id,login,created,profile FROM merchant WHERE login=?", (login,)
            ).fetchone()
            if not m:
                abort(404)
            t = m["id"]
            return jsonify(
                login=m["login"],
                created=m["created"],
                profile=json.loads(m["profile"]),
                role=(c.execute("SELECT role FROM staff_role WHERE tenant=?", (t,)).fetchone() or [""])[0],
                jobs=[
                    dict(r)
                    for r in c.execute(
                        """SELECT id,state,stage,cost,work,version,error,created,
                    json_extract(spec,'$.kind') kind,json_extract(spec,'$.plan.original') brief
                    FROM job WHERE tenant=? ORDER BY created DESC,rowid DESC LIMIT 50""",
                        (t,),
                    )
                ],
                orders=[
                    dict(r)
                    for r in c.execute(
                        """SELECT id,state,cents,created,paid,json_extract(snapshot,'$.name') name
                    FROM purchase WHERE tenant=? ORDER BY created DESC,rowid DESC LIMIT 50""",
                        (t,),
                    )
                ],
                ledger=[
                    dict(r)
                    for r in c.execute(
                        "SELECT delta,note,created FROM ledger WHERE tenant=? ORDER BY id DESC LIMIT 50",
                        (t,),
                    )
                ],
            )

    @app.post("/api/admin/staff")
    def assign_role():
        services["require_admin"]()
        actor, v = services["reqtenant"](), services["body"]()
        with db(True) as c:
            merchant = c.execute(
                "SELECT id FROM merchant WHERE login=?", (v.get("login"),)
            ).fetchone()
            group = v.get("role")
            if not merchant or group not in (*ROLES, ""):
                raise ValueError("请选择注册账号和有效的管理员角色。")
            if group and wallet.unlimited(c, merchant["id"]):
                raise ValueError("请先解除超级管理员创作账号绑定，再分配员工角色。")
            c.execute("DELETE FROM staff_role WHERE tenant=?", (merchant["id"],))
            if group:
                c.execute("INSERT INTO staff_role VALUES(?,?)", (merchant["id"], group))
            audit(
                c,
                actor,
                "调整后台角色",
                dump(dict(merchant=merchant["id"], role=group)),
            )
        return jsonify(ok=True)

    @app.post("/api/admin/credits")
    def adjust():
        services["require_admin"]()
        actor, v = services["reqtenant"](), services["body"]()
        amount = v.get("amount")
        ref = services["string"](v.get("ref"), 120)
        reason = services["string"](v.get("reason"), 240)
        if (
            type(amount) is not int
            or not 0 < abs(amount) <= 1_000_000
            or not ref
            or not reason
        ):
            raise ValueError("请填写非零积分、业务单号和原因。")
        with db(True) as c:
            m = c.execute(
                "SELECT id FROM merchant WHERE login=?", (v.get("login"),)
            ).fetchone()
            if not m:
                raise ValueError("找不到商家。")
            t = m["id"]
            # Finance staff settle other accounts; only the superuser may credit their own.
            if t == actor and not services["is_admin"](c):
                raise ValueError("不能调整本人账号的积分，请由超级管理员操作。")
            old = c.execute(
                "SELECT * FROM credit_adjustment WHERE tenant=? AND ref=?", (t, ref)
            ).fetchone()
            if old:
                if old["amount"] != amount or old["reason"] != reason:
                    raise ValueError("该业务单号已关联其他调整。")
                return jsonify(ok=True)
            if (
                amount > 0
                and c.execute(
                    "SELECT 1 FROM credit_event WHERE tenant=? AND job=? AND action='release'",
                    (t, ref),
                ).fetchone()
            ):
                raise ValueError("该任务已自动退回积分。")
            key = "adjust:" + t + ":" + ref
            if amount > 0:
                wallet.grant(c, t, "人工赠送或补偿 · " + reason, key, amount)
            else:
                wallet.reserve(c, t, key, -amount)
                wallet.finish(c, t, key, True)
                c.execute(
                    "UPDATE merchant SET credits=credits+? WHERE id=?", (amount, t)
                )
                c.execute(
                    "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
                    (t, key, amount, "人工扣减 · " + reason, now()),
                )
            c.execute(
                "INSERT INTO credit_adjustment VALUES(?,?,?,?,?,?)",
                (t, ref, actor, amount, reason, now()),
            )
            audit(
                c,
                actor,
                "人工积分调整",
                dump(
                    {"tenant": t, "reference": ref, "amount": amount, "reason": reason}
                ),
            )
        return jsonify(ok=True)
