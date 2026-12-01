"""Illustrated editions of an existing knowledge card. Keep the approved facts on the page."""

import re

from .design import visual_requests
from .sketch import INK, Sketch
from .store import DATA, ident

COMIC = "knowledge_comic"
DIAGRAM = "knowledge_diagram"
ANIMATION = "knowledge_animation"
LABELS = {COMIC: "问答漫画", DIAGRAM: "手绘图解", ANIMATION: "科普小动画"}
MERCHANT_NOTE = "可结合本店真实商品、价格与服务细节微调，不编造未确认的优惠。"
PALETTES = {
    "paper": ("#faf4e5", "#36624e", "#dce7c6", "#efce9e"),
    "warm": ("#fff4e4", "#94492d", "#f5ddad", "#edbfaf"),
    "slate": ("#f0f4f2", "#37566b", "#d9e6e8", "#dddec0"),
}
FORMATS = (
    (
        ANIMATION,
        re.compile(
            r"(?:科普|图解|手绘|白板|漫画|知识点).{0,5}(?:动画|短片|视频)|动画.{0,5}(?:科普|图解|讲解)"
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


def requested_format(text):
    text = visual_requests(text or "")
    if re.search(r"只(?:写|要).{0,5}(?:文案|脚本|文字)", text):
        return None
    return next((kind for kind, pattern in FORMATS if pattern.search(text)), None)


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
    return {
        "title": title,
        "question": question,
        "points": points,
        "fictional": bool(card.get("isFictionalCase")),
        "notice": notice,
    }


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


def _footer(page, content, shop, y, w, h):
    notice = content["notice"] or shop
    if content["fictional"] and "虚构情景示例" not in notice:
        notice = "虚构情景示例　" + notice
    if notice:
        page.layer("source")
        page.rect(w * 0.06, y, w * 0.88, 2, INK)
        page.text(notice, (w * 0.06, y + 6, w * 0.94, h * 0.985), min(w, h) * 0.0265)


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


def render_card(tenant, card, kind, profile=None, theme="paper"):
    content = card_content(card)
    if theme not in PALETTES:
        theme = "paper"
    colors = PALETTES[theme]
    page = Sketch((900, 1200), colors[0])
    page.layer("heading")
    page.text(LABELS[kind], (50, 25, 840, 80), 27, colors[1])
    page.text(content["title"], (48, 79, 850, 211), 58, role="serif")
    shop = (profile or {}).get("name", "")
    bottom = 1072 if shop or content["notice"] or content["fictional"] else 1146
    if kind == COMIC:
        _comic(page, content, colors, 229, bottom)
    else:
        _diagram(page, content, colors, 229, bottom)
    _footer(page, content, shop, 1096, 900, 1200)
    folder = DATA / tenant / "knowledge_cards"
    folder.mkdir(parents=True, exist_ok=True)
    cid = ident()
    page.image.save(folder / f"{cid}.png")
    (folder / f"{cid}.svg").write_bytes(page.svg_bytes())
    (folder / f"{cid}.excalidraw").write_text(page.excalidraw(), encoding="utf-8")
    url = f"/api/agent/knowledge-cards/{cid}"
    return {
        "id": cid,
        "imageUrl": url,
        "svgUrl": url + "/source/svg",
        "drawingUrl": url + "/source/excalidraw",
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
