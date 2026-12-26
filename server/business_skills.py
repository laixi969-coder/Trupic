"""Runtime router and deterministic helpers for 搭两把手's Business Skills library.

Business Skills run on Track A (daily consult allowance, zero production credits) and cover
commercial strategy, unit-economics checks, multi-round sales follow-up, reputation/complaint
handling, and retention/referral workflows. They honor Admin toggles/versions from
`server/skill_library.py` and strictly preserve fact-grounding and L1/L2/L3 compliance.
"""

import copy
import math
import re
from decimal import Decimal

from . import business_actions, business_audit, business_playbooks, business_practice, business_todos
from .business_metrics import fmt
from .business_playbooks import RAW_SKILLS
from .industry_notes import brief_for, promotion_for
from .campaign import public_evidence

BY_ID = {item["id"]: item for item in RAW_SKILLS}

INDUSTRY_CYCLES = {
    "茶叶 / 普洱": ("30–60 天", "口粮喝完或换季存茶时"),
    "按摩 / 针灸 / 养生": ("7–14 天", "加班久坐或换季肩颈发紧时"),
    "火锅 / 餐饮": ("14–30 天", "降温、周末聚餐或上新菜时"),
    "保险经纪人": ("季度/年度检视", "家庭成员变动、续保前或政策变化时"),
}

INDUSTRY_ALLIANCES = {
    "茶叶 / 普洱": ["高端理发/造型店", "花店/绿植工作室", "商务茶室/书法或器物店"],
    "按摩 / 针灸 / 养生": ["社区健身房/瑜伽馆", "理发/美甲店", "羽毛球馆/产康母婴店"],
    "火锅 / 餐饮": ["周边台球/桌游/KTV", "美甲美睫/理发店", "社区便利店/花店"],
    "保险经纪人": ["财税代理/企业服务顾问", "房产经纪/家装设计师", "早教/亲子活动主理人"],
}
GENERIC_STORE_ALLIANCES = ["周边理发/美甲店", "社区咖啡馆/花店", "附近健身/亲子机构"]
GENERIC_ADVISOR_ALLIANCES = ["互补领域个人顾问", "本地社群/读书会主理人", "同客群工作室主理人"]

_NEGATION_CLAUSE = re.compile(
    r"(?:不要|避免|禁止|不用|别用|不想|不需要|不谈|不聊)([^，,。；;！？\n]*)"
)

_NUM_PRICE = re.compile(
    r"(?:客单价|售价|卖价|单价|套餐价|正价|原价|标价|卖)\s*(?:约|大概|是|为|在)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)
_NUM_COST = re.compile(
    r"(?:单件成本|进货价|进价|食材成本|原料成本|产品成本|成本价|成本)\s*(?:约|大概|是|为|在)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)
_NUM_MARGIN = re.compile(
    r"(?:毛利率|利润率|毛利)\s*(?:约|大概|是|为|在)?\s*(\d+(?:\.\d+)?)\s*[%％]"
)
_NUM_GIFT = re.compile(
    r"(?:赠品成本|每份成本|小样成本|体验成本|赠品|立减|减免|满减|抵扣|优惠券|送)\s*(?:约|大概|是|为|在|最高|最多)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)
_NUM_CAP = re.compile(
    r"(?:每天限|每日限|限量|每天发|限送|限领|最多送|上限)\s*(?:送|领|发)?\s*(\d+)\s*(?:份|名|位|个|单|桌|次)"
)

_PM_SPEND = re.compile(
    r"(?:花了|花费|投入|总成本|总花费|支出|实际花费)\s*(?:了)?\s*(?:大概|约|一共|总共)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)
_PM_GIFTS = re.compile(
    r"(?:送出|送了|发了|领走|核销)\s*(?:了)?\s*(?:大概|约|一共|总共)?\s*(\d+)\s*(?:份|个|张|杯)"
)
_PM_REVENUE = re.compile(
    r"(?:实收|收了|营收|营业额|卖了)\s*(?:了)?\s*(?:大概|约|一共|总共)?\s*(\d+(?:\.\d+)?)\s*(?:元|块)"
)


def catalog_entries():
    """Return Business Skills normalized for `server/skill_library.py` Admin visibility.

    `match` is kept empty here so creative poster/video/copy `attach()` never routes them.
    """
    entries = []
    for item in RAW_SKILLS:
        entries.append(
            {
                "id": item["id"],
                "name": item["name"],
                "category": item.get("category", "经营增长"),
                "status": item["status"],
                "version": item["version"],
                "source": {
                    "title": f"搭两把手经营方法库 · {item.get('priority', 'P0')}",
                    "kind": "项目内经营 Skill",
                    "definitionAvailable": item["status"] == "integrated",
                    "observed": "2026-12-13",
                },
                "inputs": list(item.get("inputs") or []),
                "output": item.get("output", ""),
                "instructions": dict(item.get("instructions") or {}),
                "limits": item.get("limits", ""),
                "match": [],
                "workflow": None,
            }
        )
    return entries


def _effective_skill(skill_id, overrides=None):
    base = BY_ID.get(skill_id)
    if not base or base.get("status") != "integrated":
        return None
    override = (overrides or {}).get(skill_id)
    if override and override.get("enabled") is False:
        return None
    skill = copy.deepcopy(base)
    if override and isinstance(override.get("instructions"), dict):
        skill["instructions"] = dict(override["instructions"])
    if override and override.get("version"):
        skill["version"] = override["version"]
    return skill


def select_skill(mode, query, role="store_owner", overrides=None):
    """Select the single best integrated Business Skill for the given consult context."""
    text = (query or "").strip()
    if mode == "screenshot_reply":
        return _effective_skill("business_sales_followup", overrides)
    if mode not in ("sales_coach", "playbook") or not text:
        return None

    opportunity = business_actions.intent(text)
    if opportunity:
        action, skill_id, preferred_mode = opportunity
        skill = _effective_skill(skill_id, overrides)
        if not skill or role not in skill["roles"]:
            return None
        return dict(skill, action=action, preferredMode=preferred_mode)
    rejected = _NEGATION_CLAUSE.findall(text)
    best, best_score = None, (0, 0, 0)
    for raw in RAW_SKILLS:
        if raw["id"] in business_playbooks.DEDICATED or raw["id"] in (business_actions.LEADS, business_actions.FILL, business_todos.SKILL):
            continue  # These require a specific intent and cannot fall back to a keyword alone.
        if raw.get("status") != "integrated":
            continue
        if mode not in (raw.get("modes") or ()):
            continue
        if role and role not in (raw.get("roles") or ()):
            continue
        skill = _effective_skill(raw["id"], overrides)
        if not skill:
            continue
        terms = [t for t in (skill.get("match") or ()) if t]
        hits = [
            term
            for term in terms
            if term in text and not any(term in clause for clause in rejected)
        ]
        if not hits:
            continue
        # Specialized skills win ties over the broad diagnosis router.
        specificity = 0 if raw["id"] == "business_diagnosis" else 1
        score = (len(hits), sum(len(h) for h in hits), specificity)
        if score > best_score:
            best, best_score = skill, score
    if best and best["id"] in business_practice.ROUTES:
        action, mode = business_practice.ROUTES[best["id"]]
        return dict(best, action=action, preferredMode=mode)
    if best and best["id"] == business_actions.REVIEW:
        return dict(best, action="review", preferredMode="playbook")
    return best


def _fmt_yuan(value):
    val = round(float(value), 2)
    return str(int(val)) if val.is_integer() else f"{val:.2f}".rstrip("0").rstrip(".")


def compute_economics(query, profile=None):
    """Compute fact-grounded unit economics strictly from numbers stated by the merchant."""
    text = " ".join(
        filter(
            None,
            [
                query or "",
                (profile or {}).get("price", ""),
                (profile or {}).get("offer", ""),
            ],
        )
    )
    m_price = _NUM_PRICE.search(text)
    m_cost = _NUM_COST.search(text)
    m_margin = _NUM_MARGIN.search(text)
    m_gift = _NUM_GIFT.search(text)
    m_cap = _NUM_CAP.search(text)

    price = float(m_price.group(1)) if m_price else None
    cost = float(m_cost.group(1)) if m_cost else None
    margin_pct = float(m_margin.group(1)) if m_margin else None
    gift_cost = float(m_gift.group(1)) if m_gift else None
    daily_cap = int(m_cap.group(1)) if m_cap else None

    if gift_cost is not None and cost is not None and m_gift and m_cost and m_gift.span() == m_cost.span():
        cost = None

    unit_profit = None
    if price is not None and cost is not None:
        unit_profit = price - cost
    elif price is not None and margin_pct is not None and 0 < margin_pct <= 100:
        unit_profit = price * margin_pct / 100.0

    metrics = []
    if price is not None:
        metrics.append({"label": "客单/售价", "value": f"{_fmt_yuan(price)} 元"})
    if unit_profit is not None:
        metrics.append({"label": "单单毛利", "value": f"{_fmt_yuan(unit_profit)} 元"})
    if gift_cost is not None:
        metrics.append({"label": "单份赠品/立减", "value": f"{_fmt_yuan(gift_cost)} 元"})
    max_spend = None
    if gift_cost is not None and daily_cap is not None:
        max_spend = gift_cost * daily_cap
        metrics.append({"label": "每日最多投入", "value": f"{_fmt_yuan(max_spend)} 元（限 {daily_cap} 份）"})

    missing = []
    if price is None:
        missing.append("主力品客单价/售价")
    if unit_profit is None:
        missing.append("单件进价/成本（或大致毛利率）")
    if gift_cost is None:
        missing.append("单份赠品成本或立减金额")
    if daily_cap is None:
        missing.append("每天限量份数")

    if unit_profit is not None and gift_cost is not None:
        net_after = unit_profit - gift_cost
        if unit_profit <= 0 or net_after <= 0:
            return {
                "verdict": "warning",
                "verdictLabel": "注意：容易倒贴",
                "summary": (
                    f"按您给的数，单单毛利约 {_fmt_yuan(unit_profit)} 元，单份优惠/赠品就要 {_fmt_yuan(gift_cost)} 元，"
                    "这笔让利几乎吃光毛利。建议设最低消费门槛，或换成成本更低的自家招牌小样。"
                ),
                "metrics": metrics,
                "missingInputs": missing,
                "missingInputsText": "、".join(missing),
            }
        if max_spend is not None:
            breakeven = max(1, math.ceil(max_spend / unit_profit))
            metrics.append({"label": "保本需成交", "value": f"至少 {breakeven} 单"})
            if breakeven <= 5:
                verdict, label = "healthy", "账面稳健"
                summary = (
                    f"每天最多投入 {_fmt_yuan(max_spend)} 元，单单毛利约 {_fmt_yuan(unit_profit)} 元，"
                    f"每天多成交 {breakeven} 单就能把活动投入赚回来，风险可控。"
                )
            else:
                verdict, label = "caution", "需控转化与限量"
                summary = (
                    f"每天最多投入 {_fmt_yuan(max_spend)} 元，大约需要多成交 {breakeven} 单才保本。"
                    "建议先从每天小限量试跑两天，或把赠品改成消费满额再送。"
                )
            return {
                "verdict": verdict,
                "verdictLabel": label,
                "summary": summary,
                "metrics": metrics,
                "missingInputs": missing,
                "missingInputsText": "、".join(missing),
            }
        metrics.append({"label": "减后单单余利", "value": f"{_fmt_yuan(net_after)} 元"})
        return {
            "verdict": "healthy" if net_after >= unit_profit * 0.4 else "caution",
            "verdictLabel": "单单有余利，补上每天限量更稳" if net_after >= unit_profit * 0.4 else "让利偏高，建议加满额门槛",
            "summary": (
                f"扣掉单份 {_fmt_yuan(gift_cost)} 元让利后，每单还有约 {_fmt_yuan(net_after)} 元毛利空间。"
                "再定一个每天限量份数，就能彻底锁死最高花费。"
            ),
            "metrics": metrics,
            "missingInputs": missing,
            "missingInputsText": "、".join(missing),
        }

    return {
        "verdict": "need_inputs",
        "verdictLabel": "补 2–3 个实数即可算清保本线",
        "summary": (
            "还没看到您店里的实数，我不替您瞎猜毛利。记住一条底线公式："
            "「每天最多花费 = 单份赠品/立减 × 每天限量」，只要不超过「每天预计多卖的单数 × 单单毛利」就不亏。"
        ),
        "metrics": metrics,
        "missingInputs": missing,
        "missingInputsText": "、".join(missing),
    }


_STAGES = (
    ("咨询", "有效咨询|咨询|询盘|加了|领了"),
    ("预约", "已预约|预约|约到|约了|约好"),
    ("到店", "到店|进店|到场|到访|面谈|来了|参与|参加"),
    ("成交", "实际成交|成交|首购|买了|下单|开单|办卡|办了|转正|转化|签单"),
    ("二购", "二购|复购|再次购买"),
)


_GROUP = re.compile(r"(?<![A-Za-z])([AB])组\s*[：:]?", re.I)
_GROUP_COUNTS = ("有效咨询", "到店", "成交", "全额退款", "复购")


def _group_review(text):
    """Compare two explicitly reported cohorts, never infer buyers or full refunds from orders."""
    groups = list(_GROUP.finditer(text))
    metrics, missing, issues = [], [], []
    summary = "按同一观察期的去重人数计算，净成交为成交人数减去其中全额退款人数。"
    if len(groups) != 2 or {g[1].upper() for g in groups} != {"A", "B"} or re.search(r"[C-Z]组", text, re.I):
        issues.append("请分别标注一次A组和B组")
    rates = {}
    for i, group in enumerate(groups if not issues else []):
        name = group[1].upper() + "组"
        row = text[group.end():groups[i + 1].start() if i + 1 < len(groups) else None]
        counts = {}
        for field in _GROUP_COUNTS:
            keys = re.findall(rf"(?:^|[，,。；;、\s]){field}(?:人数)?", row)
            if not keys and field in ("到店", "复购"):
                continue
            if not keys:
                missing.append(name + field + "人数")
                continue
            match = re.search(
                rf"(?:^|[，,。；;、\s]){field}(?:人数)?[：:\s]*(\d{{1,8}})\s*(?:人|位)(?=[，,。；;、\s]|$)", row
            )
            if len(keys) != 1 or not match:
                issues.append(f"{name}{field}请只报一个确定人数")
                continue
            counts[field] = int(match[1])
        if not {"有效咨询", "成交", "全额退款"} <= counts.keys():
            continue
        leads, paid, refunds = (counts[k] for k in ("有效咨询", "成交", "全额退款"))
        net = paid - refunds
        if not (0 <= net <= paid <= counts.get("到店", leads) <= leads and counts.get("复购", 0) <= net):
            issues.append(f"{name}人数前后矛盾，请核实成交、全额退款和复购是否同一批人")
            continue
        if not leads:
            issues.append(f"{name}有效咨询为零，不能计算比例")
            continue
        rate = Decimal(net) * 100 / leads
        rates[name] = rate
        metrics.extend([
            {"label": name + "成交减全退", "value": f"{paid} − {refunds} = {net} 人"},
            {"label": name + "有效咨询→净成交", "value": f"{net}/{leads} · {fmt(rate)}%"},
        ])
        if "到店" in counts:
            metrics.append({"label": name + "有效咨询→到店", "value": f"{counts['到店']}/{leads} 人"})
        if "复购" in counts:
            metrics.append({"label": name + "净成交→复购", "value": f"{counts['复购']}/{net} 人" if net else "暂无数据"})
    if missing or issues:
        label = "先核实两组口径"
        summary = "。".join([*issues, "缺数不能按零算，不比较两组高低。"]) + summary
        action = "每组分别补有效咨询、成交和全额退款的去重人数。没有全额退款请明确填0人，部分退款单独核算。"
    else:
        gap = rates["B组"] - rates["A组"]
        label = "比较净成交比例"
        delta = fmt(abs(gap))
        if not gap:
            result = "两组比例相同。"
        elif abs(gap) < Decimal("0.01"):
            result = "两组相差不足0.01个百分点。"
        else:
            direction = "高" if gap > 0 else "低"
            result = f"B组比A组{direction}{delta}个百分点。"
        summary = result + summary + "这是本轮观察，不能单独归因给文案。"
        action = "核对客群、价格、渠道和观察期是否一致。下轮只改一项，另看退款金额、履约成本与投诉。"
    return dict(verdict="warning" if issues else "need_inputs" if missing else "caution",
                verdictLabel=label, summary=summary, metrics=metrics, adjustActions=[action],
                keepActions=["保留两组实际人数与原始条件，勿把点击、复制或预约当成付款。"],
                missingInputs=missing, missingInputsText="、".join(missing), memorySuggestion=None)


def compute_postmortem(query, profile=None, role="store_owner"):
    """Keep denominators separate. A missing step, a zero and a conflicting number differ."""
    text = query or ""
    if _GROUP.search(text):
        return _group_review(text)
    metrics, missing, issues, stages, losses = [], [], [], {}, []
    for label, pattern in _STAGES:
        matches = re.findall(
            rf"(?<![未没不])(?:{pattern})(?:人数|单数|数)?\s*[：:]?\s*(?:了|大概|约|一共|总共|共|是|为)?\s*"
            r"(\d{1,8})(?![\d.]|\s*[元块%％万千])\s*(个人|人|位|桌|组|单|张|个|份|笔)?",
            text,
        )
        if not matches:
            continue
        if len(set(matches)) > 1:
            issues.append(f"{label}有多组数字，请只报同一批")
            continue
        count, unit = matches[0]
        if unit in ("人", "位", "个人", "个", ""):
            unit = "人"
        stages[label] = (int(count), unit)
        metrics.append(dict(label=label, value=f"{count} {unit}"))
    amounts = set(_PM_SPEND.findall(text))
    if len(amounts) > 1:
        issues.append("有多笔投入，请合并为实际总花费")
    total = float(amounts.pop()) if len(amounts) == 1 else None
    gifts, unit = _PM_GIFTS.search(text), _NUM_GIFT.search(text)
    if not issues and total is None and gifts and unit:
        total = int(gifts[1]) * float(unit[1])
    if total is not None:
        metrics.append(dict(label="活动总花费", value=f"{_fmt_yuan(total)} 元"))
    elif gifts:
        metrics.append(dict(label="送出赠品", value=f"{gifts[1]} 份"))
    if revenue := _PM_REVENUE.search(text):
        metrics.append(dict(label="活动实收", value=f"{_fmt_yuan(float(revenue[1]))} 元"))

    detailed = "预约" in stages or "二购" in stages or {"咨询", "到店"} <= stages.keys() or "分段" in text
    required = ["咨询", "预约", "到店", "成交"] if detailed else ["成交"]
    missing.extend(k + "人数" for k in required if k not in stages)
    if not detailed and not ("咨询" in stages or "到店" in stages):
        missing.insert(0, "咨询或到店人数")
    if total is None:
        missing.append("实际总花费")
    first = next((key for key in ("咨询", "预约", "到店") if key in stages), None)
    visitors = stages[first][0] if first else None
    orders = stages.get("成交", (None,))[0]
    labels = list(stages)
    rates = []
    for left, right in zip(labels, labels[1:]):
        a, au = stages[left]
        b, bu = stages[right]
        if au != bu and not (au == "人" and right == "成交" and bu in ("单", "张", "笔", "份")):
            issues.append(f"{left}与{right}单位不同，请补同口径人数")
            continue
        if b > a:
            issues.append(f"{right}多于{left}，请核对人数、单数和观察期")
            continue
        label = f"{left}→{right}"
        value = f"{_fmt_yuan(round(b / a * 100, 1))}%" if a else "暂无数据"
        metrics.append(dict(label=label, value=value))
        if a:
            rates.append(label + " " + value)
            losses.append((a - b, left, right))
    if total is not None and visitors:
        metrics.append(
            dict(label=f"每{stages[first][1]}{first}投入", value=f"{_fmt_yuan(total / visitors)} 元")
        )
    if total is not None and orders:
        metrics.append(dict(label="平均成交投入", value=f"{_fmt_yuan(total / orders)} 元"))
    summary = "，".join(rates) + "。" if rates else "按同一批客户依次报数，分母为零时不计算比例。"
    if total is not None and orders:
        summary += f"每笔成交分摊 {_fmt_yuan(total / orders)} 元活动投入。"
    if "成交" in stages and stages["成交"][1] != "人":
        summary += "成交按一人一单估算，重复下单请改报去重人数。"
    summary += "还需核对履约成本、退款与本店往期表现，才能判断是否值得继续。"
    verdict, label = "need_inputs", "补齐实数再比较"
    action = "只报同一渠道、同一观察期的数据，暂缺的项目可以跳过。"
    suggestion = None
    if issues:
        verdict, label = "warning", "请核对统计口径"
        summary = "。".join(issues) + "。" + summary
    elif losses:
        check = ""
        lost, left, right = max(losses, key=lambda loss: loss[0])
        verdict, label = "caution", "先对照本店同期数据"
        if lost:
            check = {
                "预约": "抽看未预约的咨询，核对是否说清费用和可约时间。",
                "到店": "核对到场指引、改期和取消记录，再试一次双方同意的提醒。",
                "成交": "抽看未成交的原话，先查需求、报价范围和下一步是否说清。",
                "二购": "先了解首次使用体验，再按实际消费周期安排回访。",
            }[right]
            action = f"{left}到{right}相差 {lost}，先核实这一步。{check}"
        else:
            action = "目前没有观察到人数减少。先核对是否同一批，再与上轮相同渠道比较。"
        # Preserve the legacy two-count card's presentation states as prompts, not causal conclusions.
        if not detailed and visitors and orders is not None:
            if orders / visitors < 0.12:
                verdict, label = "warning", "优先核实进店转化" if first == "到店" else "优先核实咨询转化"
            elif visitors < 10:
                label = "来人偏少，先积累样本" if first == "到店" else "咨询样本少，先观察"
            else:
                verdict, label = "healthy", "已算出本轮比例"
        if visitors and visitors >= 10 and orders is not None and not missing:
            suggestion = dict(name=f"活动复盘经验（{_subject(profile, role)}）", kind="preference",
                              value=f"上次活动{left}至{right}的记录可供下次同渠道复核，观察期结束再比较。" + (check if lost else ""))
    if re.search("文案|标题|主图|话术", text) and re.search("降价|涨价|调价|换渠道|改价|换人群|打折", text):
        summary += "同时改动了多个条件，不能单独归因给内容。"
        action = "同渠道和时段固定价格、人群与库存，只变一处表达。比较每百次曝光的有效咨询和净成交，扣掉退款与履约成本。" + action
        suggestion = None
    return dict(verdict=verdict, verdictLabel=label, summary=summary, metrics=metrics,
                keepActions=["保留渠道、时段和活动条件，便于下轮同口径比较。"],
                adjustActions=[action], missingInputs=missing, missingInputsText="、".join(missing),
                memorySuggestion=suggestion)


def _alliance_partners(profile, role):
    if role == "solo_advisor":
        industry = ((profile or {}).get("industry") or "").strip()
        if industry in INDUSTRY_ALLIANCES and industry == "保险经纪人":
            return INDUSTRY_ALLIANCES[industry]
        return GENERIC_ADVISOR_ALLIANCES
    industry = ((profile or {}).get("industry") or "").strip()
    return INDUSTRY_ALLIANCES.get(industry, GENERIC_STORE_ALLIANCES)


def compute_seasonal_plan(profile=None, role="store_owner", today=None):
    card = business_practice.calendar_card(_subject(profile, role), (profile or {}).get("industry") or "", role, today=today)
    return dict(seasonTheme=card["practice"]["theme"], weekendLabel=card["practice"]["dayLabel"],
                items=card["calendarPlan"], preheatCopy=card["shareTemplate"])


def build_business_diagnosis(query, profile=None, role="store_owner"):
    """Diagnose which of the 4 business rings (traffic / conversion / retention / profit) is stuck."""
    text = (query or "").strip()
    is_solo = role == "solo_advisor"
    subj = _subject(profile, role)

    if re.search(r"不赚钱|亏|毛利|利润|没钱赚", text):
        ring_id = "profit"
        ring_label = "优先排查：利润与定价环"
        summary = f"拿一笔{subj}的常见订单，按实收减去进货、包装、平台和赠品费用，先找出钱花在哪里，再决定要不要调价。"
        questions = [
            "最近成交最多的单子，扣掉进价和赠品后每单实际剩多少毛利？",
            "是不是每次做活动都在给主力款直接打折，缺少高毛利连带项？",
        ]
        next_picks = [
            {"label": "先算清保本账", "mode": "playbook", "query": "想做个优惠活动，先帮我算清保本账不亏本"},
            {"label": "搭三层赚钱货盘", "mode": "playbook", "query": "不想硬打折，帮我搭一套引流款+利润款+连带款的组合套餐"},
            {"label": "5 分钟复盘上轮活动", "mode": "playbook", "query": "活动刚跑完，帮我做个 5 分钟复盘"},
        ]
    elif re.search(r"回头|复购|老客|死群|留不住|来一次", text):
        ring_id = "retention"
        ring_label = "优先排查：复购与老客留存环"
        summary = f"先看买过{subj}的老客里，有多少人到了该再买的时候。只问愿意回访的顾客，上次哪一步还不方便。"
        questions = [
            "上个月成交的客人里，有多少人加上了微信并被一对一跟进过？",
            "最近 30 天内，有没有给老客发过不带硬广的实用提醒或老带新推荐语？",
        ]
        next_picks = [
            {"label": "按周期唤醒老客", "mode": "sales_coach", "query": "老顾客很久没来了，怎么按消费周期自然唤醒回来复购？"},
            {"label": "暖活老客微信群", "mode": "playbook", "query": "老客微信群发完没人说话，推荐一周活跃和群接龙玩法"},
            {"label": "首购到二购", "mode": "sales_coach", "query": "新客第一次买完，怎么让她来第二次？"},
        ]
    elif re.search(r"不买|成交|签单|转化|问完就走|没下文|嫌贵", text):
        ring_id = "conversion"
        ring_label = "优先排查：进店/咨询转化环"
        summary = f"先把{subj}的实物、价格和包含项目摆在一起，记下顾客最常问的一件事。对比相同时段问过以后下单的比例。"
        questions = [
            "最近 10 个问过价或体验过的客人里，卡在“嫌贵”还是“回去想想没下文”的多？",
            "店员或自己被问到比价/犹豫时，有没有留好第 3 天自然回访的由头？",
        ]
        next_picks = [
            {"label": "学“再想想”3 步跟进", "mode": "sales_coach", "query": "顾客说再想想、回去商量没下文，怎么分节奏跟进不打扰？"},
            {"label": "做 3 分钟模拟对练", "mode": "sales_coach", "query": "帮我出几道难缠顾客模拟题，带新人练对客话术"},
            {"label": "帮顾客选", "mode": "sales_coach", "query": "帮顾客选，两款拿不准，要回去商量"},
        ]
    else:
        ring_id = "traffic"
        ring_label = "优先排查：流量与触达环（含四环自查）"
        summary = (
            "先对照本店上周同期，看看是进店或咨询的人少了、问完没买，还是老客没有再来。"
            if not is_solo
            else "先看看最近新咨询、约好下一步和老客主动介绍的数量，哪一项比平时少了？"
        )
        questions = (
            [
                "本周主动咨询的人数和上周比，变化大吗？",
                "聊过但没马上定的人里，3 天内有没有自然跟进过第二次？",
            ]
            if is_solo
            else [
                "这周进店或主动咨询的新客少，还是人进来了但问完就走不买单？",
                "之前买过的老客，最近一个月有没有主动联系过唤醒复购？",
            ]
        )
        next_picks = (
            [
                {"label": "找互补搭档互推", "mode": "playbook", "query": "想找互补行业的个人或渠道搭档做资源互推，怎么自然开口合作"},
                {"label": "做下周蓄水生意日历", "mode": "playbook", "query": "结合接下来两周节点，帮我做一份提前蓄水的生意日历"},
                {"label": "学“再想想”3 步跟进", "mode": "sales_coach", "query": "客户聊完说再想想、已读不回，怎么分节奏跟进不打扰？"},
            ]
            if is_solo
            else [
                {"label": "做三公里异业互推", "mode": "playbook", "query": "想找周边三公里互补门店做异业联盟互推，怎么谈怎么落地"},
                {"label": "做下周蓄水生意日历", "mode": "playbook", "query": "结合接下来两周节点，帮我做一份提前蓄水的生意日历"},
                {"label": "内容获客", "mode": "playbook", "query": "内容获客，怎么把收藏变成有效咨询？"},
            ]
        )
    return {
        "ring": ring_id,
        "ringLabel": ring_label,
        "summary": summary,
        "checkQuestions": questions,
        "nextPicks": next_picks,
    }


def prompt_guidance(skill, mode, query="", profile=None, role="store_owner"):
    """Return extra system prompt guidance for the selected Business Skill."""
    if not skill:
        return ""
    inst = (skill.get("instructions") or {}).get("copy", "").strip()
    qa = (skill.get("instructions") or {}).get("qa", "").strip()
    extra = [f"\n【当前经营方法：{skill['name']}】"]
    if inst:
        extra.append(inst)
    if skill["id"] == "business_offer_economics" and mode == "playbook":
        econ = compute_economics(query, profile)
        if econ.get("metrics"):
            summary_bits = "，".join(f"{m['label']}{m['value']}" for m in econ["metrics"])
            extra.append(f"商家已提供数字测算结果（必须严格沿用，不得改动数字）：{summary_bits}。结论：{econ['summary']}")
        else:
            extra.append("商家尚未提供具体售价或成本，严禁编造毛利率或固定金额，直接给出通俗算账方法并提示补数。")
    elif skill["id"] == "business_sales_followup" and mode == "sales_coach":
        extra.append(
            "可在 JSON 中额外包含可选字段：diagnosis(对象：stage阶段/bottleneck已知条件或待核实项/nextMove下一步方向)，"
            "followUpCadence(最多3条数组，每条含 timing时间点 和 text20-40字可直接发的自然短句)。"
        )
    elif skill["id"] == "business_sales_followup" and mode == "screenshot_reply":
        extra.append(
            "在原有 JSON 字段外，额外包含 diagnosis 对象：{\"stage\":\"当前阶段\",\"bottleneck\":\"原话或待核实条件\",\"nextMove\":\"下一轮自然引导方向(20字内)\"}。"
        )
    elif skill["id"] == "business_reputation_rescue":
        extra.append(
            "如为差评或客诉处理，按「稳情绪→核事实→转私下处理→留体面公开回复」给出话术，严禁未经核实承诺免单、全额退卡或现金赔偿。"
        )
    elif skill["id"] == "business_retention_referral":
        extra.append(
            "如涉及老带新或转介绍，在 JSON 中额外包含 shareTemplate(30-55字中性分享，不冒充体验或许诺好处)。"
        )
    elif skill["id"] == "business_private_group_ops":
        extra.append(
            "在 JSON 中可额外包含 shareTemplate(可直接发进微信群的自愿意向接龙，别虚构福利名额或期限) "
            "和 groupSchedule(最多3条数组，每条含 timing时间点 和 text20-45字群内发言)。"
        )
    elif skill["id"] == "business_campaign_postmortem":
        pm = compute_postmortem(query, profile, role)
        if pm.get("metrics"):
            bits = "，".join(f"{m['label']}{m['value']}" for m in pm["metrics"])
            extra.append(f"商家口述实数测算（必须严格沿用，不得改动数字）：{bits}。诊断：{pm['summary']}")
        else:
            extra.append("商家尚未给出活动实数，严禁编造转化率或花费，直接提示补报到店人数、成交单数与总花费。")
    elif skill["id"] == "business_local_alliance":
        partners = "、".join(_alliance_partners(profile, role))
        extra.append(
            f"优先结合以下互补搭档给出落地步骤：{partners}；并在 JSON 中额外包含 shareTemplate(35-65字发给对方老板/搭档的先利他谈合作开场白)。"
        )
    elif skill["id"] == "business_seasonal_calendar":
        plan = compute_seasonal_plan(profile, role)
        extra.append(
            f"结合当下真实日期节点（{plan['seasonTheme']}，最近周末 {plan['weekendLabel']}），按提前备货、提前3天蓄水与当天承接给出排期，不编造未确认价格。"
        )
    elif skill["id"] == "business_staff_drill":
        extra.append(
            "按新人模拟对练方式输出：sayDirectly 为销冠自然示范回复，caution 点出新人最容易说错的坑与合规边界，绝不教新人编造折扣或疗效承诺。"
        )
    elif skill["id"] == "business_diagnosis":
        extra.append(
            "按「进店人少（流量）→ 进店不买（转化）→ 买一次不来（复购）→ 卖得多不赚钱（利润）」四环定位当前卡点，用大白话给 2 个自查问题和 3 个立即可做动作。"
        )
    if qa:
        extra.append(f"核对要求：{qa}")
    return "\n".join(extra)


def _is_package_query(query):
    return bool(re.search(r"货盘|套餐|组合|钩子品|引流款|利润款|连带|储值|次卡|定价格|定价", query or ""))


def _is_upsell_query(query):
    return bool(re.search(r"升单|办卡|转正价|体验券|团购转正|连带|加购|推高价", query or ""))


def _is_praise_query(query):
    return bool(re.search(r"好评|点评|打卡|美团评价|大众点评|晒单", query or "")) and not re.search(
        r"差评|投诉|客诉|退卡|退款|不满意|发火|生气|上菜慢|菜上慢", query or ""
    )


def _is_referral_query(query):
    return bool(re.search(r"老带新|转介绍|介绍朋友|带朋友|裂变", query or ""))


def _subject(profile, role):
    product = public_evidence(((profile or {}).get("product") or "").strip())
    if product:
        return product
    industry = ((profile or {}).get("industry") or "").strip()
    for key, label in (
        ("茶叶 / 普洱", "普洱茶"),
        ("按摩 / 针灸 / 养生", "调理项目"),
        ("火锅 / 餐饮", "招牌菜品"),
        ("保险经纪人", "保障方案"),
    ):
        if key == industry:
            return label
    return industry or ("专业服务" if role == "solo_advisor" else "主力产品")


def _cycle_hint(profile):
    industry = ((profile or {}).get("industry") or "").strip()
    return INDUSTRY_CYCLES.get(industry, ("30 天左右", "上次消费用完或换季时"))


def _referral(subject, profile):
    brief = brief_for((profile or {}).get("industry"))
    question = brief.choice if brief else "你最看重哪一点？"
    return f"如果你正好在了解{subject}，{question} 可以按自己的需要问问细节和价格，多比较再定。"


def synthesize_card(skill, mode, query, profile, role, risk_level):
    """Deterministic, zero-hallucination Business Skill card for offline or fallback paths."""
    if not skill:
        return None
    subj = _subject(profile, role)
    is_solo = role == "solo_advisor"
    sid = skill["id"]

    if skill.get("action") in business_playbooks.CASES:
        return business_playbooks.card_for(skill["action"], query, subj, role, (profile or {}).get("industry", ""))
    if sid == business_audit.SKILL:
        return {"title": business_audit.LABEL, "practice": business_audit.state(*business_audit.parse(query))}
    if sid == business_practice.CALENDAR:
        return business_practice.calendar_card(subj, (profile or {}).get("industry") or "", role, query)
    if sid == business_practice.DRILL:
        return business_practice.drill_card(query, subj, role)
    if skill.get("action") and skill["action"] != "review":
        return business_actions.card_for(skill["action"], skill["preferredMode"], query, profile, role, subj)
    if sid == "business_offer_economics" and mode == "playbook":
        econ = compute_economics(query, profile)
        if _is_package_query(query):
            if is_solo:
                card = {
                    "title": f"{subj}三层服务组合：先轻体验再深服务",
                    "highlight": f"把{subj}拆成轻体验、主力正价和周期回访三层，客户更好下决心，也不用乱降价。",
                    "steps": [
                        f"做一项 10 分钟{subj}免费小诊断，只解决客户眼下最急的一个疑问。",
                        "主力服务保持透明正价不乱降价，用清晰交付清单把价值讲明白。",
                        "服务完成后约好周期回访，让老客户自然续单并愿意介绍朋友。",
                    ],
                    "costEstimate": econ["summary"],
                    "safetyAndCompliance": "提前说清免费体验与正式收费服务的边界，所有价格和交付范围书面确认，不做夸大保证。",
                    "optionalMaterials": ["三层服务介绍话术", "朋友圈说明配文", "服务价目表", "个人名片"],
                    "economicsCheck": econ,
                    "evidenceNote": "基于「体验款 + 主力款 + 续约款」服务货盘通用方法生成。",
                }
            else:
                card = {
                    "title": f"不硬打折的{subj}三层货盘组合",
                    "highlight": f"把货拆成引流体验款、主力利润款和收银台连带款，既能请人进门又能守住毛利。",
                    "steps": [
                        f"挑 1 款成本低的{subj}体验装摆在门口或团购首页，专门请新客进门。",
                        "主力利润款不硬打折，改用买主力送小件或体验满意后推荐，守住毛利。",
                        "收银台放 1–2 款低门槛小件或抵用券，结账顺口提醒一句拉高客单。",
                    ],
                    "costEstimate": econ["summary"],
                    "safetyAndCompliance": "套餐组合和加购门槛提前标清原价、组合价、有效期和每日限量，避免现场说不清。",
                    "optionalMaterials": ["店员推荐组合话术", "套餐海报", "店内价签/台卡", "朋友圈配文"],
                    "economicsCheck": econ,
                    "evidenceNote": "基于实体门店「引流款+利润款+连带款」货盘结构方法生成。",
                }
            return card

        return {
            "title": f"{subj}活动先算清保本线，再决定要不要发券",
            "highlight": f"做{subj}活动前先锁死每天限量和单份成本，算清保本单数再发券，避免人多了反而亏本。",
            "steps": [
                "先写下主力品售价和成本，确保单份赠品或立减明显低于单单毛利。",
                f"把优惠改成满额享福利或限量送{subj}小样，设好每天限量锁死支出。",
                "先按小限量试跑 2 天，打烊记下送出几份、多卖几单，划算再加量。",
            ],
            "costEstimate": econ["summary"],
            "safetyAndCompliance": "海报和店内台卡必须写明每天限量、适用时段、最低消费门槛和不可与其他优惠同享。",
            "optionalMaterials": ["员工引导话术", "活动海报", "收银台桌牌", "朋友圈预告配文"],
            "economicsCheck": econ,
            "evidenceNote": "基于门店活动盈亏测算方法生成，未编造商家售价与毛利。",
        }

    if sid == "business_sales_followup" and mode == "sales_coach":
        if _is_upsell_query(query):
            return {
                "title": f"{subj}体验后自然升单话术",
                "sayDirectly": f"您刚才体验下来觉得还顺手吗？如果平时用得上，正价组合算下来更省心，今天不急着定，我先把两款差别帮您比清楚。",
                "whyExplain": "先确认顾客当下满意的感受，再把选择权交给对方，不像硬推办卡。",
                "followUp": "您平时大概隔多久会用一次，还是更想先单次试试？",
                "caution": "绝不在顾客刚进店或还没体验完时硬推高价/办卡；具体折扣或权益须按本店实际核实。",
                "diagnosis": {
                    "stage": "体验后升单/连带窗口",
                    "bottleneck": "怕被强行推销、拿不准正价是否真适合自己",
                    "nextMove": "先问体验感受，再按使用频率对比单次与组合",
                },
                "followUpCadence": [
                    {"timing": "体验刚结束（最佳时机）", "text": f"您今天觉得哪块最合心意？如果常需要，我把正价或组合的条件给您看一眼，合适再说。"},
                    {"timing": "结账顺口连带", "text": f"顺便提一句，搭配平时常配的小件一起带回去会省事不少，需要我给您拿一份看看吗？"},
                    {"timing": "第 3 天回访", "text": f"上次体验完回去感觉怎么样？有啥拿不准的细节随时问我，不用客气。"},
                ],
                "evidenceNote": "基于低压力升单与连带沟通方法生成。",
            }
        return {
            "title": "顾客说再想想 · 分节奏自然跟进",
            "sayDirectly": "好，您慢慢考虑。需要我把要比较的地方列成一条短消息吗？",
            "whyExplain": "先撤掉压迫感，等对方同意再补充资料。",
            "followUp": "您想先核对哪一点？",
            "caution": "不要连环追问“考虑好了吗”，也不要编造“只剩最后一个名额”等虚假紧迫感。",
            "diagnosis": {
                "stage": "犹豫观望 / 已读不回",
                "bottleneck": "没回复无法判断原因，先看对方是否同意再联系",
                "nextMove": "未获同意就停，按对方需要补充依据",
            },
            "followUpCadence": [
                {"timing": "顾客还在聊时", "text": "您慢慢考虑，要不要我把需要核对的条件列一下？"},
                {"timing": "同意再联系时", "text": f"选{subj}时，您最想先比较哪一点？"},
                {"timing": "对方暂缓时", "text": "好的，我先不打扰了，您有需要再找我。"},
            ],
            "evidenceNote": "基于跨行业多轮跟进节奏方法生成。",
        }

    if sid == "business_reputation_rescue":
        if _is_praise_query(query):
            if mode == "playbook":
                return {
                    "title": f"结账满意瞬间 · 顺手邀真实好评",
                    "highlight": f"不在刚进门就求好评，只在客人夸{subj}不错时顺口提一句，把口碑攒成活招牌。",
                    "steps": [
                        "收银台摆一张清爽小桌牌，只写一句话和二维码，不放花哨返现标语。",
                        "顾客主动夸满意时顺口笑问：方便在点评帮咱留句真实感受吗？",
                        "每晚花 3 分钟认真回复当天每条评价，带细节致谢给新客看。",
                    ],
                    "costEstimate": "只需印几张收银台桌牌或小卡片（约 10–30 元），几乎零持续成本。",
                    "safetyAndCompliance": "严禁刷单或强迫顾客给五星，遵守各平台评价规范；若设打卡小礼须如实写明规则。",
                    "optionalMaterials": ["结账邀好评话术", "收银台桌牌", "朋友圈晒好评配文"],
                    "evidenceNote": "基于门店自然口碑积累方法生成。",
                }
            return {
                "title": "结账/满意后自然邀好评话术",
                "sayDirectly": "谢谢您来体验！要是方便的话，能不能在平台上帮咱们留一句真实体验？小店靠口碑吃饭，您的实在话特别帮得上忙。",
                "whyExplain": "抓住顾客刚夸完的瞬间，把“求好评”变成“请老客帮个顺手小忙”，自然不讨厌。",
                "followUp": "另外今天还有哪一点您觉得咱们能做得更好，直接跟我说就行。",
                "caution": "不要强硬要求必须给五星，不要在顾客赶时间或有不满时硬邀好评。",
                "diagnosis": {
                    "stage": "消费满意峰值",
                    "bottleneck": "尚不清楚对方是否愿意公开分享",
                    "nextMove": "顺手递上二维码/桌牌，同时虚心听一句改进建议",
                },
                "evidenceNote": "基于门店自然邀好评沟通方法生成。",
            }

        if mode == "playbook":
            return {
                "title": "差评与客诉 4 步体面灭火流程",
                "highlight": "遇到差评先稳住情绪、核事实转私聊妥善处理，再留一条体面公开回复给新客看。",
                "steps": [
                    "看到差评 10 分钟内先接情绪致歉，绝不在评论区和顾客争辩或甩锅。",
                    "核对订单与服务记录，邀顾客私聊或电话沟通，按授权给合理补救。",
                    "处理妥当后在评论区留一条真诚改进说明，不泄露顾客隐私，给新客看。",
                ],
                "costEstimate": "关键在响应速度和沟通态度，补救方案严格按门店实情和老板授权控制，不盲目承诺。",
                "safetyAndCompliance": "未经核实绝不公开承诺免单、全额退卡或医疗/理赔赔付；严禁泄露顾客姓名、手机号等隐私。",
                "optionalMaterials": ["员工客诉安抚话术", "公开回复参考模板"],
                "evidenceNote": "基于门店口碑维护与客诉处理通用方法生成。",
            }

        return {
            "title": "差评 / 客诉先稳情绪再核事实",
            "sayDirectly": "很抱歉这次体验让您失望了。方便私下说说具体发生在哪一步吗？我先核对记录，再说明能怎么处理。",
            "whyExplain": "先认体验不好、不争对错，把情绪冲突从公开场合转到一对一核实，最容易降温。",
            "followUp": "您方便告诉我大概是哪一单或哪一步让您不顺心吗？我立刻查清楚。",
            "caution": "未与老板核实前，不要擅自承诺免单、全额退卡或现金赔偿；公开回复切勿泄露顾客隐私。",
            "diagnosis": {
                "stage": "客诉 / 差评灭火",
                "bottleneck": "事实和补救权限仍需核对，注意保护顾客隐私",
                "nextMove": "先降温转私下核实，再按本店实际权限给替代方案",
            },
            "actionChecklist": [
                "先接住情绪致歉，绝不反驳、讽刺或指责顾客。",
                "核对具体订单与事实细节，把沟通转到私聊/电话处理。",
                "按本店确认的方案妥善收尾，公开区留一句真诚改进说明给新客看。",
            ],
            "evidenceNote": "基于客诉 4 步降温与公开口碑保护方法生成。",
        }

    if sid == "business_retention_referral":
        cycle_days, _ = _cycle_hint(profile)
        if _is_referral_query(query):
            share_tpl = _referral(subj, profile)
            if mode == "sales_coach":
                return {
                    "title": "峰值时刻低尴尬开口邀转介绍",
                    "sayDirectly": f"如果身边有朋友正好在了解{subj}，您愿意的话，可以转给他自己比较。不用发朋友的联系方式。",
                    "whyExplain": "把“帮我拉客”变成“帮你朋友省心避坑”，老客开口既有面子又不尴尬。",
                    "followUp": "顺手给您留了一段短推荐语，以后有朋友问起您直接转发省得自己打字。",
                    "caution": "不要在服务还没让老客满意前开口要转介绍，未确认前不擅自承诺返现或具体立减。",
                    "shareTemplate": share_tpl,
                    "diagnosis": {
                        "stage": "老客满意峰值 · 转介绍触发",
                        "bottleneck": "先确认真实体验和分享意愿",
                        "nextMove": "强调“先帮朋友避坑不硬推”，并递上现成转发语",
                    },
                    "evidenceNote": "基于峰值时刻低尴尬转介绍方法生成。",
                }
            return {
                "title": f"峰值时刻老带新：帮朋友挑{subj}少踩坑",
                "highlight": f"确认老客愿意分享后，给朋友一条能自己判断{subj}是否合适的消息。",
                "steps": [
                    "只对已经复购或明确夸过满意的老客开口，不搞群发拉人广告。",
                    f"给出{subj}的实际条件和适用场景，邀请对方用自己的话分享。",
                    "让朋友自己决定是否联系。分别记录自愿咨询、到店和成交，不收集朋友名单。",
                ],
                "costEstimate": "先算接待工时，若有赠礼再按实际核销计入成本。",
                "safetyAndCompliance": "提前写清参与时段、有效期限和老客感谢礼上限，不搞多级返佣或夸大宣传。",
                "optionalMaterials": ["老客私发话术", "朋友圈预告配文", "活动海报", "优惠券"],
                "shareTemplate": share_tpl,
                "evidenceNote": "基于老客口碑转介绍方法生成。",
            }

        # Retention / sleeping customer wake-up
        if mode == "playbook":
            return {
                "title": f"按{cycle_days}消费周期唤醒沉睡老客",
                "highlight": f"把{cycle_days}当作复查参考，先核对实际使用和联系许可，再谈是否需要补充。",
                "steps": [
                    f"核对上次交付与约定提醒时间。超出 {cycle_days} 也不代表已用完。",
                    f"发一条简短实用提醒或新货实拍，像老朋友打招呼，先别急着催单。",
                    "有问题先解决。对方愿意时再约下一步，未回复就停。",
                ],
                "costEstimate": "每天花 15 分钟一对一发 5–10 位老客，几乎零物料花费；若配老客到店小礼，设好上限即可。",
                "safetyAndCompliance": "绝不频繁打扰或群发广告，对方回复没需求时礼貌收尾，保持长期好感。",
                "optionalMaterials": ["一对一老客唤醒话术", "朋友圈预告配文", "老客回馈优惠券"],
                "evidenceNote": f"结合{subj}常见复购周期（{cycle_days}）生成。",
            }

        return {
            "title": f"沉睡老客自然唤醒（约 {cycle_days} 周期）",
            "sayDirectly": f"上次的{subj}还合心意吗？如果有哪里不合适，您愿意的话可以跟我说说。",
            "whyExplain": "用符合行业周期的实用提醒当开场白，不带硬广味，老客更愿意回消息。",
            "followUp": "要是最近正好快用完了或想换换口味，随时跟我说一声我提前给您留意。",
            "caution": "一对一按老客实际情况发，别用群发助手带称呼错误；未确认前不擅自承诺老客折扣。",
            "diagnosis": {
                "stage": f"老客复购唤醒（建议节奏：{cycle_days}）",
                "bottleneck": "久未购买的原因未知，先核对使用体验和回访许可",
                "nextMove": "先送一条当下用得上的提醒，建立对话后再看需求",
            },
            "followUpCadence": [
                {"timing": "约定回访时", "text": f"想问问上次的{subj}怎么样，有需要解决的地方吗？"},
                {"timing": "反馈不合适时", "text": "方便说说在哪一步遇到问题吗？我先跟您核对一下。"},
                {"timing": "明确有需要时", "text": "您想沿用上次的选择，还是有哪里想换一换？"},
            ],
            "evidenceNote": f"基于{subj}周期复购唤醒方法生成。",
        }

    if sid == "business_private_group_ops":
        group_name = "客户交流群" if is_solo else "熟客微信群"
        brief = brief_for((profile or {}).get("industry"))
        scene = promotion_for(query, (profile or {}).get("industry", ""), subj, solo=is_solo)
        if "茶叶" in (profile or {}).get("industry", "") and not re.search("浓|淡|冲泡|茶具|送|礼物", query):
            scene = None
        choice = scene.question if scene else brief.choice if brief else "大家更想看怎么选，还是平时怎么用？"
        prompt = scene.topic if scene and not scene.topic.endswith("？") else f"聊聊{subj}吧"
        useful = scene.tip if scene else choice
        solitaire = f"【{subj}话题接龙】{useful}\n想具体聊哪一步？自愿接一句，只收集兴趣，不算下单。\n1. "
        schedule = [
            {"timing": "周初 · 先问喜好", "text": prompt + "。" + choice},
            {"timing": "有回应再接龙", "text": solitaire},
            {"timing": "试过再问", "text": "试完以后，哪一点跟原先想的不一样？愿意的话可以聊聊。"},
        ]
        if mode == "sales_coach":
            return {
                "title": f"{group_name}自然接龙与暖群发言",
                "sayDirectly": schedule[0]["text"],
                "whyExplain": "先用一个具体选择了解兴趣，没回应就停。",
                "followUp": "愿意展开聊聊的话，你一般在什么场合用？",
                "caution": "意向不等于订单，不要公开收集联系方式。",
                "groupSchedule": schedule,
                "shareTemplateLabel": "可直接发进群的接龙模板",
                "shareTemplate": solitaire,
                "diagnosis": {
                    "stage": f"{group_name}日常活跃",
                    "bottleneck": "发硬广没人理，发得太勤又容易被退群或免打扰",
                    "nextMove": "先试一次投票，有回应再继续",
                },
                "evidenceNote": "基于门店/顾问熟客微信群低打扰运营方法生成。",
            }
        return {
            "title": f"{group_name}一周 3 节奏：暖群加接龙",
            "highlight": f"在{group_name}先问一个好回答的问题，再按真实兴趣决定是否接龙。",
            "steps": [
                scene.visual + "。" if scene else f"发一张{subj}实拍，先问一个选择题。",
                "有人感兴趣再发意向接龙，不安排店员冒充顾客。",
                "周末回应实际问题。分开看参与、主动咨询和成交人数，无回应就停。",
            ],
            "costEstimate": "记录答疑时间和实际物料支出，先试一轮再决定是否继续。",
            "safetyAndCompliance": "不在群里收电话和地址。真要开团，先核实价格、限量、截止时间和交付方式，再单独请顾客确认。",
            "optionalMaterials": ["群内接龙文案", "进群扫码桌牌", "群福利海报", "朋友圈预告配文"],
            "groupSchedule": schedule,
            "shareTemplateLabel": "可直接发进群的接龙模板",
            "shareTemplate": solitaire,
            "evidenceNote": "基于客户微信群一周三节奏活跃方法生成。",
        }

    if sid == "business_campaign_postmortem" and mode == "playbook":
        pm = compute_postmortem(query, profile, role)
        card = {
            "title": f"{subj} · 分段复盘",
            "highlight": ("两组分开看，先核对全额退款，再比较有效咨询到净成交的比例。"
                          if _GROUP.search(query) else "同一批客户从咨询到二购，按实际发生的环节比较。暂缺的数字留空。"),
            "businessAction": {"kind": "review", "scripts": [], "drafts": [],
                               "watch": "下轮只改一项，记录到店、实际付款和退款。"},
            "postmortem": pm,
            "evidenceNote": "基于商家实数口述复盘方法生成，未编造转化率或花费。",
        }
        if pm.get("memorySuggestion"):
            card["memorySuggestion"] = pm["memorySuggestion"]
        return card

    if sid == "business_local_alliance":
        partners = _alliance_partners(profile, role)
        partner_str = "、".join(partners)
        opener = f"您好，我是做{subj}的。想了解一下，您的客户有没有这方面的需要？如果合适，可以先聊聊怎么配合、各自负责什么，再决定要不要试一次。"
        opener_label = "发给渠道搭档的合作开场白" if is_solo else "发给邻居老板的谈合作开场白"
        if mode == "sales_coach":
            return {
                "title": "找互补搭档谈异业合作开场白",
                "sayDirectly": opener,
                "whyExplain": "先确认双方服务能否互补，再约定适用范围与费用。",
                "followUp": "您看咱们先小批量互放 20 份试跑两周，有效果再长期合作怎么样？",
                "caution": "提前说清各自承担的体验成本、有效期和核销方式，不画大饼也不擅自承诺分成。",
                "alliancePartners": partners,
                "shareTemplateLabel": opener_label,
                "shareTemplate": opener,
                "diagnosis": {
                    "stage": "异业互推破冰",
                    "bottleneck": "一上来谈分成或要客户名单容易被拒，需要“先利他、低门槛试跑”",
                    "nextMove": "先挑周边 3 家客群一致的互补搭档，小批量互放体验券试跑",
                },
                "evidenceNote": "基于本地互补异业合作破冰方法生成。",
            }
        return {
            "title": (
                f"找互补渠道搭档互推{subj}"
                if is_solo
                else f"三公里异业互推：{subj}联名体验券"
            ),
            "highlight": (
                f"挑客群一致但不抢单的互补搭档（如{partners[0]}），先送体验权益做顺手人情再互推。"
                if is_solo
                else f"找周边不抢单的邻居门店（如{partners[0]}），互放免费小体验券，把对方熟客请进门。"
            ),
            "steps": [
                f"优先挑 3 类客群一致但不竞争的搭档：{partner_str}。",
                "先核对需求是否互补，约定双方能承担的费用和交付条件。",
                "先印 30–50 张带有效期和店铺标记的联名券试跑两周，按到店核销数看效果。",
            ],
            "costEstimate": "按印制报价、核销份数和单次履约成本核算，比较新增成交能否覆盖。",
            "safetyAndCompliance": "联名券必须写清有效期、适用时段、每日限量和核销方，避免双方客人产生误会。",
            "optionalMaterials": ["谈合作开场话术", "联名优惠券", "前台合作桌牌", "朋友圈联动配文"],
            "alliancePartners": partners,
            "shareTemplateLabel": opener_label,
            "shareTemplate": opener,
            "evidenceNote": "基于本地三公里异业联盟引流方法生成。",
        }

    if sid == "business_diagnosis":
        diag = build_business_diagnosis(query, profile, role)
        if mode == "sales_coach":
            return {
                "title": f"一句话生意诊断 · {diag['ringLabel']}",
                "sayDirectly": diag["summary"],
                "whyExplain": "先分清卡在流量、转化、复购还是利润，再挑 1 个最值动作下手，比盲目打折更省钱。",
                "followUp": diag["checkQuestions"][0],
                "caution": "诊断仅作经营梳理，实际动作请结合本店成本、毛利和人力实情确认。",
                "businessDiagnosis": diag,
                "evidenceNote": "基于「流量→转化→复购→利润」四环诊断方法生成。",
            }
        return {
            "title": f"生意四环诊断 · {diag['ringLabel']}",
            "highlight": "先别急着盲目降价印海报！用 2 个问题锁定卡在流量、转化、复购还是利润，对症下手。",
            "steps": [
                "先花 10 秒回答下面 2 个自查问题，确认眼下最痛的一环。",
                "只从下面 3 个对症动作里挑 1 个先跑 3 天，别同时开太多活动分散精力。",
                "跑完后花 5 分钟报实数做复盘，跑通了再固定成每月常备玩法。",
            ],
            "costEstimate": "先诊断再动手，省下盲目印传单和硬打折的冤枉钱，零额外门槛。",
            "safetyAndCompliance": "涉及优惠、赠品或行业宣传前，仍须按本店实际毛利与合规要求核对条件。",
            "optionalMaterials": ["对症话术", "活动海报", "店内桌牌"],
            "businessDiagnosis": diag,
            "evidenceNote": "基于「流量→转化→复购→利润」四环诊断方法生成。",
        }

    return None


def enrich_card(card, skill, mode, query, profile, role, ground_fn=None):
    """Attach Business Skill metadata and deterministic structured aids onto a consult card."""
    if not skill or not isinstance(card, dict):
        return card
    out = dict(card)
    out["businessSkill"] = {
        "id": skill["id"],
        "name": skill["name"],
        "badge": {"decision": "顾客决策", "stop": "停止联系", "second": "首购与二购"}.get(
            skill.get("action"), skill.get("badge") or skill["name"]),
        "version": skill["version"],
    }
    sid = skill["id"]
    if scenario := business_playbooks.CASES.get(skill.get("action")):
        out["businessSkill"]["badge"] = scenario["group"]
        return out

    if sid == "business_offer_economics" and mode == "playbook":
        if not out.get("economicsCheck"):
            out["economicsCheck"] = compute_economics(query, profile)

    if sid == "business_sales_followup" and mode == "screenshot_reply":
        if not isinstance(out.get("diagnosis"), dict) or not out["diagnosis"].get("bottleneck"):
            out["diagnosis"] = {
                "stage": "微信沟通推进",
                "bottleneck": out.get("customerConcern") or "客户还在对比核实细节",
                "nextMove": out.get("followUp") or "先确认最在意的一项条件，再给下一步选项",
            }

    if sid == "business_retention_referral" and _is_referral_query(query) and not out.get("shareTemplate"):
        subj = _subject(profile, role)
        out["shareTemplateLabel"] = "可自愿转给朋友的参考语"
        out["shareTemplate"] = _referral(subj, profile)

    if sid == "business_campaign_postmortem" and mode == "playbook":
        if not out.get("postmortem"):
            pm = compute_postmortem(query, profile, role)
            out["postmortem"] = pm
            if pm.get("memorySuggestion") and not out.get("memorySuggestion"):
                out["memorySuggestion"] = pm["memorySuggestion"]

    if sid == "business_local_alliance" and not out.get("alliancePartners"):
        out["alliancePartners"] = _alliance_partners(profile, role)
        out.setdefault(
            "shareTemplateLabel",
            "发给渠道搭档的合作开场白" if role == "solo_advisor" else "发给邻居老板的谈合作开场白",
        )

    if sid == "business_private_group_ops" and out.get("shareTemplate"):
        out.setdefault("shareTemplateLabel", "可直接发进群的接龙模板")

    if sid == "business_diagnosis" and not out.get("businessDiagnosis"):
        out["businessDiagnosis"] = build_business_diagnosis(query, profile, role)

    if ground_fn:
        if out.get("drillPack"):
            out["sayDirectly"] = ground_fn(out["sayDirectly"])
        if isinstance(out.get("followUpCadence"), list):
            cleaned = []
            for step in out["followUpCadence"][:3]:
                if not isinstance(step, dict) or not step.get("text"):
                    continue
                txt = ground_fn(step["text"])
                if txt:
                    cleaned.append({"timing": str(step.get("timing") or "下一步")[:24], "text": txt})
            if cleaned:
                out["followUpCadence"] = cleaned
            else:
                out.pop("followUpCadence", None)
        if isinstance(out.get("groupSchedule"), list):
            cleaned_g = []
            for step in out["groupSchedule"][:3]:
                if not isinstance(step, dict) or not step.get("text"):
                    continue
                txt = ground_fn(step["text"])
                if txt:
                    cleaned_g.append({"timing": str(step.get("timing") or "群节奏")[:24], "text": txt})
            if cleaned_g:
                out["groupSchedule"] = cleaned_g
            else:
                out.pop("groupSchedule", None)
        if isinstance(out.get("shareTemplate"), str) and out["shareTemplate"]:
            grounded = ground_fn(out["shareTemplate"])
            if grounded:
                out["shareTemplate"] = grounded
            else:
                out.pop("shareTemplate", None)
        if isinstance(out.get("diagnosis"), dict):
            diag = {}
            for k in ("stage", "bottleneck", "nextMove"):
                val = out["diagnosis"].get(k)
                if isinstance(val, str) and val.strip():
                    g = ground_fn(val.strip()) if k == "nextMove" else val.strip()
                    if g:
                        diag[k] = g[:60]
            if diag:
                out["diagnosis"] = diag
            else:
                out.pop("diagnosis", None)

    return out
