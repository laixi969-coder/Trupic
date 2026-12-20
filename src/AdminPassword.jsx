import React, { useEffect, useState } from "react";
import { api, copyText } from "./ui.jsx";

export default function AdminPassword({ config, refresh, tip }) {
  const [currentPassword, setCurrent] = useState("");
  const [newPassword, setNew] = useState("");
  const [confirmPassword, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const [mfa, setMfa] = useState({ enabled: false, remaining: 0 });
  const [mfaPw, setMfaPw] = useState("");
  const [setupData, setSetupData] = useState(null);
  const [totpCode, setTotpCode] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [mfaBusy, setMfaBusy] = useState(false);
  const [mfaErr, setMfaErr] = useState("");

  async function loadMfa() {
    const s = await api("/admin/session");
    setMfa({ enabled: !!s.mfaEnabled, remaining: s.mfaRecoveryRemaining || 0 });
  }
  useEffect(() => {
    loadMfa().catch(() => {});
  }, []);

  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setError(""); setSaved(false);
    if (newPassword !== confirmPassword) { setError("两次输入的新密码不一致。"); return; }
    setBusy(true);
    try {
      await api("/admin/password", "POST", { currentPassword, newPassword, confirmPassword });
      setCurrent(""); setNew(""); setConfirm(""); setSaved(true);
      tip("管理密码已更新，其他管理会话需要重新登录。");
      await refresh();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function beginMfa(event) {
    event.preventDefault();
    if (mfaBusy) return;
    setMfaBusy(true); setMfaErr("");
    try {
      const res = await api("/admin/mfa/setup", "POST", { currentPassword: mfaPw });
      setSetupData(res);
      setMfaPw("");
      tip("已生成两步验证密钥和一次性恢复码，请先妥善保存。");
    } catch (e) { setMfaErr(e.message); }
    finally { setMfaBusy(false); }
  }

  async function confirmMfa(event) {
    event.preventDefault();
    if (mfaBusy) return;
    setMfaBusy(true); setMfaErr("");
    try {
      await api("/admin/mfa/enable", "POST", { code: totpCode });
      setSetupData(null); setTotpCode("");
      await loadMfa();
      tip("两步验证已启用。");
    } catch (e) { setMfaErr(e.message); }
    finally { setMfaBusy(false); }
  }

  async function disableMfa(event) {
    event.preventDefault();
    if (mfaBusy) return;
    setMfaBusy(true); setMfaErr("");
    try {
      await api("/admin/mfa/disable", "POST", {
        currentPassword: mfaPw,
        code: totpCode,
        recoveryCode,
      });
      setMfaPw(""); setTotpCode(""); setRecoveryCode("");
      await loadMfa();
      tip("两步验证已关闭。");
    } catch (e) { setMfaErr(e.message); }
    finally { setMfaBusy(false); }
  }

  return <>
    <section className="admin-password">
      <h2>管理密码</h2>
      <p>管理密码用于运营后台，与商家账号密码分别管理。</p>
      {config.environmentManaged ? <p role="status">当前由启动环境 TRUPIC_ADMIN_KEY 指定。请在启动配置中修改该值并重启服务，页面中的密码设置不会覆盖它。</p> : <>
        <p>{config.customPassword ? "已设置自定义管理密码。" : "当前使用首次启动时生成的初始密钥。可在项目数据目录的 admin.key 文件中查看，默认位置为 .trupic/admin.key。"}</p>
        <form onSubmit={save}>
          <label className="field">当前管理密码<input type="password" autoComplete="current-password" required maxLength={160} value={currentPassword} onChange={(e) => setCurrent(e.target.value)} disabled={busy} /></label>
          <label className="field">新管理密码<input type="password" autoComplete="new-password" required minLength={8} maxLength={160} placeholder="8–160 位，首尾不含空格" value={newPassword} onChange={(e) => setNew(e.target.value)} disabled={busy} /></label>
          <label className="field">再次输入新密码<input type="password" autoComplete="new-password" required minLength={8} maxLength={160} value={confirmPassword} onChange={(e) => setConfirm(e.target.value)} disabled={busy} /></label>
          {error && <p className="error" role="alert">{error}</p>}
          {saved && <p role="status">管理密码已更新。以后请用新密码登录，初始密钥已失效。</p>}
          <button className="primary" disabled={busy}>{busy ? "正在保存…" : "保存管理密码"}</button>
        </form>
        <p className="muted">修改后立即生效，其他已登录的管理会话需要重新登录。</p>
      </>}
    </section>

    <section className="admin-password" style={{ marginTop: 24 }}>
      <h2>两步验证（TOTP MFA）</h2>
      <p>支持标准 6 位动态验证码（Google Authenticator / 1Password / Apple 密码），并提供 8 个一次性离线恢复码用于手机丢失时恢复登录。</p>
      {mfa.enabled ? (
        <>
          <p role="status">当前状态：<b>已启用</b>（剩余 {mfa.remaining} 个一次性恢复码）。</p>
          <form onSubmit={disableMfa}>
            <label className="field">当前管理密码<input type="password" required maxLength={160} value={mfaPw} onChange={(e) => setMfaPw(e.target.value)} disabled={mfaBusy} /></label>
            <label className="field">6 位动态验证码<input inputMode="numeric" maxLength={10} placeholder="或填写下方一次性恢复码" value={totpCode} onChange={(e) => setTotpCode(e.target.value)} disabled={mfaBusy} /></label>
            <label className="field">一次性恢复码（可选）<input maxLength={32} value={recoveryCode} onChange={(e) => setRecoveryCode(e.target.value)} disabled={mfaBusy} /></label>
            {mfaErr && <p className="error" role="alert">{mfaErr}</p>}
            <button className="secondary" disabled={mfaBusy}>{mfaBusy ? "正在处理…" : "关闭两步验证"}</button>
          </form>
        </>
      ) : setupData ? (
        <>
          <p><b>第一步：</b>将以下密钥或链接添加到验证器 App，并把 8 个一次性恢复码离线保存（仅展示这一次）：</p>
          <div className="datarows">
            <div><span>手动密钥</span><code>{setupData.secret}</code></div>
            <div>
              <span>配置链接</span>
              <button type="button" className="secondary" onClick={() => copyText(setupData.otpauthUrl).then(() => tip("已复制 otpauth 链接"))}>复制 otpauth 链接</button>
            </div>
            <div>
              <span>一次性恢复码</span>
              <code>{setupData.recoveryCodes.join("  ")}</code>
            </div>
          </div>
          <form onSubmit={confirmMfa} style={{ marginTop: 12 }}>
            <label className="field">输入验证器生成的 6 位动态验证码
              <input inputMode="numeric" required maxLength={10} value={totpCode} onChange={(e) => setTotpCode(e.target.value)} disabled={mfaBusy} />
            </label>
            {mfaErr && <p className="error" role="alert">{mfaErr}</p>}
            <button className="primary" disabled={mfaBusy}>{mfaBusy ? "正在验证…" : "验证并启用两步验证"}</button>
          </form>
        </>
      ) : (
        <form onSubmit={beginMfa}>
          <label className="field">当前管理密码<input type="password" required maxLength={160} value={mfaPw} onChange={(e) => setMfaPw(e.target.value)} disabled={mfaBusy} /></label>
          {mfaErr && <p className="error" role="alert">{mfaErr}</p>}
          <button className="primary" disabled={mfaBusy}>{mfaBusy ? "正在生成…" : "初始化两步验证"}</button>
        </form>
      )}
    </section>
  </>;
}
