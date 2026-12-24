"""One request, a shared creative brief, and independently recoverable deliveries."""
import copy
import json
import re
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from flask import abort, jsonify, send_file
from itsdangerous import BadSignature

from .visual_subject import UPLOAD_MESSAGE, needs_original
from .campaign import COPY_QUOTE, LOCKED, OFFER, public_evidence, published_text, storyboard
from .creative import copy_inputs, promotion_terms
from .film_edit import downloadable_edit
from .copy_choices import apply_choice, poster_for_copy, recipe_option, selected_copy
from .design import visual_requests
from . import model_poster, pricing, work_history, wallet, commerce
from .catalog_photos import SHOP_PAGES, PIXELS, clean_listing_copy, prepare_page
from .skill_catalog import ROLE_NAMES, SKILLS
from .reference_assets import study
from . import montage
from .design import choose_style, layout_alternative
from .formats import output_spec, RATIOS
from .product_bundle import qualified_cutout, saved_brand
from .prompt_agent import direct_photo, apply_poster_layout, optimize
from .skill_library import attach, effective_versions
from .store import DATA, db, dump, ident, now

LABELS = {"copy": "推广文案", "poster": "营销海报", "hero": "商品主图", "benefit": "卖点图", "scene": "场景图", "white": "白底图", "cover": "小红书封面", "detail": "卖点展开页", "closing": "收尾页", "campaign": "活动海报", "price": "价格图", "banner": "活动横幅", "announcement": "直播预告", "livecover": "直播封面", "livebackground": "直播背景", "overlay": "透明贴片", "motion": "九秒商品短片", "box": "包装盒样机", "bag": "手提袋样机", "card": "品牌卡样机"}


def route_request(brief):
    positive = visual_requests(brief).lower()
    # Reserved capabilities never silently become a generic, billed poster.
    if re.search(r"建站|网站|网页|app\s*界面|角色设定|三视图|多角度|视频重制", positive):
        return {"unsupported": "这项需求需要额外素材或尚未接入的制作能力。可以先描述要做的海报、上新组图或九秒商品短片。"}
    only_copy = bool(re.search(r"(?:只|仅).{0,5}(?:文案|文字)", positive))
    video = bool(re.search(r"视频|短片|短视频|动态海报", positive)) and not only_copy
    brand_set = bool(re.search(r"品牌(?:识别|物料套[装包]|物料套图|规范卡|应用卡|横幅)|品牌物料", positive))
    image_words = brand_set or bool(re.search(r"海报|主图|卖点图|场景图|白底图|图片|组图|图文|知识卡|信息图|上新|上架|新品|封面|横幅|素材包|详情页|详情长[图页]|列表套图|商品列表图|电商套图", positive))
    pictures = not only_copy and (not video or image_words)
    if not image_words and re.search(r"(?:只|仅).{0,5}(?:视频|短片)", positive):
        pictures = False
    if re.search(r"文案|推广语", positive) and not image_words and not video:
        pictures = False
    single = bool(re.search(r"一张|单张|(?:只|仅).{0,5}(?:海报|封面)", positive))
    workflow, roles = None, []
    if pictures:
        if brand_set:
            workflow = "brand"
            named = [role for word, role in (("规范卡", "guideline"), ("应用卡", "brandcard"), ("横幅", "brandbanner")) if word in positive]
            roles = named if named and not re.search(r"套|整组|整组品牌", positive) else list(SKILLS[workflow]["roles"])
        elif re.search(r"详情页|详情长[图页]", positive):
            workflow = "detail_page"
            roles = list(SKILLS[workflow]["roles"])
        elif re.search(r"(?:商品|电商|上架|平台|亚马逊)(?:列表)?套图|列表套图|商品列表图|listing\s*(?:图|images)", positive):
            workflow = "ecommerce_listing"
            roles = list(SKILLS[workflow]["roles"])
        elif "样机" in positive:
            workflow, roles = "mockup", ["box", "bag", "card"]
        elif "直播" in positive:
            workflow, roles = "live", ["announcement", "livecover", "livebackground", "overlay"]
        elif re.search(r"促销|优惠|折扣|满减", positive):
            workflow, roles = "promotion", ["campaign"] if single else ["campaign", "price", "banner"]
        elif "小红书" in positive or re.search(r"系列图文|(?:[2-9]|两|三|四|五|多)张.{0,10}(?:图文|知识卡)|swiss.{0,6}图文", positive):
            workflow, roles = "social", ["cover"] if single else ["cover", "detail", "closing"]
        elif not single and re.search(r"上新|上架|新品|素材包|一套", positive):
            workflow, roles = "launch", ["hero", "benefit", "scene"]
        elif any(word in positive for word in ("主图", "卖点图", "场景图", "白底图")):
            workflow = "launch"
            roles = [role for word, role in (("主图", "hero"), ("卖点图", "benefit"), ("场景图", "scene"), ("白底图", "white")) if word in positive]
        elif "横幅" in positive or "banner" in positive:
            roles = ["banner"]
        else:
            roles = ["poster"]
    if video:
        roles.append("motion")
    return dict(workflow=workflow, roles=["copy", *roles])


def factual_lines(brief, extra, profile):
    """Keep user-provided product facts, excluding requests and sample instructions."""
    values = []
    for text, confirmed in ((profile.get("facts", ""), True), (extra, True), (brief, False)):
        for clause in re.split(r"[。；;\n，,]", COPY_QUOTE.sub("", public_evidence(text))):
            # Canvas dimensions are a delivery requirement, never a product specification.
            clause = PIXELS.sub("", clause)
            clause = clause.strip(" ·")
            if not clause or LOCKED.search(clause):
                continue
            if re.search(r"不要|别写|禁止|不提|假设|例如|比如|参考价|未确认|待定", clause):
                continue
            if re.search(r"(?:做|制作|生成|帮我|设计|需要|来一|输出|配一).*(?:海报|视频|短片|组图|文案|素材|封面)", clause):
                continue
            if re.search(r"(?:秒|[:：]\d+|像素|分辨率|画幅).*(?:短片|视频|海报|组图)|^(?:横版|竖屏|方形|\d+[:：]\d+)$", clause):
                continue
            if not confirmed and re.search(r"策划|做一份|写一[条份封段]|设计一[次份张]|做[一张套].*(?:宣传|海报|视频|邀约)|面向.*(?:宣传|内容)|请勿|给.*做|仅要|只要|做促销", clause):
                continue
            if confirmed or OFFER.search(clause) or promotion_terms(clause) or re.search(r"\d|搭配|材质|配料|成分|可拆|冲调|尺寸|规格|开播|仅限|不与|售后|保修|口味|适用|不限|全店|全场|同享|不叠加|无其他限制|今天|明天|本周|周末|长期|买.{1,4}送", clause):
                values.append(clause)
    return list(dict.fromkeys(values))


def coordinate(services, c, tenant, v, *, agent_context=None):
    if v.get("recipeId") and v.get("deliveryMode") is None:
        v = {"ratio": "portrait", **v, "deliveryMode": "image"}
    brief, extra = services["string"](v.get("brief"), 1200), services["string"](v.get("facts"), 400)
    if len(brief) < 2:
        raise ValueError("请用一句话描述想推广什么、希望得到什么。")
    knowledge = (agent_context or {}).get("knowledgeVisual")
    route = dict(workflow=None, roles=["copy", "motion"]) if knowledge else route_request(brief)
    mode = v.get("deliveryMode")
    if v.get("shotClips") and (mode != "video" or knowledge):
        raise ValueError("实拍镜头用于商品短片。")
    if v.get("recipeId") and mode == "video":
        raise ValueError("这张样张用于制作海报，请选择图文。")
    if mode is not None and mode not in ("image", "video"):
        raise ValueError("请选择图文或视频。")
    count = v.get("imageCount", 1)
    if mode and (type(count) is not int or count not in (1, 2) or v.get("ratio") not in RATIOS):
        raise ValueError("请选择有效的数量和画幅。")
    if route.get("unsupported"):
        return dict(ready=False, message=route["unsupported"], questions=[])
    requested_pack = (route["workflow"] in SHOP_PAGES | {"brand"} or
                      route["workflow"] in ("launch", "promotion", "social") and
                      bool(re.search(r"套(?:图|物料|装)|一套|组图|系列图文|(?:[2-9]|两|三|四|五|多)张.{0,10}(?:图文|知识卡)|素材包|主图.{0,8}卖点图|价格图.{0,8}横幅", visual_requests(brief))))
    if mode and not (mode == "image" and requested_pack):
        route = dict(workflow=None, roles=["copy", "motion"] if mode == "video" else ["copy", "poster", "alternate"][:count + 1])
    if agent_context is not None and agent_context["kind"] == "copy":
        route = dict(workflow=None, roles=["copy"])
    asset_id = services["string"](v.get("asset"), 60)
    profile = (agent_context["profile"] if agent_context is not None else
               json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0]))
    kit = saved_brand(c, tenant)
    if route["workflow"] == "brand":
        sources = visual_requests(brief + "。" + extra)
        named = re.search(r"(?:品牌名(?:称)?|品牌叫)(?:叫|为|是|用|[：:])?\s*[「“\"]?([^」”\"，,。；;\n]{1,30})", sources)
        palette = re.search(r"(?:品牌(?:主)?色|主色)(?:用|为|是|[：:])?\s*(#[0-9a-fA-F]{6})(?![0-9a-fA-F])", sources)
        if named and named[1].strip() != kit.get("name"):
            kit = {"name": named[1].strip()}
        kit = {**kit, "name": kit.get("name") or profile.get("name", ""), "color": palette[1] if palette else kit.get("color", "")}
        if not kit["name"] or not kit["color"]:
            return dict(ready=False, message="请补充品牌名和主色，例如「品牌名为弦声，品牌色 #945138」，也可以使用已保存的品牌规范。", questions=[])
        asset_id = asset_id or kit.get("logo", "")
    asset = json.loads(services["owner"](c, "asset", asset_id, tenant)["info"]) if asset_id else {}
    if agent_context and not knowledge and mode == "video" and not asset and re.search(r"商品图|单图带货|带货(?:短)?视频", brief):
        return dict(ready=False, message="请上传这件商品的照片，我会用原图编排镜头和口播。", questions=[])
    roles = list(route["roles"])
    visual = roles != ["copy"]
    fidelity = visual and not knowledge and services["FIDELITY"].search(brief)
    confirmed = v.get("assetConfirmed") is True
    if not asset and (fidelity or route["workflow"] in {"brand", "launch", "mockup", "live", *SHOP_PAGES}):
        return dict(ready=False, message="请上传能看清商品外观与标识的照片。", questions=[])
    if visual and asset.get("risk"):
        message = asset["detail"]
        if mode == "video":
            message = "原图不够清楚，请对焦商品细节，补拍一张光线均匀的近照。"
        return dict(ready=False, message=message, questions=[], action="review-asset")
    if visual and (fidelity or v.get("identityRegion")) and not (v.get("identityRegion") and confirmed):
        return dict(ready=False, message="请核对商品素材，框选要保真的标识或包装文字并确认。", questions=[], action="review-asset")
    if visual and v.get("assetMode") != "original" and asset.get("action") == "主体抠图" and not asset.get("suppliedTransparency") and not confirmed:
        return dict(ready=False, message="请核对抠图轮廓，或直接使用原图继续。", questions=[], action="review-asset", allowOriginal=True)
    lines = factual_lines(brief, extra, profile)
    facts = "；".join(lines)
    questions = []
    if route["workflow"] in SHOP_PAGES and not lines:
        questions.append("请补充这款商品的一项已确认细节、用途或规格，供卖点和选购资料使用。")
    if not knowledge and (route["workflow"] == "promotion" or re.search(r"促销|优惠|折扣|满减", visual_requests(brief))):
        if not OFFER.search(facts) and not re.search(r"[￥¥]\s*\d|买.{1,4}送|满.{1,6}减", facts):
            questions.append("请补充实际价格或优惠内容。")
        time_source = facts + " " + visual_requests(brief)
        if not re.search(r"\d+月\d+日|\d{4}[-/]\d|周[一二三四五六日末]|今天|明天|本周|长期", time_source):
            questions.append("请补充活动有效期。")
        needs_terms = (
            agent_context is None
            or bool(re.search(r"满减|折扣|打折|买.{1,3}送|优惠券|半价", visual_requests(brief)))
        )
        if needs_terms and not re.search(r"仅限|适用|不限|全店|全场|不与|同享|不叠加|无其他限制|每[人位桌单]限|提前|需预约|限购", facts):
            questions.append("请补充适用条件，没有额外限制也可说明。")
    if route["workflow"] == "live" and not re.search(r"\d{1,2}[:：]\d{2}|\d{1,2}点", facts):
        questions.append("请补充直播日期、开播时间与直播内容。")
    if questions:
        return dict(ready=False, message="补充这些信息后，就可以开始制作。", questions=questions[:1] if mode else questions)
    if kit.get("logo"):
        services["owner"](c, "asset", kit["logo"], tenant)
    cutout = False
    asset_mode = "original"
    if asset and v.get("assetMode") != "original":
        asset["path"] = DATA / tenant / "assets" / asset_id / "subject.png"
        cutout = qualified_cutout(asset, confirmed or bool(asset.get("suppliedTransparency")))
        if not cutout and v.get("assetMode") == "cutout":
            return dict(ready=False, message="抠图轮廓不完整，请改用原图或重新上传。", questions=[])
        if cutout:
            asset_mode = "cutout"
        elif asset["file"] == "adjusted.png":
            asset_mode = "processed"
    if "white" in roles and not cutout:
        return dict(ready=False, message="制作白底图需要合格的透明底商品图，请更换图片；也可以先制作主图、卖点图或海报。", questions=[])
    if route["workflow"] == "ecommerce_listing" and "白底" in visual_requests(brief) and not cutout:
        return dict(ready=False, message="你指定了白底主图，请提供已确认的透明商品图，或改为保留实拍背景。", questions=[])
    if route["workflow"] == "launch" and cutout and all(role in roles for role in ("hero", "benefit", "scene")) and "white" not in roles:
        roles.insert(roles.index("scene") + 1, "white")
    common_request = dict(
        brief=brief, facts=facts, kind="poster" if visual else "copy", asset=asset_id,
        assetMode=asset_mode, assetConfirmed=confirmed or bool(asset.get("suppliedTransparency") and not fidelity and not v.get("identityRegion")),
        identityRegion=v.get("identityRegion"), visualDetail=v.get("visualDetail") if visual else None,
        ratio=v["ratio"] if mode else "portrait", resolution=1080,
        promotedItem=v.get("promotedItem"), businessGoal=v.get("businessGoal"),
        lettering=v.get("lettering") or ("auto" if v.get("recipeId") else "off"), posterStyle=v.get("posterStyle") or "auto",
        fontId=v.get("fontId") or kit.get("font") or "profile",
        topicId=v.get("topicId"), source=v.get("source"), reference=v.get("reference"),
        recipeId=v.get("recipeId"),
    )
    if v.get("references") and mode == "video":
        raise ValueError("图片风格、配色与构图参考用于图文作品。")
    refs = study(c,tenant,v.get("references"),services["owner"])
    style = next((r["styleProfile"] for r in refs if r["role"] == "style"), None)
    if refs and not style and visual and not v.get("recipeId"):
        common_request["posterStyle"] = "photo-grid"
    base = services["plan_spec"](c, tenant, common_request, original_photo=True, agent_profile=profile if agent_context is not None else None)
    if v.get("videoReference"):
        if mode != "video":
            raise ValueError("视频节奏参考用于短片创作。")
        row = services["owner"](c, "video_reference", v["videoReference"], tenant)
        base["plan"]["videoReference"] = dict(id=row["id"], name=row["name"], authorized=True,
                                              **json.loads(row["analysis"]))
    if refs and not style and visual:
        base["plan"]["references"] = refs
        base["plan"]["design"]["photoLayout"] = next((r["layout"] for r in refs if r["role"]=="layout"), "framed")
        base["plan"]["layoutOverride"] = True
    if kit.get("name"):
        base["plan"]["profile"]["name"] = kit["name"]
    # Local creative director writes one brief; the text and visual stages share it.
    optimize(base, infer=False)
    product = base["plan"]["promptBrief"]["reading"]["product"]
    cp = copy_inputs(base["plan"])
    cp["body"] = "；".join(lines)
    promotion = route["workflow"] == "promotion" or bool(re.search(r"半价|买.{1,4}送", visual_requests(brief)))
    if promotion and not cp["offer"]:
        cp["offer"] = "；".join(line for line in lines if re.search(r"半价|买.{1,4}送", line))
    cp["review"] = "文案、画面与分镜共用本次商品资料；原图像素和成品文字在导出后复检。"
    if knowledge:
        cp.update(title=knowledge["title"], body="\n".join(knowledge["points"]), cta="", terms="", offer="",
                  engine="已选科普内容", review="画面、配文和字幕共用确认的科普要点。")
    shared_id = ident()
    common = dict(id=shared_id, product=product, request=brief, facts=lines, title=cp["title"], body=cp["body"], cta=cp["cta"], terms=cp["terms"], offer=cp["offer"], concept=base["plan"].get("posterArt",{}).get("concept",""), sourceAsset=asset_id, brand=kit, roles=roles)
    specs=[]
    overrides = effective_versions(c, tenant)
    rates = pricing.current(c)
    for role in roles:
        spec=copy.deepcopy(base)
        kind="copy" if role=="copy" else "video" if role=="motion" else "poster"
        spec["kind"]=kind
        ratio="story" if kind=="video" or route["workflow"]=="live" else "landscape" if role=="banner" else "square" if route["workflow"] in ("launch","mockup") else "portrait"
        positive=visual_requests(brief)
        for pattern, requested in ((r"1[:：]1|方形", "square"),(r"3[:：]4", "portrait"),(r"9[:：]16|竖屏", "story"),(r"16[:：]9|横版", "landscape")):
            if re.search(pattern,positive): ratio=requested
        if mode:
            ratio = v["ratio"]
        if role in ("brandbanner", "banner") and requested_pack:
            ratio = "landscape"
        if route["workflow"] == "ecommerce_listing" and not re.search(r"[13-9][:：]|横版|竖屏|方形", positive):
            ratio = "square"
        spec["ratio"]=ratio
        p=spec["plan"]
        p.update(kind=kind,autoCreation=True,coordination=common,brandKit=kit)
        if kind == "copy":
            p.pop("posterRecipe", None)
            p.pop("posterOutput", None)
        if style and kind == "poster":
            p["references"] = refs
            if not p.get("posterRecipe"):
                p["design"] = choose_style(p, "photo-grid")
            p["design"]["photoLayout"] = "bleed" if style["calmArea"] > .45 else "framed"
            p["layoutOverride"] = True
        p["output"]=output_spec(kind,ratio,720 if kind=="video" else 1080)
        if mode == "video" and kind == "video":
            duration = v.get("duration", 15)
            if type(duration) is not int or duration not in (15,30,45) or duration > 15 and not commerce.subscription(c,tenant):
                raise ValueError("当前体验视频支持 15 秒。")
            p["output"]["duration"] = duration
            if v.get("shotClips"):
                p["shotClips"] = montage.bind(c, tenant, v["shotClips"], duration, services["owner"])
            if (agent_context and asset and duration == 15
                    and not re.search(r"纯配乐|只要配乐|只配乐|(?:不要|不用|无需|不加|无)(?:人声|口播|旁白|配音)|静音|无声(?:短片|视频)", brief)):
                p["productNarration"] = True
                motion = v.get("videoMotion") or "local"
                if motion not in ("local", "cinematic", "economy"):
                    raise ValueError("请选择有效的商品视频背景。")
                if motion == "economy":
                    from .video_api import economy_config
                    economy_config()
                p["videoMotion"] = motion
                common["videoMotion"] = motion
                if asset_mode == "original" and motion != "economy":
                    # Plan and render the same detail crop; never expose a local path in the quote.
                    from .shot_detail import product_detail
                    source = DATA / tenant / "assets" / asset_id / "original.png"
                    if source.is_file():
                        p["photoDetail"] = product_detail(p, source)
            elif v.get("videoMotion") == "cinematic":
                p["videoMotion"] = "cinematic"
                common["videoMotion"] = "cinematic"
            elif v.get("videoMotion") == "economy" and agent_context:
                raise ValueError("H3 经济背景用于上传商品图的 15 秒口播短片。")
        if role not in ("copy","poster","alternate"):
            p["bundleRole"]=role
        if knowledge and kind == "video":
            p["knowledgeVisual"] = knowledge
        attach(p,kind,workflow=route["workflow"], overrides=overrides)
        if kind == "video" and (cinematic_info := (p.get("skillPlan") or {}).get("cinematicAd")):
            common["cinematicPreset"] = cinematic_info["label"]
            if not p.get("videoMotion") and not p.get("shotClips"):
                p["videoMotion"] = "cinematic"
                common["videoMotion"] = "cinematic"
        # Recompile the visual brief for each output, retaining the shared facts
        # and exact copy. No model/API calls are needed for this path.
        if role == "alternate":
            spec["variant"] = 1
            if not p.get("posterRecipe"):
                p["design"] = layout_alternative(p, cp, kind)
                prev_bps = [r["spec"]["plan"]["autoBlueprint"]["id"] for r in specs
                            if r["spec"]["plan"].get("autoBlueprint")]
                if prev_bps:
                    p["usedBlueprints"] = prev_bps
            p["layoutOverride"] = True
        if route["workflow"] in SHOP_PAGES and kind == "poster":
            prepare_page(spec, route["workflow"], role, brief, lines)
        if route["workflow"] == "brand" and kind == "poster":
            p["bundleSkill"] = "brand"
        if role in ("poster", "alternate") or p.get("posterRecipe"):
            model_poster.plan_draft(spec)
        if needs_original(spec):
            return dict(ready=False, message=UPLOAD_MESSAGE, questions=[], action="upload-photo")
        optimize(spec,infer=False)
        spec["replacement"]=copy.deepcopy(cp)
        if role == "guideline":
            from .skill_catalog import brand_guideline
            spec["replacement"]["body"] = brand_guideline(kit)
        if role in ("scene","white","livebackground","box","bag","card"):
            spec["replacement"]["title"]=""
        if role=="price" and cp["offer"]:
            spec["replacement"]["title"]=cp["offer"]
        if role=="closing":
            spec["replacement"]["title"]=cp["cta"] or product
        if role=="motion":
            spec["replacement"]["storyboard"]=storyboard(p,spec["replacement"])
        clean_listing_copy(spec, spec["replacement"])
        if kind == "poster":
            apply_poster_layout(p, spec["replacement"])
        seconds = p["output"].get("duration",9)
        pricing.snapshot(spec, rates, f"video{seconds}" if kind == "video" and seconds > 15 else kind)
        label = f"{seconds} 秒商品短片" if mode == "video" and role == "motion" else "另一版海报" if role == "alternate" else (LABELS.get(role) or ROLE_NAMES[role])
        if p.get("productNarration"):
            label = f"{seconds} 秒商品口播短片"
        if knowledge and kind == "video":
            label = f"{seconds} 秒手绘科普动画"
        specs.append(dict(role=role,label=label,spec=spec))
    common["posterOutput"] = next((r["spec"]["plan"]["posterOutput"] for r in specs
                                 if r["spec"]["plan"].get("posterOutput")), None)
    if auto_bp := next((r["spec"]["plan"]["autoBlueprint"] for r in specs
                        if r["spec"]["plan"].get("autoBlueprint")), None):
        common["autoBlueprint"] = {k: auto_bp[k] for k in ("id", "name", "category", "tag", "image") if k in auto_bp}
    from . import model
    notes = ["已采用商家提供的商品图与资料。" if asset else "按已确认资料排版，未提供原图时不代配商品照片。"]
    if style and any(i["spec"]["kind"] == "poster" for i in specs):
        notes.append("海报沿用所选参考的色板与留白，风格已存入本店素材库。")
    if common.get("autoBlueprint") and not v.get("recipeId"):
        bp = common["autoBlueprint"]
        notes.append(f"已自动匹配商业版式「{bp['name']}」（{bp['tag']}），确保直接出图具备模板级排版与层级。")
    if any(row["spec"]["plan"].get("posterOutput") == "model" for row in specs):
        notes.append("海报由图像模型绘制画面与定稿文字，确认后可下载整张 PNG。")
    elif any(row["spec"]["plan"].get("posterOutput") == "art-title" for row in specs):
        notes.append("单独生成艺术标题，合成后校字。交付海报及透明标题 PNG。")
    elif any(row["spec"]["plan"].get("posterOutput") == "layered" for row in specs):
        if any(direct_photo(row["spec"]["plan"]) for row in specs) and model.route("text")["model"]:
            notes.append("模型根据选定的文案设计构图。商品用已确认的抠图，背景单独制作。" if cutout
                         else "模型根据选定的文案设计构图，保留商品原图和原景。")
        else:
            notes.append("本次按分层海报制作，保留商家上传的素材和可编辑文字。")
    elif any(row["spec"]["plan"].get("modelPoster") for row in specs):
        notes.append("同一份确认文案交付模型整张创意稿与精确分层稿，可在结果页对照。")
    if route["workflow"] in SHOP_PAGES:
        item = next(i for i in specs if i["spec"]["kind"] == "poster")
        out = item["spec"]["plan"]["output"]
        notes.append(f"{SKILLS[route['workflow']]['name']}按 {out['width']} × {out['height']} 像素导出。")
    if model.route("text")["model"]:
        notes.append("文案由后台所选模型制作，并统一用于图片和短片。")
    if "motion" in roles:
        if knowledge:
            notes = ["按科普要点逐镜绘制，交付带配乐的动画、中文字幕与可编辑分镜。"]
        elif v.get("shotClips"):
            notes.extend(f"第 {index} 镜：{shot['purpose']}" for row in specs if row["role"] == "motion"
                         for index, shot in enumerate(row["spec"]["replacement"]["storyboard"], 1) if shot.get("footage"))
        elif common.get("videoMotion") == "cinematic":
            from .video_api import supports_i2v

            preset_label = common.get("cinematicPreset") or "广告大片"
            if asset and supports_i2v(model.route("video")):
                notes.append(f"采用「{preset_label}」首帧图生视频呈现大片运镜，末镜回归商家原图清晰定版，字幕与声音独立可调。")
            else:
                notes.append(f"采用「{preset_label}」亚像素视差运镜、商业扫光与平滑叠化在本地渲染，保留原图清晰度与 BT.709 色彩。")
        elif common.get("videoMotion") == "local":
            notes.append("商品原图在本地编排运镜、字幕与声音。")
        elif common.get("videoMotion") == "economy":
            notes.append("H3 生成 9 秒动态环境，随后在本地编排成 15 秒商品口播片。")
        else:
            notes.append("视频使用所选视频接口生成动态环境，再合成商品、字幕与配乐。" if model.route("video")["model"] else "视频按确认的时长制作，合成字幕与配乐。")
        if any(row["spec"]["plan"].get("productNarration") for row in specs):
            notes.append("确认三镜台词后逐镜配音，字幕跟随实际发声，剪辑包内可分别调整人声与配乐。")
    return dict(ready=True,deliveryMode=mode,title=cp["title"] or brief[:40],brief=brief,shared=common,items=specs,cost=sum(pricing.quoted_cost(row["spec"]) for row in specs),notes=notes)


def register(app, services):
    owner, tenant, quotes = services["owner"], services["reqtenant"], services["quotes"]
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS creative_run(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,request_key TEXT NOT NULL,title TEXT NOT NULL,brief TEXT NOT NULL,plan TEXT NOT NULL,items TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(tenant,request_key))")

    def details(c,row):
        items=[]
        for item in json.loads(row["items"]):
            job=owner(c,"job",item["job"],row["tenant"])
            if work_history.hidden(c,job["work"]):
                continue
            spec=json.loads(job["spec"])
            base=f"/api/works/{job['work']}/v/{job['version']}"
            done=job["state"]=="complete"
            if done:
                cp = json.loads(c.execute("SELECT copy FROM version WHERE work=? AND n=?",
                                          (job["work"], job["version"])).fetchone()[0])
            else:
                cp = json.loads(job["copy_checkpoint"]) if job["copy_checkpoint"] else spec["replacement"]
            proof = cp.get("merchantOfferProof") if done and spec["kind"] == "video" else None
            readback = None
            if proof:
                readback = dict(poster=" ".join(line["text"] for line in proof["poster"]["readback"]),
                                spoken=proof["spoken"], post=proof["post"], subtitles=proof["srt"],
                                burned=" ".join(line["text"] for cue in proof["burnedCaptions"] for line in cue["readback"]))
            items.append({**item, "stage":job["stage"], "cost":job["cost"], "promptEngine":spec["plan"].get("promptBrief", {}).get("engine"),
                          "sourceLabel": cp.get("sourceLabel") if done else "",
                          "offerReadback": readback, "version":job["version"],
                          "titleLayer": base + "/title-layer" if done and cp.get("titleArtReview") and (DATA / row["tenant"] / "works" / job["work"] / str(job["version"]) / "title-layer.png").is_file() else None,
                          "titleArtReview": cp.get("titleArtReview") if done else None,
                          "modelPoster": base + "/model-poster" if done and cp.get("modelPosterEngine") else None,
                          "modelPosterReview": cp.get("modelPosterReview") if done else None,
                          "offerPoster": base + "/offer-poster" if done and spec["kind"] == "video" and cp.get("merchantOfferProof") else None,
                          "post": base + "/post" if done and spec["kind"] == "video" else None,
                          "subtitles": base + "/subtitles" if done and spec["kind"] == "video" and (cp.get("narration") or spec["plan"].get("knowledgeVisual")) else None,
                          "directions":spec["plan"].get("promptBrief", {}).get("prompts", {}),
                          "copyEngine":cp.get("engine") if cp else None, "kind":spec["kind"],"state":job["state"],"copyReady":bool(job["copy_checkpoint"]),"error":job["error"],"work":job["work"],"preview":base+"/poster" if done and spec["kind"]!="copy" else None,"video":base+"/video" if done and spec["kind"]=="video" else None,"text":published_text(cp, "moment" in spec["plan"]) if done and spec["kind"]=="copy" else None,"download":base+"/download" if done else None})
        complete=bool(items) and all(i["state"]=="complete" for i in items)
        return dict(id=row["id"],requestKey=row["request_key"],title=row["title"],brief=row["brief"],created=row["created"],items=items,complete=complete,active=any(i["state"] in ("queued","running") for i in items),download=f"/api/creations/{row['id']}/download",summary=json.loads(row["plan"]))

    @app.post("/api/creations/plan")
    def auto_preview():
        t=tenant()
        with db() as c:
            result=coordinate(services,c,t,services["body"]())
        if not result["ready"]:
            return jsonify(result)
        quote = {"autoCreation": True, "tenant": t, **result}
        token = quotes.dumps(quote)
        from .analytics_events import record_quote
        record_quote(t, "quick")
        poster = poster_for_copy(quote)
        return jsonify(ready=True, requiresCopyChoice=poster is not None, title=result["title"], cost=result["cost"],
                       deliveries=[dict(label=i["label"], kind=i["spec"]["kind"]) for i in result["items"]],
                       autoBlueprint=result["shared"].get("autoBlueprint"),
                       notes=result["notes"], recipeChoice=recipe_option(quotes, token, poster), quote=token)

    @app.post("/api/creations")
    def auto_create():
        t,v=tenant(),services["body"]()
        if str(v.get("requestKey", "")).startswith("agent:"):
            raise ValueError("此标识用于对话任务。")
        return jsonify(submit(t, v))

    def submit(t, v, *, locked_copy=None, on_reserve=None, agent_task=None):
        key=services["string"](v.get("requestKey"),90)
        if not key: raise ValueError("缺少请求标识，请刷新后重试。")
        with db() as c:
            old = c.execute("SELECT * FROM creative_run WHERE tenant=? AND request_key=?", (t, key)).fetchone()
            if old:
                return details(c, old)
            try:
                q = quotes.loads(v.get("quote", ""), max_age=1800)
            except BadSignature:
                raise ValueError("方案已过期，请稍后重新开始创作。")
            if not q.get("autoCreation") or q["tenant"] != t:
                abort(403)
            if type(v.get("confirmedCost")) is not int or v["confirmedCost"] != q["cost"]:
                raise ValueError("创作费用已更新，请查看按钮旁的积分后重试。")
            services["enough"](c, t, q["cost"])
            visuals = [e["spec"] for e in q["items"] if e["spec"]["kind"] != "copy"]
            if any(needs_original(s) for s in visuals):
                raise ValueError(UPLOAD_MESSAGE)
            if locked_copy is not None or any(s["kind"] == "poster" for s in visuals):
                chosen = locked_copy if locked_copy is not None else selected_copy(quotes, v)
                copy_fields = {k: chosen[k] for k in ("title", "body", "cta", "offer", "terms")}
                q["shared"].update(copy_fields)
                q["title"] = chosen["title"]
                for entry in q["items"]:
                    spec = entry["spec"]
                    spec["plan"]["coordination"].update(copy_fields)
                    apply_choice(spec, chosen)
            visual_spec = next((s for s in visuals if s["kind"] == "video"), next(iter(visuals), None))
            if visual_spec and visual_spec["asset"]:
                owner(c, "asset", visual_spec["asset"], t)
        if visual_spec and visual_spec["plan"].get("productNarration"):
            if visual_spec["plan"].get("videoMotion") == "economy":
                from .video_api import economy_config
                economy_config()
            from .film_voice import ensure_available
            ensure_available()
        if visual_spec and visual_spec["asset"]:
            services["preflight"](visual_spec, DATA / t / "assets")
            if review := visual_spec["plan"].get("sourceReview"):
                for entry in q["items"]:
                    entry["spec"]["plan"]["sourceReview"] = review
        ids = []
        with db(True) as c:
            old = c.execute("SELECT * FROM creative_run WHERE tenant=? AND request_key=?", (t, key)).fetchone()
            if old:
                return details(c, old)
            services["enough"](c, t, q["cost"])
            if any(i["spec"]["plan"]["output"].get("duration",9) > 15 for i in q["items"]) and not commerce.subscription(c,t):
                raise ValueError("当前套餐不支持所选短片时长，请重新报价。")
            services["check_topic"](c, t, q["items"][0]["spec"]["plan"].get("topic"))
            rid=ident(); items=[]
            if on_reserve:
                on_reserve(c, rid)
            for entry in q["items"]:
                spec=entry["spec"]
                if agent_task:
                    spec["plan"]["agentTask"] = agent_task
                spec["plan"]["creationRun"]=rid
                for ref in spec["plan"].get("references",[]):
                    owner(c,"asset",ref["id"],t)
                if spec["asset"]:
                    owner(c, "asset", spec["asset"], t)
                jid,wid=ident(),ident()
                c.execute("INSERT INTO job(surface,id,tenant,request_key,spec,state,cost,work,version,error,created)VALUES(current_surface(),?,?,?,?,?,?,?,?,?,?)",(jid,t,f"auto:{rid}:{entry['role']}",dump(spec),"queued",pricing.quoted_cost(spec),wid,1,None,now()))
                items.append(dict(job=jid,role=entry["role"],label=entry["label"]))
                wallet.reserve_production(c,t,jid,pricing.quoted_cost(spec))
                ids.append(jid)
            summary=dict(product=q["shared"]["product"],facts=q["shared"]["facts"],cost=q["cost"],notes=q["notes"])
            c.execute("INSERT INTO creative_run VALUES(?,?,?,?,?,?,?,?)",(rid,t,key,q["title"],q["brief"],dump(summary),dump(items),now()))
            result=details(c,owner(c,"creative_run",rid,t))
        for jid in ids: services["pool"].submit(services["produce"],jid)
        return result

    @app.get("/api/creations")
    def auto_listing():
        t=tenant()
        with db() as c:
            return jsonify([entry for row in c.execute("SELECT * FROM creative_run WHERE tenant=? ORDER BY created DESC,rowid DESC LIMIT 30",(t,)).fetchall() if (entry := details(c,row))["items"]])

    @app.get("/api/creations/<id>")
    def auto_detail(id):
        with db() as c: return jsonify(details(c,owner(c,"creative_run",id,tenant())))

    @app.get("/api/creations/<id>/download")
    def auto_download(id):
        t=tenant(); stream=BytesIO()
        with db() as c:
            row=owner(c,"creative_run",id,t); result=details(c,row)
            if not result["complete"]: raise ValueError("请等待全部成品完成，失败项可以单独重试。")
            with ZipFile(stream,"w",ZIP_DEFLATED) as archive:
                for n,item in enumerate(result["items"],1):
                    job=owner(c,"job",item["job"],t)
                    folder=DATA/t/"works"/job["work"]/str(job["version"])
                    name={"copy":"copy.txt","poster":"poster.png","video":"video.mp4"}[item["kind"]]
                    path=folder/name
                    if not path.is_file(): raise ValueError("成品文件缺失，请联系管理员恢复。")
                    archive.write(path,f"{n:02d}-{item['label']}{path.suffix}")
                    if item.get("titleLayer"):
                        archive.write(folder/"title-layer.png", f"{n:02d}-{item['label']}-透明标题.png")
                    if item.get("modelPoster"):
                        archive.write(folder/"model-poster.png",f"{n:02d}-{item['label']}-模型创意稿.png")
                    for optional in ("offer-poster.png","copy.txt","captions.srt","edit.zip","open-design.zip") if item["kind"]=="video" else ():
                        source = downloadable_edit(folder/optional) if optional == "edit.zip" else folder/optional
                        if source.is_file():
                            archive.write(source, f"{n:02d}-{item['label']}-{optional}")
                    c.execute("""INSERT INTO downloads VALUES(?,?,1)
                                 ON CONFLICT(work,n) DO UPDATE SET count=count+1""",
                              (job["work"], job["version"]))
        stream.seek(0)
        return send_file(stream,mimetype="application/zip",as_attachment=True,download_name="创作成品.zip")

    return submit, details
