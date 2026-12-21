import React, { useEffect, useState } from "react";
import { api, Modal } from "./ui.jsx";
import "./developer-feedback.css";

export function DeveloperFeedback({ workspace, onClose }) {
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("editing");
  const [error, setError] = useState("");
  const sending = status === "sending";

  async function submit(event) {
    event.preventDefault();
    if (sending || !message.trim()) return;
    setError("");
    setStatus("sending");
    try {
      await api("/feedback", "POST", { workspace, message: message.trim() });
      setStatus("sent");
    } catch (e) {
      setError(e.message);
      setStatus("editing");
    }
  }

  return (
    <Modal title="向开发者吐槽" onClose={sending ? undefined : onClose}>
      {status === "sent" ? (
        <>
          <p role="status">开发者已收到你的意见，谢谢！</p>
          <button className="primary" onClick={onClose}>完成</button>
        </>
      ) : (
        <form className="developer-feedback" onSubmit={submit}>
          <label className="field">
            哪里不好用？你希望怎么改？
            <textarea rows={5} maxLength={500} value={message} disabled={sending}
              placeholder="比如在哪一步遇到了麻烦，或者还缺什么功能…"
              onChange={(e) => setMessage(e.target.value)} />
          </label>
          <small>不会附带聊天和作品。请勿填写密码或顾客隐私。</small>
          {error && <p role="alert">{error}</p>}
          <div>
            <small>{message.length} / 500</small>
            <button className="primary" disabled={!message.trim() || sending}>
              {sending ? "正在提交…" : "提交吐槽"}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

const sources = { web: "网页版", preview: "小程序预览", native: "微信小程序" };

export function FeedbackInbox() {
  const [page, setPage] = useState({ items: [], more: false, unread: 0 });
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  async function load(unread, before = null) {
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ unread: unread ? "1" : "0" });
      if (before) query.set("before", before);
      const next = await api("/admin/feedback?" + query);
      setUnreadOnly(unread);
      setPage(prev => before ? { ...next, items: [...prev.items, ...next.items] } : next);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => { load(false); }, []);

  async function markRead(id) {
    setBusy(true);
    setError("");
    try {
      const result = await api("/admin/feedback/" + id + "/read", "POST", {});
      setPage(prev => ({
        ...prev, unread: Math.max(0, prev.unread - 1),
        items: unreadOnly ? prev.items.filter(row => row.id !== id) :
          prev.items.map(row => row.id === id ? { ...row, read_at: result.read_at } : row),
      }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="formpanel feedback-inbox" aria-busy={busy}>
      <div className="inline">
        <h2>用户吐槽</h2>
        <button className="secondary" disabled={busy} aria-pressed={!unreadOnly}
          onClick={() => load(false)}>全部</button>
        <button className="secondary" disabled={busy} aria-pressed={unreadOnly}
          onClick={() => load(true)}>未读（{page.unread}）</button>
        <button className="textbtn" disabled={busy} onClick={() => load(unreadOnly)}>刷新</button>
      </div>
      {error && <p role="alert">{error}</p>}
      {page.items.map(row => (
        <article key={row.id}>
          <div>
            <small>{sources[row.source] || "其他端"} · {new Date(row.created).toLocaleString("zh-CN")}</small>
            <p>{row.message}</p>
          </div>
          {row.read_at ? <small>已读</small> :
            <button className="secondary" disabled={busy} onClick={() => markRead(row.id)}>标为已读</button>}
        </article>
      ))}
      {busy && <p role="status">正在更新…</p>}
      {!busy && !error && !page.items.length && !page.more && <p>{unreadOnly ? "没有未读吐槽" : "还没有收到吐槽"}</p>}
      {page.more && <button className="secondary" disabled={busy}
        onClick={() => load(unreadOnly, page.items.at(-1)?.id)}>加载更多</button>}
    </section>
  );
}
