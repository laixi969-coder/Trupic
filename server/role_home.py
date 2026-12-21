"""Free, role-specific starting points. Paid details still use the normal consultation API."""

import hashlib
import json
import re

from .industry_notes import BRIEFS, brief_for


GUIDES = {
    "store_owner": dict(
        role="老板", heading="今天怎么多做一笔生意？", desk="经营待办",
        placeholder="说说店里的经营难题…", section="今日经营建议",
    ),
    "staff_sales": dict(
        role="店员", heading="今天想推进哪笔生意？", desk="跟进提醒",
        placeholder="说说这笔生意卡在哪儿，比如老客加急，接了会耽误原单…", section="店员经营建议",
    ),
    "solo_advisor": dict(
        role="独立创作者", heading="今天创作点什么？", desk="创作待办",
        placeholder="输入选题，或说说想做的作品…", section="今日选题",
    ),
}


SCENARIO_LABELS = {
    "staff_sales": {"knowledge": ("产品讲解", "知识库"),
                    "playbook": ("接待活动", "做活动")},
    "solo_advisor": {"today": ("选题计划", "排选题"), "knowledge": ("创作灵感", "找灵感"),
                     "material": ("宣传设计", "做设计")},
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
    brief = brief_for(key)
    if profile.get("product"):
        # An industry can cover several unrelated products. Never silently switch the subject.
        pool = [r for r in pool if subject in r["title"] and subject in r.get("copyText", "")]
    topics = [r for r in pool if r["mode"] == "knowledge" and r.get("copyText")]
    # Prefer a directly relevant headline when one industry includes multiple products.
    terms = (subject[:2], key.split(" / ")[-1])
    topics.sort(key=lambda r: not any(term in r["title"] for term in terms))
    if not topics and brief:
        title = f"第一次选{subject}，从哪儿开始？"
        copy = f"挑{subject}，先想想这个问题：{brief.choice}说说你的偏好，我帮你对照着选。"
        if brief == BRIEFS["tea"] and (match := re.search(r"([生熟])普(?!洱)", subject)):
            title = f"{subject}里的“{match[0]}”，是哪类普洱茶？"
            copy = f"“{match[0]}”就是普洱{match[1]}茶的简称。看{subject}时，还想了解哪一项？"
        elif brief == BRIEFS["insurance"]:
            title = f"聊{subject}，保单上要看哪几页？"
            copy = f"聊到{subject}，把保险责任和除外条款放在一起看。具体范围以正式条款为准。"
        topics.append(_sample(f"explain-{key}", "knowledge", title, copy, title, risk))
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
    campaigns = []
    for r in pool:
        if r["mode"] != "playbook":
            continue
        if r["id"] in INVITATIONS:
            title, invite = INVITATIONS[r["id"]]
            campaigns.append(dict(r, title=title, preview=invite, copyText=invite))
        elif r.get("copyText"):
            campaigns.append(r)
    if not campaigns and brief:
        campaigns.append(_sample(f"visit-{key}", "playbook", f"邀新客来店里挑{subject}",
                                 f"想了解{subject}的朋友，{brief.choice}来店里聊聊，咱们一起挑。",
                                 f"{subject}新客到店，围绕“{brief.choice}”怎么设计体验？", risk))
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
    if brief and offset % 2 == 0:
        repeat = (f"回访第一次选{subject}的客人",
                  f"上次选的{subject}还合适吗？有没有哪一点跟您原来想的不太一样？")
    recommendations = [
        dict(_choices(campaigns, offset)[0], tab="新客到店", tag="邀约文案", copyLabel="复制邀约", detail="活动方案"),
        dict(_sample(f"return-{offset % 2}-{key}", "sales_coach", *repeat,
                     f"新客第一次买完{subject}，怎么自然回访促成复购？", risk),
             tab="老客复购", tag="回访消息", copyLabel="复制回访", detail="复购建议"),
        dict(topic, tab="发圈获客", tag="朋友圈配文", copyLabel="复制配文", detail="看要点和配图建议"),
    ]

    if role == "staff_sales":
        invite, retention, _ = recommendations
        return [
            dict(topic, tab="讲产品", tag="产品讲解", copyLabel="复制讲解", detail="看讲解要点"),
            invite, retention,
        ]
    return recommendations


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
