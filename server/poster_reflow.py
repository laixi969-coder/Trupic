"""Art direction shared by poster planning, raster generation and visual review."""

import re

from .art_direction import poster_reading
from .design_methods import intent

FRAMING = {
    "square": "方版重新安排商品与字区。标题与署名收进方形内边距，给两者各留完整的一行或一组；只裁外围背景。",
    "portrait": "3:4 竖版让主体和标题沿纵向接力，署名收进底部安全边距。商品识别处与标题尽量落在居中方形预览也能看见的位置。",
    "feed": "4:5 信息流在中央保留商品识别处，标题贴近主体的干净边缘，署名离开底边。",
    "story": "9:16 竖屏用环境延展上下边缘，商品识别处、标题和署名留在中段，避开顶部与底部界面遮挡。",
    "landscape": "16:9 横版把主体和字区横向错开，完整保留商品识别处与署名，用环境填充两翼。",
}


def framing(plan):
    output = plan.get("output") or {}
    ratio = output.get("ratio") or plan.get("ratio")
    guidance = FRAMING.get(ratio, "按交付尺寸重新分配主体与字区，四边保留安全距离。")
    return guidance + "同系列沿用原色、材质和光向。具体字位以商家指定为先；仅为已定稿的文字留位。"


def _reading_order(plan, copy):
    selected = (plan.get("design") or {}).get("readingOrder")
    if not selected and plan.get("original"):
        # An explicit style can skip automatic reflow, but still has a reading goal.
        brief = intent(plan["original"])
        if any(phrase in brief for phrase in ("商品优先", "照片优先", "先看商品", "先看照片")):
            return "product", "先看商品或照片中的主体，再读主标题。"
        if copy.get("offer") and any(phrase in brief for phrase in ("价格优先", "先看价格", "先读价格", "价格主视觉")):
            return "offer", "先读已确认的价格与适用条件，再看商品。"
        selected = poster_reading(plan, copy)
    if selected and selected.get("direction"):
        return selected.get("first"), selected["direction"]
    if copy.get("offer") and (plan.get("design") or {}).get("id") == "swiss":
        return "offer", "先读已确认的价格与适用条件，再看商品。"
    return "title", "先读主标题，再看支撑这句话的商品或场景细节。"


def reading_goal(plan, copy):
    return _reading_order(plan, copy)[1]


def brand_background(plan):
    """A palette alone does not authorize changing a photographic background."""
    color = (plan.get("brandKit") or {}).get("color") or ""
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color) and re.search(
        r"品牌(?:底色|背景色?)|品牌色(?:作为|用作|做|为|铺|打)(?:大面积)?(?:底|背景)|(?:背景|底色)(?:色)?(?:使用|采用|沿用|保留|用|为|是)?品牌色",
        intent(plan.get("original", "")),
    ):
        return color


def price_first(plan, copy):
    offer = copy.get("offer")
    return bool(offer and offer not in (copy.get("title") or "") and _reading_order(plan, copy)[0] == "offer")


def print_priorities(plan, copy):
    rules = []
    if price_first(plan, copy):
        rules.append("价格是最大、最醒目的字组，金额数字字高明显大于标题，单位紧随，适用条件紧贴金额。品名与标题退一级。")
    if color := brand_background(plan):
        rules.append(f"背景大面积底色严格用 sRGB {color}，文字周围保留连续的标准色面。背景只做同色明暗变化，环境反光不染底色，商品与肤色保持原色。")
    return "".join(rules)


def recognition(plan):
    detail = plan.get("markedDetail") or (plan.get("sourceReview") or {}).get("visualDetail") or {}
    return ("必须看清原图中的「" + detail["label"] + "」。" if detail.get("label")
            else "保留主体最能辨认的轮廓、动作及已有标识。")


def layout_guidance(plan):
    aesthetic = (plan.get("skillPlan") or {}).get("posterAesthetic") or {}
    return aesthetic.get("layout", "")


def layout_targets(plan, copy):
    """Use the same approved reading order and protected details for planning and review."""
    targets = recognition(plan)
    if copy is not None:
        targets += "预期阅读顺序：" + reading_goal(plan, copy)
        targets += print_priorities(plan, copy)
        if copy.get("offer") and copy.get("terms"):
            targets += "价格和适用条件同组，缩略图能一起读清。"
    if color := (plan.get("brandKit") or {}).get("color"):
        targets += f"保留指定品牌色 {color}，用色面积服从品牌要求。"
    if reason := ((plan.get("design") or {}).get("readingOrder") or {}).get("layoutReason"):
        targets += reason
    return targets


def review_brief(plan, copy):
    return (framing(plan) + layout_targets(plan, copy)
            + "观察手机缩略图，指出第一眼实际落在哪里、接着看到什么。"
              "若装饰抢走焦点、关键特征被裁或主标题难辨，指出具体位置和一项修法。"
            + layout_guidance(plan))
