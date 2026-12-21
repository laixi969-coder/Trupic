import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Modal } from "./ui.jsx";

export function PhotoSource({ asset, cutout, onSelect, busy }) {
  const [preview, setPreview] = useState("");
  if (asset.file !== "subject.png" || !asset.url) return null;
  return (
    <>
      <button type="button" className="textbtn" disabled={!!busy}
        onClick={() => cutout ? onSelect(false) : setPreview(asset.id)}>
        {cutout ? "改用原图" : "核对抠图"}
      </button>
      {preview === asset.id && createPortal(
        <Modal title="核对抠图" onClose={() => setPreview("")}>
          <PhotoComparison asset={asset} onSelect={value => {
            setPreview("");
            onSelect(value);
          }} />
        </Modal>, document.body,
      )}
    </>
  );
}

function PhotoComparison({ asset, onSelect }) {
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <div className="source-review">
      <div className="source-pair">
        <figure><img src={asset.original} alt="商家原图" /><figcaption>原图</figcaption></figure>
        <figure><img src={asset.url} alt="透明背景的商品主体"
          onLoad={() => setReady(true)} onError={() => setFailed(true)} /><figcaption>抠图</figcaption></figure>
      </div>
      <p>{failed ? "抠图加载失败，请使用原图。" : "请核对商品边缘、包装文字和标识是否完整。"}</p>
      <div className="source-pair">
        <button type="button" className="secondary" onClick={() => onSelect(false)}>保留原图</button>
        <button type="button" className="primary" disabled={!ready || failed} onClick={() => onSelect(true)}>确认用抠图</button>
      </div>
    </div>
  );
}
