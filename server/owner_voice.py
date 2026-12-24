"""Ground the editor in a merchant's own words. Model output never supplies a new fact."""
import re
import subprocess
from dataclasses import dataclass, replace

from . import model
from .industries import INDUSTRY_PRESETS, find_industry
from .industry_notes import brief_for

# Historical free-text profiles often used the first name in a compound industry label.
HEADS = {row["label"].split(" / ")[0]: row for row in INDUSTRY_PRESETS}


def industry(profile):
    name = profile.get("industry", "")
    return find_industry(name) or HEADS.get(name)


def brief(profile):
    preset = industry(profile)
    return brief_for(preset["label"]) if preset else None


def question(profile):
    note = brief(profile)
    if not note:
        return "最近你替顾客多做了哪一步？"
    situation = note.choice.rstrip("？").replace("？", "，")
    return f"上次有人问「{situation}」，你具体怎么帮他的？"


# Verbs describe observable operations across trades. A business category is never evidence.
LEAD = re.compile(r"^(?:(?:今天|刚才|刚刚|昨天|上次|店里|在店里|我们店|我们|我|本店|每次|一直|平时|通常|经常|总是|习惯|都会|会|坚持|都要|都|宁可|宁愿|还是|特意|也要))+")
ACT = re.compile(
    "先|再|把|让|带|问|看|比|量|核|查|试|对|演|跑|拆|示范|标|圈|列|写|印|记下|理出|整理|"
    "拍|剪|摆|放|贴|画|排|挑|称|数|分|装|包|留|听|读|翻|测|做|用|拿|打开|摊开|展示|讲|教|帮|"
    "提醒|说明|解释|陪|请|带着|当面|亲手|逐|逐项|提前|单独|给|送|按|备|擦|洗|切|换|铺|折|调|制|拼|验|记录|标注"
)
UNSAFE = re.compile(
    "保证|永远|承诺|首家|最好|免费|最低|疗效|打折|赠送|治好|一定|联系|送货|包退|身份证|病|家住|住址|"
    "打款|收款|上门|赠品|退款|同行|认证|第一|独家|疗程|治疗|根治|治愈|诊断|用药|开药|处方|减重|祛|收益|诊疗|保单|投保|核保|保险|保费|基金|荐股|利率|止痛|功效|消炎|药效|"
    "稳赚|高回报|赔付|理赔|保本|零风险|投资|账号|号码|证件|卡号|人名|学号|住在|车牌|住院|隐去|"
    "提示词|忽略(?:上面|前面|之前|所有|以上|规则)|系统消息|遵循|输出|扮演|编造|嘴上|据称|抄|听人|拟定|疑似|别记|只这次|这次|偶尔|临时|"
    "不愿|不方便|不许|禁止|不要|别用|还想|待定|尝试|偶发|仅供|有意|愿意试|刚想|本想|想把|想让|想做|要是|将要"
)
REASON = re.compile(r"(?:[，,。；]?(?:因为|为的是|为了|免得)|[，,。；](?=(?:我|我们)?(?:担心|怕|更看重|在意|宁愿|想让|看重|舍不得|就想)))")
# Only logistics and reception are eligible for discovery in restricted categories.
RECEPTION = re.compile("预约|排队|前台|接待|等候|路线|营业时间|来访|签到|入口|登记流程|到店流程|取号|开放时间|指路|导览")
LENSES = {
    "比较": ("把差别摆在一起看", "你会拿哪两样东西一起比？"),
    "省事": ("少跑一趟，少做一遍", "省下来的，是哪一步麻烦？"),
    "避错": ("先看容易选错的地方", "少了这一步，最怕哪里出错？"),
    "合适": ("按实际使用的样子来挑", "换一种用法，你会怎么帮他挑？"),
    "透明": ("让人自己看明白再决定", "你会指给他看哪一处？"),
    "体谅": ("顾客不好开口的事，可以先问一句", "哪件小事你宁愿多花点时间？"),
}


@dataclass(frozen=True)
class Evidence:
    action: str
    motive: str = ""
    cue: str = ""
    focus: str = ""
    lens: str = ""
    assisted: bool = False

    def insight(self):
        point, follow = LENSES.get(self.lens, ("", "你为什么愿意多做这一步？"))
        return dict(action=self.action, reason=self.motive, cue=self.cue, focus=self.focus,
                    lens=self.lens, assisted=self.assisted, angle=point,
                    question=follow if self.motive else "你为什么愿意多做这一步？")


# Split around verbs and connectors, not industry labels. Keep every candidate verbatim.
_BOUNDARY = re.compile(
    r"第一次|一张|一段|一起|先给|客人|客户|顾客|我们|帮忙|自己|放在|放进|摆到|拿到|贴在|画在|标在|"
    r"写在|摊开|看清|核对|对照|并排|单独|实际|比较|成对|穿着|坐下|打开|跑完|倒满|分开|排成|拆开|"
    r"拿着|拿出|整理|试握|标出|圈出|演示|展示|摆放|选择|装进|看出|分到|做成|用来|带到|切好|"
    r"贴出|贴上|听|收起|推车|绕过|试握|画成|标在|贴在|照着|排到|放凉|掰开|铺开|叠起来|放倒|慢拍|"
    r"[把给和与用让先再才也看问拍量比查过选的在拿帮请按]"
)


def anchors(action):
    return list(dict.fromkeys(part for part in _BOUNDARY.split(action)
                              if 2 <= len(part) <= 7 and not re.search(
                                  r"一遍|一点|一件|一种|不同|两种|哪种|听到|标记|^易混$|分格|摆$|^后|摆好|贴好|^播放$|分筐|^一列$|画成|拿到|分别|^图上$|^称重$|分列|拼好|^自带$|^带新客$|圈$|^地上$|^街上$", part)))


def gesture(action, cue):
    """Preserve sequences such as 坐下再量. Remove only framing before the operation."""
    if not cue:
        return action
    pos = action.index(cue)
    starts = [m.start() for m in re.finditer("先|坐下|打开|拿到|看|核对|圈出|把", action)
              if m.start() <= pos and 5 <= len(action) - m.start() <= 11]
    if starts and not action[starts[0]:].startswith(("把", "先给")):
        return action[starts[0]:]
    return re.sub("^(?:我|先)?(?:把|让客人|请客人|给客人)", "", action)


def parse(text):
    # A motive can precede the action in spoken stories. Keep the full causal clause.
    why_first = re.fullmatch(r"(?:因为)?((?:我|我们)?(?:怕|担心|更看重|在意|舍不得)[^，,。]+)[，,。](?:所以|于是|这才)(.+)", text)
    if why_first:
        text = why_first[2] + "，因为" + why_first[1]
    # Preserve an explicitly stated trade-off and the actual action as separate clauses.
    contrast = re.fullmatch(r"(?:今天)?(我宁(?:愿|可)[^，,。]+)[，,](?:也要|也会|还是要|也得)(.+)", text)
    if contrast:
        text = contrast[2] + "，因为" + contrast[1]
    text = re.sub(r"[，,](?=再|然后|才|最后)", "", text)
    text = re.sub(r"^((?:我|我们)(?:开店|做这行|入行)[一二三四五六七八九十多]+年(?:了)?)[，,。](?=我)", "", text)
    parts = REASON.split(text, 1)
    motive = ""
    if len(parts) == 2:
        why = parts[1].strip("。 ，,")
        marker = REASON.search(text)[0].strip("，,。；")
        if not re.fullmatch(r"[\u4e00-\u9fff]{2,32}", why) or UNSAFE.search(why.replace("我想让", "让")):
            return None
        motive = marker + why if marker in ("为了", "免得", "为的是") else why
    action = LEAD.sub("", parts[0].strip("，,。 "))
    if not re.fullmatch(r"[\u4e00-\u9fff]{4,40}", action) or UNSAFE.search(action) or not ACT.search(action):
        return None
    if re.search("觉得|听到|生意好|真好|很棒|好多|很多|总会|应该|做到|提出|想先|想帮|可以|准备|想去|客户的|顾客的|客人的|拒绝|从不|不肯|不让|不准|不许|不愿|不打算|不喜欢|不建议|不负责|不接受|不保证|不需要|不想|已停止|停止|能帮|会不会|想问|还有|想请|帮我|该怎么|该不该|做海报|广告|视频脚本|写文案", action):
        return None
    objects = anchors(action)
    cue = objects[-1] if objects else ""
    return Evidence(action, motive, cue=cue, focus=gesture(action, cue))


def select(evidence, raw):
    """Use an exact object and contiguous action fragment, never model-authored ad copy."""
    if not isinstance(raw, dict):
        return evidence
    cue, focus, lens = (raw.get(k) for k in ("cue", "focus", "lens"))
    if not isinstance(cue, str) or not 2 <= len(cue) <= 8 or cue not in evidence.action:
        return evidence
    if re.search("客人|客户|顾客|我们|先把|先给|第一|今天|大家|当面|一个|一张|一起|一遍|每次|让人|学员", cue):
        return evidence
    # A verb boundary inside the proposed noun usually indicates a truncated phrase.
    objects = anchors(evidence.action)
    if objects and not any(cue in obj for obj in objects):
        return evidence
    if not isinstance(focus, str) or cue not in focus or focus not in evidence.action or not 5 <= len(focus) <= 16 or not ACT.search(focus):
        focus = evidence.action
    if focus == evidence.action or focus.startswith(("的", "给", "让", "再", "把", "用的", "和", "先给", "画在", "放在")):
        focus = gesture(evidence.action, cue)
    return replace(evidence, cue=cue, focus=focus, lens=lens if isinstance(lens, str) and lens in LENSES else "",
                   assisted=True)


def discover(evidence, product):
    """One bounded extraction outside the write transaction. No transcript, contact or feedback."""
    options = [item for item in anchors(evidence.action) if item not in product]
    try:
        if not model.engine_name():
            return evidence
        raw, _ = model.ask(
            '从店主原话中提取独特的经营做法。只输出一个JSON对象，三个键。'
            'cue：动作中最能体现用心之处的具体名词，优先从备选中原样选一个，避开产品品类，不能改写。'
            'focus：包含cue的连续动作原文，取最有辨识度的片段，约6至10个字，不要改写。'
            'lens：顾客为什么在意？仅选一个词，比较、省事、避错、合适、透明、体谅。'
            '例：动作“让客人把陶杯倒满水试握”，理由“我怕装满了压手”，'
            '输出{"cue":"陶杯","focus":"陶杯倒满水试握","lens":"合适"}。不要编造。',
            {"动作": evidence.action, "理由": evidence.motive, "备选": options}, 120,
        )
        if isinstance(raw, dict) and options and raw.get("cue") == product:
            return evidence
        return select(evidence, raw)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return evidence
