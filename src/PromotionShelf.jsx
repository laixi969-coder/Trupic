import React, { useEffect, useState } from "react";
import { api } from "./ui.jsx";
import "./promotion-shelf.css";

function Review({ file, archive, saved }) {
  const previous = file.review;
  const [draft, edit] = useState(previous?.outcome || "");
  const [due, schedule] = useState(previous?.due || archive.suggestedDue);
  const [busy, setBusy] = useState(false);
  const [error, showError] = useState("");
  async function save(later) {
    if (busy) return;
    setBusy(true);
    try {
      saved(await api("/agent/promotions", "POST", {
        workspace: archive.workspace, source: file.source, revision: previous?.revision,
        due, outcome: later ? "" : draft.trim(),
      }));
    } catch (e) {
      showError(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!archive.canReview || previous?.status === "已结束") return null;
  return <details className="promotion-review">
    <summary>{previous?.outcome ? "已记录 · " + previous.outcome : previous ? "已约复盘 · " + previous.due.replace("T"," ") : "记效果或约个提醒"}</summary>
    <label>{archive.question}
      <textarea rows={2} maxLength={150} placeholder="填实际结果和下次想保留的做法，仅自己可见" value={draft} onChange={e=>edit(e.target.value)}/>
    </label>
    <button type="button" className="primary" disabled={busy || !draft.trim()} onClick={()=>save(false)}>保存结果</button>
    {!previous?.outcome && <label>也可以稍后再记
      <input type="datetime-local" value={due} onChange={e=>schedule(e.target.value)}/>
      <button type="button" className="secondary" disabled={busy || !due || !!draft.trim()} onClick={()=>save(true)}>加入经营待办</button>
    </label>}
    {error && <p role="alert">{error}</p>}
  </details>;
}

export default function PromotionShelf({ workspace, works, onOpen, onSaved, onChat }) {
  const [archive, setArchive] = useState(null);
  const [error, showError] = useState("");
  const [search, setSearch] = useState("");
  const [notice, notify] = useState("");
  const revision = works.map(w=>w.id+"."+w.current).join("|");
  useEffect(() => {
    let active = true;
    showError("");
    api("/agent/promotions").then(data => {
      if (active && data.workspace === workspace) setArchive(data);
    }).catch(e=>{if (active) showError(e.message);});
    return () => {active = false;};
  }, [workspace, revision]);
  if (error) return <p role="alert">{error}</p>;
  if (!archive?.groups.length || archive.workspace !== workspace) return null;
  const matches = archive.groups.filter(group =>
    [group.title, ...group.items.flatMap(f=>[f.title,f.kind,f.review?.outcome])].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  return <details className="promotion-shelf">
    <summary>按活动找作品 <small>科普图、印刷文件和效果记录</small></summary>
    <input type="search" aria-label="筛选活动作品" value={search} placeholder="搜活动、作品、上次的结果" onChange={e=>setSearch(e.target.value)}/>
    {notice && <p role="status">{notice}</p>}
    {!matches.length && <p>最近的活动里没有匹配项。</p>}
    <div className="promotion-list">{matches.map(group=>
      <section key={group.key}>
        <h3>{group.title}</h3>
        {group.conversation && <button type="button" className="textbtn" onClick={()=>onChat(group.conversation)}>回到原对话核对或改稿</button>}
        {group.checkOffers && <p className="offer-check">同一对话里有不同金额或折扣，请核对后再使用。原稿未改动。</p>}
        {group.items.map(f=><div className="promotion-file" key={f.source}>
          {f.sourceLabel && <small className="visual-credit">{f.sourceLabel}</small>}
          {group.checkOffers && f.offerText && <b className="offer-check">{f.offerText}</b>}
          {f.work ? <button className="textbtn" type="button" onClick={()=>onOpen(f.work)}>{f.kind} · {f.title} · V{f.version}</button> :
            <><b>{f.kind} · {f.title}</b>
              <div className="promotion-pages">{f.images?.map((src,i)=>
                <a key={src} href={src} target="_blank" rel="noreferrer"><img src={src} loading="lazy" alt={f.title+" 第"+(i+1)+"页"}/></a>)}</div>
              {f.pdf && <a href={f.pdf} download>下载印刷 PDF</a>}
            </>}
          <Review key={f.review?.revision || 0} file={f} archive={archive} saved={data=>{
            setArchive(data);
            notify("已保存到本店。");
            onSaved?.().catch(() => notify("已保存，重新打开首页可查看最新待办。"));
          }}/>
        </div>)}
      </section>)}</div>
  </details>;
}
