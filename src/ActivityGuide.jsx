import React, {useState} from "react";
import {api, Modal} from "./ui.jsx";
import landscape from "../server/data/activity_guide.json";
import portraits from "../server/data/portrait_templates.json";
import "./activity-guide.css";

const PHOTO_FILTERS = [
  ["auto", "模板默认"],
  ["none", "保留原色"],
  ["warm_fresh", "美食增鲜"],
  ["bw_contrast", "黑白高对比"],
];
const TEMPLATE_GROUPS = ["全部", "餐饮茶饮", "促销价签", "活动快闪", "品牌画报", "社交爆款"];
const templates = {"monthly-guide":{...landscape,name:"横版活动导览",group:"活动快闪"},...portraits};
export function ActivityGuide() {
  const [selected,select] = useState("");
  const [group,setGroup] = useState("全部");
  const entries = Object.entries(templates).filter(([,t]) => group === "全部" || (t.group || "品牌画报") === group);
  return <>
    <div className="theme-strip" style={{margin:"10px 0 4px"}}>
      <div>{TEMPLATE_GROUPS.map(g => <button type="button" key={g} className={"theme-pill"+(group===g?" active":"")} onClick={()=>setGroup(g)}>{g}{g==="全部"?` (${Object.keys(templates).length})`:""}</button>)}</div>
    </div>
    <div className="guide-catalog">{entries.map(([id,t])=>
      <button type="button" className={"activity-entry "+(id==="monthly-guide"?"wide":"portrait")} key={id} onClick={()=>select(id)}>
        <img src={"/designs/"+id+".webp"} alt="" />
        <span><strong>{t.name}</strong>{t.tag && <small>{t.tag}</small>}</span>
      </button>)}</div>
    {selected && <GuideEditor key={selected} id={selected} onClose={()=>select("")}/>}
  </>;
}

function GuideEditor({id,onClose}) {
  const template = templates[id];
  const cover = "/designs/"+id+".webp";
  const portrait = id !== "monthly-guide";
  const endpoint = portrait ? "/portrait-templates/"+id : "/activity-guide";
  const [draft,setDraft] = useState(() => ({
    ...Object.fromEntries(template.fields.map(([key]) => [key,template[key]])),
    ...(template.themes?.length ? {theme: template.themes[0].id} : {}),
  }));
  const [png,setPng] = useState("");
  const [reversed,setReversed] = useState(null);
  const [copyBrief,setCopyBrief] = useState("");
  const [copyNote,setCopyNote] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  function change(key,value) {
    setDraft(previous => ({...previous,[key]:value}));
    setPng("");
    setError("");
  }
  async function writeCopy() {
    if (!copyBrief.trim()) { setError("请先用一句话说明商品、卖点或活动信息。"); return; }
    setBusy(true); setError("");
    try {
      const res = await api(`/portrait-templates/${id}/write-copy`, "POST", {brief: copyBrief});
      setDraft(previous => ({...previous, ...res.fields}));
      setCopyNote(`已按 ${res.skill.name}（${res.archetype}）生成全套槽位文案`);
      setPng("");
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function upload(key,file) {
    if (!file) return;
    setBusy(true); setError("");
    try {
      const form = new FormData();
      form.append("image",file);
      change(key,(await api("/assets","POST",form)).id);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function reverseFromRef(file) {
    if (!file) return;
    setBusy(true); setError("");
    try {
      const form = new FormData();
      form.append("image",file);
      const asset = await api("/assets","POST",form);
      const res = await api("/portrait-templates/reverse","POST",{reference: asset.id, ...(draft.photo ? {photo: draft.photo} : {})});
      setReversed(res);
      setDraft(previous => ({...previous, theme: "", tokens: res.tokens}));
      setPng("data:image/png;base64,"+res.png);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function render() {
    setBusy(true); setError("");
    try { setPng("data:image/png;base64,"+(await api(endpoint,"POST",draft)).png); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  const activeJson = reversed ? reversed.template : (portrait ? {
    version: template.version || 1,
    canvas: template.canvas,
    tokens: draft.tokens || (template.themes?.find(t => t.id === draft.theme)?.tokens) || template.tokens,
    surface: template.surface,
    layers: template.layers,
  } : null);
  return <Modal title={template.name} wide onClose={onClose}>
      <div className="activity-editor">
        <div>
          <img src={png || cover} alt={png ? "本次排版" : "活动导览样张"} />
          <small>{reversed ? `已反推：${reversed.styleName}（主强调色 ${reversed.analysis.accent}）` : png ? "本次排版" : "版式示例"}</small>
          {activeJson && <details className="guide-json"><summary>查看模板 JSON</summary><pre>{JSON.stringify(activeJson, null, 2)}</pre></details>}
        </div>
      <fieldset disabled={busy}>
        {portrait && <div className="copy-skill-box">
          <label>文案 Skill 一键写全套字段<input type="text" placeholder="例如：抹茶拿铁上新，第二杯半价，周末门店同步" value={copyBrief} onChange={e=>setCopyBrief(e.target.value)}/></label>
          <button type="button" onClick={writeCopy}>{busy?"写稿中…":"按文案 Skill 写全套文案"}</button>
          {copyNote && <small>{copyNote}</small>}
        </div>}
        {portrait && template.themes?.length > 0 && <div className="theme-strip">
          <span>配色主题</span>
          <div>{template.themes.map(t => {
            const swatch = t.tokens.accent || t.tokens.duotone_dark || t.tokens.ink;
            const active = !draft.tokens && draft.theme === t.id;
            return <button type="button" key={t.id} className={"theme-pill"+(active?" active":"")} onClick={()=>{setReversed(null); setDraft(p=>({...p, theme:t.id, tokens:undefined})); setPng("");}}>
              <i style={{background:swatch}}/>{t.name}
            </button>;
          })}</div>
        </div>}
        {portrait && <div className="theme-strip">
          <span>主图质感</span>
          <div>{PHOTO_FILTERS.map(([val, label]) => <button type="button" key={val} className={"theme-pill"+((draft.photoFilter || "auto")===val?" active":"")} onClick={()=>change("photoFilter", val)}>{label}</button>)}</div>
        </div>}
        {template.fields.map(([key,label,max])=><label key={key}>{label}<textarea rows={key==="notes"?4:key==="english"||key==="title"?2:1} maxLength={max} value={draft[key]} onChange={e=>change(key,e.target.value)}/></label>)}
        {(portrait ? [["photo","替换竖版主图/背景"]] : [["photo","替换横版背景"],["qr","上传活动码"]]).map(([key,label])=><div key={key}><label>{label}<input type="file" accept="image/*" onChange={e=>upload(key,e.target.files?.[0])}/></label>{draft[key] && <button type="button" onClick={()=>change(key,"")}>移除素材</button>}</div>)}
        {portrait && <div><label>上传参考海报反推 JSON 配色<input type="file" accept="image/*" onChange={e=>reverseFromRef(e.target.files?.[0])}/></label>{reversed && <button type="button" onClick={()=>{setReversed(null); setDraft(p=>({...p, tokens:undefined, theme:template.themes?.[0]?.id||""})); setPng("");}}>还原默认色板</button>}</div>}
        {error && <p role="alert">{error}</p>}
        <button className="primary" onClick={render}>{busy?"处理中…":portrait?"生成竖版海报":"生成横版海报"}</button>
        {png && <a download={template.name+".png"} href={png}>下载 PNG</a>}
      </fieldset></div>
    </Modal>;
}
