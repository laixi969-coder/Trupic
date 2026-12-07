import React from "react";
import { api } from "./ui.jsx";
import "./reference-style.css";

export default function ReferenceStylePicker({ assets, references = [], onChange, brief = "", onBrief, busy, perform, refresh }) {
  const saved = assets.filter(asset => asset.styleProfile);
  const id = references.find(ref => ref.role === "style")?.id || "";
  const selected = saved.find(asset => asset.id === id);
  const select = id => onChange(id ? [{ id, role: "style", authorized: true }] : []);

  const styledBrief = brief.trim().replace(/([^。！？；])$/, "$1。") + "使用像素拼贴风格。";

  async function upload(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    await perform("upload", async () => {
      const form = new FormData();
      form.append("image", file);
      form.append("purpose", "style");
      form.append("authorized", "true");
      const asset = await api("/assets", "POST", form);
      await refresh();
      select(asset.id);
    });
  }

  return <details className="reference-style">
    <summary>海报风格参考{selected && <span> · {selected.name}</span>}</summary>
    {onBrief && <button type="button" disabled={!!busy || brief.includes("使用像素拼贴风格。") || styledBrief.length > 1200}
      onClick={() => onBrief(styledBrief)}>加入像素拼贴风格</button>}
    <p>沿用参考图的配色和留白，商品与文案取自本次创作。</p>
    {!!references.length && !id && <p>选用后会替换当前的配色与构图参考。</p>}
    {id && !selected && <button type="button" disabled={!!busy} onClick={() => select("")}>移除已失效的风格参考</button>}
    <label>上传我有权使用的参考图
      <input type="file" accept="image/jpeg,image/png,image/webp" disabled={!!busy} onChange={upload} />
    </label>
    {!!saved.length && <label>复用已存风格
      <select value={id} disabled={!!busy} onChange={e => select(e.target.value)}>
        <option value="">不使用风格参考</option>
        {saved.map(asset => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
      </select>
    </label>}
    {selected && <div className="reference-swatches" aria-label="参考图色板">
      {selected.styleProfile.palette.map(s => <span key={s.hex}><i style={{backgroundColor:s.hex}} />{s.hex} · {s.percent}%</span>)}
    </div>}
  </details>;
}
