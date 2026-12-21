"""Private product feedback. Attachments and the report commit in one transaction."""
import base64
import binascii
import datetime as dt
import hashlib
import io
import json
import re
from pathlib import Path

from flask import abort, jsonify, request, send_file
from PIL import Image, ImageOps

from . import security
from .store import DATA, audit, db, dump, now, surface

CATEGORIES = ("功能异常", "出品不满意", "使用不方便", "功能建议", "其他")
REASONS = ("文案太普通", "没有吸引力", "不符合我的行业", "图片不好看", "商品变形、失真", "答非所问", "其他问题")
STATES = ("待处理", "处理中", "已解决", "暂不采纳")
COLUMNS = {
    "category": "TEXT NOT NULL DEFAULT '其他'", "reason": "TEXT NOT NULL DEFAULT ''",
    "contact": "TEXT NOT NULL DEFAULT ''", "industry": "TEXT NOT NULL DEFAULT ''",
    "version": "TEXT NOT NULL DEFAULT ''", "result": "TEXT", "photos": "INTEGER NOT NULL DEFAULT 0",
    "status": "TEXT NOT NULL DEFAULT '待处理'", "reply": "TEXT NOT NULL DEFAULT ''",
    "updated": "TEXT", "improve": "INTEGER NOT NULL DEFAULT 0", "topic": "TEXT", "digest": "TEXT",
}


def init():
    with db(True) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS product_feedback(
            id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, source TEXT NOT NULL,
            message TEXT NOT NULL, created TEXT NOT NULL, read_at TEXT)""")
        existing = {r["name"] for r in c.execute("PRAGMA table_info(product_feedback)")}
        for name, definition in COLUMNS.items():
            if name not in existing:
                c.execute(f"ALTER TABLE product_feedback ADD COLUMN {name} {definition}")
        c.execute("DROP INDEX IF EXISTS feedback_pending")
        for row in c.execute("SELECT id,message FROM product_feedback WHERE digest IS NULL"):
            c.execute("UPDATE product_feedback SET digest=?,topic=? WHERE id=?",
                      (fingerprint(row["message"]), topic(row["message"], ""), row["id"]))
        c.execute("""CREATE UNIQUE INDEX IF NOT EXISTS feedback_unique
                     ON product_feedback(tenant,digest) WHERE read_at IS NULL""")
        c.execute("CREATE INDEX IF NOT EXISTS feedback_unread ON product_feedback(id) WHERE read_at IS NULL")
        c.execute("CREATE INDEX IF NOT EXISTS feedback_owner ON product_feedback(tenant,id)")
        c.execute("""CREATE TABLE IF NOT EXISTS feedback_image(
            report INTEGER NOT NULL, position INTEGER NOT NULL, jpeg BLOB NOT NULL, PRIMARY KEY(report,position))""")


def fingerprint(message, category="其他", reason="", contact="", target=None, images=()):
    return hashlib.sha256(dump([message, category, reason, contact, target,
                                [hashlib.sha256(pic).hexdigest() for pic in images]]).encode()).hexdigest()


# Explicit reason first. Keep common recurring issues together without sending reports to a model.
TOPICS = {
    "保存或下载失败": r"(保存|下载|导出).{0,6}(失败|不[到了成]|没反应|不了|不下|不进)|无法(保存|下载|导出)",
    "上传失败": r"(上传|传图).{0,6}(失败|不了|没反应|卡住)|传不上|无法上传",
    "文字不清晰": r"(字|文案).{0,6}(太小|模糊|看不清|不清晰)",
    "商品变形、失真": r"(商品|产品|原图|主体).{0,8}(变形|失真|走样|不像)",
    "文案太普通": r"(文案|配文).{0,6}(普通|平淡|没新意|套话|雷同)",
    "生成太慢": r"(生成|出图|做视频|制作).{0,8}(慢|卡|久)",
    "答非所问": r"答非所问|没答到|没回答|不相关",
}


def topic(message, reason):
    if reason and reason != "其他问题":
        return reason
    cleaned = re.sub(r"[\W_]+", "", message.lower())
    for label, pattern in TOPICS.items():
        if re.search(pattern, cleaned):
            return label
    return re.sub(r"^(希望|建议|能不能|麻烦|请)+", "", cleaned)[:36] or "其他问题"


def photo(encoded):
    # Nine 900 KiB images, including base64 overhead, fit the 12 MiB request ceiling.
    if not isinstance(encoded, str) or len(encoded) > 900 * 1024 * 4 // 3:
        raise ValueError("图片过大，请重新选择。")
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 16_000_000 or getattr(im, "is_animated", False):
                raise ValueError
            im.thumbnail((1920, 1920))
            clean = ImageOps.exif_transpose(im).convert("RGB")
            clean.info.clear()
            output = io.BytesIO()
            clean.save(output, "JPEG", quality=86)
            return output.getvalue()
    except (ValueError, binascii.Error, OSError, Image.DecompressionBombError, SyntaxError, OverflowError) as exc:
        raise ValueError("图片无法读取，请选用清晰的 JPG、PNG 或 WebP 静态图片。") from exc


def number(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("编号无效。")
    return value


def text(value, limit):
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f"请填写不超过 {limit} 字的文字。")
    return value.strip()


def labels(items):
    result = []
    for item in items:
        if isinstance(item, dict):
            name = item.get("name") or item.get("id")
            if isinstance(name, str) and item.get("version"):
                name += " " + str(item["version"])
        else:
            name = item
        if isinstance(name, str) and name and name not in result:
            result.append(name[:120])
    return result


def linked_result(c, tenant, target):
    """Resolve just the chosen delivery, never the original brief, source assets or conversation."""
    if target is None:
        return None
    if not isinstance(target, dict):
        raise ValueError("请重新选择作品。")
    if "work" in target:
        work, n = text(target["work"], 64), number(target.get("n"))
        row = c.execute("""SELECT w.kind,v.spec,v.copy FROM work w JOIN version v ON w.id=v.work
                           WHERE w.tenant=? AND w.id=? AND v.n=? AND w.id NOT IN (SELECT work FROM work_trash)""",
                        (tenant, work, n)).fetchone()
        if not row:
            abort(404, description="这个版本已不可用，请重新选择或取消关联。")
        plan, copy = json.loads(row["spec"])["plan"], json.loads(row["copy"])
        methods = plan.get("skillPlan", {}).get("skills", [])
        return dict(work=work, n=n, kind=row["kind"], title=copy.get("title") or "作品",
                    text="\n".join(str(copy[k]) for k in ("body", "cta", "narration") if copy.get(k)),
                    models=labels([copy.get(k) for k in ("engine", "supplementEngine", "visualEngine", "modelPosterEngine")]),
                    skills=labels([copy.get("writingSkill"), copy.get("supplementSkill"), *methods]),
                    industry="、".join(plan.get("industryTags") or []))

    seq = number(target.get("seq"))
    row = c.execute("""SELECT m.kind,m.content FROM agent_message m JOIN conversation c ON c.id=m.conversation
                       WHERE c.tenant=? AND m.seq=? AND m.role='assistant'""", (tenant, seq)).fetchone()
    keys = {"knowledge_card": "knowledgeCard", "material_result": "material", "consult": "card"}
    if not row or row["kind"] not in keys:
        abort(404, description="这份结果已不可用，请取消关联。")
    kind = row["kind"]
    card = json.loads(row["content"])[keys[kind]]
    content = [card.get(k) for k in ("sayDirectly", "socialPost", "shareTemplate", "answer")]
    if not any(content):
        content = [item.get("text") for item in (card.get("replies") or []) if isinstance(item, dict)]
    if not any(content):
        content = [step for step in (card.get("steps") or []) if isinstance(step, str)]
        content.append((card.get("businessDiagnosis") or {}).get("summary"))
    result = dict(seq=seq, kind=kind, title=card.get("headline") or card.get("title") or "助理回复",
                  text="\n".join(dict.fromkeys(v for v in content if isinstance(v, str) and v))[:5000],
                  models=labels([card.get("model"), card.get("engine")]),
                  skills=labels([card.get("businessSkill"), *(card.get("skills") or [])]),
                  industry=card.get("salesIndustry") or "")
    if "page" in target and kind != "knowledge_card":
        raise ValueError("请重新选择科普图。")
    if kind == "knowledge_card":
        # Use the industry when this delivery was made, even if the merchant has since switched.
        order = c.execute("SELECT spec FROM knowledge_order WHERE tenant=? AND message_seq=?", (tenant, seq)).fetchone()
        if order:
            result["industry"] = json.loads(order["spec"]).get("profile", {}).get("industry", "")
        if card.get("renderMode") == "local":
            result["models"] = labels([card.get("sourceLabel") or "本地绘制"])
        pages = card.get("pages")
        if pages:
            page = number(target.get("page", 1))
            if page > len(pages):
                raise ValueError("科普图页码无效。")
            card = pages[page - 1]
            result["page"] = page
            result["title"] = card.get("headline") or result["title"]
        elif "page" in target and target["page"] != 1:
            raise ValueError("科普图页码无效。")
        match = re.fullmatch(r"/api/agent/knowledge-cards/([\w-]{8,64})", card.get("imageUrl", ""))
        if match:
            result["asset"] = match[1]
    elif kind == "material_result":
        result["asset"] = card["id"]
        result["models"] = labels([(card.get("report") or {}).get("sourceLabel")])
    return result


def report(row, admin):
    item = dict(row)
    result = json.loads(row["result"]) if row["result"] else None
    if result and not admin:
        result = {k: result[k] for k in ("kind", "title", "n", "page") if k in result}
    if result and "page" in result:
        result["title"] = f'{result["title"]} · 第 {result["page"]} 页'
    item["result"] = result
    return item


def listing(tenant=None):
    admin = tenant is None
    where, params = [], []
    fields = "id,category,reason,message,photos,result,status,reply,created,updated"
    if admin:
        fields += ",source,read_at,contact,industry,version,improve,topic"
        for key in ("category", "industry", "version", "status", "topic"):
            if value := request.args.get(key):
                where.append(key + "=?")
                params.append(value)
        for key, op in (("from", ">="), ("until", "<")):
            if value := request.args.get(key):
                stamp = dt.datetime.fromisoformat(value)
                if stamp.tzinfo is None:
                    raise ValueError("请指定时间范围。")
                where.append("created" + op + "?")
                params.append(stamp.astimezone(dt.UTC).isoformat(timespec="seconds"))
        if request.args.get("unread") == "1":
            where.append("read_at IS NULL")
        if request.args.get("improve") == "1":
            where.append("improve=1")
    else:
        where.append("tenant=?")
        params.append(tenant)
    extra = {}
    with db() as c:
        if admin:
            extra["unread"] = c.execute("SELECT count(*) FROM product_feedback WHERE read_at IS NULL").fetchone()[0]
            for key in ("industry", "version"):
                extra["industries" if key == "industry" else "versions"] = [r[0] for r in c.execute(
                    f"SELECT DISTINCT {key} FROM product_feedback WHERE {key}<>'' ORDER BY 1")]
            sql = "SELECT topic,count(*) AS total FROM product_feedback"
            if where:
                sql += " WHERE " + " AND ".join(where)
            extra["frequent"] = [dict(r) for r in c.execute(
                sql + " GROUP BY topic HAVING count(*)>1 ORDER BY total DESC,topic LIMIT 8", params)]
        if "before" in request.args:
            where.append("id<?")
            params.append(number(request.args.get("before", type=int)))
        sql = f"SELECT {fields} FROM product_feedback"
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = c.execute(sql + " ORDER BY id DESC LIMIT 31", params).fetchall()
    return jsonify(items=[report(r, admin) for r in rows[:30]], more=len(rows) > 30, before=rows[29]["id"] if len(rows) > 30 else None, **extra)


def register(app, services):
    init()

    @app.route("/api/feedback", methods=["GET", "POST"])
    def send_feedback():
        tenant = services["reqtenant"]()
        if request.method == "GET":
            return listing(tenant)
        values = services["body"]()
        if values.get("workspace") != tenant:
            abort(409, description="工作空间已切换，请刷新后再提交。")
        message = text(values.get("message", ""), 500)
        contact = text(values.get("contact", ""), 80)
        version = text(values.get("version", ""), 48)
        category = values.get("category", "其他")
        reason = values.get("reason", "")
        if category not in CATEGORIES or (reason != "" and (reason not in REASONS or category != "出品不满意")):
            raise ValueError("请选择有效的问题类型。")
        pictures = values.get("images", [])
        if not isinstance(pictures, list) or len(pictures) > 9:
            raise ValueError("最多添加 9 张图片。")
        if not message and not pictures and not reason:
            raise ValueError("请描述问题、选择原因或添加图片。")
        with db(True) as c:
            security.hit_rate_limit(c, "feedback:" + tenant, 10, 60)
        images = [photo(pic) for pic in pictures]
        with db(True) as c:
            result = linked_result(c, tenant, values.get("target"))
            target = {k: result[k] for k in ("work", "n", "seq", "page") if k in result} if result else None
            digest = fingerprint(message, category, reason, contact, target, images)
            profile = json.loads(c.execute("SELECT profile FROM merchant WHERE id=?", (tenant,)).fetchone()[0])
            industry = (result or {}).get("industry") or profile.get("industry", "")
            cursor = c.execute("""INSERT INTO product_feedback
                (tenant,source,message,created,category,reason,contact,industry,version,result,photos,topic,digest)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant,digest) WHERE read_at IS NULL DO NOTHING""",
                (tenant, surface() or "unknown", message, now(), category, reason, contact, industry, version,
                 dump(result) if result else None, len(images), topic(message, reason), digest))
            if cursor.rowcount:
                c.executemany("INSERT INTO feedback_image VALUES(?,?,?)",
                              [(cursor.lastrowid, i, pic) for i, pic in enumerate(images)])
        return jsonify(ok=True)

    @app.get("/api/admin/feedback")
    def feedback_inbox():
        services["require_admin"]()
        return listing()

    @app.get("/api/admin/feedback/<int:item_id>/image/<int:position>")
    @app.get("/api/feedback/<int:item_id>/image/<int:position>")
    def feedback_image(item_id, position):
        if request.path.startswith("/api/admin/"):
            services["require_admin"]()
            tenant = None
        else:
            tenant = services["reqtenant"]()
        if position >= 9:
            abort(404)
        with db() as c:
            row = c.execute("""SELECT jpeg FROM feedback_image JOIN product_feedback ON report=id
                               WHERE id=? AND position=? AND (? IS NULL OR tenant=?)""",
                            (number(item_id), position, tenant, tenant)).fetchone()
        if not row:
            abort(404)
        response = send_file(io.BytesIO(row[0]), mimetype="image/jpeg")
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/api/admin/feedback/<int:item_id>/result")
    def feedback_result(item_id):
        services["require_admin"]()
        with db() as c:
            row = c.execute("SELECT result,tenant FROM product_feedback WHERE id=?", (number(item_id),)).fetchone()
            if not row or not row["result"]:
                abort(404)
            result, tenant = json.loads(row["result"]), row["tenant"]
            root = DATA / tenant
            if result["kind"] == "knowledge_card" and result.get("asset"):
                path = root / "knowledge_cards" / (result["asset"] + ".png")
            elif result["kind"] == "material_result":
                material = c.execute("SELECT preview_path FROM offline_material WHERE tenant=? AND id=?",
                                     (tenant, result["asset"])).fetchone()
                if not material:
                    abort(404)
                path = Path(material[0])
            elif result["kind"] in ("poster", "video"):
                name = "video.mp4" if result["kind"] == "video" else "poster.png"
                path = root / "works" / result["work"] / str(result["n"]) / name
            else:
                abort(404)
        if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
            abort(404)
        response = send_file(path)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/api/admin/feedback/<int:item_id>/read")
    @app.post("/api/admin/feedback/<int:item_id>")
    def update_feedback(item_id):
        services["require_admin"]()
        values = {} if request.path.endswith("/read") else services["body"]()
        with db(True) as c:
            row = c.execute("SELECT * FROM product_feedback WHERE id=?", (number(item_id),)).fetchone()
            if not row:
                abort(404)
            stamp = row["read_at"] or now()
            if not row["read_at"]:
                c.execute("UPDATE product_feedback SET read_at=? WHERE id=?", (stamp, item_id))
                audit(c, "superadmin", "已读产品反馈", str(item_id))
            updated = row["updated"]
            if values:
                status = values.get("status", row["status"])
                reply = text(values.get("reply", row["reply"]), 1000)
                improve = values.get("improve", bool(row["improve"]))
                if status not in STATES or not isinstance(improve, bool):
                    raise ValueError("反馈状态无效。")
                if (status, reply, improve) != (row["status"], row["reply"], row["improve"]):
                    updated = now()
                    c.execute("UPDATE product_feedback SET status=?,reply=?,improve=?,updated=? WHERE id=?",
                              (status, reply, improve, updated, item_id))
                    audit(c, "superadmin", "更新产品反馈", str(item_id))
        return jsonify(read_at=stamp, updated=updated)
