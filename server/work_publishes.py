"""Multi-channel publish logs and per-channel outcome tracking for delivered works."""

from flask import abort, jsonify

from .store import db, ident, now

CHANNELS = ("朋友圈", "小红书", "抖音", "视频号", "微信群", "线下张贴", "其他")
METRICS = ("views", "clicks", "inquiries", "visits", "orders")


def initialize(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS work_publish(
        id TEXT PRIMARY KEY,
        tenant TEXT NOT NULL,
        work TEXT NOT NULL,
        version INTEGER NOT NULL,
        channel TEXT NOT NULL,
        published_at TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        views INTEGER,
        clicks INTEGER,
        inquiries INTEGER,
        visits INTEGER,
        orders INTEGER,
        updated TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS work_publish_lookup ON work_publish(tenant, work, published_at);
    """)


def _optional_int(value, label):
    if value is None or value == "":
        return None
    if type(value) is bool or not isinstance(value, int) or not 0 <= value <= 100_000_000:
        raise ValueError(f"{label}请填写 0 以上的整数，未知可留空。")
    return value


def _serialize(row):
    return {
        "id": row["id"],
        "work": row["work"],
        "version": row["version"],
        "channel": row["channel"],
        "publishedAt": row["published_at"],
        "note": row["note"],
        "views": row["views"],
        "clicks": row["clicks"],
        "inquiries": row["inquiries"],
        "visits": row["visits"],
        "orders": row["orders"],
        "updated": row["updated"],
    }


def register(app, services):
    with db() as c:
        initialize(c)

    @app.route("/api/works/<wid>/publishes", methods=["GET", "POST"])
    def work_publishes_route(wid):
        t = services["reqtenant"]()
        with db(True) as c:
            w = services["owner"](c, "work", wid, t)
            if services["request"].method == "POST":
                v = services["body"]()
                channel = services["string"](v.get("channel"), 24)
                if channel not in CHANNELS:
                    raise ValueError("请选择有效的发布渠道。")
                version = v.get("version", w["current"])
                if type(version) is not int or version < 1:
                    raise ValueError("作品版本无效。")
                note = services["string"](v.get("note"), 200)
                counts = {k: _optional_int(v.get(k), k) for k in METRICS}
                pid = ident()
                ts = now()
                c.execute(
                    """INSERT INTO work_publish(id,tenant,work,version,channel,published_at,note,views,clicks,inquiries,visits,orders,updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        pid, t, wid, version, channel, ts, note,
                        counts["views"], counts["clicks"], counts["inquiries"], counts["visits"], counts["orders"], ts,
                    ),
                )
            rows = c.execute(
                "SELECT * FROM work_publish WHERE tenant=? AND work=? ORDER BY published_at DESC, rowid DESC LIMIT 50",
                (t, wid),
            ).fetchall()
            return jsonify(work=wid, channels=list(CHANNELS), items=[_serialize(r) for r in rows])

    @app.post("/api/works/<wid>/publishes/<pid>/update")
    def work_publish_update(wid, pid):
        t = services["reqtenant"]()
        v = services["body"]()
        with db(True) as c:
            services["owner"](c, "work", wid, t)
            row = c.execute(
                "SELECT * FROM work_publish WHERE id=? AND work=? AND tenant=?", (pid, wid, t)
            ).fetchone()
            if not row:
                abort(404, description="找不到这条发布记录。")
            note = services["string"](v.get("note"), 200) if "note" in v else row["note"]
            counts = {
                k: (_optional_int(v.get(k), k) if k in v else row[k])
                for k in METRICS
            }
            ts = now()
            c.execute(
                """UPDATE work_publish SET note=?, views=?, clicks=?, inquiries=?, visits=?, orders=?, updated=?
                   WHERE id=? AND tenant=?""",
                (
                    note, counts["views"], counts["clicks"], counts["inquiries"],
                    counts["visits"], counts["orders"], ts, pid, t,
                ),
            )
            updated = c.execute("SELECT * FROM work_publish WHERE id=?", (pid,)).fetchone()
            return jsonify(item=_serialize(updated))
