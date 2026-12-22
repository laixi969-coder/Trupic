"""Operating scenarios sharing skill switches, consultation cards and confirmed to-dos."""

import json
import re
from pathlib import Path

from . import business_todos, sales_evidence
from .business_metrics import Report, fmt
from .industry_notes import promotion_for

CATALOG = (
    Path(__file__).resolve().parents[1]
    / ".agents/skills/trupic-business-library/references/business_catalog.json"
)
RAW_SKILLS = json.loads(CATALOG.read_text(encoding="utf-8"))["skills"]
CASES = {
    case["kind"]: dict(case, skill=skill["id"]) for skill in RAW_SKILLS for case in skill.get("scenarios", [])
}
DEDICATED = {case["skill"] for key, case in CASES.items() if case["skill"] == "business_" + key}
PHOTOS = {
    "storefront": ("主营品类", "适合对象", "入口位置", "体验方式"),
    "deal_page": ("首图与标题", "适用人数", "所含项目", "另收费", "时段", "预约方式"),
}
PATTERNS = {
    "lost_orders": r"丢单|流失.{0,8}(原因|聊天|记录)|未成交.{0,6}(复盘|原因)",
    "shift": r"晨会|早会|班前会|交接班|班次交接|新人.{0,10}当班|当班.{0,12}(主推|交代)",
    "weekly_goal": r"(?:本周|这周|周|本月).{0,8}目标.{0,16}(?:没|差|排|如何|怎么|拆|还|剩)|目标.{0,15}(?:已完成|还差|拆成)|面谈目标",
    "storefront": r"门头|招牌.{0,12}(看|检查|不懂|辨认)|(?:路过|门口|过路).{0,20}(进店|进来|不进|驻足)",
    "deal_page": r"团购(?:详情|商品|套餐)?页|团购.{0,10}(首图|标题|详情|没人买|看不懂)",
    "prospecting": r"没(?:有)?门店.{0,15}(找|获客|客源)|(?:发圈|朋友圈).{0,14}(找客户|找客源)|下(?:一)?批.{0,6}(客源|客户)|去哪.{0,4}找客户|精准获客",
    "appointment": r"有空.{0,3}(过来|来店|再来|去店)|意向.{0,7}(预约|到店|面谈)|约成|怎么约.{0,10}(到店|过来|面谈)|预约.{0,5}(改期|确认)|顾客.{0,6}(爽约|没到店).{0,5}(怎么问|改期)",
    "quote_scope": r"报价.{0,20}(发过|发出|发了|一周|降多少|缩减|预算|范围|跟进|还差)|发完报价|两份报价|报价后.{0,12}(贵|降|回复)",
    "buying_group": r"采购.{0,15}(点头|同意|还没|试用|验收|通过)|使用部门|使用方.{0,12}(预算|验收|采购)|多人.{0,7}(决策|决定)|内部试用",
    "activation": r"办卡后.{0,10}(没来|未用|怎么用)|首用率|首用指导|首次激活",
    "segments": r"老客.{0,15}(找谁|先找|分组|分层|联系谁|谁该|联系哪)|谁该联系|会员分层|老客分群",
    "recovery": r"(投诉|客诉|差评).{0,12}(回访|后续|解决后|跟进|处理完|已解决|挽回)|(?:上次|之前).{0,18}(等位|投诉|等太久).{0,15}(联系|回访)|赢回信任",
    "campaign_choice": r"挑活动|选活动|活动.{0,20}(选哪个|选什么|怎么选|选哪种|哪种好)|试吃.{0,12}(拼团|送券)|根据目标.{0,6}活动",
    "pilot": r"试卖|试销|试售|新品.{0,10}(预订|备货|小批|做多少)|新口味.{0,16}(卖不掉|怎么上|做多|试)",
    "redemption": r"团购.{0,24}核销|核销率|核销.{0,8}(张|太少|很低|低|失败)|卖了.{0,10}券.{0,12}核销",
    "channels": r"渠道.{0,14}(?:回报|算账|获客成本|投钱|投入|花钱|贡献|值得|划算|对比|加投)|获客成本.{0,6}渠道|钱该投哪|短视频.{0,12}(熟客介绍|转介绍)|新增付费.{0,20}实收",
    # Preserve the original 清库存小活动 campaign and its material-selection workflow.
    "stock": r"清(?:理)?库存(?!小?活动)|尾货|尾码|换季.{0,12}(库存|新款)|积压.{0,6}(货|库存)",
    "collection": r"验收.{0,12}(回款|结款|收款)|回款|尾款|到期应收|交付.{0,12}没收到钱|催款",
}


def picks(overrides, role):
    for item in sorted(CASES.values(), key=lambda c: c["number"]):
        if (overrides or {}).get(item["skill"], {}).get("enabled") is False:
            continue
        question = item["question"]
        if role == "solo_advisor":
            question = {
                "shift": "今天有新同事接待，班前怎么交代？",
                "appointment": "客户有意向，怎么约一次面谈？",
                "activation": "服务买了但还没用，怎么帮客户开始？",
                "recovery": "上次服务的问题，处理后怎么回访？",
            }.get(item["kind"], question)
        yield (
            item["mode"],
            {"group": item["group"], "label": item["label"], "query": item["label"] + "，" + question},
        )


def explicit(text):
    first = re.split(r"[，,：:。！？?\n]", text, 1)[0].strip()
    return next((k for k, v in CASES.items() if first == v["label"]), None)


def match(text, unused=False):
    key = explicit(text)
    if key in ("appointment", "quote_scope", "buying_group", "activation") and re.search(
        "投诉|差评|客诉|退卡|退款|不满意", text
    ):
        key = "recovery"
    if not key:
        if re.search("投诉|差评|客诉|退卡|不满意", text) and not re.search(PATTERNS["recovery"], text):
            return None
        if re.search(PATTERNS["redemption"], text):
            key = "redemption"
        elif unused and not re.search("退卡|退款|核销率", text):
            key = "activation"
        else:
            key = next((k for k, pattern in PATTERNS.items() if re.search(pattern, text)), None)
    if not key:
        return None
    row = CASES[key]
    return key, row["skill"], row["mode"]


def field(text, label):
    m = re.search(rf"(?:^|[，,、；;。\s])(?:{label})[：:\s]*([^,，；;。\n]{{1,40}})", text)
    return m[1].strip() if m else "待确认"


def _team(key, q, subject, solo):
    if key == "lost_orders":
        return (
            "先把顾客说过的话和店员的判断分开。每条记录只写一个结果。",
            [
                "选相近渠道和客单价的成交、丢单各几笔，去掉身份信息。",
                "圈出原话所指的价格、时间或规格。未回复单列，原因不清就保留未知。",
                "下轮只换一个问法，同类接待后再对比。",
            ],
            [("内部复看", "顾客最后问了什么？我们先答了这个问题吗？哪一条信息当时还没核实？")],
        )
    if key == "shift":
        item = field(q, "主推菜|主推品?")
        if item == "待确认":
            item = subject
        serving = bool(re.search("菜|锅|饭|餐", q + subject))
        drill = (
            "两位口味和饭量怎么样？我先核一下份量，够吃的话可以先少点。"
            if serving
            else "您打算用在什么场景？我先核对是否合适，再说价格和能安排的时间。"
        )
        return (
            f"今天围绕{item}练一次接待，指定一位同事负责更新变化。",
            [
                f"当班负责人确认可售量（{field(q, '可售数量|可售')}）与替代方案（{field(q, '替代品|替代')}）。",
                "接待先问需求，新人复述一遍。核对人查价格、使用条件和授权，售罄立刻通知。",
                "交接时写下最常被问的一句、没解决的事和下一位负责人。",
            ],
            [("接待演练", drill), ("交接模板", "未办事项____　已承诺____　负责人____　下次核对时间____")],
        )
    return (
        "先留出已答应的时间，再决定今天能新增几次。",
        [
            "以本周实际完成量算缺口。每次服务把准备和转场一起算上。",
            "先做已约客户的准备，再按剩余完整时段确认有意愿的客户。容量不足就调整目标或排期。",
            "收工只记完成量和实际耗时，明天重算。",
        ],
        [("收工记录", "实际完成____次　准备及服务____分钟　已约未完成____次　明天先办____")],
    )


def _acquire(key, q, subject, solo):
    if key == "storefront":
        sign = field(q, "招牌写着|招牌|门头文字")
        return (
            "站在路人能看到的位置，先看能否说出店里卖什么。",
            [
                "从对面和入口各看一遍，遮住品牌名后能否说出主营品类、服务对象和入口？",
                f"当前招牌信息「{sign}」。优先只改一处，先让{subject}的品类看得清。",
                "挑两个天气和施工条件相近的时段，按同样时长手工数路过、驻足和进店人数。",
            ],
            [("门头文案草稿", f"{subject}｜适合____的客人｜从____进店，先了解____")],
        )
    if key == "deal_page":
        return (
            "让两个人各看一次首屏，说清几个人能用、到店还要付什么。",
            [
                "看首图是否展示真实份量，标题写清套餐内容和适用人数。",
                "把另收费、不可用日期和预约要求移到下单前可见的位置。",
                "先改一项，比较同一时段的下单率，另查因误解条款产生的退款。",
            ],
            [
                (
                    "首屏核对稿",
                    "\n".join(
                        k + " · " + field(q, k) for k in ("人数", "包含", "另收费", "时段", "预约方式")
                    ),
                )
            ],
        )
    photography = bool(re.search("拍摄|商品图|摄影|上新", subject + q))
    place = (
        "商家上新前的准备会"
        if photography
        else ("现有合作方的公开答疑场" if solo else "周边互补门店的公开体验日")
    )
    tool = (
        "新品拍摄准备单（样品、用途、交付时间）"
        if photography
        else f"{subject}准备单（使用场景、时间、预算）"
    )
    return (
        f"先试一个入口，选{place}。",
        [
            f"先说清谁会用到{subject}，以及他在做哪件事时最需要帮助。",
            f"准备一份{tool}，对方不留联系方式也能独立使用。",
            "问合作方能否公开分享。只约主动想细聊的人，记下来源和实际面谈。",
        ],
        [("给合作方", f"下次有相关分享时，需要我准备一份{tool}吗？大家先自己对照，想聊具体问题的再来找我。")],
    )


ARRIVED = re.compile("(?<![未没不])(?:已到店|已面谈|已经来了|已完成(?:到店|面谈|服务))")
SETTLED = re.compile("已结清|已经收齐|已全部收齐|尾款(?:已|已经|全部|已全额)到账|已付清")
PAUSED = re.compile("争议|有异议|暂缓|暂停|不要催|不催|先别催|别再催")


def _close(key, q, subject, solo):
    if key == "appointment":
        meeting = "面谈" if solo else "到店"
        if ARRIVED.search(q):
            return (
                "这次已经见面，停止到场提醒。",
                ["记录实际到场时间。", "核对服务完成情况。", "只保留双方同意的下一步。"],
                [],
            )
        if re.search("改期|爽约|没到店|没来|未到场", q):
            line = "上次的时间不方便的话，需要我再查一下其他时段吗？暂时不定也没关系。"
        elif re.search("已约|已预约|双方确认|约好了|已确认预约|已完成预约", q):
            line = f"我想和您核对一下这次{meeting}的时间、地点和费用，有变化您可以告诉我。"
        elif (slots := field(q, "可约时间|可约")) != "待确认":
            line = f"我查到的备选时间是{slots}，您看哪个方便？也可以先不定。"
        else:
            line = "您工作日方便些，还是周末？我先查一下排期，合适的话再定。"
        return (
            line,
            [
                f"先核实{subject}的准备事项、所需时长和真实排期。",
                f"双方确认后发{meeting}时间、地点、费用和改期方式。",
                "按约提醒一次。未到时仅在对方同意下问要不要改期，未回复就停。",
            ],
            [("双方确认后填好再发", f"{meeting}项目____　时间____　地点____　费用____　改期方式____")],
        )
    if key == "quote_scope":
        fields = {}
        for k in ("必选", "可选", "交付", "售后"):
            matches = re.findall(rf"(?:^|[，,、；;。\s]){k}(?:[：:\s]+)([^,，；;。\n]+)", q)
            if len(matches) == 1 and len(matches[0]) <= 40 and sales_evidence.publishable(matches[0]):
                fields[k] = matches[0].strip()
        if re.search("不能对外|别告诉|仅供内部|全部待确认|都未确认", q):
            fields.clear()
        items = [f"{k} · {v}" for k, v in fields.items()]
        answer = "先把必须保留的项目、另收费的部分和交付条件放在一起对照，再看哪些能调整。"
        if gap := sales_evidence.missing_charge(q):
            answer = gap
        elif tiered := sales_evidence.tiered_quote(q):
            answer = tiered
        elif "交付" in fields and re.search("几点|哪个时间|什么时段", q):
            answer = f"交付写的是{fields['交付']}，具体时段还要核对排期。您哪段时间方便？"
        elif "本店总价" in q and "对方总价" in q and (diff := sales_evidence.difference(q)):
            answer = f"按这两份总价，相差{fmt(diff[0])}{diff[1]}。差在哪还得看明细，先逐项对照用量、施工范围和额外费用。"
        return (
            answer,
            [
                "确认用途、必须保留的结果和预算限制。",
                "同口径核对交付、附加费用和售后，确认可选项是否可拆。",
                "对方选好范围后由有权限的人重新核价，约一次确认时间。",
            ],
            [("范围对照", "\n".join([*items, answer]))],
        )
    plan = "\n".join(
        k + " · " + field(q, k)
        for k in ("使用方", "验收方", "预算方", "试用范围", "负责人", "成本", "验收条件", "反馈日")
    )
    return (
        "这次试用，您希望采购同事最先看到哪两项结果？我可以整理成一页，方便您内部讨论。",
        [
            "向对接人确认谁用、谁验收、谁批预算，各自最关心什么。",
            "先对齐小范围试用的工作量、费用、负责人和验收标准。",
            "由对接人决定是否需要一起核对，再按商定节点收反馈。",
        ],
        [("内部试用计划", plan)],
    )


def _retain(key, q, subject, solo):
    if key == "activation":
        if re.search("时间不合|没时间|太忙|时间不凑巧", q):
            line = "您一般哪个时间段方便？需要我帮您查一下能安排的时间吗？"
        elif re.search("不会约|找不到|入口|操作", q):
            line = "需要我把预约步骤发给您吗？找不到入口的话，咱们也可以一起看一下。"
        elif re.search("担心|顾虑|体验存疑", q):
            line = "开始之前还有哪些地方不放心？我先帮您把使用条件核实清楚。"
        else:
            line = "上次办好以后用起来顺利吗？是时间不凑巧，还是预约入口不好找？"
        return (
            line,
            [
                "核对购买与使用记录、联系许可和可用时间。",
                "一次只问一个障碍。不会操作给指引，时间不合查排期，体验顾虑交给负责人。",
                "完成第一次使用后再问体验。遇到争议，暂停推荐。",
            ],
            [("首次使用前核对", "使用入口____　预约步骤____　需带资料____　人工帮助方式____")],
        )
    if key == "segments":
        return (
            "先处理顾客主动问过的事。没有联系许可的先放一边。",
            [
                "去掉个人信息，每行用一个代号写清联系许可和最近状态。拒绝、刚联系过和售后未结者暂停营销。",
                "优先查明确要求通知的事。首购未用只给指引，快用完再问是否需要补货。",
                "没有新需求的沉睡顾客暂缓。按原顺序查看分组，一次只做一个动作。",
            ],
            [],
        )
    if re.search("确认已解决|顾客确认解决|对方确认解决", q):
        line = "谢谢您确认。我们把这次的情况记下来，后面有问题您随时告诉我。"
    elif re.search("已落实|处理完|解决了", q):
        line = "上次您提到的问题，现在处理结果符合您的预期吗？还有哪一步需要我跟进？"
    else:
        line = "我想先和您核对，上次提到的问题还有哪里没解决？您希望我怎么同步后续进度？"
    return (
        line,
        [
            "查原承诺、负责人、完成凭据与下一核对日。",
            "对方愿意接收进度时，只说明已落实的改动与待办。",
            "顾客确认后结案。未解决的继续交给责任人，不顺带推销或求评价。",
        ],
        [("内部交接", "原承诺____　责任人____　完成凭据____　仍待处理____　顾客确认____")],
    )


def _campaign(q, subject, solo, industry, report):
    if report.stop:
        return (
            "接待或成本额度不足，先暂停活动。",
            ["先停止招募，不再收报名。", "核对可接人数、每份成本与总预算。", "先兑现已有预约，确认有余量再安排下一轮。"],
            [],
        )
    scripts = [("现场分工", "接待____　履约____　确认范围____　费用____　时段____　停止条件____")]
    measure = "活动后只看目标对应的实际结果，再决定是否继续。"
    if re.search("满桌|满档|饱和|二访|复购|再来", q):
        measure = "同一批首购顾客，约定相同观察期。分开记再次到场和再次付款人数，领券不算二访。"
        primary, alt, prep = (
            "结账时邀请下次平日体验",
            "自愿参加新品投票",
            "先核实下次的空闲时间，当前满档就不再加客",
        )
    elif re.search("加购|连带|客单", q):
        primary, alt, prep = (
            "结账前示范一组互补搭配",
            "提供可选配件清单",
            "先核对单买与组合总价，够用就不加购",
        )
    elif re.search("补位|闲时|空档", q):
        primary, alt, prep = (
            "按序询问同意候补的人",
            "公开闲时预约说明",
            "逐段核对人员和可用时间，满档立即停止",
        )
    elif re.search("拉新|新客|获客", q):
        primary, alt, prep = (
            "小范围预约体验",
            "互补伙伴联合答疑",
            "记录顾客自愿提供的来源，确认体验接待能力",
        )
        measure = "按来源记录首次有效咨询、首次付款和全额退款人数，按实际支出核算每位新客成本。"
        if report.metrics and (scene := promotion_for(q, industry, subject, solo=solo)):
            primary, alt = scene.topic.rstrip("？"), "先做一次偏好投票"
            prep = scene.visual + "。有人主动咨询，再" + scene.check
            scripts.insert(0, ("活动预热", scene.tip + scene.question))
    else:
        primary, alt, prep = (
            "先试一次需求投票",
            "确认场次后小范围体验",
            "目标还未确定，先问想拉新、补闲时、加购还是促二访",
        )
    if not report.metrics:
        return (
            "先核对活动能接多少人。预算和容量未齐，只征求意向。",
            [prep + "。", "按实际意向估算成本，不公布名额，不收报名。", "补齐可接人数、预算、限量和单份成本，再定执行上限。"],
            scripts,
        )
    return (
        f"首选 · {primary}。备选 · {alt}。",
        [prep + "。", "按执行上限安排人员和物料。核实库存、费用、日期和参与条件再公开，达到上限就停。", measure],
        scripts,
    )


def _operate(key, q, subject, solo):
    if key == "pilot":
        return (
            "先核实愿意按实际价格购买的数量，再决定做几件。",
            [
                "确认产能、保存条件、价格、取货时间和可接受损耗。",
                "两款尽量保持份量、售价和展示条件一致，兴趣投票与确认预订分开。",
                "分别登记每批的实做、实售、剩余和回购，按实际需求调整。",
            ],
            [
                (
                    "征集意向",
                    "这次打算先小范围试两款，您更想试哪种？价格和取货时间确认后，我再和想预订的朋友核对。",
                )
            ],
        )
    return (
        "先对一批券，找出还没到使用期、约不上、改期和退款分别有多少。",
        [
            "核对售出、退款、核销和统计截止日，检查券是否已进入可用期。",
            "从购买页走一遍预约，检查时段、另付费用、改期与可用名额。",
            "先解决约不上的原因。只在授权渠道提供一次预约帮助。",
        ],
        [("顾客需要预约时", "您想哪天来，几位一起？我先核实这张券能用的时间，再看要不要预约。")],
    )


def _finance(key, q, subject, solo):
    if key == "channels":
        return (
            "先按同样的获客周期和后续观察期比较，订单多的一边未必留下更多贡献。",
            [
                "按首次付费来源去重。老客再买不算新客，来源不明的另列。",
                "获客投入除以新增付费人数。实收依次扣未抵扣的退款、商品和履约变动成本、平台费及获客投入。",
                "对比同一观察期的总贡献、人均贡献和二购率，再决定下一轮小额试验。每项成本只算一次。",
            ],
            [
                (
                    "每渠道一行，确实为零请填 0",
                    "渠道名 新付费__人 实收__ 退款__ 商品成本__ 履约成本__ 平台费__ 获客投入__ 二购__人 观察期__",
                )
            ],
        )
    if key == "stock" and not re.search("尾码|尺码|服装|试穿|衣服|鞋子", q + subject):
        return (
            "先核实还能按原价卖出多少，只处理超出这部分的可售库存。",
            [
                "按批次分开可售、已预订和不可售的数量。确认下一批货能否调整。",
                "先试小范围组合或分批自提。算上包装与配送，保留单卖原价。",
                "对照净售出、损耗与同期正价销售，达到目标或触及底价就停。",
            ],
            [("确认可售后", "这批还有部分余量，我先核对规格和可以取货的时间，您再决定。")],
        )
    if key == "stock":
        return (
            "先分货，再决定联系谁。正价新品保留原来的陈列。",
            [
                "分出在售正价品、可售尾货与不可售品。尾货逐款登记库龄、实测尺码、数量与底价。",
                "只给尾货做搭配展示或预约试穿，核实尺码和库存后再通知愿意接收信息的人。",
                "核对实际回款、退货与同期正价销售，达到库存目标或触及底价就停。",
            ],
            [("核实有货且顾客同意后", "上次您想找的尺码，我可以把实量数据发给您看看吗？合适的话再约试穿。")],
        )
    if PAUSED.search(q) or SETTLED.search(q):
        return (
            "暂停催款，先核实当前状态。",
            [
                "标明争议、暂缓或已付清。",
                "查看交付、验收与回单，分开争议部分和已确认部分。",
                "由负责人按约定核对。结清后结束原待办。",
            ],
            [],
        )
    accepted = bool(
        re.search("已验收|验收通过", q) and not re.search("(未|没有|没|不).{0,3}验收|验收未通过", q)
    )
    line = (
        "这次验收后的款项想和您对一下，方便确认目前的付款进度或还缺哪些资料吗？"
        if accepted
        else "上次交付的文件都收到了吗？我想核对一下验收进度，缺哪份资料我可以一起补齐。"
    )
    return (
        line,
        [
            "按节点列交付清单、验收凭据、到期应收和已到账金额。",
            "先补齐缺失的资料。未验收先问验收进度，已验收再核实约定节点。",
            "由商家确认下次核对时间，到账后结束原提醒。",
        ],
        [("内部对账单", "交付记录____　验收状态____　付款节点____　已核实到账____　待补材料____")],
    )


HANDLERS = {
    "带团队": _team,
    "获客": _acquire,
    "促成交": _close,
    "留客户": _retain,
    "做活动": _operate,
    "算收益": _finance,
}


def card_for(key, query, subject, role, industry=""):
    item = CASES[key]
    text = re.sub(r"^" + re.escape(item["label"]) + r"[，,：:\s]*", "", query.strip())
    if text == item["question"]:
        text = ""
    report = Report(text)
    calculate = getattr(report, key, None)
    if calculate:
        calculate()
    if key == "campaign_choice":
        lead, steps, scripts = _campaign(text, subject, role == "solo_advisor", industry, report)
    else:
        lead, steps, scripts = HANDLERS[item["group"]](key, text, subject, role == "solo_advisor")
    title = item["label"]
    if key == "quote_scope" and not text:
        lead = "先看客户有没有明确说过预算、范围或时间不合适。对方没表态时，别先降价。"
        scripts = []
    if key == "activation":
        title = "已购未用 · " + title
    if key == "collection" and report.stop:
        lead = "请先核对到账情况，停止催款。"
    if report.stop:
        scripts = []
    if key == "segments":
        # Never offer a marketing script for people who have not given permission.
        examples = {
            "优先核实主动需求": (
                "已核实到货且顾客要求通知",
                "上次您问的那款到了。需要我先拍一下规格给您确认吗？",
            ),
            "协助首次使用": ("同意回访且还没开始用", "需要我把第一次使用的步骤发您吗？"),
            "核对余量": ("同意补货提醒", "您手头还够用吗？想补的时候我可以先帮您查查库存。"),
        }
        eligible = {m["value"] for m in report.metrics}
        scripts = [sample for status, sample in examples.items() if not text or status in eligible]
        if text and not scripts:
            lead = "这批记录先不发营销消息，按下列状态核对。"
    closed = (
        key == "segments"
        and text
        and not scripts
        or key == "collection"
        and (report.stop or SETTLED.search(text))
        or key == "appointment"
        and ARRIVED.search(text)
        or key == "recovery"
        and re.search("确认已解决|顾客确认解决|对方确认解决", text)
    )
    action = {
        "kind": key,
        "group": item["group"],
        "watch": item["watch"],
        "hint": item["hint"],
        "prefix": item["label"],
        "metrics": report.metrics,
        "checks": report.checks,
        "scripts": [{"label": label, "text": script} for label, script in scripts],
        "drafts": [] if closed else business_todos.drafts(text, item["stage"], item["todo"]),
    }
    action["internal"] = key == "segments" or (key == "quote_scope" and not text) or bool(closed)
    if key in PHOTOS:
        action["photo"] = "门头实拍" if key == "storefront" else "团购页截图"
    card = {"title": title, "businessAction": action}
    if item["mode"] == "sales_coach":
        card.update(sayDirectly=lead, actionChecklist=steps, caution=item["guard"])
    else:
        card.update(highlight=lead, steps=steps, safetyAndCompliance=item["guard"])
    if key == "stock":
        card["costEstimate"] = "先核实单件成本、售价和退货，再决定每款能让多少。"
    return card
