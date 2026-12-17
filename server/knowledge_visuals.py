"""Story-driven illustrated editions of an existing knowledge card. Keep the approved facts in concrete life scenes."""

import re

from .design import visual_requests
from .sketch import INK, Sketch
from .store import DATA, ident

STORY_SINGLE = "story_single"
STORY_COMIC = "story_comic"
STORY_SERIES = "story_series"
STORY_CONTRAST = "story_contrast"
STORY_DIALOGUE = "story_dialogue"
ANIMATION = "knowledge_animation"

# Backward-compatible aliases so legacy callers / saved links route cleanly into story formats.
COMIC = STORY_COMIC
DIAGRAM = STORY_SINGLE
BLUEPRINT = STORY_CONTRAST
SERIES = STORY_SERIES

STORY_FORMATS = (
    STORY_SINGLE,
    STORY_COMIC,
    STORY_SERIES,
    STORY_CONTRAST,
    STORY_DIALOGUE,
)

FORMAT_ALIASES = {
    "knowledge_card": STORY_SINGLE,
    "knowledge_diagram": STORY_SINGLE,
    "knowledge_comic": STORY_COMIC,
    "knowledge_series": STORY_SERIES,
    "knowledge_blueprint": STORY_CONTRAST,
}

LABELS = {
    STORY_SINGLE: "剧情科普单图",
    STORY_COMIC: "四格小故事",
    STORY_SERIES: "3张连环故事图",
    STORY_CONTRAST: "反差对比剧情图",
    STORY_DIALOGUE: "门店对话小剧场",
    ANIMATION: "科普小动画",
}

STYLES = ("illustration", "photo", "film")
STYLE_LABELS = {
    "illustration": "手绘漫画",
    "photo": "清新生活感",
    "film": "干净胶片感",
}
DEFAULT_STYLE_BY_FORMAT = {
    STORY_SINGLE: "illustration",
    STORY_COMIC: "illustration",
    STORY_SERIES: "illustration",
    STORY_CONTRAST: "illustration",
    STORY_DIALOGUE: "illustration",
}
THEME_ALIASES = {
    "paper": "illustration",
    "minimal": "illustration",
    "swiss": "illustration",
    "warm": "film",
    "slate": "photo",
    "blueprint": "photo",
}

MERCHANT_NOTE = "可结合本店真实商品、价格与服务细节微调，不编造未确认的优惠。"

# Story-first fallback palettes (used only when no AI image model is configured).
PALETTES = {
    "illustration": ("#faf4e5", "#36624e", "#dce7c6", "#efce9e"),
    "photo": ("#f2f4f2", "#2f4e5d", "#d8e3e6", "#e7dfd1"),
    "film": ("#fdf2e4", "#91452b", "#f3d8a8", "#e8b9a5"),
}

FORMATS = (
    (
        ANIMATION,
        re.compile(
            r"(?:科普|图解|手绘|白板|漫画|故事|知识点).{0,5}(?:动画|短片|视频)|动画.{0,5}(?:科普|图解|讲解|故事)"
        ),
    ),
    (
        STORY_SERIES,
        re.compile(
            r"(?:拆成|做成|分成|画成|生成).{0,8}(?:[2-9]|两|三|四|五|多)张.{0,8}(?:连环|故事|知识卡|图文)|"
            r"连环故事图?|连环画|系列知识卡|极简知识卡|(?:minimal|swiss).{0,10}知识卡",
            re.I,
        ),
    ),
    (
        STORY_CONTRAST,
        re.compile(
            r"反差对比|对比剧情|踩坑对比|前后对比图|蓝图信息图|科普信息图|蓝图(?:科普|图解|数据)|"
            r"(?:把|将).{0,14}(?:做成|画成|生成)(?:对比图|信息图)|信息图.{0,8}(?:注明来源|比例)"
        ),
    ),
    (
        STORY_DIALOGUE,
        re.compile(
            r"门店对话|对话小剧场|小剧场|对话剧场|一问一答(?:场景|图)"
        ),
    ),
    (
        STORY_COMIC,
        re.compile(
            r"四格小故事|四格漫画|科普漫画|漫画科普|问答漫画|漫画.{0,7}(?:解释|科普|讲|介绍)|"
            r"(?:知识点?|科普|步骤).{0,8}(?:做成|画成|用)漫画|把(?:这|上面|刚才|它).{0,8}画成漫画"
        ),
    ),
    (
        STORY_SINGLE,
        re.compile(
            r"剧情科普|剧情单图|故事科普图|手绘(?:干货卡|科普|图解|步骤图|流程图|知识图)|"
            r"干货知识卡|图解科普|科普图解|用图解.{0,6}(?:解释|讲|画)"
        ),
    ),
)


def normalize_format(kind):
    raw = (kind or "").strip()
    if raw in FORMAT_ALIASES:
        return FORMAT_ALIASES[raw]
    return raw


def is_story_format(kind):
    return normalize_format(kind) in STORY_FORMATS


def is_knowledge_visual(kind):
    norm = normalize_format(kind)
    return norm in STORY_FORMATS or norm == ANIMATION


def format_label(kind):
    norm = normalize_format(kind)
    return LABELS.get(norm, LABELS[STORY_SINGLE])


def normalize_theme(kind, theme=None):
    raw = (theme or "").strip().lower()
    if raw in STYLES:
        return raw
    if raw in THEME_ALIASES:
        return THEME_ALIASES[raw]
    return default_theme(kind)


def requested_format(text):
    text = visual_requests(text or "")
    if re.search(r"只(?:写|要).{0,5}(?:文案|脚本|文字)", text):
        return None
    return next((kind for kind, pattern in FORMATS if pattern.search(text)), None)


def default_theme(kind, query=""):
    norm = normalize_format(kind)
    positive = visual_requests(query or "")
    if positive:
        if re.search(r"实拍|剧照|摄影|纪实|真实场景|生活实拍", positive, re.I):
            return "photo"
        if re.search(r"胶片|复古|电影感|怀旧|film", positive, re.I):
            return "film"
        if re.search(r"手绘|插画|漫画|绘本|水彩", positive, re.I):
            return "illustration"
    return DEFAULT_STYLE_BY_FORMAT.get(norm, "illustration")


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
            raise ValueError("内容文字过长或格式有误，请精简后再制作。")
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
    groups = min(len(points), 3)
    points = [
        " ".join(
            points[i * len(points) // groups : (i + 1) * len(points) // groups]
        ).strip()
        for i in range(groups)
    ]
    if any(len(p) > 300 for p in points):
        raise ValueError("每个科普要点请使用 1–300 字的文字。")
    question = field("painPoint", 400) or field("customerConcern", 400) or field("title", 180) or title
    notice = field("complianceNotice", 350)
    src = field("sourceCaption", 220)
    if src in ("搭两把手行业实务整理", "搭把手行业实务整理", "TruPic 行业实务整理"):
        src = ""
    if notice == MERCHANT_NOTE:
        notice = src
    elif src and src not in notice:
        notice = f"{src}　{notice}".strip()
    return {
        "title": title,
        "question": question,
        "points": points,
        "sayDirectly": field("sayDirectly", 400),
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


def _short_caption(text, limit=18):
    clean = re.sub(r"\s+", " ", (text or "").strip())
    for sep in ("：", ":", "。", "！", "？", "；"):
        head, found, _ = clean.partition(sep)
        if found and 4 <= len(head.strip()) <= limit:
            return head.strip()
    return clean[:limit]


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
    while len(items) < 4:
        items.append(content["title"])
    items = items[:4]
    rows = 2
    gap, left, width = 14, 50, 800
    cell_w = (width - gap) / 2
    cell_h = (bottom - top - gap * (rows - 1)) / rows
    for i, words in enumerate(items):
        x, y = left + (i % 2) * (cell_w + gap), top + (i // 2) * (cell_h + gap)
        page.layer(f"panel-{i + 1}")
        page.rect(x, y, cell_w, cell_h, (sage, clay, "#f0dfba", "#cddcd3")[i], INK, 3)
        bx, by, bw, bh = x + 15, y + 16, cell_w - 30, cell_h * 0.40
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
        page.text(words, (bx + 13, by + 7, bx + bw - 13, by + bh - 7), 28)
        ay = by + bh + 14
        ah = cell_h - (ay - y) - 9
        if i == 0:
            page.art("reader", (x + cell_w * 0.16, ay, cell_w * 0.72, ah))
        elif i == 2:
            page.art(
                _subject(words, content["title"], "cup"),
                (x + cell_w * 0.14, ay, cell_w * 0.72, ah),
            )
        else:
            page.art("guide", (x + cell_w * 0.02, ay, cell_w * 0.57, ah))
            page.art(
                _subject(words, content["title"], "leaf"),
                (x + cell_w * 0.54, ay + ah * 0.14, cell_w * 0.44, ah * 0.78),
            )


def _story_single(page, content, colors, top, bottom):
    paper, accent, sage, clay = colors
    frame_h = bottom - top
    page.layer("story-scene")
    page.rect(50, top, 800, frame_h - 160, sage, INK, 3)
    page.art("reader", (92, top + 46, 320, frame_h - 240))
    page.art("guide", (446, top + 46, 320, frame_h - 240))
    page.art(_subject(" ".join(content["points"]), content["title"], "cup"), (320, top + 200, 260, 260))
    # Minimal story subtitle bar at the bottom of the frame
    bar_y = bottom - 146
    page.rect(50, bar_y, 800, 140, paper, accent, 2)
    caption = _short_caption(content["points"][0] if content["points"] else content["question"], 26)
    page.text(caption, (74, bar_y + 18, 826, bar_y + 124), 34, accent, role="serif")


def _story_contrast(page, content, colors, top, bottom):
    paper, accent, sage, clay = colors
    gap = 20
    half_h = (bottom - top - gap) / 2
    wrong_line = content["question"]
    right_line = content["points"][0] if content["points"] else content["title"]

    page.layer("contrast-before")
    page.rect(50, top, 800, half_h, clay, INK, 3)
    page.rect(70, top + 18, 176, 46, INK)
    page.text("踩坑现场", (76, top + 23, 240, top + 59), 24, paper, align="center")
    page.art("reader", (76, top + 76, 320, half_h - 92))
    page.text(wrong_line, (414, top + 84, 826, top + half_h - 22), 30, INK)

    y2 = top + half_h + gap
    page.layer("contrast-after")
    page.rect(50, y2, 800, half_h, sage, INK, 3)
    page.rect(70, y2 + 18, 176, 46, accent)
    page.text("懂行做法", (76, y2 + 23, 240, y2 + 59), 24, paper, align="center")
    page.art("guide", (76, y2 + 76, 320, half_h - 92))
    page.text(right_line, (414, y2 + 84, 826, y2 + half_h - 22), 30, INK)


def _story_dialogue(page, content, colors, top, bottom):
    paper, accent, sage, clay = colors
    frame_h = bottom - top
    page.layer("dialogue-scene")
    page.rect(50, top, 800, frame_h, sage, INK, 3)
    # Customer speech bubble (top-left)
    page.rect(76, top + 28, 520, 144, paper, INK, 2)
    page.text(f"顾客：{_short_caption(content['question'], 26)}", (96, top + 44, 578, top + 158), 28, INK)
    # Merchant reply bubble (mid-right)
    reply = content.get("sayDirectly") or (content["points"][0] if content["points"] else content["title"])
    page.rect(256, top + 206, 568, 168, clay, accent, 2)
    page.text(f"老板：{_short_caption(reply, 34)}", (276, top + 222, 806, top + 360), 28, INK)
    # Two characters with tangible prop
    art_y = top + 402
    art_h = bottom - art_y - 22
    page.art("reader", (76, art_y, 310, art_h))
    page.art(_subject(reply, content["title"], "cup"), (340, art_y + 40, 210, art_h - 60))
    page.art("guide", (516, art_y, 310, art_h))


def _story_series_plan(content):
    pts = content["points"]
    act1 = content["question"] or (pts[0] if pts else content["title"])
    act2 = pts[0] if pts else content["title"]
    act3 = pts[-1] if len(pts) > 1 else (content.get("sayDirectly") or content["title"])
    return [
        {"index": 1, "label": "第1幕 · 起因", "actor": "reader", "line": act1, "cue": "右滑看转折 →"},
        {"index": 2, "label": "第2幕 · 转折", "actor": "compare", "line": act2, "cue": "右滑看结局 →"},
        {"index": 3, "label": "第3幕 · 结局", "actor": "guide", "line": act3, "cue": "故事讲完 ✓"},
    ]


def _render_series_slide(page, content, colors, shop, slot, total):
    paper, accent, sage, clay = colors
    idx = slot["index"]
    page.layer("header")
    page.text(f"{LABELS[STORY_SERIES]} · {slot['label']}", (50, 26, 660, 74), 26, accent)
    page.text(f"0{idx} / 0{total}", (680, 26, 850, 74), 26, accent, align="right")
    page.text(content["title"], (50, 80, 850, 194), 50, role="serif")

    page.layer("story-panel")
    fill = (clay, sage, "#f0dfba")[idx - 1]
    page.rect(50, 212, 800, 620, fill, INK, 3)
    if slot["actor"] == "compare":
        page.art("reader", (84, 246, 290, 540))
        page.art("guide", (520, 246, 290, 540))
        page.art(_subject(slot["line"], content["title"], "cup"), (342, 340, 216, 260))
    else:
        page.art(slot["actor"], (110, 242, 410, 550))
        page.art(_subject(slot["line"], content["title"], "leaf"), (520, 340, 270, 340))

    page.layer("subtitle")
    page.rect(50, 854, 800, 188, paper, accent, 2)
    page.text(slot["line"], (76, 874, 824, 1022), 31, INK)

    page.layer("footer")
    _footer(page, content, shop, 1074, 900, 1200)
    page.text(slot["cue"], (620, 1084, 850, 1140), 22, accent, align="right")


def _save_sketch(folder, page):
    cid = ident()
    page.image.save(folder / f"{cid}.png")
    (folder / f"{cid}.svg").write_bytes(page.svg_bytes())
    (folder / f"{cid}.excalidraw").write_text(page.excalidraw(), encoding="utf-8")
    url = f"/api/agent/knowledge-cards/{cid}"
    return cid, url, url + "/source/svg", url + "/source/excalidraw"


def render_card(tenant, card, kind, profile=None, theme=None):
    norm_kind = normalize_format(kind)
    if norm_kind not in STORY_FORMATS:
        norm_kind = STORY_SINGLE
    resolved_theme = normalize_theme(norm_kind, theme)
    content = card_content(card)
    shop = (profile or {}).get("name", "")
    folder = DATA / tenant / "knowledge_cards"
    folder.mkdir(parents=True, exist_ok=True)
    colors = PALETTES[resolved_theme]

    if norm_kind == STORY_SERIES:
        plan = _story_series_plan(content)
        pages = []
        for slot in plan:
            page = Sketch((900, 1200), colors[0])
            _render_series_slide(page, content, colors, shop, slot, len(plan))
            cid, url, svg_url, draw_url = _save_sketch(folder, page)
            pages.append({
                "id": cid,
                "index": slot["index"],
                "label": slot["label"],
                "headline": _short_caption(slot["line"], 22),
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
            "format": STORY_SERIES,
            "formatLabel": LABELS[STORY_SERIES],
            "theme": resolved_theme,
            "styleLabel": STYLE_LABELS[resolved_theme],
            "headline": content["title"],
            "pages": pages,
        }

    page = Sketch((900, 1200), colors[0])
    page.layer("heading")
    page.text(f"{LABELS[norm_kind]} · {STYLE_LABELS[resolved_theme]}", (50, 25, 840, 80), 26, colors[1])
    page.text(content["title"], (48, 79, 850, 211), 54, role="serif")
    bottom = 1072 if shop or content["notice"] or content["fictional"] else 1146
    if norm_kind == STORY_COMIC:
        _comic(page, content, colors, 229, bottom)
    elif norm_kind == STORY_CONTRAST:
        _story_contrast(page, content, colors, 229, bottom)
    elif norm_kind == STORY_DIALOGUE:
        _story_dialogue(page, content, colors, 229, bottom)
    else:
        _story_single(page, content, colors, 229, bottom)
    _footer(page, content, shop, 1096, 900, 1200)
    cid, url, svg_url, draw_url = _save_sketch(folder, page)
    return {
        "id": cid,
        "imageUrl": url,
        "svgUrl": svg_url,
        "drawingUrl": draw_url,
        "format": norm_kind,
        "formatLabel": LABELS[norm_kind],
        "theme": resolved_theme,
        "styleLabel": STYLE_LABELS[resolved_theme],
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
            "camera": "故事分镜逐幕展开",
            "line": line,
            "caption": "",
            "purpose": "抛出情景" if i == 0 else "展开剧情",
        }
        for i, line in enumerate(words)
    ]
