"""MemoraX-inspired 4-layer context & memory manager for Trupic V4 Personal Agent.

Implements PRD §23 + MemoraX Code principles:
1. Four clear memory boundaries:
   - Merchant long-term memory (facts, preferences, shared assets across chats)
   - Project memory (campaign-scoped facts & assets, isolated to one project)
   - Task memory (authoritative snapshot read directly from agent_task, never guessed)
   - Ephemeral conversation context (verified compaction summary + bounded recent turns)
2. Selective retrieval: bring back relevant confirmed memories instead of blindly dumping all.
3. Intent-based writeback & forget:
   - Explicit remember/forget commands act cleanly with semantic deduplication
   - Implicit durable store facts/preferences create 'candidate' entries (1-tap confirm)
   - Temporary promotional/event prices are NEVER auto-written as permanent store memory
4. Verified compaction: compacts long conversations into goals/decisions/pending/refs while
   preserving raw messages and invalidating summaries whenever memory is corrected/deleted.
"""

import datetime as dt
import json
import re

from . import shop_stories
from .agent_store import invalidate_summaries, memory_rows
from .store import dump, ident, now

# Compaction thresholds (character/turn budget)
COMPACT_MIN_MESSAGES = 12
COMPACT_MIN_CHARS = 1600
RECENT_WINDOW = 8
MAX_SELECTIVE_MEMORIES = 8
HISTORY_KINDS = ("text", "consult", "qa", "content_plan")


def message_history_text(kind, payload, limit=240):
    """Extract compact readable text from any conversational message kind."""
    if not isinstance(payload, dict):
        return ""
    if payload.get("privateStory") or (payload.get("card") or {}).get("storyKind") or (
        kind == "content_plan" and any(i.get("shopRef") for i in (payload.get("plan") or {}).get("items", []))
    ):
        return ""
    if kind == "text":
        return str(payload.get("text") or "").strip()[:limit]
    if kind == "qa":
        title = str(payload.get("title") or "").strip()
        text = str(payload.get("text") or "").strip()
        joined = f"{title}：{text}" if title and title not in text[: len(title) + 4] else (text or title)
        return joined[:limit]
    if kind == "consult":
        card = payload.get("card") or {}
        if not isinstance(card, dict):
            return ""
        parts = []
        head = str(card.get("headline") or card.get("title") or "").strip()
        if head:
            parts.append(head)
        if (card.get("practice") or {}).get("kind") == "drill":
            # A training scenario is neither an actual customer's concern nor a merchant commitment.
            return head[:limit]
        if card.get("sayDirectly"):
            parts.append(str(card["sayDirectly"]).strip())
        elif card.get("socialPost"):
            parts.append(str(card["socialPost"]).strip())
        elif card.get("highlight"):
            parts.append(str(card["highlight"]).strip())
        elif card.get("replies"):
            rep = card["replies"][0]
            if isinstance(rep, dict) and rep.get("text"):
                parts.append(str(rep["text"]).strip())
        if card.get("keyPoints"):
            pts = [str(p).strip() for p in card["keyPoints"][:3] if str(p).strip()]
            if pts:
                parts.append("要点：" + "；".join(pts))
        elif card.get("steps"):
            sts = [str(s).strip() for s in card["steps"][:3] if str(s).strip()]
            if sts:
                parts.append("步骤：" + "；".join(sts))
        return " ".join(parts).strip()[:limit]
    if kind == "content_plan":
        plan = payload.get("plan") or {}
        title = str(plan.get("title") or "内容计划").strip()
        items = [str(i.get("title") or "").strip() for i in (plan.get("items") or [])[:4] if isinstance(i, dict)]
        items = [i for i in items if i]
        return (f"{title}：" + "、".join(items) if items else title)[:limit]
    return ""

# Explicit memory commands
EXPLICIT_REMEMBER = re.compile(
    r"^(?:请|帮我|给我)?(?:记住|记一下|记下来|长期记住|保存记忆)[：:\s，,]*(.+)$",
    re.S,
)
EXPLICIT_FORGET = re.compile(
    r"^(?:请|帮我|给我)?(?:忘掉|忘记|不要记|别记|删除记忆|忘了吧)[：:\s，,]*(.+)$",
    re.S,
)

# Guard: temporary/promotional price signals must NEVER become permanent store facts
PROMO_PRICE_GUARD = re.compile(
    r"(?:今天|今日|明天|本周|这周|周末|限时|特价|活动价|秒杀|立减|满减|打折|促销|原价|现价|仅需|只要|\d+(?:\.\d+)?\s*(?:元|块|折))"
)

# Implicit durable signals: (regex, default_name, kind)
DURABLE_PATTERNS = (
    (
        re.compile(r"(?:我们店|本店|门店|店铺)?(?:地址|位置)(?:在|是)[：:\s]*([^，。！？\n]{3,40})"),
        "门店地址",
        "fact",
    ),
    (
        re.compile(r"(?:我们店|本店|店里)在([^，。！？\n]{3,36}(?:路|街|广场|商场|楼|号|店|旁|对面|附近|区|县|镇))"),
        "门店地址",
        "fact",
    ),
    (
        re.compile(r"(?:营业时间|出炉时间|开门时间)(?:是|为)?[：:\s]*([^，。！？\n]{3,40})"),
        "营业时间",
        "fact",
    ),
    (
        re.compile(r"(?:我们|店里|本店)?(?:招牌|主打)(?:菜|品|产品|饮品|服务)?(?:是|有)[：:\s]*([^，。！？\n]{2,36})"),
        "门店招牌",
        "fact",
    ),
    (
        re.compile(r"(?:以后|平时|每次)(?:文案|海报|视频|宣传|排版)?(?:都|尽量|不要|别)([^，。！？\n]{3,40})"),
        "创作偏好",
        "preference",
    ),
)

KEY_VALUE_SPLIT = re.compile(r"^([^：:，,=\s]{1,20})[：:=为是]\s*(.+)$")

# Sensitive credential / PII redaction before writing memory to SQLite
_SENSITIVE_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]+PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]+PRIVATE KEY-----"), "[已脱敏密钥]"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"), "[已脱敏密钥]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{16,}\b"), "Bearer [已脱敏]"),
    (
        re.compile(
            r"(?i)((?:支付密码|银行卡密码|登录密码|提现密码|密码|口令|密钥|验证码|PIN|api[_-]?key|access[_-]?token|secret)\s*[：:=为是]\s*)([^\s，,。；;]{3,64})"
        ),
        r"\1[已脱敏]",
    ),
    (
        re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"),
        "[已脱敏身份证号]",
    ),
    (
        re.compile(r"(?<!\d)(?:62\d{14,17}|4\d{15,18}|5[1-5]\d{14,17})(?!\d)"),
        "[已脱敏银行卡号]",
    ),
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def redact_sensitive(text):
    """Redact credentials, private keys, ID numbers, and bank cards before persistence.

    Preserves normal store phone numbers, prices, dates, and addresses.
    Returns (cleaned_text, redacted_count).
    """
    if not isinstance(text, str) or not text:
        return text or "", 0
    cleaned = text
    total = 0
    for pattern, repl in _SENSITIVE_PATTERNS:
        cleaned, count = pattern.subn(repl, cleaned)
        total += count
    return cleaned, total


def _snapshot(row):
    if not row:
        return None
    d = dict(row)
    return {
        "id": d["id"],
        "project": d.get("project", ""),
        "name": d["name"],
        "value": d["value"],
        "kind": d["kind"],
        "active": int(bool(d.get("active", 1))),
        "version": int(d.get("version", 1)),
        "status": d.get("status") or "confirmed",
        "source_message_id": d.get("source_message_id"),
        "source_industry": d.get("source_industry"),
        "expires_at": d.get("expires_at"),
        "origin": d.get("origin") or "manual",
    }


def record_journal(c, tenant, memory_id, action, before=None, after=None, reason=""):
    jid = ident()
    c.execute(
        """INSERT INTO agent_memory_journal(id,tenant,memory_id,action,before_json,after_json,reason,undone,created)
           VALUES(?,?,?,?,?,?,?,0,?)""",
        (
            jid,
            tenant,
            memory_id,
            action,
            dump(before) if before is not None else None,
            dump(after) if after is not None else None,
            (reason or "")[:200],
            now(),
        ),
    )
    return jid


def list_journal(c, tenant, limit=30):
    rows = c.execute(
        """SELECT id,memory_id,action,before_json,after_json,reason,undone,created
           FROM agent_memory_journal WHERE tenant=? ORDER BY rowid DESC LIMIT ?""",
        (tenant, max(1, min(limit, 100))),
    ).fetchall()
    out = []
    for r in rows:
        out.append(
            dict(
                id=r["id"],
                memoryId=r["memory_id"],
                action=r["action"],
                before=json.loads(r["before_json"]) if r["before_json"] else None,
                after=json.loads(r["after_json"]) if r["after_json"] else None,
                reason=r["reason"],
                undone=bool(r["undone"]),
                created=r["created"],
            )
        )
    return out


def _restore_row(c, tenant, snap):
    c.execute(
        """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status,source_message_id,expires_at,origin,source_industry)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             project=excluded.project,name=excluded.name,value=excluded.value,kind=excluded.kind,
             active=excluded.active,version=agent_memory.version+1,updated=excluded.updated,
             status=excluded.status,expires_at=excluded.expires_at,origin=excluded.origin,
             source_industry=excluded.source_industry""",
        (
            snap["id"],
            tenant,
            snap.get("project", ""),
            snap["name"],
            snap["value"],
            snap["kind"],
            int(bool(snap.get("active", 1))),
            int(snap.get("version", 1)),
            now(),
            snap.get("status", "confirmed"),
            snap.get("source_message_id"),
            snap.get("expires_at"),
            snap.get("origin", "manual"), snap.get("source_industry"),
        ),
    )


def undo_journal_entry(c, tenant, journal_id):
    row = c.execute(
        "SELECT * FROM agent_memory_journal WHERE id=? AND tenant=?",
        (journal_id, tenant),
    ).fetchone()
    if not row:
        raise KeyError("找不到这条记忆变更记录。")
    if row["undone"]:
        raise ValueError("这条变更已经撤销过了。")
    action = row["action"]
    before = json.loads(row["before_json"]) if row["before_json"] else None
    after = json.loads(row["after_json"]) if row["after_json"] else None

    if action == "create":
        c.execute("DELETE FROM agent_memory WHERE id=? AND tenant=?", (row["memory_id"], tenant))
    elif action in ("update", "confirm"):
        if before:
            _restore_row(c, tenant, before)
    elif action in ("delete", "dismiss", "consolidate_drop"):
        if before:
            # Remove any conflicting name in same scope before restoring
            c.execute(
                "DELETE FROM agent_memory WHERE tenant=? AND project=? AND name=? AND id!=?",
                (tenant, before.get("project", ""), before["name"], before["id"]),
            )
            _restore_row(c, tenant, before)
    elif action == "consolidate_merge":
        # before is {"kept": snap, "dropped": [snap, ...]}
        if isinstance(before, dict):
            kept = before.get("kept")
            dropped = before.get("dropped") or []
            if kept:
                _restore_row(c, tenant, kept)
            for dsnap in dropped:
                c.execute(
                    "DELETE FROM agent_memory WHERE tenant=? AND project=? AND name=? AND id!=?",
                    (tenant, dsnap.get("project", ""), dsnap["name"], dsnap["id"]),
                )
                _restore_row(c, tenant, dsnap)
    else:
        raise ValueError("不支持撤销此类型变更。")

    c.execute("UPDATE agent_memory_journal SET undone=1 WHERE id=?", (journal_id,))
    invalidate_summaries(c, tenant)
    return dict(ok=True, id=journal_id, action=action, restored=before or after)


def _is_grounded_merge(sources, merged_value):
    """Ensure a merged memory never invents numbers or facts absent from sources."""
    src_text = " ".join(s["value"] for s in sources)
    src_nums = set(_NUMBER_RE.findall(src_text))
    merged_nums = set(_NUMBER_RE.findall(merged_value or ""))
    if not merged_nums.issubset(src_nums):
        return False
    src_tokens = set()
    for s in sources:
        src_tokens |= _tokens(s["name"] + " " + s["value"])
    merged_tokens = _tokens(merged_value)
    if not merged_tokens:
        return False
    overlap = len(merged_tokens & src_tokens) / max(1, len(merged_tokens))
    return overlap >= 0.7


def consolidate_memories(c, tenant, project="", llm_propose=None):
    """Guarded memory tidy-up: merge duplicates/subsets, drop stale unconfirmed noise.

    Safety gates (always enforced):
    1. Never auto-drops user-authored (origin='manual') entries.
    2. Merged values must stay grounded in source tokens/numbers (no hallucinated facts).
    3. Blast-radius cap: touches at most min(4, max(1, total // 5)) items per pass.
    4. Every change is written to agent_memory_journal for 1-click undo.
    """
    rows = [
        r
        for r in memory_rows(c, tenant, project, include_candidates=True)
        if r["kind"] != "asset" and r["project"] == (project or "") and not shop_stories.is_habit(r["name"])
    ]
    if len(rows) < 2:
        return dict(merged=0, dropped=0, skipped=0, changes=[])

    max_changes = min(4, max(1, len(rows) // 5))
    by_id = {r["id"]: r for r in rows}
    proposals = []
    if callable(llm_propose):
        try:
            proposals = llm_propose(rows) or []
        except Exception:
            proposals = []

    if not proposals:
        # Deterministic duplicate & subset detection
        used = set()
        for i, a in enumerate(rows):
            if a["id"] in used or a["status"] == "expired":
                continue
            na = _normalize(a["value"])
            ta = _tokens(a["value"])
            for b in rows[i + 1 :]:
                if b["id"] in used or b["kind"] != a["kind"] or b["status"] == "expired":
                    continue
                nb = _normalize(b["value"])
                tb = _tokens(b["value"])
                if not na or not nb:
                    continue
                is_subset = na in nb or nb in na
                ba = {na[k : k + 2] for k in range(max(0, len(na) - 1))}
                bb = {nb[k : k + 2] for k in range(max(0, len(nb) - 1))}
                union = ba | bb
                inter = len(ba & bb)
                jaccard = (inter / len(union)) if union else 0.0
                min_len = min(len(ba), len(bb))
                containment = (inter / min_len) if min_len >= 3 else 0.0
                if is_subset or jaccard >= 0.75 or containment >= 0.75:
                    # Keep the richer / confirmed / manual / newer entry
                    def rank(item):
                        return (
                            item["status"] == "confirmed",
                            item.get("origin", "manual") == "manual",
                            len(item["value"]),
                            item["updated"],
                        )

                    keeper, loser = (a, b) if rank(a) >= rank(b) else (b, a)
                    proposals.append(
                        dict(
                            action="merge",
                            keepId=keeper["id"],
                            dropIds=[loser["id"]],
                            value=keeper["value"],
                            reason="合并重复或包含关系的记忆",
                        )
                    )
                    used.add(keeper["id"])
                    used.add(loser["id"])
                    break

    merged = 0
    dropped = 0
    skipped = 0
    changes = []
    touched = set()

    for p in proposals:
        if merged + dropped >= max_changes:
            skipped += 1
            continue
        act = p.get("action")
        if act == "drop":
            tid = p.get("id")
            item = by_id.get(tid)
            if not item or tid in touched:
                skipped += 1
                continue
            # Gate 1: NEVER auto-drop manual user-written memories
            if item.get("origin", "manual") == "manual" and item["status"] == "confirmed":
                skipped += 1
                continue
            snap = _snapshot(item)
            c.execute("DELETE FROM agent_memory WHERE id=? AND tenant=?", (tid, tenant))
            jid = record_journal(c, tenant, tid, "consolidate_drop", before=snap, after=None, reason=p.get("reason", "清理冗余候选记忆"))
            touched.add(tid)
            dropped += 1
            changes.append(dict(journalId=jid, action="consolidate_drop", id=tid, name=item["name"]))
        elif act == "merge":
            keep_id = p.get("keepId")
            drop_ids = [did for did in (p.get("dropIds") or []) if did != keep_id]
            keeper = by_id.get(keep_id)
            losers = [by_id[did] for did in drop_ids if did in by_id]
            if not keeper or not losers or keep_id in touched or any(d["id"] in touched for d in losers):
                skipped += 1
                continue
            merged_val, _ = redact_sensitive((p.get("value") or keeper["value"]).strip()[:240])
            # Gate 2: Grounding check
            if not _is_grounded_merge([keeper] + losers, merged_val):
                skipped += 1
                continue
            before_bundle = dict(kept=_snapshot(keeper), dropped=[_snapshot(l) for l in losers])
            c.execute(
                "UPDATE agent_memory SET value=?,version=version+1,updated=? WHERE id=? AND tenant=?",
                (merged_val, now(), keep_id, tenant),
            )
            for l in losers:
                c.execute("DELETE FROM agent_memory WHERE id=? AND tenant=?", (l["id"], tenant))
                touched.add(l["id"])
            touched.add(keep_id)
            after_snap = dict(before_bundle["kept"], value=merged_val, version=keeper["version"] + 1)
            jid = record_journal(
                c,
                tenant,
                keep_id,
                "consolidate_merge",
                before=before_bundle,
                after=after_snap,
                reason=p.get("reason", "合并重复记忆"),
            )
            merged += 1
            changes.append(
                dict(
                    journalId=jid,
                    action="consolidate_merge",
                    keepId=keep_id,
                    dropIds=[l["id"] for l in losers],
                    name=keeper["name"],
                    value=merged_val,
                )
            )

    if merged or dropped:
        invalidate_summaries(c, tenant, project or None)
    return dict(merged=merged, dropped=dropped, skipped=skipped, changes=changes)


def _tokens(text):
    if not text:
        return set()
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text.lower()).strip()
    out = set()
    for part in cleaned.split():
        if len(part) >= 2:
            out.add(part)
        cjk = "".join(ch for ch in part if "\u4e00" <= ch <= "\u9fff")
        for i in range(max(0, len(cjk) - 1)):
            out.add(cjk[i : i + 2])
    return out


def _normalize(text):
    return re.sub(r"[\s，。！？、：:,.!?]+", "", (text or "").strip().lower())


def select_memories(c, tenant, project, query_text="", limit=MAX_SELECTIVE_MEMORIES):
    """Select relevant confirmed, active, non-expired memories with project precedence."""
    rows = [
        r
        for r in memory_rows(c, tenant, project, include_candidates=False)
        if r["active"] and r["status"] == "confirmed" and not shop_stories.is_habit(r["name"])
    ]
    # Project entries override same-named global merchant entries
    scoped = {}
    for r in sorted(rows, key=lambda item: bool(item["project"])):
        scoped[r["name"]] = r
    candidates = list(scoped.values())
    if len(candidates) <= limit:
        selected = candidates
    else:
        q_tokens = _tokens(query_text)

        def score(item):
            s = 0.0
            if item["project"]:
                s += 3.0  # Current project memory has highest contextual salience
            if item["kind"] == "preference":
                s += 1.5  # User profile preferences stay sticky across turns
            elif item["kind"] == "asset":
                s += 1.0
            if q_tokens:
                m_tokens = _tokens(f"{item['name']} {item['value']}")
                overlap = len(q_tokens & m_tokens)
                s += overlap * 2.5
                if item["name"] in (query_text or ""):
                    s += 4.0
            s += min(item.get("hit_count", 0) * 0.1, 1.0)
            return s

        selected = sorted(candidates, key=score, reverse=True)[:limit]

    recalled = [
        dict(
            id=r["id"],
            name=r["name"],
            value=r["value"],
            kind=r["kind"],
            scope="project" if r["project"] else "merchant",
        )
        for r in selected
    ]
    return selected, recalled


def touch_memories(c, memory_ids):
    if not memory_ids:
        return
    ts = now()
    for mid in memory_ids:
        c.execute(
            "UPDATE agent_memory SET hit_count=COALESCE(hit_count,0)+1, last_used=? WHERE id=?",
            (ts, mid),
        )


def _infer_remember_entry(raw_body):
    body = raw_body.strip().rstrip("。！! ")
    if not body or len(body) > 240:
        return None
    if m := KEY_VALUE_SPLIT.match(body):
        name, value = m[1].strip()[:60], m[2].strip()[:240]
        kind = "preference" if re.search(r"风格|语气|偏好|不要|别用|喜欢|字要", body) else "fact"
        return name, value, kind
    for pattern, default_name, default_kind in DURABLE_PATTERNS:
        if m := pattern.search(body):
            return default_name, body[:240], default_kind
    kind = "preference" if re.search(r"以后|不要|别用|喜欢|风格|语气|字要|简约|实在", body) else "fact"
    name = "创作偏好" if kind == "preference" else "门店备注"
    return name, body[:240], kind


def handle_memory_command(c, tenant, project, text, source_seq=None):
    """Handle explicit '记住…' / '忘掉…' commands cleanly without starting paid tasks.

    Returns reply text if handled as a memory command, or None otherwise.
    """
    stripped = text.strip()
    if m := EXPLICIT_FORGET.match(stripped):
        target = m[1].strip().rstrip("。！! ")
        if not target:
            return "请告诉我希望忘掉哪条记忆的名称或关键词。"
        rows = memory_rows(c, tenant, project, include_candidates=True)
        norm_target = _normalize(target)
        matched = [
            r
            for r in rows
            if norm_target in _normalize(r["name"])
            or _normalize(r["name"]) in norm_target
            or norm_target in _normalize(r["value"])
        ]
        # Prefer exact/scoped match; delete only the most specific single target (MemoraX principle)
        if not matched:
            return f"当前记忆里没有找到关于「{target[:24]}」的条目，其他记忆保持不变。"
        matched.sort(
            key=lambda r: (
                _normalize(r["name"]) == norm_target,
                bool(r["project"]),
                r["status"] == "confirmed",
            ),
            reverse=True,
        )
        victim = matched[0]
        record_journal(c, tenant, victim["id"], "delete", before=_snapshot(victim), after=None, reason="对话指令忘掉")
        c.execute("DELETE FROM agent_memory WHERE id=? AND tenant=?", (victim["id"], tenant))
        invalidate_summaries(c, tenant, victim["project"] or None)
        return f"已忘掉记忆「{victim['name']}」（{victim['value']}），不影响其他店铺资料。"

    if m := EXPLICIT_REMEMBER.match(stripped):
        parsed = _infer_remember_entry(m[1])
        if not parsed:
            return "请再说具体一点，我好帮你准确记下来。"
        name, value, kind = parsed
        industry = shop_stories.source_industry(c, tenant, name)
        value, redacted = redact_sensitive(value)
        if name == shop_stories.NAME:
            name = shop_stories.manual_name(c, tenant, industry, value) if not project else shop_stories.memory_name({"industry": industry})
            if not name:
                return "已经有这条特色了。可以在「排几天」里单独纠正或重新启用。"
        scope_project = project or ""
        if not scope_project and kind == "fact" and PROMO_PRICE_GUARD.search(value):
            return (
                f"「{value}」看起来像单次活动或临时价格，为避免以后做海报用错旧价格，"
                "我没有把它写入永久店铺记忆。如需在当前活动复用，请先关联项目或直接在「助理记忆」里设有效期。"
            )
        existing = c.execute(
            "SELECT * FROM agent_memory WHERE tenant=? AND project=? AND name=?",
            (tenant, scope_project, name),
        ).fetchone()
        redact_note = "（已自动脱敏敏感信息）" if redacted else ""
        if existing:
            if _normalize(existing["value"]) == _normalize(value) and existing["active"] and (existing["status"] or "confirmed") == "confirmed":
                return f"这条记忆已经在册了：「{name} · {existing['value']}」。"
            before = _snapshot(existing)
            c.execute(
                """UPDATE agent_memory SET value=?,kind=?,active=1,status='confirmed',origin='manual',
                   source_message_id=COALESCE(?,source_message_id),source_industry=?,version=version+1,updated=?
                   WHERE id=?""",
                (value, kind, source_seq, industry, now(), existing["id"]),
            )
            after = dict(before, value=value, kind=kind, active=1, status="confirmed", origin="manual", source_industry=industry, version=before["version"] + 1)
            record_journal(c, tenant, existing["id"], "update", before=before, after=after, reason="对话指令更新")
            invalidate_summaries(c, tenant, scope_project or None)
            return f"已更新记忆「{name}」为：{value}{redact_note}。以后创作会自动参考。"
        mid = ident()
        c.execute(
            """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status,source_message_id,origin,source_industry)
               VALUES(?,?,?,?,?,?,1,1,?,'confirmed',?,'manual',?)""",
            (mid, tenant, scope_project, name, value, kind, now(), source_seq, industry),
        )
        record_journal(
            c,
            tenant,
            mid,
            "create",
            before=None,
            after=dict(id=mid, project=scope_project, name=name, value=value, kind=kind, active=1, version=1, status="confirmed", origin="manual", source_industry=industry),
            reason="对话指令记住",
        )
        invalidate_summaries(c, tenant, scope_project or None)
        scope_label = "当前项目" if scope_project else "店铺长期"
        return f"已记入{scope_label}记忆：「{name} · {value}」{redact_note}。随时可以在右上角「记忆」里修改或删除。"

    return None


def propose_candidates(c, tenant, project, text, source_seq=None):
    """Detect durable store facts or preferences from normal conversation and record as candidates.

    Strictly follows PRD §23 & MemoraX Code:
    - Never auto-saves promotional/activity prices into permanent store facts
    - Semantic dedupe: skips if identical or already tracked
    - Stored as status='candidate', active=0 until merchant confirms with 1 tap
    """
    if not text or len(text.strip()) < 6 or shop_stories.NO_SAVE.search(text):
        return []
    existing = memory_rows(c, tenant, project, include_candidates=True)
    by_name = {(r["project"], r["name"]): r for r in existing}
    norm_values = {_normalize(r["value"]) for r in existing}
    created = []
    scope_project = ""  # Durable store profile/preferences default to merchant scope

    for pattern, name, kind in DURABLE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        raw = match.group(0).strip().rstrip("，,。.!！ ")
        extracted = match.group(1).strip().rstrip("，,。.!！ ")
        val = extracted if kind == "fact" and len(extracted) >= 3 else raw
        val, _ = redact_sensitive(val)
        if not val or len(val) > 120:
            continue
        # Guard: temporary prices / promos never become permanent store facts
        if kind == "fact" and PROMO_PRICE_GUARD.search(raw):
            continue
        if _normalize(val) in norm_values:
            continue
        if (scope_project, name) in by_name:
            continue
        mid = ident()
        c.execute(
            """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status,source_message_id,origin)
               VALUES(?,?,?,?,?,?,0,1,?,'candidate',?,'candidate')""",
            (mid, tenant, scope_project, name, val, kind, now(), source_seq),
        )
        created.append(dict(id=mid, name=name, value=val, kind=kind, version=1))
        norm_values.add(_normalize(val))
        by_name[(scope_project, name)] = dict(id=mid, name=name, value=val)
    return created


def propose_explicit_candidate(c, tenant, project, name, value, kind="preference", source_seq=None, refine=None):
    """Record a single structured candidate memory (status='candidate', active=0) for 1-tap confirmation."""
    clean_name = (name or "").strip()[:60]
    clean_val, _ = redact_sensitive((value or "").strip()[:200])
    if not clean_name or not clean_val or kind not in ("fact", "preference"):
        return None
    if kind == "fact" and PROMO_PRICE_GUARD.search(clean_val):
        return None
    if refine and shop_stories.is_habit(clean_name):
        saved = c.execute("""UPDATE agent_memory SET value=?,source_message_id=?,version=version+1,updated=?
                             WHERE tenant=? AND id=? AND version=? AND status='candidate' AND active=0""",
                          (clean_val, source_seq, now(), tenant, refine["id"], refine["version"]))
        if saved.rowcount:
            return dict(id=refine["id"], name=clean_name, value=clean_val, kind=kind, version=refine["version"]+1)
        return None
    existing = memory_rows(c, tenant, project, include_candidates=True)
    scope_project = ""
    industry = None
    if shop_stories.is_habit(clean_name):
        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
        industry = profile.get("industry", "")
        if project or not industry or not shop_stories.candidate_allowed(c, tenant, clean_name, clean_val):
            return None
        clean_name = shop_stories.next_name(existing, profile, clean_name, clean_val)
        if not clean_name or len(clean_name) > 60:
            return None
    if any(r["project"] == scope_project and r["name"] == clean_name for r in existing):
        return None
    if not shop_stories.is_habit(clean_name) and any(_normalize(r["value"]) == _normalize(clean_val) for r in existing):
        return None
    mid = ident()
    c.execute(
        """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status,source_message_id,origin,source_industry)
           VALUES(?,?,?,?,?,?,0,1,?,'candidate',?,'candidate',?)""",
        (mid, tenant, scope_project, clean_name, clean_val, kind, now(), source_seq, industry),
    )
    return dict(id=mid, name=clean_name, value=clean_val, kind=kind, version=1)


def compact_conversation(c, tenant, cid, up_to_seq=None):
    """Build or refresh a verified compaction summary when history exceeds budget (PRD §23).

    Authoritative task decisions are always read directly from agent_task, never guessed.
    Raw messages remain untouched in agent_message.
    """
    params = [cid]
    clause = ""
    if up_to_seq is not None:
        clause = " AND seq < ?"
        params.append(up_to_seq)
    rows = c.execute(
        f"SELECT seq,role,kind,content FROM agent_message WHERE conversation=?{clause} ORDER BY seq",
        params,
    ).fetchall()
    text_rows = [r for r in rows if r["kind"] in HISTORY_KINDS]
    total_chars = sum(
        len(message_history_text(r["kind"], json.loads(r["content"]), limit=400))
        for r in text_rows
    )
    if len(text_rows) <= COMPACT_MIN_MESSAGES and total_chars <= COMPACT_MIN_CHARS:
        return None

    older = text_rows[:-RECENT_WINDOW] if len(text_rows) > RECENT_WINDOW else text_rows
    if not older:
        return None
    cutoff_seq = older[-1]["seq"]

    existing = c.execute(
        "SELECT * FROM agent_context_summary WHERE conversation=? AND tenant=?",
        (cid, tenant),
    ).fetchone()
    if existing and existing["up_to_seq"] >= cutoff_seq:
        return dict(
            upToSeq=existing["up_to_seq"],
            summary=existing["summary"],
            goals=json.loads(existing["goals"]),
            decisions=json.loads(existing["decisions"]),
            pending=json.loads(existing["pending"]),
            refs=json.loads(existing["refs"]),
            updated=existing["updated"],
        )

    # Extract distinct user goals from older turns (deduped, ignoring trivial greetings)
    greetings = {"你好", "您好", "在吗", "好的", "谢谢", "嗯", "ok"}
    goals = []
    seen_goals = set()
    refs = []
    for r in older:
        payload = json.loads(r["content"])
        if r["role"] == "user":
            txt = "" if payload.get("privateStory") else payload.get("text", "").strip()
            norm = _normalize(txt)
            if txt and norm not in greetings and norm not in seen_goals:
                seen_goals.add(norm)
                goals.append(txt[:80])
            if payload.get("asset") and payload["asset"] not in refs:
                refs.append("asset:" + payload["asset"])

    # Read authoritative decisions & pending items directly from agent_task (DB truth)
    decisions = []
    pending = []
    for t in c.execute(
        "SELECT id,status,input,locked,cost,quote_id FROM agent_task WHERE conversation=? AND tenant=? ORDER BY rowid",
        (cid, tenant),
    ):
        inp = json.loads(t["input"])
        locked = json.loads(t["locked"]) if t["locked"] else None
        if inp.get("workRef"):
            wref = f"work:{inp['workRef']['id']}@v{inp['workRef']['version']}"
            if wref not in refs:
                refs.append(wref)
        if locked:
            title = locked.get("title") or locked.get("body", "")[:30]
            decisions.append(f"{inp.get('kind','poster')}({inp.get('ratio','')})定稿：{title}")
        if t["status"] in ("waiting_input", "waiting_copy", "waiting_script", "quoted"):
            pending.append(f"任务 {t['id'][:6]}：{t['status']}（{inp.get('brief','')[:36]}）")

    parts = []
    if goals:
        parts.append("历史目标：" + "；".join(goals[-4:]))
    if decisions:
        parts.append("已确认决定：" + "；".join(decisions[-3:]))
    if pending:
        parts.append("待办事项：" + "；".join(pending[-3:]))
    summary_text = "\n".join(parts)[:500] or f"已完成 {len(older)} 轮前期沟通。"

    ts = now()
    c.execute(
        """INSERT INTO agent_context_summary(conversation,tenant,up_to_seq,summary,goals,decisions,pending,refs,updated)
           VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(conversation) DO UPDATE SET up_to_seq=excluded.up_to_seq,summary=excluded.summary,
             goals=excluded.goals,decisions=excluded.decisions,pending=excluded.pending,
             refs=excluded.refs,updated=excluded.updated""",
        (
            cid,
            tenant,
            cutoff_seq,
            summary_text,
            dump(goals[-6:]),
            dump(decisions[-6:]),
            dump(pending[-6:]),
            dump(refs[-8:]),
            ts,
        ),
    )
    return dict(
        upToSeq=cutoff_seq,
        summary=summary_text,
        goals=goals[-6:],
        decisions=decisions[-6:],
        pending=pending[-6:],
        refs=refs[-8:],
        updated=ts,
    )


def build_context_packet(c, tenant, conv, question="", up_to_seq=None, write_summary=False):
    """Assemble the 4-layer bounded context packet for dialogue or inspection."""
    profile = json.loads(
        c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0]
    )
    selected, recalled = select_memories(c, tenant, conv["project"], question)
    merchant_mem = [f"{r['name']}：{r['value']}" for r in selected if not r["project"] and r["kind"] != "asset"]
    project_mem = [f"{r['name']}：{r['value']}" for r in selected if r["project"] and r["kind"] != "asset"]

    task = c.execute(
        "SELECT id,revision,input,locked,brief,status,cost,quote_id FROM agent_task WHERE conversation=? AND tenant=? ORDER BY rowid DESC LIMIT 1",
        (conv["id"], tenant),
    ).fetchone()
    task_snapshot = None
    if task:
        inp = json.loads(task["input"])
        task_snapshot = dict(
            id=task["id"],
            revision=task["revision"],
            status=task["status"],
            kind=inp.get("kind"),
            ratio=inp.get("ratio"),
            brief=inp.get("brief", "")[:200],
            cost=task["cost"],
            locked=json.loads(task["locked"]) if task["locked"] else None,
        )

    compacted = None
    if write_summary:
        compacted = compact_conversation(c, tenant, conv["id"], up_to_seq)
    else:
        row = c.execute(
            "SELECT * FROM agent_context_summary WHERE conversation=? AND tenant=?",
            (conv["id"], tenant),
        ).fetchone()
        if row:
            compacted = dict(
                upToSeq=row["up_to_seq"],
                summary=row["summary"],
                goals=json.loads(row["goals"]),
                decisions=json.loads(row["decisions"]),
                pending=json.loads(row["pending"]),
                refs=json.loads(row["refs"]),
                updated=row["updated"],
            )

    params = [conv["id"]]
    clause = ""
    if up_to_seq is not None:
        clause = " AND seq < ?"
        params.append(up_to_seq)
    placeholders = ",".join("?" for _ in HISTORY_KINDS)
    recent_rows = c.execute(
        f"""SELECT role,kind,content FROM agent_message WHERE conversation=?{clause}
            AND kind IN ({placeholders}) ORDER BY seq DESC LIMIT ?""",
        params + list(HISTORY_KINDS) + [RECENT_WINDOW],
    ).fetchall()
    recent = []
    for r in reversed(recent_rows):
        txt = message_history_text(r["kind"], json.loads(r["content"]), limit=260)
        if txt:
            recent.append(dict(role=r["role"], kind=r["kind"], text=txt))

    return dict(
        layers=dict(
            merchant=dict(profile=profile, memories=merchant_mem),
            project=dict(id=conv["project"], memories=project_mem),
            task=task_snapshot,
            ephemeral=dict(compacted=compacted, recent=recent),
        ),
        recalled=recalled,
    )
