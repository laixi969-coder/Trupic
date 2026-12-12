"""Compare the exported edit package, without reopening the merchant's source media."""

import hashlib
import json
import wave
import zipfile


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _file(archive, name):
    with archive.open(name) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _audio(archive, name, start):
    with archive.open(name) as stream, wave.open(stream, "rb") as audio:
        rate = audio.getframerate()
        prefix = audio.readframes(round(start * rate))
        ending = audio.readframes(audio.getnframes())
        if not prefix or not ending:
            raise ValueError("缺少片尾音轨")
        return hashlib.sha256(prefix).hexdigest(), hashlib.sha256(ending).hexdigest()


def fingerprint(path):
    with zipfile.ZipFile(path) as archive:
        timeline = json.loads(archive.read("timeline.json"))
        shots = timeline["shots"]
        if len(shots) < 2 or timeline["fps"] != 24:
            return None
        style = shots[-1].pop("voiceStyle", None)
        if not style or not shots[-1].get("narration"):
            return None
        start = shots[-1]["startFrame"] / 24
        before, ending = _audio(archive, "voice.wav", start)
        mix, _ = _audio(archive, "soundtrack.wav", start)
        # Syllable timing may follow the last reading. Caption wording must stay fixed.
        captions = [(cue["shotIndex"], cue["text"]) for cue in timeline["captions"]]
        layers = [_file(archive, shot["titleLayer"]) for shot in shots]
        locked = [
            timeline["size"],
            timeline["narrator"],
            shots,
            layers,
            captions,
            before,
            mix,
            _file(archive, "picture.mp4"),
        ]
        return {"locked": _hash(locked), "style": style, "ending": ending}


def comparison(left, right, changes):
    if changes:
        return "活动条件有变"
    if not left or not right:
        return "缺少交付核对记录"
    if not left["asset"] or left["asset"] != right["asset"]:
        return "原图不一致或未记录"
    if not left["facts"] or left["facts"] != right["facts"]:
        return "缺少一致的经营事实"
    if not left["budget"] or left["budget"] != right["budget"]:
        return "计价版本或预算不一致"
    if left["locked"] != right["locked"] or left["copy"] != right["copy"]:
        return "画面、文案或前段声音有变化"
    if left["style"] == right["style"] or left["ending"] == right["ending"]:
        return "未核实片尾读法差异"
    return ""
