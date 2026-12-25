"""Generate an Atlas image and resume the same prediction after a poll/download failure."""
import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .model import reserve_provider_call
from .video_api import NoRedirect, read_with_retry, request_json

ROOT = "https://api.atlascloud.ai/api/v1/model"

SEEDREAM_5_PRO = "bytedance/seedream-v5.0-pro/text-to-image"
SEEDREAM_55 = "bytedance/seedream-v5.5/text-to-image"
SEEDREAM_EDIT = "bytedance/seedream-v5.5/edit"
MINIMAX_H3_IMAGE = "minimax/h3-image/text-to-image"
PRO_MAX_PIXELS = 2_360_000

# Cost-controlled 1K presets (~0.92M–1.05M px, crisp for social feeds and strictly <= 2.36M px).
SIZES_1K = (
    (1024, 1024),
    (1152, 864),
    (864, 1152),
    (1280, 720),
    (720, 1280),
    (1248, 832),
    (832, 1248),
    (1344, 576),
)


def pick_size(model_id, width, height):
    """Pick the nearest supported aspect-ratio preset, locked to 1K (and strictly <= 2.36M px for 5.0 Pro)."""
    if model_id in (SEEDREAM_5_PRO, SEEDREAM_55, SEEDREAM_EDIT, MINIMAX_H3_IMAGE):
        w, h = min(SIZES_1K, key=lambda size: abs(size[0] / size[1] - width / height))
        if model_id == SEEDREAM_5_PRO and w * h > PRO_MAX_PIXELS:
            raise ValueError("Seedream 5.0 Pro 尺寸超过 2.36M 像素成本上限。")
        return f"{w}*{h}"
    if model_id == "black-forest-labs/flux-schnell":
        sizes = [(864, 1152), (1152, 864), (1024, 1024), (720, 1280), (1280, 720)]
        w, h = min(sizes, key=lambda size: abs(size[0] / size[1] - width / height))
        return f"{w}*{h}"
    return None


def matches(cfg):
    return urlsplit(cfg["url"]).hostname == "api.atlascloud.ai"


class PendingImage(ValueError):
    """A prediction has already been accepted. Resume it without submitting another."""


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Trupic/1.0"})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=90) as response:
        data = response.read(24_000_001)
        if len(data) > 24_000_000:
            raise ValueError("Atlas 返回的图片超过大小限制。")
        expected = response.headers.get("Content-Length")
        if expected and expected.isdecimal() and len(data) < int(expected):
            raise http.client.IncompleteRead(data)
        return data


def generate(cfg, folder, prompt, width, height, *, reference=None):
    payload = dict(model=cfg["model"], prompt=prompt)
    if reference:
        payload["reference_images"] = [reference]
    if size := pick_size(cfg["model"], width, height):
        payload["size"] = size
        if cfg["model"] == "black-forest-labs/flux-schnell":
            payload["num_images"] = 1
    folder.mkdir(parents=True, exist_ok=True)
    signature = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
    checkpoint = folder / f"atlas-image-{signature}.json"
    try:
        if checkpoint.exists():
            task_id = json.loads(checkpoint.read_text())
        else:
            reserve_provider_call("edit" if reference else "image")
            result = request_json(cfg, ROOT + "/generateImage", payload)
            task = result.get("data") or result
            task_id = task.get("id")
            if not isinstance(task_id, str) or not re.fullmatch(r"[\w-]{1,160}", task_id):
                raise ValueError("Atlas 未接受图片任务，请核对模型和账户额度。")
            tmp = checkpoint.with_suffix(".tmp")
            tmp.write_text(json.dumps(task_id))
            tmp.replace(checkpoint)
        for _ in range(120):
            result = read_with_retry(request_json, cfg, ROOT + "/prediction/" + task_id)
            task = result.get("data") or result
            state = str(task.get("status", "")).lower()
            if state in ("failed", "cancelled", "canceled", "expired"):
                checkpoint.unlink(missing_ok=True)
                raise ValueError("Atlas 图片生成任务失败，请在平台查看任务 " + task_id + "。")
            if state in ("completed", "succeeded", "success"):
                outputs = task.get("outputs") or []
                if not outputs or not isinstance(outputs[0], str) or urlsplit(outputs[0]).scheme != "https":
                    raise ValueError("Atlas 已完成图片任务，但未返回图片下载地址。")
                return read_with_retry(download, outputs[0])
            time.sleep(2)
        raise PendingImage("Atlas 图片仍在生成。重试会继续查询同一任务。")
    except urllib.error.HTTPError as exc:
        if checkpoint.exists():
            raise PendingImage(f"Atlas 图片查询或下载返回 HTTP {exc.code}。重试将继续获取同一张图片。") from exc
        raise ValueError(f"Atlas 图片服务返回 HTTP {exc.code}。") from exc
    except (OSError, http.client.IncompleteRead) as exc:
        if checkpoint.exists():
            raise PendingImage("与 Atlas 的连接中断，重试会继续获取同一张图片。") from exc
        raise ValueError("未收到 Atlas 图片提交结果，请在平台核对任务记录。") from exc
