"""Generate a full-layout concept from the approved copy, alongside the layered master."""

import base64
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps, PngImagePlugin

from . import atlas_image, model, model_admission, providers, qwen_image, reference_style
from .background import request_generation
from .design import visual_requests
from .region_edit import request_edit
from .prompt_agent import poster_words
from .store import db, now

SEEDREAM_EDIT = "bytedance/seedream-v5.5/edit"
EXPLICIT = re.compile(r"模型直出|整[张图](?:海报)?(?:模型)?(?:直出|创意稿)|模型整图|模型创意稿|由模型(?:排版|设计整张)")
CREATIVE = re.compile(r"创意广告|广告创意|品牌主视觉|品牌\s*KV|宣传图|(?:广告|商品|产品|新品|预热|品牌|宣传|种草|主视觉)海报|(?:做|出|设计|生成|来)[^，。；]{0,12}海报", re.I)


def connection(has_reference):
    cfg = model.route("image")
    if has_reference and atlas_image.matches(cfg) and cfg["model"] in ("bytedance/seedream-v5.5/text-to-image", SEEDREAM_EDIT):
        # The same Atlas connection has a separate still-image editing capability.
        cfg = {**cfg, "model": SEEDREAM_EDIT}
        with db() as c:
            providers.require_catalog_model(c, cfg["provider"], "edit", cfg)
            if model_admission.formal() and not model_admission.eligible(c, "edit", cfg):
                raise ValueError("当前环境尚未启用这款参考图模型。")
        return "edit", cfg
    if cfg.get("model") in qwen_image.MODELS or (not has_reference and cfg.get("model") and atlas_image.matches(cfg)):
        return "image", cfg
    endpoint = (cfg.get("url") or "").rstrip("/")
    if cfg.get("model") and endpoint.endswith("/images/generations") and not atlas_image.matches(cfg):
        if not has_reference:
            return "image", cfg
        if cfg["model"].startswith("gpt-image-"):
            return "image", {**cfg, "url": endpoint.removesuffix("/generations") + "/edits"}
    if has_reference:
        cfg = model.route("edit")
        if cfg.get("model") and cfg.get("url") and not atlas_image.matches(cfg):
            return "edit", cfg
    raise ValueError("模型整图需要支持当前素材的图像连接，请在模型平台配置参考图编辑或整图生成。")


def plan_draft(spec):
    plan = spec["plan"]
    if spec["kind"] != "poster" or plan.get("bundleRole") or plan.get("moment"):
        return
    brief = plan["original"]
    positive = visual_requests(brief.replace("无需", "不要"))
    explicit = EXPLICIT.search(positive)
    if not explicit and (not CREATIVE.search(positive) or spec.get("identityRegion") or plan.get("references")
                         or plan.get("layoutOverride") or plan.get("design", {}).get("selection", "auto") != "auto"
                         or re.search(r"保真|原图排版|(?:只用|仅用)(?:原图|原片|实拍)|(?:不要|不用|无需|不需要|别用|避免|禁止).{0,6}(?:模型|直出|创意稿|重绘)|价格|促销|优惠|规格|通知|公告|时刻表", brief)):
        return
    try:
        channel, cfg = connection(bool(spec.get("asset")))
    except ValueError:
        if explicit:
            raise
        return
    plan["modelPoster"] = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])


def render_draft(folder, selection, prompt, original, output):
    """Retries reuse the actual raster; an accepted Atlas request has its own checkpoint."""
    width, height = output["width"], output["height"]
    signature = hashlib.sha256(json.dumps([selection, prompt, str(original), width, height, output["dpi"]], sort_keys=True).encode()).hexdigest()
    target = folder / "model-poster.png"
    if target.is_file():
        try:
            with Image.open(target) as cached:
                if cached.size == (width, height) and cached.info.get("trupic-draft") == signature:
                    cached.verify()
                    return
        except (OSError, SyntaxError):
            pass
    channel, cfg = connection(original is not None)
    if selection != dict(channel=channel, provider=cfg["provider"], model=cfg["model"]):
        raise ValueError("整图模型已变更，请重新确认本次创意稿方案。")
    folder.mkdir(parents=True, exist_ok=True)
    started, reason = time.monotonic(), None
    try:
        with TemporaryDirectory() as tmp:
            ref = None
            if original:
                ref = Path(tmp) / "reference.png"
                with Image.open(original) as source:
                    source.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
                    source.save(ref, "PNG")
            if atlas_image.matches(cfg):
                uri = "data:image/png;base64," + base64.b64encode(ref.read_bytes()).decode() if ref else None
                raw = atlas_image.generate(cfg, folder, prompt, width, height, reference=uri)
            elif cfg["model"] in qwen_image.MODELS:
                scale = min(1., 2048 / max(width, height))
                size = f"{round(width * scale)}x{round(height * scale)}"
                raw = qwen_image.generate(dict(imageModel=cfg["model"], imageKey=cfg["key"], imageUrl=cfg["url"]), prompt, size, ref)
            else:
                fields = {"size": f"{width}x{height}", "response_format": "b64_json"}
                if cfg["model"].startswith("gpt-image-"):
                    size = "1024x1536" if height > width else "1536x1024" if width > height else "1024x1024"
                    if cfg["model"].startswith("gpt-image-2"):
                        scale = min(1536 / max(width, height), (2_073_600 / (width * height)) ** .5)
                        size = f"{max(16, round(width * scale / 16) * 16)}x{max(16, round(height * scale / 16) * 16)}"
                    fields = {"size": size, "output_format": "png"}
                if ref:
                    with Image.open(ref) as image:
                        model.reserve_provider_call(channel)
                        raw = request_edit(cfg, image, prompt, fields, 240)
                else:
                    raw = request_generation(cfg["url"], cfg.get("key"), {"model": cfg["model"], "prompt": prompt, "n": 1, **fields}, 240)
        with Image.open(io.BytesIO(raw)) as image:
            if min(image.size) < 320 or image.width * image.height > 24_000_000:
                raise ValueError("模型整图尺寸不适用。")
            clean = ImageOps.exif_transpose(image).convert("RGB")
            if abs((clean.width / clean.height) / (width / height) - 1) > .12:
                raise ValueError("模型整图偏离已确认的画幅，请重新制作。")
            # Preserve letters near the edges when a provider uses the nearest supported ratio.
            canvas = ImageOps.pad(clean, (width, height), method=Image.Resampling.LANCZOS, color=clean.getpixel((0, 0)))
        info = PngImagePlugin.PngInfo()
        info.add_text("trupic-draft", signature)
        pending = target.with_suffix(".tmp")
        canvas.save(pending, format="PNG", pnginfo=info, dpi=(output["dpi"], output["dpi"]))
        pending.replace(target)
    except Exception as exc:
        reason = model.failure_reason(exc)
        raise
    finally:
        with db(True) as c:
            c.execute("INSERT INTO model_call(day,kind,platform,model,ok,ms,job,error) VALUES(?,?,?,?,?,?,current_model_job(),?)",
                      (now()[:10], channel, cfg["provider"], cfg["model"], reason is None, round((time.monotonic() - started) * 1000), reason))


def review_words(target, original, expected):
    from .merchant_offer import _ocr

    def clean(text):
        return re.sub(r"[\s，,。！？、!？?「」“”']", "", unicodedata.normalize("NFKC", text)).casefold()

    try:
        rows = _ocr([target, original] if original else [target])
    except Exception:
        return dict(status="unread", reason="自动读字暂不可用，请对照已确认文案核对创意稿。")
    visible = [row["text"] for row in rows[0] if row["confidence"] >= .75]
    read = "".join(clean(line) for line in visible)
    missing = [line for line in expected if clean(line) not in read]
    allowed = [clean(word) for word in expected]
    if original:
        allowed.extend(clean(row["text"]) for row in rows[1])
    extras = [row for row in rows[0] if row["confidence"] >= .75 and len(clean(row["text"])) > 1
              and not any(clean(row["text"]) in word for word in allowed)]
    issues = []
    corrections = []
    if missing:
        issues.append("未完整读到「" + "」「".join(missing) + "」")
        corrections.append("给所有定稿文字更清楚的笔画和间距，并逐字补齐。")
    if extras:
        issues.append("读到需要核对的额外文字「" + "」「".join(row["text"] for row in extras[:4]) + "」")
        with Image.open(target) as image:
            x, y, r, b = extras[0]["box"]
            cols, rows_y = ("左", "中", "右"), ("上", "中", "下")
            area = cols[min(2, int((x+r)*1.5/image.width))] + rows_y[min(2, int((y+b)*1.5/image.height))]
        # Quoting an unwanted sign here can make an image model typeset it again.
        corrections.append(f"上一稿{area}部的道具上出现了新字。把该处改成干净的虚焦色面，场景中不设桌牌、标签、屏幕、海报或带字道具。")
    return dict(status="review" if issues else "matched", reason="。".join(issues) or "已从成图读到确认文案。",
                correction="".join(corrections), readback=visible)


def review_appearance(target, original, method):
    """Compare the actual model export to its reference and the signed visual direction."""
    from .visual_review import compact_local_vision, image_message, review_schema, source_images

    cfg = model.route("vision")
    if not cfg.get("model"):
        return None
    content = [{"type": "text", "text": method["visual"] + "\n复核重点为" + method["qa"]}]
    if original:
        content.extend(source_images(original, None))
    with Image.open(target) as image:
        content.extend(image_message("本次模型海报成图", image))
    task = ("对照原图与海报，沿商品轮廓逐段核对零部件、孔位与标记的数量、形状和位置。允许背景、取景和光线变化。"
            if original else "这是依简报制作的概念海报。根据可见的主体、光影与文字位置审核构图。")
    task += ("指出本次构图方法在成图中的依据。有确切偏差时返回 repair，reason 点明位置、依据和应调整的外观。"
             '通过时返回 pass 并描述所见。顾客看到的文字已另行核对。只返回一个 JSON 对象，格式为 {"status":"pass 或 repair","reason":"中文观察"}。')
    messages = [{"role": "system", "content": task}, {"role": "user", "content": content}]
    settings = review_schema(cfg, "status") if compact_local_vision(cfg) else cfg
    try:
        try:
            result, engine = model.routed_chat(settings, messages, 768, "vision")
        except model.InvalidModelOutput:
            if settings.get("backup"):
                raise
            result, engine = model.routed_chat(settings, messages, 768, "vision")
        if result.get("status") not in ("pass", "repair") or not isinstance(result.get("reason"), str) or not result["reason"].strip():
            raise model.InvalidModelOutput("缺少画面对照结果。")
        return dict(status=result["status"], reason=result["reason"][:240], model=engine)
    except (OSError, ValueError) as exc:
        return dict(status="unavailable", reason=model.vision_failure_message(exc))


def deliver(folder, selection, plan, copy, original):
    """Use one repair pass for observed lettering or visual defects in the model export."""
    prompt, output = copy["fullPosterPrompt"], plan["output"]
    words = poster_words(plan, copy)
    skill_plan = plan.get("skillPlan") or {}
    method = skill_plan.get("commercialVisuals") or {}
    craft = skill_plan.get("visualCraft") or {}
    style = reference_style.from_plan(plan)
    review_spec = {
        **method,
        "visual": " ".join(filter(None, (method.get("visual"), craft.get("visual"), reference_style.direction(style) if style else ""))),
        "qa": " ".join(filter(None, (method.get("qa"), craft.get("qa"),
                                    "核对背景主色、局部强调色和字区留白，确认商品原色与标识清楚。" if style else ""))),
    }
    attempts = []
    for pass_name in ("draft", "repair"):
        stage = folder / ("model-" + pass_name)
        try:
            render_draft(stage, selection, prompt, original, output)
        except atlas_image.PendingImage:
            raise
        except (OSError, ValueError):
            if not attempts:
                raise
            attempts[0]["reason"] += "。自动返修未取得新画面，保留首稿供核对。"
            break
        path = stage / "model-poster.png"
        report = review_words(path, original, words)
        corrections = [report["correction"]] if report["status"] == "review" else []
        if method or craft or style:
            appearance = review_appearance(path, original, review_spec)
            if appearance:
                report["appearance"] = appearance
                if appearance["status"] == "repair":
                    corrections.append(appearance["reason"])
        attempts.append(report)
        if not corrections:
            break
        prompt = copy["fullPosterPrompt"] + "\n返修要求：" + "\n".join(corrections)
    def outstanding(index):
        attempt = attempts[index]
        visual = attempt.get("appearance", {}).get("status")
        return (int(attempt["status"] != "matched") + int(visual in ("repair", "unavailable")),
                attempt["status"] != "matched", -index)

    chosen = min(range(len(attempts)), key=outstanding)
    stage = folder / ("model-draft" if chosen == 0 else "model-repair")
    pending = folder / "model-final.tmp"
    pending.unlink(missing_ok=True)
    os.link(stage / "model-poster.png", pending)
    pending.replace(folder / "model-poster.png")
    result = {**attempts[chosen], "attempts": len(attempts), "firstReview": attempts[0]["reason"]}
    if "appearance" in attempts[0]:
        result["firstAppearance"] = attempts[0]["appearance"]
    return result
