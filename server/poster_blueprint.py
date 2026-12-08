"""Automatic high-aesthetic visual blueprint router for direct merchant poster requests.

When a merchant asks directly for a poster without manually picking a gallery template,
this module selects the closest curated graphic blueprint from TruPic's published poster
library so direct generation inherits the same locked typographic hierarchy, framing,
and graphic finish as explicit template creation.
"""

import re
from pathlib import Path

from . import wenan
from .design import direction, visual_requests

PUBLIC_DIR = Path(__file__).resolve().parents[1] / "public"

# Curated high-aesthetic visual blueprints backed by verified artworks in public/designs/.
# Each entry declares its visual structure, best-fit industries, commercial archetypes,
# style family, and text density ("lean" | "medium" | "rich") so direct posters match both
# visual taste and actual copy slot count.
BLUEPRINTS = (
    {
        "id": "industry-tea",
        "name": "清透留白茶饮报",
        "category": "饮品茶咖",
        "tag": "暖白字区 · 粗黑大字",
        "image": "/designs/industry-tea.webp",
        "sectors": ("tea", "food"),
        "archetypes": ("brand_kv", "product_feature", "social_currency"),
        "styles": ("product", "editorial", "quiet-light"),
        "density": "lean",
        "keywords": r"奶茶|乌龙|抹茶|拿铁|鲜奶|厚乳|茶饮|果茶|气泡|柠檬|酸奶|饮品|咖啡|冷萃",
        "structure": "上半暖白留白区排两行超粗黑体大标题并配克制角标或极细绿/茶色线，下半独立圆角照片框近景呈现饮品分层与冰块质感。",
        "copyDirection": "主标题用两拍短句（如 3–4 字停顿 + 4–6 字，突出入口瞬间的清爽/茶香/分层口感），配一句 2–3 词英文眉标；无明确促销时 body 与 cta 克制留空。",
    },
    {
        "id": "coffee-macro",
        "name": "微距氛围满版报",
        "category": "饮品茶咖",
        "tag": "满版特写 · 顶底层级",
        "image": "/designs/coffee-macro.webp",
        "sectors": ("tea", "food"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("product", "food-motion", "editorial"),
        "density": "lean",
        "keywords": r"咖啡|冷萃|拿铁|美式|乌龙|奶茶|冰饮|啤酒|酒|茶|微距|冰块|拉花",
        "structure": "满版深暖调饮品微距摄影，顶部极细分割线与眉标，画面中上部醒目奶白大标题与杯壁冰块光影形成高对比，底部克制收尾胶囊或留白。",
        "copyDirection": "主标题极简 4–8 字，直接打中冷萃/茶香/冰爽感官记忆，配简短英文眉标；不要写长段解释。",
    },
    {
        "id": "gokunama-splash",
        "name": "日系撞色畅饮报",
        "category": "饮品酒水",
        "tag": "高饱和撞色 · 活力粗体",
        "image": "/designs/gokunama-splash.webp",
        "sectors": ("tea", "food", "retail"),
        "archetypes": ("promotion", "product_feature", "social_currency"),
        "styles": ("product", "swiss", "food-motion"),
        "density": "medium",
        "keywords": r"气泡|果汁|鲜榨|橙|柑橘|柠檬|啤酒|汽水|茶饮|奶茶|清凉|冰爽|夏日|新品|上新|促销|活动",
        "structure": "高饱和明快单色外框包裹中央特写照片框，左上角超粗白字主标题与明黄小色条形成强撞色节奏，底部细线分隔关键信息。",
        "copyDirection": "主标题 4–8 字短促有力（突出解腻/劲爽/上新反差），body 提炼 1 条核心风味或卖点短句，有真实活动时间或入口再写 cta。",
    },
    {
        "id": "doodle-cup",
        "name": "清爽插画茶饮报",
        "category": "饮品茶咖",
        "tag": "轻快涂鸦 · 社媒质感",
        "image": "/designs/doodle-cup.webp",
        "sectors": ("tea", "food"),
        "archetypes": ("social_currency", "brand_kv"),
        "styles": ("editorial", "product", "screenprint"),
        "density": "lean",
        "keywords": r"奶茶|果茶|咖啡|饮品|下午茶|午后|摸鱼|续命|解压|周末|轻松|可爱|甜品|酸奶",
        "structure": "清爽浅底托出饮品主体，大号活泼中文标题配少量极简线条笔触点缀，留白通透、适合朋友圈与小红书缩略图一眼吸睛。",
        "copyDirection": "用嘴替式轻松口语写一句 6–12 字社交金句（打工人午后/好友约一杯的真实情绪），杜绝说教和硬促销口吻。",
    },
    {
        "id": "food-motion",
        "name": "食欲定格餐饮报",
        "category": "餐饮美食",
        "tag": "满版食欲 · 强对比字区",
        "image": "/designs/food-motion.webp",
        "sectors": ("food", "tea"),
        "archetypes": ("brand_kv", "product_feature", "promotion"),
        "styles": ("food-motion", "product"),
        "density": "lean",
        "keywords": r"火锅|毛肚|烧烤|烤肉|拉面|面条|小龙虾|炸鸡|汉堡|披萨|餐饮|美食|小吃|菜品|热气|滚烫|烘焙|面包|蛋糕",
        "structure": "满版热气腾腾的近景菜品动作摄影，利用背景暗部或纯净光面放高对比粗体大标题，视觉重心直接落在筷子/食材高光处。",
        "copyDirection": "主标题 4–10 字抓一个吃下去或夹起来的动作与口感（脆、滚烫、拉丝、入味），不说空泛「美味」「匠心」。",
    },
    {
        "id": "market-cut",
        "name": "鲜品撞色促销报",
        "category": "餐饮生鲜",
        "tag": "红白强对比 · 价签锚点",
        "image": "/designs/market-cut.webp",
        "sectors": ("food", "retail"),
        "archetypes": ("promotion",),
        "styles": ("swiss", "food-motion", "product"),
        "density": "medium",
        "keywords": r"生鲜|肉|牛排|猪排|海鲜|火锅|蔬菜|水果|超市|特价|促销|满减|打折|折扣|立减|\d+元|\d+折",
        "structure": "上半干净白底托出鲜明食材主体，左右大字粗黑标题与细线平衡，底部高饱和红/深色通栏细框醒目承接价格与适用条件。",
        "copyDirection": "主标题 4–8 字直指品名与新鲜状态，价格与计量单位/适用条件清楚独立，cta 写具体到店或下单理由。",
    },
    {
        "id": "farmers-market",
        "name": "有机市集生活志",
        "category": "市集烘焙",
        "tag": "暖纸画框 · 复古衬线",
        "image": "/designs/farmers-market.webp",
        "sectors": ("food", "tea", "home"),
        "archetypes": ("brand_kv", "social_currency", "product_feature"),
        "styles": ("editorial", "photo-grid", "quiet-light"),
        "density": "medium",
        "keywords": r"市集|面包|烘焙|可颂|甜品|水果|酸奶|沙拉|有机|农场|咖啡馆|书店|周末|手作|文创",
        "structure": "温润米白纸底配顶部高耸优雅大标题与单色圆章锚点，中间细黑线圆角照片框展示饱满实物，底部左右对称排布时间地点或短卖点。",
        "copyDirection": "主标题突出当季/手作/周末松弛感（4–10 字），body 仅保留已确认原料、时间或地点，避免硬广口号。",
    },
    {
        "id": "museum-plaque",
        "name": "美术馆极简展签",
        "category": "高端器物",
        "tag": "克制留白 · 典藏宋体",
        "image": "/designs/museum-plaque.webp",
        "sectors": ("beauty", "home", "tea", "general"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("quiet-light", "editorial", "photo-grid"),
        "density": "lean",
        "keywords": r"香水|香氛|美妆|护肤|陶瓷|茶器|杯|家具|花艺|首饰|腕表|高级|极简|安静|松弛|展览|艺术|典藏|茶",
        "structure": "大面积暖白画廊留白，中上方置入光影精致的矩形摄影主图，左下角极细短横线下方排印优雅大号宋体主标题与克制细字说明。",
        "copyDirection": "主标题 3–7 字克制有余韵，靠意象或触觉留白制造高级感，配极简英文展签词；无明确促销时 cta 留空。",
    },
    {
        "id": "industry-beauty",
        "name": "暗调奢品期刊报",
        "category": "美妆香氛",
        "tag": "深黑框线 · 杂志规格栏",
        "image": "/designs/industry-beauty.webp",
        "sectors": ("beauty", "commerce", "home"),
        "archetypes": ("product_feature", "brand_kv"),
        "styles": ("editorial", "product", "quiet-light"),
        "density": "medium",
        "keywords": r"香水|口红|精华|面霜|护肤|美妆|精油|彩妆|奢华|典藏|限定|香氛|玻璃瓶|高定",
        "structure": "炭黑高级底色配顶部细白线与金色小徽章，中央细白边框承托深色光影产品大片，下方超大无衬线白字主标题与干净留白或竖线分区。",
        "copyDirection": "主标题 4–8 字凝练感官体验或气味/质地反差，body 仅提炼已确认的香调/成分/规格，克制不堆赞美词。",
    },
    {
        "id": "swiss-spec",
        "name": "瑞士极简工业刊",
        "category": "数码硬件",
        "tag": "瑞士网格 · 硬核参数",
        "image": "/designs/swiss-spec.webp",
        "sectors": ("commerce", "auto", "home"),
        "archetypes": ("product_feature", "brand_kv"),
        "styles": ("swiss", "product", "editorial"),
        "density": "medium",
        "keywords": r"耳机|音箱|手机|数码|相机|手表|腕表|家电|汽车|轿跑|键盘|咖啡机|参数|续航|旗舰|科技|精密|工业",
        "structure": "极浅冷灰纸底配顶部细黑线与单点高饱和标签，中上部利落细框产品工业大片，下方粗重几何主标题配克制底栏建立精密专业秩序。",
        "copyDirection": "主标题 4–8 字直击核心体验变化，body 用短词列举已确认的硬核参数或工艺事实，杜绝虚浮科技套话。",
    },
    {
        "id": "editorial-frame",
        "name": "潮牌撞色上新卡",
        "category": "服饰门店",
        "tag": "醒目撞色框 · 粗黑层级",
        "image": "/designs/editorial-frame.webp",
        "sectors": ("retail", "general"),
        "archetypes": ("promotion", "product_feature", "social_currency"),
        "styles": ("product", "swiss", "editorial"),
        "density": "medium",
        "keywords": r"服饰|穿搭|鞋|球鞋|工装|包|潮牌|联名|上新|新品|开业|首店|门店|概念店|快闪|买手店",
        "structure": "顶部浅白底超粗黑体大标题加通栏细黑分割线，下半饱满品牌色大圆角画框托出单品实拍，色彩对比利落、现代商业感强。",
        "copyDirection": "主标题 4–10 字态度鲜明，点出穿着场景或开店/上新事件，body 精简交付已确认的款式、时间或门店信息。",
    },
    {
        "id": "editorial",
        "name": "满版杂志编辑报",
        "category": "生活方式",
        "tag": "满版清透 · 杂志大字",
        "image": "/designs/editorial.webp",
        "sectors": ("retail", "home", "beauty", "general"),
        "archetypes": ("brand_kv", "product_feature"),
        "styles": ("editorial", "product", "quiet-light"),
        "density": "lean",
        "keywords": r"眼镜|饰品|家居|书店|咖啡|茶|服装|生活方式|杂志|编辑风|设计感|新品|手冲|器物",
        "structure": "清透满版棚拍摄影占满画幅，利用上部柔和自然负空间排印两行大号简洁黑体/宋体主标题，边缘配极细眉标，底部收一条浅暖白信息条。",
        "copyDirection": "主标题 4–8 字以生活方式视角切入（如换一种视角/慢下来），配克制英文眉标，画面负责美感，文字负责态度。",
    },
    {
        "id": "cinema-subtitle",
        "name": "电影宽银幕氛围报",
        "category": "情绪大片",
        "tag": "深黑遮幅 · 电影字幕感",
        "image": "/designs/cinema-subtitle.webp",
        "sectors": ("food", "beauty", "general", "auto"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("quiet-light", "editorial", "photo-grid"),
        "density": "lean",
        "keywords": r"酒吧|微醺|夜|台球|电影|放映|音乐|爵士|咖啡|氛围|情绪|故事|深夜|晚市|约会|火锅",
        "structure": "上下深黑电影遮幅夹住中央强光影质感摄影，底部居中排印高辨识度暖金或纯白宋体大标题，克制高级、极具情绪停留力。",
        "copyDirection": "主标题像一句让人想截图发朋友圈的电影台词（6–12 字），情绪克制有画面外延伸，无须硬塞推销词。",
    },
    {
        "id": "club-sticker",
        "name": "高能撞色活动报",
        "category": "活动派对",
        "tag": "电光撞色 · 倾斜色带",
        "image": "/designs/club-sticker.webp",
        "sectors": ("retail", "general", "food"),
        "archetypes": ("promotion", "social_currency"),
        "styles": ("screenprint", "swiss", "riso"),
        "density": "medium",
        "keywords": r"派对|组局|音乐节|演出|赛事|比赛|球赛|脱口秀|市集|活动|周末|夜场|联名|狂欢|开业",
        "structure": "高饱和电光底色配顶部细线与粗黑描边大标题，主体居中突出，下方略微倾斜的荧光色带承接副标与活动信息，节奏强烈。",
        "copyDirection": "主标题 4–8 字有号召力（适合转发拉朋友组局），body 写清已确认的亮点或场次，cta 给出具体参与动作。",
    },
    {
        "id": "mega-discount",
        "name": "巨型数字大促报",
        "category": "大促转化",
        "tag": "大字优惠 · 强转化结构",
        "image": "/designs/mega-discount.webp",
        "sectors": ("retail", "food", "tea", "commerce", "clean", "general"),
        "archetypes": ("promotion",),
        "styles": ("swiss", "product"),
        "density": "rich",
        "keywords": r"大促|满减|立减|半价|第二杯|买一送一|特惠|限时|清仓|周年庆|开业优惠|\d+折|\d+元",
        "structure": "以超大体量价格或优惠数字作第一视觉锚点，紧邻清晰的适用条件与商品特写，色彩对比强、手机列表一眼读懂利益点。",
        "copyDirection": "主标题 4–10 字把真实利益点与商品绑定，优惠和限制条件严谨配对不重复，cta 明确转化动作。",
    },
    {
        "id": "heritage-vertical",
        "name": "新中式雅韵茶器报",
        "category": "国风茶饮",
        "tag": "东方留白 · 竖排韵律",
        "image": "/designs/heritage-vertical.webp",
        "sectors": ("tea", "home", "food", "beauty"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("editorial", "quiet-light", "riso"),
        "density": "lean",
        "keywords": r"新中式|国风|国潮|乌龙|龙井|普洱|白茶|绿茶|秀芽|茶馆|茶铺|陶瓷|器物|节气|中秋|端午|春节|东方|中式",
        "structure": "温润宣纸底色与雅致东方留白，主体安静居中偏下，结合大号宋体与细线/朱砂印章点缀形成克制的新中式杂志秩序。",
        "copyDirection": "主标题 4–8 字温润雅致、避免陈旧矫情古风套话，紧扣茶叶产区、器物触感或饮茶片刻。",
    },
    {
        "id": "industry-clean",
        "name": "洁净柔光日化报",
        "category": "家清个护",
        "tag": "柔和留白 · 清爽质感",
        "image": "/designs/industry-clean.webp",
        "sectors": ("clean", "beauty", "home"),
        "archetypes": ("product_feature", "brand_kv"),
        "styles": ("product", "quiet-light", "editorial"),
        "density": "lean",
        "keywords": r"洗衣|洗护|家清|清洁|洗发|沐浴|护肤|母婴|纸巾|毛巾|居家|柔顺|温和|纯净",
        "structure": "浅雾蓝白干净底面，主标题在瓶身上方清晰分出主次，侧后柔光勾出通透材质轮廓，整体清新洁净无杂物。",
        "copyDirection": "主标题 4–8 字用具体生活触感说话（如刚晒过、低泡易漂），body 简明写已确认成分或使用体验。",
    },
    {
        "id": "duck-release",
        "name": "解构粗黑贴纸报",
        "category": "茶饮促销",
        "tag": "取景角标 · 斜切标签",
        "image": "/designs/duck-release.webp",
        "sectors": ("tea", "food", "retail"),
        "archetypes": ("promotion", "social_currency", "product_feature"),
        "styles": ("swiss", "product", "screenprint"),
        "density": "medium",
        "keywords": r"茶饮|奶茶|果茶|鲜果|上新|促销|打折|半价|第二杯|限时|新品|打工|解压",
        "structure": "上半暖白底配四角取景角标与居中超大粗黑双行标题，斜切色带标出核心卖点/优惠，下半圆角特写照片框锁定食欲。",
        "copyDirection": "主标题两行对称强节奏（共 6–10 字，带情绪解压或嘴替反差），核心卖点或折扣短词放进 body/offer，适合年轻茶饮社媒传播。",
    },
)

BY_ID = {item["id"]: item for item in BLUEPRINTS}


def artwork_path(blueprint_id):
    """Return the verified local file path for a curated blueprint artwork."""
    item = BY_ID.get(blueprint_id)
    if not item:
        return None
    path = PUBLIC_DIR / item["image"].lstrip("/")
    return path if path.is_file() else None


def eligible(plan):
    """True when a direct poster request should receive an automatic curated visual blueprint."""
    if not isinstance(plan, dict):
        return False
    if plan.get("posterOutput") != "model":
        return False
    if plan.get("moment") or plan.get("knowledgeVisual") or plan.get("bundleRole"):
        return False
    if plan.get("posterRecipe") or plan.get("posterStudy") or plan.get("references"):
        return False
    if plan.get("artTitleModel"):
        return False
    return True


def _copy_density(plan, copy=None):
    copy = copy or {}
    has_offer = bool(copy.get("offer") or copy.get("terms"))
    has_body = bool((copy.get("posterDeck") or copy.get("body") or "").strip())
    has_cta = bool((copy.get("cta") or "").strip())
    if has_offer:
        return "rich"
    if has_body and has_cta:
        return "medium"
    if has_body or has_cta:
        return "medium"
    brief = plan.get("original") or ""
    if re.search(r"满\s*\d+|\d+\s*折|\d+(?:\.\d+)?元|特惠|立减|促销|半价|买一送一", brief):
        return "rich"
    if re.search(r"卖点|参数|成分|规格|地址|时间|开业|活动", brief):
        return "medium"
    return "lean"


def rank_blueprints(plan, copy=None, exclude=None):
    """Rank curated blueprints by industry, keywords, commercial archetype, style, and density."""
    excluded = set(exclude or ())
    brief = visual_requests(plan.get("original") or "")
    profile = plan.get("profile") or {}
    context = " ".join(
        filter(
            None,
            (
                brief,
                plan.get("subject") or "",
                plan.get("promotedItem") or "",
                profile.get("product") or "",
                profile.get("industry") or "",
                profile.get("tone") or "",
            ),
        )
    )
    sector = plan.get("sector") or direction(brief, profile)[0]
    archetype_id = wenan.poster_archetype(plan)["id"]
    style_id = (plan.get("design") or {}).get("id") or ""
    density = _copy_density(plan, copy)

    scored = []
    for idx, item in enumerate(BLUEPRINTS):
        if item["id"] in excluded or not artwork_path(item["id"]):
            continue
        score = 0
        if sector in item["sectors"]:
            score += 14 if item["sectors"][0] == sector else 9
        if archetype_id in item["archetypes"]:
            score += 10 if item["archetypes"][0] == archetype_id else 6
        if style_id and style_id in item["styles"]:
            score += 8 if item["styles"][0] == style_id else 4
        hits = re.findall(item["keywords"], context, re.I)
        if hits:
            score += min(18, len(set(hits)) * 6)
        if item["density"] == density:
            score += 5
        elif density == "lean" and item["density"] == "rich":
            score -= 6
        scored.append((score, -idx, item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored]


def select_blueprint(plan, copy=None, exclude=None):
    """Pick the top curated blueprint metadata dict for a direct poster plan."""
    ranked = rank_blueprints(plan, copy=copy, exclude=exclude)
    if not ranked and exclude:
        ranked = rank_blueprints(plan, copy=copy, exclude=None)
    if not ranked:
        return None
    chosen = ranked[0]
    return {
        "id": chosen["id"],
        "name": chosen["name"],
        "category": chosen["category"],
        "tag": chosen["tag"],
        "image": chosen["image"],
        "structure": chosen["structure"],
        "copyDirection": chosen["copyDirection"],
    }


def ensure_blueprint(plan, copy=None):
    """Attach an automatic blueprint to eligible direct model poster plans."""
    if not eligible(plan):
        plan.pop("autoBlueprint", None)
        return None
    current = plan.get("autoBlueprint")
    if isinstance(current, dict) and current.get("id") in BY_ID and artwork_path(current["id"]):
        return current
    chosen = select_blueprint(plan, copy=copy, exclude=plan.get("usedBlueprints"))
    if chosen:
        plan["autoBlueprint"] = chosen
    return chosen


def active_blueprint_sample(plan):
    """Resolve the artwork file path for an auto-selected blueprint on a direct model poster."""
    if not eligible(plan):
        return None
    bp = plan.get("autoBlueprint") or ensure_blueprint(plan)
    if not isinstance(bp, dict):
        return None
    return artwork_path(bp.get("id"))
