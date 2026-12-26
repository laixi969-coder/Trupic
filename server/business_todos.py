"""Merchant-confirmed commitments. Business dates are local to UTC+8, never device UTC."""

import datetime as dt
import hashlib
import json
import re

from flask import abort

from . import shop_stories
from .store import beijing_today, dump, ident, now

SKILL = "business_daily_todos"
STAGES = [
    "到期承诺",
    "售后服务",
    "咨询邀约",
    "报价成交",
    "首次使用",
    "二次购买",
    "内容获客",
    "空档补位",
    "经营复盘",
]
CONTACTS = ["待确认", "同意联系", "拒绝联系"]
STATUSES = ["待处理", "等回复", "已完成", "已结束"]


def current_time():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(second=0, microsecond=0)


def suggested_due(text, moment):
    """Resolve explicit dates for editing. Leave uncertain dates empty for confirmation."""
    day = moment.date()
    if m := re.search(r"(?:(\d{4})[-年])?(\d{1,2})[-月](\d{1,2})(?:日|号)?", text):
        try:
            day = dt.date(int(m[1] or day.year), int(m[2]), int(m[3]))
        except ValueError:
            return ""
    elif m := re.search(r"(下|本|这)?(?:周|星期|礼拜)([一二三四五六日天])", text):
        weekday = min(6, "一二三四五六日天".index(m[2]))
        delta = weekday - day.weekday()
        day += dt.timedelta(days=delta + (7 if m[1] == "下" or (delta < 0 and not m[1]) else 0))
    elif "后天" in text:
        day += dt.timedelta(days=2)
    elif re.search("明天|明早|明晚|明日", text):
        day += dt.timedelta(days=1)
    elif m := re.search(r"(\d{1,3})天后", text):
        day += dt.timedelta(days=int(m[1]))
    elif re.search(r"下个?月|下周|过几天|月底|改天|周末", text):
        return ""
    hours = "一二三四五六七八九十"
    text = re.sub(
        r"(十二|十一|[一二三四五六七八九十])(?=点)",
        lambda m: str({"十一": 11, "十二": 12}.get(m[1], hours.find(m[1]) + 1)),
        text,
    )
    if m := re.search(r"(?<!\d)(\d{1,2})(?:[:：点时])(\d{1,2}|半)?", text):
        hour, minute = int(m[1]), 30 if m[2] == "半" else int(m[2] or 0)
        if hour < 12 and re.search("下午|晚上|傍晚|明晚|今晚", text):
            hour += 12
        if hour > 23 or minute > 59:
            return ""
        return f"{day}T{hour:02}:{minute:02}"
    if re.search("下午|傍晚|中午|晚上|明晚|今晚", text):
        return ""
    return f"{day}T{moment:%H:%M}" if day == moment.date() else f"{day}T09:00"


def drafts(query, stage, title=""):
    moment = current_time()
    if title:
        return [{"title": title, "stage": stage, "due": suggested_due(query, moment)}]
    if not re.search(r"提醒我|帮我记|加.+待办|待办[：:]|补货|回访|给.+报价|再联系|发报价", query):
        return []
    parts = re.split(r"[；;。\n]|[，,](?=[^，,。]{0,10}(?:明天|下个?月|今天|周[一二三四五六日]|后天))", query)
    return [
        {"title": p[:100], "stage": "售后服务" if "售后" in p else stage, "due": suggested_due(p, moment)}
        for p in (s.strip(" ，,") for s in parts)
        if p
    ][:8]


def board(c, tenant, *, summary=False, moment=None):
    moment = moment or current_time()
    clock = moment.strftime("%Y-%m-%dT%H:%M")
    day = clock[:10]
    # Don't put customer notes in home recommendations, conversation snapshots or model history.
    items = [
        dict(r)
        for r in c.execute(
            """
        SELECT id,title,due,stage,contact,status,outcome,reason,reason_ref,revision FROM business_todo
        WHERE tenant=? AND status IN ('待处理','等回复') AND contact!='拒绝联系'
        ORDER BY CASE WHEN due<=? THEN 0 WHEN substr(due,1,10)=? THEN 1 ELSE 2 END,
          CASE WHEN substr(due,1,10)>? THEN due ELSE '' END,
          CASE WHEN stage IN ('到期承诺','售后服务') THEN 0 WHEN status='等回复' THEN 2 ELSE 1 END,
          due,updated,id""",
            (tenant, clock, day, day),
        )
    ]
    if summary:
        for item in items:
            item.pop("reason")
            item.pop("reason_ref")
    today = [r for r in items if r["due"][:10] <= day]
    data = {
        "workspace": tenant,
        "clock": clock,
        "dueCount": sum(r["due"] <= clock for r in today),
        "todayCount": len(today),
        "top": today[:3],
        "nextDue": next((r["due"] for r in items if r["due"] > clock), ""),
    }
    if not summary:
        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
        options = [dict(ref=n.ref, label=n.choice.action) for n in shop_stories.portfolio(c, tenant, profile)
                   if n.kind == "做法"]
        data.update(habitOptions=options, habitRef=options[0]["ref"] if options else "")
        recent = [
            dict(r)
            for r in c.execute(
                """
            SELECT id,title,due,stage,contact,status,outcome,reason,reason_ref,revision FROM business_todo
            WHERE tenant=? AND status IN ('已完成','已结束') ORDER BY updated DESC,rowid DESC LIMIT 30""",
                (tenant,),
            )
        ]
        data.update(items=items, recent=recent, stages=STAGES, contacts=CONTACTS, statuses=STATUSES)
    return data


def save(c, tenant, data, *, timestamp=None):
    from .merchant_day import todo_transition

    timestamp = timestamp or now()
    if data.get("workspace") != tenant:
        abort(409, description="工作空间已切换，请刷新后再操作。")
    record = None
    if data.get("id") is not None and not isinstance(data["id"], str):
        raise ValueError("无效的待办编号。")
    if data.get("id"):
        record = c.execute(
            "SELECT * FROM business_todo WHERE tenant=? AND id=?", (tenant, data["id"])
        ).fetchone()
        if not record:
            abort(404)
        if record["revision"] != data.get("revision"):
            abort(409, description="待办已在其他窗口更新，请刷新后重试。")
        if data.get("delete") is True:
            c.execute("DELETE FROM business_todo WHERE tenant=? AND id=?", (tenant, record["id"]))
            todo_transition(c, tenant, timestamp, record["id"], record["status"], None)
            return
    title, due, outcome = (data.get(k, "") for k in ("title", "due", "outcome"))
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100:
        raise ValueError("请填写待办，最多 100 字。")
    if not isinstance(outcome, str) or len(outcome) > 150:
        raise ValueError("结果最多 150 字。")
    if not isinstance(due, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", due):
        raise ValueError("请确认日期和时间。")
    try:
        dt.datetime.fromisoformat(due)
    except (ValueError, OverflowError):
        raise ValueError("请核对日期和时间。") from None
    stage, contact, status = data.get("stage"), data.get("contact"), data.get("status")
    if stage not in STAGES or contact not in CONTACTS or status not in STATUSES:
        raise ValueError("请核对阶段、联系意愿和进度。")
    if contact == "拒绝联系":
        status = "已结束"
    reason = data.get("reason", record["reason"] if record else "")
    if not isinstance(reason, str) or len(reason) > 60 or shop_stories.PRIVATE.search(reason):
        raise ValueError("只填匿名来店理由，去掉人名、号码、金额、聊天和模拟内容，最多 60 字。")
    reason = reason.strip()
    ref = data.get("reason_ref", record["reason_ref"] if record else "")
    if not isinstance(ref, str):
        raise ValueError("请重新确认转述能否用于选题。")
    if not reason or contact == "拒绝联系" or (record and record["reason"] != reason and "reason_ref" not in data):
        ref = ""
    unchanged = record and reason == record["reason"] and ref == record["reason_ref"]
    if ref and not unchanged:
        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
        habit = shop_stories.current(c, tenant, profile, ref=ref)
        if not habit or habit.kind != "做法":
            abort(409, description="本店特色已变化，请重新核对来店理由。")
    date = record["reason_date"] if unchanged else beijing_today().isoformat() if ref else ""
    values = (title.strip(), due, stage, contact, status, outcome.strip())
    feedback = (reason, ref, date)
    if record:
        c.execute(
            """UPDATE business_todo SET title=?,due=?,stage=?,contact=?,status=?,outcome=?,
            reason=?,reason_ref=?,reason_date=?,revision=revision+1,updated=? WHERE tenant=? AND id=?""",
            (*values, *feedback, timestamp, tenant, record["id"]),
        )
        todo_transition(c, tenant, timestamp, record["id"], record["status"], status)
        return
    key = data.get("requestKey")
    if not isinstance(key, str) or not 1 <= len(key.strip()) <= 120:
        raise ValueError("请重新打开待办后再保存。")
    digest = hashlib.sha256(dump(values + ((reason, ref) if reason else ())).encode()).hexdigest()
    old = c.execute(
        "SELECT fingerprint FROM business_todo WHERE tenant=? AND request_key=?", (tenant, key)
    ).fetchone()
    if old:
        if digest != old["fingerprint"]:
            abort(409, description="这项待办已保存，请打开原记录修改。")
        return
    profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
    todo_id = ident()
    c.execute(
        """INSERT INTO business_todo(id,tenant,request_key,fingerprint,title,due,stage,contact,status,outcome,
            reason,reason_ref,reason_date,revision,updated,source_industry) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
        (todo_id, tenant, key, digest, *values, *feedback, timestamp, profile.get("industry") or ""),
    )
    todo_transition(c, tenant, timestamp, todo_id, None, status)
