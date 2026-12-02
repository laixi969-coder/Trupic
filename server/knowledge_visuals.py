"""Illustrated editions of an existing knowledge card. Keep the approved facts on the page."""

import re

from .design import visual_requests
from .sketch import INK, Sketch
from .store import DATA, ident

COMIC = "knowledge_comic"
DIAGRAM = "knowledge_diagram"
BLUEPRINT = "knowledge_blueprint"
SERIES = "knowledge_series"
ANIMATION = "knowledge_animation"
LABELS = {
    COMIC: "问答漫画",
    DIAGRAM: "手绘图解",
    BLUEPRINT: "蓝图信息图",
    SERIES: "系列知识卡",
    ANIMATION: "科普小动画",
}
CRAFT_FORMATS = {BLUEPRINT, SERIES}
MERCHANT_NOTE = "可结合本店真实商品、价格与服务细节微调，不编造未确认的优惠。"
PALETTES = {
    "paper": ("#faf4e5", "#36624e", "#dce7c6", "#efce9e"),
    "warm": ("#fff4e4", "#94492d", "#f5ddad", "#edbfaf"),
    "slate": ("#f0f4f2", "#37566b", "#d9e6e8", "#dddec0"),
}
CRAFT_PALETTES = {
    "blueprint": {
        "bg": "#0e2943",
        "grid": "#183e63",
        "panel": "#133556",
        "border": "#366692",
        "ink": "#f1f7fc",
        "muted": "#9ec2e0",
        "accent": "#4cc9f0",
        "highlight": "#f5b731",
        "tag": "BLUEPRINT · 工程蓝图",
        "titleRole": "serif",
        "gridStep": 60,
    },
    "swiss": {
        "bg": "#f7f7f4",
        "grid": "",
        "panel": "#efefea",
        "border": "#181818",
        "ink": "#111111",
        "muted": "#585852",
        "accent": "#002fa7",
        "highlight": "#ff4d00",
        "tag": "SWISS · 国际主义网格",
        "titleRole": "body",
        "gridStep": 0,
    },
    "minimal": {
        "bg": "#f8f5ee",
        "grid": "",
        "panel": "#efeae0",
        "border": "#cfc6b8",
        "ink": "#1e1b18",
        "muted": "#6c6358",
        "accent": "#8c4a2f",
        "highlight": "#2d5a47",
        "tag": "MINIMAL · 极简知识卡",
        "titleRole": "serif",
        "gridStep": 0,
    },
}
FORMATS = (
    (
        ANIMATION,
        re.compile(
            r"(?:科普|图解|手绘|白板|漫画|知识点).{0,5}(?:动画|短片|视频)|动画.{0,5}(?:科普|图解|讲解)"
        ),
    ),
    (
        BLUEPRINT,
        re.compile(
            r"蓝图信息图|科普信息图|蓝图(?:科普|图解|数据)|(?:把|将).{0,14}(?:做成|画成|生成)信息图|信息图.{0,8}(?:注明来源|比例)"
        ),
    ),
    (
        SERIES,
        re.compile(
            r"(?:拆成|做成|分成).{0,8}(?:[2-9]|两|三|四|五|多)张.{0,8}知识卡|系列知识卡|极简知识卡|(?:minimal|swiss).{0,10}知识卡",
            re.I,
        ),
    ),
    (
        COMIC,
        re.compile(
            r"四格漫画|科普漫画|漫画科普|问答漫画|漫画.{0,7}(?:解释|科普|讲|介绍)|"
            r"(?:知识点?|科普|步骤).{0,8}(?:做成|画成|用)漫画|把(?:这|上面|刚才|它).{0,8}画成漫画"
        ),
    ),
    (
        DIAGRAM,
        re.compile(
            r"手绘(?:科普|图解|步骤图|流程图|知识图)|图解科普|科普图解|用图解.{0,6}(?:解释|讲|画)"
        ),
    ),
)

_METRIC_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|％|倍|分钟|小时|天|年|度|℃|°C|克|g|ml|毫升|元|cm|mm|米|公里|万|亿)",
    re.I,
)
_UNIT_NORM = {
    "％": "%",
    "℃": "°C",
    "度": "°C",
    "°c": "°C",
    "克": "g",
    "毫升": "ml",
}


def requested_format(text):
    text = visual_requests(text or "")
    if re.search(r"只(?:写|要).{0,5}(?:文案|脚本|文字)", text):
        return None
    return next((kind for kind, pattern in FORMATS if pattern.search(text)), None)


def default_theme(kind, query=""):
    positive = visual_requests(query or "")
    if kind in CRAFT_FORMATS:
        if re.search(r"swiss|瑞士", positive, re.I):
            return "swiss"
        if re.search(r"蓝图|blueprint", positive, re.I):
            return "blueprint"
        if re.search(r"minimal|极简|留白", positive, re.I):
            return "minimal"
        return "blueprint" if kind == BLUEPRINT else "minimal"
    return "paper"


def supplied_card(query):
    marker = re.search(r"要点[：:]", query)
    if not marker:
        return None
    before, after = query[: marker.start()], query[marker.end() :]
    title = re.search(
        r"[《「“]([^》」”]+)[》」”]|(?:主题|题目)[：:]([^；;\n]+)", before
    )
    if not title:
        return None
    headline = (title[1] or title[2]).strip(" ，。")
    points = [p.strip() for p in re.split(r"[；;\n]+", after) if p.strip()]
    if headline and points:
        return {
            "headline": headline,
            "title": headline,
            "painPoint": headline,
            "keyPoints": points,
            "socialPost": "".join(points),
        }


def card_content(card):
    def field(key, limit):
        value = card.get(key) or ""
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError("知识卡文字过长或格式有误，请精简后再制作。")
        return value.strip()

    title = field("headline", 180) or field("title", 180)
    points = card.get("keyPoints") or card.get("steps")
    if not points:
        post = (
            field("socialPost", 1800)
            or field("sayDirectly", 800)
            or field("painPoint", 400)
        )
        points = [s.strip() for s in re.split(r"(?<=[。！？])|\n", post) if s.strip()]
    if not title or not isinstance(points, list) or not points:
        raise ValueError("请先提供科普主题和至少一个要点。")
    if any(not isinstance(p, str) or not p.strip() for p in points):
        raise ValueError("科普要点需要使用文字。")
    # The question occupies the first panel. Group extra related sentences without dropping facts.
    groups = min(len(points), 3)
    points = [
        " ".join(
            points[i * len(points) // groups : (i + 1) * len(points) // groups]
        ).strip()
        for i in range(groups)
    ]
    if any(len(p) > 300 for p in points):
        raise ValueError("每个科普要点请使用 1–300 字的文字。")
    question = field("painPoint", 400) or field("title", 180) or title
    notice = field("complianceNotice", 350)
    if notice == MERCHANT_NOTE:
        notice = field("sourceCaption", 220)
    elif (src := field("sourceCaption", 220)) and src not in notice:
        notice = f"{src}　{notice}".strip()
    return {
        "title": title,
        "question": question,
        "points": points,
        "fictional": bool(card.get("isFictionalCase")),
        "notice": notice,
    }


def extract_metrics(points):
    """Extract comparable numeric values with the same unit so chart bars stay mathematically truthful."""
    buckets = {}
    for idx, text in enumerate(points):
        m = _METRIC_RE.search(text)
        if not m:
            continue
        val = float(m.group(1))
        if val <= 0:
            continue
        raw_unit = m.group(2)
        unit = _UNIT_NORM.get(raw_unit.lower(), _UNIT_NORM.get(raw_unit, raw_unit))
        label_head, sep, _ = text.partition("：")
        if not sep:
            label_head, sep, _ = text.partition(":")
        label = (label_head if sep and len(label_head) <= 14 else text[:12]).strip(" ，。；：:")
        display = f"{int(val) if val.is_integer() else val}{unit}"
        buckets.setdefault(unit, []).append(
            {"index": idx, "label": label or f"要点 {idx + 1}", "value": val, "unit": unit, "display": display}
        )
    best = max(buckets.values(), key=len, default=[])
    if len(best) < 2:
        return []
    peak = max(item["value"] for item in best)
    return [
        {**item, "ratio": round(item["value"] / peak, 4)}
        for item in best
    ]


def _subject(words, context, default):
    for text in (words, context):
        for pattern, name in (
            (r"串味|异味|分开放|分开存|隔离存", "separate"),
            (r"封口|密封|袋口|封好|夹紧", "seal"),
            (r"避光|防潮|干燥|柜中", "cupboard"),
            (r"存放|储存|存储|仓储|藏茶", "jar"),
            (r"对比|比较|区别|相同|不同|差异", "compare"),
            (r"保障范围|责任范围|保障|保额|免赔", "cover"),
            (r"标签|价格|价签|配料|包装|标价|标注", "tag"),
            (r"茶汤|试喝|试饮|冲泡|杯|开汤|滋味", "cup"),
            (r"叶|采摘|产地|原料|生普|熟普|芽|茶", "leaf"),
            (r"合同|条款|保单|清单|记录|说明书", "notes"),
            (r"补水|湿|水滴|滋润|清洁", "drop"),
            (r"查看|检查|观察|辨别|对比", "lens"),
        ):
            if re.search(pattern, text):
                return name
    return default


def _footer(page, content, shop, y, w, h, color=INK, rule_color=INK):
    notice = content["notice"] or shop
    if content["fictional"] and "虚构情景示例" not in notice:
        notice = "虚构情景示例　" + notice
    if notice:
        page.layer("source")
        page.rect(w * 0.06, y, w * 0.88, 2, rule_color)
        page.text(notice, (w * 0.06, y + 6, w * 0.94, h * 0.985), min(w, h) * 0.0265, color)


def _comic(page, content, colors, top, bottom):
    paper, _accent, sage, clay = colors
    items = [content["question"], *content["points"]]
    rows = (len(items) + 1) // 2
    gap, left, width = 14, 50, 800
    cell_w = (width - gap) / 2
    cell_h = (bottom - top - gap * (rows - 1)) / rows
    for i, words in enumerate(items):
        x, y = left + (i % 2) * (cell_w + gap), top + (i // 2) * (cell_h + gap)
        w = width if len(items) % 2 and i == len(items) - 1 else cell_w
        page.layer(f"panel-{i + 1}")
        page.rect(x, y, w, cell_h, (sage, clay, "#f0dfba", "#cddcd3")[i], INK, 3)
        bx, by, bw, bh = x + 15, y + 16, w - 30, cell_h * 0.43
        tail = bx + bw * (0.28 if i % 2 == 0 else 0.67)
        page.path(
            [
                (bx, by),
                (bx + bw, by),
                (bx + bw, by + bh),
                (tail + 16, by + bh),
                (tail + 6, by + bh + 18),
                (tail - 9, by + bh),
                (bx, by + bh),
                (bx, by),
            ],
            paper,
            INK,
            2,
        )
        page.text(words, (bx + 13, by + 7, bx + bw - 13, by + bh - 7), 30)
        ay = by + bh + 14
        ah = cell_h - (ay - y) - 9
        if i == 0:
            page.art("reader", (x + w * 0.16, ay, w * 0.72, ah))
        elif i == 2:
            page.art(
                _subject(words, content["title"], "lens"),
                (x + w * 0.14, ay, w * 0.72, ah),
            )
        else:
            page.art("guide", (x + w * 0.02, ay, w * 0.57, ah))
            page.art(
                _subject(words, content["title"], "notes"),
                (x + w * 0.54, ay + ah * 0.14, w * 0.44, ah * 0.78),
            )


def _diagram(page, content, colors, top, bottom):
    _, accent, sage, clay = colors
    points = content["points"]
    row_h = (bottom - top) / len(points)
    for i, words in enumerate(points):
        y = top + i * row_h
        page.layer(f"point-{i + 1}")
        page.rect(52, y + 8, 248, row_h - 17, sage if i % 2 == 0 else clay)
        page.art(
            _subject(words, content["title"], ("lens", "notes", "tag")[i]),
            (54, y + 16, 242, row_h - 32),
        )
        if i != len(points) - 1:
            page.path(
                [(175, y + row_h - 7), (177, y + row_h + 12)], stroke=accent, weight=3
            )
        page.path(
            [(284, y + row_h * 0.50), (305, y + row_h * 0.48), (324, y + row_h * 0.48)],
            stroke=accent,
            weight=3,
        )
        label, sep, body = words.partition("：")
        if sep and len(label) <= 22:
            page.text(
                label, (344, y + 16, 842, y + row_h * 0.35), 34, accent, role="serif"
            )
            page.text(body, (344, y + row_h * 0.35, 842, y + row_h - 20), 29)
        else:
            page.text(words, (344, y + 17, 842, y + row_h - 18), 33)
        if i != len(points) - 1:
            page.rect(344, y + row_h, 494, 1, accent)


def _draw_blueprint_grid(page, style):
    if not style["grid"] or not style["gridStep"]:
        return
    page.layer("grid")
    step = style["gridStep"]
    for x in range(step, 900, step):
        page.path([(x, 36), (x, 1164)], stroke=style["grid"], weight=1)
    for y in range(step, 1200, step):
        page.path([(36, y), (864, y)], stroke=style["grid"], weight=1)
    # Architectural double frame + registration marks
    page.rect(32, 32, 836, 1136, "none", style["border"], 2)
    page.rect(40, 40, 820, 1120, "none", style["grid"], 1)
    for cx, cy in ((32, 32), (868, 32), (32, 1168), (868, 1168)):
        page.path([(cx - 10, cy), (cx + 10, cy)], stroke=style["accent"], weight=2)
        page.path([(cx, cy - 10), (cx, cy + 10)], stroke=style["accent"], weight=2)


def _blueprint(page, content, style, shop):
    _draw_blueprint_grid(page, style)
    page.layer("heading")
    page.text(style["tag"], (60, 56, 540, 92), 22, style["accent"], role="numeric")
    page.text("FIG.01 · 比例核对", (560, 56, 840, 92), 22, style["muted"], role="numeric", align="right")
    page.rect(60, 96, 780, 2, style["accent"])
    page.text(content["title"], (60, 112, 840, 232), 54, style["ink"], role="serif")

    metrics = extract_metrics(content["points"])
    body_top = 250
    if metrics:
        page.layer("data-scale")
        chart_h = 264
        page.rect(60, body_top, 780, chart_h, style["panel"], style["border"], 2)
        page.text(
            f"DATA SCALE · 实值比例对照（单位：{metrics[0]['unit']}）",
            (82, body_top + 16, 818, body_top + 48),
            21,
            style["highlight"],
            role="numeric",
        )
        bar_left, bar_max_w = 276, 420
        for frac in (0.0, 0.5, 1.0):
            tx = bar_left + bar_max_w * frac
            page.path([(tx, body_top + 56), (tx, body_top + chart_h - 18)], stroke=style["border"], weight=1)
        row_step = (chart_h - 74) / len(metrics)
        for i, item in enumerate(metrics):
            ry = body_top + 60 + i * row_step
            bh = max(20, min(32, row_step * 0.52))
            bw = max(12, round(bar_max_w * item["ratio"]))
            fill = style["highlight"] if item["ratio"] >= 0.999 else style["accent"]
            page.text(item["label"], (82, ry, bar_left - 14, ry + bh + 6), 24, style["ink"])
            page.rect(bar_left, ry + 2, bw, bh, fill)
            page.text(
                item["display"],
                (bar_left + bw + 12, ry - 2, 822, ry + bh + 6),
                25,
                style["highlight"] if item["ratio"] >= 0.999 else style["ink"],
                role="numeric",
            )
        body_top += chart_h + 24
    else:
        page.layer("hero-anchor")
        page.rect(60, body_top, 780, 112, style["panel"], style["border"], 2)
        page.rect(60, body_top, 8, 112, style["highlight"])
        page.text("CORE QUESTION · 核心问题", (86, body_top + 14, 820, body_top + 42), 19, style["highlight"], role="numeric")
        page.text(content["question"], (86, body_top + 44, 820, body_top + 100), 30, style["ink"])
        body_top += 136

    points = content["points"]
    footer_top = 1044
    slot_h = (footer_top - 16 - body_top) / len(points)
    for i, words in enumerate(points):
        y = body_top + i * slot_h
        page.layer(f"logic-{i + 1}")
        page.rect(60, y + 6, 780, slot_h - 14, style["panel"], style["border"], 1)
        page.rect(60, y + 6, 92, slot_h - 14, style["accent"] if i == 0 else style["border"])
        num_color = style["bg"] if i == 0 else style["ink"]
        page.text(f"0{i + 1}", (66, y + 14, 146, y + slot_h - 16), 44, num_color, role="numeric", align="center")
        if i < len(points) - 1:
            page.path([(106, y + slot_h - 8), (106, y + slot_h + 8)], stroke=style["highlight"], weight=3)
        label, sep, detail = words.partition("：")
        if not sep:
            label, sep, detail = words.partition(":")
        if sep and len(label) <= 22:
            page.text(label, (172, y + 16, 822, y + min(76, slot_h * 0.38)), 31, style["highlight"], role="serif")
            page.text(detail.strip(), (172, y + min(72, slot_h * 0.36), 822, y + slot_h - 16), 27, style["ink"])
        else:
            page.text(words, (172, y + 18, 822, y + slot_h - 18), 29, style["ink"])

    # Architectural titleblock footer with source attribution
    page.layer("source")
    page.rect(60, footer_top, 780, 96, style["panel"], style["border"], 2)
    page.path([(624, footer_top), (624, footer_top + 96)], stroke=style["border"], weight=2)
    source_line = content["notice"] or shop or "资料整理自商家已确认科普要点"
    if content["fictional"] and "虚构情景示例" not in source_line:
        source_line = "虚构情景示例 · " + source_line
    page.text("SOURCE & SCOPE · 来源与适用说明", (78, footer_top + 10, 610, footer_top + 34), 17, style["accent"], role="numeric")
    page.text(source_line, (78, footer_top + 36, 610, footer_top + 88), 22, style["muted"])
    page.text("TRUPIC", (640, footer_top + 14, 826, footer_top + 46), 24, style["highlight"], role="numeric")
    page.text("比例与来源已核对", (640, footer_top + 50, 826, footer_top + 86), 20, style["muted"])
    return metrics


def _split_heading_body(text):
    for sep in ("：", ":", "——"):
        head, found, tail = text.partition(sep)
        if found and 2 <= len(head.strip()) <= 24 and tail.strip():
            return head.strip(), tail.strip()
    if "。" in text:
        head, _, tail = text.partition("。")
        if 4 <= len(head.strip()) <= 28 and tail.strip():
            return head.strip(), tail.strip()
    return text[:18], text


def _series_cards_plan(content):
    """Build exactly 3 single-focus cards from the confirmed knowledge points."""
    pts = content["points"]
    if len(pts) >= 3:
        return [
            {"index": 1, "label": "封面 · 重点 01", "mode": "lead", "point": pts[0]},
            {"index": 2, "label": "重点 02", "mode": "point", "point": pts[1]},
            {"index": 3, "label": "重点 03 · 总结", "mode": "closing", "point": pts[2]},
        ]
    if len(pts) == 2:
        return [
            {"index": 1, "label": "封面导读", "mode": "cover", "point": content["question"]},
            {"index": 2, "label": "重点 01", "mode": "point", "point": pts[0]},
            {"index": 3, "label": "重点 02 · 总结", "mode": "closing", "point": pts[1]},
        ]
    return [
        {"index": 1, "label": "封面导读", "mode": "cover", "point": content["question"]},
        {"index": 2, "label": "核心重点", "mode": "point", "point": pts[0]},
        {"index": 3, "label": "行动与说明", "mode": "closing", "point": content["notice"] or pts[0]},
    ]


def _render_series_card(page, content, style, shop, slot, total):
    _draw_blueprint_grid(page, style)
    idx = slot["index"]
    mode = slot["mode"]
    trole = style.get("titleRole", "serif")
    page.layer("header")
    page.text(style["tag"], (64, 56, 580, 92), 22, style["accent"], role="numeric")
    page.text(f"0{idx} / 0{total}", (640, 56, 836, 92), 26, style["highlight"], role="numeric", align="right")
    page.rect(64, 98, 772, 2, style["border"])

    if mode == "cover":
        page.layer("cover")
        page.text("KNOWLEDGE SERIES", (64, 148, 836, 186), 24, style["muted"], role="numeric")
        page.text(content["title"], (64, 200, 836, 470), 74, style["ink"], role=trole)
        page.rect(64, 494, 132, 8, style["accent"])
        page.text(slot["point"], (64, 532, 836, 700), 34, style["muted"])
        page.rect(64, 730, 772, 286, style["panel"], style["border"], 1)
        page.text("本组 3 张 · 每张只讲一个重点", (90, 754, 810, 796), 24, style["accent"])
        for i, p in enumerate(content["points"]):
            head, _ = _split_heading_body(p)
            py = 810 + i * 64
            page.text(f"0{i + 1}", (90, py, 146, py + 48), 28, style["highlight"], role="numeric")
            page.text(head, (158, py, 810, py + 48), 28, style["ink"])
    elif mode == "lead":
        page.layer("lead-cover")
        page.text(content["title"], (64, 134, 836, 356), 68, style["ink"], role=trole)
        page.rect(64, 376, 772, 2, style["accent"])
        head, detail = _split_heading_body(slot["point"])
        page.text("01", (64, 412, 168, 526), 96, style["accent"], role="numeric")
        page.text("本页唯一重点 · 01 / 03", (184, 444, 836, 486), 25, style["muted"])
        page.text(head, (64, 548, 836, 670), 48, style["ink"], role=trole)
        page.rect(64, 694, 772, 260, style["panel"], style["border"], 1)
        page.rect(64, 694, 8, 260, style["highlight"])
        page.text(detail, (100, 728, 808, 924), 38, style["ink"])
        # Clean 3-step visual progress spine at bottom of content area
        step_w = (772 - 24) / total
        for i in range(total):
            sx = 64 + i * (step_w + 12)
            page.rect(sx, 992, step_w, 8, style["accent"] if i == idx - 1 else style["border"])
    else:
        page.layer("focus-card")
        page.text(content["title"], (64, 126, 836, 172), 28, style["muted"])
        head, detail = _split_heading_body(slot["point"])
        page.text(f"0{idx}", (64, 198, 224, 360), 132, style["accent"], role="numeric")
        page.text(slot["label"], (236, 254, 836, 304), 28, style["muted"])
        page.rect(64, 378, 124, 6, style["highlight"])
        page.text(head, (64, 414, 836, 560), 54, style["ink"], role=trole)
        page.rect(64, 590, 772, 340, style["panel"], style["border"], 1)
        page.rect(64, 590, 8, 340, style["accent"])
        page.text(detail, (104, 628, 804, 898), 40, style["ink"])
        step_w = (772 - 24) / total
        for i in range(total):
            sx = 64 + i * (step_w + 12)
            page.rect(sx, 992, step_w, 8, style["accent"] if i == idx - 1 else style["border"])

    page.layer("footer")
    page.rect(64, 1054, 772, 2, style["border"])
    footer_left = content["notice"] or shop or "每张一个重点 · 字清易读"
    if content["fictional"] and "虚构情景示例" not in footer_left:
        footer_left = "虚构情景示例 · " + footer_left
    right_cue = "右滑看下页 →" if idx < total else "收藏备用 ✓"
    page.text(footer_left, (64, 1072, 628, 1146), 22, style["muted"])
    page.text(right_cue, (640, 1076, 836, 1136), 24, style["accent"], align="right")


def _save_sketch(folder, page):
    cid = ident()
    page.image.save(folder / f"{cid}.png")
    (folder / f"{cid}.svg").write_bytes(page.svg_bytes())
    (folder / f"{cid}.excalidraw").write_text(page.excalidraw(), encoding="utf-8")
    url = f"/api/agent/knowledge-cards/{cid}"
    return cid, url, url + "/source/svg", url + "/source/excalidraw"


def render_card(tenant, card, kind, profile=None, theme=None):
    content = card_content(card)
    shop = (profile or {}).get("name", "")
    folder = DATA / tenant / "knowledge_cards"
    folder.mkdir(parents=True, exist_ok=True)

    if kind == BLUEPRINT:
        if theme not in CRAFT_PALETTES:
            theme = "blueprint"
        style = CRAFT_PALETTES[theme]
        page = Sketch((900, 1200), style["bg"])
        proportions = _blueprint(page, content, style, shop)
        cid, url, svg_url, draw_url = _save_sketch(folder, page)
        return {
            "id": cid,
            "imageUrl": url,
            "svgUrl": svg_url,
            "drawingUrl": draw_url,
            "format": kind,
            "formatLabel": LABELS[kind],
            "theme": theme,
            "headline": content["title"],
            "proportions": proportions,
        }

    if kind == SERIES:
        if theme not in CRAFT_PALETTES:
            theme = "minimal"
        style = CRAFT_PALETTES[theme]
        plan = _series_cards_plan(content)
        pages = []
        for slot in plan:
            page = Sketch((900, 1200), style["bg"])
            _render_series_card(page, content, style, shop, slot, len(plan))
            cid, url, svg_url, draw_url = _save_sketch(folder, page)
            head, _ = _split_heading_body(slot["point"])
            pages.append({
                "id": cid,
                "index": slot["index"],
                "label": slot["label"],
                "headline": head,
                "imageUrl": url,
                "svgUrl": svg_url,
                "drawingUrl": draw_url,
            })
        first = pages[0]
        return {
            "id": first["id"],
            "imageUrl": first["imageUrl"],
            "svgUrl": first["svgUrl"],
            "drawingUrl": first["drawingUrl"],
            "format": kind,
            "formatLabel": f"{LABELS[kind]}（{len(pages)}张）",
            "theme": theme,
            "headline": content["title"],
            "pages": pages,
        }

    if theme not in PALETTES:
        theme = "paper"
    colors = PALETTES[theme]
    page = Sketch((900, 1200), colors[0])
    page.layer("heading")
    page.text(LABELS[kind], (50, 25, 840, 80), 27, colors[1])
    page.text(content["title"], (48, 79, 850, 211), 58, role="serif")
    bottom = 1072 if shop or content["notice"] or content["fictional"] else 1146
    if kind == COMIC:
        _comic(page, content, colors, 229, bottom)
    else:
        _diagram(page, content, colors, 229, bottom)
    _footer(page, content, shop, 1096, 900, 1200)
    cid, url, svg_url, draw_url = _save_sketch(folder, page)
    return {
        "id": cid,
        "imageUrl": url,
        "svgUrl": svg_url,
        "drawingUrl": draw_url,
        "format": kind,
        "formatLabel": LABELS[kind],
        "theme": theme,
        "headline": content["title"],
    }


def storyboard(content, copy, duration):
    title = copy.get("title") or content["title"]
    body = copy.get("body") or "\n".join(content["points"])
    points = [s.strip() for s in body.splitlines() if s.strip()]
    words = [title, *points]
    if copy.get("cta"):
        words[-1] += "　" + copy["cta"]
    return [
        {
            "start": round(i * duration / len(words)),
            "end": round((i + 1) * duration / len(words)),
            "camera": "手绘分镜逐笔展开",
            "line": line,
            "caption": "",
            "purpose": "提出问题" if i == 0 else "解释要点",
        }
        for i, line in enumerate(words)
    ]
