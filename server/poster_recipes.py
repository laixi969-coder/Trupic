"""Built-in gallery examples and the visual directions used to produce a new poster."""

import re

from .creative import CASES
from .design import GALLERY, STYLES, industry_examples, visual_requests
from .skill_library import VISUAL_CRAFT_METHODS
from .poster_faces import FACES, OPTIONS, requested_face, type_guidance


def gallery_recipes():
    from .title_art import prompt as art_prompt
    from .gallery_layout import split_heading
    recipes = {}

    def add(key, group, name, category, image, style, prompt, **settings):
        photo = GALLERY["photos"][key]
        photo_prompt = photo["prompt"] if style == "ipscene" else GALLERY["direction"] + "\n" + photo["prompt"]
        craft = VISUAL_CRAFT_METHODS[photo.get("craft", "poster_style_explore")]
        sample_prompt = (GALLERY["posterDirection"] + "\n文案意图（仅作为指导）：" + photo["copyDirection"] +
                         "\n美术指导：" + photo["layout"] + "\n" + type_guidance(photo["titleFace"]) + "\n" + craft["visual"] +
                         "\n逐字排印两项定稿。第一项作主标题，第二项按画面里的视觉落点收尾。保留标点，无额外文字或水印。\n"
                         + photo["title"] + "\n" + photo["closing"])
        title_prompt = art_prompt(split_heading(photo["title"], photo["typesetting"]["title"]), photo["titleFace"],
                                  (photo.get("surface") or {}).get("relation") or photo["layout"])
        first = ("上传品牌角色原图，填写这次的场景和动作。" if style == "ipscene"
                 else "换成本店的商品和需求，可上传商品实拍图。")
        recipes[key] = dict(id=key, group=group, name=name, category=category, image=image + ("?v=7" if key == "style-product" else "?v=6"),
                            brief=photo["brief"], style=style, prompt=prompt, layout=photo["layout"],
                            photoPrompt=photo_prompt, samplePrompt=sample_prompt, sampleTitle=photo["title"],
                            sampleClosing=photo["closing"], copyDirection=photo["copyDirection"], craftMethod=craft["id"], transfer=photo["transfer"],
                            titleInk=photo["titleInk"], titleFace=photo["titleFace"], typesetting=photo["typesetting"],
                            surface=photo.get("surface"), artTitleAvailable=style != "ipscene", artTitlePrompt=title_prompt,
                            fontName=FACES[photo["titleFace"]][0], typeGuide=type_guidance(photo["titleFace"]), fontOptions=OPTIONS,
                            steps=[first, "可沿用样张标题，在需求里写主标题用「你的标题」，或让助理写稿。选定文案后确认积分。",
                                   "按报价中的制作方式生成整张海报，核对文字、商品和画幅后保存 PNG。"],
                            **settings)

    for sample in industry_examples():
        key = sample["id"]
        palette = "、".join(sample["colors"])
        add(f"industry-{key}", "行业海报", sample["title"], sample["name"],
            f"/designs/industry-{key}.webp", sample["style"],
            f'{sample["shot"]}{sample["focus"]}参考色为{palette}。',
            artSector=key)

    for key, style in STYLES.items():
        add(f"style-{key}", "海报版式", style["name"], "海报版式", f"/designs/{key}.webp", key,
            style["scene"])

    case_styles = {"matcha": "product", "pool": "editorial", "citrus": "product", "bakery": "editorial"}
    for case in CASES:
        key = case["id"]
        add(f"case-{key}", "创意案例", case["title"], case["industry"], f"/visuals/{key}.webp",
            case_styles[key], case["lesson"],
            reference=key, method=case["method"])
    return recipes


RECIPES = gallery_recipes()

TITLE_POSITIONS = (
    (r"(?:标题|大字).{0,7}(?:放在|放到|排在|移到|改到|放|排|移)?(?:图下|照片下方|画面底部|底部|下栏)", "top",
     "让照片在上方完整出现，标题和行动句落在照片下方的纸栏。"),
    (r"(?:标题|大字).{0,7}(?:放在|放到|排在|移到|改到|放|排|移)?(?:图上方|照片上方|画面顶部|上栏)", "bottom",
     "将标题放入照片上方的通栏，支持文字落在照片下缘。"),
    (r"(?:标题|大字).{0,6}(?:靠右|居右|右侧|图右)", "left", "照片居左，标题与行动句在右侧独立成组。"),
    (r"(?:标题|大字).{0,6}(?:靠左|居左|左侧|图左)", "right", "照片居右，标题与行动句在左侧独立成组。"),
)


def selected_recipe(key):
    if key is None or key == "":
        return None
    if not isinstance(key, str) or key not in RECIPES:
        raise ValueError("找不到这张海报样张，请重新选择。")
    return RECIPES[key]


def matches_subject(recipe, text):
    return re.search(GALLERY["photos"][recipe["id"]]["match"], visual_requests(text), re.I) is not None


def apply_recipe(plan, recipe, asset, promoted):
    plan["posterRecipe"] = {k: recipe[k] for k in ("id", "name", "prompt", "style", "artSector", "titleInk", "titleFace", "typesetting", "craftMethod") if k in recipe}
    photo = GALLERY["photos"][recipe["id"]]
    subject = promoted or plan["original"]
    if asset:
        plan["scenePhoto"] = ""
    if matches_subject(recipe, subject):
        plan["posterRecipe"]["sampleClosing"] = recipe["sampleClosing"]
        plan["posterRecipe"]["layout"] = recipe["layout"]
        plan["posterRecipe"]["copyDirection"] = recipe["copyDirection"]
        original_brief = recipe["brief"].rstrip("。")
        remainder = plan["original"].removeprefix(original_brief).strip(" 。；，")
        changes = [part.strip() for part in re.split("[，。；]", remainder) if part.strip()]
        type_only = plan["original"].startswith(original_brief) and all(
            requested_face(part) or any(re.search(pattern, part) for pattern, _, _ in TITLE_POSITIONS)
            for part in changes)
        if plan["original"] == recipe["brief"] or type_only or re.search(r"沿用样张(?:定稿|标题|文案)", plan["original"]):
            plan["posterRecipe"]["sampleTitle"] = recipe["sampleTitle"]
        if not asset and recipe["style"] != "ipscene":
            if photo.get("surface"):
                plan["posterRecipe"]["surface"] = photo["surface"]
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
    directions = visual_requests(plan["original"])
    for pattern, mount, instruction in TITLE_POSITIONS:
        if re.search(pattern, directions):
            plan["posterRecipe"]["typePosition"] = mount
            plan["posterRecipe"]["layout"] = instruction
            break
