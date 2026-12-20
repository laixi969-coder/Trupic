"""Turn a sales topic into a customer line and a grounded reply, kept together."""

import re

from .industries import find_industry
from .sales_cases import CASES

_RESIDUE = re.compile(r"农残|农药残留|残留农药")
_SPRAYING = re.compile(r"(?:打|喷|用)(?:没打|没喷|没用|过|了|没|不打|不喷|不用)?(?:农)?药")
_PRODUCE = re.compile(r"菜|水果|果子|苹果|草莓|葡萄|茶叶|这茶|普洱|生鲜|农产品|果蔬")


def is_shopper_question(text, industry=""):
    """Recognize pasted customer speech without diverting requests for an explainer."""
    if re.search(r"科普|什么是|是什么|怎么洗|怎么去除|如何去除", text):
        return False
    if re.match(r"^(?:顾客|客户|客人|买家)问[：: ]?", text) and re.search(r"吗|能否|有没有|多久|哪里|多少|怎么|[？?]", text):
        return True
    if (len(text) <= 64 and re.search(r"吗|能否|有没有|会不会|[？?]$", text)
            and not re.search("知识|介绍一下|怎么做|怎么选|帮我写|怎么挑|怎么发|科普", text)
            and _paraphrase(text, industry)):
        return True
    if _RESIDUE.search(text):
        return bool(re.search(r"担心|应对|怕|这批|这菜|有没|会不会|超标吗|有(?:农残|农药残留|残留农药)吗", text))
    return bool(_SPRAYING.search(text) and _PRODUCE.search(text) and re.search(r"吗|没|是不是|有没有", text))


def _dialogue(question, reply, why, caution, *branches):
    return dict(
        title=question, sayDirectly=reply, whyExplain=why, caution=caution,
        nextReplies=[dict(label=label, text=text) for label, text in branches],
    )


def _speech(text):
    # Match the whole utterance. Never drop additional requests or a customer's refusal.
    text = re.sub(r"^(?:顾客|客户|买家|客人)(?:说|问)[：:\s]*", "", (text or "").strip())
    text = re.sub(r"[，,。]?\s*(?:怎么回(?:复)?|咋回|怎么答)[？?。]?$", "", text)
    return text.strip(" \n「」“”\"？?。！!")


_BY_QUESTION = {_speech(case.question): case for case in CASES.values()}


def exact_case(text):
    return _BY_QUESTION.get(_speech(text))


def replay_branch(card, text, industry):
    """Only return a verbatim choice already delivered on the preceding sales card."""
    if card.get("mode") != "sales_coach" or card.get("salesIndustry") != industry:
        return None
    for option in card.get("nextReplies") or []:
        if _speech(option["label"]) == _speech(text):
            return dict(
                mode="sales_coach", title=option["label"], sayDirectly=option["text"],
                source="replay", replayedReply=True, convertActions=[],
                riskLevel=card["riskLevel"], complianceNotice=card.get("complianceNotice", ""),
                caution=card.get("caution", ""),
            )
    return None


def industry_case(industry):
    return CASES.get((find_industry(industry) or {}).get("id"))


def case_card(case, line=None):
    return _dialogue(
        line or case.question, case.reply,
        "先回答顾客问的那一点，再确认适用条件。核实后只说能确定的部分。",
        "示例中的问题不代表店内已有对应服务。以实际记录、标签或约定为准。",
        ("需要我说下具体情况吗？", case.follow),
        ("我先考虑一下", "好的，您慢慢考虑。有需要再联系我就好。"),
    )


def _paraphrase(text, industry):
    case = industry_case(industry)
    if case and re.search(case.cues, text):
        return case
    return None


def local_answer(text, industry):
    """Offline replies. A concrete objection takes priority over general price language."""
    if card := residue_question(text, industry):
        return card
    if case := exact_case(text):
        return case_card(case)
    # Use only short customer utterances for keyword matching, never a long history.
    if len(text) > 120:
        return None
    if re.search("理赔|一定赔|肯定赔|能赔吗|会赔吗", text) and re.search("保险|保单|承保|投保", text + industry):
        topic = ("这次能赔吗？", "能不能赔要对照保单条款和实际情况，最终以保险公司的审核为准。我可以先帮您查保障范围和除外责任。", "您想先核对哪项保障？")
    elif re.search("丢件|损坏|赔偿|能赔吗|会赔吗", text):
        topic = ("遇到损失能赔吗？", "我先核对订单、发生的情况和赔付条件，确认能怎么处理再回复您。", "方便说说发生了什么吗？不用发个人信息。")
    elif re.search("保质期|过期|保鲜期", text) and not re.search("会员|套餐|保单|合同|续费|卡券|优惠券", text):
        topic = ("这批能放多久？", "我先核对包装上的生产日期、保质期和储存条件。开封后的保存要求也要单独看。", "您这份已经开封了吗？")
    elif re.search("过敏|含不含|有没有.*(?:花生|牛奶|鸡蛋)", text) and re.search("花生|牛奶|鸡蛋|坚果|海鲜|麸质|配料|过敏原", text):
        topic = ("里面有我过敏的食材吗？", "我先核对配料和制作时有没有接触过您要避开的食材。没确认前，没法保证不含这种成分。", "您需要避开哪些食材？")
    elif re.search("鞋|脚宽|脚长", text) and re.search("尺码|偏大|偏小|几码|选码", text):
        topic = ("这双鞋尺码准吗？", "我先核对这款的内长和鞋楦宽度，跟您平时合脚的鞋对一下。", "您平时穿多大码，脚背或前掌哪里比较容易紧？")
    elif re.search("治好|根治|包治|治得好|多久能好|保证.*效果", text) and re.search("诊所|医疗|牙科|口腔|推拿|养生|理疗|按摩|护理|医院|药房|药店", text + industry):
        topic = ("能保证效果吗？", "效果和时间我没法保证。我能先讲清服务内容和限制，具体诊疗要请医生评估。", "您想先了解服务流程还是注意事项？")
    elif re.search("退费|退课|取消预约|退订金|退定金|退卡", text):
        topic = ("取消后能退费吗？", "我先查预约或合同里的取消期限、已用部分和扣费规则，核对后再告诉您可退金额和办理方式。", "您已经使用过这项服务了吗？")
    elif case := _paraphrase(text, industry):
        return case_card(case)
    elif re.search("退款|退换|退货|换货|能退吗|能换吗|可以退吗|能不能退", text):
        topic = ("可以退换吗？", "我先核对这单的退换条件和办理期限，再告诉您能怎么办、费用怎么算。", "您是刚收到，还是已经用过了？")
    elif re.search("保修|质保|售后", text):
        topic = ("售后怎么处理？", "我先查这款的保修期限、适用范围和办理方式，再跟您确认哪些情况需要另付费。", "您想了解的是哪一款？")
    elif re.search("发货|配送|送货|运费|包邮|多久.*到货|什么时候.*到货|多久.*送到", text):
        topic = ("配送怎么安排？", "我先核对发货时间、配送范围和运费，查到预计送达时间再跟您确认。", "送到哪个区就行，不用发详细地址。")
    elif re.search("有货|现货|库存|缺货|补货", text):
        topic = ("现在有货吗？", "我先查这款能拿到的库存和最早到货时间，确认后再答复您。", "您想要哪种规格、多少件？")
    elif re.search("预约|有空位|有位置|改期|改时间|有档期", text):
        topic = ("能安排时间吗？", "我先看一下可约的时段，再和您确认能不能安排。", "您想约哪天，上午还是下午方便？")
    elif re.search("网上|网购|隔壁|别家|同款|同行", text) and re.search("贵|便宜|差价|比价|价格", text):
        topic = ("别家怎么便宜一些？", "方便把您看到的那款发我看看吗？咱们先对一下规格、包含的服务和到手价，看看差价在哪儿。", "您看到的报价还要另付哪些费用？")
    elif re.search("打折|砍价|优惠|超预算|便宜点", text):
        topic = ("还能便宜点吗？", "我先核对这款能用的优惠和使用条件，算清最后要付多少，再看看有没有更合预算的选项。", "您希望总价控制在多少以内？")
    elif re.search("多少钱|怎么收费|怎么卖|报价|什么价格|什么价位", text):
        topic = ("怎么收费？", "我先把计价方式、包含的项目和另收费的部分列清楚，再按您要的数量算总价。", "您看中的是哪一款或哪项服务？")
    else:
        return None
    title, reply, follow = topic
    card = _dialogue(title, reply, "先核对实际条件，再给顾客明确答复。", "不要承诺未经核实的价格、时效或结果。",
                     ("还没确认怎么办？", "我会把查到的情况和还不确定的地方分开说，您了解清楚再决定。"),
                     ("暂时不用了", "好的，那我就不打扰您了。"))
    card["followUp"] = follow
    return card


def residue_question(text, industry):
    """A question about spraying is not evidence about a batch or its test results."""
    if not (_RESIDUE.search(text) or (_SPRAYING.search(text) and _PRODUCE.search(text + industry))):
        return None
    goods = "这批货"
    for context in (text, industry):
        if re.search(r"水果|果子|苹果|草莓|葡萄", context):
            goods = "这批水果"
            break
        if re.search(r"茶叶|普洱|这茶", context):
            goods = "这批茶"
            break
        if "菜" in context or fresh_food(context):
            goods = "这批菜"
            break
    subject = "这菜" if goods == "这批菜" else goods
    card = _dialogue(
        f"{subject}打过药吗？我有点担心农药残留。",
        f"{goods}用没用过农药，我得跟供货商核实。您担心农残，我先帮您查查有没有对应的检测记录。",
        "用药情况和农残检测是两件事。先核对品名、批次和检测项目，再给顾客看对应的结果。",
        "没有核实前，不承诺没打药、零农残或检测合格。别拿别的批次作证明。",
        ("有报告吗？", "我先核对一下品名和批次，能对上这批的报告，我拿给您看。"),
        ("查不到呢？", "查不到对应的记录，我就没法确认这批的农残情况。您可以等我核实清楚再决定。"),
    )
    card["followUp"] = "您问的是眼前这批，还是之前买回去的那批？"
    return card


def fresh_food(industry):
    return (find_industry(industry) or {}).get("id") == "fresh_food"


def customer_line(payload):
    line = payload.get("customerLine")
    if not isinstance(line, str) or not line.strip():
        quoted = re.search(r"[“「‘\"]([^”」’\"\n]{2,64})[”」’\"]", str(payload.get("scenario") or ""))
        line = quoted[1] if quoted else ""
    line = line.strip()
    if len(line) > 64 or re.search(r"^(?:应对|如何|处理|话术|顾客|客户|店员)|怎么回[？?]?$", line):
        return ""
    return line


def from_asset(asset):
    """Seed and generated assets describe a situation. Their sales claims are unverified."""
    payload = asset["payload"]
    line = customer_line(payload)
    text = line or " ".join(s for s in (asset["title"], payload.get("scenario")) if isinstance(s, str))
    if card := residue_question(text, asset["industry"]):
        return card
    if asset["id"] == "seed-tea-script-price":
        return _dialogue(
            "网上同款便宜一半，你家贵在哪？",
            "方便发个链接吗？咱们先对对年份、产地和每饼克重，看看是不是同一款茶。",
            "先对齐年份、产地、克重和到手价，再谈差价。",
            "没看到对方的商品信息前，别断定两饼茶一样，也别贬低同行。",
            ("发来链接", "我先对一下每饼的克重和到手价。您是日常自己喝，还是准备送人？"),
            ("还是觉得贵", "您想控制在多少钱一饼？我按这个范围帮您找找。"),
        )
    if asset["id"] == "seed-hotpot-script-portion":
        return _dialogue(
            "怕点多了浪费，又怕不够吃，怎么点合适？",
            "您几位吃？我先按人数给您看看每份的量，先点想吃的，不够再加。",
            "先确认人数和食量，按菜单实际分量给建议。", "别承诺一定够吃或上菜时间。",
            ("两个人吃", "咱先看两个人都想吃的菜，分量大的先点一份，您看行吗？"),
            ("能点半份吗？", "我帮您看看哪几道可以点半份。"),
        )
    if asset["id"] == "seed-wellness-script-cure":
        return _dialogue(
            "按一次就能好吗？", "一次能缓解多少，我不能打包票。您是哪里不舒服，持续多久了？",
            "先了解顾客的情况，说明服务边界。", "不承诺疗效，不替顾客作诊断。",
            ("能保证吗？", "这个我不能保证。我可以先把服务内容和注意事项讲清楚。"),
            ("我再想想", "好的，您先了解清楚再决定。"),
        )
    if asset["id"] == "seed-ins-script-young":
        return _dialogue(
            "我还年轻，保险以后再看行吗？", "不用急着定。您愿意的话，咱们先看看您已经有哪些保障。",
            "先核对已有保障，尊重客户的时间安排。", "以实际合同为准，不承诺收益或理赔。",
            ("我有社保了", "那咱们先看看已有保障的范围，您再决定要不要继续了解。"),
            ("暂时不需要", "好的，您有需要时再联系我就行。"),
        )
    if line and (case := exact_case(line) or _paraphrase(line, asset["industry"])):
        return case_card(case, line)
    if re.search(r"再考虑|再看看|商量|再想想|犹豫.*套餐", text):
        return _dialogue(
            line or "我想再考虑一下。", "好，您慢慢看。要不要我把刚才聊的要点发给您，方便回去比较？",
            "让顾客决定要不要继续聊。", "对方不需要就停止跟进。",
            ("发我看看", "好，我把费用和包含的内容分开列给您。"),
            ("不用了", "好的，那我就不打扰您了。"),
        )
    if re.search(r"比价|贵了|贵两|太贵|更便宜|价格高|低价|嫌.{0,5}贵", text):
        if re.search(r"排骨|肉串|生鲜|蔬菜", text + asset["industry"]):
            compare = "咱们先看看每份有多重，按一样的分量算算差多少。"
        elif "旅行" in asset["industry"]:
            compare = "咱们把行程、住宿和需要另外付费的项目对一下，看看总价差多少。"
        else:
            compare = "咱们把规格、包含的内容和到手价对一下，看看差在哪儿。"
        return _dialogue(
            line or "别家卖得更便宜，你们怎么贵一些？", compare,
            "按同一口径比较价格，再解释能核实的差别。", "不猜测别家的质量，不承诺降价。",
            ("确实是同款", "那就直接比到手价。我先把我们这边的价格核对清楚。"),
            ("能便宜点吗？", "我先看看这款现在有没有能用的优惠。"),
        )
    return None
