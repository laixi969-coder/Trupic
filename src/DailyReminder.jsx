import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Bell } from "lucide-react";
import { api } from "./ui.jsx";
import "./DailyReminder.css";

function Settings({ current, busy, error, save, close }) {
  const dialog = useRef(null);
  const [enabled, setEnabled] = useState(!!current.dailyReminder);
  const [time, setTime] = useState(current.reminderTime || "08:30");
  useEffect(() => { dialog.current.showModal(); }, []);
  return createPortal(
    <dialog ref={dialog} className="daily-dialog" aria-labelledby="daily-heading"
      onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
      <form onSubmit={e => { e.preventDefault(); save({ dailyReminder:enabled, reminderTime:time || current.reminderTime }); }}>
        <h2 id="daily-heading">每日提醒</h2>
        <p>到点后，打开首页就能看到今天的待办和推荐。仅在站内显示，不会发送微信消息。</p>
        <label>在首页提醒我
          <input type="checkbox" checked={enabled} disabled={busy} onChange={e => setEnabled(e.target.checked)}/>
        </label>
        <label>每天（北京时间）
          <input type="time" required value={time} disabled={busy || !enabled} onChange={e => setTime(e.target.value)}/>
        </label>
        {error && <p role="alert">{error}</p>}
        <div className="daily-actions">
          <button type="button" disabled={busy} onClick={close}>取消</button>
          <button type="submit" disabled={busy}>{busy ? "保存中…" : "保存"}</button>
        </div>
      </form>
    </dialog>, document.body);
}

export function useDailyReminder(home, setHome, tip) {
  const { reminders, workspace, businessTodos } = home;
  const desk = useRef(null);
  const serial = useRef(0);
  const [editing, edit] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const enabled = !!reminders?.dailyReminder;

  useEffect(() => {
    edit(false);
    setError("");
    setBusy(false);
    return () => { serial.current++; };
  }, [workspace]);
  // Refresh only the inbox. Never replace an in-progress draft or reload a chat for a timer.
  useEffect(() => {
    if (!workspace || busy || editing) return;
    let active = true;
    const check = async () => {
      if (document.hidden) return;
      const id = ++serial.current;
      try {
        const next = await api("/agent/reminders");
        if (active && id === serial.current && next.workspace === workspace)
          setHome(h => h.workspace === workspace ? { ...h, reminders:next } : h);
      } catch { /* Retry on the next tick or when the page becomes visible. */ }
    };
    const timer = setInterval(check, enabled ? 30000 : 60000);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [workspace, busy, editing, enabled, setHome]);

  async function save(values) {
    if (busy || !workspace) return;
    const id = ++serial.current;
    setBusy(true);
    setError("");
    try {
      const next = values
        ? await api("/agent/preferences", "POST", { workspace, ...values })
        : await api("/agent/reminders/seen", "POST", { workspace, day: reminders.day });
      if (id !== serial.current) return;
      if (next.workspace !== workspace) throw new Error("工作空间已切换，请刷新。");
      setHome(h => h.workspace === workspace ? { ...h, reminders:next } : h);
      if (values) {
        edit(false);
        tip?.(next.dailyReminder ? "站内提醒已设为每天 " + next.reminderTime : "已关闭站内提醒");
      }
    } catch (e) {
      if (id === serial.current) setError(e.message || "保存失败，请重试。");
    } finally {
      if (id === serial.current) setBusy(false);
    }
  }

  const count = businessTodos?.todayCount || 0;
  return {
    desk, enabled,
    open: () => { setError(""); edit(true); },
    dialog: editing && workspace && <Settings key={workspace} current={reminders || {}}
      busy={busy} error={error} save={save} close={() => { setError(""); edit(false); }}/>,
    notice: enabled && reminders.due && reminders.workspace === workspace && (
      <section className="daily-notice" aria-label="今日站内提醒">
        <Bell size={17} aria-hidden="true"/>
        <span role="status">{count ? "今天有 " + count + " 件待办" : "看看今天的推荐，挑一条用得上的。"}</span>
        {count > 0 && <button type="button" onClick={() => desk.current?.showToday()}>看待办</button>}
        <button type="button" disabled={busy} onClick={() => save(null)}>知道了</button>
        {error && !editing && <span role="alert">{error}</span>}
      </section>
    ),
  };
}
