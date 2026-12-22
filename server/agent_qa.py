"""Grounded, read-only Q&A engine for 搭两把手 Personal Agent.

Handles all non-production merchant questions safely without consuming credits
or mutating active tasks:
1. account_help  — real credits balance, ledger, subscriptions, plans, refunds,
                   invoicing, and product FAQ / comparisons.
2. work_status   — real task stages, recent works/versions, video audio/narration
                   checks, failure errors, and automatic credit-refund status.
3. out_of_scope  — honest capability boundary for non-marketing requests
                   (weather, accounting/profit math, coding, stocks, etc.).
4. general_qa    — history-aware follow-ups, read-only questions during an active
                   task, and ambiguous requests (asks before creating a task).
"""

import json
import re
from . import commerce, context_memory, daily_assistant, model, pricing, wallet
from .agent_store import run_status
from .store import db, dump


_ORDER_STATE_LABELS = {
    "pending": "待支付",
    "paid": "已支付",
    "refunded": "已退款",
    "cancelled": "已关闭",
    "failed": "支付失败",
}

_TASK_STATE_LABELS = {
    "planning": "正在规划",
    "waiting_input": "等待补充信息",
    "waiting_copy": "等待选择文案",
    "waiting_script": "等待确认脚本",
    "quoted": "待确认制作",
    "queued": "排队等待制作",
    "running": "正在制作",
    "reviewing": "正在核验成片",
    "delivered": "已交付完成",
    "failed": "制作失败（已退回积分）",
    "cancelled": "已取消",
}

_JOB_STATE_LABELS = {
    "queued": "排队中",
    "running": "制作中",
    "complete": "已完成",
    "failed": "已失败",
    "cancelled": "已取消",
}

_KIND_LABELS = {
    "poster": "海报",
    "video": "短片",
    "copy": "文案",
}


def _safe_json(raw, default):
    if not raw:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _yuan(cents):
    val = (cents or 0) / 100.0
    return f"¥{val:.2f}".rstrip("0").rstrip(".")


def _gather_account_snapshot(c, tenant):
    merchant_row = c.execute(
        "SELECT login, credits, profile FROM merchant WHERE id=?", (tenant,)
    ).fetchone()
    credits = pricing.available(c, tenant) if merchant_row else 0
    login = merchant_row["login"] if merchant_row else None
    held = merchant_row["credits"] - credits if merchant_row else 0

    lots = [
        dict(r)
        for r in c.execute(
            """SELECT source, remaining, expires FROM credit_lot
               WHERE tenant=? AND remaining>0 ORDER BY COALESCE(expires,'9999') ASC LIMIT 6""",
            (tenant,),
        )
    ]

    sub = commerce.subscription(c, tenant)
    sub_info = (
        dict(ends=sub["ends"][:10], credits=sub["credits"], months=sub["months"])
        if sub
        else None
    )

    plans = [
        dict(
            id=r["id"],
            name=r["name"],
            cycle=r["cycle"],
            cents=r["cents"],
            credits=r["credits"],
            bonus=r["bonus"],
        )
        for r in c.execute(
            "SELECT id,name,cycle,cents,credits,bonus FROM plan_offer WHERE enabled=1 ORDER BY cents ASC LIMIT 6"
        )
    ]

    orders = []
    for r in c.execute(
        """SELECT id, offer, snapshot, cents, state, created, paid
           FROM purchase WHERE tenant=? ORDER BY created DESC, rowid DESC LIMIT 5""",
        (tenant,),
    ):
        snap = _safe_json(r["snapshot"], {})
        orders.append(
            dict(
                id=r["id"],
                name=snap.get("name") or r["offer"],
                cents=r["cents"],
                state=r["state"],
                stateLabel=_ORDER_STATE_LABELS.get(r["state"], r["state"]),
                created=(r["created"] or "")[:10],
                paid=(r["paid"] or "")[:10],
            )
        )

    ledger = [
        dict(delta=r["delta"], note=r["note"], created=(r["created"] or "")[:16].replace("T", " "))
        for r in c.execute(
            "SELECT delta, note, created FROM ledger WHERE tenant=? ORDER BY id DESC LIMIT 5",
            (tenant,),
        )
    ]

    quota = daily_assistant.consult_quota(c, tenant)
    guide = daily_assistant.credit_guide(c)
    return dict(
        login=login,
        credits=credits,
        unlimitedCredits=wallet.unlimited(c, tenant),
        held=held,
        lots=lots,
        subscription=sub_info,
        plans=plans,
        orders=orders,
        ledger=ledger,
        consultQuota=quota,
        creditGuide=guide,
    )


def _gather_work_snapshot(c, tenant, cid=None):
    # Recent jobs for this tenant (newest first)
    jobs = []
    for r in c.execute(
        """SELECT id, state, cost, work, version, error, spec, created
           FROM job WHERE tenant=? ORDER BY created DESC, rowid DESC LIMIT 10""",
        (tenant,),
    ):
        spec = _safe_json(r["spec"], {})
        ver_row = c.execute(
            "SELECT spec, copy, quality, created FROM version WHERE work=? AND n=?",
            (r["work"], r["version"]),
        ).fetchone()
        copy_data = _safe_json(ver_row["copy"], {}) if ver_row else {}
        ver_spec = _safe_json(ver_row["spec"], {}) if ver_row else spec
        quality = _safe_json(ver_row["quality"], {}) if ver_row else {}
        work_row = c.execute(
            "SELECT kind, current FROM work WHERE id=? AND tenant=?",
            (r["work"], tenant),
        ).fetchone()
        trashed = bool(
            c.execute("SELECT 1 FROM work_trash WHERE work=?", (r["work"],)).fetchone()
        )
        # Check refund / release records for this job
        refunded = bool(
            c.execute(
                "SELECT 1 FROM ledger WHERE tenant=? AND job=? AND delta>0",
                (tenant, r["id"]),
            ).fetchone()
            or c.execute(
                "SELECT 1 FROM credit_event WHERE tenant=? AND job=? AND action IN ('release','refund')",
                (tenant, r["id"]),
            ).fetchone()
        )
        checks = quality.get("checks") if isinstance(quality, dict) else (quality if isinstance(quality, list) else [])
        narration = copy_data.get("narration") if isinstance(copy_data, dict) else None
        plan = (spec.get("plan") if isinstance(spec, dict) else None) or {}
        if not isinstance(plan, dict):
            plan = {}
        ver_spec = ver_spec if isinstance(ver_spec, dict) else {}
        copy_data = copy_data if isinstance(copy_data, dict) else {}
        jobs.append(
            dict(
                jobId=r["id"],
                workId=r["work"],
                version=r["version"],
                kind=(work_row["kind"] if work_row else spec.get("kind")) or "poster",
                title=(copy_data.get("title") or plan.get("title") or spec.get("brief") or "未命名作品")[:32],
                state=r["state"],
                stateLabel=_JOB_STATE_LABELS.get(r["state"], r["state"]),
                cost=r["cost"],
                error=r["error"] or "",
                refunded=refunded,
                trashed=trashed,
                created=(r["created"] or "")[:16].replace("T", " "),
                hasNarration=bool(narration and (narration.get("cues") or narration.get("provider"))),
                narrationProvider=(narration or {}).get("provider") if isinstance(narration, dict) else None,
                narrationCues=len((narration or {}).get("cues") or []) if isinstance(narration, dict) else 0,
                productNarration=bool(plan.get("productNarration") or ver_spec.get("productNarration")),
                offerReadback=copy_data.get("offerReadback") if isinstance(copy_data, dict) else None,
                checks=checks[:4] if isinstance(checks, list) else [],
            )
        )

    # Recent agent tasks (prefer current conversation first, then tenant overall)
    tasks = []
    for r in c.execute(
        """SELECT * FROM agent_task WHERE tenant=?
           ORDER BY (CASE WHEN conversation=? THEN 0 ELSE 1 END), rowid DESC LIMIT 6""",
        (tenant, cid or ""),
    ):
        inp = _safe_json(r["input"], {})
        st = run_status(c, r)
        tasks.append(
            dict(
                id=r["id"],
                conversation=r["conversation"],
                inCurrentChat=bool(cid and r["conversation"] == cid),
                kind=inp.get("kind", "poster"),
                kindLabel=_KIND_LABELS.get(inp.get("kind", "poster"), "作品"),
                brief=(inp.get("brief") or "")[:40],
                status=st,
                statusLabel=_TASK_STATE_LABELS.get(st, st),
                cost=r["cost"],
                note=r["note"] or "",
                created=(r["created"] or "")[:16].replace("T", " "),
            )
        )

    return dict(jobs=jobs, tasks=tasks)


def _try_llm_polish(system_prompt, context_data, fallback_text, max_tokens=420):
    if not model.engine_name():
        return fallback_text
    try:
        result, _ = model.ask(system_prompt, context_data, max_tokens)
        reply = result.get("reply", "") if isinstance(result, dict) else ""
        if isinstance(reply, str) and reply.strip():
            return reply.strip()[:1800]
    except (ValueError, OSError):
        pass
    return fallback_text


def _build_account_help(c, tenant, mode, question, packet):
    snap = _gather_account_snapshot(c, tenant)
    credits = snap["credits"]
    held = snap["held"]
    sub = snap["subscription"]
    plans = snap["plans"]
    orders = snap["orders"]
    ledger = snap["ledger"]
    quota = snap["consultQuota"]
    guide = snap["creditGuide"]

    unlimited = snap["unlimitedCredits"]
    facts = ["制作积分不限量" if unlimited else f"当前可用积分：{credits} 积分"]
    if held > 0:
        facts.append(f"制作中预占：{held} 积分")
    if sub:
        facts.append(f"有效套餐：到期 {sub['ends']}（每月 {sub['credits']} 积分）")
    if quota["unlimited"]:
        facts.append("每日咨询不限量")
    else:
        facts.append(f"今日免费问答剩余：{quota['remaining']}/{quota['limit']} 次")

    actions = [{"type": "open_credits", "label": "打开套餐与积分"}]

    if mode == "consult_quota":
        answer = ("这个账号每日咨询不限量。" if quota["unlimited"] else
                  f"今天还能咨询 {quota['remaining']} 次，每天共 {quota['limit']} 次，明天恢复。")
        return dict(
            category="account_help", badge="账户与帮助", title="每日咨询次数",
            text=answer, facts=facts, actions=actions, recalled=[],
        ), None

    if unlimited and mode not in ("invoice", "refund", "product"):
        return dict(
            category="account_help", badge="账户与帮助", title="制作积分不限量",
            text="这个创作账号的制作积分和每日咨询都不限量。确认时仍会显示原价，制作完成后只记用量，不扣余额。",
            facts=facts, actions=actions, recalled=[],
        ), None

    if mode == "invoice":
        title = "发票开具与订单查询"
        paid_orders = [o for o in orders if o["state"] == "paid"]
        lines = [
            "可以申请开具发票。请准备好您的订单号、开票抬头和纳税人识别号，在「我的 → 作品/售后反馈」或联系平台客服提交开票信息即可。",
        ]
        if paid_orders:
            order_lines = "；".join(
                f"订单 {o['id'][:10]}（{o['name']}，{_yuan(o['cents'])}，{o['paid'] or o['created']}）"
                for o in paid_orders[:3]
            )
            lines.append(f"查到您最近的已支付订单：{order_lines}。")
            facts.append(f"近期已付订单：{len(paid_orders)} 笔")
        else:
            lines.append("当前账号下还没有已支付的充值订单；完成充值下单后即可按订单金额申请开票。")
        fallback = "\n".join(lines)
        actions.append({"type": "open_account", "label": "查看账号与订单"})

    elif mode == "refund":
        title = "退款与失败退回积分说明"
        lines = [
            "关于退回积分和退款，分两种情况：",
            "1. 创作任务扣积分：排队期间点「取消任务」会立即释放全部积分；开始制作后如果有失败项，系统会自动把对应积分退回您的余额，无需手动申请。",
            "2. 充值/套餐订单退款：如订单存在重复支付或未使用需要售后，请记录订单号并通过页面「联系平台」提交售后反馈，工作人员会核实处理。",
        ]
        if orders:
            recent = "；".join(
                f"{o['name']}（{_yuan(o['cents'])}，{o['stateLabel']}，{o['created']}）"
                for o in orders[:3]
            )
            lines.append(f"您最近的订单记录：{recent}。")
        else:
            lines.append("暂无充值订单记录。" if unlimited else f"当前账号可用积分 {credits} 积分，暂无充值订单记录。")
        fallback = "\n".join(lines)
        actions.append({"type": "open_works", "label": "查看作品与反馈入口"})

    elif mode == "product":
        if re.search(r"不同|区别|差异|哪个好|不一样|优势", question):
            title = "搭两把手和普通修图工具的区别"
            lines = [
                "搭两把手从你想做成的生意开始。比如花店要推广生日花束，可以先选顾客在意的配色，再看怎么拍、怎么发、有人问了怎么接。",
                "1. 先懂店再出稿：能记住你的招牌产品、门店地址和品牌风格，也能帮你判断订单取舍、设计门店引流活动（日常问答每天有免费额度）。",
                "2. 先核对再开始：海报、带货短片和印刷物料都会先出方案让你看，点「确认制作」才扣积分，失败项自动退回。",
                "3. 成品自动把关：活动价海报和口播视频交付前会自动核对画面文字、字幕和语音里的商品与价格，减少写错价、漏字的问题。",
            ]
            fallback = "\n".join(lines)
        else:
            title = "搭两把手能做什么"
            fallback = (
                "我是搭两把手，你的门店经营助理。可以帮你回复顾客、写朋友圈文案、策划活动，也能做海报和短片。"
                "你可以直接问「小红书收藏多，没人咨询，该拍什么？」我会给你拍法、能发的配文和接待话术。"
                "也可以把顾客原话和你能确认的条件发来，或用咨询、成交、全额退款人数复盘活动。"
            )
        actions = [
            {"type": "send_prompt", "label": "试试内容获客", "prompt": "小红书内容获客，收藏多，没人咨询，怎么改？"},
            {"type": "send_prompt", "label": "试试做一张海报", "prompt": "帮我做一张门店宣传海报"},
            {"type": "open_credits", "label": "查看积分与套餐"},
        ]

    else:
        title = "积分充值、余额与计费说明"
        lines = [
            f"您当前可用余额为 {credits} 积分"
            + (f"（另有 {held} 积分在制作任务中预占）" if held > 0 else "")
            + "。",
        ]
        if sub:
            lines.append(f"当前有效订阅到期日为 {sub['ends']}，每月发放 {sub['credits']} 积分。")
        if plans:
            plan_desc = "；".join(
                f"{p['name']} {_yuan(p['cents'])}（{p['credits']} 积分"
                + (f"+赠 {p['bonus']}" if p["bonus"] else "")
                + "）"
                for p in plans[:4]
            )
            lines.append(f"可选套餐：{plan_desc}。")
        if guide:
            cost_parts = []
            if guide.get("poster"):
                cost_parts.append(f"海报约 {guide['poster']} 积分")
            if guide.get("video"):
                cost_parts.append(f"短片约 {guide['video']} 积分")
            if guide.get("copy"):
                cost_parts.append(f"纯文案约 {guide['copy']} 积分")
            if cost_parts:
                lines.append("常用创作消耗：" + "、".join(cost_parts) + "；正式制作前会在任务卡上标明所需积分，确认后才扣除。日常问答、对客话术、科普和引流建议免费，不扣积分。")
        lines.append("充值入口：点击下方「打开套餐与积分」（小程序在「我的 → 套餐与积分」）选择套餐下单支付即可。")
        if ledger:
            rec = "；".join(
                f"{'+' if x['delta'] > 0 else ''}{x['delta']}（{x['note']}）"
                for x in ledger[:3]
            )
            lines.append(f"最近积分变动：{rec}。")
        fallback = "\n".join(lines)

    sys_prompt = (
        "你是搭两把手商家营销助理。根据提供的真实账号数据与产品规则回答商家的账户/计费/产品问题。\n"
        "严格要求：只能引用提供的真实数字和事实，绝不编造价格、套餐或承诺；保持简短自然中文（220字内）；"
        "本轮为只读问答，不扣积分也不创建任务。只返回 JSON：{\"reply\": \"...\"}。"
    )
    recalled = [dict(name=m["name"], value=m["value"], scope=m["scope"]) for m in packet["recalled"][:4]]
    payload = dict(
        category="account_help",
        badge="账户与帮助",
        title=title,
        text=fallback,
        facts=facts,
        actions=actions,
        recalled=recalled,
    )
    llm_job = (
        sys_prompt,
        dict(问题=question, 账号真实快照=snap, 基准回答=fallback, 近期对话=packet["layers"]["ephemeral"]["recent"][-4:]),
        420,
    )
    return payload, llm_job


def _build_work_status(c, tenant, cid, mode, question, packet):
    snap = _gather_work_snapshot(c, tenant, cid=cid)
    jobs = snap["jobs"]
    tasks = snap["tasks"]

    wants_video = bool(re.search(r"视频|短片|口播|声音|无声|配音|字幕", question))
    wants_audio = bool(re.search(r"没声音|没有声音|无声|配音|音频|口播", question))
    wants_poster = bool(re.search(r"海报|图片|主图|封面", question)) and not wants_video

    target_jobs = jobs
    if wants_video:
        video_jobs = [j for j in jobs if j["kind"] == "video"]
        if video_jobs:
            target_jobs = video_jobs
    elif wants_poster:
        poster_jobs = [j for j in jobs if j["kind"] == "poster"]
        if poster_jobs:
            target_jobs = poster_jobs

    facts = []
    actions = []
    title = "作品与任务诊断"

    if wants_video and not any(j["kind"] == "video" for j in jobs):
        title = "未查到视频作品记录"
        lines = ["我查了当前账号的作品和任务记录，暂时还没有生成过短片/视频任务。"]
        if tasks:
            t0 = tasks[0]
            lines.append(f"最近一条任务是「{t0['brief'] or t0['kindLabel']}」（{t0['kindLabel']}），当前状态：{t0['statusLabel']}。")
            facts.append(f"最近任务：{t0['kindLabel']} · {t0['statusLabel']}")
        else:
            lines.append("如果你想制作带中文口播配音的 15 秒宣传短片，可以发一张商品图并说「用这张图做 15 秒带货视频」。")
        actions = [
            {"type": "open_works", "label": "查看我的作品"},
            {"type": "send_prompt", "label": "做一条 15 秒口播短片", "prompt": "帮我做一条15秒宣传短片"},
        ]
        fallback = "\n".join(lines)
    elif target_jobs:
        j = target_jobs[0]
        kind_label = _KIND_LABELS.get(j["kind"], "作品")
        title = f"{kind_label}诊断 · {j['title']}"
        facts.append(f"作品：{j['title']}（v{j['version']} · {kind_label}）")
        facts.append(f"状态：{j['stateLabel']}（{j['created']}）")

        lines = [f"查到最近一条{kind_label}「{j['title']}」（版本 v{j['version']}，{j['created']}），当前状态：{j['stateLabel']}。"]

        if j["state"] == "failed":
            err = j["error"] or "生成服务超时或素材校验未通过"
            lines.append(f"失败原因：{err}。")
            if j["refunded"]:
                lines.append(f"积分处理：本次 {j['cost']} 积分已自动退回到您的余额。")
                facts.append(f"积分：{j['cost']} 积分已退回")
            else:
                lines.append(f"积分处理：失败项对应 {j['cost']} 积分按规则退回，可在积分明细核对。")
            actions.append(
                {
                    "type": "send_prompt",
                    "label": "重新发起制作",
                    "prompt": f"帮我重新做一份{kind_label}：{j['title']}",
                }
            )
            actions.append({"type": "open_credits", "label": "查看积分明细"})

        elif j["state"] in ("queued", "running"):
            lines.append("这条任务还在后台队列或制作中，完成后成品会自动出现在作品列表和对话任务卡里。排队期间如果还没开始，可以直接在任务卡点「取消任务」退回预占积分。")
            actions.append({"type": "open_works", "label": "查看我的作品"})

        else:
            # Completed work — give concrete diagnosis (especially for audio/voice)
            if wants_audio and j["kind"] == "video":
                if j["hasNarration"]:
                    lines.append(
                        f"核对记录显示这条视频已合成口播音轨（{j['narrationProvider'] or '配音服务'}，共 {j['narrationCues']} 段同步字幕）。"
                    )
                    lines.append("如果您播放时听不到声音，通常有三个常见原因：① 手机侧边静音开关或媒体音量未打开；② 微信内置播放器默认静音，需要点画面里的喇叭图标取消静音；③ 如果想要更清晰或换个口吻，可以直接点下方按钮重做配音。")
                    facts.append(f"音轨核对：已有 {j['narrationCues']} 段口播")
                else:
                    lines.append("核对记录显示这条视频当时未生成逐镜口播音轨（属于纯画面/字幕版，或当时未勾选商品口播/配音服务未就绪），所以播放时没有配音声音。")
                    facts.append("音轨核对：未检测到逐镜口播")
                if not j["trashed"]:
                    actions.append(
                        {
                            "type": "revise_work",
                            "label": "照这个重做（加清晰配音）",
                            "workRef": {"id": j["workId"], "version": j["version"]},
                            "prompt": "照这个再做，加上清晰自然的中文口播配音",
                        }
                    )
            else:
                if j["checks"]:
                    detail_str = "；".join(
                        f"{ck.get('label', '')}：{ck.get('detail', '')}"
                        for ck in j["checks"][:2]
                        if isinstance(ck, dict) and ck.get("detail")
                    )
                    if detail_str:
                        lines.append(f"质检记录：{detail_str}")
                if j["offerReadback"] and isinstance(j["offerReadback"], dict):
                    rb = j["offerReadback"]
                    if rb.get("summary"):
                        lines.append(f"活动信息读回核对：{rb['summary']}")
                if not j["trashed"]:
                    actions.append(
                        {
                            "type": "revise_work",
                            "label": "照这个修改重做",
                            "workRef": {"id": j["workId"], "version": j["version"]},
                            "prompt": "换一张，优化一下画面和文案",
                        }
                    )
            if not j["trashed"]:
                actions.append({"type": "open_work", "label": "查看该作品", "workId": j["workId"]})
            else:
                lines.append("（注：该作品当前在回收站中。）")
                actions.append({"type": "open_works", "label": "查看我的作品"})

        fallback = "\n".join(lines)
    elif tasks:
        t0 = tasks[0]
        title = f"任务进度 · {t0['kindLabel']}"
        facts.append(f"任务：{t0['brief'] or t0['kindLabel']}")
        facts.append(f"当前状态：{t0['statusLabel']}")
        lines = [
            f"查到最近一条{t0['kindLabel']}任务「{t0['brief'] or t0['kindLabel']}」（{t0['created']}），目前状态是：{t0['statusLabel']}。"
        ]
        if t0["status"] == "quoted" and t0["cost"] is not None:
            lines.append(f"本次需要 {t0['cost']} 积分，目前还没扣分，在对应任务卡点「确认制作」后才会开始做。")
        elif t0["note"]:
            lines.append(f"备注：{t0['note']}")
        actions.append({"type": "open_works", "label": "查看我的作品"})
        fallback = "\n".join(lines)
    else:
        title = "暂无制作任务记录"
        fallback = "当前账号下还没有发起过海报、文案或短片制作任务。直接告诉我产品和想法就行，我先免费帮你理出方案。"
        actions.append({"type": "send_prompt", "label": "做一张门店海报", "prompt": "帮我做一张海报"})

    sys_prompt = (
        "你是搭两把手商家营销助理，正在帮商家排查作品和任务状态。\n"
        "严格要求：只能根据提供的真实作品、任务、音轨与报错记录回答，绝不编造不存在的原因；"
        "简短清楚（220字内），只读不扣积分。只返回 JSON：{\"reply\": \"...\"}。"
    )
    recalled = [dict(name=m["name"], value=m["value"], scope=m["scope"]) for m in packet["recalled"][:4]]
    payload = dict(
        category="work_status",
        badge="作品与进度",
        title=title,
        text=fallback,
        facts=facts,
        actions=actions,
        recalled=recalled,
    )
    llm_job = (
        sys_prompt,
        dict(问题=question, 作品与任务真实快照=snap, 基准诊断=fallback),
        420,
    )
    return payload, llm_job


def _build_out_of_scope(mode, question, packet):
    profile = packet["layers"]["merchant"]["profile"]
    subject = profile.get("product") or profile.get("industry") or "门店"
    if mode == "weather":
        title = "暂不支持查询实时天气"
        text = (
            "我目前无法查询实时天气预报，主要帮您做门店营销内容、对客话术、引流玩法和账号作品查询。\n"
            f"不过如果遇到下雨或降温想给{subject}做应景宣传、发朋友圈拉客流，随时告诉我，我可以马上帮您出点子或做海报。"
        )
        actions = [
            {"type": "send_prompt", "label": "下雨天门店引流玩法", "prompt": "下雨没人进店怎么办"},
            {"type": "send_prompt", "label": "写一条应景朋友圈", "prompt": "今天朋友圈发什么好"},
        ]
    elif mode == "finance":
        title = "暂不支持财务记账与利润核算"
        text = (
            "我主要负责帮您做营销内容（海报、短片、文案、印刷物料）、对客话术和门店引流玩法，没办法直接帮您做财务做账或核算月度利润。\n"
            "如果您是想设计更有吸引力的促销定价、满减活动规则，或者把优惠方案做成宣传海报和朋友圈配文，我可以直接帮您出方案。"
        )
        actions = [
            {"type": "send_prompt", "label": "出个低成本引流活动", "prompt": "最近客流少，想个低成本门店引流玩法"},
            {"type": "send_prompt", "label": "做一张促销活动海报", "prompt": "帮我做一张促销活动海报"},
        ]
    elif mode == "tech":
        title = "超出营销助理服务范围"
        text = (
            "我目前专攻门店营销与日常经营问答（文案、海报、短片、对客话术、活动策划以及本账号积分与作品查询），不负责写代码、改简历或处理专业法律/论文事务。\n"
            "如果店里有宣传、获客或发朋友圈的需求，直接告诉我就能开始。"
        )
        actions = [
            {"type": "send_prompt", "label": "看看今天朋友圈发啥", "prompt": "今天朋友圈发什么好"},
            {"type": "send_prompt", "label": "帮我排 7 天发圈计划", "prompt": "帮我排个7天朋友圈内容计划"},
        ]
    else:
        title = "超出当前服务范围"
        text = (
            "这个问题超出了我目前的能力范围——我主要帮您处理门店营销创作（海报、短片、文案、印刷物料）、对客话术、引流点子，以及查询本账号的积分与作品进度。\n"
            "需要针对您店里的商品做宣传或应对顾客提问的话，随时直接问我。"
        )
        actions = [
            {"type": "send_prompt", "label": "老客插单怎么取舍", "prompt": "老客要加急插单，可能耽误已确认的订单，该怎么取舍？"},
            {"type": "send_prompt", "label": "看看本周营销灵感", "prompt": "本周推荐"},
        ]
    return dict(
        category="out_of_scope",
        badge="能力说明",
        title=title,
        text=text,
        facts=["本轮仅作说明，未创建制作任务，不消耗积分"],
        actions=actions,
        recalled=[],
    )


def _find_previous_turn(recent, current_question):
    """Find the most recent meaningful prior user+assistant pair before current_question."""
    prior_user = ""
    prior_assistant = ""
    for item in reversed(recent):
        txt = (item.get("text") or "").strip()
        if not txt:
            continue
        if item.get("role") == "assistant" and not prior_assistant:
            prior_assistant = txt
        elif item.get("role") == "user" and txt != current_question.strip() and not prior_user:
            prior_user = txt
        if prior_user and prior_assistant:
            break
    return prior_user, prior_assistant


def _build_general_qa(c, tenant, mode, question, packet):
    layers = packet["layers"]
    profile = layers["merchant"]["profile"]
    recent = layers["ephemeral"]["recent"]
    compacted = layers["ephemeral"]["compacted"]
    active_task = layers["task"]
    subject = profile.get("product") or profile.get("name") or profile.get("industry") or "店里的主打产品"

    facts = []
    actions = []
    title = "助理回复"
    badge = "问答"

    prior_user, prior_assistant = _find_previous_turn(recent, question)

    if mode == "followup":
        title = "接着上一轮展开说明"
        if prior_assistant or prior_user:
            ref_topic = (prior_user or prior_assistant)[:40]
            facts.append(f"接续上文：{ref_topic}")
            snippet = prior_assistant[:140] if prior_assistant else prior_user[:140]
            fallback = (
                f"接着刚才聊的「{ref_topic}」展开细说：\n"
                f"1. 核心承接：{snippet}{'…' if len(prior_assistant or prior_user) > 140 else ''}\n"
                "2. 落地第一步：先挑一个顾客最常犹豫的场景（比如价格、效果或到店时间），用一句大白话把核心卖点说透，再附上具体行动（到店体验/扫码领券/私信留电）。\n"
                "3. 后续跟进：如果希望我针对其中某一点举个具体例子，或直接改成朋友圈文案/海报，告诉我您想侧重哪一块就行。"
            )
            actions = [
                {"type": "create_from_prompt", "label": "按这个写条文案", "prompt": f"把刚才讨论的「{ref_topic}」写成一条朋友圈推广文案"},
                {"type": "create_from_prompt", "label": "按这个做张海报", "prompt": f"把刚才讨论的「{ref_topic}」做成一张宣传海报"},
            ]
        else:
            fallback = "这段对话里前面还没有上一轮记录。您可以直接把想了解的问题再说一遍，或者打开「做过的事」切回之前的历史对话继续聊。"

    elif mode == "active_task_question" and active_task:
        title = "关于当前任务的说明"
        badge = "任务答疑"
        kind_label = _KIND_LABELS.get(active_task.get("kind"), "作品")
        st_label = _TASK_STATE_LABELS.get(active_task.get("status"), active_task.get("status") or "")
        facts.append(f"当前任务：{kind_label} · {st_label}")
        locked = active_task.get("locked") or {}
        parts = [f"当前任务还没有改动：这是一份{kind_label}（画幅 {active_task.get('ratio') or '默认'}，状态：{st_label}）。"]
        if locked.get("title"):
            parts.append(f"已锁定的标题是「{locked['title']}」。")
        if active_task.get("cost") is not None:
            parts.append(f"这项任务需要 {active_task['cost']} 积分，只有你点任务卡上的「确认制作」后才会开始。")
        if re.search(r"画幅|尺寸|比例|朋友圈|抖音|小红书", question):
            parts.append("画幅建议：发朋友圈和图文优先 3:4 竖图，短视频和抖音优先 9:16 竖屏，门店横屏或公众号封面选 16:9。")
        elif re.search(r"积分|贵|扣|费用|多少钱", question):
            parts.append("制作积分按作品类型和规格计算；如果制作失败会自动退回积分，排队中也可随时取消。")
        else:
            parts.append("如果您想调整文案、价格或画幅，直接告诉我「把……改成……」即可；如果满意，直接在任务卡点「确认制作」。")
        fallback = "\n".join(parts)

    else:
        # Ambiguous / general message — NEVER silently trigger a paid task!
        title = "先和您确认一下"
        is_chat = bool(re.search(r"聊聊|讨论|建议|想法|怎么|为什么|适合|区别|觉得|你好|谢谢|明白|好的", question))
        if is_chat:
            title = "营销建议与答疑"
            if prior_user and len(question) <= 12:
                facts.append(f"已结合上文：{prior_user[:28]}")
            fallback = (
                f"明白您的意思。围绕{subject}，建议先明确这一轮最想吸引哪类顾客（老客复购还是附近新客），"
                "再用一个具体卖点或到店理由打动他们。\n"
                "您是想继续先聊聊思路，还是直接按这个方向做一张海报或写一条文案？"
            )
        else:
            fallback = (
                f"收到您说的「{question[:32]}{'…' if len(question) > 32 else ''}」。\n"
                "为了避免误开制作任务，先和您确认一下：您是想先聊聊怎么宣传、问问经营建议，还是直接按这个内容做一张海报或写一条文案？"
            )
        if not re.fullmatch(r"(?:谢谢|好的|知道了|明白|收到|嗯|ok)[。！!~～ ]*", question, re.I):
            actions = [
                {"type": "create_from_prompt", "label": "直接做一张海报", "prompt": f"帮我做一张海报：{question[:80]}"},
                {"type": "create_from_prompt", "label": "先写一条文案", "prompt": f"帮我写一条推广文案：{question[:80]}"},
            ]

    context = dict(
        问题=question,
        问答模式=mode,
        商家档案=profile,
        已召回店铺记忆=layers["merchant"]["memories"],
        当前项目记忆=layers["project"]["memories"],
        近期对话=recent,
        基准回答=fallback,
    )
    if compacted:
        context["前期对话摘要"] = compacted["summary"]
    if active_task:
        context["当前任务快照"] = active_task

    sys_prompt = (
        "你是搭两把手，商家的经营与营销助理。请结合近期对话、前期对话摘要、店铺记忆和当前任务快照，用简短自然的中文回答本轮问题。\n"
        "严格要求：1) 如果商家在追问上文（如「刚才那个再说详细点」），必须紧扣近期对话中的上一轮内容展开具体细节；"
        "2) 如果当前存在未完成任务，回答疑问但不要修改任务或催扣积分；"
        "3) 建议与已确认经营事实分开，不编造不存在的店铺数据；"
        "4) 本轮仅做只读回复，不执行制作、发布、改记忆或扣款。只返回 JSON：{\"reply\": \"...\"}。"
    )
    recalled = [dict(name=m["name"], value=m["value"], scope=m["scope"]) for m in packet["recalled"][:4]]
    payload = dict(
        category="general_qa",
        badge=badge,
        title=title,
        text=fallback,
        facts=facts,
        actions=actions,
        recalled=recalled,
    )
    return payload, (sys_prompt, context, 480)


def respond(services, tenant, cid, seq):
    """Resolve a queued read-only QA message (account_help / work_status / out_of_scope / general_qa)."""
    llm_job = None
    with db(True) as c:
        conv = services["owner"](c, "conversation", cid, tenant)
        pending = c.execute(
            "SELECT content FROM agent_message WHERE conversation=? AND seq=? AND kind='qa_pending'",
            (cid, seq),
        ).fetchone()
        if not pending:
            return
        meta = json.loads(pending[0])
        category = meta.get("category") or "general_qa"
        mode = meta.get("mode") or ""
        question = meta.get("question") or ""
        packet = context_memory.build_context_packet(
            c, tenant, conv, question=question, up_to_seq=seq, write_summary=True
        )
        context_memory.touch_memories(c, [m["id"] for m in packet["recalled"]])

        if category == "account_help":
            payload, llm_job = _build_account_help(c, tenant, mode, question, packet)
        elif category == "work_status":
            payload, llm_job = _build_work_status(c, tenant, cid, mode, question, packet)
        elif category == "out_of_scope":
            payload = _build_out_of_scope(mode, question, packet)
        else:
            payload, llm_job = _build_general_qa(c, tenant, mode, question, packet)

    # Call external model strictly outside SQLite write transactions to avoid lock contention.
    if llm_job:
        sys_prompt, context_data, max_tokens = llm_job
        payload["text"] = _try_llm_polish(sys_prompt, context_data, payload["text"], max_tokens=max_tokens)

    with db(True) as c:
        c.execute(
            "UPDATE agent_message SET kind='qa', content=? WHERE conversation=? AND seq=? AND kind='qa_pending'",
            (dump(payload), cid, seq),
        )
        # Set a helpful title on brand-new conversations
        title_text = (payload.get("title") or question)[:28]
        if title_text:
            c.execute(
                "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                (title_text, cid),
            )
