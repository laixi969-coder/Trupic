"""Persistent conversations, scoped memory and ordered events over existing production jobs."""

import datetime as dt
import hashlib
import os

from flask import abort
from .operating_metrics import agent_metrics as metrics
from .store import beijing_today, db, dump, ident, now


def enabled(tenant):
    flag = os.getenv("TRUPIC_PERSONAL_AGENT", "1").lower()
    if flag in ("0", "false", "off"):
        return False
    default = "0" if os.getenv("TRUPIC_MODEL_STAGE") == "production" else "100"
    rollout = max(0, min(100, int(os.getenv("TRUPIC_AGENT_ROLLOUT", default))))
    return int(hashlib.sha256(tenant.encode()).hexdigest()[:8], 16) % 100 < rollout


def _ensure_column(c, table, name, definition):
    cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
    if name not in cols:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def initialize():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS agent_project(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, title TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversation(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, project TEXT,
            title TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS conversation_tenant ON conversation(tenant, archived, created);
        CREATE TABLE IF NOT EXISTS agent_message(seq INTEGER PRIMARY KEY, conversation TEXT NOT NULL,
            role TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created TEXT NOT NULL, request_key TEXT,
            UNIQUE(conversation,request_key));
        CREATE INDEX IF NOT EXISTS message_history ON agent_message(conversation,seq);
        CREATE TABLE IF NOT EXISTS knowledge_order(
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, conversation TEXT NOT NULL,
            request_key TEXT NOT NULL, message_seq INTEGER NOT NULL UNIQUE, spec TEXT NOT NULL,
            status TEXT NOT NULL, quote_id TEXT NOT NULL, tariff INTEGER NOT NULL,
            cost INTEGER NOT NULL, expires REAL NOT NULL, UNIQUE(tenant,request_key)
        );
        CREATE INDEX IF NOT EXISTS knowledge_running ON knowledge_order(tenant) WHERE status='running';
        CREATE TABLE IF NOT EXISTS business_todo(
            id TEXT PRIMARY KEY, tenant TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
            title TEXT NOT NULL, due TEXT NOT NULL, stage TEXT NOT NULL, contact TEXT NOT NULL,
            status TEXT NOT NULL, outcome TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL,
            UNIQUE(tenant, request_key)
        );
        CREATE INDEX IF NOT EXISTS business_todo_due ON business_todo(tenant, status, due);
        CREATE TABLE IF NOT EXISTS merchant_day(
            tenant TEXT NOT NULL, day TEXT NOT NULL, opened TEXT, source TEXT NOT NULL,
            focus_key TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(tenant,day)
        );
        CREATE INDEX IF NOT EXISTS merchant_day_date ON merchant_day(day,source,tenant);
        CREATE TABLE IF NOT EXISTS merchant_completion(
            tenant TEXT NOT NULL, action_key TEXT NOT NULL, day TEXT NOT NULL, completed TEXT NOT NULL,
            source TEXT NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT '', prior_status TEXT NOT NULL DEFAULT '',
            feedback TEXT NOT NULL DEFAULT '' CHECK(feedback IN ('','inquiry','visit','order','none','unknown')),
            PRIMARY KEY(tenant,action_key)
        );
        CREATE INDEX IF NOT EXISTS merchant_completion_date ON merchant_completion(day,source,tenant);
        CREATE INDEX IF NOT EXISTS merchant_completion_history ON merchant_completion(tenant,day DESC);
        CREATE INDEX IF NOT EXISTS agent_message_request ON agent_message(request_key) WHERE request_key IS NOT NULL;
        CREATE TABLE IF NOT EXISTS agent_consult_request(
            user_seq INTEGER PRIMARY KEY, assistant_seq INTEGER NOT NULL,
            tenant TEXT NOT NULL, conversation TEXT NOT NULL, input TEXT NOT NULL,
            result TEXT, created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_task(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, conversation TEXT NOT NULL,
            revision INTEGER NOT NULL, status TEXT NOT NULL, input TEXT NOT NULL, brief TEXT NOT NULL DEFAULT '{}',
            quote TEXT, quote_id TEXT, cost INTEGER, options TEXT NOT NULL DEFAULT '[]', locked TEXT,
            note TEXT NOT NULL DEFAULT '', run TEXT UNIQUE, approval_key TEXT, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS agent_task_conversation ON agent_task(conversation);
        CREATE TABLE IF NOT EXISTS agent_revision(task TEXT NOT NULL,revision INTEGER NOT NULL,
            status TEXT NOT NULL,input TEXT NOT NULL,brief TEXT NOT NULL,locked TEXT,quote_id TEXT,cost INTEGER,
            PRIMARY KEY(task,revision));
        CREATE TRIGGER IF NOT EXISTS agent_revision_snapshot AFTER UPDATE ON agent_task
        BEGIN
          INSERT INTO agent_revision(task,revision,status,input,brief,locked,quote_id,cost)
          VALUES(NEW.id,NEW.revision,NEW.status,NEW.input,NEW.brief,NEW.locked,NEW.quote_id,NEW.cost)
          ON CONFLICT(task,revision) DO UPDATE SET status=excluded.status,input=excluded.input,
            brief=excluded.brief,locked=excluded.locked,quote_id=excluded.quote_id,cost=excluded.cost;
        END;
        CREATE TABLE IF NOT EXISTS agent_event(seq INTEGER PRIMARY KEY, task TEXT NOT NULL, revision INTEGER NOT NULL,
            type TEXT NOT NULL, payload TEXT NOT NULL, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS agent_event_cursor ON agent_event(task,seq);
        CREATE TABLE IF NOT EXISTS agent_memory(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, project TEXT NOT NULL,
            name TEXT NOT NULL, value TEXT NOT NULL, kind TEXT NOT NULL, active INTEGER NOT NULL,
            version INTEGER NOT NULL, updated TEXT NOT NULL, UNIQUE(tenant,project,name));
        CREATE TABLE IF NOT EXISTS agent_memory_journal(
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            memory_id TEXT NOT NULL,
            action TEXT NOT NULL,
            before_json TEXT,
            after_json TEXT,
            reason TEXT NOT NULL DEFAULT '',
            undone INTEGER NOT NULL DEFAULT 0,
            created TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS agent_memory_journal_tenant ON agent_memory_journal(tenant, created);
        CREATE TABLE IF NOT EXISTS agent_context_summary(conversation TEXT PRIMARY KEY, tenant TEXT NOT NULL,
            up_to_seq INTEGER NOT NULL, summary TEXT NOT NULL, goals TEXT NOT NULL, decisions TEXT NOT NULL,
            pending TEXT NOT NULL, refs TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS agent_context_summary_tenant ON agent_context_summary(tenant);
        CREATE TABLE IF NOT EXISTS agent_option_lease(task TEXT PRIMARY KEY,revision INTEGER NOT NULL,token TEXT NOT NULL,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS agent_preferences(tenant TEXT PRIMARY KEY, weeks INTEGER NOT NULL, last_sent TEXT);
        CREATE TABLE IF NOT EXISTS agent_industry_product(
            tenant TEXT NOT NULL, industry TEXT NOT NULL, product TEXT NOT NULL,
            PRIMARY KEY(tenant, industry)
        );
        CREATE TABLE IF NOT EXISTS knowledge_asset(
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL DEFAULT '',
            industry TEXT NOT NULL,
            business_role TEXT NOT NULL DEFAULT 'all',
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            payload TEXT NOT NULL,
            evidence_type TEXT NOT NULL DEFAULT 'public_source',
            source_url TEXT NOT NULL DEFAULT '',
            risk_level TEXT NOT NULL DEFAULT 'L1',
            region TEXT NOT NULL DEFAULT '',
            review_status TEXT NOT NULL DEFAULT 'approved',
            version INTEGER NOT NULL DEFAULT 1,
            expires_at TEXT,
            updated TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS knowledge_asset_lookup ON knowledge_asset(review_status, industry, kind);
        CREATE TABLE IF NOT EXISTS content_plan(
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            title TEXT NOT NULL,
            days INTEGER NOT NULL,
            items TEXT NOT NULL,
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS content_plan_tenant ON content_plan(tenant, created);
        CREATE TABLE IF NOT EXISTS consult_usage(
            tenant TEXT NOT NULL,
            period_key TEXT NOT NULL,
            used_count INTEGER NOT NULL DEFAULT 0,
            quota_limit INTEGER NOT NULL,
            updated TEXT NOT NULL,
            PRIMARY KEY(tenant, period_key)
        );
        CREATE TABLE IF NOT EXISTS material_spec(
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            width_mm INTEGER NOT NULL,
            height_mm INTEGER NOT NULL,
            bleed_mm INTEGER NOT NULL DEFAULT 3,
            safe_zones TEXT NOT NULL,
            min_dpi INTEGER NOT NULL DEFAULT 100,
            viewing_distance TEXT NOT NULL DEFAULT 'far',
            notes TEXT NOT NULL DEFAULT '',
            credit_cost INTEGER NOT NULL DEFAULT 6,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS offline_material(
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            conversation TEXT,
            request_key TEXT,
            spec_kind TEXT NOT NULL,
            title TEXT NOT NULL,
            params TEXT NOT NULL,
            report TEXT NOT NULL,
            pdf_path TEXT NOT NULL,
            preview_path TEXT NOT NULL,
            guide_preview_path TEXT NOT NULL,
            cost INTEGER NOT NULL,
            status TEXT NOT NULL,
            created TEXT NOT NULL,
            UNIQUE(tenant, request_key)
        );
        CREATE INDEX IF NOT EXISTS offline_material_tenant ON offline_material(tenant, created);
        CREATE TABLE IF NOT EXISTS merchant_signal(
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            signal_type TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT '',
            meta TEXT NOT NULL DEFAULT '{}',
            created TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS merchant_signal_tenant ON merchant_signal(tenant, created);
        CREATE TRIGGER IF NOT EXISTS agent_job_event AFTER UPDATE OF state,stage ON job
        WHEN (OLD.state IS NOT NEW.state OR OLD.stage IS NOT NEW.stage)
          AND json_extract(NEW.spec,'$.plan.agentTask') IS NOT NULL
        BEGIN
          INSERT INTO agent_event(task,revision,type,payload,created)
          SELECT id,revision,'job',json_object('job',NEW.id,'state',NEW.state,'stage',NEW.stage,'error',NEW.error),
                 strftime('%Y-%m-%dT%H:%M:%fZ','now')
          FROM agent_task WHERE id=json_extract(NEW.spec,'$.plan.agentTask') AND tenant=NEW.tenant;
        END;
        """)
        # Completed turns already retain their result in the conversation. Do
        # not keep the temporary merchant profile and memory snapshot as well.
        c.execute("UPDATE agent_consult_request SET input='{}' WHERE result IS NOT NULL AND input!='{}'")
        for field in ("reason", "reason_ref", "reason_date", "source_industry"):
            _ensure_column(c, "business_todo", field, "TEXT NOT NULL DEFAULT ''")
        _ensure_column(c, "agent_memory", "status", "TEXT NOT NULL DEFAULT 'confirmed'")
        _ensure_column(c, "agent_memory", "source_message_id", "INTEGER")
        _ensure_column(c, "agent_memory", "expires_at", "TEXT")
        _ensure_column(c, "agent_memory", "hit_count", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(c, "agent_memory", "last_used", "TEXT")
        _ensure_column(c, "agent_memory", "origin", "TEXT NOT NULL DEFAULT 'manual'")
        _ensure_column(c, "agent_memory", "source_industry", "TEXT")
        _ensure_column(c, "agent_preferences", "daily_seen", "TEXT")
        _ensure_column(c, "agent_preferences", "daily_reminder", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(c, "agent_preferences", "reminder_time", "TEXT NOT NULL DEFAULT '08:30'")
        _ensure_column(c, "agent_preferences", "festival_reminder", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(c, "content_plan", "status", "TEXT NOT NULL DEFAULT 'ready'")
        from . import daily_assistant, print_material
        daily_assistant.seed_assets(c)
        print_material.seed_specs(c)


def message(c, conversation, role, kind, content, key=None):
    c.execute(
        "INSERT INTO agent_message(conversation,role,kind,content,created,request_key) VALUES(?,?,?,?,?,?)",
        (conversation, role, kind, dump(content), now(), key),
    )


def event(c, task, kind, payload):
    c.execute(
        "INSERT INTO agent_event(task,revision,type,payload,created) VALUES(?,?,?,?,?)",
        (task["id"], task["revision"], kind, dump(payload), now()),
    )


def check_revision(task, expected):
    if type(expected) is not int or task["revision"] != expected:
        abort(409, description="任务已更新，请查看当前版本。")


def new_conversation(c, tenant, project=None):
    cid = ident()
    c.execute(
        "INSERT INTO conversation(id,tenant,project,title,created) VALUES(?,?,?,?,?)",
        (cid, tenant, project, "新对话", now()),
    )
    return cid


def memory_rows(c, tenant, project, include_candidates=True):
    today = beijing_today().isoformat()
    rows = []
    for r in c.execute(
        """SELECT id,project,name,value,kind,active,version,updated,
                  COALESCE(status,'confirmed') AS status,source_message_id,expires_at,
                  COALESCE(hit_count,0) AS hit_count,last_used,
                  COALESCE(origin,'manual') AS origin,source_industry
           FROM agent_memory WHERE tenant=? AND project IN ('',?) ORDER BY rowid""",
        (tenant, project or ""),
    ):
        item = dict(r)
        if item["expires_at"] and item["expires_at"] < today and item["status"] == "confirmed":
            item["status"] = "expired"
            item["active"] = 0
        if not include_candidates and item["status"] != "confirmed":
            continue
        rows.append(item)
    return rows


def invalidate_summaries(c, tenant, project=None):
    """Purge cached conversation summaries when memory changes or is deleted (PRD §23)."""
    if project:
        c.execute(
            """DELETE FROM agent_context_summary WHERE tenant=? AND conversation IN
               (SELECT id FROM conversation WHERE tenant=? AND project=?)""",
            (tenant, tenant, project),
        )
    else:
        c.execute("DELETE FROM agent_context_summary WHERE tenant=?", (tenant,))


def project_for(c, tenant, pid):
    if (
        pid
        and not c.execute(
            "SELECT 1 FROM agent_project WHERE tenant=? AND id=?", (tenant, pid)
        ).fetchone()
    ):
        abort(404, description="找不到这个项目。")
    return pid or None


def run_status(c, task):
    if not task["run"] or task["status"] == "cancelled":
        return task["status"]
    jobs = c.execute(
        """SELECT j.state,j.stage FROM creative_run r,json_each(r.items) i JOIN job j
        ON j.id=json_extract(i.value,'$.job') WHERE r.id=? AND r.tenant=?""",
        (task["run"], task["tenant"]),
    ).fetchall()
    states = {j["state"] for j in jobs}
    if "running" in states:
        return (
            "reviewing"
            if all(
                "审核" in (j["stage"] or "") for j in jobs if j["state"] == "running"
            )
            else "running"
        )
    if "queued" in states:
        return "queued"
    return "delivered" if states == {"complete"} else "failed"


def preferences(c, tenant):
    row = c.execute(
        """SELECT weeks,last_sent,daily_reminder,reminder_time,festival_reminder,daily_seen
           FROM agent_preferences WHERE tenant=?""",
        (tenant,),
    ).fetchone()
    if not row:
        return dict(
            weeks=1,
            last_sent=None,
            dailyReminder=False,
            reminderTime="08:30",
            festivalReminder=True,
        )
    return dict(
        weeks=row["weeks"],
        last_sent=row["last_sent"],
        dailySeen=row["daily_seen"],
        dailyReminder=bool(row["daily_reminder"]),
        reminderTime=row["reminder_time"] or "08:30",
        festivalReminder=bool(row["festival_reminder"]),
    )
