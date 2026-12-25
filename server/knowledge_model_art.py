"""Super-admin image-model rendering for the 5 story-driven merchant visual formats."""

import shutil

from . import knowledge_visuals, model, model_poster
from .store import DATA, ident

MODEL_KNOWLEDGE_KINDS = frozenset(knowledge_visuals.STORY_FORMATS)

FORMAT_LABELS = {
    k: knowledge_visuals.LABELS[k] for k in knowledge_visuals.STORY_FORMATS
}

STYLE_DIRECTIONS = {
    "illustration": (
        "明亮干净的生活化手绘漫画 / 治愈系杂志绘本水彩风格，流畅清透的钢笔线条搭配通透明亮的水彩上色，"
        "人物清爽讨喜、微表情生动自然，环境整洁明亮、有生活烟火气却干净雅致"
    ),
    "photo": (
        "干净明亮的高质感清新生活摄影风格，通透自然光与柔和暖光，35mm 人文抓拍，"
        "门店与桌面整洁卫生一尘不染、器皿餐具干净精致、人物衣着清爽得体无破洞，"
        "像高口碑品质好店的杂志生活剧照，绝无脏旧、油腻、破损或杂乱感"
    ),
    "film": (
        "干净通透的日系明亮胶片剧照质感，柔和清爽的暖调颗粒与明亮自然光，"
        "整洁雅致的门店与生活环境、体面清爽的人物穿搭与精致实物细节，绝无暗沉破旧或杂乱背景"
    ),
}

CLEAN_ENVIRONMENT_RULE = (
    "【画面整洁度红线】"
    "门店、桌面、器皿、食物饮品与背景环境必须整洁明亮、干净卫生、有品质感；"
    "人物衣着清爽体面、平整干净；严禁出现破损破洞衣物、脏旧斑驳墙面、油腻杂乱桌面、揉皱废纸团或灰暗破败氛围。"
)

ANTI_INFOCHART_RULE = (
    "【绝对红线与高可读性要求】"
    "1. 画面 85% 以上必须是真实生动、有戏剧反差与生活趣味的故事场景、人物神态与具体实物特写，不看文字也能 1 秒猜出发生了什么有趣的事。"
    "2. 严禁画成信息图、知识卡、干货文字图、PPT 页面、蓝图网格、数据柱状图、流程框图、要点清单、01/02/03 编号卡片、或带指向箭头标注的教材图解。"
    "3. 构图呼吸感强、视觉焦点唯一，在手机缩略图宽度（360px）下仍一眼看清主角表情、关键实物差异与主文字；"
    "文字极度克制，只保留上面指定的极简短句或干净白色圆角对话气泡（气泡背景与字色高对比、绝不压在人物五官或关键实物上；"
    "只印纯文字本身，严禁把提示里的「」外框引号印到画面中，墙面相框或道具上不另造无关装饰标语），"
    "所有中文汉字工整锐利无错字、无乱码、无多余英文水印。\n"
    + CLEAN_ENVIRONMENT_RULE
)


def active_image_route():
    """Return the super-admin configured image generation (channel, cfg), routing knowledge cards to Seedream 5.5."""
    try:
        return model_poster.connection(False, purpose="knowledge")
    except Exception:
        return None


def credit_cost(rates, kind):
    """Unified per-generation credit cost for all 5 story-driven image formats."""
    norm = knowledge_visuals.normalize_format(kind)
    if norm in MODEL_KNOWLEDGE_KINDS and active_image_route() is not None:
        return int((rates or {}).get("poster", 4))
    return 0


def _style_prompt(kind, theme):
    base = STYLE_DIRECTIONS.get(theme) or STYLE_DIRECTIONS["illustration"]
    if kind == knowledge_visuals.STORY_COMIC and theme == "illustration":
        return "轻松治愈的日系手绘水彩四格漫画风格，干净流畅的钢笔勾线与明亮通透的水彩上色，人物表情生动可爱、整洁雅致的生活门店场景"
    if kind == knowledge_visuals.STORY_SERIES and theme == "illustration":
        return "清新明亮的生活连载漫画 / 治愈绘本插画风格，柔和干净的水彩与细腻线条，角色穿搭清爽、整洁门店与环境色调前后连贯统一"
    if kind == knowledge_visuals.STORY_CONTRAST and theme == "illustration":
        return "生动有戏的日系生活漫画分屏插画风格，干净利落的钢笔勾线与通透明快的水彩上色，靠人物微表情与明亮光影对比讲出反差感，场景整洁清爽绝不脏乱"
    if kind == knowledge_visuals.STORY_DIALOGUE and theme == "illustration":
        return "温暖明亮的治愈系生活漫画小剧场风格，细腻灵动的人物表情与手势动作，整洁干净、充满品质感的门店互动画面"
    return base


def _short_phrase(text, limit=14):
    raw = (text or "").strip()
    for sep in ("：", ":", "。", "！", "？", "；", "，"):
        head, found, _ = raw.partition(sep)
        if found and 4 <= len(head.strip()) <= limit:
            return head.strip()
    return raw[:limit]


def _story_plan(content, kind, industry, shop):
    """Use the configured text model (when available) to write vivid concrete narrative scenes."""
    if not model.engine_name():
        return None
    title = content["title"]
    question = content["question"]
    points = content["points"][:3]
    payload = {
        "行业": industry or "本地门店",
        "店名": shop,
        "标题": title,
        "顾客常见痛点": question,
        "分享价值": "挑出一个读者会提醒亲友的常见误会。用已有事实和一个可以照做的动作解答，不催转发、不编功效与顾客证言。",
        "核心事实": points,
        "对客回答": content.get("sayDirectly") or "",
    }
    try:
        if kind == knowledge_visuals.STORY_COMIC:
            instruction = (
                "你是擅长画生活化四格小故事的脚本师。把商家科普内容改编成【四格生活小故事】脚本，"
                "必须有真实人物互动、情绪反转和具体实物道具（严禁画抽象图标/文字框/图表）。"
                "返回 JSON：{panels:[{scene, bubble}]}，恰好 4 格："
                "第1格：顾客踩坑或疑惑的生动生活瞬间；第2格：老板/行家顺手拿出实物现场拆招；"
                "第3格：意料之外的细节对比或反转；第4格：顾客恍然大悟笑起来的开心收尾。"
                "每格 scene 用中文写清人物表情、动作和具体实物（25-45字）；"
                "每格 bubble 是极简口语对话气泡（严格 6-12 个汉字）。"
            )
            res, _ = model.ask(instruction, payload, 550)
            panels = res.get("panels") if isinstance(res, dict) else None
            if isinstance(panels, list) and len(panels) >= 4:
                cleaned = [
                    {
                        "scene": str(p["scene"]).strip()[:95],
                        "bubble": str(p["bubble"]).strip()[:18],
                    }
                    for p in panels[:4]
                    if isinstance(p, dict) and p.get("scene") and p.get("bubble")
                ]
                if len(cleaned) == 4:
                    return {"panels": cleaned}

        elif kind == knowledge_visuals.STORY_SERIES:
            instruction = (
                "你是擅长创作小红书/朋友圈【3张连环故事图】的视觉导演。把商家知识点写成 3 幕连续的生活小故事，"
                "不要写成知识卡或要点清单！必须是同一组主角在同一生活场景里的连续剧情："
                "第1幕（起因）：日常踩坑或纠结的真实一幕；"
                "第2幕（转折）：行家或主角发现关键细节/对比的转折瞬间；"
                "第3幕（结局）：用对方法后轻松舒爽的满意结局。"
                "返回 JSON：{characterAnchor, slides:[{label, scene, caption}]}，slides 恰好 3 项。"
                "characterAnchor 用 20-40 字锁定主角穿着长相与环境色调；"
                "每张 scene 用 35-65 字写清具体画面动作与实物；"
                "每张 caption 是一句极简故事点题字幕（严格 6-14 个汉字）。"
            )
            res, _ = model.ask(instruction, payload, 650)
            slides = res.get("slides") if isinstance(res, dict) else None
            if isinstance(slides, list) and len(slides) >= 3:
                cleaned = [
                    {
                        "label": str(s.get("label") or f"第{i + 1}幕").strip()[:12],
                        "scene": str(s["scene"]).strip()[:110],
                        "caption": str(s.get("caption") or "").strip()[:20],
                    }
                    for i, s in enumerate(slides[:3])
                    if isinstance(s, dict) and s.get("scene")
                ]
                if len(cleaned) == 3:
                    return {
                        "characterAnchor": str(res.get("characterAnchor") or "").strip()[:80],
                        "slides": cleaned,
                    }

        elif kind == knowledge_visuals.STORY_CONTRAST:
            instruction = (
                "你是擅长画【反差对比剧情图】的漫画创意导演。把商家知识点设计成上下两格生活反差的漫画剧情分屏，"
                "严禁数据条、打勾打叉清单或图表，必须靠两个生活瞬间的表情、动作和体验反差把道理演出来；"
                "注意：即便是上半格踩坑画面，也要保持门店与桌面干净整洁、人物穿着清爽得体，只通过皱眉/纠结表情和选错产品来体现反差，严禁脏乱破旧。"
                "返回 JSON：{topScene, topTag, bottomScene, bottomTag, takeaway}："
                "topScene（35-65字）：平时选错/踩坑时的尴尬小瞬间（环境整洁干净）；topTag（2-6汉字，如「随便选」/「喝错啦」）；"
                "bottomScene（35-65字）：用对方法后的舒爽反差瞬间；bottomTag（2-6汉字，如「懂行做法」）；"
                "takeaway（6-14汉字）：一句极简底部点题话。"
            )
            res, _ = model.ask(instruction, payload, 520)
            if isinstance(res, dict) and res.get("topScene") and res.get("bottomScene"):
                return {
                    "topScene": str(res["topScene"]).strip()[:110],
                    "topTag": str(res.get("topTag") or "踩坑现场").strip()[:8],
                    "bottomScene": str(res["bottomScene"]).strip()[:110],
                    "bottomTag": str(res.get("bottomTag") or "懂行做法").strip()[:8],
                    "takeaway": str(res.get("takeaway") or _short_phrase(title, 14)).strip()[:20],
                }

        elif kind == knowledge_visuals.STORY_DIALOGUE:
            instruction = (
                "你是擅长设计【门店对话小剧场】的漫画剧情导演。把商家知识点变成整洁明亮的门店里一段有趣双人互动画面："
                "顾客穿着清爽体面、略带好奇发问，老板/行家面带微笑、在干净整洁的台面或餐桌旁拿着精致实物一边演示一边一语道破。"
                "返回 JSON：{scene, customerLine, ownerLine}："
                "scene（40-75字）：具体描写两位人物的神态、手势、手中干净精致的实物与整洁明亮的门店环境，严禁脏旧破损元素；"
                "customerLine（6-12汉字）：顾客自然口语提问；"
                "ownerLine（8-14汉字）：老板亲切有梗的一句话点破。"
            )
            res, _ = model.ask(instruction, payload, 480)
            if isinstance(res, dict) and res.get("scene") and res.get("customerLine") and res.get("ownerLine"):
                return {
                    "scene": str(res["scene"]).strip()[:120],
                    "customerLine": str(res["customerLine"]).strip()[:18],
                    "ownerLine": str(res["ownerLine"]).strip()[:20],
                }

        else:
            # story_single
            instruction = (
                "你是擅长创作【剧情科普单图】的视觉故事导演。把商家知识点浓缩成一个有生活戏剧感、一眼就能看懂的单幅故事画面"
                "（例如人物正在亲手对比、刚发现一个意想不到的细节、或生活里的小尴尬瞬间），严禁做成信息卡或文字排版图。"
                "返回 JSON：{scene, caption}："
                "scene（45-85字）：具体描绘人物动作、神态、手上实物与周边真实生活环境，让不看字也能感受到故事；"
                "caption（6-14汉字）：一句极简点题字幕。"
            )
            res, _ = model.ask(instruction, payload, 450)
            if isinstance(res, dict) and res.get("scene"):
                return {
                    "scene": str(res["scene"]).strip()[:130],
                    "caption": str(res.get("caption") or _short_phrase(title, 14)).strip()[:20],
                }
    except Exception:
        return None
    return None


def _build_single_prompt(content, kind, profile, theme, story):
    style_desc = _style_prompt(kind, theme)
    industry = ((profile or {}).get("industry") or "").strip()
    shop = ((profile or {}).get("name") or "").strip()
    title = content["title"]
    points = content["points"][:3]
    footer = "　·　".join(dict.fromkeys(filter(None, (shop, content["notice"]))))
    fictional_note = "角落带极小字标注「虚构情景示例」。" if content.get("fictional") else ""

    if kind == knowledge_visuals.STORY_COMIC:
        if story and story.get("panels"):
            panel_lines = "\n".join(
                f"第{i + 1}格画面：{p['scene']}；极简白色圆角气泡文字：「{p['bubble']}」"
                for i, p in enumerate(story["panels"])
            )
        else:
            panel_lines = "\n".join(
                f"第{i + 1}格围绕「{industry or title}」画出老板与顾客互动的生活瞬间与实物道具。气泡原文「{b}」"
                for i, b in enumerate(knowledge_visuals.comic_lines(content))
            )
        return (
            f"3:4 竖版中文生活化【四格小故事】漫画图，适合朋友圈与小红书分享。画风：{style_desc}。\n"
            f"顶部留白极简手写短标题：「{_short_phrase(title, 16)}」。\n"
            f"主体为干净的 2×2 四宫格故事漫画，同一组主角前后连贯，表情动作生动自然：\n"
            f"{panel_lines}\n"
            f"{('底部极小字署名：' + footer + '。') if footer else ''}{fictional_note}\n"
            f"{ANTI_INFOCHART_RULE}"
        )

    if kind == knowledge_visuals.STORY_CONTRAST:
        if story:
            top_scene = story["topScene"]
            top_tag = story["topTag"]
            bot_scene = story["bottomScene"]
            bot_tag = story["bottomTag"]
            takeaway = story["takeaway"]
        else:
            top_scene = f"围绕「{industry or title}」画出普通人平时容易踩坑、露出困惑或尴尬表情的真实生活瞬间（情景：{content['question'][:40]}）"
            top_tag = "平时踩坑"
            bot_scene = f"同一主角换了懂行做法后眼前一亮、舒心享受具体实物的真实反差瞬间（关键：{points[0][:40]}）"
            bot_tag = "懂行做法"
            takeaway = _short_phrase(title, 14)
        return (
            f"3:4 竖版中文【反差对比剧情图】，上下两格电影感分屏故事画面。画风：{style_desc}。\n"
            f"上半格故事画面：{top_scene}；左上角只放一个极简小标签「{top_tag}」。\n"
            f"下半格故事画面：{bot_scene}；左上角只放一个极简小标签「{bot_tag}」。\n"
            f"画面最下方压一条极简电影字幕风格的一句话点题：「{takeaway}」。"
            f"{('右下角极小字：' + footer + '。') if footer else ''}{fictional_note}\n"
            "两格之间仅用一道细白分镜线隔开，用光线冷暖、人物微表情与实物状态制造一眼看懂的故事反差，绝不要画打勾打叉表格或对比文字框。\n"
            f"{ANTI_INFOCHART_RULE}"
        )

    if kind == knowledge_visuals.STORY_DIALOGUE:
        if story:
            scene = story["scene"]
            c_line = story["customerLine"]
            o_line = story["ownerLine"]
        else:
            scene = (
                f"在真实的「{industry or '本地门店'}」里抓拍的温暖生活特写：顾客略带好奇地看着眼前实物发问，"
                f"老板面带微笑、手里拿着具体实物正一边演示一边耐心解答。"
            )
            c_line = _short_phrase(content["question"], 12)
            o_line = _short_phrase(content.get("sayDirectly") or points[0], 14)
        return (
            f"3:4 竖版中文【门店对话小剧场】单幅故事画面，像偷听到店里一段真实又有趣的对话。画风：{style_desc}。\n"
            f"全画幅故事场景：{scene}\n"
            f"画面中仅保留两个极简干净的对话气泡，分别轻轻贴在对应说话人附近：\n"
            f"- 顾客气泡：「{c_line}」\n"
            f"- 老板气泡：「{o_line}」\n"
            f"{('底部角落极小字署名：' + footer + '。') if footer else ''}{fictional_note}\n"
            "不要任何大标题栏、不要下方要点文字区、不要边框卡片，整张就是充满呼吸感与真实人物互动的满幅故事画面。\n"
            f"{ANTI_INFOCHART_RULE}"
        )

    # story_single
    if story:
        scene = story["scene"]
        caption = story["caption"]
    else:
        scene = (
            f"围绕「{industry or title}」创作一幅有生活故事情节的完整画面：人物正在真实生活或门店场景里亲手体验、观察或发现"
            f"「{points[0][:42]}」这个细节，表情生动有代入感，手中实物细节清晰耐看。"
        )
        caption = _short_phrase(title, 14)
    return (
        f"3:4 竖版中文【剧情科普单图】，一幅满画幅、有轻微故事情节和生活气息的叙事画面。画风：{style_desc}。\n"
        f"核心故事画面：{scene}\n"
        f"画面留白处或底部仅配一句极简电影字幕/杂志点题短句：「{caption}」。"
        f"{('角落极小字署名：' + footer + '。') if footer else ''}{fictional_note}\n"
        "整张画面就像一本好看的生活杂志故事插画或电影剧照，故事和情绪本身就是主角，绝不把页面切成多块文字卡片。\n"
        f"{ANTI_INFOCHART_RULE}"
    )


def _build_series_prompts(content, profile, theme, story):
    style_desc = _style_prompt(knowledge_visuals.STORY_SERIES, theme)
    industry = ((profile or {}).get("industry") or "").strip()
    shop = ((profile or {}).get("name") or "").strip()
    title = content["title"]
    points = content["points"][:3]
    footer = "　·　".join(dict.fromkeys(filter(None, (shop, content["notice"]))))
    fictional_note = "角落带极小字标注「虚构情景示例」。" if content.get("fictional") else ""

    if story and story.get("slides") and len(story["slides"]) == 3:
        anchor = story.get("characterAnchor") or f"同一位普通顾客与{industry or '本地门店'}老板，服装、长相与温暖光线三张保持一致"
        slides = story["slides"]
    else:
        anchor = f"同一位穿日常便服的顾客与面带微笑的{industry or '本地门店'}行家，三张画面保持一致的人物形象、门店环境与光影色调"
        p0 = points[0] if points else title
        p1 = points[1] if len(points) > 1 else p0
        p2 = points[-1] if len(points) > 1 else (content.get("sayDirectly") or title)
        slides = [
            {
                "label": "第1幕 · 起因",
                "scene": f"日常踩坑瞬间：顾客面对「{industry or title}」露出困惑纠结的神情，遇到「{content['question'][:42]}」的小麻烦",
                "caption": _short_phrase(content["question"] or title, 14),
            },
            {
                "label": "第2幕 · 转折",
                "scene": f"转折揭秘瞬间：老板或行家拿出具体实物在眼前对比演示「{p0[:42]}」，顾客凑近细看露出惊讶表情",
                "caption": _short_phrase(p1, 14),
            },
            {
                "label": "第3幕 · 结局",
                "scene": f"舒爽结局瞬间：顾客用对方法、满意享受「{p2[:42]}」，脸上露出轻松开心的笑容，画面温暖有生活余韵",
                "caption": _short_phrase(p2, 14),
            },
        ]

    prompts = []
    for idx, sl in enumerate(slides, start=1):
        prompt = (
            f"3:4 竖版中文【3张连环故事图 · 第 {idx}/3 幕（{sl['label']}）】，适合小红书与朋友圈连滑阅读。画风：{style_desc}。\n"
            f"角色与场景连续性锚点：{anchor}。\n"
            f"本幕满画幅故事画面：{sl['scene']}。\n"
            f"画面底部或留白处仅保留一句极简电影字幕风格短句：「{sl['caption']}」"
            f"{'（画面右上角可放极小页码 0' + str(idx) + '/03）'}。\n"
            f"{('第3幕角落极小字署名：' + footer + '。') if (idx == 3 and footer) else ''}{fictional_note}\n"
            "这是连环故事的其中一帧电影/绘本画面，绝不要画成干货知识卡、01/02/03 列表或纯文字排版页。\n"
            f"{ANTI_INFOCHART_RULE}"
        )
        prompts.append((sl["label"], sl["caption"], prompt))
    return prompts


def _render_one_image(tenant, selection, prompt, width=1080, height=1440):
    tmp_dir = DATA / tenant / "knowledge_cards" / f".work-{ident()}"
    try:
        model_poster.render_draft(
            tmp_dir,
            selection,
            prompt,
            original=None,
            output={"width": width, "height": height, "dpi": 144},
        )
        generated = tmp_dir / "model-poster.png"
        if not generated.is_file():
            raise ValueError("生图模型未返回成品图片。")
        kcid = ident()
        out_dir = DATA / tenant / "knowledge_cards"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{kcid}.png"
        shutil.move(str(generated), str(out_path))
        return kcid, f"/api/agent/knowledge-cards/{kcid}"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def render_with_model(tenant, card, kind, profile=None, theme=None, *, cost=0, route=None):
    """Generate any of the 5 story-driven visual formats using the super-admin configured image model."""
    route = route or active_image_route()
    if route is None:
        return None
    norm_kind = knowledge_visuals.normalize_format(kind)
    if norm_kind not in MODEL_KNOWLEDGE_KINDS:
        norm_kind = knowledge_visuals.STORY_SINGLE
    resolved_theme = knowledge_visuals.normalize_theme(norm_kind, theme)

    channel, cfg = route
    content = knowledge_visuals.card_content(card)
    profile = dict(profile or {})
    kit = profile.get("brandKit") or {}
    if kit.get("name"):
        profile["name"] = kit["name"]
    industry = (profile.get("industry") or "").strip()
    shop = (profile.get("name") or "").strip()
    story = _story_plan(content, norm_kind, industry, shop)

    width, height = 1080, 1440
    selection = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])

    _WORLD_SCENE_MOODS = {
        "cobalt_zine": "鲜明清透的克莱因钴蓝与明黄杂志波普色块，干净浅冰蓝背景配深靛蓝线条与亮眼撞色细节",
        "coral_pop": "明快活泼的珊瑚橘粉与薄荷绿杂志波普色调，清爽奶油白与饱和暖橘形成生动视觉张力",
        "midnight_cosmos": "深邃电影感午夜靛蓝与星海暗调背景，配温暖琥珀金局部聚光灯打亮人物与实物主体",
        "violet_studio": "摩登轻盈的雾紫丁香与莓果粉创意画室色调，柔紫底色与明快暖黄点缀出时尚设计感",
        "sunlit_citrus": "元气明亮的柠檬黄、柑橘橙与清透青绿活力色调，通透高饱和日光感一眼抓眼",
        "nordic_teal": "清爽高级的北欧松石青、海盐蓝白磁砖与极简冷灰空间，点缀一抹赤陶橘形成冷暖高级对比",
        "espresso_amber": "醇厚质感焦糖琥珀与深烘焙暖棕影调，配克制鼠尾草青与暖斜光拉出层次",
        "terracotta_film": "复古胶片赤陶红与暗孔雀蓝对比影调，浓烈温暖且自带电影剧照高级颗粒感",
        "obsidian_gold": "深炭黑与香槟金高级暗黑杂志质感，冷暗背景用一束精准暖金侧光照亮实物肌理",
        "botanical_fresh": "清澈通透的森系草本青绿与白昼自然光，点缀鲜活橘色调避免沉闷",
    }

    wid, world = knowledge_visuals.choose_color_world(
        content, resolved_theme, industry=industry, kind=norm_kind
    )

    def directed(prompt):
        mood = _WORLD_SCENE_MOODS.get(wid, f"契合主题的「{world['name']}」色调")
        prompt += (
            f"\n【视觉色彩体系】不要千篇一律使用米黄色或墨绿色背景！本次采用「{world['name']}」视觉色域：{mood}；"
            "让环境墙面、道具材质、光影冷暖与标签色块统一呼应此色域（色号与色域名不要印在画面里）。"
        )
        if resolved_theme == "illustration" and kit.get("color") and kit["color"].lower() != "#315744":
            prompt += f"\n可用品牌色 {kit['color']} 做极小面积局部道具点缀。色号不印在画面里。"
        return (prompt + "\n只用主题有依据的物件，保留真实比例与材质。"
                "用动作或局部特写解释差别，背景只保留必要的场景线索，主角与文字分区。"
                "不要印制作指令、格式名称、风格名称或虚构品牌。不得杜撰数据、价格或结论。"
                "以下资料只用于校正画面，禁止改变其中的数值、单位、否定词及适用条件。"
                + " / ".join(content["points"]))

    if norm_kind == knowledge_visuals.STORY_SERIES:
        slide_prompts = _build_series_prompts(content, profile, resolved_theme, story)
        pages = []
        for idx, (label, caption, prompt) in enumerate(slide_prompts, start=1):
            kcid, url = _render_one_image(tenant, selection, directed(prompt), width, height)
            pages.append({
                "id": kcid,
                "index": idx,
                "label": label,
                "headline": caption or content["title"],
                "imageUrl": url,
            })
        first = pages[0]
        return {
            "id": first["id"],
            "imageUrl": first["imageUrl"],
            "theme": resolved_theme,
            "colorWorld": wid,
            "colorWorldLabel": world["name"],
            "styleLabel": knowledge_visuals.STYLE_LABELS[resolved_theme],
            "format": norm_kind,
            "formatLabel": FORMAT_LABELS[norm_kind],
            "headline": content["title"],
            "width": width,
            "height": height,
            "renderMode": "model",
            "model": cfg["model"],
            "provider": cfg["provider"],
            "cost": int(cost or 0),
            "pages": pages,
        }

    prompt = _build_single_prompt(content, norm_kind, profile, resolved_theme, story)
    kcid, url = _render_one_image(tenant, selection, directed(prompt), width, height)
    return {
        "id": kcid,
        "imageUrl": url,
        "theme": resolved_theme,
        "colorWorld": wid,
        "colorWorldLabel": world["name"],
        "styleLabel": knowledge_visuals.STYLE_LABELS[resolved_theme],
        "format": norm_kind,
        "formatLabel": FORMAT_LABELS[norm_kind],
        "headline": content["title"],
        "width": width,
        "height": height,
        "renderMode": "model",
        "model": cfg["model"],
        "provider": cfg["provider"],
        "cost": int(cost or 0),
    }
