import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";
import "./developer-feedback.css";

const sources = { web: "网页版", preview: "小程序预览", native: "微信小程序" };
const states = ["待处理", "处理中", "已解决", "暂不采纳"];
const categories = ["功能异常", "出品不满意", "使用不方便", "功能建议", "其他"];
const kinds = { poster: "海报", video: "视频", copy: "文案", knowledge_card: "科普图", material_result: "线下物料", consult: "助理回复" };

function Result({ row: { result, id } }) {
  const url = "/api/admin/feedback/" + id + "/result";
  return <details className="feedback-result">
    <summary>{kinds[result.kind]} · {result.title}{result.n && " · 第 " + result.n + " 版"}</summary>
    <small>出品编号 {result.work || result.seq}</small>
    <small>模型 / 引擎　{result.models.join("、") || "未记录"}</small>
    <small>技能　{result.skills.join("、") || "未记录"}</small>
    {result.text && <p>{result.text}</p>}
    {result.kind === "video" ? <video controls src={url} preload="none" /> :
      (result.kind === "poster" || result.asset) && <a href={url} target="_blank" rel="noreferrer"><img loading="lazy" src={url} alt="查看关联作品"/></a>}
  </details>;
}

function Entry({ row, busy, update }) {
  const [status, setStatus] = useState(row.status);
  const [reply, setReply] = useState(row.reply);
  const [improve, setImprove] = useState(!!row.improve);
  const changed = status !== row.status || reply.trim() !== row.reply || improve !== !!row.improve;
  return <article>
    <div className="feedback-line">
      <strong>{row.category}{row.reason && " · " + row.reason}</strong>
      {row.read_at ? <small>已读</small> : <button className="secondary" disabled={busy}
        onClick={() => update(row.id, null)}>标为已读</button>}
    </div>
    <small>{[sources[row.source] || "其他端", row.version, row.industry, new Date(row.created).toLocaleString("zh-CN")].filter(Boolean).join(" · ")}</small>
    {row.message && <p>{row.message}</p>}
    {!!row.photos && <div className="feedback-photos">{Array.from({ length: row.photos }, (_, i) => {
      const url = "/api/admin/feedback/" + row.id + "/image/" + i;
      return <a key={i} href={url} target="_blank" rel="noreferrer"><img loading="lazy" src={url} alt={"附件 " + (i+1)}/></a>;
    })}</div>}
    {row.contact && <small>用户留下的联系方式　{row.contact}</small>}
    {row.result && <Result row={row} />}
    <div className="feedback-line">
      <select aria-label="处理状态" disabled={busy} value={status} onChange={e => setStatus(e.target.value)}>
        {states.map(s => <option key={s}>{s}</option>)}
      </select>
      <label><input type="checkbox" checked={improve} disabled={busy} onChange={e => setImprove(e.target.checked)} /> 加入改进清单</label>
    </div>
    <textarea aria-label="开发者回复" rows={2} maxLength={1000} value={reply} disabled={busy}
      placeholder="回复将显示在对方的「我的反馈」里" onChange={e => setReply(e.target.value)} />
    <div className="feedback-line">
      <small>{changed ? "有未保存的更改" : row.updated ? "已保存 · " + new Date(row.updated).toLocaleString("zh-CN") : ""}</small>
      <button className="primary" disabled={!changed || busy}
        onClick={() => update(row.id, { status, reply: reply.trim(), improve })}>
        {reply.trim() && reply.trim() !== row.reply ? "保存并回复" : "保存处理结果"}
      </button>
    </div>
  </article>;
}

export function FeedbackInbox() {
  const [page, setPage] = useState({ items: [], unread: 0 });
  const [filters, setFilters] = useState({});
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  async function load(next, before) {
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams(next);
      for (const key of ["from", "until"]) {
        if (next[key]) {
          const date = new Date(next[key] + "T00:00:00");
          if (key === "until") date.setDate(date.getDate() + 1);
          query.set(key, date.toISOString());
        }
      }
      if (before) query.set("before", before);
      const data = await api("/admin/feedback?" + query);
      setFilters(next);
      setPage(prev => before ? { ...data, items: [...prev.items, ...data.items] } : data);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  useEffect(() => { load({}); }, []);
  async function update(id, values) {
    setBusy(true);
    setError("");
    try {
      const result = await api("/admin/feedback/" + id + (values ? "" : "/read"), "POST", values || {});
      setPage(prev => ({
        ...prev, unread: Math.max(0, prev.unread - (prev.items.find(i => i.id === id).read_at ? 0 : 1)),
        items: prev.items.map(i => i.id === id ? { ...i, ...values, ...result } : i)
          .filter(i => !(filters.unread && i.read_at) && (!filters.status || filters.status === i.status) && (!filters.improve || i.improve)),
      }));
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  function change(key, value) { load({ ...filters, [key]: value }); }
  return <section className="formpanel feedback-inbox" aria-busy={busy}>
    <div className="inline">
      <h2>用户吐槽</h2>
      <button className="secondary" disabled={busy} aria-pressed={!filters.unread && !filters.improve} onClick={() => load({})}>全部</button>
      <button className="secondary" disabled={busy} aria-pressed={!!filters.unread} onClick={() => load({ unread: "1" })}>未读（{page.unread}）</button>
      <button className="secondary" disabled={busy} aria-pressed={!!filters.improve} onClick={() => load({ improve: "1" })}>改进清单</button>
      <button className="textbtn" disabled={busy} onClick={() => load(filters)}>刷新</button>
    </div>
    <div className="feedback-filters">
      {[["category", "分类", categories], ["status", "状态", states], ["industry", "行业", page.industries],
        ["version", "版本", page.versions]].map(([key, title, options]) =>
        <select key={key} aria-label={title} disabled={busy} value={filters[key] || ""} onChange={e => change(key, e.target.value)}>
          <option value="">全部{title}</option>
          {options?.map(item => <option key={item}>{item}</option>)}
        </select>)}
      <label>从<input type="date" disabled={busy} value={filters.from || ""} max={filters.until} onChange={e => change("from", e.target.value)}/></label>
      <label>至<input type="date" disabled={busy} value={filters.until || ""} min={filters.from} onChange={e => change("until", e.target.value)}/></label>
    </div>
    {filters.topic ? <button className="textbtn" disabled={busy} onClick={() => change("topic", "")}>取消筛选「{filters.topic}」 ×</button>
      : !!page.frequent?.length && <div className="feedback-reasons"><b>高频问题</b>{page.frequent.map(row =>
        <button disabled={busy} key={row.topic} onClick={() => change("topic", row.topic)}>{row.topic} · {row.total}</button>)}</div>}
    {error && <p role="alert">{error}</p>}
    {page.items.map(row => <Entry key={row.id} row={row} busy={busy} update={update} />)}
    {busy && <p role="status">正在更新…</p>}
    {!busy && !error && !page.items.length && !page.more && <p>{filters.unread ? "没有未读吐槽" : "暂无符合条件的吐槽"}</p>}
    {page.more && <button className="secondary" disabled={busy} onClick={() => load(filters, page.before)}>加载更多</button>}
  </section>;
}
