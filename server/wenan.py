"""搭两把手 adapter for the bundled hiccai-wenan writing and review skill."""

import re
from pathlib import Path

from . import humanizer
from .campaign import LOCKED, UNSUPPORTED
from .industry_notes import promotion_for

ROOT = Path(__file__).resolve().parents[1] / ".agents/skills/hiccai-wenan"
DOCUMENT = (ROOT / "SKILL.md").read_text(encoding="utf-8")
VERSION = re.search(r"^  version: ([\d.]+)$", DOCUMENT, re.M)[1]
CORE = DOCUMENT.split("---", 2)[2].strip()
FORMATS = dict(
    re.findall(
        r"^## (.+?)\n(.*?)(?=^## |\Z)",
        (ROOT / "references/formats.md").read_text(encoding="utf-8"),
        re.M | re.S,
    )
)
AWARDS = (ROOT / "references/creative-review.md").read_text(encoding="utf-8")


PRODUCT_NARRATION = """把资料变成店员对一个顾客说的话，读起来像有个人正在指给你看。第一句说出他和朋友都碰过的小犹豫或愿意分享的发现；第二句用能看到的商品细节回应；第三句顺势邀请做一个具体动作。发布配文给出一句能直接发给同伴的邀请或实用提醒。只使用原图和已确认事实，三句不重复。三句分别不超过9、20、12个汉字，带句末标点。只输出四个键的 JSON。
下面是其他商品的示范。
商品有米色提手，邀顾客到店看看：
{"开场台词":"拎着顺手吗？","细节台词":"看看这只米色提手，手指能放几根？","收尾台词":"到店换只手也试试。","发布配文":"咱俩手差那么大，去试试这只米色提手，看谁拎着顺手。"}
窗帘有两种颜色，没有地点或购买信息：
{"开场台词":"咱俩会选一样吗？","细节台词":"窗帘这两种颜色，放在一起看。","收尾台词":"各指一个，别偷看。","发布配文":"窗帘有两种颜色。数到三，一起发各自选的那个。"}
现在写真实商品。称呼、部位、颜色从输入中选。未说明朝向或部位时，说“这里”就好。不要添加上下位置、口味、功效、价格等新信息，不照搬示范商品。"""


POSTER_ARCHETYPES = {
    "brand_kv": {
        "id": "brand_kv",
        "label": "品牌氛围 KV",
        "titleBudget": "2–6 字现代口语极简主张（如「先别搅」「弯道见」「换一副眼光」「一口入夏」），不强行拆成两句，严禁四字成语对仗或古风骈文",
        "requireCta": False,
        "copyGuide": "视觉占 85%+，文字只补画面之外的欲望、动作或态度；用锐利克制的现代口语，严禁八字四四对仗或老茶馆古风腔（如「XX入喉 XX自来」「半盏XX」「暑气全消」）；可配 1 行克制的真实原料/风味短副标（无依据可留空）；禁止复述照片可见形状或出观察提问题；无明确商业入口时 cta 留空。",
        "visualGuide": "Pinterest 杂志级满版商业摄影（Full-Bleed），棚拍定向光影与材质特写铺满画幅，顶部 1px 极细杂志眉标配特大雕塑感宋体/黑体主标题与宽字距短副标，严禁纯色纸底贴矩形方框图。",
    },
    "product_feature": {
        "id": "product_feature",
        "label": "卖点种草海报",
        "titleBudget": "6–12 字核心利益或体验反差",
        "requireCta": False,
        "copyGuide": "主标题打中核心利益，body 提炼 2–3 条基于已知事实的短卖点（每条不超过 8 字），不写大段散文；有真实转化入口再写 cta。",
        "visualGuide": "70% 满版商品质感特写 + 30% 干净信息层级，主标题与短卖点对齐清晰网格，保持杂志感与商业说服力。",
    },
    "promotion": {
        "id": "promotion",
        "label": "促销转化海报",
        "titleBudget": "4–10 字利益主张",
        "requireCta": True,
        "copyGuide": "价格、折扣或核心活动利益作第一视觉锚点，门槛与适用条件清楚配对，cta 写具体可执行的下一步动作与真实理由。",
        "visualGuide": "强商业吸睛构图，商品主体清晰饱满，价格/优惠与活动条件自成高对比视觉模块，兼顾现代商业设计感与一眼可读。",
    },
    "social_currency": {
        "id": "social_currency",
        "label": "社交传播海报",
        "titleBudget": "6–14 字有记忆点的社交金句",
        "requireCta": False,
        "copyGuide": "交出一句受众愿意拍给朋友或转发接话的表达，画面接住反差；不强行加催单尾巴，除非商家明确要求行动入口。",
        "visualGuide": "强视觉反差或编辑风大字报构图，主体与大字形成情绪呼应，克制留白、适合社媒缩略图一眼停留。",
    },
}


def poster_archetype(plan, action=None):
    """Classify the poster's commercial archetype to govern copy slots, length budget, and art direction."""
    brief = plan.get("original", "")
    action = poster_action(plan) if action is None else action
    has_offer = bool(
        (plan.get("replacement") or {}).get("offer")
        or re.search(r"促销|满减|特惠|打折|折扣|优惠|开业|限时|买一送一|\d+(?:\.\d+)?元|\d+折", brief)
    )
    if action or has_offer or re.search(r"转化海报|促销海报|活动海报|闭环", brief):
        return POSTER_ARCHETYPES["promotion"]
    if wants_social_currency(plan, explicit_only=True):
        return POSTER_ARCHETYPES["social_currency"]
    if wants_additions(brief) or re.search(r"卖点|种草|成分|原料|功效|参数|规格|功能|对比", brief):
        return POSTER_ARCHETYPES["product_feature"]
    return POSTER_ARCHETYPES["brand_kv"]


POSTER_HEADINGS = (
    "按本次海报原型与字数预算写作：title 写最值得先读的一句，指定标题逐字沿用。"
    "严格遵守图文分工：画面已经拍出来的形状或分层不要重复描写，禁止写看图找细节的观察提问题。"
    "body 仅从已确认的原料、用法、搭配、规格里提炼短亮点，无明确卖点可留空。"
    "有报价时价格和适用条件配对排印，已有独立价行可省去正文里的重复。"
    "仅当有明确转化目标、促销条件或商家要求收尾时写 cta；品牌氛围 KV 允许 cta 留空，不硬凑废话。"
    "没有依据的卖点、价格、地址和渠道留空。只要标题时按原要求。socialPost 是另行发布的配文。"
)
CLOSING_HOOK = (ROOT / "references/trupic-closing.md").read_text(encoding="utf-8").strip()
PROJECT_REVISION = int(re.search(r"^  trupic_revision: (\d+)$", DOCUMENT, re.M)[1])
# This is the existing merchant-copy input envelope, not a creative word count.
POSTER_FIELD_LIMIT = 360


AI_CLICHE = re.compile(
    r"匠心打造|震撼来袭|重磅来袭|不容错过|极致体验|重新定义|引领潮流|开启.{0,8}之旅|解锁.{0,8}新体验|绝绝子|天花板|闭眼冲|颜值爆表|治愈瞬间|精彩呈现|唇齿留香|沁人心脾|回味无穷|味蕾盛宴|茶香透骨|暑气全消"
)

ARCHAIC_COUPLET = re.compile(
    r"^[\u4e00-\u9fff]{4}[\s，,·]+[\u4e00-\u9fff]{4}$"
)

BROADCAST_CLICHE = re.compile(
    r"^(?:第一次|亲手|自己)(?:来)?(?:体验|试试|动手|做|冲|压|手冲)(?:一[杯次份])?[！。]?$|"
    r"^.{1,16}(?:看着|看起来|摸起来)(?:就|真|很|很是|好)?(?:温润|润|漂亮|高级|好看|精致|小巧|好用)[！。]?$|"
    r"这步别省|见真章|下班路过(?:带|买)|等你来(?:挑|选|抢|尝)|欢迎进店|欢迎选购|品质有底气|好物推荐|超值特惠|限时特惠|别错过|错过再等"
)


def cliche_error(text, brief=""):
    """Deterministic 0ms AI-slop guard (PRD §6). Never blocks phrases explicitly in brief."""
    for match in AI_CLICHE.finditer(text or ""):
        phrase = match.group(0)
        if phrase not in (brief or ""):
            return f"避免空泛或陈旧套话「{phrase}」，请用锋利现代的口语动作或真实卖点表达"
    return ""


def archaic_couplet_error(title, brief="", archetype_id="brand_kv"):
    """Reject stale 4+4 pseudo-classical couplet headlines on brand_kv posters unless requested."""
    clean_title = (title or "").strip()
    if (
        archetype_id == "brand_kv"
        and ARCHAIC_COUPLET.fullmatch(clean_title)
        and clean_title not in (brief or "")
        and not re.search(r"对仗|古风|诗词|对联|八字|四字", brief or "")
    ):
        return f"主标题「{clean_title}」偏陈旧八字对仗腔，请改写为 2–6 字现代口语极简主张（如「先别搅」「弯道见」「一口入夏」）"
    return ""


def broadcast_error(title, brief=""):
    """Deterministic guard rejecting 1-way merchant broadcast headlines that lack social currency."""
    for match in BROADCAST_CLICHE.finditer(title or ""):
        phrase = match.group(0)
        if phrase not in (brief or ""):
            return f"主标题「{phrase}」偏单向商家叫卖，请改写成顾客想拍给朋友看、对方能接话的一句话"
    return ""


SHARING = "社交货币与自发传播"
ACTION_CLOSING = "商业文案的行动收口"
STORE_CLOSING = (ROOT.parent / "trupic-commercial-poster/references/closing-copy.md").read_text(encoding="utf-8")
CLOSING = "搭两把手海报补写与行动钩子"
FORMATS[CLOSING] = CLOSING_HOOK
SOURCE_REVISION = "81dd72596d8763f1f50ff9f4c49c33929b2071e3"


ACTION_TYPES = (
    ("询问", r"询问|问问|咨询|问价|留资|问档期"),
    ("下单", r"下单|购买|订购|买单|补购|复购"),
    ("预约", r"预约|预订|报名|约个时间|约时间|约看"),
    ("到店", r"到店|进店|来店|到场|逛店"),
)


def conversion(plan):
    """Compile one grounded next step from the brief, before copy is written."""
    brief = plan["original"]
    if (
        no_cta(plan)
        or spec_line(plan)
        or re.search("只(?:要|写|给|列)(?:商品)?(?:规格|参数|交易条件|事实)", brief)
    ):
        return {}
    # A requested ending takes precedence over incidental actions earlier in the brief.
    parts = re.split("[，,。；;！？\n]", brief)
    positive = [
        p
        for p in parts
        if not re.search("不要|别写|禁止|不可|不支持|没有|仅作示例|假设", p)
    ]
    explicit = [
        p
        for p in positive
        if re.search("收口|引导|目标|希望|结尾|目的是|最后|让顾客", p)
    ]
    goal = next(
        (
            g
            for p in [*reversed(explicit), *reversed(positive)]
            for g, pattern in ACTION_TYPES
            if re.search(pattern, p)
        ),
        "",
    )
    if not goal or any(
        re.search(r"(?:不要|禁止|不支持|不能|不可)(?:引导|写|让顾客)?" + goal, p)
        for p in parts
    ):
        return {}
    sources = "。".join(
        [brief, plan.get("facts", ""), plan["profile"].get("facts", "")]
    )
    available = [
        p
        for p in re.split("[，,。；;！？\n]", sources)
        if not re.search(
            "没有|不要|不用|未开|不支持|禁止|不可|尚无|待定|假设|未确认|尚未|未提供|不开通",
            p,
        )
    ]
    channels = (
        ("小程序", "商品页", "网店", "购物车")
        if goal == "下单"
        else ("私信", "电话", "小程序")
    )
    channel = next(
        (
            c
            for p in [*reversed(explicit), *available]
            for c in channels
            if c in p and any(c in a for a in available)
        ),
        "",
    )
    return {"goal": goal, "channel": channel}


def factual_only(brief):
    return bool(
        re.search(
            r"只(?:需|要|写|给|列)(?:商品)?(?:规格|参数|交易条件|事实)|(?:促销|优惠|特价)(?:通知|消息|短信)|不要(?:分享|传播|社交)(?:话术|梗|创意)",
            brief,
        )
    )


def wants_creative_headline(brief):
    return not (
        LOCKED.search(brief) or factual_only(brief)
        or re.search(r"只(?:报|写|标|要)价格|(?:原文|原话|原标题)(?:照用|不改|保留)|"
                     r"(?:照抄|照用|沿用|保留)(?:原文|原话|原标题)|(?:片名|品名|商品名|价格)(?:作为|当作|用作|做|作|为)主标题", brief)
    )


def copied_headline(title, brief):
    # Ignore punctuation so adding book-title marks doesn't turn a name into a new headline.
    headline = re.sub(r"\W+", "", title).casefold()
    return bool(headline and headline in re.sub(r"\W+", "", brief).casefold())


def social_headline(plan):
    return wants_social_currency(plan) and (
        plan.get("kind") == "poster" or not plan.get("autoCreation")
        or bool(plan.get("moment") or re.search("朋友圈|转发|社交|分享给|小红书", plan["original"]))
    )


def wants_social_currency(plan, *, explicit_only=False):
    """A creative ad needs a reason to share even without social media keywords."""
    brief = plan["original"]
    if not wants_creative_headline(brief) or plan.get("productNarration") or plan.get("goal") == "分享实用知识" or plan.get("bundleRole") in ("listing_main", "listing_info", "longpage", "guideline", "white", "price"):
        return False
    terms = r"社交货币|自传播|转发|分享|打卡|口头复述|送礼谈资|朋友圈|小红书|社媒|群聊|杯套|小票|互动海报|包装(?:文案|广告|标语)|(?:写|印|放在)包装上"
    clauses = re.split(r"[，,。；;！？\n]", brief)
    if any(re.search(r"(?:不要|不用|无需|不做|不必|不要求|禁止).{0,8}(?:" + terms + ")", c) for c in clauses):
        return False
    if plan.get("moment") or re.search(terms, brief):
        return True
    if explicit_only or plan.get("knowledgeVisual") or re.search(
        r"通知|公告|价目表|营业时间|招聘|知识卡|科普|步骤图|说明书|参数表|白底图|商品主图|详情页|只排字|仅排版", brief
    ):
        return False
    return plan.get("kind") == "poster" or bool(re.search(r"宣传|推广|种草|广告|引流|新品预热|门店活动", brief))


def concrete_exchange(review, title=""):
    """Reject empty audience labels and stock replies before semantic review."""
    if not isinstance(review, dict) or not all(isinstance(review.get(k), str) for k in ("shareTo", "reply")):
        return False
    recipient, reply = (re.sub(r"[\s，。！？、,.!?「」“”]+", "", review[k]) for k in ("shareTo", "reply"))
    return bool(2 <= len(recipient) <= 40 and 2 <= len(reply) <= 60
                and not re.search(r"转发给|快来购买|欢迎光临|点击下单|值得分享|好有创意|文案真好", reply)
                and not re.fullmatch(r"(?:会?发给|转给|分享给)?(?:我?的)?(?:朋友|顾客|同事|大家|家人|对方|用户|消费者)", recipient)
                and not re.search("发给谁|怎么接|怎么回|对方会|接这句话", reply)
                and not re.fullmatch(r"(?:(?:看着|看起来|感觉|真的?|挺|很|真)?(?:不错|好看|好吃|可以)|好[呀啊的]?|赞|哈+|在哪[儿里]?买|怎么买|广告(?:写得)?(?:真好|不错|好))[啊呀呢嘛哦吧]?", reply)
                and reply != re.sub(r"\W", "", title))


def photo_observation(plan):
    source = plan.get("sourceReview") or {}
    detail = (plan.get("markedDetail") or source.get("visualDetail") or {}).get("label")
    relation = (source.get("surface") or {}).get("relation")
    return "。".join(dict.fromkeys(v.rstrip("。") for v in (detail, relation, source.get("reason")) if v))


def unconfirmed_channel(text, known):
    if re.search(r"领取|(?:进店|到店|吧台|前台|扫码|免费)领(?!域|先)", text) and not re.search(r"领(?!域|先)|赠送|免费送", known):
        return "领取"
    return next((ch for ch in ("预约", "名额", "空位", "余位", "有位", "现货", "二维码", "扫码", "小程序", "私信", "购物车", "链接", "加微信", "电话")
                 if ch in text and ch not in known), "")


LINE_EDIT = (ROOT / "references/line-edit.md").read_text(encoding="utf-8").strip()
HEADLINE_BRIEF = LINE_EDIT.split("\n\n")[1]
EXCHANGE_BRIEF = (
    "另填两个内部校验字段。shareTo 只写接收人的称呼和经历，省去发给二字，reply 写对方看完这张图"
    "自然接的一句，回应商品细节或共同动作。不要标注角色，不要把这两个字段放进广告。"
)


def spec_line(plan):
    brief = plan["original"]
    if plan.get("kind") != "copy" or not re.search(
        r"只(?:需|要|写|给|列)(?:商品)?(?:规格|参数)", brief
    ):
        return ""
    # Only use an explicitly supplied specification; never guess missing fields.
    match = re.search(
        r"(?:请写明|规格[：:]|参数[：:]|请列出)(.+?)(?=[，,](?:只|请|不要)|[。；;\n]|$)",
        brief,
    )
    return match.group(1).strip() if match else ""


def sections(plan):
    brief = plan["original"]
    media = {
        "poster": "广告语、海报、系列",
        "video": "短视频、品牌片、声音广告",
        "copy": "小红书、朋友圈和社媒",
    }
    chosen = [media.get(plan.get("kind"), media["copy"])]
    if wants_social_currency(plan):
        chosen.append(SHARING)
    action = conversion(plan)
    if action:
        chosen.extend(("卖货任务：让创意推动决策", ACTION_CLOSING))
    if plan.get("kind") in ("poster", "copy") and not no_cta(plan) and not factual_only(brief) and (
            plan.get("kind") == "poster" or requires_closing(plan, action) or wants_additions(brief)):
        chosen.append(CLOSING)
    for pattern, title in (
        ("小红书|朋友圈|群聊", "小红书、朋友圈和社媒"),
        ("商品主图|详情页|电商首屏|促销|打折|优惠|满减|销售|招商", "销售页、促销、招商"),
        ("客户案例", "客户案例"),
        ("高端|奢侈|奢品|豪宅|样板间|看房", "高端、奢侈品、地产"),
        ("卖货|转化|促销|直播|电商|私域|招商|预约|优惠", "卖货任务：让创意推动决策"),
    ):
        if re.search(pattern, brief):
            chosen.append(title)
    return list(dict.fromkeys(chosen))


def hours_notice(plan):
    if (not re.search(r"营业时间(?:的)?(?:通知|公告)", plan["original"])
            or re.search(r"英文|双语|标题|加上|附上|地址|电话|促销|活动|优惠|\d", plan["original"])):
        return
    facts = plan.get("facts", "").strip()
    # Do not convert mixed promotions, multiple locations or unconfirmed times.
    if (not plan["profile"].get("facts") and len(facts) <= 160
            and re.fullmatch(r"营业时间[为是：:\s]*[\d周一二三四五六七八九十日天每到至上午下午晚上中凌晨点分半营业休息闭店不开放节假除外：:，。；、,\s~—-]+", facts)
            and re.search(r"\d{1,2}[:：点]", facts)):
        return facts


def scene_direction(plan):
    brief = plan["original"]
    if factual_only(brief) or re.search("营业时间|通知|公告|逐字|原文|改错|翻译|只改|不要改", brief):
        return ""
    profile = plan["profile"]
    if profile.get("shopShot"):
        medium = {"poster": "主标题只说一个选择，画面让人看见动作。",
                  "video": "开头抛出顾虑，中段只拍手和工具，结尾给一个选法。"}
        return (medium.get(plan.get("kind"), "用老板的口吻，写一句顾客转述得出来的话。")
                + "保留这家店具体做的事和顾客少费的心。拍摄建议只供构图，不写进配文，不编证言或承诺。"
                + profile["shopShot"])
    facts = "。".join(x for x in (plan.get("facts"), profile.get("facts")) if x)
    scene = promotion_for(brief, profile.get("industry", ""), profile.get("product", ""),
                          facts="" if UNSUPPORTED.search(facts) else facts)
    if not scene:
        if plan.get("kind") == "copy" and re.search("送礼|礼物|生日|伴手礼", brief):
            return "从收礼人会在哪一刻用到它切入。用一个可核对的细节给出选法，不代写收礼人的反应。"
        return ""
    if plan.get("kind") == "poster":
        return f"主图只需让人认出这个选择：{scene.topic}。不把待拍画面当现有证据。"
    if plan.get("kind") == "video":
        return f"镜头要回答「{scene.topic}」。拍摄建议：{scene.visual}。只写现有素材能证明的细节。"
    if "小红书" in brief:
        form = "用能搜到的具体问题做标题，正文给读者一个照做就能比较的办法。"
    elif re.search("抖音|视频号|短视频", brief):
        form = "从一个能拍出来的动作开口，第二句告诉观众看哪里。"
    else:
        form = "像跟熟人说话，用两句写清这个日常瞬间。"
    return (f"{form}标题灵感：{scene.topic} 正文素材：{scene.tip}"
            " 正文只改写这个做法，保留具体动作。不要叙述已经发生的事，不描述商品效果，不重复标题或附带规格。")


def instructions(plan):
    selected = sections(plan)
    text = CORE + "\n" + "\n".join("## " + s + "\n" + FORMATS[s] for s in selected)
    if not factual_only(plan["original"]):
        if re.search("送礼|送给|礼物|纪念|生日|乔迁", plan["original"]):
            text += "\n分清送的人和用的人。用一处实物细节表现心意，留给收礼人选择，不代写对方反应。"
        elif re.search("相比|对比|比价|替代|贵|升级|怎么选", plan["original"]):
            text += "\n对比同一用途和条件，也考虑沿用原方案。讲清谁值得换、谁可以省，差异要有对应依据。"
        else:
            text += "\n选一个使用瞬间，把实物细节译成顾客能感受到的好处。换个品牌仍然成立的自夸删掉。"
    if ACTION_CLOSING in selected:
        text += "\n" + STORE_CLOSING
    if SHARING in selected:
        text += "\n" + LINE_EDIT
    if re.search("冲奖|广告大奖|获奖级", plan["original"]):
        text += "\n" + AWARDS
    text += "\n" + humanizer.COPY_PROMPT_GUIDANCE
    text += "\n给顾客的成稿只写商品、已确认的事实和本次创意。创作方法的名称、出处与版本属于内部记录。"
    return text


def only_headline(plan):
    return bool(re.search(r"只(?:需(?:要)?|写|要|给|放|留|保留)(?:品牌名和|品牌名与)?(?:一[句行])?(?:短?主?标题|广告语)(?!和|与|以及|、)", plan.get("original", "")))


def allows_english_accent(plan):
    return (plan.get("posterOutput") == "model" and not only_headline(plan)
            and not re.search(r"(?:不加|不用|不要|无需|禁止)[^。；]{0,16}英文", plan.get("original", "")))


def no_cta(plan):
    return bool(
        only_headline(plan) or re.search(
            r"(?:不要|无需|不用|不加|不写|别加|不带)(?:再)?(?:加|写)?(?:CTA|行动号召|行动引导|购买引导|下单引导|行动句|收尾|闭环|结尾)",
            plan["original"],
            re.I,
        )
    )


def wants_additions(request):
    """Recognize an explicit request to extend existing copy, including in chat revisions."""
    return bool(isinstance(request, str) and (refresh_closing(request) or re.search(
        r"(?:补充|补上|增加|追加|增补|加上|添上|补(?:一句|一行|两条|点)|加(?:一句|一行|两条|个|点)|罗列|列出|提炼|配上)"
        r"[^。！？\n]{0,35}(?:亮点|卖点|价格|报价|售价|到店|试穿|预约|下单|行动|文案|引导)"
        r"|(?:亮点|卖点)[^。！？\n]{0,5}(?:提炼|罗列)", request)))


def refresh_closing(request):
    if re.search(r"(?:不要|不用|无需|不加|别加).{0,3}(?:钩子|悬念)", request):
        return False
    return bool(re.search(r"(?:收尾|结尾|行动句|闭环|引导语|CTA)[^。！？\n]{0,30}(?:钩子|理由|太泛|吸引力)"
                          r"|(?:加强|强化|重写|优化|换掉)[^。！？\n]{0,8}(?:收尾|行动句|到店引导|闭环)"
                          r"|(?:给|加|补)[^。！？\n]{0,8}(?:行动|收尾|闭环)?钩子", request, re.I))


def literal_closing(plan):
    literal = re.search(r"(?:行动句|收尾|结尾|引导语|CTA)(?:逐字|原样)?(?:用|写成|改为|改成|保留)[「“\"]([^」”\"]+)[」”\"]", plan["original"], re.I)
    return literal[1].strip() if literal else ""


def requires_closing(plan, action=None):
    if no_cta(plan) or factual_only(plan["original"]):
        return False
    action = poster_action(plan) if action is None else action
    return bool(action or refresh_closing(plan["original"]) or
                re.search(r"闭环|转化海报|促销海报", plan["original"]))


def needs_closing_hook(cta, plan):
    if not cta or factual_only(plan["original"]):
        return False
    return literal_closing(plan) != cta.strip()


def hook_evidence(review, known, cta):
    return isinstance(review, dict) and all(isinstance(review.get(key), str) and len(review[key].strip()) >= 2
        and review[key].strip() in source for key, source in (("hookFact", known), ("hookLine", cta)))


def generic_closing(cta, plan):
    """Catch bare calls to action even when the model tacks on the product name."""
    if not needs_closing_hook(cta, plan):
        return False
    line = re.split(r"[。！？!?；;\n]+", cta.strip().rstrip("。！？!?；;"))[-1]
    line = re.sub(r"[\s，,、~～]", "", line)
    for key in ("product", "name"):
        if name := plan.get("profile", {}).get(key):
            line = line.replace(name, "")
    return bool(re.fullmatch(
        r"(?:欢迎|现在|立即|马上|快来|快|请|不妨|赶紧|记得|周末|今天|来|一起|心动就|感兴趣就)*"
        r"(?:到店|进店|来店里|来门店|进店里|进群|私信|点击|扫码|穿上)?"
        r"(?:点(?:上)?一[杯份碗单]|点单|下单|购买|抢购|尝尝|尝鲜|品尝|来尝|来试|试试(?:这种搭配)?|"
        r"试穿|体验|打卡|看看|了解(?:详情)?|咨询(?:详情)?|预约|喝一杯|来一杯|选购|到店)"
        r"(?:吧|哦|呀|一下)?", line))


def poster_action(plan):
    action = conversion(plan)
    if action or no_cta(plan) or factual_only(plan["original"]):
        return action
    known = "。".join((plan["original"], plan.get("facts", ""), plan.get("profile", {}).get("facts", "")))
    if not re.search(r"不到店|不支持到店|仅限线上|纯线上|不要.{0,4}到店|无门店", known):
        if re.search(r"门店海报|店内招贴|门店地址|门店位于|店址|支持到店|到店自取", known):
            return {"goal": "到店", "channel": ""}
    if re.search(r"试穿|对镜|照镜", plan["original"]):
        return {"goal": "试穿比较", "channel": ""}
    return {}


def record(plan, mode):
    record = dict(name="hiccai-wenan", version=VERSION, revision=SOURCE_REVISION, projectRevision=PROJECT_REVISION,
                  mode=mode, sections=sections(plan))
    if plan.get("kind") == "poster":
        record["posterHeadings"] = True
    return record


def _clean_slot(text, limit):
    text = re.sub(AI_CLICHE, "", str(text or "")).strip()
    text = re.sub(r"[ \t]{2,}", " ", text)
    if len(text) > limit:
        text = text[:limit].rstrip("，,、；;：:")
    return text


def _fallback_template_copy(template, brief, archetype):
    """Deterministic hiccai-wenan slot writer when no text LLM is configured."""
    raw = brief.strip()
    parts = [p.strip() for p in re.split(r"[，,。；;！!\n]+", raw) if p.strip()]
    offer = next((m.group(0) for m in [re.search(r"(?:满\d+减\d+|第[二2][杯件份]半价|买[一1]送[一1]|限时\d+(?:\.\d+)?折|\d+(?:\.\d+)?折|立减\d+元?|¥\s*\d+(?:\.\d+)?(?:/\S+)?|\d+(?:\.\d+)?元(?:/\S+)?)", raw)] if m), "")
    date = next((m.group(0) for m in [re.search(r"\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d{1,2}[./月]\d{1,2}日?(?:\s*[-~至]\s*\d{1,2}[./月]\d{1,2}日?)?", raw)] if m), "")
    subject = re.sub(r"^(?:为|给|帮我|做一张|做一个|做|出|写|生成)?", "", parts[0] if parts else raw).strip()
    subject = re.sub(r"(?:海报|活动|上新|促销|宣传图)$", "", subject).strip() or template.get("title", "新品上市")
    lead_hook = offer or (parts[1] if len(parts) > 1 else "限时上新")
    sub_note = parts[1] if len(parts) > 1 else f"{subject} · 精选现货"
    out = {}
    for key, label, limit in template["fields"]:
        default = template.get(key, "")
        if key == "title":
            val = subject[:limit]
            if "\n" in default and len(val) >= 4 and "\n" not in val:
                mid = min(len(val) // 2, max(2, limit // 2 - 1))
                val = val[:mid] + "\n" + val[mid:]
        elif key in ("tag1", "subtitle", "card_title"):
            val = lead_hook if key == "tag1" else sub_note
        elif key == "tag2":
            val = parts[2] if len(parts) > 2 else ("到店即享" if offer else "门店同步上新")
        elif key in ("date", "card_date"):
            val = date or offer or default
        elif key == "detail":
            val = " · ".join(dict.fromkeys(x for x in (offer, sub_note, "门店与小程序同步") if x))
        elif key == "kicker":
            val = f"{subject}，{lead_hook}" if lead_hook != subject else f"今天把「{subject}」带回家"
        elif key in ("brand", "english", "side"):
            val = default
        elif key == "quote":
            val = f"关于{subject}，\n我们只留最耐看的那一面。"
        elif key.startswith("metric"):
            idx = int(key[-1]) - 1
            metrics = [
                f"{offer or 'NEW'}\n核心亮点",
                f"{subject[:4]}\n精选实拍",
                "门店\n同步发售",
            ]
            val = metrics[idx] if idx < len(metrics) else default
        elif key in ("left_note", "right_note", "location"):
            val = sub_note if key == "left_note" else (offer or default)
        else:
            val = sub_note or default
        out[key] = _clean_slot(val or default, limit) or _clean_slot(default, limit)
    return out


def write_template_copy(template, brief):
    """Generate slot-calibrated commercial poster copy using hiccai-wenan rules."""
    import json as _json
    from . import model

    text = (brief or "").strip()
    if not text:
        raise ValueError("请用一句话说明商品、卖点或活动信息。")
    plan = {"original": text, "facts": "", "profile": {}}
    arch = poster_archetype(plan)
    slots_desc = "\n".join(f'- "{k}"（{label}，最多 {limit} 字，示例：{template.get(k, "")}）'
                           for k, label, limit in template["fields"])
    system = (
        "你是搭两把手的商业海报文案总监，严格执行 hiccai-wenan 商业文案标准。\n"
        f"本次原型：{arch['label']}（{arch['copyGuide']}）\n"
        "硬性规则：\n"
        "1. 只输出一个合法 JSON 对象，键名与给定槽位完全一致，不要任何解释或代码块标记。\n"
        "2. 每个字段严格不超过字数上限；严禁使用空洞 AI 套话（如匠心打造、震撼来袭、不容错过、极致体验、绝绝子、天花板）。\n"
        "3. 严禁写看图找细节的观察提问题；食品/餐饮/饮品必须突出真实口感与食欲；价格、折扣、日期只能使用用户提到的事实，不编造。\n"
        "4. 英文刊头/侧标槽位保留简短高级的英文短语。"
    )
    if wants_social_currency({**plan, "kind": "poster"}):
        system += "\n" + HEADLINE_BRIEF

    fields = None
    try:
        cfg = model.route("text")
        if cfg.get("model") and cfg.get("url"):
            parsed = model.ask(
                system,
                {"template": template["name"], "brief": text, "slots": slots_desc},
                max_tokens=500,
            )
            if isinstance(parsed, dict):
                fields = {}
                for k, _, limit in template["fields"]:
                    val = _clean_slot(parsed.get(k, template.get(k, "")), limit)
                    fields[k] = val or _clean_slot(template.get(k, ""), limit)
    except Exception:
        fields = None

    if not fields:
        fields = _fallback_template_copy(template, text, arch)

    return {
        "fields": fields,
        "archetype": arch["label"],
        "skill": {"name": "hiccai-wenan", "version": VERSION},
    }
