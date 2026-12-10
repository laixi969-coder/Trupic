"""Collection, schema migrations and operator follow-ups owned by the core service."""

import datetime as dt

from flask import abort, jsonify

from .store import audit, db, now, surface


def initialize(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS analytics_start(id INTEGER PRIMARY KEY, stamp TEXT NOT NULL);
        INSERT OR IGNORE INTO analytics_start VALUES(1,strftime('%Y-%m-%dT%H:%M:%SZ','now'));
        CREATE TABLE IF NOT EXISTS analytics_acquisition(
            guest TEXT NOT NULL,kind TEXT NOT NULL,owner TEXT NOT NULL,created TEXT NOT NULL,
            PRIMARY KEY(guest,kind));
        INSERT OR IGNORE INTO analytics_acquisition SELECT guest,kind,owner,created FROM attribution;
        CREATE TRIGGER IF NOT EXISTS analytics_first_source AFTER INSERT ON attribution
        BEGIN INSERT OR IGNORE INTO analytics_acquisition VALUES(NEW.guest,NEW.kind,NEW.owner,NEW.created); END;
        CREATE TABLE IF NOT EXISTS analytics_quote(tenant TEXT,day TEXT,flow TEXT,surface TEXT,
            PRIMARY KEY(tenant,day,flow,surface));
        CREATE TABLE IF NOT EXISTS merchant_followup(
            tenant TEXT NOT NULL,segment TEXT NOT NULL,note TEXT NOT NULL,next_day TEXT NOT NULL,
            updated TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(tenant,segment));
        CREATE TABLE IF NOT EXISTS promotion_touch(
            day TEXT NOT NULL, tenant TEXT NOT NULL, event TEXT NOT NULL, surface TEXT NOT NULL,
            code TEXT NOT NULL, channel TEXT NOT NULL, owner TEXT NOT NULL, kind TEXT NOT NULL,
            PRIMARY KEY(day,tenant,event,surface,code,channel));
        CREATE INDEX IF NOT EXISTS analytics_job_date ON job(created,tenant);
        CREATE INDEX IF NOT EXISTS analytics_work_tenant ON work(tenant,created);
        CREATE INDEX IF NOT EXISTS analytics_purchase_paid ON purchase(tenant,paid);
        CREATE INDEX IF NOT EXISTS analytics_attribution_guest ON attribution(guest,created);
        CREATE INDEX IF NOT EXISTS analytics_signal_date ON merchant_signal(created,tenant);
        CREATE INDEX IF NOT EXISTS analytics_audit_action ON audit(action,target,created);
        CREATE TRIGGER IF NOT EXISTS analytics_job_attempt AFTER UPDATE OF state ON job
        WHEN NEW.state='running' AND OLD.state!='running'
        BEGIN UPDATE job SET run_count=run_count+1 WHERE id=NEW.id; END;
        CREATE TRIGGER IF NOT EXISTS analytics_model_call AFTER INSERT ON model_call
        BEGIN
            UPDATE model_call SET retried=COALESCE((SELECT run_count>1 FROM job WHERE id=NEW.job),0),
            backup_used=EXISTS(SELECT 1 FROM model_backup b JOIN model_route r ON r.kind=b.kind
                WHERE b.kind=NEW.kind AND b.platform=NEW.platform AND r.platform!=b.platform)
            WHERE id=NEW.id;
        END;
    """)


def record_quote(tenant, flow):
    with db(True) as c:
        c.execute(
            "INSERT OR IGNORE INTO analytics_quote VALUES(?,?,?,?)",
            (tenant, now()[:10], flow, surface() or "unknown"),
        )


def register(app, services):
    with db() as c:
        if "surface" not in {
            r["name"] for r in c.execute("PRAGMA table_info(merchant_signal)")
        }:
            c.execute("ALTER TABLE merchant_signal ADD COLUMN surface TEXT")
        initialize(c)

    @app.post("/api/admin/merchant-followup")
    def save_followup():
        services["require_admin"]()
        actor = services["reqtenant"]()
        data = services["body"]()
        note, segment, revision = (
            data.get("note"),
            data.get("segment"),
            data.get("revision"),
        )
        if (
            segment not in ("renew", "inactive", "activate")
            or type(revision) is not int
            or revision < 0
            or not isinstance(note, str)
            or not 1 <= len(note.strip()) <= 500
        ):
            raise ValueError("请填写 1 至 500 字的跟进结果。")
        if not isinstance(data.get("tenant"), str):
            raise ValueError("请选择已绑定的商家。")
        try:
            due = dt.date.fromisoformat(str(data.get("nextDay", "")))
        except ValueError:
            raise ValueError("请填写有效的回访日期。") from None
        if due <= dt.datetime.now(dt.UTC).date():
            raise ValueError("下次回访请选择明天或之后的日期。")
        with db(True) as c:
            merchant = c.execute(
                "SELECT id FROM merchant WHERE id=? AND login IS NOT NULL",
                (data.get("tenant"),),
            ).fetchone()
            if not merchant:
                abort(404, description="找不到该已绑定商家。")
            key = (merchant["id"], segment)
            old = c.execute(
                "SELECT * FROM merchant_followup WHERE tenant=? AND segment=?", key
            ).fetchone()
            if revision != (old["revision"] if old else 0):
                if old and old["note"] == note.strip() and old["next_day"] == str(due):
                    return jsonify(ok=True)
                abort(409, description="已有新的跟进记录，请刷新名单后再编辑。")
            c.execute(
                """INSERT INTO merchant_followup VALUES(?,?,?,?,?,?)
                         ON CONFLICT(tenant,segment) DO UPDATE SET note=excluded.note,
                         next_day=excluded.next_day,updated=excluded.updated,revision=excluded.revision""",
                (*key, note.strip(), str(due), now(), revision + 1),
            )
            audit(c, actor, "记录商家跟进", merchant["id"])
        return jsonify(ok=True)

    @app.post("/api/promotion/touch")
    def promotion_touch():
        from .growth import combined_channel

        payload = services["body"]()
        event, code, channel = (
            services["string"](payload.get(k), 64)
            for k in ("event", "invite", "channel")
        )
        entry = surface()
        if event not in ("open", "copy", "share") or not entry or not code:
            raise ValueError("推广事件无效。")
        tenant = services["reqtenant"]()
        with db(True) as c:
            link = c.execute(
                "SELECT owner,kind FROM promotion_code WHERE code=?", (code,)
            ).fetchone()
            if (
                link
                and (
                    not channel
                    or (
                        link["kind"] == "merchant"
                        and combined_channel(c, link["owner"]) == channel
                    )
                )
                and (event == "open") == (tenant != link["owner"])
            ):
                c.execute(
                    """INSERT OR IGNORE INTO promotion_touch VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        now()[:10],
                        tenant,
                        event,
                        entry,
                        code,
                        channel,
                        link["owner"],
                        "both" if channel else link["kind"],
                    ),
                )
        return jsonify(ok=True)
