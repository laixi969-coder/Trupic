import React, {useState} from "react";
import {api, Modal} from "./ui.jsx";
import landscape from "../server/data/activity_guide.json";
import portraits from "../server/data/portrait_templates.json";
import "./activity-guide.css";

const templates = {"monthly-guide":{...landscape,name:"横版活动导览"},...portraits};
export function ActivityGuide() {
  const [selected,select] = useState("");
  return <>
    <div className="guide-catalog">{Object.entries(templates).map(([id,t])=>
      <button type="button" className={"activity-entry "+(id==="monthly-guide"?"wide":"portrait")} key={id} onClick={()=>select(id)}>
        <img src={"/designs/"+id+".webp"} alt="" /><strong>{t.name}</strong>
      </button>)}</div>
    {selected && <GuideEditor key={selected} id={selected} onClose={()=>select("")}/>}
  </>;
}

function GuideEditor({id,onClose}) {
  const template = templates[id];
  const cover = "/designs/"+id+".webp";
  const portrait = id !== "monthly-guide";
  const endpoint = portrait ? "/portrait-templates/"+id : "/activity-guide";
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
    try { setPng("data:image/png;base64,"+(await api(endpoint,"POST",draft)).png); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <Modal title={template.name} wide onClose={onClose}>
      <div className="activity-editor"><div><img src={png || cover} alt={png ? "本次排版" : "活动导览样张"} /><small>{png ? "本次排版" : "版式示例"}</small></div>
      <fieldset disabled={busy}>
        {template.fields.map(([key,label,max])=><label key={key}>{label}<textarea rows={key==="notes"?4:key==="english"?2:1} maxLength={max} value={draft[key]} onChange={e=>change(key,e.target.value)}/></label>)}
        {(portrait ? [["photo","替换整张竖版背景"]] : [["photo","替换横版背景"],["qr","上传活动码"]]).map(([key,label])=><div key={key}><label>{label}<input type="file" accept="image/*" onChange={e=>upload(key,e.target.files?.[0])}/></label>{draft[key] && <button type="button" onClick={()=>change(key,"")}>移除素材</button>}</div>)}
        {error && <p role="alert">{error}</p>}
        <button className="primary" onClick={render}>{busy?"处理中…":portrait?"生成竖版海报":"生成横版海报"}</button>
        {png && <a download={template.name+".png"} href={png}>下载 PNG</a>}
      </fieldset></div>
    </Modal>;
}
