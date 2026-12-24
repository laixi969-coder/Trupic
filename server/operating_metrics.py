"""Pure calculations shared by the operating reports and core business services."""

import datetime as dt
import json
import os
from decimal import Decimal, InvalidOperation
from itertools import groupby


def copy_repetition(c, period):
    """Count extra copies of a final text within one shop and output kind.

    Read visible versions, not attempts or merchant inputs. A coordinated poster
    and video can intentionally share copy. Keep those populations separate.
    Only aggregate counts are returned to the reporting client.
    """
    from .campaign import published_text
    stats = {kind: dict(kind=kind, merchants=0, works=0, repeats=0, rate=None)
             for kind in ("copy", "poster", "video")}
    if os.getenv("TRUPIC_USAGE_MODE", "merchant") != "merchant":
        return list(stats.values())
    demo = set(os.getenv("TRUPIC_DEMO_WORKSPACES", "").split(","))
    rows = c.execute("""
        SELECT w.tenant,w.kind,
               CASE WHEN json_type(v.spec,'$.plan.moment') IS NULL THEN json_extract(v.copy,'$.title') END title,
               json_extract(v.copy,'$.body') body,json_extract(v.copy,'$.cta') cta,
               json_extract(v.copy,'$.offer') offer,json_extract(v.copy,'$.terms') terms
        FROM work w JOIN version v ON v.work=w.id AND v.n=w.current
        WHERE w.kind IN ('copy','poster','video') AND v.created>=:s AND v.created<:e
          AND NOT EXISTS (SELECT 1 FROM work_trash t WHERE t.work=w.id)
        ORDER BY w.tenant,w.kind""", period)
    for (tenant, kind), versions in groupby(rows, key=lambda row: (row["tenant"], row["kind"])):
        if tenant in demo:
            continue
        unique = set()
        total = 0
        for row in versions:
            # Compare the words on the deliverable. Keep punctuation, decimals
            # and eligibility conditions, but ignore line wraps and layout gaps.
            fields = {k: row[k] for k in ("title", "body", "cta", "offer", "terms") if isinstance(row[k], str)}
            text = "".join(published_text(fields).split())
            if not text:
                continue
            unique.add(text)
            total += 1
        if total >= 2:
            stats[kind]["merchants"] += 1
            stats[kind]["works"] += total
            stats[kind]["repeats"] += total - len(unique)
    for item in stats.values():
        if item["works"]:
            item["rate"] = item["repeats"] / item["works"]
    return list(stats.values())


def agent_metrics(c):
    counts = dict(
        c.execute("""
        WITH task_states AS (
          SELECT t.id,CASE
            WHEN t.run IS NULL OR t.status='cancelled' THEN t.status
            WHEN SUM(j.state='running')>0 THEN
              CASE WHEN SUM(j.state='running' AND COALESCE(j.stage,'') NOT LIKE '%审核%')>0 THEN 'running' ELSE 'reviewing' END
            WHEN SUM(j.state='queued')>0 THEN 'queued'
            WHEN COUNT(j.id)>0 AND SUM(j.state='complete')=COUNT(j.id) THEN 'delivered'
            ELSE 'failed' END AS state
          FROM agent_task t LEFT JOIN creative_run r ON r.id=t.run
          LEFT JOIN json_each(r.items) i ON TRUE LEFT JOIN job j ON j.id=json_extract(i.value,'$.job')
          GROUP BY t.id)
        SELECT state,COUNT(*) FROM task_states GROUP BY state""")
    )
    mem = dict(
        c.execute(
            "SELECT COALESCE(status,'confirmed'), COUNT(*) FROM agent_memory GROUP BY COALESCE(status,'confirmed')"
        )
    )
    compacted = c.execute("SELECT COUNT(*) FROM agent_context_summary").fetchone()[0]
    return dict(
        conversations=c.execute(
            "SELECT COUNT(*) FROM conversation WHERE archived=0"
        ).fetchone()[0],
        tasks=sum(counts.values()),
        states=counts,
        memories=dict(confirmed=mem.get("confirmed", 0), candidate=mem.get("candidate", 0)),
        compactedConversations=compacted,
    )


def review_breakdown(rows):
    """One rejection per sector and version. Only fixed categories leave the core."""
    reasons = {}
    styles = {}
    seen = set()
    pairs = set()
    categories = ["活动信息不对", "商品看不清", "口播不自然", "卖点没讲清", "不像我们店的口吻"]
    for row in sorted(rows, key=lambda r: (r["submitted"] or "", r["sequence"])):
        if not row["submitted"] or "brief" not in row.keys():
            continue
        result = json.loads(row["result"])
        if result.get("factChanges") or result["firstDraftEvidence"] == "changed_facts":
            continue
        sector = json.loads(row["brief"])["sector"]
        comparison = result.get("endingComparison") or {}
        controlled = comparison.get("eligible") and row["work"] not in pairs
        if controlled:
            pairs.add(row["work"])
        for slot, rating in result.get("ratings", {}).items():
            version = result["versions"][slot]
            key = sector, row["work"], version["version"]
            if key not in seen and not rating["publish"]:
                reason = next((r for r in categories if r in rating["reason"]), "其他")
                group = reasons.setdefault((sector, reason), dict(sector=sector, reason=reason, count=0))
                group["count"] += 1
            seen.add(key)
            if not controlled:
                continue
            style = comparison["styles"][slot]
            group = styles.setdefault((sector, style), dict(sector=sector, style=style, count=0,
                accepted=0, minutes=0, timed=0, credits=0))
            group["count"] += 1
            group["accepted"] += int(rating["publish"])
            group["credits"] += version["credits"]
            if rating.get("editMinutes") is not None:
                group["minutes"] += rating["editMinutes"]
                group["timed"] += 1
    return dict(rejections=list(reasons.values()), endingStyles=list(styles.values()), pairedWorks=len(pairs))


def blind_summary(rows):
    selected = {}
    answered = excluded = 0
    # Latest-first list view is ordered in SQL for display. Analytics uses actual first response.
    for row in sorted(
        (r for r in rows if r["submitted"]),
        key=lambda r: (r["submitted"], r["sequence"]),
    ):
        result = json.loads(row["result"])
        answered += 1
        if result["firstDraftEvidence"] == "no_first_draft":
            continue
        if result["firstDraftEvidence"] == "changed_facts":
            excluded += 1
            continue
        prior = selected.get(row["work"])
        if (
            not prior
            or prior["firstDraftEvidence"] == "retrospective"
            and result["firstDraftEvidence"] == "at_first_delivery"
        ):
            selected[row["work"]] = result
    accepted = sum(r["firstDraftPublish"] for r in selected.values())
    return {
        **review_breakdown(rows),
        "issued": len(rows),
        "answered": answered,
        "firstDraftResponses": len(selected),
        "firstDraftPublish": accepted,
        "firstDraftRate": accepted / len(selected) if selected else None,
        "responseRate": answered / len(rows) if rows else None,
        "excludedFactChanged": excluded,
        "retrospectiveFirstDrafts": sum(
            r["firstDraftEvidence"] == "retrospective" for r in selected.values()
        ),
    }


# A platform whose latest calls for one capability all failed rests for this long.
BREAKER_FAILURES = int(os.getenv("TRUPIC_BREAKER_FAILURES") or 3)
BREAKER_SECONDS = int(os.getenv("TRUPIC_BREAKER_SECONDS") or 120)


def tripped(c, kind, platform):
    """True while the platform's most recent calls all failed inside the cooldown.

    Rows older than the cooldown no longer count, so the platform is tried again
    after it rests; one success resets the count.
    """
    if not BREAKER_FAILURES or not BREAKER_SECONDS or not platform or platform == "local-rules":
        return False
    rows = c.execute(
        "SELECT ok,created FROM model_call WHERE kind=? AND platform=? ORDER BY id DESC LIMIT ?",
        (kind, platform, BREAKER_FAILURES),
    ).fetchall()
    if len(rows) < BREAKER_FAILURES or any(r["ok"] for r in rows) or not rows[0]["created"]:
        return False
    try:
        last = dt.datetime.fromisoformat(rows[0]["created"].replace(" ", "T") + "+00:00")
    except ValueError:
        return False
    return (dt.datetime.now(dt.UTC) - last).total_seconds() < BREAKER_SECONDS


SCALE = 1_000_000


def units(value):
    try:
        amount = Decimal(str(value))
        if (
            not amount.is_finite()
            or not 0 <= amount <= 1_000_000_000
            or amount != amount.quantize(Decimal(".000001"))
        ):
            raise ValueError
        return int(amount * SCALE)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("金额须为非负数，最多六位小数。")


def budget():
    limit = os.getenv("TRUPIC_DAILY_BUDGET_CNY", "").strip()
    return units(limit) if limit else None
