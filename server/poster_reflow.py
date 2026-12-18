"""Art direction shared by poster planning, raster generation and visual review."""

import json
import re
from pathlib import Path

from .art_direction import poster_reading
from .design import KEEP_SOURCE_LIGHT, requested_style
from .design_methods import intent

SCENE_FILE = Path(__file__).resolve().parents[1] / ".agents/skills/trupic-visual-layout/references/scene-type.json"
SCENE_TYPE = json.loads(SCENE_FILE.read_text(encoding="utf-8"))

FRAMING = {
    "square": "方版重新安排商品与字区。标题与署名收进方形内边距，给两者各留完整的一行或一组；只裁外围背景。",
    "portrait": "3:4 竖版让主体和标题沿纵向接力，署名收进底部安全边距。商品识别处与标题尽量落在居中方形预览也能看见的位置。",
    "feed": "4:5 信息流在中央保留商品识别处，标题贴近主体的干净边缘，署名离开底边。",
    "story": "9:16 竖屏用环境延展上下边缘，商品识别处、标题和署名留在中段，避开顶部与底部界面遮挡。",
    "landscape": "16:9 横版把主体和字区横向错开，完整保留商品识别处与署名，用环境填充两翼。",
}


def photo_space(plan):
    """Only override an automatic suggestion when the source gives a usable spatial cue."""
    photo = plan.get("photoFeatures") or {}
    if (not photo or not plan.get("autoBlueprint") or not layout_guidance(plan)
            or plan.get("visualSource") != "photograph" or plan.get("layoutOverride")
            or plan.get("revisionInstruction") or plan.get("posterRecipe") or plan.get("references")
            or (plan.get("design") or {}).get("selection", "auto") != "auto"):
        return ""
    brief = plan.get("original", "")
    if requested_style(brief) or re.search(
        r"(?:标题|文字|文案|字组|商品|主体).{0,5}(?:居中|靠[左右]|[左右]对齐|[横竖]排|[上下左右]方|[上下左右]角|顶部|底部)"
        r"|左图右文|左文右图|上图下文|上文下图|(?:不要|禁止|避免|不用).{0,5}(?:裁切|遮挡|色块|色面|分栏|错行)",
        brief,
    ):
        return ""
    # Fewer than one row's worth of calm tiles in the 8 × 8 source analysis.
    if photo.get("calmArea", 1) < 1 / 8:
        return "dense"
    side = photo.get("quietX") or photo.get("quietY")
    return side if side in ("left", "right", "top", "bottom") else ""


def photo_arrangement(plan):
    space = photo_space(plan)
    if not space:
        return ""
    if space == "dense":
        return "原片纹理密集，可用局部实色承字或从边缘留出干净纸面，勿遮挡商品。"
    side = {"left": "左", "right": "右", "top": "上", "bottom": "下"}[space]
    cue = f"{side}侧较空" if space in ("left", "right") else f"{side}方的平静背景可承字"
    return f"原片{cue}，仅供试排，字位服从实物和构图。"


def photo_constraint(plan, copy):
    """Keep a source lock or a price composition intact across planning and generation."""
    space = photo_space(plan)
    if not space:
        return ""
    brief = plan.get("original", "")
    if brand_background(plan):
        return "服从指定背景色，用字重和尺度塑造层级。"
    if (KEEP_SOURCE_LIGHT.search(brief)
            or re.search(r"(?:保留|保持|沿用|不改|不换|不要|禁止|只用|原有).{0,8}(?:原景|背景|场景|布景|原图|原片|光影)"
                         r"|(?:背景|场景|光影|原图|原片).{0,4}(?:不变|不动|不改)|只(?:加|改|排)字", brief)):
        return "锁定原景和光影，沿已有明暗分界用字距和尺度形成呼应。"
    if copy and not copy.get("visualIdea") and price_first(plan, copy):
        if space == "dense":
            return SCENE_TYPE["密纹促销"]
        return SCENE_TYPE["侧向促销" if space in ("left", "right") else "明暗促销"]
    return ""


def scene_direction(plan):
    """Offer the planner one idea based on visible evidence, also usable without a planner."""
    detail = plan.get("markedDetail") or (plan.get("sourceReview") or {}).get("visualDetail") or {}
    for feature in (detail.get("label"), plan.get("subject")):
        for pattern, key in ((r"流线|车顶|车身|车轮|轿跑", "流线"),
                             (r"折射|透光|水晶|玻璃|透明", "透光"),
                             (r"头梁|耳罩|提手|圆环|拱形|弧形|圆弧", "环抱"),
                             (r"针织|编织|织物|褶皱|纤维|布纹", "织理"),
                             (r"腾空|飞溅|拉丝动作|奔跑|跳跃", "动作")):
            if re.search(pattern, feature or ""):
                return SCENE_TYPE[key]
    return SCENE_TYPE["轮廓"]


def framing(plan):
    output = plan.get("output") or {}
    ratio = output.get("ratio") or plan.get("ratio")
    guidance = FRAMING.get(ratio, "按交付尺寸重新分配主体与字区，四边保留安全距离。")
    if ratio == "portrait" and photo_space(plan):
        guidance = "3:4 竖版保留商品识别区与文字安全边距，让字形与主体或光影相接。"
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
    targets += photo_arrangement(plan)
    if color := (plan.get("brandKit") or {}).get("color"):
        targets += f"保留指定品牌色 {color}，用色面积服从品牌要求。"
    if reason := ((plan.get("design") or {}).get("readingOrder") or {}).get("layoutReason"):
        targets += reason
    return targets


def review_brief(plan, copy):
    return (framing(plan) + layout_targets(plan, copy)
            + "先指明值得保留的图文关系和光影，建议字位不是验收条件。观察手机缩略图，指出第一眼实际落在哪里、接着看到什么。"
              "若装饰抢走焦点、关键特征被裁或主标题难辨，指出具体位置和一项修法。"
            + layout_guidance(plan))
