"""Operator-supplied spending estimates and separately reconciled provider bills."""

import datetime as dt
import json
import os
import re
import threading
import urllib.request
from decimal import Decimal

from .operating_metrics import units, budget, SCALE
from .store import audit, dump, now

KINDS = ("text", "image", "video", "vision", "edit")


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS tenant_model_reserve(
        day TEXT NOT NULL,
        tenant TEXT NOT NULL,
        amount INTEGER NOT NULL,
        PRIMARY KEY(day, tenant)
    );
    CREATE TABLE IF NOT EXISTS budget_alert_sent(
        day TEXT NOT NULL,
        scope TEXT NOT NULL,
        level TEXT NOT NULL,
        created TEXT NOT NULL,
        PRIMARY KEY(day, scope, level)
    );
    """)


def tenant_budget():
    raw = os.getenv("TRUPIC_TENANT_DAILY_BUDGET_CNY")
    return units(raw) if raw else None


def _dispatch_alert_webhook(payload):
    url = (os.getenv("TRUPIC_ALERT_WEBHOOK_URL") or "").strip()
    if not url.startswith("https://"):
        return
    def send():
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "Trupic-Alert/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception as exc:
            import logging
            logging.warning("预算通知发送失败 (%s)", type(exc).__name__)
    threading.Thread(target=send, daemon=True, name="cost-alert").start()


def _maybe_alert(c, day, scope, current_amount, limit_amount):
    if not limit_amount or limit_amount <= 0:
        return
    try:
        ratio = float(os.getenv("TRUPIC_BUDGET_ALERT_RATIO", "0.8"))
    except ValueError:
        ratio = 0.8
    level = "cap" if current_amount >= limit_amount else ("warn" if current_amount >= limit_amount * ratio else None)
    if not level:
        return
    inserted = c.execute(
        "INSERT OR IGNORE INTO budget_alert_sent(day,scope,level,created) VALUES(?,?,?,?)",
        (day, scope, level, now()),
    ).rowcount
    if not inserted:
        return
    detail = {
        "day": day,
        "scope": scope,
        "level": level,
        "reservedCny": str(Decimal(current_amount) / SCALE),
        "limitCny": str(Decimal(limit_amount) / SCALE),
    }
    audit(c, "system", "模型费用预算告警", dump(detail))
    _dispatch_alert_webhook({"event": "model_budget_alert", **detail})


class BudgetExceeded(ValueError):
    """Only alert metadata has been written when a reservation is refused."""


def reserve(c, day, kind, tenant=None):
    global_limit = budget()
    per_tenant_limit = tenant_budget()
    if global_limit is None and (per_tenant_limit is None or not tenant):
        return
    price = os.getenv(f"TRUPIC_{kind.upper()}_RESERVE_CNY")
    if price is None:
        raise ValueError("已启用金额预算，请先配置此能力的单次预留金额。")
    amount = units(price)
    if global_limit is not None:
        row = c.execute(
            "SELECT amount FROM provider_reserve WHERE day=?", (day,)
        ).fetchone()
        next_global = (row[0] if row else 0) + amount
        if next_global > global_limit:
            _maybe_alert(c, day, "global", next_global, global_limit)
            raise BudgetExceeded("已达当日模型金额预算。")
    if per_tenant_limit is not None and tenant:
        trow = c.execute(
            "SELECT amount FROM tenant_model_reserve WHERE day=? AND tenant=?", (day, tenant)
        ).fetchone()
        next_tenant = (trow[0] if trow else 0) + amount
        if next_tenant > per_tenant_limit:
            _maybe_alert(c, day, f"tenant:{tenant}", next_tenant, per_tenant_limit)
            raise BudgetExceeded("当前工作室今日模型额度已达上限，请明天再试或联系客服。")
    if global_limit is not None:
        c.execute(
            """INSERT INTO provider_reserve VALUES(?,?)
                     ON CONFLICT(day) DO UPDATE SET amount=amount+excluded.amount""",
            (day, amount),
        )
        _maybe_alert(c, day, "global", next_global, global_limit)
    # An empty id is reserved for system calls. Retain attribution even with only a global cap.
    c.execute(
        """INSERT INTO tenant_model_reserve(day,tenant,amount) VALUES(?,?,?)
                 ON CONFLICT(day,tenant) DO UPDATE SET amount=amount+excluded.amount""",
        (day, tenant or "", amount),
    )
    if per_tenant_limit is not None and tenant:
        _maybe_alert(c, day, f"tenant:{tenant}", next_tenant, per_tenant_limit)


def reconcile(c, actor, data):
    def field(key, size):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > size:
            raise ValueError("请填写完整的模型账单信息。")
        return value.strip()

    day = dt.date.fromisoformat(field("day", 10)).isoformat()
    if day > now()[:10]:
        raise ValueError("账单日期不能晚于今天。")
    platform, model = field("platform", 80), field("model", 180)
    kind, currency = field("kind", 12), field("currency", 3).upper()
    if kind not in KINDS or not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("请核对能力与账单币种代码。")
    amount, source = units(data.get("amount")), field("source", 220)
    c.execute(
        """INSERT INTO provider_bill VALUES(?,?,?,?,?,?,?,?)
                 ON CONFLICT(day,platform,model,kind,currency) DO UPDATE SET
                 amount=excluded.amount,source=excluded.source,updated=excluded.updated""",
        (day, platform, model, kind, currency, amount, source, now()),
    )
    audit(
        c,
        actor,
        "核对模型账单",
        f"{day} {platform} {model} {kind} {Decimal(amount) / SCALE} {currency}",
    )


def overview(c):
    limit = budget()
    row = c.execute(
        "SELECT amount FROM provider_reserve WHERE day=?", (now()[:10],)
    ).fetchone()
    return {
        "limit": limit / SCALE if limit is not None else None,
        "reserved": (row[0] if row else 0) / SCALE,
        "allocations": [
            dict(tenant=r["tenant"], label=r["login"] or r["tenant"] or "系统调用",
                 reserved=str(Decimal(r["amount"]) / SCALE))
            for r in c.execute("""SELECT r.tenant,m.login,r.amount FROM tenant_model_reserve r
                LEFT JOIN merchant m ON m.id=r.tenant WHERE r.day=? ORDER BY r.amount DESC,r.tenant""",
                (now()[:10],))
        ],
        "bills": [
            dict(r, amount=str(Decimal(r["amount"]) / SCALE))
            for r in c.execute(
                "SELECT * FROM model_bill_ledger ORDER BY day DESC,updated DESC LIMIT 100"
            )
        ],
    }


def job_margin(c, job):
    """Allocate the order's net cash across its full credit entitlement, including gifts."""
    import json

    revenue = Decimal(0)
    for row in c.execute(
        """SELECT l.ref,l.source,e.amount,p.snapshot,p.cents,p.state
        FROM credit_event e JOIN credit_lot l ON l.id=e.lot
        LEFT JOIN purchase p ON p.id=substr(l.ref,1,32) AND p.tenant=e.tenant
        WHERE e.job=? AND e.action='consume'""",
        (job,),
    ):
        if row["source"] == "历史余额":
            revenue = None
            break
        if row["snapshot"] and row["state"] == "paid":
            offer = json.loads(row["snapshot"])
            credits = (
                offer["credits"] * (12 if offer["cycle"] == "year" else 1)
                + offer["bonus"]
            )
            revenue += Decimal(row["cents"]) * row["amount"] / (credits * 100)
    bill = c.execute(
        "SELECT amount,source FROM job_bill WHERE job=?", (job,)
    ).fetchone()
    cost = Decimal(bill["amount"]) / SCALE if bill else None
    money = lambda value: (
        str(value.quantize(Decimal(".000001"))) if value is not None else None
    )
    return dict(
        revenue=money(revenue),
        modelCost=money(cost),
        source=bill["source"] if bill else "",
        margin=money(revenue - cost)
        if cost is not None and revenue is not None
        else None,
    )


def register(app, services):
    from flask import jsonify, request
    from .store import db, dump

    @app.route("/api/admin/task-costs", methods=["GET", "POST"])
    def task_costs():
        services["require_admin"]()
        actor = services["reqtenant"]()
        with db(request.method == "POST") as c:
            if request.method == "POST":
                data = services["body"]()
                job = data.get("job")
                row = c.execute("SELECT state FROM job WHERE id=?", (job,)).fetchone()
                if not row or row["state"] not in ("complete", "failed"):
                    raise ValueError("请选择已结束的任务。")
                source = services["string"](data.get("source"), 220)
                amount = units(data.get("amount"))
                if not source:
                    raise ValueError("请填写账单编号与核对依据。")
                before = c.execute(
                    "SELECT * FROM job_bill WHERE job=?", (job,)
                ).fetchone()
                c.execute(
                    """INSERT INTO job_bill VALUES(?,?,?,?) ON CONFLICT(job) DO UPDATE SET
                    amount=excluded.amount,source=excluded.source,updated=excluded.updated""",
                    (job, amount, source, now()),
                )
                audit(
                    c,
                    actor,
                    "核对任务模型成本",
                    dump(
                        {
                            "job": job,
                            "before": dict(before) if before else None,
                            "amount": amount,
                            "source": source,
                        }
                    ),
                )
            job = request.args.get("job", "").strip()
            pending = request.args.get("pending") == "1"
            start, end = (request.args.get(k, "") for k in ("start", "end"))
            if start:
                start = dt.date.fromisoformat(start).isoformat()
            if end:
                end = (dt.date.fromisoformat(end) + dt.timedelta(days=1)).isoformat()
            rows = c.execute(
                """SELECT j.id,j.created,j.state,json_extract(j.spec,'$.plan.original') brief,
                (SELECT COUNT(*) FROM model_call mc WHERE mc.job=j.id) calls FROM job j
                WHERE (?='' OR j.id=?) AND (?='' OR j.created>=?) AND (?='' OR j.created<?)
                AND (NOT ? OR (j.state IN ('complete','failed') AND NOT EXISTS(
                    SELECT 1 FROM job_bill b WHERE b.job=j.id))) ORDER BY j.created DESC,j.rowid DESC LIMIT 50""",
                (job, job, start, start, end, end, pending),
            )
            return jsonify([dict(r, **job_margin(c, r["id"])) for r in rows])
