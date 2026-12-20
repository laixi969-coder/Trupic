"""Free, role-specific starting points. Paid details still use the normal consultation API."""

import hashlib
import json

from . import sales_dialogue


GUIDES = {
    "store_owner": dict(
        role="老板", heading="今天怎么多做一笔生意？", desk="经营待办",
        placeholder="说说店里的经营难题…", section="今日经营建议",
    ),
    "staff_sales": dict(
        role="店员", heading="顾客怎么说？", desk="跟进提醒",
        placeholder="说说顾客的问题，帮你想回复…", section="接待话术",
    ),
    "solo_advisor": dict(
        role="独立创作者", heading="今天创作点什么？", desk="创作待办",
        placeholder="输入选题，或说说想做的作品…", section="今日选题",
    ),
}


SCENARIO_LABELS = {
    "staff_sales": {"sales": ("接待话术", "话术库"), "knowledge": ("产品讲解", "知识库"),
                    "playbook": ("接待活动", "做活动")},
    "solo_advisor": {"today": ("选题计划", "排选题"), "knowledge": ("创作灵感", "找灵感"),
                     "sales": ("沟通合作", "聊合作"), "material": ("宣传设计", "做设计")},
}


# Invitations omit unconfirmed prices, giveaways and dates from sample playbooks.
INVITATIONS = {
    "seed-tea-playbook-blind": ("邀请新客来一场普洱盲品", "两杯普洱，一杯生、一杯熟。先不看茶名，凭香气和口感，你能分出来吗？想来试试的朋友，留言约个时间吧。"),
    "seed-hotpot-playbook-jump": ("约朋友来吃火锅，顺便比比谁跳得远", "你们那桌谁最能跳？想在店里办场跳远挑战，火锅搭子们先来报个名，一起选个时间吧。"),
    "seed-wellness-playbook-check": ("请熟客约朋友一起到店体验", "想带朋友一起来放松一下吗？把你们方便的时间发给我，我先帮你们看看有没有合适的空档。"),
}


def guide(profile):
    return GUIDES.get(profile.get("businessRole")) if profile.get("industry") else None


def _sample(key, mode, title, copy, query, risk):
    return dict(id=key, mode=mode, title=title, copyText=copy, preview=copy, summary=copy[:64], query=query, riskLevel=risk,
                kind={"playbook": "playbook", "sales_coach": "sales_script", "knowledge": "science"}[mode])


def _choices(items, offset):
    start = offset % len(items)
    return items[start:] + items[:start]


def select(profile, pool, subject, risk, offset):
    """Keep a stable purpose for each tab even when refreshing or changing industry."""
    role = profile["businessRole"]
    key = profile["industry"]
    topics = [r for r in pool if r["mode"] == "knowledge" and r.get("copyText")]
    # Prefer a directly relevant headline when one industry includes multiple products.
    terms = (subject[:2], key.split(" / ")[-1])
    topics.sort(key=lambda r: not any(term in r["title"] for term in terms))
    if not topics:
        topics.append(_sample(f"explain-{key}", "knowledge", f"第一次了解{subject}，先问什么？",
                              "先说清自己想解决的问题，再问有哪些选择、分别包含什么，最后对照预算做决定。",
                              f"第一次了解{subject}，应该问哪些问题？", risk))
    if role == "solo_advisor":
        # Keep the topic and its approved copy together when preparing a visual brief.
        for title, lead in [
            (f"我会怎么拍{subject}的幕后？", "先拍准备工作，再拍一个最费心的细节。最后把成品和最初的想法放在一起，聊聊中间改了什么。"),
            (f"用一句话讲清{subject}", "如果只给我一分钟，我会从一个常被问到的问题讲起。你第一次接触时，最想问什么？"),
            (f"关于{subject}，你最想看哪一步？", "下一期想让你来选。想看从头到尾的过程，还是只拆开讲一个细节？留言告诉我。"),
        ]:
            if len(topics) >= 4:
                break
            topics.append(_sample(f"idea-{len(topics)}-{key}", "knowledge", title, lead, title, risk))
        return [dict(r, tag="创作选题", copyLabel="复制文案", detail="看创作要点",
                     posterBrief=f"请做一张竖版海报，主题是「{r['title']}」。参考文案：{r['copyText']}"[:1200],
                     videoBrief=f"请做一条15秒竖屏短视频，主题是「{r['title']}」。参考口播：{r['copyText']}"[:1200])
                for r in _choices(topics, offset)[:3]]

    if len(topics) == 1:
        topics.append(_sample(f"choose-{key}", "knowledge", f"挑{subject}时，怎么缩小范围？",
                              f"选{subject}没头绪？先列出一定要有的两点，再说说哪些可以舍掉。把这两张清单放在一起，就好选多了。",
                              f"挑{subject}时，怎么根据需要缩小选择范围？", risk))
    topic = _choices(topics, offset)[0]
    if role == "staff_sales":
        replies = [r for r in pool if r["mode"] == "sales_coach" and r.get("assetId") and r.get("copyText")]
        if sales_dialogue.fresh_food(key):
            # Keep the same free replay key if incubation later supplies this exact example.
            example = sales_dialogue.residue_question("农残", key)
            replies = [r for r in replies if r["title"] != example["title"] or r["copyText"] != example["sayDirectly"]]
            replies.insert(0, _sample("fresh-residue", "sales_coach", example["title"], example["sayDirectly"],
                                      f"顾客说「{example['title']}」，怎么回？", risk))
        if case := sales_dialogue.industry_case(key):
            if not any(item["title"] == case.question for item in replies):
                replies.insert(1 if replies else 0, _sample(
                    f"question-{key}", "sales_coach", case.question, case.reply,
                    f"顾客说「{case.question}」，怎么回？", risk))
        replies.extend([
            _sample(f"compare-{key}", "sales_coach", "网上看着一样，怎么便宜这么多？",
                    "方便把您看的那款发我看看吗？咱们先对一下具体内容和到手价，再看看差在哪儿。",
                    "顾客说「网上看着一样，怎么便宜这么多？」，怎么回？", risk),
            _sample(f"budget-{key}", "sales_coach", "有点超预算，还能便宜点吗？",
                    "我先核对有没有适用的优惠。您希望控制在多少钱以内？",
                    "顾客说「有点超预算，还能便宜点吗？」，怎么回？", risk),
        ])
        follow = _choices([
            ("我再考虑考虑吧。", "您慢慢想。要不要我把刚才聊的要点发给您？回头比较起来也方便。"),
            ("我先回去跟家里人商量。", "好呀，家里人比较关心哪一点？我可以把那部分整理一下，您也好跟他们说。"),
        ], offset)[0]
        return [
            dict(_choices(replies, offset)[0], tab="回顾客", tag="顾客说", copyLabel="复制回复", detail="看下一句"),
            dict(topic, tab="讲产品", tag="常见问题", copyLabel="复制讲解", detail="看讲解要点"),
            dict(_sample(f"follow-{offset % 2}-{key}", "sales_coach", *follow,
                         f"顾客说「{follow[0]}」，怎么自然跟进？", risk),
                 tab="再跟进", tag="顾客说", copyLabel="复制回复", detail="跟进建议"),
        ]

    campaigns = []
    for r in pool:
        if r["mode"] != "playbook":
            continue
        if r["id"] in INVITATIONS:
            title, invite = INVITATIONS[r["id"]]
            campaigns.append(dict(r, title=title, preview=invite, copyText=invite))
        elif r.get("copyText"):
            campaigns.append(r)
    campaigns.extend([
        _sample(f"invite-{key}", "playbook", f"给第一次了解{subject}的客人做个小问答",
                f"第一次了解{subject}，最怕选错哪一步？把你想问的发给我，咱们挑几个大家关心的问题，到店一起聊聊。",
                f"想围绕{subject}做一次新客到店问答活动，怎么安排？", risk),
        _sample(f"poll-{key}", "playbook", f"请大家票选最想体验的{subject}主题",
                f"下次到店想听我聊什么？关于{subject}，你想看现场演示，还是想听挑选经验？留言多的那一项先安排。",
                f"围绕{subject}策划一场投票选主题的到店活动", risk),
    ])
    repeat = _choices([
        ("问问第一次来的客人，体验怎么样", "上次来过之后，感觉怎么样？有没有哪里没讲明白，或者还想多了解一点的？"),
        ("请熟客说说下次想要什么", "想听听您的意见，下次再来，您最希望我们多做点什么？说句实在话就好。"),
    ], offset)[0]
    return [
        dict(_choices(campaigns, offset)[0], tab="新客到店", tag="邀约文案", copyLabel="复制邀约", detail="活动方案"),
        dict(_sample(f"return-{offset % 2}-{key}", "sales_coach", *repeat,
                     f"新客第一次买完{subject}，怎么自然回访促成复购？", risk),
             tab="老客复购", tag="回访消息", copyLabel="复制回访", detail="复购建议"),
        dict(topic, tab="发圈获客", tag="朋友圈配文", copyLabel="复制配文", detail="看要点和配图建议"),
    ]


def prepare(c, tenant, profile, items, offset=0):
    """A recommendation identifies one saved explanation across devices, not a new chat each click."""
    if not guide(profile):
        return items
    for item in items:
        identity = [tenant, profile["businessRole"], profile["industry"], profile.get("product", ""),
                    item["id"], item["mode"], item["query"], item["copyText"]]
        key = "home:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        item.update(homeKey=key, homeOffset=offset)
        previous = c.execute(
            """SELECT v.id, r.assistant_seq FROM agent_message m
               JOIN agent_consult_request r ON r.user_seq=m.seq
               JOIN conversation v ON v.id=r.conversation
               WHERE m.request_key=? AND r.tenant=? AND v.tenant=? AND v.archived=0
               AND r.result IS NOT NULL ORDER BY m.seq DESC LIMIT 1""", (key, tenant, tenant)
        ).fetchone()
        if previous:
            item.update(reviewConversation=previous["id"], reviewSeq=previous["assistant_seq"])
    return items


def staff_example(lead):
    """Use the server-validated home choice without reclassifying an industry as an instruction."""
    if not lead or lead.get("assetId") or lead["mode"] != "sales_coach":
        return None
    key = lead["id"]
    if key.startswith("compare-"):
        why = "先对齐规格、服务范围和最终价格，不猜测同行的质量。"
        paths = [("确实是同款", "那就比最终到手价和包含的服务，我先把我们这边的明细查清楚。"),
                 ("还能优惠吗？", "我先查一下您看的这款有哪些适用的优惠。")]
    elif key.startswith("budget-"):
        why = "了解顾客能接受的总价，再讨论能调整的部分。"
        paths = [("预算不能再加了", "好，那我按这个上限找。哪些部分您希望保留？"),
                 ("暂时不买了", "好的，您先不急着定。有需要再找我就好。")]
    elif key.startswith("follow-0-"):
        why = "先征得同意再发资料。没有约好时间就等顾客主动联系。"
        paths = [("发我看看", "我把刚才提到的费用、包含的内容和还需要确认的事项分开列给您。"),
                 ("先不用了", "好的，我就不打扰您了。")]
    elif key.startswith("follow-1-"):
        why = "给家人留足讨论空间，只提供顾客同意转述的信息。"
        paths = [("家里人想看费用", "我帮您把总价、包含的项目和可能另收的费用分开列清楚。"),
                 ("商量好再找你", "好的，您和家人慢慢商量。")]
    else:
        return None
    return dict(title=lead["title"], sayDirectly=lead["copyText"], whyExplain=why,
                caution="只说已核实的条件。顾客不愿继续时，停止跟进。",
                nextReplies=[dict(label=label, text=text) for label, text in paths])


def continue_reply(card, lead):
    # Never repurpose an internal instruction or an opt-out response as a customer message.
    if card.get("businessAction") or card.get("practice") or card.get("mode") != lead["mode"]:
        return
    card["fromRecommendation"] = True
    if card.get("riskLevel", "L1") != "L1" or lead.get("riskLevel") != "L1":
        return
    if lead["mode"] == "knowledge":
        card["socialPost"] = lead["copyText"]
        return
    if lead["mode"] != "sales_coach":
        return
    card.update(sayDirectly=lead["copyText"], title=lead["title"])
    if card.get("nextReplies"):
        return
    if lead["id"].startswith("return-"):
        paths = [("用得不错", "谢谢您告诉我。下次有哪一点想换个试试吗？"),
                 ("体验不太好", "谢谢您愿意说。是哪个环节不太顺？我先帮您核实。")]
    else:
        paths = [("愿意再聊", "您最想先弄清哪一点？"),
                 ("想再考虑", "好，您慢慢想。需要我把刚才的要点整理给您吗？")]
    card["nextReplies"] = [dict(label=label, text=text) for label, text in paths]


def conversion_groups(actions):
    """Keep the quoted action and price together while grouping longer menus."""
    groups = {}
    for action in actions:
        kind = action["kind"]
        name = ("视频" if kind in ("video", "knowledge_animation") else
                "话术" if kind == "sales_coach" else "配文" if kind == "copy" else
                "更多图解" if kind in ("story_contrast", "story_dialogue") else "图解")
        groups.setdefault(name, []).append(action)
    return [dict(label=k, actions=v) for k, v in groups.items()]
