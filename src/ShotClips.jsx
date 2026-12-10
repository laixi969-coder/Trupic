import React, { useState } from "react";
import { api } from "./ui.jsx";

export function clipInputs(clips = []) {
  return clips.map(({ id, shot, start }) => ({ id, shot, start: Number(start || 0) }));
}

export default function ShotClips({ clips = [], onChange, duration = 15, busy, perform, expanded = false }) {
  const [selectedShot, select] = useState(2);
  const count = duration === 45 ? 7 : duration === 30 ? 5 : 3;
  const countShown = Math.max(count, ...clips.map((clip) => clip.shot));
  const shot = Math.min(selectedShot, countShown);
  const current = clips.find((clip) => clip.shot === shot);
  const others = clips.filter((clip) => clip.shot !== shot);

  async function upload(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    await perform("upload", async () => {
      if (file.size >= 12 * 1024 * 1024) throw new Error("请选择小于 12 MB 的实拍视频。");
      const body = new FormData();
      body.append("video", file);
      body.append("use", "include-in-film");
      const clip = await api("/film-clips", "POST", body);
      onChange([...others, { ...clip, shot, start: 0 }]);
    });
  }

  return <details className="brief-facts shot-clips" open={expanded || undefined}>
    <summary>实拍分镜{clips.length > 0 && `（已选 ${clips.length} 镜）`}</summary>
    <label className="field">剪入镜头<select aria-label="剪入镜头" value={shot}
      onChange={(event) => select(Number(event.target.value))} disabled={!!busy}>
      {Array.from({ length: countShown }, (_, i) => i + 1).map((n) => <option key={n} value={n}>
        第 {n} 镜 · {clips.find((clip) => clip.shot === n)?.name || "原有画面"}{n > count && "（超出当前时长）"}
      </option>)}
    </select></label>
    <label className="field">{current ? "更换" : "上传"}我有权剪入成片的实拍
      <input type="file" accept="video/mp4,video/quicktime" onChange={upload} disabled={!!busy || shot > count} />
    </label>
    {current && <div>
      <small>{current.name}{Number.isFinite(current.duration) && ` · ${current.duration.toFixed(2)} 秒`}</small>
      <label className="field">从原片第几秒开始<input type="number" min="0" step="0.01" value={current.start ?? 0}
        disabled={!!busy} onChange={(event) => onChange([...others, { ...current, start: event.target.value }])} /></label>
      <button type="button" className="textbtn" disabled={!!busy} onClick={() => onChange(others)}>移除本镜实拍</button>
    </div>}
    <small>MP4 或 MOV，小于 12 MB。实拍取画面，沿用短片音轨。片段较短时接回本镜原有画面。</small>
  </details>;
}
