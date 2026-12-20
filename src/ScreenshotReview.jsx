import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./ScreenshotReview.css";

// The original never enters the upload queue. Render a flattened image with no original metadata.
export function reviewScreenshot(file) {
  return new Promise(resolve => {
    const host = document.body.appendChild(document.createElement("div"));
    const root = createRoot(host);
    function finish(result) {
      root.unmount();
      host.remove();
      resolve(result);
    }
    root.render(<Review file={file} finish={finish} />);
  });
}

function Review({ file, finish }) {
  const dialog = useRef(), canvas = useRef(), original = useRef(), drag = useRef();
  const [boxes, setBoxes] = useState([]), [ready, setReady] = useState(false);
  const [error, setError] = useState(""), [mode, setMode] = useState("裁剪");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    dialog.current.showModal();
    const image = new Image(), url = URL.createObjectURL(file);
    image.onload = () => {
      original.current = image;
      setReady(true);
    };
    image.onerror = () => setError("无法打开截图，请换一张图片。");
    image.src = url;
    return () => { image.onload = image.onerror = null; URL.revokeObjectURL(url); };
  }, [file]);
  function draw(actions) {
    const c = canvas.current, img = original.current;
    const scale = Math.min(1, 2048 / Math.max(img.width, img.height));
    c.width = Math.max(1, Math.round(img.width * scale));
    c.height = Math.max(1, Math.round(img.height * scale));
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0,0,c.width,c.height);
    ctx.drawImage(img,0,0,c.width,c.height);
    for (const [action,x,y,w,h] of actions) {
      if (action === "裁剪") {
        const area = ctx.getImageData(x,y,w,h);
        c.width = w;
        c.height = h;
        ctx.putImageData(area,0,0);
      } else {
        ctx.fillStyle = "#242424";
        ctx.fillRect(x,y,w,h);
      }
    }
  }
  useEffect(() => { if (ready) draw(boxes); }, [ready, boxes]);
  function point(e) {
    const c = canvas.current, rect = c.getBoundingClientRect();
    const coord = (offset, size, limit) => Math.round(Math.min(1,Math.max(0,offset/size))*limit);
    return [coord(e.clientX-rect.left,rect.width,c.width),coord(e.clientY-rect.top,rect.height,c.height)];
  }
  function select(e) {
    if (!drag.current || busy) return;
    const [x,y] = drag.current, [a,b] = point(e);
    const box = [mode,Math.min(x,a),Math.min(y,b),Math.abs(a-x),Math.abs(b-y)];
    draw(boxes);
    if (e.type === "pointermove") {
      const ctx = canvas.current.getContext("2d");
      ctx.fillStyle = mode === "裁剪" ? "#ff773366" : "#242424";
      ctx.fillRect(...box.slice(1));
      return;
    }
    drag.current = null;
    if (e.type === "pointerup" && box[3] > 2 && box[4] > 2) setBoxes([...boxes,box]);
  }
  function send() {
    setBusy(true);
    canvas.current.toBlob(blob => {
      if (blob) finish(new File([blob],"chat.jpg",{type:blob.type}));
      else { setBusy(false); setError("处理失败，请重新选择截图。"); }
    }, "image/jpeg", 0.92);
  }
  return <dialog className="shot-review" ref={dialog} aria-labelledby="shot-title"
    onCancel={e=>{e.preventDefault(); if(!busy) finish(null);}}>
    <h2 id="shot-title">只保留顾客的问题</h2>
    <p>在图上拖动框选，裁掉无关对话，遮住头像、姓名、电话和地址。确认后下图会上传到素材库，并交给配置的视觉模型处理。</p>
    <div className="shot-tools">
      {["裁剪","遮挡"].map(m=><button key={m} aria-pressed={mode===m} disabled={busy} onClick={()=>setMode(m)}>{m}</button>)}
      <button disabled={!boxes.length || busy} onClick={()=>setBoxes(boxes.slice(0,-1))}>撤销</button>
    </div>
    {error && <p role="alert">{error}</p>}
    <canvas ref={canvas} hidden={!ready} aria-label="处理后的截图预览"
      onPointerDown={e=>{if(!busy && e.isPrimary){e.currentTarget.setPointerCapture(e.pointerId);drag.current=point(e);}}}
      onPointerMove={select} onPointerUp={select} onPointerCancel={select}/>
    <p>不发送输入框中的草稿。也可以取消后直接输入顾客原话。</p>
    <div className="shot-tools">
      <button disabled={busy} onClick={()=>finish(null)}>取消</button>
      <button className="primary" disabled={busy || !ready || !boxes.length} onClick={send}>确认已处理并发送</button>
    </div>
  </dialog>;
}
