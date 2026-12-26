import { Dislike } from "./DeveloperFeedback.jsx";
import { PhotoSource } from "./PhotoSource.jsx";
import { useDailyReminder } from "./DailyReminder.jsx";
import { HomeDesk } from "./TodayAction.jsx";
import { reviewScreenshot } from "./ScreenshotReview.jsx";
import { postAgentMessage, useAgentDraft, useReplyScroll } from "./agentConversation.js";
import { copyContent as copyResult, saveContent } from "./contentUse.js";
import ShotClips, { clipInputs } from "./ShotClips.jsx";
import { Promotion } from "./Growth.jsx";
import { ActivityGuide } from "./ActivityGuide.jsx";
import React, { useEffect, useRef, useState } from "react";
import ReferenceStylePicker from "./ReferenceStylePicker.jsx";
import { PosterRecipeDialog } from "./PosterDesign.jsx";
import {
  ArrowUp,
  AudioLines,
  Bell,
  BookOpen,
  Users,
  Camera,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Compass,
  Home,
  ImagePlus,
  Images,
  LayoutTemplate,
  LoaderCircle,
  Menu,
  MessageSquare,
  Mic,
  MoreHorizontal,
  Phone,
  Plus,
  Search,
  Settings2,
  Sparkles,
  Square,
  User,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api, AssistantGreeting, AssistantIdentity, Brand, Modal, creationDock, scenarioLabel, tagline } from "./ui.jsx";
import AgentTask, { states } from "./AgentTask.jsx";
import AgentMemory from "./AgentMemory.jsx";
import StoreAssetsModal from "./StoreAssetsModal.jsx";
import StoreTeamModal from "./StoreTeamModal.jsx";
import {
  ConsultCard,
  ShopStory,
  BusinessPicks,
  DailyRecommendations,
  ContentPlanCard,
  KnowledgeCardResult,
  KnowledgeQuote,
  useConsultConversion,
  MaterialBuilderForm,
  loadMaterialBuilder,
  MaterialQuoteCard,
  MaterialResultCard,
  QaCard,
  QuickOnboardingCard,
  useAgentHome,
  groupConversations,
} from "./DailyAssistantCards.jsx";
import WorkHistory from "./WorkHistory.jsx";
import PromotionShelf from "./PromotionShelf.jsx";
import "./mp.css";

const root = "/agent/conversations";
const activeStates = ["planning", "queued", "running", "reviewing"];
const uid = () =>
  globalThis.crypto?.randomUUID?.() ||
  Date.now().toString(36) + Math.random().toString(36).slice(2);

const roleLabels = {
  store_owner: "门店老板",
  staff_sales: "店员",
  solo_advisor: "独立创作者",
};

export default function MiniProgramPreview({
  data,
  refresh,
  tip,
  onGo,
  onOpenCredits,
  onOpenAccount,
  onFeedback,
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
  const [editor, setEditor] = useAgentDraft(data.workspace, home.industry, home.businessRole, {});
  const unlimitedConsults = home.consultQuota?.unlimited ?? data.unlimitedConsults;
  const draftId = screen === "home" ? null : chat?.id;
  const [text, setText, homeText] = useAgentDraft(data.workspace, draftId, "text", "");
  const [asset, setAsset] = useAgentDraft(data.workspace, draftId, "asset", null);
  const [references, setReferences] = useAgentDraft(data.workspace, draftId, "references", []);
  const [shotClips, setShotClips] = useAgentDraft(data.workspace, draftId, "clips", []);
  const [cinematicVideo, setCinematicVideo] = useAgentDraft(data.workspace, draftId, "cinematicVideo", false);
  const [showShotClips, setShowShotClips] = useState(false);
  const [recipePreview, setRecipePreview] = useState(null);
  const [recipeDraft, setRecipeDraft] = useAgentDraft(data.workspace, draftId, "recipe", null);
  const composerRef = useRef(null);
  const bodyRef = useRef(null);
  const stageScrollRef = useRef(null);
  const [busy, setBusy] = useState("");
  const [convertingLabel, setConvertingLabel] = useState("");
  const [error, setError] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [cameraMenuOpen, setCameraMenuOpen] = useState(false);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [showRefPicker, setShowRefPicker] = useState(false);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyOnlyWork, setHistoryOnlyWork] = useState(false);
  const [historyMatches, setHistoryMatches] = useState(null);
  const [showMemory, setShowMemory] = useState(false);
  const [assetsModal, setAssetsModal] = useState(null);
  const [showTeam, setShowTeam] = useState(false);
  const [workFilter, setWorkFilter] = useState("all");
  const [selectedWork, setSelectedWork] = useState(null);
  const [loadingWork, setLoadingWork] = useState(false);

  async function openWorkDetail(workId) {
    if (!workId) return;
    setLoadingWork(true);
    setSelectedWork({ id: workId, loading: true });
    try {
      const full = await api("/works/" + encodeURIComponent(workId));
      setSelectedWork(full);
    } catch (e) {
      setError(e.message || "暂时打不开这份作品");
      setSelectedWork(null);
    } finally {
      setLoadingWork(false);
    }
  }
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
      setTab("works");
      if (act.workId) openWorkDetail(act.workId);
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
  const [activeScenario, setActiveScenario] = useState("");
  const dock = creationDock(home);
  function stageRequest(action) {
    if (action.target) return setActiveScenario(action.target);
    if (recipeDraft || shotClips.length || cinematicVideo) return tip?.("请先处理已有样式或分镜");
    setActiveScenario("");
    setText(old => action.prompt + old.replace(/^(做一张海报|做一条短视频|图解科普|写一条朋友圈文案)，/, ""));
    requestAnimationFrame(() => composerRef.current?.focus());
  }
  const [refreshOffset, setRefreshOffset] = useState(0);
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
  const [materialBuilder, setMaterialBuilder] = useState(null);

  const fileRef = useRef(null);
  const screenshotRef = useRef(null);
  const speechRef = useRef(null);
  const audioRef = useRef(null);
  const audioUrlRef = useRef("");
  const endRef = useRef(null);
  const [speakingSeq, setSpeakingSeq] = useState(null);
  const live = useRef(true);
  const speechApi = window.SpeechRecognition || window.webkitSpeechRecognition;

  function stopVoicePlayback() {
    if (audioRef.current) {
      try {
        audioRef.current.pause();
      } catch {}
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = "";
    }
    try {
      window.speechSynthesis?.cancel();
    } catch {}
    setSpeakingSeq(null);
  }

  async function playVoiceText(rawText, seq = -1) {
    const clean = String(rawText || "").trim();
    if (!clean) return;
    if (speakingSeq !== null && speakingSeq === seq) {
      stopVoicePlayback();
      return;
    }
    stopVoicePlayback();
    setSpeakingSeq(seq);
    try {
      const resp = await fetch("/api/agent/voice/speak", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean.slice(0, 560), spoken: true }),
      });
      if (!resp.ok) throw new Error("voice_failed");
      const blob = await resp.blob();
      if (!live.current) return;
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;
      const player = new Audio(url);
      audioRef.current = player;
      player.onended = () => {
        if (audioRef.current === player) stopVoicePlayback();
      };
      player.onerror = () => {
        if (audioRef.current === player) stopVoicePlayback();
      };
      await player.play();
    } catch {
      if (!live.current) return;
      setSpeakingSeq(null);
      if (window.speechSynthesis) {
        try {
          window.speechSynthesis.cancel();
          const u = new SpeechSynthesisUtterance(clean.slice(0, 180));
          u.lang = "zh-CN";
          window.speechSynthesis.speak(u);
        } catch {}
      }
    }
  }

  const { syncHome, editing, setEditing, saveQuickProfile } = useAgentHome({
    live, setHome, tip, refresh, run, offset: refreshOffset,
    resetScenario: () => { setActiveScenario(""); setRefreshOffset(0); setCameraMenuOpen(false); setPlusMenuOpen(false); },
  });

  useEffect(() => {
    live.current = true;
    syncHome().catch((e) => live.current && setError(e.message));
    return () => {
      live.current = false;
      speechRef.current?.abort();
      stopVoicePlayback();
    };
  }, [data.workspace]);

  useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [tab, selectedWork]);

  useEffect(() => {
    if (screen === "home" && stageScrollRef.current) {
      stageScrollRef.current.scrollTop = 0;
    }
  }, [screen, tab]);

  const reviewTarget = useReplyScroll(endRef, screen === "chat" && tab === "home" ? chat?.messages?.at(-1) : null);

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
        if (alive && !actionLock.current) setChat(snap);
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

  const actionLock = useRef(false);
  async function run(label, fn) {
    if (actionLock.current || busy) return;
    actionLock.current = true;
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      if (live.current) setError(e.message);
    } finally {
      actionLock.current = false;
      if (live.current) setBusy("");
    }
  }

  async function openChat(id) {
    await run("open", async () => {
      const c = await api(root + "/" + id + "/visit", "POST", {});
      setChat(c);
      setShowShotClips(false);
      setShowHistory(false);
      setScreen("chat");
      setTab("home");
    });
  }

  async function startNewChat() {
    await run("new", async () => {
      const c = await api(root, "POST", {});
      setChat(c);
      setShowShotClips(false);
      setShowHistory(false);
      setScreen("chat");
      await syncHome();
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

  async function refreshRecs(leadKind) {
    const next = refreshOffset + 1;
    setRefreshOffset(next);
    if (leadKind) sendSignal("refresh_skip", leadKind);
    await run("refresh", async () => {
      await syncHome(next);
    });
  }

  function prepareCreativeDraft(brief, kind) {
    if (text.trim() || recipeDraft || shotClips.length || cinematicVideo) return tip?.("请先处理输入框里的草稿或分镜");
    setActiveScenario("");
    setCameraMenuOpen(false);
    setPlusMenuOpen(false);
    setText(brief);
    composerRef.current?.focus();
    tip?.("已填入" + (kind === "poster" ? "配图" : "视频") + "需求，尚未制作");
  }

  const pendingConsult = useRef(null);
  async function runConsult({ mode, query, replyTo, assetId, previousText, tweakKind, homeKey, homeOffset, reviewConversation, reviewSeq }) {
    await run("send", async () => {
      const payload = {
        ...(screen === "home" && homeKey ? { homeKey, homeOffset, reviewConversation } : {}),
        mode: mode || "knowledge",
        query: (query || "").trim(),
        replyTo,
        assetId: assetId || "",
        previousText: previousText || "",
        tweakKind: tweakKind || "",
        conversation: screen === "chat" ? chat?.id || null : null,
      };
      const signature = JSON.stringify([home.workspace, payload]);
      if (pendingConsult.current?.signature !== signature) pendingConsult.current = { signature, key:uid() };
      const res = await api("/agent/consult", "POST", { ...payload, requestKey:pendingConsult.current.key });
      pendingConsult.current = null;
      setChat(res.conversation);
      reviewTarget.current = reviewSeq;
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

  async function handleScreenshotReply(e, photoKind = "", details = "") {
    const selected = e.target.files?.[0];
    e.target.value = "";
    if (!selected) return;
    const f = photoKind ? selected : await reviewScreenshot(selected);
    if (!f || !live.current) return;
    await run("upload", async () => {
      const fd = new FormData();
      fd.append("image", f);
      const uploaded = await api("/assets", "POST", fd);
      const res = await api("/agent/consult/screenshot", "POST", {
        asset: uploaded.id,
        photoKind,
        note: photoKind ? details : "",
        reviewedScreenshot: !photoKind, analysisOnly: !photoKind,
        conversation: screen === "chat" ? chat?.id || null : null,
        requestKey: uid(),
      });
      setActiveScenario("");
      setChat(res.conversation);
      if (res.consultQuota) setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
      setScreen("chat");
      setTab("home");
      await refresh();
      await syncHome();
    });
  }

  async function openMaterialBuilder(kind, quote) {
    await run("send", async () => {
      const builder = await loadMaterialBuilder(data, kind, quote);
      if (!live.current) return;
      setMaterialBuilder(builder);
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
      setMaterialBuilder(null);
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
      bleedMm: p.bleedMm,
      tiers: p.tiers,
      title: p.title,
      subtitle: p.subtitle || "",
      details: p.details || "",
      qrUrl: p.qrUrl || "",
      qrAsset: p.qrAsset || "",
      asset: p.asset || "",
      assetMode: p.assetMode || "original",
      openChat: true,
    });
  }

  const requestConversion = useConsultConversion(uid);
  async function convertConsult(card, targetKind, extra = {}) {
    await run("send", async () => {
      if (targetKind.startsWith("story_")) {
        setConvertingLabel("正在核对科普图规格和积分…");
        setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 40);
      }
      try {
        const res = await requestConversion({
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
        if (typeof res.credits === "number") await refresh();
        await syncHome();
        setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 60);
        setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 320);
      } finally {
        setConvertingLabel("");
      }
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
        async: days >= 30,
        openChat: true,
        conversation: screen === "chat" ? chat?.id || null : null,
      });
      if (res.conversation) {
        setChat(res.conversation);
        setScreen("chat");
        setTab("home");
      }
      setActiveScenario("");
      await syncHome();
    });
  }

  async function pollPlan(planId) {
    try {
      const res = await api(`/agent/content-plans/${planId}`);
      if (!res?.plan) return;
      setChat((current) =>
        current
          ? {
              ...current,
              messages: current.messages.map((m) =>
                m.planId === planId ? { ...m, plan: res.plan } : m,
              ),
            }
          : current,
      );
    } catch (_) {}
  }

  async function actPlanItem(planId, index, itemAction, targetKind) {
    await run("send", async () => {
      const isObj = targetKind && typeof targetKind === "object";
      const res = await api(
        `/agent/content-plans/${planId}/items/${index}/action`,
        "POST",
        {
          action: itemAction,
          ...(isObj ? targetKind : { targetKind }),
          conversation: chat?.id || null,
        },
      );
      if (res.plan && !res.conversation) {
        setChat(current => current?.id === chat?.id && current ? {
          ...current,
          messages: current.messages.map(m => m.planId === planId ? { ...m, plan: res.plan } : m),
        } : current);
      }
      if (res.conversation) setChat(res.conversation);
      await syncHome();
    });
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
    const finalText = content || (shotClips.length ? "用实拍素材制作商品短片" : cinematicVideo ? (asset ? "用这张商品图制作商业广告大片短片" : "制作一条商业广告大片短片") : asset ? "用这张商品图做一张海报" : "");
    if (!finalText) return;
    await run("send", async () => {
      const c = screen === "chat" ? chat : null;
      const opts =
        customOpts ?? (rawText == null ?
        { ...(asset ? { asset: asset.id, assetMode: asset.cutout ? "cutout" : "original", assetConfirmed: !!asset.cutout } : {}), ...(references.length ? {references} : {}),
          ...(shotClips.length ? {kind: "video", shotClips: clipInputs(shotClips), ...(cinematicVideo ? {videoMotion: "cinematic"} : {})}
            : cinematicVideo ? {kind: "video", videoMotion: "cinematic"}
            : recipeDraft && screen === "home" ? {kind: "poster", recipeId: recipeDraft.id, fontId: recipeDraft.fontId} : {}) } : {});
      const body = { text: finalText, options: opts, ...extra };
      if (!extra.action && c?.tasks?.length) {
        const latest = c.tasks.at(-1);
        body.task = latest.id;
        body.revision = latest.revision;
      }
      const reply = await postAgentMessage(data.workspace, c?.id, null, body, uid);
      setChat(reply);
      setScreen("chat");
      if (rawText == null) {
        setActiveScenario("");
        setText(value => value === text ? "" : value);
        setAsset(null);
        setReferences([]);
        setShotClips([]);
        setCinematicVideo(false);
        setShowShotClips(false);
        setRecipeDraft(null);
      }
      await syncHome();
      if (!["consult", "content_plan", "material_quote"].includes(reply.messages?.at(-1)?.kind)) {
        requestAnimationFrame(() => endRef.current?.scrollIntoView({ behavior: "smooth" }));
      }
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
      .find(
        (m) =>
          m.role === "assistant" &&
          (m.text || m.card?.practice || m.card?.sayDirectly || m.card?.socialPost || m.card?.steps?.length || m.card?.headline),
      );
    const card = last?.card;
    const spoken =
      last?.text ||
      (card?.practice?.kind === "audit" && (card.practice.report?.summary || "请粘贴要检查的文案")) ||
      (card?.practice?.kind === "drill" && card.drillPack.customerLine) ||
      (card?.practice?.kind === "calendar" && card.highlight) ||
      card?.sayDirectly ||
      card?.socialPost ||
      (card?.steps?.length
        ? [card.title, card.highlight, ...card.steps].filter(Boolean).join("。")
        : "") ||
      card?.headline ||
      "";
    if (!spoken) return;
    playVoiceText(spoken, last?.seq ?? -1);
  }

  async function action(t, verb, job, option = 0) {
    if (verb === "options") return generateOptions(chat.id, t);
    await run(verb, async () => {
      if (verb === "retry") await api("/jobs/" + job + "/retry", "POST", {});
      else
        await api("/agent/tasks/" + t.id + "/" + verb, "POST", {
          option,
          ...(verb === "ending-choice" || verb === "voice-style" ? { style: job } : {}),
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

  function renderTurn(m) {
    if (m.kind === "task") {
      if (latestCard.get(m.task) !== m.seq) return null;
      const t = cards.get(m.task);
      return (
        t && (
          <AgentTask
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
          unlimitedConsults={unlimitedConsults}
          onBusinessPhoto={handleScreenshotReply}
          todos={home.businessTodos}
          workspace={home.workspace}
          copyAuditEnabled={home.copyAuditEnabled}
          onQuotaChange={(consultQuota) => setHome(h => h.workspace === home.workspace ? {...h, consultQuota} : h)}
          onPracticeChange={(card) => setChat(current => current?.id === chat.id
            ? {...current, messages: current.messages.map(turn => turn.seq === m.seq ? {...turn, card} : turn)}
            : current)}
          onTodosChange={(board) => setHome(h => h.workspace === board.workspace ? {...h, businessTodos:board} : h)}
          card={m.card}
          busy={!!busy}
          onConvert={convertConsult}
          onConfirmCampaign={confirmCampaign}
          latest={m === messages.at(-1)}
          onFollowPick={(pick) =>
            runConsult({
              mode: pick.mode || "playbook",
              replyTo: pick.replyTo,
              query: pick.query,
            })
          }
          seq={m.seq}
          onSpeak={(text, key) => playVoiceText(text, `${m.seq}:${key}`)}
          speakingKey={
            typeof speakingSeq === "string" && speakingSeq.startsWith(`${m.seq}:`)
              ? speakingSeq.slice(`${m.seq}:`.length)
              : ""
          }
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
    if (m.kind === "knowledge_quote")
      return (
        <KnowledgeQuote turn={m} latest={m === messages.at(-1)} busy={!!busy} run={run}
          onResult={async (result) => {
            if (!live.current) return;
            setChat(result.conversation);
            await refresh();
            await syncHome();
          }}
        />
      );
    if (m.kind === "knowledge_card")
      return (
        <KnowledgeCardResult
          knowledgeCard={m.knowledgeCard}
          busy={!!busy}
          modelVisualCost={home.creditGuide?.knowledgeVisual || 0}
          seq={m.seq}
          onRestyle={(sourceCard, theme, format) =>
            convertConsult(sourceCard, format, { theme })
          }
          tip={tip}
        />
      );
    if (m.kind === "material_quote")
      return (
        <MaterialQuoteCard
          quoteData={m.quote}
          busy={!!busy}
          onProduce={produceMaterial}
          onRestyle={restyleMaterial}
          onEdit={quote => openMaterialBuilder(null, quote)}
        />
      );
    if (m.kind === "material_result")
      return (
        <MaterialResultCard material={m.material} seq={m.seq} />
      );
    if (m.kind === "content_plan")
      return (
        <ContentPlanCard
          plan={m.plan}
          busy={!!busy}
          creditGuide={home.creditGuide}
          copyAuditEnabled={home.copyAuditEnabled}
          unlimitedConsults={unlimitedConsults}
          seq={m.seq}
          tip={tip}
          onAudit={(text) => runConsult({ mode: "sales_coach", query: "发布前检查，朋友圈：" + text })}
          onPollPlan={pollPlan}
          onItemAction={actPlanItem}
        />
      );
    if (m.kind === "topics")
      return (
        <div className="mp-bubble assistant">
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
        <div className="mp-bubble assistant">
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
      <div className={"mp-bubble " + m.role}>
        {m.asset && (
          <img
            className="mp-msg-img"
            src={"/api/assets/" + m.asset + "/original"}
            alt=""
          />
        )}
        <div>{m.text}</div>
        {m.role === "assistant" && m.text && (
          <button
            type="button"
            className={"mp-speak-btn" + (speakingSeq === m.seq ? " active" : "")}
            onClick={() => playVoiceText(m.text, m.seq)}
          >
            {speakingSeq === m.seq ? <Square size={11} /> : <Volume2 size={12} />}
            <span>{speakingSeq === m.seq ? "停止" : "听语音"}</span>
          </button>
        )}
        {m.recalled?.length > 0 && (
          <small className="mp-recalled">
            已参考记忆：{m.recalled.map((r) => r.name).join("、")}
          </small>
        )}
      </div>
    );
  }

  const reminder = useDailyReminder(home, setHome, tip);
  const profileOpen = screen === "home" && (editing || home.needsOnboarding);
  return (
    <div className="mp-stage">
      {reminder.dialog}
      <div className="mp-desktop-bar">
        <span>搭两把手小程序体验 · 390×844 实时后端</span>
        <button type="button" onClick={() => onGo("home")}>
          切换到桌面网页版
        </button>
      </div>

      <div
        className={"mp-phone" + (largeText ? " mp-large-text" : "")}
        role="application"
        aria-label="搭两把手小程序"
      >
        {/* Authentic WeChat Mini Program Nav Bar */}
        <header className="mp-wx-nav">
          <div className="mp-wx-left">
            {tab === "works" ? (
              <button
                type="button"
                className="mp-back-btn"
                onClick={() => {
                  if (selectedWork) setSelectedWork(null);
                  else setTab("home");
                }}
              >
                <ChevronLeft size={19} />
                返回
              </button>
            ) : tab === "home" && (
              <button
                type="button"
                className="mp-icon-nav-btn"
                aria-label="打开侧边抽屉"
                onClick={async () => {
                  await syncHome().catch(() => {});
                  setShowHistory(true);
                }}
              >
                <Menu size={20} />
              </button>
            )}
          </div>
          <div className="mp-wx-title">
            {tab === "works" ? (
              selectedWork ? selectedWork.title || "作品详情" : "我的作品"
            ) : tab === "peer" ? (
              "灵感库"
            ) : tab === "mine" ? (
              "我的"
            ) : screen === "chat" ? (
              <span className="mp-wx-brand-stack">
                <b>{chat?.title || "搭两把手"}</b>
                <small>{tagline}</small>
              </span>
            ) : (
              <Brand />
            )}
          </div>
          <div className="mp-wx-right-group">
            {tab === "home" && !profileOpen && (
              <button
                type="button"
                className={"mp-icon-nav-btn" + (callMode || recording ? " active" : "")}
                aria-label="连续语音对话"
                title="连续语音对话"
                onClick={() => toggleVoice(true)}
              >
                <Phone size={17} />
              </button>
            )}
            <div className="mp-wx-capsule" aria-hidden="true">
              <MoreHorizontal size={15} />
              <i />
              <span className="mp-wx-dot" />
            </div>
          </div>
        </header>

        {/* Doubao-style Slide-out Left Drawer inside Mini Program */}
        {showHistory && (
          <div
            className="mp-drawer-mask"
            onClick={() => setShowHistory(false)}
            aria-hidden="true"
          />
        )}
        <aside
          className={"mp-drawer" + (showHistory ? " open" : "")}
          aria-label="历史与快捷空间"
        >
          <div className="mp-drawer-top">
            <div className="mp-hist-search mp-drawer-search">
              <Search size={13} />
              <input
                type="search"
                value={historyQuery}
                onChange={(e) => setHistoryQuery(e.target.value)}
                placeholder="搜索"
                aria-label="搜索历史对话"
              />
              {historyQuery && (
                <button type="button" onClick={() => setHistoryQuery("")}>
                  <X size={12} />
                </button>
              )}
            </div>
            <button
              type="button"
              className="mp-drawer-add"
              aria-label="新开一条"
              onClick={() => {
                setShowHistory(false);
                setCallMode(false);
                speechRef.current?.abort();
                setChat(null);
                setScreen("home");
                setTab("home");
              }}
            >
              <Plus size={16} />
            </button>
          </div>

          <div className="mp-drawer-primary">
            <button
              type="button"
              className={"mp-drawer-nav" + (tab === "home" && screen === "home" ? " active" : "")}
              onClick={() => {
                setShowHistory(false);
                setCallMode(false);
                setChat(null);
                setScreen("home");
                setTab("home");
              }}
            >
              <AssistantIdentity />
            </button>
            <button
              type="button"
              className={"mp-drawer-nav" + (tab === "peer" ? " active" : "")}
              onClick={() => {
                setShowHistory(false);
                setTab("peer");
              }}
            >
              <span className="mp-drawer-ico">
                <Compass size={17} />
              </span>
              <span>灵感库</span>
            </button>
            <button
              type="button"
              className={"mp-drawer-nav" + (tab === "works" ? " active" : "")}
              onClick={() => {
                setShowHistory(false);
                setSelectedWork(null);
                setTab("works");
              }}
            >
              <span className="mp-drawer-ico">
                <Images size={17} />
              </span>
              <span>我的作品</span>
              {data.works.length > 0 && <small>{data.works.length}</small>}
            </button>
            <button
              type="button"
              className="mp-drawer-nav"
              onClick={() => {
                setShowHistory(false);
                setShowMemory(true);
              }}
            >
              <span className="mp-drawer-ico">
                <BookOpen size={17} />
              </span>
              <span>记住的事</span>
            </button>
            <button
              type="button"
              className="mp-drawer-nav"
              onClick={() => {
                setShowHistory(false);
                setAssetsModal("manage");
              }}
            >
              <span className="mp-drawer-ico">
                <ImagePlus size={17} />
              </span>
              <span>店铺资产与品牌</span>
            </button>
          </div>

          <div className="mp-drawer-scroll">
            <div className="mp-drawer-sec-head">
              <span>最近</span>
              {home.conversations.length > 0 && (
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
                </div>
              )}
            </div>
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
                      className={"mp-hist-row" + (c.id === chat?.id ? " active" : "")}
                      onClick={() => {
                        setShowHistory(false);
                        setTab("home");
                        openChat(c.id);
                      }}
                    >
                      <span className={"mp-hist-badge " + (c.hasWork ? "coral" : "blue")} aria-hidden="true">
                        {c.hasWork ? <Images size={12} /> : <MessageSquare size={12} />}
                      </span>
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

          {screen === "chat" && (
            <div className="mp-drawer-return">
              <button
                type="button"
                className="mp-return-pill"
                onClick={() => {
                  setShowHistory(false);
                  setCallMode(false);
                  setChat(null);
                  setScreen("home");
                  setTab("home");
                }}
              >
                <img src="/favicon.png" alt="" />
                <span>回到今日推荐</span>
              </button>
            </div>
          )}

          <div className="mp-drawer-footer">
            <button
              type="button"
              className="mp-drawer-profile"
              onClick={() => {
                setShowHistory(false);
                setTab("mine");
              }}
            >
              <span className="mp-drawer-avatar">
                {(data.profile.name || "店").slice(0, 1)}
              </span>
              <span className="mp-drawer-profile-meta">
                <b>{data.profile.name || "我的小店"}</b>
                <small>{unlimitedConsults ? "积分与咨询不限量" : data.unlimitedCredits ? "制作积分不限量" : data.credits + " 积分"}</small>
              </span>
            </button>
            <div className="mp-drawer-utils">
              <button
                type="button"
                className={"mp-drawer-util-btn" + (home.reminders?.dailyReminder ? " active" : "")}
                aria-label="每日提醒"
                aria-haspopup="dialog"
                onClick={reminder.open}
              >
                <Bell size={15} />
              </button>
              <button
                type="button"
                className={"mp-drawer-util-btn" + (largeText ? " active" : "")}
                aria-label="大字模式"
                onClick={toggleLargeText}
              >
                <span>Aa</span>
              </button>
              <button
                type="button"
                className="mp-drawer-util-btn"
                aria-label="设置与我的"
                onClick={() => {
                  setShowHistory(false);
                  setTab("mine");
                }}
              >
                <Settings2 size={15} />
              </button>
            </div>
          </div>
        </aside>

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
        <div
          ref={bodyRef}
          className={"mp-body" + (tab === "home" ? " mp-body-agent" : "")}
        >
          {tab === "home" && (
            <div className="mp-unified-stage">
              <div ref={stageScrollRef} className="mp-stage-scroll">
                {screen === "home" ? (
                  <div className="mp-home">
                    {profileOpen ? (
                      <QuickOnboardingCard home={home} busy={!!busy} onSubmit={saveQuickProfile}
                        onRecognizePhoto={recognizeOnboardingPhoto}
                        onSkip={() => home.needsOnboarding ? saveQuickProfile() : setEditing(false)} />
                    ) : home.workspace && <>
                      {reminder.notice}
                    {!home.homeGuide && <AssistantGreeting shopName={data.profile.name} role={home.businessRole} industry={home.industry} />}
                    <div className="mp-home-subbar">
                      <button
                        type="button"
                        className="mp-id-pill mp-id-chip"
                        aria-expanded={profileOpen}
                        onClick={() => setEditing(true)}
                      >
                        <span>{home.homeGuide && home.homeGuide.role + " · "}{home.industry || "选择行业，推荐更贴合"}</span>
                        {home.industry && <em>换</em>}
                      </button>
                      {home.consultQuota && (
                        <span className="mp-quota-pill">
                          {unlimitedConsults ? "每日咨询不限量" : `咨询剩余 ${home.consultQuota.remaining} 次`}
                        </span>
                      )}
                    </div>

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
                              {home.pending.status === "quoted" ? "查看确认" : "继续"} ›
                            </em>
                          </div>
                        </button>
                      </div>
                    )}
                    <DailyRecommendations
                      unlimitedConsults={unlimitedConsults}
                      recommendations={home.recommendations}
                      busy={!!busy}
                      onRefresh={refreshRecs}
                      onOpen={runConsult}
                      tip={tip}
                      compact
                      key={JSON.stringify([home.businessRole, home.industry])}
                      shop={home.shopName || data.profile.name}
                      editor={editor} setEditor={setEditor}
                      guide={home.homeGuide}
                      role={home.businessRole}
                      onDraft={prepareCreativeDraft}
                    >
                      {home.workspace === data.workspace && home.businessTodos &&
                        <HomeDesk key={home.workspace} desk={reminder.desk} home={home} setHome={setHome}
                          setEditor={setEditor} busy={!!busy} onPrepare={prompt =>
                            text.trim() || asset || references.length
                              ? tip?.("请先处理输入框里的草稿或素材") : stageRequest({prompt})}/>}
                    </DailyRecommendations>

                    </>}
                    {error && <p className="mp-error">{error}</p>}
                  </div>
                ) : (
                  <div className="mp-chat">
                    <div className="mp-turns">
                      {messages.map((m) => {
                        const turn = renderTurn(m);
                        if (!turn) return null;
                        return m.role === "user" ? (
                          <React.Fragment key={m.seq}>{turn}</React.Fragment>
                        ) : (
                          <div className="mp-assistant-turn" key={m.seq}>
                            <img src="/favicon.png" alt="搭两把手" width="24" height="24" />
                            {turn}
                          </div>
                        );
                      })}
                      {convertingLabel && (
                        <div className="mp-bubble assistant" role="status" aria-live="polite">
                          <LoaderCircle size={14} className="spin" style={{ verticalAlign: "-2px", marginRight: 6 }} />
                          {convertingLabel}
                        </div>
                      )}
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
                          {pendingCand.shopHabit ? (pendingCand.dimension === "做法" ? "平时也这样做吗？确认后用于推广。" : "这条可以用来写内容吗？") : "长期记住吗？"}<b>{pendingCand.dimension || pendingCand.name}</b>：{pendingCand.value}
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
              </div>

              {/* Sticky Doubao-style Thumb Dock inside `今天` tab (always above TabBar) */}
              {!profileOpen && home.workspace && <div className="mp-bottom-dock">
                {cameraMenuOpen && (
                  <div className="mp-dock-popover left" role="menu">
                    <button type="button" disabled={!!busy} onClick={() => {
                      setCameraMenuOpen(false);
                      setShowShotClips(true);
                    }}><Camera size={15}/><span><b>实拍分镜</b><small>选一段视频剪入指定镜头</small></span></button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setCameraMenuOpen(false);
                        fileRef.current?.click();
                      }}
                    >
                      <ImagePlus size={15} />
                      <span>
                        <b>{asset ? "更换商品图" : "拍 / 选商品图"}</b>
                        <small>做海报或宣传图</small>
                      </span>
                    </button>
                    {data.assets.some((a) => !a.styleProfile) && (
                      <button
                        type="button"
                        className="mp-pop-item"
                        disabled={!!busy}
                        onClick={() => {
                          setCameraMenuOpen(false);
                          setAssetsModal("pick");
                        }}
                      >
                        <ImagePlus size={15} />
                        <span>
                          <b>从本店素材库选用</b>
                          <small>复用已传过的商品实拍</small>
                        </span>
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setCameraMenuOpen(false);
                        screenshotRef.current?.click();
                      }}
                    >
                      <Camera size={15} />
                      <span>
                        <b>分析聊天截图</b>
                        <small>先看顾虑和风险，需要时再拟回复</small>
                      </span>
                    </button>
                  </div>
                )}

                {plusMenuOpen && (
                  <div className="mp-dock-popover right" role="menu">
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setPlusMenuOpen(false);
                        setShowRefPicker((v) => !v);
                      }}
                    >
                      <Images size={15} />
                      <span>
                        <b>参考图风格</b>
                        <small>{references.length ? `已选 ${references.length} 张` : "选一张参考排版"}</small>
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setPlusMenuOpen(false);
                        openMaterialBuilder("x_stand");
                      }}
                    >
                      <LayoutTemplate size={15} />
                      <span>
                        <b>门店印刷物料</b>
                        <small>易拉宝 / 桌牌 / 贴纸</small>
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setPlusMenuOpen(false);
                        setCinematicVideo((v) => !v);
                      }}
                    >
                      <Sparkles size={15} />
                      <span>
                        <b>{cinematicVideo ? "取消广告大片运镜" : "广告大片短片"}</b>
                        <small>3D运镜 / 液体流动 / 扫光</small>
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setPlusMenuOpen(false);
                        onGo("studio");
                      }}
                    >
                      <Sparkles size={15} />
                      <span>
                        <b>实拍朋友圈</b>
                        <small>原图配文快速发圈</small>
                      </span>
                    </button>
                  </div>
                )}

                {!cameraMenuOpen && !plusMenuOpen && home.scenarios?.length > 0 && (() => {
                  const selected = [...dock, ...home.scenarios].find((s) => s.id === activeScenario);
                  if (!selected) return null;
                  return (
                    <div
                      className={
                        "da-quick-panel mp-dock-tray" +
                        (selected.action === "material" ? " is-material" : "")
                      }
                    >
                      <div className="da-quick-head">
                        <span>
                          {selected.action === "content_plan"
                            ? "单条或多天计划" + (unlimitedConsults ? "" : " · 每次 1 次咨询")
                            : selected.action === "material"
                              ? "物料用在哪里？"
                              : selected.panelHeading || (selected.id === "playbook"
                                  ? "经营问题"
                                  : "顾客常问")}
                        </span>
                        <button
                          type="button"
                          className="mp-tray-close"
                          aria-label="收起快选"
                          onClick={() => setActiveScenario("")}
                        >
                          <X size={13} />
                        </button>
                      </div>
                      {selected.action === "content_plan" && <ShopStory key={home.workspace + (home.shopHabit?.version || "")} home={home} busy={!!busy} consult={runConsult} refresh={syncHome} />}
                      <div className="da-quick-chips">
                        {selected.action === "content_plan" &&
                          [3, 7, 30].map((d) => (
                            <button
                              key={d}
                              type="button"
                              className="da-pick-chip"
                              disabled={!!busy}
                              onClick={() => {
                                setActiveScenario("");
                                generatePlan(d);
                              }}
                            >
                              {d === 3 ? "3 天" : d === 7 ? "7 天" : "30 天"}
                            </button>
                          ))}
                        {selected.action === "material" &&
                          (selected.placements || []).map((pl) => (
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
                        {selected.tools?.map(tool => <button type="button" className="da-pick-chip"
                          key={tool.label} onClick={() => stageRequest(tool)}>{tool.label}</button>)}
                        <BusinessPicks key={selected.id} scenario={selected} busy={!!busy}
                          onPick={(pick) => {
                            setActiveScenario("");
                            if (pick.draft) {
                              if (text.trim() || recipeDraft || shotClips.length || cinematicVideo) return tip?.("请先处理已有草稿");
                              setText(pick.query);
                              requestAnimationFrame(() => composerRef.current?.focus());
                              return tip?.("已填入示例，请编辑后发送" + (unlimitedConsults ? "" : " · 1 次咨询"));
                            }
                            runConsult({mode:pick.mode || selected.mode, query:pick.query, assetId:pick.assetId});
                          }}>
                        </BusinessPicks>
                      </div>
                    </div>
                  );
                })()}

                {home.scenarios?.length > 0 && (
                  <div className="mp-scenario-strip" aria-label="快捷经营场景">
                    {dock.map((sc) => {
                      return (
                        <button
                          key={sc.id}
                          aria-pressed={activeScenario === sc.id}
                          type="button"
                          className={
                            "mp-scenario-pill" +
                            (activeScenario === sc.id ? " active" : "")
                          }
                          disabled={!!busy}
                          onClick={() => {
                            setCameraMenuOpen(false);
                            setPlusMenuOpen(false);
                            if (sc.prompt) return stageRequest(sc);
                            setActiveScenario((cur) => (cur === sc.id ? "" : sc.id));
                          }}
                        >
                          <span className="scenario-full">{sc.label}</span><span className="scenario-short">{scenarioLabel(sc)}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {(showShotClips || shotClips.length > 0) && <ShotClips clips={shotClips} onChange={setShotClips}
                  duration={Number(text.match(/(15|30|45)\s*秒/)?.[1] || 15)} busy={busy} perform={run} expanded />}
                {(asset || recipeDraft || cinematicVideo || showRefPicker || references.length > 0) && (
                  <div className="mp-dock-attachments">
                    {cinematicVideo && (
                      <span className="mp-att-chip">
                        广告大片运镜
                        <button type="button" onClick={() => setCinematicVideo(false)}>
                          <X size={11} />
                        </button>
                      </span>
                    )}
                    {recipeDraft && (
                      <span className="mp-att-chip">
                        同款 · {recipeDraft.name}
                        <button type="button" onClick={() => setRecipeDraft(null)}>
                          <X size={11} />
                        </button>
                      </span>
                    )}
                    {asset && (
                      <span className="mp-att-chip">
                        <img src={asset.cutout ? asset.url : asset.original} alt={asset.name} />
                        <span>{asset.cutout ? "已用抠图" : asset.name}</span>
                        <PhotoSource asset={asset} cutout={asset.cutout} busy={busy}
                          onSelect={cutout => setAsset({ ...asset, cutout })} />
                        <button type="button" onClick={() => setAsset(null)}>
                          <X size={11} />
                        </button>
                      </span>
                    )}
                    {(showRefPicker || references.length > 0) && (
                      <ReferenceStylePicker
                        assets={data.assets}
                        references={references}
                        brief={text} onBrief={setText}
                        onChange={setReferences}
                        busy={busy}
                        perform={run}
                        refresh={refresh}
                      />
                    )}
                  </div>
                )}

                <div className="mp-pill-composer">
                  <button
                    type="button"
                    className={"mp-pill-ico" + (cameraMenuOpen ? " active" : "")}
                    aria-label="发图或传顾客截图"
                    disabled={!!busy}
                    onClick={() => {
                      setPlusMenuOpen(false);
                      setActiveScenario("");
                      setCameraMenuOpen((v) => !v);
                    }}
                  >
                    <Camera size={19} />
                  </button>
                  <input
                    ref={composerRef}
                    type="text"
                    maxLength={1200}
                    value={text}
                    onFocus={() => {
                      setCameraMenuOpen(false);
                      setPlusMenuOpen(false);
                    }}
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.nativeEvent.isComposing && e.keyCode !== 229 && (text.trim() || asset) && !busy) {
                        e.preventDefault();
                        send();
                      }
                    }}
                    placeholder={
                      asset
                        ? "想用这张图做什么？"
                        : screen === "chat"
                          ? "继续说，或发新需求…"
                          : home.homeGuide?.placeholder || "说说你的需求…"
                    }
                  />
                  <button
                    type="button"
                    className={"mp-pill-ico" + (recording ? " listening" : "")}
                    aria-label={recording ? "结束说话" : "语音输入"}
                    disabled={!!busy}
                    onClick={() => toggleVoice(false)}
                  >
                    {recording ? <Square size={14} /> : <AudioLines size={18} />}
                  </button>
                  <button
                    type="button"
                    className={"mp-pill-ico" + (plusMenuOpen ? " active" : "")}
                    aria-label="更多功能"
                    disabled={!!busy}
                    onClick={() => {
                      setCameraMenuOpen(false);
                      setActiveScenario("");
                      setPlusMenuOpen((v) => !v);
                    }}
                  >
                    <Plus size={19} />
                  </button>
                  {(text.trim() || asset || shotClips.length > 0 || cinematicVideo) && (
                    <button
                      type="button"
                      className="mp-pill-send"
                      aria-label="发送"
                      disabled={!!busy}
                      onClick={() => send()}
                    >
                      {busy === "send" ? (
                        <LoaderCircle size={15} className="spin" />
                      ) : (
                        <ArrowUp size={16} />
                      )}
                    </button>
                  )}
                </div>
              </div>}
            </div>
          )}

          {tab === "peer" && (
            <div className="mp-list-page">
              <div className="mp-peer-head">
                <b>灵感库</b>
                <small>挑喜欢的版式和选题，直接换成你家商品。</small>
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
                    <small>{r.tag} · 点一下直接来做</small>
                  </div>
                  <ChevronRight size={16} />
                </button>
              ))}
            </div>
          )}

          {tab === "works" && (
            <div className="mp-list-page mp-works-page">
              {selectedWork ? (
                <div className="mp-work-detail">
                  {loadingWork || selectedWork.loading ? (
                    <p className="mp-muted">正在加载作品详情…</p>
                  ) : (() => {
                    const ver =
                      (selectedWork.versions || []).find((v) => v.n === selectedWork.current) ||
                      (selectedWork.versions || []).slice(-1)[0] ||
                      {};
                    const copyContent = [ver.title, ver.body, ver.dealLine, ver.cta].filter(Boolean).join("\n\n");
                    const imgSrc = selectedWork.kind === "copy" ? null : ver.poster || ver.image || ver.preview || selectedWork.cover;
                    const target = { work: selectedWork.id, version: ver.n };
                    return (
                      <>
                        {ver.video ? (
                          <video className="mp-work-detail-media" src={ver.video} controls playsInline />
                        ) : imgSrc ? (
                          <img className="mp-work-detail-media" src={imgSrc} alt={selectedWork.title || "作品预览"} />
                        ) : null}
                        <div className="mp-work-detail-head">
                          <b>{selectedWork.title || "未命名作品"}</b>
                          <small>
                            {({ poster: "海报", copy: "文案", video: "短片" })[selectedWork.kind] || "作品"} · V{selectedWork.current || 1}{ver.sourceLabel && " · " + ver.sourceLabel}
                          </small>
                        </div>
                        <Dislike work={selectedWork.id} n={ver.n} title={selectedWork.title} />
                        {copyContent && (
                          <div className="mp-work-detail-copy">
                            <p>{copyContent}</p>
                            <button
                              type="button"
                              className="da-primary-btn da-compact-btn"
                              onClick={() => {
                                copyResult(copyContent, target, tip);
                              }}
                            >
                              复制文案
                            </button>
                          </div>
                        )}
                        <div className="mp-work-detail-actions">
                          {ver.download && copyContent && (
                            <a
                              className="da-primary-btn da-compact-btn"
                              href={ver.download}
                              download
                              onClick={async (e) => {
                                saveContent(e, target);
                                await copyResult(copyContent, target, tip);
                              }}
                            >
                              存图并复制配文
                            </a>
                          )}
                          <a className="mp-work-dl-btn" href={"#blind-setup/" + selectedWork.id + "/" + ver.n}>匿名评审</a>
                          {ver.download && (
                            <a className="mp-work-dl-btn" href={ver.download} download
                              onClick={e => saveContent(e, target)}
                            >
                              保存作品
                            </a>
                          )}
                          <button
                            type="button"
                            className="mp-work-edit-btn"
                            onClick={() => {
                              const title = selectedWork.title || "这份作品";
                              setSelectedWork(null);
                              setTab("home");
                              send(`照着「${title}」再改一版`);
                            }}
                          >
                            继续修改
                          </button>
                          <button
                            type="button"
                            className="mp-work-dl-btn"
                            onClick={() => {
                              const title = selectedWork.title || "这个活动";
                              setSelectedWork(null);
                              setTab("home");
                              setScreen("home");
                              setText(`照上次「${title}」再来一次，帮我改日期和价格重出`);
                              tip("已填入活动复用草稿，改下日期或价格就能发送");
                            }}
                          >
                            复用这个活动
                          </button>
                        </div>
                        <div className="mp-work-publish-bar">
                          <small>记一下发到了哪（分渠道独立记录，不扣积分）：</small>
                          <div className="mp-works-filters">
                            {["朋友圈", "小红书", "抖音", "视频号", "微信群"].map((ch) => (
                              <button
                                key={ch}
                                type="button"
                                className="mp-hist-chip"
                                disabled={!!busy}
                                onClick={async () => {
                                  try {
                                    await api(`/works/${selectedWork.id}/publishes`, "POST", {
                                      channel: ch,
                                      version: ver.n || selectedWork.current || 1,
                                    });
                                    tip(`已记录发到${ch}`);
                                  } catch (err) {
                                    tip(err.message);
                                  }
                                }}
                              >
                                + {ch}
                              </button>
                            ))}
                          </div>
                        </div>
                      </>
                    );
                  })()}
                </div>
              ) : (
                <>
                  <div className="mp-peer-head">
                    <b>我的作品</b>
                    <button type="button" className="da-pick-chip" onClick={() => setTab("peer")}>找灵感</button>
                    <small>共 {data.works.length} 份成品，点开可保存或继续修改。</small>
                  </div>
                  <PromotionShelf key={data.workspace} workspace={data.workspace} works={data.works} onOpen={openWorkDetail} onSaved={syncHome} onChat={openChat}/>
                  <div className="mp-works-filters">
                    {[
                      ["all", "全部"],
                      ["poster", "海报"],
                      ["copy", "文案"],
                      ["video", "短片"],
                    ].map(([k, label]) => (
                      <button
                        key={k}
                        type="button"
                        className={"mp-hist-chip" + (workFilter === k ? " active" : "")}
                        onClick={() => setWorkFilter(k)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  {(() => {
                    const filtered = (data.works || []).filter(
                      (w) => workFilter === "all" || w.kind === workFilter,
                    );
                    return <>
                      {!filtered.length && (
                        <div className="mp-works-empty">
                          <p>{data.works.length ? "该分类下暂无作品" : "还没有做好的作品，去「今天」发一句话就能开始"}</p>
                          <button
                            type="button"
                            className="da-primary-btn da-compact-btn"
                            onClick={() => {
                              setTab("home");
                              setScreen("home");
                            }}
                          >
                            去今天发一条
                          </button>
                        </div>
                      )}
                      <WorkHistory key={data.workspace} works={filtered} total={data.works.length}
                        refresh={refresh} gridClass="mp-works-grid" renderCard={w => (
                          <button
                            key={w.id}
                            type="button"
                            className="mp-work-card"
                            onClick={() => openWorkDetail(w.id)}
                          >
                            <div className="mp-work-thumb">
                              {w.kind !== "copy" && w.cover ? (
                                <img src={w.cover} alt={w.title} loading="lazy" />
                              ) : (
                                <span className="mp-work-thumb-empty">文案</span>
                              )}
                              <span className="mp-work-kind">
                                {({ poster: "海报", copy: "文案", video: "短片" })[w.kind] || "作品"}
                              </span>
                            </div>
                            <div className="mp-work-meta">
                              <b>{w.title}</b>
                              <small>V{w.current || 1}</small>
                            </div>
                          </button>
                        )} />
                    </>;
                  })()}
                </>
              )}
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
                  {unlimitedConsults ? "积分与咨询不限量" : data.unlimitedCredits ? "制作积分不限量" : data.credits + " 积分"}
                  {!data.unlimitedCredits && home.creditGuide?.poster > 0 &&
                    ` ≈${Math.floor((data.credits || 0) / home.creditGuide.poster)}张图`}
                </button>
              </div>
              <div className="mp-menu-group">
                <span className="mp-group-kicker">日常偏好</span>
                <button
                  type="button"
                  className="mp-menu-row"
                  aria-haspopup="dialog"
                  onClick={reminder.open}
                >
                  <span>首页站内提醒</span>
                  <em className={"mp-switch-tag" + (home.reminders?.dailyReminder ? " on" : "")}>
                    {reminder.enabled ? home.reminders.reminderTime : "关闭"}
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
                  onClick={() => setAssetsModal("manage")}
                >
                  <span>店铺资产与品牌规范</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => setShowTeam(true)}
                >
                  <span>{data.storeTeam?.mode === "member" ? "共享门店 · " + (data.storeTeam.storeName || "已加入") : "门店团队（邀请店员）"}</span>
                  <ChevronRight size={15} />
                </button>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => {
                    setSelectedWork(null);
                    setTab("works");
                  }}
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
                <details className="mp-promotion"><summary className="mp-menu-row">邀请与推广</summary>
                  <Promotion key={data.login || "guest"} onLogin={onOpenAccount} />
                </details>
                <button
                  type="button"
                  className="mp-menu-row"
                  onClick={() => {
                    setTab("home");
                    setScreen("home");
                    setEditing(true);
                  }}
                >
                  <span>店铺资料与行业标签</span>
                  <ChevronRight size={15} />
                </button>
              </div>
              <div className="mp-menu-group">
                <button type="button" className="mp-menu-row" onClick={onFeedback}>
                  <span>向开发者吐槽</span>
                  <ChevronRight size={15} />
                </button>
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

        {/* Authentic WeChat Bottom Tab Bar (preserved across all tabs) */}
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
            className={tab === "works" || tab === "peer" ? "active" : ""}
            onClick={() => {setTab("works"); setSelectedWork(null);}}
          >
            <Images size={20} />
            <span>作品</span>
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
      </div>

      {recipePreview && <PosterRecipeDialog recipe={recipePreview} onClose={() => setRecipePreview(null)}
        onUse={recipe => {
          setRecipePreview(null);
          if (homeText.trim()) return tip?.("请先处理首页已有草稿");
          setRecipeDraft(recipe, null);
          setText(recipe.brief, null);
          setChat(null);
          setActiveScenario("");
          setScreen("home");
          setTab("home");
          requestAnimationFrame(() => composerRef.current?.focus());
        }} />}
      {materialBuilder && (
        <Modal className="material-dialog" title="做宣传物料" onClose={() => setMaterialBuilder(null)}>
          <MaterialBuilderForm
            {...materialBuilder}
            error={error}
            placements={home.scenarios?.find((s) => s.id === "material")?.placements}
            assets={data.assets}
            busy={!!busy}
            onQuote={quoteMaterial}
            onUploadQr={uploadMaterialQr}
            onQuickPoster={() => {
              setMaterialBuilder(null);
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

      {assetsModal && (
        <StoreAssetsModal
          assets={data.assets}
          profileName={data.profile?.name}
          pickMode={assetsModal === "pick"}
          onPickAsset={(picked) => {
            setAsset(picked);
            setTab("home");
          }}
          onRefresh={refresh}
          onClose={() => setAssetsModal(null)}
          tip={tip}
        />
      )}

      {showTeam && (
        <StoreTeamModal
          onChanged={async () => {
            await refresh();
            await syncHome();
          }}
          onClose={() => setShowTeam(false)}
          tip={tip}
        />
      )}
    </div>
  );
}
