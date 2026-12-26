"""Recognize the merchant's next action before broad campaign/upsell keywords."""

import re
from decimal import Decimal

from . import business_audit, business_playbooks, business_practice, business_todos
from .business_metrics import fmt
from .campaign import OFFER, public_evidence
from .industry_notes import Promotion, brief_for, promotion_for
from .sales_evidence import publishable

LEADS = "business_content_leads"
FILL = "business_slot_fill"
DECIDE = "business_sales_followup"
RETURN = "business_retention_referral"
REVIEW = "business_campaign_postmortem"

# These are also regression prompts for the everyday chat entry.
PICKS = (
    (business_todos.SKILL, "playbook", "今日待办", "今天该先跟谁？帮我看经营待办"),
    (LEADS, "playbook", "内容获客", "内容获客，怎么把收藏变成有效咨询？"),
    (DECIDE, "sales_coach", "帮顾客选", "帮顾客做决定，两款拿不准，回去商量怎么跟？"),
    (RETURN, "sales_coach", "首购到二购", "新客第一次买完，怎么让她来第二次？"),
    (FILL, "playbook", "空档补位", "空档补位，怎么安排候补才不用全店打折？"),
    (REVIEW, "playbook", "分段复盘", "帮我分段复盘咨询、预约、到店和成交"),
)
STOP = re.compile(
    r"(?:不要|不用|别)再?给我发(?:任何|这些|这种|促销|营销)(?:消息|信息|短信|广告)|"
    r"不想再?收到(?:任何|这些|这种)?(?:促销|营销|推销|广告)(?:消息|信息|短信|通知)?|"
    r"拒绝(?:再)?联系|勿扰|退订(?!金|单)|(?:别|不要|不用)再?(?:给我发了|找我|(?:给我)?发(?:消息|信息|短信|广告|推销|营销))|别再给我打电话|(?:不(?:要|用)再?|不想再)(?:联系|跟进|打扰)|别再?(?:联系|跟进|打扰)|停止联系|不愿(?:被)?联系"
)
TODO = re.compile(
    r"经营待办|今日待办|今天的待办|今日经营|待办[：:]|今天.{0,8}(?:跟谁|先联系谁|先办哪|跟进谁|先做哪)|提醒我.{0,24}(?:联系|跟进|报价|发|回访|补货|确认|打电话|回电|致电|回复|见面|联系|预约)|(?:明天|周[一二三四五六日]|后天).{0,12}(?:再联系|提醒我|给.+报价)|(?:记|加).{0,4}待办|(?:帮我记|记一下).{0,22}(?:回访|再联系|跟进|补货|发报价)"
)
UNUSED = re.compile(
    r"(?:办.{0,2}卡|购卡|买.{0,3}课|领.{0,2}券|已购|买完|买了|付了款).{0,18}(?:没|未|不).{0,4}(?:用|约|来|上|去|激活|核销)|首次使用|首用激活"
)
SECOND = re.compile(
    r"首购|二购|二次(?:消费|到店|购买|复购)|买.{0,4}第二次|第一次(?:买完|消费后|来过|到店后)|新客.{0,15}(?:再来|回来|复购|第二次|留住|回头)|第二单"
)
LEAD = re.compile(
    r"(?:小红书|抖音|视频号|朋友圈|发圈|短视频).{0,14}(?:怎么拍|拍什么|该发什么|怎么推广|怎么宣传|怎么选题|发什么好)|"
    r"内容获客|内容引流|私信承接|怎么(?:拉新|获客|纳新)[客？?]?$|(?:小红书|抖音|朋友圈|发圈|视频|笔记|收藏|点赞|评论|播放量|浏览量|阅读量|内容).{0,28}(?:没.{0,5}问|没人|咨询|私信|获客|拉新|引流|询盘|到店|转化|来问|留资|问尺码)"
)
SLOT = re.compile(
    r"空[档挡位]|空闲时段|补位|候补|闲时|淡时|放鸽子|爽约|约了不来|临时取消|(?:还空|空着|空了|空余|空出).{0,12}(?:段|档|时|位|桌|名额)|(?:午市|下午|工作日|平日).{0,10}(?:没客|冷清|没人|空桌)"
)
DECISION = re.compile(
    r"帮(?:顾客|客户)(?:选|做决定)|决策辅助|成交决策|怎么(?:促成|促进)成交|怎么让顾客下单|两(?:个|款|套|种).{0,24}(?:选|拿不准|差|犹豫|纠结|对比)|(?:回家|回去|家人|家里|老婆|老公|夫妻|领导|采购|老板|再).{0,6}(?:商量|讨论|拍板|决定)|(?:顾客|客户|客人).{0,14}(?:犹豫|拿不准|选不出|比价|嫌贵|纠结|怎么选|担心.{0,3}尺寸)|报价.{0,10}(?:贵|议价|降价|没回)"
)
STAGE_INPUT = re.compile(
    r"(?:咨询|预约|邀约|到店|成交|签单|实收|花费|花了|复购|二购|首购)\s*(?:了|共|约|人数)?[：:\s]*\d+"
)
REVIEW_QUERY = re.compile(r"复盘|转化漏斗|各环节转化|分段转化|转化率")


def intent(query):
    text = (query or "").strip()
    if business_audit.requested(text):
        return "audit", business_audit.SKILL, "sales_coach"
    selected = business_playbooks.explicit(text)
    # A segmented list can contain both opt-ins and refusals. Classify each row separately.
    if selected == "segments":
        return business_playbooks.match(text)
    if STOP.search(text) and (selected or re.search(r"顾客|客户|对方|客人|回访|营销|跟进|老客|别再联系|拒绝再?联系|退订|勿扰|给我发|给我打|联系我|打扰我|找我|(?:不用|别再|不要再)联系", text)):
        return "stop", DECIDE, "sales_coach"
    # A reported refund count is a cohort outcome, not a request to handle a complaint.
    if (not selected and re.match(r"^(?:分段|活动|对比)?复盘", text)
            and re.search(r"[AB]组", text, re.I) and re.search(r"有效咨询|成交", text)
            and not re.search("投诉|差评|客诉|要求退款|申请退款|不满意", text)):
        return "review", REVIEW, "playbook"
    if not selected and TODO.search(text) and not re.search("不用提醒我|不要提醒我|投诉|差评|客诉|退卡|不满意", text):
        return "todo", business_todos.SKILL, "playbook"
    eligible = re.sub(r"(?:不要|避免|别用|不想|不用|不需要|不谈)[^，,。；;！？\n]*", "", text)
    if not selected and (practice := business_practice.intent(eligible)):
        return practice
    if selected or not re.match(r"(?:分段复盘|帮顾客选|空档补位|内容获客)[，,]", text):
        if scenario := business_playbooks.match(text if selected else eligible, UNUSED.search(text)):
            return scenario
    if re.search("投诉|差评|客诉|退卡|退款|不满意", text):
        return None
    if re.search(r"不要复盘|不想复盘|不用复盘", text):
        text = text.replace("复盘", "")
    if REVIEW_QUERY.search(text) or (
        len(STAGE_INPUT.findall(text)) >= 2 and re.search("预约|咨询|到店|成交|首购", text)
    ):
        return "review", REVIEW, "playbook"
    text = eligible
    if UNUSED.search(text) or SECOND.search(text):
        return "second", RETURN, "sales_coach"
    if SLOT.search(text):
        return "slots", FILL, "playbook"
    if LEAD.search(text):
        return "leads", LEADS, "playbook"
    if DECISION.search(text) and not re.search("没下文|已读不回|分节奏跟进", text):
        return "decision", DECIDE, "sales_coach"
    return None


# Keep a single current merchant announcement intact, including restrictions.
# Only known words for timing, prices, scope and booking may surround the named
# product. Do not promote a price alone from a longer, ambiguous statement.
_TIME = r"(?:[01]?\d|2[0-3])[:：][0-5]\d"
_SCOPE = (
    rf"(?:每?周[一二三四五六日天末]|工作日|节假日除外|午市|晚市|上午|下午|中午|晚上?|{_TIME}|至|到|[-—~～])"
    r"|(?:仅限|只限|限)(?:堂食|到店|外带|自取|新客|会员|工作日|周末)"
    r"|(?:需|需要|请|须)?提前[一二三四五六七八九十\d]*(?:天|小时)?预约"
    r"|(?:不可|不能|不)(?:与其他优惠)?(?:叠加|同享|同时使用)"
    r"|每[人桌单]限[用购]?[一二两三四五六七八九十\d]+[次份套张]"
    r"|[、，,。；; \t]"
)
_UNSET = re.compile(
    r"未确认|待确认|没确认|待核|未核|没核|不确定|还没|暂定|待定|仅供|保密|不外传|别发|不要发|不公开|不对外|"
    r"未授权|改价|已过期|取消|暂停|假设|例如|比如|如果|转述|听说|对方说|顾客说|客户说|顾客问|客户问|别家|同行|竞品|"
    r"不许|不发|先不|别用|不要用|拟定|拟价|暂未|仅内部|不可外传|别告诉|不要透露|不能透露"
)


def _current_terms(query, subject):
    if _UNSET.search(query) or not re.fullmatch(r"[\w· ]{1,32}", subject):
        return ""
    # A separate private note cannot supply a product, amount or condition.
    visible = []
    for sentence in re.split(r"[。；;\n]", query):
        if public_evidence(sentence) == sentence.strip():
            visible.append(sentence)
        elif not re.match(r"^\s*(?:内部|成本|进货价|采购价|底价|毛利)", sentence):
            return ""
    parts = "。".join(visible)
    claims = list(re.finditer(r"(?:^|[，,。])\s*(?:本店|我们店|我店)(?:已确认)?[：:]?", parts))
    if len(claims) != 1:
        return ""
    statement = parts[claims[0].end():].strip()
    if not statement or len(statement) > 120 or len(list(OFFER.finditer(parts))) != 1:
        return ""
    item = re.escape(subject)
    match = re.fullmatch(
        rf"(?:{_SCOPE})*{item}(?:的)?(?:售价|价格|活动价)?(?:为|是)?(?:{OFFER.pattern})(?:{_SCOPE})*",
        statement,
    )
    if not match:
        return ""
    # Keep scope and price inseparable, including when typed on separate lines.
    return re.sub("[。；;]+", "，", statement.rstrip("；;，,。")) + "。"


def content_scene(query, industry, subject, solo, facts=""):
    """Use the same customer decision for channel copy and the topic calendar."""
    terms = _current_terms(query, subject) if not solo else ""
    if terms:
        if re.search("火锅|餐厅|餐饮|双人套餐", industry + subject):
            if "预约" in terms:
                evening_pair = "晚" in terms and "双人" in subject
                tip = ("把那句“改天一起吃饭”，换成一个两个人都空的晚上。" if evening_pair
                       else "把想来的日子和到店时间一起商量好，别等到出门才想起要预约。")
                return Promotion(
                    f"{subject}，约好哪天吃了吗？", tip, "你们想几点到店？",
                    "拍实际套餐和菜单上的预约条件", "核对可约时段和用餐人数", terms, "reservation" if evening_pair else "",
                )
            if re.search("午市|午餐|中午|午休", query) and not re.search("晚|外带|自取", terms):
                return Promotion(
                    f"午休吃{subject}，几点出发？", "午休碰个头，今天换你挑同桌。",
                    "哪天中午一起吃？", "拍一桌实际份量和菜单上的午市时段", "核对午市供应时间和用餐规则",
                    terms, "lunch" if "双人" in subject else "",
                )
        return Promotion(
            f"{subject}，这个价包含什么？", "先看清这一份包含什么，再决定要不要加别的。",
            "选之前，最想先问清哪一项？", "用实物和价目表对照，拍清适用条件", "核对价格和适用范围", terms,
        )
    confirmed = [s.strip() for s in re.split(r"[。；;！？!?\n]|[，,](?=本店)", query) if s.strip().startswith("本店")]
    if confirmed:
        facts = confirmed[0] if len(confirmed) == 1 and publishable(confirmed[0]) else ""
    if _UNSET.search(query) or re.search("做不了|不支持|不能刻", query):
        facts = ""
    return promotion_for(query, industry, subject, solo=solo, facts=facts)


def lead_plan(query, industry, subject, solo, facts=""):
    channel = next((v for v in ("小红书", "抖音", "视频号", "短视频", "朋友圈") if v in query), "朋友圈")
    scene = content_scene(query, industry, subject, solo, facts)
    if not scene and solo:
        scene = Promotion(
            "第一次咨询该准备什么", "把想办的事和最晚要办完的时间写在一起，个人资料先不用发。",
            "您想先了解办理流程，还是需要准备的资料？", "只展示去掉身份信息的空白清单", "核实办理条件和资料清单",
        )
    if not scene and re.search("送礼|送给|伴手礼|礼物|送朋友", query):
        scene = Promotion(
            f"送{subject}，先想想对方会在哪儿用", "回想一下，对方最近有没有说过哪件东西用得顺手，或者正想换掉？从那句话里找线索。",
            "想延续对方原来的习惯，还是挑点和平时不一样的？",
            "用实物展示一次日常用法，带上大小对照", "核对收礼人的习惯、预算和使用时间",
        )
    if not scene:
        brief = brief_for(industry)
        scene = Promotion(
            brief.invitation if brief else f"第一次选{subject}，先看哪一点？",
            f"选{subject}时，把之前的做法拿来比一比。先想好哪一点值得保留，哪一点最想换掉。",
            brief.choice if brief else "您这次最想解决哪个不方便的地方？",
            "用同一场景实拍两种选法，只标出能核对的差别", "核实用途和适用条件",
        )
    topic, tip, question, visual, check, terms, _ = scene
    tip += terms
    opening = topic if topic.endswith(("？", "！")) else topic + "。"
    private = question
    if terms and OFFER.search(terms):
        private = terms + question
    elif not solo and re.search("花束|花店|鲜花", industry + subject):
        private = "哪天要用？如果心里有喜欢的配色和大概预算，我先核对当天能用的花材。"
    elif not solo and re.search("送茶|怎么泡", topic):
        private = "平时喜欢哪种茶味？如果是送人，可以从对方常喝的那一款说起。"
    elif re.search("摄影|拍照|写真|合影|毕业照", industry + subject) and re.search("毕业|合影|合照|全家福", query + subject):
        private = "大概有多少人一起拍？想在哪儿留影？先把时间和地点核对一下。"
    if channel == "小红书":
        copy = f"{topic}\n{tip}\n{question}"
        shoot = f"首图提出选择，下一张给出对照。{visual}。"
    elif channel in ("抖音", "短视频"):
        copy = opening + tip
        shoot = f"开场先问，跟着动作讲。{visual}。最后停在能看清差别的画面。"
    elif channel == "视频号":
        copy = question + tip
        shoot = f"先给全景，再停在答案上。{visual}。"
    else:
        copy = tip + question
        shoot = f"配一组实拍。{visual}。"
    watch = "分渠道记录有效咨询人数、约定下一步人数和实际到场人数。收藏与点赞单列。"
    experiment = "只改开头或画面中的一处，保持渠道、时段和报价相近，方便比较。"
    if re.search("没人下单|没人成交|没成交|问了不买|只问价|都是来问价格|不付款", query):
        experiment = f"抽看问完没买和最终购买的对话，先查是否说清价格范围，再{check}。先别认定是嫌贵。"
        watch = "同一批有效咨询中，比较补充说明前后实际付款的人数和占比，另记退款。"
    elif re.search("收藏|点赞|播放|浏览|没人问|没人咨询", query):
        experiment = "保留画面和报价，只把末句换成一个能回答的选择题。分别记下顾客主动问了什么。"
        watch = "同渠道、相近曝光下比较去重有效咨询人数。收藏与点赞单列，未开口的原因未知。"
    return {
        "title": f"{channel} · 从一条内容接到咨询",
        "promotion": scene._asdict(),
        "lead": opening + shoot,
        "steps": [
            experiment,
            f"评论只回答公开问题。对方愿意继续聊，再私下{check}。",
            "按来源给愿意继续了解且需求匹配的人记代号。同一人只算一次，来源不明另记。",
        ],
        "scripts": [
            (f"{channel}配文", copy),
            ("评论转私信", f"{tip}想按自己的情况对照一下吗？方便的话我再私信您。"),
            ("私信接待", private),
        ],
        "watch": watch,
        "guard": "只发已核实的信息。未获同意不转私聊，评论区不收联系方式。",
        "stage": "内容获客",
        "todo": f"核对{channel}有效咨询和预约来源",
    }


def slot_plan(query, solo):
    capacity = ""
    ranges = re.findall(
        r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)\s*[-~—至到]\s*([01]?\d|2[0-3])[:：]([0-5]\d)", query
    )
    minutes = 0
    if len(ranges) == 1:
        h, m, end_h, end_m = map(int, ranges[0])
        minutes = (end_h - h) * 60 + end_m - m
    elif not ranges and (
        duration_input := re.search(r"(?:空档|空闲|空出|可用|空了|空着)\s*(\d{1,4}|[一二两三四五六七八九十])\s*个?(小时|分钟)(?!半)", query)
    ):
        raw = duration_input[1].replace("两", "二")
        quantity = int(raw) if raw.isdecimal() else "零一二三四五六七八九十".index(raw)
        minutes = quantity * (60 if duration_input[2] == "小时" else 1)
    if minutes > 0:
        duration = re.search(r"(?:每单|每次|每人|项目|服务)(?:耗时|需要|时长)?\s*(\d{1,4})\s*分钟", query)
        gap = re.search(r"(?:整理|间隔|转场|休息)\s*(\d{1,4})\s*分钟", query)
        if duration and gap and int(duration[1]):
            each = int(duration[1]) + int(gap[1])
            capacity = (
                f"按单人连续空档，每单含整理 {each} 分钟，{minutes} 分钟最多可接 {minutes // each} 单。"
            )
            if minutes < each:
                return {
                    "title": "时长不足，先不邀约",
                    "lead": capacity,
                    "steps": ["确认是否有完整时段。", "已有预约保持不动。", "找到可接时段后再询问候补。"],
                    "scripts": [],
                    "watch": "记录实际可接时长。",
                    "guard": "不要缩短已承诺的服务或占用整理时间。",
                    "stage": "空档补位",
                    "todo": "核实可用时段",
                }
        if not capacity:
            missing = ("整理时间" if duration else "每次服务时长" if gap else "每次服务和整理各用多久")
            capacity = f"先留住原价，核对这 {minutes} 分钟是否连续。还差{missing}，算好能接几单再按顺序问候补。"
    activity = "面谈" if solo else "服务"
    return {
        "title": f"{activity}空档 · 先问候补，再开放预约",
        "lead": capacity or "先核对具体空档、每次时长和整理时间，分段算能接多少，别急着全时段降价。",
        "steps": [
            f"核对{activity}人员、可用起止时间与转场缓冲，分开的空档不能拼成一单。",
            "先按顺序询问同意候补的人。每段只留一个确认，已满立即停邀。",
            "有余位再发公开说明。对方临时有事时提供一次改期选择，没回复就停。",
        ],
        "scripts": [
            ("已同意候补", f"之前您说时间合适可以告诉您。要不要我查一下能约的{activity}时段发您挑？"),
            (
                "确认有空位后公开发",
                f"想约{activity}的朋友，可以告诉我您方便的时间，我核对一下排期，双方确认后再留位。",
            ),
            ("改期", "原来的时间不合适的话，需要我帮您看看其他时段吗？"),
        ],
        "watch": "补位完成时长 ÷ 原可补时长。原有订单挪期单列，未履约不算补位。",
        "guard": "每次确认前重新查空位，满档即停。这里不会代约、代发或修改排班。",
        "stage": "空档补位",
        "todo": f"核对{activity}余位和候补确认情况",
    }


def space_comparison(pair, query):
    measure = r"(\d{1,5}(?:\.\d{1,2})?)(厘米|毫米|米|cm)"
    spaces = re.findall(r"预留(?:位置|空间|宽度)?(?:只有|是|为)?" + measure + r"(?=[，。；,;\s]|$)", query)
    if len(spaces) != 1 or re.search("约|估计|没量|可能|如果|还没|不确定", query):
        return
    room, unit = Decimal(spaces[0][0]), spaces[0][1]
    sizes = [re.fullmatch(r"(?:宽|长)?" + measure, x.strip()) for x in pair]
    if (room <= 0 or ("长" in query and "宽" in query)
            or not all(x and x[2] == unit and Decimal(x[1]) > 0 for x in sizes)):
        return
    margins = [room - Decimal(x[1]) for x in sizes]
    comparison = "，".join(
        k + ("超出" if d < 0 else "余") + fmt(abs(d)) + unit for k, d in zip(("A款", "B款"), margins)
    )
    return f"如果量的是同一方向，按预留的{fmt(room)}{unit}算，{comparison}。还得核对安装留缝和入户通道。"


def decision_plan(query, subject, solo):
    joint = re.search("商量|拍板|共同决定|讨论|一起决定", query)
    gift = re.search("送礼|礼物|送家人|送朋友|送长辈|送给", query)
    dimensions = re.search("尺寸|沙发|家具|家居|安装|门宽", query + subject)
    price = re.search("价格|费用|预算|比价|贵|便宜|差价|降价|报价", query)
    if gift:
        focus, check = "收礼人的喜好", "平时喜欢的风格、实际用途和预算"
        opening = "挑礼物可以从对方平时最常用的东西看起。您想送一件天天能用的，还是留作纪念的？"
        if "茶" in query + subject:
            check = "平时喝的茶、偏好的香气和浓淡"
            opening = "送茶先看家人平时爱喝什么。"
            opening += ("喜欢清淡的话，更偏清香，还是入口柔和？" if re.search("清淡|淡一点", query)
                        else "平时喜欢清爽的，还是滋味浓一些的？")
        step = "按对方平时的喜好对照实物"
    elif dimensions:
        focus, check = "空间与交付", "实测尺寸、入户通道和送装总价"
        opening = "您更担心放不下，还是搬不进去？我把尺寸和送装条件核对清楚，方便您一起比较。"
        step = "量好预留位置和门宽，再对照实测尺寸"
    elif price:
        focus, check = "预算与报价范围", "必选项、可选项、含附加费用的总价"
        opening = "您是想把总开支再控制一下，还是两份报价有些项目对不上？我把能省下的部分单独标出来。"
        step = "先核对报价范围，再看哪些项目可以省"
    else:
        focus, check = "需求是否匹配", "适用情形、总费用和服务边界"
        opening = (
            f"选{subject}，您最不想将就的是哪一点？我把两种选择的差别列清楚，也说说什么情况下可以省下差价。"
        )
        step = "约一次核对资料的时间" if solo else "确认要不要看样或约体验"
    if joint and not gift:
        opening = f"您回去商量时，大家最想先确认什么？我可以把{check}整理到一起，方便你们一起看。"
    # Only echo the two options when explicitly named, never invent product facts.
    supplied = re.search(
        r"(?:^|[，,；;。\s])(?:A款|方案A|甲款)[：: ]*([^，,；;。\n]{1,50})[，,；;。\s]+(?:B款|方案B|乙款)[：: ]*([^，,；;。\n]{1,50})(?=[，,；;。\n]|$)",
        query,
    )
    scripts = []
    if supplied and all(publishable(x) for x in supplied.groups()) and not re.search(
        r"内部|保密|不能对外|不公开|未确认|没核实|不要透露|别告诉|不外传|待核实|底价|进价|成本|未授权|1[3-9]\d{9}", query
    ):
        if comparison := space_comparison(supplied.groups(), query):
            opening = comparison
            step = "核对尺寸方向、留缝和最窄门宽"
        scripts.append(
            (
                "按原话整理，核实后转发",
                f"A 款 · {supplied[1].strip()}\nB 款 · {supplied[2].strip()}\n还需一起确认{check}。",
            )
        )
    scripts.append(
        (
            "共同决策清单" if joint else "给顾客的比较清单",
            f"挑礼物先看{check}，再选符合心意的那一款。" if gift else
            f"两款都按这几项看就好：{check}。把必需的放前面，用不上的附加项可以先放一放。",
        )
    )
    return {
        "title": "一起商量 · 给家人或同事看" if joint else f"帮顾客选 · {focus}",
        "lead": opening,
        "focus": focus,
        "follow": f"您看方便的话，我们先{step}，可以吗？",
        "steps": [
            "复述用途，先确认谁用、最看重什么。",
            f"逐款核实{check}，空缺项标待确认，注明各自不适合的情况。",
            f"顾客愿意再{step}，确认时间。明确拒绝就结束。",
        ],
        "scripts": scripts,
        "watch": "记录双方同意的下一步和日期，区分已约、已完成与已成交。",
        "guard": "只比较已核实的事实。缺资料先问，不代替门店承诺价格或名额。",
        "stage": "报价成交",
        "todo": f"核实{check}并确认下一步",
    }


def second_plan(query, industry, solo):
    unused = UNUSED.search(query)
    follow = None
    service_issue = False
    if unused:
        opening = "上次办好以后，您用起来还顺利吗？是时间不合适，还是没找到怎么预约？需要的话我帮您看一下。"
        service, again = (
            "核对使用记录和预约入口，先排除时间、操作和服务问题。",
            "对方愿意时协助完成第一次使用，核实实际使用后再回访",
        )
    elif solo:
        opening = "上次给您的资料，哪一项看起来最费劲？我可以把那一处再说明白些。"
        service, again = "核实交付内容和未解答的问题。", "对方有需要时约下一次服务检查"
    elif re.search("还剩|还没用完|还没喝完|还有半|不急着买|暂时不买|暂时不需要|先不买", query):
        opening = "那您先用手头的就好。如果有不合适的地方，随时可以告诉我。"
        service, again = "余量充足或暂时不需要，暂停补货推荐。", "等对方主动询问或到了约定提醒时间再核对余量"
        follow = ""
    elif re.search("太浓|太苦|泡不好|偏浓|苦涩", query) and "茶叶" in industry:
        opening = "可以先用同一个杯子、一样多的水，少放点茶试试。您平时是用杯子泡，还是用盖碗？"
        service, again = "先问实际泡法，每次只改一个条件。", "确认口味问题解决后，再看顾客还有没有需求"
        follow = "这样泡过以后，浓淡合适些了吗？"
        service_issue = True
    elif re.search("想.{0,8}(补货|再买|再来一)|快(?:喝|用)完|快没了", query):
        opening = "您想沿用上次那款，还是有哪一点想换一换？我先核对规格、现价和库存。"
        service, again = "先确认是实际补货需求还是只在问库存。", "核实规格、现价和库存，顾客确认后再安排"
        follow = "这次需要多少？"
    elif re.search("花店|鲜花|花艺", industry):
        opening = "上次选的花束，颜色和大小合心意吗？"
        service, again = "先问收花感受，有问题先处理。", "对方想再送花时，按新的场合重新选，不默认每年都需要提醒"
        follow = "下次想沿用这次的配色，还是换种感觉？"
    elif "茶叶" in industry:
        opening = (
            "上次那款茶，您在家泡出来和店里喝的差不多吗？如果偏浓，告诉我杯子大小和放了多少茶，我帮您一起调。"
        )
        service, again = "交付时给出这款茶的冲泡说明，等顾客实际喝过再问。", "按实际余量约补货提醒或对比试饮"
    elif re.search("火锅|餐饮|餐厅", industry):
        opening = "上次那顿饭，口味和分量还合适吗？下次有想调整的地方，可以提前跟我说。"
        service, again = "先核对口味、等位和用餐体验。", "有聚餐计划时按人数推荐搭配"
    else:
        opening = "上次买回去之后，用得还顺手吗？哪一步不方便，您跟我说，我先帮您看看。"
        service, again = "先核对是否收到、能否使用和实际感受。", "根据使用进度约补货或下一次服务"
    if follow is None:
        follow = "需要我把使用步骤发给您吗？" if unused else "您希望下次有需要时自己找我，还是约个时间让我提醒您？"
    return {
        "title": "已购未用 · 先帮顾客用起来" if unused else "首购到二购 · 按使用进度回访",
        "lead": opening,
        "focus": "使用障碍待确认" if unused else service,
        "follow": follow,
        "steps": [
            service,
            "先征询是否愿意回访。遇到不满意就暂停推荐，转为解决原问题。",
            f"{again}。拒绝就停止联系。",
        ],
        "scripts": [] if not follow else [
            ("调整后再问", follow) if service_issue else
            ("遇到使用问题", "谢谢您告诉我，我先把情况核对一下。您方便说说具体卡在哪一步吗？")
        ],
        "watch": "同批购卡顾客里看实际首次使用人数。"
        if unused
        else "同批首购顾客中，完整观察期内再次付费的人数 ÷ 已满观察期的首购人数。再到店单列。",
        "guard": "先服务，再根据真实需求决定是否再次购买。没有同意就不催、不群发。",
        "stage": "首次使用" if unused else "二次购买",
        "todo": "核对首次使用与服务问题" if unused else "确认首购体验和下次联系意愿" if follow else "",
    }


def card_for(action, mode, query, profile, role, subject):
    """Shape the same verified plan for both sales and campaign entry points."""
    solo = role == "solo_advisor"
    industry = (profile or {}).get("industry", "")
    if action == "todo":
        ideas = business_todos.drafts(query, "到期承诺")
        return {
            "title": "今天先办哪三件事",
            "highlight": "先办到期承诺和未解决的售后，再跟进等待确认的订单。",
            "businessAction": {
                "kind": action,
                "drafts": ideas,
                "scripts": [],
                "watch": "保存后在首页按北京时间提醒你。只记录代号和必要事项，不会自动联系顾客。",
            },
        }
    if action == "stop":
        return {
            "title": "对方已拒绝 · 停止营销联系",
            "sayDirectly": "好的，收到您的意思了。之后我不会再主动发推广消息。",
            "whyExplain": "对方明确拒绝后不再推销。仅在当前对话需要确认时回复。",
            "caution": "已有待办请标为拒绝联系，结束后不再提醒。",
            "businessAction": {
                "kind": action,
                "scripts": [],
                "drafts": [],
                "watch": "不要再安排回访或转介绍。",
            },
        }
    if action == "leads":
        plan = lead_plan(query, industry, subject, solo, (profile or {}).get("facts") or "")
    elif action == "slots":
        plan = slot_plan(query, solo)
    elif action == "decision":
        plan = decision_plan(query, subject, solo)
    else:
        plan = second_plan(query, industry, solo)
    card = {
        "title": plan["title"],
        "businessAction": {
            "kind": action,
            "watch": plan["watch"],
            "drafts": business_todos.drafts(query, plan["stage"], plan["todo"]) if plan["todo"] else [],
            "scripts": [{"label": label, "text": text} for label, text in plan["scripts"]],
        },
    }
    if mode == "sales_coach":
        card.update(
            sayDirectly=plan["lead"],
            whyExplain=plan["steps"][0],
            followUp=plan["follow"],
            caution=plan["guard"],
            actionChecklist=plan["steps"],
            diagnosis={"stage": plan["stage"], "bottleneck": plan["focus"], "nextMove": plan["steps"][-1]},
        )
    else:
        card.update(highlight=plan["lead"], steps=plan["steps"], safetyAndCompliance=plan["guard"])
        if action == "leads":
            card["socialPost"] = plan["scripts"][0][1]
            card["promotion"] = plan["promotion"]
    return card
