"""A private index of delivered files. Only explicit merchant feedback counts as a result."""
import datetime as dt
import json
import re
from flask import abort

from . import business_todos as todos
from .industries import find_industry

QUESTIONS = {
    "tea": "试饮几人，后来点单几人？",
    "hotpot": "同一时段多开了几桌，扣掉食材和优惠还剩多少？",
    "bakery": "正价卖了多少，收档还剩多少？",
    "fruit": "实际售出多少，损耗多少？",
    "fresh_food": "卖出和损耗各多少，下一批要不要减量？",
    "beauty": "预约几人，实际到店几人？",
    "online_store": "多少人加购，多少人实付？",
}


# Compare complete public offers, including their thresholds. A difference is
# a prompt for human review, never authority to replace the original price.
_OFFER = re.compile(r"满\d+(?:\.\d+)?元?减\d+(?:\.\d+)?元?|(?:[￥¥]\d+(?:\.\d+)?|\d+(?:\.\d+)?(?:元|折))")


def library(c, tenant, enabled):
    profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
    code = (find_industry(profile.get("industry")) or {}).get("id")
    prompt = QUESTIONS.get(code) or (
        "有几次有效询问，几次确认委托？" if profile.get("businessRole") == "solo_advisor"
        else "实际有多少人参与，多少人继续了下一步？"
    )
    groups = {}
    reviews = {}
    if enabled:
        for r in c.execute("""SELECT id,title,due,status,outcome,revision,request_key FROM business_todo
                              WHERE tenant=? AND stage='经营复盘' AND request_key LIKE 'promotion:%'""", (tenant,)):
            reviews[r["request_key"]] = {k:r[k] for k in r.keys() if k != "request_key"}

    def add(row, kind, title, key, public_text, **links):
        group = row["conversation"] or key
        if group not in groups:
            groups[group] = dict(key=group, conversation=row["conversation"], title=row["topic"] or title, created=row["created"], items=[])
        entry = groups[group]
        entry["created"] = max(entry["created"], row["created"])
        source = "promotion:" + key
        offers = sorted(set(_OFFER.findall(re.sub(r"\s+", "", public_text))))
        entry["items"].append(dict(kind=kind, title=title, source=source, review=reviews.get(source),
                                   offerText="、".join(offers), **links))

    for r in c.execute("""SELECT m.id,m.title,m.created,m.report,v.id conversation,v.title topic
                          FROM offline_material m LEFT JOIN conversation v
                          ON v.id=m.conversation AND v.tenant=m.tenant AND v.archived=0
                          WHERE m.tenant=? AND m.status='delivered' ORDER BY m.rowid DESC LIMIT 60""", (tenant,)):
        base = '/api/agent/materials/' + r["id"] + '/file/'
        report = json.loads(r["report"])
        printed = report.get("printedText") or [r["title"]]
        add(r, "印刷", r["title"], "print:" + r["id"], "\n".join(printed),
            sourceLabel=report.get("sourceLabel"), pdf=base+"pdf", images=[base+"preview"])
    for r in c.execute("""SELECT m.seq,m.created,m.content,v.id conversation,v.title topic
                          FROM conversation v JOIN agent_message m ON m.conversation=v.id
                          WHERE v.tenant=? AND v.archived=0 AND m.kind='knowledge_card'
                          ORDER BY m.seq DESC LIMIT 60""", (tenant,)):
        card = json.loads(r["content"])["knowledgeCard"]
        images = [p["imageUrl"] for p in card.get("pages") or [card] if p.get("imageUrl")]
        if images:
            add(r, "科普图", card.get("headline") or "科普图", "image:" + str(r["seq"]), card.get("headline") or "", images=images, sourceLabel=card.get("sourceLabel"))
    for r in c.execute("""SELECT w.id,w.kind,w.current,w.created,v.id conversation,v.title topic,
                         ver.copy public_copy
                         FROM work w JOIN version ver ON ver.work=w.id AND ver.n=w.current
                         LEFT JOIN (
                           SELECT j.work,a.conversation FROM agent_task a JOIN creative_run cr
                           ON cr.id=a.run AND cr.tenant=a.tenant JOIN json_each(cr.items) i
                           JOIN job j ON j.id=json_extract(i.value,'$.job') AND j.tenant=a.tenant
                           WHERE a.tenant=? AND j.state='complete' GROUP BY j.work
                         ) a ON a.work=w.id
                         LEFT JOIN conversation v ON v.id=a.conversation AND v.tenant=w.tenant AND v.archived=0
                         WHERE w.tenant=? AND NOT EXISTS(SELECT 1 FROM work_trash WHERE work=w.id)
                         ORDER BY w.rowid DESC LIMIT 60""", (tenant, tenant)):
        if r["kind"] not in ("copy", "poster", "video"):
            continue
        label = {"copy":"文案","poster":"海报","video":"视频"}[r["kind"]]
        copy = json.loads(r["public_copy"])
        public = "\n".join(str(copy.get(k) or "") for k in ("title", "offer", "body", "terms", "cta"))
        add(r, label, copy.get("title") or label, f"work:{r['id']}:{r['current']}", public,
            work=r["id"], version=r["current"], sourceLabel=copy.get("sourceLabel"))
    for group in groups.values():
        group["checkOffers"] = len({f["offerText"] for f in group["items"] if f["offerText"]}) > 1
    tomorrow = todos.current_time().date() + dt.timedelta(days=1)
    return dict(workspace=tenant, groups=sorted(groups.values(), key=lambda g:g["created"], reverse=True),
                question=prompt, suggestedDue=f"{tomorrow}T09:00", canReview=enabled)


def save_review(c, tenant, data, index):
    if not index["canReview"]:
        abort(403, description="经营待办已暂停。")
    item = next((item for group in index["groups"] for item in group["items"]
                 if item["source"] == data.get("source")), None)
    if not item or data.get("workspace") != tenant:
        abort(409, description="作品或工作空间已变化，请刷新。")
    prior = item["review"] or {}
    outcome = data.get("outcome", "")
    if not isinstance(outcome, str):
        raise ValueError("请填写实际结果。")
    outcome = outcome.strip()
    due = data.get("due") or index["suggestedDue"]
    if not outcome and not data.get("due"):
        raise ValueError("请填写实际结果或选择复盘时间。")
    if prior.get("status") == "已结束":
        abort(409, description="这项复盘已结束。")
    status = "已完成" if outcome else "待处理"
    if prior and (prior["status"], prior["outcome"], prior["due"]) == (status, outcome, due):
        return
    if prior and prior["revision"] != data.get("revision"):
        abort(409, description="复盘已修改，请刷新。")
    todos.save(c, tenant, dict(workspace=tenant, requestKey=item["source"], id=prior.get("id"),
               title=("复盘 · " + item["title"])[:100], revision=prior.get("revision"),
               stage="经营复盘", contact="待确认", due=due, outcome=outcome, status=status))
