"""Built-in gallery examples and the visual directions used to produce a new poster."""

import re

from .creative import CASES
from .design import GALLERY, STYLES, industry_examples, visual_requests
from .skill_library import VISUAL_CRAFT_METHODS


def gallery_recipes():
    recipes = {}

    def add(key, group, name, category, image, style, prompt, **settings):
        photo = GALLERY["photos"][key]
        photo_prompt = photo["prompt"] if style == "ipscene" else GALLERY["direction"] + "\n" + photo["prompt"]
        craft = VISUAL_CRAFT_METHODS[photo.get("craft", "poster_style_explore")]
        sample_prompt = (GALLERY["posterDirection"] + "\n文案意图（仅作为指导）：" + photo["copyDirection"] +
                         "\n美术指导：" + photo["layout"] + "\n" + craft["visual"] +
                         "\n逐字排印以下两行定稿。第一行作主标题，收尾呼应商品细节，放在第二阅读位置。保留标点，无额外文字或水印。\n"
                         + photo["title"] + "\n" + photo["closing"])
        first = ("上传品牌角色原图，填写这次的场景和动作。" if style == "ipscene"
                 else "换成本店的商品和需求，可上传商品实拍图。")
        recipes[key] = dict(id=key, group=group, name=name, category=category, image=image + "?v=5",
                            brief=photo["brief"], style=style, prompt=prompt, layout=photo["layout"],
                            photoPrompt=photo_prompt, samplePrompt=sample_prompt, sampleTitle=photo["title"],
                            sampleClosing=photo["closing"], copyDirection=photo["copyDirection"], craftMethod=craft["id"], transfer=photo["transfer"],
                            titleInk=photo["titleInk"], titleFace=photo["titleFace"],
                            steps=[first, "可沿用样张标题，在需求里写主标题用「你的标题」，或让助理写稿。选定文案后确认积分。",
                                   "按报价中的制作方式生成整张海报，核对文字、商品和画幅后保存 PNG。"],
                            **settings)

    for sample in industry_examples():
        key = sample["id"]
        palette = "、".join(sample["colors"])
        add(f"industry-{key}", "行业海报", sample["title"], sample["name"],
            f"/designs/industry-{key}.webp", sample["style"],
            f'{sample["shot"]}{sample["focus"]}参考色为{palette}，字体采用{sample["type"]}。',
            artSector=key)

    for key, style in STYLES.items():
        add(f"style-{key}", "海报版式", style["name"], "海报版式", f"/designs/{key}.webp", key,
            f'{style["scene"]}{style["intent"]}字体采用{style["type"]}。')

    case_styles = {"matcha": "product", "pool": "editorial", "citrus": "product", "bakery": "editorial"}
    for case in CASES:
        key = case["id"]
        add(f"case-{key}", "创意案例", case["title"], case["industry"], f"/visuals/{key}.webp",
            case_styles[key], case["lesson"] + GALLERY["photos"]["case-" + key]["layout"],
            reference=key, method=case["method"])
    return recipes


RECIPES = gallery_recipes()


def selected_recipe(key):
    if key is None or key == "":
        return None
    if not isinstance(key, str) or key not in RECIPES:
        raise ValueError("找不到这张海报样张，请重新选择。")
    return RECIPES[key]


def matches_subject(recipe, text):
    return re.search(GALLERY["photos"][recipe["id"]]["match"], visual_requests(text), re.I) is not None


def apply_recipe(plan, recipe, asset, promoted):
    plan["posterRecipe"] = {k: recipe[k] for k in ("id", "name", "prompt", "style", "artSector", "titleInk", "titleFace", "craftMethod") if k in recipe}
    photo = GALLERY["photos"][recipe["id"]]
    subject = promoted or plan["original"]
    if asset:
        plan["scenePhoto"] = ""
    if matches_subject(recipe, subject):
        plan["posterRecipe"]["sampleClosing"] = recipe["sampleClosing"]
        plan["posterRecipe"]["layout"] = recipe["layout"]
        plan["posterRecipe"]["copyDirection"] = recipe["copyDirection"]
        if plan["original"] == recipe["brief"]:
            plan["posterRecipe"]["sampleTitle"] = recipe["sampleTitle"]
        if not asset and recipe["style"] != "ipscene":
            plan["scenePhoto"] = "gallery/" + recipe["id"]
            plan["posterRecipe"]["photoPrompt"] = recipe["photoPrompt"]
            plan["posterRecipe"]["photoDirection"] = photo["prompt"]
    else:
        plan["posterRecipe"]["prompt"] = recipe["transfer"]
        alternate = next((r for r in RECIPES.values() if r["style"] != "ipscene" and matches_subject(r, subject)), None)
        if alternate:
            plan["posterRecipe"]["sampleClosing"] = alternate["sampleClosing"]
        if not asset:
            plan["scenePhoto"] = "gallery/" + alternate["id"] if alternate else ""
