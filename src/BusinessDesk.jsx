import React, { useEffect, useRef, useState } from "react";
import { Camera, CalendarCheck, ChevronDown, Plus, Copy, RefreshCw } from "lucide-react";
import { api } from "./ui.jsx";
import "./business-desk.css";

const endpoint = "/agent/business-todos";
const options = { stage: "阶段", contact: "联系意愿", status: "进度" };
const line = (item, clock) => {
  const date = item.due.replace("T", " ");
  if (item.status === "已结束" || item.status === "已完成") return item.status + " · " + date;
  return (item.due <= clock ? "已到期 · " : "") + date + " · " + item.status;
};

export function ShopStory({ home, busy, consult, refresh }) {
  const habits = home.shopHabits || (home.shopHabit ? [home.shopHabit] : []);
  const [selected, setSelected] = useState("");
  const index = Math.max(0, habits.findIndex(h => h.id === selected));
  const habit = habits[index];
  const [event, setEvent] = useState("");
  const [editing, setEditing] = useState(null);
  const [value, setValue] = useState(habit?.value || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  if (!home.storyEnabled) return null;
  const save = async (active) => {
    setSaving(true);
    setError("");
    try {
      const target = editing || habit;
      await api("/agent/memory/" + target.id + "/edit", "POST", {
        version: target.version, active, ...(active ? {value: value.trim()} : {}),
      });
      await refresh();
      setEditing(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };
  return <div className="shop-story">
    {!editing && <div className="story-row">
      <input aria-label="今天店里发生了什么" placeholder="今天店里发生了什么？" maxLength={160} value={event}
        onChange={e => setEvent(e.target.value)} />
      <button type="button" className="da-pick-chip" disabled={busy || saving}
        onClick={() => consult({mode:"knowledge", query:event.trim() ? "今天店里发生了什么：" + event.trim() : "今天发啥"})}>
        {event.trim() ? "写成一条" : "今天发啥"}
      </button>
    </div>}
    {!editing && !habit && <small>{home.shopQuestion || "说说你做的一件小事。"} 别填人名和私聊。可留空。</small>}
    {habit && <div className="story-row">
      {editing ? <>
        <input aria-label="平时的做法" maxLength={120} value={value} onChange={e => setValue(e.target.value)} />
        <button type="button" disabled={saving || !value.trim()} onClick={() => save(true)}>{habit.dimension === "做法" ? "确认常做" : "确认修改"}</button>
        <button type="button" disabled={saving} onClick={() => setEditing(null)}>取消</button>
      </> : <>
        <small>{habit.active ? habit.dimension || "常做" : "已停用"} · {habit.value}</small>
        {habits.length > 1 && <button type="button" disabled={busy || saving}
          onClick={() => {setSelected(habits[(index + 1) % habits.length].id); setError("");}}>
          下一条 {index + 1}/{habits.length}
        </button>}
        <button type="button" disabled={saving || busy} onClick={() => {setValue(habit.value); setEditing(habit);}}>
          {habit.active ? "纠正" : "重新核对"}
        </button>
        {!!habit.active && <button type="button" disabled={saving || busy} onClick={() => save(false)}>撤回</button>}
      </>}
    </div>}
    {error && <small role="alert">{error}</small>}
  </div>;
}

export function BusinessDesk({ ref, summary, action, onChange, onEditing, title = "经营待办" }) {
  const workspace = summary.workspace;
  const [board, setBoard] = useState(null);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(null);
  const [extra, setExtra] = useState(false);
  const [all, setAll] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const pending = useRef(null);
  const data = board && open ? board : summary;
  const current = draft && draft.workspace === workspace ? draft : null;
  useEffect(() => { onEditing?.(!!current); }, [onEditing, !!current]);
  const update = (field, value) => setDraft((d) => ({ ...d, [field]: value }));
  const begin = (item = {}, clock = data.clock) => {
    setError("");
    setNotice("");
    setExtra(Boolean(item.id));
    setDraft({
      workspace,
      requestKey: Date.now() + "-" + Math.random().toString(36).slice(2),
      title: "",
      due: clock,
      contact: "待确认",
      stage: "到期承诺",
      outcome: "",
      status: "待处理",
      ...item,
    });
  };

  async function load(values, edit) {
    if (pending.current) {
      if (edit && pending.current.read) pending.current.edit = edit;
      return;
    }
    const read = values ? null : new AbortController();
    pending.current = { read, edit };
    setSaving(true);
    setNotice("");
    setError("");
    try {
      const result = await api(endpoint, values ? "POST" : "GET", values, read?.signal);
      if (read?.signal.aborted) return;
      if (result.workspace !== workspace) throw new Error("工作空间已切换，请刷新。");
      setBoard(result);
      onChange({
        workspace,
        top: result.top,
        clock: result.clock,
        todayCount: result.todayCount,
        dueCount: result.dueCount,
      }, !!values);
      if (values) {
        setDraft(null);
        setNotice(values.delete ? "已删除" : "已保存，可在「全部及近期结果」中查看");
      }
      const suggestion = pending.current.edit;
      if (suggestion?.id) {
        const latest = [...result.items, ...result.recent].find((row) => row.id === suggestion.id);
        if (latest) begin(latest, result.clock);
        else setError("这条待办已移除，请从列表重新选择。");
      } else if (suggestion) begin(suggestion, result.clock);
    } catch (e) {
      if (!read?.signal.aborted) setError(e.message);
    } finally {
      pending.current = null;
      setSaving(false);
    }
  }

  useEffect(() => {
    if (action) return;
    const refresh = () => {
      if (!document.hidden && !current) load();
    };
    const timer = setInterval(refresh, 60000);
    window.addEventListener("focus", refresh);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [workspace, !!current, !!action]);

  const panel = useRef(null);
  React.useImperativeHandle(ref, () => ({
    showToday(id) {
      setOpen(true);
      setAll(false);
      if (!current) load(null, id ? { id } : null);
      panel.current?.scrollIntoView({ block:"start" });
    },
    syncBoard(next) {
      if (next.workspace !== workspace) return;
      // A focus refresh may return after the merchant has already completed a task.
      pending.current?.read?.abort();
      setBoard(next);
    },
  }));
  const editor = useRef(null);
  useEffect(() => {
    if (open && current) editor.current?.scrollIntoView({block: "nearest"});
  }, [open, current?.requestKey]);
  const drafts = action?.drafts || [];
  const rows = all && board ? [...board.items, ...board.recent] : data.top;
  return (
    <section ref={panel} className={"biz-desk" + (data.dueCount ? " is-due" : "") + (current && open ? " is-editing" : "")}>
      <div className="biz-desk-head">
        <button
          type="button"
          className="biz-heading"
          aria-expanded={open}
          disabled={saving}
          onClick={() => {
            setOpen(!open);
            if (!open && !current) load();
          }}
        >
          <CalendarCheck size={17} />
          <b>{title}</b>
          <span>
            {data.todayCount
              ? "今天 " + data.todayCount + " 件" + (data.dueCount ? " · 到期 " + data.dueCount : "")
              : ""}
          </span>
          <ChevronDown size={16} />
        </button>
        {!open && !current && (
          <button
            type="button"
            className="biz-add"
            disabled={saving}
            onClick={() => {
              setOpen(true);
              load(null, {});
            }}
          >
            <Plus size={15} /> 记一件事
          </button>
        )}
      </div>
      {!open &&
        !current &&
        (!action || action.kind === "todo") &&
        data.top.map((item) => (
          <button
            type="button"
            className="biz-row"
            key={item.id}
            onClick={() => {
              setOpen(true);
              load(null, item);
            }}
          >
            <span>{line(item, data.clock)}</span>
            {item.title}
          </button>
        ))}
      {!current &&
        drafts.map((d, i) => (
          <button
            type="button"
            key={i}
            className="biz-idea"
            disabled={saving}
            onClick={() => {
              setOpen(true);
              load(null, d);
            }}
          >
            <Plus size={15} /> 记待办 · {d.title}
          </button>
        ))}
      {open && (
        <div className="biz-body">
          <small>按北京时间提醒，不会联系顾客。请用代号。</small>
          {board && !current && (
            <>
              <div className="biz-tools">
                <button type="button" onClick={() => begin()}>
                  ＋ 新增待办
                </button>
                <button type="button" onClick={() => setAll(!all)}>
                  {all ? "今日优先" : "全部及近期结果"}
                </button>
                <button type="button" aria-label="刷新待办" onClick={() => load()}>
                  <RefreshCw size={15} />
                </button>
              </div>
              {!rows.length && <small>{all ? "暂无记录" : "今天没有到期待办"}</small>}
              {rows.map((item) => (
                <button type="button" key={item.id} className="biz-row" onClick={() => begin(item)}>
                  <span>
                    {line(item, board.clock)} · {item.stage} · {item.contact}
                  </span>
                  {item.title}
                  {item.outcome && <small>结果 · {item.outcome}</small>}
                  {item.reason && <small>匿名转述 · {item.reason}</small>}
                </button>
              ))}
            </>
          )}
          {board && current && (
            <div className="biz-editor" ref={editor}>
              <label>
                待办内容
                <input
                  value={current.title}
                  maxLength={100}
                  placeholder="例如 小周 · 确认试穿时间"
                  onChange={(e) => update("title", e.target.value)}
                />
              </label>
              <label>
                日期和时间
                <input
                  type="datetime-local"
                  value={current.due}
                  onChange={(e) => update("due", e.target.value)}
                />
              </label>
              {!current.id && (
                <button
                  type="button"
                  className="biz-extra"
                  aria-expanded={extra}
                  onClick={() => setExtra(!extra)}
                >
                  {extra ? "收起跟进信息" : "补充跟进信息（选填）"}
                  <ChevronDown size={15} />
                </button>
              )}
              {extra &&
                Object.entries(options).map(([key, label]) => (
                  <label key={key}>
                    {label}
                    <select
                      aria-label={label}
                      value={current[key]}
                      onChange={(e) => update(key, e.target.value)}
                    >
                      {board[key === "status" ? "statuses" : key + "s"].map((option) => (
                        <option key={option}>{option}</option>
                      ))}
                    </select>
                  </label>
                ))}
              {extra && (
                <label>
                  处理结果
                  <input
                    maxLength={150}
                    value={current.outcome}
                    placeholder="可选，例 已约周五试穿"
                    onChange={(e) => update("outcome", e.target.value)}
                  />
                </label>
              )}
              {extra && <label>来店理由或转述（选填，不计到店）
                <input maxLength={60} value={current.reason || ""} placeholder="只记匿名理由，不填人名、号码"
                  onChange={e => setDraft(d => ({...d, reason:e.target.value, reason_ref:""}))} />
              </label>}
              {extra && !!current.reason && !!board.habitRef && current.contact !== "拒绝联系" &&
                (board.habitOptions?.length > 1 ?
                  <label>这条反馈可以用在哪个选题
                    <select value={current.reason_ref || ""} onChange={e => update("reason_ref", e.target.value)}>
                      <option value="">只做记录</option>
                      {board.habitOptions.map(o => <option key={o.ref} value={o.ref}>{o.label}</option>)}
                    </select>
                  </label> :
                  <button className="story-confirm" type="button" aria-pressed={current.reason_ref === board.habitRef}
                    onClick={() => update("reason_ref", current.reason_ref === board.habitRef ? "" : board.habitRef)}>
                    {current.reason_ref === board.habitRef ? "已确认，取消使用" : "确认是本店特色的反馈，用于选题"}
                  </button>)}
              {current.contact === "拒绝联系" && <small>确认后将结束此待办，停止提醒。</small>}
              <div className="biz-tools">
                <button
                  type="button"
                  className="biz-save"
                  disabled={saving || !current.title.trim() || !current.due}
                  onClick={() => load(current)}
                >
                  确认保存
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => {
                    setDraft(null);
                    load();
                  }}
                >
                  取消
                </button>
                {current.id && (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => {
                      if (window.confirm("删除这条待办和处理结果？")) load({ ...current, delete: true });
                    }}
                  >
                    删除
                  </button>
                )}
              </div>
            </div>
          )}
          {notice && <small role="status">{notice}</small>}
          {saving && <small role="status">正在同步…</small>}
          {error && <p role="alert">{error}</p>}
        </div>
      )}
    </section>
  );
}

export function BusinessPicks({ scenario, busy, onPick, children }) {
  const [group, setGroup] = useState("");
  const [expanded, setExpanded] = useState(false);
  const groups = scenario.pickGroups || [];
  const selected = groups.includes(group) ? group : "";
  const picks = (scenario.picks || []).filter((p) => (p.group || "") === selected && p.label !== "今日待办");
  const collapsible = !selected && ["sales", "playbook"].includes(scenario.id) && picks.length > 6;
  return (
    <>
      {groups.length > 0 && (
        <div className="biz-groups" role="group" aria-label="按经营问题选择">
          {["", ...groups].map((g) => (
            <button
              key={g}
              type="button"
              aria-pressed={selected === g}
              onClick={() => {
                setGroup(g);
                setExpanded(false);
              }}
            >
              {g || "常用"}
            </button>
          ))}
        </div>
      )}
      {!selected && children}
      {(collapsible && !expanded ? picks.slice(0, 6) : picks).map((p) => (
        <button
          key={p.label}
          type="button"
          className="da-pick-chip"
          disabled={busy}
          onClick={() => onPick(p)}
        >
          {p.label}
        </button>
      ))}
      {collapsible && (
        <button
          type="button"
          className="da-pick-chip"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? "收起" : "更多问题"}
        </button>
      )}
    </>
  );
}

export function BusinessAction({ card, busy, unlimitedConsults, onFollowPick, onPhoto, copy, todos, onChange }) {
  const photo = useRef(null);
  const action = card.businessAction;
  const [text, setText] = useState("");
  return (
    <div className="biz-follow">
      {action.metrics?.length > 0 && (
        <dl className="biz-results">
          {action.metrics.map((metric, i) => (
            <div key={i}>
              <dt>{metric.label}</dt>
              <dd>{metric.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {action.checks?.map((check, i) => (
        <p className="biz-check" key={i}>
          {check}
        </p>
      ))}
      {action.scripts.map((s) => (
        <div className="biz-script" key={s.label}>
          <b>{s.label}</b>
          <p>{s.text}</p>
          <button type="button" onClick={() => copy(s.text)}>
            <Copy size={14} /> 复制
          </button>
        </div>
      ))}
      <p>{action.watch}</p>
      {action.hint && onFollowPick && (
        <>
          <label>
            {action.hint}
            <textarea
              rows={2}
              value={text}
              maxLength={1100}
              onChange={(e) => setText(e.target.value)}
              placeholder="填写本次完整情况，重新分析"
            />
          </label>
          {action.photo && onPhoto && (
            <>
              <input
                ref={photo}
                hidden
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(e) => onPhoto(e, action.kind, text.trim())}
              />
              <button
                type="button"
                className="biz-upload"
                disabled={busy}
                onClick={() => photo.current?.click()}
              >
                <Camera size={16} />
                上传{action.photo}{!unlimitedConsults && " · 1 次咨询"}
              </button>
              <small>请用已获授权的图片，遮住人脸和联系方式。</small>
            </>
          )}
          <button
            type="button"
            disabled={busy || !text.trim()}
            onClick={() =>
              onFollowPick({
                mode: card.mode,
                query: action.prefix + "，" + text.trim(),
              })
            }
          >
            按补充信息分析{!unlimitedConsults && " · 1 次咨询"}
          </button>
        </>
      )}
      {action.canSave && todos && (
        <BusinessDesk key={todos.workspace} summary={todos} action={action} onChange={onChange} />
      )}
    </div>
  );
}
