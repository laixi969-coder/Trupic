import { PhotoSource } from "./PhotoSource.jsx";
import { useDailyReminder } from "./DailyReminder.jsx";
import { HomeDesk } from "./TodayAction.jsx";
import { reviewScreenshot } from "./ScreenshotReview.jsx";
import { postAgentMessage, useAgentDraft, useReplyScroll } from "./agentConversation.js";
import ShotClips, { clipInputs } from "./ShotClips.jsx";
import React, { useEffect, useRef, useState } from "react";
import ReferenceStylePicker from "./ReferenceStylePicker.jsx";
import {
  ArrowUp,
  AudioLines,
  Bell,
  BookOpen,
  Users,
  Camera,
  Check,
  ChevronDown,
  ChevronRight,
  Compass,
  FolderKanban,
  Gift,
  ImagePlus,
  Images,
  Clapperboard,
  LayoutTemplate,
  Lightbulb,
  LoaderCircle,
  Megaphone,
  Menu,
  MessageCircleQuestion,
  MessageSquare,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  Phone,
  Plus,
  Search,
  Settings2,
  SlidersHorizontal,
  Sparkles,
  Square,
  Store,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api, AssistantGreeting, AssistantIdentity, Brand, Modal, creationDock, scenarioLabel, tagline } from "./ui.jsx";
import { RatioPicker, shapes } from "./CreationSpecs.jsx";
import ProductRegion from "./ProductRegion.jsx";
import AgentTask, { kinds, states } from "./AgentTask.jsx";
import AgentMemory from "./AgentMemory.jsx";
import StoreAssetsModal from "./StoreAssetsModal.jsx";
import StoreTeamModal from "./StoreTeamModal.jsx";
import {
  DailyRecommendations,
  ContentPlanCard,
  ConsultCard,
  ShopStory,
  BusinessPicks,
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
import "./agent.css";

const root = "/agent/conversations";
const activeStates = ["planning", "queued", "running", "reviewing"];
const choiceKey = () =>
  globalThis.crypto?.randomUUID?.() ||
  Date.now().toString(36) + Math.random().toString(36).slice(2);

const consultLabels = {
  sales_coach: "沟通建议",
  knowledge: "教顾客懂行 · 行业科普",
  playbook: "搞个活动 · 门店玩法",
};

const scenarioIcons = {
  poster: Images,
  video: Clapperboard,
  today: Megaphone,
  knowledge: Lightbulb,
  sales: MessageCircleQuestion,
  playbook: Gift,
  material: LayoutTemplate,
};

const roleLabels = {
  store_owner: "门店老板",
  staff_sales: "店长 / 销售",
  solo_advisor: "个人顾问",
};

export default function PersonalAgent({
  data,
  refresh,
  tip,
  seed,
  clearSeed,
  onGo,
  onOpenCredits,
  onOpenAccount,
  onFeedback,
}) {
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
      reminders: null,
      consultQuota: null,
      contentPlans: [],
    }),
    [chat, setChat] = useState(null);
  const [editor, setEditor] = useAgentDraft(data.workspace, home.industry, home.businessRole, {});
  const unlimitedConsults = home.consultQuota?.unlimited ?? data.unlimitedConsults;
  const [consultMode, setConsultMode] = useState("");
  const [refreshOffset, setRefreshOffset] = useState(0);
  const [activeScenario, setActiveScenario] = useState("");
  const [cameraMenuOpen, setCameraMenuOpen] = useState(false);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);
  const [moreToolsOpen, setMoreToolsOpen] = useState(false);
  const [speakingSeq, setSpeakingSeq] = useState(null);
  const voiceAudioRef = useRef(null);
  const voiceAudioUrlRef = useRef("");

  function stopVoiceReply() {
    if (voiceAudioRef.current) {
      try {
        voiceAudioRef.current.pause();
      } catch {}
      voiceAudioRef.current = null;
    }
    if (voiceAudioUrlRef.current) {
      URL.revokeObjectURL(voiceAudioUrlRef.current);
      voiceAudioUrlRef.current = "";
    }
    setSpeakingSeq(null);
  }

  async function playVoiceReply(rawText, seq) {
    const clean = String(rawText || "").trim();
    if (!clean) return;
    if (speakingSeq !== null && speakingSeq === seq) {
      stopVoiceReply();
      return;
    }
    stopVoiceReply();
    setSpeakingSeq(seq);
    try {
      const resp = await fetch("/api/agent/voice/speak", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean.slice(0, 560), spoken: true }),
      });
      if (!resp.ok) throw new Error("语音朗读暂时不可用");
      const blob = await resp.blob();
      if (!live.current) return;
      const url = URL.createObjectURL(blob);
      voiceAudioUrlRef.current = url;
      const player = new Audio(url);
      voiceAudioRef.current = player;
      player.onended = () => {
        if (voiceAudioRef.current === player) stopVoiceReply();
      };
      player.onerror = () => {
        if (voiceAudioRef.current === player) stopVoiceReply();
      };
      await player.play();
    } catch (e) {
      if (live.current) {
        setSpeakingSeq(null);
        tip?.(e?.message || "语音朗读暂时不可用");
      }
    }
  }
  const [largeText, setLargeText] = useState(() => {
    try {
      return localStorage.getItem("trupic.largeText") === "1";
    } catch {
      return false;
    }
  });
  const [materialBuilder, setMaterialBuilder] = useState(null);
  const [writing, setWriting] = useState({}),
    [writingErrors, setWritingErrors] = useState({});
  const [input, setInput] = useAgentDraft(data.workspace, chat?.id, "text", "");
  const [options, setOptions] = useAgentDraft(data.workspace, chat?.id, "options", {});
  const [target, setTarget] = useAgentDraft(data.workspace, chat?.id, "target", null);
  const [panel, setPanel] = useState(""),
    [busy, setBusy] = useState(""),
    [convertingLabel, setConvertingLabel] = useState(""),
    [ready, setReady] = useState(false),
    [error, setError] = useState("");
  const [railOpen, setRailOpen] = useState(false),
    [railCollapsed, setRailCollapsed] = useState(false);
  const [historyQuery, setHistoryQuery] = useState(""),
    [historyOnlyWork, setHistoryOnlyWork] = useState(false),
    [historyMatches, setHistoryMatches] = useState(null);
  const [workRef, setWorkRef] = useAgentDraft(data.workspace, chat?.id, "work", null),
    [project, setProject] = useState(""),
    [projectTitle, setProjectTitle] = useState(""),
    [recording, setRecording] = useState(false);
  const [assetRights, setAssetRights] = useState(
    () => sessionStorage.getItem("trupic.assetRights") === "1",
  );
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
          if (!cancelled && live.current) setHistoryMatches(res.conversations || []);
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
      onOpenAccount?.();
      return;
    }
    if (act.type === "open_works" || act.type === "open_work") {
      onGo("works");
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
  const textarea = useRef(null),
    file = useRef(null),
    screenshotFile = useRef(null),
    live = useRef(true),
    current = useRef(null),
    generation = useRef(0),
    lock = useRef(false),
    speech = useRef(null),
    recorder = useRef(null),
    end = useRef(null);
  const storage = "trupic.agent." + data.workspace;
  const speechApi = window.SpeechRecognition || window.webkitSpeechRecognition;
  const canRecord =
    !!speechApi ||
    (!!navigator.mediaDevices?.getUserMedia &&
      typeof MediaRecorder !== "undefined");
  const asset = data.assets.find((a) => a.id === options.asset);
  const styleRefs = (options.references || []).filter(ref => ref.role === "style");
  const recipe = data.posterRecipes.find(item => item.id === options.recipeId);
  const projectName = home.projects.find(
    (p) => p.id === (chat?.project || project),
  )?.title;
  const task = chat?.tasks.find((t) => t.id === target);
  const change = (v) => setOptions((o) => {
    const next = { ...o, ...v };
    if (v.kind && v.kind !== "video") {
      delete next.shotClips;
      delete next.videoMotion;
    }
    if (v.duration && v.duration > 15 && next.videoMotion === "economy") {
      next.videoMotion = "local";
    }
    return next;
  });
  const confirmRights = (checked) => {
    setAssetRights(checked);
    try {
      sessionStorage.setItem("trupic.assetRights", checked ? "1" : "0");
    } catch {}
  };
  const { syncHome, editing, setEditing, saveQuickProfile } = useAgentHome({
    live, setHome, tip, refresh, run: perform, offset: refreshOffset,
    resetScenario: () => { setActiveScenario(""); setRefreshOffset(0); setCameraMenuOpen(false); setPlusMenuOpen(false); setConsultMode(""); },
  });
  function display(c) {
    current.current = c?.id || null;
    setChat(c);
    if (c) sessionStorage.setItem(storage, c.id);
    else sessionStorage.removeItem(storage);
  }
  function stopAudio() {
    speech.current?.abort();
    if (recorder.current?.state === "recording") {
      try {
        recorder.current.stop();
      } catch {}
    }
    setRecording(false);
  }
  function reset() {
    setConsultMode("");
    setPanel("");
    setError("");
    stopAudio();
  }
  async function openChat(id) {
    const version = ++generation.current;
    const c = await api(root + "/" + id + "/visit", "POST", {});
    if (live.current && version === generation.current) {
      reset();
      setRailOpen(false);
      setProject(c.project || "");
      display(c);
    }
  }
  useEffect(() => {
    live.current = true;
    (async () => {
      const h = await syncHome();
      const brief = sessionStorage.getItem("trupic.blindBriefDraft");
      if (brief && live.current) {
        sessionStorage.removeItem("trupic.blindBriefDraft");
        display(null);
        const draft = JSON.parse(brief);
        setOptions({blindBriefId:draft.id,kind:draft.kind});
        setInput(draft.text);
        setReady(true);
        return;
      }
      const stored = sessionStorage.getItem(storage);
      const id = h.conversations.find((c) => c.id === stored)?.id;
      if (id && live.current) await openChat(id);
      if (live.current) setReady(true);
    })().catch((e) => {
      if (live.current) setError(e.message);
    });
    return () => {
      live.current = false;
      generation.current++;
      stopAudio();
    };
  }, [storage]);
  useEffect(() => {
    if (!ready || !seed || seed.workspace !== data.workspace) return;
    generation.current++;
    reset();
    display(null);
    setProject("");
    setOptions(seed.options, null);
    setInput(seed.brief, null);
    clearSeed();
    textarea.current?.focus();
  }, [seed, ready, data.workspace]);

  async function perform(label, fn) {
    if (lock.current) return;
    lock.current = true;
    generation.current++;
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      if (live.current) setError(e.message);
    } finally {
      lock.current = false;
      if (live.current) setBusy("");
    }
  }
  const chatId = chat?.id;
  const running = (chat?.tasks || []).filter((t) =>
    activeStates.includes(t.status),
  );
  const runningKey = running.map((t) => t.id).join(",");
  useEffect(() => {
    if (!chatId) return;
    let alive = true,
      timer;
    const cursors = new Map();
    async function poll(focusEvent) {
      const version = generation.current;
      if (!alive || document.hidden || lock.current) return;
      try {
        const updates = new Map();
        if (runningKey && !focusEvent) {
          await Promise.all(
            runningKey.split(",").map(async (id) => {
              const r = await api(
                "/agent/tasks/" +
                  id +
                  "/events?after=" +
                  (cursors.get(id) || 0),
              );
              if (r.events.length) cursors.set(id, r.events.at(-1).seq);
              updates.set(id, r.task);
            }),
          );
        }
        const snapshot = updates.size ? null : await api(root + "/" + chatId);
        if (
          !alive ||
          current.current !== chatId ||
          generation.current !== version ||
          lock.current
        )
          return;
        if (snapshot) setChat(snapshot);
        else
          setChat((c) =>
            c?.id === chatId
              ? { ...c, tasks: c.tasks.map((t) => updates.get(t.id) || t) }
              : c,
          );
        if ([...updates.values()].some((t) => !activeStates.includes(t.status))) {
          await refresh();
          await syncHome();
        }
      } catch (e) {
        if (alive && current.current === chatId) setError(e.message);
      }
    }
    async function tick() {
      await poll();
      if (alive) timer = setTimeout(tick, runningKey ? 2000 : 14000);
    }
    timer = setTimeout(tick, runningKey ? 1200 : 14000);
    window.addEventListener("focus", poll);
    return () => {
      alive = false;
      clearTimeout(timer);
      window.removeEventListener("focus", poll);
    };
  }, [chatId, runningKey]);

  async function create(pid) {
    const c = await api(root, "POST", { project: pid || null });
    if (live.current) {
      display(c);
      await syncHome();
    }
    return c;
  }
  function startFresh(pid = "") {
    generation.current++;
    reset();
    display(null);
    setRailOpen(false);
    setProject(pid);
    requestAnimationFrame(() => textarea.current?.focus());
  }
  function scroll() {
    requestAnimationFrame(() =>
      end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }),
    );
  }
  async function send(text, extra = {}, providedOptions = {}, fromComposer = false) {
    if (!text.trim()) return;
    await perform("send", async () => {
      const body = {
        text: text.trim(),
        options: providedOptions.shotClips ? { ...providedOptions, shotClips: clipInputs(providedOptions.shotClips) } : providedOptions,
        ...(fromComposer && workRef ? { workRef, action: "new" } : {}),
        ...extra,
      };
      if (task && !extra.action)
        Object.assign(body, {
          action: "revise",
          task: task.id,
          revision: task.revision,
        });
      else if (!extra.action && chat?.tasks.length) {
        const latest = chat.tasks.at(-1);
        Object.assign(body, { task: latest.id, revision: latest.revision });
      }
      const answer = await postAgentMessage(data.workspace, chat?.id, project, body, choiceKey);
      if (!live.current) return;
      if (fromComposer) {
        setInput(value => value === input ? "" : value);
        setOptions({});
        setTarget(null);
        setWorkRef(null);
      }
      reset();
      display(answer);
      await syncHome();
      if (!["consult", "content_plan", "material_quote"].includes(answer.messages.at(-1)?.kind)) scroll();
      const latest = answer.tasks.at(-1);
      if (
        (latest?.status === "waiting_copy" ||
          latest?.status === "waiting_script") &&
        !latest.options.length
      ) {
        generateOptions(answer.id, latest);
      }
    });
  }
  useEffect(() => {
    if (typeof document !== "undefined") {
      if (largeText) document.documentElement.dataset.largeText = "1";
      else delete document.documentElement.dataset.largeText;
    }
    try {
      localStorage.setItem("trupic.largeText", largeText ? "1" : "0");
    } catch {}
  }, [largeText]);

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
  async function refreshRecommendations(leadKind) {
    const next = refreshOffset + 1;
    setRefreshOffset(next);
    if (leadKind) sendSignal("refresh_skip", leadKind);
    await perform("refresh", async () => {
      await syncHome(next);
    });
  }
  function prepareCreativeDraft(brief, kind) {
    if (input.trim() || workRef || options.ownCopy || options.shotClips?.length) return tip?.("请先处理输入框里的草稿或分镜");
    setActiveScenario("");
    setConsultMode("");
    setCameraMenuOpen(false);
    setPlusMenuOpen(false);
    change({ kind });
    setInput(brief);
    textarea.current?.focus();
    tip?.("已填入" + (kind === "poster" ? "配图" : "视频") + "需求，尚未制作");
  }

  async function runConsult({ mode, query, replyTo, assetId, previousText, tweakKind, homeKey, homeOffset, reviewConversation, reviewSeq }, fromComposer = false) {
    await perform("send", async () => {
      const useRecommendation = homeKey && !project && !chat?.project && !chat?.messages.length;
      const body = {
        ...(useRecommendation ? { homeKey, homeOffset, reviewConversation } : {}),
        mode: mode || "knowledge",
        query: (query || "").trim(),
        replyTo,
        assetId: assetId || "",
        previousText: previousText || "",
        tweakKind: tweakKind || "",
        conversation: useRecommendation ? null : chat?.id || null,
        project: chat?.project || project || null,
      };
      const key = storage + ".consult";
      const signature = JSON.stringify(body);
      let last = JSON.parse(sessionStorage.getItem(key) || "null");
      if (last?.signature !== signature) {
        last = { signature, key: choiceKey() };
        sessionStorage.setItem(key, JSON.stringify(last));
      }
      const res = await api("/agent/consult", "POST", { ...body, requestKey: last.key });
      sessionStorage.removeItem(key);
      if (!live.current) return;
      if (fromComposer) setInput(value => value === input ? "" : value);
      setConsultMode("");
      setActiveScenario("");
      display(res.conversation);
      reviewTarget.current = useRecommendation ? reviewSeq : null;
      setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
      await syncHome();
    });
  }
  async function handleScreenshotReply(e, photoKind = "", details = "") {
    const selected = e.target.files?.[0];
    e.target.value = "";
    if (!selected) return;
    const f = photoKind ? selected : await reviewScreenshot(selected);
    if (!f || !live.current) return;
    await perform("upload", async () => {
      const fd = new FormData();
      fd.append("image", f);
      const uploaded = await api("/assets", "POST", fd);
      const res = await api("/agent/consult/screenshot", "POST", {
        asset: uploaded.id,
        photoKind,
        note: photoKind ? details : "",
        reviewedScreenshot: !photoKind, analysisOnly: !photoKind,
        conversation: chat?.id || null,
        project: chat?.project || project || null,
        requestKey: choiceKey(),
      });
      if (!live.current) return;
      setActiveScenario("");
      setConsultMode("");
      display(res.conversation);
      if (res.consultQuota) setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
      await refresh();
      await syncHome();
    });
  }
  async function uploadMaterialQr(fileObj) {
    const fd = new FormData();
    fd.append("image", fileObj);
    const uploaded = await api("/assets", "POST", fd);
    await refresh();
    return api("/agent/materials/decode-qr", "POST", { asset: uploaded.id });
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
  const requestConversion = useConsultConversion(choiceKey);
  async function convertConsult(card, targetKind, extra = {}) {
    await perform("send", async () => {
      if (targetKind.startsWith("story_")) {
        setConvertingLabel("正在核对科普图规格和积分…");
        scroll();
      }
      try {
        const res = await requestConversion({
          card,
          targetKind,
          ...extra,
          conversation: chat?.id || null,
          project: chat?.project || project || null,
        });
        if (!live.current) return;
        display(res.conversation);
        if (res.consultQuota) {
          setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
        }
        if (typeof res.credits === "number") await refresh();
        await syncHome();
        scroll();
        setTimeout(() => scroll(), 260);
        const latest = res.conversation.tasks?.find((t) => t.id === res.taskId);
        if (
          latest &&
          (latest.status === "waiting_copy" ||
            latest.status === "waiting_script") &&
          !latest.options.length
        ) {
          generateOptions(res.conversation.id, latest);
        }
      } finally {
        if (live.current) setConvertingLabel("");
      }
    });
  }
  async function generatePlan(days = 7) {
    await perform("send", async () => {
      const res = await api("/agent/content-plans", "POST", {
        days,
        async: days >= 30,
        openChat: true,
        conversation: chat?.id || null,
        project: chat?.project || project || null,
      });
      if (!live.current) return;
      setActiveScenario("");
      if (res.conversation) display(res.conversation);
      setHome((h) => ({ ...h, consultQuota: res.consultQuota }));
      await syncHome();
    });
  }
  async function pollPlan(planId) {
    try {
      const res = await api(`/agent/content-plans/${planId}`);
      if (!live.current || !res?.plan) return;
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
  async function actPlanItem(planId, index, actionName, targetKind) {
    await perform("send", async () => {
      const isObj = targetKind && typeof targetKind === "object";
      const res = await api(
        `/agent/content-plans/${planId}/items/${index}/action`,
        "POST",
        {
          action: actionName,
          ...(isObj ? targetKind : { targetKind }),
          conversation: chat?.id || null,
          project: chat?.project || project || null,
        },
      );
      if (!live.current) return;
      if (res.plan && !res.conversation) {
        setChat(current => current?.id === chat?.id && current ? {
          ...current,
          messages: current.messages.map(m => m.planId === planId ? { ...m, plan: res.plan } : m),
        } : current);
      }
      if (res.conversation) {
        display(res.conversation);
        await syncHome();
        scroll();
        const latest = res.conversation.tasks?.find((t) => t.id === res.taskId);
        if (
          latest &&
          (latest.status === "waiting_copy" ||
            latest.status === "waiting_script") &&
          !latest.options.length
        ) {
          generateOptions(res.conversation.id, latest);
        }
      }
    });
  }
  async function confirmCampaign(card, payload) {
    await perform("send", async () => {
      const cidKey = card.campaignId || choiceKey();
      const res = await api(`/agent/campaigns/${cidKey}/confirm`, "POST", {
        ...payload,
        conversation: chat?.id || null,
      });
      if (!live.current) return;
      display(res.conversation);
      setProject(res.project?.id || project);
      await syncHome();
      scroll();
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
      tip?.(`已确认活动规则，仅按需创建已勾选的 ${res.selectedMaterials?.length || 0} 项`);
    });
  }
  async function openMaterialBuilder(kind, quote) {
    await perform("send", async () => {
      const builder = await loadMaterialBuilder(data, kind, quote);
      if (!live.current) return;
      setMaterialBuilder(builder);
      setPanel("material");
    });
  }
  async function quoteMaterial(payload) {
    await perform("send", async () => {
      const res = await api("/agent/materials/quote", "POST", {
        ...payload,
        conversation: chat?.id || null,
        project: chat?.project || project || null,
      });
      if (!live.current) return;
      setPanel("");
      setMaterialBuilder(null);
      if (res.conversation) display(res.conversation);
      await syncHome();
    });
  }
  async function produceMaterial(quoteData) {
    await perform("send", async () => {
      const res = await api("/agent/materials/produce", "POST", {
        quote: quoteData.quote,
        confirmedCost: quoteData.cost,
        requestKey: "mat-" + (quoteData.quoteId || choiceKey()),
        conversation: chat?.id || null,
      });
      if (!live.current) return;
      if (res.conversation) display(res.conversation);
      await refresh();
      await syncHome();
      scroll();
      tip?.("广告店制作版 PDF 已生成，可直接预览或下载");
    });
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
      if (live.current && current.current === cid) {
        generation.current++;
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
  async function action(t, verb, job, option = 0) {
    if (verb === "options") return generateOptions(chat.id, t);
    await perform(verb, async () => {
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
      if (live.current) display(await api(root + "/" + chat.id));
      await syncHome();
      await refresh();
    });
  }
  async function decideCandidate(cand, accept) {
    await perform("memory", async () => {
      await api(
        "/agent/memory/" + cand.id + (accept ? "/confirm" : "/dismiss"),
        "POST",
        { version: cand.version },
      );
      if (live.current && chat) display(await api(root + "/" + chat.id));
      await syncHome();
      tip(accept ? `已记住「${cand.name}」` : "已忽略该条建议");
    });
  }
  function edit(t, copy) {
    setTarget(t.id);
    setInput("");
    const draft = t.asset ? { asset: t.asset } : {};
    if (copy && t.productNarration && t.locked) {
      draft.ownCopy = t.storyboard.map((shot) => shot.narration || "").join("\n");
    }
    setOptions(draft);
    setPanel(copy ? "own" : "");
    setError("");
    requestAnimationFrame(() => {
      textarea.current?.focus();
      end.current?.scrollIntoView({ block: "end" });
    });
  }
  async function upload(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    await perform("upload", async () => {
      if (files.length > 3) throw new Error("一次最多选择三张照片。");
      confirmRights(true);
      const uploaded = [];
      for (const f of files) {
        const form = new FormData();
        form.append("image", f);
        uploaded.push(await api("/assets", "POST", form));
      }
      const selected =
        uploaded.length === 1
          ? { asset: uploaded[0].id, references: styleRefs }
          : await api("/assets/suggest-sources", "POST", {
              ids: uploaded.map((a) => a.id),
              brief: input,
              authorized: true,
            });
      change({
        asset: selected.asset,
        references: selected.references,
        assetMode: "original",
        identityRegion: null,
        assetConfirmed: false,
      });
      await refresh();
      tip("照片已添加");
    });
  }
  async function voice() {
    if (recording) {
      if (speech.current) speech.current.stop();
      if (recorder.current?.state === "recording") recorder.current.stop();
      setRecording(false);
      return;
    }
    if (speechApi) {
      const rec = new speechApi();
      speech.current = rec;
      rec.lang = "zh-CN";
      rec.onresult = (e) =>
        setInput((v) => (v + e.results[0][0].transcript).slice(0, 1200));
      rec.onend = () => setRecording(false);
      rec.onerror = () => setError("语音输入未完成，可再次录音或输入文字。");
      try {
        rec.start();
        setRecording(true);
      } catch {
        setError("无法开启麦克风。");
      }
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const mr = new MediaRecorder(stream);
      recorder.current = mr;
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        if (!chunks.length) return;
        await perform("voice", async () => {
          const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
          const form = new FormData();
          form.append("audio", blob, "speech.webm");
          const res = await api("/voice/transcribe", "POST", form);
          if (res.text)
            setInput((v) => (v ? v + " " + res.text : res.text).slice(0, 1200));
        });
      };
      mr.start();
      setRecording(true);
    } catch {
      setError("无法开启麦克风，请改用文字输入。");
    }
  }

  const messages = chat?.messages || [];
  const reviewTarget = useReplyScroll(end, messages.at(-1));
  const latestCard = new Map(
    messages.filter((m) => m.kind === "task").map((m) => [m.task, m.seq]),
  );
  const cards = new Map((chat?.tasks || []).map((t) => [t.id, t]));
  const showWelcome = !messages.some((m) => m.role === "user") && !messages.length;
  const activeKind = options.kind || task?.kind || "poster";
  const activeRatio =
    options.ratio ||
    task?.ratio ||
    (activeKind === "video" ? "story" : "portrait");
  const specBadge =
    activeKind === "copy"
      ? "纯文案"
      : activeKind === "video"
        ? `${shapes[activeRatio]} · ${options.duration || task?.duration || 15}秒`
        : `${shapes[activeRatio]} · ${options.imageCount || task?.imageCount || 1}张`;
  const pendingCandidate = chat?.candidates?.[0] || null;
  const candidateTotal = Math.max(
    home.candidateCount || 0,
    chat?.candidates?.length || 0,
  );

  const reminder = useDailyReminder(home, setHome, tip);
  const profileOpen = showWelcome && (editing || (home.needsOnboarding && !seed && !input && !options.blindBriefId));
  const scenarioList = home.scenarios?.length
    ? home.scenarios
    : [
        { id: "today", label: "安排多天发圈", action: "content_plan" },
        { id: "knowledge", label: "教顾客懂行", action: "consult", mode: "knowledge" },
        { id: "playbook", label: "搞个活动", action: "consult", mode: "playbook" },
        { id: "material", label: "做宣传物料", action: "material" },
      ];
  const dock = creationDock(home, scenarioList);
  const selectedScenario = [...dock, ...scenarioList].find((s) => s.id === activeScenario);
  function stageRequest(action) {
    if (action.target) {
      setConsultMode("");
      return setActiveScenario(action.target);
    }
    if (workRef || options.ownCopy || options.shotClips?.length || options.blindBriefId)
      return tip?.("请先处理已有作品或分镜");
    setActiveScenario("");
    setConsultMode("");
    change({kind: ""});
    setInput(old => action.prompt + old.replace(/^(做一张海报|做一条短视频|图解科普|写一条朋友圈文案)，/, ""));
    requestAnimationFrame(() => textarea.current?.focus());
  }
  const canSubmit = !!(input.trim() || options.ownCopy || options.asset || options.shotClips?.length);

  const submitComposer = () => {
    setCameraMenuOpen(false);
    setPlusMenuOpen(false);
    setActiveScenario("");
    const trimmed = input.trim();
    if (consultMode && trimmed) {
      runConsult({ mode: consultMode, query: trimmed }, true);
      return;
    }
    send(
      trimmed || (options.shotClips?.length && "用实拍素材制作商品短片") ||
        (options.ownCopy
          ? "使用我的文案"
          : options.asset
            ? activeKind === "video"
              ? "用这张商品图做带货视频"
              : "用这张商品图做一张海报"
            : ""),
      {}, options, true,
    );
  };

  const bottomDockEl = (
    <div className="pa-bottom-dock">
      <div className="pa-bottom-dock-inner">
        {cameraMenuOpen && (
          <div className="pa-dock-popover left" role="menu" aria-label="发图与截屏">
            <button type="button" role="menuitem" disabled={!!busy} onClick={() => {
              setCameraMenuOpen(false);
              setPanel("footage");
            }}><Camera size={16}/><span><b>实拍分镜</b><small>选一段视频剪入指定镜头</small></span></button>
            <button
              type="button"
              role="menuitem"
              disabled={!!busy}
              onClick={() => {
                setCameraMenuOpen(false);
                confirmRights(true);
                file.current?.click();
              }}
            >
              <ImagePlus size={16} />
              <span>
                <b>{asset ? "更换商品图" : "拍 / 选商品图"}</b>
                <small>做海报、宣传图或短片</small>
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={!!busy}
              onClick={() => {
                setCameraMenuOpen(false);
                screenshotFile.current?.click();
              }}
            >
              <Camera size={16} />
              <span>
                <b>分析聊天截图</b>
                <small>先看顾虑和风险，需要时再拟回复</small>
              </span>
            </button>
          </div>
        )}

        {plusMenuOpen && (
          <div className="pa-dock-popover right" role="menu" aria-label="更多制作选项">
            <button
              type="button"
              role="menuitem"
              disabled={!!busy}
              onClick={() => {
                setPlusMenuOpen(false);
                setPanel("spec");
              }}
            >
              <SlidersHorizontal size={15} />
              <span>
                <b>画幅与规格</b>
                <small>{specBadge}</small>
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={!!busy}
              onClick={() => {
                setPlusMenuOpen(false);
                setPanel("asset");
              }}
            >
              <Images size={15} />
              <span>
                <b>商品实拍与素材库</b>
                <small>选已有照片或标注包装</small>
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={!!busy}
              onClick={() => {
                setPlusMenuOpen(false);
                setPanel("own");
              }}
            >
              <BookOpen size={15} />
              <span>
                <b>使用我的文案</b>
                <small>自带文案直接排图</small>
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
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

        {!cameraMenuOpen && !plusMenuOpen && selectedScenario?.action === "content_plan" && (
          <div className="da-quick-panel pa-dock-tray">
            <div className="da-quick-head">
              <span>单条或多天计划{!unlimitedConsults && " · 每次 1 次咨询"}</span>
              <button
                type="button"
                className="pa-tray-close"
                aria-label="收起快选"
                onClick={() => setActiveScenario("")}
              >
                <X size={14} />
              </button>
            </div>
            <ShopStory key={home.workspace + (home.shopHabit?.version || "")} home={home} busy={!!busy} consult={runConsult} refresh={syncHome} />
            <div className="da-quick-chips">
              {[
                { d: 3, label: "3 天" },
                { d: 7, label: "7 天" },
                { d: 30, label: "30 天" },
              ].map((item) => (
                <button
                  key={item.d}
                  type="button"
                  className="da-pick-chip"
                  disabled={!!busy || !ready}
                  onClick={() => {
                    setActiveScenario("");
                    generatePlan(item.d);
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {!cameraMenuOpen && !plusMenuOpen && selectedScenario?.picks?.length > 0 && (
          <div className="da-quick-panel pa-dock-tray">
            <div className="da-quick-head">
              <span>
                {selectedScenario.panelHeading || (selectedScenario.id === "playbook"
                    ? "经营问题"
                    : "顾客常问")}
              </span>
              <div className="da-quick-head-tools">
                {canRecord && (
                  <button
                    type="button"
                    className="da-quick-voice"
                    disabled={!!busy || !ready}
                    onClick={() => {
                      setConsultMode(selectedScenario.mode || "sales_coach");
                      setActiveScenario("");
                      voice();
                    }}
                  >
                    <Mic size={14} /> 直接说
                  </button>
                )}
                <button
                  type="button"
                  className="pa-tray-close"
                  aria-label="收起快选"
                  onClick={() => setActiveScenario("")}
                >
                  <X size={14} />
                </button>
              </div>
            </div>
            <div className="da-quick-chips">
              {selectedScenario.tools?.map(tool => <button type="button" className="da-pick-chip"
                key={tool.label} onClick={() => stageRequest(tool)}>{tool.label}</button>)}
              <BusinessPicks key={selectedScenario.id} scenario={selectedScenario} busy={!!busy || !ready}
                onPick={(pick) => {
                  setActiveScenario("");
                  if (pick.draft) {
                    setConsultMode("");
                    if (input.trim() || workRef || options.ownCopy || options.shotClips?.length)
                      return tip?.("请先处理已有草稿");
                    setInput(pick.query);
                    requestAnimationFrame(() => textarea.current?.focus());
                    return tip?.("已填入示例，请编辑后发送" + (unlimitedConsults ? "" : " · 1 次咨询"));
                  }
                  runConsult({mode:pick.mode || selectedScenario.mode, query:pick.query, assetId:pick.assetId});
                }} />
            </div>
          </div>
        )}

        <div className="pa-scenario-strip" aria-label="快捷经营场景">
          {dock.map((sc) => {
            const Icon = scenarioIcons[sc.id] || Sparkles;
            const isActive = activeScenario === sc.id;
            return (
              <button
                key={sc.id}
                aria-pressed={activeScenario === sc.id}
                type="button"
                className={"pa-scenario-pill" + (isActive ? " active" : "")}
                disabled={!!busy || !ready}
                onClick={() => {
                  setCameraMenuOpen(false);
                  setPlusMenuOpen(false);
                  if (sc.prompt) return stageRequest(sc);
                  if (sc.action === "material") {
                    setActiveScenario("");
                    setConsultMode("");
                    openMaterialBuilder();
                  } else {
                    const next = isActive ? "" : sc.id;
                    setActiveScenario(next);
                    setConsultMode(next && sc.mode ? sc.mode : "");
                  }
                }}
              >
                <Icon size={14} />
                <span className="scenario-full">{sc.label}</span><span className="scenario-short">{scenarioLabel(sc)}</span>
              </button>
            );
          })}
        </div>

        <form
          className={"pa-composer pa-pill-composer " + (showWelcome ? "is-home" : "")}
          onSubmit={(e) => {
            e.preventDefault();
            submitComposer();
          }}
        >
          {(consultMode ||
            workRef ||
            task ||
            options.asset ||
            options.kind ||
            options.ownCopy) && (
            <div className="agent-attachments">
              {!!options.shotClips?.length && <button type="button" className="textbtn" disabled={!!busy}
                onClick={() => setPanel("footage")}>已选 {options.shotClips.length} 镜实拍</button>}
              {consultMode && (
                <span className="da-mode-pill">
                  {consultLabels[consultMode]}
                  <button
                    type="button"
                    aria-label="退出快答模式"
                    onClick={() => setConsultMode("")}
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
              {workRef && (
                <span>
                  沿用 · {workRef.label}
                  <button
                    type="button"
                    aria-label="清除作品引用"
                    onClick={() => setWorkRef(null)}
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
              {task && (
                <span>
                  修改 · {kinds[task.kind]}
                  <button
                    type="button"
                    aria-label="退出修改"
                    onClick={() => setTarget(null)}
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
              {asset && (
                <span>
                  <img
                    src={options.assetMode === "cutout" ? asset.url : asset.original}
                    alt=""
                    onClick={() => setPanel("asset")}
                    style={{ cursor: "pointer" }}
                  />
                  <button
                    type="button"
                    onClick={() => setPanel("asset")}
                    title="核对包装标识"
                  >
                    {options.assetMode === "cutout" ? "已用抠图" : asset.name}
                  </button>
                  <PhotoSource asset={asset} cutout={options.assetMode === "cutout"} busy={busy}
                    onSelect={use => change({ assetMode: use ? "cutout" : "original", assetConfirmed: use && !options.identityRegion })} />
                  <button
                    type="button"
                    aria-label="移除素材"
                    onClick={() =>
                      change({
                        asset: "",
                        references: styleRefs,
                        identityRegion: null,
                        assetConfirmed: false,
                      })
                    }
                  >
                    <X size={12} />
                  </button>
                </span>
              )}
              {options.kind && <span>{kinds[options.kind]}</span>}
              {recipe && <span>同款 · {recipe.name}</span>}
              {options.ownCopy && <span>已附文案</span>}
            </div>
          )}

          {!consultMode && activeKind === "poster" && (options.kind === "poster" || options.asset || styleRefs.length > 0) && (
            <ReferenceStylePicker
              assets={data.assets}
              references={options.references}
              brief={input} onBrief={setInput}
              onChange={(references) => change({ references })}
              busy={busy || !ready}
              perform={perform}
              refresh={refresh}
            />
          )}

          <input
            type="file"
            multiple={!styleRefs.length}
            accept="image/jpeg,image/png,image/webp"
            aria-label="选择商品照片"
            ref={file}
            hidden
            onChange={upload}
          />
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            aria-label="上传顾客微信聊天或比价截图"
            ref={screenshotFile}
            hidden
            onChange={handleScreenshotReply}
          />

          <div className="pa-pill-row">
            <button
              type="button"
              className={"pa-pill-icon" + (cameraMenuOpen ? " active" : "")}
              aria-label="发图或传顾客截图"
              title="拍商品图 / 传顾客截图"
              disabled={!!busy}
              onClick={() => {
                setPlusMenuOpen(false);
                setActiveScenario("");
                setCameraMenuOpen((v) => !v);
              }}
            >
              <Camera size={20} />
            </button>

            <textarea
              ref={textarea}
              aria-label="给营销助理发消息"
              maxLength={1200}
              rows={1}
              placeholder={
                consultMode === "sales_coach"
                  ? "顾客刚才问了什么？"
                  : consultMode === "knowledge"
                    ? "顾客想了解什么？"
                    : consultMode === "playbook"
                      ? "这次活动想达到什么目的？"
                      : task
                        ? "想改哪里？比如「把19元改为29元」"
                        : showWelcome
                          ? home.homeGuide?.placeholder || "说说你的需求…"
                          : "继续告诉助理，或说「记住：…」"
              }
              value={input}
              disabled={!!busy || !ready}
              onFocus={() => {
                setCameraMenuOpen(false);
                setPlusMenuOpen(false);
              }}
              onChange={(e) => {
                setInput(e.target.value);
                if (options.topicId) change({ topicId: "", source: "对话创作" });
              }}
              onKeyDown={(e) => {
                if (!e.nativeEvent.isComposing && e.keyCode !== 229 && (e.metaKey || e.ctrlKey) && e.key === "Enter") {
                  e.preventDefault();
                  submitComposer();
                }
              }}
            />

            <div className="pa-pill-actions">
              {canRecord && (
                <button
                  type="button"
                  className={"pa-pill-icon pa-pill-voice" + (recording ? " recording" : "")}
                  disabled={!!busy}
                  aria-label={recording ? "结束录音" : "说话输入"}
                  title={recording ? "点击结束说话" : "说话输入"}
                  aria-pressed={recording}
                  onClick={voice}
                >
                  {recording ? <Square size={15} /> : <AudioLines size={19} />}
                </button>
              )}
              <button
                type="button"
                className={"pa-pill-icon" + (plusMenuOpen ? " active" : "")}
                aria-label="更多制作选项"
                title="画幅规格 / 已有素材 / 实拍朋友圈"
                disabled={!!busy}
                onClick={() => {
                  setCameraMenuOpen(false);
                  setActiveScenario("");
                  setPlusMenuOpen((v) => !v);
                }}
              >
                <Plus size={20} />
              </button>
              {canSubmit && (
                <button
                  className="pa-send-btn pa-pill-send"
                  aria-label="发送消息"
                  disabled={!!busy || !ready || !canSubmit}
                >
                  {busy === "send" ? (
                    <LoaderCircle size={17} className="spin" />
                  ) : (
                    <ArrowUp size={18} />
                  )}
                </button>
              )}
            </div>
          </div>
        </form>
      </div>
    </div>
  );

  const topicCards = (m) => (
    <div className="agent-topics">
      <h3>本周可以做什么</h3>
      {m.items.map((r, i) => (
        <button
          key={r.topicId}
          disabled={!!busy}
          onClick={() =>
            send(r.brief, { action: "new" }, { topicId: r.topicId })
          }
        >
          <span>{i + 1}.</span>
          {r.title}
          <ChevronRight size={15} />
        </button>
      ))}
    </div>
  );

  return (
    <div className={"pa-shell " + (railCollapsed ? "rail-collapsed" : "")}>
      {reminder.dialog}
      {railOpen && (
        <div
          className="pa-backdrop"
          onClick={() => setRailOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        className={"pa-rail " + (railOpen ? "open" : "")}
        aria-label="对话与助理空间"
      >
        <div className="pa-rail-top pa-drawer-head">
          <div className="pa-hist-search pa-drawer-search">
            <Search size={14} />
            <input
              type="search"
              value={historyQuery}
              onChange={(e) => setHistoryQuery(e.target.value)}
              placeholder="搜索"
              aria-label="搜索历史对话"
            />
            {historyQuery && (
              <button
                type="button"
                className="pa-hist-clear"
                aria-label="清空搜索"
                onClick={() => setHistoryQuery("")}
              >
                <X size={12} />
              </button>
            )}
          </div>
          <button
            type="button"
            className="pa-drawer-add-btn"
            aria-label="新开一条"
            title="新开一条"
            disabled={!!busy || !ready}
            onClick={() => {
              startFresh("");
              setRailOpen(false);
            }}
          >
            <Plus size={18} />
          </button>
          <button
            type="button"
            className="pa-icon-btn desktop-only"
            aria-label="收起侧栏"
            onClick={() => setRailCollapsed(true)}
          >
            <PanelLeftClose size={18} />
          </button>
          <button
            type="button"
            className="pa-icon-btn mobile-only"
            aria-label="关闭侧栏"
            onClick={() => setRailOpen(false)}
          >
            <X size={18} />
          </button>
        </div>

        <nav className="pa-drawer-primary" aria-label="核心空间">
          <button
            type="button"
            className={"pa-drawer-nav-item pa-drawer-brand-row" + (showWelcome ? " active" : "")}
            onClick={() => {
              startFresh("");
              setRailOpen(false);
            }}
          >
            <AssistantIdentity />
          </button>
          <button
            type="button"
            className="pa-drawer-nav-item"
            onClick={() => {
              setRailOpen(false);
              onGo("inspiration");
            }}
          >
            <span className="pa-drawer-ico">
              <Compass size={18} />
            </span>
            <span>灵感库</span>
          </button>
          <button
            type="button"
            className="pa-drawer-nav-item"
            onClick={() => {
              setRailOpen(false);
              onGo("works");
            }}
          >
            <span className="pa-drawer-ico">
              <Images size={18} />
            </span>
            <span>我的作品</span>
            {data.works.length > 0 && <small>{data.works.length}</small>}
          </button>
          <button
            type="button"
            className="pa-drawer-nav-item"
            onClick={() => {
              setRailOpen(false);
              setPanel("memory");
            }}
          >
            <span className="pa-drawer-ico">
              <BookOpen size={18} />
            </span>
            <span>记住的事</span>
            {candidateTotal > 0 && (
              <em className="pa-count-pill">{candidateTotal}</em>
            )}
          </button>
          <button
            type="button"
            className="pa-drawer-nav-item"
            onClick={() => {
              setRailOpen(false);
              setPanel("assets");
            }}
          >
            <span className="pa-drawer-ico">
              <ImagePlus size={18} />
            </span>
            <span>店铺资产与品牌</span>
          </button>
          <button
            type="button"
            className="pa-drawer-nav-item"
            onClick={() => {
              setRailOpen(false);
              setPanel("team");
            }}
          >
            <span className="pa-drawer-ico">
              <Users size={18} />
            </span>
            <span>{data.storeTeam?.mode === "member" ? "已加入：" + (data.storeTeam.storeName || "共享门店") : "门店团队"}</span>
          </button>
        </nav>

        <div className="pa-rail-scroll">
          {home.projects.length > 0 && (
            <div className="pa-rail-section">
              <div className="pa-section-head">
                <span>我的活动</span>
                <button
                  type="button"
                  onClick={() => {
                    setProject("+");
                    setPanel("project");
                  }}
                  title="新建活动"
                >
                  <Plus size={14} />
                </button>
              </div>
              {home.projects.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className={
                    "pa-rail-item " +
                    ((chat?.project || project) === p.id ? "active" : "")
                  }
                  onClick={() => startFresh(p.id)}
                >
                  <FolderKanban size={15} />
                  <span>{p.title}</span>
                </button>
              ))}
            </div>
          )}

          <div className="pa-rail-section">
            <div className="pa-section-head">
              <span>最近</span>
              {home.conversations.length > 0 && (
                <div className="pa-hist-filters">
                  <button
                    type="button"
                    className={"pa-hist-chip" + (!historyOnlyWork ? " active" : "")}
                    onClick={() => setHistoryOnlyWork(false)}
                  >
                    全部
                  </button>
                  <button
                    type="button"
                    className={"pa-hist-chip" + (historyOnlyWork ? " active" : "")}
                    onClick={() => setHistoryOnlyWork(true)}
                  >
                    含成品
                    {home.conversations.filter((c) => c.hasWork).length > 0 && (
                      <em>{home.conversations.filter((c) => c.hasWork).length}</em>
                    )}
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
                return <p className="pa-rail-empty">暂无对话</p>;
              }
              if (groups.length === 0) {
                return (
                  <p className="pa-rail-empty">
                    {historyQuery.trim() ? "没找到匹配的历史对话" : "暂无含成品的对话"}
                  </p>
                );
              }
              return groups.map((group) => (
                <div key={group.key} className="pa-hist-group">
                  <div className="pa-hist-date">{group.label}</div>
                  {group.items.map((c) => {
                    const pTitle = home.projects.find((p) => p.id === c.project)?.title;
                    const badgeTone = c.hasWork
                      ? "coral"
                      : pTitle
                        ? "purple"
                        : "blue";
                    return (
                      <div
                        key={c.id}
                        className={"pa-chat-row " + (c.id === chat?.id ? "active" : "")}
                      >
                        <button
                          type="button"
                          aria-current={c.id === chat?.id}
                          onClick={() => perform("open", () => openChat(c.id))}
                        >
                          <span className={"pa-chat-badge " + badgeTone} aria-hidden="true">
                            {c.hasWork ? <Images size={13} /> : <MessageSquare size={13} />}
                          </span>
                          <span className="pa-chat-meta">
                            <span className="pa-chat-title-row">
                              <b>{c.title}</b>
                              {c.hasWork && (
                                <em className="pa-work-badge">
                                  {c.workCount > 1 ? `${c.workCount}份成品` : "含成品"}
                                </em>
                              )}
                            </span>
                            {(c.activeStatus || pTitle || c.preview) && (
                              <small>
                                {c.activeStatus && (
                                  <i className="pa-live-dot" title={states[c.activeStatus]} />
                                )}
                                {c.activeStatus
                                  ? states[c.activeStatus]
                                  : c.preview || pTitle}
                              </small>
                            )}
                          </span>
                        </button>
                        <button
                          type="button"
                          className="pa-chat-del"
                          aria-label={"移除对话 " + c.title}
                          title="移除对话（后台制作继续）"
                          disabled={!!busy}
                          onClick={() =>
                            perform("archive", async () => {
                              await api(root + "/" + c.id, "DELETE");
                              const h = await syncHome();
                              if (c.id === chat?.id) {
                                if (h.conversations[0])
                                  await openChat(h.conversations[0].id);
                                else startFresh("");
                              }
                            })
                          }
                        >
                          <X size={14} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              ));
            })()}
          </div>
        </div>

        {!showWelcome && (
          <div className="pa-return-main-wrap">
            <button
              type="button"
              className="pa-return-main-pill"
              disabled={!!busy || !ready}
              onClick={() => {
                startFresh("");
                setRailOpen(false);
              }}
            >
              <img src="/favicon.png" alt="" />
              <span>回到今日推荐</span>
            </button>
          </div>
        )}

        <div className="pa-rail-footer pa-drawer-footer">
          {moreToolsOpen && (
            <div className="pa-rail-sublinks">
              <button
                type="button"
                onClick={() => {
                  setMoreToolsOpen(false);
                  setProject("+");
                  setPanel("project");
                }}
              >
                新建活动
              </button>
              <button type="button" onClick={() => { setRailOpen(false); onGo("mp"); }}>
                小程序版
              </button>
              <button type="button" onClick={() => { setRailOpen(false); onGo("studio"); }}>
                进阶创作台
              </button>
              <button type="button" onClick={() => { setRailOpen(false); setMoreToolsOpen(false); onFeedback(); }}>
                向开发者吐槽
              </button>
              <a href="#blind-review" onClick={() => setRailOpen(false)}>
                参与作品评审
              </a>
            </div>
          )}

          <div className="pa-account-strip pa-drawer-account">
            <button
              type="button"
              className="pa-account-btn"
              onClick={() => {
                setRailOpen(false);
                onOpenAccount();
              }}
            >
              <span className="pa-avatar">
                {(data.profile.name || "店").slice(0, 1)}
              </span>
              <span>
                <b>{data.profile.name || "我的小店"}</b>
                <small>
                  {unlimitedConsults ? "积分与咨询不限量" : data.unlimitedCredits ? "制作积分不限量" : data.credits + " 积分"}
                  {!data.unlimitedCredits && home.creditGuide?.poster > 0
                    ? ` ≈${Math.floor((data.credits || 0) / home.creditGuide.poster)}张图`
                    : ""}
                </small>
              </span>
            </button>
            <div className="pa-drawer-util-icons">
              <button
                type="button"
                className={"pa-util-icon" + (home.reminders?.dailyReminder ? " active" : "")}
                aria-label="每日提醒"
                aria-haspopup="dialog"
                title={reminder.enabled ? "站内提醒 · " + home.reminders.reminderTime : "设置每日提醒"}
                onClick={reminder.open}
              >
                <Bell size={16} />
              </button>
              <button
                type="button"
                className={"pa-util-icon" + (largeText ? " active" : "")}
                aria-label="大字模式"
                aria-pressed={largeText}
                title={largeText ? "关闭大字模式" : "开启大字模式"}
                onClick={() => setLargeText((v) => !v)}
              >
                <span className="da-aa-icon" aria-hidden="true">Aa</span>
              </button>
              <button
                type="button"
                className="pa-util-icon"
                aria-label="店铺档案"
                title="店铺档案"
                onClick={() => {
                  setRailOpen(false);
                  onGo("profile");
                }}
              >
                <Store size={16} />
              </button>
              <button
                type="button"
                className={"pa-util-icon" + (moreToolsOpen ? " active" : "")}
                aria-label="更多工具与设置"
                aria-expanded={moreToolsOpen}
                title="更多工具"
                onClick={() => setMoreToolsOpen((v) => !v)}
              >
                <Settings2 size={16} />
              </button>
            </div>
          </div>
        </div>
      </aside>

      <section className="pa-stage">
        <header className="pa-topbar pa-doubao-topbar">
          <div className="pa-topbar-left">
            <button
              type="button"
              className="pa-icon-btn mobile-only"
              aria-label="打开对话列表"
              onClick={() => {
                syncHome().catch(() => {});
                setRailOpen(true);
              }}
            >
              <Menu size={20} />
            </button>
            {railCollapsed && (
              <button
                type="button"
                className="pa-icon-btn desktop-only"
                aria-label="展开侧栏"
                onClick={() => setRailCollapsed(false)}
              >
                <PanelLeftOpen size={18} />
              </button>
            )}
          </div>

          <div className="pa-topbar-center">
            {showWelcome ? (
              <Brand />
            ) : (
              <div className="pa-topbar-title-row">
                <strong>{chat?.title || "搭两把手"}</strong>
                {projectName &&
                  projectName !== chat?.title &&
                  !chat?.title?.startsWith(projectName.slice(0, 12)) && (
                    <button
                      type="button"
                      className="pa-project-tag"
                      onClick={() => setPanel("project")}
                    >
                      {projectName}
                    </button>
                  )}
              </div>
            )}
            {!showWelcome && (
              <span className="pa-topbar-disclaimer">
                {unlimitedConsults && <span className="mobile-only">每日咨询不限量</span>}
                <span className={unlimitedConsults ? "desktop-only" : undefined}>
                  搭两把手 · {tagline}
                </span>
              </span>
            )}
          </div>

          <div className="pa-topbar-right">
            {!profileOpen && home.consultQuota && (
              <span className="da-quota-badge desktop-only">
                {unlimitedConsults ? "每日咨询不限量" : <>咨询剩余 <b>{home.consultQuota.remaining}</b> 次</>}
              </span>
            )}
            {!profileOpen && canRecord && (
              <button
                type="button"
                className={"pa-icon-btn pa-call-icon-btn" + (recording ? " recording" : "")}
                aria-label={recording ? "结束语音" : "语音对话"}
                title={recording ? "点击结束语音" : "语音说需求"}
                disabled={!!busy}
                onClick={voice}
              >
                <Phone size={18} />
              </button>
            )}
            {!showWelcome && (
              <button
                type="button"
                className="pa-icon-btn pa-today"
                aria-label="回到今日推荐"
                title="回到今日推荐"
                disabled={!!busy || !ready}
                onClick={() => startFresh("")}
              >
                今天
              </button>
            )}
          </div>
        </header>

        {showWelcome ? (
          <div className="pa-welcome-wrap pa-doubao-canvas">
            <div className={"pa-welcome-inner" + (!profileOpen && home.homeGuide ? " guided-home" : "")}>
              {profileOpen ? (
                <QuickOnboardingCard home={home} busy={!!busy || !ready} onSubmit={saveQuickProfile}
                  onRecognizePhoto={recognizeOnboardingPhoto}
                  onSkip={() => home.needsOnboarding ? saveQuickProfile() : setEditing(false)} />
              ) : ready && <>
              {reminder.notice}
              <div className="min-hero-head">
                {!home.homeGuide && <AssistantGreeting shopName={data.profile.name} role={home.businessRole} industry={home.industry} />}
                <div className="da-identity-strip">
                  <button
                    type="button"
                    className="da-identity-pill"
                    disabled={!!busy || !ready}
                    aria-expanded={profileOpen}
                    onClick={() => setEditing(true)}
                  >
                    <span>
                      {home.homeGuide && home.homeGuide.role + " · "}{home.industry || "选择行业，推荐更贴合"}
                    </span>
                    {home.industry && <em>切换</em>}
                  </button>
                  {unlimitedConsults && (
                    <span className="mobile-only">
                      <span className="da-quota-badge">每日咨询不限量</span>
                    </span>
                  )}
                </div>
              </div>

              </>}
              {busy && !profileOpen && (
                <p className="agent-feedback" role="status">
                  {busy === "send"
                    ? "助理正在整理…"
                    : busy === "refresh"
                      ? "正在换一批推荐…"
                      : busy === "upload"
                        ? "正在上传照片…"
                        : busy === "voice"
                          ? "正在把语音转成文字…"
                          : "正在处理…"}
                </p>
              )}
              {error && (
                <p className="error" role="alert">
                  {error}{" "}
                  {!ready && (
                    <button onClick={() => location.reload()}>重新连接</button>
                  )}
                </p>
              )}

              {!profileOpen && <>
              {home.pending && (
                <button
                  type="button"
                  className="pa-resume-card"
                  disabled={!!busy}
                  onClick={() =>
                    perform("open", () => openChat(home.pending.conversation))
                  }
                >
                  <div className="pa-resume-top">
                    <span>
                      <i className="pa-resume-dot" />
                      接着做 · {states[home.pending.status] || "进行中"}
                    </span>
                    {home.pending.cost != null && (
                      <b>{home.pending.cost} 积分</b>
                    )}
                  </div>
                  <div className="pa-resume-bottom">
                    <span>{home.pending.title || "未完成的创作任务"}</span>
                    <em>
                      继续处理 <ChevronRight size={15} />
                    </em>
                  </div>
                </button>
              )}
              <DailyRecommendations
                unlimitedConsults={unlimitedConsults}
                recommendations={home.recommendations}
                busy={!!busy || !ready}
                onRefresh={refreshRecommendations}
                onOpen={runConsult}
                tip={tip}
                key={JSON.stringify([home.businessRole, home.industry])}
                shop={home.shopName || data.profile.name}
                editor={editor} setEditor={setEditor}
                project={project || chat?.project}
                guide={home.homeGuide}
                role={home.businessRole}
                onDraft={prepareCreativeDraft}
              >
                {ready && home.workspace === data.workspace && home.businessTodos &&
                  <HomeDesk key={home.workspace} desk={reminder.desk} home={home} setHome={setHome}
                    setEditor={setEditor} busy={!!busy} onPrepare={prompt =>
                      input.trim() || target || options.asset || options.references?.length || options.videoReference || options.recipeId
                        ? tip?.("请先处理输入框里的草稿或素材") : stageRequest({prompt})}/>}
              </DailyRecommendations>
              </>}
            </div>
          </div>
        ) : (
          <div className="pa-thread-scroll">
            <div className="pa-thread">
                {messages.map((m) => {
                  if (m.kind === "task") {
                    if (latestCard.get(m.task) !== m.seq) return null;
                    const t = cards.get(m.task);
                    return (
                      t && (
                        <div className="pa-turn assistant" key={m.seq}>
                          <div className="pa-turn-mark">
                            <img src="/favicon.png" alt="" />
                          </div>
                          <div className="pa-turn-body">
                            <AgentTask
                              writing={writing[t.id] === t.revision}
                              writingError={
                                writingErrors[t.id]?.revision === t.revision
                                  ? writingErrors[t.id].message
                                  : ""
                              }
                              onOpenMemory={() => setPanel("memory")}
                              {...{ task: t, busy: !!busy, action, send, edit, tip }}
                            />
                          </div>
                        </div>
                      )
                    );
                  }
                  if (m.kind === "qa")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
                          <QaCard
                            message={m}
                            busy={!!busy}
                            onAction={handleQaAction}
                            onOpenMemory={() => setPanel("memory")}
                            tip={tip}
                          />
                        </div>
                      </div>
                    );
                  if (m.kind === "consult")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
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
                            onSpeak={(text, key) => playVoiceReply(text, `${m.seq}:${key}`)}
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
                        </div>
                      </div>
                    );
                  if (m.kind === "knowledge_quote")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark"><img src="/favicon.png" alt="" /></div>
                        <div className="pa-turn-body">
                          <KnowledgeQuote turn={m} latest={m === messages.at(-1)} busy={!!busy} run={perform}
                            onResult={async (result) => {
                              if (!live.current) return;
                              if (current.current === result.conversation.id) display(result.conversation);
                              await refresh();
                              await syncHome();
                            }}
                          />
                        </div>
                      </div>
                    );
                  if (m.kind === "knowledge_card")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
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
                        </div>
                      </div>
                    );
                  if (m.kind === "material_quote")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
                          <MaterialQuoteCard
                            quoteData={m.quote}
                            busy={!!busy}
                            onProduce={produceMaterial}
                            onRestyle={restyleMaterial}
                            onEdit={quote => openMaterialBuilder(null, quote)}
                          />
                        </div>
                      </div>
                    );
                  if (m.kind === "material_result")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
                          <MaterialResultCard material={m.material} seq={m.seq} />
                        </div>
                      </div>
                    );
                  if (m.kind === "content_plan")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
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
                        </div>
                      </div>
                    );
                  if (m.kind === "topics")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">{topicCards(m)}</div>
                      </div>
                    );
                  if (m.kind === "pick_work")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
                          <div className="pa-prose">{m.text}</div>
                          <div className="agent-links">
                            {m.items.map((w) => (
                              <button
                                className="pa-inline-chip"
                                disabled={!!busy}
                                key={w.id}
                                onClick={() => {
                                  if (m.needsInstruction) {
                                    setWorkRef(w);
                                    setInput("照这个再做，");
                                    textarea.current?.focus();
                                  } else
                                    send(
                                      m.instruction,
                                      { action: "new", workRef: w },
                                      {},
                                    );
                                }}
                              >
                                {w.label}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    );
                  if (m.kind === "switch")
                    return (
                      <div className="pa-turn assistant" key={m.seq}>
                        <div className="pa-turn-mark">
                          <img src="/favicon.png" alt="" />
                        </div>
                        <div className="pa-turn-body">
                          <div className="pa-prose">
                            这像是一个新任务，要另开对话避免和当前任务混淆吗？
                          </div>
                          <div className="agent-links">
                            <button
                              className="agent-chip-primary"
                              disabled={!!busy}
                              onClick={() =>
                                send(m.text, { action: "branch" }, m.options)
                              }
                            >
                              另开新对话（推荐）
                            </button>
                            <button
                              className="pa-inline-chip"
                              disabled={!!busy}
                              onClick={() =>
                                send(m.text, { action: "here" }, m.options)
                              }
                            >
                              留在这里继续
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  if (m.role === "user")
                    return (
                      <div className="pa-turn user" key={m.seq}>
                        <div className="pa-user-bubble">
                          {m.asset && (
                            <img
                              className="agent-source-photo"
                              src={"/api/assets/" + m.asset + "/original"}
                              alt="本条消息的商品照片"
                            />
                          )}
                          <div>{m.text}</div>
                        </div>
                      </div>
                    );
                  return (
                    <div className="pa-turn assistant" key={m.seq}>
                      <div className="pa-turn-mark">
                        <img src="/favicon.png" alt="" />
                      </div>
                      <div className="pa-turn-body">
                        <div className="pa-prose">{m.text}</div>
                        {m.text && (
                          <button
                            type="button"
                            className={"pa-speak-btn" + (speakingSeq === m.seq ? " active" : "")}
                            onClick={() => playVoiceReply(m.text, m.seq)}
                          >
                            {speakingSeq === m.seq ? <Square size={11} /> : <Volume2 size={12} />}
                            <span>{speakingSeq === m.seq ? "停止朗读" : "听语音"}</span>
                          </button>
                        )}
                        {m.recalled?.length > 0 && (
                          <button
                            type="button"
                            className="agent-bubble-recalled"
                            onClick={() => setPanel("memory")}
                          >
                            <BookOpen size={11} />
                            已参考记忆：{m.recalled.map((r) => r.name).join("、")}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
                {convertingLabel && (
                  <div className="pa-turn assistant" role="status" aria-live="polite">
                    <div className="pa-turn-mark">
                      <img src="/favicon.png" alt="" />
                    </div>
                    <div className="pa-turn-body">
                      <div className="pa-prose">
                        <LoaderCircle size={14} className="spin" style={{ verticalAlign: "-2px", marginRight: 6 }} />
                        {convertingLabel}
                      </div>
                    </div>
                  </div>
                )}
                <div ref={end} />
              </div>
            </div>
        )}

        {!profileOpen && ready && <div className="pa-dock pa-doubao-dock">
          <div className="pa-dock-inner">
            {!showWelcome && pendingCandidate && (
              <div className="agent-candidate-bar" role="status">
                <span>
                  <Sparkles size={14} />
                  {pendingCandidate.shopHabit ? (pendingCandidate.dimension === "做法" ? "平时也这样做吗？确认后用于推广。" : "这条可以用来写内容吗？") : "需要长期记住吗？"}<b>{pendingCandidate.dimension || pendingCandidate.name}</b>：
                  {pendingCandidate.value}
                </span>
                <div>
                  <button
                    type="button"
                    className="agent-chip-primary"
                    disabled={!!busy}
                    onClick={() => decideCandidate(pendingCandidate, true)}
                  >
                    记住
                  </button>
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => decideCandidate(pendingCandidate, false)}
                  >
                    不用
                  </button>
                </div>
              </div>
            )}
            {!showWelcome && busy && (
              <p className="agent-feedback" role="status">
                {busy === "send"
                  ? "助理正在整理…"
                  : busy === "upload"
                    ? "正在上传照片…"
                    : busy === "voice"
                      ? "正在把语音转成文字…"
                      : "正在处理…"}
              </p>
            )}
            {!showWelcome && error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            {bottomDockEl}
          </div>
        </div>}
      </section>

      {panel === "project" && (
        <Modal title="营销项目" onClose={() => setPanel("")}>
          <div className="agent-fields">
            <p className="agent-hint-text">
              同一项目下的对话共享活动价格与资料，不同活动互不串用。
            </p>
            <label>
              选择或新建项目
              <select
                value={project}
                onChange={(e) => setProject(e.target.value)}
              >
                <option value="">独立对话（仅用店铺长期记忆）</option>
                {home.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
                <option value="+">+ 新建项目…</option>
              </select>
            </label>
            {project === "+" && (
              <input
                aria-label="项目名称"
                maxLength={60}
                placeholder="例如：周末满减活动、春季上新"
                value={projectTitle}
                onChange={(e) => setProjectTitle(e.target.value)}
              />
            )}
            <button
              className="primary"
              disabled={!!busy || (project === "+" && !projectTitle.trim())}
              onClick={() =>
                perform("new", async () => {
                  let pid = project;
                  if (pid === "+")
                    pid = (
                      await api("/agent/projects", "POST", {
                        title: projectTitle,
                      })
                    ).id;
                  await create(pid);
                  reset();
                  setRailOpen(false);
                  setProject(pid);
                  setProjectTitle("");
                  textarea.current?.focus();
                })
              }
            >
              进入该项目对话
            </button>
          </div>
        </Modal>
      )}

      {panel === "footage" && (
        <Modal title="实拍分镜" onClose={() => setPanel("")}>
          <ShotClips clips={options.shotClips} duration={options.duration || task?.duration || 15}
            expanded busy={busy} perform={perform} onChange={(shotClips) => change({ kind: "video", shotClips })} />
        </Modal>
      )}
      {panel === "asset" && (
        <Modal title="商品实拍与参考素材" onClose={() => setPanel("")}>
          <div className="agent-fields">
            <label className="agent-check-row">
              <input
                type="checkbox"
                checked={assetRights}
                onChange={(e) => confirmRights(e.target.checked)}
              />
              <span>我有权使用所选商品照片或参考素材</span>
            </label>
            <button
              className="primary"
              disabled={!!busy || !assetRights}
              onClick={() => file.current.click()}
            >
              <ImagePlus size={16} />
              从相册选择照片（最多三张）
            </button>
            <label>
              视频节奏参考（选填）
              <input
                type="file"
                accept="video/mp4,video/quicktime"
                disabled={!assetRights || !!busy}
                onChange={(e) => {
                  const f = e.target.files[0];
                  e.target.value = "";
                  if (!f) return;
                  perform("upload", async () => {
                    const form = new FormData();
                    form.append("video", f);
                    form.append("authorized", "true");
                    const clip = await api("/video-references", "POST", form);
                    change({ kind: "video", videoReference: clip.id });
                  });
                }}
              />
            </label>
            {options.videoReference && <small>已添加视频节奏参考</small>}
            {data.assets.length > 0 && (
              <label>
                或从素材库选用
                <select
                  disabled={!assetRights}
                  value={options.asset || ""}
                  onChange={(e) =>
                    change({
                      asset: e.target.value,
                      references: styleRefs,
                      assetMode: "original",
                      assetConfirmed: false,
                      identityRegion: null,
                    })
                  }
                >
                  <option value="">选择已有照片</option>
                  {data.assets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {asset && (
              <ProductRegion
                asset={asset}
                region={options.identityRegion}
                change={(area) =>
                  change({ identityRegion: area, assetConfirmed: false })
                }
              >
                <label className="agent-check-row">
                  <input
                    type="checkbox"
                    checked={!!options.assetConfirmed}
                    onChange={(e) =>
                      change({ assetConfirmed: e.target.checked })
                    }
                  />
                  <span>包装文字与标识清晰完整</span>
                </label>
              </ProductRegion>
            )}
            <button
              className="secondary"
              disabled={!!busy}
              onClick={() => setPanel("")}
            >
              完成
            </button>
            {error && <p className="error">{error}</p>}
          </div>
        </Modal>
      )}

      {(panel === "spec" || panel === "own") && (
        <Modal
          title={panel === "own" ? "使用我的文案" : "画幅与规格"}
          onClose={() => setPanel("")}
        >
          <div className="agent-fields">
            {panel === "spec" && (
              <>
                <fieldset className="spec-picker">
                  <legend>作品类型</legend>
                  {[
                    ["", "自动判断"],
                    ...Object.entries(kinds),
                  ].map(([k, l]) => (
                    <button
                      key={k || "auto"}
                      type="button"
                      aria-pressed={(options.kind || "") === k}
                      onClick={() =>
                        setOptions((o) => {
                          const { kind, ratio, ...rest } = o;
                          if (k !== "video") {
                            delete rest.shotClips;
                            delete rest.videoMotion;
                          }
                          if (k && k !== "poster") {
                            delete rest.references;
                            delete rest.recipeId;
                            delete rest.posterStyle;
                          }
                          return k ? { ...rest, kind: k } : rest;
                        })
                      }
                    >
                      {l}
                    </button>
                  ))}
                </fieldset>
                {activeKind === "video" && (
                  <fieldset className="spec-picker"><legend>商品短片画面与运镜</legend>
                    {[
                      ["local", "商品实拍轻动效"],
                      ["cinematic", "广告大片（3D运镜/扫光）"],
                      ...((options.duration || 15) === 15 ? [["economy", "动态氛围背景（省积分）"]] : []),
                    ].map(([value, label]) => (
                      <button type="button" key={value} aria-pressed={(options.videoMotion || "local") === value}
                        onClick={() => change({ videoMotion: value })}>{label}</button>
                    ))}
                  </fieldset>
                )}
                {activeKind !== "copy" && (
                  <RatioPicker
                    value={activeRatio}
                    onChange={(ratio) => change({ ratio })}
                  />
                )}
                {activeKind === "video" ? (
                  <fieldset className="spec-picker">
                    <legend>短片时长</legend>
                    {data.videoDurations.map((n) => (
                      <button
                        key={n}
                        type="button"
                        aria-pressed={
                          (options.duration || task?.duration || 15) === n
                        }
                        onClick={() => change({ duration: n })}
                      >
                        {n} 秒
                      </button>
                    ))}
                  </fieldset>
                ) : (
                  activeKind !== "copy" && (
                    <fieldset className="spec-picker">
                      <legend>图片数量（制作前确认积分）</legend>
                      {[1, 2].map((n) => (
                        <button
                          key={n}
                          type="button"
                          aria-pressed={
                            (options.imageCount || task?.imageCount || 1) === n
                          }
                          onClick={() => change({ imageCount: n })}
                        >
                          {n} 张 · {data.prices.copy + data.prices.poster * n}{" "}
                          积分
                        </button>
                      ))}
                    </fieldset>
                  )
                )}
              </>
            )}
            <label>
              已有文案（选填，填写后直接使用）
              <textarea
                maxLength={360}
                placeholder={activeKind === "video" && (options.asset || task?.asset) && (options.duration || task?.duration || 15) === 15
                  ? "可分三行填写口播：开场、商品细节、收尾"
                  : "第一行写标题，可换行填写正文"}
                value={options.ownCopy || ""}
                onChange={(e) => change({ ownCopy: e.target.value })}
              />
            </label>
            <button
              className="primary"
              onClick={() => {
                const isOwn = panel === "own";
                setPanel("");
                if (isOwn && task && !task.run && (options.ownCopy || "").trim()) {
                  send("使用我的文案", {}, options, true);
                  return;
                }
                if (task && !input)
                  setInput(options.ownCopy ? "使用我的文案" : "按这个规格制作");
                textarea.current?.focus();
              }}
            >
              <Check size={16} />
              {panel === "own" && task && !task.run && (options.ownCopy || "").trim()
                ? "应用这段文案"
                : "确定规格"}
            </button>
          </div>
        </Modal>
      )}

      {panel === "material" && materialBuilder && (
        <Modal className="material-dialog" title="做宣传物料" onClose={() => setPanel("")}>
          <MaterialBuilderForm
            {...materialBuilder}
            error={error}
            placements={home.scenarios?.find((s) => s.id === "material")?.placements}
            assets={data.assets}
            busy={!!busy}
            onQuote={quoteMaterial}
            onUploadQr={uploadMaterialQr}
            onQuickPoster={() => {
              setPanel("");
              setOptions({ kind: "poster" });
              textarea.current?.focus();
            }}
          />
        </Modal>
      )}

      {panel === "memory" && (
        <AgentMemory
          conversationId={chat?.id}
          project={chat?.project}
          projectName={projectName}
          assets={data.assets}
          weeks={home.weeks}
          onWeeks={(weeks) => setHome((h) => ({ ...h, weeks }))}
          onChanged={() => {
            syncHome();
            if (chat?.id) api(root + "/" + chat.id).then(display).catch(() => {});
          }}
          onClose={() => setPanel("")}
        />
      )}

      {panel === "assets" && (
        <StoreAssetsModal
          assets={data.assets}
          profileName={data.profile?.name}
          onPickAsset={(picked) => {
            change({ asset: picked.id, assetCutout: false });
          }}
          onRefresh={refresh}
          onClose={() => setPanel("")}
          tip={tip}
        />
      )}

      {panel === "team" && (
        <StoreTeamModal
          onChanged={async () => {
            await refresh();
            await syncHome();
          }}
          onClose={() => setPanel("")}
          tip={tip}
        />
      )}
    </div>
  );
}
