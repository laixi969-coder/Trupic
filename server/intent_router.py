"""Fast-path + optional lightweight decision-model intent router for 搭两把手 Personal Agent.

Design principles (fast/slow separation):
1. Tier 1 (0ms deterministic heuristics): handles colloquial / ASR-transcribed Chinese
   merchant speech that strict prefix regexes miss (e.g., "帮我记一笔…", "客人嫌贵咋回").
2. Tier 2 (optional fast decision model): only invoked when Tier 1 is ambiguous AND
   explicitly enabled (`TRUPIC_DECISION_MODEL=1` or injected `llm_call`), with strict
   allowlist validation and silent fallback so it never blocks a merchant turn.
3. Hard commercial invariant: routing NEVER bypasses quote approval for paid production,
   and fast consult NEVER consumes production credits.
"""

import json
import os
import re
from . import business_actions, business_audit, order_advice, sales_dialogue
from .design import visual_requests
from .knowledge_visuals import requested_format
from .material_formats import MATERIAL_PATTERN

VALID_INTENTS = frozenset(
    {
        "memory_remember",
        "memory_forget",
        "account_help",
        "work_status",
        "out_of_scope",
        "general_qa",
        "fast_consult",
        "content_plan",
        "production",
        "unknown",
    }
)
VALID_CONSULT_MODES = frozenset({"sales_coach", "knowledge", "playbook"})
VALID_ACCOUNT_MODES = frozenset({"billing", "refund", "invoice", "product", "credits", "consult_quota"})
VALID_WORK_MODES = frozenset({"diagnose", "status"})
VALID_OOS_MODES = frozenset({"weather", "finance", "tech", "general"})

# Colloquial ASR-friendly remember / forget phrasings
_REMEMBER_COLLOQUIAL = re.compile(
    r"(?:帮我|给我|麻烦|你)?(?:记一笔|记着点|记一下|记住啊|先记下来|记在心里|备忘一下)[：:\s，,]*(.+)$",
    re.S,
)
_FORGET_COLLOQUIAL = re.compile(
    r"(?:把|将)?(?:之前|以前|原来|刚才)?(?:那个|那条|这条)?(.{1,30}?)(?:删了吧|删掉吧|清掉吧|忘了吧|别记了|不要记了)[。！! ]*$"
)

# Account / billing / invoice / refund / product FAQ (read-only, 0 credits)
_INVOICE_RE = re.compile(r"开发票|开票|发票怎么|能开.*票|普票|专票")
_REFUND_RE = re.compile(r"(?:怎么|如何|能|可以|申请|我要|想)(?:退款|退费|退钱|退积分)|退款(?:规则|流程|政策|吗)|失败.{0,6}退积分")
_CONSULT_QUOTA_RE = re.compile(
    r"^(?:请问|帮我查一下|查一下)?(?:我|我的账号)?(?:今天|今日|每天|每日|现在)?(?:我)?"
    r"(?:(?:还能|还可以|能|可以)(?:免费)?(?:咨询|提问|问)(?:几|多少)次|"
    r"(?:还有|还剩|有|剩下)(?:几|多少)次(?:免费)?咨询|"
    r"(?:我的)?(?:免费)?咨询(?:次数|额度|上限)(?:(?:还剩|还有|剩下|有|是)?(?:几|多少)次?|有限制|不限量)?)"
    r"[呢吗？?。]*$"
)
_BILLING_RE = re.compile(
    r"^(?:我|我的账号)?(?:现在|当前)?(?:还剩|还有|剩下|有)多少(?:可用)?(?:积分|余额|点数)[呢吗？?。]*$|"
    r"(?:积分|余额|点数|额度).{0,10}(?:怎么|如何|在哪|查|看|充|买|扣|算|退|剩|多少|够不够|明细|记录|过期)|"
    r"(?:怎么|如何|在哪)(?:充|买|充值|购买|续费)(?:积分|会员|套餐)?|"
    r"(?:充|充值|购买|续费).{0,4}(?:积分|会员|套餐)(?:怎么|在哪|流程|方式|吗|[？?]?$)|"
    r"(?:你们|这个|软件|平台)?(?:怎么收费|收费标准|怎么计费|多少钱一次|套餐(?:怎么选|价格|多少钱|区别|有哪些))|"
    r"做(?:一张|一条|个)?.{0,6}(?:海报|视频|短片|文案|物料).{0,6}(?:要|需|扣|花)?多少(?:积分|钱)|"
    r"(?:查|看)(?:一下)?(?:我的)?(?:积分|余额|订单|消费记录|积分明细)"
)
# Keep recognizing the former names in follow-ups to existing conversations.
_PRODUCT_NAMES = r"搭两把手|搭把手|响指|trupic"
_PRODUCT_FAQ_RE = re.compile(
    rf"^(?:请问)?(?:你是谁|你叫什么(?:名字)?|你的名字是什么|(?:{_PRODUCT_NAMES})\s*是什么)[呢啊？?。]*$|"
    rf"(?:你们|{_PRODUCT_NAMES}|这个产品|这软件|这工具|这个工具|助理).{{0,14}}(?:和|跟|与|比).{{1,16}}(?:有什么不同|不同|区别|差异|哪个好|不一样|优势)|"
    rf"(?:你们|这个产品|这软件|这工具|{_PRODUCT_NAMES}|营销助理|经营助理).{{0,8}}(?:能做什么|有什么功能|怎么用|支持什么|怎么开始|怎么操作|免费吗|怎么收费)",
    re.I,
)

# Work / task / job diagnostics (read-only, grounded in DB)
_WORK_DIAGNOSE_RE = re.compile(
    r"(?:上次|刚才|刚刚|之前|最近|那条|那张|那个|这条|这张|我的).{0,12}(?:视频|短片|海报|图片|作品|任务|成片|成品).{0,14}"
    r"(?:为什么|为啥|怎么|没声音|没有声音|无声|黑屏|模糊|报错|失败|卡住|没出|没出来|出不来|扣了|退回)|"
    r"(?:为什么|为啥)(?:没声音|没有声音|无声|生成失败|出图失败|没生成|制作失败|扣了积分|被扣积分|一直排队|卡住了)|"
    r"(?:上次|最近|刚刚)(?:失败|报错|没成功).{0,8}(?:原因|怎么回事|退了吗|了吗)?"
)
_WORK_STATUS_RE = re.compile(
    r"(?:上次|最近|当前|我的|刚才|那个|那条|那张).{0,8}(?:任务|作品|海报|视频|短片|制作).{0,8}(?:做到哪|进度|状态|好了没|完成了吗|在哪看)|"
    r"(?:我)?(?:之前|以前|历史)?(?:做过哪些|有哪些)(?:作品|海报|视频)"
)

# Out-of-scope non-marketing queries (explicit honest boundary, never triggers production)
_OOS_WEATHER_RE = re.compile(
    r"(?:今天|明天|后天|周末|现在|这几天).{0,6}(?:天气|温度|几度|下不下雨|冷不冷|热不热)|天气(?:怎么样|怎样|如何|预报)"
)
_OOS_FINANCE_RE = re.compile(
    r"(?:帮我|给我)?(?:算下|算一下|计算|核算|统计).{0,10}(?:利润|净利润|毛利|毛利率|总成本|营收|流水|总账|税|个税|增值税|工资|房租|盈亏)|"
    r"(?:这个月|上个月|本月|今年|上季度).{0,6}(?:利润|赚了多少|亏了多少|纯利|毛利|账单|报税|做账)"
)
_OOS_TECH_RE = re.compile(
    r"(?:帮我|给我)?(?:写|改|调试)(?:一段|一个|份)?(?:代码|程序|python|javascript|java|sql|脚本|简历|论文|作业|诉讼状)",
    re.I,
)
_OOS_GENERAL_RE = re.compile(
    r"(?:查一下|推荐|预测|分析).{0,8}(?:股票|基金|彩票|航班|火车票|股价|汇率|星座|运势)|"
    r"(?:头痛|发烧|咳嗽|失眠).{0,6}(?:吃什么药|怎么治|开药方)"
)
_WEATHER_MARKETING_GUARD = re.compile(r"没人进店|生意|客流|引流|活动|发圈|朋友圈|文案|海报|视频|促销")

# Follow-up reference to earlier conversation history
_FOLLOWUP_QA_RE = re.compile(
    r"(?:我刚才|刚才|刚刚|前面|上面|上一个|上一条|上次).{0,10}(?:问的|说的|那个|那条|问题|建议|话术|方案|科普).{0,12}"
    r"(?:再说|详细|展开|具体|解释|举例|补充|继续|什么意思|讲讲|说说)|"
    r"(?:再说|讲得|说得)(?:详细|具体|清楚)(?:点|一点|些)|"
    r"(?:展开|具体)(?:说说|讲讲|介绍一下|说明)"
)

# Clear fast-consult signals (zero production credits)
_SALES_COACH_RE = re.compile(
    r"帮我回(?:复)?一句[，,：:]?(?:顾客|客户|客人)(?:说|问)|"
    r"(?:顾客|客户|客人|买家)说[：:，,]?(?:太|有点|好)贵|"
    r"(?:网上|别家|隔壁).{0,8}便宜.{0,10}(?:为啥|为什么|凭什么).{0,5}买你|"
    r"(?:顾客|客户|客人|买家).{0,14}(?:嫌贵|嫌太贵|说贵|砍价|比价|网上便宜|别家便宜|犹豫|不买|不要|"
    r"担心|怕疼|怕过敏|淤青|会不会|能不能|靠谱吗|问.{1,12}怎么回)|"
    r"(?:怎么回|咋回|怎么回复|怎么应对|怎么跟(?:顾客|客户|客人)说|话术怎么说|现场怎么答|怎么自然介绍)"
)
_KNOWLEDGE_RE = re.compile(
    r"(?:给(?:顾客|客户|客人)科普|科普一下|讲讲.{1,14}(?:区别|原理|怎么选|怎么挑|误区)|"
    r"为什么有的.{1,12}有的.{1,12}|生普.{0,4}熟普.{0,6}区别|"
    r"今天(?:朋友圈)?发(?:啥|什么|点啥)|发点啥好|朋友圈(?:发什么|写点啥|怎么发))"
)
_PLAYBOOK_RE = re.compile(
    r"活动算账|(?:帮我|先)算(?:清)?保本账|"
    r"(?:最近(?:客人少|生意淡|没生意|没客流|进店少)|淡季怎么(?:引流|搞活动|拉新)|"
    r"下雨没人进店|没人进店(?:怎么办|咋办|发点啥|搞啥)|"
    r"(?:微信群|老客群|客户群|熟客群|社群).{0,25}(?:没人说话|没人回|活跃|接龙|冷场|暖群|怎么运营)|"
    r"想个(?:低成本|简单|门店)?(?:活动|玩法)|怎么让老客带新客|门店.{0,8}引流玩法)"
)
_CONTENT_PLAN_RE = re.compile(
    r"(?:排个|出个|做个|规划).{0,8}(?:3天|三天|7天|七天|一周|这周|30天|一个月).{0,8}(?:发圈|朋友圈|内容|选题)计划"
)
_PRODUCTION_OVERRIDE_RE = re.compile(
    r"(?:制作|做|生成|拍条|拍个|出张|出一张|画|设计|印|打个|写).{0,18}?"
    rf"(?P<artifact>漫画|四格小故事|连环故事图?|剧情科普|剧情图|反差对比|对比剧情|小剧场|故事图|手绘图解|手绘科普|图解科普|科普图解|动画|海报|主图|配图|长图|品牌物料|品牌规范卡|品牌应用卡|品牌横幅|品牌识别|详情页|套图|视频|短片|口播|推广文案|朋友圈文案|文案|PDF|{MATERIAL_PATTERN.pattern})", re.I
)
_EXPLICIT_PRODUCTION_FALLBACK_RE = re.compile(
    r"(?:已有文案|文案用|创作形式[：:]|换一张|换张图|换图|照这个再做|只换片尾|片尾换成|背景换成|本次以.+为准|"
    r"(?:把|将)?(?:价格|售价)?(?:从)?\s*\d+(?:\.\d+)?\s*元?\s*(?:改为|改成|调为|换成)\s*\d+(?:\.\d+)?\s*元|"
    r"^(?:为|给|用).{1,30}(?:做|拍|写|出|生成|制作)|"
    r"^(?:宣传|推广|促销|上新|开业|招聘|团购).{2,}|"
    r"(?:海报|主图|封面|视频|短片|口播|文案|展架|易拉宝|地贴|桌牌|台卡|套图|详情页|品牌物料))",
    re.I,
)
_TASK_REVISION_SIGNAL_RE = re.compile(
    r"已有文案|文案用|改成|改为|换成|调为|去掉|加上|增加|删掉|短一点|长一点|精简|缩短|换一张|换图|换个|重新生成|"
    r"只换片尾|片尾|背景|本次以.+为准|选第|用第|第[一二三123]组|确认制作|都由你决定|你来定|你来选|全权交给你|"
    r"\d+(?:\.\d+)?\s*(?:元|块|折|秒)|9:16|16:9|3:4|1:1|竖版|横版|方图"
)
_QUESTION_SIGNAL_RE = re.compile(
    r"[？?]\s*$|^(?:请问|想问|问一下|问下|咨询一下|我想问)|"
    r"(?:为什么|为啥|怎么回事|什么意思|适合吗|合适吗|可以吗|能吗|行吗|会不会|能不能|要不要|好不好|哪个好|有什么区别|再聊聊|先聊聊|聊一聊|聊聊细节|再说详细|展开说说)"
)


def detect_material_kind(text):
    match = MATERIAL_PATTERN.search(text or "")
    return match.lastgroup if match else None


def is_explicit_production(text):
    """Return True only when the merchant clearly asks to create/revise a marketing deliverable."""
    raw = (text or "").strip()
    if not raw:
        return False
    if _BILLING_RE.search(raw) or _WORK_DIAGNOSE_RE.search(raw) or _WORK_STATUS_RE.search(raw) or _PRODUCT_FAQ_RE.search(raw):
        return False
    if _PRODUCTION_OVERRIDE_RE.search(visual_requests(raw)):
        return True
    if _EXPLICIT_PRODUCTION_FALLBACK_RE.search(raw):
        if re.search(r"(?:为什么|为啥|怎么收费|多少钱|能不能做|支持做|有什么区别)", raw) and not re.search(r"已有文案|文案用|做一[张条份个]|帮我做|给我做", raw):
            return False
        return True
    return False


def is_active_task_question(text, task_status=""):
    """Distinguish read-only questions from task edits/inputs when an active task exists."""
    raw = (text or "").strip()
    if not raw:
        return False
    if _TASK_REVISION_SIGNAL_RE.search(raw):
        return False
    if _PRODUCTION_OVERRIDE_RE.search(visual_requests(raw)):
        return False
    if _FOLLOWUP_QA_RE.search(raw):
        return True
    if _QUESTION_SIGNAL_RE.search(raw):
        return True
    # While waiting_input, plain non-question text supplies missing brief/subject/product
    if task_status == "waiting_input":
        return False
    # For quoted / waiting_copy / waiting_script, casual non-edit remarks should not silently requote
    if task_status in ("quoted", "waiting_copy", "waiting_script"):
        if re.search(r"聊聊|讨论|请问|问下|问一下|谢谢|好的|知道了|明白|先看看|稍等|等一下", raw):
            return True
    return False


DECISION_PROMPT = (
    "你是搭两把手商家助理的极速意图路由器，只输出一行 JSON，不做业务回答。\n"
    '允许格式：{"intent":"memory_remember|memory_forget|account_help|work_status|out_of_scope|general_qa|fast_consult|content_plan|production",'
    '"mode":"sales_coach|knowledge|playbook|billing|refund|invoice|product|diagnose|status|weather|finance|general|followup|null","payload":"简短提取内容或null","confidence":0.0-1.0}\n'
    "规则：\n"
    "- 明确要求做/生成/写海报、配图、短视频、文案、展架、易拉宝、地贴、印刷物料 -> production\n"
    "- 询问充值、积分、套餐、退款、开发票、产品功能和竞品区别 -> account_help\n"
    "- 询问上次视频/海报/任务状态、失败原因、为什么没声音 -> work_status\n"
    "- 询问天气、利润财务核算、股票、写代码等非营销范围 -> out_of_scope\n"
    "- 询问对客话术/嫌贵怎么回 -> fast_consult + sales_coach\n"
    "- 询问行业痛点科普/区别/选购常识 -> fast_consult + knowledge\n"
    "- 询问生意淡/引流玩法/门店活动点子 -> fast_consult + playbook\n"
    "- 要求长期记住或忘掉店铺事实/偏好 -> memory_remember / memory_forget\n"
    "- 追问上文或其余普通提问/不确定情况 -> general_qa (绝不默认转 production)"
)


def _extract_days(text):
    if re.search(r"30天|一个月|三十天", text):
        return 30
    if re.search(r"7天|七天|一周|这周", text):
        return 7
    return 3


def classify_fast(text, *, has_active_task=False, industry="", previous_sales=None):
    """Tier 1: 0ms deterministic colloquial classifier."""
    raw = (text or "").strip()
    if not raw or (len(raw) < 3 and not previous_sales):
        return dict(intent="unknown", mode=None, payload=None, confidence=0.0, source="fast")

    if (not has_active_task and (order_advice.resolve(raw, industry, previous_sales) or
                                 sales_dialogue.exact_case(raw) or
                                 sales_dialogue.thread_answer(raw, industry, previous_sales))) or business_audit.requested(raw):
        return dict(intent="fast_consult", mode="sales_coach", payload=raw, confidence=0.99, source="fast")

    if (m := _REMEMBER_COLLOQUIAL.search(raw)) and not business_actions.TODO.search(raw):
        body = m.group(1).strip()
        if body:
            return dict(
                intent="memory_remember",
                mode=None,
                payload=body,
                confidence=0.92,
                source="fast",
            )

    if m := _FORGET_COLLOQUIAL.search(raw):
        target = m.group(1).strip()
        if target and len(target) <= 24:
            return dict(
                intent="memory_forget",
                mode=None,
                payload=target,
                confidence=0.9,
                source="fast",
            )

    # Read-only account / billing / product help & work diagnostics work EVEN when a task is active
    positive = visual_requests(raw)
    artifact = _PRODUCTION_OVERRIDE_RE.search(positive)

    if _INVOICE_RE.search(raw) and not (artifact and not re.search(r"你们|平台|能开|怎么开", raw)):
        return dict(intent="account_help", mode="invoice", payload=raw, confidence=0.94, source="fast")
    if _REFUND_RE.search(raw) and not (artifact and not re.search(r"你们|平台|积分|订单", raw)):
        return dict(intent="account_help", mode="refund", payload=raw, confidence=0.94, source="fast")
    if _CONSULT_QUOTA_RE.fullmatch(raw):
        return dict(intent="account_help", mode="consult_quota", payload=raw, confidence=0.99, source="fast")
    if _BILLING_RE.search(raw):
        return dict(intent="account_help", mode="billing", payload=raw, confidence=0.94, source="fast")
    if _PRODUCT_FAQ_RE.search(raw):
        return dict(intent="account_help", mode="product", payload=raw, confidence=0.93, source="fast")

    if _WORK_DIAGNOSE_RE.search(raw):
        return dict(intent="work_status", mode="diagnose", payload=raw, confidence=0.94, source="fast")
    if _WORK_STATUS_RE.search(raw) and not artifact:
        return dict(intent="work_status", mode="status", payload=raw, confidence=0.9, source="fast")

    # Follow-up question referencing earlier conversation turns (read-only)
    if _FOLLOWUP_QA_RE.search(raw) and not artifact and not _TASK_REVISION_SIGNAL_RE.search(raw):
        return dict(intent="general_qa", mode="followup", payload=raw, confidence=0.9, source="fast")

    # Out-of-scope checks (guarded against store marketing/production requests)
    if not artifact:
        if _OOS_WEATHER_RE.search(raw) and not _WEATHER_MARKETING_GUARD.search(raw):
            return dict(intent="out_of_scope", mode="weather", payload=raw, confidence=0.92, source="fast")
        if _OOS_FINANCE_RE.search(raw):
            return dict(intent="out_of_scope", mode="finance", payload=raw, confidence=0.92, source="fast")
        if _OOS_TECH_RE.search(raw):
            return dict(intent="out_of_scope", mode="tech", payload=raw, confidence=0.9, source="fast")
        if _OOS_GENERAL_RE.search(raw):
            return dict(intent="out_of_scope", mode="general", payload=raw, confidence=0.9, source="fast")

    # Explicit production artifact request wins over consult heuristics
    visual = requested_format(raw)
    if visual and not has_active_task and not (artifact and detect_material_kind(artifact["artifact"])):
        return dict(intent="fast_consult", mode="knowledge", visualFormat=visual,
                    payload=raw, confidence=.95, source="fast")
    if artifact:
        mat_kind = detect_material_kind(artifact["artifact"])
        if mat_kind and (
            re.search(r"(?:电子(?:版)?|数字版|手机(?:上发的|用的|版)|线上用的)\s*$", positive[:artifact.start("artifact")])
            or re.match(r"(?:的)?(?:海报|宣传图|配图|电子版)", positive[artifact.end("artifact"):])
        ):
            mat_kind = None
        return dict(
            intent="production",
            mode=None,
            materialKind=mat_kind,
            payload=raw,
            confidence=0.95,
            source="fast",
        )

    if not has_active_task:
        if _CONTENT_PLAN_RE.search(raw):
            return dict(
                intent="content_plan",
                mode=None,
                payload=str(_extract_days(raw)),
                days=_extract_days(raw),
                confidence=0.9,
                source="fast",
            )
        if action := business_actions.intent(raw):
            return dict(intent="fast_consult", mode=action[2], payload=raw, confidence=0.96, source="fast")
        if _SALES_COACH_RE.search(raw) or sales_dialogue.is_shopper_question(raw, industry):
            return dict(
                intent="fast_consult",
                mode="sales_coach",
                payload=raw,
                confidence=0.9,
                source="fast",
            )
        if _PLAYBOOK_RE.search(raw):
            return dict(
                intent="fast_consult",
                mode="playbook",
                payload=raw,
                confidence=0.88,
                source="fast",
            )
        if _KNOWLEDGE_RE.search(raw):
            return dict(
                intent="fast_consult",
                mode="knowledge",
                payload=raw,
                confidence=0.88,
                source="fast",
            )

    return dict(intent="unknown", mode=None, payload=None, confidence=0.0, source="fast")


def _parse_decision_json(raw_reply):
    if not isinstance(raw_reply, str):
        return None
    text = raw_reply.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    intent = data.get("intent")
    if intent not in VALID_INTENTS:
        return None
    mode = data.get("mode")
    if intent == "fast_consult" and mode not in VALID_CONSULT_MODES:
        mode = "sales_coach"
    elif intent == "account_help" and mode not in VALID_ACCOUNT_MODES:
        mode = "product"
    elif intent == "work_status" and mode not in VALID_WORK_MODES:
        mode = "diagnose"
    elif intent == "out_of_scope" and mode not in VALID_OOS_MODES:
        mode = "general"
    elif intent not in ("fast_consult", "account_help", "work_status", "out_of_scope", "general_qa"):
        mode = None
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    payload = data.get("payload")
    payload = str(payload).strip()[:240] if payload else None
    return dict(intent=intent, mode=mode, payload=payload, confidence=conf, source="decision_model")


def route_message(text, *, has_active_task=False, llm_call=None, industry="", previous_sales=None):
    """Run Tier 1 fast heuristics, escalating to Tier 2 decision model only when ambiguous."""
    fast = classify_fast(text, has_active_task=has_active_task, industry=industry, previous_sales=previous_sales)
    if fast["confidence"] >= 0.8:
        return fast

    enabled = llm_call is not None or os.getenv("TRUPIC_DECISION_MODEL", "0").lower() in ("1", "true", "on")
    if not enabled:
        return fast

    try:
        if callable(llm_call):
            raw = llm_call(DECISION_PROMPT, text)
        else:
            from . import model

            raw = model.ask_text(
                DECISION_PROMPT,
                f"商家消息：{text[:400]}",
                max_tokens=120,
                temperature=0.0,
            )
        parsed = _parse_decision_json(raw)
        if parsed and parsed["confidence"] >= 0.75:
            return parsed
    except Exception:
        pass
    return fast


_HARD_PRODUCTION_WORD = re.compile(
    r"海报|主图|配图|长图|品牌物料|品牌规范卡|品牌应用卡|品牌横幅|品牌识别|详情页|列表套图|电商套图|视频|短片|口播|展架|易拉宝|地贴|墙贴|桌牌|台卡|展板|PDF|文案|推广|宣传|上新|促销|特价|打折|新品|招聘|换一张|短一点|照这个",
    re.I,
)
_EVERYDAY_QUESTION_RE = re.compile(
    r"(?:怎么办|咋办|咋整|如何|怎么卖|怎么留|怎么解释|怎么介绍|会不会|能不能|好不好|靠不靠谱|发点啥|发什么|聊点啥|怎么回复|怎么跟.+说)|[？?]\s*$"
)


def infer_everyday_consult_mode(text):
    """For non-AI merchants typing casual questions with no production intent, avoid jumping into paid Task B."""
    raw = (text or "").strip()
    if not raw or len(raw) < 4 or _HARD_PRODUCTION_WORD.search(raw):
        return None
    if not _EVERYDAY_QUESTION_RE.search(raw):
        return None
    if re.search(r"顾客|客户|客人|嫌|贵|退|投诉|犹豫|问|怕|怎么回|咋回|怎么说", raw):
        return "sales_coach"
    if re.search(r"客流|没人|冷清|淡季|生意|拉新|回头|复购|活动|玩法|下雨", raw):
        return "playbook"
    return "knowledge"
