import React from "react";
import { Copy, Download } from "lucide-react";
import { copyText } from "./ui.jsx";
import "./design-review.css";

export default function DesignReview({ card, tip }) {
  const { sections, states, checks, layout, svg } = card.design;
  const art = svg && "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  const json = layout && JSON.stringify(layout, null, 2);
  const copy = async () => {
    const lines = [
      ...sections.map(([label, value]) => label + "\n" + value),
      ...(states || []).map(s => [s.name, s.trigger, s.button, s.repeat, s.focus].join(" · ")),
      ...(checks || []).map(([label, value]) => label + "\n" + value),
    ];
    const copied = await copyText(lines.join("\n\n"));
    tip?.(copied ? "已复制检查结果" : "请选中文字复制");
  };
  const notes = (parts) => parts.map(([label, value], i) => (
    <div className="design-note" key={i}><b>{label}</b><p>{value}</p></div>
  ));
  return (
    <article className="da-card design-review">
      <header className="da-card-head">
        <span className="da-badge">{card.source === "vision" ? "看图审查" : card.source === "model" ? "设计建议" : "本地校样"}</span>
        <span className="da-free-tag">0 制作积分</span>
      </header>
      <h3 className="da-card-title">{card.title}</h3>
      {notes(sections)}
      {states && (
        <section aria-label="状态表">
          <h4>状态表 · 建议方案</h4>
          <ol>
            {states.map(s => (
              <li key={s.name}>
                <div><b>{s.name}</b><span>「{s.button}」</span></div>
                <p>{s.trigger} · {s.repeat}</p>
                <p>{s.focus}</p>
              </li>
            ))}
          </ol>
        </section>
      )}
      {checks && notes(checks)}
      {art ? (
        <>
          <img className="proof-sheet" src={art} alt={layout.layers.map(l => l.text).join(" ")} />
          <div className="proof-actions">
            <a className="da-primary-btn" download="文字排样.svg" href={art}><Download size={15} />下载 SVG</a>
            <a download="文字图层.json" href={"data:application/json;charset=utf-8," + encodeURIComponent(json)}>下载图层 JSON</a>
          </div>
        </>
      ) : (
        <button className="practice-link" onClick={copy}><Copy size={15} />复制检查结果</button>
      )}
    </article>
  );
}
