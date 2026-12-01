"""Merchant-facing print formats and the places where people use them."""

import re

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
