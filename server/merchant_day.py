"""One actionable priority per workspace. Only a merchant can declare it done."""

import datetime as dt
import hashlib
import json
from dataclasses import dataclass

from flask import abort

from . import business_todos, content_use, daily_assistant, role_home
from .store import dump, now

BEIJING = dt.timezone(dt.timedelta(hours=8))
LOOKBACK_DAYS = 7
FEEDBACK = {"inquiry": "有人问", "visit": "有人到店", "order": "有成交", "none": "没反应", "unknown": "说不准"}


@dataclass(frozen=True)
class Action:
    label: str
    title: str
    step: str
    done: str
    prompt_label: str = ""
    prompt: str = ""


ACTIONS = {
    "invite": Action("让新客来问", "发一次新客邀约", "选一张实拍，配一句顾客能接着问的话，发到朋友圈。", "我已发出"),
    "post": Action("发一条朋友圈", "分享一个挑选细节", "讲清一个容易选错的地方，配上自己拍的细节图。", "我已发布"),
    "return": Action("回访老客", "问一位老客用得怎么样", "只联系同意回访的顾客。先问使用感受，明确拒绝就停止。", "我已回访"),
    "answer": Action("接住顾客提问", "答好一位顾客的问题", "先回应顾客最在意的事。没核实的价格或服务先不承诺。", "我已答复",
                     "帮我回", "请帮我回一句，顾客说："),
    "profit": Action("核对利润", "算清一单还能让多少", "用实际售价减掉进价、赠品和履约费用，再决定是否让利。", "我已核算",
                     "帮我算账", "活动算账，帮我算清保本账。售价 元，成本 元，立减 元，每天限量 份。"),
    "share": Action("分享专业知识", "讲清一个常见误解", "用能核实的依据回答一个常见问题，发出前去掉个人信息。", "我已分享"),
    "explain": Action("回复咨询", "解答一位咨询者的疑问", "结合对方主动提出的问题，核对适用条件，再单独回复。", "我已答复",
                      "帮我回", "请帮我回一句，客户问："),
    "show": Action("展示做法", "分享一处工作细节", "选一个能公开的工作步骤，讲清为什么这样做，隐去客户资料。", "我已分享"),
}
# Indices are the existing role_home.select slots. No new copy generation or consultation.
ROLES = {
    "store_owner": {"invite": 0, "post": 2, "answer": 2, "return": 1, "profit": None},
    "staff_sales": {"answer": 0, "invite": 1, "return": 2},
    "solo_advisor": {"share": 0, "explain": 1, "show": 2},
}


def _identity(profile):
    role = daily_assistant.infer_role(profile)
    # A product or industry switch must not transfer another line of business's results.
    scope = hashlib.sha256(dump([role, profile.get("industry") or "", profile.get("product") or ""]).encode()).hexdigest()
    return role, scope, bool(role_home.guide(profile))


def _shop(c, tenant):
    return _identity(json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0]))


def _day(timestamp):
    return dt.datetime.fromisoformat(timestamp).astimezone(BEIJING).date()


def suggest_from_issue(c, tenant, profile, topic):
    """A resolved diagnosis can guide today's default. Keep explicit choices and completions."""
    role, scope, _ = _identity(profile)
    kind = {"reach": "share" if role == "solo_advisor" else "invite",
            "conversion": "explain" if role == "solo_advisor" else "answer",
            "retention": "return", "profit": "profit"}.get(topic)
    if kind not in ROLES[role]:
        return
    day = _day(now()).isoformat()
    c.execute("""INSERT INTO merchant_day(tenant,day,source,focus_key) VALUES(?,?,?,?)
        ON CONFLICT(tenant,day) DO UPDATE SET focus_key=excluded.focus_key,revision=revision+1
        WHERE focus_key='' OR focus_key LIKE 'hint:%'""",
              (tenant, day, content_use.usage_source(tenant), f"hint:{scope}:{kind}"))


def _record(c, tenant, timestamp, key, kind, prior_status=""):
    role, scope, _ = _shop(c, tenant)
    day = _day(timestamp).isoformat()
    c.execute("""INSERT INTO merchant_completion
        (tenant,action_key,day,completed,source,role,kind,scope,prior_status) VALUES(?,?,?,?,?,?,?,?,?)""",
              (tenant, key, day, timestamp, content_use.usage_source(tenant), role, kind, scope, prior_status))
    if kind == "plan":
        return  # The plan owns its publication and reversal controls.
    c.execute("""INSERT INTO merchant_day(tenant,day,source,focus_key) VALUES(?,?,?,?)
        ON CONFLICT(tenant,day) DO UPDATE SET focus_key=excluded.focus_key,revision=revision+1""",
              (tenant, day, content_use.usage_source(tenant), key))


def sync_publication(c, tenant, pid, index, was_published, published, outcome):
    """Count one plan entry across channels. Never backfill an old post on a feedback edit."""
    key = f"plan:{pid}:{index}"
    if not published:
        if was_published:
            c.execute("DELETE FROM merchant_completion WHERE tenant=? AND action_key=?", (tenant, key))
        return
    if not was_published and not c.execute(
        "SELECT 1 FROM merchant_completion WHERE tenant=? AND action_key=?", (tenant, key)
    ).fetchone():
        _record(c, tenant, now(), key, "plan")
    value = {"有人问": "inquiry", "到店": "visit", "成交": "order", "没回应": "none"}.get(outcome, "")
    c.execute("UPDATE merchant_completion SET feedback=? WHERE tenant=? AND action_key=?", (value, tenant, key))


def todo_transition(c, tenant, timestamp, todo_id, before, after):
    """Run in the same transaction as every existing todo editor, including deletion."""
    key = "todo:" + todo_id
    if before == after:
        return
    if after == "已完成":
        _record(c, tenant, timestamp, key, "todo", before or "待处理")
    elif before == "已完成":
        c.execute("DELETE FROM merchant_completion WHERE tenant=? AND action_key=?", (tenant, key))
        c.execute("""UPDATE merchant_day SET focus_key='',revision=revision+1
                     WHERE tenant=? AND focus_key=?""", (tenant, key))


def _suggest(role, history):
    options = ROLES[role]
    default = next(iter(options))
    last = next((r for r in history if r["feedback"] not in ("", "unknown") and
                 (r["kind"] in options or r["kind"] == "plan" or r["feedback"] == "inquiry")), None)
    if not last:
        return default, {
            "store_owner": "先让新客有个开口的理由",
            "staff_sales": "先处理正在等答复的顾客",
            "solo_advisor": "从常被问到的问题开始",
        }[role]
    previous, result = last["kind"], last["feedback"]
    label = ACTIONS[previous].label if previous in options else "发布计划内容" if previous == "plan" else "经营待办"
    why = f'{last["day"][5:]}「{label}」你记了“{FEEDBACK[result]}”'
    if result == "none":
        # Change one thing; do not repeat an unsuccessful outreach to the same person.
        alternative = {"store_owner": "post", "staff_sales": "invite", "solo_advisor": "show"}[role]
        return (alternative if previous != alternative else default), why + "，换个做法"
    if result == "inquiry":
        return ("explain" if role == "solo_advisor" else "answer"), why + "，先接住提问"
    if previous == "plan":
        return ("share" if role == "solo_advisor" else "invite"), why + "，继续试试"
    if previous in ("return", "profit"):
        return default, why + "，今天换个重点"
    return previous, why + "，沿用这个方向"


def _todo_focus(todo, key):
    if todo["stage"] == "售后服务":
        step = "核对上次答应的处理方式，解决后再标记办完。"
    elif todo["status"] == "等回复":
        step = "查看是否有新回复。还在等就改期，别重复催问。"
    elif todo["stage"] == "到期承诺":
        step = "先核对约定，再兑现承诺。时间有变可改期。"
    else:
        step = "按约定处理这件事，需要继续跟进就改期。"
    if todo["contact"] != "同意联系" and todo["stage"] in ("咨询邀约", "报价成交", "首次使用", "二次购买"):
        step = "先核实联系意愿。未经同意不推销，明确拒绝请在待办里结束。"
    return dict(kind="todo", key=key, todoId=todo["id"], title=todo["title"], recIndex=None,
                why=f'{todo["stage"]} · {todo["due"][5:].replace("T", " ")}', step=step, doneLabel="我已办完")


def _view(c, tenant, moment):
    date = moment.date()
    day = date.isoformat()
    row = c.execute("SELECT * FROM merchant_day WHERE tenant=? AND day=?", (tenant, day)).fetchone()
    if not row or not row["opened"]:
        abort(409, description="请刷新今天的安排。")
    role, scope, guided = _shop(c, tenant)
    start = (date - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = c.execute("""SELECT m.*,t.title,t.revision AS todo_revision FROM merchant_completion m
        LEFT JOIN business_todo t ON m.tenant=t.tenant AND t.id=substr(m.action_key,6) AND m.kind='todo'
        WHERE m.tenant=? AND m.day BETWEEN ? AND ?
        ORDER BY m.day DESC,m.completed DESC,m.rowid DESC""", (tenant, start, day)).fetchall()
    completed = {r["action_key"]: r for r in rows if r["day"] == day}
    history = [r for r in rows if r["scope"] == scope and r["source"] == row["source"]]
    options = ROLES[role]
    keys = {kind: f"{day}:{scope}:{kind}" for kind in options}
    selected = row["focus_key"]
    board = business_todos.board(c, tenant, summary=True, moment=moment)
    due = board["top"][0] if board["dueCount"] else None
    picked = completed.get(selected)
    default, why = _suggest(role, [r for r in history if r["day"] < day])
    if selected.startswith(f"hint:{scope}:") and selected.split(":")[-1] in options:
        default = selected.split(":")[-1]
        why = "根据你今天在经营咨询里提到的问题"
    chosen = next((k for k, key in keys.items() if key == selected), None)
    if due:
        focus = _todo_focus(due, "todo:" + due["id"])
    elif picked and picked["kind"] == "todo" and picked["title"]:
        focus = dict(kind="todo", key=selected, todoId=selected[5:], title=picked["title"],
                     recIndex=None, why="待办已同步完成", step="", doneLabel="我已办完")
    else:
        kind = chosen or default
        action = ACTIONS[kind]
        focus = dict(kind=kind, key=keys[kind], title=action.title, step=action.step, doneLabel=action.done,
                     recIndex=options[kind] if guided else None, why="你选的今日重点" if chosen else why,
                     prompt=action.prompt, promptLabel=action.prompt_label)
    done = completed.get(focus["key"])
    focus.update(done=bool(done), feedback=done["feedback"] if done else "")
    choices = [dict(kind=k, label=("已办 · " if keys[k] in completed else "") + ACTIONS[k].label)
               for k in options if not due and k != focus["kind"]]
    review = next((dict(key=r["action_key"], day=r["day"], feedback=r["feedback"],
                        title=r["title"] if r["kind"] == "todo" else ACTIONS[r["kind"]].title)
                   for r in history if r["action_key"] != focus["key"] and
                   (r["title"] or r["kind"] in options)), None)
    # Bind actions to the exact day, scope, todo version and visible feedback.
    fingerprint = [tenant, day, scope, row["revision"], focus["key"], focus["done"],
                   due["revision"] if due else done["todo_revision"] if done else None, review]
    version = hashlib.sha256(dump(fingerprint).encode()).hexdigest()
    return dict(workspace=tenant, day=day, version=version, focus=focus, choices=choices,
                completedCount=len(completed), review=review,
                feedbackOptions=[dict(id=k, label=v) for k, v in FEEDBACK.items()])


def handle(c, tenant, data):
    if data.get("workspace") != tenant:
        abort(409, description="工作空间已切换，请刷新。")
    action = data.get("action")
    timestamp = now()
    moment = dt.datetime.fromisoformat(timestamp).astimezone(BEIJING)
    date = moment.date()
    day = date.isoformat()
    if action == "open":
        c.execute("""INSERT INTO merchant_day(tenant,day,opened,source) VALUES(?,?,?,?)
            ON CONFLICT(tenant,day) DO UPDATE SET opened=excluded.opened WHERE opened IS NULL""",
                  (tenant, day, timestamp, content_use.usage_source(tenant)))
        return _view(c, tenant, moment)
    if action not in ("choose", "complete", "undo", "feedback"):
        raise ValueError("请选择今天要做的操作。")
    view = _view(c, tenant, moment)
    focus, key = view["focus"], data.get("key")
    review = view["review"]
    if (data.get("day") != day or data.get("version") != view["version"]
            or (key != focus["key"] and not (action == "feedback" and review and key == review["key"]))):
        abort(409, description="今天的安排已变更，请刷新后再操作。")
    board = None
    if action == "choose":
        kind = data.get("kind")
        if not any(o["kind"] == kind for o in view["choices"]):
            raise ValueError("请从今天可做的事情中选择。")
        _, scope, _ = _shop(c, tenant)
        c.execute("""UPDATE merchant_day SET focus_key=?,revision=revision+1 WHERE tenant=? AND day=?""",
                  (f"{day}:{scope}:{kind}", tenant, day))
    elif action == "feedback":
        feedback = data.get("feedback")
        if not isinstance(feedback, str) or feedback and feedback not in FEEDBACK:
            raise ValueError("请选一项实际结果。")
        if key == focus["key"] and not focus["done"]:
            raise ValueError("请先确认已经办完。")
        c.execute("UPDATE merchant_completion SET feedback=? WHERE tenant=? AND action_key=?", (feedback, tenant, key))
        c.execute("UPDATE merchant_day SET revision=revision+1 WHERE tenant=? AND day=?", (tenant, day))
    elif (action == "complete") != focus["done"]:
        if focus["kind"] == "todo":
            todo = dict(c.execute("SELECT * FROM business_todo WHERE tenant=? AND id=?", (tenant, focus["todoId"])).fetchone())
            status = "已完成"
            if action == "undo":
                status = c.execute("SELECT prior_status FROM merchant_completion WHERE tenant=? AND action_key=?",
                                   (tenant, key)).fetchone()[0]
            business_todos.save(c, tenant, dict(todo, workspace=tenant, status=status), timestamp=timestamp)
            board = business_todos.board(c, tenant, moment=moment)
        elif action == "complete":
            _record(c, tenant, timestamp, key, focus["kind"])
        else:
            c.execute("DELETE FROM merchant_completion WHERE tenant=? AND action_key=?", (tenant, key))
            c.execute("UPDATE merchant_day SET revision=revision+1 WHERE tenant=? AND day=?", (tenant, day))
    result = _view(c, tenant, moment)
    if board is not None:
        result["businessTodos"] = board
    return result
