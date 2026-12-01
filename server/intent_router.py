"""Fast-path + optional lightweight decision-model intent router for Trupic Personal Agent.

Design principles (fast/slow separation):
1. Tier 1 (0ms deterministic heuristics): handles colloquial / ASR-transcribed Chinese
   merchant speech that strict prefix regexes miss (e.g., "帮我记一笔…", "客人嫌贵咋回").
2. Tier 2 (optional fast decision model): only invoked when Tier 1 is ambiguous AND
   explicitly enabled (`TRUPIC_DECISION_MODEL=1` or injected `llm_call`), with strict
   allowlist validation and silent fallback so it never blocks a merchant turn.
3. Hard commercial invariant: routing NEVER bypasses quote approval for paid production,
   and fast consult NEVER consumes production credits.
"""

import json
import os
import re

VALID_INTENTS = frozenset(
    {
        "memory_remember",
        "memory_forget",
        "fast_consult",
        "content_plan",
        "production",
        "unknown",
    }
)
VALID_CONSULT_MODES = frozenset({"sales_coach", "knowledge", "playbook"})

# Colloquial ASR-friendly remember / forget phrasings
_REMEMBER_COLLOQUIAL = re.compile(
    r"(?:帮我|给我|麻烦|你)?(?:记一笔|记着点|记一下|记住啊|先记下来|记在心里|备忘一下)[：:\s，,]*(.+)$",
    re.S,
)
_FORGET_COLLOQUIAL = re.compile(
    r"(?:把|将)?(?:之前|以前|原来|刚才)?(?:那个|那条|这条)?(.{1,30}?)(?:删了吧|删掉吧|清掉吧|忘了吧|别记了|不要记了)[。！! ]*$"
)

# Clear fast-consult signals (zero production credits)
_SALES_COACH_RE = re.compile(
    r"(?:顾客|客户|客人|买家).{0,14}(?:嫌贵|嫌太贵|说贵|砍价|比价|网上便宜|别家便宜|犹豫|不买|不要|问.{1,12}怎么回)|"
    r"(?:怎么回|咋回|怎么回复|怎么应对|怎么跟(?:顾客|客户|客人)说|话术怎么说|现场怎么答)"
)
_KNOWLEDGE_RE = re.compile(
    r"(?:给(?:顾客|客户|客人)科普|科普一下|讲讲.{1,14}(?:区别|原理|怎么选|怎么挑|误区)|"
    r"为什么有的.{1,12}有的.{1,12}|生普.{0,4}熟普.{0,6}区别)"
)
_PLAYBOOK_RE = re.compile(
    r"(?:最近(?:客人少|生意淡|没生意|没客流|进店少)|淡季怎么(?:引流|搞活动|拉新)|"
    r"想个(?:低成本|简单|门店)?(?:活动|玩法)|怎么让老客带新客|门店.{0,8}引流玩法)"
)
_CONTENT_PLAN_RE = re.compile(
    r"(?:排个|出个|做个|规划).{0,8}(?:3天|三天|7天|七天|一周|这周|30天|一个月).{0,8}(?:发圈|朋友圈|内容|选题)计划"
)
_PRODUCTION_OVERRIDE_RE = re.compile(
    r"(?:做张|做个|生成|拍条|拍个|出张|出一张|画一张|设计).{0,10}(?:海报|主图|配图|长图|视频|短片|口播|展架|易拉宝|地贴|墙贴|桌牌|展板|PDF)"
)

DECISION_PROMPT = (
    "你是响指出片商家助理的极速意图路由器，只输出一行 JSON，不做业务回答。\n"
    '允许格式：{"intent":"memory_remember|memory_forget|fast_consult|content_plan|production",'
    '"mode":"sales_coach|knowledge|playbook|null","payload":"简短提取内容或null","confidence":0.0-1.0}\n'
    "规则：\n"
    "- 涉及做海报/配图/短视频/展架/易拉宝/地贴/印刷物料 -> production\n"
    "- 询问对客话术/嫌贵怎么回 -> fast_consult + sales_coach\n"
    "- 询问行业痛点科普/区别/选购常识 -> fast_consult + knowledge\n"
    "- 询问生意淡/引流玩法/门店活动点子 -> fast_consult + playbook\n"
    "- 要求长期记住或忘掉店铺事实/偏好 -> memory_remember / memory_forget\n"
    "- 其余不确定情况 -> production (confidence <= 0.5)"
)


def _extract_days(text):
    if re.search(r"30天|一个月|三十天", text):
        return 30
    if re.search(r"7天|七天|一周|这周", text):
        return 7
    return 3


def classify_fast(text, *, has_active_task=False):
    """Tier 1: 0ms deterministic colloquial classifier."""
    raw = (text or "").strip()
    if not raw or len(raw) < 3:
        return dict(intent="unknown", mode=None, payload=None, confidence=0.0, source="fast")

    if m := _REMEMBER_COLLOQUIAL.search(raw):
        body = m.group(1).strip()
        if body:
            return dict(
                intent="memory_remember",
                mode=None,
                payload=body,
                confidence=0.92,
                source="fast",
            )

    if m := _FORGET_COLLOQUIAL.search(raw):
        target = m.group(1).strip()
        if target and len(target) <= 24:
            return dict(
                intent="memory_forget",
                mode=None,
                payload=target,
                confidence=0.9,
                source="fast",
            )

    # Explicit production artifact request always wins over consult heuristics
    if _PRODUCTION_OVERRIDE_RE.search(raw):
        return dict(intent="production", mode=None, payload=raw, confidence=0.95, source="fast")

    if not has_active_task:
        if _CONTENT_PLAN_RE.search(raw):
            return dict(
                intent="content_plan",
                mode=None,
                payload=str(_extract_days(raw)),
                days=_extract_days(raw),
                confidence=0.9,
                source="fast",
            )
        if _SALES_COACH_RE.search(raw):
            return dict(
                intent="fast_consult",
                mode="sales_coach",
                payload=raw,
                confidence=0.9,
                source="fast",
            )
        if _PLAYBOOK_RE.search(raw):
            return dict(
                intent="fast_consult",
                mode="playbook",
                payload=raw,
                confidence=0.88,
                source="fast",
            )
        if _KNOWLEDGE_RE.search(raw):
            return dict(
                intent="fast_consult",
                mode="knowledge",
                payload=raw,
                confidence=0.88,
                source="fast",
            )

    return dict(intent="unknown", mode=None, payload=None, confidence=0.0, source="fast")


def _parse_decision_json(raw_reply):
    if not isinstance(raw_reply, str):
        return None
    text = raw_reply.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    intent = data.get("intent")
    if intent not in VALID_INTENTS:
        return None
    mode = data.get("mode")
    if intent == "fast_consult" and mode not in VALID_CONSULT_MODES:
        mode = "sales_coach"
    elif intent != "fast_consult":
        mode = None
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    payload = data.get("payload")
    payload = str(payload).strip()[:240] if payload else None
    return dict(intent=intent, mode=mode, payload=payload, confidence=conf, source="decision_model")


def route_message(text, *, has_active_task=False, llm_call=None):
    """Run Tier 1 fast heuristics, escalating to Tier 2 decision model only when ambiguous."""
    fast = classify_fast(text, has_active_task=has_active_task)
    if fast["confidence"] >= 0.8:
        return fast

    enabled = llm_call is not None or os.getenv("TRUPIC_DECISION_MODEL", "0").lower() in ("1", "true", "on")
    if not enabled:
        return fast

    try:
        if callable(llm_call):
            raw = llm_call(DECISION_PROMPT, text)
        else:
            from . import model

            raw = model.ask_text(
                DECISION_PROMPT,
                f"商家消息：{text[:400]}",
                max_tokens=120,
                temperature=0.0,
            )
        parsed = _parse_decision_json(raw)
        if parsed and parsed["confidence"] >= 0.75:
            return parsed
    except Exception:
        pass
    return fast
