import React, { useState } from "react";
import { Copy } from "lucide-react";
import "./copy-audit.css";

export default function CopyAudit({ state, unlimitedConsults, enabled, disabled, waiting, submit, copy }) {
  const { report, original, channels, notice } = state;
  const [editing, setEditing] = useState(!report);
  const [text, setText] = useState(report?.text || "");
  const [channel, setChannel] = useState(state.channel);
  const [expanded, setExpanded] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const [suggestion, setSuggestion] = useState(false);
  const edit = (useDraft) => {
    setText(useDraft ? report.draft : report.text);
    setChannel(report.channel);
    setSuggestion(useDraft);
    setEditing(true);
  };
  return (
    <div className="copy-audit">
      {!enabled && <small>发布前检查已暂停</small>}
      {!enabled && !report ? null : editing && enabled ? (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            await submit("audit", { text, channel });
          }}
        >
          <label className="audit-select">
            发到哪里
            <select value={channel} disabled={disabled} onChange={(e) => setChannel(e.target.value)}>
              {channels.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          {suggestion && <small>已去掉部分夸张措辞。请通读一遍，核对事实和活动条件。</small>}
          <textarea
            value={text}
            disabled={waiting}
            aria-label="待检查的文案"
            placeholder="粘贴准备发布的文案或活动规则"
            onChange={(e) => setText(e.target.value)}
          />
          <div className="audit-meta">
            <small>{unlimitedConsults ? "每日咨询不限量" : report ? "本次复查不扣次数" : "首次检查用 1 次咨询，修改后免费复查"}</small>
            <small className={text.length > 1200 ? "practice-warning" : ""}>{text.length}/1200</small>
          </div>
          <div className="practice-line">
            <button className="da-primary-btn" disabled={disabled || !text.trim() || text.length > 1200}>
              {waiting ? "检查中…" : report ? "再检查" : "检查文案"}
            </button>
            {report && (
              <button
                type="button"
                className="practice-link"
                disabled={waiting}
                onClick={() => setEditing(false)}
              >
                取消
              </button>
            )}
          </div>
        </form>
      ) : (
        <>
          <div className="audit-heading" role="status">
            <strong>{report.summary}</strong>
            <span>{report.channel}</span>
          </div>
          <div className="audit-text" tabIndex={0} aria-label="已检查的文案">
            {report.spans.map((part) =>
              part.kind ? (
                <mark key={part.start} className={"audit-" + part.kind}>
                  {part.text}
                </mark>
              ) : (
                part.text
              ),
            )}
          </div>
          {report.issues.slice(0, expanded ? undefined : 2).map((i) => (
            <div key={i.label} className={"audit-issue audit-" + i.kind}>
              <b>
                {i.label}
                {i.excerpt && " · “" + i.excerpt + "”"}
              </b>
              <p>{i.advice}</p>
            </div>
          ))}
          {report.issues.length > 2 && (
            <button
              type="button"
              className="practice-link"
              aria-expanded={expanded}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? "收起详情" : `再看 ${report.issues.length - 2} 项（含${report.issues[2].label}）`}
            </button>
          )}
          {enabled && (
            <div className="practice-line">
              {report.draft && (
                <button
                  type="button"
                  className="da-primary-btn"
                  disabled={disabled}
                  onClick={() => edit(true)}
                >
                  用建议稿修改
                </button>
              )}
              <button
                type="button"
                className={report.issues.length && !report.draft ? "da-primary-btn" : "practice-link"}
                disabled={disabled}
                onClick={() => edit(false)}
              >
                {report.draft ? "自己改" : "修改或换平台"}
              </button>
              {!report.edits && (
                <button
                  type="button"
                  className={report.issues.length ? "practice-link" : "da-primary-btn"}
                  onClick={() => copy(report.text)}
                >
                  <Copy size={14} />
                  复制文案
                </button>
              )}
            </div>
          )}
        </>
      )}
      {original && (editing || original !== report?.text) && (
        <>
          <button
            type="button"
            className="practice-link"
            aria-expanded={showOriginal}
            onClick={() => setShowOriginal(!showOriginal)}
          >
            {showOriginal ? "收起原稿" : "对照原稿"}
          </button>
          {showOriginal && <div className="audit-text">{original}</div>}
        </>
      )}
      <small>{notice}</small>
    </div>
  );
}
