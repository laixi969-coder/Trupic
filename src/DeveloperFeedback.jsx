import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import { Camera, Mic, ThumbsDown, X } from "lucide-react";
import { version } from "../package.json";
import { api, Modal } from "./ui.jsx";
import "./developer-feedback.css";

const categories = ["功能异常", "出品不满意", "使用不方便", "功能建议", "其他"];
const reasons = ["文案太普通", "没有吸引力", "不符合我的行业", "图片不好看", "商品变形、失真", "答非所问", "其他问题"];
const kinds = { poster: "海报", video: "视频", copy: "文案", knowledge_card: "科普图", material_result: "线下物料", consult: "助理回复" };

export const FeedbackContext = createContext(null);
export function Dislike({ work, n, seq, page, title }) {
  const open = useContext(FeedbackContext);
  if (!open || (!work && !seq)) return null;
  return <button type="button" className="feedback-dislike" onClick={() =>
    open({ ref: work ? { work, n } : { seq, page }, title: String(title || "本次结果").slice(0, 40) + (work ? " · 第 " + n + " 版" : page ? " · 第 " + page + " 页" : "") })}>
    <ThumbsDown size={14} />不满意
  </button>;
}

async function prepareImage(file) {
  const source = URL.createObjectURL(file);
  const img = new Image();
  try {
    img.src = source;
    await img.decode();
    const canvas = document.createElement("canvas");
    for (const edge of [1920, 1440, 1080]) {
      const scale = Math.min(1, edge / Math.max(img.width, img.height));
      canvas.width = Math.max(1, Math.round(img.width * scale));
      canvas.height = Math.max(1, Math.round(img.height * scale));
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const data = canvas.toDataURL("image/jpeg", edge === 1920 ? 0.87 : 0.76);
      if (data.startsWith("data:image/jpeg;") && data.length <= 900 * 1024 * 4 / 3) return data;
    }
    throw new Error();
  } finally {
    URL.revokeObjectURL(source);
  }
}

function VoiceInput({ onText, onError, phase, setPhase, disabled }) {
  const pending = useRef(null);
  function stop(cancel = false) {
    const turn = pending.current;
    if (!turn) return;
    if (cancel || !turn.recorder) {
      pending.current = null;
      setPhase("");
    }
    if (turn.recorder?.state === "recording") turn.recorder.stop();
    clearTimeout(turn.timer);
    turn.stream?.getTracks().forEach(t => t.stop());
  }
  useEffect(() => {
    function cancel() { if (document.hidden) stop(true); }
    document.addEventListener("visibilitychange", cancel);
    return () => { document.removeEventListener("visibilitychange", cancel); stop(true); };
  }, []);
  async function start() {
    if (pending.current || disabled) return;
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
      return onError("当前浏览器无法录音，请使用 HTTPS 或输入文字。");
    const turn = {};
    pending.current = turn;
    onError("");
    setPhase("请允许录音");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (pending.current !== turn) return stream.getTracks().forEach(t => t.stop());
      turn.stream = stream;
      const recorder = turn.recorder = new MediaRecorder(stream);
      const chunks = [];
      recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      recorder.onstop = async () => {
        if (pending.current !== turn) return;
        stop();
        setPhase("转文字中…");
        try {
          const form = new FormData();
          form.append("purpose", "feedback");
          form.append("audio", new Blob(chunks, { type: recorder.mimeType }), "speech.webm");
          const result = await api("/agent/voice/transcribe", "POST", form);
          if (!result.text?.trim()) throw new Error("没听清，请再说一次。");
          if (pending.current === turn) onText(result.text.trim());
        } catch (e) {
          if (pending.current === turn) onError(e.message);
        } finally {
          if (pending.current === turn) { pending.current = null; setPhase(""); }
        }
      };
      recorder.start();
      turn.timer = setTimeout(() => stop(), 60000);
      setPhase("松开转文字");
    } catch {
      if (pending.current === turn) { stop(true); onError("无法录音，请检查麦克风权限。"); }
    }
  }
  return <button className="feedback-mic" type="button" disabled={disabled || phase === "转文字中…"}
    onContextMenu={e => e.preventDefault()}
    onPointerDown={e => { if (e.button === 0) { e.currentTarget.setPointerCapture(e.pointerId); start(); } }}
    onPointerUp={() => stop()} onPointerCancel={() => stop(true)}
    onKeyDown={e => { if (e.key === " " && !e.repeat) start(); }}
    onKeyUp={e => { if (e.key === " ") stop(); }}>
    <Mic size={15}/>{phase || "按住说话"}
  </button>;
}

function History({ preview }) {
  const [page, setPage] = useState({ items: [] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  async function load(before) {
    setBusy(true);
    setError("");
    try {
      const next = await api("/feedback" + (before ? "?before=" + before : ""));
      setPage(prev => before ? { ...next, items: [...prev.items, ...next.items] } : next);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  useEffect(() => { load(); }, []);
  return <div className="feedback-history">
    {page.items.map(row => <article key={row.id}>
      <div className="feedback-line"><strong>{row.reason || row.category}</strong><b>{row.status}</b></div>
      <small>{new Date(row.created).toLocaleString("zh-CN")}</small>
      {row.message && <p>{row.message}</p>}
      {row.result && <small>已关联「{row.result.title}」{row.result.n && " · 第 " + row.result.n + " 版"}</small>}
      <div className="feedback-photos">{Array.from({ length: row.photos }, (_, i) => {
        const src = "/api/feedback/" + row.id + "/image/" + i;
        return <button type="button" key={i} onClick={() => preview(src)}><img src={src} loading="lazy" alt={"附件 " + (i+1)} /></button>;
      })}</div>
      {row.reply && <p className="feedback-reply"><strong>开发者回复</strong>{row.reply}</p>}
    </article>)}
    {busy && <p role="status">正在读取…</p>}
    {error && <p role="alert">{error}</p>}
    {!busy && !error && !page.items.length && <p>还没有反馈，提交后可在这里查看进度和回复。</p>}
    {(page.more || error) && <button className="secondary" disabled={busy} onClick={() => load(page.items.at(-1)?.id)}>{error ? "重新加载" : "加载更多"}</button>}
  </div>;
}

export function DeveloperFeedback({ workspace, works, initial, onClose }) {
  const [history, setHistory] = useState(false);
  const [message, setMessage] = useState("");
  const [contact, setContact] = useState("");
  const [category, setCategory] = useState(initial ? "出品不满意" : "其他");
  const [reason, setReason] = useState("");
  const [selection, setSelection] = useState(initial ? "initial" : "");
  const [images, setImages] = useState([]);
  const [preview, setPreview] = useState("");
  const [status, setStatus] = useState("");
  const [voice, setVoice] = useState("");
  const [error, setError] = useState("");
  const picker = useRef(null);
  const sending = status === "sending";
  const busy = sending || status === "preparing" || !!voice;
  const work = works.find(w => w.id === selection);
  const target = selection === "initial" ? initial?.ref : work ? { work: work.id, n: work.current } : null;

  async function addFiles(files) {
    if (!files.length || busy) return;
    if (files.length + images.length > 9) return setError("最多添加 9 张图片，请减少选择。");
    setError("");
    setStatus("preparing");
    try {
      const prepared = [];
      for (const file of files) prepared.push(await prepareImage(file));
      setImages(prev => [...prev, ...prepared]);
    } catch { setError("图片无法读取，请换一张清晰的截图或照片。"); }
    finally { setStatus(""); }
  }
  async function submit(event) {
    event.preventDefault();
    if (busy || (!message.trim() && !reason && !images.length)) return;
    setError("");
    setStatus("sending");
    try {
      await api("/feedback", "POST", { workspace, message: message.trim(), contact: contact.trim(),
        version, category, reason, target, images: images.map(src => src.split(",")[1]) });
      setStatus("sent");
    } catch (e) { setError(e.message); setStatus(""); }
  }
  return <Modal title="向开发者吐槽" className="feedback-modal" onClose={sending ? undefined : preview ? () => setPreview("") : onClose}>
    {preview && <button className="feedback-zoom" aria-label="关闭图片" onClick={() => setPreview("")}><img src={preview} alt="附件预览" /></button>}
    {history ? <>
      <div className="feedback-line"><strong>我的反馈</strong><button className="textbtn" onClick={() => setHistory(false)}>返回吐槽</button></div>
      <History preview={setPreview}/>
    </> : status === "sent" ? <>
      <p role="status">开发者已收到你的意见，谢谢！</p>
      <div className="feedback-line"><button className="textbtn" onClick={() => setHistory(true)}>我的反馈</button>
        <button className="primary" onClick={onClose}>完成</button></div>
    </> : <form className="developer-feedback" onSubmit={submit} onPaste={e => {
      if (e.clipboardData.files.length) { e.preventDefault(); addFiles([...e.clipboardData.files]); }
    }}>
      <div className="feedback-line">
        <select aria-label="问题分类" disabled={busy} value={category} onChange={e => { setCategory(e.target.value); setReason(""); }}>
          {categories.map(k => <option key={k}>{k}</option>)}
        </select>
        <button className="textbtn" type="button" disabled={busy} onClick={() => setHistory(true)}>我的反馈 ›</button>
      </div>
      {category === "出品不满意" && <div className="feedback-reasons">{reasons.map(r =>
        <button key={r} disabled={busy} type="button" aria-pressed={reason === r} onClick={() => setReason(reason === r ? "" : r)}>{r}</button>)}</div>}
      <div className="feedback-writing">
        <textarea rows={4} aria-label="吐槽内容" maxLength={500} value={message} disabled={sending}
          placeholder="哪里不好用？你希望怎么改？" onChange={e => setMessage(e.target.value)} />
        <div className="feedback-line">
          <VoiceInput phase={voice} setPhase={setVoice} disabled={!!status} onError={setError}
            onText={text => setMessage(v => (v + (v ? " " : "") + text).slice(0, 500))} />
          <small>{message.length} / 500</small>
        </div>
      </div>
      <div className="feedback-photos">
        {images.map((src, i) => <div key={i}>
          <button type="button" onClick={() => setPreview(src)}><img src={src} alt={"预览图片 " + (i+1)} /></button>
          <button type="button" disabled={busy} className="feedback-remove" aria-label={"删除图片 " + (i+1)}
            onClick={() => setImages(images.filter((_, j) => j !== i))}><X size={14}/></button></div>)}
        <input ref={picker} hidden type="file" multiple accept="image/*" onChange={e => { addFiles([...e.target.files]); e.target.value = ""; }}/>
        {images.length < 9 && <button type="button" className="feedback-add" disabled={busy} onClick={() => picker.current.click()}>
          <Camera size={19}/>{status === "preparing" ? "处理中…" : "添加图片 " + images.length + "/9"}
        </button>}
      </div>
      <label className="feedback-select">关联作品
        <select value={selection} disabled={busy} onChange={e => setSelection(e.target.value)}>
          <option value="">不关联</option>
          {initial && <option value="initial">{initial.title}</option>}
          {works.filter(w => w.id !== initial?.ref.work || w.current !== initial.ref.n).map(w =>
            <option key={w.id} value={w.id}>{kinds[w.kind]} · {w.title.slice(0, 36)} · 第 {w.current} 版</option>)}
        </select>
      </label>
      <input aria-label="联系方式" maxLength={80} disabled={sending} placeholder="联系方式（选填，微信、手机或邮箱）"
        value={contact} onChange={e => setContact(e.target.value)} />
      <small>请遮挡顾客信息，勿填写密码。会记录行业和版本。{target ? "提交即同意分享所选结果。" : "不附带聊天和作品。"}附件仅本工作空间和开发者可见。</small>
      {error && <p role="alert">{error}</p>}
      <button className="primary" disabled={busy || (!message.trim() && !reason && !images.length)}>
        {sending ? "正在提交…" : "提交吐槽"}
      </button>
    </form>}
  </Modal>;
}
