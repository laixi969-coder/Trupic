"""V5.1 Daily Business Assistant: fast consult (sales scripts, pain-point education, playbooks),
proactive recommendations, lightweight content plans, and L1/L2/L3 compliance guardrails.

Fast consult never consumes production credits or triggers quote approval cards; instead it uses
a separate configurable daily consult allowance (`consult_usage`). Turning any consult card or
plan item into images, posters, or videos routes back into the existing quoted production flow.
"""

import base64
import datetime as dt
import io
import json
import os
import re

from flask import abort

from . import commerce, humanizer, model, pricing
from .store import dump, ident, now

BUSINESS_ROLES = [
    {
        "id": "store_owner",
        "label": "门店老板",
        "desc": "日常发圈、引流活动、线下展架与海报",
    },
    {
        "id": "staff_sales",
        "label": "店长 / 销售",
        "desc": "现场对客话术、产品讲解、异议应对",
    },
    {
        "id": "solo_advisor",
        "label": "个人顾问",
        "desc": "保险·房产·美业顾问，专业科普与情景案例",
    },
]
ROLE_IDS = {r["id"] for r in BUSINESS_ROLES}

INDUSTRY_PRESETS = [
    {"id": "tea", "label": "茶叶 / 普洱", "defaultRole": "store_owner", "riskLevel": "L1"},
    {"id": "wellness", "label": "按摩 / 针灸 / 养生", "defaultRole": "store_owner", "riskLevel": "L2"},
    {"id": "hotpot", "label": "火锅 / 餐饮", "defaultRole": "store_owner", "riskLevel": "L1"},
    {"id": "insurance", "label": "保险经纪人", "defaultRole": "solo_advisor", "riskLevel": "L3"},
]

SCENARIOS = [
    {
        "id": "today",
        "label": "今天发啥",
        "desc": "直接给今天能发的朋友圈",
        "icon": "today",
        "action": "content_plan",
    },
    {
        "id": "knowledge",
        "label": "教顾客懂行",
        "desc": "讲清顾客最关心的问题",
        "icon": "knowledge",
        "action": "consult",
        "mode": "knowledge",
    },
    {
        "id": "sales",
        "label": "顾客这么问",
        "desc": "点一下，马上知道怎么回",
        "icon": "sales",
        "action": "consult",
        "mode": "sales_coach",
    },
    {
        "id": "playbook",
        "label": "搞个活动",
        "desc": "花小钱把人气聚起来",
        "icon": "playbook",
        "action": "consult",
        "mode": "playbook",
    },
    {
        "id": "material",
        "label": "做展架海报",
        "desc": "门口展架、桌牌、地贴",
        "icon": "material",
        "action": "material",
    },
]

# Plain words merchants actually say; used when no product has been told yet,
# so the UI never shows template placeholders like 「本店主打」.
INDUSTRY_SUBJECTS = {
    "茶叶 / 普洱": "普洱茶",
    "按摩 / 针灸 / 养生": "调理",
    "火锅 / 餐饮": "菜品",
    "保险经纪人": "保险",
}

SALES_PICKS = {
    "茶叶 / 普洱": [
        ("嫌贵", "顾客嫌这饼普洱太贵，怎么自然回应"),
        ("网上更便宜", "顾客说网上同款便宜一半，怎么回"),
        ("喝不出区别", "顾客说喝不出好茶差茶的区别，怎么回"),
        ("再看看", "顾客试喝完说再转转看看，怎么留住他"),
        ("送礼怕不懂", "顾客想送礼但怕买错，怎么推荐"),
        ("怕存不好", "顾客担心买回去不会存放，怎么回"),
    ],
    "按摩 / 针灸 / 养生": [
        ("一次能好吗", "顾客问按一次能不能彻底好，怎么回"),
        ("嫌贵", "顾客嫌办卡太贵，怎么自然回应"),
        ("怕被推销", "顾客说只体验一次别推销办卡，怎么回"),
        ("怕疼", "顾客怕疼不敢按，怎么沟通"),
        ("别家更便宜", "顾客说隔壁店更便宜，怎么回"),
        ("回去想想", "顾客体验完说回去考虑，怎么跟进"),
    ],
    "火锅 / 餐饮": [
        ("不知道点啥", "顾客拿不定主意点什么，怎么推荐"),
        ("嫌贵", "顾客嫌菜价贵，怎么自然回应"),
        ("等位太久", "顾客嫌等位太久想走，怎么留住"),
        ("太辣了", "顾客说太辣吃不了，怎么回"),
        ("要打折", "老顾客要求打折，怎么回"),
        ("菜上慢了", "顾客催菜不高兴，怎么安抚"),
    ],
    "保险经纪人": [
        ("年轻不需要", "客户觉得年轻身体好不需要保险，怎么回"),
        ("保险都是骗人的", "客户说保险都是骗人的，怎么回"),
        ("太贵了", "客户嫌保费太贵，怎么回"),
        ("已经有社保", "客户说有社保就够了，怎么回"),
        ("再考虑看看", "客户说再考虑看看，怎么温和跟进"),
        ("网上买更便宜", "客户说网上买更便宜，怎么回"),
    ],
}
GENERIC_SALES_PICKS = [
    ("嫌贵", "顾客嫌价格贵，怎么自然回应"),
    ("网上更便宜", "顾客说网上更便宜，怎么回"),
    ("再看看", "顾客说再看看、再考虑，怎么跟进"),
    ("不信效果", "顾客怀疑效果不信任，怎么回"),
    ("回去商量", "顾客说要回去跟家人商量，怎么回"),
    ("你家有啥不同", "顾客问你家和别家有什么不一样，怎么说"),
]
KNOWLEDGE_PICKS = [
    ("怎么挑不踩坑", "顾客挑{s}最容易踩的坑，写一条科普"),
    ("贵和便宜差在哪", "为什么{s}价格差这么多，写一条通俗科普"),
    ("常见误区", "关于{s}最常见的误区，写一条科普"),
    ("新手入门", "第一次接触{s}的人需要知道什么，写一条科普"),
]
PLAYBOOK_PICKS = [
    ("拉新客", "最近店里新客少，推荐一个低成本拉新玩法"),
    ("老客回头", "想让老顾客多回来，推荐一个低成本复购玩法"),
    ("老带新", "想让老客带朋友来，推荐一个老带新玩法"),
    ("清库存", "有些货想尽快卖掉，推荐一个不伤价格的清库存玩法"),
    ("过节做活动", "最近要过节，推荐一个应景的低成本小活动"),
]
ADVISOR_PLAYBOOK_PICKS = [
    ("找新客户", "推荐一个低门槛的个人获客服务玩法"),
    ("老客户转介绍", "想让老客户帮忙转介绍，推荐一个自然不尴尬的做法"),
    ("激活沉默客户", "很久没联系的老客户，怎么自然重新联系上"),
    ("办个小讲座", "想办一场小型线下或线上分享会，推荐一个方案"),
]


def subject_phrase(industry="", product="", role=""):
    """Return a natural noun for titles, or '' when nothing concrete is known."""
    if product:
        return product.strip()
    canonical = normalize_industry_key(industry)
    if canonical in INDUSTRY_SUBJECTS:
        return INDUSTRY_SUBJECTS[canonical]
    return (industry or "").strip()


def build_scenarios(profile):
    """Scenario entries with tap-only quick picks so merchants never face an empty input box."""
    profile = profile or {}
    industry = profile.get("industry") or ""
    role = infer_role(profile)
    canonical = normalize_industry_key(industry)
    subject = subject_phrase(industry, profile.get("product") or "", role) or (
        "我们的服务" if role == "solo_advisor" else "我们家的东西"
    )
    sales = SALES_PICKS.get(canonical, GENERIC_SALES_PICKS)
    playbook = ADVISOR_PLAYBOOK_PICKS if role == "solo_advisor" else PLAYBOOK_PICKS
    picks = {
        "knowledge": [
            {"label": label, "query": q.format(s=subject)} for label, q in KNOWLEDGE_PICKS
        ],
        "sales": [{"label": label, "query": q} for label, q in sales],
        "playbook": [{"label": label, "query": q} for label, q in playbook],
    }
    out = []
    for sc in SCENARIOS:
        item = dict(sc)
        if role == "solo_advisor" and sc["id"] == "material":
            item["desc"] = "名片海报、讲座展架"
        if role == "solo_advisor" and sc["id"] == "playbook":
            item["label"] = "找客户"
            item["desc"] = "不尴尬地多认识人"
        if sc["id"] in picks:
            item["picks"] = picks[sc["id"]]
        out.append(item)
    return out

L3_PATTERN = re.compile(
    r"保险|重疾|寿险|医疗险|意外险|年金|理赔|保单|投保|核保|经纪人|理财|基金|股票|"
    r"诊所|医院|门诊|处方|开药|中药治疗|保健品|医美注射|医疗"
)
L2_PATTERN = re.compile(
    r"按摩|推拿|针灸|艾灸|正骨|理疗|刮痧|拔罐|养生|美容|护肤|祛斑|抗衰|减肥|瘦身|健身|私教|足疗|采耳"
)
BANNED_EFFICACY = re.compile(
    r"(?:包治百病|百分百治愈|彻底治愈|一次根治|包治|根治|药到病除|立竿见影治好|代替就医|不用去医院|稳赚不赔|保证理赔|肯定能赔|零风险高收益)"
)

SEED_ASSETS = [
    # --- 1. 茶叶 / 普洱 (L1) ---
    {
        "id": "seed-tea-price-gap",
        "industry": "茶叶 / 普洱",
        "business_role": "all",
        "kind": "science",
        "title": "为什么有的普洱几十块，有的要上千？",
        "risk_level": "L1",
        "evidence_type": "public_source",
        "source_url": "seed://industry/tea-puerh",
        "payload": {
            "painPoint": "顾客最怕花冤枉钱，分不清价格差到底差在哪里，不敢轻易下手。",
            "headline": "几十块和上千块的普洱，差的不只是包装",
            "keyPoints": [
                "原料产区与树龄：大树/古树春茶产量有限，茶汤厚度和耐泡度明显不同。",
                "杀青与压饼工艺：好工艺喝起来喉韵清爽、不锁喉，存放转化空间更稳。",
                "干仓存储成本：干净、无杂味的仓储需要多年时间与环境控制，不是随便放旧就行。",
            ],
            "socialPost": "常有朋友问：同样一饼普洱，为啥有的几十块、有的要上千？其实核心就看三件事：原料从哪来、工艺干不干净、存得对不对。不用盲目追贵，先喝一口看喉咙舒不舒服、十泡以后还有没有甜韵，嘴巴最诚实。",
            "audienceAngle": "适合发朋友圈或拍 15 秒开汤对比，帮顾客建立「先试口感再看价」的信任感。",
            "evidenceNote": "基于普洱茶原料、工艺与仓储的行业通用常识整理。",
        },
    },
    {
        "id": "seed-tea-raw-ripe",
        "industry": "茶叶 / 普洱",
        "business_role": "all",
        "kind": "science",
        "title": "生普和熟普怎么选？别买错喝得不舒服",
        "risk_level": "L1",
        "evidence_type": "public_source",
        "source_url": "seed://industry/tea-raw-ripe",
        "payload": {
            "painPoint": "很多新手第一次买普洱，分不清生熟区别，空腹喝新茶觉得刮胃就放弃了。",
            "headline": "第一次买普洱，记住这一句就不踩坑",
            "keyPoints": [
                "喜欢清香回甘、平时喝绿茶/铁观音习惯的，可以从柔和一点的生普试起。",
                "肠胃偏敏感、想饭后解腻或晚上小口喝的，优先选发酵干净、汤色红浓的熟普。",
                "买之前先看叶底是否匀整、汤色是否透亮，有霉味或刺喉感的直接避开。",
            ],
            "socialPost": "挑普洱不用背一堆专业词，先问自己一句：平时喝茶怕不怕刮胃？怕刺激、想饭后解腻，选温润顺滑的熟普；喜欢花果香和鲜爽回甘，就试生普。选对口粮，每天喝才舒服。",
            "audienceAngle": "实用型避坑科普，评论区很容易引来老客问「那我平时爱喝XX适合哪款」。",
            "evidenceNote": "基于生普与熟普发酵工艺差异的通用饮茶常识。",
        },
    },
    {
        "id": "seed-tea-script-price",
        "industry": "茶叶 / 普洱",
        "business_role": "all",
        "kind": "sales_script",
        "title": "顾客说「网上同款便宜一半」怎么自然回应",
        "risk_level": "L1",
        "evidence_type": "feedback",
        "source_url": "seed://sales/tea-online-price",
        "payload": {
            "scenario": "顾客进店试茶后觉得不错，但掏出手机一搜说网上便宜很多。",
            "sayDirectly": "您眼光挺准的，网上确实有不少包装长得差不多的饼。不过普洱最怕图文看着一样、喝进嘴里两码事——咱店里您先喝到嘴里满意了再决定，拿回去喝着不对味随时来找我换，图的就是喝得放心。",
            "whyExplain": "不贬低网购，也不硬辩成本，把焦点从「标价」拉回到「已试喝的真实口感 + 本地售后兜底」。",
            "followUp": "您平时是自己当口粮天天喝，还是打算送朋友？如果是自己喝，我给您拿一款性价比更高、口感接近的口粮饼也试一泡。",
            "caution": "不要用绝对化话术攻击电商全是假货，保持平和自信更容易建立信任。",
        },
    },
    {
        "id": "seed-tea-playbook-blind",
        "industry": "茶叶 / 普洱",
        "business_role": "store_owner",
        "kind": "playbook",
        "title": "进店「盲喝猜生熟」，猜对送一泡品鉴装",
        "risk_level": "L1",
        "evidence_type": "public_source",
        "source_url": "seed://playbook/tea-blind-taste",
        "payload": {
            "highlight": "把「进店怕被强推」变成 3 分钟趣味体验，自然留下顾客聊茶。",
            "steps": [
                "在茶台准备两小杯（一杯生普、一杯熟普，或不同年份两款），贴上 A/B 标签。",
                "路过或进店顾客免费猜，猜对当场送 1 泡 7g 便携品鉴装（成本约 3–8 元，可按本店实际调整）。",
                "趁顾客喝茶时顺口聊平时口味，引导加微信发「冲泡水温对照表」。",
            ],
            "costEstimate": "单客品鉴装成本估算约 3–10 元（按实际茶叶进价调整，建议设每日限量 20 份）。",
            "safetyAndCompliance": "提前确认每日赠品上限与活动时段；对咖啡因敏感或空腹顾客主动提醒小口浅尝。",
            "optionalMaterials": ["员工引导话术", "朋友圈预告配文", "门口活动海报", "茶台立牌/桌牌"],
        },
    },
    # --- 2. 按摩 / 针灸 / 养生 (L2) ---
    {
        "id": "seed-wellness-neck",
        "industry": "按摩 / 针灸 / 养生",
        "business_role": "all",
        "kind": "science",
        "title": "肩颈发紧自己在家怎么放松？哪些情况别硬按",
        "risk_level": "L2",
        "evidence_type": "public_source",
        "source_url": "seed://industry/wellness-neck",
        "payload": {
            "painPoint": "低头族天天肩颈僵硬，要么乱买暴力筋膜枪猛打，要么一疼就硬掰脖子，越按越难受。",
            "headline": "肩颈酸胀别乱掰，先避开这 2 个常见误区",
            "keyPoints": [
                "酸胀多和久坐低头、肌肉持续紧张有关，热敷配合温和拉伸往往比暴力猛按更舒服。",
                "如果伴随手臂发麻、头晕恶心或外伤后剧痛，不建议自行猛按，应先到正规医院检查评估。",
                "日常每看电脑 45 分钟起身扩胸绕肩 1 分钟，能明显减少肌肉代偿紧绷。",
            ],
            "socialPost": "很多老客进店第一句话就是「帮我使劲按，越痛越好」。其实肩颈紧绷不是按得越痛越有用，过度用力反而容易让肌肉更紧张。如果已经出现手麻、头晕，先去医院排查更稳妥；平时久坐酸困，配合热敷和温和放松会舒服很多。",
            "audienceAngle": "专业又克制的科普最容易赢口碑，顾客会觉得这家店靠谱、不忽悠。",
            "evidenceNote": "基于常见肌肉放松与安全护理常识整理，不涉及医疗诊断与疗效承诺。",
        },
    },
    {
        "id": "seed-wellness-bath",
        "industry": "按摩 / 针灸 / 养生",
        "business_role": "all",
        "kind": "science",
        "title": "推拿或针灸后多久能洗澡？老客最常问的 3 件事",
        "risk_level": "L2",
        "evidence_type": "public_source",
        "source_url": "seed://industry/wellness-aftercare",
        "payload": {
            "painPoint": "顾客做完项目回家不知道能不能马上吹风、洗澡、喝冰饮，贴心提醒能大幅提升好感。",
            "headline": "做完推拿/艾灸别急着冲凉，记住这 3 个小细节",
            "keyPoints": [
                "放松后毛孔舒张、局部循环加快，建议休息片刻待汗落再用温水洗浴，避免冷水直冲。",
                "刚结束尽量少吹直面冷风、少喝冰饮，喝半杯温水体感会更松快。",
                "针灸等有微创针孔的项目，应严格遵循持证操作人员交代的沾水间隔与局部护理要求。",
            ],
            "socialPost": "每次送走顾客我都会多嘱咐一句：回家先歇会儿、喝口温水，别马上迎着冷风吹，也别急着冲冷水澡。很多小细节平时没人提，但做对了整个人会轻松不少。",
            "audienceAngle": "服务型关怀内容，发圈显专业，也适合做成顾客离店后的微信关怀文案。",
            "evidenceNote": "基于常规理疗后护理注意事项整理。",
        },
    },
    {
        "id": "seed-wellness-script-cure",
        "industry": "按摩 / 针灸 / 养生",
        "business_role": "all",
        "kind": "sales_script",
        "title": "顾客问「按一次能好吗」怎么专业又诚实地回",
        "risk_level": "L2",
        "evidence_type": "feedback",
        "source_url": "seed://sales/wellness-expectation",
        "payload": {
            "scenario": "首次进店顾客肩颈僵硬多年，直接问按一次能不能彻底解决。",
            "sayDirectly": "我跟您说句实在话，平时几年低头攒下来的紧绷，一次放松可以让当下轻松不少，但没法夸口一次就一劳永逸。今天先帮您把最僵的区域温和松开，结束后再教您两个在家 2 分钟就能做的放松动作，您觉得舒服咱们再慢慢调。",
            "whyExplain": "诚实管理预期、绝不承诺疗效，反而让顾客信任你的专业度，降低防备心。",
            "followUp": "您平时主要是看电脑多，还是晚上睡醒觉得沉？我待会儿重点按您的受力习惯调力度。",
            "caution": "严禁使用「包治」「根治」「代替去医院」等医疗疗效承诺词。",
        },
    },
    {
        "id": "seed-wellness-playbook-check",
        "industry": "按摩 / 针灸 / 养生",
        "business_role": "store_owner",
        "kind": "playbook",
        "title": "老客带新友「10 分钟肩颈舒缓体验」，双方享立减",
        "risk_level": "L2",
        "evidence_type": "public_source",
        "source_url": "seed://playbook/wellness-bring-friend",
        "payload": {
            "highlight": "把冷冰冰的拉新券换成「带朋友来体验 10 分钟真实手法」，信任门槛极低。",
            "steps": [
                "选定工作日下午等闲时时段，老客带 1 位从未到店的新朋友进店。",
                "新朋友可免费体验 10 分钟肩颈温和放松（体验前先询问受力与禁忌情况）。",
                "当场或下次正价项目双方各享约定金额立减，须先确认最低消费与不可叠加规则。",
            ],
            "costEstimate": "主要为闲时技师工时，现金耗材几乎为零；立减金额由门店按客单价自定。",
            "safetyAndCompliance": "仅限闲时预约；严禁夸大治疗效果；体验前须确认顾客无颈椎急性损伤等禁忌。",
            "optionalMaterials": ["老客微信私发邀请话术", "朋友圈海报", "店内前台桌牌"],
        },
    },
    # --- 3. 火锅 / 餐饮 (L1) ---
    {
        "id": "seed-hotpot-broth",
        "industry": "火锅 / 餐饮",
        "business_role": "all",
        "kind": "science",
        "title": "为什么老火锅越煮越香？锅底好不好看这 3 点",
        "risk_level": "L1",
        "evidence_type": "public_source",
        "source_url": "seed://industry/hotpot-broth",
        "payload": {
            "painPoint": "吃货最怕锅底全是香精味、吃完口干拉肚子，用真实细节讲锅底最能建立食欲与信任。",
            "headline": "好火锅不是靠猛加辣，越煮越醇看这 3 个细节",
            "keyPoints": [
                "开锅先闻香：好的牛油和豆瓣炒香是醇厚柔和的，不呛鼻也不腻喉。",
                "久煮不发苦：香料配比克制，涮到后半场汤底依然清亮香浓，不抢毛肚鸭肠本味。",
                "菜品鲜度配得上锅底：锅底是骨架，现切鲜货才是灵魂。",
            ],
            "socialPost": "很多人问为什么咱们锅底越涮越香、吃完嘴里还不发干？秘诀其实没多玄乎：牛油舍得用好的、豆瓣和花椒慢火炒透、不靠香精硬凑味。晚上约顿热乎的，第一口涮毛肚就知道差别。",
            "audienceAngle": "配一张刚沸腾的锅底实拍图或 15 秒沸锅特写视频，晚高峰前发圈最勾食欲。",
            "evidenceNote": "基于川渝老火锅炒料与煮制通用餐饮常识整理。",
        },
    },
    {
        "id": "seed-hotpot-script-portion",
        "industry": "火锅 / 餐饮",
        "business_role": "all",
        "kind": "sales_script",
        "title": "顾客看菜单犹豫、担心分量不够或点多浪费怎么说",
        "risk_level": "L1",
        "evidence_type": "feedback",
        "source_url": "seed://sales/hotpot-ordering",
        "payload": {
            "scenario": "两三位顾客翻菜单拿不定主意，担心点贵了又怕吃不饱。",
            "sayDirectly": "您几位先别点太多，咱们肉菜分量都挺实在的！我建议先点两荤两素加一份招牌毛肚，锅开了不够咱们随时加，上菜特别快，既吃得爽又不浪费。",
            "whyExplain": "主动帮顾客省钱防浪费，瞬间打破防御心理，同时顺手推了高口碑招牌菜。",
            "followUp": "您几位平时能吃微辣还是中辣？有没有哪位不吃牛油或香菜的，我帮您提前备注好。",
            "caution": "推荐菜品和分量描述必须符合店内真实出品，不要夸大。",
        },
    },
    {
        "id": "seed-hotpot-playbook-jump",
        "industry": "火锅 / 餐饮",
        "business_role": "store_owner",
        "kind": "playbook",
        "title": "门口「立定跳远赢折扣」：跳得越远菜品折扣越低",
        "risk_level": "L1",
        "evidence_type": "public_source",
        "source_url": "seed://playbook/hotpot-jump-discount",
        "payload": {
            "highlight": "把路人好奇心和朋友起哄变成天然短视频素材，门店门口瞬间聚人气。",
            "steps": [
                "在门口平整干燥区域贴上清晰距离刻度地贴（例如 1.5m / 1.8m / 2.0m 三档），先确认不占用消防通道。",
                "进店消费满额每桌可派 1 人挑战一次，按落脚线享受对应档位菜品折扣（如 9 折 / 8.5 折 / 7.8 折，锅底酒水是否参与需提前写清）。",
                "鼓励同桌拍视频发朋友圈或短视频，现场氛围拉满自然带动二次传播。",
            ],
            "costEstimate": "防滑地贴制作费估算约 60–180 元；菜品让利由门店设定最高折扣上限控制毛利。",
            "safetyAndCompliance": "【安全必看】地面必须防滑平整且留足缓冲空间；提醒穿高跟鞋、饮酒后、老人孕妇及儿童切勿参与，可改由同桌代跳或换成「猜拳/摇骰子」温和版。",
            "optionalMaterials": ["服务员引导与安全提醒话术", "朋友圈活动预告文案", "门口活动海报", "立定跳远距离刻度地贴", "门口 X 展架"],
        },
    },
    # --- 4. 保险经纪人 (L3, solo_advisor) ---
    {
        "id": "seed-ins-fictional-30s",
        "industry": "保险经纪人",
        "business_role": "solo_advisor",
        "kind": "fictional_case",
        "title": "【虚构情景示例】30 岁有社保，为什么还要提前了解医疗险？",
        "risk_level": "L3",
        "evidence_type": "public_source",
        "source_url": "seed://industry/insurance-case-30s",
        "payload": {
            "isFictionalCase": True,
            "painPoint": "很多 30 岁左右的上班族觉得自己有单位社保、身体也硬朗，不清楚社保报销边界在哪。",
            "headline": "【虚构情景示例】同样有社保，生一次大病自费部分差在哪？",
            "keyPoints": [
                "【虚构情景】假设 32 岁的林先生平时身体不错、一直正常交职工医保；一次突发住院遇到社保目录外用药与自费项目，才发现社保兜住了基础大头，但目录外费用和停工收入损失仍要自己扛。",
                "不同保障分工不同：医保是底盘，医疗险主要补充大额住院医疗费用（通常有免赔额与健康告知要求），重疾险侧重弥补康复期收入中断。",
                "不适合的情况也要讲清：如果预算很紧，应优先把基础医保交稳；已有既往症的需如实做健康告知，不能盲目跟风买。",
            ],
            "socialPost": "【虚构情景示例】前阵子画了张家庭风险草图：假设一位 32 岁有职工医保的上班族遇到住院，医保能报销目录内大部分费用，但目录外用药和休息几个月的收入缺口，往往才是压垮现金流的点。买保险不是图焦虑，而是趁健康、趁年轻先弄清哪些风险自己扛得住、哪些需要转移。具体保障因人而异，先理需求再看条款。",
            "audienceAngle": "用平和理性的虚构情景帮朋友看懂社保边界，不恐吓、不硬推具体产品，最容易引发私信咨询。",
            "evidenceNote": "明确标注为虚构情景示例，用于科普保障分工，不代表真实理赔案例或具体产品承诺。",
        },
    },
    {
        "id": "seed-ins-overlap",
        "industry": "保险经纪人",
        "business_role": "solo_advisor",
        "kind": "science",
        "title": "家庭保单最容易买重的 3 件事：先理顺再决定",
        "risk_level": "L3",
        "evidence_type": "public_source",
        "source_url": "seed://industry/insurance-overlap",
        "payload": {
            "painPoint": "不少家庭东一张西一张买了不少保单，保费花得心疼，真问起保什么、有没有重复却一头雾水。",
            "headline": "花钱不少却没保在点上？先自查这 3 个常见问题",
            "keyPoints": [
                "报销型医疗险通常遵循费用补偿原则，多份同类百万医疗险叠加往往并不能重复报销同一笔花费。",
                "只给孩子买全套、家庭经济支柱却裸奔，是最常见的配置顺序倒挂。",
                "先看清现有保单的保障范围、免赔额、等待期与免责条款，再判断缺什么，很多时候不需要再多花钱。",
            ],
            "socialPost": "整理过很多家庭的保障清单，发现大家最常踩的坑不是买太少，而是买重了、买反了：比如同类报销型医疗险买了两三份，或者孩子保得很全、赚钱的爸妈反而没保障。其实每年花十分钟把家里保单摊开理一遍，比盲目加保有用得多。",
            "audienceAngle": "帮客户省钱避坑的「社交货币」内容，自然承接保单整理咨询。",
            "evidenceNote": "基于通用保险保障原理整理，具体赔付以各合同条款为准。",
        },
    },
    {
        "id": "seed-ins-script-young",
        "industry": "保险经纪人",
        "business_role": "solo_advisor",
        "kind": "sales_script",
        "title": "客户说「我还年轻，等以后再买保险」怎么温和沟通",
        "risk_level": "L3",
        "evidence_type": "feedback",
        "source_url": "seed://sales/insurance-too-young",
        "payload": {
            "scenario": "年轻客户觉得身体好、手头开支多，暂时不考虑保险。",
            "sayDirectly": "完全理解，年轻时候手头事多，确实没必要一下子花大钱买很重的方案。我平时跟同龄朋友聊，也不是劝大家马上买，主要是趁现在体检指标干净，先花几分钟搞清楚两件事：一个是预算很低时基础保障怎么配不吃亏，另一个是哪些其实当下根本不用买。",
            "whyExplain": "先认同对方、主动说「哪些现在不用买」，瞬间卸下推销戒心，把角色从推销员变成专业顾问。",
            "followUp": "您目前单位医保和补充医疗都有吗？如果不介意，我可以先发您一份一页纸的「25–35岁保障自查清单」，您有空自己对照看就行。",
            "caution": "严禁制造健康恐慌或承诺特定产品收益/理赔；涉及具体方案须结合客户真实财务状况、健康告知及正式条款。",
        },
    },
    {
        "id": "seed-ins-playbook-checkup",
        "industry": "保险经纪人",
        "business_role": "solo_advisor",
        "kind": "playbook",
        "title": "朋友圈轻量服务：10 分钟「家庭保单整理清单」（不推销只理清）",
        "risk_level": "L3",
        "evidence_type": "public_source",
        "source_url": "seed://playbook/insurance-policy-check",
        "payload": {
            "highlight": "以「帮你查有没有买重、有没有漏保」切入，用服务建立长期专业信任。",
            "steps": [
                "发一条简洁的科普图文，说明可以帮微信好友免费整理家庭现有保单结构（仅梳理保障范围与缴费时间，不强制推荐新产品）。",
                "整理时使用统一表格列出：被保人、险种、保额、免赔/等待期、续保日期与明显重复项。",
                "如发现确实不需要加保，坦诚告知对方「现有配置已够用」，反而最容易带来转介绍。",
            ],
            "costEstimate": "纯个人专业时间投入，无物料硬成本；可按每周开放 3–5 个名额控制精力。",
            "safetyAndCompliance": "严格保护客户个人与保单隐私，脱敏保存且绝不外泄；严禁诱导非正常退保或误导性对比。",
            "optionalMaterials": ["朋友圈服务说明文案", "15 秒专业科普口播视频", "保单自查科普卡片图"],
        },
    },
]


def seed_assets(c):
    ts = now()
    for item in SEED_ASSETS:
        c.execute(
            """INSERT OR IGNORE INTO knowledge_asset(
                id, tenant, industry, business_role, kind, title, payload,
                evidence_type, source_url, risk_level, region, review_status, version, expires_at, updated
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                item["id"],
                "",
                item["industry"],
                item["business_role"],
                item["kind"],
                item["title"],
                dump(item["payload"]),
                item["evidence_type"],
                item["source_url"],
                item["risk_level"],
                "",
                "approved",
                1,
                None,
                ts,
            ),
        )


def detect_risk_level(industry="", text=""):
    combined = f"{industry or ''} {text or ''}"
    if L3_PATTERN.search(combined):
        return "L3"
    if L2_PATTERN.search(combined):
        return "L2"
    return "L1"


def is_insurance_context(industry="", text=""):
    return bool(re.search(r"保险|重疾|寿险|医疗险|意外险|年金|理赔|保单|投保|核保|经纪人", f"{industry} {text}"))


def is_medical_context(industry="", text=""):
    return bool(re.search(r"诊所|医院|门诊|处方|开药|中药治疗|医疗|按摩|推拿|针灸|艾灸|正骨|理疗|养生", f"{industry} {text}"))


def sanitize_efficacy(text):
    if not isinstance(text, str) or not text:
        return text
    return BANNED_EFFICACY.sub("日常舒缓与辅助改善（具体因人而异）", text)


def apply_compliance(card, risk_level, industry="", query="", mode=""):
    """Enforce L1/L2/L3 guardrails on every consult card or plan output."""
    card = dict(card)
    card["riskLevel"] = risk_level
    ins = is_insurance_context(industry, query)
    med = is_medical_context(industry, query)

    if risk_level in ("L2", "L3"):
        for k in ("title", "headline", "sayDirectly", "whyExplain", "followUp", "socialPost", "highlight"):
            if isinstance(card.get(k), str):
                card[k] = sanitize_efficacy(card[k])
        if isinstance(card.get("keyPoints"), list):
            card["keyPoints"] = [sanitize_efficacy(p) for p in card["keyPoints"]]
        if isinstance(card.get("steps"), list):
            card["steps"] = [sanitize_efficacy(s) for s in card["steps"]]

    if risk_level == "L3":
        if ins:
            if card.get("isFictionalCase") or card.get("kind") == "fictional_case" or "案例" in query or "情景" in query:
                card["isFictionalCase"] = True
                if card.get("title") and "虚构情景" not in card["title"]:
                    card["title"] = "【虚构情景示例】" + card["title"]
                if card.get("headline") and "虚构情景" not in card["headline"]:
                    card["headline"] = "【虚构情景示例】" + card["headline"]
                if card.get("socialPost") and "虚构情景" not in card["socialPost"]:
                    card["socialPost"] = "【虚构情景示例】" + card["socialPost"]
            notice = "以上内容为通用科普与虚构情景示例，不构成针对个人的投保建议、收益或理赔承诺，具体以正式合同条款与核保结果为准。"
        else:
            notice = "以上内容仅作健康与专业常识参考，不代替执业医师面诊、诊疗方案或专业机构正式意见。"
        card["complianceNotice"] = notice
        if mode == "sales_coach":
            existing = card.get("caution") or ""
            if notice not in existing:
                card["caution"] = f"{existing} {notice}".strip()
    elif risk_level == "L2" or med:
        notice = "仅作日常舒缓与护理常识参考，严禁承诺医疗疗效或代替正规就医评估。"
        card["complianceNotice"] = notice
        if mode == "sales_coach":
            existing = card.get("caution") or ""
            if "医疗疗效" not in existing:
                card["caution"] = f"{existing} {notice}".strip()
    else:
        card.setdefault("complianceNotice", "可结合本店真实商品、价格与服务细节微调，不编造未确认的优惠。")

    return card


def consult_limits():
    free = max(1, int(os.getenv("TRUPIC_CONSULT_FREE_DAILY", "20")))
    paid = max(free, int(os.getenv("TRUPIC_CONSULT_PAID_DAILY", "200")))
    return free, paid


def consult_quota(c, tenant):
    free_limit, paid_limit = consult_limits()
    sub = commerce.subscription(c, tenant)
    tier = "paid" if sub else "free"
    limit = paid_limit if sub else free_limit
    period = dt.date.today().isoformat()
    row = c.execute(
        "SELECT used_count FROM consult_usage WHERE tenant=? AND period_key=?",
        (tenant, period),
    ).fetchone()
    used = row["used_count"] if row else 0
    return {
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
        "period": period,
        "tier": tier,
    }


def consume_consult(c, tenant):
    q = consult_quota(c, tenant)
    if q["used"] >= q["limit"]:
        abort(
            429,
            description="今日经营咨询与快答额度已用完，明天自动恢复；开通套餐可享更高每日额度，或直接进入制作任务。",
        )
    ts = now()
    c.execute(
        """INSERT INTO consult_usage(tenant, period_key, used_count, quota_limit, updated)
           VALUES(?,?,1,?,?)
           ON CONFLICT(tenant, period_key) DO UPDATE
           SET used_count=used_count+1, quota_limit=excluded.quota_limit, updated=excluded.updated""",
        (tenant, q["period"], q["limit"], ts),
    )
    return {
        **q,
        "used": q["used"] + 1,
        "remaining": max(0, q["limit"] - (q["used"] + 1)),
    }


def normalize_industry_key(industry):
    text = (industry or "").strip()
    if not text:
        return ""
    if re.search(r"茶|普洱|茶馆|茶室|茶行", text):
        return "茶叶 / 普洱"
    if re.search(r"按摩|推拿|针灸|艾灸|养生|理疗|足疗|美容|美业|护肤", text):
        return "按摩 / 针灸 / 养生"
    if re.search(r"火锅|餐饮|饭店|餐馆|烧烤|串串|奶茶|咖啡|小吃|面馆|烘焙|甜品", text):
        return "火锅 / 餐饮"
    if re.search(r"保险|经纪人|保单|理财顾问", text):
        return "保险经纪人"
    return text


def infer_role(profile):
    role = (profile or {}).get("businessRole") or ""
    if role in ROLE_IDS:
        return role
    if is_insurance_context((profile or {}).get("industry", ""), (profile or {}).get("product", "")):
        return "solo_advisor"
    return "store_owner"


def _row_to_asset(row):
    return {
        "id": row["id"],
        "tenant": row["tenant"],
        "industry": row["industry"],
        "businessRole": row["business_role"],
        "kind": row["kind"],
        "title": row["title"],
        "payload": json.loads(row["payload"]),
        "evidenceType": row["evidence_type"],
        "sourceUrl": row["source_url"],
        "riskLevel": row["risk_level"],
        "region": row["region"],
        "reviewStatus": row["review_status"],
        "version": row["version"],
        "expiresAt": row["expires_at"],
        "updated": row["updated"],
    }


def query_assets(c, tenant, industry="", role="", kinds=None):
    canonical = normalize_industry_key(industry)
    rows = c.execute(
        """SELECT * FROM knowledge_asset
           WHERE review_status='approved'
             AND (tenant='' OR tenant=?)
             AND (expires_at IS NULL OR expires_at='' OR expires_at>=?)
           ORDER BY (tenant=?) DESC, version DESC, updated DESC""",
        (tenant, dt.date.today().isoformat(), tenant),
    ).fetchall()
    matched = []
    for r in rows:
        if kinds and r["kind"] not in kinds:
            continue
        if role and r["business_role"] not in ("all", role):
            # solo_advisor should not inherit storefront-only playbooks
            if role == "solo_advisor" and r["business_role"] == "store_owner":
                continue
        if canonical and r["industry"] == canonical:
            matched.append(_row_to_asset(r))
        elif industry and (industry in r["industry"] or r["industry"] in industry):
            matched.append(_row_to_asset(r))
    return matched


def _implicit_kind_weights(c, tenant):
    """Derive soft preference signals from recent consults & delivered works without forced ratings."""
    weights = {"science": 0, "fictional_case": 0, "sales_script": 0, "playbook": 0}
    rows = c.execute(
        """SELECT m.content FROM agent_message m
           JOIN conversation cv ON cv.id=m.conversation
           WHERE cv.tenant=? AND m.kind='consult'
           ORDER BY m.seq DESC LIMIT 20""",
        (tenant,),
    ).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except ValueError:
            continue
        card = data.get("card") or {}
        mode = data.get("mode") or card.get("mode")
        if mode == "sales_coach":
            weights["sales_script"] += 2
        elif mode == "knowledge":
            weights["science"] += 2
            weights["fictional_case"] += 1
        elif mode == "playbook":
            weights["playbook"] += 2
    work_count = c.execute(
        "SELECT COUNT(*) FROM work WHERE tenant=?", (tenant,)
    ).fetchone()[0]
    if work_count:
        weights["science"] += 1
    return weights


def _cold_start_recommendations(industry, role, product):
    named = subject_phrase(industry, product, role)
    subject = named or ("我的专业服务" if role == "solo_advisor" else "我们家的东西")
    risk = detect_risk_level(industry, subject)
    key = industry or ("advisor" if role == "solo_advisor" else "store")
    if role == "solo_advisor":
        return [
            {
                "id": f"cold-sci-{key}",
                "tag": "专业科普",
                "mode": "knowledge",
                "kind": "science",
                "title": f"客户选{named}最容易踩的 3 个误区" if named else "客户最容易踩的 3 个误区，一条讲清",
                "summary": "从客户真实顾虑切入，自然建立专业信任，不做硬广告",
                "preview": "从客户最常问的疑问讲起，发出去不像广告，反而有人主动来问。",
                "query": f"围绕「{subject}」写一条抓住客户真实疑问的科普内容",
                "riskLevel": risk,
            },
            {
                "id": f"cold-sales-{key}",
                "tag": "销售救急",
                "mode": "sales_coach",
                "kind": "sales_script",
                "title": "客户说「我再考虑看看」，怎么温和跟进",
                "summary": "直接可说的一句话 + 专业解释 + 顺势追问",
                "preview": "给你一句能直接发过去的话，不催单、不尴尬，还能把话题接下去。",
                "query": f"客户咨询{subject}时说再考虑看看，怎么温和自然地回应",
                "riskLevel": risk,
            },
            {
                "id": f"cold-case-{key}",
                "tag": "情景案例",
                "mode": "knowledge",
                "kind": "fictional_case",
                "title": f"【虚构情景示例】不同预算的人，怎么合理选{named or '适合自己的方案'}",
                "summary": "用明确标注的虚构情景讲清适用边界，方便朋友圈分享",
                "preview": "用一个标明「虚构」的小故事讲清楚什么情况适合、什么情况不适合。",
                "query": f"用明确标注的虚构情景案例解释为什么需要提前了解{subject}，以及什么情况不适合",
                "riskLevel": risk,
            },
        ]
    return [
        {
            "id": f"cold-sci-{key}",
            "tag": "教顾客懂行",
            "mode": "knowledge",
            "kind": "science",
            "title": f"行家教你挑{named}：一眼能看懂的 3 个细节" if named else "行家教你挑好货：一眼能看懂的 3 个细节",
            "summary": "抓终端消费者真实痛点，发朋友圈有人看、愿意问",
            "preview": "教顾客怎么挑、怎么看门道，发出去显得专业，顾客也愿意来问。",
            "query": f"围绕「{subject}」写一条顾客最关心的挑选避坑科普",
            "riskLevel": risk,
        },
        {
            "id": f"cold-sales-{key}",
            "tag": "销售救急",
            "mode": "sales_coach",
            "kind": "sales_script",
            "title": "顾客嫌贵，现场怎么自然接话",
            "summary": "不硬杠、不降价，3 秒拿到直接能开口的对客话术",
            "preview": "不降价、不硬顶，给你一句当场就能说出口的话。",
            "query": f"顾客觉得我们{subject}有点贵，现场怎么自然回应",
            "riskLevel": risk,
        },
        {
            "id": f"cold-play-{key}",
            "tag": "门店玩法",
            "mode": "playbook",
            "kind": "playbook",
            "title": "最近客人少？花小钱的老带新小活动",
            "summary": "先看玩法与成本估算，确认规则后再按需选物料",
            "preview": "3 步就能办起来的小活动，附大概要花多少钱。",
            "query": f"最近店里客人少，围绕{subject}推荐一个低成本、好执行的门店引流小玩法",
            "riskLevel": risk,
        },
    ]


def build_recommendations(c, services, tenant, profile, offset=0, limit=3):
    industry = (profile or {}).get("industry") or ""
    product = (profile or {}).get("product") or ""
    role = infer_role(profile)
    assets = query_assets(c, tenant, industry=industry, role=role)
    weights = _implicit_kind_weights(c, tenant)

    tag_map = {
        "science": "行业科普",
        "pain_point": "顾客痛点",
        "fictional_case": "情景案例",
        "sales_script": "客户怎么说",
        "playbook": "门店玩法" if role != "solo_advisor" else "获客服务",
    }
    mode_map = {
        "science": "knowledge",
        "pain_point": "knowledge",
        "fictional_case": "knowledge",
        "sales_script": "sales_coach",
        "playbook": "playbook",
    }

    pool = []
    if assets:
        for a in assets:
            payload = a["payload"]
            summary = (
                payload.get("painPoint")
                or payload.get("scenario")
                or payload.get("highlight")
                or payload.get("audienceAngle")
                or "点击直接查看可直接使用的内容"
            )
            direct_text = payload.get("socialPost") or payload.get("sayDirectly") or ""
            steps = payload.get("steps") or []
            preview = (
                direct_text
                or payload.get("highlight")
                or (steps[0] if steps else "")
                or summary
            )
            pool.append(
                {
                    "id": a["id"],
                    "assetId": a["id"],
                    "tag": tag_map.get(a["kind"], "今日推荐"),
                    "mode": mode_map.get(a["kind"], "knowledge"),
                    "kind": a["kind"],
                    "title": a["title"],
                    "summary": summary[:64],
                    "preview": preview[:110],
                    "copyText": direct_text,
                    "query": a["title"],
                    "riskLevel": a["riskLevel"],
                }
            )
    else:
        pool.extend(_cold_start_recommendations(industry, role, product))

    # Optionally mix in 1 verified real local event from existing weekly topics (when not solo_advisor storefront clash)
    try:
        weekly = services["weekly"](c, tenant, profile, services["history"](c, tenant))
        for item in weekly[:1]:
            if item.get("eventId"):
                basis = item.get("basis") or "结合本地近期节点做自然互动"
                pool.append(
                    {
                        "id": "event-" + item["id"],
                        "topicId": item["id"],
                        "tag": "近期节点",
                        "mode": "knowledge",
                        "kind": "event",
                        "title": item["title"],
                        "summary": basis,
                        "preview": basis[:110],
                        "copyText": "",
                        "query": item.get("brief") or item["title"],
                        "riskLevel": detect_risk_level(industry, item["title"]),
                    }
                )
    except Exception:
        pass

    # Balance preferred kind + exploration diversity (never lock into one single kind)
    pool.sort(key=lambda x: (-weights.get(x["kind"], 0), x["id"]))
    if len(pool) > 1 and offset:
        shift = offset % len(pool)
        pool = pool[shift:] + pool[:shift]

    selected = []
    seen_modes = set()
    # First pick at most 2 from highest-ranked items, then ensure at least 1 different mode for diversity
    for item in pool:
        if len(selected) >= limit - 1:
            break
        selected.append(item)
        seen_modes.add(item["mode"])
    for item in pool:
        if item in selected:
            continue
        if len(selected) < limit and (item["mode"] not in seen_modes or len(seen_modes) >= 2):
            selected.append(item)
            seen_modes.add(item["mode"])
    for item in pool:
        if len(selected) >= limit:
            break
        if item not in selected:
            selected.append(item)

    return selected[:limit]


def _pick_best_asset(assets, query, mode):
    if not assets:
        return None
    mode_kinds = {
        "sales_coach": {"sales_script"},
        "knowledge": {"science", "pain_point", "fictional_case"},
        "playbook": {"playbook"},
    }.get(mode, set())
    filtered = [a for a in assets if a["kind"] in mode_kinds]
    if not filtered:
        return None
    q = (query or "").strip()
    scored = []
    for a in filtered:
        score = 4
        if q:
            if a["title"] in q or q in a["title"]:
                score += 10
            tokens = [t for t in re.split(r"[\s，。？！、；：“”「」【】（）()]+", q) if len(t) >= 2]
            haystack = a["title"] + " " + json.dumps(a["payload"], ensure_ascii=False)
            for tok in tokens:
                if tok in haystack:
                    score += 2
        scored.append((score, a))
    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best = scored[0]
    return best if best_score >= 4 else None


def build_campaign_staff_script(title, discount_cap, time_window, participation_limit, safety_note, profile):
    industry = (profile or {}).get("industry") or ""
    role = infer_role(profile)
    risk = detect_risk_level(industry, title)
    say = (
        f"您好！咱们店里正在做「{title}」小活动，{time_window}进店都能参加，"
        f"{participation_limit}，达标可享{discount_cap}，要不要一起试试手气？"
    )
    why = "先用轻松的语气把活动亮点和真实边界一次讲清，不让顾客误解规则，也不用硬推销。"
    follow = "如果您穿着高跟鞋、刚喝过酒或者不太方便参与，咱们也可以让同桌朋友代为挑战，安全第一！"
    caution = f"【执行红线】严格按已确认规则执行：{discount_cap}（{time_window}，{participation_limit}），不得口头追加未确认优惠。"
    if safety_note:
        caution += f" {safety_note}"
    card = {
        "mode": "sales_coach",
        "source": "campaign_confirmed",
        "businessRole": role,
        "title": f"「{title}」员工现场引导话术",
        "sayDirectly": say,
        "whyExplain": why,
        "followUp": follow,
        "caution": caution,
        "evidenceNote": "基于商家已确认的活动规则自动生成，可直接用于员工接待与安全提醒。",
        "convertActions": _convert_actions_for("sales_coach", role),
    }
    return apply_compliance(card, risk, industry=industry, query=title, mode="sales_coach")


def _try_model_consult(mode, query, profile, role, risk_level, recalled, seed_asset):
    """Use configured external/local text model if explicitly connected; otherwise raise to fallback."""
    cfg = model.route("text")
    if not (cfg.get("url") and cfg.get("model")):
        return None
    role_desc = next((r["label"] for r in BUSINESS_ROLES if r["id"] == role), "门店老板")
    rules = {
        "sales_coach": (
            "你是商家一线销售随身助理。只输出 JSON 对象，包含字段："
            "title(12字内标题), sayDirectly(40-90字可直接对顾客说出口的自然口语), "
            "whyExplain(1-2句背后的专业解释), followUp(1句顺势追问顾客的话), caution(1句避坑或合规提醒)。"
            "杜绝AI腔和夸张推销。"
        ),
        "knowledge": (
            "你是行业痛点科普专家。从终端消费者真实疑问出发，只输出 JSON 对象，包含字段："
            "title(18字内标题), headline(20字内吸引点击的主标题), painPoint(1句消费者痛点), "
            "keyPoints(3条通俗实在的要点数组), socialPost(80-140字可直接发朋友圈的自然配文), "
            "audienceAngle(1句传播角度建议), isFictionalCase(布尔值)。"
            "若涉及保险案例必须明确标注【虚构情景示例】，严禁编造真实客户理赔或医疗疗效。"
        ),
        "playbook": (
            "你是接地气的门店与获客玩法顾问。只输出 JSON 对象，包含字段："
            "title(18字内玩法名), highlight(1句亮点), steps(3条可执行步骤数组), "
            "costEstimate(成本估算与假设说明), safetyAndCompliance(安全与规则合规提醒), "
            "optionalMaterials(3-5项可选配套物料名称数组)。不擅自替商家承诺具体折扣。"
        ),
    }[mode]
    rules = rules + "\n" + humanizer.PROMPT_GUIDANCE
    payload = {
        "industry": profile.get("industry", ""),
        "product": profile.get("product", ""),
        "shopName": "" if role == "solo_advisor" else profile.get("name", ""),
        "role": role_desc,
        "riskLevel": risk_level,
        "query": query,
        "recalledMemories": [f"{m['name']}: {m['value']}" for m in (recalled or [])[:5]],
        "reference": seed_asset["payload"] if seed_asset else None,
    }
    try:
        result, engine = model.ask(rules, payload, max_tokens=650)
        if isinstance(result, dict) and (
            result.get("sayDirectly") or result.get("socialPost") or result.get("steps")
        ):
            result["engine"] = engine
            return result
    except Exception:
        return None
    return None


def _synthesize_cold_consult(mode, query, profile, role, risk_level):
    """High-quality deterministic fallback so cold-start/custom industries never fail."""
    industry = (profile or {}).get("industry") or "当前行业"
    product = (profile or {}).get("product") or industry
    clean_q = (query or "").strip()
    is_solo = role == "solo_advisor"
    ins = is_insurance_context(industry, clean_q)

    if mode == "sales_coach":
        if re.search(r"贵|便宜|砍价|打折|太贵|网购|网上", clean_q):
            say = (
                f"您这个担心很正常，买{product}谁都想把钱花在明处。"
                f"咱们这款贵就贵在用料和服务都透明，您先看清楚细节、试满意了再决定，后续有问题随时找我处理，买的就是省心。"
                if not is_solo
                else f"您先别急着比价格，{product}最重要的是先看清适不适合您当下的实际情况。"
                     "我先把核心差异和不需要多花钱的地方帮您标出来，您对照完觉得值再考虑。"
            )
            why = "先接住顾客对价格的合理顾虑，不急于辩解或直接降价，把注意力转到「透明细节 + 售后安心」。"
            follow = (
                f"方便问下您这次选{product}，主要是自己日常用还是送人？我按您的预算顺便帮您挑个更划算的对照看看。"
                if not is_solo
                else "您现在最在意的是哪一块核心需求？我帮您先做个减法，看看哪些项目其实暂时不用配。"
            )
        else:
            say = (
                f"您问到点子上了！很多朋友选{product}时都会关心这个问题。"
                f"简单说，挑的时候重点看实际需求、真实做工和后续服务，适合自己当下情况的才是最划算的。"
            )
            why = f"用平实口语把顾客的问题拆成「需求匹配 + 真实细节」，既显专业又没有压迫感。"
            follow = (
                f"您平时大概多久用一次{product}？告诉我您的习惯，我给您推荐最省心的选法。"
                if not is_solo
                else "您可以说说大概的家庭阶段或顾虑点，我整理一页简单的对比清单发您参考。"
            )
        return {
            "title": (clean_q[:18] or f"{product}对客话术"),
            "sayDirectly": say,
            "whyExplain": why,
            "followUp": follow,
            "caution": "请按本店/本人真实价格与服务承诺沟通，不夸大效果。",
            "evidenceNote": "基于通用销售沟通框架结合当前经营信息生成。",
        }

    if mode == "playbook":
        if is_solo:
            return {
                "title": f"「{product}」10 分钟免费避坑诊断",
                "highlight": "用低门槛专业体检代替硬推销，让老友愿意主动私信咨询。",
                "steps": [
                    f"朋友圈发一条简短科普，开放每周 5 个「{product}10 分钟免费避坑盘点」名额。",
                    "用一页结构化清单帮对方理清现状、易踩雷点和可省钱环节。",
                    "如对方现有方案已够用，坦诚告知无需折腾，积累口碑等自然转介绍。",
                ],
                "costEstimate": "纯专业时间投入，无硬物料成本；按每周名额控制精力。",
                "safetyAndCompliance": "严格保护客户隐私，绝不做夸大承诺或误导性对比。",
                "optionalMaterials": ["朋友圈服务说明配文", "科普问答卡片图", "15 秒专业口播短片"],
                "evidenceNote": "基于个人顾问信任获客通用玩法适配。",
            }
        return {
            "title": f"「{product}」熟客带新体验小活动",
            "highlight": "不靠大额亏本打折，用小额体验或互动把路人和老客聚起来。",
            "steps": [
                f"围绕{product}设计一个 3 分钟低门槛互动（如现场试吃/试饮/免费小检测或趣味打卡）。",
                "先明确规则：限定闲时时段、每人限参与 1 次、设定每日赠品或折扣上限。",
                "顾客参与后引导顺手拍图发圈或加微信领实用小贴士，沉淀回头客。",
            ],
            "costEstimate": "单客体验成本可控制在客单价的 5%–15% 以内（具体按本店实际核定）。",
            "safetyAndCompliance": "活动前先确认场地安全、赠品库存及优惠上限，不得做无上限承诺。",
            "optionalMaterials": ["员工引导话术", "朋友圈预告文案", "手机宣传海报", "门口 X 展架 / 桌牌"],
            "evidenceNote": "基于本地实体门店低成本互动通用玩法适配。",
        }

    # mode == "knowledge"
    is_fictional = ins or ("案例" in clean_q) or ("情景" in clean_q)
    prefix = "【虚构情景示例】" if (is_fictional and (ins or risk_level == "L3")) else ""
    topic_name = clean_q[:24] if clean_q else f"挑{product}最容易踩的 3 个坑"
    return {
        "title": prefix + topic_name,
        "headline": prefix + f"关于「{product}」，普通人最容易忽略的 3 件事",
        "isFictionalCase": bool(prefix),
        "painPoint": f"终端消费者面对「{product}」时最担心信息不透明、花冤枉钱或选错不适合自己的方案。",
        "keyPoints": [
            f"先看真实需求：明确使用场景和预算区间，不盲目追最贵，也不只图最低价。",
            f"看懂核心差异：重点核对「{product}」的材质/服务边界、关键明细与售后保障。",
            "避开常见误区：遇到夸大承诺或模糊报价多问一句细节，选透明靠谱的更省心。",
        ],
        "socialPost": (
            f"{prefix}平时常被朋友问「{clean_q or ('怎么选' + product)}」。"
            f"其实不用把事想复杂，记住三个判断标准：先看合不合自己当下需要、再看核心细节透不透明、最后看售后有没有保障。"
            f"弄懂这三点，选{product}基本不容易踩坑。"
        ),
        "audienceAngle": "从顾客怕踩坑的角度做真诚科普，比直接发广告更容易获得点赞和私信询问。",
        "evidenceNote": (
            "明确标注为虚构情景/通用框架科普，不代表真实个案结果。"
            if prefix
            else "基于当前行业通用消费者决策逻辑生成（知识库冷启动兜底）。"
        ),
    }


def credit_guide(c):
    rates = pricing.current(c)
    return {
        "copy": int(rates.get("copy", 0)),
        "poster": int(rates.get("poster", 4)),
        "video": int(rates.get("video", 12)),
    }


def _cost_tag(cost):
    return "免费" if not cost else f"{cost} 积分"


def _convert_actions_for(mode, role, rates=None):
    r = rates or {"copy": 0, "poster": 4, "video": 12}
    copy_cost = int(r.get("copy", 0))
    poster_cost = int(r.get("poster", 4))
    video_cost = int(r.get("video", 12))
    if mode == "sales_coach":
        return [
            {"kind": "copy", "cost": copy_cost, "label": f"转成朋友圈配文 · {_cost_tag(copy_cost)}"},
            {"kind": "poster", "cost": poster_cost, "label": f"配张科普图 · {_cost_tag(poster_cost)}"},
        ]
    if mode == "playbook":
        return [
            {"kind": "copy", "cost": copy_cost, "label": f"写活动配文 · {_cost_tag(copy_cost)}"},
            {"kind": "poster", "cost": poster_cost, "label": f"做活动海报 · {_cost_tag(poster_cost)}"},
            {"kind": "video", "cost": video_cost, "label": f"拍预热短片 · {_cost_tag(video_cost)}"},
        ]
    actions = [
        {"kind": "poster", "cost": poster_cost, "label": f"配张科普图 · {_cost_tag(poster_cost)}"},
        {"kind": "video", "cost": video_cost, "label": f"拍 15 秒口播 · {_cost_tag(video_cost)}"},
    ]
    if role != "solo_advisor":
        actions.append({"kind": "sales_coach", "cost": 0, "label": "发给员工背 · 免费"})
    else:
        actions.append({"kind": "copy", "cost": copy_cost, "label": f"改写成发圈版 · {_cost_tag(copy_cost)}"})
    return actions


# Fixed Gregorian holidays & approximate solar terms (MM-DD) for 7-day calendar strip.
CALENDAR_NODES = {
    "01-01": ("元旦", "节日问候与新年开门红"),
    "01-05": ("小寒", "天冷保暖关怀与热饮/养生推荐"),
    "01-20": ("大寒", "岁末暖心关怀与年货/礼盒推荐"),
    "02-04": ("立春", "春日焕新与应季新品分享"),
    "02-14": ("情人节", "送礼与双人同行小活动"),
    "02-19": ("雨水", "换季小贴士与贴心科普"),
    "03-05": ("惊蛰", "春季养生/唤醒消费小提醒"),
    "03-08": ("妇女节", "致敬女性顾客的暖心福利"),
    "03-20": ("春分", "踏青与春日应季推荐"),
    "04-04": ("清明", "踏青出游与应季茶饮/轻体验"),
    "04-20": ("谷雨", "春茶上新与应季好物推荐"),
    "05-01": ("劳动节", "小长假到店体验与轻松互动"),
    "05-05": ("立夏", "入夏清爽推荐与换季指南"),
    "05-21": ("小满", "日常小确幸与老客回访"),
    "06-01": ("儿童节", "亲子家庭轻松互动"),
    "06-05": ("芒种", "初夏消暑与提神推荐"),
    "06-21": ("夏至", "夏日纳凉与清凉福利"),
    "07-07": ("小暑", "三伏天贴心提醒与消暑推荐"),
    "07-22": ("大暑", "酷暑清凉体验与到店避暑"),
    "08-07": ("立秋", "入秋第一杯/换季关怀"),
    "08-23": ("处暑", "秋燥贴士与温和调理"),
    "09-07": ("白露", "早晚添衣提醒与秋日好物"),
    "09-10": ("教师节", "感恩送礼与贴心小礼"),
    "09-23": ("秋分", "秋日氛围与应季推荐"),
    "10-01": ("国庆", "假期到店打卡与亲友聚会"),
    "10-08": ("寒露", "深秋暖饮与舒缓体验"),
    "10-23": ("霜降", "天冷进补与热乎好物"),
    "11-07": ("立冬", "立冬暖身与热气腾腾的推荐"),
    "11-11": ("双十一", "老客回馈与实在不套路的小优惠"),
    "11-22": ("小雪", "初冬暖心关怀与热饮/聚餐"),
    "12-07": ("大雪", "寒冬进补与暖心到店体验"),
    "12-21": ("冬至", "冬至团圆与暖身好物"),
    "12-25": ("圣诞", "年末轻松小礼与朋友小聚"),
    "12-31": ("跨年", "年度感谢与新年小约定"),
}
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def build_week_strip(c, tenant, profile, days=7):
    today = dt.date.today()
    industry = (profile or {}).get("industry") or ""
    product = (profile or {}).get("product") or ""
    role = infer_role(profile)
    subject = subject_phrase(industry, product, role) or (
        "我们的服务" if role == "solo_advisor" else "店里的招牌"
    )
    city = (profile or {}).get("city") or ""
    end_date = today + dt.timedelta(days=max(days - 1, 0))
    event_by_day = {}
    try:
        rows = c.execute(
            """SELECT e.title, e.starts, e.ends FROM event e
               LEFT JOIN event_feed f ON f.id=e.feed_id
               WHERE (e.city=? OR (e.is_news AND e.city='全部地区'))
                 AND e.ends>=? AND e.starts<=?
                 AND (e.feed_id IS NULL OR (f.enabled=1 AND datetime(f.checked)>=datetime('now','-48 hours')))
               ORDER BY e.starts""",
            (city, today.isoformat(), end_date.isoformat()),
        ).fetchall()
        for r in rows:
            for offset in range(days):
                d = (today + dt.timedelta(days=offset)).isoformat()
                if r["starts"] <= d <= r["ends"] and d not in event_by_day:
                    event_by_day[d] = r["title"]
    except Exception:
        pass

    strip = []
    for i in range(days):
        d = today + dt.timedelta(days=i)
        iso = d.isoformat()
        mmdd = d.strftime("%m-%d")
        weekday = WEEKDAY_CN[d.weekday()]
        day_label = "今天" if i == 0 else ("明天" if i == 1 else weekday)
        node = CALENDAR_NODES.get(mmdd)
        local_evt = event_by_day.get(iso)
        if local_evt:
            badge = local_evt[:6]
            hint = f"本地热点：{local_evt}"
            query = f"结合{mmdd}「{local_evt}」，围绕{subject}写一条自然不硬推的朋友圈内容"
            mode = "knowledge"
        elif node:
            badge = node[0]
            hint = f"{node[0]} · {node[1]}"
            query = f"结合{node[0]}节气/节点（{node[1]}），围绕{subject}写一条应景又实用的朋友圈科普或问候"
            mode = "knowledge"
        elif d.weekday() in (5, 6):
            badge = "周末"
            hint = "周末人气旺，适合轻松互动"
            query = (
                f"周末适合围绕{subject}发什么轻松有趣的朋友圈内容"
                if role == "solo_advisor"
                else f"周末客人多，围绕{subject}推荐一个低成本门店小互动"
            )
            mode = "knowledge" if role == "solo_advisor" else "playbook"
        else:
            badge = ""
            hint = "日常信任积累"
            query = f"给{day_label}（{mmdd}）推荐一条围绕{subject}的自然朋友圈内容，不生硬"
            mode = "knowledge"
        strip.append(
            {
                "date": iso,
                "shortDate": f"{d.month}/{d.day}",
                "dayLabel": day_label,
                "weekday": weekday,
                "isToday": i == 0,
                "badge": badge,
                "hint": hint,
                "mode": mode,
                "query": query,
            }
        )
    return strip


PHOTO_INDUSTRY_HINTS = [
    (r"茶|普洱|绿茶|红茶|铁观音|乌龙|tea|puer", "茶叶 / 普洱", "store_owner"),
    (r"按摩|推拿|针灸|艾灸|养生|足疗|spa|massage", "按摩 / 针灸 / 养生", "store_owner"),
    (r"火锅|串串|烧烤|餐|菜|面|咖啡|奶茶|蛋糕|烘焙|hotpot|food|coffee", "火锅 / 餐饮", "store_owner"),
    (r"保险|保单|重疾|理赔|insurance", "保险经纪人", "solo_advisor"),
    (r"美发|美容|美甲|护肤|理发|hair|beauty|nail", "美容美发", "store_owner"),
    (r"水果|鲜花|花店|蛋糕|服装|鞋|fruit|flower|clothes", "零售 / 门店", "store_owner"),
]


def recognize_photo(image_path, filename=""):
    """Identify merchant industry & featured product from a photo using vision model if connected,
    with safe filename heuristic fallback and graceful unrecognized result."""
    try:
        cfg = model.route("vision")
    except Exception:
        cfg = None

    if cfg and cfg.get("url") and cfg.get("model") and os.path.exists(image_path):
        try:
            from PIL import Image

            with Image.open(image_path) as im:
                im = im.convert("RGB")
                im.thumbnail((512, 512))
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=82)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            messages = [
                {
                    "role": "system",
                    "content": (
                        "你是商家经营助理。观察商品或门店照片，识别商家所属行业和画面中的主打商品/服务。"
                        "严格输出 JSON：{\"industry\":\"简洁中文行业名(如茶叶 / 普洱、火锅 / 餐饮、按摩 / 针灸 / 养生、美容美发、水果店等)\","
                        "\"product\":\"画面里最显眼的商品或服务(10字以内，看不清留空)\","
                        "\"businessRole\":\"store_owner 或 solo_advisor\","
                        "\"summary\":\"一句大白话描述看到了什么(20字内)\"}。不要输出多余文字。"
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "请识别这张照片对应的行业和商品。"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                },
            ]
            raw = model.routed_chat(cfg, messages, 240, "vision")
            parsed = model.response_object(raw)
            ind = (parsed.get("industry") or "").strip()
            if ind:
                canonical = normalize_industry_key(ind)
                role = parsed.get("businessRole")
                if role not in ROLE_IDS:
                    role = "solo_advisor" if canonical == "保险经纪人" else "store_owner"
                return {
                    "recognized": True,
                    "source": "vision",
                    "industry": canonical,
                    "product": (parsed.get("product") or "").strip()[:40],
                    "businessRole": role,
                    "summary": (parsed.get("summary") or f"识别为「{canonical}」").strip()[:60],
                }
        except Exception:
            pass

    # Deterministic keyword fallback from filename (helpful in local/offline tests)
    name = (filename or "").strip()
    for pat, ind, role in PHOTO_INDUSTRY_HINTS:
        if re.search(pat, name, re.I):
            stem = re.sub(r"\.[a-zA-Z0-9]{2,5}$", "", name)
            clean_prod = re.sub(r"^[0-9a-f_-]{6,}$", "", stem).strip()
            return {
                "recognized": True,
                "source": "hint",
                "industry": ind,
                "product": clean_prod[:20] if clean_prod and not re.fullmatch(r"[A-Za-z0-9_-]+", clean_prod) else "",
                "businessRole": role,
                "summary": f"根据图片猜你在做「{ind}」",
            }
    return {
        "recognized": False,
        "source": "none",
        "industry": "",
        "product": "",
        "businessRole": "store_owner",
        "summary": "暂未看清具体行业，直接在上面点选就可以",
    }


def run_consult(c, tenant, profile, mode, query, asset_id=None, recalled=None):
    if mode not in ("sales_coach", "knowledge", "playbook"):
        raise ValueError("不支持的咨询模式。")
    role = infer_role(profile)
    industry = (profile or {}).get("industry") or ""
    risk = detect_risk_level(industry, query)

    chosen_asset = None
    if asset_id:
        row = c.execute(
            "SELECT * FROM knowledge_asset WHERE id=? AND review_status='approved' AND (tenant='' OR tenant=?)",
            (asset_id, tenant),
        ).fetchone()
        if row:
            chosen_asset = _row_to_asset(row)
    if not chosen_asset:
        candidates = query_assets(c, tenant, industry=industry, role=role)
        chosen_asset = _pick_best_asset(candidates, query, mode)

    if chosen_asset and chosen_asset["riskLevel"] == "L3":
        risk = "L3"
    elif chosen_asset and chosen_asset["riskLevel"] == "L2" and risk == "L1":
        risk = "L2"

    # Try connected text model first; fall back cleanly to matched seed asset or cold-start synthesizer
    card = _try_model_consult(mode, query, profile, role, risk, recalled, chosen_asset)
    source = "model"
    if not card:
        if chosen_asset:
            card = {
                "title": chosen_asset["title"],
                "kind": chosen_asset["kind"],
                "assetId": chosen_asset["id"],
                "evidenceType": chosen_asset["evidenceType"],
                "sourceUrl": chosen_asset["sourceUrl"],
                **chosen_asset["payload"],
            }
            source = "knowledge_asset"
        else:
            card = _synthesize_cold_consult(mode, query, profile, role, risk)
            source = "cold_start"

    card["mode"] = mode
    card["source"] = source
    card["query"] = (query or card.get("title") or "").strip()
    card["businessRole"] = role
    card = apply_compliance(card, risk, industry=industry, query=query, mode=mode)
    card = humanizer.humanize_card(card)
    card["convertActions"] = _convert_actions_for(mode, role, credit_guide(c))
    if mode == "playbook":
        card["campaignId"] = ident()
        is_jump = "跳远" in (card.get("title", "") + " " + query)
        card["requiresSafetyCheck"] = role != "solo_advisor"
        card["ruleDefaults"] = {
            "discountCap": "例如：最高 7.8 折（仅限菜品，锅底酒水不参与）" if is_jump else "例如：每日限量 20 份 / 最高立减 20 元",
            "timeWindow": "例如：周一至周四全天 / 每日 14:00–21:00",
            "participationLimit": "例如：每桌限参与 1 次，不可与其他优惠同享",
        }
        mats = [
            {"id": "staff_script", "label": "员工话术", "track": "consult"},
            {"id": "social_copy", "label": "朋友圈配文", "track": "copy"},
            {"id": "poster", "label": "活动海报", "track": "poster"},
            {"id": "video", "label": "15秒短片", "track": "video"},
        ]
        if role != "solo_advisor":
            mats.append({"id": "x_stand", "label": "门口 X 展架（600×1600mm）", "track": "material"})
            if is_jump or "地贴" in " ".join(card.get("optionalMaterials") or []):
                mats.append({"id": "floor_sticker", "label": "跳远刻度地贴（600×2500mm）", "track": "material"})
            else:
                mats.append({"id": "table_card", "label": "桌面立牌（A5）", "track": "material"})
        card["selectableMaterials"] = mats
    return card


def build_convert_brief(card, target_kind, profile):
    """Build a crisp production brief from a Fast Consult card for Track B quote/production."""
    title = card.get("headline") or card.get("title") or "日常经营分享"
    parts = [f"主题：{title}"]
    if card.get("isFictionalCase"):
        parts.append("注意：必须保留【虚构情景示例】标注，不冒充真实客户案例。")
    if card.get("painPoint"):
        parts.append(f"顾客痛点：{card['painPoint']}")
    if card.get("keyPoints"):
        parts.append("核心要点：" + "；".join(card["keyPoints"][:3]))
    if card.get("sayDirectly"):
        parts.append(f"对客核心观点：{card['sayDirectly']}")
    if card.get("steps"):
        parts.append("活动步骤：" + "；".join(card["steps"][:3]))
    if card.get("complianceNotice") and card.get("riskLevel") in ("L2", "L3"):
        parts.append(f"合规底线：{card['complianceNotice']}")
    kind_label = {"copy": "朋友圈配文", "poster": "科普宣传海报", "video": "15秒口播短视频"}[target_kind]
    return f"请把下面内容制作成{kind_label}：" + " ".join(parts)


PLAN_ANGLES = [
    ("痛点科普", "knowledge", "poster"),
    ("情景案例", "knowledge", "copy"),
    ("客户高频疑问", "sales_coach", "copy"),
    ("产品/服务细节", "knowledge", "poster"),
    ("专业观点", "knowledge", "video"),
    ("日常工作花絮", "knowledge", "copy"),
]


def _make_plan_item(day_index, start_date, angle_tuple, industry, product, role, risk, seed_pool, variant=0):
    angle_label, consult_mode, suggest_kind = angle_tuple
    target_date = (start_date + dt.timedelta(days=day_index)).isoformat()
    subject = subject_phrase(industry, product, role) or ("专业服务" if role == "solo_advisor" else "我们的招牌")
    ins = is_insurance_context(industry, subject)
    is_fictional = angle_label == "情景案例" and (ins or risk == "L3")

    if seed_pool and variant == 0:
        pick = seed_pool[day_index % len(seed_pool)]
        title = pick["title"]
        brief = pick["payload"].get("painPoint") or pick["payload"].get("scenario") or pick["payload"].get("highlight") or title
        asset_id = pick["id"]
    else:
        asset_id = None
        templates = {
            "痛点科普": [
                f"挑「{subject}」最容易花冤枉钱的 3 个误区",
                f"内行看「{subject}」：普通人 1 分钟学会看门道",
                f"关于「{subject}」，老客最常问的一个真问题",
            ],
            "情景案例": [
                f"{'【虚构情景示例】' if is_fictional else ''}不同需求的人，怎么选适合自己的「{subject}」",
                f"{'【虚构情景示例】' if is_fictional else ''}同样预算，为什么选对「{subject}」体验差这么多",
                f"{'【虚构情景示例】' if is_fictional else ''}帮朋友避坑「{subject}」的一次常见情景拆解",
            ],
            "客户高频疑问": [
                f"顾客总问「{subject}值不值这个价」？把实在话说透",
                f"第一次接触「{subject}」怕踩雷？先看这 2 条建议",
                f"为什么同样叫「{subject}」，差别能这么大？",
            ],
            "产品/服务细节": [
                f"晒一晒「{subject}」平时看不见的用心细节",
                f"「{subject}」怎么用/怎么选更省心？附实用小贴士",
                f"为什么回头客都爱选这款「{subject}」",
            ],
            "专业观点": [
                f"说句大实话：什么情况下其实不建议急着买「{subject}」",
                f"做「{subject}」这么久，最想提醒新手的一件事",
                f"别被花哨宣传绕晕，选「{subject}」抓住这 1 个核心就够了",
            ],
            "日常工作花絮": [
                f"今天帮客户解决「{subject}」问题的一点小记录" if role == "solo_advisor" else f"门店日常：今天准备「{subject}」的真实一幕",
                f"整理了一份「{subject}」自查小清单，需要的朋友可自取",
                f"用心做好每一次「{subject}」服务，分享今天的真实状态",
            ],
        }
        options = templates.get(angle_label, [f"围绕「{subject}」的日常分享"])
        title = options[(day_index + variant) % len(options)]
        brief = f"围绕「{subject}」从「{angle_label}」角度切入，自然分享真实价值，不做硬广告。"

    if is_fictional and "虚构情景" not in title:
        title = "【虚构情景示例】" + title

    return {
        "day": day_index + 1,
        "date": target_date,
        "angle": angle_label,
        "title": title,
        "brief": brief,
        "suggestedKind": suggest_kind,
        "consultMode": consult_mode,
        "assetId": asset_id,
        "isFictionalCase": is_fictional,
        "riskLevel": risk,
        "status": "planned",
        "taskId": None,
        "variant": variant,
    }


def create_content_plan(c, tenant, profile, days=7, focus=""):
    if days not in (3, 7, 30):
        raise ValueError("内容计划周期仅支持 3 天、7 天或 30 天。")
    industry = (profile or {}).get("industry") or ""
    product = (profile or {}).get("product") or focus or ""
    role = infer_role(profile)
    risk = detect_risk_level(industry, f"{product} {focus}")
    seeds = query_assets(c, tenant, industry=industry, role=role)
    start = dt.date.today()

    items = []
    for i in range(days):
        angle = PLAN_ANGLES[i % len(PLAN_ANGLES)]
        # Match seed pool only for first few days when available and role-safe
        seed_subset = [s for s in seeds if (s["kind"] == "fictional_case") == (angle[0] == "情景案例")] if i < len(seeds) else []
        items.append(
            _make_plan_item(
                i,
                start,
                angle,
                industry,
                product,
                role,
                risk,
                seed_subset if i < len(seeds) else [],
                variant=i // len(PLAN_ANGLES),
            )
        )

    pid = ident()
    ts = now()
    subject = product or industry or ("个人顾问" if role == "solo_advisor" else "日常经营")
    title = f"{subject} · {days} 天轻量内容计划"
    c.execute(
        "INSERT INTO content_plan(id, tenant, title, days, items, created, updated) VALUES(?,?,?,?,?,?,?)",
        (pid, tenant, title, days, dump(items), ts, ts),
    )
    return {
        "id": pid,
        "title": title,
        "days": days,
        "items": items,
        "created": ts,
        "updated": ts,
        "note": "仅生成选题计划，不扣制作积分；点选具体条目并确认报价后才开始制作。",
    }


def list_content_plans(c, tenant, limit=10):
    rows = c.execute(
        "SELECT * FROM content_plan WHERE tenant=? ORDER BY created DESC, rowid DESC LIMIT ?",
        (tenant, limit),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "days": r["days"],
            "items": json.loads(r["items"]),
            "created": r["created"],
            "updated": r["updated"],
        }
        for r in rows
    ]


def replace_plan_item(c, tenant, pid, index, profile):
    row = c.execute(
        "SELECT * FROM content_plan WHERE id=? AND tenant=?", (pid, tenant)
    ).fetchone()
    if not row:
        abort(404, description="找不到这份内容计划。")
    items = json.loads(row["items"])
    if not isinstance(index, int) or not 0 <= index < len(items):
        raise ValueError("选题序号无效。")
    old = items[index]
    industry = (profile or {}).get("industry") or ""
    product = (profile or {}).get("product") or ""
    role = infer_role(profile)
    risk = detect_risk_level(industry, product)
    angle_idx = (index + old.get("variant", 0) + 1) % len(PLAN_ANGLES)
    start = dt.date.fromisoformat(old["date"]) - dt.timedelta(days=index)
    updated_item = _make_plan_item(
        index,
        start,
        PLAN_ANGLES[angle_idx],
        industry,
        product,
        role,
        risk,
        [],
        variant=old.get("variant", 0) + 1,
    )
    items[index] = updated_item
    ts = now()
    c.execute(
        "UPDATE content_plan SET items=?, updated=? WHERE id=? AND tenant=?",
        (dump(items), ts, pid, tenant),
    )
    return {
        "id": row["id"],
        "title": row["title"],
        "days": row["days"],
        "items": items,
        "created": row["created"],
        "updated": ts,
    }


def skip_plan_item(c, tenant, pid, index):
    row = c.execute(
        "SELECT * FROM content_plan WHERE id=? AND tenant=?", (pid, tenant)
    ).fetchone()
    if not row:
        abort(404, description="找不到这份内容计划。")
    items = json.loads(row["items"])
    if not isinstance(index, int) or not 0 <= index < len(items):
        raise ValueError("选题序号无效。")
    items[index]["status"] = "skipped"
    ts = now()
    c.execute(
        "UPDATE content_plan SET items=?, updated=? WHERE id=? AND tenant=?",
        (dump(items), ts, pid, tenant),
    )
    return {
        "id": row["id"],
        "title": row["title"],
        "days": row["days"],
        "items": items,
        "created": row["created"],
        "updated": ts,
    }


def mark_plan_item_converted(c, tenant, pid, index, task_id):
    row = c.execute(
        "SELECT * FROM content_plan WHERE id=? AND tenant=?", (pid, tenant)
    ).fetchone()
    if not row:
        return
    items = json.loads(row["items"])
    if 0 <= index < len(items):
        items[index]["status"] = "converted"
        items[index]["taskId"] = task_id
        c.execute(
            "UPDATE content_plan SET items=?, updated=? WHERE id=? AND tenant=?",
            (dump(items), now(), pid, tenant),
        )
