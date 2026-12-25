"""Interpret the brief once and compile the approved direction for each production stage."""

import re
from . import haibao, model, poster_blueprint, poster_reflow, reference_style, visual_vocabulary, wenan
from .campaign import LOCKED, copy_route, offer_and_terms, separate_offer
from .creative import METHODS, promotion_terms
from .art_direction import PRODUCT_LIGHTS, direct, first_draft_treatment, poster_reading
from .design import choose_style, requested_style
from .skill_library import attach as attach_skills
from .poster_faces import FACES, paired_lead, requested_face, type_guidance

PACE = {
    "steady": "自然推进",
    "quiet": "轻缓推进，留出观察时间",
    "brisk": "快速推近，用尺度变化强调细节",
}
TREATMENTS = {
    "riso": "按商家指定画幅，选择纸色和一到两种墨色，以实拍特征形成网点或负形，留出安静的阅读空间。",
    "ipscene": "以确认的角色图作身份依据，让真实姿态与场景里的一个动作相接，保留轮廓、配件和原色。",
    "product": "让一件商品占据主画面，用光线分开主体和背景。",
    "editorial": "扩大连续留白，减少道具，让材质与字形产生对照。",
    "swiss": "先读活动利益与条件，再读品名，数字与包装分开落位。",
    "screenprint": "用有限色和物件轮廓组织前后景，保留真实商品颜色。",
    "food-motion": "用真实食材的形状或原片动作组织取景，价格与条件在同一阅读区。",
    "quiet-light": "让侧光落在实物附近，连续留白承接主标题及小字。",
    "photo-grid": "保持完整原片，以取景边和文字基线建立阅读顺序。",
}


def apply_poster_layout(plan, copy):
    """Resolve the first draft against its actual copy before rendering or preview."""
    if plan.get("photoDirection") or plan.get("artTitleModel") or plan.get("posterStudy") or (plan.get("posterOutput") == "model" and haibao.selected(plan)):
        return
    decision = poster_reading(plan, copy)
    if not decision:
        return
    design = plan["design"]
    style, mode, reason = first_draft_treatment(
        plan, decision, transaction_copy=bool(copy.get("offer") or copy.get("terms")), motif=copy.get("motif")
    )
    decision = {**decision, "layoutReason": reason}
    if design["id"] == style and design.get("readingOrder") == decision and design.get("photoLayout") == mode:
        return
    plan["design"] = {**choose_style(plan, style), "selection": design["selection"], "readingOrder": decision}
    if mode:
        plan["design"]["photoLayout"] = mode
    reading = plan["promptBrief"]["reading"]
    reading["style"] = style
    art = direct(plan, style, reading["product"], reading["focus"])
    prompts = plan["promptBrief"]["prompts"]
    old = plan["posterArt"]
    # Preserve factual and merchant constraints following the former art direction.
    prompts["image"] = art["concept"] + prompts["image"].removeprefix(old["concept"])
    if old.get("modelConcept"):
        art["modelConcept"] = old["modelConcept"]
    plan["posterArt"] = art


RATIO_NAMES = {"landscape": "16:9 横版", "story": "9:16 竖屏", "square": "1:1 方形",
               "portrait": "3:4 竖版", "feed": "4:5 信息流"}


COMMERCIAL_VIDEO_AESTHETIC = (
    "商业广告级短片审美：全片统一电影感色温与自然定向光，近景使用浅景深突出商品质感与真实动态细节，"
    "运镜克制流畅（缓推/横移/定镜），字幕简洁高对比且避开平台遮挡区；严禁廉价花字、闪烁特效与重复镜头凑时长。"
)

_DISTRESSED_OPT_IN_RE = re.compile(r"做旧|斑驳|废墟|工业锈|锈迹|磨损|沧桑|破损|脏旧|战损")

CLEAN_SCENE_DEFAULT = (
    "环境与人物整洁底线：门店、桌面、器皿、商品与背景必须整洁明亮、干净卫生、有品质感；"
    "人物衣着清爽体面、平整干净；严禁出现破损破洞衣物、脏旧斑驳墙面、油腻杂乱桌面或揉皱废纸团。"
)

CLEAN_LAYOUT_RULE = (
    "版式纯净与避让红线：采用满版出血摄影或连续材质底面，严禁套白边、灰框截图感或 PPT 卡片框；"
    "严禁擅自添加仿篆刻印章、小红点/茶杯/冰豆浆等未指定的促销小图标贴纸、角标徽章或自编口号；"
    "主标题优先 1–2 行自然语义断行，不要拆成碎裂阶梯多行；所有文字区块与商品主体轮廓至少留出明显安全间距，严禁压边。"
)


def dedupe_poster_deck(copy):
    """Strip clauses from body that already appear verbatim in offer/terms/cta so posters don't double-print deals."""
    if copy.get("engine") == "商家定稿" or copy.get("posterDeck"):
        return copy.get("posterDeck", copy.get("body")) or ""
    body = (copy.get("body") or "").strip()
    if not body:
        return ""
    dup_parts = []
    for key in ("offer", "terms", "cta"):
        raw = (copy.get(key) or "").strip()
        if not raw:
            continue
        for piece in re.split(r"[，,。；;\n]+", raw):
            p = piece.strip()
            if len(p) >= 2:
                dup_parts.append(p)
    if not dup_parts:
        return body
    clauses = [c.strip() for c in re.split(r"([，,。；;\n]+)", body)]
    kept = []
    i = 0
    while i < len(clauses):
        text = clauses[i]
        sep = clauses[i + 1] if i + 1 < len(clauses) else ""
        i += 2
        if not text:
            continue
        normalized = re.sub(r"\s+", "", text)
        # Drop clause if it is entirely covered by an existing offer/terms/cta phrase
        # (including short prefixes like "切件32元" when offer is "32元").
        is_dup = any(
            normalized == re.sub(r"\s+", "", d)
            or (re.search(r"\d", d) and d in normalized and len(normalized) <= len(d) + 3)
            for d in dup_parts
        )
        if not is_dup:
            kept.append((text, sep))
    if not kept:
        return body
    joined = "".join(t + s for t, s in kept).strip("，,；;\n ")
    return joined or body


def poster_words(plan, copy):
    brief = plan.get("original", "")
    brand = plan["profile"].get("name")
    if (wenan.only_headline(plan) and not re.search(r"品牌名[和与]|保留品牌名|品牌署名", brief)
            or re.search(r"(?:不加|不要|不用|无需)(?:印|写|加)?(?:品牌名|品牌署名)", brief)):
        brand = None
    body = dedupe_poster_deck(copy)
    # Build separate_offer against the deduped body so price/terms still appear ONCE in the list.
    deduped = dict(copy, posterDeck=body) if body != (copy.get("posterDeck", copy.get("body")) or "") else copy
    words = [brand, copy.get("title"), *body.splitlines(), *separate_offer(deduped), copy.get("cta")]
    if copy.get("englishAccent") and wenan.allows_english_accent(plan):
        words.append(copy["englishAccent"])
    return list(dict.fromkeys(filter(None, words)))


def full_poster_prompt(plan, copy):
    """Hand off the approved concept and literal final copy to a reference-image model."""
    art = plan.get("posterArt", {})
    output = plan["output"]
    reading = plan.get("promptBrief", {}).get("reading", {})
    ratio = RATIO_NAMES.get(output.get("ratio") or plan.get("ratio"), "")
    subject = reading.get("product") or plan["subject"]
    methods = [m["guide"] for m in (plan.get("skillPlan") or {}).get("designMethods", [])]
    if plan.get("artTitleModel"):
        from .gallery_layout import split_heading
        from .title_art import prompt as art_prompt
        recipe = plan["posterRecipe"]
        surface = (plan.get("sourceReview") or {}).get("surface") or recipe.get("surface") or {}
        parts = split_heading(copy["title"], recipe["typesetting"]["title"])
        face = (plan.get("design") or {}).get("titleFace") or recipe["titleFace"]
        design = art_prompt(parts, face, surface.get("relation") or recipe.get("layout", ""), paired_lead(plan, face))
        return "\n".join([design, *methods]) + "\n" + poster_reflow.framing(plan) + "\n合成阶段按实物、留白和所选画幅定位。以真实字体排印其余定稿：\n" + "\n".join(w for w in poster_words(plan, copy) if w != copy["title"])
    brief = [f"为「{subject}」设计一张完整的中文广告海报，{ratio}，目标尺寸 {output['width']} × {output['height']}。"]
    brief.extend(methods)
    priorities = poster_reflow.print_priorities(plan, copy)
    from .poster_recipes import selected_layout
    if layout := selected_layout(plan):
        brief.extend((
            layout.get("layout") or layout.get("prompt") or "",
            "按所选版式安排标题字重、相对字号、照片与留白的占比、分区和强调色。"
            "商品的外形、材质、原色、包装与可辨标识依据本次商品图。"
            "缩放或裁切照片时保留商品的辨识特征。按本次字数安排文案区域。",
            "商家要求：" + plan["original"],
            plan.get("revisionInstruction") or "",
            reference_style.direction(style) if (style := reference_style.from_plan(plan)) else "",
        ))
        if color := (plan.get("brandKit") or {}).get("color"):
            brief.append("商家品牌色：" + color)
        if copy.get("offer") and copy.get("terms"):
            brief.append("价格紧邻适用条件，在手机上能一起读清。")
        if idea := copy.get("visualIdea"):
            brief.append("取景与用光可参考本次选稿，图文分区仍沿用样张：" + idea)
        if emphasis := copy.get("emphasis"):
            brief.append("在标题中强调「" + emphasis + "」。")
        if not copy.get("cta"):
            brief.append("未提供行动句的区域克制留白。")
        if face := plan.get("titleTypeface"):
            brief.append(type_guidance(face, None))
        if brand := plan.get("brandType"):
            brief.append("指定品牌字体：" + brand["name"])
        if priorities:
            brief.append(priorities)
        brief.append("顾客可见的文字仅用以下定稿，每项只排一次。样张中的原商品、价格、品牌、英文与宣传语不要带入。\n"
                     + "\n".join("「" + word + "」" for word in poster_words(plan, copy)))
        return "\n".join(filter(None, brief))
    blueprint = poster_blueprint.ensure_blueprint(plan, copy=copy)
    sector = plan.get("sector") or (plan.get("design") or {}).get("sector") or "general"
    archetype = wenan.poster_archetype(plan)
    skill_plan = plan.get("skillPlan") or {}
    study = skill_plan.get("study", {})
    guide = haibao.direction(plan)
    method = (skill_plan.get("commercialVisuals") or {}).get("visual") or study.get("direction")
    idea = copy.get("visualIdea")
    if method and (not guide or study) and method not in (idea or ""):
        brief.append(method)
    if blueprint:
        palette = "" if poster_reflow.brand_background(plan) else visual_vocabulary.color_division(
            plan.get("original"), sector, (plan.get("brandKit") or {}).get("color") or "")
    if blueprint and plan.get("visualSource") in ("photograph", "cutout"):
        arrangement = poster_reflow.photo_arrangement(plan)
        constraint = poster_reflow.photo_constraint(plan, copy)
        optical = "" if arrangement else visual_vocabulary.optical_material_evidence(plan.get("original"), subject, sector)
        structural = None if (arrangement or constraint) else (
            art.get("structuralMethod")
            or visual_vocabulary.structural_method(plan.get("original"), sector, archetype["id"], plan.get("photoFeatures"))
        )
        brief.extend((
            poster_reflow.framing(plan),
            poster_reflow.recognition(plan),
            constraint,
            arrangement or f"参考商业版式骨架（{blueprint['name']}）：{blueprint['structure']}",
            "以参考原图为准，保留商品的真实外形、材质、原色、包装与原有标识；按目标版式重新取景裁切并统一光影与色温，严禁把原图硬贴成廉价相册或 PPT 卡片。",
            "" if arrangement else visual_vocabulary.mood_evidence(plan.get("original"), sector, archetype["id"]),
            optical,
            structural["directive"] if structural else "",
            "商品保持原色，背景和字色按构图形成明暗反差。" if arrangement else palette,
            "商家要求：" + plan["original"],
            plan.get("revisionInstruction") or "",
            reference_style.direction(style) if (style := reference_style.from_plan(plan)) else "",
        ))
        if not arrangement and not _DISTRESSED_OPT_IN_RE.search(plan.get("original") or ""):
            brief.append("桌面、器皿与背景整洁明亮，无杂物或脏旧痕迹。")
        if copy.get("offer") and copy.get("terms"):
            brief.append("价格紧邻适用条件，在手机上能一起读清。")
        composition = art.get("modelConcept")
        if arrangement and not (constraint or composition or idea):
            composition = poster_reflow.scene_direction(plan)
        if idea:
            brief.append("取景与光影细节参考：" + idea)
        else:
            composition = composition or reading.get("visual") or reading.get("focus")
        if composition and composition not in (idea or "") and (not idea or poster_reflow.layout_guidance(plan)):
            brief.append("画面导演指令：" + composition)
        if emphasis := (copy.get("emphasis") or "").strip():
            brief.append(f"排版视觉重音：主标题中重点放大或用对比色强调「{emphasis}」，形成鲜明的字号与字重反差。")
        words = poster_words(plan, copy)
        if (accent := (copy.get("englishAccent") or "").strip()) and accent in words:
            brief.append("英文品名仅作一次小号眉标，勿在其他字组重复。")
        if not (copy.get("cta") or "").strip() and archetype["id"] == "brand_kv":
            brief.append("未提供行动句或卖点的区域克制留白，不编造底部按钮或多余装饰字。")
        craft = (plan.get("skillPlan") or {}).get("visualCraft") or {}
        if craft.get("id") == "poster_style_explore":
            brief.append("遵循本次阅读顺序，主标题清晰，减少多余装饰。严禁把文字画成网页按钮、胶囊或假标签，不编造未提供的行动语。")
        elif craft.get("id") == "canvas_design_art":
            brief.append("先确立统一的视觉理念（空间、色彩、肌理与比例），以 90% 视觉表达承载 10% 精炼文字，克制留白、杜绝堆砌。")
        elif craft.get("id") == "yingzao_photo_redesign":
            brief.append("保护原片建筑、匾额或门店的真实轮廓与身份特征，打破主体与标题双居中，让展示字形与建筑轮廓产生遮挡或共边互动；地点文字仅限已核实信息。")
        elif craft.get("id") == "guizang_social_card":
            brief.append("真实截图按原比例装框且文字清晰可读；大字轻字重、左对齐细线网格与单强调色，3:4 画面饱满无空心留白带。")
        if face := plan.get("titleTypeface"):
            brief.append(type_guidance(face, None))
        if brand := plan.get("brandType"):
            brief.append("指定品牌字体：" + brand["name"])
        brief.append("本次阅读顺序：" + poster_reflow.reading_goal(plan, copy) + priorities)
        if constraints := plan.get("promptBrief", {}).get("visualConstraints"):
            brief.append("商家要求为「" + "」「".join(constraints) + "」。")
        if arrangement:
            brief.append("按商家限制和指定字体执行，注意字形的表现力。没有定稿的眉标、外文、系列号和署名都省略。")
        if words:
            brief.append("仅在画面中印下列定稿，各写一次。保留标点，不印外框引号，不另造列表之外的标语、英文、图注、尺寸或角标。逐字保留：\n"
                         + "\n".join("「" + word + "」" for word in words))
        return "\n".join(filter(None, brief))
    brief.extend((poster_reflow.framing(plan), poster_reflow.recognition(plan)))
    if blueprint:
        brief.append(f"商业版式骨架（{blueprint['name']}）：{blueprint['structure']}")
        brief.append(visual_vocabulary.mood_evidence(plan.get("original"), sector, archetype["id"]))
        if optical := visual_vocabulary.optical_material_evidence(plan.get("original"), subject, sector):
            brief.append(optical)
        brief.append(palette)
    if plan.get("visualSource") in ("cutout", "photograph"):
        brief.append("以参考原图为准，逐处保留这款商品的轮廓、原色、部件与实物标识，光影沿原有表面延展。")
    else:
        brief.append("依照简报创作概念画面，品牌及商品信息以已确认资料为准。")
    if recipe := plan.get("posterRecipe"):
        brief.append(recipe["prompt"])
        if recipe.get("layout"):
            brief.append("版式参考：" + recipe["layout"])
        if recipe.get("photoDirection"):
            brief.append("画面方向：" + recipe["photoDirection"])
    if study_mode := plan.get("posterStudy"):
        from .visual_studies import DIRECTIONS
        brief.append(DIRECTIONS[study_mode])
    face = plan.get("design", {}).get("titleFace")
    if face in FACES:
        brief.append(type_guidance(face, paired_lead(plan, face)))
    if plan.get("brandType"):
        brief.append("商家指定的品牌字体为「" + plan["brandType"]["name"] + "」。标题字形以此为准。")
    if plan.get("posterOutput") == "model" and not haibao.selected(plan):
        brief.append("请在输出图像中直接排印定稿汉字。主标题、正文、价格和条件都由你完成排版，成图即供商家发布。")
    archetype = wenan.poster_archetype(plan)
    if plan.get("posterOutput") == "layered" and plan.get("posterRecipe"):
        brief.append("按所选版式保留实拍主体和已确认文字，主图不得重绘。")
    elif plan.get("posterStudy") != "pixel-paper":
        brief.append(
            f"商业海报审美标准（{archetype['label']}）：{archetype['visualGuide']}"
            "采用满版出血商业摄影或真实材质场景，让商品与环境光影、投影、色温自然融合；"
            "严禁把商品照片原样贴在纯色背景矩形框里做成 PPT 或相册卡片。"
        )
    if not _DISTRESSED_OPT_IN_RE.search(plan.get("original") or ""):
        brief.append(CLEAN_SCENE_DEFAULT)
    brief.append(CLEAN_LAYOUT_RULE)
    if emphasis := (copy.get("emphasis") or "").strip():
        if len(emphasis) <= 5 and len((copy.get("title") or "").replace("\n", "")) <= 14:
            brief.append(f"排版视觉重音：主标题中可克制强调「{emphasis}」，但不得把一句话拆成零碎多行。")
    words = poster_words(plan, copy)
    if (accent := (copy.get("englishAccent") or "").strip()) and accent in words:
        brief.append("英文品名仅作一次小号眉标，勿在其他字组重复。")
    if not (copy.get("cta") or "").strip() and archetype["id"] == "brand_kv":
        brief.append("克制留白：仅排印已定稿文字，不编造底部行动语、按钮或多余装饰字。")
    if surface := (plan.get("sourceReview") or {}).get("surface"):
        brief.append(f"本次实拍的图文关系：{surface['relation']}。分别依据原图归一化位置 {surface['first']} 和 {surface['second']} 安排两段标题，避开实物标识。")
    detail = plan.get("markedDetail") or (plan.get("sourceReview") or {}).get("visualDetail") or {}
    if label := detail.get("label"):
        brief.append("原图取景重点为「" + label + "」。")
    craft = skill_plan.get("visualCraft") or {}
    if aesthetic := skill_plan.get("posterAesthetic"):
        brief.append(aesthetic["image"])
    if guide:
        brief.extend(haibao.selected(plan).get("additional", []))
        brief.append("商家的创作需求（仅指导画面）：" + plan["original"])
        if change := plan.get("revisionInstruction"):
            brief.append("本轮修改优先：" + change)
        brief.append(guide)
        brief.append("由图像模型在成图中直接排印以下定稿文字。")
    composition = art.get("modelConcept") or reading.get("visual") or reading.get("focus")
    idea_cue = f"取景与光影参考（仅指导画面构图与布光，不要据此在画面中新增定稿列表之外的价签、时间或标牌文字）：{idea}" if idea else None
    brief.extend(dict.fromkeys(filter(None, (idea_cue, composition if guide or not idea else None))))
    if craft_visual := craft.get("visual"):
        if craft_visual not in (idea or "") and craft_visual not in (method or ""):
            brief.append(f"视觉质感标准（{craft.get('label', '')}）：{craft_visual}")
    if craft.get("id") == "poster_style_explore":
        brief.append("遵循本次阅读顺序，主标题清晰，减少多余装饰。严禁把文字画成网页按钮、胶囊或假标签，不编造未提供的行动语。")
    elif craft.get("id") == "canvas_design_art":
        brief.append("先确立统一的视觉理念（空间、色彩、肌理与比例），以 90% 视觉表达承载 10% 精炼文字，克制留白、杜绝堆砌。")
    elif craft.get("id") == "yingzao_photo_redesign":
        brief.append("保护原片建筑、匾额或门店的真实轮廓与身份特征，打破主体与标题双居中，让展示字形与建筑轮廓产生遮挡或共边互动；地点文字仅限已核实信息。")
    elif craft.get("id") == "guizang_social_card":
        brief.append("真实截图按原比例装框且文字清晰可读；大字轻字重、左对齐细线网格与单强调色，3:4 画面饱满无空心留白带。")
    elif craft.get("id") == "epic_infographics":
        brief.append("按真实数值诚实绘制图表比例，直接标注数值并注明来源；禁止圆角卡片网格、默认蓝和 Emoji 图标。")
    elif craft.get("id") == "baoyu_xhs_cards":
        brief.append("单页只讲一个核心重点，字形清晰高对比，极简留白且同组保持统一色板与字号层级。")
    if not guide and (light := PRODUCT_LIGHTS.get(art.get("productLight"))) and study.get("light") != art["productLight"]:
        brief.append(light)
    design = plan.get("design") or {}
    if plan.get("layoutOverride") or design.get("selection", "auto") != "auto" or requested_style(plan["original"]):
        brief.append("采用商家指定的" + design.get("name", design.get("id", "摄影")) + "版式。")
    if color := (plan.get("brandKit") or {}).get("color"):
        brief.append("品牌色为 " + color + "。")
    if style := reference_style.from_plan(plan):
        brief.append(reference_style.direction(style))
    if copy.get("offer") and copy.get("terms"):
        brief.append("价格与适用条件相邻，在手机上能一起读清。")
    if guide and (copy.get("body") or copy.get("cta")):
        brief.append("新增卖点靠近能证明它的商品细节。价格紧挨限制条件，行动句留在读完后的自然落点。只排定稿中已有的各项。")
    if copy.get("cta") and plan.get("posterRecipe"):
        brief.append("支撑收尾的商品细节自然引向行动句。行动句独立成组，缩到手机宽度仍能逐字读清。")
    brief.append("本次阅读顺序：" + poster_reflow.reading_goal(plan, copy) + priorities)
    if constraints := plan.get("promptBrief", {}).get("visualConstraints"):
        brief.append("商家要求为「" + "」「".join(constraints) + "」。")
    brief.append("依照上述版式骨架、光影证据与视觉参考安排摄影、字形和阅读节奏。" if style or plan.get("posterRecipe") or blueprint else "由你决定摄影、构图、字形和阅读节奏。")
    # The exact public copy is a single list. Internal reasoning and captions
    # for social posting do not belong on the image.
    words = poster_words(plan, copy)
    if words:
        if guide and len(words) == 1:
            brief.append("整张只排一句定稿，留白处保持干净，不从商品名或简报另取署名。")
        brief.append("仅在画面中印下列定稿，各写一次。保留标点，不印外框引号，不另造列表之外的标语、英文、图注、尺寸或角标。逐字保留：\n" + "\n".join("「" + w + "」" for w in words))
    return "\n".join(brief)


def local_reading(plan):
    brief = plan["original"]
    clauses = [s.strip() for s in re.split(r"[，。；！\n]", brief) if s.strip()]

    def excerpt(pattern):
        return next((s[:90] for s in clauses if re.search(pattern, s)), "")

    row = copy_route(plan)
    options = [plan["profile"].get("product", ""), (row or {}).get("product", "")]
    product = next((v for v in options if v and v in brief), "")
    if not product and row:
        matched = re.search(row["match"], brief, re.I)
        product = matched.group() if matched else ""
    if not product:
        named = re.search(
            r"(?:给|为|推广|宣传)(?:我的|这款|我们的)?([^，。！？、]{2,18}?)(?:做|写|拍|设计|制作)",
            brief,
        )
        if named:
            product = named.group(1)
    target = re.search(r"(?:面向|目标客群是|想卖给|主要给)([^，。；！\n]{2,24})", brief)
    method = plan["method"]
    if re.search("悬念|开头.{0,6}(抓人|吸睛)|先问", brief) and not re.search(
        "不要.{0,5}(悬念|问句)", brief
    ):
        method = "question"
    elif re.search("邀约|邀朋友|喊朋友", brief):
        method = "invite"
    style = plan.get("design", {}).get("id", "product")
    if (
        re.search("高级感|高级点|克制|杂志感", brief)
        and not re.search("不要.{0,5}(高级|克制|杂志)", brief)
        and style in ("product", "swiss")
        and not re.search("价格主视觉|放大价格|突出价格|促销网格|瑞士", brief)
    ):
        style = "editorial"
    return dict(
        product=product or plan["profile"].get("product") or plan["subject"],
        audience=target.group(1) if target else plan["audience"],
        focus=excerpt("突出|重点|主打|卖点|强调"),
        visual=excerpt("光线|背景|色调|逆光|留白|构图|配色|不要.{0,5}(颜色|色|背景)"),
        method=method,
        style=style,
        pace="quiet"
        if re.search("慢一点|慢节奏|舒缓|安静", brief)
        else "brisk"
        if re.search("快节奏|动感|活泼|节奏快", brief)
        else "steady",
    )


def direct_photo(plan):
    """Automatic commercial artwork only. Respect explicitly chosen layouts and sources."""
    return (plan.get("posterOutput") == "layered" and plan.get("visualSource") in ("photograph", "cutout")
            and not any(plan.get(k) for k in ("posterRecipe", "posterStudy", "references", "layoutOverride",
                                               "moment", "bundleRole", "keepScene"))
            and plan.get("design", {}).get("selection") == "auto" and not requested_style(plan["original"])
            and "满屏字" not in plan["original"])


def photo_direction(raw, wide):
    """Parse the art director's executable choices. No generated text or file references."""
    if not isinstance(raw, dict):
        return None
    edges = ("left", "right") if wide else ("top", "bottom")
    if (raw.get("textEdge") not in edges or raw.get("align") not in ("left", "center", "right")
            or not all(isinstance(raw.get(k), str) and re.fullmatch(r"#[a-fA-F0-9]{6}", raw[k]) for k in ("paper", "ink"))
            or not isinstance(raw.get("face"), str) or raw["face"] not in FACES
            or type(raw.get("scale")) not in (float, int) or not .65 <= raw["scale"] <= 1):
        return None
    layout = {k: raw[k] for k in ("textEdge", "align", "paper", "ink", "face", "scale")}
    for field, choices in (("surface", ("plaster", "oak", "walnut", "stone", "linen", "steel", "acrylic")),
                           ("light", ("window", "softbox", "sunlight", "rim", "shadow"))):
        if raw.get(field) in choices:
            layout[field] = raw[field]
    return layout


def optimize(spec, *, infer=True, previous=None, approved_copy=None):
    plan = spec["plan"]
    kind = spec["kind"]
    skill_plan = plan.get("skillPlan") or attach_skills(plan, kind)
    reading = local_reading(plan)
    poster_guide = haibao.direction(plan) if kind == "poster" else ""
    model_layout = bool(poster_guide and plan.get("posterOutput") == "model")
    layered = kind == "poster" and direct_photo(plan) and approved_copy is not None
    direction = None
    engine = "本地提示词规则"
    channels = {
        "copy": ["copy"],
        "poster": ["copy", "image"],
        "video": ["copy", "image", "video"],
    }[kind]
    refinements = {}
    constraints = [
        v.strip()
        for v in re.split(r"[，,。；;！？\n]", plan["original"])
        if re.search("不要|必须|保留|禁止|不能|只用|避免|不用|别(?:用|加|画|写|放|做|公布|显示)|不(?:公布|显示|添加|展示)", v)
    ]
    if previous:
        reading.update(previous["reading"])
        reading["method"] = plan["method"]
        reading["style"] = plan.get("design", {}).get("id", reading["style"])
        # A changed angle or layout gets fresh instructions, even on an older work.
        engine = "本地提示词规则"
    elif infer and model.engine_name():
        # Freeform business claims must never become a new source of evidence.
        sources = [
            plan["original"],
            plan.get("facts", ""),
            *(str(v) for v in plan["profile"].values() if v),
        ]
        try:
            layout_inputs = {}
            if kind == "poster" and (layout := poster_reflow.layout_guidance(plan)):
                layout_inputs = {
                    "排版判断": layout,
                    "排版目标": poster_reflow.layout_targets(plan, approved_copy),
                }
                if style := reference_style.from_plan(plan):
                    layout_inputs["参考图配色与留白"] = reference_style.direction(style)
                if photo := plan.get("photoFeatures"):
                    layout_inputs["原片低纹理区"] = {k: photo[k] for k in ("calmArea", "quietX", "quietY") if k in photo}
            routing = ("按商家指定版式或参考优先，自动版式自由决定画面主体、文字关系、用色和留白。" if model_layout else
                       f"method 选 moment/question/invite，style 选 {'/'.join(TREATMENTS)}，pace 选 steady/quiet/brisk。优先明确要求与已选版式。")
            adaptive = kind == "poster" and poster_reflow.photo_space(plan)
            if adaptive:
                if constraint := poster_reflow.photo_constraint(plan, approved_copy):
                    layout_inputs["已定构图"] = constraint
                    routing += "沿用已定构图，directions.image 只补充符合构图的机位、材质与实物细节，勿重新安排文字。"
                else:
                    layout_inputs["从实物出发的候选构思"] = poster_reflow.scene_direction(plan)
                    routing += "比较候选构思和另一种空间、字形明显不同的方案。"
                routing += ("净空仅供试排，明确要求的原景、光向和字体必须保留。"
                            "directions.image 限 240 字，只交一种具体构图。不要添加定稿外的眉标、英文或编号。")
            if layered:
                out = plan["output"]
                wide = out["width"] > out["height"]
                layout_inputs["画幅"] = [out["width"], out["height"]]
                layout_inputs["商品原图特征"] = plan.get("photoFeatures", {})
                routing += (
                    "由你决定版面。保留真实商品图层、色彩和包装，字图分区。另返顶层 photoDirection 对象，"
                    f"textEdge 选 {'left/right' if wide else 'top/bottom'} 表示整个字组的位置，商品在对侧。"
                    "align 选 left/center/right，scale 为商品占可用空间的比例数字 0.65 到 1。"
                    "paper 和 ink 分别为底色、字色，均为 #RRGGBB。结合商品材质与定稿选择有反差的品牌色，避免默认白底黑字。"
                    "surface 选 plaster/oak/walnut/stone/linen/steel/acrylic，light 选 window/softbox/sunlight/rim/shadow。face 选 book-song/fine-song/grotesk/oblique/rounded/hunter-narrow-cn。"
                    "directions.image 只描述无字空景的光向、材质、支撑面与色彩，指定字区低纹理。"
                    "禁止画出商品、替代品、包装、人物、文字。原图使用原景，只做画外设计。"
                )
            result, name = model.ask(
                "你是搭两把手的创作提示词策划。理解商家口语，区分真实卖点、目标受众和表现手法。根据素材和媒介选择执行方向。"
                "只输出 JSON。product、audience、focus、visual 分别逐字摘取原文中的商品、受众、想突出的事实或动作、视觉约束，保留否定和限定词；不确定留空。"
                + routing + "返回 directions 对象，只填写媒介需要的 copy/image/video 键。用商家可以直接执行的指令表达取舍，省去内部方法名称、来源和版本。构思 image 时先比较从实物动作和从材质入手的两种画面，只交与商品及标题关系更紧的一种。点名观众第一眼看见的事件、机位与光向、标题借哪条轮廓或留白落位、主标题体量及色彩明暗分工。原图观察是视觉依据，不可用来添加经营声明。video 交代在哪个动作或形状上切镜、下一镜多看见什么。遵守指定版式和禁区，不写示例广告语。只在商家明确指定标题时要求逐字照抄标题，给出的品名或片名可在正文呈现。"
                + (visual_vocabulary.PLANNER_VISUAL_CRAFT if kind == "poster" and not adaptive else "")
                + (' 交付格式严格为 {"photoDirection":{"textEdge":"...","align":"...","scale":0.9,'
                   '"paper":"#...","ink":"#...","face":"...","surface":"...","light":"..."},"directions":{"image":"一句无字空景摄影指令"}}。'
                   '文案已锁定，严禁输出文案或对象数组，image 必须是字符串。' if layered else ""),
                {
                    "需求": plan["original"],
                    "档案": {
                        k: plan["profile"].get(k, "")
                        for k in (
                            "name",
                            "product",
                            "facts",
                            "audience",
                            "tone",
                            "industry",
                        )
                    },
                    "补充事实": plan.get("facts", ""),
                    "媒介": kind,
                    "已选版式": (None if poster_guide and (plan.get("design") or {}).get("selection") == "auto"
                                    else plan.get("design")),
                    "输出规格": plan.get("output"),
                    **({"画幅安排": poster_reflow.framing(plan)} if kind == "poster" else {}),
                    **layout_inputs,
                    **({"自动匹配版式参考": {k: v for k, v in plan["autoBlueprint"].items() if k in ("name", "tag", "structure")}}
                       if kind == "poster" and plan.get("autoBlueprint") and not adaptive else {}),
                    "初步分析": reading,
                    "有商品图": bool(spec["asset"]),
                    **({"同款美术指导": {k: v for k, v in plan["posterRecipe"].items()
                                     if k in ("prompt", "layout", "copyDirection")}} if plan.get("posterRecipe") else {}),
                    "素材形态": plan.get("visualSource"),
                    "原图观察": plan.get("sourceReview", {}).get("reason", ""),
                    "本地创作技能": skill_plan["instructions"] if not model_layout else {
                        "image": haibao.planner_guidance(plan),
                        "copy": wenan.POSTER_HEADINGS,
                    },
                    **({"上图定稿": poster_words(plan, approved_copy), "选稿画面构思": approved_copy.get("visualIdea", "")}
                       if approved_copy is not None else {}),
                    **({"最后确认": "用 photoDirection 对象决定光线、材质、底色、字体和位置，directions.image 是空景指令字符串。商品原图与定稿将由系统最后叠上。"
                                   "发挥创意设计一个单独的空场景，不能出现实物、店名、品牌或任何文字。"} if layered else {}),
                },
                1200,
            )
            valid = {}
            for k in ("product", "audience", "focus", "visual"):
                v = result.get(k)
                if (
                    isinstance(v, str)
                    and 0 < len(v.strip()) <= 90
                    and any(v.strip() in s for s in sources)
                ):
                    valid[k] = v.strip()
            for k, options in (
                ("method", METHODS),
                ("style", TREATMENTS),
                ("pace", PACE),
            ):
                if isinstance(result.get(k), str) and result[k] in options:
                    valid[k] = result[k]
            proposed = result.get("directions")
            if isinstance(proposed, dict):
                if layered:
                    # Some providers wrap the lighting description in one scene object.
                    image = proposed.get("image")
                    if isinstance(image, list) and len(image) == 1:
                        image = image[0]
                    if isinstance(image, dict):
                        image = image.get("lighting")
                    proposed = {"image": image}
                candidates = {
                    k: proposed[k].strip()
                    for k in channels
                    if isinstance(proposed.get(k), str)
                    and 4 <= len(proposed[k].strip()) <= 680
                }
                if candidates:
                    proposed_layout = photo_direction(result.get("photoDirection"), wide) if layered and "image" in candidates else None
                    if proposed_layout:
                        if face := plan.get("titleTypeface") or requested_face(plan["original"]):
                            proposed_layout["face"] = face
                        audit = (
                            "仅复核美术指导是否违反商家明确要求。上图定稿已经确认，会逐字排印，不能自行增删。"
                            "原资料只作参考，无需把所有事实排上去。版面参数决定实际构图，"
                            "textEdge 与 align 共同决定位置，例如 top 加 left 就是左上。"
                            "商品原图在空景完成后独立叠加，光影和环境是允许创作的内容。"
                        )
                    else:
                        audit = "复核策划指令是否忠实于原需求和已确认资料，是否擅加事实、改变优惠条件、违反否定要求或指定版式。"
                    review, _ = model.ask(
                        audit + '只返回一个 JSON 对象。忠实且可执行时返回 {"ok":true}，有问题返回 {"ok":false}。不要输出分析。',
                        {
                            "source": sources,
                            "kind": kind,
                            "design": None if proposed_layout else plan.get("design"),
                            "directions": candidates,
                            **({"版面": proposed_layout, "上图定稿": poster_words(plan, approved_copy)} if proposed_layout else {}),
                            "原图观察": plan.get("sourceReview", {}).get("reason", ""),
                        },
                        360,
                    )
                    if review.get("ok") is True:
                        refinements = candidates
                        direction = proposed_layout
                    else:
                        valid.clear()
            if layered and not direction:
                valid.clear()
                refinements.clear()
            if valid or refinements:
                reading.update(valid)
                engine = name
        except Exception:
            pass
    if plan.get("lettering") == "auto":
        if re.search("不要装饰字|关闭装饰字|不用装饰字", plan["original"]):
            plan["lettering"] = "off"
        elif re.search("不用英文装饰|不要英文装饰|只用中文装饰", plan["original"]):
            plan["lettering"] = "han"
    plan["method"] = reading["method"]
    plan["angle"] = METHODS[plan["method"]]
    plan["audience"] = reading["audience"]
    design = plan.get("design")
    if design:
        if requested_style(plan["original"]) == design["id"] or (
            reading["style"] == "ipscene" and not spec.get("asset")
        ):
            reading["style"] = design["id"]
        if design["selection"] == "auto" and reading["style"] != design["id"]:
            plan["design"] = {
                **choose_style(plan, reading["style"]),
                "selection": "auto",
            }
        reading["style"] = plan["design"]["id"]
    if direction:
        plan["photoDirection"] = direction
        reading["style"] = "photo-grid"
        plan["design"] = {**choose_style(plan, "photo-grid"), "selection": "auto", "photoLayout": "bleed"}
        if not (plan.get("titleTypeface") or plan.get("brandType") or requested_face(plan["original"])):
            plan["design"]["titleFace"] = direction["face"]
    product = reading["product"]
    offer, terms = offer_and_terms(plan, promotion_terms)
    locked = LOCKED.search(plan["original"])
    anchors = [
        x for x in (plan.get("facts"), plan["profile"].get("facts"), offer, terms) if x
    ]
    action = wenan.conversion(plan)
    if action:
        plan["goal"] = {
            "下单": "引导下单",
            "到店": "邀请顾客到店",
            "询问": "引导顾客询问",
            "预约": "引导咨询预约",
        }[action["goal"]]
    copy = f"为{reading['audience']}写关于「{product}」的内容，目标是{plan['goal']}。{plan['angle']}。"
    copy += {
        "poster": wenan.POSTER_HEADINGS + "促销主诉求将优惠与条件放在同一读区。",
        "copy": "按用途安排开头、理由和收束，品牌表达可以停在一句主张。",
        "video": "开头写能在前三秒读完的一句，中段只说一处能从原图看出的卖点，末镜只给一个行动。",
    }[kind]
    if action:
        copy += f"末句围绕「{action['goal']}」给出一个具体行动。"
        if action["channel"]:
            copy += f"使用商家提供的「{action['channel']}」渠道。"
    if wenan.social_headline(plan):
        copy += wenan.HEADLINE_BRIEF
    if wenan.no_cta(plan):
        copy = copy.replace("结尾给一个行动", "结尾停在品牌主张").replace(
            "末镜只给一个行动", "末镜收在品牌或品名"
        )
    if tone := plan["profile"].get("tone"):
        copy += "品牌语气采用「" + tone + "」。"
    if reading["focus"]:
        copy += "优先回应商家这句要求：「" + reading["focus"] + "」。"
    if anchors:
        copy += "保留资料与限定条件：" + "；".join(dict.fromkeys(anchors)) + "。"
    if locked:
        copy += "指定标题逐字保留：「" + locked.group(1) + "」。"
    copy += "仅以原需求和商家资料作为经营事实依据。"
    prompts = {"copy": copy}
    if copy_direction := plan.get("posterRecipe", {}).get("copyDirection"):
        prompts["copy"] += "同款文案切口：" + copy_direction + "。按本店商品重写，保留商家指定的定稿。"
    elif bp_dir := (plan.get("autoBlueprint") or {}).get("copyDirection"):
        prompts["copy"] += "匹配版式文案切口：" + bp_dir + "保留商家指定的定稿。"
    if kind != "copy":
        out = plan.get("output") or {}
        art_direction = direct(plan, reading["style"], product, reading["focus"])
        if refinements.get("image"):
            art_direction["modelConcept"] = refinements["image"]
            if direction:
                art_direction["concept"] = refinements["image"]
        surface = (plan.get("sourceReview") or {}).get("surface")
        if surface and plan.get("posterRecipe") and not plan["posterRecipe"].get("typePosition"):
            relation = "按本次实拍排字：" + surface["relation"].rstrip("。") + "。靠近细节的背景承接定稿，不遮住主体与标识。"
            plan["posterRecipe"]["layout"] = relation
            art_direction["concept"] = art_direction["modelConcept"] = relation
        if study_mode := plan.get("posterStudy"):
            from .visual_studies import DIRECTIONS
            art_direction["concept"] = art_direction["modelConcept"] = DIRECTIONS[study_mode]
        plan["posterArt"] = art_direction
        visual = art_direction["concept"]
        if out:
            visual += f"按 {out['width']} × {out['height']} 构图。"
        if reading["visual"]:
            visual += "商家的视觉要求：「" + reading["visual"] + "」。"
        if model_layout:
            art_direction["concept"] = refinements.get("image") or poster_guide
            visual = art_direction["concept"] + "由图像模型在成图中直接排印已确认文字。"
            if study := skill_plan.get("study"):
                visual += study["direction"]
        elif art_direction["composition"] == "material" or art_direction["print"]:
            visual += "从原片取材，保留独立的商品与文字层。"
        elif plan.get("visualSource") == "photograph":
            visual += "保留完整实拍环境，标题排在延展区。"
        elif spec["asset"]:
            visual += "环境层单独制作，主体留空，与实物合成后排字。"
        else:
            visual += "制作无品牌概念场景，文字另行排版。"
        if recipe := plan.get("posterRecipe"):
            visual += recipe["prompt"]
        plan["identityRegion"] = spec.get("identityRegion")
        if style := reference_style.from_plan(plan):
            visual += reference_style.direction(style)
        if kind == "poster":
            visual += poster_reflow.framing(plan) + poster_reflow.recognition(plan)
        prompts["image"] = visual
    if kind == "video":
        located = plan.get("markedDetail") or plan.get("sourceReview", {}).get("visualDetail")
        focus = "原图中的「" + located["label"] + "」" if located else "原图里能支撑卖点的一处可见细节"
        if not spec.get("asset"):
            focus = "与已确认信息相关的示意场景"
        dur = int((plan.get("output") or {}).get("duration") or spec.get("duration") or 15)
        if dur >= 45:
            beat = (
                f"0–2 秒用强视觉反差与首句钩子停住划屏并建立{art_direction['mechanism']}关系，"
                f"2–12 秒展示顾客真实场景痛点或需求，12–28 秒多角度切近{focus}验证真实细节与卖点，"
                "28–38 秒交代已确认价格/活动或门店体验，38–45 秒回到全景并给出清晰行动。"
            )
        elif dur >= 30:
            beat = (
                f"0–2 秒用强视觉动作与首句钩子停住划屏并建立{art_direction['mechanism']}关系，"
                f"2–12 秒切近{focus}停一拍后缓慢推进呈现核心卖点，"
                "12–23 秒交代使用场景与已确认条件，23–30 秒回到全景并给出行动。"
            )
        elif dur >= 15:
            beat = (
                f"0–2 秒用首句钩子与主体近景停住划屏并建立{art_direction['mechanism']}关系，"
                f"2–10 秒切近{focus}，停一拍后缓慢推进，字幕只说最打动人的那一点，"
                "10–15 秒回到全景并给出行动。"
            )
        else:
            beat = (
                f"0–3 秒建立{art_direction['mechanism']}的画面关系，3–6 秒切近{focus}，停一拍后缓慢推进，字幕只说这一点。"
                "6–9 秒回到全景并给出行动。"
            )
        prompts["video"] = (
            f"以「{product}」为主体，总时长 {dur} 秒。{beat}"
            f"{COMMERCIAL_VIDEO_AESTHETIC}镜头节奏采用{PACE[reading['pace']]}。"
        )
    if "video" in prompts and plan.get("videoReference"):
        prompts["video"] += " 参考片首镜建立空间，中镜交代新关系，末镜在与行动句有关的可见细节上停留。实拍动作以实际素材为准。"
    if "video" in prompts and action:
        prompts["video"] += "末镜清楚显示本次" + action["goal"] + "行动。"
    if "video" in prompts and wenan.no_cta(plan):
        prompts["video"] = prompts["video"].replace("并给出行动", "并以品牌或品名收束")
    for channel in prompts:
        if guidance := skill_plan["instructions"].get(channel):
            if channel == "image" and model_layout:
                guidance = [*haibao.selected(plan).get("additional", []),
                            *(m["guide"] for m in skill_plan.get("designMethods", []))]
            if guidance:
                prompts[channel] += " 执行方法：" + "；".join(guidance)
        if retrieved := plan.get("retrievedMethod"):
            prompts[channel] += (
                " 跨媒介借用「"
                + retrieved["title"]
                + "」的方法："
                + retrieved["lesson"]
            )
        learned = plan.get("learnedMethod")
        if learned and (not retrieved or learned.get("id") != retrieved.get("id")):
            prompts[channel] += (
                " 参考「" + learned["case"] + "」的表现方法：" + learned["lesson"]
            )
        if channel in refinements:
            prompts[channel] += " " + refinements[channel]
        if constraints:
            prompts[channel] += " 原文要求：" + "；".join(constraints) + "。"
    if "image" in prompts and not _DISTRESSED_OPT_IN_RE.search(plan.get("original") or ""):
        prompts["image"] += " " + CLEAN_SCENE_DEFAULT
    plan["promptBrief"] = {"reading": reading, "engine": engine, "prompts": prompts}
    if kind != "copy":
        plan["promptBrief"]["visualConstraints"] = constraints


def elevate_for_production(spec, locked_copy):
    """Run deep LLM creative direction post-approval using the merchant's locked copy.

    Keeps quoting sub-second (infer=False during quote), while unlocking full art direction
    right before actual image/video generation without ever altering confirmed facts or copy.
    """
    plan = spec.get("plan")
    if (
        not plan
        or spec.get("kind") not in ("poster", "video")
        or spec.get("regionEdit")
        or not model.engine_name()
    ):
        return False
    pb = plan.get("promptBrief") or {}
    model_layout = spec["kind"] == "poster" and plan.get("posterOutput") == "model" and haibao.selected(plan)
    locked_layout = model_layout or (spec["kind"] == "poster" and direct_photo(plan))
    if pb.get("elevated") or (not locked_layout and pb.get("engine") and pb.get("engine") != "本地提示词规则"):
        return False
    snapshot_facts = plan.get("facts", "")
    title = (locked_copy or {}).get("title", "").strip()
    visual_idea = (locked_copy or {}).get("visualIdea", "").strip()
    extra_cue = "；".join(
        filter(
            None,
            [
                f"已锁定主标题：「{title}」" if title else "",
                f"协同画面构思：{visual_idea}" if visual_idea else "",
            ],
        )
    )
    from copy import deepcopy
    candidate = deepcopy(spec)
    if extra_cue and not locked_layout:
        candidate["plan"]["facts"] = "；".join(filter(None, [snapshot_facts, extra_cue]))
    try:
        optimize(candidate, infer=True, approved_copy=locked_copy if locked_layout else None)
        refined = candidate["plan"]
        if refined["promptBrief"].get("engine") == "本地提示词规则":
            return False
        refined["facts"] = snapshot_facts
        refined["promptBrief"]["elevated"] = True
        plan.update(refined)
        return True
    except Exception:
        return False
