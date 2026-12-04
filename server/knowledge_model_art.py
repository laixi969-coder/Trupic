"""Super-admin image-model rendering for illustrated knowledge cards, 4-panel comics, and diagrams."""

import shutil
from tempfile import TemporaryDirectory

from . import knowledge_visuals, model, model_poster
from .store import DATA, ident

MODEL_KNOWLEDGE_KINDS = frozenset(
    ("knowledge_card", "knowledge_comic", "knowledge_diagram")
)

FORMAT_LABELS = {
    "knowledge_card": "手绘干货卡",
    "knowledge_comic": "四格漫画",
    "knowledge_diagram": "手绘图解",
}

THEME_PALETTES = {
    "paper": "暖米色手账纸底、深墨绿手绘勾线、柔和鼠尾草绿与浅暖木色水彩上色，干净有杂志质感",
    "warm": "暖杏奶油纸底、焦糖暖棕手绘勾线、柔和暖橘与浅鹅黄水彩点缀，亲切烟火气十足",
    "slate": "清爽浅雾蓝白纸底、深灰蓝钢笔线条、淡青灰与柔和米黄水彩点缀，清透耐看",
}


def active_image_route():
    """Return the super-admin configured image generation (channel, cfg), or None if unconfigured."""
    try:
        return model_poster.connection(False)
    except Exception:
        return None


def credit_cost(rates, kind):
    """Return credit cost for a knowledge visual kind based on super-admin model config & tariff."""
    if kind in MODEL_KNOWLEDGE_KINDS and active_image_route() is not None:
        return int((rates or {}).get("poster", 4))
    return 0


def _story_plan(content, kind, industry, shop):
    """Use the configured text model (when available) to write vivid concrete scene descriptions."""
    if not model.engine_name():
        return None
    title = content["title"]
    question = content["question"]
    points = content["points"][:3]
    try:
        if kind == "knowledge_comic":
            instruction = (
                "你是擅长画生活化四格科普漫画的脚本师。把商家科普知识点改编成【四格剧情漫画】脚本，"
                "必须有真实的人物互动、表情反转和具体实物道具（如烤肉串、黑啤泡沫、拉格气泡、4-6度冰杯、茶叶罐等，绝不要画无关的放大镜/笔记本）。"
                "返回 JSON：{panels:[{scene, bubble}]}，恰好 4 格："
                "第1格：顾客踩坑或疑惑的生动场景；第2-3格：老板或行家现场展示对比要点；第4格：顾客恍然大悟开心总结。"
                "每格 scene 用中文写清画面主体、人物表情和具体道具（25-45字）；"
                "每格 bubble 是一句极简对话气泡文字（6-14个汉字，必须简短清晰便于画面准确渲染汉字）。"
            )
            res, _ = model.ask(
                instruction,
                {"行业": industry or "本地门店", "店名": shop, "标题": title, "顾客痛点": question, "核心要点": points},
                500,
            )
            panels = res.get("panels") if isinstance(res, dict) else None
            if isinstance(panels, list) and len(panels) >= 4:
                cleaned = []
                for p in panels[:4]:
                    if isinstance(p, dict) and p.get("scene") and p.get("bubble"):
                        cleaned.append(
                            {
                                "scene": str(p["scene"]).strip()[:90],
                                "bubble": str(p["bubble"]).strip()[:24],
                            }
                        )
                if len(cleaned) == 4:
                    return {"panels": cleaned}
        else:
            instruction = (
                "你是擅长小红书/朋友圈手绘科普图解的美术指导。把商家知识点拆成具体可画的实物手绘场景，"
                "严禁抽象符号（不要画放大镜/笔记本/吊牌凑数），每一条都要对应具体生动的实物画面与简短中文标注。"
                "返回 JSON：{heroScene, items:[{heading, visual, caption}]}，items 数量与核心要点一致（最多3条）。"
                "heading 4-8个汉字，visual 描述具体实物手绘小插画（20-38字），caption 12-26个汉字。"
            )
            res, _ = model.ask(
                instruction,
                {"行业": industry or "本地门店", "标题": title, "痛点": question, "核心要点": points},
                500,
            )
            items = res.get("items") if isinstance(res, dict) else None
            if isinstance(items, list) and items:
                cleaned = []
                for it in items[:3]:
                    if isinstance(it, dict) and it.get("visual"):
                        cleaned.append(
                            {
                                "heading": str(it.get("heading") or "").strip()[:14],
                                "visual": str(it["visual"]).strip()[:80],
                                "caption": str(it.get("caption") or "").strip()[:40],
                            }
                        )
                if cleaned:
                    return {
                        "heroScene": str(res.get("heroScene") or "").strip()[:80],
                        "items": cleaned,
                    }
    except Exception:
        return None
    return None


def _build_prompt(content, kind, profile, theme, story):
    pal = THEME_PALETTES.get(theme) or THEME_PALETTES["paper"]
    industry = ((profile or {}).get("industry") or "").strip()
    shop = ((profile or {}).get("name") or "").strip()
    title = content["title"]
    points = content["points"][:3]
    footer = content["notice"] or (f"整理分享：{shop}" if shop else "")
    fictional_note = "角落带小字标注「虚构情景示例」。" if content.get("fictional") else ""

    if kind == "knowledge_comic":
        if story and story.get("panels"):
            panel_lines = "\n".join(
                f"第{i + 1}格画面：{p['scene']}；白色圆角气泡文字：「{p['bubble']}」"
                for i, p in enumerate(story["panels"])
            )
        else:
            fallback_bubbles = [content["question"][:16], *[p[:16] for p in points]]
            while len(fallback_bubbles) < 4:
                fallback_bubbles.append(title[:14])
            panel_lines = "\n".join(
                f"第{i + 1}格：围绕「{industry or title}」主题画出老板与顾客互动的真实生活场景与具体实物道具；白色圆角对话气泡文字：「{b}」"
                for i, b in enumerate(fallback_bubbles[:4])
            )
        return (
            f"3:4 竖版中文生活化【四格剧情漫画】海报，适合小红书和微信朋友圈分享。画风：{pal}，日式治愈手绘水彩漫画风格，粗细自然的黑色钢笔勾线，人物表情生动可爱、场景细节真实丰富。\n"
            f"顶部留白区居中排版醒目手写体中文大标题：「{title}」。\n"
            f"主体为规整的 2×2 四宫格手绘漫画框，每格之间留白干净清晰：\n"
            f"{panel_lines}\n"
            f"{('底部小字署名：' + footer + '。') if footer else ''}{fictional_note}\n"
            "严格要求：所有中文汉字笔画工整清晰、准确无错别字、无乱码、无多余英文水印；人物和道具紧扣真实消费场景，故事连贯有趣。"
        )

    if kind == "knowledge_diagram":
        if story and story.get("items"):
            item_lines = "\n".join(
                f"步骤{i + 1}【{it['heading'] or f'要点{i + 1}'}】：左侧绘制具体手绘实物插画（{it['visual']}），右侧用清晰中文排版说明「{it['caption']}」"
                for i, it in enumerate(story["items"])
            )
            hero_hint = f"顶部标题旁点缀手绘主题小插画：{story['heroScene']}。" if story.get("heroScene") else ""
        else:
            item_lines = "\n".join(
                f"要点{i + 1}：左侧绘制与「{pt}」直接相关的真实实物手绘插画（画出具体食物、饮品、器具或对比细节），右侧用清晰中文写出核心说明「{pt[:34]}」"
                for i, pt in enumerate(points)
            )
            hero_hint = ""
        return (
            f"3:4 竖版中文【手绘场景科普图解】长图，适合小红书和朋友圈收藏转发。画风：{pal}，高审美插画师手账图解风格，细腻钢笔线稿配通透水彩上色，手绘小箭头串联阅读顺序。\n"
            f"顶部标签「手绘图解」与醒目中文大标题：「{title}」。{hero_hint}\n"
            f"主体自上而下排布 {len(points)} 组图文对照模块，每组都带真实具体的手绘实物插画，禁止用无关的通用办公图标凑数：\n"
            f"{item_lines}\n"
            f"{('底部留白一行小字：' + footer + '。') if footer else ''}{fictional_note}\n"
            "严格要求：汉字清晰锐利无乱码，版面留白透气高级，插画与文字一一对应。"
        )

    # knowledge_card: illustrated editorial dry-goods card
    if story and story.get("items"):
        item_lines = "\n".join(
            f"卡片 0{i + 1}（{it['heading'] or f'要点{i + 1}'}）：文字「{it['caption']}」，配对应主题的精致手绘实物小插画（{it['visual']}）"
            for i, it in enumerate(story["items"])
        )
        hero_hint = story.get("heroScene") or f"围绕「{industry or title}」绘制一幅有生活气息的精致手绘水彩主题插画"
    else:
        item_lines = "\n".join(
            f"卡片 0{i + 1}：清晰中文要点「{pt[:34]}」，卡片右侧配与该要点直接相关的精致手绘实物小插画"
            for i, pt in enumerate(points)
        )
        hero_hint = f"围绕「{industry or title}」绘制一幅有生活气息的精致手绘水彩主题插画"
    return (
        f"3:4 竖版中文【高颜值手绘干货知识卡】，适合小红书爆款图文与微信朋友圈转发。画风：{pal}，治愈系手绘杂志插画与现代精致排版结合。\n"
        f"上方为清新主视觉区：左侧排版醒目中文大标题「{title}」与副标题「{content['question'][:28]}」，右侧绘制手绘主题场景插画（{hero_hint}）。\n"
        f"下方规整排布 {len(points)} 张圆角纸感干货卡片，带 01/02/03 编号与各自专属的手绘实物小插画：\n"
        f"{item_lines}\n"
        f"{('底部优雅小字署名：' + footer + '。') if footer else ''}{fictional_note}\n"
        "严格要求：中文文字清晰工整、零错字乱码、无多余英文水印，排版呼吸感强，实物插画生动贴题。"
    )


def render_with_model(tenant, card, kind, profile=None, theme="paper", *, cost=0):
    """Generate an illustrated knowledge card/comic/diagram using the super-admin configured image model."""
    route = active_image_route()
    if route is None:
        return None
    channel, cfg = route
    content = knowledge_visuals.card_content(card)
    industry = ((profile or {}).get("industry") or "").strip()
    shop = ((profile or {}).get("name") or "").strip()
    story = _story_plan(content, kind, industry, shop)
    prompt = _build_prompt(content, kind, profile, theme, story)

    width, height = 1080, 1440
    selection = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
    with TemporaryDirectory(prefix="trupic-kcard-") as tmp:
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
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        "id": kcid,
        "imageUrl": f"/api/agent/knowledge-cards/{kcid}",
        "theme": theme,
        "format": kind,
        "formatLabel": FORMAT_LABELS.get(kind, "手绘干货卡"),
        "headline": content["title"],
        "width": width,
        "height": height,
        "renderMode": "model",
        "model": cfg["model"],
        "provider": cfg["provider"],
        "cost": int(cost or 0),
    }
