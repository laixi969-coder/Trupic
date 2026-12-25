import datetime as dt
import fcntl
import hashlib
import hmac
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from collections import OrderedDict
from .surfaces import SurfaceSessions, restricted_surface
from .production_queue import ProductionQueue
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Flask,
    abort,
    g,
    jsonify,
    request,
    send_file,
    send_from_directory,
    session,
)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from PIL import Image, ImageDraw
from io import BytesIO
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import analytics_events, creative_display, model, model_poster, moments, providers, personal_agent, merchant_blind
from .film_edit import downloadable_edit
from . import montage, knowledge_orders, content_use, film_evidence
from .copy_choices import apply_choice, choices_for_quote, recipe_option, selected_copy
from .background import make_scene
from .creative import (
    CASES,
    METHODS,
    unconfirmed_number,
    RISK,
    draft_copy,
    generate_copy,
    prepare,
)
from .governance import active_rule, discover_feed, importable_feed, pinterest_preview, pinterest_source, run_tests, retrieve_method, validate_pinterest_settings
from .media import ROOT, SIZES, inspect_upload, photo_layout_features, render
from . import sealing
from .response_headers import apply_security_headers
from .store import DATA, TRIAL_NOTE, audit, beijing_today, db, dump, grant_trial, ident, init, model_tenant, now, secret, tenant_new
from . import provider_billing, object_storage, region_edit, reference_assets, event_sources, costs, pricing, work_history, revisions, wallet, commerce, model_admission, growth, coupons, staff, security, wechat, store_team, ocr_readback, work_publishes
from .topics import weekly, check_topic
from .formats import output_spec
from .design import (
    STYLES,
    choose_style,
    next_style,
    industry_examples,
    layout_alternative,
)
from .typography import Typesetter, inspect_face
from .poster_faces import FACES
from .lettering import OPTIONS as LETTERING_OPTIONS
from .campaign import long_form, storyboard
from .shot_detail import merchant_detail
from .prompt_agent import apply_poster_layout, direct_photo, elevate_for_production, full_poster_prompt, optimize
from .product_bundle import qualified_cutout, register as register_bundles
from .poster_recipes import RECIPES, apply_recipe, matches_subject, selected_recipe
from .auto_creation import register as register_creations
from .auto_pipeline import shared_copy
from .voice import register as register_voice
from .model_tools import register as register_model_tools
from .skill_library import attach as attach_skills, catalog as skill_library_catalog, effective_versions, manage_version, import_package
from .visual_subject import UPLOAD_MESSAGE, needs_original
from .visual_review import (
    FIDELITY,
    LayoutOverflow,
    classify_repair,
    inspect_export,
    validate_region,
    content_review,
    image_message,
    preflight,
)

app = Flask(__name__, static_folder=None)
CORE_VERSION = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").is_file() else "dev"
app.config.update(
    SECRET_KEY=secret("session.key"),
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    SESSION_COOKIE_NAME="trupic_workspace",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.getenv("TRUPIC_COOKIE_SECURE") == "1",
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_REFRESH_EACH_REQUEST=False,
    PERMANENT_SESSION_LIFETIME=dt.timedelta(days=int(os.getenv("TRUPIC_SESSION_DAYS") or 30)),
)
app.session_interface = SurfaceSessions()
quotes = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="trupic-creative-quote")
COST = {key: pricing.DEFAULT[key] for key in pricing.KINDS}
LABEL = {"copy": "推广文案", "poster": "营销海报", "video": "宣传短片"}
ADMIN = os.getenv("TRUPIC_ADMIN_KEY") or secret("admin.key")


def read_admin_email():
    try:
        email = (DATA / "admin.email").read_text(encoding="utf-8").strip().lower()
    except FileNotFoundError:
        return ""
    if (len(email) > 254 or email.count("@") != 1 or email.startswith("@")
            or email.endswith("@") or any(ch.isspace() for ch in email)):
        raise RuntimeError("admin.email 需要填写一个有效的超级管理员邮箱。")
    return email


ADMIN_EMAIL = read_admin_email()
ADMIN_CREATOR_KEY = hashlib.sha256(ADMIN_EMAIL.encode()).hexdigest()
init()
if sealing.require_protection():
    sealing.protect_existing(DATA)
with db(True) as c:
    c.execute("CREATE TABLE IF NOT EXISTS admin_auth (id INTEGER PRIMARY KEY CHECK(id=1), password_hash TEXT NOT NULL)")
    # A different configured administrator must choose their own creator account.
    if c.execute("DELETE FROM admin_creator WHERE owner_key<>?", (ADMIN_CREATOR_KEY,)).rowcount:
        audit(c, "system", "管理员身份变更，解除创作账号绑定", "")
pool = ProductionQueue(int(os.getenv("TRUPIC_JOB_WORKERS", "2")))
# Jobs being produced by this process. A running job outside this set has lost its worker.
ACTIVE = set()
ACTIVE_LOCK = threading.Lock()
RECOVERIES = {}
# Login attempts are persisted in SQLite so restarts and multiple workers share the same throttle.
_CLOCK_EPOCH = time.time()
_CLOCK_MONO = time.monotonic()


def _signin_clock():
    return _CLOCK_EPOCH + (time.monotonic() - _CLOCK_MONO)


class _SigninFailureStore(OrderedDict):
    """Compat mapping over SQLite signin_attempt so existing test patches keep working."""

    def clear(self):
        super().clear()
        with db(True) as c:
            c.execute("DELETE FROM signin_attempt")

    def pop(self, key, default=None):
        val = super().pop(key, default)
        if isinstance(key, tuple) and len(key) == 3:
            with db(True) as c:
                security.clear_signin(c, *key)
        return val


SIGNIN_FAILURES = _SigninFailureStore()
SIGNIN_LIMIT = int(os.getenv("TRUPIC_SIGNIN_FAILURES") or 20)


def check_signin(key, c=None):
    if SIGNIN_LIMIT <= 0:
        return
    if c is not None:
        security.check_signin(c, *key, limit=SIGNIN_LIMIT, now_ts=_signin_clock())
    else:
        with db(True) as conn:
            security.check_signin(conn, *key, limit=SIGNIN_LIMIT, now_ts=_signin_clock())


def fail_signin(key, c=None):
    if SIGNIN_LIMIT <= 0:
        return
    if c is not None:
        security.fail_signin(c, *key, limit=SIGNIN_LIMIT, now_ts=_signin_clock())
        c.commit()
    else:
        with db(True) as conn:
            security.fail_signin(conn, *key, limit=SIGNIN_LIMIT, now_ts=_signin_clock())


def body():
    if not request.is_json or request.content_length == 0:
        return {}
    value = request.get_json()
    if not isinstance(value, dict):
        raise ValueError("请求数据需要使用 JSON 对象。")
    return value


def string(val, limit=500):
    return val.strip()[:limit] if isinstance(val, str) else ""


def client_source():
    """Client address for daily trial quotas.

    The forwarded address is trusted only when TRUPIC_TRUST_PROXY=1, i.e. the operator
    runs a reverse proxy that overwrites X-Forwarded-For.
    """
    if os.getenv("TRUPIC_TRUST_PROXY") == "1":
        forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.remote_addr or ""


def _bind_model_tenant(tenant_id):
    if getattr(g, "_model_tenant_token", None) is not None:
        model_tenant.reset(g._model_tenant_token)
    g._model_tenant_token = model_tenant.set(tenant_id)


def actor_tenant():
    t = session.get("tenant")
    if t == "superadmin" and session.get("admin"):
        return t
    if t:
        with db() as c:
            row = c.execute("SELECT session_version FROM merchant WHERE id=?", (t,)).fetchone()
        sv = session.get("sv")
        if row and (sv == row["session_version"] or (sv is None and int(row["session_version"] or 1) == 1)):
            return t
        session.clear()
    t = ident()
    source = client_source()
    with db(True) as c:
        if not security.is_loopback(source):
            limit = int(os.getenv("TRUPIC_ANON_WORKSPACE_LIMIT") or 40)
            security.hit_rate_limit(
                c,
                f"anon:{source}",
                limit,
                3600,
                message="当前网络创建临时工作室过于频繁，请稍后再试或登录已有账号。",
            )
        tenant_new(c, t, source)
    session["tenant"] = t
    session["sv"] = 1
    session.permanent = True
    return t


def reqtenant():
    actor = actor_tenant()
    if actor == "superadmin" and session.get("admin"):
        return actor
    with db() as c:
        workspace, membership = store_team.resolve_workspace(c, actor, request.path, request.method)
    g._actor_tenant = actor
    g._store_membership = membership
    _bind_model_tenant(workspace)
    return workspace


def admin_credential(c):
    # Deployment configuration deliberately takes precedence over UI settings.
    if os.getenv("TRUPIC_ADMIN_KEY"):
        return os.environ["TRUPIC_ADMIN_KEY"], False
    row = c.execute("SELECT password_hash FROM admin_auth WHERE id=1").fetchone()
    return (row[0], True) if row else (ADMIN, False)


def admin_token(credential):
    # Changing the configured account also revokes previously issued sessions.
    identity = ADMIN_EMAIL + "\0" + credential if ADMIN_EMAIL else credential
    return hmac.new(app.config["SECRET_KEY"].encode(), identity.encode(), hashlib.sha256).hexdigest()


def admin_matches(password, credential, hashed):
    return check_password_hash(credential, password) if hashed else hmac.compare_digest(password.encode(), credential.encode())


def is_admin(c):
    token = session.get("admin")
    return isinstance(token, str) and hmac.compare_digest(token, admin_token(admin_credential(c)[0]))


def require_admin():
    with db() as c:
        if is_admin(c):
            return "superuser"
        role = staff.role(c)
        if staff.permitted(role, request.path, request.method):
            return role
        abort(403, description="当前账号没有此项管理权限。")


def owner(c, table, id, t):
    if table not in security.OWNED_TABLES:
        raise ValueError("无效的资源类型。")
    row = c.execute(
        f"SELECT * FROM {table} WHERE id=? AND tenant=?", (id, t)
    ).fetchone()
    if not row or (table == "work" and work_history.hidden(c, id)):
        abort(404, description="找不到这项内容。")
    return row


def origin_parts(value):
    try:
        url = urlparse(value)
        if (url.scheme in ("http", "https") and url.hostname and url.username is None
                and not any((url.path, url.params, url.query, url.fragment))):
            return url.scheme, url.hostname, url.port if url.port is not None else (443 if url.scheme == "https" else 80)
    except ValueError:
        pass
    return None


@app.before_request
def protect():
    if request.path == "/api/fonts":
        request.max_content_length = 34 * 1024 * 1024
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin is not None:
            scheme = request.scheme
            if os.getenv("TRUPIC_TRUST_PROXY") == "1":
                scheme = request.headers.get("X-Forwarded-Proto", scheme)
            incoming = origin_parts(origin)
            if not incoming or incoming != origin_parts(f"{scheme}://{request.host}"):
                abort(403, description="请从当前工作室提交操作。")
        elif request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            abort(403, description="请从当前工作室提交操作。")


@app.after_request
def headers(resp):
    https = request.is_secure or os.getenv("TRUPIC_COOKIE_SECURE") == "1"
    return apply_security_headers(
        resp,
        is_api=request.path.startswith("/api/"),
        https=https,
    )


@app.teardown_request
def _cleanup_request(_exc=None):
    token = getattr(g, "_model_tenant_token", None)
    if token is not None:
        model_tenant.reset(token)
        g._model_tenant_token = None


@app.errorhandler(ValueError)
def invalid(e):
    return jsonify(error=str(e)), 400


@app.errorhandler(HTTPException)
def error(e):
    return jsonify(
        error=(
            "单款字体最大为 32 MB。"
            if request.path == "/api/fonts"
            else "请上传小于 12 MB 的视频。" if request.path in ("/api/film-clips", "/api/video-references")
            else "请上传小于 12 MB 的图片。"
        )
        if e.code == 413
        else e.description
    ), e.code


def asset_json(row):
    a = dict(row)
    inf = json.loads(a["info"])
    return dict(
        id=a["id"],
        name=a["name"],
        created=a["created"],
        url="/api/assets/" + a["id"] + "/image",
        original="/api/assets/" + a["id"] + "/original",
        **inf,
    )


def history(c, t):
    res = []
    for row in c.execute(
        """SELECT v.spec,v.copy, json_extract(tr.item,'$.tag') AS topic_tag,
                  (EXISTS(SELECT 1 FROM downloads d WHERE d.work=w.id AND d.count>0)
                   OR EXISTS(SELECT 1 FROM version edited WHERE edited.work=w.id AND edited.n>1)) AS engaged
           FROM work w JOIN version v ON v.work=w.id AND w.current=v.n
           LEFT JOIN topic_record tr ON tr.tenant=w.tenant AND tr.id=json_extract(v.spec,'$.plan.topic.id')
           WHERE w.tenant=? AND NOT EXISTS (SELECT 1 FROM work_trash h WHERE h.work=w.id) ORDER BY w.created DESC,w.rowid DESC LIMIT 35""",
        (t,),
    ):
        p = json.loads(row["spec"])["plan"]
        cp = json.loads(row["copy"])
        res.append(
            dict(
                title=cp["title"],
                method=p["method"],
                original=p["original"],
                preferredTag=row["topic_tag"] if row["engaged"] else None,
            )
        )
    return res


def pack(c, w, all_versions=False, prefetched=None):
    versions = []
    if not all_versions and prefetched is not None and w["id"] in prefetched:
        rows = [prefetched[w["id"]]]
    else:
        query = (
            "SELECT * FROM version WHERE work=?"
            + ("" if all_versions else " AND n=?")
            + " ORDER BY n DESC"
        )
        rows = c.execute(query, (w["id"],) if all_versions else (w["id"], w["current"]))
    for r in rows:
        spec = json.loads(r["spec"])
        copy = json.loads(r["copy"])
        n = r["n"]
        base = f"/api/works/{w['id']}/v/{n}"
        folder = DATA / w["tenant"] / "works" / w["id"] / str(n)
        versions.append(
            dict(
                n=n,
                created=r["created"],
                layoutSuggestion=layout_alternative(spec["plan"], copy, w["kind"])
                if all_versions and w["kind"] != "copy"
                else None,
                **creative_display.work_copy(copy),
                brief=spec["plan"]["original"],
                plan=creative_display.creation_plan(spec["plan"]),
                quality=creative_display.quality_checks(json.loads(r["quality"])),
                asset=spec["asset"],
                ratio=spec["ratio"],
                poster=base + "/poster",
                titleLayer=base + "/title-layer" if copy.get("titleArtReview") and (folder / "title-layer.png").is_file() else None,
                modelPoster=base + "/model-poster" if copy.get("modelPosterEngine") else None,
                offerPoster=base + "/offer-poster" if copy.get("merchantOfferProof") and w["kind"] == "video" else None,
                post=base + "/post" if w["kind"] == "video" else None,
                download=base + "/download",
                designSource=base + "/design-source"
                if w["kind"] == "poster"
                and (folder / "poster.svg").is_file()
                else None,
                editSource=base + "/edit-source"
                if w["kind"] == "video" and (folder / "edit.zip").is_file()
                else None,
                subtitles=base + "/subtitles" if copy.get("narration") or spec["plan"].get("knowledgeVisual") else None,
                openDesignSource=base + "/open-design-source"
                if w["kind"] == "video" and (folder / "open-design.zip").is_file()
                else None,
                video=base + "/video" if w["kind"] == "video" else None,
            )
        )
    current = next(v for v in versions if v["n"] == w["current"])
    return dict(
        id=w["id"],
        kind=w["kind"],
        created=w["created"],
        current=w["current"],
        title=current["title"] or current["body"],
        cover=current["poster"],
        **({"versions": versions} if all_versions else {}),
    )


@app.get("/api/health")
def health():
    with db() as c:
        c.execute("SELECT 1").fetchone()
        pending = c.execute("SELECT COUNT(*) FROM job WHERE state='queued'").fetchone()[0]
    if not DATA.is_dir():
        abort(503, description="数据目录不可用。")
    return jsonify(ok=True, db="ok", queuePending=pending, version=CORE_VERSION)


@app.get("/api/portrait-templates")
def portrait_catalog():
    from .portrait_templates import public_catalog
    return jsonify(public_catalog())


@app.post("/api/portrait-templates/<template_id>/write-copy")
def portrait_write_copy(template_id):
    from . import portrait_templates, wenan
    if template_id not in portrait_templates.CATALOG:
        abort(404)
    values = body()
    brief = values.get("brief")
    if not isinstance(brief, str) or not brief.strip():
        raise ValueError("请用一句话说明商品、卖点或活动信息。")
    t = reqtenant()
    with db(True) as c:
        security.hit_rate_limit(c, f"tpl-copy:{t}", 20, 60, message="模板文案生成过于频繁，请一分钟后再试。")
    return jsonify(wenan.write_template_copy(portrait_templates.CATALOG[template_id], brief))


@app.post("/api/portrait-templates/reverse")
def portrait_reverse():
    import base64
    from . import portrait_templates, poster_reverse
    values = body()
    ref_id = values.get("reference")
    if not isinstance(ref_id, str) or not ref_id:
        raise ValueError("请先上传一张参考海报图。")
    t = reqtenant()
    with db(True) as rc:
        security.hit_rate_limit(rc, f"tpl-reverse:{t}", 20, 60, message="参考海报解析过于频繁，请一分钟后再试。")
    with db() as c:
        ref_row = owner(c, "asset", ref_id, t)
        ref_path = DATA / t / "assets" / ref_row["id"] / "original.png"
        photo_path = None
        if photo_id := values.get("photo"):
            if not isinstance(photo_id, str):
                raise ValueError("请选择有效素材。")
            photo_row = owner(c, "asset", photo_id, t)
            photo_path = DATA / t / "assets" / photo_row["id"] / "original.png"
    result = poster_reverse.reverse_poster(ref_path)
    output = BytesIO()
    portrait_templates.render_spec(result["template"], values, photo=photo_path).save(output, format="PNG")
    result["png"] = base64.b64encode(output.getvalue()).decode("ascii")
    return jsonify(result)


@app.get("/api/activity-guide")
def activity_template():
    from .activity_guide import TEMPLATE
    return jsonify(TEMPLATE)


@app.post("/api/activity-guide")
@app.post("/api/portrait-templates/<template_id>")
def activity_guide(template_id=None):
    import base64
    from .activity_guide import render
    from . import portrait_templates
    if template_id and template_id not in portrait_templates.CATALOG:
        abort(404)
    values = body()
    t = reqtenant()
    with db(True) as rc:
        security.hit_rate_limit(rc, f"tpl-render:{t}", 30, 60, message="海报渲染过于频繁，请一分钟后再试。")
    paths = {}
    with db() as c:
        for key in (("photo",) if template_id else ("photo", "qr")):
            if asset_id := values.get(key):
                if not isinstance(asset_id, str):
                    raise ValueError("请选择有效素材。")
                row = owner(c, "asset", asset_id, t)
                paths[key] = DATA / t / "assets" / row["id"] / "original.png"
    output = BytesIO()
    poster = portrait_templates.render(template_id, values, **paths) if template_id else render(values, **paths)
    poster.save(output, format="PNG")
    return jsonify(png=base64.b64encode(output.getvalue()).decode("ascii"))


@app.get("/api/poster-recipes")
def poster_recipes():
    return jsonify(list(RECIPES.values()))


@app.get("/api/poster-recipes/<recipe_id>/type/<face>.webp")
def poster_type_preview(recipe_id, face):
    from .gallery_layout import sample_preview
    if recipe_id not in RECIPES or face not in FACES:
        abort(404)
    return send_file(BytesIO(sample_preview(recipe_id, face)), mimetype="image/webp", max_age=86400)


@app.get("/api/state")
def state():
    t = reqtenant()
    try:
        works_limit = max(1, min(int(request.args.get("worksLimit", 100)), 500))
        works_offset = max(0, int(request.args.get("worksOffset", 0)))
        assets_limit = max(1, min(int(request.args.get("assetsLimit", 100)), 500))
        assets_offset = max(0, int(request.args.get("assetsOffset", 0)))
    except ValueError:
        works_limit, works_offset, assets_limit, assets_offset = 100, 0, 100, 0

    at = now()
    with db() as c:
        needs_write = bool(
            c.execute(
                """SELECT 1 FROM subscription s LEFT JOIN subscription_cursor p ON p.order_id=s.order_id
                   WHERE s.tenant=? AND s.starts<=? AND COALESCE(p.months_issued,0)<s.months LIMIT 1""",
                (t, at),
            ).fetchone()
            or c.execute(
                "SELECT 1 FROM credit_lot WHERE tenant=? AND expires<=? AND remaining>0 LIMIT 1",
                (t, at),
            ).fetchone()
            or not c.execute(
                "SELECT 1 FROM credit_lot WHERE tenant=? AND (ref=? OR ref='opening') LIMIT 1",
                (t, "trial:" + t),
            ).fetchone()
        )
    if needs_write:
        with db(True) as wc:
            commerce.issue_due(wc, t)
            wallet.expire(wc, t)
            # Grant a withheld trial as soon as the daily quota allows, before the balance is read.
            trial_ok = grant_trial(wc, t, client_source())
    else:
        trial_ok = True

    with db() as c:
        c.execute("BEGIN")
        unlimited = wallet.unlimited(c, t)
        m = c.execute("SELECT * FROM merchant WHERE id=?", (t,)).fetchone()
        prof = json.loads(m["profile"])
        works_total = c.execute(
            "SELECT COUNT(*) FROM work WHERE tenant=? AND id NOT IN (SELECT work FROM work_trash)",
            (t,),
        ).fetchone()[0]
        work_rows = c.execute(
            """SELECT * FROM work WHERE tenant=? AND id NOT IN (SELECT work FROM work_trash)
               ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?""",
            (t, works_limit, works_offset),
        ).fetchall()
        prefetched = {}
        if work_rows:
            marks = ",".join("?" for _ in work_rows)
            current_map = {w["id"]: w["current"] for w in work_rows}
            for vr in c.execute(
                f"SELECT v.* FROM version v JOIN work w ON w.id=v.work AND w.current=v.n WHERE v.work IN ({marks})",
                tuple(current_map.keys()),
            ):
                if vr["n"] == current_map.get(vr["work"]):
                    prefetched[vr["work"]] = vr
        works = [pack(c, w, prefetched=prefetched) for w in work_rows]
        assets_total = c.execute(
            "SELECT COUNT(*) FROM asset WHERE tenant=?", (t,)
        ).fetchone()[0]
        assets = [
            asset_json(r)
            for r in c.execute(
                "SELECT * FROM asset WHERE tenant=? ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?",
                (t, assets_limit, assets_offset),
            )
        ]
        c.commit()  # End the collection snapshot before weekly() may refresh its cache.
        if request.args.get("collections") == "1":
            return jsonify(workspace=t, works=works, worksTotal=works_total, assets=assets, assetsTotal=assets_total)
        membership = getattr(g, "_store_membership", None)
        actor_id = getattr(g, "_actor_tenant", t)
        actor_login = m["login"]
        if membership and actor_id != t:
            arow = c.execute("SELECT login FROM merchant WHERE id=?", (actor_id,)).fetchone()
            actor_login = arow["login"] if arow else None
        ledger = [] if membership else [
            dict(x)
            for x in c.execute(
                "SELECT delta,note,created FROM ledger WHERE tenant=? ORDER BY id DESC LIMIT 80",
                (t,),
            )
        ]
        jobs = [
            dict(x)
            for x in c.execute(
                "SELECT id,state,work,error,cost,created,json_extract(spec,'$.plan.autoCreation') AS autoCreation FROM job WHERE tenant=? AND work NOT IN (SELECT work FROM work_trash) AND state IN ('queued','running','failed') ORDER BY created DESC,rowid DESC LIMIT 15",
                (t,),
            )
        ]
        recs = weekly(c, t, prof, history(c, t))
        return jsonify(
            profile=prof,
            posterStyles=[{"id": key, **value, "image": RECIPES["style-" + key]["image"]} for key, value in STYLES.items()],
            posterExamples=[{**row, "image": RECIPES["industry-" + row["id"]]["image"]} for row in industry_examples()],
            posterRecipes=list(RECIPES.values()),
            fonts=[
                {"id": r["id"], **json.loads(r["info"])}
                for r in c.execute(
                    "SELECT id,info FROM brand_font WHERE tenant=? ORDER BY created DESC,rowid DESC",
                    (t,),
                )
            ],
            login=actor_login,
            workspace=t,
            storeTeam={"mode": "member", **membership} if membership else {"mode": "owner"},
            personalAgent=personal_agent.enabled(t),
            superuser=False,
            admin=False,
            credits=pricing.available(c, t),
            unlimitedCredits=unlimited,
            unlimitedConsults=unlimited,
            # Shown only when the daily network quota actually withheld the trial.
            trialNote="" if trial_ok or unlimited else TRIAL_NOTE,
            works=works,
            worksTotal=works_total,
            assets=assets,
            assetsTotal=assets_total,
            cases=CASES,
            recs=recs,
            ledger=ledger,
            reservations=[dict(r) for r in c.execute("""SELECT job,action,SUM(amount) amount,created FROM credit_event
                WHERE tenant=? GROUP BY job,action,created ORDER BY MAX(id) DESC LIMIT 80""",(t,))],
            jobs=jobs,
            prices=pricing.current(c),
            videoDurations=[15,30,45] if commerce.subscription(c,t) else [15],
        )


@app.get("/api/topics")
def get_topics():
    t = reqtenant()
    with db() as c:
        profile = json.loads(
            c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
        )
        return jsonify(weekly(c, t, profile, history(c, t)))


@app.post("/api/profile")
def profile():
    t = reqtenant()
    v = body()
    p = {
        k: string(v.get(k), 400 if k == "facts" else 80)
        for k in ("name", "industry", "product", "audience", "facts", "tone", "city")
    }
    tags = v.get("industryTags")
    if tags is not None:
        if not isinstance(tags, list) or len(tags) > 10 or any(not isinstance(tag, str) or not 0 < len(tag.strip()) <= 24 for tag in tags):
            raise ValueError("行业最多可选 10 项，每项不超过 24 字。")
        p["industryTags"] = list(dict.fromkeys(tag.strip() for tag in tags))
        p["industry"] = "、".join(p["industryTags"])
    else:
        p["industryTags"] = [tag for tag in p["industry"].split("、") if tag]
    with db(True) as c:
        previous = json.loads(
            c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
        )
        if previous.get("businessRole"):
            p["businessRole"] = previous["businessRole"]
        font_id = string(v.get("brandFont", previous.get("brandFont", "")), 64)
        if font_id:
            owner(c, "brand_font", font_id, t)
        p["brandFont"] = font_id
        c.execute("UPDATE merchant SET profile=?, onboarding_pending=0 WHERE id=?", (dump(p), t))
    return jsonify(ok=True)


@app.post("/api/fonts")
def upload_font():
    tenant = reqtenant()
    upload = request.files.get("font")
    if not upload:
        raise ValueError("请选择 TTF 或 OTF 文件。")
    data = upload.stream.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("单款字体最大为 32 MB。")
    info = inspect_face(data)
    digest = hashlib.sha256(data).hexdigest()
    with db(True) as c:
        old = c.execute(
            "SELECT id,info FROM brand_font WHERE tenant=? AND digest=?",
            (tenant, digest),
        ).fetchone()
        if old:
            return jsonify(id=old["id"], **json.loads(old["info"]))
        font_id = ident()
        folder = DATA / tenant / "fonts"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / font_id).write_bytes(data)
        c.execute(
            "INSERT INTO brand_font VALUES(?,?,?,?,?)",
            (font_id, tenant, digest, dump(info), now()),
        )
    return jsonify(id=font_id, **info)


@app.get("/api/fonts/<font_id>/sample.png")
def font_sample(font_id):
    tenant = reqtenant()
    with db() as c:
        owner(c, "brand_font", font_id, tenant)
    sample = Image.new("RGB", (760, 104), "#f5f4ec")
    ts = Typesetter(DATA / tenant / "fonts" / font_id)
    ts.draw(
        ImageDraw.Draw(sample),
        "春山入盏   Tea 28.50元",
        (18, 8, 742, 96),
        55,
        "display",
        "#213d30",
    )
    buffer = BytesIO()
    sample.save(buffer, "PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype="image/png")


@app.get("/api/admin/session")
def staff_session():
    with db() as c:
        superuser = is_admin(c)
        role = "superuser" if superuser else staff.role(c)
        actor = "superadmin" if superuser else (session.get("tenant") if role else None)
        mfa = security.mfa_status(c, actor) if actor else {"enabled": False, "recoveryRemaining": 0}
        return jsonify(
            authenticated=bool(role),
            superuser=superuser,
            role=role,
            adminEmailRequired=bool(ADMIN_EMAIL),
            mfaEnabled=mfa["enabled"],
            mfaRecoveryRemaining=mfa["recoveryRemaining"],
        )


def _verify_staff_password(c, group, actor, pw):
    if group == "superuser":
        credential, hashed = admin_credential(c)
        return admin_matches(pw, credential, hashed)
    row = c.execute("SELECT password FROM merchant WHERE id=?", (actor,)).fetchone()
    return bool(row and row["password"] and check_password_hash(row["password"], pw))


@app.post("/api/admin/mfa/<step>")
def admin_mfa(step):
    if step not in ("setup", "enable", "disable"):
        abort(404)
    group = require_admin()
    actor = "superadmin" if group == "superuser" else reqtenant()
    v = body()
    with db(True) as c:
        if step == "setup":
            if not _verify_staff_password(c, group, actor, string(v.get("currentPassword"), 160)):
                abort(403, description="当前密码不正确。")
            if group == "superuser":
                label = ADMIN_EMAIL or "superadmin"
            else:
                row = c.execute("SELECT login FROM merchant WHERE id=?", (actor,)).fetchone()
                label = (row["login"] if row and row["login"] else actor)
            result = security.setup_mfa(c, actor, label)
            audit(c, actor, "初始化两步验证", "")
            return jsonify(**result)
        if step == "enable":
            security.enable_mfa(c, actor, string(v.get("code"), 16))
            audit(c, actor, "启用两步验证", "")
            return jsonify(ok=True, mfaEnabled=True)
        if not _verify_staff_password(c, group, actor, string(v.get("currentPassword"), 160)):
            abort(403, description="当前密码不正确。")
        security.disable_mfa(
            c,
            actor,
            code=string(v.get("code"), 16),
            recovery_code=string(v.get("recoveryCode"), 32),
        )
        audit(c, actor, "关闭两步验证", "")
        return jsonify(ok=True, mfaEnabled=False)


@app.post("/api/admin/login")
def staff_login():
    values = body()
    login = string(values.get("login"), 64).lower()
    password = string(values.get("password"), 160)
    totp = string(values.get("totp"), 16)
    recovery_code = string(values.get("recoveryCode"), 32)
    key = (client_source(), "staff", login)
    sv = None
    with db(True) as c:
        check_signin(key, c)
        if login:
            row = c.execute(
                """SELECT m.id,m.password,m.session_version,s.role FROM merchant m
                JOIN staff_role s ON s.tenant=m.id WHERE m.login=?""",
                (login,),
            ).fetchone()
            if not row or not check_password_hash(row["password"], password):
                fail_signin(key, c)
                abort(403, description="员工账号、密码或后台权限无效。")
            actor, role, sv = row["id"], row["role"], int(row["session_version"] or 1)
        else:
            credential, hashed = admin_credential(c)
            email = values.get("email", "")
            if (not isinstance(email, str) or email.strip().lower() != ADMIN_EMAIL
                    or not admin_matches(password, credential, hashed)):
                fail_signin(key, c)
                abort(403, description="管理员邮箱或管理密码不正确。" if ADMIN_EMAIL else "管理密码不正确。")
            actor, role = "superadmin", "superuser"
        mfa = security.mfa_status(c, actor)
        if mfa["enabled"]:
            if not totp and not recovery_code:
                return jsonify(error="请输入两步动态验证码或一次性恢复码。", mfaRequired=True), 403
            if not security.verify_mfa_challenge(c, actor, code=totp, recovery_code=recovery_code):
                fail_signin(key, c)
                abort(403, description="两步验证码或恢复码不正确。")
        audit(c, actor, "管理登录", "")
        security.clear_signin(c, *key)
    session.clear()
    session["tenant"] = actor
    if sv is not None:
        session["sv"] = sv
    if role == "superuser":
        session["admin"] = admin_token(credential)
    return jsonify(
        authenticated=True,
        role=role,
        superuser=role == "superuser",
        adminEmailRequired=bool(ADMIN_EMAIL),
        mfaEnabled=mfa["enabled"],
    )


@app.post("/api/admin/creator")
def admin_creator():
    values = body()
    login = string(values.get("login"), 64).lower()
    bind = values.get("bind")
    with db(True) as c:
        if not is_admin(c):
            abort(403, description="仅超级管理员可设置自己的创作账号。")
        if not login or type(bind) is not bool:
            raise ValueError("请选择已注册的商家账号。")
        merchant = c.execute("SELECT id,password FROM merchant WHERE login=?", (login,)).fetchone()
        if not merchant:
            raise ValueError("找不到这个商家账号。")
        tenant = merchant["id"]
        if bind:
            key = (client_source(), "creator", login)
            check_signin(key, c)
            if not merchant["password"] or not check_password_hash(merchant["password"], string(values.get("password"), 160)):
                fail_signin(key, c)
                abort(403, description="商家账号密码不正确。")
            security.clear_signin(c, *key)
            if c.execute("SELECT 1 FROM staff_role WHERE tenant=?", (tenant,)).fetchone():
                raise ValueError("员工账号不能绑定为超级管理员的创作账号。")
            current = c.execute("SELECT tenant FROM admin_creator").fetchone()
            if current:
                if current["tenant"] == tenant:
                    return jsonify(ok=True)
                raise ValueError("请先解除原创作账号的绑定。")
            c.execute("INSERT INTO admin_creator(id,tenant,owner_key) VALUES(1,?,?)", (tenant, ADMIN_CREATOR_KEY))
        elif not c.execute("DELETE FROM admin_creator WHERE tenant=?", (tenant,)).rowcount:
            raise ValueError("绑定已变更，请刷新。")
        audit(c, "superadmin", "绑定不限量创作账号" if bind else "解除不限量创作账号", tenant)
    return jsonify(ok=True)


@app.post("/api/admin/logout")
def staff_logout():
    session.clear()
    return jsonify(ok=True)


def _validate_new_password(v):
    pw = v.get("newPassword")
    if not isinstance(pw, str) or not 8 <= len(pw) <= 160 or pw != pw.strip():
        raise ValueError("新密码需要 8–160 位，首尾不能包含空格。")
    if pw != v.get("confirmPassword"):
        raise ValueError("两次输入的新密码不一致。")
    return pw


@app.post("/api/account/<action>")
def account(action):
    if action not in ("login", "register", "logout", "password", "revoke-sessions", "reset-password"):
        abort(404)
    if action == "logout":
        session.clear()
        return jsonify(ok=True)
    v = body()
    source = client_source()
    if action == "password":
        t = session.get("tenant")
        if not t:
            abort(401, description="请先登录商家账号。")
        new_pw = _validate_new_password(v)
        current_pw = string(v.get("currentPassword"), 160)
        with db(True) as c:
            row = c.execute(
                "SELECT id,login,password,session_version FROM merchant WHERE id=?", (t,)
            ).fetchone()
            sv = session.get("sv")
            if (
                not row
                or not row["login"]
                or (sv is not None and sv != row["session_version"])
                or (sv is None and int(row["session_version"] or 1) > 1)
            ):
                session.clear()
                abort(401, description="请先登录商家账号。")
            if not row["password"] or not check_password_hash(row["password"], current_pw):
                abort(403, description="当前密码不正确。")
            new_sv = int(row["session_version"] or 1) + 1
            c.execute(
                "UPDATE merchant SET password=?,session_version=? WHERE id=?",
                (generate_password_hash(new_pw), new_sv, t),
            )
            audit(c, t, "修改商家密码", "")
        session["sv"] = new_sv
        session.permanent = True
        return jsonify(ok=True, sessionVersion=new_sv)
    if action == "revoke-sessions":
        t = session.get("tenant")
        if not t:
            abort(401, description="请先登录商家账号。")
        with db(True) as c:
            row = c.execute(
                "SELECT id,login,session_version FROM merchant WHERE id=?", (t,)
            ).fetchone()
            sv = session.get("sv")
            if (
                not row
                or not row["login"]
                or (sv is not None and sv != row["session_version"])
                or (sv is None and int(row["session_version"] or 1) > 1)
            ):
                session.clear()
                abort(401, description="请先登录商家账号。")
            new_sv = int(row["session_version"] or 1) + 1
            c.execute("UPDATE merchant SET session_version=? WHERE id=?", (new_sv, t))
            audit(c, t, "退出全部设备", "")
        session.clear()
        return jsonify(ok=True)
    if action == "reset-password":
        new_pw = _validate_new_password(v)
        token = string(v.get("token"), 200)
        with db(True) as rc:
            security.hit_rate_limit(rc, f"reset:{source}", 15, 600, message="重置尝试过于频繁，请十分钟后再试。")
        with db(True) as c:
            t = security.consume_reset_token(c, token)
            row = c.execute("SELECT session_version FROM merchant WHERE id=?", (t,)).fetchone()
            if not row:
                raise ValueError("重置码对应的账号不存在。")
            new_sv = int(row["session_version"] or 1) + 1
            c.execute(
                "UPDATE merchant SET password=?,session_version=? WHERE id=?",
                (generate_password_hash(new_pw), new_sv, t),
            )
            audit(c, t, "通过重置码重设密码", "")
        session.clear()
        return jsonify(ok=True)

    login = string(v.get("login"), 64).lower()
    pw = string(v.get("password"), 160)
    if not login or len(pw) < 8:
        raise ValueError("请填写账号，并使用至少 8 位的密码。")
    key = (source, "account", login)
    sv = 1
    if action == "register" and not security.is_loopback(source):
        reg_limit = int(os.getenv("TRUPIC_REGISTER_LIMIT") or 20)
        with db(True) as rc:
            security.hit_rate_limit(rc, f"reg:{source}", reg_limit, 3600, message="当前网络注册过于频繁，请稍后再试。")
    with db(True) as c:
        if action == "register":
            if c.execute("SELECT id FROM merchant WHERE login=?", (login,)).fetchone():
                raise ValueError("账号已被使用，请登录或换一个名称。")
            t = session.get("tenant")
            if not t:
                t = ident()
                tenant_new(c, t)
            else:
                existing = c.execute("SELECT login,session_version FROM merchant WHERE id=?", (t,)).fetchone()
                if not existing:
                    t = ident()
                    tenant_new(c, t)
                elif existing["login"]:
                    raise ValueError("当前工作空间已绑定账号。")
                else:
                    sv = int(existing["session_version"] or 1)
            c.execute(
                "UPDATE merchant SET login=?,password=?,bound_at=?,bound_surface=current_surface() WHERE id=?",
                (login, generate_password_hash(pw), now(), t),
            )
        else:
            check_signin(key, c)
            r = c.execute("SELECT id,password,session_version FROM merchant WHERE login=?", (login,)).fetchone()
            if not r or not check_password_hash(r["password"], pw):
                fail_signin(key, c)
                abort(401, description="账号或密码不正确。")
            t = r["id"]
            sv = int(r["session_version"] or 1)
        growth.bind_link(c, t, string(v.get("invite"), 64), string(v.get("channel"), 64), new=action == "register")
        grant_trial(c, t, source)
        security.clear_signin(c, *key)
    session.clear()
    session["tenant"] = t
    session["sv"] = sv
    session.permanent = True
    return jsonify(ok=True)


@app.post("/api/assets")
def upload():
    t = reqtenant()
    f = request.files.get("image")
    if not f:
        raise ValueError("请选择素材图片。")
    style_upload = request.form.get("purpose") == "style"
    if style_upload and request.form.get("authorized") != "true":
        raise ValueError("请确认有权使用这张风格参考图。")
    id = ident()
    folder = DATA / t / "assets" / id
    try:
        info = inspect_upload(f.stream, folder)
        if style_upload:
            from .reference_style import extract
            f.stream.seek(0)
            info["styleProfile"] = extract(f.stream)
        with db(True) as c:
            c.execute(
                "INSERT INTO asset VALUES(?,?,?,?,?)",
                (
                    id,
                    t,
                    string(Path(f.filename or "素材").name, 100),
                    dump(info),
                    now(),
                ),
            )
            object_storage.enqueue(c,folder,{"original.png",info["file"]})
            return jsonify(
                asset_json(
                    c.execute("SELECT * FROM asset WHERE id=?", (id,)).fetchone()
                )
            )
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


@app.get("/api/assets/<id>/<mode>")
def asset_file(id, mode):
    with db() as c:
        r = owner(c, "asset", id, reqtenant())
    name = "original.png" if mode == "original" else json.loads(r["info"])["file"]
    return send_file(DATA / r["tenant"] / "assets" / id / name)


@app.delete("/api/assets/<id>")
def delete_asset(id):
    t = reqtenant()
    with db(True) as c:
        owner(c, "asset", id, t)
        if c.execute(
            """SELECT 1 FROM job WHERE tenant=? AND (json_extract(spec,'$.asset')=? OR
               EXISTS (SELECT 1 FROM json_each(spec,'$.plan.references') WHERE json_extract(value,'$.id')=?)) LIMIT 1""",
            (t,id,id),
        ).fetchone():
            raise ValueError("已有任务引用此素材，需保留以供版本回看。")
        object_storage.forget(c,DATA / t / "assets" / id)
        c.execute("DELETE FROM asset WHERE id=?", (id,))
    shutil.rmtree(DATA / t / "assets" / id, ignore_errors=True)
    return jsonify(ok=True)


def plan_spec(c, t, v, *, original_photo=False, agent_profile=None):
    brief = string(v.get("brief"), 1200)
    kind = string(v.get("kind"))
    ratio = string(v.get("ratio") or ("story" if kind == "video" else "portrait"))
    if len(brief) < 2 or kind not in COST or ratio not in SIZES:
        raise ValueError("请填写创作需求，并选择有效的作品类型和画幅。")
    recipe = selected_recipe(v.get("recipeId"))
    if recipe and kind != "poster":
        raise ValueError("这张样张用于制作海报，请重新选择作品类型。")
    output = output_spec(kind, ratio, v.get("resolution"), v.get("dpi"))
    asset = string(v.get("asset"), 60)
    policy = string(v.get("assetMode"), 16)
    if asset:
        a = owner(c, "asset", asset, t)
        if json.loads(a["info"])["risk"] and kind != "copy":
            raise ValueError("这张图片无法可靠还原商品，请更换清晰原图。")
        if (
            kind != "copy"
            and not (original_photo and policy == "original")
            and json.loads(a["info"])["action"] == "主体抠图"
            and v.get("assetConfirmed") is not True
        ):
            raise ValueError("请先核对并确认商品主体及标识清晰完整。")
    region = v.get("identityRegion") if kind != "copy" else None
    if kind != "copy" and FIDELITY.search(brief):
        if not asset:
            raise ValueError(
                "这项需求需要还原实际商品，请先添加能看清包装与标识的原图。"
            )
        if not region or v.get("assetConfirmed") is not True:
            raise ValueError("请核对原图并标出要保真的商品标识或包装文字。")
    if region is not None:
        if not asset:
            raise ValueError("请先选择商品原图。")
        if v.get("assetConfirmed") is not True:
            raise ValueError("请核对原图并确认标识清晰完整。")
        validate_region(DATA / t / "assets" / asset / "original.png", region)
    prof = json.loads(
        c.execute("SELECT profile FROM merchant WHERE id=?", (t,)).fetchone()[0]
    )
    if agent_profile is not None:
        prof = agent_profile
    if not any(
        [prof.get("product"), prof.get("industry"), len(brief) > 6]
    ) and brief in (
        "做个海报",
        "做宣传",
        "帮我宣传",
        "写文案",
        "做海报",
        "做视频",
        "做张海报",
    ):
        raise ValueError("想宣传什么商品或门店？请补充一句，或先填写商家档案。")
    from .product_bundle import saved_brand
    kit = saved_brand(c, t) if kind in ("poster", "video") else {}
    if kit.get("name"):
        prof = {**prof, "name": kit["name"]}
    promoted = string(v.get("promotedItem"), 80)
    if promoted:
        prof = {**prof, "product": promoted}
        if recipe and brief == recipe["brief"] and not matches_subject(recipe, promoted):
            brief = f"给{promoted}做一张海报，沿用所选样张的版式与用光。"
    rule = active_rule(c, t)
    retrieved = retrieve_method(c, brief, prof)
    if retrieved:
        rule = {**rule, "method": retrieved["method"]}
    plan = prepare(
        brief,
        prof,
        [] if agent_profile is not None else history(c, t),
        rule,
        recipe.get("reference", "") if recipe else string(v.get("reference")),
        string(v.get("facts"), 2400),
    )
    ref = c.execute(
        "SELECT c.id,c.title,c.lesson,c.kind,c.source,c.license FROM cases c JOIN rules r ON c.id=r.case_id WHERE r.id=? AND c.status='approved' AND c.category!='反面案例'",
        (plan["ruleId"],),
    ).fetchone()
    if kit:
        plan["brandKit"] = kit
    plan["promotedItem"] = promoted or prof.get("product", "")
    plan["industryTags"] = prof.get("industryTags", [prof["industry"]] if prof.get("industry") else [])
    plan["businessGoal"] = string(v.get("businessGoal"), 40)
    if plan["businessGoal"]:
        plan["goal"] = plan["businessGoal"]
        plan["briefGoal"] = plan["businessGoal"]
    plan["output"] = output
    plan["kind"] = kind
    if kind == "poster":
        from .creative import copy_inputs
        initial = copy_inputs(plan)
        if initial["offer"]:
            # The signed quote keeps the source facts even if a later draft loses a field.
            plan["requiredDeal"] = {k: initial[k] for k in ("offer", "terms")}
    if v.get("shotClips"):
        if kind != "video":
            raise ValueError("实拍镜头用于视频创作。")
        plan["shotClips"] = montage.bind(c, t, v["shotClips"], output.get("duration", 9), owner)
    if recipe:
        apply_recipe(plan, recipe, asset, promoted)
    if kind == "poster" and region:
        plan["identityRegion"] = region
    if kind == "poster":
        from .visual_studies import prepare as prepare_study
        prepare_study(plan, asset)
    if kind in ("poster", "video") and v.get("visualDetail") is not None:
        plan["markedDetail"] = merchant_detail(v, DATA / t / "assets" / asset / "original.png" if asset else None)
    if kind in ("poster", "video"):
        plan["visualSource"] = (
            "concept" if not asset else
            "cutout" if policy != "original" and json.loads(a["info"])["file"] == "subject.png"
            else "photograph"
        )
        if asset and kind == "poster":
            filename = "original.png" if policy == "original" else json.loads(a["info"])["file"]
            plan["photoFeatures"] = photo_layout_features(DATA / t / "assets" / asset / filename)
        plan["lettering"] = string(v.get("lettering") or "auto")
        if plan["lettering"] not in LETTERING_OPTIONS:
            raise ValueError("请选择支持的图形文字组合。")
        font_id = string(v.get("fontId") or "profile", 64)
        if font_id == "art-title":
            plan["artTitleRequested"] = True
            font_id = "builtin"
        if font_id.startswith("face:"):
            selected_face = font_id.removeprefix("face:")
            if selected_face not in FACES:
                raise ValueError("请选择有效的标题字体。")
            plan["titleTypeface"] = selected_face
        plan["design"] = choose_style(plan, recipe["style"] if recipe else string(v.get("posterStyle") or "auto"))
        if recipe:
            plan["layoutOverride"] = True
        if plan["design"]["id"] == "ipscene" and not asset:
            raise ValueError("请先上传品牌角色参考图，才能保留角色的轮廓、配件和颜色。")
        if font_id == "profile":
            font_id = kit.get("font") or prof.get("brandFont", "")
        if font_id and font_id != "builtin" and not plan.get("titleTypeface"):
            row = owner(c, "brand_font", font_id, t)
            plan["brandType"] = {"id": font_id, "name": json.loads(row["info"])["name"]}
    if ref:
        plan["learnedMethod"] = {
            "case": ref["title"],
            **{k: ref[k] for k in ("id", "lesson", "kind", "source", "license")},
        }
    if retrieved:
        plan["retrievedMethod"] = retrieved
    source = string(v.get("source") or "一句话创作", 100)
    if topic_id := string(v.get("topicId"), 64):
        record = c.execute(
            "SELECT item FROM topic_record WHERE tenant=? AND id=?", (t, topic_id)
        ).fetchone()
        if not record:
            raise ValueError("此主题已不可用，请重新选题。")
        item = json.loads(record["item"])
        check_topic(c, t, item)
        plan["topic"] = {
            k: item[k] for k in ("title", "week", "basis", "source", "relevance", "recentUses", "eventId", "starts", "ends") if k in item
        }
        plan["topic"]["id"] = topic_id
        source = item["id"]
    attach_skills(plan, kind, overrides=effective_versions(c, t))
    return dict(
        plan=plan,
        kind=kind,
        ratio=ratio,
        asset=asset,
        assetMode=policy,
        identityRegion=region,
        variant=0,
        source=source,
    )


@app.post("/api/copy-options")
def copy_options():
    v = body()
    return jsonify(options=choices_for_quote(quotes, string(v.get("quote"), 1_000_000), reqtenant(), v.get("previousTitles")))


@app.post("/api/preview")
def preview():
    t = reqtenant()
    with db() as c:
        s = plan_spec(c, t, body())
        cost = pricing.snapshot(s, pricing.current(c))
    model_poster.plan_draft(s)
    if needs_original(s):
        raise ValueError(UPLOAD_MESSAGE)
    preflight(s, DATA / t / "assets")
    optimize(s, infer=not direct_photo(s["plan"]))
    poster_prompt = None
    if s["kind"] == "poster":
        draft = draft_copy(s["plan"])
        apply_poster_layout(s["plan"], draft)
        poster_prompt = full_poster_prompt(s["plan"], draft)
    token = quotes.dumps({"tenant": t, "spec": s, "cost": cost})
    analytics_events.record_quote(t, "studio")
    return jsonify(
        plan=creative_display.creation_plan(s["plan"]),
        fullPosterPrompt=poster_prompt,
        requiresCopyChoice=s["kind"] == "poster",
        cost=cost,
        kind=s["kind"],
        ratio=s["ratio"],
        engine=model.engine_name() or "未启用文字模型",
        recipeChoice=recipe_option(quotes, token, s, single=True),
        quote=token,
    )


def enough(c, t, cost):
    commerce.issue_due(c,t)
    wallet.expire(c,t)
    if not wallet.unlimited(c, t) and pricing.available(c, t) < cost:
        raise ValueError("可用积分不足。")


def moment_spec(c, tenant, request):
    asset = string(request.get("asset"), 60)
    note = request.get("note", "")
    if not asset:
        raise ValueError("请先拍照或选一张照片。")
    if not isinstance(note, str) or len(note) > 140:
        raise ValueError("补充说明最多 140 字。")
    note = note.strip()
    row = owner(c, "asset", asset, tenant)
    folder = DATA / tenant / "assets" / asset
    info = {**json.loads(row["info"]), "path": folder / "subject.png"}
    cutout = qualified_cutout(info, True)
    ratio = request.get("ratio", "portrait")
    if ratio not in ("portrait", "story"):
        raise ValueError("朋友圈画幅请选择 3:4 或 9:16。")
    brief = "用实拍商品做今天的朋友圈图文。" + note
    spec = plan_spec(c, tenant, dict(
        kind="poster", brief=brief, facts=note, asset=asset,
        assetMode="processed" if cutout else "original", assetConfirmed=cutout,
        posterStyle="auto", ratio=ratio, resolution=1080, dpi=72, source="今天的朋友圈",
    ), original_photo=True)
    spec["plan"]["moment"] = dict(note=note, workflowVersion=2)
    if spec["plan"].get("posterStudy") == "portrait":
        spec["assetMode"] = "original"
        spec["plan"]["visualSource"] = "photograph"
    if cutout:
        spec["plan"]["moment"]["roundSubject"] = moments.round_subject(info["path"])
    return spec


def enqueue(t, v, work=None, *, moment=False, agent_reserve=None):
    key = string(v.get("requestKey"), 90)
    if not key or (key.startswith("agent:") and not agent_reserve):
        raise ValueError("缺少有效请求标识，请刷新后再试。")
    with db(True) as c:
        old = c.execute(
            "SELECT id,work,state FROM job WHERE tenant=? AND request_key=?", (t, key)
        ).fetchone()
        if old:
            return dict(old)
        if work:
            w = owner(c, "work", work, t)
            if c.execute(
                "SELECT 1 FROM job WHERE work=? AND state IN ('queued','running')",
                (work,),
            ).fetchone():
                raise ValueError("此作品仍在生成新版本，请稍后再试。")
            try:
                q = quotes.loads(v.get("quote") or "", salt="revision", max_age=1800)
            except BadSignature:
                raise ValueError("请先查看并确认修改报价。")
            if q["tenant"] != t or q["work"] != work:
                abort(403)
            if (agent_reserve or q["action"] == "h3-background") and q.get("currentAtQuote") != w["current"]:
                abort(409, description="原作品已有新版本，请刷新修改报价。")
            if type(v.get("confirmedCost")) is not int or v["confirmedCost"] != q["cost"] or v.get("confirmed") is not True:
                raise ValueError("请确认本次修改的总积分。")
            r = c.execute("SELECT spec,copy FROM version WHERE work=? AND n=?", (work,q["base"])).fetchone()
            s = json.loads(r["spec"])
            s["plan"].pop("agentTask", None)
            s.pop("filmSourceVersion", None)
            s.pop("backgroundSourceVersion", None)
            s.pop("posterCopySource", None)
            s.pop("ratioReference", None)
            s.pop("backgroundApproval", None)
            s["plan"].pop("videoProviderReceipt", None)
            s.pop("endingTake", None)
            cost = q["cost"]
            s["pricingSnapshot"] = q["pricingSnapshot"]
            nxt = c.execute("SELECT MAX(n)+1 FROM version WHERE work=?", (work,)).fetchone()[0]
            s["variant"] = nxt - 1
            revisions.prepare(s, json.loads(r["copy"]), q["action"], q.get("ratio"), v.get("option", 0),q.get("instruction"),q.get("field"),q.get("region"))
            if q.get("ratioReference"):
                s["ratioReference"] = dict(work=work, version=q["base"])
            if isinstance(q.get("instruction"), dict) and "approvedAddition" in q["instruction"]:
                s["posterCopySource"] = dict(work=work, version=q["base"])
            s.pop("titleArtSourceVersion", None)
            if art_selection := q.get("artTitleModel"):
                s["plan"]["artTitleModel"] = art_selection
                s["titleArtSourceVersion"] = q["base"]
            if selection := q.get("modelPoster"):
                s["plan"]["modelPoster"] = selection
                s["regenerateModelPoster"] = True
            else:
                s.pop("regenerateModelPoster", None)
                s["plan"].pop("modelPoster", None)
            s.pop("reuseCloudSet", None)
            if q["action"] != "h3-background" and s["plan"].get("videoMotion") == "economy":
                s["reuseCloudSet"] = True
            if q["action"] == "h3-background":
                from .video_api import economy_config
                approval = hashlib.sha256(v["quote"].encode()).hexdigest()
                if c.execute("SELECT 1 FROM job WHERE tenant=? AND work=? AND json_extract(spec,'$.backgroundApproval')=?",
                             (t, work, approval)).fetchone():
                    abort(409, description="此背景报价已提交，请查看原任务或从原任务重试。")
                economy_config()
                s["variant"] = json.loads(r["spec"])["variant"]
                s["backgroundSourceVersion"] = q["base"]
                s["backgroundApproval"] = approval
            if q.get("rewrite"):
                s["replacement"] = q["rewrite"]
            if q.get("reuseFilm"):
                s["variant"] = json.loads(r["spec"])["variant"]
                s["filmSourceVersion"] = q["base"]
            if q.get("endingPreview") and not q.get("endingTake"):
                raise ValueError("请先试听并选择片尾读法。")
            if q.get("endingTake"):
                if not agent_reserve:
                    raise ValueError("请在营销助理中确认试听后的报价。")
                s["endingTake"] = q["endingTake"]
            if q["action"] == "region":
                s["variant"] = json.loads(r["spec"])["variant"]
                s["regionEdit"] = dict(work=work,version=q["base"],box=q["region"],instruction=q["instruction"])
            if q["action"] == "ratio" or q.get("duplicate"):
                s["plan"]["sourceVersion"] = {"work": work, "version": q["base"]}
                work, nxt = ident(), 1
        else:
            if moment:
                s = moment_spec(c, t, v)
            elif v.get("quote"):
                try:
                    q = quotes.loads(v["quote"], max_age=1800)
                except BadSignature:
                    raise ValueError("这份方案已过期，请返回重新分析。")
                if q["tenant"] != t:
                    abort(403)
                if "spec" not in q:
                    raise ValueError("请使用单项作品的创作方案。")
                s = q["spec"]
                check_topic(c, t, s["plan"].get("topic"))
                if s["asset"]:
                    owner(c, "asset", s["asset"], t)
            else:
                s = plan_spec(c, t, v)
            if needs_original(s):
                raise ValueError(UPLOAD_MESSAGE)
            if s["kind"] == "poster" and not moment:
                apply_choice(s, selected_copy(quotes, v))
            cost = pricing.quoted_cost(s) if v.get("quote") and not moment else pricing.snapshot(s, pricing.current(c))
            work = ident()
            nxt = 1
            if (moment or cost) and (type(v.get("confirmedCost")) is not int or v["confirmedCost"] != cost or v.get("confirmed") is not True):
                raise ValueError("本次用量已更新，请查看按钮上的积分后再制作。" if moment else "请确认本次积分用量后再制作。")
        enough(c, t, cost)
        id = ident()
        if agent_reserve:
            agent_reserve(c, id, s)
        c.execute(
            "INSERT INTO job(surface,id,tenant,request_key,spec,state,cost,work,version,error,created) VALUES(current_surface(),?,?,?,?,?,?,?,?,?,?)",
            (id, t, key, dump(s), "queued", cost, work, nxt, None, now()),
        )
        wallet.reserve_production(c,t,id,cost)
    pool.submit(produce, id)
    return dict(id=id, state="queued", work=work)


@app.get("/api/moments/price")
def moment_price():
    tenant = reqtenant()
    with db() as c:
        return jsonify(cost=pricing.current(c)["poster"], workspace=tenant, personalAgent=personal_agent.enabled(tenant))


@app.post("/api/moments")
def create_moment():
    return jsonify(enqueue(reqtenant(), body(), moment=True))


@app.post("/api/jobs")
def create_job():
    return jsonify(enqueue(reqtenant(), body()))


@app.post("/api/works/<id>/revision-quote")
def revision_quote(id):
    return jsonify(make_revision_quote(reqtenant(), id, body()))


def make_revision_quote(t, id, v):
    with db() as c:
        w = owner(c, "work", id, t)
        base = v.get("base", w["current"])
        r = c.execute("SELECT spec,copy FROM version WHERE work=? AND n=?", (id, base)).fetchone()
        if not r:
            abort(404)
        spec, cp = json.loads(r["spec"]), json.loads(r["copy"])
        action = v.get("action", "revision")
        options = revisions.short_options(cp) if action == "shorten" else []
        if action == "moment-copy" and "moment" in spec["plan"]:
            options = moments.drafts(spec["plan"])
        instruction = v.get("instruction")
        previous_offer = spec["plan"].get("merchantOffer")
        if v.get("product") and v["product"] != (previous_offer or {}).get("product"):
            raise ValueError("这次写的商品名与原作品不同，请选择对应商品的作品。")
        wants_ending = v.get("endingPreview") is True or action == "ending"
        if wants_ending and (spec["kind"] != "video" or not spec["plan"].get("productNarration") or not cp.get("narration")):
            raise ValueError("请选择一条已交付的逐镜口播商品短片。")
        if action == "edit":
            instruction = revisions.resolve_instruction(spec,cp,instruction,v.get("field"))
        revisions.prepare(spec, cp, action, v.get("ratio"),instruction=instruction,field=v.get("field"),region=v.get("region"))
        offer = spec["plan"].get("merchantOffer")
        reuse_film = bool(spec["kind"] == "video" and cp.get("narration") and
                          (wants_ending or (action == "edit" and offer and offer != previous_offer)))
        film_scope = None
        if action == "h3-background":
            from .video_api import economy_config
            from .film_background import verify_archive
            if wants_ending or v.get("duplicate"):
                raise ValueError("动态背景对照需保留原音轨和同一作品。")
            economy_config()
            verify_archive(DATA / t / "works" / id / str(base) / "edit.zip", cp["storyboard"], spec["plan"]["output"])
            film_scope = dict(storyboard=cp["storyboard"], productNarration=True, merchantOffer=offer,
                              videoMotion="economy", deliveries=["仅替换动态背景，沿用商品图、口播、字幕及价格"])
        if reuse_film:
            film_scope = dict(storyboard=storyboard(spec["plan"], spec["replacement"]), productNarration=True,
                              merchantOffer=offer, previousOffer=previous_offer, voiceRevision=wants_ending,
                              deliveries=["短片、活动海报、字幕、配文"] if offer else ["短片、字幕、配文"])
        rewrite = None
        if action == "revision":
            rewrite = generate_copy(spec["plan"], revision_note="在保留事实与指定标题的前提下，换一个创意角度。上一稿标题：" + cp["title"])
            if rewrite.get("reviewFlag"):
                raise ValueError(rewrite.get("callError") or rewrite.get("revisionNote") or rewrite["reviewFlag"])
            spec["replacement"] = rewrite
        selection = art_selection = None
        ratio_reference = False
        if spec["plan"].get("artTitleModel") and action != "region":
            channel, cfg = model_poster.connection(False)
            art_selection = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
        if spec["plan"].get("posterOutput") == "model":
            additions = isinstance(instruction, dict) and "approvedAddition" in instruction
            has_reference = bool(spec.get("asset") or action == "region" or additions)
            if action == "ratio" and not has_reference:
                # Concept art has no source photo. Reuse the selected edition if the
                # configured model supports editing, otherwise retain text-only routing.
                try:
                    channel, cfg = model_poster.connection(True)
                    ratio_reference = True
                except ValueError:
                    channel, cfg = model_poster.connection(False)
            else:
                channel, cfg = model_poster.connection(has_reference)
            selection = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
        elif cp.get("modelPosterEngine") and action in ("layout", "image", "ratio", "redesign", "edit", "shorten", "revision"):
            channel, cfg = model_poster.connection(bool(spec.get("asset")))
            selection = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
        cost = pricing.snapshot(spec, pricing.current(c), "revision")
        quote = quotes.dumps(dict(tenant=t, work=id, base=base, currentAtQuote=w["current"], action=action, rewrite=rewrite, ratio=v.get("ratio"), ratioReference=ratio_reference,
                                  **({"approvalId": ident()} if action == "h3-background" else {}),
                                  reuseFilm=reuse_film, endingPreview=wants_ending, modelPoster=selection, artTitleModel=art_selection,
                                  pricingSnapshot=spec["pricingSnapshot"], cost=cost, instruction=instruction,field=v.get("field"),region=v.get("region"),duplicate=v.get("duplicate") is True), salt="revision")
        return dict(cost=cost, options=options, quote=quote, filmScope=film_scope, modelPoster=bool(selection), posterOutput=spec["plan"].get("posterOutput"),
                    changes={k:spec["replacement"].get(k) for k in ("title","body","cta","offer","terms")} if action in ("edit","revision","ending") else None)


@app.post("/api/works/<id>/revise")
def revise(id):
    return jsonify(enqueue(reqtenant(), body(), id))


def produce(id):
    from .store import model_job
    with db() as c:
        job = c.execute("SELECT tenant,work,version FROM job WHERE id=? AND state='queued'", (id,)).fetchone()
    if not job:
        return
    dest = DATA / job["tenant"] / "works" / job["work"] / str(job["version"])
    dest.mkdir(parents=True, exist_ok=True)
    # Separate servers can share the queue, finished pixels and provider checkpoints.
    with (dest / ".worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        token = model_job.set(id)
        tenant_token = model_tenant.set(job["tenant"])
        with ACTIVE_LOCK:
            ACTIVE.add(id)
        try:
            return produce_job(id)
        finally:
            with ACTIVE_LOCK:
                ACTIVE.discard(id)
            model_tenant.reset(tenant_token)
            model_job.reset(token)


def worker_alive(pid, claimed=None):
    """A recycled process ID must not keep a job from an earlier process running forever."""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    if claimed is None:
        return True
    try:
        started = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
            env={**os.environ, "LC_ALL": "C"}, timeout=5,
        ).stdout.strip()
        boot = dt.datetime.strptime(started, "%a %b %d %H:%M:%S %Y").astimezone(dt.UTC)
        return boot <= dt.datetime.fromisoformat(claimed)
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


def recover_jobs():
    """Requeue running jobs whose worker died before settling. Credits stay reserved once."""
    with db() as c:
        rows = c.execute(
            "SELECT id,tenant,worker_pid,worker_started,created FROM job WHERE state='running'"
        ).fetchall()
        with ACTIVE_LOCK:
            tracked = set(RECOVERIES)
        if tracked:
            # Only a finished job clears its recovery count; a requeued job keeps it.
            marks = ",".join("?" for _ in tracked)
            finished = {
                r[0]
                for r in c.execute(
                    f"SELECT id FROM job WHERE state IN ('complete','failed') AND id IN ({marks})",
                    tuple(tracked),
                )
            }
            with ACTIVE_LOCK:
                for id in finished:
                    RECOVERIES.pop(id, None)
    with ACTIVE_LOCK:
        active = set(ACTIVE)
    recovered = []
    for j in rows:
        if j["id"] in active:
            continue
        if j["worker_pid"] != os.getpid() and worker_alive(j["worker_pid"], j["worker_started"] or j["created"]):
            continue
        owner = (j["id"], j["worker_pid"], j["worker_started"])
        if RECOVERIES.get(j["id"], 0) >= 2:
            # The same job keeps losing its worker: release the reservation instead of re-running.
            with db(True) as c:
                if c.execute("UPDATE job SET state='failed',error=?,stage=NULL WHERE id=? AND state='running' AND worker_pid IS ? AND worker_started IS ?",
                             ("制作中断，预占积分已退回。请重试。", *owner)).rowcount:
                    wallet.finish(c, j["tenant"], j["id"], False)
            RECOVERIES.pop(j["id"], None)
            continue
        with db(True) as c:
            if c.execute("UPDATE job SET state='queued',stage=NULL WHERE id=? AND state='running' AND worker_pid IS ? AND worker_started IS ?", owner).rowcount:
                RECOVERIES[j["id"]] = RECOVERIES.get(j["id"], 0) + 1
                recovered.append(j["id"])
    for id in recovered:
        pool.submit(produce, id)
    return recovered


def produce_job(id):
    with db(True) as c:
        j = c.execute(
            "SELECT * FROM job WHERE id=? AND state='queued'", (id,)
        ).fetchone()
        if not j:
            return
        c.execute(
            "UPDATE job SET state='running',worker_pid=?,worker_started=? WHERE id=?", (os.getpid(), now(), id)
        )
    t, work, n = j["tenant"], j["work"], j["version"]
    s = json.loads(j["spec"])
    p = s["plan"]
    p.setdefault("kind", s["kind"])
    dest = DATA / t / "works" / work / str(n)

    def stage(message):
        with db(True) as c:
            if not c.execute("UPDATE job SET stage=? WHERE id=? AND state='running' AND worker_pid=?",
                             (message, id, os.getpid())).rowcount:
                raise ValueError("任务已由其他制作进程接手。")

    try:
        stage("正在准备素材和文案")
        locked_background = s.get("backgroundSourceVersion")
        if not locked_background and ((p.get("autoCreation") and model.route("vision")["model"]) or (not p.get("bundleRole") and not p.get("autoCreation"))):
            preflight(s, DATA / t / "assets")
        cached_copy = j["copy_checkpoint"]
        if (cached_copy and p.get("autoCreation") and not s.get("copySelected")
                and json.loads(cached_copy).get("engine") == "本地创意规则"):
            cached_copy = None
        model_layout = s["kind"] == "poster" and (p.get("posterOutput") == "model" or direct_photo(p))
        refine_preview = (p.get("autoCreation") and not model_layout and n == 1 and not cached_copy
                          and not p.get("promptOptimizationAttempted") and model.route("text")["model"])
        if not p.get("promptBrief") or refine_preview:
            if "moment" in p:
                moments.read_photo(p)
            optimize(s, infer=not model_layout)
            p["promptOptimizationAttempted"] = True
            with db(True) as c:
                c.execute("UPDATE job SET spec=? WHERE id=?", (dump(s), id))
        if "moment" in p and not (cached_copy or s.get("replacement") or p["moment"].get("drafts")):
            moments.prepare_drafts(s, t)
        cp = (
            json.loads(cached_copy)
            if cached_copy
            else shared_copy(s) if p.get("autoCreation") and n == 1 else s.get("replacement")
            or (moments.first_copy(p) if "moment" in p else generate_copy(p, 0))
        )
        if cp.get("reviewFlag") and not cp.get("engine"):
            raise ValueError(cp.get("callError") or cp.get("revisionNote") or cp["reviewFlag"])
        ap = None
        if s["asset"]:
            with db() as c:
                a = owner(c, "asset", s["asset"], t)
            filename = "original.png" if s.get("assetMode") == "original" else json.loads(a["info"])["file"]
            ap = DATA / t / "assets" / s["asset"] / filename
        if n == 1 and s["kind"] in ("poster", "video") and not s.get("regionEdit") and not p.get("knowledgeVisual"):
            elevate_for_production(s, cp)
        if s["kind"] == "video" and not locked_background:
            if not (p.get("agentTask") and s.get("copySelected")) and (longer := long_form(p, cp)):
                cp["longForm"] = longer
            cp["storyboard"] = storyboard(p, cp, ap)
        if p.get("artTitleModel") and ap and p.get("visualSource") == "photograph":
            from .gallery_layout import measure_surface
            with Image.open(ap.with_name("original.png")) as photo:
                review = p.setdefault("sourceReview", {})
                review["surface"] = measure_surface(photo, review.get("surface"), s.get("identityRegion"), ap)
                if not p["posterRecipe"].get("typePosition"):
                    relation = review["surface"]["relation"].rstrip("。") + "。在与两个部件相邻的留白排标题，并读清收尾。"
                    p["posterRecipe"]["layout"] = relation
                    art = p.setdefault("posterArt", {})
                    art["concept"] = art["modelConcept"] = relation
        if s["kind"] == "poster" and p.get("posterArt") and p.get("output"):
            if n == 1 or ("moment" in p and not s.get("regionEdit") and not p.get("layoutOverride")):
                apply_poster_layout(p, cp)
            cp["fullPosterPrompt"] = full_poster_prompt(p, cp)
            if "moment" in p:
                p["moment"]["headline"] = cp["title"]
        known = (
            p["original"]
            + " "
            + p["facts"]
            + " "
            + json.dumps(p["profile"], ensure_ascii=False)
        )
        words = cp["title"] + " " + cp["body"] + " " + cp["cta"]
        if p.get("productNarration"):
            words += " " + " ".join(shot["narration"] for shot in cp["storyboard"])
        if s["kind"] == "video" and cp["storyboard"][1].get("evidence"):
            words += " " + cp["storyboard"][1]["line"]
            known += " " + p.get("markedDetail", {}).get("label", "")
        words += " " + " ".join(cp.get("longForm", {}).values())
        if RISK.search(words) or unconfirmed_number(words, known):
            raise ValueError("检测到未经确认的经营声明，请补充事实后重新创作。")
        if not cached_copy:
            with db(True) as c:
                c.execute("UPDATE job SET copy_checkpoint=?,spec=? WHERE id=?", (dump(cp), dump(s), id))
        if s["kind"] == "poster" and p.get("posterOutput") == "model":
            stage("正在用图像模型绘制整张海报和文字")
            reference = ap.with_name("original.png") if ap else None
            if source := s.get("ratioReference"):
                reference = DATA / t / "works" / source["work"] / str(source["version"]) / "poster.png"
                cp["fullPosterPrompt"] += "\n参考上一画幅的商品、主色、材质和光向，按本次目标尺寸重新取景排字。仅保留当前定稿各一次。"
            if source := s.get("posterCopySource"):
                reference = DATA / t / "works" / source["work"] / str(source["version"]) / "poster.png"
                cp["fullPosterPrompt"] += "\n以附上的原版海报为底稿，保留照片、标题、品牌和颜色，在原版读区补进本轮定稿。"
            edit = s.pop("regionEdit", None)
            if edit:
                reference = DATA / t / "works" / edit["work"] / str(edit["version"]) / "poster.png"
                cp["fullPosterPrompt"] += (f"\n只修改原海报归一化坐标 {edit['box']} 范围内的背景，"
                                           + edit["instruction"] + "。保持画幅和全部文字位置。")
            checks, visual = model_poster.deliver_primary(dest, p, cp, reference, edit, layout_reference=bool(s.get("ratioReference")),
                                                        product_reference=bool(ap and not s.get("posterCopySource")))
            with db(True) as c:
                c.execute("UPDATE job SET visual_review=? WHERE id=?", (dump(visual), id))
            if visual["status"] == "blocked":
                raise ValueError(visual["attempts"][-1]["issues"][0])
            cp["sourceLabel"] = creative_display.visual_label(s, cp, None)
            finish_version(j, s, cp, checks, dest)
            return
        if p.get("artTitleModel") and s.get("titleArtSourceVersion"):
            master = dest.parent / str(s["titleArtSourceVersion"]) / "title-draft" / "model-poster.png"
            target = dest / "title-draft" / "model-poster.png"
            if master.is_file() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(master, target)
        if s["kind"] != "copy":
            stage("正在生成独立艺术标题并校字" if p.get("artTitleModel") else
                  "正在生成视频画面" if s["kind"] == "video" else "正在准备海报画面")
        # "换一张" on a poster that has no real photo draws a new scene; the copy stays.
        new_scene = bool(s["kind"] == "poster" and not ap and p.get("visualSource") == "concept"
                         and p.get("layoutOverride") and s.get("variant", 0) > 0)
        scene = f"concept-{s['variant']}" if new_scene else "concept"
        if s.get("filmSourceVersion"):
            background, visual_engine = None, "复用已交付净画面"
        elif s.get("reuseCloudSet"):
            frames = Path(p.get("videoBackground") or "")
            if not frames.is_relative_to(DATA / t / "works") or not (frames / "001.jpg").is_file():
                raise ValueError("原动态背景文件不可用，请恢复原素材，或重新确认生成背景。")
            background, visual_engine = None, "复用已交付动态背景"
        elif s["kind"] == "video" and p.get("knowledgeVisual"):
            background, visual_engine = None, "手绘科普分镜"
        elif s["kind"] == "video" and p.get("videoMotion") == "cinematic":
            from . import cinematic_ad
            from .video_api import prepare_cinematic_hero, supports_i2v

            cinematic_info = (p.get("skillPlan") or {}).get("cinematicAd") or cinematic_ad.select_preset(p)
            shot_count = len(cp.get("storyboard") or ()) or {9: 3, 15: 3, 30: 5, 45: 7}.get((p.get("output") or {}).get("duration", 15), 3)
            filmed_shots = {item["shot"] for item in (p.get("shotClips") or []) if isinstance(item, dict) and item.get("shot")}
            needs_i2v_hero = any(i not in filmed_shots for i in range(1, max(2, shot_count)))
            video_cfg = model.route("video")
            if ap and needs_i2v_hero and supports_i2v(video_cfg):
                p["videoHeroFrames"] = str(prepare_cinematic_hero(dest, p, cp, ap, cfg=video_cfg))
                background, visual_engine = None, f"{p.get('videoModel') or video_cfg['model']} · 广告大片"
            else:
                p.pop("videoHeroFrames", None)
                background, visual_engine = None, (
                    f"实拍分镜 · 商业大片光学运镜（{cinematic_info['label']}）"
                    if p.get("shotClips")
                    else f"商业大片光学运镜（{cinematic_info['label']}）"
                )
        elif s["kind"] == "video" and (p.get("videoMotion") == "local" or p.get("shotClips") and p.get("videoMotion") != "economy"):
            background, visual_engine = None, "实拍分镜剪辑" if p.get("shotClips") else "本地商品运镜"
        elif s["kind"] == "video" and p.get("videoMotion") == "economy":
            from .video_api import economy_config, prepare_background
            cfg = economy_config()
            p["videoBackground"] = str(prepare_background(dest, p, cp, cfg=cfg))
            background, visual_engine = None, cfg["model"]
        elif s["kind"] == "poster" and ap and (p.get("keepScene") or (
                p.get("posterOutput") == "layered" and ap.name != "subject.png")):
            background, visual_engine = None, "商品原图排版"
        elif s["kind"] == "poster" and p.get("posterRecipe") and p.get("posterOutput") in ("layered", "art-title"):
            background, visual_engine = None, "商品原图排版" if ap else "本地排版"
        elif (n == 1 or s.get("regenerateModelPoster")) and p.get("modelPoster"):
            background, visual_engine = None, "商品分层排版"
        elif s.get("regionEdit"):
            background, visual_engine = None, "海报局部修图"
        elif p.get("autoCreation") and s["kind"] != "copy" and p.get("bundleSkill") not in ("brand", "ecommerce_listing", "detail_page") and p.get("bundleRole") not in ("white","overlay","box","bag","card"):
            background, visual_engine = None, "本地商品素材排版"
            if s["kind"] == "video" and model.route("video")["model"]:
                from .video_api import prepare_background
                p["videoBackground"] = str(prepare_background(dest, p, cp))
                visual_engine = p.get("videoModel") or model.route("video")["model"]
            else:
                background, visual_engine = make_scene(dest, p, ap, s["kind"], n == 1 or new_scene, strict=True, name=scene)
        elif p.get("bundleRole") or p.get("autoCreation"):
            background, visual_engine = None, "本地商品素材排版"
        else:
            background, visual_engine = make_scene(dest, p, ap, s["kind"], n == 1 or new_scene, name=scene)
        cp["visualEngine"] = visual_engine
        custom_font = None
        if p.get("brandType"):
            with db() as c:
                record = owner(c, "brand_font", p["brandType"]["id"], t)
            custom_font = DATA / t / "fonts" / record["id"]
        output = p.get("output") or output_spec(s["kind"], s["ratio"])
        visual = None
        if s["kind"] == "copy":
            layout = render(
                dest,
                p,
                cp,
                s["kind"],
                ap,
                s["ratio"],
                s["variant"],
                background,
                custom_font,
            )
        else:
            original = ap.with_name("original.png") if ap else None
            if p.get("bundleRole") == "overlay":
                original = None
            previous = json.loads(j["visual_review"] or "{}")
            visual = {"status": "checking", "attempts": previous.get("attempts", [])}
            for repair in (False, True):
                chosen = ap
                repair_plan = None
                if repair:
                    last_issues = visual["attempts"][-1]["issues"] if visual["attempts"] else []
                    last_review = visual.get("content")
                    repair_plan = classify_repair(
                        last_issues,
                        last_review,
                        has_generated_bg=bool(background and not s.get("regionEdit")),
                    )
                    visual["repairStrategy"] = repair_plan["strategy"]
                    if ap and p.get("bundleRole") != "overlay":
                        intact_mask = (
                            ap.name == "subject.png"
                            and not repair_plan["fallbackOriginal"]
                            and not any("抠图" in issue or "蒙版" in issue for issue in last_issues)
                        )
                        chosen = ap if intact_mask else original
                        design = p.get("design", {})
                        if (p.get("moment") and not p.get("layoutOverride")
                                and (not intact_mask or design.get("photoLayout") not in ("columns", "reply"))
                                and design.get("photoLayout") in ("columns", "reply", "object", "time", "clock-object")):
                            design["photoLayout"] = "bleed"
                            design["readingOrder"]["layoutReason"] = "首稿复检后使用满版摄影，给标题与实拍各留独立区域。"
                    if repair_plan["redrawBackground"] and s["kind"] == "poster":
                        stage(repair_plan["stage"])
                        if repair_plan.get("hint"):
                            vc = p.setdefault("promptBrief", {}).setdefault("visualConstraints", [])
                            if repair_plan["hint"] not in vc:
                                vc.append("修复上版画面问题：" + repair_plan["hint"])
                        try:
                            background, visual_engine = make_scene(
                                dest, p, chosen, s["kind"], True,
                                strict=bool(p.get("autoCreation")), name=f"{scene}-repair",
                            )
                            cp["visualEngine"] = visual_engine
                        except Exception:
                            pass
                visual.pop("content", None)
                try:
                    layout = None
                    if local_edit := s.get("regionEdit"):
                        source = DATA / t / "works" / local_edit["work"] / str(local_edit["version"])
                        layout = region_edit.original_layout(source, dest, cp)
                    if layout is None:
                        stage((repair_plan or {}).get("stage", "正在调整排版") if repair else
                              "正在合成逐镜口播、字幕与配乐" if p.get("productNarration") else "正在排版并导出成品")
                        film_context = {}
                        if locked_background:
                            film_context["backgroundArchive"] = str(dest.parent / str(locked_background) / "edit.zip")
                        if s.get("filmSourceVersion"):
                            source = dest.parent / str(s["filmSourceVersion"])
                            film_context["sourceEdit"] = str(source / "edit.zip")
                        if take := s.get("endingTake"):
                            film_context.update(previewFolder=str(DATA / t / "ending-previews" / take["task"] / take["batch"]),
                                                takeKey=take["key"])
                        layout = render(
                            dest,
                            {**p, "_filmRevision": film_context} if film_context else p,
                            cp,
                            s["kind"],
                            chosen,
                            s["ratio"],
                            s["variant"],
                            background,
                            custom_font,
                            repair=repair and not locked_background,
                            **({"clip_root": DATA / t / "film-clips"} if p.get("shotClips") else {}),
                        )
                    if s["kind"] == "poster":
                        region_edit.apply(dest,DATA / t / "works",layout,s,id)
                    try:
                        issues = inspect_export(
                            dest,
                            layout,
                            original,
                            chosen,
                            s.get("identityRegion"),
                            cp,
                            output,
                        )
                    except (OSError, ValueError, subprocess.SubprocessError) as exc:
                        issues = ["导出文件读取失败：" + str(exc)[:100]]
                    if s["kind"] == "poster" and (dest / "poster.png").is_file():
                        ocr_res = ocr_readback.verify_poster_pixels(dest / "poster.png", s, cp)
                        visual["ocrReadback"] = ocr_res
                        if ocr_res.get("status") == "mismatch":
                            issues.append(ocr_res["reason"])
                    try:
                        stage("正在审核成品画面")
                        review = (
                            None if p.get("bundleRole") and not p.get("autoCreation")
                            else content_review(dest, original, s, cp, layout)
                        )
                    except (
                        OSError,
                        ValueError,
                        KeyError,
                        IndexError,
                        TypeError,
                        subprocess.SubprocessError,
                    ) as exc:
                        # A damaged first export can also prevent preparing the model input.
                        review = (
                            None
                            if issues and not repair
                            else {
                                "status": "unavailable",
                                "reason": model.vision_failure_message(exc),
                            }
                        )
                    if review:
                        visual["content"] = review
                        if review["status"] != "pass":
                            issues.append(review["reason"])
                except LayoutOverflow as exc:
                    issues = [str(exc)]
                terminal = visual.get("content", {}).get("status") in (
                    "source",
                    "unavailable",
                )
                visual["attempts"].append(
                    {
                        "repair": repair,
                        "issues": issues,
                        "content": visual.get("content"),
                    }
                )
                visual["status"] = (
                    ("blocked" if repair or terminal else "repairing")
                    if issues
                    else ("repaired" if repair else "passed")
                )
                with db(True) as c:
                    c.execute(
                        "UPDATE job SET visual_review=? WHERE id=?", (dump(visual), id)
                    )
                if not issues:
                    break
                if locked_background:
                    raise ValueError("背景对照未通过检查：" + "；".join(issues))
                if terminal:
                    raise ValueError(visual["content"]["reason"])
                if repair:
                    raise ValueError(
                        "成品复检未通过："
                        + "；".join(i.rstrip("。") for i in issues[:3])
                        + "。请更换近景原图或调整文案后重新创作。"
                    )
        files = ["poster.png", "copy.txt"] + (
            ["video.mp4"] if s["kind"] == "video" else []
        )
        if any(not (dest / f).is_file() or (
            not (dest / f).stat().st_size and not (f == "copy.txt" and p.get("bundleRole") == "listing_main")
        ) for f in files):
            raise ValueError("文件生成失败，请重试。")
        dims = (output["width"], output["height"])
        with Image.open(dest / "poster.png") as img:
            if img.size != dims:
                raise ValueError("输出规格异常，请重新制作。")
            if s["kind"] == "poster" and any(
                abs(v - output["dpi"]) > 1 for v in img.info.get("dpi", (0, 0))
            ):
                raise ValueError("PNG 印刷精度与已确认设置不一致。")
            img.verify()
        checks = [
            {
                "label": "事实检查",
                "detail": cp.get("review", "已核对数字声明与绝对化承诺。"),
            },
            {
                "label": "文案与画面",
                "detail": "共同围绕「"
                + p["angle"]
                + "」。"
                + (
                    "使用商家上传的照片。"
                    if ap
                    else (
                        "内置场景图已标注为创意示意。"
                        if background
                        else "采用文字构图。"
                    )
                ),
            },
            {
                "label": "导出检查",
                "detail": "已校验 PNG 文件及 "
                + " × ".join(map(str, dims))
                + " 像素画幅及文案文件。",
            },
        ]
        if s["kind"] == "poster":
            # Map only text that appears in the delivered raster to a replaceable copy field.
            positions=[]
            for bounds, _, _, rendered in layout["frames"][0]["text"]:
                field=next((k for k in ("title","body","cta") if cp.get(k) and rendered.strip()==cp[k].strip()),None)
                if field:
                    positions.append(dict(field=field,box=[max(0,min(1,round(v/dims[i%2],5))) for i,v in enumerate(bounds)]))
            cp["editRegions"]=positions
            region_edit.save_layout(dest,layout)
            cp["protectedAreas"] = region_edit.protected(layout["frames"][0])
            if edit := s.pop("regionEdit",None):
                p.setdefault("backgroundPatches",[]).append(dict(work=work,version=n,job=id,box=edit["box"]))
        if p.get("merchantOffer"):
            from .merchant_offer import campaign_poster, check_delivery
            stage("正在核对活动海报、口播、字幕和发布配文" if s["kind"] == "video" else "正在核对发布配文的活动信息")
            offer = p["merchantOffer"]
            if s["kind"] == "video":
                campaign_poster(dest, ap.with_name("original.png"), offer)
            cp["merchantOfferProof"] = check_delivery(dest, p, s["kind"])
            checks.append({"label":"活动价核对", "detail":f"{offer['weekday']} {offer['amount']} 元 · " +
                           ("活动海报、发布配文、成片口播和两种字幕已分别读回。" if s["kind"] == "video" else "发布配文已读回。")})
        if renderer := layout.get("videoRenderer"):
            checks.append({"label": "短片渲染引擎", "detail": renderer})
        if visual:
            coverage = "已检查导出 PNG" + (
                f"及 MP4 全部 {24 * output.get('duration',9)} 帧，抽查各镜头首、中、尾帧"
                if s["kind"] == "video"
                else ""
            )
            checks.append(
                {
                    "label": "成品视觉审核",
                    "detail": coverage + "的画面、文字边界、字号与对比度。",
                }
            )
            if ap:
                checks.append(
                    {
                        "label": "商品原图比对",
                        "detail": "按成品中的商品位置逐区比对原图。"
                        + (
                            "已单独比对商家框选的标识。"
                            if s.get("identityRegion")
                            else ""
                        ),
                    }
                )
            if review := visual.get("content"):
                checks.append(
                    {
                        "label": "画面语义复核",
                        "detail": review["model"] + " · " + review["reason"],
                    }
                )
            if visual["status"] == "repaired":
                checks.append(
                    {
                        "label": "自动修复",
                        "detail": "；".join(visual["attempts"][-2]["issues"])
                        + "。已重制摄影构图和文字层"
                        + ("，商品像素来自实拍原图" if ap else "")
                        + "，复检通过。",
                    }
                )
        if art := p.get("posterArt"):
            checks.append(
                {
                    "label": "海报美术指导",
                    "detail": art["mechanism"] + " · " + art["concept"],
                }
            )
        if method := p.get("skillPlan", {}).get("commercialVisuals"):
            checks.append({"label": "商业视觉制作方法", "detail": method["label"] + " · " + method["visual"]})
        if craft := p.get("skillPlan", {}).get("visualCraft"):
            checks.append({
                "label": "视觉质感优化方法",
                "detail": f"{craft['pillarLabel']} · {craft['name']} · {craft['visual']}",
            })
        if reference := p.get("learnedMethod"):
            checks.append(
                {
                    "label": "引用的案例方法",
                    "detail": reference["case"] + " · " + reference["lesson"],
                }
            )
        if reference := p.get("retrievedMethod"):
            checks.append(
                {
                    "label": "跨案例检索",
                    "detail": reference["kind"]
                    + " · "
                    + reference["title"]
                    + " · 命中「"
                    + "、".join(reference["matched"])
                    + "」 · "
                    + reference["lesson"],
                }
            )
        if flag := cp.get("reviewFlag"):
            checks.append(
                {"label": "待抽查", "detail": (cp["attemptedModel"] + " · " if cp.get("attemptedModel") else "") + flag + "，已采用本地规则成稿。"}
            )
        if writing := cp.get("writingSkill"):
            checks.append(
                {
                    "label": "文案核对",
                    "detail": writing["mode"],
                }
            )
        if s["kind"] in ("poster", "video"):
            style = p.get("design") or choose_style(p)
            font_info = "、".join(layout["fonts"])
            checks.append(
                {
                    "label": "版式与用字",
                    "detail": (
                        "摄影主视觉（自动修复）"
                        if visual["status"] == "repaired"
                        else style["name"]
                    )
                    + " · 实际用字："
                    + font_info
                    + (
                        "。品牌字体未覆盖的字符已逐字搭配。"
                        if layout["fallback"]
                        else "。"
                    ),
                }
            )
        if s["kind"] == "video":
            if layout.get("narration"):
                narration = layout["narration"]
                cp["narration"] = narration
                style = {"warm": "温暖亲切", "bright": "轻快明亮", "mixed": "分镜调节"}.get(narration.get("style"))
                voice = f'{narration["provider"]} · {narration["speaker"]}'
                if style and narration.get("styleApplied"):
                    voice += f" · {style}"
                checks.append({"label": "逐镜口播", "detail": f'{voice} · {len(narration["cues"])} 段同步字幕。'})
            checks.append(
                {
                    "label": "短片检查",
                    "detail": f"已核实 {dims[0]} × {dims[1]}、{output.get('duration',9)} 秒、24 fps 画面和声音轨道。",
                }
            )
        if report := cp.get("titleArtReview"):
            checks.append(dict(label="独立标题层", detail=report["reason"]))
        cp.pop("modelPosterEngine", None)
        cp.pop("modelPosterReview", None)
        if (n == 1 or s.get("regenerateModelPoster")) and s["kind"] == "poster" and (selection := p.get("modelPoster")):
            stage("正在制作模型整张创意稿")
            cp["modelPosterReview"] = model_poster.deliver(dest, selection, p, cp, ap.with_name("original.png") if ap else None)
            cp["modelPosterEngine"] = selection["model"]
            checks.append(dict(label="模型创意稿读字", detail=cp["modelPosterReview"]["reason"]))
            if appearance := cp["modelPosterReview"].get("appearance"):
                checks.append(dict(label="模型创意稿画面对照", detail=appearance["reason"]))
        s.pop("filmEvidence", None)
        if s["kind"] == "video" and cp.get("narration"):
            # Optional reporting evidence cannot turn a reviewed delivery into a failed job.
            try:
                s["filmEvidence"] = film_evidence.fingerprint(dest / "edit.zip")
            except Exception:
                app.logger.warning("No comparable ending for job %s", id, exc_info=True)
        cp["sourceLabel"] = creative_display.visual_label(s, cp, background)
        finish_version(j, s, cp, checks, dest)
    except Exception as e:
        app.logger.exception("Generation failed for %s", id)
        msg = str(e) if isinstance(e, ValueError) else "制作中断，已保留需求。请重试。"
        with db(True) as c:
            if c.execute("UPDATE job SET state='failed',error=?,stage=NULL WHERE id=? AND state='running' AND worker_pid=?",
                         (msg, id, os.getpid())).rowcount:
                wallet.finish(c,t,id,False)


def finish_version(j, s, cp, checks, dest):
    id, t, work, n = j["id"], j["tenant"], j["work"], j["version"]
    p = s["plan"]
    with db(True) as c:
        if not c.execute("SELECT 1 FROM job WHERE id=? AND state='running' AND worker_pid=?", (id, os.getpid())).fetchone():
            return
        object_storage.enqueue(c,dest,["poster.png","title-layer.png","model-poster.png","offer-poster.png","copy.txt","poster.svg","video.mp4","edit.zip","open-design.zip","captions.srt"])
        if n == 1:
            c.execute(
                "INSERT INTO work VALUES(?,?,?,?,?)", (work, t, s["kind"], 1, now())
            )
            if topic := p.get("topic"):
                c.execute(
                    "UPDATE topic_record SET first_work=? WHERE tenant=? AND id=? AND first_work IS NULL",
                    (work, t, topic["id"]),
                )
            elif "-W" in s.get("source", ""):
                # Also accept a signed preview issued before topic IDs were introduced.
                c.execute(
                    """UPDATE topic_record SET first_work=? WHERE tenant=? AND first_work IS NULL
                       AND json_extract(item,'$.id')=? AND json_extract(item,'$.brief')=?""",
                    (work, t, s["source"], p["original"]),
                )
        c.execute(
            "INSERT INTO version VALUES(?,?,?,?,?,?)",
            (work, n, dump(s), dump(cp), dump(checks), now()),
        )
        c.execute("UPDATE work SET current=? WHERE id=?", (n, work))
        if n == 1 and s["kind"] != "copy":
            growth.milestone(c,t,"generate",id)
        wallet.settle_production(c, t, id, j["cost"], LABEL[s["kind"]] + " · " + cp["title"])
        c.execute(
            "UPDATE job SET state='complete',error=NULL,stage=NULL,copy_checkpoint=NULL WHERE id=?",
            (id,),
        )


@app.get("/api/jobs/<id>")
def job_status(id):
    with db() as c:
        r = owner(c, "job", id, reqtenant())
    return jsonify({k: r[k] for k in ("id", "state", "work", "error", "version", "stage", "cost")})


@app.post("/api/jobs/<id>/retry")
def retry(id):
    t = reqtenant()
    with db(True) as c:
        j = owner(c, "job", id, t)
        if work_history.hidden(c, j["work"]):
            abort(404)
        if j["state"] == "failed":
            if c.execute(
                "SELECT 1 FROM version WHERE work=? AND n=?", (j["work"], j["version"])
            ).fetchone():
                raise ValueError("此版本已完成。")
            if c.execute(
                "SELECT 1 FROM job WHERE work=? AND id!=? AND state IN ('queued','running')",
                (j["work"], id),
            ).fetchone():
                raise ValueError("另一版本正在生成，请稍后再试。")
            enough(c, t, j["cost"])
            wallet.reserve_production(c,t,id,j["cost"])
            spec = json.loads(j["spec"])
            if rid := spec["plan"].get("creationRun"):
                group = owner(c,"creative_run",rid,t)
                summary = json.loads(group["plan"])
                summary.pop("copyError",None)
                c.execute("UPDATE creative_run SET plan=? WHERE id=?",(dump(summary),rid))
            c.execute("UPDATE job SET state='queued',error=NULL,stage=NULL WHERE id=?", (id,))
    pool.submit(produce, id)
    return jsonify(id=id)


@app.get("/api/works/<id>")
def get_work(id):
    t = reqtenant()
    with db() as c:
        return jsonify(pack(c, owner(c, "work", id, t), True))


@app.post("/api/works/<id>/restore/<int:n>")
def restore(id, n):
    t = reqtenant()
    with db(True) as c:
        owner(c, "work", id, t)
        if not c.execute(
            "SELECT 1 FROM version WHERE work=? AND n=?", (id, n)
        ).fetchone():
            abort(404)
        c.execute("UPDATE work SET current=? WHERE id=?", (n, id))
    return jsonify(ok=True)


@app.get("/api/works/<id>/v/<int:n>/<mode>")
def output(id, n, mode):
    t = reqtenant()
    with db() as c:
        w = owner(c, "work", id, t)
        r = c.execute(
            "SELECT copy FROM version WHERE work=? AND n=?", (id, n)
        ).fetchone()
        if not r:
            abort(404)
    file = {
        "poster": "poster.png",
        "model-poster": "model-poster.png",
        "title-layer": "title-layer.png",
        "offer-poster": "offer-poster.png",
        "post": "copy.txt",
        "design-source": "poster.svg",
        "edit-source": "edit.zip",
        "open-design-source": "open-design.zip",
        "subtitles": "captions.srt",
        "video": "video.mp4",
        "download": {"copy": "copy.txt", "poster": "poster.png", "video": "video.mp4"}[
            w["kind"]
        ],
    }.get(mode)
    path = DATA / t / "works" / id / str(n) / str(file)
    stored_copy = json.loads(r["copy"])
    if not file or (mode == "title-layer" and not stored_copy.get("titleArtReview")):
        abort(404)
    if mode == "edit-source":
        path = downloadable_edit(path)
    suffix = "-OpenDesign.zip" if mode == "open-design-source" else path.suffix
    filename = "搭两把手-" + stored_copy["title"] + ("-透明标题" if mode == "title-layer" else "") + suffix
    signed = None
    if mode in ("download","title-layer","design-source","edit-source","open-design-source","subtitles") and request.headers.get("X-Trupic-Native") != "1":
        with db() as c:
            signed = object_storage.download_url(c,path,filename)
    if not signed and not path.exists():
        abort(404)
    if mode == "download":
        with db(True) as c:
            c.execute(
                "INSERT INTO downloads VALUES(?,?,1) ON CONFLICT(work,n) DO UPDATE SET count=count+1",
                (id, n),
            )
    if signed:
        from flask import redirect
        response = redirect(signed)
        response.headers["Cache-Control"] = "private, no-store"
        return response
    return send_file(
        path,
        as_attachment=mode in ("download", "title-layer", "design-source", "edit-source", "open-design-source", "subtitles"),
        download_name=filename,
        conditional=True,
    )


@app.route("/api/admin/pricing", methods=["GET", "POST"])
def admin_pricing():
    require_admin()
    actor = reqtenant()
    with db(request.method == "POST") as c:
        if request.method == "POST":
            pricing.update(c, actor, body())
        return jsonify(pricing.current(c))


@app.get("/api/admin")
def admin_state():
    group = require_admin()
    if group in ("finance", "support"):
        return jsonify(allowedTabs=staff.TABS[group], role=group)
    cfg = model.settings()
    with db() as c:
        works = []
        for row in c.execute(
            """SELECT w.id,w.kind,v.n,v.copy,v.quality,r.rating,r.tags,r.metrics,
                      e.views,e.clicks,e.inquiries,e.visits,v.created,
                      (SELECT MAX(n)-1 FROM version WHERE work=w.id) AS revisions,
                      json_extract(v.copy,'$.reviewFlag') AS flag,
                      EXISTS(SELECT 1 FROM review WHERE work=w.id AND rating='不合格') AS had_issue
               FROM work w JOIN version v ON v.work=w.id AND v.n=w.current
               LEFT JOIN review r ON r.work=w.id AND r.n=v.n
               LEFT JOIN effect e ON e.work=w.id AND e.n=v.n
               ORDER BY (r.rating IS NULL) DESC, had_issue DESC, (flag IS NOT NULL) DESC,
                        revisions DESC,v.created DESC LIMIT 150"""
        ):
            val = dict(row)
            val["copy"] = creative_display.work_copy(json.loads(val["copy"]))
            val["quality"] = creative_display.quality_checks(json.loads(val["quality"]))
            val["reviewReasons"] = [
                reason
                for reason in (
                    "曾评为不合格" if val["had_issue"] else "",
                    val["flag"],
                    f"已修改 {val['revisions']} 次" if val["revisions"] >= 2 else "",
                )
                if reason
            ]
            works.append(val)
        skills = skill_library_catalog(c, public=True)
        method_labels = {item["id"]: item["name"] for item in skills}
        dashboard = dict(
            metrics=dict(c.execute("""SELECT
                (SELECT COUNT(*) FROM merchant WHERE date(bound_at)=date('now')) registrations,
                (SELECT COUNT(DISTINCT tenant) FROM job WHERE date(created)=date('now')) active,
                (SELECT COUNT(DISTINCT tenant) FROM purchase WHERE state='paid') payers,
                (SELECT COALESCE(SUM(cents),0) FROM purchase WHERE state='paid') revenueCents,
                (SELECT COUNT(*) FROM job WHERE state='complete') delivered,
                (SELECT COUNT(*) FROM job WHERE state IN ('complete','failed')) finished,
                (SELECT COUNT(*) FROM merchant WHERE date(bound_at)=date('now','-7 days')) cohort,
                (SELECT COUNT(*) FROM merchant m WHERE date(bound_at)=date('now','-7 days') AND EXISTS
                    (SELECT 1 FROM job j WHERE j.tenant=m.id AND date(j.created)=date('now'))) retained""").fetchone()),
            costSummary=dict(c.execute("""SELECT (SELECT SUM(amount) FROM model_bill_ledger WHERE currency='CNY') billed,
                (SELECT COUNT(*) FROM job_bill) reconciled,(SELECT COUNT(*) FROM cos_object WHERE error IS NOT NULL) storageErrors""").fetchone()),
            assistantMetrics={
                **personal_agent.metrics(c),
                "capabilities": personal_agent.planner.capability_registry(c),
            },
            adminAuth={"environmentManaged": bool(os.getenv("TRUPIC_ADMIN_KEY")), "customPassword": admin_credential(c)[1]},
            modelPlatforms={**providers.overview(c), "defaults": {kind:{k:v for k,v in model.default_connection(kind).items() if k in ("url","model")} for kind in providers.KINDS}, "effective": {kind:{k:v for k,v in model.route(kind).items() if k in ("provider","url","model","protocol")} for kind in providers.KINDS}},
            modelCosts=costs.overview(c),
            modelUsage=[
                dict(r)
                for r in c.execute(
                    """SELECT platform,model,kind,COUNT(*) calls,SUM(ok) succeeded,ROUND(AVG(ms)) meanMs,
                    SUM(input_tokens) inputTokens,SUM(output_tokens) outputTokens,
                    COUNT(input_tokens) inputReports,COUNT(output_tokens) outputReports FROM model_call
                    WHERE day=? GROUP BY platform,model,kind ORDER BY calls DESC""",
                    (now()[:10],),
                )
            ],
            modelFailures=[
                dict(r)
                for r in c.execute(
                    """SELECT platform,model,kind,error,COUNT(*) calls FROM model_call
                    WHERE day=? AND ok=0 GROUP BY platform,model,kind,error ORDER BY calls DESC""",
                    (now()[:10],),
                )
            ],
            visualReviews=[
                {**dict(row), "report": json.loads(row["report"])}
                for row in c.execute("""SELECT j.id,j.work,j.version,j.state,j.created,j.error,j.visual_review report,
                    json_extract(j.spec,'$.kind') kind,json_extract(j.spec,'$.plan.original') brief
                    FROM job j WHERE j.visual_review IS NOT NULL
                    ORDER BY (json_extract(j.visual_review,'$.status')='blocked') DESC,j.created DESC,j.rowid DESC LIMIT 100""")
            ],
            effects=[
                dict(row)
                for row in c.execute(
                    """SELECT json_extract(v.spec,'$.plan.ruleId') strategyId,json_extract(v.spec,'$.plan.rule') strategy, COUNT(CASE WHEN e.views>0 AND e.clicks IS NOT NULL THEN 1 END) ctrSamples, ROUND(100.0*SUM(CASE WHEN e.views>0 THEN e.clicks END)/NULLIF(SUM(CASE WHEN e.views>0 AND e.clicks IS NOT NULL THEN e.views END),0),2) ctr,COUNT(*) reports,SUM(e.views) views,SUM(e.clicks) clicks,SUM(e.inquiries) inquiries,SUM(e.visits) visits FROM effect e JOIN version v ON v.work=e.work AND v.n=e.n GROUP BY strategyId,strategy"""
                )
            ],
            eventFeeds=[dict(x) for x in c.execute("SELECT id,name,url,city,category,keywords,enabled,checked,error FROM event_feed ORDER BY rowid")],
            events=[
                dict(x)
                for x in c.execute("SELECT e.* FROM event e LEFT JOIN event_feed f ON f.id=e.feed_id WHERE e.feed_id IS NULL OR f.enabled=1 ORDER BY (ends >= date('now')) DESC, CASE WHEN ends >= date('now') THEN starts END, starts DESC LIMIT 100")
            ],
            settings={
                "callsToday": {
                    r["kind"]: r["calls"]
                    for r in c.execute(
                        "SELECT kind,calls FROM provider_usage WHERE day=?",
                        (now()[:10],),
                    )
                },
                **{
                    k: cfg[k]
                    for k in (
                        "url",
                        "model",
                        "feed",
                        "license",
                        "board",
                        "pinRights",
                        "imageUrl",
                        "imageModel",
                        "visionModel",
                    )
                },
                "hasPinToken": bool(cfg["pinToken"]),
                "hasPinFeed": bool(cfg["license"] and pinterest_source(cfg["feed"])),
                "hasImageKey": bool(cfg["imageKey"]),
                "hasKey": bool(cfg["key"]),
                "engine": model.engine_name() or "未启用文字模型",
            },
            skills=skills,
            viewer=session.get("tenant"),
            works=works,
            cases=[
                dict(i)
                for i in c.execute(
                    "SELECT * FROM cases ORDER BY created DESC,rowid DESC"
                )
            ],
            rules=[
                {**dict(i), "tests": json.loads(i["tests"])}
                for i in c.execute(
                    "SELECT * FROM rules ORDER BY created DESC,rowid DESC"
                )
            ],
            audit=[
                creative_display.audit_entry(dict(i), method_labels)
                for i in c.execute(
                    "SELECT a.action,a.target,a.created,a.actor,m.login FROM audit a LEFT JOIN merchant m ON m.id=a.actor ORDER BY a.id DESC LIMIT 80"
                )
            ],
            jobs=[
                dict(i)
                for i in c.execute(
                    "SELECT state,COUNT(*) AS total FROM job GROUP BY state"
                )
            ],
            feedConfigured=importable_feed(cfg),
        )

        if group != "superuser":
            keys = ("works","visualReviews","cases","events","eventFeeds","jobs","effects")
            return jsonify(**{k:dashboard[k] for k in keys},allowedTabs=staff.TABS[group],role=group)
        return jsonify(dashboard)


@app.get("/api/admin/preview/<id>/<int:n>/<kind>")
def admin_preview(id, n, kind):
    require_admin()
    with db() as c:
        w = c.execute("SELECT * FROM work WHERE id=?", (id,)).fetchone()
        if (
            not w
            or not c.execute(
                "SELECT 1 FROM version WHERE work=? AND n=?", (id, n)
            ).fetchone()
        ):
            abort(404)
    file = {"poster": "poster.png", "video": "video.mp4"}.get(kind)
    path = DATA / w["tenant"] / "works" / id / str(n) / str(file)
    if not file or not path.is_file():
        abort(404)
    return send_file(path)


@app.post("/api/admin/<action>")
def admin_action(action):
    require_admin()
    v = body()
    t = reqtenant()
    target = string(v.get("id"), 90)
    if action == "password":
        if os.getenv("TRUPIC_ADMIN_KEY"):
            raise ValueError("管理密码由启动环境 TRUPIC_ADMIN_KEY 指定，请在启动配置中修改并重启服务。")
        password = v.get("newPassword")
        if not isinstance(password, str) or not 8 <= len(password) <= 160 or password != password.strip():
            raise ValueError("新密码需要 8–160 位，首尾不能包含空格。")
        if password != v.get("confirmPassword"):
            raise ValueError("两次输入的新密码不一致。")
        with db(True) as c:
            if not is_admin(c):
                abort(403, description="请重新登录管理员。")
            credential, hashed = admin_credential(c)
            if not admin_matches(string(v.get("currentPassword"), 160), credential, hashed):
                abort(403, description="当前管理密码不正确。")
            encoded = generate_password_hash(password)
            c.execute("INSERT INTO admin_auth VALUES(1,?) ON CONFLICT(id) DO UPDATE SET password_hash=excluded.password_hash", (encoded,))
            audit(c, t, "修改管理密码", "")
            session["admin"] = admin_token(encoded)
        return jsonify(ok=True)
    if action == "bailian-billing":
        with db(True) as c:
            provider_billing.save_bailian_connection(c, v, t)
        threading.Thread(target=provider_billing.sync_provider, args=("bailian",), daemon=True).start()
        return jsonify(ok=True)
    if action == "provider-bill":
        with db(True) as c:
            costs.reconcile(c, t, v)
        return jsonify(ok=True)
    if action == "skill-import":
        with db(True) as c:
            import_package(c, t, v)
        return jsonify(ok=True)
    if action == "skill-version":
        with db(True) as c:
            manage_version(c, t, v)
        return jsonify(ok=True)
    if action == "event-sync":
        return jsonify(count=event_sources.refresh_source(target, t))
    if action == "event-feed":
        with db(True) as c:
            return jsonify(id=event_sources.add_source(c, t, v))
    if action == "event-toggle":
        if type(v.get("enabled")) is not bool:
            raise ValueError("请选择启用状态。")
        with db(True) as c:
            if not c.execute("""UPDATE event_feed SET enabled=?,lease='',due='',checked=NULL WHERE id=?""",
                             (v["enabled"], target)).rowcount:
                abort(404)
            audit(c, t, "启用事件来源" if v["enabled"] else "暂停事件来源", target)
        return jsonify(ok=True)
    if action == "discover":
        return jsonify(count=discover_feed())
    if action == "pinterest-preview":
        return jsonify(items=pinterest_preview(v.get("source")))
    if action in ("model-platform", "model-routes"):
        with db(True) as c:
            if action == "model-routes":
                providers.select(c, t, v)
            else:
                activate = v.get("activate") is True and v.get("capability") in providers.KINDS
                before = providers.route_snapshot(c) if activate else None
                providers.save(c, t, v)
                if activate:
                    providers.select(c, t, {v["capability"]: v["id"],
                                            "expectedVersion": v.get("expectedVersion")}, before=before)
        return jsonify(ok=True)
    if action == "test-vision":
        import secrets

        cfg = model.route("vision")
        if not (cfg["model"] and cfg["url"]):
            raise ValueError("请先保存并选择视觉审核模型。")
        color = secrets.choice(["red", "blue", "green", "yellow"])
        content = image_message(
            'Which color fills the image? Respond only with JSON {"color":"red|blue|green|yellow"}.',
            Image.new("RGB", (224, 224), color),
        )
        try:
            result = model.chat_request(
                cfg, cfg["model"], [{"role": "user", "content": content}], 150, "vision"
            )
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            raise ValueError("视觉连接失败，请核对接口、密钥和模型的图片输入能力。")
        if result.get("color") != color:
            raise ValueError("模型已响应，但未正确识别测试图片。")
        return jsonify(ok=True, model=cfg["model"])
    if action == "reference-settings":
        # This screen cannot update model endpoints, credentials or routes.
        cfg = model.settings()
        for field in ("feed", "license", "board", "pinRights"):
            if field in v:
                cfg[field] = string(v.get(field), 1200)
        if v.get("clearPinToken") is True:
            if "TRUPIC_PINTEREST_TOKEN" in os.environ:
                raise ValueError("请从启动环境移除 Pinterest 令牌后重启服务。")
            cfg["pinToken"] = ""
        elif v.get("pinToken"):
            cfg["pinToken"] = string(v.get("pinToken"), 1200)
        if cfg["feed"] and not (cfg["feed"].startswith("https://") and cfg["license"]):
            raise ValueError("请填写 HTTPS 来源和授权条件。")
        validate_pinterest_settings(cfg)
        model.save_settings(cfg)
        with db(True) as c:
            audit(c,t,"更新参考素材来源","案例订阅与授权画板")
        return jsonify(ok=True)
    if action == "settings":
        cfg = model.settings()
        old_urls = cfg["url"], cfg["imageUrl"]
        for field in (
            "url",
            "model",
            "feed",
            "license",
            "board",
            "pinRights",
            "imageUrl",
            "imageModel",
        ):
            cfg[field] = string(v.get(field), 1200)
        if "visionModel" in v:
            cfg["visionModel"] = string(v.get("visionModel"), 180)
        if cfg.get("visionModel") and not (cfg["url"] or cfg["visionUrl"]):
            raise ValueError("请填写支持图片输入的模型接口地址。")
        if old_urls[0] != cfg["url"]:
            cfg["key"] = ""
        if old_urls[1] != cfg["imageUrl"]:
            cfg["imageKey"] = ""
        if v.get("key"):
            cfg["key"] = string(v.get("key"), 1200)
        if v.get("imageKey"):
            cfg["imageKey"] = string(v.get("imageKey"), 1200)
        if bool(cfg["imageUrl"]) != bool(cfg["imageModel"]):
            raise ValueError("图像服务地址和模型名称需同时填写。")
        if cfg["imageUrl"]:
            ep = urlparse(cfg["imageUrl"])
            if ep.scheme != "https" and not (
                ep.scheme == "http" and ep.hostname in ("localhost", "127.0.0.1", "::1")
            ):
                raise ValueError("远程图像服务须使用 HTTPS。")
        if v.get("clearKey"):
            cfg["key"] = ""
        if v.get("pinToken"):
            cfg["pinToken"] = string(v.get("pinToken"), 1200)
        validate_pinterest_settings(cfg)
        shared_vision = cfg.get("visionModel") and not cfg["visionUrl"]
        if bool(cfg["model"] or shared_vision) != bool(cfg["url"]):
            raise ValueError("模型名称和服务地址需要同时填写。")
        if cfg["url"]:
            ep = urlparse(cfg["url"])
            if ep.scheme != "https" and not (
                ep.scheme == "http" and ep.hostname in ("localhost", "127.0.0.1", "::1")
            ):
                raise ValueError("远程模型服务须使用 HTTPS。")
        if cfg["feed"] and not (cfg["feed"].startswith("https://") and cfg["license"]):
            raise ValueError("请填写 HTTPS 来源和授权条件。")
        model.save_settings(cfg)
        with db(True) as c:
            audit(c, t, "更新模型与来源配置", "服务连接")
        return jsonify(ok=True)
    if action == "test-model":
        try:
            reply, name = model.ask(
                "Return only a JSON object with ok set to true.",
                {"task": "connection test"},
                100,
            )
        except Exception:
            raise ValueError("模型未返回响应，请核对地址、模型名称及密钥。")
        if reply.get("ok") is not True:
            raise ValueError("服务已响应，模型未返回约定的 JSON 结构。")
        return jsonify(ok=True, model=name)
    with db(True) as c:
        if action == "event":
            category = string(v.get("category") or "本地活动", 20)
            if category not in ("本地活动", "节假日", "公开热点"):
                raise ValueError("请选择有效的事件类型。")
            title = string(v.get("title"), 100)
            city = string(v.get("city"), 80)
            source = string(v.get("source"), 1000)
            first, ends = (
                dt.date.fromisoformat(string(v.get("starts"), 10)),
                dt.date.fromisoformat(string(v.get("ends"), 10)),
            )
            if (
                not title
                or not city
                or urlparse(source).scheme != "https"
                or first > ends
                or not v.get("verified")
            ):
                raise ValueError("请核实并填写活动日期、地区及官方来源。")
            target = ident()
            c.execute(
                "INSERT INTO event(id,title,city,starts,ends,source,created,category) VALUES(?,?,?,?,?,?,?,?)",
                (
                    target,
                    title,
                    city,
                    first.isoformat(),
                    ends.isoformat(),
                    source,
                    now(),
                    category,
                ),
            )
        elif action == "review":
            rating = string(v.get("rating"))
            if rating not in ("优秀", "合格", "不合格"):
                raise ValueError("请选择审核结论。")
            n = int(v.get("n") or 1)
            if not c.execute(
                "SELECT 1 FROM version WHERE work=? AND n=?", (target, n)
            ).fetchone():
                abort(404)
            measures = [
                v.get(field) for field in ("views", "clicks", "inquiries", "visits")
            ]
            if any(x not in ("", None) for x in measures):
                if not string(v.get("metrics"), 250):
                    raise ValueError("请注明实际数据的来源和统计区间。")
                counts = [None if x in ("", None) else int(x) for x in measures]
                if any(x is not None and (x < 0 or x > 1_000_000_000) for x in counts):
                    raise ValueError("请填写有效的非负统计数值。")
                c.execute(
                    "INSERT OR REPLACE INTO effect VALUES(?,?,?,?,?,?,?)",
                    (target, n, *counts, string(v.get("metrics"), 250)),
                )
            c.execute(
                "INSERT OR REPLACE INTO review VALUES(?,?,?,?,?,?)",
                (
                    target,
                    n,
                    rating,
                    string(v.get("tags"), 160),
                    string(v.get("metrics"), 250),
                    now(),
                ),
            )
        elif action == "case":
            title = string(v.get("title"), 150)
            source = string(v.get("source"), 1000)
            license = string(v.get("license"), 220)
            lesson = string(v.get("lesson"), 300)
            issue = string(v.get("issue"), 160)
            cat = string(v.get("category"))
            kind = string(v.get("kind"))
            if (
                not all((title, source, license, lesson))
                or urlparse(source).scheme not in ("http", "https")
                or cat not in ("优秀案例", "反面案例", "创意方法")
                or kind not in ("图片", "视频", "文案")
            ):
                raise ValueError("请补全案例名称、来源网址、授权条件和拆解方法。")
            if cat == "反面案例" and not issue:
                raise ValueError("请标注反面案例的具体问题。")
            if c.execute("SELECT 1 FROM cases WHERE source=?", (source,)).fetchone():
                raise ValueError("这个来源已经收录。")
            target = ident()
            c.execute(
                "INSERT INTO cases(id,title,source,license,kind,category,lesson,issue,status,created,tags,scenario) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    target,
                    title,
                    source,
                    license,
                    kind,
                    cat,
                    lesson,
                    issue,
                    "pending",
                    now(),
                    string(v.get("tags"), 160),
                    string(v.get("scenario"), 200),
                ),
            )
        elif action == "approve":
            r = c.execute("SELECT * FROM cases WHERE id=?", (target,)).fetchone()
            if not r:
                abort(404)
            if r["status"] != "pending":
                raise ValueError("该案例已经审核入库。")
            lesson = string(v.get("lesson") or r["lesson"], 300)
            if not lesson:
                raise ValueError("请先填写可迁移的创意方法。")
            c.execute(
                "UPDATE cases SET lesson=?,tags=?,scenario=?,status='approved' WHERE id=?",
                (
                    lesson,
                    string(v.get("tags", r["tags"]), 160),
                    string(v.get("scenario", r["scenario"]), 200),
                    target,
                ),
            )
        elif action == "rule":
            name = string(v.get("name"), 80)
            method = string(v.get("method"))
            reason = string(v.get("reason"), 220)
            if method not in METHODS or not name or not reason:
                raise ValueError("请填写版本名称、更新原因和创意方法。")
            target = ident()
            case_id = string(v.get("case_id"), 80)
            if (
                case_id
                and not c.execute(
                    "SELECT 1 FROM cases WHERE id=? AND status='approved' AND category!='反面案例'",
                    (case_id,),
                ).fetchone()
            ):
                raise ValueError("请选择已审核入库的正面方法。")
            lesson = (
                c.execute("SELECT lesson FROM cases WHERE id=?", (case_id,)).fetchone()
                if case_id
                else None
            )
            tests = run_tests(
                {
                    "id": target,
                    "name": name,
                    "method": method,
                    "lesson": lesson[0] if lesson else "",
                }
            )
            c.execute(
                "INSERT INTO rules(id,name,method,reason,tests,status,percent,created,case_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    target,
                    name,
                    method,
                    reason,
                    dump(tests),
                    "tested" if all(x["ok"] for x in tests) else "failed",
                    0,
                    now(),
                    case_id,
                ),
            )
        elif action == "retrieval":
            r = c.execute(
                """SELECT r.tests,r.status,c.status approved,c.category FROM rules r JOIN cases c ON c.id=r.case_id WHERE r.id=?""",
                (target,),
            ).fetchone()
            enabled = v.get("enabled")
            if type(enabled) is not bool or not r:
                raise ValueError("请选择已关联案例的策略。")
            if enabled:
                tests = json.loads(r["tests"])
                if (
                    r["status"] == "failed"
                    or r["approved"] != "approved"
                    or r["category"] == "反面案例"
                    or not tests
                    or not all(x["ok"] for x in tests)
                ):
                    raise ValueError("只有通过固定测试且已审核的方法可用于检索。")
            c.execute("UPDATE rules SET retrievable=? WHERE id=?", (enabled, target))
        elif action in ("pilot", "release", "rollback"):
            r = c.execute("SELECT * FROM rules WHERE id=?", (target,)).fetchone()
            if (
                not r
                or r["status"] == "failed"
                or (
                    target != "baseline"
                    and not all(x["ok"] for x in json.loads(r["tests"]))
                )
            ):
                raise ValueError("固定测试未通过，无法启用。")
            if action == "pilot":
                if r["status"] == "live":
                    raise ValueError("此版本已经全量启用。")
                c.execute(
                    "UPDATE rules SET status='archived',percent=0 WHERE status='pilot'"
                )
                c.execute(
                    "UPDATE rules SET status='pilot',percent=10 WHERE id=?", (target,)
                )
            else:
                c.execute(
                    "UPDATE rules SET status='archived',percent=0 WHERE status IN ('live','pilot')"
                )
                c.execute(
                    "UPDATE rules SET status='live',percent=100 WHERE id=?", (target,)
                )
        else:
            abort(404)
        audit(
            c,
            t,
            {
                "event": "核实营销事件",
                "retrieval": "启用方法检索" if v.get("enabled") else "停用方法检索",
                "review": "作品抽查",
                "case": "添加案例",
                "approve": "审核入库",
                "rule": "测试新策略",
                "pilot": "灰度启用",
                "release": "全量启用",
                "rollback": "版本回退",
            }[action],
            target,
        )
    return jsonify(ok=True)


@app.get("/")
@app.get("/<path:path>")
def site(path=""):
    if path.startswith("api/"):
        abort(404)
    dist = ROOT / "dist"
    if path.startswith(("designs/", "visuals/")):
        return send_from_directory(dist if (dist / path).is_file() else ROOT / "public", path)
    if not (dist / "index.html").exists():
        return "请先运行 npm run build，或使用 npm run dev。", 503
    if path and (dist / path).is_file():
        return send_from_directory(dist, path)
    return send_from_directory(dist, "index.html")


costs.register(app, globals())
reference_assets.register(app, globals())
montage.register(app, globals())
staff.register(app, globals())
growth.register(app, globals())
commerce.register(app, globals())
coupons.register(app, globals())
work_history.register(app, globals())
wechat.register(app, globals())
store_team.register(app, globals())
work_publishes.register(app, globals())
register_bundles(app, globals())
creation_submit, creation_details = register_creations(app, globals())
personal_agent.register(app, globals())
merchant_blind.register(app, globals())
analytics_events.register(app, globals())
content_use.register(app, globals())
register_voice(app, reqtenant)
register_model_tools(app, globals())
model_admission.register(app, globals())


def start():
    from waitress import create_server

    port = int(os.getenv("PORT", 7341))
    print(f"搭两把手  http://127.0.0.1:{port}", flush=True)
    proxy = {"trusted_proxy": "127.0.0.1", "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"}} if os.getenv("TRUPIC_TRUST_PROXY") == "1" else {}
    staff_api = create_server(restricted_surface(app, staff=True), host="127.0.0.1",
                             port=int(os.getenv("TRUPIC_STAFF_PORT", 7346)), threads=4, **proxy)
    merchant_api = create_server(restricted_surface(app, staff=False),
                                 host=os.getenv("TRUPIC_HOST", "127.0.0.1"), port=port, threads=8, **proxy)

    # Nothing can still be running on a host where this process is the only producer.
    with db(True) as c:
        for j in c.execute(
            "SELECT id,worker_pid,COALESCE(worker_started,created) AS claimed FROM job WHERE state='running'"
        ).fetchall():
            if not worker_alive(j["worker_pid"], j["claimed"]):
                c.execute("UPDATE job SET state='queued',stage=NULL WHERE id=?", (j["id"],))
        pending = [
            row[0] for row in c.execute("SELECT id FROM job WHERE state='queued'")
        ]
    for id in pending:
        pool.submit(produce, id)

    if object_storage.destination():
        def mirror_files():
            while True:
                try:
                    idle = not object_storage.drain()
                except Exception:
                    # A busy database must not stop the mirror for the rest of the process lifetime.
                    app.logger.exception("Storage mirror interrupted")
                    idle = True
                if idle:
                    time.sleep(5)
        threading.Thread(target=mirror_files,daemon=True,name="cos-mirror").start()

    def sync():
        last_sync = 0
        last_week = None
        lock_path = DATA / "sync-worker.lock"
        while True:
            try:
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                with lock_path.open("a") as lock_file:
                    try:
                        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        # Another process holds the scheduled-worker lease.
                        time.sleep(60)
                        continue
                    event_sources.refresh_due()
                    recover_jobs()
                    knowledge_orders.recover()
                    with db(True) as c:
                        commerce.close_stale(c)
                    cfg = model.settings()
                    week = beijing_today().isocalendar()[:2]
                    if last_week != week:
                        with db(True) as c:
                            for merchant in c.execute(
                                "SELECT id,profile FROM merchant"
                            ).fetchall():
                                weekly(
                                    c,
                                    merchant["id"],
                                    json.loads(merchant["profile"]),
                                    history(c, merchant["id"]),
                                )
                        last_week = week
                    if importable_feed(cfg) and time.time() - last_sync > 86400:
                        try:
                            discover_feed()
                            last_sync = time.time()
                        except Exception:
                            logging.exception("Reference feed unavailable")
                            last_sync = time.time() - 82800
            except Exception:
                # One failed tick must not end weekly topics, event sync or job recovery.
                app.logger.exception("Scheduled work interrupted")
            time.sleep(60)

    if commerce.payment_sync.enabled():
        threading.Thread(target=commerce.payment_sync.worker, args=(commerce.apply_payment,),
                         name="payment-sync", daemon=True).start()
    threading.Thread(target=provider_billing.run_worker, daemon=True, name="provider-billing").start()
    threading.Thread(target=sync, daemon=True).start()
    threading.Thread(target=staff_api.run, name="staff-api", daemon=True).start()
    # A read-only WAL client needs the shared-memory sidecar while the writer is idle.
    with db() as anchor:
        anchor.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()
        merchant_api.run()


if __name__ == "__main__":
    start()
