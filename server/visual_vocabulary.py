"""Concrete optical, surface, color-role, and structural composition vocabulary for poster direction.

Distills studio lighting/material craft, structural composition mechanisms, and color-division
rules into repo-native guidance so both the LLM planner and direct poster prompts describe
drawable optics, texture, framing, and legible contrast rather than vague adjectives.
"""

import re

from .design import KEEP_SOURCE_LIGHT, visual_requests

_NEGATION_RE = re.compile(r"(?:不要|避免|禁止|不用|别用|别|不想|不需要|不使用|不采用|拒绝)([^，,。；;！？\n]*)")


def _positive_and_rejected(brief):
    raw = brief or ""
    positive = visual_requests(raw)
    rejected = _NEGATION_RE.findall(raw)
    return positive, rejected


def _blocked(pattern, rejected):
    return any(pattern.search(clause) for clause in rejected)


# Translate abstract Chinese mood words into observable light, surface, and rhythm evidence.
MOOD_EVIDENCE = (
    (
        re.compile(r"安静|松弛|慢|治[愈癒]|温柔|日常|午后|惬意|侘寂|文艺"),
        "分散侧窗光，阴影过渡缓慢柔和，留大面积干净墙面或台面承接文字，减少无关道具。",
    ),
    (
        re.compile(r"清爽|清凉|冰爽|轻便|透亮|夏[日季]|气泡|冷萃|解腻"),
        "透光材质与杯壁冷雾水珠清晰可见，短阴影与亮边缘拉开空气感，浅色低纹理底面托出清透层次。",
    ),
    (
        re.compile(r"热闹|烟火|火锅|烧烤|宵夜|现炒|滚烫|派对|夜[市宵]"),
        "抓住正在发生的真实动作与局部前后遮挡，暖色主光突出热气油光与食材质感，背景压暗拉开层次。",
    ),
    (
        re.compile(r"精密|专业|科技|极客|旗舰|数码|耳机|腕表|工业|硬核"),
        "主体接合缝与金属/雾面反光带清晰可辨，平行几何边线稳定构图，受控窄光勾勒结构厚度。",
    ),
    (
        re.compile(r"手工|手作|粗粝|复古|胶片|烘焙|面包|纸感|匠|原木|茶器"),
        "保留可见的纸纤维、陶土或酥皮颗粒纹理，定向斜光拉出凹凸立体感，不磨皮、无塑料高光。",
    ),
    (
        re.compile(r"隆重|仪式|典藏|奢[华侈]|高定|限量|高级|质感|香[水氛]"),
        "单一主光配合克制暗部，窄光束落在器皿或瓶身边缘，背景只留干净材质折面，避免廉价杂光。",
    ),
    (
        re.compile(r"活泼|年轻|潮[流牌]|联名|撞色|市集|趣味|元气"),
        "明快单点强调色配合大字重反差与利落图形边框，主体轮廓干净锐利，缩略图一眼可读。",
    ),
)

# Studio optical & surface material cues distilled for real merchant goods (avoiding generic AI sheen).
OPTICAL_MATERIALS = (
    (
        re.compile(r"玻璃|水晶|透[光明]|冷萃|气泡|冰饮|茶饮|果茶|奶茶|啤酒|酒瓶|香[水氛]|精华瓶"),
        "透明器皿采用明暗场轮廓剥离（亮底勾利落暗边、暗底打侧逆亮边与菲涅尔边光），保留液面通透与杯壁冷雾折射，不画死灰浑浊液面。",
    ),
    (
        re.compile(r"金属|拉丝|铝|钛|不锈钢|腕表|手表|耳机|相机|数码|键盘|咖啡机|家电|首饰|珠宝"),
        "金属与工业件沿倒角与转折拉出一道锋利细窄高光（刀锋边光），哑面与亮面反光宽度分开，接合缝与短接触影干净利落。",
    ),
    (
        re.compile(r"烘焙|面包|可颂|酥皮|饼干|蛋糕|手作|陶[瓷土]|茶器|原木|亚麻|针织|编织|纸感|皮[革纹]"),
        "表面肌理用低角度斜侧掠射光刻画真实颗粒、酥层或织纹凹凸，拒绝均匀平光与过度磨皮塑料感。",
    ),
    (
        re.compile(r"陶瓷|釉面|口红|面霜|护[肤发]|精华|美妆|烤漆|车身|漆面|镜面|亮面"),
        "亮面与釉面只留一道顺着曲面弯折的连续柔长高光带，暗侧用负补光收紧轮廓立体感，高光避开包装文字。",
    ),
    (
        re.compile(r"压纹|浮雕|盲压|礼盒|请柬|卡纸|棉纸|同色系|素雅"),
        "同色系纸品与礼盒借斜侧光与浅浮雕短投影拉开凹凸层次，正文字区保持平整低纹理确保清晰可读。",
    ),
    (
        re.compile(r"火锅|烧烤|现炒|料理|拉面|菜品|热气|鲜肉|海鲜|甜品|水果|餐饮|美食"),
        "暖主光突出食材新鲜光泽与汁水层次，器皿底面保持中性白平衡不整图发黄，暗部留出负补光纵深。",
    ),
)

# Curated commercial structural composition mechanisms (adapted for real merchant goods).
STRUCTURAL_METHODS = (
    {
        "id": "contour_flow",
        "code": "A",
        "name": "顺着轮廓排字",
        "match": re.compile(r"顺轮廓|沿轮廓|随形|弧线|斜坡|错落|动势"),
        "directive": "先找商品或动作的一条清晰外缘方向线，让短标题沿该边线顺势对齐或错落，保护关键轮廓转折与五官。",
        "check": "缩到手机宽度仍能按原顺序连读，轮廓转折与包装标识完整。",
    },
    {
        "id": "light_pocket",
        "code": "B",
        "name": "在明暗空处落字",
        "match": re.compile(r"留白|负空间|暗面|素墙|空处|呼吸感|极简|克制"),
        "directive": "选取背景中纹理最少、明暗最稳定的连续区域落主标题，按该处明暗反差定字色，避免笔画骑在高反差边界上。",
        "check": "眯眼或转灰度后主标题依然一眼可辨，无细笔画落入杂纹。",
    },
    {
        "id": "foreground_overlap",
        "code": "C",
        "name": "主体轻微压住标题",
        "match": re.compile(r"压字|遮挡|前后穿插|字图穿插|杂志封面|立体层次"),
        "directive": "主标题完整成行排布，仅让前景商品轮廓自然盖住少量非关键笔画末端，严格保护首字、核心字腔、价格数字与人物眼睛。",
        "check": "前景遮挡后仍可无障碍读全标题，商品边缘锐利无脏边。",
    },
    {
        "id": "modular_grid",
        "code": "G",
        "name": "按信息量分栏归组",
        "match": re.compile(r"多卖点|参数|清单|价目|套餐|分栏|网格|多信息|活动规则"),
        "directive": "按阅读顺序将标题、商品主图与明细条分成明确区块，同级信息共用一条对齐边，价格、单位与适用条件收进同一功能组。",
        "check": "信息分区清晰不串行，价格与生效条件一眼连读。",
    },
    {
        "id": "tactile_patch",
        "code": "I",
        "name": "克制色块隔离杂纹",
        "match": re.compile(r"杂乱背景|密集纹理|纸感|贴纸|色块承字|市集|手作"),
        "directive": "底图纹理密集时，用一块边界利落的干净实色面或纸边承托文字，将时间、价格与规则落在均匀色面内，绝不让文字裸压杂纹。",
        "check": "文字承托区明暗均匀，不挡住商品主体。",
    },
    {
        "id": "color_echo",
        "code": "J",
        "name": "标题单跳色呼应商品细节",
        "match": re.compile(r"撞色|活力|醒目|抓眼|跳色|强调色|联名|上新"),
        "directive": "让一处高对比强调色承担第一眼入口，并在商品或道具细节中做小面积呼应；其余大面积底面降低彩度，避免多色争抢焦点。",
        "check": "缩略图下只有一个明确视觉入口，日期与次要标签不抢主标题。",
    },
    {
        "id": "frame_opening",
        "code": "K",
        "name": "借前景围出开口",
        "match": re.compile(r"框景|门窗|前景虚化|绿植|窥视|门头|探店"),
        "directive": "用虚化的门框、枝叶或器皿边缘在画框四周形成前景开口，把目光自然聚焦到开口内完整清晰的主体。",
        "check": "前景交代前后景深但不切掉主体轮廓、脸部或品牌标识。",
    },
    {
        "id": "scale_contrast",
        "code": "L",
        "name": "尺度落差与近远呼应",
        "match": re.compile(r"大场景|空间感|远景|建筑|户外|露营|骑行|广角"),
        "directive": "用大空间与克制主体尺寸或近景切入与完整远景的尺度落差建立张力，在连续干净背景中安排主标题。",
        "check": "主体足够清楚且与环境比例可信，留白支撑阅读顺序而非空洞。",
    },
    {
        "id": "beam_split",
        "code": "P",
        "name": "一束光划分空间与字区",
        "match": re.compile(r"窗影|光束|斜光|侧光|午后阳光|投影|光影分区"),
        "directive": "用画外定向光源与窗影把亮面精准落在商品受光处，利用自然过渡的暗面或亮墙分界安排主标题，光源方向全图一致。",
        "check": "主光与投影方向一致，文字落在同一明暗侧不跨硬影。",
    },
    {
        "id": "edge_material",
        "code": "T",
        "name": "边光交代材质",
        "match": re.compile(r"材质|玻璃|金属|珠宝|质感大片|微距|高级感|黑底"),
        "directive": "区分哑面、透光面与反射面，沿倒角与器身边缘保留窄亮高光与短接触影，即便去掉颜色也能凭明暗分清材质。",
        "check": "转灰度仍可辨认商品材质与轮廓，高光顺曲率自然弯折。",
    },
    {
        "id": "relief_tone",
        "code": "U",
        "name": "浅浮雕同色层次",
        "match": re.compile(r"同色系|压纹|极简高级|素雅|礼盒|盲压|莫兰迪"),
        "directive": "底面与容器采用邻近同色系，借斜射光与极细短影拉开层次，正文字区保持平整低纹理并用明度差确保可读。",
        "check": "不靠花哨色彩也能看清立体起伏，文字在灰度下与底面分明。",
    },
    {
        "id": "prop_support",
        "code": "X",
        "name": "贴题道具托举商品",
        "match": re.compile(r"静物|摆拍|托举|展台|石台|木台|道具|产品特写"),
        "directive": "选一件与商品弧度或使用场景直接相关的干净道具承托主体，露出清晰着力点与接触影，避免无关摆件抢戏或遮挡标签。",
        "check": "商品着力点与接触影真实可信，包装标签与瓶口完全无遮挡。",
    },
)

# Concrete color-surface role allocations: backdrop surface / subject structure / single accent signal.
SECTOR_PALETTES = {
    "tea": "底面用暖白或燕麦浅色留出呼吸字区，主体保留茶饮真实冷暖分层与挂壁色泽，仅用一处深茶绿或焦糖金作细线/角标信号色，冰块与奶白保持中性不偏黄。",
    "food": "以深木或炭灰/暖米干净台面压出食材饱和度，热气与光泽留在主体受光面，信号色只给单一标题重音或价签色带，避免整图发油发黄。",
    "beauty": "背景用低饱和冷灰、深酒红或微暖石面建立纵深，玻璃与膏体保留克制弧形高光，信号色限一处极细眉标或徽章，亮线止于瓶身轮廓不穿文字。",
    "home": "棉纸白或浅陶灰作连续字底，器物与织物保留真实哑光肌理与短接触影，仅用一处印章红或深墨绿点题，保持白平衡中性。",
    "retail": "高对比双色或浅灰石面托出服饰/鞋包裁剪轮廓，主标题与主体共用一条明晰对齐轴，强调色只落在一处核心卖点或价位区。",
    "commerce": "炭黑蓝或极浅冷灰台面承托工业产品，机身边缘保留细窄轮廓光与真实投影，橙或酸绿信号色仅落在一处焦点参数或标签。",
    "auto": "混凝土灰与冷蓝天色拉开低趴体量，车顶一条锋利暖高光引向横向标题，车身原漆保持干净环境反射，无冗余杂物。",
    "clean": "雾白绿或浅瓷砖底面配短而清晰的接触影，瓶身保留柔和漫反射与清晰标签轮廓，仅用一条低面积暖杏或深蓝细线区分字区。",
    "general": "大面积底面保持均匀低纹理以托住文字，主体用一档明度差与定向光从背景分离，小面积信号色只出现一到两处作为视觉锚点。",
}

# Distilled planner instructions (optical evidence + color division + graphic framing + contrast discipline).
PLANNER_VISUAL_CRAFT = (
    "【具象视觉编译规范】"
    "1. 禁止堆砌「高级感/有质感/很有氛围/大气」等空泛形容词，必须翻译成可绘制的光学、材质、机位与平面结构指令："
    "写清机位高低、主光方向、接触影落点、主体占画幅比例、背景表面材质与文字区的明暗关系。"
    "2. 色彩按「60% 大面积底面 / 30% 主体结构色 / 10% 小面积信号色」分工，明确中性白平衡参照物，避免整图偏黄发灰，并杜绝字底等明度失效（转灰度后主标题与底色必须有清晰明暗差）。"
    "3. 构图必须先读「主体轮廓→明暗交界→负空间→可依附边线」再落字：明确主标题字重体量与相对占幅、"
    "图文分区关系，元素要么果断裁切出画、要么留足安全边距（消灭无意的发丝边缘粘连与切线相撞），"
    "配合 1–2 个克制的平面构成锚点（如极细分割线、取景角标、品牌眉标或干净底栏），确保缩到手机列表尺寸依然第一眼抓人。"
)


def mood_evidence(brief, sector="general", archetype_id="brand_kv"):
    """Return concrete optical/material guidance matching affirmative merchant tone."""
    positive, rejected = _positive_and_rejected(brief)
    hits = [rule for pattern, rule in MOOD_EVIDENCE if pattern.search(positive) and not _blocked(pattern, rejected)]
    if hits:
        return " ".join(hits[:2])
    if archetype_id == "promotion":
        return "主体轮廓清晰饱满，价格/利益区用高对比色块或明晰分区锁住第一眼，商品与信息区互不打架。"
    if archetype_id == "social_currency":
        return "画面抓一个有记忆点的瞬间或强视觉反差，主标题以大字重与主体形成情绪呼应，留白克制。"
    if sector in ("tea", "food"):
        return "侧逆光勾勒饮品或食材的透亮分层与新鲜质感，主体落于画面重心，留出连续低纹理字区。"
    return "定向侧光拉开主体体积与短接触影，背景保持低纹理呼吸感，确保商品轮廓与文字区一档明度差。"


def optical_material_evidence(brief, product="", sector="general", *, keep_light=False):
    """Return studio optical/surface directives for the named product without violating source-light locks."""
    raw = brief or ""
    if keep_light or KEEP_SOURCE_LIGHT.search(raw):
        return ""
    positive, rejected = _positive_and_rejected(raw)
    context = " ".join(filter(None, (positive, product or "")))
    hits = [rule for pattern, rule in OPTICAL_MATERIALS if pattern.search(context) and not _blocked(pattern, rejected)]
    if hits:
        return hits[0]
    fallback = {
        "tea": OPTICAL_MATERIALS[0][1],
        "commerce": OPTICAL_MATERIALS[1][1],
        "beauty": OPTICAL_MATERIALS[3][1],
        "food": OPTICAL_MATERIALS[5][1],
    }.get(sector, "")
    return fallback


def structural_method(brief, sector="general", archetype_id="brand_kv", photo_features=None):
    """Pick one actionable structural composition mechanism matching the brief and source photo."""
    positive, rejected = _positive_and_rejected(brief)
    for item in STRUCTURAL_METHODS:
        if item["match"].search(positive) and not _blocked(item["match"], rejected):
            return item
    if photo_features and photo_features.get("calmArea", 1) < 1 / 8:
        tactile = next(m for m in STRUCTURAL_METHODS if m["id"] == "tactile_patch")
        if not _blocked(tactile["match"], rejected):
            return tactile
    if archetype_id == "promotion":
        return next(m for m in STRUCTURAL_METHODS if m["id"] == "modular_grid")
    if sector in ("tea", "beauty", "commerce"):
        return next(m for m in STRUCTURAL_METHODS if m["id"] == "edge_material")
    if sector == "home":
        return next(m for m in STRUCTURAL_METHODS if m["id"] == "light_pocket")
    return next(m for m in STRUCTURAL_METHODS if m["id"] == "prop_support")


def color_division(brief, sector="general", brand_color=""):
    """Return surface-role color guidance instead of a flat color dump."""
    base = SECTOR_PALETTES.get(sector, SECTOR_PALETTES["general"])
    if brand_color:
        return f"{base} 商家品牌色 {brand_color} 作为主信号色，只落在标题重音、细线或角标等关键锚点，不淹没商品原色。"
    return base

