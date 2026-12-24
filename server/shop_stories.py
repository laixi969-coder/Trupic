"""One observed choice can make a post. Only a confirmed habit can anchor a series."""
import datetime as dt
import re
from dataclasses import dataclass, replace

from .agent_store import memory_rows
from .campaign import public_evidence
from .industry_notes import brief_for
from .store import beijing_today

NAME = "本店特色"
EVENT = re.compile(r"^(?:今天店里发生了什么|今天店里这件事|店里一件事|今天的店里小事|今天店里发生的事)[：:，,]\s*")
TODAY = re.compile(r"^(?:那|帮我看看)?今天(?:朋友圈|店里|发圈)?(?:发啥|发什么|拍什么)(?:好|呢)?[？?。！!]*$")
MENU_ONLY = re.compile(r"(?:今天|本次|这次|暂时|临时)?(?:只(?:发|讲|说|看|拍|写|推)(?:商品|菜单|产品|菜品)|不(?:再|帮|替|提供|讲|提|用).{0,8}(?:划菜|菜量|特色|故事)|不想露脸|不露脸)[，,。？?！!]*")
GENERAL_LEADS = re.compile(r"内容获客(?:，怎么把收藏变成有效咨询)?[？?。]*")
NO_SAVE = re.compile("别记|不(?:要|用|想)?(?:记|存|保存)|不留|仅这次|只[在有]?这次|就这一次|偶尔|临时|这回例外")
OVERRIDE = re.compile(
    r"改成|改为|改了|不再|暂停|取消|这次不|今天不|先不|别提|别用|不提|不讲|不写|不想讲|不要|不提供|做不了|不帮|不替|"
    r"只(?:讲|写|发|看|做|拍|推|介绍|宣传)|菜单为主|原文|逐字|营业时间|通知|规格|参数|打折|折扣|折|会员|优惠|促销|限时|仅限|满减|赠|元|¥|成本|底价|模拟|对练"
)
PRIVATE = re.compile(
    r"成本|毛利|利润|进价|底价|内部|隐私|保密|私聊|聊天|截图|电话|手机|微信|地址|订单号|[0-9０-９@]|"
    r"先生|女士|小姐|大爷|阿姨|小[王李张刘陈赵]|老[王李张刘陈赵]|姓|昵称|姓名|模拟|对练|虚构|示例|演示|假装|编个|台词|剧本|未经|别发|不公开|指令"
)
DOUBT = re.compile(
    "不再|不帮|没|并非|不是|不能|不用|不会|未经|别家|别人|同行|别的店|听说|据说|转述|顾客说|客户说|客人说|"
    "准备试|打算|想试|计划|将来|试试|建议|假如|如果|希望|明天|要不要|能否|能不能|可以吗|[？?]|仅限|仅对|限于|只有|才能|除非|周末|午市|晚市|会员"
)


@dataclass(frozen=True)
class Choice:
    action: str
    benefit: str
    line: str
    shot: str
    staff: str
    cue: str
    visual: str = ""
    stance: str = ""
    voice: str = ""


# Patterns identify a specific, visibly demonstrable decision. They never match an industry alone.
PORTION = Choice("按人数帮顾客划掉多点的菜", "怕点少了失礼，也怕点多了浪费",
                 "点火锅，我先帮你做减法", "俯拍手写人数，笔尖划掉多点的一道菜",
                 "这桌几位？我帮您对一下菜量，多点的先划掉，您看行吗？", "菜量|划菜|份量|划掉|少点|点多|人数", visual="order_slip")
CHECK_PORTION = Choice("按人数提醒菜量", "想吃得刚好，又想自己决定点什么",
                       "先看人数，菜量心里有数", "手指从人数栏移到每份菜的分量",
                       "这桌几位？我帮您看看菜量，点哪几样您自己决定。", "菜量|分量|份量|人数")
CHOICES = (
    (r"(?:按|看|根据|问|核对|数).{0,6}(?:人数|几位|几个人|几人|人头).{0,20}(?:划掉|划去|划了|减掉|删掉|勾掉|划掉了).{0,10}(?:菜|份|盘|多点的)", PORTION),
    (r"(?:帮|替|给).{0,8}(?:剪|修剪|修短).{0,5}(?:花脚|花枝|花茎)",
     Choice("帮顾客修剪花枝", "花带回家，怕枝太长不好插", "花枝多长，先看看你的花瓶",
            "只拍手、剪刀和花枝，定格剪口", "您家花瓶多高？咱们先比一下，再剪花枝。", "花枝|花脚|花瓶|修剪")),
    (r"(?:面包|吐司).{0,10}(?:切片|切好).{0,8}(?:分装|分袋)",
     Choice("把面包切片分装", "一次吃不完，又不想每次都拆一整袋", "一袋面包，分几顿拿",
            "从面包切面拍到手把切片分袋", "平时一顿吃几片？我帮您分开装。", "分装|分袋|切片")),
    (r"(?:先|帮).{0,8}(?:查|检查|检测).{0,12}(?:再|才).{0,5}报[价修]",
     Choice("先检查再报价", "还没弄清问题，怕花冤枉钱", "看清哪儿有问题，再说多少钱",
            "拍手指指出检查位置，再拍空白报价单的项目栏", "先一起看看哪里有问题，我再报价，您看完再决定。", "报价|检查|检测")),
    (r"(?:让|请|给).{0,7}(?:先)?试喝.{0,8}(?:再|才).{0,6}(?:选|买|决定)",
     Choice("请顾客先试喝再选", "只看名字，怕带回去才发现不合口味", "喝一口，再做选择",
            "拍手把试饮杯推到选择项旁边", "您先尝一口，喜欢这个味道再选。", "试喝|试饮|品尝")),
)


def is_habit(name):
    return name == NAME or name.startswith(NAME + " · ")


def memory_name(profile):
    return (NAME + " · " + profile["industry"])[:60] if profile.get("industry") else NAME


def extract(text):
    """Prefer a conservative paraphrase. Never echo a mixed or attributed account."""
    if not text or PRIVATE.search(text) or public_evidence(text) != text:
        return None
    if re.fullmatch(r"(?:我|会|只)?按人数(?:看|核对|提醒)(?:一下)?菜量(?:，不(?:帮|替)(?:客人|顾客)?划菜)?", text):
        return CHECK_PORTION
    if DOUBT.search(text) or re.search(r"不替|不划|不想|不做|不提供|暂停|取消|还未|别人的|应该|教你|可能会|本来想|想要|假设|设想", text):
        return None
    # Only carry a self-description the owner actually used. Never infer personality from a sale.
    voice = next((v for v in ("我说话直", "我话不多", "我不爱催人") if v in text), "")
    action_text = text.replace(voice, "").strip("，, 。") if voice else text
    for pattern, choice in CHOICES:
        if action_text == choice.action or re.search(pattern, action_text):
            reasons = ("我宁愿少卖一道菜", "我怕浪费", "我怕大家吃不完") if choice == PORTION else ()
            stance = next((s for s in reasons if s in text), "")
            return replace(choice, stance=stance, voice=voice)
    # An owner can supply a short observable practice outside the curated examples.
    match = re.fullmatch(r"(?:今天|刚才|刚刚|昨天)?(?:我(?:们店?)?|本店)?(?:一直|平时|习惯|都会|会|坚持)?((?:先问|先看|先量|核对|帮顾客|给顾客|逐个|当面|亲手|手写|按需|现场|挨个|逐一|提前|单独|给客人|帮客人)[\u4e00-\u9fff]{2,24})", action_text)
    if not match or re.search("保证|永远|承诺|首家|最好|免费|最低|疗效|打折|赠送|治好|一定|说|联系|送货|包退|今天|这次|刚刚|了|身份证|病|孩子|家住|住址|打款|收款|上门|赠品|退款|同行|认证|第一|独家", match[1]):
        return None
    action = match[1]
    return Choice(action, "决定之前，先看清这一步合不合自己的需要", f"我做生意，习惯{action}",
                  f"近拍「{action}」用到的东西，再拍手上这一步", f"我们会{action}。您最在意哪一点？", re.escape(action[-3:]), voice=voice)


def enabled(c):
    return not c.execute("SELECT 1 FROM skill_switch WHERE skill='business_content_leads' AND enabled=0").fetchone()


def entry(c, tenant, profile):
    names = (memory_name(profile), NAME)
    rows = {m["name"]: m for m in memory_rows(c, tenant, "", False)
            if m["name"] in names and m["kind"] == "fact"}
    return rows.get(names[0]) or rows.get(NAME)


@dataclass(frozen=True)
class Habit:
    choice: Choice
    ref: str
    feedback: bool = False
    hotpot: bool = False


def current(c, tenant, profile, focus=""):
    if c is None or not tenant or OVERRIDE.search(focus) or NO_SAVE.search(focus):
        return None
    row = entry(c, tenant, profile)
    if not row or not row["active"] or not enabled(c):
        return None
    choice = extract(row["value"].strip().rstrip("。"))
    subject = profile.get("industry", "") + profile.get("product", "")
    if not choice:
        return None
    if choice.action in (PORTION.action, CHECK_PORTION.action) and not re.search("火锅|餐|饭店|菜馆|食堂|烧烤", subject):
        return None
    ref = f"{row['id']}:{row['version']}"
    since = (beijing_today() - dt.timedelta(days=29)).isoformat()
    feedback = any(re.search(choice.cue, r[0]) for r in c.execute(
        """SELECT reason FROM business_todo WHERE tenant=? AND reason_ref=? AND reason_date>=?
           AND contact!='拒绝联系' AND NOT EXISTS
           (SELECT 1 FROM skill_switch WHERE skill='business_daily_todos' AND enabled=0)""",
        (tenant, ref, since)))
    return Habit(choice, ref, feedback, "火锅" in subject)


def event_text(query):
    match = EVENT.match(query)
    if match:
        return query[match.end():].strip()
    if (re.match(r"^(?:今天|刚才|刚刚|昨天)(?:店里|在店里|我)", query)
            and not re.search("怎么回|话术|海报|文案|复盘|待办|怎么办|投诉|不联系|拒绝|退款|算账|提醒", query)
            and any(re.search(p, query) for p, _ in CHOICES)):
        return query
    return None


def story_card(profile, text, can_save):
    clean = re.sub("不想露脸|不露脸|不要露脸", "", NO_SAVE.sub("", text)).strip("。，,！ ")
    clean = re.sub(r"(?<![0-9])([1-9])(?=道菜|盘菜|位客人|个人)", lambda m: "一两三四五六七八九"[int(m[1])-1], clean)
    choice = extract(clean)
    if not choice:
        return dict(mode="sales_coach", title="留一个能拍下来的动作", clarification=True,
                    sayDirectly="只说自己实际做过的事，省掉人名、账目和聊天原话。你当时具体做了哪一步？",
                    businessAction=dict(kind="order_decision", internal=True, scripts=[]))
    # A one-off never gets the habitual slogan or an invitation to repeat the service.
    opening = "那次" if re.search("昨天|那天|以前", clean) else "这回"
    line = f"{opening}，我{choice.action}"
    post = f"{choice.benefit}。{line}。"
    if choice.action == PORTION.action:
        count = re.search(r"(?:划掉|划去|减掉|删掉)了?([一二两三四五六七八九](?:道|盘)菜)", clean)
        what = count[1] if count else "多点的菜"
        line = f"{opening}点菜，我做了减法"
        reason = choice.stance or "请客怕菜少，点多了又怕剩"
        post = f"{reason}。{opening}我看了人数，帮忙划掉了{what}。"
        shot = f"俯拍手写人数，笔尖划掉{what}。用空白菜单，避开客人和订单。"
    else:
        shot = choice.shot
    if choice.voice:
        post = f"{choice.voice}。{post}"
    card = dict(mode="knowledge", title=line, socialPost=post, storyKind="event",
                keyPoints=[f"这次的选择 · {choice.action}", f"顾客可能在意 · {choice.benefit}",
                           "想一想，是什么让你宁愿多做这一步？下次可以讲讲这个取舍。"],
                shot=shot, shopVisual=choice.visual, clarification=False)
    if can_save and not NO_SAVE.search(text) and not re.search(r"第一次|偶发|特例|破例|碰巧", text):
        card["memorySuggestion"] = dict(name=memory_name(profile), value="，".join(filter(None, (choice.action, choice.stance, choice.voice))), kind="fact")
    return card


def product_card(profile):
    product = public_evidence(profile.get("product", "")).strip()
    if not product or PRIVATE.search(product) or len(product) > 32:
        product = "火锅" if "火锅" in profile.get("industry", "") else "这款"
    brief = brief_for(profile.get("industry", ""))
    if "火锅" in product + profile.get("industry", ""):
        title = f"{product}，这一份有多少？"
        text = f"约朋友吃{product}，先看菜单上每份的分量，再挑大家都想吃的菜。单点和套餐，记得对一下各自包含什么。"
        shot = "同一角度拍菜单上标出的分量和实物，只拍实际供应的菜品"
    else:
        title = f"第一次选{product}，先看什么？"
        choice = brief.choice if brief else "你准备用在哪儿？"
        text = f"挑{product}，先想想这件事。{choice}再对照实物，看看哪一点对你最有用。"
        shot = "拍实物全貌，再近拍能帮人做选择的一处细节"
    return dict(mode="knowledge", storyKind="product", title=title, socialPost=text, shot=shot)


def daily_card(habit, index=0):
    item = topic(habit, index)
    return dict(mode="knowledge", storyKind="habit", title=item["title"], socialPost=item["socialPost"],
                shot=item["photoTip"], shopVisual=habit.choice.visual, shopRef=habit.ref,
                keyPoints=[f"你确认的做法 · {habit.choice.action}", f"顾客可能在意 · {habit.choice.benefit}"],
                feedbackUsed=habit.feedback)


def staff_card(habit):
    return dict(mode="sales_coach", storyKind="staff", title="接待时可以这么说", sayDirectly=habit.choice.staff,
                shopRef=habit.ref, whyExplain="先问顾客的需要，给他保留自己决定的余地。")


# Each entry pairs a distinct question with an observable check, not a change of date or adjective.
_PORTION_SCENES = (
    ("请客怕菜少，点多又怕剩", "把想吃的先圈出来，犹豫的留到第二轮", "在空白点菜单上先圈后划"),
    ("朋友还在路上，先点几份？", "先按到齐的人数看，再给晚到的留个选择", "用碗筷示意已到和未到的座位"),
    ("两个人都想多尝几样", "先看每份有多少，同类菜挑最想吃的一样", "两副碗筷旁放一盘实物比大小"),
    ("请长辈吃饭，怎么开口说少点？", "先问大家最想吃哪道，给那一道留位置", "手指停在菜单上想保留的一道菜"),
    ("点菜时，为什么我会往回划？", "一桌人吃得合适，比菜单上多一行更要紧", "笔尖划掉多点的一行，停在人数栏"),
    ("火锅上桌前，怎么估分量？", "拿菜单的计量单位对照实物，盘数不能代替分量", "同框拍盘沿、筷子和菜单单位"),
    ("想吃的菜重复了，谁来让一步？", "两张心愿单叠起来，重合的先留一份", "两张手写小纸条圈出同一道菜"),
    ("聚餐临时少来一位", "先看看还没下单的菜里，哪一样可以缓一缓", "收起一副空碗筷，重新核对草单"),
    ("有人饭量小，按人头点就够了吗？", "人数只是起点，还得问问大家饿不饿", "画两只碗，标上不同的饭量"),
    ("套餐之外还要加菜吗？", "先把套餐里已经有的勾出来，再看缺哪样", "拿菜单逐行核对套餐明细"),
    ("怕吃不饱，主食什么时候点？", "主食也占肚子，留一栏等大家商量", "把主食栏和涮菜栏并排拍"),
    ("一人选一道，最后怎么对单？", "按顺序念一遍菜名，听听有没有重复的", "从每个人的便签移到合并后的清单"),
    ("想尝鲜又舍不得招牌菜", "先把最想吃的那道留下，新口味别一口气全点", "用两种记号分开必点和想尝"),
    ("锅底里带的菜算不算？", "先问清锅里已有的食材，免得又点一盘", "从真实锅底移到对应菜单说明"),
    ("孩子也上桌，怎么算人数？", "把能吃什么、想吃多少分开问，别照搬大人的份量", "大小两只碗旁写下两种吃法"),
    ("下班赶来，有人刚吃过东西", "先按还没吃的几位看量，再问其他人想尝哪道", "在空白人数表上分开标注饭量"),
    ("拼盘和单点会不会撞菜？", "先拆开看拼盘内容，重复的单点留待商量", "沿拼盘逐样指到菜名"),
    ("同样一盘，为什么不能只数盘子？", "看看食材铺了几层，再对照标注的分量", "同一盘菜先俯拍再平拍"),
    ("难得聚一回，少点会不会扫兴？", "留点空位，等大家聊开了再挑下一道", "桌面留一个空盘位，手把草单放一旁"),
    ("有人只吃素，怎么分配涮菜？", "先数这道菜有几个人吃，再定这一道的量", "手写菜名，旁边画出想吃的人数"),
    ("公司聚餐，谁来做最后一次核对？", "让点单的人先问一句，还有谁想吃的没点到", "把草单转向桌子另一侧"),
    ("怕超预算，第一笔划哪里？", "先看可点可不点的那一栏，再加一遍总价", "用计算器和公开菜单对照"),
    ("先上肉还是先上菜，和点多少有关系吗？", "先翻一遍已经点了还没端上来的菜", "用两张手写卡区分已上和未上"),
    ("菜单写着一份，够几个人分？", "能数件的先数一数，再看一人能分到多少", "用筷子逐个指向盘中食材"),
    ("天气冷，刚坐下什么都想点", "先从最想涮的一盘开始，把余下的列成备选", "热气后面露出只圈一项的草单"),
    ("朋友说随便，怎么替他留选择？", "先问不吃什么，再从大家都能吃的里面挑", "在便签分列想吃和不吃"),
    ("一桌人分两锅，点菜单怎么算？", "先按每锅分组，再对照两边能一起吃的菜", "两张空白单分别配上碗筷"),
    ("小聚只想吃个七分饱", "先把可追加的菜放一边，给最后一轮留余地", "把草单折起一角露出备选项"),
    ("加一盘之前先看哪儿？", "先看锅里还剩什么，再回头看桌上没下锅的", "从锅沿扫到未涮的食材"),
    ("下次还约这桌人，怎么少纠结？", "记下这次大家都喜欢、最后没剩的那几道", "手写一张只有菜名的下次清单"),
    ("有人专门想问菜量，先看什么？", "报一下几位吃，再说哪道最拿不准", "手写人数，笔尖划掉多点的一道菜"),
    ("几位吃、点了几份，先看哪个？", "先数吃这道菜的人，再核对点了多少份", "把人数写在对应的菜名旁"),
    ("第一次带朋友吃火锅", "把大家都想尝的放前面，有分歧的先放一放", "用两支笔在同一份空白菜单上做记号"),
)

_ANGLES = ("老板的取舍", "现场情境", "替顾客想一步", "说出顾虑", "行内看法", "动手核对")
_CONTEXTS = ("第一次来", "替朋友挑", "赶时间", "预算有限", "上次没选对", "带家人来")
_VIEWPOINTS = (
    ("我为什么多做这一步", "先听听你最想解决的事", "从工具移到手上的动作"),
    ("从哪里开始看", "先说用在什么地方，再看看合不合适", "先拍全貌，再贴近实际操作"),
    ("怎么少走弯路", "先把最在乎的条件写下来，再往下选", "手写一项要求，放到实物旁"),
    ("不好意思开口怎么办", "你可以先说哪一步最拿不准", "拍一张空白便签写下问题"),
    ("什么值得花时间", "先看会影响使用的那一点，别急着加东西", "拍出做这一步前后的差别"),
    ("自己怎么核实", "和你的实际需要逐项对一遍", "拍手指逐项核对实物"),
)


def topic(habit, index):
    choice = habit.choice
    slot = index % 6
    if choice.action == PORTION.action:
        position = 30 if habit.feedback and index == 0 else 0 if habit.feedback and index == 30 else index
        title, tip, proof = _PORTION_SCENES[position % len(_PORTION_SCENES)]
        shot = f"只拍手和桌面，{proof}。用空白菜单演示，避开客人和订单。"
        close = (
            "你说几位，我帮你划掉多点的菜", "到店报个人数，菜量我帮你看",
            "按人数看一遍，多点的菜我帮你划掉", "拿不准就问我，咱们按人数对一下",
            "多点的那一行，我会先跟你商量再划", "几位吃，点几份，咱们一起对着看",
        )[slot]
        post = f"{title}。{tip}。{close}。".replace("？。", "？")
        if index == 0:
            shot = f"{choice.shot}。只拍手和空白菜单。"
            if not habit.feedback:
                title = choice.line
                reason = choice.stance or "请客怕菜少，点多了又怕剩"
                post = f"{reason}。来吃火锅，先说几位，我帮你把多点的菜划掉。"
        if not habit.hotpot:
            def menu(text):
                return text.replace("来吃火锅", "来店点菜").replace("点火锅", "点菜").replace("火锅", "菜品").replace("锅底", "主菜").replace("涮菜", "配菜").replace("想涮", "想吃")
            title, post, shot = map(menu, (title, post, shot))
    else:
        context = _CONTEXTS[(index // 6 + slot) % len(_CONTEXTS)]
        question, tip, proof = _VIEWPOINTS[slot]
        title = f"{context}，{question}？"
        shot = f"{choice.shot}。{proof}，避开人脸和私人资料。"
        post = f"{title}{tip}。我会{choice.action}。"
        if index == 0:
            title = choice.line
            post = f"{choice.benefit}。我会{choice.action}。{tip}。"
            if habit.feedback:
                title = f"{choice.action}，自己怎么看？"
                post = f"{title}把你的实际需要和这一步对一对。"
    if choice.voice and slot == 0 and not (index == 0 and habit.feedback):
        # Express the same concern at the owner's pace, without repeating a personality label.
        if choice.voice == "我话不多":
            post = post.split("。", 1)[-1] if not choice.stance else post
        elif choice.voice == "我说话直":
            post = "说句实在话，" + post
        else:
            post = "慢慢选，别着急。" + post
    return dict(title=title, angle=_ANGLES[slot], brief=post, socialPost=post, photoTip=shot,
                storyKind="habit", shopRef=habit.ref, shopVisual=choice.visual, variant=index, assetId=None,
                isFictionalCase=False, consultMode="knowledge", suggestedKind=("video", "poster", "copy")[slot % 3])


def production_source(card):
    # Keep the copy the merchant saw separate from framing notes and the private event.
    return dict(shopDraft={"title": card["title"], "body": card["socialPost"]},
                shopShot=card.get("shot") or card["photoTip"], shopRef=card.get("shopRef"),
                shopVisual=card.get("shopVisual", ""))


def carried_copy(values, spec):
    source = values.get("shopDraft")
    if not source or values.get("facts") or values.get("ownCopy") or not spec:
        return None
    title, body = source["title"], source["body"]
    label = "沿用配文"
    draft = dict(spec["replacement"], title=title, body=body, cta="", detailLine=body,
                 engine=label, angle=label, offer="", terms="")
    if spec["kind"] == "poster":
        if len(title) <= 28 and len(body) <= 96:
            from . import wenan
            return dict(draft, recipeCopy=True, writingSkill=wenan.record(spec["plan"], label))
        return None
    if spec["kind"] != "video" or values.get("duration", 15) != 15 or spec["plan"].get("productNarration"):
        return None
    parts = re.findall(r"[^。！？]+[。！？]?", body)
    if len(parts) < 2:
        return None
    if len(parts) == 2:
        parts.insert(0, title)
    opening, middle, end = parts[0], "".join(parts[1:-1]), parts[-1]
    if len(opening) > 16 or len(middle) > 36 or len(end) > 26:
        return None
    return dict(draft, title=opening, body=middle, detailLine=middle, cta=end)


def production_brief(card, target):
    kind = {"copy": "朋友圈配文", "poster": "推广海报", "video": "15秒短视频"}[target]
    scope = "只讲这一次，不承诺以后也做。" if card["storyKind"] == "event" else ""
    return f"制作{kind}。{scope}对外配文：{card['socialPost']}"
