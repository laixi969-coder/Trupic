"""Credit lots and per-attempt reservations, in the same transaction as each job."""

import datetime as dt

from .store import now


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS carry_policy(tenant TEXT NOT NULL,ref TEXT NOT NULL,remaining INTEGER NOT NULL,until_at TEXT NOT NULL,order_id TEXT NOT NULL,PRIMARY KEY(tenant,ref));
    CREATE TABLE IF NOT EXISTS credit_lot(id INTEGER PRIMARY KEY,tenant TEXT NOT NULL,source TEXT NOT NULL,
        ref TEXT NOT NULL,remaining INTEGER NOT NULL CHECK(remaining>=0),expires TEXT, UNIQUE(tenant,ref));
    CREATE INDEX IF NOT EXISTS credit_expiry ON credit_lot(tenant,expires);
    CREATE TABLE IF NOT EXISTS admin_creator(
        id INTEGER PRIMARY KEY CHECK(id=1), tenant TEXT NOT NULL UNIQUE, owner_key TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS admin_production_hold(
        job TEXT PRIMARY KEY, tenant TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0));
    CREATE INDEX IF NOT EXISTS admin_production_tenant ON admin_production_hold(tenant);
    CREATE TABLE IF NOT EXISTS credit_hold(job TEXT NOT NULL,lot INTEGER NOT NULL,amount INTEGER NOT NULL,
        PRIMARY KEY(job,lot));
    CREATE INDEX IF NOT EXISTS credit_hold_job ON credit_hold(job);
    CREATE TABLE IF NOT EXISTS credit_event(id INTEGER PRIMARY KEY,tenant TEXT NOT NULL,job TEXT NOT NULL,
        lot INTEGER NOT NULL,action TEXT NOT NULL,amount INTEGER NOT NULL,created TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS credit_event_job ON credit_event(tenant,job);
    CREATE TRIGGER IF NOT EXISTS ledger_no_edit BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
    CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
    CREATE TRIGGER IF NOT EXISTS event_no_edit BEFORE UPDATE ON credit_event BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
    CREATE TRIGGER IF NOT EXISTS event_no_delete BEFORE DELETE ON credit_event BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;
    """)
    c.execute("BEGIN IMMEDIATE")
    # Before lots existed, opening a workspace always wrote this unkeyed trial grant.
    legacy_trials = "SELECT tenant FROM ledger WHERE job IS NULL AND note='开通工作室体验积分'"
    # Older startups also created empty opening lots for guests still waiting for a
    # trial. Remove only those placeholders, preserving spent balances and holds.
    c.execute(f"""DELETE FROM credit_lot WHERE ref='opening' AND remaining=0
        AND tenant NOT IN ({legacy_trials})
        AND id NOT IN (SELECT lot FROM credit_event)
        AND id NOT IN (SELECT lot FROM credit_hold)""")
    for row in c.execute(f"""SELECT id,credits FROM merchant
        WHERE (credits>0 OR id IN ({legacy_trials})) AND NOT EXISTS
        (SELECT 1 FROM credit_lot WHERE tenant=merchant.id)""").fetchall():
        c.execute(
            "INSERT INTO credit_lot(tenant,source,ref,remaining) VALUES(?,?,?,?)",
            (row["id"], "历史余额", "opening", row["credits"]),
        )
        for j in c.execute(
            "SELECT id,cost FROM job WHERE tenant=? AND state IN ('queued','running') ORDER BY rowid",
            (row["id"],),
        ).fetchall():
            reserve(c, row["id"], j["id"], j["cost"])


def after_days(days):
    return (dt.datetime.now(dt.UTC) + dt.timedelta(days=days)).isoformat(
        timespec="seconds"
    )


def grant(c, t, category, ref, amount, expiry=None):
    if type(amount) is not int or amount < 0:
        raise ValueError("无效积分数量。")
    row = c.execute(
        """INSERT INTO credit_lot(tenant,source,ref,remaining,expires) VALUES(?,?,?,?,?)
        ON CONFLICT(tenant,ref) DO NOTHING""",
        (t, category, ref, amount, expiry),
    )
    if row.rowcount:
        c.execute("UPDATE merchant SET credits=credits+? WHERE id=?", (amount, t))
        c.execute(
            "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
            (t, ref, amount, category, now()),
        )
    return bool(row.rowcount)


def expire(c, t):
    for lot in c.execute(
        "SELECT * FROM credit_lot WHERE tenant=? AND expires<=? AND remaining>0",
        (t, now()),
    ).fetchall():
        amount = lot["remaining"]
        c.execute("UPDATE credit_lot SET remaining=0 WHERE id=?", (lot["id"],))
        c.execute("UPDATE merchant SET credits=credits-? WHERE id=?", (amount, t))
        c.execute(
            "INSERT INTO ledger(tenant,delta,note,created) VALUES(?,?,?,?)",
            (t, -amount, "积分到期 · " + lot["ref"], now()),
        )
        policy = c.execute(
            """SELECT cp.remaining,cp.until_at FROM carry_policy cp
            JOIN purchase p ON p.id=cp.order_id WHERE cp.tenant=? AND cp.ref=? AND p.state='paid'
            AND cp.remaining>0 AND cp.until_at>?""",
            (t, lot["ref"], now()),
        ).fetchone()
        if policy:
            carry = min(policy["remaining"], amount)
            grant(
                c,
                t,
                "套餐积分结转",
                lot["ref"] + f":carry:{policy['remaining']}",
                carry,
                policy["until_at"],
            )
            c.execute(
                "UPDATE carry_policy SET remaining=remaining-? WHERE tenant=? AND ref=?",
                (carry, t, lot["ref"]),
            )


def event(c, t, job, lot, action, amount):
    c.execute(
        "INSERT INTO credit_event(tenant,job,lot,action,amount,created) VALUES(?,?,?,?,?,?)",
        (t, job, lot, action, amount, now()),
    )


def unlimited(c, tenant):
    return c.execute("SELECT 1 FROM admin_creator WHERE tenant=?", (tenant,)).fetchone() is not None


def reserve_production(c, tenant, job, amount):
    # Capture coverage at confirmation. Changing the linked account must not reprice in-flight jobs.
    if amount and unlimited(c, tenant):
        c.execute("INSERT INTO admin_production_hold(job,tenant,amount) VALUES(?,?,?)", (job, tenant, amount))
    else:
        reserve(c, tenant, job, amount)


def settle_production(c, tenant, job, cost, note):
    covered = finish(c, tenant, job, True)
    if not cost:
        return
    if covered:
        if covered != cost:
            raise ValueError("任务用量与确认时不一致。")
        note = f"{note} · 不限量（原价 {cost} 积分）"
    else:
        c.execute("UPDATE merchant SET credits=credits-? WHERE id=?", (cost, tenant))
    c.execute(
        "INSERT INTO ledger(tenant,job,delta,note,created) VALUES(?,?,?,?,?)",
        (tenant, job, 0 if covered else -cost, note, now()),
    )


def reserve(c, t, job, amount):
    expire(c, t)
    for lot in c.execute(
        """SELECT id,remaining FROM credit_lot WHERE tenant=? AND remaining>0
        ORDER BY expires IS NULL,expires,id""",
        (t,),
    ).fetchall():
        if not amount:
            break
        use = min(amount, lot["remaining"])
        c.execute(
            "UPDATE credit_lot SET remaining=remaining-? WHERE id=?", (use, lot["id"])
        )
        c.execute("INSERT INTO credit_hold VALUES(?,?,?)", (job, lot["id"], use))
        event(c, t, job, lot["id"], "reserve", use)
        amount -= use
    if amount:
        raise ValueError("可用积分不足。")


def finish(c, t, job, success):
    covered = c.execute(
        "SELECT amount FROM admin_production_hold WHERE tenant=? AND job=?", (t, job)
    ).fetchone()
    if covered:
        c.execute("DELETE FROM admin_production_hold WHERE tenant=? AND job=?", (t, job))
        return covered["amount"]
    holds = c.execute("""SELECT h.lot,h.amount FROM credit_hold h JOIN credit_lot l ON l.id=h.lot
                         WHERE h.job=? AND l.tenant=?""", (job, t)).fetchall()
    for row in holds:
        if not success:
            c.execute(
                "UPDATE credit_lot SET remaining=remaining+? WHERE id=?",
                (row["amount"], row["lot"]),
            )
        event(c, t, job, row["lot"], "consume" if success else "release", row["amount"])
        c.execute("DELETE FROM credit_hold WHERE job=? AND lot=?", (job, row["lot"]))
    expire(c, t)


def production_receipt(c, tenant, run):
    """Reconcile all attempts, including partial failures and hidden deliverables."""
    events = dict(c.execute(
        """SELECT e.action, sum(e.amount) FROM credit_event e
           WHERE e.tenant=? AND e.job IN (
             SELECT json_extract(i.value,'$.job') FROM creative_run r, json_each(r.items) i
             WHERE r.id=? AND r.tenant=?)
           GROUP BY e.action""", (tenant, run, tenant)
    ).fetchall())
    spent, returned = events.get("consume", 0), events.get("release", 0)
    held = events.get("reserve", 0) - spent - returned
    return dict(held=held, spent=spent, returned=returned)
