"""Art direction shared by poster planning, raster generation and visual review."""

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


def reading_goal(plan, copy):
    selected = (plan.get("design") or {}).get("readingOrder")
    if not selected and plan.get("original"):
        # An explicit style can skip automatic reflow, but still has a reading goal.
        brief = intent(plan["original"])
        if any(phrase in brief for phrase in ("商品优先", "照片优先", "先看商品", "先看照片")):
            return "先看商品或照片中的主体，再读主标题。"
        if copy.get("offer") and any(phrase in brief for phrase in ("价格优先", "先看价格", "先读价格", "价格主视觉")):
            return "先读已确认的价格与适用条件，再看商品。"
        selected = poster_reading(plan, copy)
    if selected and selected.get("direction"):
        return selected["direction"]
    if copy.get("offer") and (plan.get("design") or {}).get("id") == "swiss":
        return "先读已确认的价格与适用条件，再看商品。"
    return "先读主标题，再看支撑这句话的商品或场景细节。"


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
