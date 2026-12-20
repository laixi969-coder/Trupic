import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import Admin from "../src/Admin.jsx";
import { api, Brand } from "../src/ui.jsx";
import "../src/style.css";
import "./style.css";

const roles = { superuser: "超级管理员", operations: "运营", finance: "财务", support: "客服" };

function Console() {
  const [session, setSession] = useState(null);
  const [staff, setStaff] = useState(false);
  const [needMfa, setNeedMfa] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function refresh() {
    try {
      setSession(await api("/admin/session"));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => {
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  useEffect(() => {
    if (!notice) return;
    const timeout = setTimeout(() => setNotice(""), 3000);
    return () => clearTimeout(timeout);
  }, [notice]);

  async function signIn(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setError("");
    try {
      setSession(await api("/admin/login", "POST", values));
      setNeedMfa(false);
    } catch (e) {
      if (e.mfaRequired) setNeedMfa(true);
      setError(e.message);
    } finally {
      setPending(false);
    }
  }
  async function signOut() {
    setPending(true);
    try {
      await api("/admin/logout", "POST", {});
      setSession({ authenticated: false, adminEmailRequired: session.adminEmailRequired });
      setError("");
      setNotice("");
    } catch (e) {
      setError(e.message);
    } finally {
      setPending(false);
    }
  }

  if (!session) return <main className="ops-login"><Brand />
    <p role="status">{error || "正在验证后台会话…"}</p>
    {error && <button onClick={refresh}>重新连接</button>}</main>;
  if (!session.authenticated) return <main className="ops-login">
    <Brand /><h1>登录运营后台</h1>
    <div className="ops-choices">{["超级管理员", "员工"].map((name, index) =>
      <button key={name} aria-pressed={staff === Boolean(index)} onClick={() => {
        setStaff(Boolean(index)); setNeedMfa(false); setError("");
      }}>{name}</button>)}</div>
    <form key={String(staff)} onSubmit={signIn}>
      {staff && <label className="field">员工账号<input autoComplete="username" name="login" required /></label>}
      {!staff && session.adminEmailRequired && <label className="field">管理员邮箱
        <input type="email" autoComplete="username" name="email" maxLength={254} required />
      </label>}
      <label className="field">{staff ? "账号密码" : "管理密码"}<input name="password" type="password"
        autoComplete="current-password" required /></label>
      {needMfa && <>
        <label className="field">两步动态验证码（6 位）
          <input name="totp" inputMode="numeric" autoComplete="one-time-code" maxLength={10} placeholder="验证器 6 位数字" />
        </label>
        <label className="field">或一次性恢复码（丢失手机时使用）
          <input name="recoveryCode" maxLength={32} placeholder="如 AB12-CD34" />
        </label>
      </>}
      {error && <p role="alert" className="error">{error}</p>}
      <button className="primary full" disabled={pending}>{pending ? "正在登录…" : "登录"}</button>
    </form></main>;
  return <div className="ops-shell">
    <header className="ops-bar"><Brand /><div>{roles[session.role]}
      <button className="secondary" onClick={signOut} disabled={pending}>退出后台</button></div></header>
    {error && <p role="alert" className="error">{error}</p>}
    <main><Admin key={session.role} superuser={session.superuser} tip={setNotice}/></main>
    {notice && <div role="status" className="toast">{notice}</div>}
  </div>;
}

createRoot(document.getElementById("root")).render(<Console />);
