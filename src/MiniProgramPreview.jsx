import { ActivityGuide } from "./ActivityGuide.jsx";
import React, { useEffect, useRef, useState } from "react";
import ReferenceStylePicker from "./ReferenceStylePicker.jsx";
import { PosterRecipeDialog } from "./PosterDesign.jsx";
import {
  ArrowUp,
  Camera,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Compass,
  Gift,
  Home,
  LayoutTemplate,
  Lightbulb,
  LoaderCircle,
  Megaphone,
  MessageCircleQuestion,
  Mic,
  MoreHorizontal,
  Plus,
  Search,
  Sparkles,
  Square,
  User,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api, Modal } from "./ui.jsx";
import AgentTask, { states } from "./AgentTask.jsx";
import AgentMemory from "./AgentMemory.jsx";
import {
  ConsultCard,
  DailyRecommendations,
  ContentPlanCard,
  KnowledgeCardResult,
  MaterialBuilderForm,
  MaterialQuoteCard,
  MaterialResultCard,
  QaCard,
  QuickOnboardingCard,
  groupConversations,
} from "./DailyAssistantCards.jsx";
import "./mp.css";

const root = "/agent/conversations";
const activeStates = ["planning", "queued", "running", "reviewing"];
const uid = () =>
  globalThis.crypto?.randomUUID?.() ||
  Date.now().toString(36) + Math.random().toString(36).slice(2);

const roleLabels = {
  store_owner: "门店老板",
  staff_sales: "店长/销售",
  solo_advisor: "个人顾问",
};

const scenarioIcons = {
  today: Megaphone,
  knowledge: Lightbulb,
  sales: MessageCircleQuestion,
  playbook: Gift,
  material: LayoutTemplate,
};

export default function MiniProgramPreview({
  data,
  refresh,
  tip,
  onGo,
  onOpenCredits,
  onOpenAccount,
}) {
  const [tab, setTab] = useState("home"); // home | peer | mine
  const [screen, setScreen] = useState("home"); // home | chat
  const [home, setHome] = useState({
    conversations: [],
    projects: [],
    weeks: 1,
    pending: null,
    candidateCount: 0,
    businessRole: "store_owner",
    industry: "",
    product: "",
    needsOnboarding: false,
    businessRoles: [],
    industryPresets: [],
    scenarios: [],
    recommendations: [],
    weekStrip: [],
    creditGuide: { copy: 0, poster: 4, video: 12 },
    reminders: { dailyReminder: false },
    consultQuota: null,
  });
  const [chat, setChat] = useState(null);
  const [text, setText] = useState("");
  const [asset, setAsset] = useState(null);
  const [references, setReferences] = useState([]);
  const [recipePreview, setRecipePreview] = useState(null);
  const [recipeDraft, setRecipeDraft] = useState(null);
  const composerRef = useRef(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyOnlyWork, setHistoryOnlyWork] = useState(false);
  const [historyMatches, setHistoryMatches] = useState(null);
  const [showMemory, setShowMemory] = useState(false);
  const [showProfileEdit, setShowProfileEdit] = useState(false);
  useEffect(() => {
    const q = historyQuery.trim();
    if (!q) {
      setHistoryMatches(null);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      api("/agent?q=" + encodeURIComponent(q))
        .then((res) => {
          if (!cancelled) setHistoryMatches(res.conversations || []);
        })
        .catch(() => {});
    }, 240);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [historyQuery]);

  function handleQaAction(act) {
    if (!act) return;
    if (act.type === "open_credits") {
      onOpenCredits?.();
      return;
    }
    if (act.type === "open_account") {
      setTab("mine");
      return;
    }
    if (act.type === "open_works" || act.type === "open_work") {
      setTab("mine");
      return;
    }
    if (act.type === "revise_work" && act.workRef) {
      send(act.prompt || "照这个再做", { action: "new", workRef: act.workRef }, {});
      return;
    }
    if ((act.type === "create_from_prompt" || act.type === "send_prompt") && act.prompt) {
      send(act.prompt, { action: "send" }, {});
    }
  }
  const [onboardingDismissed, setOnboardingDismissed] = useState(false);
  const [activeScenario, setActiveScenario] = useState("");
  const [refreshOffset, setRefreshOffset] = useState(0);
  const [livePlans, setLivePlans] = useState({});
  const [largeText, setLargeText] = useState(() => {
    try {
      return localStorage.getItem("trupic.largeText") === "1";
    } catch {
      return false;
    }
  });
  const [writing, setWriting] = useState({});
  const [writingErrors, setWritingErrors] = useState({});
  const [recording, setRecording] = useState(false);
  const [callMode, setCallMode] = useState(false);
  const [showMaterialModal, setShowMaterialModal] = useState(false);
  const [materialSpecs, setMaterialSpecs] = useState([]);

  const fileRef = useRef(null);
  const screenshotRef = useRef(null);
  const speechRef = useRef(null);
  const endRef = useRef(null);
  const live = useRef(true);
  const speechApi = window.SpeechRecognition || window.webkitSpeechRecognition;

  const syncHome = async (offset = 0) => {
    const h = await api("/agent" + (offset ? `?refresh=${offset}` : ""));
    if (live.current) setHome(h);
    return h;
  };

  useEffect(() => {
    live.current = true;
    syncHome().catch((e) => live.current && setError(e.message));
    return () => {
      live.current = false;
      speechRef.current?.abort();
    };
  }, [data.workspace]);

  const chatId = chat?.id;
  const hasRunning = (chat?.tasks || []).some((t) =>
    activeStates.includes(t.status),
  );
  useEffect(() => {
    if (!chatId || screen !== "chat") return;
    let alive = true,
      timer;
    const tick = async () => {
      try {
        const snap = await api(root + "/" + chatId);
        if (alive) setChat(snap);
        if (
          alive &&
          hasRunning &&
          !(snap.tasks || []).some((t) => activeStates.includes(t.status))
        ) {
          await refresh();
          await syncHome();
        }
      } catch {}
      if (alive) timer = setTimeout(tick, hasRunning ? 2000 : 12000);
    };
    timer = setTimeout(tick, hasRunning ? 1500 : 12000);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [chatId, screen, hasRunning]);

  async function run(label, fn) {
    if (busy) return;
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      if (live.current) setError(e.message);
    } finally {
      if (live.current) setBusy("");
    }
  }

  async function openChat(id) {
    await run("open", async () => {
      const c = await api(root + "/" + id + "/visit", "POST", {});
      setChat(c);
      setReferences([]);
      setShowHistory(false);
      setScreen("chat");
      setTab("home");
    });
  }

  async function startNewChat() {
    await run("new", async () => {
      const c = await api(root, "POST", {});
      setChat(c);
      setText("");
      setRecipeDraft(null);
      setAsset(null);
      setReferences([]);
      setShowHistory(false);
      setScreen("chat");
      await syncHome();
    });
  }

  async function saveQuickProfile(payload) {
    await run("send", async () => {
      const res = await api("/agent/profile/quick", "POST", payload);
      setHome((h) => ({
        ...h,
        businessRole: res.businessRole,
        industry: res.industry,
        product: res.product,
        needsOnboarding: false,
        scenarios: res.scenarios || h.scenarios,
        recommendations: res.recommendations,
        weekStrip: res.weekStrip || h.weekStrip,
        consultQuota: res.consultQuota,
      }));
      setOnboardingDismissed(true);
      setShowProfileEdit(false);
      await refresh();
      tip?.("已更新行业与今日推荐");
    });
  }

  async function recognizeOnboardingPhoto(fileObj) {
    const fd = new FormData();
    fd.append("image", fileObj);
    const uploaded = await api("/assets", "POST", fd);
    await refresh();
    return api("/agent/recognize-photo", "POST", { asset: uploaded.id });
  }

  function sendSignal(signalType, kind = "", meta = {}) {
    api("/agent/signals", "POST", { signalType, kind, meta }).catch(() => {});
  }

  async function refreshRecs() {
    const next = refreshOffset + 1;
    setRefreshOffset(next);
    const leadKind = home.recommendations?.[0]?.kind || "";
    if (leadKind) sendSignal("refresh_skip", leadKind);
    await run("refresh", async () => {
      await syncHome(next);
    });
  }

  async function runConsult({ mode, query, assetId, previousText, tweakKind }) {
    await run("send", async () => {
      const res = await api("/agent/consult", "POST", {
        mode: mode || "knowledge",
        query: (query || "").trim(),
        assetId: assetId || "",
        previousText: previousText || "",
        tweakKind: tweakKind || "",
        conversation: screen === "chat" ? chat?.id || null : null,
        requestKey: uid(),
      });
      setChat(res.conversation);
      setHome((h) => ({
        ...h,
        consultQuota: res.consultQuota || h.consultQuota,
      }));
      setActiveScenario("");
      setScreen("chat");
      setTab("home");
      await syncHome();
    });
  }

  async function handleScreenshotReply(e) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    await run("upload", async () => {
      const fd = new FormData();
      fd.append("image", f);
      const uploaded = await api("/assets", "POST", fd);
      const res = await api("/agent/consult/screenshot", "POST", {
        asset: uploaded.id,
        note: text.trim(),
        conversation: screen === "chat" ? chat?.id || null : null,
        requestKey: uid(),
      });
      setText("");
      setActiveScenario("");
      setChat(res.conversation);
      if (res.consultQuota) setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
      setScreen("chat");
      setTab("home");
      await refresh();
      await syncHome();
    });
  }

  async function openMaterialBuilder(specKind) {
    await run("send", async () => {
      if (!materialSpecs.length) {
        const res = await api("/agent/materials/specs");
        if (live.current) setMaterialSpecs(res.specs || []);
      }
      if (live.current) setShowMaterialModal(specKind);
    });
  }

  async function uploadMaterialQr(fileObj) {
    const fd = new FormData();
    fd.append("image", fileObj);
    const uploaded = await api("/assets", "POST", fd);
    await refresh();
    return api("/agent/materials/decode-qr", "POST", { asset: uploaded.id });
  }

  async function quoteMaterial(payload) {
    await run("send", async () => {
      const res = await api("/agent/materials/quote", "POST", {
        ...payload,
        conversation: screen === "chat" ? chat?.id || null : null,
      });
      setShowMaterialModal(false);
      if (res.conversation) {
        setChat(res.conversation);
        setScreen("chat");
        setTab("home");
      }
      await syncHome();
    });
  }

  async function restyleMaterial(quoteData, nextStyle) {
    const p = quoteData.params || quoteData.preflight || {};
    await quoteMaterial({
      specKind: quoteData.spec?.kind || p.kind || "x_stand",
      widthMm: p.widthMm,
      heightMm: p.heightMm,
      style: nextStyle,
      title: p.title,
      subtitle: p.subtitle || "",
      details: p.details || "",
      qrUrl: p.qrUrl || "",
      qrAsset: p.qrAsset || "",
      asset: p.asset || "",
      openChat: true,
    });
  }

  async function convertConsult(card, targetKind, extra = {}) {
    await run("send", async () => {
      const res = await api("/agent/consult/convert", "POST", {
        card,
        targetKind,
        ...extra,
        conversation: chat?.id || null,
      });
      setChat(res.conversation);
      setHome((h) => ({
        ...h,
        consultQuota: res.consultQuota || h.consultQuota,
      }));
      await syncHome();
    });
  }

  async function confirmCampaign(card, payload) {
    await run("send", async () => {
      const cidKey = card.campaignId || uid();
      const res = await api(`/agent/campaigns/${cidKey}/confirm`, "POST", {
        ...payload,
        conversation: chat?.id || null,
      });
      setChat(res.conversation);
      await syncHome();
      for (const tid of res.createdTaskIds || []) {
        const createdTask = res.conversation.tasks?.find((t) => t.id === tid);
        if (
          createdTask &&
          (createdTask.status === "waiting_copy" ||
            createdTask.status === "waiting_script") &&
          !createdTask.options.length
        ) {
          generateOptions(res.conversation.id, createdTask);
        }
      }
      tip?.(`已确认规则，仅生成已勾选的 ${res.selectedMaterials?.length || 0} 项`);
    });
  }

  async function produceMaterial(quoteData) {
    await run("send", async () => {
      const res = await api("/agent/materials/produce", "POST", {
        quote: quoteData.quote,
        confirmedCost: quoteData.cost,
        conversation: chat?.id || null,
        requestKey: "mat-" + (quoteData.quoteId || uid()),
      });
      if (res.conversation) setChat(res.conversation);
      await refresh();
      await syncHome();
      tip?.("制作版 PDF 已生成，可直接下载发给广告店");
    });
  }

  async function generatePlan(days) {
    await run("send", async () => {
      const res = await api("/agent/content-plans", "POST", {
        days,
        openChat: true,
        conversation: screen === "chat" ? chat?.id || null : null,
      });
      if (res.plan) setLivePlans((old) => ({ ...old, [res.plan.id]: res.plan }));
      if (res.conversation) {
        setChat(res.conversation);
        setScreen("chat");
        setTab("home");
      }
      setActiveScenario("");
      await syncHome();
    });
  }

  async function actPlanItem(planId, index, itemAction, targetKind) {
    await run("send", async () => {
      const res = await api(
        `/agent/content-plans/${planId}/items/${index}/action`,
        "POST",
        {
          action: itemAction,
          targetKind: targetKind || "poster",
          conversation: chat?.id || null,
        },
      );
      if (res.plan) setLivePlans((old) => ({ ...old, [res.plan.id]: res.plan }));
      if (res.conversation) setChat(res.conversation);
      await syncHome();
    });
  }

  async function toggleDailyReminder() {
    const next = !home.reminders?.dailyReminder;
    setHome((h) => ({
      ...h,
      reminders: { ...(h.reminders || {}), dailyReminder: next },
    }));
    try {
      await api("/agent/preferences", "POST", { dailyReminder: next });
      tip?.(next ? "已开启每日提醒，可随时关闭" : "已关闭每日提醒");
    } catch (e) {
      setHome((h) => ({
        ...h,
        reminders: { ...(h.reminders || {}), dailyReminder: !next },
      }));
      setError(e.message);
    }
  }

  function toggleLargeText() {
    const next = !largeText;
    setLargeText(next);
    try {
      localStorage.setItem("trupic.largeText", next ? "1" : "0");
    } catch {}
  }

  async function generateOptions(cid, t) {
    const id = t.id,
      rev = t.revision;
    setWriting((old) => ({ ...old, [id]: rev }));
    setWritingErrors((old) => ({ ...old, [id]: null }));
    try {
      const next = await api("/agent/tasks/" + id + "/options", "POST", {
        revision: rev,
      });
      if (live.current) {
        setChat((c) =>
          c?.id === cid
            ? {
                ...c,
                tasks: c.tasks.map((card) =>
                  card.id === id && card.revision === rev ? next : card,
                ),
              }
            : c,
        );
      }
    } catch (e) {
      if (live.current)
        setWritingErrors((old) => ({
          ...old,
          [id]: { revision: rev, message: e.message },
        }));
    } finally {
      if (live.current)
        setWriting((old) => (old[id] === rev ? { ...old, [id]: null } : old));
    }
  }

  async function send(rawText, extra = {}, customOpts = null) {
    const content = (rawText ?? text).trim();
    const finalText = content || (asset ? "用这张商品图做一张海报" : "");
    if (!finalText) return;
    await run("send", async () => {
      const c =
        screen === "chat" && chat ? chat : await api(root, "POST", {});
      const opts =
        customOpts ??
        { ...(asset ? { asset: asset.id, assetMode: "original" } : {}), ...(references.length ? {references} : {}),
          ...(rawText == null && recipeDraft && screen === "home" ? {kind: "poster", recipeId: recipeDraft.id, fontId: recipeDraft.fontId} : {}) };
      const body = { text: finalText, options: opts, requestKey: uid(), ...extra };
      if (!extra.action && c.tasks?.length) {
        const latest = c.tasks.at(-1);
        body.task = latest.id;
        body.revision = latest.revision;
      }
      const reply = await api(root + "/" + c.id + "/messages", "POST", body);
      setChat(reply);
      setScreen("chat");
      setText("");
      setAsset(null);
      setReferences([]);
      setRecipeDraft(null);
      await syncHome();
      requestAnimationFrame(() =>
        endRef.current?.scrollIntoView({ behavior: "smooth" }),
      );
      const latest = reply.tasks?.at(-1);
      if (
        (latest?.status === "waiting_copy" ||
          latest?.status === "waiting_script") &&
        !latest.options.length
      ) {
        generateOptions(reply.id, latest);
      }
      if (callMode) speakLatest(reply);
    });
  }

  function speakLatest(c) {
    const last = [...(c?.messages || [])]
      .reverse()
      .find((m) => m.role === "assistant" && m.text);
    if (!last?.text || !window.speechSynthesis) return;
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(last.text.slice(0, 180));
      u.lang = "zh-CN";
      window.speechSynthesis.speak(u);
    } catch {}
  }

  async function action(t, verb, job, option = 0) {
    if (verb === "options") return generateOptions(chat.id, t);
    await run(verb, async () => {
      if (verb === "retry") await api("/jobs/" + job + "/retry", "POST", {});
      else
        await api("/agent/tasks/" + t.id + "/" + verb, "POST", {
          option,
          revision: t.revision,
          quoteId: t.quoteId,
          confirmedCost: t.cost,
          approvalType: "production",
          requestKey: "approve-" + t.quoteId,
        });
      setChat(await api(root + "/" + chat.id));
      await syncHome();
      await refresh();
    });
  }

  async function decideCandidate(cand, accept) {
    await run("mem", async () => {
      await api(
        "/agent/memory/" + cand.id + (accept ? "/confirm" : "/dismiss"),
        "POST",
        { version: cand.version },
      );
      if (chat) setChat(await api(root + "/" + chat.id));
      await syncHome();
      tip(accept ? `已记住「${cand.name}」` : "已忽略");
    });
  }

  async function onPickPhoto(e) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    await run("upload", async () => {
      const form = new FormData();
      form.append("image", f);
      const uploaded = await api("/assets", "POST", form);
      setAsset(uploaded);
      await refresh();
    });
  }

  function toggleVoice(continuous = false) {
    if (recording) {
      speechRef.current?.stop();
      setRecording(false);
      if (!continuous) setCallMode(false);
      return;
    }
    if (!speechApi) {
      setError("当前浏览器不支持语音听写，请直接打字或使用微信真机体验。");
      return;
    }
    const rec = new speechApi();
    speechRef.current = rec;
    rec.lang = "zh-CN";
    rec.onresult = (e) => {
      const spoken = e.results[0][0].transcript;
      if (continuous) {
        send(spoken);
      } else {
        setText((v) => (v + spoken).slice(0, 1200));
      }
    };
    rec.onend = () => setRecording(false);
    rec.onerror = () => {
      setRecording(false);
      setError("没有听清楚，请再点一次麦克风。");
    };
    try {
      rec.start();
      setRecording(true);
      if (continuous) {
        setCallMode(true);
        setScreen("chat");
      }
    } catch {
      setError("无法开启麦克风。");
    }
  }

  const messages = chat?.messages || [];
  const latestCard = new Map(
    messages.filter((m) => m.kind === "task").map((m) => [m.task, m.seq]),
  );
  const cards = new Map((chat?.tasks || []).map((t) => [t.id, t]));
  const pendingCand = chat?.candidates?.[0] || null;

  return (
    <div className="mp-stage">
      <div className="mp-desktop-bar">
        <span>响指出片小程序实时体验 · 懂生意的随身助理（390 × 844 · 连接本机真实后端）</span>
        <button type="button" onClick={() => onGo("home")}>
          切换到桌面网页版
        </button>
      </div>

      <div
        className={"mp-phone" + (largeText ? " mp-large-text" : "")}
        role="application"
        aria-label="响指出片小程序"
      >
        {/* Authentic WeChat Mini Program Nav Bar */}
        <header className="mp-wx-nav">
          <div className="mp-wx-left">
            {screen === "chat" && tab === "home" && (
              <button
                type="button"
                className="mp-back-btn"
                onClick={() => {
                  setCallMode(false);
                  speechRef.current?.abort();
                  setScreen("home");
                  syncHome().catch(() => {});
                }}
              >
                <ChevronLeft size={19} />
                返回
              </button>
            )}
          </div>
          <strong className="mp-wx-title">
            {tab === "works" ? (
              "我的作品"
            ) : tab === "mine" ? (
              "我的"
            ) : screen === "chat" ? (
              "懂生意的随身助理"
            ) : (
              <span className="mp-wx-brand-stack">
                <b>响指出片</b>
                <small>懂生意的随身助理</small>
              </span>
            )}
          </strong>
          <div className="mp-wx-capsule" aria-hidden="true">
            <MoreHorizontal size={15} />
            <i />
            <span className="mp-wx-dot" />
          </div>
        </header>

        <input
          type="file"
          accept="image/jpeg,image/png,image/webp"
          ref={fileRef}
          hidden
          onChange={onPickPhoto}
        />
        <input
          type="file"
          accept="image/jpeg,image/png,image/webp"
          ref={screenshotRef}
          hidden
          onChange={handleScreenshotReply}
        />

        {/* Body */}
        <div className="mp-body">
          {tab === "home" && screen === "home" && (
            <div className="mp-home">
              <div className="mp-home-bar">
                <button
                  type="button"
                  className="mp-id-pill"
                  onClick={() => setShowProfileEdit((v) => !v)}
                >
                  <img src="/favicon.svg" alt="" />
                  <span>
                    {home.industry ? home.industry : "选择行业"}
                  </span>
                  {home.industry && <em>换</em>}
                </button>
                <div className="mp-home-actions">
                  {home.consultQuota && (
                    <span className="mp-quota-pill">
                      免费 {home.consultQuota.remaining} 次
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={async () => {
                      await syncHome();
                      setShowHistory((v) => !v);
                    }}
                  >
                    <Clock3 size={14} />
                    做过的事
                  </button>
                </div>
              </div>

              {showHistory && (
                <div className="mp-history-sheet">
                  <div className="mp-sheet-head">
                    <b>做过的事</b>
                    <div className="mp-hist-filters">
                      <button
                        type="button"
                        className={"mp-hist-chip" + (!historyOnlyWork ? " active" : "")}
                        onClick={() => setHistoryOnlyWork(false)}
                      >
                        全部
                      </button>
                      <button
                        type="button"
                        className={"mp-hist-chip" + (historyOnlyWork ? " active" : "")}
                        onClick={() => setHistoryOnlyWork(true)}
                      >
                        含成品
                      </button>
                      <button type="button" onClick={() => setShowHistory(false)}>
                        <X size={16} />
                      </button>
                    </div>
                  </div>
                  {home.conversations.length > 0 && (
                    <div className="mp-hist-search">
                      <Search size={13} />
                      <input
                        type="search"
                        value={historyQuery}
                        onChange={(e) => setHistoryQuery(e.target.value)}
                        placeholder="搜历史对话或问过的问题…"
                        aria-label="搜索历史对话"
                      />
                      {historyQuery && (
                        <button type="button" onClick={() => setHistoryQuery("")}>
                          <X size={12} />
                        </button>
                      )}
                    </div>
                  )}
                  {(() => {
                    const sourceList = historyQuery.trim() && historyMatches !== null
                      ? historyMatches
                      : home.conversations;
                    const groups = groupConversations(
                      sourceList,
                      historyQuery.trim() && historyMatches !== null ? "" : historyQuery,
                      historyOnlyWork,
                    );
                    if (home.conversations.length === 0) {
                      return <p className="mp-muted">暂无对话</p>;
                    }
                    if (groups.length === 0) {
                      return (
                        <p className="mp-muted">
                          {historyQuery.trim() ? "没找到匹配的历史对话" : "暂无含成品的对话"}
                        </p>
                      );
                    }
                    return groups.map((group) => (
                      <div key={group.key} className="mp-hist-group">
                        <div className="mp-hist-date">{group.label}</div>
                        {group.items.map((c) => (
                          <button
                            key={c.id}
                            type="button"
                            className="mp-hist-row"
                            onClick={() => openChat(c.id)}
                          >
                            <div className="mp-hist-row-main">
                              <div className="mp-hist-row-head">
                                <span>{c.title}</span>
                                {c.hasWork && (
                                  <i className="mp-work-badge">
                                    {c.workCount > 1 ? `${c.workCount}份成品` : "含成品"}
                                  </i>
                                )}
                              </div>
                              {c.preview && <small>{c.preview}</small>}
                            </div>
                            {c.activeStatus && <em>{states[c.activeStatus]}</em>}
                          </button>
                        ))}
                      </div>
                    ));
                  })()}
                </div>
              )}

              {((home.needsOnboarding && !onboardingDismissed) ||
                showProfileEdit) && (
                <div className="mp-onboard-wrap">
                  <QuickOnboardingCard
                    industryPresets={home.industryPresets}
                    businessRoles={home.businessRoles}
                    initialIndustry={home.industry}
                    initialRole={home.businessRole}
                    busy={!!busy}
                    onSubmit={saveQuickProfile}
                    onRecognizePhoto={recognizeOnboardingPhoto}
                    onSkip={() => {
                      setOnboardingDismissed(true);
                      setShowProfileEdit(false);
                    }}
                  />
                </div>
              )}

              {asset && (
                <div className="mp-photo-box">
                  <img src={asset.original} alt={asset.name} />
                  <div>
                    <span>{asset.name}</span>
                    <button type="button" onClick={() => setAsset(null)}>
                      移除
                    </button>
                  </div>
                </div>
              )}

              <div className="mp-compose-card">
                {recipeDraft && <small>同款 · {recipeDraft.name}</small>}
                <textarea
                  ref={composerRef}
                  rows={2}
                  maxLength={1200}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={
                    asset
                      ? "想用这张图做什么？"
                      : "说说你的需求…"
                  }
                />
                <ReferenceStylePicker assets={data.assets} references={references} onChange={setReferences} busy={busy} perform={run} refresh={refresh} />
                <div className="mp-compose-foot">
                  <button
                    type="button"
                    className="mp-photo-btn"
                    disabled={!!busy}
                    onClick={() => fileRef.current?.click()}
                  >
                    <Camera size={16} />
                    {asset ? "换图" : "发图"}
                  </button>
                  <div className="mp-compose-right">
                    <button
                      type="button"
                      className={"mp-voice-btn" + (recording ? " listening" : "")}
                      disabled={!!busy}
                      onClick={() => toggleVoice(false)}
                    >
                      {recording ? <Square size={14} /> : <Mic size={15} />}
                      {recording ? "结束" : "说需求"}
                    </button>
                    <button
                      type="button"
                      className="mp-send-btn"
                      disabled={!!busy || !(text.trim() || asset)}
                      onClick={() => send()}
                    >
                      {busy === "send" ? (
                        <LoaderCircle size={15} className="spin" />
                      ) : (
                        <>
                          {asset && !text.trim() ? "做海报" : "发送"}
                          <ArrowUp size={15} />
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>

              {error && <p className="mp-error">{error}</p>}

              {home.scenarios?.length > 0 && (() => {
                const selected = home.scenarios.find((s) => s.id === activeScenario);
                return (
                  <div className="mp-sc-sec">
                    <div className="mp-sc-grid">
                      {home.scenarios.map((sc) => {
                        const Icon = scenarioIcons[sc.id] || Sparkles;
                        return (
                          <button
                            key={sc.id}
                            type="button"
                            className={
                              "da-scenario-btn" +
                              (activeScenario === sc.id ? " active" : "")
                            }
                            disabled={!!busy}
                            onClick={() =>
                              setActiveScenario((cur) => (cur === sc.id ? "" : sc.id))
                            }
                          >
                            <Icon size={13} />
                            <span>{sc.label}</span>
                          </button>
                        );
                      })}
                    </div>
                    {selected?.action === "content_plan" && (
                      <div className="da-quick-panel">
                        <div className="da-quick-head">
                          <span>选题天数 · 免费</span>
                        </div>
                        <div className="da-quick-chips">
                          {[3, 7, 30].map((d) => (
                            <button
                              key={d}
                              type="button"
                              className="da-pick-chip"
                              disabled={!!busy}
                              onClick={() => generatePlan(d)}
                            >
                              {d === 3 ? "3 天" : d === 7 ? "7 天" : "30 天"}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                    {selected?.action === "material" && (
                      <div className="da-quick-panel">
                        <div className="da-quick-head">
                          <span>物料用在哪里？</span>
                        </div>
                        <div className="da-quick-chips">
                          {(selected.placements || []).map((pl) => (
                            <button
                              key={pl.id}
                              type="button"
                              className="da-pick-chip"
                              disabled={!!busy}
                              onClick={() => {
                                setActiveScenario("");
                                if (pl.specKind && pl.specKind !== "phone") {
                                  openMaterialBuilder(pl.specKind);
                                } else {
                                  send(pl.text);
                                }
                              }}
                            >
                              {pl.label} · {pl.desc}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                    {selected?.picks?.length > 0 && (
                      <div className="da-quick-panel">
                        <div className="da-quick-head">
                          <span>
                            {selected.id === "sales"
                              ? "顾客怎么问？"
                              : selected.id === "playbook"
                                ? "活动目标"
                                : "顾客常问"}
                          </span>
                        </div>
                        <div className="da-quick-chips">
                          {selected.id === "sales" && (
                            <button
                              type="button"
                              className="da-pick-chip active"
                              disabled={!!busy}
                              onClick={() => screenshotRef.current?.click()}
                            >
                              上传顾客截图
                            </button>
                          )}
                          {selected.picks.map((pick) => (
                            <button
                              key={pick.label}
                              type="button"
                              className="da-pick-chip"
                              disabled={!!busy}
                              onClick={() =>
                                runConsult({
                                  mode: selected.mode,
                                  query: pick.query,
                                  assetId: pick.assetId,
                                })
                              }
                            >
                              {pick.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}

              {(() => {
                const upcoming = (home.weekStrip || [])
                  .slice(0, 5)
                  .find((d) => d.badge && d.badge !== "周末");
                if (!upcoming) return null;
                return (
                  <button
                    type="button"
                    className="da-node-banner"
                    disabled={!!busy}
                    onClick={() =>
                      runConsult({
                        mode: upcoming.mode || "knowledge",
                        query: upcoming.query,
                      })
                    }
                  >
                    <span>
                      <i className="da-node-dot" aria-hidden="true" />
                      {upcoming.isToday ? "今天 " : `${upcoming.shortDate} `}
                      <b>{upcoming.badge}</b> · 准备节日内容
                    </span>
                    <ChevronRight size={14} />
                  </button>
                );
              })()}

              <DailyRecommendations
                recommendations={home.recommendations}
                busy={!!busy}
                onRefresh={refreshRecs}
                onOpen={runConsult}
                tip={tip}
                compact
              />

              {home.pending && (
                <div className="mp-resume-section">
                  <h2>接着做</h2>
                  <button
                    type="button"
                    className="mp-pending-dark"
                    onClick={() => openChat(home.pending.conversation)}
                  >
                    <div className="mp-pending-top">
                      <span>
                        <i />
                        {states[home.pending.status] || "进行中"}
                      </span>
                      {home.pending.cost != null && (
                        <b>{home.pending.cost} 积分</b>
                      )}
                    </div>
                    <div className="mp-pending-btm">
                      <span>{home.pending.title || "未完成的创作任务"}</span>
                      <em>
                        {home.pending.status === "quoted" ? "核对报价" : "继续"} ›
                      </em>
                    </div>
                  </button>
                </div>
              )}

              <div className="mp-extra-row">
                <button type="button" onClick={() => toggleVoice(true)}>
                  连续语音对话 ›
                </button>
                <button type="button" onClick={() => onGo("studio")}>
                  实拍朋友圈 ›
                </button>
              </div>
            </div>
          )}

          {tab === "home" && screen === "chat" && (
            <div className="mp-chat">
              <div className="mp-chat-head">
                <h2>{chat?.title || "经营助理"}</h2>
                <div>
                  <button
                    type="button"
                    onClick={async () => {
                      await syncHome();
                      setShowHistory((v) => !v);
                    }}
                  >
                    做过的事
                  </button>
                  <button type="button" onClick={startNewChat}>
                    <Plus size={14} />
                    新开一条
                  </button>
                </div>
              </div>

              {showHistory && (
                <div className="mp-history-sheet">
                  {home.conversations.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      className="mp-hist-row"
                      onClick={() => openChat(c.id)}
                    >
                      <span>{c.title}</span>
                      {c.activeStatus && <em>{states[c.activeStatus]}</em>}
                    </button>
                  ))}
                </div>
              )}

              <div className="mp-turns">
                {messages.map((m) => {
                  if (m.kind === "task") {
                    if (latestCard.get(m.task) !== m.seq) return null;
                    const t = cards.get(m.task);
                    return (
                      t && (
                        <AgentTask
                          key={m.seq}
                          task={t}
                          busy={!!busy}
                          writing={writing[t.id] === t.revision}
                          writingError={
                            writingErrors[t.id]?.revision === t.revision
                              ? writingErrors[t.id].message
                              : ""
                          }
                          action={action}
                          send={(txt, ex, op) => send(txt, ex, op)}
                          edit={() => {}}
                          tip={tip}
                          onOpenMemory={() => setShowMemory(true)}
                        />
                      )
                    );
                  }
                  if (m.kind === "qa")
                    return (
                      <QaCard
                        key={m.seq}
                        message={m}
                        busy={!!busy}
                        onAction={handleQaAction}
                        onOpenMemory={() => setShowMemory(true)}
                        tip={tip}
                      />
                    );
                  if (m.kind === "consult")
                    return (
                      <ConsultCard
                        key={m.seq}
                        card={m.card}
                        busy={!!busy}
                        onConvert={convertConsult}
                        onConfirmCampaign={confirmCampaign}
                        onSignal={sendSignal}
                        onTweak={(card, instruction, tweakKind) =>
                          runConsult({
                            mode: card.mode === "screenshot_reply" ? "sales_coach" : card.mode || "knowledge",
                            query: `关于「${card.headline || card.title}」：${instruction}`,
                            previousText: card.sayDirectly || card.socialPost || "",
                            tweakKind: tweakKind || "",
                          })
                        }
                        tip={tip}
                      />
                    );
                  if (m.kind === "knowledge_card")
                    return (
                      <KnowledgeCardResult
                        key={m.seq}
                        knowledgeCard={m.knowledgeCard}
                        busy={!!busy}
                        onSignal={sendSignal}
                        onRestyle={(sourceCard, theme, format) =>
                          convertConsult(sourceCard, format, { theme })
                        }
                        tip={tip}
                      />
                    );
                  if (m.kind === "material_quote")
                    return (
                      <MaterialQuoteCard
                        key={m.seq}
                        quoteData={m.quote}
                        busy={!!busy}
                        onProduce={produceMaterial}
                        onRestyle={restyleMaterial}
                      />
                    );
                  if (m.kind === "material_result")
                    return (
                      <MaterialResultCard key={m.seq} material={m.material} onSignal={sendSignal} />
                    );
                  if (m.kind === "content_plan")
                    return (
                      <ContentPlanCard
                        key={m.seq}
                        plan={livePlans[m.planId] || m.plan}
                        busy={!!busy}
                        creditGuide={home.creditGuide}
                        onItemAction={actPlanItem}
                      />
                    );
                  if (m.kind === "topics")
                    return (
                      <div className="mp-bubble assistant" key={m.seq}>
                        <b>本周可以做什么</b>
                        {m.items.map((r, i) => (
                          <button
                            key={r.topicId}
                            type="button"
                            className="mp-topic-btn"
                            onClick={() =>
                              send(
                                r.brief,
                                { action: "new" },
                                { topicId: r.topicId },
                              )
                            }
                          >
                            {i + 1}. {r.title} ›
                          </button>
                        ))}
                      </div>
                    );
                  if (m.kind === "switch")
                    return (
                      <div className="mp-bubble assistant" key={m.seq}>
                        这是新任务，要在哪里继续？
                        <div className="mp-inline-row">
                          <button
                            type="button"
                            className="agent-chip-primary"
                            onClick={() =>
                              send(m.text, { action: "branch" }, m.options)
                            }
                          >
                            另开对话
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              send(m.text, { action: "here" }, m.options)
                            }
                          >
                            留在这里
                          </button>
                        </div>
                      </div>
                    );
                  return (
                    <div className={"mp-bubble " + m.role} key={m.seq}>
                      {m.asset && (
                        <img
                          className="mp-msg-img"
                          src={"/api/assets/" + m.asset + "/original"}
                          alt=""
                        />
                      )}
                      <div>{m.text}</div>
                      {m.recalled?.length > 0 && (
                        <small className="mp-recalled">
                          已参考记忆：{m.recalled.map((r) => r.name).join("、")}
                        </small>
                      )}
                    </div>
                  );
                })}
                <div ref={endRef} />
              </div>

              {messages.length > 0 && (
                <div className="mp-speak-row">
                  <button type="button" onClick={() => speakLatest(chat)}>
                    <Volume2 size={14} />
                    朗读最近回复
                  </button>
                </div>
              )}

              {pendingCand && (
                <div className="mp-cand-card">
                  <span>
                    <Sparkles size={13} />
                    长期记住吗？<b>{pendingCand.name}</b>：{pendingCand.value}
                  </span>
                  <div>
                    <button
                      type="button"
                      className="agent-chip-primary"
                      onClick={() => decideCandidate(pendingCand, true)}
                    >
                      记住
                    </button>
                    <button
                      type="button"
                      onClick={() => decideCandidate(pendingCand, false)}
                    >
                      不用
                    </button>
                  </div>
                </div>
              )}

              <div className="mp-compose-card compact">
                {asset && (
                  <div className="mp-photo-box">
                    <img src={asset.original} alt="" />
                    <span>{asset.name}</span>
                    <button type="button" onClick={() => setAsset(null)}>
                      移除
                    </button>
                  </div>
                )}
                <textarea
                  rows={2}
                  maxLength={1200}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="商品、活动，或想调整的地方…"
                />
                <ReferenceStylePicker assets={data.assets} references={references} onChange={setReferences} busy={busy} perform={run} refresh={refresh} />
                <div className="mp-compose-foot">
                  <div className="mp-compose-left">
                    <button
                      type="button"
                      onClick={() => fileRef.current?.click()}
                    >
                      加照片
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleVoice(false)}
                    >
                      {recording ? "结束听写" : "语音听写"}
                    </button>
                  </div>
                  <button
                    type="button"
                    className="mp-send-btn"
                    disabled={!!busy || !(text.trim() || asset)}
                    onClick={() => send()}
                  >
                    发送
                  </button>
                </div>
              </div>

              {callMode && (
                <div className="mp-live-call">
                  <div>
                    <b>连续语音对话</b>
                    <small>{recording ? "正在听…" : "点按钮继续说话"}</small>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setCallMode(false);
                      setRecording(false);
                      speechRef.current?.abort();
                    }}
                  >
                    结束通话
                  </button>
                </div>
              )}
              {error && <p className="mp-error">{error}</p>}
            </div>
          )}

          {tab === "peer" && (
            <div className="mp-list-page">
              <div className="mp-peer-head">
                <b>同行在发</b>
                <small>选一张样张，查看提示词和制作步骤。</small>
              </div>
              <ActivityGuide />
              {data.posterRecipes.map((ex) => (
                <div key={ex.id} className="mp-peer-card">
                  <button type="button" className="gallery-cover" onClick={() => setRecipePreview(ex)} aria-label={"查看" + ex.name + "的同款做法"}>
                    <img src={ex.image} alt={ex.name + "样张"} loading="lazy" />
                  </button>
                  <div className="mp-peer-info">
                    <b>{ex.name}</b>
                    <small>{ex.category}</small>
                    <button
                      type="button"
                      className="da-primary-btn da-compact-btn"
                      disabled={!!busy}
                      onClick={() => setRecipePreview(ex)}
                    >
                      查看同款做法
                    </button>
                  </div>
                </div>
              ))}
              {(data.recs || []).map((r) => (
                <button
                  key={r.id}
                  type="button"
                  className="mp-work-item"
                  onClick={() => {
                    setTab("home");
                    send(r.brief);
                  }}
                >
                  <div>
                    <b>{r.title}</b>
                    <small>{r.tag} · 点一下我也做一个</small>
                  </div>
                  <ChevronRight size={16} />
                </button>
              ))}
            </div>
          )}

          {tab === "mine" && (
            <div className="mp-list-page">
              <div className="mp-mine-card">
                <div>
                  <b>{data.profile.name || "我的小店"}</b>
                  <small>
                    {home.industry || data.profile.industry || "点首页选行业"} ·{" "}
                    {roleLabels[home.businessRole] || "门店老板"}
                  </small>
                </div>
                <button
                  type="button"
                  className="pa-credit-pill"
                  onClick={onOpenCredits}
                >
                  <Zap size={13} fill="currentColor" />
                  {data.credits} 积分
                  {home.creditGuide?.poster > 0 &&
                    ` ≈${Math.floor((data.credits || 0) / home.creditGuide.poster)}张图`}
                </button>
              </div>
              <div className="mp-menu-group">
                <span className="mp-group-kicker">日常偏好</span>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={toggleDailyReminder}
                >
                  <span>每天提醒我看今日 3 条</span>
                  <em className={"mp-switch-tag" + (home.reminders?.dailyReminder ? " on" : "")}>
                    {home.reminders?.dailyReminder ? "已开" : "关闭"}
                  </em>
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={toggleLargeText}
                >
                  <span>大字模式（看得更清）</span>
                  <em className={"mp-switch-tag" + (largeText ? " on" : "")}>
                    {largeText ? "已开" : "关闭"}
                  </em>
                </button>
              </div>
              <div className="mp-menu-group">
                <span className="mp-group-kicker">资产与店铺</span>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => setShowMemory(true)}
                >
                  <span>记住的事</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => onGo("works")}
                >
                  <span>我的作品（{data.works.length}）</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={onOpenCredits}
                >
                  <span>套餐与积分余额</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => onGo("profile")}
                >
                  <span>店铺资料与行业标签</span>
                  <ChevronRight size={15} />
                </button>
              </div>
              <div className="mp-menu-group">
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={onOpenAccount}
                >
                  <span>账号登录与同步</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => onGo("home")}
                >
                  <span>切换到桌面网页版</span>
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Authentic WeChat Bottom Tab Bar */}
        {!(tab === "home" && screen === "chat") && (
          <nav className="mp-tabbar" aria-label="小程序底部导航">
            <button
              type="button"
              className={tab === "home" ? "active" : ""}
              onClick={() => {
                setTab("home");
                setScreen("home");
              }}
            >
              <Home size={20} />
              <span>今天</span>
            </button>
            <button
              type="button"
              className={tab === "peer" ? "active" : ""}
              onClick={() => setTab("peer")}
            >
              <Compass size={20} />
              <span>同行在发</span>
            </button>
            <button
              type="button"
              className={tab === "mine" ? "active" : ""}
              onClick={() => setTab("mine")}
            >
              <User size={20} />
              <span>我的</span>
            </button>
          </nav>
        )}
      </div>

      {recipePreview && <PosterRecipeDialog recipe={recipePreview} onClose={() => setRecipePreview(null)}
        onUse={recipe => {
          setRecipePreview(null);
          setRecipeDraft(recipe);
          setText(recipe.brief);
          setChat(null);
          setActiveScenario("");
          setScreen("home");
          setTab("home");
          requestAnimationFrame(() => composerRef.current?.focus());
        }} />}
      {showMaterialModal && (
        <Modal title="门店印刷物料" onClose={() => setShowMaterialModal(false)}>
          <MaterialBuilderForm
            specs={materialSpecs}
            placements={home.scenarios?.find((s) => s.id === "material")?.placements}
            initialKind={showMaterialModal}
            assets={data.assets}
            busy={!!busy}
            onQuote={quoteMaterial}
            onUploadQr={uploadMaterialQr}
            onQuickPoster={() => {
              setShowMaterialModal(false);
              send("帮我做一张发朋友圈的手机宣传海报");
            }}
          />
        </Modal>
      )}

      {showMemory && (
        <AgentMemory
          conversationId={chat?.id}
          project={chat?.project}
          assets={data.assets}
          weeks={home.weeks}
          onWeeks={(weeks) => setHome((h) => ({ ...h, weeks }))}
          onChanged={() => {
            syncHome();
            if (chat?.id) api(root + "/" + chat.id).then(setChat).catch(() => {});
          }}
          onClose={() => setShowMemory(false)}
        />
      )}
    </div>
  );
}
