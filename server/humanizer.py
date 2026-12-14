"""Humanizer-zh integration for Trupic user-facing Chinese text outputs.

Distilled from op7418/Humanizer-zh (revision 2026-09-23, based on blader/humanizer v3.0.0
and PR 39). Removes empty AI-isms, customer-service filler, inflated hype, decorative
formatting, and formulaic Chinese padding while strictly preserving facts, numbers,
prices, dates, negation, uncertainty, and compliance notices.
"""

import re

# Compact prompt rules appended to Trupic's LLM text/copy/consult system prompts.
PROMPT_GUIDANCE = (
    "【去 AI 味自然中文约束（Humanizer-zh）】\n"
    "1. 保留事实与确定程度：不编造未提供的数据、案例、价格或日期，不把「可能/建议」写成「肯定/保证」。\n"
    "2. 禁止空泛铺垫与拔高：不用「不仅/不是 X，而是 Y」假对比、不用「随着……的发展/在……的时代背景下」开头、"
    "不用「总而言之/让我们拭目以待/期待更多可能」收尾、不用「充分彰显了/标志着……新时代/堪称……梦想天堂」等拔高套话。\n"
    "3. 禁用空泛 AI 高频词：避免无实际含义的「赋能、抓手、闭环、生态、赛道、维度、矩阵、至关重要、深入探讨、无缝衔接、全方位打造」。\n"
    "4. 去掉客服腔与装饰排版：不写「好问题！」「以下是为您整理的」「希望这对您有帮助！」，正文不堆砌 **粗体**、🚀✨ 等装饰符号和多余破折号。\n"
    "5. 自然人话节奏：像真实店老板或专业顾问面对面说话，少用层叠的「的」、少用「进行+动词」、不硬凑空泛四字排比和假三段式。"
)

# Dedicated guidance for commercial poster / social copy so hiccai-wenan social currency
# headlines keep their wit, puns, and conversational punch untouched.
COPY_PROMPT_GUIDANCE = (
    "【去 AI 味补充约束（Humanizer-zh，服从商家目标和品牌语气）】\n"
    "1. 海报主标题（title）按本次媒介取舍，保留有效的品牌用字、事实、语气和创意。\n"
    "2. 副标题（body）、行动收口（cta）与朋友圈配文（socialPost）严格去 AI 味：禁用「赋能、抓手、闭环、至关重要、彰显了、标志着、梦想天堂、匠心打造、震撼来袭」等空泛词，不用「随着……的发展」开头、不用「总而言之/让我们拭目以待」收尾，不堆砌 **粗体** 和装饰 emoji。\n"
    "3. 严守事实边界：不编造未确认的价格、折扣、产地或服务。"
)

# High-confidence empty AI filler patterns (only strip unambiguous boilerplate; never touch facts).
_PREFIX_FILLERS = [
    re.compile(
        r"^(?:好问题|问得好|非常好的问题|很高兴为您解答|当然可以|没问题|好的)[！!，,。\s]*"
    ),
    re.compile(
        r"^(?:以下是(?:为您|为你)?(?:整理|准备|提供|生成)的[^：:\n]{0,18}[：:]\s*)"
    ),
    re.compile(
        r"^(?:(?:接下来)?让我们(?:一起)?(?:深入)?(?:看看|探讨|了解|剖析)(?:一下)?[^。！？\n]{0,24}[。！？\s]*)"
    ),
    re.compile(
        r"^(?:在[^，,\n]{2,18}?(?:不断发展|快速发展|日新月异)的(?:时代)?背景下[，,]\s*)"
    ),
    re.compile(
        r"^(?:随着[^，,\n]{2,18}?(?:不断发展|快速发展|持续升级|不断进步)[，,]\s*)"
    ),
    re.compile(
        r"^(?:不要误会[，,]我并不是在[^。！？\n]{2,20}[。！？]\s*)"
    ),
]

_SUFFIX_FILLERS = [
    re.compile(
        r"(?:(?<=[。！？!?\n])|[\s，,]+)(?:希望这(?:些|段|条)?(?:内容|建议|话术)?对(?:您|你)有所帮助|祝(?:您|你)生意兴隆|随时欢迎继续提问)[！!。.\s]*$"
    ),
    re.compile(
        r"(?:(?<=[。！？!?\n])|[\s，,]+)(?:总而言之[，,]?)?(?:让我们拭目以待(?:[，,]期待更多(?:可能|精彩))?|期待更多(?:可能|精彩))[！!。.\s]*$"
    ),
    re.compile(
        r"[，,]\s*(?:充分)?(?:彰显|体现)了[^。！？\n]{2,20}?(?:不懈追求|持续追求|重大价值|独特魅力)(?=[。！？]|$)"
    ),
    re.compile(
        r"[，,]\s*标志着[^。！？\n]{2,18}?新时代的到来(?=[。！？]|$)"
    ),
    re.compile(
        r"[，,]\s*堪称[^。！？\n]{2,18}?的梦想天堂(?=[。！？]|$)"
    ),
]

_INLINE_CLEANUPS = [
    # Decorative markdown bold in plain prose: **文字** -> 文字
    (re.compile(r"\*\*([^\n*]{1,40})\*\*"), r"\1"),
    # Stacked uncertain hedges: 也许可能 / 或许可能 -> 可能
    (re.compile(r"(?:也许|或许)\s*可能"), "可能"),
    (re.compile(r"可能\s*(?:也许|或许)"), "可能"),
    # Empty filler phrases before concrete statement
    (re.compile(r"值得一提的是[，,]"), ""),
    (re.compile(r"毫无疑问[，,]"), ""),
    # Suspense double-dash filler
    (re.compile(r"——\s*答案揭晓了\s*——"), "："),
]

_DECORATIVE_LEAD_EMOJI = re.compile(
    r"^[\s🚀✨🔥💡🌟🎉👇👉📢🎯✅⭐️💥]+(?=\S)"
)

_SLOP_MARKERS = [
    "赋能",
    "抓手",
    "闭环",
    "至关重要",
    "深入探讨",
    "深入剖析",
    "无缝衔接",
    "彰显了",
    "标志着",
    "梦想天堂",
    "好问题！",
    "希望这对您有帮助",
    "让我们拭目以待",
    "期待更多可能",
    "总而言之，让我们",
]


def ai_slop_issues(text):
    """Return a list of obvious AI-slop markers found in text (for QA/tests)."""
    if not text or not isinstance(text, str):
        return []
    hits = [m for m in _SLOP_MARKERS if m in text]
    if re.search(r"随着[^，。]{2,16}的发展", text):
        hits.append("随着……的发展")
    if re.search(r"\*\*[^\n*]{1,30}\*\*", text):
        hits.append("装饰性粗体")
    return hits


def humanize_text(text, *, keep_emoji=False):
    """Safely remove empty AI-isms from Chinese prose without altering facts, numbers, or claims."""
    if not text or not isinstance(text, str):
        return text
    original = text
    out = text.strip()
    if not out:
        return original

    if not keep_emoji:
        out = _DECORATIVE_LEAD_EMOJI.sub("", out).strip()

    for pat in _PREFIX_FILLERS:
        candidate = pat.sub("", out).strip()
        # Only accept removal if substantial content remains (never wipe out the whole message)
        if len(candidate) >= 6:
            out = candidate

    for pat, repl in _INLINE_CLEANUPS:
        out = pat.sub(repl, out)

    for pat in _SUFFIX_FILLERS:
        candidate = pat.sub("", out).strip()
        if len(candidate) >= 6:
            out = candidate

    # Fix awkward punctuation left behind after cleanup
    out = re.sub(r"^[，,、；;：:]+\s*", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)

    return out.strip() or original


def humanize_card(card):
    """Apply Humanizer-zh cleanup to user-facing consult card fields while preserving compliance."""
    if not isinstance(card, dict):
        return card
    for key in (
        "title",
        "headline",
        "sayDirectly",
        "whyExplain",
        "followUp",
        "socialPost",
        "highlight",
        "painPoint",
        "audienceAngle",
        "shareTemplate",
    ):
        if isinstance(card.get(key), str) and card[key].strip():
            card[key] = humanize_text(card[key])
    for list_key in ("keyPoints", "steps", "actionChecklist"):
        if isinstance(card.get(list_key), list):
            card[list_key] = [
                humanize_text(item) if isinstance(item, str) else item
                for item in card[list_key]
            ]
    for cadence_k in ("followUpCadence", "groupSchedule", "calendarPlan"):
        if isinstance(card.get(cadence_k), list):
            card[cadence_k] = [
                {
                    **step,
                    "text": humanize_text(step["text"]) if isinstance(step.get("text"), str) else step.get("text", ""),
                }
                if isinstance(step, dict)
                else step
                for step in card[cadence_k]
            ]
    return card


def humanize_copy_draft(draft, *, locked_title=False):
    """Clean generated poster/social copy fields without touching user-locked titles or numbers."""
    if not isinstance(draft, dict):
        return draft
    fields = (
        ("body", "cta", "post", "socialPost", "reply")
        if locked_title
        else ("title", "body", "cta", "post", "socialPost", "reply")
    )
    for key in fields:
        if isinstance(draft.get(key), str) and draft[key].strip():
            draft[key] = humanize_text(draft[key])
    return draft
