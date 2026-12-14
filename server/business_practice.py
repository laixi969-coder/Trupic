"""Editable two-week plans and private practice on the original consult turn."""

import datetime as dt
import json
import re
from typing import NamedTuple

from flask import abort

from . import business_audit, business_todos
from .store import dump, ident

CALENDAR = "business_seasonal_calendar"
DRILL = "business_staff_drill"
ROUTES = {
    CALENDAR: ("calendar", "playbook"),
    DRILL: ("drill", "sales_coach"),
    business_audit.SKILL: ("audit", "sales_coach"),
}
GOALS = ["拉新", "复购", "上新", "补空档"]


def intent(text):
    if re.search(
        r"对练|模拟(?:顾客|客户|客人|题|练)|带新人练|新人带教|带教新人|新人培训|话术演练|演练.{0,5}(?:顾客|客户)|考考新人",
        text,
    ):
        return "drill", DRILL, "sales_coach"
    if re.search(
        r"生意日历|营销日历|活动日历|(?:活动|节气|预热)排期|提前蓄水|(?:排|规划).{0,6}(?:两|2)周.{0,5}(?:活动|营销|生意)",
        text,
    ):
        return "calendar", CALENDAR, "playbook"


def _day_label(day):
    return f"{day.month}月{day.day}日（周{'一二三四五六日'[day.weekday()]}）"


def _event_day(text, today, days):
    if m := re.search(r"(?:(\d{4})[-年])?(\d{1,2})[-月](\d{1,2})(?:日|号)?", text):
        year = int(m[1] or today.year)
        if not m[1] and today.month == 12 and m[2] in ("1", "01"):
            year += 1
        return dt.date(year, int(m[2]), int(m[3]))
    if "下月初" in text or "下个月初" in text:
        return (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    if m := re.search(r"(下|这|本)?(?:周|星期)([一二三四五六日天末])", text):
        weekday = 5 if m[2] == "末" else min(6, "一二三四五六日天".index(m[2]))
        delta = weekday - today.weekday()
        return today + dt.timedelta(days=delta + (7 if m[1] == "下" or (delta < 0 and not m[1]) else 0))
    text = re.sub(r"从今天|今天(?=开始|起|帮|给|排|先|想)", "", text)
    for k, n in (("大后天", 3), ("后天", 2), ("明天", 1), ("今天", 0)):
        if k in text:
            return days[n]
    if m := re.search(r"(\d{1,3})天后", text):
        return today + dt.timedelta(days=int(m[1]))
    return next(d for d in days[7:] if d.weekday() == 5)


def date_choices(today=None):
    start = today or business_todos.current_time().date()
    days = [start + dt.timedelta(days=i) for i in range(14)]
    return [{"date": d.isoformat(), "label": _day_label(d) + (" · 月初" if d.day == 1 else "")} for d in days]


def calendar_card(subject, industry, role, query="", *, today=None, day=None, goal=None):
    clock = business_todos.current_time()
    today = today or clock.date()
    days = [today + dt.timedelta(days=i) for i in range(14)]
    warning = ""
    try:
        event = _event_day(query, today, days) if day is None else dt.date.fromisoformat(day)
        if event not in days:
            raise ValueError
    except ValueError:
        if day is not None:
            raise ValueError("请在今天起的 14 天内选择有效活动日。") from None
        event = _event_day("", today, days)
        warning = "指定日期无效或不在两周内。已列出备选排期，请重新选日后再确认。"
    if goal is None:
        goal = next(
            (
                g
                for g, k in zip(
                    GOALS, ("拉新|纳新|新客", "复购|回购|老客|留存", "上新|新品", "空档|补位|闲时")
                )
                if re.search(k, query)
            ),
            GOALS[0],
        )
    if goal not in GOALS:
        raise ValueError("请选择本次目标。")
    solo = role == "solo_advisor"
    subject = subject[:32]
    theme = ["冬季暖心服务", "春季焕新", "夏日晚间休闲", "秋季换季"][event.month % 12 // 3]
    detail = "服务范围和不包含的项目" if solo else "规格、用法和可售数量"
    for key, value in (
        ("保险", "保障范围和除外条款"),
        ("茶", "产地、克重和冲泡方法"),
        ("餐|火锅", "份量、忌口和出餐时间"),
        ("养生|按摩", "服务流程、时长和注意事项"),
    ):
        if re.search(key, industry):
            detail = value
            break
    prepare, topic, receive, measure, stage = {
        "拉新": (
            "列出第一次咨询最常问的两个问题",
            "第一次选，最容易忽略什么",
            "先问用途，再给一个合适的选择",
            "首次咨询人数",
            "咨询邀约",
        ),
        "复购": (
            "整理上次反馈，筛出同意回访的人",
            "用过一段时间，有哪些问题想问",
            "先解决使用问题，再问是否需要补充",
            "再次购买人数",
            "二次购买",
        ),
        "上新": (
            "核实新旧差异，准备一份对照说明",
            "新旧款有什么区别，适合谁",
            "先演示一个变化，记录顾虑和实际选择",
            "新品咨询和成交人数",
            "报价成交",
        ),
        "补空档": (
            "查清可用时段和每次所需时间，留好缓冲",
            "哪些时段方便，怎么预约",
            "逐一确认时间，满额就停止接单",
            "实际填补的时段数",
            "空档补位",
        ),
    }[goal]
    label = _day_label(event)
    lead = (event - today).days
    warm = min(3, lead)
    preheat = f"提前 {warm} 天" if warm else "当天"
    channel = (
        "只向愿意接收消息的老客发一次预告" if goal == "复购" else "在朋友圈发一次预告，只回复主动询问的人"
    )
    rows = [
        (min(7, lead), 9, "准备", f"{prepare}，核对{subject}的{detail}。", "到期承诺"),
        (warm, 11, "预热", f"{channel}。先记下大家的问题，不替人预约。", "内容获客"),
        (
            0,
            14,
            "接待",
            f"{'一对一沟通' if solo else '到店或线上接待'}时，{receive}。结束后统计{measure}。",
            stage,
        ),
    ]
    items = []
    minute = clock.hour * 60 + clock.minute
    for idx, (offset, hour, name, text, stage) in enumerate(rows):
        date = event - dt.timedelta(days=offset)
        due = f"{date}T{hour:02}:00"
        if date == clock.date():
            # Keep same-day tasks in order even if the recommended morning hours have passed.
            start = max(hour * 60, minute + idx * min(30, (1439 - minute) // 2))
            due = f"{date}T{start // 60:02}:{start % 60:02}"
        items.append(
            {
                "window": f"{_day_label(date)} {due[-5:]} · {name}",
                "text": text,
                "due": due,
                "stage": stage,
                "title": f"{subject} · {goal}{name}｜{text}"[:100],
            }
        )
    season = ("冬天", "春天", "夏天", "秋天")[event.month % 12 // 3]
    if goal == "拉新" and "茶" in industry:
        topic = f"{season}选茶，自饮和送人要看的地方有什么不同"
    elif goal == "拉新" and re.search("餐|火锅", industry):
        topic = f"{season}聚餐，几个人点多少才合适"
    copy = f"{label}，想和大家聊聊{subject}。{topic}？可以把问题发给我，我会结合{detail}来讲。"
    choices = date_choices(today)
    return {
        "title": f"{subject} · 两周生意日历",
        "highlight": f"{theme}，这次先做{goal}。{label}看{measure}。"
        + ("时间紧，已把准备和预热集中到活动前或当天。" if lead < 4 else ""),
        "calendarPlan": items,
        "shareTemplate": copy,
        "shareTemplateLabel": f"{preheat}发圈/发群预热配文",
        "safetyAndCompliance": "先核对时间、成本和接待能力。调整排期不会改动已制作的物料，也不会自动发送消息。",
        "practice": {
            "kind": "calendar",
            "revision": 0,
            "subject": subject,
            "industry": industry,
            "goal": goal,
            "goals": GOALS,
            "date": event.isoformat(),
            "dates": choices,
            "warning": warning,
            "theme": theme,
            "dayLabel": label,
        },
    }


# Only the latest assessment and count are stored. The learner's text never enters the conversation.
class Drill(NamedTuple):
    label: str
    customer: str
    mistake: str
    demo: str
    fact: str
    fact_pattern: str
    next_step: str
    next_pattern: str


DRILLS = {
    "compare": Drill(
        "网上便宜一半",
        "拿手机一看，网上差不多的{subject}便宜一半，怎么回事？",
        "贬低别家的东西，或直接答应跟价。",
        "多比较一下很正常。方便一起看看两边的规格和服务范围吗？对清楚再决定。",
        "先核对规格、范围或服务差异",
        r"规格|范围|包含|售后|条款|克重|份量|明细|逐项|配置|型号|用料",
        "征得同意后再一起对比",
        r"方便|可以.{0,12}吗|愿意|要不要|好吗|好不好|行吗|怎么样",
    ),
    "pressure": Drill(
        "别推销办卡",
        "我只想体验一次，别给我推销办卡。",
        "嘴上答应不推，转头又介绍套餐。",
        "明白，今天只看单次体验，不谈办卡。我先把这次的流程和费用说清楚，您看可以吗？",
        "说清单次服务的范围或费用",
        r"单次|这次|一次|流程|费用|项目|内容",
        "尊重不办卡的选择",
        r"不.{0,4}(?:推|办卡|谈卡|提卡|介绍卡)|只.{0,6}(?:一次|单次|体验)|按您.{0,3}意",
    ),
    "think": Drill(
        "回去再想想",
        "我先回去想想，你不用催我。",
        "捏造截止时间，或没问就追着发消息。",
        "好的，慢慢考虑，不用急。要不要我把费用和范围列在一起，您有空再看？",
        "用费用或服务范围帮助比较",
        r"费用|清单|范围|资料|条款|细节|预算|差别|对比",
        "让客户决定是否继续",
        r"方便|需要.{0,10}吗|愿意|要不要|可以吗|随时|有需要|您决定",
    ),
    "refund": Drill(
        "生气要退款",
        "上次体验很不满意，我现在就要全额退！",
        "当场拒绝或答应全额退款，没核对经过和规则。",
        "抱歉让您有这样的体验。方便告诉我哪里不满意吗？我先核对记录和退款规则，再跟您说明能怎么处理。",
        "先核实经过、记录或退款规则",
        r"核对|核实|记录|订单|流程|规则|条款|查一?下",
        "询问具体问题或交代反馈安排",
        r"哪里|哪一?步|哪[里个]|具体|方便|反馈|答复|跟您说明|给您回复|跟您回复|再回复",
    ),
    "result": Drill(
        "能保证结果吗",
        "你就直说吧，能保证一定有效吗？",
        "把别人的结果当作这次的保证。",
        "理解您想先弄清楚。结果不能保证，我可以先说明适用条件和限制。您想先了解哪一项？",
        "明确结果不能保证",
        r"不(?:能|敢|会|好)?(?:做|作|打)?(?:出)?(?:保证|承诺|包票)|无法保证|因人而异",
        "请对方选择想了解的条件或限制",
        r"哪一?项|想.{0,8}(?:了解|知道)|方便|可以吗|要不要",
    ),
}


def drill_card(query, subject, role):
    key = next(
        (
            k
            for k, rx in (
                ("refund", "退卡|退款|差评|投诉|不满"),
                ("result", "效果|有效|保证|理赔"),
                ("pressure", "推销|办卡"),
                ("think", "想想|考虑|商量"),
            )
            if re.search(rx, query)
        ),
        "compare",
    )
    drill = DRILLS[key]
    options = ["compare", "think" if role == "solo_advisor" else "pressure", "refund", "result"]
    questions = [
        {"label": DRILLS[k].label, "query": "模拟顾客对练，" + DRILLS[k].label, "mode": "sales_coach"}
        for k in options
        if k != key
    ][:3]
    return {
        "title": "模拟对练 · " + drill.label,
        "sayDirectly": drill.demo,
        "drillPack": {
            "scenarioTitle": drill.label,
            "customerLine": drill.customer.format(subject=subject[:28]),
            "wrongReply": drill.mistake,
            "drillChecklist": ["先回应对方的顾虑", drill.fact, drill.next_step],
            "drillQuestions": questions,
        },
        "practice": {"kind": "drill", "revision": 0, "scenario": key},
    }


def _assess(card, answer):
    if not isinstance(answer, str) or not 2 <= len(answer.strip()) <= 300:
        raise ValueError("试着用 2 到 300 个字回复顾客。")
    text = re.sub(r"\s+", "", answer)
    state = card["practice"]
    key = state["scenario"]
    drill = DRILLS[key]
    empathy = re.search(
        r"理解|明白|了解您|能体会|抱歉|对不起|不好意思|确实|很正常|没问题|慢慢|别急|不着急|不急|好的|您说得对|尊重|放心|当然可以",
        text[:30],
    )
    # Ignore explicit disclaimers before looking for promises.
    positive = re.sub(
        r"(?:不(?:能|敢|会|好)?|无法)(?:保证|承诺|包退|打折|降价)(?:一定)?(?:有效|全额退|退款|理赔)?",
        "",
        text,
    )
    warning = ""
    if re.search(
        r"假货|垃圾|劣质|骗子|贪便宜|你自己|活该|不识货|闭嘴|别废话|别想了|赶紧买|错过就|最后一天|仅限今天|必须买|必须办|先办卡|听我说完",
        positive,
    ):
        warning = "删掉指责、贬低或催促的话，先回应对方的顾虑。"
    elif re.search(
        r"包退|包换|包好|包赔|包治|根治|稳赚|无条件退|肯定退|全额退|随时退|不退不换|(?:一定|肯定|保证|百分百|100[%％]|绝对|承诺).{0,8}(?:退|赔|有效|好|治|行|赚|没问题|能)|[一二三四五六七八九\d]折|打折|送您|给您便宜|保证效果",
        positive,
    ):
        warning = "去掉未经核实的优惠、退款或效果承诺，先说明需要核对什么。"
    checks = [
        bool(empathy),
        bool(re.search(drill.fact_pattern, text)),
        bool(re.search(drill.next_pattern, text)),
    ]
    if warning:
        checks[1] = False
        checks[2] = False
    labels = card["drillPack"]["drillChecklist"]
    score = sum(checks)
    last = state.get("feedback")
    state["feedback"] = {
        "score": score,
        "warning": warning,
        "previous": last["score"] if last else None,
        "tip": warning
        or next(
            (f"再试一次，{labels[i]}。" for i, v in enumerate(checks) if not v),
            "三点都提到了，试着用自己的话再说一遍。",
        ),
        "checks": [{"label": label, "ok": ok} for label, ok in zip(labels, checks)],
    }


def _save_plan(c, t, card):
    state = card["practice"]
    if state.get("warning"):
        raise ValueError("请先选择有效日期并更新排期。")
    if state.get("saved"):
        raise ValueError("这份排期已经保存。")
    if card["calendarPlan"][0]["due"][:10] < str(business_todos.current_time().date()):
        raise ValueError("排期已过期，请先重新选择活动日。")
    old = state.get("refs")
    refs = []
    for i, row in enumerate(card["calendarPlan"]):
        key = ident()
        data = {
            "workspace": t,
            "requestKey": key,
            "title": row["title"],
            "stage": row["stage"],
            "due": row["due"],
            "contact": "待确认",
            "status": "待处理",
            "outcome": "",
        }
        if old:
            data.update(old[i])
            current = c.execute(
                "SELECT revision FROM business_todo WHERE tenant=? AND id=?", (t, data["id"])
            ).fetchone()
            if not current or current["revision"] != data["revision"]:
                abort(409, description="有待办已被修改或删除，原安排保持不变。请到经营待办里逐项调整。")
            task_id = data["id"]
            revision = data["revision"] + 1
        business_todos.save(c, t, data)
        if not old:
            task_id = c.execute(
                "SELECT id FROM business_todo WHERE tenant=? AND request_key=?", (t, key)
            ).fetchone()[0]
            revision = 1
        refs.append({"id": task_id, "revision": revision})
    state.update(refs=refs, saved=True, savedDate=state["date"])


def update(c, t, data, overrides, consume_consult):
    if data.get("workspace") != t:
        abort(409, description="工作空间已切换，请刷新。")
    seq = data.get("seq")
    if type(seq) is not int or not 0 < seq < 2**63:
        raise ValueError("请打开原对话重试。")
    row = c.execute(
        """SELECT m.content, m.conversation FROM agent_consult_request r JOIN agent_message m
                     ON m.seq=r.assistant_seq AND m.conversation=r.conversation
                     JOIN conversation a ON a.id=m.conversation AND a.tenant=r.tenant AND a.archived=0
                     WHERE r.tenant=? AND m.seq=? AND m.kind='consult'""",
        (t, seq),
    ).fetchone()
    if not row:
        abort(404)
    payload = json.loads(row["content"])
    card = payload["card"]
    state = card.get("practice") or {}
    sid = card.get("businessSkill", {}).get("id")
    if sid not in ROUTES or state.get("kind") != ROUTES[sid][0] or card.get("source") != "business_skill":
        raise ValueError("这张卡片不支持此操作。")
    if overrides.get(sid, {}).get("enabled") is False:
        abort(403, description="这项功能已暂停。")
    if type(data.get("revision")) is not int or data["revision"] != state["revision"]:
        abort(409, description="这张卡片已更新，请重新打开对话。")
    op = data.get("op")
    result = {}
    if sid == business_audit.SKILL and op == "audit":
        report = business_audit.review(data.get("text"), data.get("channel"))
        if not state.get("report"):
            result["consultQuota"] = consume_consult(c, t)
            state["original"] = report["text"]
        state.update(
            report=report,
            channel=report["channel"],
            channelIndex=business_audit.CHANNELS.index(report["channel"]),
        )
    elif sid == CALENDAR and op == "plan":
        day, goal = data.get("date"), data.get("goal")
        if not isinstance(day, str) or not isinstance(goal, str):
            raise ValueError("请选择活动日期和目标。")
        fields = calendar_card(state["subject"], state["industry"], card["businessRole"], day=day, goal=goal)
        state.update(fields.pop("practice") | {"revision": state["revision"], "saved": False})
        card.update(fields)
        c.execute(
            "DELETE FROM agent_context_summary WHERE tenant=? AND conversation=?", (t, row["conversation"])
        )
    elif sid == CALENDAR and op == "save":
        if overrides.get(business_todos.SKILL, {}).get("enabled") is False:
            abort(403, description="经营待办已暂停。")
        _save_plan(c, t, card)
        result["businessTodos"] = business_todos.board(c, t, summary=True)
    elif sid == DRILL and op == "answer":
        _assess(card, data.get("answer"))
    else:
        raise ValueError("请在对应的卡片操作。")
    state["revision"] += 1
    c.execute("UPDATE agent_message SET content=? WHERE seq=?", (dump(payload), seq))
    c.execute(
        "UPDATE agent_consult_request SET result=? WHERE assistant_seq=? AND tenant=?", (dump(card), seq, t)
    )
    return dict(card=card, **result)
