import React, { useEffect, useState } from "react";
import { api, Modal } from "./ui.jsx";

const PRESET_COLORS = ["#315744", "#bb4115", "#1f3a5f", "#6b3e26", "#222222", "#8b2635"];

export default function StoreAssetsModal({
  assets = [],
  profileName = "",
  pickMode = false,
  onPickAsset,
  onRefresh,
  onClose,
  tip,
}) {
  const [brand, setBrand] = useState({
    name: profileName || "",
    color: "#315744",
    logo: "",
    font: "",
    address: "",
    hours: "",
    contact: "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const productAssets = assets.filter((a) => !a.styleProfile);

  useEffect(() => {
    let active = true;
    if (!pickMode) {
      api("/brand-kit")
        .then((kit) => {
          if (active && kit) {
            setBrand((b) => ({ ...b, ...kit, name: kit.name || profileName || "" }));
          }
        })
        .catch(() => {});
    }
    return () => {
      active = false;
    };
  }, [pickMode, profileName]);

  async function saveBrand(e) {
    e.preventDefault();
    if (!brand.name.trim()) return setError("请填写品牌或门店名称。");
    setBusy(true);
    setError("");
    try {
      const saved = await api("/brand-kit", "POST", brand);
      setBrand((b) => ({ ...b, ...saved }));
      tip?.("品牌规范已保存");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function uploadAsset(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const fd = new FormData();
      fd.append("image", file);
      const uploaded = await api("/assets", "POST", fd);
      await onRefresh?.();
      tip?.("已存入本店素材库");
      if (pickMode && onPickAsset) {
        onPickAsset(uploaded);
        onClose();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={pickMode ? "从本店素材库选图" : "店铺资产与品牌规范"} onClose={onClose}>
      <div className="store-assets-modal">
        {error && <p role="alert" className="error">{error}</p>}

        {!pickMode && (
          <form className="store-brand-form" onSubmit={saveBrand}>
            <h3>品牌规范</h3>
            <label>
              品牌 / 门店名称
              <input
                maxLength={60}
                value={brand.name}
                onChange={(e) => setBrand({ ...brand, name: e.target.value })}
                placeholder="比如：山涧茶事"
              />
            </label>
            <div className="store-color-row">
              {PRESET_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  aria-label={c}
                  className={"store-color-dot" + (brand.color === c ? " active" : "")}
                  style={{ background: c }}
                  onClick={() => setBrand({ ...brand, color: c })}
                />
              ))}
              <input
                type="color"
                aria-label="自定义品牌色"
                value={brand.color}
                onChange={(e) => setBrand({ ...brand, color: e.target.value })}
              />
            </div>
            <label>
              门店地址（选填）
              <input
                maxLength={100}
                value={brand.address || ""}
                onChange={(e) => setBrand({ ...brand, address: e.target.value })}
                placeholder="如：文一路 88 号一楼"
              />
            </label>
            <label>
              营业时间 / 联系方式（选填）
              <input
                maxLength={100}
                value={brand.hours || ""}
                onChange={(e) => setBrand({ ...brand, hours: e.target.value })}
                placeholder="如：10:00–21:30 · 微信同号"
              />
            </label>
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "保存中…" : "保存品牌规范"}
            </button>
          </form>
        )}

        <div className="store-assets-head">
          <h3>本店商品实拍（{productAssets.length}）</h3>
          <label className="secondary store-upload-label">
            传新实拍
            <input type="file" accept="image/*" hidden disabled={busy} onChange={uploadAsset} />
          </label>
        </div>

        {productAssets.length === 0 ? (
          <p className="note">还没有保存的商品实拍。上传一次后，做海报、视频和印刷物料都能直接选用。</p>
        ) : (
          <div className="store-assets-grid">
            {productAssets.map((a) => (
              <div key={a.id} className="store-asset-card">
                <img src={a.original || a.url} alt={a.name || "商品实拍"} />
                <div className="store-asset-name">{a.name || "商品实拍"}</div>
                <div className="store-asset-actions">
                  {onPickAsset && (
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        onPickAsset(a);
                        onClose();
                      }}
                    >
                      {pickMode ? "选这张" : "用来做图"}
                    </button>
                  )}
                  {!pickMode && (
                    <button
                      type="button"
                      className="textbtn"
                      onClick={() => setBrand((b) => ({ ...b, logo: b.logo === a.id ? "" : a.id }))}
                    >
                      {brand.logo === a.id ? "✓ 当前 Logo" : "设为 Logo"}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
