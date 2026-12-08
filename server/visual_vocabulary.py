"""Concrete optical, surface, color-role, and composition vocabulary for poster direction.

Distills visual-prompt-studio's concrete photography and color-division craft into
repo-native rules so both the LLM planner and direct poster prompts describe drawable
light, texture, framing, and surface roles rather than vague adjectives.
"""

import re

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

# Distilled planner instructions from visual-prompt-studio (optical evidence + color division + graphic framing).
PLANNER_VISUAL_CRAFT = (
    "【具象视觉编译规范】"
    "1. 禁止堆砌「高级感/有质感/很有氛围/大气」等空泛形容词，必须翻译成可绘制的光学、材质、机位与平面结构指令："
    "写清机位高低、主光方向、接触影落点、主体占画幅比例、背景表面材质与文字区的明暗关系。"
    "2. 色彩按「大面积底面 / 主体结构色 / 小面积信号色」分工，明确中性白平衡参照物，避免整图偏黄发灰。"
    "3. 构图必须具备完整商业平面设计感（而非普通照片贴两行字）：明确主标题字重体量与相对占幅（如醒目粗黑或杂志大宋体占字区主宽）、"
    "图文分区关系，以及 1–2 个克制的平面构成锚点（如极细分割线、取景角标、品牌眉标或干净底栏），确保缩到手机列表尺寸依然第一眼抓人。"
)


def mood_evidence(brief, sector="general", archetype_id="brand_kv"):
    """Return concrete optical/material guidance matching the merchant's brief tone."""
    text = brief or ""
    hits = [rule for pattern, rule in MOOD_EVIDENCE if pattern.search(text)]
    if hits:
        return " ".join(hits[:2])
    if archetype_id == "promotion":
        return "主体轮廓清晰饱满，价格/利益区用高对比色块或明晰分区锁住第一眼，商品与信息区互不打架。"
    if archetype_id == "social_currency":
        return "画面抓一个有记忆点的瞬间或强视觉反差，主标题以大字重与主体形成情绪呼应，留白克制。"
    if sector in ("tea", "food"):
        return "侧逆光勾勒饮品或食材的透亮分层与新鲜质感，主体落于画面重心，留出连续低纹理字区。"
    return "定向侧光拉开主体体积与短接触影，背景保持低纹理呼吸感，确保商品轮廓与文字区一档明度差。"


def color_division(brief, sector="general", brand_color=""):
    """Return surface-role color guidance instead of a flat color dump."""
    base = SECTOR_PALETTES.get(sector, SECTOR_PALETTES["general"])
    if brand_color:
        return f"{base} 商家品牌色 {brand_color} 作为主信号色，只落在标题重音、细线或角标等关键锚点，不淹没商品原色。"
    return base
