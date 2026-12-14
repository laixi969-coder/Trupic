import React, { useRef, useState } from "react";
import { Check, Copy, Volume2 } from "lucide-react";
import { api } from "./ui.jsx";
import "./business-practice.css";
import CopyAudit from "./CopyAudit.jsx";

// A short screen can otherwise leave the entire newly opened section below the input dock.
function reveal(node) {
  if (node) requestAnimationFrame(() => node.scrollIntoView({ block: "nearest" }));
}

export function BusinessPractice({
  card,
  seq,
  busy,
  workspace,
  todos,
  onUpdate,
  onQuotaChange,
  auditButton,
  auditEnabled,
  unlimitedConsults,
  onMaterials,
  onTodosChange,
  onFollowPick,
  copy,
  speak,
  speaking,
}) {
  const p = card.practice;
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");
  const [answer, setAnswer] = useState("");
  const [showDemo, setShowDemo] = useState(false);
  const [showMore, setShowMore] = useState(false);
  const [draft, setDraft] = useState(null);
  const disabled = busy || waiting;
  const feedback = p.feedback;
  const feedbackRef = useRef(null);
  const drill = card.drillPack;
  async function submit(op, fields = {}) {
    if (disabled) return;
    setError("");
    setWaiting(true);
    try {
      const result = await api("/agent/business-practice", "POST", {
        workspace,
        seq,
        op,
        revision: p.revision,
        ...fields,
      });
      onUpdate(result.card, op);
      if (result.businessTodos) onTodosChange(result.businessTodos);
      if (result.consultQuota) onQuotaChange(result.consultQuota);
      setDraft(null);
      if (op === "answer") {
        setShowDemo(false);
        requestAnimationFrame(() => feedbackRef.current?.scrollIntoView({ block: "nearest" }));
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setWaiting(false);
    }
  }

  return (
    <section className="biz-practice" data-revision={p.revision}>
      {p.kind === "audit" ? (
        <CopyAudit
          key={p.revision}
          state={p}
          enabled={auditEnabled}
          unlimitedConsults={unlimitedConsults}
          disabled={disabled}
          waiting={waiting}
          submit={submit}
          copy={copy}
        />
      ) : p.kind === "calendar" ? (
        <>
          <div className="practice-line">
            <strong>
              {p.dayLabel} · {p.goal}
            </strong>
            {!draft && (
              <button
                type="button"
                className="practice-link"
                disabled={disabled}
                onClick={() => {
                  setError("");
                  onMaterials(false);
                  setShowMore(false);
                  setDraft({
                    date: p.dates.some((d) => d.date === p.date) ? p.date : p.dates[7].date,
                    goal: p.goal,
                  });
                }}
              >
                改日期或目标
              </button>
            )}
          </div>
          {draft ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submit("plan", draft);
              }}
            >
              <div className="practice-fields">
                <label>
                  活动日
                  <select value={draft.date} onChange={(e) => setDraft({ ...draft, date: e.target.value })}>
                    {p.dates.map((d) => (
                      <option key={d.date} value={d.date}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  想做什么
                  <select value={draft.goal} onChange={(e) => setDraft({ ...draft, goal: e.target.value })}>
                    {p.goals.map((g) => (
                      <option key={g}>{g}</option>
                    ))}
                  </select>
                </label>
              </div>
              <div className="practice-line">
                <button className="da-primary-btn" disabled={disabled}>
                  更新排期
                </button>
                <button
                  type="button"
                  className="practice-link"
                  disabled={waiting}
                  onClick={() => {
                    setDraft(null);
                    setError("");
                  }}
                >
                  取消
                </button>
              </div>
              <small>更新后先看安排，确认后才会写入待办。</small>
            </form>
          ) : (
            <>
              {p.warning && <p role="alert">{p.warning}</p>}
              <ol className="practice-days">
                {card.calendarPlan.map((step) => (
                  <li key={step.window}>
                    <b>{step.window}</b>
                    <p>{step.text}</p>
                  </li>
                ))}
              </ol>
              {p.saved ? (
                <p className="practice-done" role="status">
                  <Check size={17} /> 已保存 3 项，可在经营待办里查看
                </p>
              ) : (
                todos &&
                !p.warning && (
                  <>
                    <button
                      type="button"
                      className="da-primary-btn practice-save"
                      disabled={disabled}
                      onClick={() => submit("save")}
                    >
                      {waiting ? "正在保存…" : p.refs ? "确认更新原来的 3 项待办" : "把这 3 项加入待办"}
                    </button>
                    <small>
                      {p.refs
                        ? "确认前仍按 " + p.savedDate + " 的原排期执行。"
                        : "按北京时间安排，不会自动发消息。"}
                    </small>
                  </>
                )
              )}
              {!p.warning && (
                <>
                  <button
                    type="button"
                    className="practice-link"
                    aria-expanded={showMore}
                    onClick={() => {
                      setShowMore(!showMore);
                      onMaterials(!showMore);
                    }}
                  >
                    {showMore ? "收起预告和物料" : "查看预热文案和物料"}
                  </button>
                  {showMore && (
                    <div ref={reveal} className="practice-note">
                      <b>{card.shareTemplateLabel}</b>
                      <p>{card.shareTemplate}</p>
                      <button
                        type="button"
                        className="da-ghost-btn"
                        onClick={() => copy(card.shareTemplate)}
                      >
                        <Copy size={15} />
                        复制预告
                      </button>
                      {auditButton}
                      <small>{card.safetyAndCompliance}</small>
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </>
      ) : (
        <>
          <p className="practice-question">“{drill.customerLine}”</p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit("answer", { answer });
            }}
          >
            <textarea
              aria-label="试着回复顾客"
              placeholder="换作你，会怎么回？"
              maxLength={300}
              value={answer}
              disabled={waiting}
              onChange={(e) => setAnswer(e.target.value)}
            />
            <div className="practice-line">
              <button className="da-primary-btn" disabled={disabled || answer.trim().length < 2}>
                {waiting ? "点评中…" : feedback ? "再练一次" : "看看怎么改"}
              </button>
              <button
                type="button"
                className="practice-link"
                aria-expanded={showDemo}
                onClick={() => setShowDemo(!showDemo)}
              >
                {showDemo ? "收起示范" : "看示范"}
              </button>
            </div>
          </form>
          {feedback ? (
            <div ref={feedbackRef} className="practice-note" role="status">
              <b>
                第 {p.revision} 次 · 提到 {feedback.score}/3 个要点
                {feedback.previous != null ? "（上次 " + feedback.previous + "/3）" : ""}
              </b>
              <p className={feedback.warning ? "practice-warning" : ""}>{feedback.tip}</p>
              <small>按关键词检查，仅供练习。可直接修改上面的回答。</small>
            </div>
          ) : (
            <small>{!unlimitedConsults && "同题重练不扣咨询次数，"}回答原文不保存。</small>
          )}
          {showDemo && (
            <div ref={reveal} className="practice-note">
              <b>可以这样说</b>
              <p>{card.sayDirectly}</p>
              <div className="practice-line">
                <button
                  type="button"
                  className="da-ghost-btn"
                  onClick={() => speak(card.sayDirectly, "practice")}
                >
                  <Volume2 size={15} />
                  {speaking ? "停止" : "读给我听"}
                </button>
                <button type="button" className="practice-link" onClick={() => copy(card.sayDirectly)}>
                  复制示范
                </button>
              </div>
              <p>容易说错的地方：{drill.wrongReply}</p>
              {drill.drillChecklist.map((c, i) => (
                <div key={c}>
                  {feedback ? (feedback.checks[i].ok ? "✓ " : "待练 · ") : "· "}
                  {c}
                </div>
              ))}
            </div>
          )}
          <button
            type="button"
            className="practice-link"
            aria-expanded={showMore}
            onClick={() => setShowMore(!showMore)}
          >
            {showMore ? "收起题目" : "换个场景练"}
          </button>
          {showMore && (
            <div ref={reveal} className="practice-choices">
              <small>{unlimitedConsults ? "每日咨询不限量" : "每道新题用 1 次咨询"}</small>
              {drill.drillQuestions.map((q) => (
                <button
                  disabled={disabled}
                  type="button"
                  key={q.label}
                  className="da-ghost-btn"
                  onClick={() => onFollowPick(q)}
                >
                  {q.label}
                </button>
              ))}
            </div>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
