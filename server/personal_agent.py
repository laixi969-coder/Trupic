"""Merchant-facing conversation orchestration. Only a bound quote approval can start jobs."""

import datetime as dt
import fcntl
import json
import os
import re
import shutil
import time
from contextlib import contextmanager

from flask import Response, abort, jsonify, request, send_file, stream_with_context

from . import (
    agent_dialogue,
    agent_planner as planner,
    agent_qa,
    business_actions,
    business_audit,
    business_playbooks,
    business_practice,
    business_todos,
    merchant_day,
    context_memory,
    content_use,
    copy_choices,
    daily_assistant,
    operating_choices,
    shop_stories,
    owner_voice,
    owner_editor,
    design_methods,
    design_review,
    intent_router,
    knowledge_orders,
    knowledge_visuals,
    material_formats,
    model,
    pricing,
    print_material,
    promotion_history,
    role_home,
    sales_dialogue,
    skill_library,
    visual_review,
    wallet,
    wenan,
)
from .agent_store import (
    check_revision,
    enabled,
    event,
    initialize,
    invalidate_summaries,
    memory_rows,
    message,
    metrics as metrics,
    new_conversation,
    preferences,
    project_for,
    run_status,
)
from .campaign import LOCKED, storyboard
from .store import DATA, audit, db, dump, ident, now
from .creative_display import method_names


def checked_text(value, limit, label):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f"请填写{label}，最多 {limit} 字。")
    return value.strip()


def suggestion_list(c, services, tenant, cid, automatic=False):
    today = dt.date.today()
    pref = preferences(c, tenant)
    if automatic and (
        not pref["weeks"]
        or pref["last_sent"]
        and (today - dt.date.fromisoformat(pref["last_sent"])).days < 7 * pref["weeks"]
    ):
        return
    profile = json.loads(
        c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0]
    )
    items = services["weekly"](c, tenant, profile, services["history"](c, tenant))[:3]
    message(c, cid, "assistant", "topics", {"items": items})
    c.execute(
        """INSERT INTO agent_preferences(tenant,weeks,last_sent) VALUES(?,?,?) ON CONFLICT(tenant) DO UPDATE SET last_sent=excluded.last_sent""",
        (tenant, pref["weeks"], today.isoformat()),
    )


def select_copy(c, task, index):
    options = json.loads(task["options"])
    if (
        task["status"] not in ("waiting_copy", "quoted")
        or task["run"]
        or type(index) is not int
        or not 0 <= index < len(options)
    ):
        raise ValueError("请从当前任务的候选文案中选择。")
    c.execute(
        "UPDATE agent_task SET locked=?,status='quoted',revision=revision+1 WHERE id=?",
        (dump(options[index]), task["id"]),
    )
    event(
        c,
        dict(id=task["id"], revision=task["revision"] + 1),
        "quoted",
        {"choice": index, "cost": task["cost"]},
    )


def build_plan(services, tid, tenant):
    owner = services["owner"]
    with db() as c:
        task = owner(c, "agent_task", tid, tenant)
        if task["status"] != "planning":
            return
        conv = owner(c, "conversation", task["conversation"], tenant)
        values = json.loads(task["input"])
        try:
            if values.get("workRef"):
                revision, revision_brief, locked = planner.revision_plan(
                    services, c, tenant, values
                )
                result = dict(ready=True, cost=revision["cost"])
            else:
                result = planner.plan_task(services, c, tenant, conv["project"], values)
                locked = json.loads(task["locked"]) if task["locked"] else None
                if result["ready"] and values.get("ownCopy"):
                    locked = planner.provided_copy(values["ownCopy"], result)
                elif (result["ready"] and not locked and values["kind"] == "poster" and values.get("asset")
                      and not model.engine_name()):
                    poster = copy_choices.poster_for_copy({"autoCreation": True, **result})
                    if poster and not copy_choices.recipe_draft(poster):
                        if title := LOCKED.search(poster["plan"]["original"]):
                            locked = planner.provided_copy(title[1], result)
                        else:
                            mode = "抠图" if poster["plan"].get("visualSource") == "cutout" else "原图"
                            result = dict(ready=False, awaitingTitle=True,
                                          message=f"已保留{mode}。请直接回复海报标题。有副标题或活动条件，可以另起一行。")
                elif result["ready"] and values.get("knowledgeVisual") and values["kind"] == "video":
                    locked = result["items"][0]["spec"]["replacement"]
        except ValueError as exc:
            result = dict(ready=False, message=str(exc))
    with db(True) as c:
        current = owner(c, "agent_task", tid, tenant)
        if current["revision"] != task["revision"] or current["status"] != "planning":
            return
        if not result["ready"]:
            note = (result.get("questions") or [result["message"]])[0]
            c.execute(
                "UPDATE agent_task SET status='waiting_input',note=?,brief=? WHERE id=?",
                (note, dump({"awaitingTitle": bool(result.get("awaitingTitle"))}), tid),
            )
            event(c, task, "waiting_input", {"text": note})
            return
        if values.get("workRef"):
            c.execute(
                """UPDATE agent_task SET status='quoted',quote=?,quote_id=?,cost=?,brief=?,locked=?,note='' WHERE id=?""",
                (
                    revision["quote"],
                    ident(),
                    result["cost"],
                    dump(revision_brief),
                    dump(locked),
                    tid,
                ),
            )
            event(
                c, task, "quoted", {"cost": result["cost"], "source": values["workRef"]}
            )
            return
        quote = services["quotes"].dumps(
            dict(autoCreation=True, tenant=tenant, **result)
        )
        brief = {
            **result["shared"],
            "deliveries": [i["label"] for i in result["items"]],
            "pricing": [i["spec"]["pricingSnapshot"] for i in result["items"]],
        }
        poster = copy_choices.poster_for_copy({"autoCreation": True, **result})
        if poster and poster["plan"].get("posterRecipe"):
            brief["posterRecipe"] = poster["plan"]["posterRecipe"]
        if values["kind"] == "video":
            video = next(
                i["spec"] for i in result["items"] if i["spec"]["kind"] == "video"
            )
            preview = shop_stories.carried_copy(values, video)
            if preview and not locked and not model.engine_name():
                locked = preview
            brief["storyboard"] = storyboard(video["plan"], locked or preview or video["replacement"])
            brief["productNarration"] = bool(video["plan"].get("productNarration"))
        preset = None
        if values["kind"] == "poster" and not locked:
            preset = shop_stories.carried_copy(values, poster) or copy_choices.recipe_draft(poster)
        status = (
            {"poster": "waiting_copy", "video": "waiting_script"}.get(
                values["kind"], "quoted"
            )
            if not locked
            else "quoted"
        )
        c.execute(
            """UPDATE agent_task SET status=?,quote=?,quote_id=?,cost=?,brief=?,locked=?,options=?,note='' WHERE id=?""",
            (
                status,
                quote,
                ident(),
                result["cost"],
                dump(brief),
                dump(locked) if locked else None,
                dump([preset] if status == "waiting_copy" and preset else []),
                tid,
            ),
        )
        event(c, task, status, {"cost": result["cost"]})
    if status in ("waiting_copy", "waiting_script"):
        visual_spec = next(
            (i["spec"] for i in result.get("items", []) if i["spec"].get("asset") and i["spec"]["kind"] != "copy"),
            None,
        )
        # The narrated script reads the source before drafting in agent_options.
        if visual_spec and not visual_spec["plan"].get("productNarration"):
            visual_review.prewarm_asset(visual_spec, DATA / tenant / "assets")


def task_view(c, services, row):
    data = json.loads(row["input"])
    brief = json.loads(row["brief"])
    view = dict(
        id=row["id"],
        revision=row["revision"],
        status=run_status(c, row),
        kind=data["kind"],
        request=data["brief"],
        ratio=data["ratio"],
        imageCount=data.get("imageCount", 1),
        duration=data.get("duration", 15),
        note=row["note"],
        cost=row["cost"],
        quoteId=row["quote_id"],
        options=[
            copy_choices.display_copy(v, "angle", "recipeCopy", "socialPost", "shareTo", "reply", "visualIdea")
            for v in json.loads(row["options"])
        ],
        concept=brief.get("concept", ""),
        posterOutput=brief.get("posterOutput"),
        deliveries=brief.get("deliveries", []),
        facts=brief.get("facts", []),
        recalledMemories=brief.get("recalledMemories", []),
        shortOptions=brief.get("shortOptions", []),
        workRef=data.get("workRef"),
        storyboard=brief.get("storyboard", []),
        productNarration=brief.get("productNarration", False),
        asset=data.get("asset", ""),
    )
    if (view["productNarration"] and len(view["storyboard"]) > 1 and not view["note"]
            and view["status"] in ("waiting_script", "quoted")):
        from .shot_detail import focus_note
        view["note"] = focus_note(view["storyboard"][1], view["request"])
    if row["locked"]:
        chosen = json.loads(row["locked"])
        view["locked"] = copy_choices.display_copy(chosen, "socialPost", "shareTo", "reply")
    for field in ("posterRecipe", "autoBlueprint", "merchantOffer", "previousOffer", "voiceRevision", "selectedEnding", "endingTakes", "videoMotion", "cinematicPreset", "voiceStyle"):
        if brief.get(field):
            view[field] = brief[field]
    if row["run"]:
        run = services["owner"](c, "creative_run", row["run"], row["tenant"])
        result = services["creation_details"](c, run)
        keys = (
            "job",
            "label",
            "cost",
            "state",
            "stage",
            "error",
            "kind",
            "work",
            "preview",
            "video",
            "subtitles",
            "offerPoster",
            "modelPoster",
            "modelPosterReview",
            "titleLayer",
            "titleArtReview",
            "sourceLabel",
            "offerReadback",
            "post",
            "text",
            "download",
        )
        items = []
        for i in result["items"]:
            entry = {k: i.get(k) for k in keys}
            if i.get("state") == "complete" and i.get("job"):
                jrow = c.execute("SELECT version FROM job WHERE id=?", (i["job"],)).fetchone()
                if jrow:
                    entry["version"] = jrow["version"]
            items.append(entry)
        view["credits"] = wallet.production_receipt(c, row["tenant"], row["run"])
        view["items"] = items
        view["runId"] = result["id"]
        view["download"] = result["download"] if result["complete"] else None
    return view


def register(app, services):
    initialize()
    from . import agent_endings
    agent_endings.register(app, services, task_view)
    owner, tenant, body = (services[k] for k in ("owner", "reqtenant", "body"))

    @app.before_request
    def agent_rollout():
        if (
            request.path.startswith("/api/agent/")
            and request.method == "POST"
            and not request.path.endswith("/cancel")
            and not enabled(tenant())
        ):
            abort(403, description="当前工作空间使用原创作台。")

    def conversation(c, cid, t):
        row = owner(c, "conversation", cid, t)
        if row["archived"]:
            abort(404, description="对话已移入历史归档。")
        return row

    def detail(c, cid, t):
        row = conversation(c, cid, t)
        turns = [
            dict(
                seq=m["seq"],
                role=m["role"],
                kind=m["kind"],
                created=m["created"],
                **json.loads(m["content"]),
            )
            for m in c.execute(
                "SELECT * FROM agent_message WHERE conversation=? ORDER BY seq", (cid,)
            )
        ]
        # Plan edits update content_plan. Reopening a conversation must not restore the original topics.
        plan_ids = {m["planId"] for m in turns if m["kind"] == "content_plan" and m.get("planId")}
        if plan_ids:
            slots = ",".join("?" for _ in plan_ids)
            plans = {
                r["id"]: dict(
                    id=r["id"],
                    title=r["title"],
                    days=r["days"],
                    items=json.loads(r["items"]),
                    enriching=(r["status"] == "enriching"),
                    created=r["created"],
                    updated=r["updated"],
                )
                for r in c.execute(
                    f"SELECT id,title,days,items,COALESCE(status,'ready') AS status,created,updated FROM content_plan WHERE tenant=? AND id IN ({slots})",
                    (t, *plan_ids),
                )
            }
            for turn in turns:
                if turn["kind"] == "content_plan" and turn.get("planId") in plans:
                    turn["plan"] = plans[turn["planId"]]
        # Actions are current offers. An older saved reply can be illustrated today too.
        rates = specs = None
        for turn in turns:
            if turn["kind"] == "knowledge_card":
                image = turn.get("knowledgeCard") or {}
                if "skills" in image:
                    image["skills"] = method_names(image["skills"])
            card = turn.get("card") or {}
            if turn["kind"] != "consult":
                continue
            if (card.get("practice") or {}).get("kind") == "calendar":
                card["practice"]["dates"] = business_practice.date_choices()
            kind = (card.get("businessAction") or {}).get("kind")
            if card.get("storyKind"):
                rates = rates or daily_assistant.credit_guide(c)
                card["convertActions"] = daily_assistant.story_actions(card, rates)
            elif card.get("mode") in ("knowledge", "sales_coach") and not card.get("practice") and kind not in ("stop", "order_decision") and kind not in business_playbooks.CASES:
                rates = rates or daily_assistant.credit_guide(c)
                card["convertActions"] = daily_assistant.convert_actions_for(card.get("mode"), card.get("businessRole"), rates)
            if len(card.get("convertActions") or []) > 4:
                card["convertGroups"] = role_home.conversion_groups(card["convertActions"])
            if card.get("mode") == "playbook" and card.get("campaignId"):
                if specs is None:
                    specs = print_material.list_specs(c)
                card["selectableMaterials"] = daily_assistant.campaign_materials(card, specs)
        tasks = [
            task_view(c, services, r)
            for r in c.execute(
                "SELECT * FROM agent_task WHERE conversation=? AND tenant=? ORDER BY rowid",
                (cid, t),
            )
        ]
        shop = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
        candidates = [
            dict(r, shopHabit=True, dimension=shop_stories.dimension(r["name"])) if shop_stories.is_habit(r["name"]) else r
            for r in memory_rows(c, t, row["project"], include_candidates=True)
            if r["status"] == "candidate" and (not shop_stories.is_habit(r["name"]) or
                not row["project"] and shop_stories.belongs(r, shop)
                and daily_assistant.infer_role(shop) in ("store_owner", "solo_advisor") and shop_stories.enabled(c))
        ]
        # The one-tap bar must offer the suggestion the merchant is currently reading.
        newest = next((m["card"]["memoryCandidateId"] for m in reversed(turns)
                       if (m.get("card") or {}).get("memoryCandidateId")), None)
        if newest:
            candidates.sort(key=lambda r: r["id"] != newest)
        summary_row = c.execute(
            "SELECT up_to_seq,summary,updated FROM agent_context_summary WHERE conversation=? AND tenant=?",
            (cid, t),
        ).fetchone()
        return dict(
            id=cid,
            title=row["title"],
            project=row["project"],
            messages=turns,
            tasks=tasks,
            candidates=candidates,
            contextSummary=dict(summary_row) if summary_row else None,
        )

    @contextmanager
    def merchant_lock(t, filename):
        # Serialize one kind of work for this merchant across server processes.
        # The database write lock is never held while the provider is running.
        folder = DATA / t
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (folder / filename).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def audit_requested(text):
        # A verbatim layer can itself say “发布前检查”. Only the instruction selects a tool.
        if design_methods.matches(text):
            text = design_methods.COPY.split(text, 1)[0]
        return business_audit.requested(text)

    def record_audit(c, t, cid, query, key):
        # A local review completes in the same transaction as billing. The user bubble, history
        # summary and memory candidates never treat quoted marketing claims as merchant facts.
        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
        card = daily_assistant.run_consult(c, t, profile, "sales_coach", query)
        if card["practice"]["report"]:
            daily_assistant.consume_consult(c, t)
        message(c, cid, "user", "text", {"text": business_audit.LABEL}, key=key)
        user_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        message(c, cid, "assistant", "consult", {"mode": "sales_coach", "card": card, "recalled": []})
        assistant_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            """INSERT INTO agent_consult_request
               (user_seq,assistant_seq,tenant,conversation,input,result,created) VALUES(?,?,?,?,'{}',?,?)""",
            (user_seq, assistant_seq, t, cid, dump(card), now()),
        )
        c.execute("UPDATE conversation SET title=? WHERE id=? AND title='新对话'", (card["title"], cid))
        return user_seq

    def record_design(c, t, cid, query, key, methods, asset=None):
        overrides = skill_library.effective_versions(c, t)
        if any(not design_methods.enabled(k, overrides) for k in methods):
            abort(403, description="此设计方法已暂停。")
        if asset:
            if not isinstance(asset, str):
                raise ValueError("素材标识无效。")
            owner(c, "asset", asset, t)
        daily_assistant.consume_consult(c, t)
        review = design_review.prepare(methods, query, overrides)
        message(c, cid, "user", "text", {"text": query, **({"asset": asset} if asset else {})}, key=key)
        seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        queue_consult(c, t, cid, seq, dict(mode="design", query=query, design=review, assetId=asset))
        return seq

    def preceding_card(c, cid, before=None):
        row = c.execute(
            "SELECT kind,content FROM agent_message WHERE conversation=? AND (? IS NULL OR seq<?) ORDER BY seq DESC LIMIT 1",
            (cid, before, before),
        ).fetchone()
        if row and row["kind"] == "consult":
            return json.loads(row["content"]).get("card")

    def consultation_units(c, t, query, decision):
        if (decision and decision["clarification"]) or operating_choices.VIEW_TODOS.fullmatch(query.strip()):
            return 0
        return 0 if daily_assistant.consume_consult(c, t)["unlimited"] else 1

    def learn(c, t, project, profile, text, seq, *, review=False):
        if (project or not profile.get("industry") or not shop_stories.enabled(c)
                or daily_assistant.infer_role(profile) not in ("store_owner", "solo_advisor")
                or daily_assistant.detect_risk_level(profile["industry"], profile.get("product", "") + text) != "L1"):
            return []
        created = []
        for note in shop_stories.observed(profile, text, review=review):
            if item := context_memory.propose_explicit_candidate(c, t, "", **note, source_seq=seq):
                created.append(item)
        return created

    def queue_consult(c, t, cid, user_seq, values):
        message(c, cid, "assistant", "text", {"text": "正在准备回复，请稍候。"})
        assistant_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            """INSERT INTO agent_consult_request
               (user_seq,assistant_seq,tenant,conversation,input,created)
               VALUES(?,?,?,?,?,?)""",
            (user_seq, assistant_seq, t, cid, dump(values), now()),
        )

    def consult_conversation(c, t, values, key):
        if values.get("conversation"):
            return values["conversation"]
        if key:
            old = c.execute(
                """SELECT r.conversation FROM agent_consult_request r
                   JOIN agent_message m ON m.seq=r.user_seq
                   JOIN conversation v ON v.id=r.conversation
                   WHERE r.tenant=? AND m.request_key=? AND (v.archived=0 OR ?=0)
                   ORDER BY r.user_seq DESC LIMIT 1""",
                (t, key, int("homeKey" in values)),
            ).fetchone()
            if old:
                return old["conversation"]
        return new_conversation(c, t, project_for(c, t, values.get("project")))

    def finish_consult(t, cid, user_seq):
        card = resolve_consult(t, cid, user_seq)
        if tid := card.get("visualTaskId"):
            build_plan(services, tid, t)
        return card

    def resolve_consult(t, cid, user_seq):
        with merchant_lock(t, ".consult.lock"):
            with db() as c:
                row = c.execute(
                    "SELECT * FROM agent_consult_request WHERE user_seq=? AND tenant=? AND conversation=?",
                    (user_seq, t, cid),
                ).fetchone()
                if not row:
                    abort(404)
                if row["result"]:
                    return json.loads(row["result"])
                values = json.loads(row["input"])
                mode = values["mode"]
                recalled = values.get("recalled") or []
                conv_row = c.execute(
                    "SELECT * FROM conversation WHERE id=? AND tenant=?", (cid, t)
                ).fetchone()
                history = None
                if conv_row and mode != "design":
                    pkt = context_memory.build_context_packet(
                        c, t, conv_row, question=values.get("query", ""), up_to_seq=user_seq, write_summary=False
                    )
                    history = pkt["layers"]["ephemeral"]
                if values.get("decision"):
                    industry = values["profile"].get("industry", "")
                    card = daily_assistant.apply_compliance(
                        shop_stories.resolve(values["decision"], values["profile"]),
                        daily_assistant.detect_risk_level(industry, values["profile"].get("product", "") + values["query"]),
                        industry=industry, query=values["query"], mode=values["decision"]["mode"],
                    )
                    card["businessRole"] = daily_assistant.infer_role(values["profile"])
                elif mode == "design":
                    image = None
                    if values.get("assetId"):
                        asset = owner(c, "asset", values["assetId"], t)
                        image = DATA / t / "assets" / asset["id"] / "original.png"
                    card = design_review.finish(values["design"], values["query"], image)
                elif mode == "screenshot_reply":
                    asset = owner(c, "asset", values["assetId"], t)
                    image_path = str(DATA / t / "assets" / asset["id"] / "original.png")
                    if values.get("photoKind"):
                        card = daily_assistant.inspect_business_photo(
                            c, t, values["profile"], values["photoKind"], image_path, values.get("note", "")
                        )
                    else:
                        card = daily_assistant.reply_to_screenshot(
                            c, t, values["profile"], image_path,
                            note=values.get("note", ""), recalled=recalled, analysis_only=values.get("analysisOnly", False),
                        )
                else:
                    card = daily_assistant.run_consult(
                        c, t, values["profile"], mode=mode, query=values["query"],
                        asset_id=values.get("assetId"), recalled=recalled,
                        previous_text=values.get("previousText", ""),
                        tweak_kind=values.get("tweakKind", ""),
                        history=history, recommendation=values.get("recommendation"),
                        previous_sales=preceding_card(c, cid, user_seq) if mode == "sales_coach" else None,
                    )
                if card.get("storyKind"):
                    card["storySeq"] = user_seq
                    card["convertActions"] = daily_assistant.story_actions(card, daily_assistant.credit_guide(c))
                if values.get("recommendation"):
                    role_home.continue_reply(card, values["recommendation"])
                if card.get("mode") == "sales_coach" and not card.get("businessAction") and not card.get("practice"):
                    card["salesIndustry"] = values["profile"].get("industry") or ""
                if "consultUnits" in values:
                    card["consultUnits"] = values["consultUnits"]
            payload = {
                "mode": card.get("mode") or mode,
                "card": card,
                "recalled": [{"id": r["id"], "name": r["name"]} for r in recalled],
            }
            if values.get("routedBy"):
                payload["routedBy"] = values["routedBy"]
            pending_visual = None
            with db(True) as c:
                if card.get("clarification") and values.get("analysisOnly") and values.get("consultUnits"):
                    # The result and release share a transaction. Replays read the stored result.
                    c.execute("""UPDATE consult_usage SET used_count=max(used_count-1,0),updated=?
                                 WHERE tenant=? AND period_key=?""", (now(), t, values["period"]))
                    card["consultUnits"] = 0
                if fmt := values.get("visualFormat"):
                    if fmt == knowledge_visuals.ANIMATION:
                        card["visualTaskId"] = start_knowledge_film(c, t, cid, card)
                    else:
                        theme = knowledge_visuals.default_theme(fmt, values.get("query", ""))
                        pending_visual = knowledge_orders.prepare(
                            c, t, cid, card, fmt, values["profile"], theme, f"message:{user_seq}"
                        )
                c.execute(
                    "UPDATE agent_message SET kind='consult',content=? WHERE seq=? AND conversation=?",
                    (dump(payload), row["assistant_seq"], cid),
                )
                c.execute(
                    "UPDATE agent_consult_request SET result=?,input='{}' WHERE user_seq=? AND tenant=?",
                    (dump(card), user_seq, t),
                )
                if issue := (values.get("decision") or {}).get("operating"):
                    merchant_day.suggest_from_issue(c, t, values["profile"], issue["topic"])
                title = "分析聊天截图" if mode == "screenshot_reply" and not values.get("photoKind") else card.get("title") or values["query"]
                c.execute(
                    "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                    (title[:28], cid),
                )
                sug = card.get("memorySuggestion")
                if isinstance(sug, dict) and sug.get("name") and sug.get("value"):
                    cand = context_memory.propose_explicit_candidate(
                        c,
                        t,
                        conv_row["project"] if conv_row else "",
                        sug["name"],
                        sug["value"],
                        kind=sug.get("kind", "preference"),
                        source_seq=user_seq, refine=card.get("refineCandidate"),
                    )
                    if cand:
                        card["memoryCandidateId"] = cand["id"]
                        payload["card"] = card
                        c.execute(
                            "UPDATE agent_message SET content=? WHERE seq=? AND conversation=?",
                            (dump(payload), row["assistant_seq"], cid),
                        )
                        c.execute(
                            "UPDATE agent_consult_request SET result=? WHERE user_seq=? AND tenant=?",
                            (dump(card), user_seq, t),
                        )
                if (not card.get("privateStory") and not values.get("assetId") and not values.get("previousText")
                        and not card.get("practice") and not values.get("recommendation") and mode in ("knowledge", "playbook", "sales_coach")):
                    review = bool(card.get("postmortem") or re.search("复盘", values["query"]))
                    learn(c, t, conv_row["project"], values["profile"], values["query"], user_seq, review=review)
                context_memory.compact_conversation(c, t, cid)
            if pending_visual and not pending_visual[1]:
                knowledge_orders.decide(t, pending_visual[0], "free", {})
            return card

    @app.post("/api/agent/business-practice")
    def merchant_practice():
        t = tenant()
        with db(True) as c:
            return jsonify(business_practice.update(
                c, t, body(), skill_library.effective_versions(c, t), daily_assistant.consume_consult
            ))

    @app.route("/api/agent/promotions", methods=["GET", "POST"])
    def promotion_archive():
        t = tenant()
        write = request.method == "POST"
        with db(write) as c:
            active = skill_library.effective_versions(c, t).get(business_todos.SKILL, {}).get("enabled") is not False
            index = promotion_history.library(c, t, active)
            if write:
                promotion_history.save_review(c, t, body(), index)
                index = promotion_history.library(c, t, active)
            return jsonify(index)

    @app.post("/api/agent/today")
    def merchant_today():
        t = tenant()
        with db(True) as c:
            if skill_library.effective_versions(c, t).get(business_todos.SKILL, {}).get("enabled") is False:
                abort(403, description="经营待办已暂停。")
            return jsonify(merchant_day.handle(c, t, body()))

    @app.route("/api/agent/business-todos", methods=["GET", "POST"])
    def merchant_todos():
        t = tenant()
        write = request.method == "POST"
        with db(write) as c:
            if skill_library.effective_versions(c, t).get(business_todos.SKILL, {}).get("enabled") is False:
                abort(403, description="经营待办已暂停。")
            if write:
                business_todos.save(c, t, body())
            return jsonify(business_todos.board(c, t))

    @app.get("/api/agent")
    def agent_home():
        t = tenant()
        with db() as c:
            pending = c.execute(
                """SELECT a.id AS task, a.conversation, json_extract(a.input,'$.brief') AS title,
                          a.status, a.run, a.tenant, CASE WHEN a.status='quoted' THEN a.cost END AS cost
                   FROM agent_task a JOIN conversation c ON c.id=a.conversation
                   WHERE a.tenant=? AND c.tenant=? AND c.archived=0 AND (
                     (a.run IS NULL AND a.status IN ('planning','waiting_input','waiting_copy','waiting_script','quoted'))
                     OR (a.status!='cancelled' AND EXISTS (
                       SELECT 1 FROM creative_run r, json_each(r.items) i JOIN job j
                         ON j.id=json_extract(i.value,'$.job')
                       WHERE r.id=a.run AND r.tenant=a.tenant AND j.state IN ('queued','running'))))
                   ORDER BY (a.run IS NULL AND a.status!='planning') DESC,
                            COALESCE((SELECT MAX(seq) FROM agent_event WHERE task=a.id),0) DESC,
                            a.rowid DESC LIMIT 1""",
                (t, t),
            ).fetchone()
            search_q = (request.args.get("q") or "").strip().lower()
            only_with_work = (request.args.get("hasWork") or "").strip().lower() in ("1", "true", "yes")
            convs = []
            for r in c.execute(
                """SELECT id,title,project,created FROM conversation
                WHERE tenant=? AND archived=0 ORDER BY created DESC,rowid DESC""",
                (t,),
            ):
                item = dict(r)
                latest = c.execute(
                    "SELECT * FROM agent_task WHERE conversation=? AND tenant=? ORDER BY rowid DESC LIMIT 1",
                    (r["id"], t),
                ).fetchone()
                st = run_status(c, latest) if latest else None
                item["activeStatus"] = (
                    st
                    if st
                    in (
                        "waiting_input",
                        "waiting_copy",
                        "waiting_script",
                        "quoted",
                        "queued",
                        "running",
                        "reviewing",
                    )
                    else None
                )
                msg_stats = c.execute(
                    "SELECT COUNT(*) AS cnt, MAX(created) AS last_at FROM agent_message WHERE conversation=?",
                    (r["id"],),
                ).fetchone()
                item["messageCount"] = msg_stats["cnt"] if msg_stats else 0
                item["updated"] = (msg_stats["last_at"] if msg_stats and msg_stats["last_at"] else None) or r["created"]
                preview = ""
                for mr in c.execute(
                    "SELECT kind, content FROM agent_message WHERE conversation=? ORDER BY seq DESC LIMIT 6",
                    (r["id"],),
                ):
                    try:
                        mc = json.loads(mr["content"])
                    except ValueError:
                        continue
                    txt = context_memory.message_history_text(mr["kind"], mc, limit=56)
                    if not txt and mr["kind"] == "knowledge_card":
                        txt = (mc.get("knowledgeCard") or {}).get("headline") or "知识科普图"
                    elif not txt and mr["kind"] == "material_result":
                        txt = (mc.get("material") or {}).get("title") or "印刷物料 PDF"
                    if txt:
                        preview = txt.replace("\n", " ").strip()[:52]
                        break
                item["preview"] = preview
                job_work_cnt = c.execute(
                    """SELECT COUNT(DISTINCT j.work) FROM agent_task a
                       JOIN creative_run cr ON cr.id=a.run AND cr.tenant=a.tenant
                       JOIN json_each(cr.items) ji
                       JOIN job j ON j.id=json_extract(ji.value,'$.job')
                       WHERE a.conversation=? AND a.tenant=? AND j.state='complete'""",
                    (r["id"], t),
                ).fetchone()[0]
                card_work_cnt = c.execute(
                    "SELECT COUNT(*) FROM agent_message WHERE conversation=? AND kind IN ('knowledge_card','material_result')",
                    (r["id"],),
                ).fetchone()[0]
                item["workCount"] = int(job_work_cnt or 0) + int(card_work_cnt or 0)
                item["hasWork"] = item["workCount"] > 0
                if only_with_work and not item["hasWork"]:
                    continue
                if search_q:
                    hay = (item["title"] + " " + preview).lower()
                    if search_q not in hay:
                        matched = c.execute(
                            "SELECT 1 FROM agent_message WHERE conversation=? AND LOWER(content) LIKE ? LIMIT 1",
                            (r["id"], f"%{search_q}%"),
                        ).fetchone()
                        if not matched:
                            continue
                convs.append(item)
            convs.sort(key=lambda x: (x.get("updated") or "", x.get("created") or ""), reverse=True)
            cand_count = c.execute(
                "SELECT COUNT(*) FROM agent_memory WHERE tenant=? AND status='candidate'",
                (t,),
            ).fetchone()[0]
            merchant = c.execute("SELECT profile,onboarding_pending FROM merchant WHERE id=?", (t,)).fetchone()
            profile = json.loads(merchant["profile"])
            refresh_offset = request.args.get("refresh", 0, type=int) or 0
            role = daily_assistant.infer_role(profile)
            industry = (profile.get("industry") or "").strip()
            product = (profile.get("product") or "").strip()
            recommendations = daily_assistant.build_recommendations(
                c, services, t, profile, offset=refresh_offset, for_home=True
            )
            role_home.prepare(c, t, profile, recommendations, refresh_offset)
            quota = daily_assistant.consult_quota(c, t)
            overrides = skill_library.effective_versions(c, t)
            plans = daily_assistant.list_content_plans(c, t, limit=5)
            pref = preferences(c, t)
            notes = shop_stories.entries(c, t, profile) if role in ("store_owner", "solo_advisor") else []
            return jsonify(
                workspace=t,
                copyAuditEnabled=overrides.get(business_audit.SKILL, {}).get("enabled") is not False,
                businessTodos=None if overrides.get(business_todos.SKILL, {}).get("enabled") is False
                    else business_todos.board(c, t, summary=True),
                pending={
                    **{key: pending[key] for key in ("task", "conversation", "title", "cost")},
                    "status": run_status(c, pending),
                } if pending else None,
                conversations=convs,
                projects=[
                    dict(r)
                    for r in c.execute(
                        "SELECT id,title FROM agent_project WHERE tenant=? ORDER BY rowid DESC",
                        (t,),
                    )
                ],
                weeks=pref["weeks"],
                reminders=reminder_state(t, pref),
                candidateCount=cand_count,
                storyEnabled=shop_stories.enabled(c),
                shopHabit=notes[0] if notes else None, shopHabits=notes,
                shopQuestion=owner_voice.question(profile),
                shopName=profile.get("name") or "",
                businessRole=role,
                homeGuide=role_home.guide(profile),
                industry=industry,
                product=product,
                needsOnboarding=bool(merchant["onboarding_pending"] and not industry and not pending and not convs
                                     and not c.execute("SELECT 1 FROM work WHERE tenant=? LIMIT 1", (t,)).fetchone()),
                businessRoles=daily_assistant.BUSINESS_ROLES,
                industryPresets=[{**p, "riskLevel": daily_assistant.detect_risk_level(p["label"])}
                                 for p in daily_assistant.INDUSTRY_PRESETS],
                creationDock=daily_assistant.CREATION_DOCK, scenarios=daily_assistant.build_scenarios(
                    profile, print_material.list_specs(c),
                    daily_assistant.query_assets(c, t, industry, role=profile.get("businessRole"), kinds={"science"}),
                    overrides=overrides,
                ),
                recommendations=content_use.recommendations(t, recommendations),
                weekStrip=daily_assistant.build_week_strip(c, t, profile, days=7),
                creditGuide=daily_assistant.credit_guide(c),
                consultQuota=quota,
                contentPlans=plans,
            )

    @app.post("/api/agent/profile/skip")
    def skip_onboarding():
        t = tenant()
        with db(True) as c:
            c.execute("UPDATE merchant SET onboarding_pending=0 WHERE id=?", (t,))
        return jsonify(needsOnboarding=False)

    @app.post("/api/agent/profile/quick")
    def agent_quick_profile():
        t, v = tenant(), body()
        industry = (v.get("industry") or "").strip()
        if not industry or len(industry) > 80:
            raise ValueError("请选择或填写主营行业（最多 80 字）。")
        role = (v.get("businessRole") or "").strip()
        if role and role not in daily_assistant.ROLE_IDS:
            raise ValueError("请选择有效的经营身份。")
        product = (v.get("product") or "").strip()[:120]
        name = (v.get("name") or "").strip()[:60]
        with merchant_lock(t, ".consult.lock"):
            with db(True) as c:
                profile = json.loads(
                    c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
                )
                previous_role = profile.get("businessRole")
                previous_industry = profile.get("industry")
                if industry != previous_industry:
                    if previous_industry:
                        # Bind old global habits at the last point their industry is known.
                        c.execute("""UPDATE agent_memory SET source_industry=?
                                     WHERE tenant=? AND name=? AND source_industry IS NULL""",
                                  (previous_industry, t, shop_stories.NAME))
                    profile["industryTags"] = [industry]
                    if previous_industry:
                        # Keep the active product in the profile and restore it on a return visit.
                        c.execute("DELETE FROM agent_industry_product WHERE tenant=? AND industry=?", (t, previous_industry))
                        if profile.get("product"):
                            c.execute("INSERT INTO agent_industry_product(tenant,industry,product) VALUES(?,?,?)",
                                      (t, previous_industry, profile["product"]))
                        saved = c.execute("SELECT product FROM agent_industry_product WHERE tenant=? AND industry=?",
                                          (t, industry)).fetchone()
                        profile["product"] = saved["product"] if saved else ""
                        c.execute("DELETE FROM agent_industry_product WHERE tenant=? AND industry=?", (t, industry))
                profile["industry"] = industry
                profile["businessRole"] = role or daily_assistant.infer_role({"industry": industry, "businessRole": previous_role})
                if product:
                    profile["product"] = product
                if name:
                    profile["name"] = name
                c.execute("UPDATE merchant SET profile=?, onboarding_pending=0 WHERE id=?", (dump(profile), t))
                invalidate_summaries(c, t)
            with db() as c:
                assets = daily_assistant.query_assets(c, t, industry, role=profile["businessRole"])
                recommendations = daily_assistant.build_recommendations(c, services, t, profile, for_home=True)
                role_home.prepare(c, t, profile, recommendations)
                quota = daily_assistant.consult_quota(c, t)
                response = jsonify(
                    profile=profile,
                    businessRole=profile["businessRole"],
                    homeGuide=role_home.guide(profile),
                    industry=profile["industry"],
                    product=profile.get("product", ""),
                    needsOnboarding=False,
                    creationDock=daily_assistant.CREATION_DOCK, scenarios=daily_assistant.build_scenarios(
                        profile, print_material.list_specs(c),
                        [asset for asset in assets if asset["kind"] == "science"],
                        overrides=skill_library.effective_versions(c, t),
                    ),
                    recommendations=content_use.recommendations(t, recommendations),
                    weekStrip=daily_assistant.build_week_strip(c, t, profile, days=7),
                    consultQuota=quota,
                )
        if len(assets) < 4:
            daily_assistant.schedule_industry_assets(t, profile)
        return response

    @app.post("/api/agent/recognize-photo")
    def agent_recognize_photo():
        t, v = tenant(), body()
        asset_id = (v.get("asset") or "").strip()
        if not asset_id:
            raise ValueError("请先上传一张商品或门店照片。")
        with db() as c:
            row = c.execute(
                "SELECT id, name FROM asset WHERE id=? AND tenant=?",
                (asset_id, t),
            ).fetchone()
            if not row:
                abort(404)
        asset_path = DATA / t / "assets" / row["id"] / "original.png"
        result = daily_assistant.recognize_photo(str(asset_path), row["name"] or "")
        return jsonify(**result)

    @app.post("/api/agent/consult")
    def agent_consult():
        t, v = tenant(), body()
        mode = (v.get("mode") or "knowledge").strip()
        if mode not in ("sales_coach", "knowledge", "playbook"):
            raise ValueError("请选择有效的咨询模式。")
        query = (v.get("query") or v.get("text") or "").strip()
        asset_id = (v.get("assetId") or "").strip() or None
        previous_text = (v.get("previousText") or "").strip()[:1200]
        tweak_kind = (v.get("tweakKind") or "").strip()[:24]
        if not query and not asset_id:
            raise ValueError("请告诉助理你想问的问题，或直接点选推荐卡片。")
        # When reviewing existing copy, the channel prefix is UI metadata, not part of the text.
        if len(query) > 1200 and not (
            len(query) <= business_audit.LIMIT + 32 and not asset_id and not previous_text
            and query.startswith(business_audit.LABEL)
        ):
            raise ValueError("问题最多 1200 字。")
        key = v.get("requestKey")
        reply_to = v.get("replyTo")
        if reply_to is not None and (
            type(reply_to) is not int or reply_to < 1 or not v.get("conversation")
            or mode != "sales_coach" or asset_id or previous_text or tweak_kind or "homeKey" in v
        ):
            raise ValueError("请在当前顾客对话下继续追问。")
        lead = None
        with db(True) as c:
            if "homeKey" in v:
                offset = v.get("homeOffset", 0)
                if (not isinstance(v["homeKey"], str) or type(offset) is not int or not 0 <= offset <= 1000000
                        or previous_text or tweak_kind or v.get("conversation") or v.get("project")):
                    raise ValueError("请从首页重新选择推荐。")
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                recs = daily_assistant.build_recommendations(c, services, t, profile, offset=offset, for_home=True)
                lead = next((item for item in role_home.prepare(c, t, profile, recs, offset)
                             if item.get("homeKey") == v["homeKey"] and item["mode"] == mode
                             and item["query"] == query and item.get("assetId") == asset_id), None)
                if not lead:
                    abort(409, description="推荐已更新，请回到首页再选一次。")
                if v.get("reviewConversation") and v["reviewConversation"] != lead.get("reviewConversation"):
                    abort(409, description="上次的建议已移除，请刷新首页。")
                key = lead["homeKey"]
            cid = consult_conversation(c, t, v, key)
            conv = conversation(c, cid, t)
            old = c.execute(
                "SELECT seq FROM agent_message WHERE conversation=? AND request_key=?",
                (cid, key),
            ).fetchone() if key else None
            prior = None
            if not old and mode == "sales_coach" and not (lead or asset_id or previous_text or tweak_kind):
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                industry = profile.get("industry") or ""
                last = c.execute(
                    "SELECT seq,kind,content FROM agent_message WHERE conversation=? ORDER BY seq DESC LIMIT 1",
                    (cid,),
                ).fetchone()
                if last and last["kind"] == "consult":
                    prior = json.loads(last["content"]).get("card") or {}
                if reply_to is not None and (
                    not prior or last["seq"] != reply_to or prior.get("mode") != "sales_coach"
                    or prior.get("salesIndustry") != industry or prior.get("salesClosed")
                ):
                    abort(409, description="对话或行业已变化，请刷新后在最新回复下继续。")
                if prior and (branch := sales_dialogue.replay_branch(prior, query, industry)):
                    message(c, cid, "user", "text", {"text": query}, key=key)
                    message(c, cid, "assistant", "consult", dict(mode="sales_coach", card=branch, recalled=[]))
                    return jsonify(conversation=detail(c, cid, t), card=branch, consultQuota=daily_assistant.consult_quota(c, t))
            if old:
                queued = c.execute(
                    "SELECT user_seq FROM agent_consult_request WHERE user_seq=? AND tenant=?",
                    (old["seq"], t),
                ).fetchone()
                if not queued:
                    saved = c.execute(
                        "SELECT content FROM agent_message WHERE conversation=? AND seq>? ORDER BY seq LIMIT 1",
                        (cid, old["seq"]),
                    ).fetchone()
                    candidate = json.loads(saved["content"]).get("card") if saved else None
                    replay = candidate if candidate and candidate.get("replayedReply") else None
                    return jsonify(conversation=detail(c, cid, t), card=replay, consultQuota=daily_assistant.consult_quota(c, t))
                user_seq = old["seq"]
            elif not asset_id and not previous_text and audit_requested(query):
                user_seq = record_audit(c, t, cid, query, key)
            elif not asset_id and not previous_text and (design := design_methods.review_request(query)):
                user_seq = record_design(c, t, cid, query, key, design)
            else:
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                decision = None
                if not (asset_id or previous_text or tweak_kind):
                    if not lead or "storyOffset" in lead:
                        decision = daily_assistant.shop_decision(
                            c, t, profile, query, lead, previous=prior or preceding_card(c, cid)
                        )
                    if not decision and not lead:
                        decision = operating_choices.decide(query, profile, prior)
                units = consultation_units(c, t, query, decision)
                _, recalled = context_memory.select_memories(c, t, conv["project"], query, limit=5)
                context_memory.touch_memories(c, [r["id"] for r in recalled])
                inferred_tk = daily_assistant._infer_tweak_kind(tweak_kind, query)
                if inferred_tk:
                    daily_assistant.record_signal(c, t, "tweak", kind=mode, meta={"tweakKind": inferred_tk})
                display_q = query or "日常经营咨询"
                message(c, cid, "user", "text", {"text": display_q, **(
                    {"privateStory": True} if (decision or {}).get("privateStory") else {}
                )}, key=key)
                user_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                queue_consult(c, t, cid, user_seq, {
                    "mode": mode, "query": query, "profile": profile, "recalled": recalled,
                    "consultUnits": units, "decision": decision, "recommendation": lead,
                    "assetId": asset_id, "previousText": previous_text, "tweakKind": inferred_tk,
                    "visualFormat": knowledge_visuals.requested_format(query) if mode == "knowledge" and not previous_text else None,
                })
        card = finish_consult(t, cid, user_seq)
        with db() as c:
            return jsonify(conversation=detail(c, cid, t), card=card, consultQuota=daily_assistant.consult_quota(c, t))

    @app.post("/api/agent/consult/stream")
    def agent_consult_stream():
        """SSE wrapper over agent_consult: immediate status, immediate first copyable line, then full card."""
        def _sse(event_name, payload):
            return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"

        @stream_with_context
        def generate():
            yield _sse("status", {"stage": "thinking", "text": "正在结合本店已确认资料整理回复…"})
            try:
                resp = agent_consult()
                data = resp.get_json(silent=True) or {}
                card = data.get("card") or {}
                first_line = (
                    card.get("sayDirectly")
                    or card.get("socialPost")
                    or card.get("shareTemplate")
                    or card.get("headline")
                    or card.get("title")
                    or ""
                )
                if first_line:
                    yield _sse("first_line", {"text": first_line})
                yield _sse("result", data)
                yield _sse("done", {"ok": True})
            except Exception as exc:
                msg = getattr(exc, "description", None) or str(exc) or "咨询暂时未完成，请重试。"
                code = getattr(exc, "code", 400)
                yield _sse("error", {"error": msg, "code": code})

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/agent/consult/screenshot")
    def agent_consult_screenshot():
        t, v = tenant(), body()
        asset_id = (v.get("asset") or "").strip()
        if not asset_id:
            raise ValueError("请先上传一张顾客微信聊天或比价截图。")
        photo = v.get("photoKind") or ""
        analysis_only = not photo and v.get("analysisOnly") is True
        if photo and (not isinstance(photo, str) or photo not in business_playbooks.PHOTOS):
            raise ValueError("不支持此类图片检查。")
        note = (v.get("note") or "").strip()[:1100 if photo else 300]
        key = v.get("requestKey")
        with db(True) as c:
            owner(c, "asset", asset_id, t)
            if not photo:
                if v.get("reviewedScreenshot") is not True:
                    raise ValueError("请先裁剪或遮挡聊天截图，确认后再发送。也可以直接输入顾客原话。")
                note = daily_assistant.private_note(note)
            if photo:
                case = business_playbooks.CASES[photo]
                if skill_library.effective_versions(c, t).get(case["skill"], {}).get("enabled") is False:
                    abort(403, description="该图片检查已暂停。")
            cid = consult_conversation(c, t, v, key)
            conv = conversation(c, cid, t)
            old = c.execute(
                "SELECT seq FROM agent_message WHERE conversation=? AND request_key=?", (cid, key),
            ).fetchone() if key else None
            if old:
                queued = c.execute(
                    "SELECT user_seq FROM agent_consult_request WHERE user_seq=? AND tenant=?", (old["seq"], t),
                ).fetchone()
                if not queued:
                    return jsonify(conversation=detail(c, cid, t), consultQuota=daily_assistant.consult_quota(c, t))
                user_seq = old["seq"]
            elif not photo and (design := design_methods.review_request(note)):
                user_seq = record_design(c, t, cid, note, key, design, asset_id)
            else:
                quota = daily_assistant.consume_consult(c, t)
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                if photo:
                    recalled = []
                    user_text = (case["label"] + " " + note).strip()
                else:
                    _, recalled = context_memory.select_memories(c, t, conv["project"], note or "分析顾客聊天截图", limit=5)
                    daily_assistant.record_signal(c, t, "screenshot_reply", kind="sales_coach")
                    user_text = note or ("分析这段聊天，下一步怎么做？" if analysis_only else "看截图，帮我拟回复")
                message(c, cid, "user", "text", {"text": user_text, "asset": asset_id}, key=key)
                user_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                queue_consult(c, t, cid, user_seq, {
                    "consultUnits": 0 if quota["unlimited"] else 1,
                    "mode": "screenshot_reply", "query": user_text, "profile": profile,
                    "analysisOnly": analysis_only, "period": quota["period"],
                    "recalled": recalled, "assetId": asset_id, "note": note, "photoKind": photo,
                })
        card = finish_consult(t, cid, user_seq)
        with db() as c:
            return jsonify(conversation=detail(c, cid, t), card=card, consultQuota=daily_assistant.consult_quota(c, t))

    @app.post("/api/agent/signals")
    def agent_signals():
        t, v = tenant(), body()
        stype = (v.get("signalType") or "").strip()
        kind = (v.get("kind") or "").strip()
        meta = v.get("meta") if isinstance(v.get("meta"), dict) else {}
        with db(True) as c:
            sid = daily_assistant.record_signal(c, t, stype, kind=kind, meta=meta)
            tone = daily_assistant.infer_tone_preferences(c, t)
        return jsonify(ok=bool(sid), toneHint=tone.get("hint", ""))

    @app.get("/api/agent/knowledge-cards/<kcid>")
    @app.get("/api/agent/knowledge-cards/<kcid>/source/<extension>")
    def agent_knowledge_card_file(kcid, extension="png"):
        t = tenant()
        mime = {"png": "image/png", "svg": "image/svg+xml", "excalidraw": "application/json"}
        if extension not in mime or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", kcid):
            abort(404)
        path = DATA / t / "knowledge_cards" / f"{kcid}.{extension}"
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype=mime[extension], as_attachment=extension != "png")

    def image_response(t, cid, oid):
        with db() as c:
            return jsonify(conversation=detail(c, cid, t), credits=pricing.available(c, t),
                           **knowledge_orders.result(c, t, oid))

    @app.post("/api/agent/knowledge-images/<oid>/<action>")
    def agent_image_decision(oid, action):
        if action not in ("approve", "cancel", "retry"):
            abort(404)
        t, v = tenant(), body()
        with db() as c:
            cid = owner(c, "knowledge_order", oid, t)["conversation"]
            conversation(c, cid, t)
        knowledge_orders.decide(t, oid, action, v)
        return image_response(t, cid, oid)

    def start_knowledge_film(c, t, cid, card):
        content = knowledge_visuals.card_content(card)
        skill_library.knowledge_methods(True, skill_library.effective_versions(c, t))
        brief = f"制作手绘科普动画《{content['title']}》。" + "；".join(content["points"])
        values = dict(kind="video", ratio="story", duration=15, brief=brief, knowledgeVisual=content)
        tid = ident()
        c.execute("INSERT INTO agent_task(id,tenant,conversation,revision,status,input,created) VALUES(?,?,?,1,'planning',?,?)",
                  (tid, t, cid, dump(values), now()))
        message(c, cid, "assistant", "task", {"task": tid})
        event(c, owner(c, "agent_task", tid, t), "planning", {})
        daily_assistant.record_signal(c, t, "convert", kind="knowledge", meta={"target": knowledge_visuals.ANIMATION})
        return tid

    def verify_story(c, t, profile, card):
        if not shop_stories.enabled(c):
            abort(403, description="内容获客已暂停。")
        if daily_assistant.detect_risk_level(profile.get("industry", ""), profile.get("product", "")) != "L1":
            abort(409, description="门店资料已变化，请重新核对推广内容。")
        if card.get("shopRef"):
            active = shop_stories.current(c, t, profile, ref=card["shopRef"])
            if (not active or daily_assistant.infer_role(profile) not in ("store_owner", "solo_advisor")
                    or card.get("alsoRef") and not shop_stories.current(c, t, profile, ref=card["alsoRef"])):
                abort(409, description="这条特色已变更或撤回，请换题或重新问今天发啥。")
            return active

    def saved_story(c, t, cid, card, target, profile):
        # Retrieve the original card. Never take edited private or public fields from the client.
        if type(card.get("storySeq")) is not int:
            raise ValueError("请重新打开原来的配文。")
        row = c.execute(
            "SELECT result FROM agent_consult_request WHERE user_seq=? AND tenant=? AND conversation=?",
            (card["storySeq"], t, cid),
        ).fetchone()
        if not row or not row["result"]:
            abort(404)
        saved = json.loads(row["result"])
        if not saved.get("storyKind") or target not in {a["kind"] for a in saved["convertActions"]}:
            raise ValueError("请按原配文提供的用途制作。")
        return saved, verify_story(c, t, profile, saved)

    @app.post("/api/agent/consult/convert")
    def agent_consult_convert():
        t, v = tenant(), body()
        target_kind = (v.get("targetKind") or "poster").strip()
        card = v.get("card")
        if not isinstance(card, dict):
            raise ValueError("缺少要转换的内容卡片。")
        story = bool(card.get("storyKind") or card.get("storySeq") or card.get("shopRef"))
        if story and target_kind not in ("poster", "video", "sales_coach"):
            raise ValueError("请选择配文上的用途。")
        if knowledge_visuals.is_knowledge_visual(target_kind):
            norm_kind = knowledge_visuals.normalize_format(target_kind)
            static = norm_kind != knowledge_visuals.ANIMATION
            theme = knowledge_visuals.normalize_theme(norm_kind, v.get("theme")) if static else None
            key = "convert:" + checked_text(v.get("requestKey", ident()), 90, "请求编号")
            with db(True) as c:
                prior = static and knowledge_orders.replay(c, t, key, v.get("conversation"), card, norm_kind, theme)
                if prior:
                    cid, oid, cost = prior["conversation"], prior["id"], prior["cost"]
                    conversation(c, cid, t)
                else:
                    cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
                    conversation(c, cid, t)
                    headline = card.get("headline") or card.get("title") or "行家挑选指南"
                    label = knowledge_visuals.format_label(norm_kind)
                    message(c, cid, "user", "text", {"text": f"生成{label}：{headline}"})
                    c.execute(
                        "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                        (headline[:28], cid),
                    )
                    if static:
                        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                        oid, cost = knowledge_orders.prepare(c, t, cid, card, norm_kind, profile, theme, key)
                    else:
                        tid = start_knowledge_film(c, t, cid, card)
            if static:
                if not cost:
                    knowledge_orders.decide(t, oid, "free", {})
                return image_response(t, cid, oid)
            build_plan(services, tid, t)
            with db() as c:
                return jsonify(conversation=detail(c, cid, t), taskId=tid)
        if target_kind == "sales_coach":
            # Stay in Fast Consult track when turning a knowledge topic into staff sales script
            with db(True) as c:
                cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
                conv = conversation(c, cid, t)
                quota = daily_assistant.consume_consult(c, t)
                profile = json.loads(
                    c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
                )
                decision = None
                if story:
                    card, habit = saved_story(c, t, cid, card, target_kind, profile)
                    decision = shop_stories.staff_card(habit)
                    decision.update(source="business_skill", convertActions=[])
                q = f"把「{card.get('title') or ''}」转成直接能对顾客说的销售话术"
                _, recalled = context_memory.select_memories(c, t, conv["project"], q, limit=5)
                known = card.get("socialPost") or card.get("sayDirectly") or ""
                if isinstance(known, str) and known.strip():
                    q += "。参考内容：" + known.strip()[:600]
                daily_assistant.record_signal(c, t, "convert", kind="sales_coach")
                message(c, cid, "user", "text", {"text": q, "privateStory": story})
                user_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
                queue_consult(c, t, cid, user_seq, {
                    "mode": "sales_coach", "query": q, "profile": profile, "recalled": recalled,
                    "consultUnits": 0 if quota["unlimited"] else 1, "decision": decision,
                })
            script_card = finish_consult(t, cid, user_seq)
            with db() as c:
                return jsonify(conversation=detail(c, cid, t), card=script_card, consultQuota=daily_assistant.consult_quota(c, t))
        if target_kind not in ("copy", "poster", "video"):
            raise ValueError("请选择要转换的成品类型（文案、海报、故事科普图或视频）。")
        with db(True) as c:
            cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
            conversation(c, cid, t)
            profile = json.loads(
                c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
            )
            if story:
                card, _ = saved_story(c, t, cid, card, target_kind, profile)
                brief = shop_stories.production_brief(card, target_kind)
            else:
                brief = daily_assistant.build_convert_brief(card, target_kind, profile)
            options = {"kind": target_kind}
            if v.get("ratio"):
                options["ratio"] = v["ratio"]
            if v.get("duration") and target_kind == "video":
                options["duration"] = v["duration"]
            # Fast 2-step conversion for posters: pre-lock the already-approved consult headline/body
            # so zero-AI merchants skip the 3-option copy picker unless they explicitly want to choose
            if not story and target_kind == "poster" and v.get("quickApprove", True) and card.get("businessAction", {}).get("kind") != "leads":
                headline = (card.get("headline") or card.get("title") or "").strip()
                pts = card.get("keyPoints") or []
                body_txt = (
                    "；".join(str(p).strip() for p in pts[:2])
                    if pts
                    else (card.get("painPoint") or card.get("sayDirectly") or "")
                )
                if headline and body_txt and len(headline) <= 28 and len(body_txt) <= 96:
                    options["ownCopy"] = f"{headline}\n{body_txt}"
            values = planner.task_input(brief, options)
            if story:
                values.update(shop_stories.production_source(card))
            tid = ident()
            daily_assistant.record_signal(c, t, "convert", kind=card.get("mode") or "knowledge", meta={"target": target_kind})
            message(c, cid, "user", "text", {"text": f"按这个主题{ {'copy':'写条配文','poster':'做张图','video':'拍条短片'}[target_kind] }：{card.get('title') or ''}"})
            c.execute(
                "INSERT INTO agent_task(id,tenant,conversation,revision,status,input,created) VALUES(?,?,?,1,'planning',?,?)",
                (tid, t, cid, dump(values), now()),
            )
            c.execute(
                "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                ((card.get("title") or brief)[:28], cid),
            )
            message(c, cid, "assistant", "task", {"task": tid})
            event(c, owner(c, "agent_task", tid, t), "planning", {})
        build_plan(services, tid, t)
        with db() as c:
            return jsonify(conversation=detail(c, cid, t), taskId=tid)

    @app.route("/api/agent/content-plans", methods=["GET", "POST"])
    def agent_content_plans():
        t = tenant()
        if request.method == "GET":
            with db() as c:
                return jsonify(
                    plans=daily_assistant.list_content_plans(c, t, limit=10),
                    consultQuota=daily_assistant.consult_quota(c, t),
                )
        v = body()
        days = v.get("days", 7)
        focus = v.get("focus") or ""
        if not isinstance(focus, str) or len(focus) > 1200:
            raise ValueError("请把选题重点写在 1200 字以内，保留全部活动条件。")
        focus = focus.strip()
        with db(True) as c:
            quota = daily_assistant.consume_consult(c, t)
            profile = json.loads(
                c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
            )
            plan = daily_assistant.create_content_plan(c, t, profile, days=days, focus=focus)
            cid = None
            if v.get("openChat") or v.get("conversation"):
                cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
                conversation(c, cid, t)
                message(c, cid, "user", "text", {"text": f"帮我规划一份 {days} 天发圈与内容选题"})
                message(c, cid, "assistant", "content_plan", {"planId": plan["id"], "plan": plan})
                c.execute(
                    "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                    (plan["title"][:28], cid),
                )
        if v.get("async"):
            plan = daily_assistant.start_async_content_plan(t, plan, profile, focus)
        else:
            plan = daily_assistant.finish_content_plan(t, plan, profile, focus)
        with db() as c:
            return jsonify(plan=plan, consultQuota=quota, conversation=detail(c, cid, t) if cid else None)

    @app.get("/api/agent/content-plans/<pid>")
    def agent_content_plan_get(pid):
        t = tenant()
        with db() as c:
            return jsonify(plan=daily_assistant.get_content_plan(c, t, pid))

    @app.post("/api/agent/content-plans/<pid>/items/<int:idx>/action")
    def agent_content_plan_action(pid, idx):
        t, v = tenant(), body()
        act = (v.get("action") or "").strip()
        if act == "edit":
            with db(True) as c:
                plan = daily_assistant.edit_plan_item(c, t, pid, idx, v.get("text"), v.get("title"))
                return jsonify(plan=plan)
        if act == "publish":
            with db(True) as c:
                plan = daily_assistant.toggle_plan_publish(
                    c, t, pid, idx, v.get("published", True), v.get("channel") or ""
                )
                return jsonify(plan=plan)
        if act == "feedback":
            value = v.get("outcome")
            if not isinstance(value, str) or (value and value not in owner_editor.OUTCOMES):
                raise ValueError("请选择这条内容发出去后的回应。")
            with db(True) as c:
                row = c.execute("SELECT * FROM content_plan WHERE tenant=? AND id=?", (t, pid)).fetchone()
                if not row:
                    abort(404, description="找不到这份内容计划。")
                items = json.loads(row["items"])
                if idx >= len(items):
                    raise ValueError("选题序号无效。")
                item = items[idx]
                if (not item.get("itemKey") or item["itemKey"] != v.get("itemKey") or not item.get("shopRef")
                        or item.get("dimension") != "做法" or item.get("alsoRef") or item.get("status") == "skipped"):
                    abort(409, description="这条选题已变化或不能单独归因，请重新打开。")
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                verify_story(c, t, profile, item)
                updated = row["updated"]
                if item.get("outcome", {}).get("value", "") != value:
                    if value:
                        item["outcome"] = dict(value=value, date=dt.date.today().isoformat())
                    else:
                        item.pop("outcome", None)
                    updated = now()
                    c.execute("UPDATE content_plan SET items=?,updated=? WHERE tenant=? AND id=?",
                              (dump(items), updated, t, pid))
                    if item.get("published"):
                        merchant_day.sync_publication(c, t, pid, idx, True, True, value)
                return jsonify(plan=dict(id=pid, title=row["title"], days=row["days"], items=items,
                                         created=row["created"], updated=updated))
        if act not in ("replace", "skip", "convert"):
            raise ValueError("不支持的选题操作。")
        if act == "skip":
            with db(True) as c:
                plan = daily_assistant.skip_plan_item(c, t, pid, idx)
                return jsonify(plan=plan)
        if act == "replace":
            with db(True) as c:
                profile = json.loads(
                    c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
                )
                plan = daily_assistant.replace_plan_item(c, t, pid, idx, profile)
                return jsonify(plan=plan)
        # convert into Track B production task
        target_kind = (v.get("targetKind") or "poster").strip()
        if target_kind not in ("copy", "poster", "video"):
            raise ValueError("请选择要制作的成品类型（文案、海报或视频）。")
        with db(True) as c:
            row = c.execute(
                "SELECT * FROM content_plan WHERE id=? AND tenant=?", (pid, t)
            ).fetchone()
            if not row:
                abort(404, description="找不到这份内容计划。")
            items = json.loads(row["items"])
            if not 0 <= idx < len(items):
                raise ValueError("选题序号无效。")
            item = items[idx]
            cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
            conversation(c, cid, t)
            profile = json.loads(
                c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
            )
            synthetic_card = {
                "title": item["title"],
                "keyPoints": [item["brief"]],
                "promotion": item.get("promotion"),
                "isFictionalCase": item.get("isFictionalCase", False),
                "riskLevel": item.get("riskLevel", "L1"),
            }
            if item.get("shopRef"):
                verify_story(c, t, profile, item)
                brief = shop_stories.production_brief(item, target_kind)
            else:
                brief = daily_assistant.build_convert_brief(synthetic_card, target_kind, profile)
            values = planner.task_input(brief, {"kind": target_kind})
            if item.get("shopRef"):
                values.update(shop_stories.production_source(item))
            tid = ident()
            message(
                c,
                cid,
                "user",
                "text",
                {"text": f"按计划第 {item['day']} 天选题制作：{item['title']}"},
            )
            c.execute(
                "INSERT INTO agent_task(id,tenant,conversation,revision,status,input,created) VALUES(?,?,?,1,'planning',?,?)",
                (tid, t, cid, dump(values), now()),
            )
            c.execute(
                "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                (item["title"][:28], cid),
            )
            message(c, cid, "assistant", "task", {"task": tid})
            event(c, owner(c, "agent_task", tid, t), "planning", {"origin":"plan"})
            daily_assistant.mark_plan_item_converted(c, t, pid, idx, tid)
        build_plan(services, tid, t)
        with db() as c:
            updated_row = c.execute(
                "SELECT * FROM content_plan WHERE id=? AND tenant=?", (pid, t)
            ).fetchone()
            plan = {
                "id": updated_row["id"],
                "title": updated_row["title"],
                "days": updated_row["days"],
                "items": json.loads(updated_row["items"]),
                "created": updated_row["created"],
                "updated": updated_row["updated"],
            }
            return jsonify(plan=plan, conversation=detail(c, cid, t), taskId=tid)

    @app.route("/api/admin/knowledge", methods=["GET", "POST"])
    def admin_knowledge():
        services["require_admin"]()
        actor = tenant()
        if request.method == "GET":
            industry = (request.args.get("industry") or "").strip()
            with db() as c:
                if industry:
                    rows = c.execute(
                        "SELECT * FROM knowledge_asset WHERE industry LIKE ? ORDER BY updated DESC LIMIT 200",
                        (f"%{industry}%",),
                    ).fetchall()
                else:
                    rows = c.execute(
                        "SELECT * FROM knowledge_asset ORDER BY updated DESC LIMIT 200"
                    ).fetchall()
                return jsonify(items=[daily_assistant._row_to_asset(r) for r in rows])
        v = body()
        industry = checked_text(v.get("industry"), 80, "适用行业")
        title = checked_text(v.get("title"), 120, "标题")
        kind = (v.get("kind") or "science").strip()
        if kind not in ("pain_point", "science", "sales_script", "fictional_case", "playbook"):
            raise ValueError("知识类型无效。")
        risk = (v.get("riskLevel") or daily_assistant.detect_risk_level(industry, title)).strip()
        if risk not in ("L1", "L2", "L3"):
            raise ValueError("风险等级须为 L1、L2 或 L3。")
        role = (v.get("businessRole") or "all").strip()
        if role != "all" and role not in daily_assistant.ROLE_IDS:
            raise ValueError("适用身份无效。")
        payload = v.get("payload")
        if not isinstance(payload, dict) or not payload:
            raise ValueError("请提供结构化内容 payload。")
        review_status = (v.get("reviewStatus") or "approved").strip()
        if review_status not in ("draft", "approved", "disabled"):
            raise ValueError("审核状态无效。")
        aid = ident()
        ts = now()
        with db(True) as c:
            c.execute(
                """INSERT INTO knowledge_asset(
                    id, tenant, industry, business_role, kind, title, payload,
                    evidence_type, source_url, risk_level, region, review_status, version, expires_at, updated
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                (
                    aid,
                    "",
                    industry,
                    role,
                    kind,
                    title,
                    dump(payload),
                    (v.get("evidenceType") or "public_source").strip()[:32],
                    (v.get("sourceUrl") or "").strip()[:300],
                    risk,
                    (v.get("region") or "").strip()[:40],
                    review_status,
                    v.get("expiresAt") or None,
                    ts,
                ),
            )
            audit(c, actor, "knowledge.create", f"{aid}:{industry}:{kind}:{risk}")
            row = c.execute("SELECT * FROM knowledge_asset WHERE id=?", (aid,)).fetchone()
            return jsonify(item=daily_assistant._row_to_asset(row))

    @app.patch("/api/admin/knowledge/<aid>")
    def admin_knowledge_update(aid):
        services["require_admin"]()
        actor = tenant()
        v = body()
        with db(True) as c:
            row = c.execute("SELECT * FROM knowledge_asset WHERE id=?", (aid,)).fetchone()
            if not row:
                abort(404, description="知识资产不存在。")
            review_status = (v.get("reviewStatus") or row["review_status"]).strip()
            if review_status not in ("draft", "approved", "disabled"):
                raise ValueError("审核状态无效。")
            risk = (v.get("riskLevel") or row["risk_level"]).strip()
            if risk not in ("L1", "L2", "L3"):
                raise ValueError("风险等级无效。")
            title = (v.get("title") or row["title"]).strip()[:120]
            payload = dump(v["payload"]) if isinstance(v.get("payload"), dict) else row["payload"]
            c.execute(
                """UPDATE knowledge_asset
                   SET title=?, payload=?, risk_level=?, review_status=?, version=version+1, updated=?
                   WHERE id=?""",
                (title, payload, risk, review_status, now(), aid),
            )
            audit(c, actor, "knowledge.update", f"{aid}:{review_status}:{risk}")
            updated = c.execute("SELECT * FROM knowledge_asset WHERE id=?", (aid,)).fetchone()
            return jsonify(item=daily_assistant._row_to_asset(updated))

    def material_photo(c, tenant, params):
        asset = (params.get("asset") or "").strip()
        if not asset:
            return None
        row = owner(c, "asset", asset, tenant)
        folder = DATA / tenant / "assets" / row["id"]
        if params.get("assetMode") == "cutout":
            if json.loads(row["info"])["file"] != "subject.png" or not (folder / "subject.png").is_file():
                raise ValueError("这张图没有可用的抠图，请选用原图。")
            path = folder / "subject.png"
        else:
            path = folder / "original.png"
        if not path.is_file():
            raise ValueError("找不到已选照片，请重新上传。")
        return path

    def _quote_offline_material(c, t, v):
        from .product_bundle import brand_identity
        v = {**v, "brandKit": brand_identity(c, t)}
        spec = print_material.get_spec(c, (v.get("specKind") or v.get("specId") or "x_stand").strip())
        if not spec:
            raise ValueError("不支持的线下物料规格。")
        spec["shortName"] = material_formats.SHORT_NAMES.get(spec["kind"], spec["name"])
        asset_id = (v.get("asset") or "").strip() if spec["kind"] != "floor_sticker" else ""
        asset_path = material_photo(c, t, v) if asset_id else None
        qr_asset_id = (v.get("qrAsset") or "").strip()
        qr_asset_path = None
        if qr_asset_id:
            qrow = owner(c, "asset", qr_asset_id, t)
            qr_asset_path = DATA / t / "assets" / qrow["id"] / "original.png"
        preflight = print_material.preflight_material(
            spec, v, asset_path=asset_path, qr_asset_path=qr_asset_path
        )
        cost = int(spec["creditCost"])
        quote_params = {
            "brandKit": v["brandKit"],
            "widthMm": preflight["widthMm"],
            "heightMm": preflight["heightMm"],
            "bleedMm": preflight["bleedMm"],
            "style": preflight["style"],
            "title": preflight["title"],
            "subtitle": preflight["subtitle"],
            "details": preflight["details"],
            "qrUrl": preflight["qrUrl"],
            "qrAsset": qr_asset_id,
            "tiers": preflight["tiers"],
            "asset": asset_id,
            "assetMode": "cutout" if asset_path and asset_path.name == "subject.png" else "original",
        }
        quote_payload = {
            "offlineMaterial": True,
            "tenant": t,
            "specId": spec["id"],
            "specKind": spec["kind"],
            "cost": cost,
            "params": quote_params,
            "preflight": preflight,
        }
        token = services["quotes"].dumps(quote_payload)
        preview_data_url = print_material.render_quote_preview_data_url(
            spec, quote_params, asset_path=asset_path, qr_asset_path=qr_asset_path
        )
        return {
            "quote": token,
            "quoteId": ident(),
            "cost": cost,
            "spec": spec,
            "params": quote_params,
            "preflight": preflight,
            "previewDataUrl": preview_data_url,
            "styles": print_material.MATERIAL_STYLES,
        }

    @app.post("/api/agent/materials/decode-qr")
    def agent_material_decode_qr():
        t, v = tenant(), body()
        asset_id = (v.get("asset") or "").strip()
        if not asset_id:
            raise ValueError("请先上传二维码截图。")
        with db() as c:
            arow = owner(c, "asset", asset_id, t)
        asset_path = DATA / t / "assets" / arow["id"] / "original.png"
        result = print_material.decode_qr_image(asset_path)
        return jsonify(**result, asset=asset_id)

    @app.post("/api/agent/campaigns/<campaign_id>/confirm")
    def agent_campaign_confirm(campaign_id):
        t, v = tenant(), body()
        title = checked_text(v.get("title") or "门店营销活动", 60, "活动名称")
        rules = v.get("rules")
        if not isinstance(rules, dict):
            raise ValueError("请先确认活动规则。")
        discount_cap = (rules.get("discountCap") or "").strip()
        time_window = (rules.get("timeWindow") or "").strip()
        participation_limit = (rules.get("participationLimit") or "每桌/每人限参与 1 次").strip()[:120]
        safety_note = (rules.get("safetyNote") or "").strip()[:200]
        requires_safety = bool(v.get("requiresSafetyCheck", True))
        if not discount_cap or len(discount_cap) > 120:
            raise ValueError("请明确填写并确认优惠或赠品上限，系统不得擅自承诺折扣。")
        if not time_window or len(time_window) > 120:
            raise ValueError("请明确填写活动适用时段。")
        if requires_safety and not rules.get("safetyConfirmed"):
            raise ValueError("请先勾选确认场地安全与活动规则合规。")

        selected = v.get("selectedMaterials")
        if not isinstance(selected, list) or not selected:
            raise ValueError("请至少勾选一项需要生成的配套物料或话术。")
        with db() as c:
            print_kinds = {s["kind"] for s in print_material.list_specs(c)}
        allowed_ids = {"staff_script", "social_copy", "poster", "video", *print_kinds}
        chosen = []
        for item in selected:
            if isinstance(item, str) and item in allowed_ids and item not in chosen:
                chosen.append(item)
        if not chosen:
            raise ValueError("所选配套物料无效。")

        all_possible = v.get("allMaterials") or list(allowed_ids)
        skipped = [m for m in all_possible if isinstance(m, str) and m not in chosen]

        created_task_ids = []
        material_quotes = []
        staff_script = None

        with db(True) as c:
            # 1. Create or reuse project & persist confirmed rules in project-scoped memory
            pid = ident()
            proj_title = title[:60]
            c.execute("INSERT INTO agent_project VALUES(?,?,?)", (pid, t, proj_title))
            ts = now()
            for m_name, m_val in (
                ("活动优惠上限", discount_cap),
                ("活动适用时段", time_window),
                ("参与限制", participation_limit),
                ("安全与规则备注", safety_note or "已由商家确认场地安全与规则合规"),
            ):
                c.execute(
                    """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status)
                       VALUES(?,?,?,?,?,'fact',1,1,?,'confirmed')
                       ON CONFLICT(tenant,project,name) DO UPDATE SET value=excluded.value,version=version+1,updated=excluded.updated""",
                    (ident(), t, pid, m_name, m_val, ts),
                )
            invalidate_summaries(c, t)

            cid = v.get("conversation")
            if cid:
                conversation(c, cid, t)
                c.execute("UPDATE conversation SET project=? WHERE id=? AND tenant=?", (pid, cid, t))
            else:
                cid = new_conversation(c, t, pid)

            profile = json.loads(
                c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
            )
            rule_summary = f"优惠上限：{discount_cap}；适用时段：{time_window}；参与限制：{participation_limit}。"
            if safety_note:
                rule_summary += f"安全提示：{safety_note}。"
            message(
                c,
                cid,
                "user",
                "text",
                {"text": f"已确认活动「{title}」规则（{rule_summary}），仅生成勾选项：{', '.join(chosen)}"},
            )
            daily_assistant.record_signal(c, t, "playbook_confirm", kind="playbook", meta={"count": len(chosen)})

            # 2. Strictly generate ONLY checked items (C08)
            if "staff_script" in chosen:
                staff_script = daily_assistant.build_campaign_staff_script(
                    title,
                    discount_cap,
                    time_window,
                    participation_limit,
                    safety_note,
                    profile,
                    habit=None if re.search("暂停|取消|不帮|不再|不提供|不替|别提|不划|改为|改成|临时", rule_summary)
                    else shop_stories.current(c, t, profile, title),
                )
                message(
                    c,
                    cid,
                    "assistant",
                    "consult",
                    {"mode": "sales_coach", "card": staff_script, "recalled": []},
                )

            task_kind_map = {"social_copy": "copy", "poster": "poster", "video": "video"}
            for mat_id in chosen:
                if mat_id in task_kind_map:
                    tkind = task_kind_map[mat_id]
                    brief = f"活动「{title}」宣传。已确认规则：{rule_summary} 请严格按已确认规则撰写，不得擅自更改优惠上限。"
                    values = planner.task_input(brief, {"kind": tkind})
                    tid = ident()
                    c.execute(
                        "INSERT INTO agent_task(id,tenant,conversation,revision,status,input,created) VALUES(?,?,?,1,'planning',?,?)",
                        (tid, t, cid, dump(values), now()),
                    )
                    message(c, cid, "assistant", "task", {"task": tid})
                    event(c, owner(c, "agent_task", tid, t), "planning", {})
                    created_task_ids.append(tid)
                elif mat_id in print_kinds:
                    q_res = _quote_offline_material(
                        c,
                        t,
                        {
                            "specKind": mat_id,
                            "title": title,
                            "subtitle": discount_cap,
                            "details": rule_summary,
                            "qrUrl": (v.get("qrUrl") or "").strip(),
                            "tiers": v.get("tiers"),
                        },
                    )
                    material_quotes.append(q_res)
                    message(
                        c,
                        cid,
                        "assistant",
                        "material_quote",
                        {"quote": q_res},
                    )

        for tid in created_task_ids:
            build_plan(services, tid, t)

        with db() as c:
            return jsonify(
                campaignId=campaign_id,
                project={"id": pid, "title": proj_title},
                confirmedRules={
                    "discountCap": discount_cap,
                    "timeWindow": time_window,
                    "participationLimit": participation_limit,
                    "safetyConfirmed": bool(rules.get("safetyConfirmed")),
                },
                selectedMaterials=chosen,
                skippedMaterials=skipped,
                createdTaskIds=created_task_ids,
                materialQuotes=material_quotes,
                staffScript=staff_script,
                conversation=detail(c, cid, t),
            )

    @app.get("/api/agent/materials/specs")
    def agent_material_specs():
        t = tenant()
        with db() as c:
            rows = c.execute(
                "SELECT id,spec_kind,title,report,cost,status,created FROM offline_material WHERE tenant=? ORDER BY created DESC, rowid DESC LIMIT 20",
                (t,),
            ).fetchall()
            recent = [
                {
                    "id": r["id"],
                    "specKind": r["spec_kind"],
                    "title": r["title"],
                    "report": json.loads(r["report"]),
                    "cost": r["cost"],
                    "status": r["status"],
                    "created": r["created"],
                    "pdfUrl": f"/api/agent/materials/{r['id']}/file/pdf",
                    "previewUrl": f"/api/agent/materials/{r['id']}/file/preview",
                    "guideUrl": f"/api/agent/materials/{r['id']}/file/guide",
                }
                for r in rows
            ]
            profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
            specs = material_formats.draft_specs(print_material.list_specs(c), profile)
        if model.engine_name():
            for spec in specs:
                spec["canSuggest"] = spec["kind"] in material_formats.PROMOTIONAL
        return jsonify(specs=specs, recent=recent, workspace=t)

    @app.post("/api/agent/materials/suggest")
    def agent_material_suggest():
        tenant()
        v = body()
        kind = checked_text(v.get("specKind"), 40, "物料类型")
        draft = {k: checked_text(v[k], limit, "物料内容") if v.get(k) else ""
                 for k, limit in (("title", 40), ("subtitle", 80), ("details", 240))}
        return jsonify(material_formats.suggest_headline(kind, draft))

    @app.post("/api/agent/materials/quote")
    def agent_material_quote():
        t, v = tenant(), body()
        with db(bool(v.get("openChat") or v.get("conversation"))) as c:
            q_res = _quote_offline_material(c, t, v)
            conv_detail = None
            if v.get("openChat") or v.get("conversation"):
                cid = v.get("conversation") or new_conversation(c, t, project_for(c, t, v.get("project")))
                conversation(c, cid, t)
                message(
                    c,
                    cid,
                    "user",
                    "text",
                    {"text": f"准备制作线下物料：{q_res['spec']['name']} · {q_res['preflight']['title']}"},
                )
                message(c, cid, "assistant", "material_quote", {"quote": q_res})
                c.execute(
                    "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                    ((q_res["spec"]["shortName"] + " · " + q_res["preflight"]["title"])[:28], cid),
                )
                conv_detail = detail(c, cid, t)
            return jsonify(**q_res, conversation=conv_detail)

    @app.post("/api/agent/materials/produce")
    def agent_material_produce():
        t, v = tenant(), body()
        quote_token = v.get("quote")
        confirmed_cost = v.get("confirmedCost")
        req_key = checked_text(v.get("requestKey") or ident(), 80, "请求编号")
        if not isinstance(quote_token, str):
            raise ValueError("缺少有效物料报价，请先获取报价。")
        try:
            payload = services["quotes"].loads(quote_token, max_age=3600)
        except Exception:
            raise ValueError("物料报价已过期或无效，请重新获取报价。")
        if not payload.get("offlineMaterial") or payload.get("tenant") != t:
            abort(403, description="报价与当前工作空间不匹配。")
        cost = int(payload["cost"])
        if type(confirmed_cost) is not int or confirmed_cost != cost:
            raise ValueError("确认积分与当前报价不一致，请重新核对。")

        if payload["preflight"].get("imageResolutionOk") is False:
            raise ValueError("原图清晰度不足，请换高清图或移除原图后重新预览。")
        with merchant_lock(t, ".material.lock"):
            return produce_material(t, v.get("conversation"), req_key, payload, cost)

    def produce_material(t, cid, req_key, payload, cost):
        mid = ident()
        job_ref = "material:" + mid
        with db(True) as c:
            # Only this worker can render this merchant's print jobs now. Release
            # reservations left by an interrupted worker, including older job IDs.
            pending = c.execute("""SELECT DISTINCT h.job FROM credit_hold h JOIN credit_lot l ON l.id=h.lot
                                   WHERE l.tenant=? AND (h.job LIKE 'material:%' OR h.job LIKE 'mat:%')
                                   UNION SELECT job FROM admin_production_hold
                                   WHERE tenant=? AND job LIKE 'material:%'""", (t, t)).fetchall()
            for row in pending:
                wallet.finish(c, t, row["job"], False)
            if cid:
                conversation(c, cid, t)
            existing = c.execute(
                "SELECT * FROM offline_material WHERE tenant=? AND request_key=?",
                (t, req_key),
            ).fetchone()
            if existing:
                mat = {
                    "id": existing["id"],
                    "specKind": existing["spec_kind"],
                    "title": existing["title"],
                    "cost": existing["cost"],
                    "status": existing["status"],
                    "report": json.loads(existing["report"]),
                    "pdfUrl": f"/api/agent/materials/{existing['id']}/file/pdf",
                    "previewUrl": f"/api/agent/materials/{existing['id']}/file/preview",
                    "guideUrl": f"/api/agent/materials/{existing['id']}/file/guide",
                    "created": existing["created"],
                }
                cid = existing["conversation"]
                conv_detail = detail(c, cid, t) if cid else None
                credits_left = c.execute("SELECT credits FROM merchant WHERE id=?", (t,)).fetchone()[0]
                return jsonify(material=mat, conversation=conv_detail, credits=credits_left)

            spec = print_material.get_spec(c, payload["specId"])
            if not spec:
                raise ValueError("物料规格已停用。")
            asset_path = material_photo(c, t, payload["params"])
            qr_asset_id = payload["params"].get("qrAsset") or ""
            qr_asset_path = None
            if qr_asset_id:
                qrow = owner(c, "asset", qr_asset_id, t)
                qr_asset_path = DATA / t / "assets" / qrow["id"] / "original.png"
            wallet.reserve_production(c, t, job_ref, cost)

        try:
            result = print_material.generate_material(
                t, spec, payload["params"], asset_path=asset_path, qr_asset_path=qr_asset_path, material_id=mid
            )
            with db(True) as c:
                wallet.settle_production(c, t, job_ref, cost, f"线下制作物料 · {spec['name']}")
                ts = now()
                c.execute(
                    """INSERT INTO offline_material(
                        id, tenant, conversation, request_key, spec_kind, title, params, report,
                        pdf_path, preview_path, guide_preview_path, cost, status, created
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        result["id"],
                        t,
                        cid,
                        req_key,
                        spec["kind"],
                        payload["params"]["title"],
                        dump(payload["params"]),
                        dump(result["report"]),
                        result["pdfPath"],
                        result["previewPath"],
                        result["guidePreviewPath"],
                        cost,
                        "delivered",
                        ts,
                    ),
                )
                mat = {
                    "id": result["id"],
                    "specKind": spec["kind"],
                    "title": payload["params"]["title"],
                    "cost": cost,
                    "status": "delivered",
                    "report": result["report"],
                    "pdfUrl": f"/api/agent/materials/{result['id']}/file/pdf",
                    "previewUrl": f"/api/agent/materials/{result['id']}/file/preview",
                    "guideUrl": f"/api/agent/materials/{result['id']}/file/guide",
                    "created": ts,
                }
                conv_detail = None
                if cid:
                    message(c, cid, "assistant", "material_result", {"material": mat})
                    conv_detail = detail(c, cid, t)
                credits_left = c.execute("SELECT credits FROM merchant WHERE id=?", (t,)).fetchone()[0]
                return jsonify(material=mat, conversation=conv_detail, credits=credits_left)
        except BaseException:
            with db(True) as c:
                wallet.finish(c, t, job_ref, False)
            shutil.rmtree(DATA / t / "materials" / mid, ignore_errors=True)
            raise

    @app.get("/api/agent/materials/<mid>/file/<kind>")
    def agent_material_file(mid, kind):
        t = tenant()
        if kind not in ("pdf", "preview", "guide"):
            abort(404)
        with db() as c:
            row = c.execute(
                "SELECT * FROM offline_material WHERE id=? AND tenant=?", (mid, t)
            ).fetchone()
            if not row:
                abort(404, description="物料文件不存在或无权访问。")
            col = {"pdf": "pdf_path", "preview": "preview_path", "guide": "guide_preview_path"}[kind]
            path = row[col]
        if not path or not os.path.isfile(path):
            abort(404)
        if kind == "pdf":
            return send_file(
                path,
                mimetype="application/pdf",
                as_attachment=True,
                download_name=os.path.basename(path),
            )
        return send_file(path, mimetype="image/png")

    @app.get("/api/agent/capabilities")
    def agent_capabilities():
        tenant()
        with db() as c:
            return jsonify(capabilities=planner.capability_registry(c))

    @app.get("/api/agent/conversations/<cid>/context")
    def agent_context(cid):
        t = tenant()
        q = request.args.get("q", "")
        with db() as c:
            conv = conversation(c, cid, t)
            return jsonify(
                context_memory.build_context_packet(c, t, conv, question=q, write_summary=False)
            )

    @app.post("/api/agent/projects")
    def agent_project():
        t, title, pid = (
            tenant(),
            checked_text(body().get("title"), 60, "项目名称"),
            ident(),
        )
        with db(True) as c:
            c.execute("INSERT INTO agent_project VALUES(?,?,?)", (pid, t, title))
        return jsonify(id=pid, title=title)

    def reminder_state(t, pref):
        # One inbox item per workspace and Beijing day. Offline clients catch up
        # on their next visit. Reading never acknowledges another device's item.
        moment = business_todos.current_time()
        day = moment.date().isoformat()
        due = (pref["dailyReminder"] and pref.get("dailySeen") != day
               and moment.strftime("%H:%M") >= pref["reminderTime"])
        return dict(workspace=t, channel="in_app", day=day, due=due,
                    dailyReminder=pref["dailyReminder"], reminderTime=pref["reminderTime"],
                    festivalReminder=pref["festivalReminder"], subscribeTemplateIds=[])

    @app.get("/api/agent/reminders")
    def read_reminder():
        t = tenant()
        with db() as c:
            return jsonify(reminder_state(t, preferences(c, t)))

    @app.post("/api/agent/reminders/seen")
    def acknowledge_reminder():
        t, v = tenant(), body()
        if v.get("workspace") != t:
            abort(409, description="工作空间已切换，请刷新。")
        with db(True) as c:
            current = reminder_state(t, preferences(c, t))
            if current["day"] != v.get("day"):
                abort(409, description="日期已变化，请刷新后查看今天的提醒。")
            if current["due"]:
                c.execute("UPDATE agent_preferences SET daily_seen=? WHERE tenant=?", (current["day"], t))
            return jsonify(reminder_state(t, preferences(c, t)))

    @app.post("/api/agent/preferences")
    def agent_preferences():
        t, v = tenant(), body()
        with db(True) as c:
            cur = preferences(c, t)
            weeks = v.get("weeks", cur["weeks"])
            if type(weeks) is not int or not 0 <= weeks <= 4:
                raise ValueError("请选择推荐间隔。")
            if v.get("workspace", t) != t:
                abort(409, description="工作空间已切换，请刷新。")
            daily_rem = v.get("dailyReminder", cur["dailyReminder"])
            fest_rem = v.get("festivalReminder", cur["festivalReminder"])
            if type(daily_rem) is not bool or type(fest_rem) is not bool:
                raise ValueError("请选择是否开启提醒。")
            rem_time = v.get("reminderTime", cur["reminderTime"])
            if not isinstance(rem_time, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", rem_time):
                raise ValueError("请选择有效的提醒时间（如 08:30）。")
            c.execute(
                """INSERT INTO agent_preferences(tenant,weeks,last_sent,daily_reminder,reminder_time,festival_reminder)
                   VALUES(?,?,NULL,?,?,?)
                   ON CONFLICT(tenant) DO UPDATE SET
                     weeks=excluded.weeks,
                     daily_reminder=excluded.daily_reminder,
                     reminder_time=excluded.reminder_time,
                     festival_reminder=excluded.festival_reminder""",
                (t, weeks, int(daily_rem), rem_time, int(fest_rem)),
            )
            return jsonify(weeks=weeks, **reminder_state(t, preferences(c, t)))

    @app.post("/api/agent/conversations")
    def agent_create():
        t, v = tenant(), body()
        with db(True) as c:
            cid = new_conversation(c, t, project_for(c, t, v.get("project")))
            suggestion_list(c, services, t, cid, automatic=True)
            return jsonify(detail(c, cid, t))

    @app.post("/api/agent/conversations/<cid>/visit")
    def agent_visit(cid):
        t = tenant()
        with db(True) as c:
            conversation(c, cid, t)
            suggestion_list(c, services, t, cid, automatic=True)
            return jsonify(detail(c, cid, t))

    @app.route("/api/agent/conversations/<cid>", methods=["GET", "DELETE"])
    def agent_conversation(cid):
        t = tenant()
        with db(request.method == "DELETE") as c:
            conversation(c, cid, t)
            if request.method == "DELETE":
                c.execute("UPDATE conversation SET archived=1 WHERE id=?", (cid,))
                return jsonify(archived=True)
            return jsonify(detail(c, cid, t))

    @app.get("/api/agent/conversations/<cid>/messages")
    def agent_messages(cid):
        t = tenant()
        with db() as c:
            conversation(c, cid, t)
            after = request.args.get("after", 0, type=int)
            return jsonify(
                messages=[
                    dict(
                        seq=r["seq"],
                        role=r["role"],
                        kind=r["kind"],
                        **json.loads(r["content"]),
                    )
                    for r in c.execute(
                        "SELECT * FROM agent_message WHERE conversation=? AND seq>? ORDER BY seq LIMIT 200",
                        (cid, after),
                    )
                ]
            )

    def _checked_expiry(raw):
        if raw in (None, ""):
            return None
        if not isinstance(raw, str) or len(raw) != 10:
            raise ValueError("有效期格式应为 YYYY-MM-DD。")
        try:
            dt.date.fromisoformat(raw)
        except ValueError:
            raise ValueError("有效期格式应为 YYYY-MM-DD。")
        return raw

    @app.route("/api/agent/memory", methods=["GET", "POST"])
    def agent_memory():
        t, v = tenant(), body()
        with db(request.method == "POST") as c:
            project = project_for(c, t, v.get("project") or request.args.get("project"))
            if request.method == "GET":
                return jsonify(entries=memory_rows(c, t, project))
            name = checked_text(v.get("name"), 60, "记忆名称")
            industry = shop_stories.source_industry(c, t, name)
            value = checked_text(v.get("value"), 240, "记忆内容")
            kind = v.get("kind", "fact")
            if kind not in ("fact", "preference", "asset"):
                raise ValueError("记忆类别无效。")
            redacted = 0
            if kind == "asset":
                owner(c, "asset", value, t)
            else:
                value, redacted = context_memory.redact_sensitive(value)
            if name == shop_stories.NAME:
                name = shop_stories.manual_name(c, t, industry, value) if not project else shop_stories.memory_name({"industry": industry})
                if not name:
                    abort(409, description="已有这条特色，请打开原条目核对。")
            expires_at = _checked_expiry(v.get("expiresAt"))
            if c.execute(
                "SELECT 1 FROM agent_memory WHERE tenant=? AND project=? AND name=?",
                (t, project or "", name),
            ).fetchone():
                abort(409, description="已有同名记忆，请打开原条目确认修改。")
            mid = ident()
            c.execute(
                """INSERT INTO agent_memory(id,tenant,project,name,value,kind,active,version,updated,status,expires_at,origin,source_industry)
                   VALUES(?,?,?,?,?,?,1,1,?,'confirmed',?,'manual',?)""",
                (mid, t, project or "", name, value, kind, now(), expires_at, industry),
            )
            context_memory.record_journal(
                c,
                t,
                mid,
                "create",
                before=None,
                after=dict(
                    id=mid,
                    project=project or "",
                    name=name,
                    value=value,
                    kind=kind,
                    active=1,
                    version=1,
                    status="confirmed",
                    expires_at=expires_at,
                    origin="manual", source_industry=industry,
                ),
                reason="手动添加记忆",
            )
            invalidate_summaries(c, t, project)
            return jsonify(id=mid, version=1, redacted=redacted)

    @app.post("/api/agent/memory/<mid>/delete")  # wx.request DELETE may drop JSON body.
    @app.post("/api/agent/memory/<mid>/edit")  # wx.request has no PATCH method.
    @app.route("/api/agent/memory/<mid>", methods=["GET", "PATCH", "DELETE"])
    def agent_memory_item(mid):
        t, v = tenant(), body()
        deleting = request.method == "DELETE" or request.path.endswith("/delete")
        with db(request.method != "GET") as c:
            row = owner(c, "agent_memory", mid, t)
            if request.method == "GET":
                return jsonify(dict(row))
            if v.get("version") != row["version"]:
                abort(409, description="记忆已更新，请重新查看。")
            before = context_memory._snapshot(row)
            if deleting:
                context_memory.record_journal(
                    c, t, mid, "delete", before=before, after=None, reason="手动删除记忆"
                )
                c.execute("DELETE FROM agent_memory WHERE id=?", (mid,))
                invalidate_summaries(c, t, row["project"] or None)
            else:
                value = checked_text(v.get("value", row["value"]), 240, "记忆内容")
                if row["kind"] == "asset":
                    owner(c, "asset", value, t)
                else:
                    value, _ = context_memory.redact_sensitive(value)
                active = v.get("active", bool(row["active"]))
                if type(active) is not bool:
                    raise ValueError("请选择是否启用。")
                if shop_stories.is_habit(row["name"]) and active:
                    profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                    if (not shop_stories.belongs(dict(row), profile) or row["project"]
                            or daily_assistant.infer_role(profile) not in ("store_owner", "solo_advisor")):
                        abort(409, description="请回到原门店核对这条记忆。")
                    if not shop_stories.valid_memory(row["name"], value.rstrip("。")):
                        raise ValueError("请用自己的话核对这条记忆，去掉姓名、金额和临时条件。")
                status = v.get("status", row["status"] or "confirmed")
                if status not in ("candidate", "confirmed", "expired", "revoked"):
                    raise ValueError("记忆状态无效。")
                expires_at = (
                    _checked_expiry(v["expiresAt"])
                    if "expiresAt" in v
                    else row["expires_at"]
                )
                c.execute(
                    """UPDATE agent_memory SET value=?,active=?,status=?,expires_at=?,
                       version=version+1,updated=? WHERE id=?""",
                    (value, active, status, expires_at, now(), mid),
                )
                after = dict(
                    before,
                    value=value,
                    active=int(active),
                    status=status,
                    expires_at=expires_at,
                    version=before["version"] + 1,
                )
                context_memory.record_journal(
                    c, t, mid, "update", before=before, after=after, reason="手动修改记忆"
                )
                invalidate_summaries(c, t, row["project"] or None)
            return jsonify(ok=True)

    @app.post("/api/agent/memory/<mid>/confirm")
    def agent_memory_confirm(mid):
        t, v = tenant(), body()
        with db(True) as c:
            row = owner(c, "agent_memory", mid, t)
            if v.get("version") is not None and v.get("version") != row["version"]:
                abort(409, description="记忆已更新，请重新查看。")
            if shop_stories.is_habit(row["name"]):
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                if (row["project"] or not shop_stories.belongs(dict(row), profile)
                        or daily_assistant.infer_role(profile) not in ("store_owner", "solo_advisor")
                        or not shop_stories.enabled(c)):
                    abort(409, description="当前门店或身份已变化，请重新核对。")
                if row["status"] != "candidate" or v.get("version") != row["version"]:
                    abort(409, description="本店特色已变化，请重新核对。")
                source = shop_stories.source_card(c, t, row)
                if not shop_stories.live_source(c, t, source.get("derivedFrom")):
                    abort(409, description="原做法已变更，请重新核对。")
                if not shop_stories.valid_memory(row["name"], row["value"]):
                    raise ValueError("请核对平时能做到的具体动作。")
            before = context_memory._snapshot(row)
            c.execute(
                """UPDATE agent_memory SET status='confirmed',active=1,version=version+1,updated=?
                   WHERE id=?""",
                (now(), mid),
            )
            after = dict(before, status="confirmed", active=1, version=before["version"] + 1)
            context_memory.record_journal(
                c, t, mid, "confirm", before=before, after=after, reason="确认候选记忆"
            )
            invalidate_summaries(c, t, row["project"] or None)
            return jsonify(ok=True, id=mid, version=row["version"] + 1)

    @app.post("/api/agent/memory/<mid>/dismiss")
    def agent_memory_dismiss(mid):
        t, v = tenant(), body()
        with db(True) as c:
            row = owner(c, "agent_memory", mid, t)
            if v.get("version") is not None and v.get("version") != row["version"]:
                abort(409, description="记忆已更新，请重新查看。")
            before = context_memory._snapshot(row)
            context_memory.record_journal(
                c, t, mid, "dismiss", before=before, after=None, reason="忽略候选记忆"
            )
            c.execute("DELETE FROM agent_memory WHERE id=?", (mid,))
            invalidate_summaries(c, t, row["project"] or None)
            return jsonify(ok=True)

    @app.get("/api/agent/memory/journal")
    def agent_memory_journal():
        t = tenant()
        try:
            limit = int(request.args.get("limit", 30))
        except ValueError:
            limit = 30
        with db() as c:
            return jsonify(entries=context_memory.list_journal(c, t, limit=limit))

    @app.post("/api/agent/memory/journal/<jid>/undo")
    def agent_memory_undo(jid):
        t = tenant()
        with db(True) as c:
            try:
                result = context_memory.undo_journal_entry(c, t, jid)
            except KeyError as exc:
                abort(404, description=exc.args[0])
            return jsonify(result)

    @app.post("/api/agent/memory/consolidate")
    def agent_memory_consolidate():
        t, v = tenant(), body()
        with db(True) as c:
            project = project_for(c, t, v.get("project"))
            result = context_memory.consolidate_memories(c, t, project=project or "")
            return jsonify(result)

    def answer(c, t, cid, v):
        conv = conversation(c, cid, t)
        text = checked_text(v.get("text"), 1200, "消息")
        key = checked_text(v.get("requestKey"), 90, "请求标识")
        old = c.execute(
            "SELECT seq,content FROM agent_message WHERE conversation=? AND request_key=?",
            (cid, key),
        ).fetchone()
        if old:
            pending = c.execute(
                "SELECT user_seq FROM agent_consult_request WHERE user_seq=? AND tenant=?", (old["seq"], t),
            ).fetchone()
            if pending:
                return cid, {"consult": old["seq"]}
            saved = json.loads(old["content"])
            if saved.get("qa"):
                return saved.get("target", cid), {"qa": saved["qa"]}
            return saved.get("target", cid), saved.get("prepare") or saved.get(
                "discussion"
            )
        target = cid
        action = v.get("action", "send")
        if action not in (
            "send",
            "new",
            "here",
            "branch",
            "revise",
            "topics",
            "select",
            "refresh",
        ):
            raise ValueError("消息操作无效。")
        options = v.get("options", {})
        if not isinstance(options, dict):
            raise ValueError("创作选项格式无效。")
        task = None
        if v.get("task"):
            task = owner(c, "agent_task", v["task"], t)
            if task["conversation"] != cid:
                abort(404)
            check_revision(task, v.get("revision"))
        else:
            task = c.execute(
                "SELECT * FROM agent_task WHERE conversation=? ORDER BY rowid DESC LIMIT 1",
                (cid,),
            ).fetchone()
        ordinal = planner.ordinal(text)
        idx = v.get("index", ordinal)
        last = c.execute(
            "SELECT * FROM agent_message WHERE conversation=? AND role='assistant' ORDER BY seq DESC LIMIT 1",
            (cid,),
        ).fetchone()

        def record(**extra):
            asset = options.get("asset")
            if asset:
                if not isinstance(asset, str):
                    raise ValueError("素材标识无效。")
                owner(c, "asset", asset, t)
                extra["asset"] = asset
            message(c, cid, "user", "text", dict(text=text, **extra), key)
            return c.execute("SELECT last_insert_rowid()").fetchone()[0]

        profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])

        def queue_qa(category, mode=""):
            user_seq = record()
            context_memory.propose_candidates(c, t, conv["project"], text, source_seq=user_seq)
            if category == "general_qa":
                learn(c, t, conv["project"], profile, text, user_seq)
            message(
                c,
                cid,
                "assistant",
                "qa_pending",
                {"category": category, "mode": mode, "question": text, "text": "正在整理回复…"},
            )
            qa_seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.execute(
                "UPDATE agent_message SET content=? WHERE conversation=? AND request_key=?",
                (dump({"text": text, "qa": qa_seq}), cid, key),
            )
            return cid, {"qa": qa_seq}

        if action == "send" and not options.get("asset") and audit_requested(text):
            return cid, {"consult": record_audit(c, t, cid, text, key)}

        if action == "send" and (design := design_methods.review_request(text, options.get("kind"))):
            return cid, {"consult": record_design(c, t, cid, text, key, design, options.get("asset"))}

        command = text.rstrip("，,。.!！?？ ")
        if action == "send" and (
            (context_memory.EXPLICIT_REMEMBER.match(text.strip()) and not business_actions.TODO.search(text))
            or context_memory.EXPLICIT_FORGET.match(text.strip())
        ):
            user_seq = record()
            reply_text = context_memory.handle_memory_command(
                c, t, conv["project"], text, source_seq=user_seq
            )
            if reply_text:
                message(c, cid, "assistant", "text", {"text": reply_text})
                return cid, None
        if action == "send" and not any(
            options.get(k) for k in ("asset", "references", "kind", "workRef", "topicId")
        ):
            has_open_task = bool(
                task
                and task["status"]
                in ("waiting_input", "waiting_copy", "waiting_script", "quoted")
            )
            industry = profile.get("industry") or ""
            previous = None
            if not has_open_task and last and last["kind"] == "consult":
                previous = json.loads(last["content"]).get("card") or {}
                if branch := sales_dialogue.replay_branch(previous, text, industry):
                    record()
                    message(c, cid, "assistant", "consult", dict(mode="sales_coach", card=branch, recalled=[]))
                    return cid, None
            decision = None
            if not has_open_task and not intent_router.is_explicit_production(text):
                decision = daily_assistant.shop_decision(c, t, profile, text, previous=previous) or operating_choices.decide(text, profile, previous)
            routed = (dict(intent="fast_consult", mode=decision["mode"]) if decision else
                      intent_router.route_message(text, has_active_task=has_open_task, industry=industry, previous_sales=previous))
            if (not decision and not has_open_task and routed["intent"] in ("unknown", "general_qa")
                    and not re.search(r"[？?]|怎么办|帮我|怎么|为什么|记住|给我|写一|做一", text)
                    and shop_stories.observed(profile, text)):
                if notes := learn(c, t, conv["project"], profile, text, None):
                    seq = record(privateStory=True)
                    c.executemany("UPDATE agent_memory SET source_message_id=? WHERE id=? AND tenant=?",
                                  [(seq, item["id"], t) for item in notes])
                    message(c, cid, "assistant", "text", dict(privateStory=True,
                            text="从刚才的话里找到了这些线索，选你愿意留给以后写内容的就好。\n" +
                            "\n".join("· " + note["value"] for note in notes)))
                    return cid, None
            if routed["intent"] == "memory_remember" and routed.get("payload"):
                user_seq = record()
                reply_text = context_memory.handle_memory_command(
                    c, t, conv["project"], "记住：" + routed["payload"], source_seq=user_seq
                )
                if reply_text:
                    message(c, cid, "assistant", "text", {"text": reply_text})
                    return cid, None
            elif routed["intent"] == "memory_forget" and routed.get("payload"):
                user_seq = record()
                reply_text = context_memory.handle_memory_command(
                    c, t, conv["project"], "忘掉：" + routed["payload"], source_seq=user_seq
                )
                if reply_text:
                    message(c, cid, "assistant", "text", {"text": reply_text})
                    return cid, None
            elif routed["intent"] in ("account_help", "work_status", "out_of_scope", "general_qa"):
                return queue_qa(routed["intent"], routed.get("mode") or "")
            elif (
                routed["intent"] == "production"
                and routed.get("materialKind")
                and not has_open_task
            ):
                mat_kind = routed["materialKind"]
                clean_title = re.sub(
                    r"^(?:请|帮我|给我|我要|想)?(?:做张|做个|生成|出张|设计|印个|打个)?(?:一张|一个)?",
                    "",
                    text,
                ).strip()
                if len(clean_title) < 2 or len(clean_title) > 36:
                    subject = daily_assistant.subject_phrase(
                        profile.get("industry", ""), profile.get("product", ""), daily_assistant.infer_role(profile)
                    ) or "门店活动"
                    clean_title = (
                        f"{subject} · 立定跳远赢折扣"
                        if mat_kind == "floor_sticker"
                        else f"{subject} · 到店体验"
                    )
                q_res = _quote_offline_material(
                    c,
                    t,
                    {
                        "specKind": mat_kind,
                        "title": clean_title,
                        "subtitle": "",
                        "details": text,
                    },
                )
                record()
                message(c, cid, "assistant", "material_quote", {"quote": q_res})
                c.execute(
                    "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                    ((q_res["spec"]["name"] + " · " + q_res["preflight"]["title"])[:28], cid),
                )
                return cid, None
            elif routed["intent"] == "content_plan" and not has_open_task:
                daily_assistant.consume_consult(c, t)
                days = int(routed.get("days") or 7)
                if days not in (3, 7, 30):
                    days = 7
                plan = daily_assistant.create_content_plan(c, t, profile, days=days, focus=text)
                record()
                message(c, cid, "assistant", "content_plan", {"planId": plan["id"], "plan": plan})
                c.execute(
                    "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                    (plan["title"][:28], cid),
                )
                return cid, {"contentPlan": plan, "profile": profile, "focus": text}
            elif (
                routed["intent"] == "fast_consult"
                and routed.get("mode")
                and not has_open_task
            ) or (
                routed["intent"] == "unknown"
                and not has_open_task
                and not agent_dialogue.DISCUSS.search(text)
                and intent_router.infer_everyday_consult_mode(text)
            ):
                consult_mode = (
                    routed.get("mode")
                    if routed["intent"] == "fast_consult"
                    else intent_router.infer_everyday_consult_mode(text)
                )
                fmt = routed.get("visualFormat")
                if fmt and last and re.search(r"这[个张段条些份]|刚才|上[面述]|前面|上一[条张]", text):
                    previous = json.loads(last["content"])
                    source = previous.get("card") or (previous.get("knowledgeCard") or {}).get("sourceCard")
                    if source and source.get("mode") == "knowledge":
                        if fmt == knowledge_visuals.ANIMATION:
                            # Store the task id on the user message so retries resume planning.
                            seq = record()
                            tid = start_knowledge_film(c, t, cid, source)
                            c.execute("UPDATE agent_message SET content=? WHERE seq=?", (dump(dict(text=text, prepare=tid)), seq))
                            return cid, tid
                        seq = record()
                        theme = knowledge_visuals.default_theme(fmt, text)
                        oid, cost = knowledge_orders.prepare(c, t, cid, source, fmt, profile, theme, f"message:{seq}")
                        return cid, None if cost else {"knowledgeImage": oid}
                units = consultation_units(c, t, text, decision)
                _, recalled = context_memory.select_memories(
                    c, t, conv["project"], text, limit=5
                )
                context_memory.touch_memories(c, [r["id"] for r in recalled])
                private_story = (decision or {}).get("privateStory")
                user_seq = record(privateStory=True) if private_story else record()
                merchant_action = business_actions.intent(text)
                if not private_story and not business_actions.TODO.search(text) and not (
                    merchant_action and merchant_action[0] in business_playbooks.CASES
                ):
                    context_memory.propose_candidates(
                        c, t, conv["project"], text, source_seq=user_seq
                    )
                queue_consult(c, t, cid, user_seq, {
                    "mode": consult_mode, "query": text, "profile": profile,
                    "recalled": recalled, "routedBy": routed.get("source", "fast"),
                    "consultUnits": units, "decision": decision,
                    "visualFormat": routed.get("visualFormat"),
                })
                return cid, {"consult": user_seq}
        if (action == "send" and task and task["status"] == "quoted"
                and re.fullmatch(r"(?:请|帮我)?(?:确认制作|开始制作|确认扣积分|确认扣款|确认)", command)):
            record()
            message(c, cid, "assistant", "text",
                    {"text": f"本次制作需要 {task['cost']} 积分。请在任务卡上点「确认制作」。"})
            return cid, None
        waiting_early = bool(task and not task["run"] and task["status"] != "cancelled")
        has_explicit_opts_early = bool(
            v.get("workRef")
            or any(options.get(k) for k in ("asset", "references", "kind", "workRef", "topicId"))
        )
        if (
            action == "send"
            and waiting_early
            and not has_explicit_opts_early
            and command not in ("你好", "您好", "在吗")
            and intent_router.is_active_task_question(text, task["status"])
        ):
            return queue_qa("general_qa", "active_task_question")
        if action == "send" and (
            agent_dialogue.DISCUSS.search(text) or command in ("你好", "您好", "在吗")
        ):
            user_seq = record()
            if command in ("你好", "您好", "在吗"):
                message(
                    c,
                    cid,
                    "assistant",
                    "text",
                    {"text": "你好！今天想为店里推广什么？"},
                )
                context_memory.compact_conversation(c, t, cid)
                return cid, None
            context_memory.propose_candidates(c, t, conv["project"], text, source_seq=user_seq)
            learn(c, t, conv["project"], profile, text, user_seq)
            message(
                c,
                cid,
                "assistant",
                "discussion",
                {"question": text, "text": "正在整理建议…"},
            )
            seq = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            c.execute(
                "UPDATE agent_message SET content=? WHERE conversation=? AND request_key=?",
                (dump({"text": text, "discussion": seq}), cid, key),
            )
            return cid, seq
        if action == "topics" or command in ("本周推荐", "本周灵感", "推荐几个主题"):
            record()
            suggestion_list(c, services, t, cid)
            return cid, None
        if action == "select" or (
            ordinal is not None
            and task
            and (
                task["status"] == "waiting_copy"
                or (task["status"] == "quoted" and json.loads(task["options"]))
            )
            and last
            and last["kind"] != "topics"
        ):
            if not task:
                raise ValueError("请先选择任务。")
            select_copy(c, task, idx)
            record()
            message(
                c,
                cid,
                "assistant",
                "text",
                {"text": "文案已选定，核对无误后点下方「确认制作」就可以开始。"},
            )
            return cid, None
        if ordinal is not None and last and last["kind"] == "topics":
            items = json.loads(last["content"])["items"]
            if ordinal >= len(items):
                raise ValueError("请从上方推荐主题中选择。")
            item = items[ordinal]
            options = {**options, "topicId": item["topicId"]}
            brief = item["brief"]
            action = "new"
        else:
            brief = text
        if action == "send" and re.search(
            r"^(?:查看|看看|告诉我|复述|现在|我选的|刚才选的).*(?:文案|进度|规格|任务|画幅|选了什么)|^(?:进度|任务状态|选的文案)[？?]?$",
            text,
        ):
            record()
            if task:
                card = task_view(c, services, task)
                answer_text = " · ".join(
                    [
                        planner.KINDS[card["kind"]],
                        ":".join(map(str, planner.RATIOS[card["ratio"]])),
                    ]
                    + card["deliveries"]
                )
                if card.get("locked"):
                    answer_text += "\n" + "\n".join(
                        s for s in card["locked"].values() if s
                    )
                message(
                    c,
                    cid,
                    "assistant",
                    "text",
                    {"text": answer_text + "\n制作状态见本对话的任务卡。"},
                )
            else:
                message(
                    c, cid, "assistant", "text", {"text": "这段对话还没有创作任务。"}
                )
            return cid, None
        if action == "send" and re.search(
            r"你.{0,3}记得|店铺资料|有哪些记忆|记住了什么|项目资料|商家资料", text
        ):
            record()
            values, profile = planner.assemble(c, t, conv["project"], {})
            lines = [
                str(profile[k])
                for k in ("name", "industry", "product", "facts", "tone", "city")
                if profile.get(k)
            ]
            if values.get("asset"):
                lines.append("已关联项目或商家的共享素材。")
            message(
                c,
                cid,
                "assistant",
                "text",
                {
                    "text": "\n".join(lines)
                    or "还没有已确认的资料。可以在「助理记忆」中添加。"
                },
            )
            return cid, None
        if action == "send" and (
            re.search(r"昨天那张|上次那张|之前那张|以前那张", text)
            or (not task and "照这个再做" in text)
        ):
            record()
            matches = [
                dict(id=r["id"], version=r["current"], label=r["label"])
                for r in c.execute(
                    """SELECT w.id,w.current,COALESCE(NULLIF(json_extract(v.copy,'$.title'),''),'历史作品') label
                   FROM work w JOIN version v ON v.work=w.id AND v.n=w.current WHERE w.tenant=?
                   AND NOT EXISTS(SELECT 1 FROM work_trash h WHERE h.work=w.id) ORDER BY w.created DESC,w.rowid DESC LIMIT 12""",
                    (t,),
                )
            ]
            message(
                c,
                cid,
                "assistant",
                "pick_work",
                {
                    "text": "选出要沿用的作品，再告诉我想改哪里。"
                    if matches
                    else "还没有已保存的作品。",
                    "instruction": text,
                    "items": matches,
                    "needsInstruction": True,
                },
            )
            return cid, None
        if action == "send" and re.fullmatch(
            r"再来一个[。！!？?]?|再做一个[。！!？?]?", text
        ):
            record()
            message(
                c,
                cid,
                "assistant",
                "text",
                {
                    "text": "想沿用哪份作品？可以打开对应成品的「照这个再做」，也可以告诉我新的创作主题。"
                },
            )
            return cid, None
        previous = json.loads(task["input"]) if task else {}
        waiting = task and not task["run"] and task["status"] != "cancelled"
        has_explicit_opts = bool(
            v.get("workRef")
            or any(options.get(k) for k in ("asset", "references", "kind", "workRef", "topicId"))
        )
        if action == "send" and waiting and not has_explicit_opts:
            if intent_router.is_active_task_question(text, task["status"]):
                return queue_qa("general_qa", "active_task_question")
        is_completed_run_edit = bool(
            not v.get("workRef")
            and action == "send"
            and task
            and task["run"]
            and (
                wenan.wants_additions(text)
                or re.search(
                    r"换一张|换张图|换图|太长|短一点|精简|缩短|换个创意|改[成为]|修改|排版|照这个再做|片尾|结尾.*(?:口吻|读法)|H3.*背景|背景.*H3",
                    text,
                    re.I,
                )
            )
        )
        if (
            action == "send"
            and not waiting
            and not has_explicit_opts
            and not is_completed_run_edit
            and not intent_router.is_explicit_production(text)
        ):
            return queue_qa("general_qa", "ambiguous")
        kind = planner.explicit_kind(text)
        switch = previous and (
            kind
            and kind != previous["kind"]
            or any(a in text and a not in previous["brief"] for a in planner.ANGLES)
        )
        if (
            action == "send"
            and switch
            and not ordinal
            and not re.search(r"改成|改为|换成", text)
        ):
            record()
            message(c, cid, "assistant", "switch", {"text": text, "options": options})
            return cid, None
        if action == "branch":
            target = new_conversation(c, t, conv["project"])
        revise = action in ("revise", "refresh") or (action == "send" and waiting)
        if revise and not waiting:
            abort(409, description="这份任务已提交或取消，请新建任务。")
        if (
            revise
            and task["status"] == "waiting_copy"
            and planner.DELEGATE.search(text)
            and json.loads(task["options"])
        ):
            select_copy(c, task, 0)
            record()
            message(
                c,
                cid,
                "assistant",
                "text",
                {"text": "已采用第一组复核文案。请确认制作积分。"},
            )
            return cid, None
        ref = v.get("workRef")
        if (
            not ref
            and action == "send"
            and task
            and task["run"]
            and (wenan.wants_additions(text) or re.search(
                r"换一张|换张图|换图|太长|短一点|精简|缩短|换个创意|改[成为]|修改|排版|照这个再做|片尾|结尾.*(?:口吻|读法)|H3.*背景|背景.*H3",
                text, re.I,
            ))
        ):
            items = [
                i
                for i in task_view(c, services, task).get("items", [])
                if i["state"] == "complete"
            ]
            visuals = [i for i in items if i["kind"] != "copy"]
            targets = visuals or items
            if len(targets) == 1:
                chosen = targets[0]
                job = owner(c, "job", chosen["job"], t)
                ref = dict(id=chosen["work"], version=job["version"])
            else:
                record()
                message(
                    c,
                    cid,
                    "assistant",
                    "pick_work",
                    {
                        "text": "想改哪份作品？请选定成品。",
                        "instruction": text,
                        "items": [
                            dict(
                                id=i["work"],
                                label=i["label"],
                                version=owner(c, "job", i["job"], t)["version"],
                            )
                            for i in targets
                        ],
                    },
                )
                return cid, None
        new_locked = task["locked"] if revise and task else None
        if ref:
            if not isinstance(ref, dict) or type(ref.get("version")) is not int:
                raise ValueError("请选择原作品及版本。")
            original = owner(c, "work", ref.get("id"), t)
            base = c.execute(
                "SELECT spec FROM version WHERE work=? AND n=?",
                (original["id"], ref["version"]),
            ).fetchone()
            if not base:
                abort(404)
            spec = json.loads(base[0])
            values = dict(
                brief=text,
                kind=original["kind"],
                ratio=spec["ratio"],
                workRef={"id": original["id"], "version": ref["version"]},
                edit=planner.revision_request(text, ref["version"]),
            )
            revise = False
        elif action == "refresh":
            values = previous
        elif revise and previous.get("workRef"):
            values = {
                **previous,
                "brief": brief,
                "edit": planner.revision_request(brief, previous["workRef"]["version"]),
            }
        else:
            if (revise and task["status"] == "waiting_input" and json.loads(task["brief"] or "{}").get("awaitingTitle")
                    and not options.get("asset") and not options.get("ownCopy")
                    and not planner.OWN_COPY.search(brief) and not LOCKED.search(brief)):
                options = {**options, "ownCopy": brief}
            locked = json.loads(task["locked"]) if revise and task["locked"] else None
            corrected = revise and planner.correct_price(previous, locked, brief)
            copy_action = None
            if corrected and locked:
                new_locked = dump(locked)
            elif revise and options.get("ownCopy"):
                new_locked = None
            elif revise:
                copy_action, updated_locked = planner.apply_copy_revision(
                    previous, locked, brief
                )
                if copy_action == "updated" and updated_locked is not None:
                    new_locked = dump(updated_locked)
                elif copy_action in ("reset", "replace"):
                    new_locked = None
            values = planner.task_input(
                "" if (corrected or copy_action in ("updated", "replace")) else brief,
                options,
                previous if revise else None,
            )
        tid = task["id"] if revise else ident()
        user_seq = record(target=target, prepare=tid)
        if action in ("send", "new", "here"):
            context_memory.propose_candidates(c, t, conv["project"], text, source_seq=user_seq)
        context_memory.compact_conversation(c, t, target)
        if target != cid:
            message(c, target, "user", "text", {"text": text})
        if revise:
            # A new quote is required for every changed spec. Keep the selected copy across layout changes.
            c.execute(
                """UPDATE agent_task SET revision=revision+1,status='planning',input=?,quote=NULL,quote_id=NULL,
                cost=NULL,options='[]',note='',brief='{}',locked=? WHERE id=?""",
                (dump(values), new_locked, tid),
            )
        else:
            c.execute(
                "INSERT INTO agent_task(id,tenant,conversation,revision,status,input,created) VALUES(?,?,?,1,'planning',?,?)",
                (tid, t, target, dump(values), now()),
            )
            c.execute(
                "UPDATE conversation SET title=? WHERE id=? AND title='新对话'",
                (brief[:28], target),
            )
        message(c, target, "assistant", "task", {"task": tid})
        event(c, owner(c, "agent_task", tid, t), "planning", {})
        return target, tid

    @app.post("/api/agent/conversations/<cid>/messages")
    def agent_send(cid):
        t, v = tenant(), body()
        with db(True) as c:
            target, tid = answer(c, t, cid, v)
        if isinstance(tid, dict) and "contentPlan" in tid:
            daily_assistant.finish_content_plan(t, tid["contentPlan"], tid["profile"], tid["focus"])
        elif isinstance(tid, dict) and "consult" in tid:
            finish_consult(t, target, tid["consult"])
        elif isinstance(tid, dict) and "knowledgeImage" in tid:
            knowledge_orders.decide(t, tid["knowledgeImage"], "free", {})
        elif isinstance(tid, dict) and "qa" in tid:
            agent_qa.respond(services, t, target, tid["qa"])
        elif isinstance(tid, int):
            agent_dialogue.respond(services, t, target, tid)
        elif tid:
            build_plan(services, tid, t)
        with db() as c:
            return jsonify(detail(c, target, t))

    @app.post("/api/agent/tasks/<tid>/prepare")
    def agent_prepare(tid):
        t = tenant()
        build_plan(services, tid, t)
        with db() as c:
            return jsonify(task_view(c, services, owner(c, "agent_task", tid, t)))

    @app.post("/api/agent/tasks/<tid>/options")
    def agent_options(tid):
        t, v = tenant(), body()
        token = ident()
        with db(True) as c:
            task = owner(c, "agent_task", tid, t)
            check_revision(task, v.get("revision"))
            if task["status"] not in ("waiting_copy", "waiting_script"):
                abort(409, description="任务已离开选稿阶段。")
            source = json.loads(task["input"])
            if source.get("shopRef"):
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                verify_story(c, t, profile, source)
            existing = json.loads(task["options"])
            if existing and not all(option.get("recipeCopy") for option in existing):
                return jsonify(task_view(c, services, task))
            # Candidate generation is free of merchant charges. Approval checks quote expiry separately.
            plan = services["quotes"].loads(task["quote"])
            script = task["status"] == "waiting_script"
            spec = (next(i["spec"] for i in plan["items"] if i["spec"]["kind"] == "video")
                    if script else copy_choices.poster_for_copy(plan))
            lease = c.execute(
                "SELECT revision,expires FROM agent_option_lease WHERE task=?", (tid,)
            ).fetchone()
            if (
                lease
                and lease["revision"] == task["revision"]
                and lease["expires"] > time.time()
            ):
                abort(409, description="正在生成这一版候选文案，请稍候查看。")
            c.execute(
                "INSERT OR REPLACE INTO agent_option_lease VALUES(?,?,?,?)",
                (tid, task["revision"], token, time.time() + 600),
            )
        try:
            if script:
                narrated = spec["plan"].get("productNarration") is True
                if narrated:
                    visual_review.preflight(spec, DATA / t / "assets")
                draft = services["generate_copy"](spec["plan"])
                if narrated and draft.get("reviewFlag") and not draft.get("callError"):
                    draft = services["generate_copy"](
                        spec["plan"], revision_note=draft.get("revisionNote") or draft["reviewFlag"]
                    )
                if draft.get("reviewFlag"):
                    raise ValueError(
                        draft.get("callError")
                        or draft.get("revisionNote")
                        or "脚本未通过复核，请补充商品信息后重试。"
                    )
                draft = {**spec["replacement"], **draft}
                if offer := spec["plan"].get("merchantOffer"):
                    from .merchant_offer import bind_script
                    bind_script(draft, offer)
                if narrated and spec["plan"].get("sourceReview"):
                    draft["_source"] = (spec["asset"], spec["plan"]["sourceReview"])
                if longer := services["long_form"](spec["plan"], draft):
                    draft["longForm"] = longer
                outline = storyboard(spec["plan"], draft)
            else:
                options = copy_choices.write_options(spec, t, [o["title"] for o in existing]) if existing else copy_choices.write_options(spec, t)
        except Exception:
            with db(True) as c:
                c.execute(
                    "DELETE FROM agent_option_lease WHERE task=? AND token=?",
                    (tid, token),
                )
            raise
        with db(True) as c:
            if not c.execute(
                "DELETE FROM agent_option_lease WHERE task=? AND token=?", (tid, token)
            ).rowcount:
                abort(409, description="候选请求已更新，请查看当前文案。")
            current = owner(c, "agent_task", tid, t)
            check_revision(current, v.get("revision"))
            if current["status"] != task["status"]:
                abort(409, description="任务已更新。")
            if script:
                brief = {**json.loads(task["brief"]), "storyboard": outline}
                c.execute(
                    "UPDATE agent_task SET locked=?,brief=?,status='quoted',revision=revision+1 WHERE id=?",
                    (dump(draft), dump(brief), tid),
                )
                event(
                    c,
                    owner(c, "agent_task", tid, t),
                    "quoted",
                    {"cost": task["cost"], "script": True},
                )
                return jsonify(task_view(c, services, owner(c, "agent_task", tid, t)))
            if current["status"] != "waiting_copy":
                abort(409, description="任务已更新。")
            if json.loads(current["options"]) == existing:
                c.execute(
                    "UPDATE agent_task SET options=? WHERE id=?", (dump((existing + options)[:3]), tid)
                )
                event(c, current, "copy_options", {"count": len(options)})
                if json.loads(current["input"]).get("delegate"):
                    select_copy(c, owner(c, "agent_task", tid, t), 0)
            return jsonify(task_view(c, services, owner(c, "agent_task", tid, t)))

    @app.post("/api/agent/tasks/<tid>/voice-style")
    def agent_voice_style(tid):
        t, v = tenant(), body()
        style = (v.get("style") or "").strip()
        if style not in ("warm", "bright"):
            raise ValueError("请选择「温和介绍」或「轻快招呼」配音口吻。")
        with db(True) as c:
            task = owner(c, "agent_task", tid, t)
            check_revision(task, v.get("revision"))
            if task["status"] not in ("waiting_script", "quoted") or task["run"]:
                abort(409, description="当前阶段不能调整配音口吻。")
            brief = json.loads(task["brief"] or "{}")
            if not brief.get("productNarration"):
                raise ValueError("仅口播商品短片支持设置配音口吻。")
            brief["voiceStyle"] = style
            for shot in brief.get("storyboard") or []:
                shot["voiceStyle"] = style
            c.execute("UPDATE agent_task SET brief=? WHERE id=?", (dump(brief), tid))
            return jsonify(task_view(c, services, owner(c, "agent_task", tid, t)))

    @app.post("/api/agent/tasks/<tid>/approve")
    def agent_approve(tid):
        t, v = tenant(), body()
        key = checked_text(v.get("requestKey"), 90, "确认标识")

        def validate(c, task):
            check_revision(task, v.get("revision"))
            if (
                v.get("approvalType") != "production"
                or task["quote_id"] != v.get("quoteId")
                or type(v.get("confirmedCost")) is not int
                or task["cost"] != v["confirmedCost"]
            ):
                abort(409, description="报价已变动，请按当前任务卡确认。")
            if task["run"] and task["approval_key"] == key:
                return
            brief = json.loads(task["brief"])
            if brief.get("voiceRevision") and not brief.get("selectedEnding"):
                abort(409, description="请先试听并选定片尾读法。")
            if task["status"] != "quoted" or task["run"]:
                abort(409, description="任务当前不能确认制作。")
            source = json.loads(task["input"])
            if source.get("shopRef"):
                profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0])
                verify_story(c, t, profile, source)

        with db() as c:
            task = owner(c, "agent_task", tid, t)
            validate(c, task)
            if task["run"]:
                return jsonify(task_view(c, services, task))
            locked = json.loads(task["locked"]) if task["locked"] else None

        def bind(c, rid):
            cur = owner(c, "agent_task", tid, t)
            validate(c, cur)
            limit = int(os.getenv("TRUPIC_AGENT_ACTIVE_LIMIT", "0"))
            if (
                limit
                and sum(
                    run_status(c, row) in ("queued", "running", "reviewing")
                    for row in c.execute(
                        "SELECT * FROM agent_task WHERE tenant=? AND run IS NOT NULL",
                        (t,),
                    )
                )
                >= limit
            ):
                abort(429, description="正在制作的任务已达上限，请稍后确认。")
            c.execute(
                "UPDATE agent_task SET run=?,status='queued',approval_key=? WHERE id=?",
                (rid, key, tid),
            )
            event(c, cur, "reserved", {"run": rid, "cost": cur["cost"]})

        submit = dict(
            requestKey="agent:" + tid, quote=task["quote"], confirmedCost=task["cost"]
        )
        values = json.loads(task["input"])
        if ref := values.get("workRef"):

            def bind_revision(c, job, spec):
                rid = ident()
                bind(c, rid)
                spec["plan"]["agentTask"] = tid
                spec["plan"]["creationRun"] = rid
                c.execute(
                    "INSERT INTO creative_run VALUES(?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        t,
                        submit["requestKey"],
                        "作品修改",
                        values["brief"],
                        dump({"cost": task["cost"]}),
                        dump(
                            [{"job": job, "role": "revision", "label": "修改后的作品"}]
                        ),
                        now(),
                    ),
                )

            services["enqueue"](
                t,
                {**submit, "confirmed": True, "option": v.get("option", 0)},
                ref["id"],
                agent_reserve=bind_revision,
            )
        else:
            services["creation_submit"](
                t, submit, locked_copy=locked, on_reserve=bind, agent_task=tid
            )
        with db() as c:
            current = owner(c, "agent_task", tid, t)
            validate(c, current)
            return jsonify(task_view(c, services, current))

    @app.post("/api/agent/tasks/<tid>/cancel")
    def agent_cancel(tid):
        t, v = tenant(), body()
        with db(True) as c:
            task = owner(c, "agent_task", tid, t)
            check_revision(task, v.get("revision"))
            if task["run"] and task["status"] != "cancelled":
                run = owner(c, "creative_run", task["run"], t)
                jobs = [owner(c, "job", i["job"], t) for i in json.loads(run["items"])]
                if any(j["state"] != "queued" for j in jobs):
                    abort(
                        409,
                        description="任务已经开始制作，当前无法撤销。请查看真实进度。",
                    )
                for j in jobs:
                    c.execute(
                        "UPDATE job SET state='cancelled',stage=NULL WHERE id=?",
                        (j["id"],),
                    )
                    wallet.finish(c, t, j["id"], False)
            if task["status"] != "cancelled":
                c.execute("UPDATE agent_task SET status='cancelled' WHERE id=?", (tid,))
                event(c, task, "cancelled", {})
            return jsonify(task_view(c, services, owner(c, "agent_task", tid, t)))

    @app.get("/api/agent/tasks/<tid>/events")
    def agent_events(tid):
        t = tenant()
        after = request.args.get("after", 0, type=int)
        with db() as c:
            task = owner(c, "agent_task", tid, t)
            return jsonify(
                events=[
                    dict(
                        eventId=r["seq"],
                        seq=r["seq"],
                        task=tid,
                        revision=r["revision"],
                        type=r["type"],
                        timestamp=r["created"],
                        payload=json.loads(r["payload"]),
                    )
                    for r in c.execute(
                        "SELECT * FROM agent_event WHERE task=? AND seq>? ORDER BY seq LIMIT 200",
                        (tid, after),
                    )
                ],
                task=task_view(c, services, task),
            )
