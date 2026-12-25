"""Story-driven illustrated editions of an existing knowledge card.
Combines 10 diverse editorial color worlds (including cobalt zine, coral pop,
violet studio, sunlit citrus, nordic teal, terracotta film, and rich midnight/obsidian
dark modes), 2x anti-aliased illustrations, organic speech bubbles, and factual-number
highlighting while preserving every approved word verbatim in PNG, SVG, and Excalidraw."""

import hashlib
import re

from .design import visual_requests
from .visual_subject import drawing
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

KICKERS = {
    STORY_SINGLE: "行家图解",
    STORY_COMIC: "四格小故事",
    STORY_CONTRAST: "一眼看懂对比",
    STORY_DIALOGUE: "门店小剧场",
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

# Legacy 4-tuple palettes kept for backward-compatible callers like knowledge_film.py.
PALETTES = {
    "illustration": ("#eef4fc", "#1d56d8", "#d7e7ff", "#fde0c7"),
    "photo": ("#edf6f7", "#146c78", "#cde9ed", "#f4e5c8"),
    "film": ("#fbf0e8", "#b53822", "#f5cfb8", "#f2dfa0"),
}

# 10 rich editorial color worlds — breaking free of single beige+green monotony.
COLOR_WORLDS = {
    "cobalt_zine": {
        "name": "瑞士克莱因蓝",
        "dark": False,
        "paper": "#eef4fc",
        "accent": "#1d56d8",
        "accent2": "#e85d38",
        "pill_ink": "#ffffff",
        "ink": "#14213d",
        "card": "#ffffff",
        "card_ink": "#14213d",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#14213d",
        "stroke": "#1d3557",
        "rule": "#b8cce8",
        "panels": ("#d5e5ff", "#dff4ec", "#fff0c8", "#e5dcff"),
        "hl": "#fde06b",
        "bubble_hl": "#fde06b",
        "spot_bg": "#ffffff",
    },
    "coral_pop": {
        "name": "珊瑚莓红手账",
        "dark": False,
        "paper": "#fff2f1",
        "accent": "#d63b59",
        "accent2": "#f29b38",
        "pill_ink": "#ffffff",
        "ink": "#381826",
        "card": "#ffffff",
        "card_ink": "#381826",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#381826",
        "stroke": "#5c2538",
        "rule": "#ecc1ca",
        "panels": ("#fddae2", "#fde9be", "#dcf2ea", "#e6dcfd"),
        "hl": "#ffe08a",
        "bubble_hl": "#ffe08a",
        "spot_bg": "#ffffff",
    },
    "midnight_cosmos": {
        "name": "午夜星蓝暗黑",
        "dark": True,
        "paper": "#151e2e",
        "accent": "#ff7a45",
        "accent2": "#54c7b7",
        "pill_ink": "#141b26",
        "ink": "#f7f4ec",
        "card": "#202d42",
        "card_ink": "#f7f4ec",
        "bubble_bg": "#fffcf5",
        "bubble_ink": "#182230",
        "stroke": "#4b6182",
        "rule": "#384b68",
        "panels": ("#21314a", "#1e373c", "#2d2542", "#35282c"),
        "hl": "#33587a",
        "bubble_hl": "#fde076",
        "spot_bg": "#fffbf0",
    },
    "violet_studio": {
        "name": "雾紫创意画室",
        "dark": False,
        "paper": "#f4f1fc",
        "accent": "#5c3bc9",
        "accent2": "#e05688",
        "pill_ink": "#ffffff",
        "ink": "#21193d",
        "card": "#ffffff",
        "card_ink": "#21193d",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#21193d",
        "stroke": "#3c2c70",
        "rule": "#cfc5ec",
        "panels": ("#e2dafc", "#fce0ec", "#d8f2ea", "#fdedc4"),
        "hl": "#fce488",
        "bubble_hl": "#fce488",
        "spot_bg": "#ffffff",
    },
    "sunlit_citrus": {
        "name": "日光柑橘活力",
        "dark": False,
        "paper": "#fefae9",
        "accent": "#df4f1e",
        "accent2": "#1c7c73",
        "pill_ink": "#ffffff",
        "ink": "#2f2216",
        "card": "#ffffff",
        "card_ink": "#2f2216",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#2f2216",
        "stroke": "#4f3422",
        "rule": "#e6d8a8",
        "panels": ("#fde49b", "#d3f0e4", "#fdd5c5", "#d8e9ff"),
        "hl": "#c3eff0",
        "bubble_hl": "#c3eff0",
        "spot_bg": "#ffffff",
    },
    "nordic_teal": {
        "name": "北欧松石青",
        "dark": False,
        "paper": "#edf6f7",
        "accent": "#126b78",
        "accent2": "#d96b38",
        "pill_ink": "#ffffff",
        "ink": "#153238",
        "card": "#ffffff",
        "card_ink": "#153238",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#153238",
        "stroke": "#1f4e57",
        "rule": "#b5d6dc",
        "panels": ("#cde9ed", "#f5e3c6", "#dbe7fb", "#f8d8ce"),
        "hl": "#fde07c",
        "bubble_hl": "#fde07c",
        "spot_bg": "#ffffff",
    },
    "espresso_amber": {
        "name": "焦糖烘焙暖调",
        "dark": False,
        "paper": "#fcf3e6",
        "accent": "#bd471b",
        "accent2": "#356478",
        "pill_ink": "#ffffff",
        "ink": "#331e15",
        "card": "#fffdf9",
        "card_ink": "#331e15",
        "bubble_bg": "#fffdf9",
        "bubble_ink": "#331e15",
        "stroke": "#573222",
        "rule": "#e3cab0",
        "panels": ("#f7d6ad", "#d7e8ec", "#f4c6b2", "#efe2b6"),
        "hl": "#fde07c",
        "bubble_hl": "#fde07c",
        "spot_bg": "#fffdf9",
    },
    "terracotta_film": {
        "name": "暖陶胶片红",
        "dark": False,
        "paper": "#fbf0e9",
        "accent": "#b53622",
        "accent2": "#2b5e68",
        "pill_ink": "#ffffff",
        "ink": "#351b17",
        "card": "#fffdf9",
        "card_ink": "#351b17",
        "bubble_bg": "#fffdf9",
        "bubble_ink": "#351b17",
        "stroke": "#5c2a22",
        "rule": "#e6c3b5",
        "panels": ("#f5cdba", "#f3dfa2", "#d4e6e4", "#ebd4ec"),
        "hl": "#fce082",
        "bubble_hl": "#fce082",
        "spot_bg": "#fffdf9",
    },
    "obsidian_gold": {
        "name": "墨金暗黑杂志",
        "dark": True,
        "paper": "#191b18",
        "accent": "#e5a839",
        "accent2": "#d96b43",
        "pill_ink": "#181a17",
        "ink": "#faf6ee",
        "card": "#262924",
        "card_ink": "#faf6ee",
        "bubble_bg": "#fffdf6",
        "bubble_ink": "#1f221d",
        "stroke": "#5c5745",
        "rule": "#42443c",
        "panels": ("#2c2a22", "#23302c", "#322625", "#262a36"),
        "hl": "#6b5420",
        "bubble_hl": "#fde076",
        "spot_bg": "#fffaf0",
    },
    "botanical_fresh": {
        "name": "森系草本清绿",
        "dark": False,
        "paper": "#f1f7ef",
        "accent": "#256646",
        "accent2": "#d97a32",
        "pill_ink": "#ffffff",
        "ink": "#1c3328",
        "card": "#ffffff",
        "card_ink": "#1c3328",
        "bubble_bg": "#ffffff",
        "bubble_ink": "#1c3328",
        "stroke": "#294f3b",
        "rule": "#c0dac3",
        "panels": ("#d7ecd0", "#f7e0b8", "#d5eae8", "#f6d6cc"),
        "hl": "#fce07b",
        "bubble_hl": "#fce07b",
        "spot_bg": "#ffffff",
    },
}

WORLD_ORDER = tuple(COLOR_WORLDS.keys())

_DOMAIN_WORLDS = (
    (r"咖啡|手冲|拿铁|美式|烘焙|可颂|面包|蛋糕|甜品|巧克力", ("espresso_amber", "terracotta_film", "obsidian_gold")),
    (r"火锅|烧烤|烤肉|串串|小龙虾|川菜|湘菜|酒馆|精酿|夜市|餐馆|小馆", ("terracotta_film", "obsidian_gold", "espresso_amber")),
    (r"鲜花|花艺|花店|美妆|护肤|美甲|香氛|美容|轻食|母婴", ("coral_pop", "violet_studio", "sunlit_citrus")),
    (r"服装|穿搭|牛仔|棉|鞋|包|珠宝|腕表|红酒|威士忌|定制|奢品|设计|艺术|展览", ("violet_studio", "obsidian_gold", "coral_pop")),
    (r"数码|手机|相机|摄影|汽车|补胎|机油|软件|电脑|工具|办公|理财|保险|效率|职场", ("cobalt_zine", "midnight_cosmos", "nordic_teal")),
    (r"水果|果茶|奶茶|柠檬|脐橙|饮品|运动|健身|宠物|户外|亲子|露营", ("sunlit_citrus", "coral_pop", "cobalt_zine")),
    (r"家装|家电|厨具|不粘锅|锅|清洁|口腔|牙科|体检|家居|维修|收纳|水电", ("nordic_teal", "cobalt_zine", "midnight_cosmos")),
    (r"茶|普洱|绿茶|乌龙|抹茶|园艺|绿植|生鲜|蔬菜|有机", ("botanical_fresh", "nordic_teal", "espresso_amber")),
)

_THEME_BIAS = {
    "photo": ("cobalt_zine", "nordic_teal", "coral_pop", "sunlit_citrus"),
    "film": ("terracotta_film", "midnight_cosmos", "obsidian_gold", "espresso_amber"),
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


def choose_color_world(content, theme="illustration", *, industry="", kind="", world_id=None):
    """Select an expressive editorial color world matching topic, industry, style, and format —
    never trapping knowledge cards in one monotonous beige + green template."""
    if world_id and world_id in COLOR_WORLDS:
        return world_id, COLOR_WORLDS[world_id]
    text = " ".join(
        filter(None, (content.get("title"), content.get("question"), industry, " ".join(content.get("points") or ())))
    )
    pool = None
    for pat, candidates in _DOMAIN_WORLDS:
        if re.search(pat, text):
            pool = list(candidates)
            break
    if not pool:
        # Broad diverse spectrum excluding over-used beige/green defaults.
        pool = ["cobalt_zine", "coral_pop", "violet_studio", "sunlit_citrus", "nordic_teal", "midnight_cosmos", "terracotta_film", "obsidian_gold"]
    if theme in _THEME_BIAS:
        preferred = [w for w in _THEME_BIAS[theme] if w in pool]
        pool = preferred + [w for w in _THEME_BIAS[theme] if w not in preferred]
    seed = f"{content.get('title', '')}|{industry}|{kind}|{theme}"
    idx = int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8], 16) % len(pool)
    wid = pool[idx]
    return wid, COLOR_WORLDS[wid]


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
        if subject := drawing(text):
            return subject
        for pattern, name in (
            (r"串味|异味|分开放|分开存|隔离存", "separate"),
            (r"封口|密封|袋口|封好|夹紧", "seal"),
            (r"避光|防潮|干燥|柜中", "cupboard"),
            (r"存放|储存|存储|仓储|藏茶", "jar"),
            (r"对比|比较|区别|相同|不同|差异", "compare"),
            (r"保障范围|责任范围|保障|保额|免赔", "cover"),
            (r"标签|价格|价签|配料|包装|标价|标注", "tag"),
            (r"茶汤|试喝|试饮|冲泡|杯|开汤|滋味|水温|热水|尾段|回甘", "cup"),
            (r"叶|采摘|产地|原料|生普|熟普|芽|茶", "leaf"),
            (r"合同|条款|保单|清单|记录|说明书", "notes"),
            (r"补水|湿|水滴|滋润|清洁|水流|冲水", "drop"),
            (r"查看|检查|观察|辨别|对比|磨|细|粗", "lens"),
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


def _footer(page, content, shop, y, w, h, color=INK, rule_color=None):
    notice = "　·　".join(dict.fromkeys(filter(None, (shop, content["notice"]))))
    if content["fictional"] and "虚构情景示例" not in notice:
        notice = "虚构情景示例　" + notice
    if notice:
        page.layer("source")
        page.dashed_rule(w * 0.056, y, w * 0.888, rule_color or "#b8b4a6", dash=7, gap=6, weight=1.6)
        page.text(notice, (w * 0.056, y + 10, w * 0.944, h * 0.985), min(w, h) * 0.0255, color)


def comic_lines(content):
    """Keep every supplied point, using dialogue turns for missing panels."""
    points = content["points"]
    question = content["question"]
    if len(points) == 1:
        return [question, "先看这个细节。", "要记住哪一点？", points[0]]
    if len(points) == 2:
        return [question, points[0], "还有什么要注意的？", points[1]]
    return [question, *points]


def _comic(page, content, world, top, bottom):
    items = comic_lines(content)
    rows = 2
    gap, left, width = 18, 50, 800
    cell_w = (width - gap) / 2
    cell_h = (bottom - top - gap * (rows - 1)) / rows
    panel_fills = world["panels"]
    accent = world["accent"]
    accent2 = world["accent2"]
    pill_ink = world["pill_ink"]
    stroke = world["stroke"]
    b_bg = world["bubble_bg"]
    b_ink = world["bubble_ink"]
    b_hl = world["bubble_hl"]
    spot_bg = world["spot_bg"]

    for i, words in enumerate(items):
        x, y = left + (i % 2) * (cell_w + gap), top + (i // 2) * (cell_h + gap)
        page.layer(f"panel-{i + 1}")
        page.rounded_rect(x, y, cell_w, cell_h, panel_fills[i], stroke=stroke, weight=2.2, radius=22, shadow=True)
        bx, by, bw, bh = x + 16, y + 48, cell_w - 32, cell_h * 0.39
        tail_x = bx + bw * (0.34 if i % 2 == 0 else 0.66)
        page.bubble(
            bx,
            by,
            bw,
            bh,
            b_bg,
            stroke=stroke,
            weight=2.0,
            radius=18,
            tail_x=tail_x,
            tail_dir="bottom",
            tail_size=16,
            shadow=True,
        )
        tag_bg = accent if i in (1, 3) else (accent2 if world["dark"] else world["ink"])
        tag_fg = pill_ink if i in (1, 3) else ("#141b26" if world["dark"] else "#ffffff")
        page.pill(x + 14, y + 10, 56, 30, f"0{i + 1}", tag_bg, tag_fg, size=21, role="numeric")
        page.text(words, (bx + 14, by + 8, bx + bw - 14, by + bh - 8), 27, b_ink, highlight=b_hl)

        ay = by + bh + 16
        ah = cell_h - (ay - y) - 10
        spot_cx = x + cell_w * 0.50
        spot_cy = ay + ah * 0.52
        page.circle(spot_cx, spot_cy, min(cell_w * 0.34, ah * 0.46), spot_bg, alpha=230 if world["dark"] else 175)
        if i == 0 or (i == 2 and len(content["points"]) < 3):
            page.art("reader", (x + cell_w * 0.16, ay, cell_w * 0.70, ah))
        elif i == 2:
            page.art(
                _subject(words, content["title"], "notes"),
                (x + cell_w * 0.14, ay, cell_w * 0.72, ah),
            )
            page.spark(x + cell_w - 34, ay + 24, 11, accent)
        else:
            page.art("guide", (x + cell_w * 0.03, ay, cell_w * 0.56, ah))
            page.art(
                _subject(items[-1] if i == 1 and len(content["points"]) == 1 else words, content["title"], "notes"),
                (x + cell_w * 0.54, ay + ah * 0.14, cell_w * 0.43, ah * 0.78),
            )
            if i == 3:
                page.spark(x + cell_w - 30, ay + 18, 12, accent)
                page.spark(x + 28, ay + 24, 8, accent2)


def _story_single(page, content, world, top, bottom):
    points = content["points"]
    hero_h = round((bottom - top) * (0.37 if len(points) == 3 else 0.46))
    accent = world["accent"]
    accent2 = world["accent2"]
    pill_ink = world["pill_ink"]
    hero_bg = world["panels"][0]
    card_bg = world["card"]
    card_ink = world["card_ink"]
    stroke = world["stroke"]
    hl = world["hl"]
    b_hl = world["bubble_hl"]
    spot_bg = world["spot_bg"]

    page.layer("story-scene")
    page.rounded_rect(50, top, 800, hero_h, hero_bg, stroke=accent, weight=1.8, radius=24, shadow=True)
    subject = drawing(content["title"]) or _subject(" ".join(points), content["title"], "notes")
    question = content["question"]
    if question != content["title"] and question not in points:
        page.bubble(
            74,
            top + 26,
            396,
            hero_h - 56,
            world["bubble_bg"],
            stroke=accent,
            weight=1.8,
            radius=20,
            tail_x=410,
            tail_dir="bottom",
            tail_size=14,
            shadow=True,
        )
        page.text(question, (96, top + 40, 448, top + hero_h - 44), 34, world["bubble_ink"], role="serif", highlight=b_hl)
        art_cx, art_cy = 656, top + hero_h / 2
        page.circle(art_cx, art_cy, min(140, hero_h * 0.42), spot_bg, alpha=238 if world["dark"] else 220)
        page.art(subject, (496, top + 16, 326, hero_h - 32))
        page.spark(804, top + 34, 12, accent)
        page.spark(508, top + hero_h - 34, 8, accent2)
    else:
        art_cx, art_cy = 450, top + hero_h / 2
        page.circle(art_cx, art_cy, min(175, hero_h * 0.44), spot_bg, alpha=238 if world["dark"] else 215)
        page.art(subject, (190, top + 14, 520, hero_h - 28))
        page.spark(726, top + 42, 13, accent)
        page.spark(176, top + hero_h - 42, 9, accent2)

    y = top + hero_h + 22
    gap = 14
    card_h = (bottom - y - gap * (len(points) - 1)) / len(points)
    fallback_pool = ("lens", "timer", "cup", "notes", "tag", "drop")
    used_icons = {subject}
    for i, line in enumerate(points):
        page.layer(f"step-{i + 1}")
        sy = y + i * (card_h + gap)
        page.rounded_rect(
            50,
            sy,
            800,
            card_h,
            card_bg,
            stroke=stroke if world["dark"] else world["rule"],
            weight=1.8,
            radius=18,
            shadow=True,
            shadow_offset=(4, 5),
            shadow_alpha=26,
        )
        stripe_col = accent if i % 2 == 0 else accent2
        page.rounded_rect(50, sy + 14, 8, card_h - 28, stripe_col, radius=4)
        page.badge_circle(96, sy + card_h / 2, 24, f"0{i + 1}", stripe_col, pill_ink if i % 2 == 0 else "#ffffff", size=25)

        show_mini = card_h >= 122
        if show_mini:
            icon = _subject(line, "", "")
            if not icon or icon in used_icons:
                icon = next((f for f in fallback_pool if f not in used_icons), fallback_pool[i % len(fallback_pool)])
            used_icons.add(icon)
            icon_box_s = min(106, card_h - 22)
            ix = 850 - 18 - icon_box_s
            iy = sy + (card_h - icon_box_s) / 2
            medallion = spot_bg if world["dark"] else world["panels"][(i + 1) % len(world["panels"])]
            page.circle(ix + icon_box_s / 2, iy + icon_box_s / 2, icon_box_s * 0.48, medallion, alpha=235 if world["dark"] else 200)
            page.art(icon, (ix + 4, iy + 6, icon_box_s - 8, icon_box_s - 12))
            text_right = ix - 16
        else:
            text_right = 830

        page.text(line, (138, sy + 10, text_right, sy + card_h - 10), 32, card_ink, highlight=hl)


def _story_contrast(page, content, world, top, bottom):
    points = content["points"]
    gap = 28
    top_h = round((bottom - top - gap) * 0.37)
    bot_h = (bottom - top - gap) - top_h
    wrong_line = content["question"]
    accent = world["accent"]
    accent2 = world["accent2"]
    pill_ink = world["pill_ink"]
    stroke = world["stroke"]
    card_bg = world["card"]
    card_ink = world["card_ink"]
    hl = world["hl"]
    spot_bg = world["spot_bg"]

    page.layer("contrast-before")
    page.rounded_rect(50, top, 800, top_h, world["panels"][2], stroke=stroke, weight=2.2, radius=24, shadow=True)
    top_pill_bg = accent2 if world["dark"] else world["ink"]
    top_pill_fg = "#141b26" if world["dark"] else "#ffffff"
    page.pill(74, top + 20, 152, 42, "常见疑问", top_pill_bg, top_pill_fg, size=23)
    page.circle(188, top + top_h * 0.58, min(92, top_h * 0.34), spot_bg, alpha=232 if world["dark"] else 195)
    page.art("reader", (76, top + 68, 224, top_h - 78))
    page.rounded_rect(318, top + 24, 508, top_h - 48, card_bg, radius=16)
    page.text(wrong_line, (342, top + 36, 804, top + top_h - 36), 31, card_ink, role="serif", highlight=hl)

    mid_y = top + top_h + gap / 2
    page.chevron_down(450, mid_y, 24, accent, pill_ink)

    y2 = top + top_h + gap
    page.layer("contrast-after")
    page.rounded_rect(50, y2, 800, bot_h, world["panels"][0], stroke=accent, weight=2.2, radius=24, shadow=True)
    page.pill(74, y2 + 20, 146, 42, "这样看", accent, pill_ink, size=23)
    page.circle(180, y2 + bot_h * 0.57, min(104, bot_h * 0.30), spot_bg, alpha=235 if world["dark"] else 210)
    page.art(drawing(content["title"]) or "guide", (68, y2 + 78, 224, bot_h - 102))
    page.spark(266, y2 + 86, 11, accent)

    list_top = y2 + 22
    list_bot = y2 + bot_h - 22
    row_gap = 10
    row_h = (list_bot - list_top - row_gap * (len(points) - 1)) / len(points)
    for idx, pt in enumerate(points):
        ry = list_top + idx * (row_h + row_gap)
        page.rounded_rect(308, ry, 520, row_h, card_bg, radius=14)
        page.badge_circle(340, ry + row_h / 2, 19, f"0{idx + 1}", accent, pill_ink, size=21)
        page.text(pt, (370, ry + 6, 814, ry + row_h - 6), 27, card_ink, highlight=hl)


def _story_dialogue(page, content, world, top, bottom):
    accent = world["accent"]
    accent2 = world["accent2"]
    pill_ink = world["pill_ink"]
    stroke = world["stroke"]
    card_bg = world["card"]
    card_ink = world["card_ink"]
    hl = world["hl"]
    spot_bg = world["spot_bg"]

    q_h = 152
    page.layer("question")
    page.bubble(
        50,
        top + 16,
        668,
        q_h,
        world["bubble_bg"],
        stroke=accent,
        weight=2.2,
        radius=22,
        tail_x=172,
        tail_dir="bottom",
        tail_size=18,
        shadow=True,
    )
    q_pill_bg = accent2 if world["dark"] else world["ink"]
    q_pill_fg = "#141b26" if world["dark"] else "#ffffff"
    page.pill(72, top - 2, 120, 36, "顾客问", q_pill_bg, q_pill_fg, size=21)
    page.text(content["question"], (78, top + 40, 694, top + q_h + 4), 32, world["bubble_ink"], role="serif", highlight=world["bubble_hl"])

    ans_top = top + q_h + 46
    stage_h = 224
    ans_h = max(260, bottom - stage_h - 24 - ans_top)
    page.layer("answer")
    page.bubble(
        118,
        ans_top,
        732,
        ans_h,
        world["panels"][0],
        stroke=stroke,
        weight=2.2,
        radius=22,
        tail_x=712,
        tail_dir="bottom",
        tail_size=18,
        shadow=True,
    )
    page.pill(706, ans_top - 18, 120, 36, "行家答", accent, pill_ink, size=21)

    lead = (content.get("sayDirectly") or "").strip()
    pts = list(content["points"])
    if lead and lead in pts:
        lead = ""
    inner_top = ans_top + 26
    inner_bot = ans_top + ans_h - 18
    if lead:
        lead_h = min(98, round((inner_bot - inner_top) * 0.28))
        page.rounded_rect(142, inner_top, 684, lead_h, card_bg, radius=14)
        page.text(lead, (162, inner_top + 8, 808, inner_top + lead_h - 8), 28, accent, role="serif", highlight=hl)
        inner_top += lead_h + 12

    row_gap = 8
    row_h = (inner_bot - inner_top - row_gap * (len(pts) - 1)) / len(pts)
    for idx, pt in enumerate(pts):
        ry = inner_top + idx * (row_h + row_gap)
        page.rounded_rect(142, ry, 684, row_h, card_bg, radius=12)
        page.badge_circle(172, ry + row_h / 2, 18, f"0{idx + 1}", accent, pill_ink, size=20)
        page.text(pt, (202, ry + 5, 812, ry + row_h - 5), 26, card_ink, highlight=hl)

    stage_y = ans_top + ans_h + 26
    stage_real_h = max(140, bottom - stage_y)
    page.layer("stage")
    page.rounded_rect(50, stage_y, 800, stage_real_h, world["panels"][1], radius=22)
    page.circle(203, stage_y + stage_real_h * 0.54, min(78, stage_real_h * 0.40), spot_bg, alpha=220 if world["dark"] else 150)
    page.circle(450, stage_y + stage_real_h * 0.52, min(86, stage_real_h * 0.42), spot_bg, alpha=235 if world["dark"] else 215)
    page.circle(698, stage_y + stage_real_h * 0.54, min(78, stage_real_h * 0.40), spot_bg, alpha=220 if world["dark"] else 150)
    page.art("reader", (78, stage_y + 8, 250, stage_real_h - 14))
    page.art(drawing(content["title"]) or _subject(" ".join(pts), content["title"], "notes"), (348, stage_y + 16, 204, stage_real_h - 24))
    page.art("guide", (574, stage_y + 8, 250, stage_real_h - 14))
    page.spark(558, stage_y + 34, 11, accent)


def _story_series_plan(content):
    pts = content["points"]
    lines = pts if len(pts) == 3 else [content["question"], *pts]
    if len(lines) < 3:
        lines.append(content.get("sayDirectly") or content["title"])
    return [dict(index=i + 1, label=label, actor=actor, line=line)
            for i, (label, actor, line) in enumerate(zip(("先看", "再比较", "最后确认"),
                                                         ("reader", "compare", "guide"), lines))]


def _render_series_slide(page, content, world, shop, slot, total):
    idx = slot["index"]
    accent = world["accent"]
    accent2 = world["accent2"]
    pill_ink = world["pill_ink"]
    page.layer("header")
    seg_w = 56
    for s_i in range(total):
        page.rounded_rect(
            50 + s_i * (seg_w + 10),
            34,
            seg_w,
            8,
            accent if s_i + 1 == idx else world["rule"],
            radius=4,
        )
    page.pill(50, 56, 148, 38, slot["label"], accent, pill_ink, size=22)
    page.text(f"0{idx} / 0{total}", (680, 54, 850, 96), 27, accent, role="numeric", align="right")
    page.text(content["title"], (50, 108, 850, 224), 50, world["ink"], role="serif")

    page.layer("story-panel")
    fill = world["panels"][(idx - 1) % len(world["panels"])]
    page.rounded_rect(50, 240, 800, 580, fill, stroke=world["stroke"], weight=2.2, radius=26, shadow=True)
    page.circle(450, 530, 226, world["spot_bg"], alpha=235 if world["dark"] else 185)
    if slot["actor"] == "compare":
        page.art("reader", (76, 286, 290, 490))
        page.art("guide", (528, 286, 290, 490))
        page.art(_subject(slot["line"], content["title"], "notes"), (342, 370, 216, 250))
    else:
        page.art(slot["actor"], (92, 276, 398, 510))
        page.art(_subject(slot["line"], content["title"], "notes"), (510, 356, 290, 330))
    page.spark(796, 292, 13, accent)
    page.spark(106, 768, 9, accent2)

    page.layer("subtitle")
    page.rounded_rect(50, 846, 800, 200, world["card"], stroke=accent, weight=2.0, radius=20, shadow=True)
    page.rounded_rect(50, 868, 8, 156, accent, radius=4)
    page.text(slot["line"], (82, 866, 824, 1026), 33, world["card_ink"], highlight=world["hl"])

    page.layer("footer")
    _footer(page, content, shop, 1076, 900, 1200, color=world["ink"], rule_color=world["rule"])


def _save_sketch(folder, page):
    cid = ident()
    page.image.save(folder / f"{cid}.png")
    (folder / f"{cid}.svg").write_bytes(page.svg_bytes())
    (folder / f"{cid}.excalidraw").write_text(page.excalidraw(), encoding="utf-8")
    url = f"/api/agent/knowledge-cards/{cid}"
    return cid, url, url + "/source/svg", url + "/source/excalidraw"


def palette(content, theme="illustration"):
    """Backward-compatible 4-tuple palette helper (used by knowledge_film.py)."""
    _, world = choose_color_world(content, theme)
    # knowledge_film uses dark ink on light paper; pick a light world if dark was hashed.
    if world["dark"]:
        world = COLOR_WORLDS["cobalt_zine"]
    return (world["paper"], world["accent"], world["panels"][0], world["panels"][1])


def _custom_brand_hex(raw):
    value = (raw or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value) and value.lower() != "#315744":
        return value
    return None


def _contrast_ink(hex_color):
    r = int(hex_color[1:3], 16)
    g = int(hex_color[3:5], 16)
    b = int(hex_color[5:7], 16)
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return "#141b26" if lum >= 165 else "#ffffff"


def render_card(tenant, card, kind, profile=None, theme=None, *, world_id=None):
    norm_kind = normalize_format(kind)
    if norm_kind not in STORY_FORMATS:
        norm_kind = STORY_SINGLE
    resolved_theme = normalize_theme(norm_kind, theme)
    content = card_content(card)
    kit = (profile or {}).get("brandKit") or {}
    shop = kit.get("name") or (profile or {}).get("name", "")
    industry = (profile or {}).get("industry") or ""
    folder = DATA / tenant / "knowledge_cards"
    folder.mkdir(parents=True, exist_ok=True)
    wid, world = choose_color_world(
        content, resolved_theme, industry=industry, kind=norm_kind, world_id=world_id
    )
    custom_brand = _custom_brand_hex(kit.get("color"))
    if custom_brand:
        world = dict(world, accent=custom_brand, pill_ink=_contrast_ink(custom_brand))

    if norm_kind == STORY_SERIES:
        plan = _story_series_plan(content)
        pages = []
        for slot in plan:
            page = Sketch(
                (900, 1200),
                world["paper"],
                seed_text=f"{content['title']}-{wid}-s{slot['index']}",
                dark=world["dark"],
            )
            _render_series_slide(page, content, world, shop, slot, len(plan))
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
            "colorWorld": wid,
            "colorWorldLabel": world["name"],
            "styleLabel": STYLE_LABELS[resolved_theme],
            "headline": content["title"],
            "pages": pages,
        }

    page = Sketch(
        (900, 1200),
        world["paper"],
        seed_text=f"{content['title']}-{wid}-{norm_kind}",
        dark=world["dark"],
    )
    page.layer("heading")
    kicker = KICKERS.get(norm_kind, "行家图解")
    page.pill(50, 34, 168, 38, kicker, world["accent"], world["pill_ink"], size=21)
    page.dashed_rule(236, 53, 614, world["rule"], dash=8, gap=6, weight=2)
    page.text(content["title"], (48, 86, 850, 212), 54, world["ink"], role="serif")
    bottom = 1068 if shop or content["notice"] or content["fictional"] else 1146
    if norm_kind == STORY_COMIC:
        _comic(page, content, world, 228, bottom)
    elif norm_kind == STORY_CONTRAST:
        _story_contrast(page, content, world, 228, bottom)
    elif norm_kind == STORY_DIALOGUE:
        _story_dialogue(page, content, world, 228, bottom)
    else:
        _story_single(page, content, world, 228, bottom)
    _footer(page, content, shop, 1094, 900, 1200, color=world["ink"], rule_color=world["rule"])
    cid, url, svg_url, draw_url = _save_sketch(folder, page)
    return {
        "id": cid,
        "imageUrl": url,
        "svgUrl": svg_url,
        "drawingUrl": draw_url,
        "format": norm_kind,
        "formatLabel": LABELS[norm_kind],
        "theme": resolved_theme,
        "colorWorld": wid,
        "colorWorldLabel": world["name"],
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
    if len(words) > duration:
        raise ValueError("分镜太多，请合并要点或延长视频。")
    hold = min(2, duration // len(words))
    spare = duration - hold * len(words)
    weights = [max(6, len(w.strip())) for w in words]
    cuts = [i * hold + round(spare * sum(weights[:i]) / sum(weights)) for i in range(len(words)+1)]
    return [
        {
            "start": cuts[i],
            "end": cuts[i+1],
            "camera": "故事分镜逐幕展开",
            "line": line,
            "caption": "",
            "purpose": "抛出情景" if i == 0 else "展开剧情",
        }
        for i, line in enumerate(words)
    ]
