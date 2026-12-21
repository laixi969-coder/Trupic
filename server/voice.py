"""Local dictation and reply audio for the agent. These routes never submit a task."""

import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from flask import Blueprint, Response, abort, jsonify, request

from .media import ROOT

RATE = 16_000
MAX_SECONDS = 60
MAX_AUDIO_BYTES = 6 * 1024 * 1024
MAX_TEXT = 600
MAX_PREPARE_TEXT = 4000
LOCAL = ROOT / ".trupic"
SILENT_MESSAGE = "没有听到清楚的人声，请靠近麦克风再说一次。"
ACTIVE = set()
LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()
_QUOTA_LOCK = threading.Lock()
_THREAD_STATE = threading.local()
_DAILY_SYNTHESIS = {}  # (tenant, YYYY-MM-DD) -> uncached synthesis count
_CACHE_WRITES = 0
DEFAULT_TTS_CACHE_MB = 500
DEFAULT_TTS_DAILY_LIMIT = 60

_CODE_FENCE = re.compile(r"```[\s\S]*?```")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|/)[^)]+\)")
_BARE_URL = re.compile(r"https?://[^\s)\]>]+")
_FILE_PATH = re.compile(r"(?:^|[\s（(])(?:/[A-Za-z0-9._-]+){2,}")
_MD_HEADING = re.compile(r"(?m)^\s*#{1,6}\s+")
_MD_BULLET = re.compile(r"(?m)^\s*[-*•▪●◆◇]+\s+")
_MD_NUM_LIST = re.compile(r"(?m)^\s*(\d+)[.)]\s+")
_MD_HR = re.compile(r"(?m)^\s*[-_=*]{3,}\s*$")
_MD_INLINE = re.compile(r"[`*_~]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;\n])")
_CLAUSE_SPLIT = re.compile(r"(?<=[，,、：:])")


def spoken_text(raw):
    """Convert screen-formatted markdown/cards into natural spoken Chinese prose."""
    if not isinstance(raw, str):
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _CODE_FENCE.sub("。", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _BARE_URL.sub("", text)
    text = _FILE_PATH.sub(" ", text)
    text = _MD_HR.sub("", text)
    text = _MD_HEADING.sub("", text)
    text = _MD_BULLET.sub("", text)
    text = _MD_NUM_LIST.sub(r"\1、", text)
    text = _MD_INLINE.sub("", text)
    text = text.replace("|", "，").replace("→", "到").replace("->", "到")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    joined = []
    for line in lines:
        if line[-1] not in "。！？!?；;，,：:":
            line += "。"
        joined.append(line)
    out = "".join(joined)
    out = re.sub(r"[。]{2,}", "。", out)
    out = re.sub(r"[，,]{2,}", "，", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def split_utterances(text, first_max=48, max_chars=90, hard_limit=160):
    """Split spoken prose into short utterances for low-latency prefetch playback."""
    cleaned = spoken_text(text)
    if not cleaned:
        return []
    limit_cap = min(hard_limit, MAX_TEXT)
    pieces = []
    for seg in _SENTENCE_SPLIT.split(cleaned):
        seg = seg.strip()
        if not seg:
            continue
        if len(seg) <= limit_cap:
            pieces.append(seg)
        else:
            buf = ""
            for clause in _CLAUSE_SPLIT.split(seg):
                clause = clause.strip()
                if not clause:
                    continue
                if len(buf) + len(clause) <= max_chars:
                    buf += clause
                else:
                    if buf:
                        pieces.append(buf)
                    while len(clause) > limit_cap:
                        pieces.append(clause[:limit_cap])
                        clause = clause[limit_cap:]
                    buf = clause
            if buf:
                pieces.append(buf)

    utterances = []
    current = ""
    for piece in pieces:
        target = first_max if not utterances else max_chars
        if not current:
            current = piece
        elif len(current) + len(piece) <= target:
            current += piece
        else:
            utterances.append(current)
            current = piece
    if current:
        utterances.append(current)
    return utterances


@contextmanager
def voice_slot(tenant):
    with LOCK:
        if tenant in ACTIVE or len(ACTIVE) >= 2:
            abort(429, description="语音服务正在处理其他请求，请稍后再试。")
        ACTIVE.add(tenant)
    try:
        yield
    finally:
        with LOCK:
            ACTIVE.discard(tenant)


def tool(name, configured=None):
    binary = shutil.which(str(configured or name))
    if not binary:
        abort(503, description="服务器缺少本地语音工具，请先使用文字输入。")
    return binary


def run(args, message, *, timeout, stdin=None, failure_status=503):
    try:
        result = subprocess.run(
            args, input=stdin, stdin=subprocess.DEVNULL if stdin is None else None,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        abort(503, description="语音处理超时，请缩短内容后重试。")
    except OSError:
        abort(503, description="服务器暂时无法启动本地语音工具。")
    if result.returncode:
        abort(failure_status, description=message)


def decode(audio, folder):
    source, wav = folder / "upload", folder / "mono.wav"
    source.write_bytes(audio)
    # Restrict input demuxers and protocols to local recording containers.
    # Decode a little past the limit so that longer recordings are rejected whole.
    run([
        tool("ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file",
        "-format_whitelist", "wav,mp3,aac,mov,matroska,webm,ogg,flac",
        "-threads", "1", "-i", source, "-map", "0:a:0", "-vn", "-sn", "-dn",
        "-t", str(MAX_SECONDS + 1), "-ar", str(RATE), "-ac", "1",
        "-map_metadata", "-1", "-c:a", "pcm_s16le", wav,
    ], "录音无法解码，请重新录制后发送。", timeout=18, failure_status=422)
    with wave.open(str(wav), "rb") as stream:
        length = stream.getnframes()
        # MP3 and AAC encoders can append part of a final codec frame.
        if length > MAX_SECONDS * RATE + RATE // 10:
            abort(422, description=f"单段录音最多 {MAX_SECONDS} 秒，请分段发送。")
        pcm = stream.readframes(min(length, MAX_SECONDS * RATE))
    if length > MAX_SECONDS * RATE:
        with wave.open(str(wav), "wb") as clipped:
            clipped.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            clipped.writeframes(pcm)
    samples = np.frombuffer(pcm, dtype="<i2")
    # Six active 20 ms windows suppress silence, DC offset and isolated clicks.
    window = RATE // 50
    frames = samples[:samples.size // window * window].reshape(-1, window)
    if not frames.size or np.count_nonzero(frames.std(axis=1) > 65) < 6:
        abort(422, description=SILENT_MESSAGE)
    return wav


def transcribe(audio, folder, *, feedback=False):
    wav = decode(audio, folder)
    local_cli = LOCAL / "bin" / "whisper-cli"
    configured_cli = os.getenv("TRUPIC_WHISPER_CLI") or (local_cli if local_cli.is_file() else None)
    cli = tool("whisper-cli", configured_cli)
    model = Path(os.getenv("TRUPIC_WHISPER_MODEL") or LOCAL / "models" / "ggml-small.bin").expanduser()
    if not model.is_file():
        abort(503, description="服务器尚未配置中文语音识别模型，请先使用文字输入。")
    output = folder / "result"
    prompt = "以下是简体中文普通话的语音转写。"
    if feedback:
        prompt += "用户反馈涉及海报、文案、科普图、视频和小程序。"
    run([
        cli, "-m", model, "-f", wav, "-l", "zh", "-nt", "-np", "-sns", "-nf",
        "--prompt", prompt, "-otxt", "-of", output,
    ], "本地语音识别暂时不可用，请先使用文字输入。", timeout=90)
    result = output.with_suffix(".txt")
    if not result.is_file():
        abort(503, description="本地语音模型未能完成识别，请先使用文字输入。")
    text = "".join(line.strip() for line in result.read_text(encoding="utf-8").splitlines())
    text = re.sub(r"\[[^\]]*\]|[（(](?:音乐|静音|无声|杂音|掌声)[）)]", "", text).strip()
    if not any(c.isalnum() for c in text):
        abort(422, description=SILENT_MESSAGE)
    return text


_BAILIAN_VOICES = {
    "Cherry", "Serena", "Ethan", "Chelsie", "Dylan", "Jada", "Sunny", "Ryan", "Vivian",
}
_EMOTION_HAPPY = re.compile(r"太好了|恭喜|没问题|好主意|爆款|欢迎|开业|周年|福利|送|赠|惊喜|点赞|收藏|加油")
_EMOTION_CALM = re.compile(r"别急|别担心|理解|正常|避坑|核对|注意|稳妥|放心|其实|嫌贵|比价|压价|客诉|退款")


def infer_emotion(text):
    """Pick a subtle conversational emotion tag from reply content."""
    s = str(text or "")
    if _EMOTION_CALM.search(s):
        return "calm"
    if _EMOTION_HAPPY.search(s):
        return "happy"
    return "auto"


def _saved_provider_key(provider_name):
    """Reuse an already-configured provider key from Trupic model settings without duplicating secrets."""
    try:
        from . import providers
        for kind in ("text", "image", "video", "vision"):
            try:
                cfg = providers.connection(kind)
            except Exception:
                continue
            if cfg and cfg.get("provider") == provider_name and cfg.get("key"):
                return cfg["key"]
    except Exception:
        return ""
    return ""


def _bailian_key():
    return (os.getenv("TRUPIC_BAILIAN_TTS_KEY") or os.getenv("DASHSCOPE_API_KEY") or _saved_provider_key("bailian") or "").strip()


def _atlas_key():
    return (os.getenv("TRUPIC_ATLAS_TTS_KEY") or os.getenv("ATLASCLOUD_API_KEY") or _saved_provider_key("atlas") or "").strip()


def _to_mp3(source_path, folder):
    mp3 = folder / "reply.mp3"
    run([
        tool("ffmpeg"), "-nostdin", "-v", "error", "-y", "-i", source_path, "-map", "0:a:0",
        "-map_metadata", "-1", "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame",
        "-b:a", "64k", mp3,
    ], "语音回复转换失败，请查看文字回复。", timeout=25)
    return mp3.read_bytes()


def _download_audio(url, folder, suffix=".wav"):
    req = urllib.request.Request(url, headers={"User-Agent": "Trupic/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = resp.read(MAX_AUDIO_BYTES + 1)
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise ValueError("云端语音返回异常。")
    if suffix == ".mp3" and (data[:3] == b"ID3" or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)):
        return data
    raw = folder / ("cloud" + suffix)
    raw.write_bytes(data)
    return _to_mp3(raw, folder)


def _speak_bailian(text, folder):
    key = _bailian_key()
    if not key:
        return None
    env_voice = (os.getenv("TRUPIC_BAILIAN_TTS_VOICE") or os.getenv("TRUPIC_TTS_VOICE") or "").strip()
    voice_name = env_voice if env_voice in _BAILIAN_VOICES else "Cherry"
    model_name = (os.getenv("TRUPIC_BAILIAN_TTS_MODEL") or "qwen3-tts-flash").strip()
    payload = {
        "model": model_name,
        "input": {
            "text": text,
            "voice": voice_name,
            "language_type": "Chinese",
        },
    }
    req = urllib.request.Request(
        "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": "Trupic/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    audio_info = (body.get("output") or {}).get("audio") or {}
    audio_url = audio_info.get("url")
    if audio_url:
        suffix = ".mp3" if ".mp3" in audio_url.lower() else ".wav"
        return _download_audio(audio_url, folder, suffix=suffix)
    audio_b64 = audio_info.get("data")
    if audio_b64:
        raw = folder / "bailian.wav"
        raw.write_bytes(base64.b64decode(audio_b64))
        return _to_mp3(raw, folder)
    return None


def _speak_atlas(text, folder, emotion="auto"):
    key = _atlas_key()
    if not key:
        return None
    model_name = (os.getenv("TRUPIC_ATLAS_TTS_MODEL") or "minimax/speech-2.8-turbo").strip()
    voice_name = (os.getenv("TRUPIC_ATLAS_TTS_VOICE") or "Chinese (Mandarin)_Warm_Bestie").strip()
    payload = {
        "model": model_name,
        "text": text,
        "voice": voice_name,
        "speed": 1.0,
        "vol": 1.0,
        "pitch": 0,
        "emotion": emotion or "auto",
        "language_boost": "Chinese",
        "output_format": "mp3",
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "User-Agent": "Trupic/1.0",
    }
    req = urllib.request.Request(
        "https://api.atlascloud.ai/api/v1/model/generateAudio",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        sub = json.loads(resp.read().decode("utf-8"))
    data = sub.get("data") or {}
    outs = data.get("outputs") or []
    if outs:
        return _download_audio(outs[0], folder, suffix=".mp3")
    pid = data.get("id")
    if not pid:
        return None
    poll_url = f"https://api.atlascloud.ai/api/v1/model/prediction/{pid}"
    for _ in range(36):
        time.sleep(0.6)
        pr = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {key}", "User-Agent": "Trupic/1.0"})
        with urllib.request.urlopen(pr, timeout=10) as r2:
            pb = json.loads(r2.read().decode("utf-8"))
        pdata = pb.get("data") or {}
        st = (pdata.get("status") or "").lower()
        outs = pdata.get("outputs") or []
        if st in ("succeeded", "completed") and outs:
            return _download_audio(outs[0], folder, suffix=".mp3")
        if st in ("failed", "error"):
            return None
    return None


def _speak_minimax(text, folder, emotion="auto"):
    key = (os.getenv("MINIMAX_API_KEY") or "").strip()
    group_id = (os.getenv("MINIMAX_GROUP_ID") or "").strip()
    if not key:
        return None
    url = "https://api.minimax.chat/v1/t2a_v2" + (f"?GroupId={group_id}" if group_id else "")
    voice_id = (os.getenv("TRUPIC_MINIMAX_TTS_VOICE") or "Chinese (Mandarin)_Warm_Bestie").strip()
    voice_setting = {"voice_id": voice_id, "speed": 1.0, "vol": 1.0, "pitch": 0}
    if emotion and emotion != "auto":
        voice_setting["emotion"] = emotion
    payload = {
        "model": os.getenv("TRUPIC_MINIMAX_TTS_MODEL") or "speech-02-turbo",
        "text": text,
        "stream": False,
        "voice_setting": voice_setting,
        "audio_setting": {"sample_rate": 24000, "bitrate": 64000, "format": "mp3", "channel": 1},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": "Trupic/1.0"},
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    hex_audio = (body.get("data") or {}).get("audio")
    if hex_audio:
        return bytes.fromhex(hex_audio)
    return None


def _speak_volc(text, folder, emotion="auto"):
    appid = (os.getenv("VOLC_TTS_APPID") or "").strip()
    token = (os.getenv("VOLC_TTS_TOKEN") or "").strip()
    if not (appid and token):
        return None
    cluster = (os.getenv("VOLC_TTS_CLUSTER") or "volcano_tts").strip()
    voice_type = (os.getenv("VOLC_TTS_VOICE") or "zh_female_wanwanxiaohe_moon_bigtts").strip()
    payload = {
        "app": {"appid": appid, "token": token, "cluster": cluster},
        "user": {"uid": "trupic-merchant"},
        "audio": {
            "voice_type": voice_type,
            "encoding": "mp3",
            "rate": 24000,
            "speed_ratio": 1.02,
            **({"emotion": emotion} if emotion and emotion != "auto" else {}),
        },
        "request": {
            "reqid": uuid.uuid4().hex,
            "text": text,
            "operation": "query",
        },
    }
    req = urllib.request.Request(
        "https://openspeech.bytedance.com/api/v1/tts",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer;{token}", "User-Agent": "Trupic/1.0"},
    )
    with urllib.request.urlopen(req, timeout=18) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    b64 = body.get("data")
    if b64:
        return base64.b64decode(b64)
    return None


def active_tts_info():
    """Return non-secret summary of the active TTS backend."""
    pref = (os.getenv("TRUPIC_TTS_PROVIDER") or "auto").strip().lower()
    if pref == "local":
        return {"provider": "local", "expressive": False, "voice": os.getenv("TRUPIC_TTS_VOICE") or "Tingting"}
    order = [pref] if pref in ("volc", "minimax", "bailian", "atlas") else ["volc", "minimax", "bailian", "atlas"]
    for p in order:
        if p == "volc" and os.getenv("VOLC_TTS_APPID") and os.getenv("VOLC_TTS_TOKEN"):
            return {"provider": "volc", "expressive": True, "voice": os.getenv("VOLC_TTS_VOICE") or "zh_female_wanwanxiaohe_moon_bigtts"}
        if p == "minimax" and os.getenv("MINIMAX_API_KEY"):
            return {"provider": "minimax", "expressive": True, "voice": os.getenv("TRUPIC_MINIMAX_TTS_VOICE") or "Chinese (Mandarin)_Warm_Bestie"}
        if p == "bailian" and _bailian_key():
            ev = (os.getenv("TRUPIC_BAILIAN_TTS_VOICE") or os.getenv("TRUPIC_TTS_VOICE") or "").strip()
            return {"provider": "bailian", "expressive": True, "voice": ev if ev in _BAILIAN_VOICES else "Cherry"}
        if p == "atlas" and _atlas_key():
            return {"provider": "atlas", "expressive": True, "voice": os.getenv("TRUPIC_ATLAS_TTS_VOICE") or "Chinese (Mandarin)_Warm_Bestie"}
    return {"provider": "local", "expressive": False, "voice": os.getenv("TRUPIC_TTS_VOICE") or "Tingting"}


def _speak_local(text, folder):
    if sys.platform == "darwin":
        source = folder / "reply.aiff"
        voice = os.getenv("TRUPIC_TTS_VOICE") or "Tingting"
        command = [tool("say"), "-v", voice, "-o", source, "-f", "-"]
        # macOS interprets double brackets as synthesizer commands, even in stdin.
        text = text.replace("[", " ").replace("]", " ")
    else:
        source = folder / "reply.wav"
        voice = os.getenv("TRUPIC_TTS_VOICE") or "cmn"
        command = [tool("espeak-ng"), "-v", voice, "-w", source, "--stdin"]
    run(command, "中文朗读暂时不可用，请查看文字回复。", timeout=25, stdin=text.encode("utf-8"))
    return _to_mp3(source, folder)


def _tts_cache_dir():
    base = Path(os.getenv("TRUPIC_DATA") or LOCAL)
    return base / "tts_cache"


def _tts_cache_max_bytes():
    try:
        mb = int(os.getenv("TRUPIC_TTS_CACHE_MB", str(DEFAULT_TTS_CACHE_MB)))
    except ValueError:
        mb = DEFAULT_TTS_CACHE_MB
    return max(0, mb) * 1024 * 1024


def _tts_daily_limit():
    try:
        return max(0, int(os.getenv("TRUPIC_TTS_DAILY_LIMIT", str(DEFAULT_TTS_DAILY_LIMIT))))
    except ValueError:
        return DEFAULT_TTS_DAILY_LIMIT


def _tts_cache_key(info, text, emotion):
    provider = info.get("provider") or "local"
    voice_name = info.get("voice") or ""
    model_name = ""
    if provider == "bailian":
        model_name = (os.getenv("TRUPIC_BAILIAN_TTS_MODEL") or "qwen3-tts-flash").strip()
    elif provider == "atlas":
        model_name = (os.getenv("TRUPIC_ATLAS_TTS_MODEL") or "minimax/speech-2.8-turbo").strip()
    elif provider == "minimax":
        model_name = (os.getenv("TRUPIC_MINIMAX_TTS_MODEL") or "speech-02-turbo").strip()
    elif provider == "volc":
        model_name = (os.getenv("VOLC_TTS_CLUSTER") or "volcano_tts").strip()
    eff_emotion = "" if provider in ("bailian", "local") else (emotion or "")
    raw = f"v1|{provider}|{model_name}|{voice_name}|{eff_emotion}|{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_cached_audio(key):
    if _tts_cache_max_bytes() <= 0:
        return None
    path = _tts_cache_dir() / f"{key}.mp3"
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data:
        return None
    try:
        os.utime(path, None)
    except OSError:
        pass
    return data


def _prune_tts_cache(cache_dir, max_bytes):
    try:
        entries = []
        total = 0
        for item in cache_dir.iterdir():
            if item.suffix != ".mp3":
                continue
            try:
                st = item.stat()
            except OSError:
                continue
            total += st.st_size
            entries.append((st.st_mtime, st.st_size, item))
        if total <= max_bytes:
            return
        target = int(max_bytes * 0.85)
        entries.sort(key=lambda row: row[0])
        for _, size, path in entries:
            if total <= target:
                break
            try:
                path.unlink()
                total -= size
            except OSError:
                pass
    except OSError:
        pass


def _write_cached_audio(key, audio):
    global _CACHE_WRITES
    max_bytes = _tts_cache_max_bytes()
    if max_bytes <= 0 or not audio or len(audio) > max_bytes:
        return
    cache_dir = _tts_cache_dir()
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_dir / f"{key}.{uuid.uuid4().hex[:8]}.tmp"
        tmp.write_bytes(audio)
        os.replace(tmp, cache_dir / f"{key}.mp3")
    except OSError:
        return
    with _CACHE_LOCK:
        _CACHE_WRITES += 1
        should_prune = (_CACHE_WRITES % 16 == 0) or (len(audio) * 4 > max_bytes)
        if should_prune:
            _prune_tts_cache(cache_dir, max_bytes)


def _check_tts_quota(tenant):
    limit = _tts_daily_limit()
    if not limit or not tenant:
        return
    today = dt.date.today().isoformat()
    with _QUOTA_LOCK:
        if len(_DAILY_SYNTHESIS) > 500:
            for k in [k for k in _DAILY_SYNTHESIS if k[1] != today]:
                _DAILY_SYNTHESIS.pop(k, None)
        used = _DAILY_SYNTHESIS.get((tenant, today), 0)
        if used >= limit:
            abort(429, description="今日语音朗读次数已达上限，已听过的内容仍可免费重播，明天自动恢复。")


def _record_tts_synthesis(tenant):
    if not tenant or not _tts_daily_limit():
        return
    today = dt.date.today().isoformat()
    with _QUOTA_LOCK:
        _DAILY_SYNTHESIS[(tenant, today)] = _DAILY_SYNTHESIS.get((tenant, today), 0) + 1


def speak(text, folder, *, emotion=None):
    pref = (os.getenv("TRUPIC_TTS_PROVIDER") or "auto").strip().lower()
    resolved_emotion = (emotion or "").strip() or infer_emotion(text)
    _THREAD_STATE.provider = None
    if pref != "local":
        order = [pref] if pref in ("volc", "minimax", "bailian", "atlas") else ["volc", "minimax", "bailian", "atlas"]
        for engine in order:
            try:
                if engine == "volc":
                    audio = _speak_volc(text, folder, resolved_emotion)
                elif engine == "minimax":
                    audio = _speak_minimax(text, folder, resolved_emotion)
                elif engine == "bailian":
                    audio = _speak_bailian(text, folder)
                elif engine == "atlas":
                    audio = _speak_atlas(text, folder, resolved_emotion)
                else:
                    audio = None
                if audio:
                    _THREAD_STATE.provider = engine
                    return audio
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, KeyError, OSError):
                continue
    _THREAD_STATE.provider = "local"
    return _speak_local(text, folder)


def _speak_with_cache(text, folder, *, emotion=None, tenant=None):
    info = active_tts_info()
    resolved_emotion = (emotion or "").strip() or infer_emotion(text)
    cache_key = _tts_cache_key(info, text, resolved_emotion)
    cached = _read_cached_audio(cache_key)
    if cached:
        return cached, True
    _check_tts_quota(tenant)
    _THREAD_STATE.provider = None
    audio = speak(text, folder, emotion=emotion) if emotion else speak(text, folder)
    used = getattr(_THREAD_STATE, "provider", None)
    fell_back_to_local = info.get("provider") != "local" and used == "local"
    if audio and not fell_back_to_local:
        _record_tts_synthesis(tenant)
        _write_cached_audio(cache_key, audio)
    return audio, False


def register(app, reqtenant):
    routes = Blueprint("agent_voice", __name__, url_prefix="/api/agent/voice")

    @routes.errorhandler(413)
    def too_large(_):
        error = "录音文件最多 6 MB。" if request.endpoint.endswith("transcription") else "朗读文本太长，请缩短后重试。"
        return jsonify(error=error), 413

    @routes.post("/transcribe")
    def transcription():
        request.max_content_length = min(request.max_content_length, MAX_AUDIO_BYTES + 64 * 1024)
        with voice_slot(reqtenant()):
            upload = request.files.get("audio")
            if upload is None:
                abort(400, description="请上传一段录音。")
            audio = upload.stream.read(MAX_AUDIO_BYTES + 1)
            if not audio:
                abort(400, description="录音是空的，请重新录制。")
            if len(audio) > MAX_AUDIO_BYTES:
                abort(413)
            with tempfile.TemporaryDirectory(prefix="trupic-listen-") as tmp:
                if request.form.get("purpose") == "feedback":
                    return jsonify(text=transcribe(audio, Path(tmp), feedback=True))
                return jsonify(text=transcribe(audio, Path(tmp)))

    @routes.post("/prepare")
    def prepare():
        request.max_content_length = min(request.max_content_length, 32 * 1024)
        reqtenant()
        value = request.get_json(silent=True)
        text = value.get("text") if isinstance(value, dict) else None
        if not isinstance(text, str) or not text.strip() or re.search(r"[\x00\ud800-\udfff]", text):
            abort(400, description="请输入需要朗读的文字。")
        text = text.strip()
        if len(text) > MAX_PREPARE_TEXT:
            abort(400, description=f"每次最多准备 {MAX_PREPARE_TEXT} 个字的朗读内容。")
        utterances = split_utterances(text)
        return jsonify(spoken=spoken_text(text), utterances=utterances)

    @routes.get("/status")
    def voice_status():
        reqtenant()
        info = active_tts_info()
        info["cacheEnabled"] = _tts_cache_max_bytes() > 0
        info["dailyLimit"] = _tts_daily_limit()
        return jsonify(info)

    @routes.post("/speak")
    def speech():
        request.max_content_length = min(request.max_content_length, 16 * 1024)
        value = request.get_json(silent=True)
        text = value.get("text") if isinstance(value, dict) else None
        if not isinstance(text, str) or not text.strip() or re.search(r"[\x00\ud800-\udfff]", text):
            abort(400, description="请输入需要朗读的文字。")
        text = text.strip()
        if isinstance(value, dict) and value.get("spoken"):
            text = spoken_text(text)
            if not text:
                abort(400, description="没有可朗读的文字内容。")
        if len(text) > MAX_TEXT:
            abort(400, description=f"每次最多朗读 {MAX_TEXT} 个字，请分段播放。")
        req_emotion = value.get("emotion") if isinstance(value, dict) and isinstance(value.get("emotion"), str) else None
        tenant = reqtenant()
        with voice_slot(tenant), tempfile.TemporaryDirectory(prefix="trupic-speak-") as tmp:
            audio, from_cache = _speak_with_cache(text, Path(tmp), emotion=req_emotion, tenant=tenant)
            resp = Response(audio, mimetype="audio/mpeg")
            resp.headers["X-Trupic-Voice-Cache"] = "hit" if from_cache else "miss"
            return resp

    app.register_blueprint(routes)
