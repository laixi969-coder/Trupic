import React, { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import logo from "../miniprogram/images/brand.png";
import {
  Image as ImageIcon,
  FileText,
  Clapperboard,
  X,
  LoaderCircle,
  ArrowUpRight,
  Plus,
} from "lucide-react";
export const formats = {
  poster: { name: "营销海报", icon: ImageIcon },
  copy: { name: "推广文案", icon: FileText },
  video: { name: "宣传短片", icon: Clapperboard },
};
export function RetryJob({ cost, busy, onClick, children = "重试此项", className = "secondary" }) {
  const known = Number.isInteger(cost) && cost >= 0;
  return <button type="button" className={className} disabled={!!busy || !known} onClick={onClick}>
    {children} · {known ? (cost ? `预占 ${cost} 积分` : "不扣积分") : "请刷新查看积分"}
  </button>;
}
export const imageUrl = (id) => "/visuals/" + id + ".webp?v=" + (id === "studio-hero" ? 6 : 8);
export const dateText = (value) =>
  new Date(value).toLocaleDateString("zh-CN", {
    month: "short",
    day: "numeric",
  });
export async function api(path, method = "GET", data, signal) {
  const form = data instanceof FormData;
  const response = await fetch("/api" + path, {
    method,
    signal,
    headers: { "X-Trupic-Surface": location.hash === "#mp" ? "preview" : "web",
      ...(data && !form ? { "Content-Type": "application/json" } : {}) },
    body: data ? (form ? data : JSON.stringify(data)) : undefined,
  });
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("服务暂时无法连接，请稍后重试。");
  }
  if (!response.ok) {
    const err = new Error(result.error || "操作失败，请重试。");
    Object.assign(err, result);
    throw err;
  }
  // Only the collection pages follow the initial state. Never mix accounts across requests.
  if (path === "/state" && method === "GET") {
    while (result.works.length < result.worksTotal || result.assets.length < result.assetsTotal) {
      const page = await api("/state?collections=1&worksLimit=100&assetsLimit=100&worksOffset=" +
        result.works.length + "&assetsOffset=" + result.assets.length);
      if (page.workspace !== result.workspace || page.worksTotal !== result.worksTotal ||
          page.assetsTotal !== result.assetsTotal || !(page.works.length + page.assets.length))
        throw new Error("作品或素材已变化，请刷新重试。");
      for (const kind of ["works", "assets"]) {
        const ids = new Set(result[kind].map(row => row.id));
        if (page[kind].some(row => ids.has(row.id))) throw new Error("列表已更新，请刷新重试。");
        result[kind].push(...page[kind]);
      }
    }
  }
  return result;
}
export async function copyText(text) {
  // The Clipboard API needs a secure origin. Local network testing over http
  // falls back to a temporary selection, which still works inside a tap.
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {}
  }
  const field = document.createElement("textarea");
  field.value = text;
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  document.body.appendChild(field);
  const picked = document.getSelection();
  const range = picked?.rangeCount ? picked.getRangeAt(0) : null;
  field.select();
  field.setSelectionRange(0, text.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {}
  field.remove();
  if (range) {
    picked.removeAllRanges();
    picked.addRange(range);
  }
  return ok;
}
export function Brand() {
  return <img className="brand" src={logo} alt="搭两把手" width="150" height="30" />;
}
export const tagline = "懂生意的随身助理";

const compactLabels = { today: "发圈", knowledge: "做科普", playbook: "做活动", material: "做物料" };
export function creationDock(home, fallback) {
  const scenarios = home.scenarios?.length ? home.scenarios : fallback || [];
  return home.creationDock?.map(item => ({
    ...scenarios.find(s => s.id === item.id), shortLabel: item.label, ...item,
  })) || scenarios;
}

export function scenarioLabel(scenario) {
  return scenario.shortLabel || (scenario.label.length <= 3 ? scenario.label : compactLabels[scenario.id] || scenario.label);
}

export function AssistantIdentity() {
  return (
    <span className="assistant-identity">
      <img src="/favicon.png" alt="" width="36" height="36" />
      <span>
        <b>搭两把手</b>
        <span>{tagline}</span>
      </span>
    </span>
  );
}

function greetingText(shopName, role, industry) {
  const hour = new Date().getHours();
  const timeWord =
    hour < 11 ? "早上好" : hour < 14 ? "中午好" : hour < 18 ? "下午好" : "晚上好";
  if (role === "solo_advisor") {
    return `${timeWord}，今天想和客户分享什么？`;
  }
  if (role === "staff_sales") {
    return `${timeWord}，接待客户或发圈需要帮手吗？`;
  }
  return shopName
    ? <>{timeWord}，今天想<span className="greeting-shop">为{shopName}</span>做点什么？</>
    : industry
      ? `${timeWord}，今天「${industry}」想发点什么？`
      : `${timeWord}，今天想做什么？`;
}

export function AssistantGreeting({ shopName, role, industry }) {
  return (
    <div className="assistant-greeting">
      <h1>{greetingText(shopName, role, industry)}</h1>
      <p>我是搭两把手，{tagline}。</p>
    </div>
  );
}

// The phone is the preview's viewport, even for messages and dialogs from the outer shell.
export function ViewportLayer({ children }) {
  const phone = document.querySelector(".mp-phone");
  return phone ? createPortal(children, phone) : children;
}

export function Modal({ title, children, onClose, wide = false, className = "" }) {
  const ref = useRef(),
    close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const prior = document.activeElement;
    const focus = () =>
      Array.from(
        ref.current?.querySelectorAll(
          'button:not([disabled]),input:not([disabled]),textarea,select,a[href],[tabindex="0"]',
        ) || [],
      ).filter((n) => n.offsetParent !== null);
    focus()[0]?.focus();
    const fn = (e) => {
      if (e.key === "Escape") close.current?.();
      if (e.key === "Tab") {
        const els = focus(),
          first = els[0],
          last = els.at(-1);
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", fn);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", fn);
      document.body.style.overflow = overflow;
      prior?.focus();
    };
  }, []);
  const dialog = (
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <section
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`modal ${wide ? "wide" : ""} ${className}`}
      >
        <header>
          <h2>{title}</h2>
          {onClose && (
            <button className="iconbtn" aria-label="关闭" onClick={onClose}>
              <X size={19} />
            </button>
          )}
        </header>
        {children}
      </section>
    </div>
  );
  return <ViewportLayer>{dialog}</ViewportLayer>;
}
export function PageHead({ title, desc, children }) {
  return (
    <div className="pagehead">
      <div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      {children}
    </div>
  );
}
export function Blank({
  icon: Icon = ImageIcon,
  title,
  desc,
  action,
  onClick,
}) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon size={28} />
      </span>
      <h3>{title}</h3>
      <p>{desc}</p>
      {action && (
        <button className="primary" onClick={onClick}>
          <Plus size={16} />
          {action}
        </button>
      )}
    </div>
  );
}
export function Busy({ text = "正在处理…" }) {
  return (
    <span className="inline">
      <LoaderCircle size={16} className="spin" />
      {text}
    </span>
  );
}
export function CaseCard({ item, onClick }) {
  return (
    <button className="casecard" onClick={() => onClick(item)}>
      <div className="caseimg">
        <img src={imageUrl(item.id)} alt={item.title} />
        <span className="case-format">
          <ImageIcon size={12} />
          海报
        </span>
        <span className="case-open">
          <ArrowUpRight size={17} />
        </span>
      </div>
      <div className="case-meta">
        <span className={"catdot " + item.id} />
        {item.industry}
      </div>
      <h3>{item.title}</h3>
    </button>
  );
}
export function Field({
  name,
  label,
  form,
  set,
  options,
  area = false,
  required = false,
  placeholder = "",
  limit = 80,
}) {
  const Tag = area ? "textarea" : "input";
  return (
    <label className="field">
      {label}
      {required && <i> *</i>}
      {options ? (
        <select
          value={form[name] || ""}
          onChange={(e) => set({ ...form, [name]: e.target.value })}
        >
          <option value="">请选择</option>
          {options.map((o) => (
            <option key={o}>{o}</option>
          ))}
        </select>
      ) : (
        <Tag
          required={required}
          maxLength={limit}
          placeholder={placeholder}
          value={form[name] || ""}
          onChange={(e) => set({ ...form, [name]: e.target.value })}
        />
      )}
    </label>
  );
}
