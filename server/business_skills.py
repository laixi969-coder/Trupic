"""Runtime router and deterministic helpers for TruPic's Business Skills library.

Business Skills run on Track A (daily consult allowance, zero production credits) and cover
commercial strategy, unit-economics checks, multi-round sales follow-up, reputation/complaint
handling, and retention/referral workflows. They honor Admin toggles/versions from
`server/skill_library.py` and strictly preserve fact-grounding and L1/L2/L3 compliance.
"""

import copy
import datetime as dt
import math
import re

from . import business_actions, business_playbooks, business_todos
from .business_playbooks import RAW_SKILLS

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
                    "title": f"TruPic 经营方法库 · {item.get('priority', 'P0')}",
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


def compute_postmortem(query, profile=None, role="store_owner"):
    """Keep denominators separate. A missing step, a zero and a conflicting number differ."""
    text = query or ""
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
    """Build a real-date 14-day business calendar & pre-warming schedule."""
    now_d = today or dt.date.today()
    month = now_d.month
    if month in (3, 4, 5):
        season_theme = "春季焕新与周末踏青节点"
    elif month in (6, 7, 8):
        season_theme = "夏季清凉与晚间休闲节点"
    elif month in (9, 10, 11):
        season_theme = "秋季换季养护与礼赠节点"
    else:
        season_theme = "冬季暖身与年底囤货送礼节点"

    days_to_sat = (5 - now_d.weekday()) % 7
    if days_to_sat < 2:
        days_to_sat += 7
    next_sat = now_d + dt.timedelta(days=days_to_sat)
    preheat_d = next_sat - dt.timedelta(days=3)
    sat_label = f"{next_sat.month}月{next_sat.day}日（周六）"
    preheat_label = f"{preheat_d.month}月{preheat_d.day}日"

    if now_d.day <= 10:
        payday_label = "本月中旬发薪后周末"
    elif now_d.day <= 22:
        payday_label = "月底发薪与跨月窗口"
    else:
        payday_label = "下月初 1–5 号焕新窗口"

    subj = _subject(profile, role)
    is_solo = role == "solo_advisor"
    items = [
        {
            "window": f"今天至 {preheat_label} · 备货与定门槛",
            "text": (
                f"围绕{season_theme}，选 1 个大家最关心的{subj}具体话题，准备好 10 分钟体验清单和每日名额上限。"
                if is_solo
                else f"围绕{season_theme}，定好 1 款低成本{subj}体验款和每日限量份数，先算清保本线再印物料。"
            ),
        },
        {
            "window": f"{preheat_label} · 提前 3 天蓄水预热",
            "text": (
                f"在朋友圈和老客微信群发一条实在预告，说明 {sat_label} 开放的体验/答疑名额，先接住熟客预约。"
                if is_solo
                else f"在朋友圈和熟客群发一条实拍预告，提前说明 {sat_label} 的到店小体验与限量规则，先蓄一波到店人流。"
            ),
        },
        {
            "window": f"{sat_label} 及 {payday_label} · 当天承接与复购",
            "text": (
                f"活动当天专注体验和答疑，聊完顺手约好下次回访；趁{payday_label}把老客转介绍接上。"
                if is_solo
                else f"周末当天把进店客人顺手加到门店微信，紧接着借{payday_label}发一次老客回馈，把新客留成回头客。"
            ),
        },
    ]
    preheat_copy = (
        f"最近正赶上{season_theme}，很多朋友在问{subj}怎么挑不踩坑。这周 {sat_label} 我空出几个名额免费帮大家把把关，不强推成交，有需要的直接私我留位置。"
        if is_solo
        else f"赶上{season_theme}，店里刚备好这一批{subj}，{sat_label} 准备了免费小体验和熟客福利（每天限量，先到先得）。周末顺路欢迎来坐坐试试看。"
    )
    return {
        "seasonTheme": season_theme,
        "weekendLabel": sat_label,
        "paydayLabel": payday_label,
        "items": items,
        "preheatCopy": preheat_copy,
    }


def build_business_diagnosis(query, profile=None, role="store_owner"):
    """Diagnose which of the 4 business rings (traffic / conversion / retention / profit) is stuck."""
    text = (query or "").strip()
    is_solo = role == "solo_advisor"
    subj = _subject(profile, role)

    if re.search(r"不赚钱|亏|毛利|打折|利润|没钱赚", text):
        ring_id = "profit"
        ring_label = "优先排查：利润与定价环"
        summary = f"卖得动却留不下钱，多半是只会硬打折或赠品没设上限。先把{subj}的单单毛利和三层货盘理清，再谈做活动。"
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
        summary = f"只靠拉新越做越累。把买过{subj}的熟客按消费周期唤醒、把微信群暖起来，稳住基本盘最省钱。"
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
        summary = f"有人问、有人进店却不下单，关键不在再花钱买流量，而在把{subj}的顾虑接住、把“再想想”跟住。"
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


def _build_drill_pack(query, profile, role):
    subj = _subject(profile, role)
    text = (query or "").strip()
    is_solo = role == "solo_advisor"

    if re.search(r"退卡|退款|差评|投诉|不满", text):
        scenario = "高难对练 · 顾客生气要求退卡/退款"
        customer = "你们这太坑了，我体验完觉得不值，现在就要全额退！"
        wrong = "「买的时候都写清楚不退的，你自己没看清！」（直接顶撞立刻升级投诉）"
        demo = "先消消气，让您心里不舒服确实是我们没照顾到位。咱们先坐下把刚才哪一步让您不满意核对清楚，我马上按店里流程认真给您处理妥当。"
        follow = "您方便跟我说说具体是哪一环没达到您的预期吗？"
    elif re.search(r"推销|办卡|体验", text):
        scenario = "高频对练 · 顾客一进门就说“别推销办卡”"
        customer = "我今天就只想试这一次，你们别跟我推销办卡啊！"
        wrong = "「放心绝对不推，不过我们办卡真的很划算你听我说完……」"
        demo = "放心，今天绝不给您推任何卡，您就舒舒服服体验这一次。体验完觉得顺手以后再来，拿不准也随时问我就行。"
        follow = "您今天主要是想先解决哪一块的不舒服，还是先随便感受一下？"
    elif re.search(r"再想想|考虑|商量", text):
        scenario = "高频对练 · 顾客聊完说“我回去再想想”"
        customer = "行，我了解差不多了，回去再想想吧。"
        wrong = "「别想了今天最后一天优惠，明天就恢复原价了！」（编造紧迫感招反感）"
        demo = "好，您慢慢考虑完全不着急。我先把您刚才最在意的两点差别整理成短消息发您，回头方便时随时翻看。"
        follow = "您现在最拿不准的，主要是预算、细节还是想和家里商量一下？"
    else:
        scenario = "必考对练 · 顾客拿手机比价说“网上便宜一半”"
        customer = f"你这{subj}看着和网上差不多，人家网上便宜一半呢！"
        wrong = "「网上全是假货劣质品，贪便宜肯定上当！」（贬低顾客眼光和网购）"
        demo = f"您买{subj}多比比价很正常。光看图片确实像，咱们这边能当面看细节、试感受，您把最关心的条件核对清楚，觉得踏实再定。"
        follow = "您方便给我看看您看中的那款吗？我帮您把规格和售后逐项对一对。"

    questions = [
        {"label": "练：网上便宜一半", "mode": "sales_coach", "query": "模拟顾客对练：顾客拿手机比价说网上便宜一半怎么接？"},
        {"label": "练：别推销办卡", "mode": "sales_coach", "query": "模拟顾客对练：顾客说只体验一次别推销办卡怎么接？"},
        {"label": "练：生气要退卡/差评", "mode": "sales_coach", "query": "模拟顾客对练：顾客体验不满意生气要退卡怎么安抚？"},
    ]
    if is_solo:
        questions[1] = {"label": "练：回去再想想", "mode": "sales_coach", "query": "模拟客户对练：客户聊完说回去再想想怎么自然接？"}

    return {
        "scenarioTitle": scenario,
        "customerLine": customer,
        "wrongReply": wrong,
        "sayDirectly": demo,
        "followUp": follow,
        "drillChecklist": [
            "第 1 句先接住情绪或肯定顾客做法，绝不反驳顶嘴。",
            "只讲本店已核实的商品、体验与服务细节，不贬低同行。",
            "结尾问 1 个帮顾客做决定的轻量问题，不硬逼单、不乱承诺。",
        ],
        "drillQuestions": questions,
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
            "可在 JSON 中额外包含可选字段：diagnosis(对象：stage阶段/bottleneck客户真卡点/nextMove下一步方向)，"
            "followUpCadence(最多3条数组，每条含 timing时间点 和 text20-40字可直接发的自然短句)。"
        )
    elif skill["id"] == "business_sales_followup" and mode == "screenshot_reply":
        extra.append(
            "在原有 JSON 字段外，额外包含 diagnosis 对象：{\"stage\":\"当前阶段\",\"bottleneck\":\"客户真实卡点(预算/信任/决策权/时机)\",\"nextMove\":\"下一轮自然引导方向(20字内)\"}。"
        )
    elif skill["id"] == "business_reputation_rescue":
        extra.append(
            "如为差评或客诉处理，按「稳情绪→核事实→转私下处理→留体面公开回复」给出话术，严禁未经核实承诺免单、全额退卡或现金赔偿。"
        )
    elif skill["id"] == "business_retention_referral":
        extra.append(
            "如涉及老带新或转介绍，在 JSON 中额外包含 shareTemplate(30-55字替老客写好、可直接转发给朋友的不尴尬推荐语)。"
        )
    elif skill["id"] == "business_private_group_ops":
        extra.append(
            "在 JSON 中可额外包含 shareTemplate(可直接发进微信群的简短接龙或福利模板，未确认价格不要编造数字) "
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
    product = ((profile or {}).get("product") or "").strip()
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


def synthesize_card(skill, mode, query, profile, role, risk_level):
    """Deterministic, zero-hallucination Business Skill card for offline or fallback paths."""
    if not skill:
        return None
    subj = _subject(profile, role)
    is_solo = role == "solo_advisor"
    sid = skill["id"]

    if skill.get("action") in business_playbooks.CASES:
        return business_playbooks.card_for(skill["action"], query, subj, role)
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
            "title": f"{subj}活动先算清底线账，稳赚再发券",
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
            "sayDirectly": "好，您慢慢看完全不着急。我先把您刚才最关心的几点理成短消息发您，回头方便时随时问我。",
            "whyExplain": "先撤掉压迫感，留一个“发参考信息”的正当理由，后面跟进才不尴尬。",
            "followUp": "您现在最拿不准的，主要是预算、细节还是想和家里商量一下？",
            "caution": "不要连环追问“考虑好了吗”，也不要编造“只剩最后一个名额”等虚假紧迫感。",
            "diagnosis": {
                "stage": "犹豫观望 / 已读不回",
                "bottleneck": "常见卡在预算比较、信任未建立或需要家人/同事决策",
                "nextMove": "每次跟进都带一条有用信息，帮对方降低决策成本",
            },
            "followUpCadence": [
                {"timing": "当天（发完即止）", "text": f"刚把您问的{subj}核心区别整理好了，放微信里您有空翻一下就行，不打扰您忙。"},
                {"timing": "第 3 天（借实用提醒）", "text": f"顺手提醒一句，选{subj}最容易忽略的其实是日常使用和售后这块，您对比别家时也可以顺便问清楚。"},
                {"timing": "第 7 天（轻松收口）", "text": f"这周刚好整理了一批新的{subj}实拍/参考，如果您还在挑我可以发您看看；要是已经定好了也祝您顺心。"},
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
                "sayDirectly": "听您说满意我特别开心！要是方便的话，能不能在平台上帮咱们留一句真实体验？小店靠口碑吃饭，您的实在话特别帮得上忙。",
                "whyExplain": "抓住顾客刚夸完的瞬间，把“求好评”变成“请老客帮个顺手小忙”，自然不讨厌。",
                "followUp": "另外今天还有哪一点您觉得咱们能做得更好，直接跟我说就行。",
                "caution": "不要强硬要求必须给五星，不要在顾客赶时间或有不满时硬邀好评。",
                "diagnosis": {
                    "stage": "消费满意峰值",
                    "bottleneck": "顾客满意但懒得动手指，需要一个轻松体面的触发理由",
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
            "sayDirectly": "实在抱歉让这次体验没让您满意，这事换谁心里都会不舒服。我马上帮您核对一下具体情况，您方便留个联系或私聊我吗？咱们一定认真给您处理妥当。",
            "whyExplain": "先认体验不好、不争对错，把情绪冲突从公开场合转到一对一核实，最容易降温。",
            "followUp": "您方便告诉我大概是哪一单或哪一步让您不顺心吗？我立刻查清楚。",
            "caution": "未与老板核实前，不要擅自承诺免单、全额退卡或现金赔偿；公开回复切勿泄露顾客隐私。",
            "diagnosis": {
                "stage": "客诉 / 差评灭火",
                "bottleneck": "顾客情绪在气头上，同时潜在新客也在围观店家的处理态度",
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
        cycle_days, cycle_moment = _cycle_hint(profile)
        if _is_referral_query(query):
            share_tpl = (
                f"我平时常找这位做{subj}的顾问/老板，讲得实在不硬推，你要是最近正好在了解，可以顺便找他先帮你把把关、避避坑。"
                if is_solo
                else f"这家做{subj}的店我常去，东西实在也不乱推销，你路过或正好需要可以去试试看，报我名字就行。"
            )
            if mode == "sales_coach":
                return {
                    "title": "峰值时刻低尴尬开口邀转介绍",
                    "sayDirectly": f"您觉得合心意我就踏实了！以后身边要是有朋友正好想挑{subj}、拿不准怕踩坑，随时让他来找我，我先免费帮他讲清楚，不买也没关系。",
                    "whyExplain": "把“帮我拉客”变成“帮你朋友省心避坑”，老客开口既有面子又不尴尬。",
                    "followUp": "顺手给您留了一段短推荐语，以后有朋友问起您直接转发省得自己打字。",
                    "caution": "不要在服务还没让老客满意前开口要转介绍，未确认前不擅自承诺返现或具体立减。",
                    "shareTemplate": share_tpl,
                    "diagnosis": {
                        "stage": "老客满意峰值 · 转介绍触发",
                        "bottleneck": "老客愿意帮忙，但不知道怎么开口、怕显得像拉人头",
                        "nextMove": "强调“先帮朋友避坑不硬推”，并递上现成转发语",
                    },
                    "evidenceNote": "基于峰值时刻低尴尬转介绍方法生成。",
                }
            return {
                "title": f"峰值时刻老带新：帮朋友挑{subj}少踩坑",
                "highlight": f"趁老客刚夸完{subj}满意，递上替他写好的推荐语，轻松带回新朋友不尴尬。",
                "steps": [
                    "只对已经复购或明确夸过满意的老客开口，不搞群发拉人广告。",
                    f"跟老客说清：朋友来了解{subj}先免费帮看、不硬推，给老客留足面子。",
                    "把下面现成推荐语发给老客方便转发，新客到店按规则兑现感谢礼。",
                ],
                "costEstimate": "主要花在老客感谢小礼或新客体验上，先定好每人上限和有效期，成本远低于盲目投广。",
                "safetyAndCompliance": "提前写清参与时段、有效期限和老客感谢礼上限，不搞多级返佣或夸大宣传。",
                "optionalMaterials": ["老客私发话术", "朋友圈预告配文", "活动海报", "优惠券"],
                "shareTemplate": share_tpl,
                "evidenceNote": "基于老客口碑转介绍方法生成。",
            }

        # Retention / sleeping customer wake-up
        if mode == "playbook":
            return {
                "title": f"按{cycle_days}消费周期唤醒沉睡老客",
                "highlight": f"别群发硬广！按{cycle_days}周期给老客发一条实用提醒，像熟人打招呼，顺手请老客回头。",
                "steps": [
                    f"从微信挑 10 位超 {cycle_days} 没来的老客，回忆上次买过啥，逐个私聊不群发。",
                    f"发一条简短实用提醒或新货实拍，像老朋友打招呼，先别急着催单。",
                    "对方回复后再顺着聊需求，邀约来喝杯茶或领份小体验，接上复购。",
                ],
                "costEstimate": "每天花 15 分钟一对一发 5–10 位老客，几乎零物料花费；若配老客到店小礼，设好上限即可。",
                "safetyAndCompliance": "绝不频繁打扰或群发广告，对方回复没需求时礼貌收尾，保持长期好感。",
                "optionalMaterials": ["一对一老客唤醒话术", "朋友圈预告配文", "老客回馈优惠券"],
                "evidenceNote": f"结合{subj}常见复购周期（{cycle_days}）生成。",
            }

        return {
            "title": f"沉睡老客自然唤醒（约 {cycle_days} 周期）",
            "sayDirectly": f"好久没聊啦，最近刚好到{cycle_moment}，顺手发您一条关于{subj}的实用小提醒。您上次那款用着还顺手吗？有空随时聊聊。",
            "whyExplain": "用符合行业周期的实用提醒当开场白，不带硬广味，老客更愿意回消息。",
            "followUp": "要是最近正好快用完了或想换换口味，随时跟我说一声我提前给您留意。",
            "caution": "一对一按老客实际情况发，别用群发助手带称呼错误；未确认前不擅自承诺老客折扣。",
            "diagnosis": {
                "stage": f"老客复购唤醒（建议节奏：{cycle_days}）",
                "bottleneck": "老客不是不满意，只是平时忙忘了，或怕回复被推销",
                "nextMove": "先送一条当下用得上的提醒，建立对话后再看需求",
            },
            "followUpCadence": [
                {"timing": "第 1 次 · 自然问候", "text": f"好久没联系啦，趁{cycle_moment}问候一下，上次的{subj}用着还合心意吗？"},
                {"timing": "第 5 天 · 实用小贴士", "text": f"刚整理了两条关于{subj}平时容易忽略的小细节，发您留着参考，不用回没关系。"},
                {"timing": "第 14 天 · 轻量到店/上新邀约", "text": f"这周刚到了点新的{subj}，路过或有空欢迎来看看聊聊，不买也欢迎来坐坐。"},
            ],
            "evidenceNote": f"基于{subj}周期复购唤醒方法生成。",
        }

    if sid == "business_private_group_ops":
        group_name = "客户交流群" if is_solo else "熟客微信群"
        solitaire = (
            f"【群内小接龙】这周整理了一批{subj}实用体验/名额，群里老友优先留位置，需要的直接复制接龙（填昵称即可，不强推）：\n1. "
            if is_solo
            else f"【群内接龙】这周刚备好一批{subj}熟客小福利，每天限量、先接先留，需要的群友复制接龙（昵称+份数）：\n1. "
        )
        schedule = [
            {
                "timing": "周一/周二 · 实拍破冰",
                "text": f"刚拍了一张今天刚整理好的{subj}实拍，顺手跟群里老友打个招呼，最近有挑货疑问随时问我。",
            },
            {
                "timing": "周四/周五 · 限时接龙",
                "text": f"这周给{group_name}留了一小批{subj}优先名额，想顺手带的直接群里接龙，截止明晚。",
            },
            {
                "timing": "周末 · 口碑与实用提醒",
                "text": f"整理了一条大家常问的{subj}避坑小提醒放群里，平时用得上；有老友用过觉得顺手的也欢迎聊聊感受。",
            },
        ]
        if mode == "sales_coach":
            return {
                "title": f"{group_name}自然接龙与暖群发言",
                "sayDirectly": f"群里老友大家好，今天刚到/整理好一批{subj}，先紧着群里熟人留一小批，有需要的直接复制下面接龙就行，不刷屏打扰大家。",
                "whyExplain": "语气像熟人打招呼，交代「群友优先 + 限量」比群发广告更容易让人接龙。",
                "followUp": "第一条接龙发完后，可以让熟客或店员先示范接第 1 条，破掉冷场。",
                "caution": "不要早晚刷屏广告或鸡汤；具体价格、份数和截止时间须按本店实际写清。",
                "groupSchedule": schedule,
                "shareTemplateLabel": "可直接发进群的接龙模板",
                "shareTemplate": solitaire,
                "diagnosis": {
                    "stage": f"{group_name}日常活跃",
                    "bottleneck": "发硬广没人理，发得太勤又容易被退群或免打扰",
                    "nextMove": "按一周 3 次低频节奏发实拍、接龙和实用提醒",
                },
                "evidenceNote": "基于门店/顾问熟客微信群低打扰运营方法生成。",
            }
        return {
            "title": f"{group_name}一周 3 节奏：暖群加接龙",
            "highlight": f"别早晚刷广告！一周只发实拍、限时接龙和实用提醒 3 次，把{group_name}做成回头客阵地。",
            "steps": [
                f"周一/周二发一张{subj}真实随手拍和 1 句自然聊天，不带硬推销链接。",
                "周四/周五发一条限量群接龙，先让熟客或店员带头接第 1 条破冷场。",
                "周末发 1 条脱敏老客好评或避坑小提醒，顺手承接私聊咨询和复购。",
            ],
            "costEstimate": "日常零额外物料费；群内专属小福利按每天限量控住成本即可。",
            "safetyAndCompliance": "提前定好群规防外部广告；接龙写清限量、截止时间和自提/交付方式，避免扯皮。",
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
            "highlight": "同一批客户从咨询到二购，按实际发生的环节比较。暂缺的数字留空。",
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
        opener = (
            f"老板/老师您好，我是做{subj}的，咱们平时服务的客户挺重合但完全不抢生意。我想准备几份免费的{subj}小体验/避坑权益，给您用来回馈老客户当顺手人情，不收您费用，方便的话约 5 分钟聊聊互推？"
            if is_solo
            else f"邻居老板您好，我是附近做{subj}的，咱两家客群挺像但完全不竞争。我准备了点自家{subj}免费小体验券，放您前台当老客福利给您做顺手人情，您要愿意也可以放您的券在我店里，有空喝杯茶聊聊？"
        )
        opener_label = "发给渠道搭档的合作开场白" if is_solo else "发给邻居老板的谈合作开场白"
        if mode == "sales_coach":
            return {
                "title": "找互补搭档谈异业合作开场白",
                "sayDirectly": opener,
                "whyExplain": "先给对方老板送顺手人情（帮他回馈老客），不抢单也不提分成，开口最容易成。",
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
                "发下面现成开场白先让利：把自家小体验券给对方回馈老客，降低合作门槛。",
                "先印 30–50 张带有效期和店铺标记的联名券试跑两周，按到店核销数看效果。",
            ],
            "costEstimate": "联名小券或前台桌牌几十元就能印，体验成本按核销份数实付，比发传单更准。",
            "safetyAndCompliance": "联名券必须写清有效期、适用时段、每日限量和核销方，避免双方客人产生误会。",
            "optionalMaterials": ["谈合作开场话术", "联名优惠券", "前台合作桌牌", "朋友圈联动配文"],
            "alliancePartners": partners,
            "shareTemplateLabel": opener_label,
            "shareTemplate": opener,
            "evidenceNote": "基于本地三公里异业联盟引流方法生成。",
        }

    if sid == "business_seasonal_calendar" and mode == "playbook":
        plan = compute_seasonal_plan(profile, role)
        return {
            "title": f"{subj}未来两周蓄水日历（{plan['weekendLabel']}）",
            "highlight": f"赶上{plan['seasonTheme']}，按备货、提前 3 天预热和周末承接三步走，不临时抱佛脚。",
            "steps": [
                f"今天先定好 1 款围绕{plan['seasonTheme']}的体验钩子和每天限量。",
                f"提前 3 天发下面预热配文到朋友圈和老客群，先把预约蓄起来。",
                f"{plan['weekendLabel']}承接到店并留微，紧接{plan['paydayLabel']}做复购。",
            ],
            "costEstimate": "提前蓄水靠老客群和朋友圈几乎零广告费；小体验物料按每天限量控成本。",
            "safetyAndCompliance": "预热配文写清活动具体日期、每天限量和适用条件，不虚构临时特价。",
            "optionalMaterials": ["提前 3 天预热配文", "节点活动海报", "店内台卡", "15 秒预热短片"],
            "calendarPlan": plan["items"],
            "shareTemplateLabel": "提前 3 天发圈/发群预热配文",
            "shareTemplate": plan["preheatCopy"],
            "evidenceNote": f"基于当前真实日期与{plan['seasonTheme']}节奏生成。",
        }

    if sid == "business_staff_drill" and mode == "sales_coach":
        drill = _build_drill_pack(query, profile, role)
        return {
            "title": drill["scenarioTitle"],
            "sayDirectly": drill["sayDirectly"],
            "whyExplain": "先接住顾客真实顾虑再拉回已核实的体验与事实，新人照着练 3 遍就能稳住场子。",
            "followUp": drill["followUp"],
            "caution": f"最易踩坑：{drill['wrongReply']}。带教时强调不擅自承诺折扣、退换或疗效。",
            "drillPack": {
                "scenarioTitle": drill["scenarioTitle"],
                "customerLine": drill["customerLine"],
                "wrongReply": drill["wrongReply"],
                "drillChecklist": drill["drillChecklist"],
                "drillQuestions": drill["drillQuestions"],
            },
            "evidenceNote": "基于一线新人 3 分钟通关模拟对练方法生成。",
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
        out["shareTemplateLabel"] = "替老客写好的转发推荐语"
        out["shareTemplate"] = (
            f"我平时常找这位做{subj}的顾问，讲得实在不硬推，你要是最近在了解，可以顺便找他先帮你把把关。"
            if role == "solo_advisor"
            else f"这家做{subj}的店我常去，东西实在也不乱推销，你正好需要的话可以去看看，报我名字就行。"
        )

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

    if sid == "business_seasonal_calendar" and mode == "playbook":
        if not out.get("calendarPlan"):
            plan = compute_seasonal_plan(profile, role)
            out["calendarPlan"] = plan["items"]
            if not out.get("shareTemplate"):
                out["shareTemplate"] = plan["preheatCopy"]
            out.setdefault("shareTemplateLabel", "提前 3 天发圈/发群预热配文")

    if sid == "business_staff_drill" and mode == "sales_coach":
        if not out.get("drillPack"):
            drill = _build_drill_pack(query, profile, role)
            out["drillPack"] = {
                "scenarioTitle": drill["scenarioTitle"],
                "customerLine": drill["customerLine"],
                "wrongReply": drill["wrongReply"],
                "drillChecklist": drill["drillChecklist"],
                "drillQuestions": drill["drillQuestions"],
            }

    if sid == "business_diagnosis" and not out.get("businessDiagnosis"):
        out["businessDiagnosis"] = build_business_diagnosis(query, profile, role)

    if ground_fn and mode in ("sales_coach", "screenshot_reply"):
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
