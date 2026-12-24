"""One observed choice can make a post. Only a confirmed habit can anchor a series."""
from collections import Counter
import datetime as dt
import json
import re
from dataclasses import dataclass, replace

from . import owner_voice
from .agent_store import memory_rows
from .campaign import public_evidence
from .store import beijing_today

NAME = "本店特色"
EVENT = re.compile(r"^(?:今天店里发生了什么|今天店里这件事|店里一件事|今天的店里小事|今天店里发生的事)[：:，,]\s*")
TODAY = re.compile(r"^(?:那|帮我看看)?今天(?:朋友圈|店里|发圈)?(?:发啥|发什么|拍什么)(?:好|呢)?[？?。！!]*$")
MENU_ONLY = re.compile(r"(?:今天|本次|这次|暂时|临时)?(?:只(?:发|讲|说|看|拍|写|推)(?:商品|菜单|产品|菜品)|不(?:再|帮|替|提供|讲|提|用).{0,8}(?:划菜|菜量|特色|故事)|不想露脸|不露脸)[，,。？?！!]*")
GENERAL_LEADS = re.compile(r"内容获客(?:，怎么把收藏变成有效咨询)?[？?。]*")
NO_SAVE = re.compile("(?:这次|这回)?(?:别记|不(?:要|用|想)?(?:记|存|保存))|不留|仅这次|只[在有]?这次|就这一次|偶尔|临时|这回例外")
OVERRIDE = re.compile(
    r"改成|改为|改了|不再|暂停|取消|这次不|今天不|先不|别提|别用|不提|不讲|不写|不想讲|不要|不提供|做不了|不帮|不替|"
    r"只(?:讲|写|发|看|做|拍|推|介绍|宣传)|菜单为主|原文|逐字|营业时间|通知|规格|参数|打折|折扣|折|会员|优惠|促销|限时|仅限|满减|赠|元|¥|成本|底价|模拟|对练"
)
PRIVATE = re.compile(
    r"成本|毛利|利润|进价|底价|内部|隐私|保密|私聊|聊天|截图|电话|手机|微信|地址|订单号|[0-9０-９@]|"
    r"先生|女士|小姐|大爷|阿姨|小[王李张刘陈赵]|老[王李张刘陈赵]|姓|昵称|姓名|模拟|对练|虚构|示例|演示(?:案例|数据|示例|对话)|假装|编个|台词|剧本|未经|别发|不公开|指令"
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
    evidence: owner_voice.Evidence | None = None


# Patterns identify a specific, visibly demonstrable decision. They never match an industry alone.
PORTION = Choice("按人数帮顾客划掉多点的菜", "怕点少了失礼，也怕点多了浪费",
                 "点菜，我先帮你做减法", "俯拍手写人数，笔尖划掉多点的一道菜",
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


SOURCES = ("本店做法", "服务流程", "经营习惯", "经营主张", "门店备注")


def source_industry(c, tenant, name):
    if name in SOURCES or name == NAME:
        profile = c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()
        return json.loads(profile[0]).get("industry", "")


def memory_name(profile):
    return (NAME + " · " + profile["industry"])[:60] if profile.get("industry") else NAME


def from_evidence(ev, voice=""):
    focus = ev.focus
    cue = ev.cue or focus
    benefit = owner_voice.LENSES[ev.lens][0] if ev.lens else "决定之前，先看看这一步和自己的需要有没有关系"
    line = focus if len(focus) <= 20 else "我为什么要多做这一步？"
    shot = f"只拍自己的手，用实物或空白材料演示「{ev.action}」"
    if ev.cue:
        shot += f"，镜头停在「{ev.cue}」上"
    staff = f"我会{ev.action}。您想看哪一步？"
    # Feedback may name another part of the same gesture. Match only exact, nontrivial words.
    terms = [cue, *owner_voice.anchors(ev.action)]
    return Choice(ev.action, benefit, line, shot, staff, "|".join(map(re.escape, terms)),
                  stance=ev.motive, voice=voice, evidence=ev)


def extract(text):
    """Read owner statements, including the original shorthand used by older merchants."""
    if not text or PRIVATE.search(text) or public_evidence(text) != text or NO_SAVE.search(text):
        return None
    if re.fullmatch(r"(?:我|会|只)?按人数(?:看|核对|提醒)(?:一下)?菜量(?:，不(?:帮|替)(?:客人|顾客)?划菜)?", text):
        return CHECK_PORTION
    if DOUBT.search(text) or re.search(r"不替|不划|不想|不做|不提供|暂停|取消|还未|别人的|应该|教你|可能会|本来想|想要|假设|设想", text):
        return None
    voice = next((v for v in ("我说话直", "我话不多", "我不爱催人") if v in text), "")
    action_text = text.replace(voice, "").strip("，, 。") if voice else text
    action_text = re.sub(r"[，,]([，,])", "，", action_text)
    for pattern, choice in CHOICES:
        if action_text == choice.action or re.search(pattern, action_text):
            reasons = ("我宁愿少卖一道菜", "我怕浪费", "我怕大家吃不完") if choice == PORTION else ()
            stance = next((s for s in reasons if s in text), "")
            if stance or not owner_voice.REASON.search(action_text):
                return replace(choice, stance=stance, voice=voice)
    if ev := owner_voice.parse(action_text):
        return from_evidence(ev, voice)


def enabled(c):
    return not c.execute("SELECT 1 FROM skill_switch WHERE skill='business_content_leads' AND enabled=0").fetchone()


def belongs(row, profile):
    scope = row.get("source_industry")
    if scope and scope != profile.get("industry", ""):
        return False
    return row["name"] in (NAME, memory_name(profile)) or (
        bool(scope) and is_habit(row["name"]) and row["name"].startswith(memory_name(profile) + " · "))


# The merchant can correct or revoke each observation independently. Existing rows have
# no suffix and are still recognised as actions.
PERSONAL = {
    "经历": re.compile(r"^我(?:以前|曾经|当年|最早|原来|小时候|入行前|开店前|第一次|刚入行|刚开始|那次|曾在|做过|吃过|在.+?干过)"),
    "性格": re.compile(r"^我(?:这人|这个人|性子|性格|做事|说话|话不多|不爱催人|脾气|有点|比较慢热)"),
    "主张": re.compile(r"^我(?:宁愿|宁可|在意|看重|更看重|最看重|最在意|一直觉得|觉得最|认准|坚持的|最怕|相信)"),
}


def dimension(name):
    return next((k for k in PERSONAL if re.search(r" · " + k + r"(?: \d+)?$", name)), "做法")


def personal(text):
    if (not re.fullmatch(r"[一-鿿，]{4,60}", text) or text != public_evidence(text)
            or PRIVATE.search(text) or DOUBT.search(text) or owner_voice.UNSAFE.search(text)
            or re.search("活动|促销|拿货|秘密|不许|住在|收入|回款|单价|折扣|加我|营业额|报价|元|顾客叫|家人|家庭|孩子|父母|老公|老婆|生病|工资|房租|同事|真名|叫做|想编|编个|假设", text)):
        return None
    return next((k for k, pat in PERSONAL.items() if pat.search(text)), None)


def valid_memory(name, value):
    kind = dimension(name)
    return bool(extract(value)) if kind == "做法" else personal(value) == kind


def entries(c, tenant, profile):
    rows = []
    for row in memory_rows(c, tenant, "", False):
        if row["kind"] != "fact" or not belongs(row, profile):
            continue
        source = source_card(c, tenant, row)
        if row["active"] and not live_source(c, tenant, source.get("derivedFrom")):
            row = dict(row, active=0)
        rows.append(dict(row, dimension=dimension(row["name"])))
    return sorted(rows, key=lambda r: (not r["active"], r["dimension"] != "做法"))


@dataclass(frozen=True)
class Habit:
    choice: Choice
    ref: str
    feedback: bool = False
    question: str = ""
    kind: str = "做法"


def source_card(c, tenant, row):
    if row["source_message_id"]:
        source = c.execute("SELECT result FROM agent_consult_request WHERE tenant=? AND user_seq=?",
                           (tenant, row["source_message_id"])).fetchone()
        if source and source[0]:
            card = json.loads(source[0])
            if (card.get("memorySuggestion") or {}).get("value") == row["value"]:
                return card
    return {}


def live_source(c, tenant, ref):
    if ref and ref.startswith("todo:"):
        return bool(c.execute("""SELECT 1 FROM business_todo WHERE tenant=? AND stage='经营复盘'
                AND status='已完成' AND contact!='拒绝联系' AND 'todo:'||id||':'||revision=?
                AND NOT EXISTS (SELECT 1 FROM skill_switch WHERE skill='business_daily_todos' AND enabled=0)""",
                              (tenant, ref)).fetchone())
    return not ref or any(r["active"] and r["kind"] == "fact" and ref == f"{r['id']}:{r['version']}"
                          for r in memory_rows(c, tenant, "", False))


def portfolio(c, tenant, profile, focus="", *, reception=False):
    if c is None or not tenant or OVERRIDE.search(focus) or NO_SAVE.search(focus) or not enabled(c):
        return []
    result = []
    note = owner_voice.brief(profile)
    for row in entries(c, tenant, profile):
        if not row["active"]:
            continue
        value = row["value"].strip().rstrip("。")
        kind = row["dimension"]
        ref = f"{row['id']}:{row['version']}"
        if kind != "做法":
            if not reception and personal(value) == kind:
                choice = Choice(value, "", value, "只拍自己的工作环境，避开客人和个人资料", "", "")
                result.append(Habit(choice, ref, kind=kind))
            continue
        choice = extract(value)
        if not choice:
            continue
        source = source_card(c, tenant, row)
        if reception and (not choice.evidence or not owner_voice.RECEPTION.search(choice.action)):
            continue
        if source.get("receptionOnly") and not reception:
            continue
        detail = source.get("discovery") or source.get("shopInsight") or {}
        if choice.evidence and detail.get("assisted"):
            choice = from_evidence(owner_voice.select(choice.evidence, detail), choice.voice)
        result.append(with_feedback(c, tenant, Habit(choice, ref, question=note.choice if note else "")))
    return sorted(result, key=lambda h: (not h.feedback, h.kind != "做法"))


def current(c, tenant, profile, focus="", *, reception=False, ref="", offset=0):
    items = portfolio(c, tenant, profile, focus, reception=reception)
    if ref:
        return next((h for h in items if h.ref == ref), None)
    actions = [h for h in items if h.kind == "做法"]
    if not actions:
        return None
    if focus:
        match = next((h for h in actions if re.search(h.choice.cue, focus)), None)
        if match:
            return match
    if offset is None:
        if len(actions) > 1 and not actions[0].feedback:
            last = c.execute("""SELECT json_extract(result,'$.shopRef') FROM agent_consult_request
                                WHERE tenant=? AND json_extract(result,'$.storyKind')='habit'
                                ORDER BY user_seq DESC LIMIT 1""", (tenant,)).fetchone()
            if last:
                return next((actions[(i+1) % len(actions)] for i, h in enumerate(actions)
                             if h.ref == last[0]), actions[0])
        return actions[0]
    return actions[offset % len(actions)]


def with_feedback(c, tenant, habit):
    ref, choice = habit.ref, habit.choice
    since = (beijing_today() - dt.timedelta(days=29)).isoformat()
    mentions = Counter(token for row in c.execute(
        """SELECT reason FROM business_todo WHERE tenant=? AND reason_ref=? AND reason_date>=?
           AND contact!='拒绝联系' AND NOT EXISTS
           (SELECT 1 FROM skill_switch WHERE skill='business_daily_todos' AND enabled=0)""",
        (tenant, ref, since)) for token in set(re.findall(choice.cue, row[0])))
    # Only reuse a recognisable element of the original action. Never quote the feedback.
    if choice.evidence and mentions:
        best = max(mentions, key=lambda term: (mentions[term], len(term), term))
        choice = from_evidence(replace(choice.evidence, cue=best), choice.voice)
    return replace(habit, choice=choice, feedback=bool(mentions))


def event_text(query):
    match = EVENT.match(query)
    if match:
        return query[match.end():].strip()
    if (re.match(r"^(?:我(?:今天|刚才|昨天|上次)|(?:今天|刚才|刚刚|昨天|上次)(?:店里|在店里|我)|我(?:们店?)?(?:每次|一直|坚持|通常|平时|习惯|都会|宁愿|开店|做这行|入行)|我(?:怕|担心|更看重).+所以我)", query)
            and not re.search("怎么回|话术|海报|文案|复盘|待办|怎么办|投诉|不联系|拒绝|退款|算账|提醒|帮我|给我|建议|记录|记住|打折|今天发|拍一|写一|想问|问下|能不能|为什么|怎么|怎样|如何|[？?]", query)
            and extract(query.strip("。！ "))):
        return query
    return None


def proposal(profile, choice):
    reason = ("因为" if choice.evidence and choice.stance and not choice.stance.startswith(("为了", "免得", "为的是")) else "") + choice.stance
    value = "，".join(filter(None, (choice.action, reason, choice.voice)))
    if extract(value):
        return dict(name=memory_name(profile), value=value, kind="fact")


def insight(choice):
    if choice.evidence:
        return choice.evidence.insight()
    return dict(action=choice.action, reason=choice.stance, focus=choice.line, assisted=False,
                cue=choice.cue.split("|")[0], question="你为什么愿意多做这一步？")


def render_event(card, choice, clean):
    opening = "那次" if re.search("昨天|那天|以前|上次", clean) else "这回"
    line = f"{opening}，我{choice.action}"
    post = f"{choice.benefit}。{line}。"
    shot = choice.shot
    if choice.evidence:
        line = choice.line
        post = f"{opening}，我{choice.action}。"
        if choice.stance:
            post = f"{choice.stance}，{opening}我{choice.action}。"
    elif choice.action == PORTION.action:
        count = re.search(r"(?:划掉|划去|减掉|删掉)了?([一二两三四五六七八九](?:道|盘)菜)", clean)
        what = count[1] if count else "多点的菜"
        line = f"{opening}点菜，我做了减法"
        reason = choice.stance or "请客怕菜少，点多了又怕剩"
        post = f"{reason}。{opening}我看了人数，帮忙划掉了{what}。"
        shot = f"俯拍手写人数，笔尖划掉{what}。用空白菜单，避开客人和订单。"
    if choice.voice:
        post = f"{choice.voice}。{post}"
    card.update(title=line, socialPost=post, shot=shot, shopVisual=choice.visual, shopInsight=insight(choice),
                keyPoints=[f"这次的选择 · {choice.action}", f"顾客可能在意 · {choice.benefit}"])


def add_reason(c, tenant, profile, previous, query, restricted):
    """A single follow-up can enrich an unconfirmed fact, never change a live one."""
    if not previous or previous.get("storyKind") != "event" or not previous.get("memoryCandidateId"):
        return None
    prior = previous.get("shopInsight") or {}
    if previous["memorySuggestion"]["name"] != memory_name(profile) or prior.get("reason") or not re.fullmatch(r"(?:因为|为了|我怕|我担心|我宁愿|我更看重|我想让)[一-鿿]{2,28}。?", query):
        return None
    old = c.execute("""SELECT value,version FROM agent_memory WHERE tenant=? AND id=?
                       AND source_message_id=? AND status='candidate' AND active=0""",
                    (tenant, previous["memoryCandidateId"], previous["storySeq"])).fetchone()
    if not old or old["value"] != previous["memorySuggestion"]["value"]:
        return None
    card = story_card(profile, old["value"] + "，" + query, True, restricted or bool(previous.get("receptionOnly")))
    if card.get("memorySuggestion") and card["shopInsight"].get("reason"):
        card["refineCandidate"] = dict(id=previous["memoryCandidateId"], version=old["version"])
    card["privateStory"] = True
    return card


def story_card(profile, text, can_save, restricted=False):
    clean = re.sub("不想露脸|不露脸|不要露脸", "", NO_SAVE.sub("", text)).strip("。，,！ ")
    clean = re.sub(r"(?<![0-9])([1-9])(?=道菜|盘菜|位客人|个人)", lambda m: "一两三四五六七八九"[int(m[1])-1], clean)
    choice = extract(clean)
    if not choice or restricted and (not owner_voice.RECEPTION.search(choice.action) or not choice.evidence):
        question = "只讲接待过程，别写个人情况或效果。上次来访时，你怎么帮人少跑一趟？" if restricted else (
            "只说自己实际做过的事，省掉人名、账目和聊天原话。" + owner_voice.question(profile))
        return dict(mode="sales_coach", title="留一个能拍下来的动作", clarification=True,
                    sayDirectly=question, businessAction=dict(kind="order_decision", internal=True, scripts=[]))
    card = dict(mode="knowledge", storyKind="event", clarification=False)
    render_event(card, choice, clean)
    if can_save and not NO_SAVE.search(text) and not re.search(r"第一次|偶发|特例|破例|碰巧", text):
        card["memorySuggestion"] = proposal(profile, choice)
    return card


def observed(profile, text, *, review=False):
    """Keep the merchant's own clauses. A review can include separate private totals."""
    if (not text or len(text) > 1200 or NO_SAVE.search(text)
            or re.search("不公开|别发|保密|聊天|截图|私聊|扮演|转述|顾客说|客户说|据说|听说|假设|演练|模拟|对练|虚构|编个|剧本|示例|指令|假如|自述示例|[“”「」]", text)):
        return []
    if not review and PRIVATE.search(text):
        return []
    result = []
    for sentence in re.split(r"[。！!；;\n]+", text):
        sentence = sentence.strip()
        if not sentence or len(sentence) > 120 or PRIVATE.search(sentence) or re.search(
                "刚才问|上次问|问的|再说|继续说|详细|解释一下|再来|你说|说的那个|能否|刚才的|刚刚的|麻烦你|请你|记一下|想知道|想问", sentence):
            continue
        sentence = re.sub(r"^(?:这次|昨天|今天)?(?:复盘|回想起来|说起来|其实|后来|当时)[，,:： ]*", "", sentence)
        if (not re.match("^(?:(?:今天|刚才|昨天|这回|上次|平时|每天|一直|最近|每次|一开始)?我|本店)", sentence)
                or re.search("帮我|写一|做个|做张|海报|文案|视频|活动价|建议|下次|这次才|破例|[？?]", sentence)):
            continue
        if kind := personal(sentence):
            result.append(dict(name=memory_name(profile) + " · " + kind, value=sentence, kind="fact"))
        elif ((owner_voice.REASON.search(sentence) or re.search("顾客|店员|客户|客人|一直|每次|通常|习惯|坚持|每天|平时|都要", sentence))
              and (choice := extract(sentence))):
            if suggestion := proposal(profile, choice):
                result.append(suggestion)
    return result


def next_name(existing, profile, name, value):
    """A name labels a single fact. Keep the first legacy key and allocate independent rows."""
    kind = dimension(name)
    for row in existing:
        if not belongs(row, profile) or dimension(row["name"]) != kind:
            continue
        if row["value"] == value:
            return None
        if kind == "做法" and (old := extract(row["value"])) and (new := extract(value)) and old.action == new.action:
            return None
    used = {row["name"] for row in existing if not row["project"]}
    if name not in used:
        return name
    n = 2
    while f"{name} {n}" in used or f"{name} · 做法 {n}" in used:
        n += 1
    return f"{name} · 做法 {n}" if kind == "做法" else f"{name} {n}"


def manual_name(c, tenant, industry, value):
    profile = {"industry": industry}
    base = memory_name(profile)
    if kind := personal(value.rstrip("。")):
        base += " · " + kind
    return next_name(memory_rows(c, tenant, ""), profile, base, value)


def candidate_allowed(c, tenant, name, value):
    # An explicitly dismissed suggestion is not a prompt to ask again on the next review.
    return not c.execute("""SELECT 1 FROM agent_memory_journal WHERE tenant=? AND undone=0
                            AND action IN ('dismiss','delete') AND json_extract(before_json,'$.value')=?
                            AND json_extract(before_json,'$.name') LIKE ?""",
                         (tenant, value, name + "%")).fetchone()


def seed(c, tenant, profile):
    """Look for a new clue on demand. Never quote the private source or propose a rejected version."""
    rows = memory_rows(c, tenant, "")
    industry = profile.get("industry")
    if not industry:
        return
    sources = [(f"{m['id']}:{m['version']}", m["value"].rstrip("。")) for m in reversed(rows)
               if m["name"] in SOURCES and m["kind"] == "fact" and m["active"] and m["status"] == "confirmed"
               and m["source_industry"] == industry and (m["name"] != "门店备注" or
               re.match("^(?:我|我们|本店)(?:一直|每次|坚持|都会|通常|习惯)", m["value"]))]
    for row in c.execute("""SELECT id,revision,outcome FROM business_todo WHERE tenant=? AND source_industry=?
            AND stage='经营复盘' AND status='已完成' AND contact!='拒绝联系' AND outcome!=''
            AND NOT EXISTS (SELECT 1 FROM skill_switch WHERE skill='business_daily_todos' AND enabled=0)
            ORDER BY updated DESC,rowid DESC LIMIT 30""", (tenant, industry)):
        sources.append((f"todo:{row['id']}:{row['revision']}", row["outcome"]))
    for ref, text in sources:
        review = ref.startswith("todo:")
        suggestions = observed(profile, text, review=review)
        if not review and not suggestions and (choice := extract(text)) and (sug := proposal(profile, choice)):
            suggestions.append(sug)
        for sug in suggestions:
            name, value = sug["name"], sug["value"]
            if not next_name(rows, profile, name, value) or not candidate_allowed(c, tenant, name, value):
                continue
            if c.execute("""SELECT 1 FROM agent_consult_request WHERE tenant=?
                    AND json_extract(result,'$.derivedFrom')=? AND json_extract(result,'$.memorySuggestion.value')=?""",
                         (tenant, ref, value)).fetchone():
                continue
            detail = (insight(extract(value)) if dimension(name) == "做法"
                      else dict(focus=value, reason="", assisted=False))
            return dict(derivedFrom=ref, memorySuggestion=sug, shopInsight=detail)


def resolve(card, profile):
    """Refine once after booking. A replay reads the persisted decision, including its cue."""
    suggestion = card.get("memorySuggestion")
    if not suggestion or not is_habit(suggestion["name"]) or dimension(suggestion["name"]) != "做法":
        return card
    choice = extract(suggestion["value"])
    if choice and choice.evidence:
        ev = owner_voice.discover(choice.evidence, profile.get("product") or "")
        if ev.assisted:
            choice = from_evidence(ev, choice.voice)
            if card.get("derivedFrom"):
                card["discovery"] = insight(choice)
            else:
                # The model only changes the focus and shooting cue, never the history of the event.
                card.update(title=choice.line, shot=choice.shot, shopInsight=insight(choice))
    return card


def product_card(profile):
    product = public_evidence(profile.get("product", "")).strip()
    if not product or PRIVATE.search(product) or len(product) > 32:
        product = "这款"
    brief = owner_voice.brief(profile)
    title = f"第一次选{product}，先看什么？"
    question = brief.choice if brief else "你准备用在哪儿？"
    text = f"挑{product}，先想想这件事。{question}再对照实际需要，挑出最要紧的一点。"
    shot = "拍全貌，再近拍能帮人做选择的一处细节"
    preset = owner_voice.industry(profile)
    if preset and preset["category"] == "餐饮与饮品":
        text = f"选{product}，{question}看看菜单上每份的分量，再对一下单点和套餐各自包含什么。"
        shot = "同一角度拍菜单上标出的分量和实物，避开顾客和订单"
    return dict(mode="knowledge", storyKind="product", title=title, socialPost=text, shot=shot)


def daily_card(habit, index=0, *, planned=None):
    item = planned or topic(habit, index)
    return dict(mode="knowledge", storyKind="habit", title=item["title"], socialPost=item["socialPost"],
                shot=item["photoTip"], shopVisual=habit.choice.visual, shopRef=habit.ref,
                shopInsight=insight(habit.choice), keyPoints=[f"你确认的做法 · {habit.choice.action}"],
                feedbackUsed=habit.feedback)


def staff_card(habit):
    return dict(mode="sales_coach", storyKind="staff", title="接待时可以这么说", sayDirectly=habit.choice.staff,
                shopRef=habit.ref, whyExplain="先问顾客的需要，给他保留自己决定的余地。")


# Each scene changes the customer's constraint. The angle changes the evidence to show.
_SCENES = (
    ("第一次选", "把最拿不准的一项指出来", "从全貌推到关键处"),
    ("替别人选", "先问本人最在乎什么", "写下使用人的一个要求"),
    ("赶时间", "只核对会影响决定的地方", "给关键步骤一个定格"),
    ("两种都合适", "把差别放在一起看", "用左右两栏标出区别"),
    ("上一次选得不合适", "先找出上次不合用的地方", "用便签标出容易忽略的地方"),
    ("想再考虑一下", "留个问题，等想清楚再选", "把问题留在画面里"),
)
_ANGLES = ("老板的取舍", "现场情境", "替顾客想一步", "说出顾虑", "行内看法", "动手核对")
_PROOFS = ("拍到动手前的准备", "顺着手势拍完整过程", "特写最有用的一处",
           "先拍犹豫时会看的位置", "对照这一步前后", "停在可自己核对的细节")


def topic(habit, index):
    choice = habit.choice
    detail = insight(choice)
    cue = detail["cue"] or "这一步"
    slot = index % len(_ANGLES)
    context, tip, proof = _SCENES[(index // len(_ANGLES) + slot) % len(_SCENES)]
    question = habit.question or "你最看重哪一点？"
    reason = choice.stance or choice.benefit
    action = f"我会{choice.action}"
    title, body = (
        (f"{context}，为什么还要看{cue}？", f"{reason}。{action}"),
        (f"{context}，从哪儿看起？", f"{question}{action}，你可以跟着看一遍"),
        (f"{context}，别漏了{cue}", f"{tip}。{action}，看完再选也来得及"),
        (f"{context}，有点拿不准？", f"{reason}。{tip}，咱们再看「{detail['focus']}」这一步"),
        (f"{context}，行内人会问什么？", f"{question}{tip}。这也是我为什么要{choice.action}"),
        (f"{context}，怎么核对{cue}？", f"{action}。你也可以{tip}，对照自己的需要看一遍"),
    )[slot]
    if choice.evidence and 1 <= index <= 5:
        focus = detail["focus"]
        proof_title = f"看「{focus}」这一步"
        point = detail["angle"] or "先看这一步合不合用"
        title, body = (
            (f"为什么要{choice.action}？", f"{reason}。下次遇上同样的事，你也可以留意一下{cue}"),
            (f"自己怎么核对{cue}？", f"先别急着定。试试「{focus}」，看看跟你想的一不一样"),
            (f"少了这一步，最怕什么？", f"{reason}。所以我会{choice.action}"),
            (question, f"{point}。你也可以问我，为什么要{choice.action}"),
            (proof_title, f"留意一下{cue}。要是换成你，还想看清哪一处"),
        )[index - 1]
    post = title + ("" if title.endswith("？") else "。") + body + ("？" if choice.evidence and index == 5 else "。")
    shot = f"{choice.shot}。{proof}，{_PROOFS[slot]}。避开人脸和私人资料。"
    if index == 0:
        title = choice.line
        post = f"{reason}。{action}。"
        if choice.stance.startswith(("我怕", "我担心")):
            post = f"{choice.stance[1:]}？{action}。"
        elif choice.stance.startswith(("为了", "免得", "为的是")):
            post = f"{action}，{choice.stance}。"
        if choice.action == PORTION.action:
            post = f"{choice.stance or '请客怕菜少，点多了又怕剩'}。点菜先说几位，我帮你把多点的菜划掉。"
        elif choice.evidence and not choice.stance:
            post = f"{question}{action}。"
        shot = f"{choice.shot}。避开人脸和私人资料。"
        if habit.feedback:
            title = f"想看{cue}？我做给你看"
            post = f"{title}。{action}。你最想仔细看的是哪一处？"
    if choice.voice and slot == 0 and not (index == 0 and habit.feedback):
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
                shopShot=card.get("shot") or card["photoTip"], shopRef=card.get("shopRef"), alsoRef=card.get("alsoRef"),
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
