"""One row per deliberate copy/save attempt. Never accept client-supplied text or URLs."""

import hashlib
import os
import re

from flask import abort, current_app, jsonify
from itsdangerous import BadSignature, URLSafeSerializer

from . import daily_assistant
from .store import db, now, surface


def _signer():
    return URLSafeSerializer(current_app.secret_key, salt="trupic-recommendation")


def recommendations(tenant, items):
    for item in items:
        if item.get("copyText"):
            digest = hashlib.sha256(item["copyText"].encode()).hexdigest()
            item["useToken"] = _signer().dumps([tenant, item["kind"], digest])
    return items


def usage_source(tenant):
    if tenant in os.getenv("TRUPIC_DEMO_WORKSPACES", "").split(","):
        return "demo"
    return os.getenv("TRUPIC_USAGE_MODE", "merchant")


def _target(c, tenant, data, action):
    if "batch" in data:
        batch, entry = data["batch"], data.get("entry")
        if (
            action != "save"
            or entry not in ("creation", "bundle")
            or not isinstance(batch, str)
        ):
            abort(400)
        table = "creative_run" if entry == "creation" else "product_bundle"
        members = c.execute(
            f"""
            SELECT j.work,j.version,j.state,h.work hidden FROM {table} b
            JOIN json_each(b.items) i LEFT JOIN job j ON j.id=json_extract(i.value,'$.job') AND j.tenant=b.tenant
            LEFT JOIN work_trash h ON h.work=j.work WHERE b.id=? AND b.tenant=?
            ORDER BY j.work,j.version""",
            (batch, tenant),
        ).fetchall()
        if not members or any(m["state"] != "complete" or m["hidden"] for m in members):
            abort(404)
        digest = hashlib.sha256(
            str([(m["work"], m["version"]) for m in members]).encode()
        ).hexdigest()
        return entry, "package", digest
    if token := data.get("token"):
        if not isinstance(token, str) or action != "copy":
            abort(400)
        try:
            owner, kind, digest = _signer().loads(token)
        except BadSignature:
            abort(404)
        if owner != tenant:
            abort(404)
        return "recommendation", kind, digest
    if "seq" in data:
        seq = data["seq"]
        if type(seq) is not int:
            abort(400)
        row = c.execute(
            """SELECT m.kind,json_extract(m.content,'$.card.mode') mode,
                      json_array_length(m.content,'$.card.nextReplies') replies
               FROM agent_message m JOIN conversation v ON v.id=m.conversation
               WHERE m.seq=? AND m.role='assistant' AND v.tenant=? AND v.archived=0""",
            (seq, tenant),
        ).fetchone()
        if not row or row["kind"] not in (
            "consult",
            "knowledge_card",
            "material_result",
        ):
            abort(404)
        kind = row["kind"]
        if kind == "consult" and action != "copy":
            abort(400)
        if data.get("part") == "follow":
            if kind != "consult" or not row["replies"]:
                abort(400)
            return "follow_reply", row["mode"], str(seq)
        return kind, row["mode"] or kind, str(seq)
    work, version = data.get("work"), data.get("version")
    if not isinstance(work, str) or type(version) is not int:
        abort(400)
    row = c.execute(
        """SELECT w.kind FROM work w JOIN version v ON w.id=v.work
           WHERE w.tenant=? AND w.id=? AND v.n=?
           AND NOT EXISTS(SELECT 1 FROM work_trash h WHERE h.work=w.id)""",
        (tenant, work, version),
    ).fetchone()
    if not row:
        abort(404)
    entry = data.get("entry", "work")
    if entry not in ("work", "task", "creation"):
        abort(400)
    if (
        entry == "task"
        and c.execute(
            """
        SELECT 1 FROM version v JOIN agent_event e ON e.task=json_extract(v.spec,'$.plan.agentTask')
        WHERE v.work=? AND v.n=? AND e.type='planning' AND json_extract(e.payload,'$.origin')='plan'
        """,
            (work, version),
        ).fetchone()
    ):
        entry = "plan"
    return entry, row["kind"], f"{work}:{version}"


def register(app, services):
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS content_use(
            tenant TEXT, attempt TEXT, surface TEXT, entry TEXT, kind TEXT, target TEXT,
            action TEXT, outcome TEXT, source TEXT, created TEXT, updated TEXT,
            PRIMARY KEY(tenant,attempt));
        CREATE INDEX IF NOT EXISTS use_time ON content_use(updated,tenant);
        """)

        if "business_role" not in {col[1] for col in c.execute("PRAGMA table_info(content_use)")}:
            c.execute("ALTER TABLE content_use ADD COLUMN business_role TEXT")

    @app.post("/api/agent/content-use")
    def record_use():
        tenant, data = services["reqtenant"](), services["body"]()
        if not isinstance(data, dict):
            abort(400)
        attempt, action, outcome = (
            data.get(k) for k in ("attempt", "action", "outcome")
        )
        if (
            not isinstance(attempt, str)
            or not re.fullmatch("[a-f0-9]{24,40}", attempt)
            or action not in ("copy", "save")
            or outcome
            not in ("click", "success", "failed", "cancelled", "denied", "unknown")
        ):
            abort(400)
        source = usage_source(tenant)
        if data.get("demo") is True:
            source = "demo"
        client = surface() or "unknown"
        if client == "unknown" or source not in ("demo", "merchant", "test"):
            source = "unknown"
        with db(True) as c:
            entry, kind, target = _target(c, tenant, data, action)
            key = (tenant, attempt)
            identity = (client, entry, kind, target, action, source)
            prior = c.execute(
                """SELECT surface,entry,kind,target,action,source,outcome
                                 FROM content_use WHERE tenant=? AND attempt=?""",
                key,
            ).fetchone()
            stamp = now()
            if prior:
                if tuple(prior[:6]) != identity:
                    abort(409)
                if prior["outcome"] != "click":
                    if outcome not in ("click", prior["outcome"]):
                        abort(409)
                    return jsonify(ok=True)
                c.execute(
                    "UPDATE content_use SET outcome=?,updated=? WHERE tenant=? AND attempt=?",
                    (outcome, stamp, *key),
                )
            else:
                # A result can arrive before the click over a slow connection.
                c.execute(
                    """INSERT INTO content_use
                    (tenant,attempt,surface,entry,kind,target,action,source,outcome,created,updated,business_role)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,(SELECT json_extract(profile,'$.businessRole') FROM merchant WHERE id=?))""",
                    (*key, *identity, outcome, stamp, stamp, tenant),
                )
            if outcome == "success" and source == "merchant":
                signal_kind = {
                    "knowledge_card": "knowledge",
                    "material_result": "material",
                }.get(kind, kind)
                daily_assistant.record_signal(
                    c, tenant, "copy" if action == "copy" else "download", signal_kind
                )
        return jsonify(ok=True)
