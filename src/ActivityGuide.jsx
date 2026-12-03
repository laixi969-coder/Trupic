import React, {useState} from "react";
import {api, Modal} from "./ui.jsx";
import template from "../server/data/activity_guide.json";
import "./activity-guide.css";

const cover = "/designs/monthly-guide.webp";
export function ActivityGuide() {
  const [open,setOpen] = useState(false);
  const [draft,setDraft] = useState(() => Object.fromEntries(template.fields.map(([key]) => [key,template[key]])));
  const [png,setPng] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  function change(key,value) {
    setDraft(previous => ({...previous,[key]:value}));
    setPng("");
    setError("");
  }
  async function upload(key,file) {
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("image",file);
      change(key,(await api("/assets","POST",form)).id);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function render() {
    setBusy(true); setError("");
    try { setPng("data:image/png;base64,"+(await api("/activity-guide","POST",draft)).png); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <>
    <button type="button" className="activity-entry" onClick={()=>setOpen(true)}>
      <img src={cover} alt="" /><span><strong>横版活动导览</strong><small>双语标题 · 编号注解 · 16:9</small></span>
    </button>
    {open && <Modal title="横版活动导览" wide onClose={()=>setOpen(false)}>
      <div className="activity-editor"><div><img src={png || cover} alt={png ? "本次排版" : "活动导览样张"} /><small>{png ? "本次排版" : "版式示例"}</small></div>
      <fieldset disabled={busy}>
        {template.fields.map(([key,label,max])=><label key={key}>{label}<textarea rows={key==="notes"?4:key==="english"?2:1} maxLength={max} value={draft[key]} onChange={e=>change(key,e.target.value)}/></label>)}
        {[["photo","替换横版背景"],["qr","上传活动码"]].map(([key,label])=><div key={key}><label>{label}<input type="file" accept="image/*" onChange={e=>upload(key,e.target.files?.[0])}/></label>{draft[key] && <button type="button" onClick={()=>change(key,"")}>移除素材</button>}</div>)}
        {error && <p role="alert">{error}</p>}
        <button className="primary" onClick={render}>{busy?"处理中…":"生成横版海报"}</button>
        {png && <a download="活动导览.png" href={png}>下载 PNG</a>}
      </fieldset></div>
    </Modal>}
  </>;
}
