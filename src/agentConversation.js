import { useEffect, useRef, useState } from "react";
import { api } from "./ui.jsx";

// Async handlers write to the draft they started from, even after changing conversations.
export function useAgentDraft(workspace, conversation, field, initial) {
  const [values, setValues] = useState({});
  const scope = (id) => JSON.stringify([workspace, id || "home", field]);
  const key = scope(conversation);
  const read = (entries, k) => entries[k] ?? initial;
  function set(value, destination = conversation) {
    const target = scope(destination);
    setValues(old => {
      const next = typeof value === "function" ? value(read(old, target)) : value;
      return { ...old, [target]: next };
    });
  }
  return [read(values, key), set, read(values, scope(null))];
}

// Reuse the first conversation as well as the message key if a response was lost.
export async function postAgentMessage(workspace, conversation, project, body, requestKey) {
  const root = "/agent/conversations";
  const scope = conversation || "home." + (project || "");
  const key = "trupic.agent." + workspace + ".send." + scope;
  const signature = JSON.stringify(body);
  let pending = JSON.parse(sessionStorage.getItem(key) || "null");
  if (pending?.signature !== signature || !pending.id) {
    const id = conversation || (await api(root, "POST", { project: project || null })).id;
    pending = { id, signature, key: requestKey() };
    sessionStorage.setItem(key, JSON.stringify(pending));
  }
  const reply = await api(root + "/" + pending.id + "/messages", "POST", { ...body, requestKey: pending.key });
  sessionStorage.removeItem(key);
  return reply;
}

export function useReplyScroll(end, latest) {
  const review = useRef(null);
  useEffect(() => {
    if (!review.current && !["consult", "content_plan", "material_quote"].includes(latest?.kind)) return;
    const frame = requestAnimationFrame(() => {
      const card = review.current && document.getElementById("consult-" + review.current);
      review.current = null;
      (card || end.current?.previousElementSibling)?.scrollIntoView({ block: "start" });
    });
    return () => cancelAnimationFrame(frame);
  }, [end, latest?.seq, latest?.kind]);
  return review;
}
