"""Generate and verify full-layout poster images from approved copy."""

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

from . import haibao, atlas_image, model, model_admission, poster_quality, providers, qwen_image, reference_style
from .background import request_generation
from .design import visual_requests
from .region_edit import request_edit
from .poster_reflow import photo_space, review_brief
from .prompt_agent import poster_words
from .store import db, now

SEEDREAM_EDIT = "bytedance/seedream-v5.5/edit"
EXPLICIT = re.compile(r"模型直出|整[张图](?:海报)?(?:模型)?(?:直出|创意稿)|模型整图|模型创意稿|(?:AI|模型)(?:直接)?(?:排字|排版|绘制文字|设计整张)", re.I)
LAYERED = re.compile(
    r"分层(?:海报|排版|输出|制作|设计|文件|合成|叠字|导出|编辑|交付)|(?:可编辑|图文|文字和背景)分层"
    r"|(?:做成|采用|改用|需要|要求)分层(?:$|[，。；])|保真|原图排版|(?:只用|仅用)(?:原图|原片|实拍)"
)
NO_MODEL = re.compile(r"(?:不要|不用|无需|不需要|不使用|别用|避免|禁止)(?:再|用|使用)?(?:AI|图像模型|模型|整图直出|重绘)", re.I)
NO_LOCAL_LAYOUT = re.compile(r"(?:不要|不用|无需|不需要|不使用|别用|禁止|而不是)(?:用)?本地(?:的)?(?:排版|叠字|套版)")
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


def gallery_reference(plan):
    from .poster_recipes import RECIPES

    name = plan.get("scenePhoto") or ""
    key = name.removeprefix("gallery/")
    if name.startswith("gallery/") and key in RECIPES:
        return Path(__file__).parent / "scenes" / "gallery" / (key + ".webp")
    return None


def gallery_input(folder, product, sample):
    """Give single-image edit providers both references without cropping either."""
    panels = []
    for path in (product, sample):
        with Image.open(path) as image:
            panel = ImageOps.exif_transpose(image).convert("RGB")
            panel.thumbnail((850, 1100), Image.Resampling.LANCZOS)
            panels.append(panel)
    left, right = panels
    gutter = 24
    sheet = Image.new("RGB", (left.width + gutter + right.width, max(left.height, right.height)), "#888888")
    sheet.paste(left, (0, (sheet.height - left.height) // 2))
    sheet.paste(right, (left.width + gutter, (sheet.height - right.height) // 2))
    digest = hashlib.sha256(sheet.tobytes()).hexdigest()[:16]
    path = folder / f"gallery-input-{digest}.png"
    sheet.save(path)
    return path


def plan_draft(spec):
    plan = spec["plan"]
    if spec["kind"] != "poster" or plan.get("moment"):
        return
    brief = plan["original"]
    affirmative = visual_requests(brief.replace("无需", "不要"))
    explicit = EXPLICIT.search(affirmative) or NO_LOCAL_LAYOUT.search(brief)
    art_title = plan.get("artTitleRequested") or re.search(r"独立(?:艺术)?标题层|艺术字标题|艺术标题层", affirmative)
    if art_title and not NO_MODEL.search(brief) and not explicit and not plan.get("brandType") and not plan.get("titleTypeface"):
        if not spec.get("asset") and not gallery_reference(plan):
            raise ValueError("请上传商品照片或选择有底图的样张，用于合成独立艺术标题。")
        if not plan.get("posterRecipe"):
            from .poster_recipes import RECIPES
            template = RECIPES["style-product"]
            plan["posterRecipe"] = {k: template[k] for k in ("id", "style", "titleFace", "titleInk", "typesetting")}
            plan["posterRecipe"].update(name="实拍艺术标题", prompt="按原图的光向和实物轮廓安排标题。", layout="标题沿实物细节分出主次。")
        channel, cfg = connection(False)
        plan["artTitleModel"] = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
        plan["posterOutput"] = "art-title"
        plan.pop("modelPoster", None)
        return
    if plan.get("posterStudy") and spec.get("asset") and not explicit:
        plan["posterOutput"] = "layered"
        plan.pop("modelPoster", None)
        return
    if (plan.get("brandType") or plan.get("titleTypeface")) and not explicit:
        # Only the typesetter loads the merchant's actual font file.
        plan.pop("modelPoster", None)
        plan["posterOutput"] = "layered"
        if plan.get("posterRecipe") and not spec.get("asset") and not plan.get("scenePhoto") and plan.get("posterStudy") != "pixel-paper":
            raise ValueError("请上传商品图，方便用所选字体排版。")
        return
    if plan.get("posterRecipe"):
        if not (NO_MODEL.search(brief) or LAYERED.search(affirmative) or (spec.get("identityRegion") and not explicit)):
            try:
                channel, cfg = connection(bool(spec.get("asset") or gallery_reference(plan)))
            except ValueError:
                if explicit:
                    raise
            else:
                plan["modelPoster"] = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
                plan["posterOutput"] = "model"
                return
        plan["posterOutput"] = "layered"
        if not spec.get("asset") and not plan.get("scenePhoto") and plan.get("posterStudy") != "pixel-paper":
            raise ValueError("请上传这款商品的照片，方便按所选样张制作海报。")
        return
    if plan.get("bundleRole"):
        return
    if NO_MODEL.search(brief) or LAYERED.search(affirmative):
        return
    model_lettering = NO_LOCAL_LAYOUT.search(brief) or re.search(r"(?:AI|模型)(?:直接)?(?:排字|排版|绘制文字)", affirmative, re.I)
    primary = bool(model_lettering or (haibao.selected(plan) and (explicit or not spec.get("identityRegion"))))
    if not primary and not explicit and (
        not CREATIVE.search(affirmative) or spec.get("identityRegion") or plan.get("references")
        or plan.get("layoutOverride") or plan.get("design", {}).get("selection", "auto") != "auto"
        or re.search("价格|促销|优惠|规格|通知|公告|时刻表", brief)
    ):
        return
    try:
        channel, cfg = connection(bool(spec.get("asset")))
    except ValueError:
        if explicit or plan.get("posterOutput") == "model":
            raise
        if primary:
            plan["posterOutput"] = "layered"
        return
    plan["modelPoster"] = dict(channel=channel, provider=cfg["provider"], model=cfg["model"])
    if primary:
        plan["posterOutput"] = "model"
        from . import poster_blueprint
        poster_blueprint.ensure_blueprint(plan)


def render_draft(folder, selection, prompt, original, output):
    """Retries reuse the actual raster; an accepted Atlas request has its own checkpoint."""
    width, height = output["width"], output["height"]
    source = str(original)
    if original and folder.name == "model-repair":
        source = hashlib.sha256(Path(original).read_bytes()).hexdigest()
    signature = hashlib.sha256(json.dumps([selection, prompt, source, width, height, output["dpi"]], sort_keys=True).encode()).hexdigest()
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
            c.execute("INSERT INTO model_call(origin,day,kind,platform,model,ok,ms,job,error) VALUES(current_model_origin(),?,?,?,?,?,?,current_model_job(),?)",
                      (now()[:10], channel, cfg["provider"], cfg["model"], reason is None, round((time.monotonic() - started) * 1000), reason))


def text_columns(rows):
    """Join wrapped OCR lines that occupy the same column, preserving reading order."""
    columns = []
    for row in sorted(rows, key=lambda line: line["box"][1] + line["box"][3]):
        x, y, right, bottom = row["box"]
        matches = []
        for column in columns:
            l, t, r, b = column[-1]["box"]
            height = max(1, b - t, bottom - y)
            overlap = min(r, right) - max(l, x)
            if (bottom + y - b - t > height * .65 and -height * .4 <= y - b <= height * 1.3
                    and overlap >= min(r - l, right - x) * .55
                    and min(b - t, bottom - y) >= height * .50):
                matches.append((abs(y - b) + min(abs(x - l), abs(right - r)), column))
        if matches:
            min(matches, key=lambda match: match[0])[1].append(row)
        else:
            columns.append([row])
    return ["".join(r["text"] for r in column) for column in columns]


def inline_amounts(rows):
    """A large number and its smaller unit can straddle another column in OCR order."""
    for number in rows:
        value = unicodedata.normalize("NFKC", number["text"]).strip()
        if not re.fullmatch(r"\d+(?:\.\d+)?", value):
            continue
        left, top, right, bottom = number["box"]
        for unit in rows:
            if unit["text"].strip() != "元":
                continue
            x, y, r, b = unit["box"]
            height = b - y
            if (x > (left + right) / 2 and -height / 2 <= x - right <= height
                    and top <= (y + b) / 2 <= bottom and abs(bottom - b) <= height / 2):
                yield value + "元"


def review_words(target, original, expected):
    from .merchant_offer import _ocr

    def line_height(row):
        return row.get("lineHeight", row["box"][3] - row["box"][1])

    def clean(text):
        norm = unicodedata.normalize("NFKC", text)
        # Bold sans-serif Chinese numeral 一 is occasionally read as a hyphen next to CJK glyphs.
        norm = re.sub(r"(?<=[\u4e00-\u9fff])[-—–－]|[-—–－](?=[\u4e00-\u9fff])", "一", norm)
        return re.sub(r"[\s，,。！？、!？?「」“”'·•|]", "", norm).casefold()

    try:
        rows = _ocr([target, original] if original else [target])
    except Exception:
        return dict(status="unread", reason="自动读字暂不可用，请对照已确认文案核对创意稿。")
    recognized = [row for row in rows[0] if row["confidence"] >= .75]
    visible = [row["text"] for row in recognized]
    read = "".join(clean(line) for line in visible)
    columns = [clean(block) for block in text_columns(recognized)]
    amounts = set(inline_amounts(recognized))
    missing = [line for line in expected if clean(line) not in read and clean(line) not in amounts
               and not any(clean(line) in block for block in columns)]
    recovered = []
    if missing and Path(target).is_file():
        # Oversized editorial display glyphs (>200px tall) can exceed mobile OCR detector receptive fields;
        # a 0.5x downscale pass recovers them cleanly without lowering accuracy.
        try:
            with TemporaryDirectory() as tmp, Image.open(target) as img:
                if max(img.size) >= 720:
                    half = img.convert("RGB").resize((img.width // 2, img.height // 2), Image.Resampling.LANCZOS)
                    scaled_path = Path(tmp) / "half.png"
                    half.save(scaled_path, "PNG")
                    scaled_rows = [row for row in _ocr([scaled_path])[0] if row["confidence"] >= .72]
                    if scaled_rows:
                        scaled_read = "".join(clean(row["text"]) for row in scaled_rows)
                        scaled_cols = [clean(block) for block in text_columns(scaled_rows)]
                        scaled_amounts = set(inline_amounts(scaled_rows))
                        still_missing = []
                        for line in missing:
                            needle = clean(line)
                            if needle in scaled_read or needle in scaled_amounts or any(needle in block for block in scaled_cols):
                                for row in scaled_rows:
                                    if clean(row["text"]) in needle:
                                        recovered.append(dict(row, box=[2*v for v in row["box"]],
                                                              lineHeight=2 * line_height(row)))
                                if line not in visible:
                                    visible.append(line)
                            else:
                                still_missing.append(line)
                        missing = still_missing
        except Exception:
            pass
    allowed = [clean(word) for word in expected]
    if original:
        allowed.extend(clean(row["text"]) for row in rows[1])
    repeated = []
    for line in expected:
        word = clean(line)
        if len(word) >= 4 and max(read.count(word), sum(block.count(word) for block in columns)) > sum(item.count(word) for item in allowed):
            repeated.append(line)
    has_latin_accent = any(re.search(r"[a-z]{3,}", word) for word in allowed)
    editorial_tag = re.compile(r"^(?:newseason|season|issue|series|vol|no|edition|collection)\d{0,3}$")

    def approved_line(line):
        if any(line in word for word in allowed):
            return True
        if has_latin_accent and editorial_tag.fullmatch(line):
            return True
        # OCR often reads an adjacent price and condition as one line.
        ends = {0}
        for start in range(len(line)):
            if start in ends:
                ends.update(start + len(word) for word in allowed if word and line.startswith(word, start))
        return len(line) in ends

    extras = [row for row in rows[0] if row["confidence"] >= .75 and len(clean(row["text"])) > 1
              and not approved_line(clean(row["text"]))]
    issues = []
    corrections = []
    if missing:
        issues.append("未完整读到「" + "」「".join(missing) + "」")
        corrections.append("只核对并补齐「" + "」「".join(missing) + "」，不要改变其他文字。")
    if repeated:
        issues.append("重复排印了「" + "」「".join(repeated) + "」")
        corrections.append("只移除重复的一组「" + "」「".join(repeated) + "」，每句定稿保留一处。")
    if extras:
        issues.append("读到需要核对的额外文字「" + "」「".join(row["text"] for row in extras[:4]) + "」")
        with Image.open(target) as image:
            x, y, r, b = extras[0]["box"]
            cols, rows_y = ("左", "中", "右"), ("上", "中", "下")
            area = cols[min(2, int((x+r)*1.5/image.width))] + rows_y[min(2, int((y+b)*1.5/image.height))]
        # Quoting an unwanted sign here can make an image model typeset it again.
        corrections.append(f"上一稿{area}部出现额外文字。清除未列入定稿的字样，只保留定稿和参考实物已有的标识；新道具表面保持无字。")
    with Image.open(target) as image:
        regions = [{"text": row["text"],
                    "lineHeight": round(line_height(row) / image.height, 5),
                    "box": [round(v / image.size[i % 2], 5) for i, v in enumerate(row["box"])]}
                   for row in recognized + recovered]
    extra = {}
    if len(repeated) == 1 and not missing and not extras:
        word = clean(repeated[0])
        lines = [r for r in regions if clean(r["text"]) == word]
        # Only standalone duplicates, never writing present on the actual product.
        if len(lines) == 2 and sum(item.count(word) for item in allowed) == 1:
            box = min(lines, key=lambda r: r["box"][3] - r["box"][1])["box"]
            if poster_quality.local_box(box) and not any(
                r["box"] is not box and poster_quality.overlap(r["box"], box) for r in regions
            ):
                extra["duplicateBox"] = box
    return dict(status="review" if issues else "matched", reason="。".join(issues) or "已从成图读到确认文案。",
                correction="".join(corrections), readback=visible, regions=regions, **extra)


def review_appearance(target, original, method):
    """Compare the actual model export to its reference and the signed visual direction."""
    from .visual_review import compact_local_vision, image_message, review_schema, source_images

    cfg = model.route("vision")
    if not cfg.get("model"):
        return None
    content = [{"type": "text", "text": method["visual"] + "\n复核重点为" + method["qa"]}]
    if original:
        content.extend(source_images(original, None))
    if sample := method.get("gallerySample"):
        sample_label = method.get("gallerySampleLabel") or "商家选定的版式样张，核对大标题、图文比例和装饰位置"
        with Image.open(sample) as image:
            content.extend(image_message(sample_label, image))
    if prior := method.get("beforeRepair"):
        with Image.open(prior) as image:
            image.thumbnail((280, 360), Image.Resampling.LANCZOS)
            content.extend(image_message("返修前首稿，仅对照保留项。此次只修：" + method["changes"], image))
    with Image.open(target) as image:
        if method.get("thumbnailReview"):
            preview = image.copy()
            preview.thumbnail((280, 360), Image.Resampling.LANCZOS)
            content.extend(image_message("手机列表缩略图，先看主体与第一阅读点", preview))
        content.extend(image_message("本次模型海报成图", image))
    task = ("对照原图与海报，沿商品轮廓逐段核对零部件、孔位与标记的数量、形状和位置。允许背景、取景和光线变化。"
            if original else "这是依简报制作的概念海报。根据可见的主体、光影与文字位置审核构图。")
    task += ("先按手机图报告最突出的字和商品位置，再对照指定主次。若明确要求价格优先，金额退居标题之后应判为偏差。禁止的装饰、条件远离金额也应指出。"
             "检查文字与底色在灰度下是否明暗分明（杜绝等明度配色失效或局部高光杂纹吞字），以及商品轮廓与边框/文字之间是否存在无意的切线粘连。"
             "只按最后一张本次成图判断缺陷是否仍在，指出字与实物现在是否相交，勿复述旧问题。有返修前首稿时逐项比较，若改动破坏了原本清楚的商品、字级、构图、字形与轮廓的呼应、光影或配色，返回 repair 并点明退步。"
             "未被禁止的分割线、取景角标、色带、留白画框、排版装饰以及简报明确指定的贴纸或视觉元素均属正当平面设计构件（定稿外文字除外），"
             "只要未遮挡商品识别特征或妨碍读字，不得以「多余装饰」为由要求移除。"
             "直接说明画面中看得见的依据，省去内部方法名称和出处。有确切偏差时返回 repair，reason 点明位置、依据和应调整的外观。"
             '通过时返回 pass 并描述所见。顾客看到的文字已另行核对。只返回一个 JSON 对象，格式为 {"status":"pass 或 repair","reason":"中文观察"}。'
             '若只有局部缺陷，另给 box 字段，按成图宽高归一化到0至1的[左,上,右,下]，完整包住修补区。'
             '涉及主体裁切、整体缩放、移位或重新取景时，省略 box，避免拼接错位。')
    compact = compact_local_vision(cfg)
    if compact and method.get("thumbnailReview"):
        # Ask after the pixels so the small model reports the image instead of echoing the brief.
        content.append({"type": "text", "text": "看成图，标题在哪？下一个看见什么实物或细节？reason 只写一句中文，30字以内。有明确问题才返修，写清位置和一项改法。"})
    messages = [{"role": "system", "content": task}, {"role": "user", "content": content}]
    settings = review_schema(cfg, "status") if compact else cfg
    try:
        try:
            result, engine = model.routed_chat(settings, messages, 768, "vision")
        except model.InvalidModelOutput:
            if settings.get("backup"):
                raise
            result, engine = model.routed_chat(settings, messages, 768, "vision")
        if result.get("status") not in ("pass", "repair") or not isinstance(result.get("reason"), str) or not result["reason"].strip():
            raise model.InvalidModelOutput("缺少画面对照结果。")
        review = dict(status=result["status"], reason=result["reason"][:240], model=engine)
        if result["status"] == "repair" and poster_quality.local_box(result.get("box"), result["reason"]):
            review["box"] = result["box"]
        return review
    except (OSError, ValueError) as exc:
        return dict(status="unavailable", reason=model.vision_failure_message(exc))


def deliver(folder, selection, plan, copy, original, *, region=None, layout_reference=False, product_reference=True):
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
    if (guide := haibao.selected(plan)) and plan.get("posterOutput") == "model":
        # The art brief augments the product and style checks that were selected for this job.
        review_spec["visual"] = " ".join(filter(None, (guide["image"], copy.get("visualIdea"), review_spec["visual"])))
        review_spec["qa"] = " ".join(filter(None, (guide.get("qa"), review_spec["qa"]))) or "核对商品与定稿文字。"
    if aesthetic := skill_plan.get("posterAesthetic"):
        review_spec["visual"] += " " + aesthetic["image"]
        review_spec["qa"] += " " + aesthetic["qa"]
        review_spec["thumbnailReview"] = True
    recipe = plan.get("posterRecipe") or {}
    if recipe.get("typesetting") and not region:
        from .poster_faces import paired_lead, type_guidance
        face = (plan.get("design") or {}).get("titleFace") or recipe["titleFace"]
        review_spec["visual"] += " " + type_guidance(face, paired_lead(plan, face)) + " " + (recipe.get("layout") or recipe["prompt"])
        review_spec["qa"] += (" 对照这张定稿的字形特征、两段的主次、横竖方向以及与商品边缘的关系。"
                            "请从成图指出实际落点。清晰偏离要求或遮住商品才返修；同一字形风格可有光学调整。")
        review_spec["thumbnailReview"] = True
    if not region:
        if photo_space(plan):
            # The planner's invented type style is not a merchant requirement.
            review_spec["visual"] += " 商家原始要求：" + plan.get("original", "")
            review_spec["qa"] += " 自动构图允许调整字重和装饰。核对实物数量与识别区域，勿新增商品或在商品上加字。"
        elif concept := (plan.get("posterArt") or {}).get("modelConcept"):
            if concept in prompt and concept not in review_spec["visual"]:
                review_spec["visual"] += " 本稿排版与取景：" + concept
        review_spec["qa"] += " " + review_brief(plan, copy)
        review_spec["thumbnailReview"] = True
    from . import poster_blueprint
    from .poster_recipes import merchant_model_sample
    render_input = original
    if product_reference and original and not region and not layout_reference and (sample := merchant_model_sample(plan)):
        render_input = gallery_input(folder, original, sample)
        prompt += (
            "\n输入是两张并排的参考：左图为商品原图，右图为商家选定的成品样张。"
            "输出一张独立海报。以右图为版式底稿，把其中的商品替换为左图商品。"
            "先看右图商品占照片框的宽度和高度，按相近比例为新商品取景；裁去多余环境，保留实物细节。"
            "依样张的字重、字面大小和对齐线排入定稿。保留实物表面，禁止添加原商品没有的标识。"
        )
        review_spec.update(gallerySample=sample, visual=plan["original"],
                           qa="对照商品原图核对实物与包装，检查有无虚构商标；再对照样张核对主体在照片框内的占比、标题的字重、主次与分区。"
                              "忽略因文案替换、省略未提供的信息及适配画幅产生的差别。明显丢失样张的主要视觉特征时返修。")
    elif (product_reference and original and not region and not layout_reference and not photo_space(plan)
          and (bp_sample := poster_blueprint.active_blueprint_sample(plan))):
        render_input = gallery_input(folder, original, bp_sample)
        bp = plan.get("autoBlueprint") or {}
        bleed_note = (
            "保持满版出血商业摄影（Full-Bleed），让左图商品与环境光影、玻璃/材质折射、接触影和连续负空间自然融为一体，"
            "严禁退化成纯色白底贴圆角矩形照片框或 PPT 卡片。"
            if bp.get("fullBleed", True)
            else "保留右图的平面画框、色带或网格结构，把照片框内主体完整替换为左图商品并统一光影。"
        )
        prompt += (
            "\n输入是两张并排的参考：左图为本次商品原图，右图为高审美商业海报版式参考。"
            "输出一张独立完整的中文商业海报（严禁输出左右拼图或灰色分隔条）。"
            "以右图的杂志级视觉完成度为标准，借用右图的层级节奏、1px 眉标与细线精度、主标题字形雕塑感与体量反差、宽字距副标层级和色彩氛围，"
            "但不要机械照抄右图骨架：结合左图商品的真实轮廓、朝向与净空，主动调整至少 2 个结构变量（如文字主轴位置、主体占幅比例、道具节奏或辅色块形态），"
            f"将画面主体完整替换为左图商品；{bleed_note}"
            "严格保留左图商品的容器材质、形状与表面状态，严禁在杯身/包装上添加原图没有的商标、图标或文字。"
            "右图中的原商品、原文字、原品牌与无关英文全部清除；除定稿列表外，留白处严禁编造任何副文案、诗句或说明。"
        )
        review_spec.update(
            gallerySample=bp_sample,
            gallerySampleLabel=f"自动匹配的商业版式参考（{bp.get('name', '精选版式')}），核对主体占比、标题字重层级与平面设计完成度",
            visual=plan["original"] + "\n" + review_spec["visual"],
            qa=review_spec["qa"] + "\n对照商品原图核对实物容器、轮廓与包装，检查有无虚构商标或商品被遮挡；再对照版式参考核对主标题字重与视觉层级、图文分区和商业设计完成度。"
               "忽略因文案替换、省略未提供的促销标签/副文案/说明文字及适配画幅产生的差别。"
               "正当的细线、角标、色带或画框构件应予以保留，不要判为多余装饰；但若退化成原图未裁切、只浮两行小字或明显丢失版式层级时应返修。",
        )
    for method in skill_plan.get("designMethods", []):
        review_spec["qa"] += " " + method["qa"]
        review_spec["thumbnailReview"] = True
    attempts, paths = [], []
    patch_box = None
    for pass_name in ("draft", "repair"):
        stage = folder / ("model-" + pass_name)
        path = stage / "model-poster.png"
        local = False
        if attempts:
            first = attempts[0]
            before = paths[0]
            changes = " ".join(corrections)
            review_spec.update(beforeRepair=before, changes=changes)
            if not region and len(corrections) == 1:
                patch_box = first.get("duplicateBox") or first.get("appearance", {}).get("box")
                if first.get("duplicateBox"):
                    stage.mkdir(exist_ok=True)
                    local = poster_quality.erase_duplicate(before, stage / "local.png", patch_box)
                    if local:
                        path = stage / "local.png"
            # render_draft verifies the quoted provider/model before sending any pixels.
            render_input = before
            prompt = ("输入是已完成的首稿。仅按末尾返修要求修补，不重新设计。保留其他字的位置、字号、笔势及与实物的对齐关系、"
                      "金额与条件、品牌色、商品轮廓、材质、光影与裁切。以下是原稿约束，勿重新排版。\n"
                      + copy["fullPosterPrompt"])
            if patch_box:
                prompt += f"\n只在此归一化坐标框内修补（左上右下）{patch_box}，与原图边缘连续。"
            prompt += "\n返修要求：" + changes
        try:
            if not local:
                render_draft(stage, selection, prompt, render_input, output)
        except atlas_image.PendingImage:
            raise
        except (OSError, ValueError):
            if not attempts:
                raise
            attempts[0]["reason"] += "。自动返修未取得新画面，保留首稿供核对。"
            break
        if patch_box and not local:
            poster_quality.keep_outside(paths[0], path, stage / "patch.png", patch_box)
            path = stage / "patch.png"
        if region:
            # Only take model-generated pixels inside the merchant's selection.
            with Image.open(path) as generated, Image.open(original) as base:
                merged = base.convert("RGB")
                box = tuple(round(v * base.size[i % 2]) for i, v in enumerate(region))
                patch = generated.resize(base.size, Image.Resampling.LANCZOS).crop(box)
                if patch.tobytes() == merged.crop(box).tobytes():
                    raise ValueError("模型未改动所选区域，请调整要求后重试。")
                merged.paste(patch, box)
                path = stage / "model-region.png"
                merged.save(path, dpi=(output["dpi"], output["dpi"]))
        report = dict(review_words(path, None if region or layout_reference else original, words))
        corrections = [report["correction"]] if report["status"] == "review" else []
        report["layout"] = {"issues": []} if region else poster_quality.inspect_layout(path, plan, copy, report)
        corrections.extend(report["layout"]["issues"])
        if not region or method or craft or style or aesthetic or haibao.selected(plan):
            appearance = review_appearance(path, original, review_spec)
            if appearance:
                report["appearance"] = appearance
                if appearance["status"] == "repair":
                    corrections.append(appearance["reason"])
        attempts.append(report)
        paths.append(path)
        if not corrections:
            break
    chosen, why = poster_quality.choose(attempts)
    pending = folder / "model-final.tmp"
    pending.unlink(missing_ok=True)
    os.link(paths[chosen], pending)
    pending.replace(folder / "model-poster.png")
    result = {**attempts[chosen], "attempts": len(attempts), "firstReview": attempts[0]["reason"]}
    if len(attempts) == 2:
        result["comparison"] = dict(selected="repair" if chosen else "draft", reason=why,
                                    scope=patch_box or "full", layouts=[a["layout"] for a in attempts])
    if "appearance" in attempts[0]:
        result["firstAppearance"] = attempts[0]["appearance"]
    return result


def deliver_primary(folder, plan, copy, reference, edit=None, *, layout_reference=False, product_reference=True):
    """Make the reviewed model raster the preview, download and archive master."""
    selection = plan.get("modelPoster")
    if not selection:
        raise ValueError("这张海报需要图像模型，请重新获取制作报价。")
    report = deliver(folder, selection, plan, copy, reference, region=edit["box"] if edit else None, layout_reference=layout_reference, product_reference=product_reference)
    appearance = report.get("appearance") or {}
    issues = []
    if report["status"] != "matched":
        issues.append("模型海报文字未通过核对。" + report["reason"])
    if appearance.get("status") == "repair" or (plan.get("identityRegion") and appearance.get("status") != "pass"):
        issues.append("模型海报的原图复核未通过。" + appearance.get("reason", "请启用商品与成品视觉审核。"))
    issues.extend(report.get("layout", {}).get("issues", []))
    comparison = report.get("comparison")
    repaired = bool(comparison and comparison["selected"] == "repair")
    visual = dict(status="blocked" if issues else "repaired" if repaired else "passed",
                  attempts=[{"issues": issues, "repair": repaired}], modelReview=report)
    if issues:
        return [], visual
    model_name = selection["model"]
    copy.update(posterModel=model_name, modelPosterReview=report, visualEngine=model_name)
    regions = report.get("regions", [])
    copy["editRegions"] = [{"field": field, "box": row["box"]} for row in regions
                           for field in ("title", "body", "cta") if row["text"] and row["text"] == copy.get(field)]
    copy["protectedAreas"] = [row["box"] for row in regions]
    text = (copy.get(k) for k in ("title", "body", "cta"))
    (folder / "copy.txt").write_text("\n\n".join(filter(None, text)), encoding="utf-8")
    pending = folder / "poster-model.tmp"
    pending.unlink(missing_ok=True)
    os.link(folder / "model-poster.png", pending)
    pending.replace(folder / "poster.png")
    checks = [dict(label="海报生成模型", detail=model_name + " · 整图构图与中文排版"),
              dict(label="成图文字核对", detail=report["reason"])]
    if appearance:
        checks.append(dict(label="成图画面对照", detail=appearance["reason"]))
    if comparison:
        checks.append(dict(label="返修对照", detail=comparison["reason"]))
    return checks, visual
