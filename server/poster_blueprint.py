"""Automatic high-aesthetic visual blueprint router for direct merchant poster requests.

Anchored on TruPic's full-bleed Pinterest commercial magazine visual standard (749c721)
and sharp modern hiccai-wenan copy archetypes (3173384):
- Brand KV / Editorial / Product Feature direct posters default to Full-Bleed commercial
  magazine photography blueprints (1px hairline magazine eyebrow, sculptural display title,
  restrained wide-tracked factual subtitle, continuous studio light & negative space).
- Explicit Promotion / Event / Party briefs route to high-contrast graphic promo blueprints.
"""

import re
from pathlib import Path

from . import wenan
from .design import direction, visual_requests

PUBLIC_DIR = Path(__file__).resolve().parents[1] / "public"

BLUEPRINTS = (
    # --- Full-Bleed Commercial Magazine Blueprints (Default for Brand KV & Product Feature) ---
    {
        "id": "industry-tea",
        "name": "满版杂志茶饮 KV",
        "category": "饮品茶咖",
        "tag": "满版出血 · 1px 眉标 · 雕塑大宋体",
        "image": "/designs/industry-tea.webp",
        "fullBleed": True,
        "sectors": ("tea", "food"),
        "archetypes": ("brand_kv", "product_feature", "social_currency"),
        "styles": ("product", "editorial", "quiet-light"),
        "density": "lean",
        "keywords": r"奶茶|乌龙|抹茶|拿铁|鲜奶|厚乳|茶饮|果茶|气泡|柠檬|酸奶|饮品|咖啡|冷萃|下午茶",
        "structure": "满版出血商业静物摄影，无白底方框或相册边框；顶部 1px 极细杂志眉标与编号，上方连续自然光负空间居中排 2–6 字超大雕塑感深色宋体/粗黑主标题与克制宽字距短副标，下方透明杯体与晨光折射自然融合。",
        "copyDirection": "严格按 3173384 现代极简品牌 KV 写法：主标题 2–6 字现代口语动作或态度主张（如「先别搅」「慢点喝」「一口入夏」），绝不写成八字四四对仗或古风骈文；body 仅用已确认原料或口感写 1 行克制短副标（无依据可留空），配 2–4 词极简英文杂志眉标；无明确促销时 cta 留空。",
    },
    {
        "id": "coffee-macro",
        "name": "微距氛围满版报",
        "category": "饮品茶咖",
        "tag": "满版微距 · 顶底高对比",
        "image": "/designs/coffee-macro.webp",
        "fullBleed": True,
        "sectors": ("tea", "food"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("product", "food-motion", "editorial"),
        "density": "lean",
        "keywords": r"咖啡|冷萃|拿铁|美式|乌龙|奶茶|冰饮|啤酒|酒|茶|微距|冰块|拉花",
        "structure": "满版深暖调饮品微距摄影，顶部 1px 极细分割线与眉标，画面中上部醒目浅奶白大标题与杯壁冰块光影形成高对比，无白框裁切。",
        "copyDirection": "主标题 2–6 字现代口语感官主张（如「冰意正浓」「先喝一口」），禁止四字成语堆砌与八字对仗，配简短英文眉标；无明确促销时 cta 留空。",
    },
    {
        "id": "industry-beauty",
        "name": "满版光影奢品 KV",
        "category": "美妆香氛",
        "tag": "满版光影 · 竖排大宋体",
        "image": "/designs/industry-beauty.webp",
        "fullBleed": True,
        "sectors": ("beauty", "home", "commerce"),
        "archetypes": ("brand_kv", "product_feature"),
        "styles": ("editorial", "quiet-light", "product"),
        "density": "lean",
        "keywords": r"香水|香氛|口红|精华|面霜|护肤|美妆|精油|彩妆|奢华|典藏|限定|玻璃瓶|高定|高级",
        "structure": "满版出血暖杏石台与柔和花影棚拍摄影，顶部居中极简英文刊头与极短细线，右侧留白优雅竖排或大号宋体主标题 + 极细副标，玻璃折射与光影自然贯穿全幅。",
        "copyDirection": "主标题 3–6 字极简有画面余韵的现代短句（如「光先落下来」），禁止空泛奢华形容词与古风骈文；body 仅用已确认香调或材质写 1 行短副标，cta 留空。",
    },
    {
        "id": "industry-home",
        "name": "自然光器物杂志 KV",
        "category": "家居茶器",
        "tag": "满版素墙 · 错落大宋体",
        "image": "/designs/industry-home.webp",
        "fullBleed": True,
        "sectors": ("home", "tea", "beauty"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("editorial", "quiet-light", "photo-grid"),
        "density": "lean",
        "keywords": r"陶瓷|茶器|杯|茶馆|茶铺|绿茶|乌龙|普洱|家具|花艺|器物|手作|原木|侘寂|松弛|慢|日常",
        "structure": "满版出血微暖肌理素墙与自然窗光摄影，无矩形边框；左上角极小英文眉标，右上方错落排布大号优雅宋体短标题与克制单行副标，器物置于下方岩石/台面。",
        "copyDirection": "主标题 3–7 字松弛现代口语（如「慢下来，喝杯茶」），绝不写矫情古风八字对仗；body 提炼 1 条材质或工艺事实，无促销时 cta 留空。",
    },
    {
        "id": "editorial",
        "name": "满版杂志编辑封面",
        "category": "生活方式",
        "tag": "满版清透 · 居中大宋体",
        "image": "/designs/editorial.webp",
        "fullBleed": True,
        "sectors": ("retail", "home", "beauty", "general"),
        "archetypes": ("brand_kv", "product_feature", "social_currency"),
        "styles": ("editorial", "product", "quiet-light"),
        "density": "lean",
        "keywords": r"眼镜|饰品|家居|书店|咖啡|茶|服装|生活方式|杂志|编辑风|设计感|新品|手冲|高级",
        "structure": "清透满版棚拍商业摄影铺满整个画幅，左上角极细英文刊头与短横线，上部柔和连续负空间居中排 3–6 字大号雕塑感宋体主标题与宽字距短副标，商品置于中下方带自然投影。",
        "copyDirection": "主标题 3–6 字锐利现代生活主张（如「换一副眼光」），禁止八字对仗与套话；body 写 1 条真实材质或体验卖点，配极简英文眉标，无促销时 cta 留空。",
    },
    {
        "id": "industry-auto",
        "name": "满版速度感大片 KV",
        "category": "汽车硬件",
        "tag": "满版天空负空间 · 倾斜粗黑",
        "image": "/designs/industry-auto.webp",
        "fullBleed": True,
        "sectors": ("auto", "commerce"),
        "archetypes": ("brand_kv", "product_feature"),
        "styles": ("product", "swiss"),
        "density": "lean",
        "keywords": r"汽车|轿跑|车|试驾|骑行|机车|运动|速度|旗舰|科技|工业|硬核",
        "structure": "满版出血低角度建筑光影商业大片，顶部 1px 极细杂志眉标与系列号，天空连续负空间居中排 3–5 字前倾力量感超大粗黑主标题与宽字距短副标。",
        "copyDirection": "主标题 2–5 字硬朗利落（如「弯道见」），拒绝冗长堆砌；body 放 1 行已确认性能或试驾信息，配简短英文眉标。",
    },
    {
        "id": "industry-commerce",
        "name": "满版暗调旗舰数码 KV",
        "category": "数码硬件",
        "tag": "满版棚拍 · 高级冷暖光",
        "image": "/designs/industry-commerce.webp",
        "fullBleed": True,
        "sectors": ("commerce", "auto", "home"),
        "archetypes": ("product_feature", "brand_kv"),
        "styles": ("product", "swiss", "editorial"),
        "density": "medium",
        "keywords": r"耳机|音箱|手机|数码|相机|手表|腕表|家电|键盘|咖啡机|参数|续航|降噪|旗舰|精密",
        "structure": "满版出血暗调或极简棚拍工业摄影，窄轮廓光勾勒金属与雾面结构细节，连续干净负空间排 2–6 字极具张力的主标题、克制英文眉标与核心实测参数。",
        "copyDirection": "主标题 2–6 字直击核心体验变化（如「世界静音」），body 仅保留已确认的硬核参数或体验事实，杜绝虚浮科技套话。",
    },
    {
        "id": "industry-clean",
        "name": "满版柔光洁净 KV",
        "category": "家清个护",
        "tag": "满版柔光 · 清新留白",
        "image": "/designs/industry-clean.webp",
        "fullBleed": True,
        "sectors": ("clean", "beauty", "home"),
        "archetypes": ("brand_kv", "product_feature"),
        "styles": ("product", "quiet-light", "editorial"),
        "density": "lean",
        "keywords": r"洗衣|洗护|家清|清洁|洗发|沐浴|护肤|母婴|纸巾|毛巾|居家|柔顺|温和|纯净",
        "structure": "满版出血柔和自然光静物摄影，水纹浅光斑与干净底面自然延展至四边，上方连续负空间排清晰大号主标题与 1 行温柔短副标，无生硬边框。",
        "copyDirection": "主标题 3–7 字具体生活触感（如「柔得像刚晒过」），自然口语不喊口号；body 写 1 行已确认成分或洗护体验。",
    },
    {
        "id": "food-motion",
        "name": "满版食欲定格大片",
        "category": "餐饮美食",
        "tag": "满版食欲 · 强对比大字",
        "image": "/designs/food-motion.webp",
        "fullBleed": True,
        "sectors": ("food", "tea"),
        "archetypes": ("brand_kv", "product_feature", "promotion"),
        "styles": ("food-motion", "product"),
        "density": "lean",
        "keywords": r"火锅|毛肚|烧烤|烤肉|拉面|面条|小龙虾|炸鸡|汉堡|披萨|餐饮|美食|小吃|菜品|热气|滚烫|烘焙|面包|蛋糕",
        "structure": "满版出血热气腾腾的近景菜品动作摄影，暗调或纯净受光负空间排高对比大标题与极简眉标，视觉重心锁定食材光泽与真实动态。",
        "copyDirection": "主标题 3–7 字现代口语抓吃下去或夹起来的动作与口感（如「刚出炉的酥」「上三步，烫一筷」），不说空泛「美味」「匠心」或古风八字句。",
    },
    {
        "id": "product",
        "name": "满版商业单品主视觉",
        "category": "通用商业",
        "tag": "满版出血 · 杂志层级",
        "image": "/designs/product.webp",
        "fullBleed": True,
        "sectors": ("general", "retail", "commerce", "food", "tea"),
        "archetypes": ("brand_kv", "product_feature"),
        "styles": ("product", "editorial"),
        "density": "lean",
        "keywords": r"单品|主视觉|新品|上新|商品|产品|品牌|质感|特写|商业",
        "structure": "满版出血棚拍摄影，定向光分离主体与干净背景，顶部极细英文眉标，主标题在自然负空间形成鲜明字号反差，严禁纯色纸底贴方框图。",
        "copyDirection": "主标题 2–6 字现代精炼主张，直指核心体验或态度，禁止八字对仗和 AI 套话；body 可选 1 行已确认真实卖点，无促销时 cta 留空。",
    },
    {
        "id": "quiet-light",
        "name": "满版留白光影海报",
        "category": "极简氛围",
        "tag": "满版侧光 · 极简呼吸",
        "image": "/designs/quiet-light.webp",
        "fullBleed": True,
        "sectors": ("home", "beauty", "tea", "general"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("quiet-light", "editorial"),
        "density": "lean",
        "keywords": r"极简|留白|安静|松弛|日系|午后|窗光|光影|香氛|书店|花艺|茶|治愈",
        "structure": "满版出血集中的自然侧光与大片连续柔和留白，单一主体在光束中形成细腻投影，留白处排克制大号宋体标题与极小眉标。",
        "copyDirection": "主标题 2–6 字克制留白、有情绪停顿感，禁止四字成语堆砌与推销口吻；无促销时 body/cta 留空。",
    },
    {
        "id": "cinema-subtitle",
        "name": "电影宽银幕氛围报",
        "category": "情绪大片",
        "tag": "深黑遮幅 · 电影字幕感",
        "image": "/designs/cinema-subtitle.webp",
        "fullBleed": True,
        "sectors": ("food", "beauty", "general", "auto"),
        "archetypes": ("brand_kv", "social_currency"),
        "styles": ("quiet-light", "editorial", "photo-grid"),
        "density": "lean",
        "keywords": r"酒吧|微醺|夜|台球|电影|放映|音乐|爵士|深夜|晚市|约会|情绪|故事",
        "structure": "上下深黑电影遮幅夹住中央强光影质感摄影，底部居中排印高辨识度暖金或纯白宋体大标题与极简英文副行，极具情绪停留力。",
        "copyDirection": "主标题像一句让人想截图转发的现代电影台词（5–10 字），口语自然、情绪克制，无须硬塞推销词。",
    },
    # --- High-Impact Graphic / Promo Blueprints (Triggered by Explicit Promotion / Event / Spec) ---
    {
        "id": "industry-retail",
        "name": "满版时尚上新促销 KV",
        "category": "服饰零售",
        "tag": "满版质感 · 利益清晰",
        "image": "/designs/industry-retail.webp",
        "fullBleed": True,
        "sectors": ("retail", "general"),
        "archetypes": ("promotion", "brand_kv", "product_feature"),
        "styles": ("swiss", "product", "editorial"),
        "density": "medium",
        "keywords": r"服饰|穿搭|鞋|球鞋|工装|包|潮牌|联名|上新|新品|开业|首店|门店|礼遇|满减|秋冬|春夏",
        "structure": "满版出血高质感时尚商业摄影，利落大字标题与清晰的优惠/上新信息分层落位，兼顾高级杂志感与转化可读性。",
        "copyDirection": "主标题 3–7 字利落有态度（如「把这一季拎走」），有真实优惠与条件时成组清晰呈现，杜绝廉价大甩卖腔。",
    },
    {
        "id": "market-cut",
        "name": "鲜品撞色促销报",
        "category": "餐饮生鲜",
        "tag": "红白强对比 · 价签锚点",
        "image": "/designs/market-cut.webp",
        "fullBleed": False,
        "sectors": ("food", "retail"),
        "archetypes": ("promotion",),
        "styles": ("swiss", "food-motion", "product"),
        "density": "rich",
        "keywords": r"生鲜|肉|牛排|猪排|海鲜|火锅|蔬菜|水果|超市|特价|促销|满减|打折|折扣|立减|\d+元|\d+折",
        "structure": "上半干净白底托出鲜明食材主体，左右大字粗黑标题与细线平衡，底部高饱和红/深色通栏细框醒目承接价格与适用条件。",
        "copyDirection": "主标题 3–7 字直指品名与新鲜状态，价格与计量单位/适用条件清楚独立，cta 写具体到店或下单理由。",
    },
    {
        "id": "mega-discount",
        "name": "巨型数字大促报",
        "category": "大促转化",
        "tag": "大字优惠 · 强转化结构",
        "image": "/designs/mega-discount.webp",
        "fullBleed": False,
        "sectors": ("retail", "food", "tea", "commerce", "clean", "general"),
        "archetypes": ("promotion",),
        "styles": ("swiss", "product"),
        "density": "rich",
        "keywords": r"大促|满减|立减|半价|第二杯|买一送一|特惠|限时|清仓|周年庆|开业优惠|\d+折|\d+元",
        "structure": "以超大体量价格或优惠数字作第一视觉锚点，紧邻清晰的适用条件与商品特写，色彩对比强、手机列表一眼读懂利益点。",
        "copyDirection": "主标题 4–8 字把真实利益点与商品绑定，优惠和限制条件严谨配对不重复，cta 明确转化动作。",
    },
    {
        "id": "swiss-spec",
        "name": "瑞士极简参数刊",
        "category": "数码参数",
        "tag": "瑞士网格 · 硬核参数",
        "image": "/designs/swiss-spec.webp",
        "fullBleed": False,
        "sectors": ("commerce", "auto", "home"),
        "archetypes": ("product_feature",),
        "styles": ("swiss",),
        "density": "rich",
        "keywords": r"参数|规格|续航|对比|评测|工业刊|瑞士|清单|配置|质保",
        "structure": "极浅冷灰纸底配顶部细黑线与单点高饱和标签，中上部利落细框产品工业大片，下方粗重几何主标题配三栏参数底栏建立精密专业秩序。",
        "copyDirection": "主标题 3–7 字直击核心体验变化，body 用短词列举已确认的硬核参数或工艺事实，杜绝虚浮科技套话。",
    },
    {
        "id": "club-sticker",
        "name": "高能撞色活动报",
        "category": "活动派对",
        "tag": "电光撞色 · 倾斜色带",
        "image": "/designs/club-sticker.webp",
        "fullBleed": False,
        "sectors": ("retail", "general", "food"),
        "archetypes": ("promotion", "social_currency"),
        "styles": ("screenprint", "swiss", "riso"),
        "density": "medium",
        "keywords": r"派对|组局|音乐节|演出|赛事|比赛|球赛|脱口秀|市集|活动|夜场|联名|狂欢",
        "structure": "高饱和电光底色配顶部细线与粗黑描边大标题，主体居中突出，下方略微倾斜的荧光色带承接副标与活动信息，节奏强烈。",
        "copyDirection": "主标题 4–8 字现代口语有号召力（适合转发拉朋友组局），body 写清已确认的亮点或场次，cta 给出具体参与动作。",
    },
    {
        "id": "gokunama-splash",
        "name": "日系撞色促销报",
        "category": "饮品促销",
        "tag": "高饱和撞色 · 活力粗体",
        "image": "/designs/gokunama-splash.webp",
        "fullBleed": False,
        "sectors": ("tea", "food", "retail"),
        "archetypes": ("promotion",),
        "styles": ("swiss", "screenprint"),
        "density": "rich",
        "keywords": r"气泡|果汁|鲜榨|啤酒|汽水|第二杯|半价|买一送一|立减|折扣|限时|特惠",
        "structure": "高饱和明快单色外框包裹中央特写照片框，左上角超粗白字主标题与明黄小色条形成强撞色节奏，底部细线分隔关键优惠信息。",
        "copyDirection": "主标题 4–7 字短促利落（突出冰爽口感或直接利益），价格与条件清楚呈现，禁止古风堆砌。",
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
    brief = visual_requests(plan.get("original") or "")
    if re.search(r"满\s*\d+|\d+\s*折|\d+(?:\.\d+)?元|特惠|立减|促销|半价|买一送一", brief):
        return "rich"
    if re.search(r"卖点|参数|成分|规格|地址|时间|开业|活动", brief):
        return "medium"
    return "lean"


def rank_blueprints(plan, copy=None, exclude=None):
    """Rank curated blueprints, strongly preferring full-bleed magazine KV unless promo/spec is requested."""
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
            score -= 8
        # Prefer full-bleed commercial magazine blueprints for non-promotion brand/editorial work.
        if archetype_id != "promotion" and item.get("fullBleed"):
            score += 6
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
        "fullBleed": bool(chosen.get("fullBleed", True)),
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
