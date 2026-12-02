"""Display faces shipped with TruPic. Body copy and commercial details have their own roles."""

import re

# The IDs are persisted with quotes. Keep older IDs readable when extending the library.
FACES = {
    "book-song": ("思源宋体", "SourceHanSerifCN-SemiBold.otf", "横细竖实，三角收笔，中宫紧凑", 0.025),
    "fine-song": ("站酷小薇体", "ZCOOLXiaoWei-Regular.ttf", "细长笔画、尖细收笔，字与字之间留一点光", 0.08),
    "grotesk": ("思源黑体", "SourceHanSansCN-Medium.otf", "端正方整的中黑笔画，字面紧贴一条基线", 0),
    "oblique": ("得意黑", "SmileySans-Oblique.otf", "字身窄、笔画向右前倾，短行紧凑有冲力", -0.014),
    "rounded": (
        "站酷庆科黄油体",
        "ZCOOLQingKeHuangYou-Regular.ttf",
        "窄长字身、圆角转折，笔画温和而连贯",
        0.035,
    ),
    "hand": ("站酷快乐体", "ZCOOLKuaiLe-Regular.ttf", "手绘笔形带轻微起伏，收笔圆钝，短句像当面说话", 0.024),
}


def requested_face(brief):
    for clause in reversed(re.split(r"[，,。；;！？\n]", brief)):
        if (
            re.search("不要|避免|别用|不用|不使用|禁止", clause)
            or re.search("正文|价格|条件|收尾", clause)
            and "标题" not in clause
        ):
            continue
        for key, (name, *_) in FACES.items():
            if name in clause:
                return key
        for alias, key in (
            ("细宋|秀丽宋", "fine-song"),
            ("窄斜黑|前倾黑体", "oblique"),
            ("圆体|圆角黑体", "rounded"),
            ("手绘字|手写体", "hand"),
            ("宋体", "book-song"),
            ("中黑体|无衬线", "grotesk"),
        ):
            if re.search(alias, clause) and re.search("标题|用|改成|换成", clause):
                return key
    return None


def choose_face(plan, style, sector):
    recipe = plan.get("posterRecipe") or {}
    chosen = plan.get("titleTypeface") or requested_face(plan.get("original", ""))
    if chosen in FACES:
        return chosen
    if recipe.get("titleFace") in FACES:
        return recipe["titleFace"]
    if style in ("ipscene", "riso"):
        return "hand"
    if sector in ("auto", "commerce") or style == "screenprint":
        return "oblique"
    if sector == "beauty" or style == "quiet-light":
        return "fine-song"
    if sector in ("clean", "tea"):
        return "rounded"
    if style == "editorial" or sector == "home":
        return "book-song"
    return "grotesk"


def type_guidance(face):
    name, _, strokes, _ = FACES[face]
    return f"标题以{name}的字形排印，{strokes}。正文和行动句用清楚的中黑体，金额与单位排在一起。"


OPTIONS = [{"id": key, "name": face[0], "guide": type_guidance(key)} for key, face in FACES.items()]
