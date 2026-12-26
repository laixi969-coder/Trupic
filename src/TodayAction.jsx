import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { BusinessDesk } from "./BusinessDesk.jsx";
import { api } from "./ui.jsx";
import "./TodayAction.css";

const dayMs = 24 * 60 * 60 * 1000;
const beijingTime = () => Date.now() + 8 * 60 * 60 * 1000;

export function HomeDesk({ desk, home, setHome, setEditor, busy, onPrepare }) {
  const { businessTodos, workspace, businessRole, industry, product } = home;
  const [editing, setEditing] = useState(false);
  const [revision, setRevision] = useState(0);
  function update(board, changed) {
    setHome(h => h.workspace === board.workspace ? { ...h, businessTodos: board } : h);
    // Saving a later item can affect today's total without changing the first three rows.
    if (changed) setRevision(n => n + 1);
  }
  return <>
    {!home.needsOnboarding && workspace && businessTodos.workspace === workspace &&
      <TodayAction key={JSON.stringify([businessRole, industry, product])}
        board={businessTodos} revision={revision} editing={editing} busy={busy} setEditor={setEditor} onPrepare={onPrepare}
        onEdit={id => desk.current?.showToday(id)}
        onChange={board => { desk.current?.syncBoard(board); update(board); }}/>}
    <BusinessDesk ref={desk} title={home.homeGuide?.desk} summary={businessTodos} onChange={update} onEditing={setEditing}/>
  </>;
}

function TodayAction({ board, revision, editing, busy, setEditor, onPrepare, onEdit, onChange }) {
  const { workspace } = board;
  const [plan, setPlan] = useState(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState("");
  const active = useRef(null);
  const snapshot = useRef(null);
  const todos = JSON.stringify([board.dueCount, board.todayCount, board.top.map(t => [t.id, t.revision])]);

  function cancel() {
    active.current?.controller.abort();
    active.current = null;
  }
  async function request(action = "open", values = {}) {
    const writing = action !== "open";
    if (!writing && document.hidden) return;
    if (active.current?.writing) {
      if (!writing) active.current.refresh = true;
      return;
    }
    if (active.current) {
      if (!writing) return;
      cancel();
    }
    const controller = new AbortController();
    const pending = { controller, writing };
    active.current = pending;
    const timeout = setTimeout(() => controller.abort(), 12000);
    const day = Math.floor(beijingTime() / dayMs);
    setSaving(writing);
    setError("");
    try {
      const payload = writing ? { day: plan.day, version: plan.version, key: plan.focus.key, ...values } : {};
      const next = await api("/agent/today", "POST", { workspace, action, ...payload }, controller.signal);
      if (active.current !== pending || day !== Math.floor(beijingTime() / dayMs)) return;
      if (next.workspace !== workspace || !next.day || !next.version || !next.focus?.key ||
          !Array.isArray(next.choices) || !Array.isArray(next.feedbackOptions))
        throw new Error("今日安排有变化，请刷新。");
      const { recIndex, key } = next.focus;
      setPlan(next);
      if ((writing && action !== "feedback") || snapshot.current?.focus.key !== key) setPanel("");
      snapshot.current = next;
      if (next.businessTodos?.workspace === workspace) onChange(next.businessTodos);
      if (Number.isInteger(recIndex)) {
        // A refresh must not take the merchant away from a tab or copy they have started editing.
        setEditor(old => action === "choose" || old.selected == null ||
          (old.todayDay && old.todayDay !== next.day) || (old.todayKey && old.todayKey !== key)
          ? { ...old, selected: recIndex, todayDay: next.day, todayKey: key } : old);
      }
    } catch {
      if (active.current !== pending) return;
      setPlan(null);
      if (writing) {
        // A timed-out write may have succeeded. Read the current version, never replay the write.
        active.current = null;
        request();
      }
      setError(writing ? "今日安排有变化，请核对最新状态。" : "暂时无法加载今日安排。");
    } finally {
      clearTimeout(timeout);
      if (active.current === pending) {
        active.current = null;
        setSaving(false);
        if (pending.refresh) request();
      }
    }
  }

  useEffect(() => {
    if (board === snapshot.current?.businessTodos) return;
    if (!active.current?.writing) cancel();
    request();
  }, [todos, revision]);
  useEffect(() => {
    const refresh = () => { if (!document.hidden) request(); };
    let timer;
    function schedule() {
      timer = setTimeout(() => {
        cancel();
        setPlan(null);
        request();
        schedule();
      }, dayMs - beijingTime() % dayMs);
    }
    schedule();
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearTimeout(timer);
      cancel();
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);

  if (!plan && !error) return null;
  const notice = error && <div className="today-error" role="alert">{error}
    {!plan && <button type="button" onClick={() => request()}>重试</button>}
  </div>;
  if (!plan) return notice;
  const { focus, day, completedCount, choices, review, feedbackOptions } = plan;
  const disabled = busy || saving || editing;
  const toggle = name => () => setPanel(panel === name ? "" : name);
  const result = item => feedbackOptions.find(option => option.id === item.feedback)?.label;
  function feedback(item) {
    return <div className="today-results" role="group" aria-label="这件事的结果">
      {feedbackOptions.map(({ id, label }) => <button type="button" disabled={disabled}
        key={id} data-feedback={id} aria-pressed={item.feedback === id}
        onClick={() => request("feedback", { key: item.key, feedback: item.feedback === id ? "" : id })}>
        {item.feedback === id && <Check size={14}/>}{label}
      </button>)}
    </div>;
  }
  return <section className="today-action" data-kind={focus.kind} data-day={day} data-done={focus.done}
    aria-label="今日安排" aria-busy={saving}>
    <div className="today-head">
      <strong role="status">
        {focus.done ? <><Check size={16}/>已完成</> : "今天先做"}
        {completedCount > 0 && <span>今日已办 {completedCount} 件</span>}
      </strong>
      {choices.length > 0 && <button type="button" className="today-exchange" disabled={disabled}
        aria-expanded={panel === "choices"} onClick={toggle("choices")}>换一件<ChevronDown size={14}/></button>}
      {!focus.done && <button type="button" disabled={disabled} className="today-complete"
        onClick={() => request("complete")}><Check size={15}/>{focus.doneLabel}</button>}
    </div>
    {panel === "choices" && <div className="today-choices">
      {choices.map(({ kind, label }) => <button type="button" disabled={disabled}
        key={kind} data-kind={kind} onClick={() => request("choose", { kind })}>{label}</button>)}
    </div>}
    <h1 className="today-title">{focus.title}</h1>
    {!focus.done ? <>
      <p className="today-why">{focus.why}</p>
      <div className="today-step">
        <span>{focus.step}</span>
        {focus.todoId && <button type="button" disabled={disabled} className="today-edit"
          onClick={() => onEdit(focus.todoId)}>编辑待办</button>}
        {focus.prompt && <button type="button" disabled={disabled} className="today-prepare"
          onClick={() => onPrepare(focus.prompt)}>{focus.promptLabel || "帮我准备"}</button>}
      </div>
    </> : <>
      <div className="today-finish">
        <button type="button" disabled={disabled} className="today-record"
          aria-expanded={panel === "feedback"} onClick={toggle("feedback")}>
          {result(focus) || "记结果"}<ChevronDown size={14}/>
        </button>
        <button type="button" disabled={disabled} className="today-undo" onClick={() => request("undo")}>撤销完成</button>
      </div>
      {panel === "feedback" && feedback(focus)}
    </>}
    {review && <>
      <button type="button" disabled={disabled} className="today-review"
        aria-expanded={panel === "review"} onClick={toggle("review")}>
        {review.day === day ? "今天" : review.day.slice(5)} · {review.title}
        <span>{result(review) || "补记结果"}<ChevronDown size={14}/></span>
      </button>
      {panel === "review" && feedback(review)}
    </>}
    {editing && <div className="today-error">请先保存或取消下方的待办编辑。</div>}
    {notice}
  </section>;
}
