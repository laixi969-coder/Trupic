"""Turn a sales topic into a customer line and a grounded reply, kept together."""

import re

from . import business_actions, business_practice, sales_evidence
from .industries import find_industry
from .sales_topics import CLARIFICATIONS, SHOP_TOPICS, TOPICS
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
        return bool(re.search(r"担心|应对|怕|这批|这菜|有没|会不会|超标吗|有(?:农残|农药残留|残留农药)(?:吗|怎么办)", text))
    # Standalone shopping questions come after account help and production intents.
    if (industry and len(text) <= 48 and _SHOPPER.search(text) and not _merchant_request(text)
            and not re.search("科普|教我|活动策划|如何|怎么做|怎么设置|怎么写|平台|积分|充值|退款|发票|视频|海报|咨询费|制作费", text)
            and (_shop_topic(text) or re.search("退订金|退定金", text))):
        return True
    return bool(_SPRAYING.search(text) and _PRODUCE.search(text) and re.search(r"吗|没|是不是|有没有", text))


def _dialogue(question, reply, why, caution, *branches):
    return dict(
        title=question, sayDirectly=reply, whyExplain=why, caution=caution,
        nextReplies=[dict(label=label, text=text) for label, text in branches],
    )


def _speech(text):
    # Match the whole utterance. Never drop additional requests or a customer's refusal.
    text = re.sub(r"^(?:顾客|客户|买家|客人)(?:又|再|接着)?(?:说|问|追问|补充)[：:\s]*", "", (text or "").strip())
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
                source="replay", replayedReply=True, convertActions=[], salesIndustry=industry,
                salesContext=card.get("salesContext"), salesStep="replayed",
                salesClosed=bool(_DECLINE.fullmatch(_speech(option["label"]))),
                riskLevel=card["riskLevel"], complianceNotice=card.get("complianceNotice", ""),
                caution=card.get("caution", ""),
            )
    return None


def industry_case(industry):
    return CASES.get((find_industry(industry) or {}).get("id"))


def case_card(case, line=None):
    card = _dialogue(
        line or case.question, case.reply,
        "先回答顾客问的那一点，再确认适用条件。核实后只说能确定的部分。",
        "示例中的问题不代表店内已有对应服务。以实际记录、标签或约定为准。",
        ("需要我说下具体情况吗？", case.follow),
        ("我先考虑一下", "好的，您慢慢考虑。有需要再联系我就好。"),
    )
    card["salesContext"] = "primary"
    return card


def _paraphrase(text, industry):
    case = industry_case(industry)
    if case and re.search(case.cues, text):
        return case
    return None


# Context is scoped to one persisted assistant turn. Never deserialize context
# supplied by a client or treat a merchant command as another customer message.
_COMMAND = re.compile(
    r"搭两把手|TruPic|积分|平台退款|咨询次数|(?:帮我|给我|我要|想要|请你|麻烦你|咱们店)(?:做|写|生成|设计|出|发|安排|记|改)|"
    r"做(?:一?[个张份条]|.{0,6}(?:海报|短视频|宣传图))|发圈|朋友圈|科普|文案|小红书笔记|改写|写一|改成.*(?:海报|视频|文案)|重写一|改短|"
    r"上一条|刚才的回复|记住|忘掉|提醒我|待办|复盘|话术练习|怎么营销|客诉|投诉|差评|促销方案|"
    r"帮顾客选|回访老客|怎么跟进|分节奏", re.I
)
_SHOPPER = re.compile(
    r"[?？]|吗|嘛|咋|怎样|多久|多少|几[点天月次个]|怎么|能否|能不|可不|行不|多不多|大不大|值不值|啥时|啥样|啥费|几天|能搁|能撑|多长|怎么才|为啥|能.*不$|有没有|有没|"
    r"会不会|是不是|算不|行吗|还是|要不要|哪[种个天款]|没呀|(?:谁|何时|能.*么|可以.*么|呢|不|没|么|吧|啊|呀)$"
)
_DECLINE = re.compile(r"^(?:那|好吧|嗯|我|算了|还是|这次|先|暂时|就|[,， ])*(?:不用|不需要|不要|不买|不办|不订|不约|不报|不考虑|算了|再想想|再看看|再考虑(?:一下)?|考虑一下)(?:了|啦|吧|哈|谢谢|啊|[,， ])*$")
_POSTPONE = re.compile(r"(?:那|我|能|可以|还是|就){0,4}(?:晚点|改天|以后|回去|过几天|明天)再(?:想想|决定买?|考虑|说|看|买)(?:吧|不|吗|行吗|行不行)?")
_PROOF = re.compile(
    r"怎么(?:证明|确认|确定|核实|看出来|知道|写的)|(?:哪儿?|哪里|哪条|哪一条)(?:能|可以|上面|里)?(?:看|查|写|规定)|"
    r"凭什么|谁说了算|能拿出|能(?:再)?查到|能看出来|(?:给我|能|可以|发我|让(?:我|咱们))(?:再|给我|发我|我|让)?看|"
    r"能核(?:对|一下)|有.{0,6}(?:证据|依据|凭证|证明|记录|报告|约定|通知|保修单|写吗)"
)
_UNAVAILABLE = re.compile(
    r"查不(?:到|着|出来)|找不到|拿不出|没写|没标|不肯写|丢了|不回(?:呢|消息)|"
    r"没(?:有)?(?:记录|凭据|凭证|证明|资料|报告|依据|票据|单据)|"
    r"(?:那|要是|如果|万一)(?:实在)?没有(?:呢|的话|怎么办|咋办|啊|$)|确认不了|没法确认"
)
_GUARANTEE = re.compile(
    r"能.*(?:保证|打包票|确定吗|给个准话)|你确定|保证吗|说准点|肯定(?:吗|行|可以)|百分之百|百分百|一定能|保不保证"
)
_COST = re.compile(
    r"(?:那|这个?|这样|还|要|得|需要?|会|另外?|再|多|加|大概|额外|我|花|收){0,7}"
    r"(?:多少钱|花多少|费用怎么算|怎么收费|算钱|收费|付钱|加钱|补差价)(?:吗|呢|呀|啊|不|嘛|么)?"
)
_TIMING = re.compile(
    r"(?:那|行|你|您|麻烦|帮我|大概|要|得|还|最晚|能|我|等|这边){0,7}(?:多久|几天|什么时候|几点|多长时间|啥时候)"
    r"(?:能|才|有|查|看|好|给我|答复|确认|知道|结果|回复|出来|呢|啊|呀|到|等){0,8}"
)
_COMMON = re.compile("退费|退课|退订金|退定金|退卡|申诉|没到账|不到账|保质期|取消预约|过敏原")
_RECEIPT = re.compile(r"报[告吿]|检测|证明|凭证|批次|这批|之前买|昨天买|查不|拿不|没有呢|肯定|保证|放心|给孩子|残留|零农残")


def _specific_card(title, answer, evidence, kind, step):
    proof = f"我先帮您核对{evidence}，把跟这次有关的部分指给您看。"
    if step == "proof":
        path = ("那查不到呢？", f"没有对应的{evidence}，我就没法确认，您先别急着定。")
    else:
        path = ("有什么依据吗？", proof)
    card = _dialogue(
        title, answer, f"这次要核对的是{evidence}。顾客已经说过的条件不用再问。",
        "没查到的信息别当成事实。涉及他人资料时只核对相关部分，不转发原件。",
        path, ("暂时不用了", "好的，您先考虑，有需要再找我就行。"),
    )
    card.update(salesContext=kind, salesStep=step)
    return card


def _continue(text, previous, evidence, kind, *, missing="", guarantee=""):
    step = previous.get("salesStep")
    if _UNAVAILABLE.search(text):
        answer = missing or f"要是查不到{evidence}，这点就还不能确认。您先别急着定，等我查清楚再说。"
        return _specific_card("暂时查不到怎么办？", answer, evidence, kind, "missing")
    if _GUARANTEE.search(text):
        answer = guarantee or f"这点我还不能保证。我先核对{evidence}，再告诉您哪些能确定。"
        if step == "missing":
            answer = f"现在缺少{evidence}，我没法给这个保证。您先不用定。"
        return _specific_card("能给个准话吗？", answer, evidence, kind, "limit")
    if _PROOF.search(text):
        if re.search("哪里|哪儿|在哪|哪条|怎么写|谁说了算", text):
            answer = f"要看{evidence}。我把相关的那一项找出来，咱们一起核对。"
        elif re.search("怎么|核对|凭什么", text):
            answer = f"可以对照{evidence}来核实。我把能对上的部分列给您，缺的也标出来。"
        else:
            answer = f"我帮您找一下{evidence}，只看和您这次有关的部分。"
        return _specific_card("能看看依据吗？", answer, evidence, kind, "proof")
    if _COST.fullmatch(text) or re.search(r"(?:另外|额外|还得|还要)(?:加钱|收[费钱])", text):
        return _specific_card("还要另收费吗？", "我先查这项需不需要另外收费。要补钱的话，我把差价和总价一起报给您。",
                              "这项服务的收费明细", "cost", "price")
    if _TIMING.fullmatch(text) or re.search(r"(?:多久|什么时候|几点)(?:能|才)(?:知道|确认|查到|回复)|等多久", text):
        return _specific_card("多久能确认？", f"我得先查一下{evidence}。要是不能当场确认，我先告诉您预计多久能回信。",
                              evidence, kind, "timing")
    return None


def _merchant_request(text):
    return _COMMAND.search(text) or business_actions.STOP.search(text) or business_practice.intent(text)


def _shop_topic(text):
    return next((kind for kind, topic in SHOP_TOPICS.items() if re.search(topic.cues, text)), None)


def _shop_answer(line, previous, active):
    kind = _shop_topic(line)
    if active in SHOP_TOPICS:
        topic = SHOP_TOPICS[active]
        if not kind or kind == active:
            if re.search(topic.detail_cues, line) and previous.get("salesStep") != "detail":
                return _specific_card(topic.name, topic.detail_reply, topic.evidence, active, "detail")
            if answer := _continue(line, previous, topic.evidence, active):
                return answer
    if kind:
        topic = SHOP_TOPICS[kind]
        return _specific_card(topic.name, topic.reply, topic.evidence, kind, "opening")


def evidence_answer(text, industry, profile, recalled):
    """Answer explicit customer questions before a generic topic (e.g. 门 → 营业时间)."""
    if (len(text) > 180 or not re.search("顾客|客户|客人", text)
            or business_actions.intent(text) or re.search("投诉|退款|拒绝|不需要|别再|不用了", text)):
        return
    facts = tuple(sales_evidence.merchant_facts(text, profile, recalled))
    if line := sales_evidence.tiered_quote(text):
        return _dialogue("分段计价", line, "区分起步范围和超出部分。", "仅核算该项目，另收费项目需单独确认。")
    if rate := sales_evidence.quoted_rate(text):
        step = "方便说下大概面积吗？" if re.search("平米|平方米", rate) else "您想先核对数量，还是另收费的项目？"
        return _dialogue("先报单价和范围", f"{rate}。{step}", "给出计价依据，数量未知时不报总价。", "加项单独核实。")
    if gap := sales_evidence.missing_charge(text):
        return _dialogue("先核对费用边界", gap, "没写的费用不能推定已含或另收。", "核实书面范围、计价单位和承担方后再报价。")
    if re.search("掉渣|粘手|掉得|弄脏|掉屑", text) and re.search("烘焙|面包|餐包|糕点|甜品|饼干", industry + text):
        return _dialogue("先看带着吃是否方便", "随身带着吃，掉不掉渣确实要看实物。可以先看同一批掰开后掉多少碎屑，再看看包装能不能托住底部。",
                         "顾客说的是使用要求，配料和品名无法证明实际表现。", "先检查实物和包装，不保证完全不掉渣。")
    if re.search("靠背|坐深|靠枕|腰垫", text) and re.search("椅|沙发", text + industry):
        return _dialogue("按平时坐姿判断", "可以用您平时的坐姿比较一下，放上靠垫后看看坐面还够不够深、双脚能否自然落地。跟现在的座椅比，哪里还想改善？",
                         "有靠垫时，可用坐深会变化。", "未实测前不保证支撑或舒适度。")
    if re.search("隔音|关门谈|私密|保密|在家|到店", text) and re.search("包间|会议室|包厢", text):
        door = next((re.fullmatch(r"有([一二两三四五六七八九十\d]*间)?带门的(包间|包厢|会议室)", f)
                     for f in facts if "带门" in f), None)
        if door and "茶" in text + industry and re.search("在家|自己家", text) and re.search("到店|来店|出门", text):
            return _dialogue("在家还是到店", f"在家方便又舒服，自己喝就不用特意跑一趟。想约朋友单独坐坐的话，我们{door[0]}。您更看重聚在一起，还是自己放松？",
                             "到店的理由取决于这次用途。", "先核对人数、时段、费用和空房，不能承诺隔音。")
        if door and re.search("隔音|关门谈|私密|保密", text):
            return _dialogue("空间与私密性", f"我们{door[0]}。隔音程度还没核实，如果方便试听，可以先听听门外能听清多少再决定。",
                             "有门只能说明空间条件。", "先确认能否看房，用普通对话试听，别承诺保密。")
    if re.search("送礼|礼物|送朋友|送家人", text) and "支持杯底刻字" in facts:
        return _dialogue("把心意藏在日常里", "杯底可以刻字。想给朋友留个小惊喜，可以刻一个你们才懂的称呼，或是值得记住的日期。您更喜欢哪种？",
                         "刻的位置能让心意留在日常使用里。", "先确认字数、工期和费用，样稿经对方同意再制作。")
    if re.search("为什么.*换|有必要换|还能用.*换", text) and re.search("维修|检修|旧件", industry + text):
        proof = "能交还旧件，" if "能交还旧件" in facts else ""
        return _dialogue("先看是否需要更换", f"{proof}是否要换还得看检测结果。先核对故障位置、检测读数和更换标准，再看能否维修或确需更换。",
                         "交还旧件能核对换过什么，不能证明非换不可。", "让专业人员检查，未核实前不判断安全性。")


def thread_answer(text, industry, previous=None, *, explicit=False):
    """Resolve independent questions, new constraints and elliptical follow-ups in that order."""
    if not text or len(text) > 180 or _merchant_request(text):
        return None
    last = previous if previous and previous.get("salesIndustry") == industry and previous.get("mode") == "sales_coach" else {}
    continuing = bool(last) and not last.get("salesClosed")
    active = last.get("salesContext") if continuing else None
    line = _speech(text)
    if not line:
        return None
    if (continuing or explicit) and (_DECLINE.fullmatch(line) or _POSTPONE.fullmatch(line)):
        return dict(title="顾客暂时不需要", sayDirectly="好的，我先不打扰您了。",
                    whyExplain="到此结束，等顾客主动联系。", caution="不要再追问或安排回访。", salesClosed=True)
    ask = explicit or _SHOPPER.search(text) or re.match(r"^(?:顾客|客户|客人|买家)(?:说|问|追问)", text)
    if not ask and not continuing:
        return None
    key = (find_industry(industry) or {}).get("id")
    extra = TOPICS.get(key)
    base = CLARIFICATIONS.get(key)
    if case := exact_case(text):
        return case_card(case)
    if _RESIDUE.search(text) or (_SPRAYING.search(text) and _PRODUCE.search(text + industry)):
        if (active != "residue" or not _RECEIPT.search(line)) and (explicit or is_shopper_question(text, industry)):
            return residue_question(text, industry)
    if active == "residue" and _RECEIPT.search(line) and not re.search("有机|采摘|今天到的|发货|配送|运费", line):
        proof = "对应品名和批次的农残检测记录"
        if _UNAVAILABLE.search(line):
            answer = "没有这批的检测记录，就没法确认农残情况。别的批次测过也不能替这批作证。"
        elif re.search("保证|肯定|放心|孩子|零农残|安全", line):
            answer = "我不能保证零农残。即使有报告，也只能说明对应批次和检测项目的结果。您看清楚再决定。"
        elif re.search("之前买|昨天买|上次买", line):
            answer = "之前买的得按当时的日期和批次查，不能拿今天进货的报告来代替。"
        else:
            answer = "我先核对品名、批次和报告上的检测项目，确认能对应您问的这批，再给您看结果。"
        return _specific_card("关于这批的农残检测", answer, proof, active, "detail")
    if active == "residue" and (answer := _continue(line, last, "对应品名和批次的农残检测记录", active)):
        return answer
    if active == "cost" and (answer := _continue(line, last, "这项服务的收费明细", active)):
        return answer
    if not extra:
        return _shop_answer(line, last, active) if continuing else None
    match = re.search(extra.cues, line, re.I)
    primary = re.search(CASES[key].cues, line, re.I)
    detail = re.search(extra.detail_cues, line, re.I)
    title = line if len(line) <= 56 and not re.search(r"\d{7}|@|https?://|^应对", line) else extra.name
    followup = None
    # A request for evidence, timing or recourse may repeat the subject of the last answer.
    if active in ("extra", "primary"):
        topic = base if active == "primary" else extra
        evidence = topic.evidence
        missing = extra.missing if active == "extra" else ""
        if re.search("申诉|不到账|没到账|退款进度", line):
            return local_answer(line, industry)
        followup = _continue(line, last, evidence, active, missing=missing, guarantee=topic.guarantee)
        if followup and last.get("salesStep") in ("detail", "proof", "limit", "replayed", "missing"):
            return followup
    if active == "extra" and detail and not primary:
        return _specific_card(title, extra.detail_reply, extra.evidence, "extra", "detail")
    if match and ask:
        return _specific_card(title, extra.detail_reply if detail else extra.reply,
                              extra.evidence, "extra", "detail" if detail else "opening")
    if continuing and not primary:
        if _COMMON.search(line) or re.search("网上|网购|隔壁|别家|同款|同行|改时间.*送|改.*配送时间", line):
            if answer := local_answer(line, industry):
                return answer
        if answer := _shop_answer(line, last, active):
            return answer
    if active == "primary" and re.search(base.cues, line, re.I) and not re.search("怎么收费|还有货|能退吗|想退|要退款", line):
        return _specific_card(title, base.reply, base.evidence, "primary", "detail")
    if primary and ask and not re.search("鞋|过敏原|已经过敏|客诉|投诉|立刻退款|一定赔|保质期", line):
        return case_card(CASES[key], title)
    return followup


def local_answer(text, industry):
    """Offline replies. A concrete objection takes priority over general price language."""
    if card := residue_question(text, industry):
        return card
    if case := exact_case(text):
        return case_card(case)
    # Keep merchant instructions out of the fallback as well as the fast router.
    if len(text) > 120 or _merchant_request(text):
        return None
    if "申诉" in text:
        topic = ("能再查一下处理结果吗？", "我先帮您核对处理理由和赔付明细，再查申请复核的入口、期限和需要补的材料。", "您收到处理结果了吗？")
    elif re.search("退款进度|没到账|不到账", text):
        topic = ("钱退到哪了？", "我先查订单的退款进度。已退还没到账的话，再对一下原支付渠道的退款流水或预授权解除记录。别发卡号和验证码。", "订单里显示处理中还是已退回？")
    elif re.search("理赔|一定赔|肯定赔|能赔吗|会赔吗", text) and re.search("保险|保单|承保|投保", text + industry):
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
        topic = ("取消后能退费吗？", "我先查预约或合同里的退费期限、已用部分和扣费规则，核对后再告诉您可退金额和办理方式。", "您已经使用过这项服务了吗？")
    elif case := _paraphrase(text, industry):
        return case_card(case)
    elif re.search("改时间.*送|改.*配送时间", text):
        topic = ("可以改配送时间吗？", "我先看这单有没有出发，再跟配送员确认能改到哪个时间段。", "您希望改到几点？")
    elif re.search("网上|网购|隔壁|别家|同款|同行", text) and re.search("贵|便宜|差价|比价|价格", text):
        topic = ("别家怎么便宜一些？", "方便把您看到的那款发我看看吗？咱们先对一下规格、包含的服务和到手价，看看差价在哪儿。", "您看到的报价还要另付哪些费用？")
    else:
        return _shop_answer(text, {}, None)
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
    card["salesContext"] = "residue"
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
