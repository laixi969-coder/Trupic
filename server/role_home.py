"""Free, role-specific starting points. Paid details still use the normal consultation API."""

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
        return [dict(r, tag="创作选题", copyLabel="复制文案", detail="展开选题",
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
        for index, r in enumerate(replies):
            if r["id"] == "seed-tea-script-price":
                reply = "方便发个链接吗？咱们先对对年份、产地和每饼克重，看看是不是同一款茶。"
                replies[index] = dict(r, title="网上同款便宜一半，你家贵在哪？", copyText=reply, preview=reply)
        replies.extend([
            _sample(f"compare-{key}", "sales_coach", "网上看着一样，怎么便宜这么多？",
                    "方便把您看的那款发我看看吗？咱们先对一下具体内容和到手价，再看看差在哪儿。",
                    f"顾客问{subject}为什么网上便宜，怎么回？", risk),
            _sample(f"budget-{key}", "sales_coach", "有点超预算，还能便宜点吗？",
                    "您大概想控制在多少？我先了解一下您最在意哪一点，再看看有没有更合适的选择。",
                    f"顾客觉得{subject}超预算，怎么回应？", risk),
        ])
        follow = _choices([
            ("我再考虑考虑吧。", "没问题，您慢慢想。要不要我把刚才聊的要点发给您？回头比较起来也方便。"),
            ("我先回去跟家里人商量。", "好呀，家里人比较关心哪一点？我可以把那部分整理一下，您也好跟他们说。"),
        ], offset)[0]
        return [
            dict(_choices(replies, offset)[0], tab="回顾客", tag="顾客说", copyLabel="复制回复", detail="看看怎么聊"),
            dict(topic, tab="讲产品", tag="常见问题", copyLabel="复制讲解", detail="查看要点"),
            dict(_sample(f"follow-{offset % 2}-{key}", "sales_coach", *follow,
                         f"顾客了解{subject}后说「{follow[0]}」，怎么自然跟进？", risk),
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
        dict(topic, tab="发圈获客", tag="朋友圈配文", copyLabel="复制配文", detail="查看详情"),
    ]
