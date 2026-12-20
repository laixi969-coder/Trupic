"""Durable payment checks. Polling never holds a database lock during I/O."""
import hmac
import http.client
import json
import logging
import os
import time
from urllib.parse import quote, urlsplit

from .store import audit, db, ident, now


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS payment_check(
        order_id TEXT PRIMARY KEY, due INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        lease TEXT, issue TEXT, requested INTEGER NOT NULL DEFAULT 0, checked TEXT);
    CREATE INDEX IF NOT EXISTS payment_check_due ON payment_check(due);
    CREATE TABLE IF NOT EXISTS payment_check_log(
        seq INTEGER PRIMARY KEY, order_id TEXT NOT NULL, source TEXT NOT NULL,
        outcome TEXT NOT NULL, created TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS payment_check_history ON payment_check_log(order_id,seq);
    CREATE TRIGGER IF NOT EXISTS queue_payment_check AFTER INSERT ON purchase
        BEGIN INSERT OR IGNORE INTO payment_check(order_id,due) VALUES(NEW.id,unixepoch()+180); END;
    INSERT OR IGNORE INTO payment_check(order_id,due)
        SELECT id,unixepoch() FROM purchase WHERE state!='refunded' AND
        (state='pending' OR datetime(created)>=datetime('now','-90 days'));
    """)


def enabled():
    return bool(os.getenv("TRUPIC_PAYMENT_STATUS_URL","").startswith("https://") and
                os.getenv("TRUPIC_PAYMENT_SECRET"))


def fetch(order_id):
    endpoint = urlsplit(os.environ["TRUPIC_PAYMENT_STATUS_URL"])
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.query or endpoint.fragment or endpoint.username:
        raise ValueError("请核对收款桥查询地址。")
    path = endpoint.path.rstrip("/") + "/" + quote(order_id, safe="")
    secret = os.environ["TRUPIC_PAYMENT_SECRET"].encode()
    stamp = str(int(time.time()))
    signature = hmac.digest(secret, (stamp + ".GET " + path).encode(), "sha256").hex()
    client = http.client.HTTPSConnection(endpoint.hostname, endpoint.port, timeout=6)
    try:
        client.request("GET", path, headers={"X-Payment-Timestamp": stamp, "X-Payment-Signature": signature})
        response = client.getresponse()
        raw = response.read(16385)
        sent = response.getheader("X-Payment-Timestamp","")
        proof = response.getheader("X-Payment-Signature","")
        if (response.status != 200 or len(raw)>16384 or len(sent)!=10 or not sent.isdigit()
                or abs(time.time()-int(sent))>300
                or not hmac.compare_digest(hmac.digest(secret, sent.encode()+b"."+raw,"sha256").hex(),proof)):
            raise ValueError("收款桥查询未通过核对。")
        event = json.loads(raw)
        if not isinstance(event, dict) or event.get("order") != order_id:
            raise ValueError("收款桥订单不匹配。")
        return event
    finally:
        client.close()


def record(c, oid, source, outcome):
    c.execute("INSERT INTO payment_check_log(order_id,source,outcome,created) VALUES(?,?,?,?)",
              (oid,source,outcome,now()))


def success(c, oid, source, state):
    record(c, oid, source, state)
    # A cancelled order may still settle. Keep checking paid orders for refunds.
    delay = {"paid":86400, "pending":600, "cancelled":3600, "refunded":86400}[state]
    c.execute("""UPDATE payment_check SET checked=?,attempts=0,lease=NULL,issue=NULL,due=?,requested=0
                 WHERE order_id=?""", (now(),int(time.time())+delay,oid))


def schedule(c, oid, actor):
    if not enabled():
        raise ValueError("未配置收款桥查单服务。")
    changed = c.execute("""INSERT INTO payment_check(order_id,due,requested) VALUES(?,0,1)
        ON CONFLICT(order_id) DO UPDATE SET due=0,requested=1
        WHERE payment_check.lease IS NULL AND payment_check.requested=0
          AND (payment_check.checked IS NULL OR datetime(payment_check.checked)<=datetime('now','-1 minute'))""",
        (oid,)).rowcount
    if changed:
        audit(c,actor,"申请收款核对",oid)
    return bool(changed)


def reconcile_one(apply):
    if not enabled():
        return False
    ts = int(time.time())
    lease = ident()
    with db(True) as c:
        row = c.execute("""SELECT p.id,q.attempts FROM payment_check q JOIN purchase p ON p.id=q.order_id
          WHERE q.due<=? AND (q.requested OR q.issue IS NOT NULL OR (p.state!='refunded' AND
            (p.state='pending' OR datetime(p.created)>=datetime('now','-90 days'))))
          ORDER BY q.due LIMIT 1""", (ts,)).fetchone()
        if not row:
            return False
        oid = row["id"]
        c.execute("UPDATE payment_check SET due=?,lease=? WHERE order_id=?", (ts+120,lease,oid))
    try:
        event = fetch(oid)
        with db(True) as c:
            if not c.execute("SELECT 1 FROM payment_check WHERE order_id=? AND lease=?", (oid,lease)).fetchone():
                return True  # a concurrent webhook committed a newer result
            purchase = c.execute("SELECT * FROM purchase WHERE id=?", (oid,)).fetchone()
            status = event.get("status")
            if status == "paid" and purchase["state"] == "refunded":
                raise ValueError("已退款订单与查单结果不一致")
            if status == "pending":
                if (purchase["state"] != "pending" or event.get("currency")!="CNY" or
                        type(event.get("cents")) is not int or event["cents"]!=purchase["cents"]):
                    raise ValueError("待支付状态不一致")
            else:
                apply(c, purchase, event)
            if status != purchase["state"]:
                audit(c, "payment-reconcile", "按收款桥结果更新订单", oid)
            success(c,oid,"check",status)
    except Exception as exc:
        kind = "需人工核对" if isinstance(exc, ValueError) else "查单失败"
        delay = min(3600, 60 * 2**min(row["attempts"],6))
        with db(True) as c:
            if c.execute("""UPDATE payment_check SET issue=?,due=?,attempts=attempts+1,lease=NULL,checked=?
                WHERE order_id=? AND lease=?""", (kind,ts+delay,now(),oid,lease)).rowcount:
                record(c,oid,"check",kind)
    return True


def worker(apply):
    while True:
        try:
            if not reconcile_one(apply):
                time.sleep(30)
            else:
                time.sleep(0.2)
        except Exception:
            logging.exception("收款核对任务暂停后重试")
            time.sleep(30)
