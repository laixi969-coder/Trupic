"""Merchant-facing print formats and the places where people use them."""

import re

from .industry_notes import brief_for

# The dimensions are finished single-sided sizes in millimetres.
PAPER_FORMATS = {
    "flyer": (
        "活动传单",
        148,
        210,
        8,
        4,
        "A5 单面派发，按成品尺寸裁切。",
        r"传单|宣传单(?:页)?|派发单",
    ),
    "menu": (
        "菜单 / 服务价目表",
        210,
        297,
        10,
        5,
        "A4 单面，菜品或服务与价格逐行对应。",
        r"菜单|茶单|酒水单|价目表|服务项目单",
    ),
    "coupon": (
        "核销优惠券",
        148,
        70,
        5,
        4,
        "单面券，核销条件与有效期以填写内容为准。",
        r"优惠券|体验券|兑换券|礼品券|代金券",
    ),
    "shelf_tag": (
        "货架价签",
        90,
        55,
        4,
        3,
        "按货架卡槽内径核对成品尺寸。",
        r"货架签|价签|价格签|价格牌|商品标价牌",
    ),
    "insert_card": (
        "随单说明卡",
        105,
        148,
        6,
        4,
        "A6 随包装放入，可印使用、养护或售后说明。",
        r"随单卡|随单说明卡|包裹卡|售后卡|养护卡|使用说明卡",
    ),
    "business_card": (
        "联系名片",
        90,
        54,
        4,
        3,
        "标准横版单面名片，联系方式按原文排印。",
        r"名片",
    ),
}


def paper_specs():
    for kind, (name, w, h, margin, cost, note, _) in PAPER_FORMATS.items():
        safe = dict.fromkeys(("top_mm", "bottom_mm", "left_mm", "right_mm"), margin)
        yield {
            "id": f"spec-{kind}-{w}x{h}",
            "kind": kind,
            "name": f"{name} {w}×{h}mm",
            "width_mm": w,
            "height_mm": h,
            "bleed_mm": 3,
            "safe_zones": safe,
            "min_dpi": 200,
            "viewing_distance": "close",
            "notes": note,
            "credit_cost": cost,
        }


MATERIAL_PATTERNS = [
    ("floor_sticker", r"地贴|跳远(?:刻度|距离)?贴"),
    ("rollup", r"易拉宝"),
    ("x_stand", r"X\s*展架|展架"),
    ("wall_sticker", r"墙贴|玻璃贴|橱窗贴"),
    ("table_card", r"桌牌|台卡|桌面立牌"),
    ("board", r"展板|门口牌|促销牌|KT\s*板"),
    *((kind, spec[-1]) for kind, spec in PAPER_FORMATS.items()),
]
MATERIAL_PATTERN = re.compile(
    "|".join(f"(?P<{kind}>{pattern})" for kind, pattern in MATERIAL_PATTERNS),
    re.IGNORECASE,
)


def placements(specs=None):
    groups = (
        (
            "door",
            "🚪",
            "门口展示",
            "展架、易拉宝、展板",
            ["x_stand", "rollup", "board"],
        ),
        ("table", "🍽️", "桌上点单", "菜单、服务价目表、桌牌", ["menu", "table_card"]),
        (
            "hand",
            "✉️",
            "发到手里",
            "传单、优惠券、名片",
            ["flyer", "coupon", "business_card"],
        ),
        ("shelf", "🏷️", "放在货架", "商品名称、规格与价格", ["shelf_tag"]),
        ("parcel", "📦", "随单附送", "使用、养护或售后说明卡", ["insert_card"]),
        ("wall", "🪟", "贴墙或橱窗", "墙贴、玻璃贴", ["wall_sticker"]),
        ("floor", "👣", "贴在地上", "跳远距离刻度", ["floor_sticker"]),
    )
    active = {s["kind"] for s in specs} if specs is not None else None
    out = []
    for ident, emoji, label, desc, kinds in groups:
        kinds = [k for k in kinds if active is None or k in active]
        if kinds:
            out.append(
                {
                    "id": ident,
                    "emoji": emoji,
                    "label": label,
                    "desc": desc,
                    "kinds": kinds,
                    "specKind": kinds[0],
                }
            )
    out.append(
        {
            "id": "phone",
            "emoji": "📱",
            "label": "发到手机",
            "desc": "朋友圈、微信群海报",
            "kinds": [],
            "specKind": "phone",
            "text": "我要做一张发朋友圈的手机宣传海报",
        }
    )
    return out


# Short names are for the picker. The exact dimensions are shown separately.
SHORT_NAMES = {
    "x_stand": "X 展架", "rollup": "易拉宝", "board": "门口展板",
    "wall_sticker": "墙贴", "floor_sticker": "跳远地贴", "table_card": "桌牌",
    "flyer": "传单", "menu": "菜单 / 价目表", "coupon": "优惠券",
    "shelf_tag": "价签", "insert_card": "随单卡", "business_card": "名片",
}


PROMOTIONAL = {"x_stand", "rollup", "board", "wall_sticker", "table_card", "flyer"}


def suggest_headline(kind, current):
    """Replace just the invitation and art direction. Keep exact terms and photo in the form."""
    from . import model, wenan
    from .campaign import public_facts
    from .creative import unconfirmed_number, unsupported_copy
    from .print_material import VALID_STYLE_IDS

    if kind not in PROMOTIONAL or not model.engine_name():
        raise ValueError("当前物料未开启模型拟稿。")
    facts = {k: public_facts(line) for k, line in current.items()}
    known = "。".join(facts.values())
    if not known.strip("。 "):
        raise ValueError("请先写下商品名或一个真实卖点。")
    prompt = (
        "为线下推广物料设计一句让人愿意拍给同伴的标题。顾客已经在现场，给他一句能借去开口的话。"
        "保留正文和副标题，仅建议新标题和印刷风格。禁止新增承诺、数字、优惠和联系方式。"
        "style 从 editorial 深底撞色、clean_paper 温暖留白、promo_bright 醒目促销中选一个。"
        "只返回 JSON，字段 title、style、shareTo、reply。title 不超过 24 字。"
        + wenan.HEADLINE_BRIEF + wenan.EXCHANGE_BRIEF
    )
    try:
        draft, _ = model.ask(prompt, {"摆放形式": SHORT_NAMES[kind], "当前稿": facts}, 450)
        title = draft.get("title") if isinstance(draft, dict) else None
        if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 24
                or title.strip() == current["title"] or not isinstance(draft.get("style"), str)
                or draft["style"] not in VALID_STYLE_IDS or not wenan.concrete_exchange(draft, title)
                or wenan.broadcast_error(title) or wenan.cliche_error(title)
                or unsupported_copy(title, known) or wenan.unconfirmed_channel(title, known)
                or unconfirmed_number(facts["title"], "。".join((title, facts["subtitle"], facts["details"])))
                or public_facts(title) != title):
            raise ValueError("没有合适的新标题，已保留原稿。可以补一句商品细节再试。")
        review, _ = model.ask(
            "只看印刷定稿，判断新标题是否与这件商品有具体联系、值得顾客向同伴说出口。"
            "只靠自夸、催转发、与正文重复、增删交易条件或虚构事实均不通过。只输出 JSON，ok 为布尔值。",
            {"依据": facts, "新标题": title, "物料": SHORT_NAMES[kind]}, 160)
        if not isinstance(review, dict) or review.get("ok") is not True:
            raise ValueError("新标题未通过复核，已保留原稿。")
        return dict(title=title.strip(), style=draft["style"])
    except (OSError, model.InvalidModelOutput) as exc:
        raise ValueError("这次拟稿没有完成，已保留原稿。") from exc


def draft_specs(specs, profile):
    """Two editable drafts per format, using only this merchant's public-facing details."""
    def short(value, limit=18):
        value = (value or "").strip()
        return value if len(value) <= limit and not re.search(r"[\r\n]", value) else ""

    name = short(profile.get("name"), 24)
    industry = (profile.get("industry") or "").split("/")[0].strip()
    products = [
        item.strip() for item in re.split(r"[、，,；;\n]", profile.get("product") or "")
        if short(item)
    ][:4]
    subject = next(iter(products), short(industry))
    # Never turn an isolated number, a private note or a partial offer into a price.
    listed = {}
    for line in (profile.get("facts") or "").splitlines():
        match = re.fullmatch(
            r"\s*([^\s：:，,。]{1,18})[：: ]+\s*"
            r"([￥¥]?\d{1,6}(?:\.\d{1,2})?元(?:[/／][\u4e00-\u9fff]{1,4})?)\s*",
            line,
        )
        if match and match[1] in products:
            listed.setdefault(match[1], set()).add(match[2])
    prices = {item: next(iter(values)) for item, values in listed.items() if len(values) == 1}
    shelf_price = prices.get(subject)
    menu_lines = "\n".join(f"{item}  {prices[item]}" if item in prices else item for item in products)
    if not prices:
        menu_lines = (menu_lines or subject or "到店咨询今日可选项目") + "\n具体价格请向店员确认"
    menu_title = f"{subject} · 价目表" if subject and len(products) <= 1 else "店内价目表"
    if re.search(r"茶叶|普洱|茶馆|茶室|熟普|生普", industry + subject):
        menu_title = "茶单"
        welcome, guide = "今天喝点什么茶？", "平时爱喝清爽的，还是醇厚的？\n告诉我们你的口味，一起挑款合适的茶"
    elif re.search(r"咖啡|饮品|奶茶", industry + subject):
        menu_title = "饮品单"
        welcome, guide = "今天想喝点什么？", "喜欢清爽一点，还是浓郁一点？\n告诉我们你的口味，帮你挑一杯"
    elif re.search(r"餐饮|火锅|咖啡|烘焙|甜品|饮品|奶茶", industry + subject):
        welcome, guide = "今天想吃点什么？", "有喜欢的口味，或是需要忌口？\n点单前告诉我们，帮你一起选"
    elif re.search(r"汽修|保养|汽车维修|补胎", industry + subject):
        welcome, guide = "爱车哪里不对劲？", "说说什么时候发现的，听到了什么声音\n先了解检查项目和费用，再决定怎么修"
    else:
        welcome, guide = "进来看看，慢慢选", "说说你想找什么、预算是多少\n我们帮你比较一下，再决定也不迟"
    brief = brief_for(profile.get("industry"))
    if brief:
        welcome = brief.invitation
        guide = brief.choice
    focus = f"聊聊{subject}" if subject else "聊聊你的需要"
    intro = " · ".join(filter(None, [name, subject])) or "欢迎进店"
    confirm = "先了解有哪些选择，再确认价格和细节"
    about = name or "欢迎到店咨询"
    table_note = confirm
    if shelf_price:
        table_note = f"{subject}  {shelf_price}"
    elif brief and len(products) > 1:
        table_note = " · ".join(products[:3])
    elif brief and "茶叶" in industry:
        table_note = "点一壶之前，问问今天能尝哪款茶"
    elif brief:
        table_note = welcome
    # Title, subtitle and body are real input values, never printed placeholders.
    pairs = {
        "x_stand": [(welcome, intro, guide), (focus, about, confirm)],
        "rollup": [(focus, about, guide), ("第一次来，怎么选？", intro, confirm)],
        "board": [(welcome, intro, guide), (intro or welcome, guide.splitlines()[0], confirm)],
        "wall_sticker": [(welcome, intro, "推门进来，和我们聊聊"), ("欢迎光临", intro, guide)],
        "table_card": [(guide.splitlines()[0], intro, guide if not brief else table_note), (welcome, intro, guide)],
        "menu": [(menu_title, about, menu_lines),
                 ("店内可选项目", intro, menu_lines)],
        "flyer": [(welcome, intro, guide), (focus, about, "带着你的问题来，面对面聊一聊\n" + confirm)],
        "coupon": [("到店优惠券", intro, "结账前请出示本券\n使用范围和有效期请向店员确认"),
                   ("到店礼遇", intro, "使用前请先确认适用项目和优惠条件")],
        "shelf_tag": [(subject or "商品信息", name or "选购参考", shelf_price or "规格与价格请询店员"),
                      (subject or "本店选品", "选购前请核对规格", shelf_price or "欢迎询价")],
        "insert_card": [("谢谢你的选择", intro, "收到后请先核对商品和数量\n如有疑问，请保留包装并联系我们"),
                        ("有问题，随时联系", intro, "请保留订单信息，方便我们为你核对")],
        "business_card": [(name or "欢迎联系", subject or "到店咨询", "有想了解的，欢迎随时聊聊"),
                          (name or "保持联系", subject or "咨询与服务", "说说你的需要，一起想办法")],
        "floor_sticker": [("立定跳远挑战", "站在起跳线后，双脚起跳", "请等落地区域空出后再起跳"),
                          ("看看你能跳多远", "从起跳线开始测量", "请先热身，听从现场工作人员指引")],
    }
    notes = {
        "menu": "印刷前请核对项目和价格。" if prices and len(prices) == len(products) else "价格未填全，可在正文里补充。",
        "coupon": "使用前请核对优惠内容、范围和有效期。",
        "shelf_tag": "印刷前请核对规格和售价。",
        "business_card": "可在正文补充公开联系方式，或上传二维码。",
    }
    result = []
    for spec in specs:
        kind = spec["kind"]
        options = pairs.get(kind, [(welcome, intro, guide), (focus, about, confirm)])
        result.append({
            **spec,
            "shortName": SHORT_NAMES.get(kind, spec["name"]),
            "drafts": [dict(title=t, subtitle=s, details=d) for t, s, d in options],
            "draftNote": notes.get(kind, ""),
        })
    return result
