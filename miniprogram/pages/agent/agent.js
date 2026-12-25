const { creationDock, stage } = require("../../lib/creation-dock");
const { reviewShot } = require("../../lib/review-shot");
const uptake = require("../../lib/content-use");
const api = require("../../lib/api");
const style = require("../../lib/style-reference");
const audio = require("../../lib/agent-speech");
const key = () => Date.now().toString(36) + Math.random().toString(36).slice(2);
const labels = {
  planning: "正在规划",
  waiting_input: "需要补充",
  waiting_copy: "请选择文案",
  waiting_script: "准备脚本",
  quoted: "等待确认",
  queued: "排队中",
  running: "正在制作",
  reviewing: "正在审核",
  delivered: "已交付",
  failed: "制作未全部完成",
  cancelled: "已取消",
};
function turns(chat, seriesPage = {}) {
  const cards = new Map(chat.tasks.map((t) => [t.id, t]));
  const last = {};
  chat.messages.forEach((m) => {
    if (m.task) last[m.task] = m.seq;
  });
  return chat.messages
    .filter((m) => !m.task || last[m.task] === m.seq)
    .map((m) => {
      const card = cards.get(m.task);
      if (card) {
        return {
          ...m,
          card: {
            ...card,
            deliveryLabel: (card.deliveries || []).join("、") ||
              ({ copy: "推广文案", poster: "营销海报", video: "宣传短片" })[card.kind],
            recalledText: (card.recalledMemories || []).map((r) => r.name).join("、"),
            stateText: labels[card.status],
            canCancel: [
              "planning",
              "waiting_input",
              "waiting_copy",
              "waiting_script",
              "quoted",
              "queued",
            ].includes(card.status),
          },
        };
      }
      if (m.kind === "consult" && m.card) {
        const c = m.card;
        if (c.design) {
          const {layout, sections, states, checks} = c.design;
          const scale = layout && Math.min(535 / layout.width, 750 / layout.height);
          return {...m, proofScale:scale || 0, reviewText:[
            ...sections.map(pair => pair.join("\n")),
            ...(states || []).map(s => [s.name,s.trigger,s.button,s.repeat,s.focus].join(" · ")),
            ...(checks || []).map(pair => pair.join("\n")),
          ].join("\n\n")};
        }
        return {
          ...m,
          canRewrite: !c.practice && !c.businessAction?.internal && c.businessAction?.kind !== "stop" &&
            (c.mode === "sales_coach" || c.mode === "knowledge"),
          canConvert: !c.practice && !!c.convertActions?.length,
          recalledText: (m.recalled || []).map((r) => r.name).join("、"),
        };
      }
      const kc = m.knowledgeCard;
      if (kc) {
        const pages = Array.isArray(kc.pages) && kc.pages.length ? kc.pages : null;
        const idx = pages ? Math.min(Number(seriesPage[kc.id]) || 0, pages.length - 1) : 0;
        const fmtAliases = {
          knowledge_card: "story_single",
          knowledge_diagram: "story_single",
          knowledge_comic: "story_comic",
          knowledge_series: "story_series",
          knowledge_blueprint: "story_contrast",
        };
        const themeAliases = {
          paper: "illustration",
          minimal: "illustration",
          swiss: "illustration",
          warm: "film",
          slate: "photo",
          blueprint: "photo",
        };
        const rawFmt = kc.format || "story_single";
        const rawTheme = kc.theme || "illustration";
        return {
          ...m,
          recalledText: (m.recalled || []).map((r) => r.name).join("、"),
          activePageIndex: idx,
          activePage: pages ? pages[idx] : kc,
          storyFormat: fmtAliases[rawFmt] || rawFmt,
          storyTheme: themeAliases[rawTheme] || rawTheme,
        };
      }
      return {
        ...m,
        recalledText: (m.recalled || []).map((r) => r.name).join("、"),
      };
    });
}

function groupHistory(list = [], query = "", onlyWork = false) {
  const q = (query || "").trim().toLowerCase();
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 86400000;
  const buckets = {
    today: { key: "today", label: "今天", items: [] },
    yesterday: { key: "yesterday", label: "昨天", items: [] },
    week: { key: "week", label: "近 7 天", items: [] },
    older: { key: "older", label: "更早", items: [] },
  };
  (list || []).forEach((c) => {
    if (onlyWork && !c.hasWork) return;
    if (q) {
      const hay = ((c.title || "") + " " + (c.preview || "")).toLowerCase();
      if (!hay.includes(q)) return;
    }
    const stamp = c.updated || c.created || "";
    const parsed = stamp ? new Date(stamp) : null;
    const ok = parsed && !Number.isNaN(parsed.getTime());
    const diffDays = ok
      ? Math.floor((todayStart - new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()).getTime()) / dayMs)
      : 999;
    const enriched = {
      ...c,
      statusText: c.activeStatus ? (labels[c.activeStatus] || c.activeStatus) : "",
      workBadge: c.hasWork ? (c.workCount > 1 ? c.workCount + "份成品" : "含成品") : "",
    };
    if (diffDays <= 0) buckets.today.items.push(enriched);
    else if (diffDays === 1) buckets.yesterday.items.push(enriched);
    else if (diffDays <= 7) buckets.week.items.push(enriched);
    else buckets.older.items.push(enriched);
  });
  return [buckets.today, buckets.yesterday, buckets.week, buckets.older].filter((g) => g.items.length > 0);
}

Page({
  dislike: require("../../lib/feedback"),
  ...require("./practice"),
  ...audio.methods,
  ...style.methods,
  data: {
    ...audio.data,
    text: "",
    chat: null,
    turns: [],
    history: [],
    historyGroups: [],
    historyQuery: "",
    historyOnlyWork: false,
    historyWorkCount: 0,
    showHistory: false,
    cameraMenuOpen: false,
    plusMenuOpen: false,
    showRefPicker: false,
    shotClips: [], showShotClips: false, clipBusy: false, cinematicVideo: false,
    busy: false,
    error: "",
    asset: null,
    assetPhoto: "",
    seriesPage: {},
    blindBriefId: "",
    focusedTask: "",
    workspaceReady: false,
    recommendations: [],
    scenarios: [],
    consultQuota: null,
    businessTodos: null,
    practiceDrafts: {},
    businessInputs: {},
    knowledgeVisualCost: 0,
    generatingTip: "",
    consultMode: "",
    consultPicks: [],
    refreshOffset: 0,
    largeText: false,
    expandedSeqs: {},
    openPosts: {}, replySelection: {}, convertSelection: {},
    customerFollowOpen: false, customerFollowText: "", customerFollowFree: false,
    replyTools: {},
    planDays: {},
    planEditKey: "",
    planEditText: "",
    openPairings: {},
    campaignSeq: null,
    campaignDraft: { discountCap: "", timeWindow: "", participationLimit: "每桌限 1 次", safetyConfirmed: false },
    campaignSelectedMap: {},
    campaignSelectedCount: 0,
    showMaterialBuilder: false,
    materialSpecs: [],
    materialExtras: false,
    materialSizeOpen: false,
    materialForm: { specKind: "x_stand", style: "editorial", title: "", subtitle: "", details: "", qrUrl: "", qrAsset: "" },
    materialQrHint: "",
    materialGuides: {},
    previewFiles: {},
  },
  onLoad(query = {}) {
    this.workspace = "";
    this.serial = 0;
    this.entryRoute = query;
    this.emptyNew = query.mode === "new" || query.mode === "call";
    if (query.mode === "new" || query.mode === "call") {
      this.entryDraft = getApp().globalData.agentEntry;
      getApp().globalData.agentEntry = null;
    }
  },
  async onShow() {
    this.visible = true;
    this.setData({
      workspaceReady: false,
      largeText: !!wx.getStorageSync("trupic.largeText"),
    });
    const route = this.entryRoute || {};
    let scrollTask;
    const ready = await this.act(async (valid) => {
      const home = await api.request("agent");
      if (!valid()) return;
      if (this.workspace !== home.workspace) {
        this.ref = null;
        this.workspace = home.workspace;
        this.homeSubmission = null;
        this.materialEdits = null;
        this.previewRequests = new Set();
        this.setData({ chat: null, turns: [], practiceDrafts: {}, replyTools: {}, openPosts: {},
          materialSpecs: [], showMaterialBuilder: false, materialForm: { style: "editorial", title: "", subtitle: "", details: "" }, asset: null, assetPhoto: "", shotClips: [], showShotClips: false, clipBusy: false, cinematicVideo: false, styleWorkspace: this.workspace, styleReference: null, styleBusy: false, blindBriefId: "", text: "", focusedTask: "", showHistory: false, previewFiles: {}, materialGuides: {} });
      }
      const picked = getApp().globalData.pickedAsset;
      if (picked && picked.workspace === home.workspace && picked.target === "agent") {
        getApp().globalData.pickedAsset = null;
        this.setData({ asset: { id: picked.id, name: "本店实拍" }, assetPhoto: picked.photo || "" });
      }
      const convs = home.conversations || [];
      this.setData({
        history: convs,
        businessTodos: home.businessTodos || null,
        copyAuditEnabled: !!home.copyAuditEnabled,
        businessInputs: {},
        historyGroups: groupHistory(convs, this.data.historyQuery, this.data.historyOnlyWork),
        historyWorkCount: convs.filter((c) => c.hasWork).length,
        showHistory: route.mode === "history",
        recommendations: home.recommendations || [],
        scenarios: home.scenarios || [], creationDock: creationDock(home),
        consultQuota: home.consultQuota || null,
        creditGuide: home.creditGuide,
        knowledgeVisualCost: (home.creditGuide && home.creditGuide.knowledgeVisual) || 0,
      });
      const saved = wx.getStorageSync("trupic.agent." + this.workspace);
      const preferred = route.conversation || this.data.chat?.id || saved;
      const target = home.conversations.find((r) => r.id === preferred)?.id ||
        (!route.conversation && home.conversations[0]?.id);
      if (route.conversation && !target) throw new Error("这段对话已归档或不属于当前商家。");
      if (target && !this.emptyNew) {
        const chat = await api.request("agent/conversations/" + target + "/visit", "POST", {});
        if (!valid()) return;
        const focus = chat.tasks.find((task) => task.id === route.task);
        this.setData({ focusedTask: focus?.id || this.data.focusedTask });
        this.display(chat);
        scrollTask = focus?.id;
      }
      this.setData({ workspaceReady: true }, () => {
        if (scrollTask && this.visible && wx.pageScrollTo)
          wx.pageScrollTo({ selector: "#task-" + scrollTask, duration: 250 });
        else if (this.visible && this.data.turns[this.data.turns.length - 1]?.kind === "knowledge_quote")
          this._scrollToBottom();
      });
      return true;
    });
    if (!ready || !this.visible) return;
    this.entryRoute = null;
    const entry = this.entryDraft;
    this.entryDraft = null;
    if (entry && entry.workspace === this.workspace) {
      if (entry.consult) {
        await this.runConsult(
          entry.consult.mode || "knowledge",
          entry.consult.query || "",
          entry.consult.assetId || "",
          { recommendation: entry.consult },
        );
      } else if (entry.planDays) {
        await this.generatePlan(Number(entry.planDays) || 7);
      } else if (entry.screenshotAsset) {
        await this.runScreenshotReply(entry.screenshotAsset, entry.screenshotNote || "");
      } else if (entry.materialSpecKind) {
        await this.openMaterialBuilder(entry.materialSpecKind);
      } else {
        this.setData({ text: entry.text || "", asset: entry.asset || null, assetPhoto: entry.photo || "",
          showShotClips: !!entry.showShotClips, shotClips: [], cinematicVideo: !!entry.cinematicVideo, styleReference: entry.styleReference || null, blindBriefId: entry.blindBriefId || "" });
        if (entry.send && this.data.text.trim()) {
          this.homeSubmission = entry;
          await this.send();
        }
      }
    }
    if (route.mode === "call" && this.visible && (!entry || entry.workspace === this.workspace))
      this.toggleCall();
  },
  onHide() {
    this.rememberDraft();
    this.visible = false;
    this.stopEnding();
    clearTimeout(this.timer);
    clearTimeout(this._histTimer);
    clearTimeout(this._planPollTimer);
    this.serial++;
    this.switchAudioOff();
    this.setData({ busy: false, generatingTip: "" });
  },
  onUnload() {
    this.onHide();
  },
  async act(fn) {
    if (this.data.busy) return;
    const serial = ++this.serial;
    const valid = () => this.visible && this.serial === serial;
    clearTimeout(this.timer);
    this.setData({ busy: true, error: "" });
    try {
      return await fn(valid);
    } catch (e) {
      if (valid()) this.setData({ error: e.message });
    } finally {
      if (valid()) {
        this.setData({ busy: false });
        this.schedule();
      }
    }
  },
  rememberDraft() {
    const { chat, text, asset, assetPhoto, shotClips, showShotClips, cinematicVideo, styleReference, blindBriefId } = this.data;
    if (!chat || !this.workspace) return;
    const shared = getApp().globalData;
    const drafts = shared.chatDrafts || (shared.chatDrafts = {});
    const id = this.workspace + "/" + chat.id;
    if (!text && !asset && !shotClips.length && !cinematicVideo && !styleReference && !blindBriefId && !this.ref) delete drafts[id];
    else drafts[id] = { ref: this.ref, fields: { text, asset, assetPhoto, shotClips, showShotClips, cinematicVideo, styleReference, blindBriefId } };
  },
  display(c, reviewSeq) {
    this.emptyNew = false;
    const change = c.id !== this.data.chat?.id;
    let draft;
    if (change) {
      this.rememberDraft();
      draft = getApp().globalData.chatDrafts?.[this.workspace + "/" + c.id];
      if (draft || this.data.chat) this.ref = draft?.ref || null;
    }
    const last = c.messages[c.messages.length - 1];
    const previous = this.data.turns[this.data.turns.length - 1];
    const showQuote = last?.kind === "knowledge_quote" && last.quote?.quoteId !== previous?.quote?.quoteId;
    this.setData({
      chat: c,
      ...(change || last?.seq !== previous?.seq ? { customerFollowOpen:false, customerFollowText:"", customerFollowFree:false } : {}),
      ...(change ? { replySelection: {}, convertSelection: {}, replyTools: {}, openPosts: {}, openPairings: {}, deskEditing: false } : {}),
      ...(change && this.data.chat ? { text: "", asset: null, assetPhoto: "", shotClips: [], showShotClips: false, clipBusy: false, cinematicVideo: false, styleReference: null, blindBriefId: "" } : {}),
      ...draft?.fields,
      turns: turns(c, this.data.seriesPage),
      candidate: (c.candidates || [])[0] || null,
    }, () => {
      if (reviewSeq && this.visible && wx.pageScrollTo)
        return wx.pageScrollTo({ selector: "#turn-" + reviewSeq, duration: 200 });
      if (showQuote && this.visible && this.data.workspaceReady) this._scrollToBottom();
      if (["consult", "content_plan", "material_quote"].includes(last?.kind) && last.seq !== previous?.seq && this.visible && wx.pageScrollTo)
        wx.pageScrollTo({ selector: "#turn-" + last.seq, duration: 200 });
    });
    wx.setStorageSync("trupic.agent." + this.workspace, c.id);
    this.loadPreviews(c);
    this.watchEnrichingPlans(c);
  },
  loadPreviews(chat) {
    const pending = this.previewRequests || (this.previewRequests = new Set());
    const enqueue = (id, url) => {
      if (!url || pending.has(id) || this.data.previewFiles[id]) return;
      pending.add(id);
      api.download(url).then((file) => {
        if (this.previewRequests === pending) this.setData({ ["previewFiles." + id]: file });
      }).catch(() => {}).finally(() => pending.delete(id));
    };
    for (const m of chat.messages) {
      const card = m.knowledgeCard || m.material;
      if (!card) continue;
      if (Array.isArray(card.pages) && card.pages.length) {
        for (const p of card.pages) enqueue(p.id, p.imageUrl);
        continue;
      }
      const guide = m.material && this.data.materialGuides[card.id];
      const id = card.id + (guide ? "_guide" : "");
      const url = guide ? card.guideUrl : card.imageUrl || card.previewUrl;
      enqueue(id, url);
    }
  },
  pickSeriesPage(e) {
    const { cardId, index } = e.currentTarget.dataset;
    if (!cardId) return;
    const next = { ...this.data.seriesPage, [cardId]: Number(index) || 0 };
    this.setData({
      seriesPage: next,
      turns: this.data.chat ? turns(this.data.chat, next) : this.data.turns,
    });
  },
  schedule() {
    clearTimeout(this.timer);
    if (!this.visible || !this.data.chat) return;
    const serial = this.serial,
      id = this.data.chat.id;
    this.timer = setTimeout(
      async () => {
        try {
          const c = await api.request("agent/conversations/" + id);
          if (this.visible && this.serial === serial) this.display(c);
        } catch (e) {
          if (this.visible && this.serial === serial)
            this.setData({ error: e.message });
        } finally {
          if (this.visible && this.serial === serial) this.schedule();
        }
      },
      this.data.chat.tasks.some((t) =>
        ["planning", "queued", "running", "reviewing"].includes(t.status),
      )
        ? 2000
        : 12000,
    );
  },
  refreshRecs() {
    const next = (this.data.refreshOffset || 0) + 1;
    return this.act(async (valid) => {
      const home = await api.request("agent?refresh=" + next);
      if (!valid()) return;
      this.setData({
        refreshOffset: next,
        recommendations: home.recommendations || [],
        consultQuota: home.consultQuota || null,
      });
    });
  },
  tapRecommendation(e) {
    const rec = e.currentTarget.dataset.item;
    if (!rec) return;
    return this.runConsult(rec.mode || "knowledge", rec.query || rec.title, rec.assetId || "", { recommendation: rec });
  },
  pickGroup(e) {
    this.setData({ pickGroupName: e.currentTarget.dataset.group || "", showMorePicks:false });
  },
  toggleMorePicks() {
    this.setData({ showMorePicks:!this.data.showMorePicks });
  },
  tapScenario(e) {
    const sc = e.currentTarget.dataset.item;
    if (!sc) return;
    if (sc.prompt) {
      const draft = stage(sc.prompt, this.data.text);
      if (draft.length > 1200 || this.data.shotClips?.length || this.data.cinematicVideo)
        return wx.showToast({title:"请先处理已有草稿",icon:"none"});
      this.setData({text:draft, consultMode:"", error:""});
      return;
    }
    if (sc.action === "content_plan") {
      return wx.showActionSheet({itemList:["3 天","7 天","30 天"], success:({tapIndex}) => {
        this.setData({consultMode:""});
        this.generatePlan([3,7,30][tapIndex]);
      }});
    }
    if (sc.action === "material") return this.openMaterialBuilder("x_stand");
    if (sc.mode === "playbook" && !(sc.picks && sc.picks.length)) {
      return this.runConsult("playbook", "最近店里客人少，推荐一个花钱少、好上手的门店小活动", "");
    }
    if (sc.action === "consult") {
      this.setData({ consultMode: sc.mode || "sales_coach", consultPicks: sc.picks || [], pickGroups: sc.pickGroups || [], pickGroupName: "", error: "",
        showMorePicks:false, foldPicks:["sales","playbook"].includes(sc.id) && (sc.picks || []).filter(p=>!p.group).length>6 });
      return;
    }
    this.setData({ consultMode: "", error: "" });
  },
  tapConsultPick(e) {
    const pick = e.currentTarget.dataset.item;
    if (pick.prompt) return this.tapScenario(e);
    if (pick.target) return this.tapScenario({currentTarget:{dataset:{item:this.data.scenarios.find(s=>s.id===pick.target)}}});
    if (pick.draft) {
      if (this.data.text.trim() || this.data.shotClips?.length || this.data.cinematicVideo) return wx.showToast({title:"请先处理已有草稿", icon:"none"});
      this.setData({text:pick.query, consultMode:"", error:""});
      return wx.showToast({title:"已填示例，请编辑后发送" + (this.data.consultQuota?.unlimited ? "" : " · 1 次咨询"), icon:"none"});
    }
    return this.runConsult(pick.mode || this.data.consultMode, pick.query, pick.assetId || "");
  },
  updateBusinessTodos(e) {
    if (this.workspace === e.detail.workspace) this.setData({businessTodos:e.detail});
  },
  businessInput(e) {
    this.setData({["businessInputs.s"+e.currentTarget.dataset.seq]:e.detail.value});
  },
  businessRefine(e) {
    const {seq,mode,prefix} = e.currentTarget.dataset;
    const text = (this.data.businessInputs["s"+seq] || "").trim();
    if (text) return this.runConsult(mode, prefix+"，"+text);
  },
  tapNextPick(e) {
    const pick = e.currentTarget.dataset.item;
    if (!pick || !pick.query) return;
    return this.runConsult(pick.mode || "playbook", pick.query, pick.assetId || "");
  },
  exitConsultMode() {
    this.setData({ consultMode: "" });
  },
  toggleReplyTools(e) {
    const { seq, tool } = e.currentTarget.dataset;
    const key = "s" + seq;
    const next = this.data.replyTools[key] === tool ? "" : tool;
    this.setData({ ["replyTools." + key]: next }, () => {
      if (!next || !this.visible || !wx.createSelectorQuery || !wx.pageScrollTo) return;
      const selector = "#reply-tools-" + seq;
      wx.createSelectorQuery().select(selector).boundingClientRect((rect) => {
        const win = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync();
        if (rect && rect.bottom > win.windowHeight - 96) wx.pageScrollTo({ selector, duration: 160 });
      }).exec();
    });
  },
  deskState(e) {
    this.setData({ deskEditing: e.detail.open });
  },
  toggleCustomerFollow() {
    this.setData({ customerFollowOpen:!this.data.customerFollowOpen });
  },
  inputCustomerFollow(e) {
    const text = e.detail.value;
    const last = this.data.turns[this.data.turns.length - 1];
    const free = !!last?.card?.nextReplies?.some(option => option.label === text.trim());
    this.setData({ customerFollowText:text, customerFollowFree:free });
  },
  sendCustomerFollow(e) {
    const query = this.data.customerFollowText.trim();
    const last = this.data.turns[this.data.turns.length - 1];
    if (!query || !last || last.seq !== Number(e.currentTarget.dataset.seq)) return;
    return this.runConsult("sales_coach", query, "", { replyTo:last.seq });
  },
  selectSuggestion(e) {
    const { seq, index, group } = e.currentTarget.dataset;
    const field = group === "convert" ? "convertSelection" : "replySelection";
    this.setData({ [field + ".s" + seq]: Number(index) });
  },
  togglePost(e) {
    const seq = e.currentTarget.dataset.seq;
    this.setData({ ["openPosts." + seq]: !this.data.openPosts[seq] });
  },
  togglePhotoPairing(e) {
    const seq = e.currentTarget.dataset.seq;
    this.setData({ ["openPairings." + seq]: !this.data.openPairings[seq] });
  },
  toggleCardDetails(e) {
    const seq = String(e.currentTarget.dataset.seq);
    const next = { ...this.data.expandedSeqs };
    next[seq] = !next[seq];
    this.setData({ expandedSeqs: next });
  },
  tweakConsult(e) {
    const { card, prompt, tweakKind } = e.currentTarget.dataset;
    if (!card || !prompt) return;
    return this.runConsult(
      card.mode === "screenshot_reply" ? "sales_coach" : card.mode || "knowledge",
      `关于「${card.headline || card.title}」：${prompt}`,
      "",
      {
        previousText: card.sayDirectly || card.socialPost || "",
        tweakKind: tweakKind || "",
      },
    );
  },
  runConsult(mode, query, assetId = "", { preserveDraft = true, replyTo, previousText = "", tweakKind = "", recommendation } = {}) {
    return this.act(async (valid) => {
      const useRecommendation = recommendation?.homeKey && !this.data.chat?.project && !this.data.turns.length;
      const payload = {
        ...(useRecommendation ? {
          homeKey: recommendation.homeKey, homeOffset: recommendation.homeOffset,
          reviewConversation: recommendation.reviewConversation,
        } : {}),
        mode,
        query,
        ...(replyTo ? { replyTo } : {}),
        assetId,
        previousText,
        tweakKind,
        conversation: useRecommendation ? null : this.data.chat?.id || null,
      };
      const storage = "trupic.agent.consult." + this.workspace;
      const signature = JSON.stringify(payload);
      let last = wx.getStorageSync(storage);
      if (last?.signature !== signature) {
        last = { signature, key: key() };
        wx.setStorageSync(storage, last);
      }
      const res = await api.request("agent/consult", "POST", { ...payload, requestKey: last.key });
      wx.setStorageSync(storage, null);
      if (!valid()) return;
      this.display(res.conversation, payload.homeKey && recommendation.reviewSeq);
      this.setData({
        ...(!preserveDraft ? { text: "" } : {}),
        consultQuota: res.consultQuota || this.data.consultQuota,
      });
      return res.conversation;
    });
  },
  runScreenshotReply(assetId, note = "") {
    return this.act(async (valid) => {
      const res = await api.request("agent/consult/screenshot", "POST", {
        asset: assetId,
        reviewedScreenshot: true, analysisOnly: true,
        note,
        conversation: this.data.chat?.id || null,
        requestKey: key(),
      });
      if (!valid()) return;
      this.display(res.conversation);
      this.setData({ consultQuota: res.consultQuota || this.data.consultQuota });
    });
  },
  uploadScreenshotReply(e) {
    const { photoKind, seq } = e?.currentTarget?.dataset || {};
    const note = photoKind ? (this.data.businessInputs["s" + seq] || "").trim() : "";
    this.switchAudioOff();
    wx.chooseMedia({
      count: 1,
      mediaType: ["image"],
      sourceType: ["album", "camera"],
      sizeType: ["compressed"],
      success: (r) =>
        this.act(async (valid) => {
          const path = r.tempFiles?.[0]?.tempFilePath;
          if (!path) return;
          const reviewed = photoKind ? path : await reviewShot(path);
          if (!reviewed || !valid()) return;
          const uploaded = await api.upload(reviewed);
          if (!valid()) return;
          const res = await api.request("agent/consult/screenshot", "POST", {
            asset: uploaded.id,
            reviewedScreenshot: !photoKind, analysisOnly: !photoKind,
            photoKind: photoKind || "",
            note,
            conversation: this.data.chat?.id || null,
            requestKey: key(),
          });
          if (!valid()) return;
          this.display(res.conversation);
          this.setData({ consultQuota: res.consultQuota || this.data.consultQuota });
        }),
    });
  },
  _scrollToBottom() {
    if (wx.pageScrollTo) {
      wx.pageScrollTo({ scrollTop: 999999, duration: 240 });
    }
  },
  convertConsult(e) {
    const { card, kind } = e.currentTarget.dataset;
    return this.requestConversion(card, kind);
  },
  restyleKnowledgeCard(e) {
    const { card, theme, format } = e.currentTarget.dataset;
    if (card) return this.requestConversion(card, format || "story_single", theme);
  },
  requestConversion(card, targetKind, theme) {
    return this.act(async (valid) => {
      const payload = { card, targetKind, theme, conversation: this.data.chat?.id || null };
      const signature = JSON.stringify(payload);
      if (this.pendingConversion?.signature !== signature)
        this.pendingConversion = { signature, requestKey: key() };
      if (targetKind.startsWith("story_")) {
        this.setData({ generatingTip: "正在核对科普图规格和积分…" });
        this._scrollToBottom();
      }
      try {
        const res = await api.request("agent/consult/convert", "POST", {
          ...payload, requestKey: this.pendingConversion.requestKey,
        });
        if (!valid()) return;
        this.pendingConversion = null;
        this.display(res.conversation);
        if (res.consultQuota) this.setData({ consultQuota: res.consultQuota });
        setTimeout(() => this._scrollToBottom(), 180);
      } finally {
        if (valid()) this.setData({ generatingTip: "" });
      }
    });
  },
  decideKnowledgeImage(e) {
    const { quote, action } = e.currentTarget.dataset;
    if (!quote || !["approve", "cancel", "retry"].includes(action)) return;
    return this.act(async (valid) => {
      if (action === "approve") this.setData({ generatingTip: "正在制作科普图…" });
      try {
        const res = await api.request(`agent/knowledge-images/${quote.id}/${action}`, "POST", {
          quoteId: quote.quoteId, confirmedCost: quote.cost, requestKey: quote.requestKey,
        });
        if (!valid()) return;
        this.display(res.conversation);
        if (res.quote?.status === "quoted") this.setData({ knowledgeVisualCost: res.quote.cost });
      } finally {
        if (valid()) this.setData({ generatingTip: "" });
      }
    });
  },
  shareDrawing(e) {
    const { url, name, seq } = e.currentTarget.dataset;
    return this.act(valid => uptake.share({ seq }, url, name, valid));
  },
  saveKnowledgeCard(e) {
    const { url, post, seq } = e.currentTarget.dataset;
    return this.savePair({ seq }, url, () => post);
  },
  savePair(target, url, loadPost) {
    return this.act(async valid => {
      const post = await loadPost();
      if (!valid()) return;
      const copied = post && await uptake.copy(post, target, true);
      if (!valid()) return;
      const message = url && await uptake.save(target, () => api.download(url), false, valid);
      const status = [message, post && (copied ? "已复制配文" : "配文未复制")].filter(Boolean);
      if (valid() && status.length) wx.showToast({ title: status.join("，"), icon: "none" });
    });
  },
  previewServerImage(e) {
    const url = e.currentTarget.dataset.url;
    if (!url) return;
    return this.act(async (valid) => {
      const local = await api.download(url);
      if (valid() && wx.previewImage) wx.previewImage({ urls: [local] });
    });
  },
  // --- V5.2 Playbook Rule Confirmation & Selective Materials ---
  openCampaignForm(e) {
    const { seq, card } = e.currentTarget.dataset;
    this.setData({
      campaignSeq: seq,
      campaignDraft: {
        discountCap: "",
        timeWindow: "",
        participationLimit: "每桌限 1 次",
        safetyConfirmed: !card?.requiresSafetyCheck,
      },
      campaignSelectedMap: {},
      campaignSelectedCount: 0,
    });
  },
  closeCampaignForm() {
    this.setData({ campaignSeq: null });
  },
  campaignInput(e) {
    const k = e.currentTarget.dataset.key;
    this.setData({ ["campaignDraft." + k]: e.detail.value });
  },
  toggleCampaignSafety() {
    this.setData({ "campaignDraft.safetyConfirmed": !this.data.campaignDraft.safetyConfirmed });
  },
  toggleCampaignMat(e) {
    const id = e.currentTarget.dataset.id;
    const next = { ...this.data.campaignSelectedMap };
    if (next[id]) delete next[id];
    else next[id] = true;
    this.setData({
      campaignSelectedMap: next,
      campaignSelectedCount: Object.keys(next).length,
    });
  },
  submitCampaignConfirm(e) {
    const card = e.currentTarget.dataset.card;
    const d = this.data.campaignDraft;
    const selectedMaterials = Object.keys(this.data.campaignSelectedMap || {});
    if (!d.discountCap.trim() || !d.timeWindow.trim()) {
      this.setData({ error: "请先填好优惠上限和适用时段。" });
      return;
    }
    if (card?.requiresSafetyCheck && !d.safetyConfirmed) {
      this.setData({ error: "请先勾选确认场地安全与活动规则合规。" });
      return;
    }
    if (!selectedMaterials.length) {
      this.setData({ error: "请至少勾选一项要做的物料或话术。" });
      return;
    }
    return this.act(async (valid) => {
      const cidKey = card.campaignId || key();
      const res = await api.request("agent/campaigns/" + cidKey + "/confirm", "POST", {
        title: card.title,
        requiresSafetyCheck: !!card.requiresSafetyCheck,
        rules: {
          discountCap: d.discountCap.trim(),
          timeWindow: d.timeWindow.trim(),
          participationLimit: d.participationLimit.trim() || "每桌限 1 次",
          safetyConfirmed: !!d.safetyConfirmed,
        },
        selectedMaterials,
        allMaterials: (card.selectableMaterials || []).map((m) => m.id),
        conversation: this.data.chat?.id || null,
      });
      if (!valid()) return;
      this.setData({ campaignSeq: null });
      if (res.conversation) this.display(res.conversation);
    });
  },
  // --- V5.3 Offline Material Builder + Preview + WeChat Share PDF to Print Shop ---
  openMaterialBuilder(specKind = "x_stand", quote = null) {
    return this.act(async (valid) => {
      const res = await api.request("agent/materials/specs");
      if (!valid()) return;
      if (res.workspace && res.workspace !== this.workspace) throw new Error("工作区已切换，请重新进入。");
      const specs = res.specs || [];
      const places = (this.data.scenarios.find(s => s.id === "material")?.placements || [])
        .filter(p => p.kinds.some(k => specs.some(s => s.kind === k)))
        .map(p => ({ ...p, title: p.label + " · " + p.desc }));
      if (!specs.length) throw new Error("暂无可用物料，请稍后再试。");
      if (quote && !specs.some(s => s.kind === specKind)) throw new Error("这款物料已下架，请重新选择。");
      this.materialEdits = {};
      this.setData({ materialSpecs: specs, materialPlaces: places, showMaterialBuilder: true,
        materialExtras: false, materialQrHint: "" });
      this.selectMaterial(specKind, quote?.params || quote?.preflight);
    });
  },
  editMaterialQuote(e) {
    const quote = e.currentTarget.dataset.quote;
    return this.openMaterialBuilder(quote.spec?.kind || quote.preflight?.kind, quote);
  },
  closeMaterialBuilder() {
    this.materialEdits = null;
    this.setData({ showMaterialBuilder: false, error: "" });
  },
  selectMaterial(kind, params) {
    const { materialPlaces, materialSpecs } = this.data;
    const spec = materialSpecs.find(s => s.kind === kind) || materialSpecs[0];
    const index = materialPlaces.findIndex(p => p.kinds.includes(spec.kind));
    const place = materialPlaces[index];
    const cm = mm => mm >= 1000 ? mm / 1000 + "米" : mm / 10 + "厘米";
    const shortName = s => s.shortName || s.name.replace(/\s*(?:[（(][^()（）]*)?\d+\s*[×x]\s*\d+\s*mm[)）]?$/i, "") || s.name;
    const floor = spec.kind === "floor_sticker";
    const options = spec.drafts?.length ? spec.drafts.slice() : floor ? [
      { title: "立定跳远挑战", subtitle: "从起跳线开始测量", details: "请等落地区域空出后再起跳" },
      { title: "看看你能跳多远", subtitle: "站在起跳线后，双脚起跳", details: "请先热身，听从现场工作人员指引" },
    ] : [
      { title: shortName(spec), subtitle: "欢迎到店咨询", details: "具体项目和价格请向店员确认" },
      { title: "有问题，随时问", subtitle: "欢迎光临", details: "告诉我们你的需要，帮你一起选" },
    ];
    if (params) options.unshift({ title: params.title, subtitle: params.subtitle || "", details: params.details || "" });
    const entry = this.materialEdits[spec.kind] || {
      versions: options, current: 0, editing: !!params, qrHint: "",
      form: { specKind: spec.kind, widthMm: spec.widthMm, heightMm: spec.heightMm,
        style: "editorial", qrUrl: "", qrAsset: "",
        // Older servers included discount claims in the default distance marks.
        ...(floor && !spec.drafts?.length ? { tiers: [1.5, 1.8, 2].map(meters => ({ meters, label: meters + "m" })) } : {}),
        ...params, ...options[0] },
    };
    this.materialEdits[spec.kind] = entry;
    const { form } = entry;
    this.setData({
      materialIndex: index, canSuggestHeadline: !!spec.canSuggest,
      materialChoices: (place ? place.kinds.map(k => materialSpecs.find(s => s.kind === k)).filter(Boolean) : materialSpecs)
        .map(s => ({ kind: s.kind, label: shortName(s) })),
      materialCost: spec.creditCost,
      materialSizeOpen: false, materialExtras: false, materialQrHint: entry.qrHint,
      materialSize: "宽 " + cm(form.widthMm) + " × 高 " + cm(form.heightMm),
      materialForm: { ...form }, materialNote: spec.draftNote || "",
      materialVersion: entry.current, materialCount: entry.versions.length,
      materialEditing: entry.editing, error: "",
    });
  },
  saveMaterialDraft() {
    const form = this.data.materialForm;
    const entry = this.materialEdits[form.specKind];
    entry.versions[entry.current] = { title: form.title, subtitle: form.subtitle, details: form.details, style: form.style };
    entry.form = { ...form };
    entry.qrHint = this.data.materialQrHint;
    return entry;
  },
  suggestMaterialHeadline() {
    return this.act(async valid => {
      const entry = this.saveMaterialDraft();
      const {specKind, title, subtitle, details, style} = entry.form;
      const next = await api.request("agent/materials/suggest", "POST", {specKind, title, subtitle, details});
      const form = this.data.materialForm;
      if (!valid() || !this.data.showMaterialBuilder || form.specKind !== specKind ||
          form.title !== title || form.subtitle !== subtitle || form.details !== details || form.style !== style) return;
      entry.current = entry.versions.length;
      entry.versions.push({title: next.title, subtitle, details, style: next.style});
      this.setData({materialForm: {...form, title: next.title, style: next.style},
        materialVersion: entry.current, materialCount: entry.versions.length, error: ""});
    });
  },
  nextMaterialDraft() {
    const entry = this.saveMaterialDraft();
    entry.current = (entry.current + 1) % entry.versions.length;
    this.setData({
      materialVersion: entry.current,
      materialForm: { ...entry.form, ...entry.versions[entry.current] },
      error: "",
    });
  },
  pickMaterialPlace(e) {
    const place = this.data.materialPlaces[Number(e.detail.value)];
    if (place) this.pickMaterialKind(place.specKind);
  },
  pickMaterialSpec(e) {
    this.pickMaterialKind(e.currentTarget.dataset.kind);
  },
  pickMaterialKind(kind) {
    if (this.data.busy || kind === this.data.materialForm.specKind) return;
    this.saveMaterialDraft();
    this.selectMaterial(kind);
  },
  toggleMaterialExtras() {
    this.setData({ materialExtras: !this.data.materialExtras });
  },
  toggleMaterialSize() {
    this.setData({ materialSizeOpen: !this.data.materialSizeOpen });
  },
  pickMaterialStyle(e) {
    this.setData({ "materialForm.style": e.currentTarget.dataset.style || "editorial" });
  },
  materialInput(e) {
    const k = e.currentTarget.dataset.key;
    this.setData({ ["materialForm." + k]: e.detail.value });
    if (k === "widthMm" || k === "heightMm") {
      const { widthMm, heightMm } = this.data.materialForm;
      this.setData({ materialSize: "宽 " + (widthMm || "—") + " × 高 " + (heightMm || "—") + " 毫米" });
    }
  },
  chooseMaterialPhoto() {
    wx.chooseMedia({
      count: 1, mediaType: ["image"], sizeType: ["original"],
      success: r => this.act(async valid => {
        const path = r.tempFiles[0].tempFilePath;
        const asset = await api.upload(path);
        if (valid()) this.setData({
          "materialForm.asset": asset.id, "materialForm.assetMode": "original",
          "materialForm.originalPath": path, "materialForm.canCutout": asset.file === "subject.png",
          "materialForm.cutoutPath": "",
        });
      }),
    });
  },
  clearMaterialPhoto() { this.setData({ "materialForm.asset": "", "materialForm.assetMode": "original" }); },
  toggleMaterialPhoto() {
    const f = this.data.materialForm;
    if (!f.asset) return;
    if (f.assetMode === "cutout") return this.setData({ "materialForm.assetMode": "original" });
    return this.act(async valid => {
      const path = await api.download("/api/assets/" + f.asset + "/image");
      if (valid() && this.data.materialForm.asset === f.asset)
        this.setData({ "materialForm.assetMode": "cutout", "materialForm.cutoutPath": path });
    });
  },
  uploadMaterialQr() {
    wx.chooseMedia({
      count: 1,
      mediaType: ["image"],
      sourceType: ["album", "camera"],
      sizeType: ["compressed"],
      success: (r) =>
        this.act(async (valid) => {
          const path = r.tempFiles?.[0]?.tempFilePath;
          if (!path) return;
          const uploaded = await api.upload(path);
          const dec = await api.request("agent/materials/decode-qr", "POST", { asset: uploaded.id });
          if (!valid()) return;
          this.setData({
            "materialForm.qrUrl": dec.decoded ? dec.url || "" : "",
            "materialForm.qrAsset": uploaded.id,
            materialQrHint: dec.message || "已添加二维码",
          });
        }),
    });
  },
  submitMaterialQuote() {
    const f = this.data.materialForm;
    if (!f.title.trim()) return this.setData({ error: "请保留主标题，或换一版。" });
    return this.act(async (valid) => {
      const res = await api.request("agent/materials/quote", "POST", {
        specKind: f.specKind,
        widthMm: Number(f.widthMm),
        heightMm: Number(f.heightMm),
        style: f.style,
        asset: f.specKind === "floor_sticker" ? "" : f.asset || "",
        assetMode: f.assetMode || "original",
        bleedMm: f.bleedMm, tiers: f.tiers,
        title: f.title.trim(),
        subtitle: (f.subtitle || "").trim(),
        details: (f.details || "").trim(),
        qrUrl: f.specKind === "floor_sticker" ? "" : (f.qrUrl || "").trim(),
        qrAsset: f.specKind === "floor_sticker" ? "" : f.qrAsset || "",
        openChat: true,
        conversation: this.data.chat?.id || null,
      });
      if (!valid()) return;
      this.closeMaterialBuilder();
      if (res.conversation) this.display(res.conversation);
    });
  },
  restyleMaterialQuote(e) {
    const { quote, style, removePhoto } = e.currentTarget.dataset;
    const p = quote?.params || quote?.preflight || {};
    return this.act(async (valid) => {
      const res = await api.request("agent/materials/quote", "POST", {
        specKind: quote.spec?.kind || p.kind || "x_stand",
        widthMm: p.widthMm,
        heightMm: p.heightMm,
        style,
        bleedMm: p.bleedMm, tiers: p.tiers,
        title: p.title,
        subtitle: p.subtitle || "",
        details: p.details || "",
        qrUrl: p.qrUrl || "",
        qrAsset: p.qrAsset || "",
        asset: removePhoto ? "" : p.asset || "",
        assetMode: p.assetMode || "original",
        openChat: true,
        conversation: this.data.chat?.id || null,
      });
      if (!valid()) return;
      if (res.conversation) this.display(res.conversation);
    });
  },
  produceMaterial(e) {
    const quote = e.currentTarget.dataset.quote;
    if (!quote) return;
    return this.act(async (valid) => {
      const res = await api.request("agent/materials/produce", "POST", {
        quote: quote.quote,
        confirmedCost: quote.cost,
        requestKey: "mat-" + (quote.quoteId || key()),
        conversation: this.data.chat?.id || null,
      });
      if (!valid()) return;
      if (res.conversation) this.display(res.conversation);
      if (wx.showToast) wx.showToast({ title: "PDF 已就绪，可直发广告店", icon: "none" });
    });
  },
  toggleMaterialGuide(e) {
    const id = e.currentTarget.dataset.id;
    const next = { ...this.data.materialGuides };
    next[id] = !next[id];
    this.setData({ materialGuides: next });
    if (this.data.chat) this.loadPreviews(this.data.chat);
  },
  shareMaterialPdf(e) {
    const mat = e.currentTarget.dataset.material;
    if (!mat) return;
    const r = mat.report || {};
    const printNote = `老板帮我印一下这个：${r.specName || mat.title}，成品尺寸 ${r.widthMm}×${r.heightMm}mm（含出血 ${r.bleedMm}mm），文字已转曲，${r.printShopNotes || "按实际材质转 CMYK 喷绘"}。`;
    return this.act(async valid => {
      const target = { seq: e.currentTarget.dataset.seq };
      const copied = await uptake.copy(printNote, target, true);
      if (!valid()) return;
      const name = `${mat.specKind || "material"}_${r.widthMm || 600}x${r.heightMm || 1600}mm.pdf`;
      wx.showToast({ title: copied ? "已复制印刷说明" : "未能复制印刷说明", icon: "none" });
      await uptake.share(target, mat.pdfUrl, name, valid, true);
    });
  },
  generatePlan(days = 7) {
    return this.act(async (valid) => {
      const res = await api.request("agent/content-plans", "POST", {
        days,
        async: days >= 30,
        openChat: true,
        conversation: this.data.chat?.id || null,
      });
      if (!valid()) return;
      if (res.conversation) {
        this.display(res.conversation);
        this.watchEnrichingPlans(res.conversation);
      }
      if (res.consultQuota) this.setData({ consultQuota: res.consultQuota });
    });
  },
  watchEnrichingPlans(chat) {
    clearTimeout(this._planPollTimer);
    if (!this.visible || !chat?.messages) return;
    const enriching = chat.messages.filter((m) => m.kind === "content_plan" && m.plan?.enriching);
    if (!enriching.length) return;
    const chatId = chat.id;
    const workspace = this.workspace;
    this._planPollTimer = setTimeout(async () => {
      if (!this.visible || this.workspace !== workspace || this.data.chat?.id !== chatId) return;
      try {
        const updates = await Promise.all(
          enriching.map((m) => api.request("agent/content-plans/" + m.planId).catch(() => null)),
        );
        if (!this.visible || this.workspace !== workspace || this.data.chat?.id !== chatId) return;
        const byId = new Map(updates.filter((u) => u?.plan).map((u) => [u.plan.id, u.plan]));
        if (byId.size) {
          const next = {
            ...this.data.chat,
            messages: this.data.chat.messages.map((m) =>
              m.planId && byId.has(m.planId) ? { ...m, plan: byId.get(m.planId) } : m,
            ),
          };
          this.display(next);
          this.watchEnrichingPlans(next);
        }
      } catch (_) {}
    }, 3000);
  },
  copyPlanItem(e) {
    const { text, seq } = e.currentTarget.dataset;
    if (!text) return;
    return uptake.copy(text, { seq: Number(seq) || undefined });
  },
  startEditPlanItem(e) {
    const { planId, index, text } = e.currentTarget.dataset;
    this.setData({ planEditKey: planId + ":" + index, planEditText: text || "" });
  },
  inputPlanEdit(e) {
    this.setData({ planEditText: e.detail.value });
  },
  cancelEditPlanItem() {
    this.setData({ planEditKey: "", planEditText: "" });
  },
  saveEditPlanItem(e) {
    const { planId, index } = e.currentTarget.dataset;
    const text = (this.data.planEditText || "").trim();
    if (!text) return;
    return this.act(async (valid) => {
      const res = await api.request(
        "agent/content-plans/" + planId + "/items/" + index + "/action",
        "POST",
        { action: "edit", text },
      );
      if (!valid()) return;
      this.setData({ planEditKey: "", planEditText: "" });
      if (res.plan && this.data.chat) {
        this.display({
          ...this.data.chat,
          messages: this.data.chat.messages.map((m) => (m.planId === planId ? { ...m, plan: res.plan } : m)),
        });
      }
      wx.showToast({ title: "已保存修改", icon: "none" });
    });
  },
  togglePlanPublish(e) {
    const { planId, index, published } = e.currentTarget.dataset;
    return this.act(async (valid) => {
      const res = await api.request(
        "agent/content-plans/" + planId + "/items/" + index + "/action",
        "POST",
        { action: "publish", published: !!published },
      );
      if (!valid()) return;
      if (res.plan && this.data.chat) {
        this.display({
          ...this.data.chat,
          messages: this.data.chat.messages.map((m) => (m.planId === planId ? { ...m, plan: res.plan } : m)),
        });
      }
    });
  },
  togglePlanDay(e) {
    const { seq, index } = e.currentTarget.dataset;
    const key = "s" + seq;
    const current = this.data.planDays[key] ?? 0;
    const next = current === index ? -1 : index;
    this.setData({ ["planDays." + key]: next }, () => {
      if (next >= 0 && this.visible && wx.pageScrollTo)
        wx.pageScrollTo({ selector: "#day-" + seq + "-" + index, duration: 160 });
    });
  },
  planAction(e) {
    const { planId, index, action, kind, itemKey, outcome } = e.currentTarget.dataset;
    return this.act(async (valid) => {
      const res = await api.request(
        "agent/content-plans/" + planId + "/items/" + index + "/action",
        "POST",
        action === "feedback" ? { action, itemKey, outcome } :
          { action, targetKind: kind || "poster", conversation: this.data.chat?.id || null },
      );
      if (!valid()) return;
      if (res.conversation) {
        this.display(res.conversation);
      } else if (this.data.chat?.id) {
        const refreshed = await api.request("agent/conversations/" + this.data.chat.id);
        if (valid()) this.display(refreshed);
      }
    });
  },
  input(e) {
    this.setData({ text: e.detail.value });
  },
  async create(valid) {
    const c = await api.request("agent/conversations", "POST", {});
    if (valid()) this.display(c);
    return c;
  },
  fresh() {
    this.switchAudioOff();
    return this.act(async (valid) => {
      await this.create(valid);
      if (valid()) this.setData({ focusedTask: "", showHistory: false });
    });
  },
  history() {
    this.switchAudioOff();
    return this.act(async (valid) => {
      const home = await api.request("agent");
      if (!valid()) return;
      const convs = home.conversations || [];
      this.setData({
        history: convs,
        historyQuery: "",
        historyGroups: groupHistory(convs, "", this.data.historyOnlyWork),
        historyWorkCount: convs.filter((c) => c.hasWork).length,
        showHistory: !this.data.showHistory,
      });
    });
  },
  historySearchInput(e) {
    const q = (e.detail.value || "").trim();
    this.setData({
      historyQuery: e.detail.value || "",
      historyGroups: groupHistory(this.data.history, q, this.data.historyOnlyWork),
    });
    if (this._histTimer) clearTimeout(this._histTimer);
    if (!q) return;
    const seq = (this._histSeq = (this._histSeq || 0) + 1);
    this._histTimer = setTimeout(async () => {
      try {
        const res = await api.request("agent?q=" + encodeURIComponent(q));
        if (!this.visible || this._histSeq !== seq) return;
        this.setData({
          historyGroups: groupHistory(res.conversations || [], "", this.data.historyOnlyWork),
        });
      } catch {}
    }, 240);
  },
  historySearchClear() {
    if (this._histTimer) clearTimeout(this._histTimer);
    this.setData({
      historyQuery: "",
      historyGroups: groupHistory(this.data.history, "", this.data.historyOnlyWork),
    });
  },
  closeHistory() {
    this.setData({ showHistory: false });
  },
  goHomeToday() {
    this.switchAudioOff();
    this.setData({ showHistory: false });
    wx.switchTab && wx.switchTab({ url: "/pages/home/home" });
  },
  goInspiration() {
    this.switchAudioOff();
    this.setData({ showHistory: false });
    wx.navigateTo({ url: "/pages/inspiration/inspiration" });
  },
  goMemory() {
    this.switchAudioOff();
    this.setData({ showHistory: false });
    wx.navigateTo({ url: "/pages/memory/memory" });
  },
  goAssets() {
    this.switchAudioOff();
    this.setData({ showHistory: false });
    wx.navigateTo({ url: "/pages/assets/assets" });
  },
  toggleCameraMenu() {
    this.setData({ cameraMenuOpen: !this.data.cameraMenuOpen, plusMenuOpen: false });
  },
  togglePlusMenu() {
    this.setData({ plusMenuOpen: !this.data.plusMenuOpen, cameraMenuOpen: false });
  },
  pickPhotoFromMenu() {
    this.setData({ cameraMenuOpen: false });
    return this.addPhoto();
  },
  pickAssetFromLibrary() {
    this.setData({ cameraMenuOpen: false });
    wx.navigateTo({ url: "/pages/assets/assets?pick=1&target=agent" });
  },
  pickScreenshotFromMenu() {
    this.setData({ cameraMenuOpen: false });
    return this.uploadScreenshotReply();
  },
  toggleRefPicker() {
    this.setData({ plusMenuOpen: false, showRefPicker: !this.data.showRefPicker });
  },
  openMaterialFromMenu() {
    this.setData({ plusMenuOpen: false });
    return this.openMaterialBuilder("x_stand");
  },
  toggleHistoryWorkFilter(e) {
    const onlyWork = e.currentTarget.dataset.only === "1";
    this.setData({
      historyOnlyWork: onlyWork,
      historyGroups: groupHistory(this.data.history, this.data.historyQuery, onlyWork),
    });
  },
  tapQaAction(e) {
    const act = e.currentTarget.dataset.action;
    if (!act) return;
    if (act.type === "open_credits") {
      wx.navigateTo({ url: "/pages/shop/shop" });
      return;
    }
    if (act.type === "open_account" || act.type === "open_works") {
      wx.switchTab({ url: "/pages/mine/mine" });
      return;
    }
    if (act.type === "open_work" && act.workId) {
      wx.navigateTo({ url: "/pages/result/result?id=" + encodeURIComponent(act.workId) });
      return;
    }
    if (act.type === "revise_work" && act.workRef) {
      this.sendText(act.prompt || "照这个再做", { action: "new", workRef: act.workRef });
      return;
    }
    if ((act.type === "create_from_prompt" || act.type === "send_prompt") && act.prompt) {
      this.sendText(act.prompt);
    }
  },
  open(e) {
    this.switchAudioOff();
    return this.act(async (valid) => {
      const chat = await api.request("agent/conversations/" + e.currentTarget.dataset.id + "/visit", "POST", {});
      if (!valid()) return;
      this.display(chat);
      this.setData({ showHistory: false, focusedTask: "" });
    });
  },
  openShotClips() { this.setData({ cameraMenuOpen: false, showShotClips: true }); },
  toggleCinematicVideo() { this.setData({ plusMenuOpen: false, cinematicVideo: !this.data.cinematicVideo }); },
  changeClips(e) { this.setData({ shotClips: e.detail.clips }); },
  clipBusy(e) { this.setData({ clipBusy: e.detail.busy }); },
  async sendText(text, extra = {}, { preserveDraft = true } = {}) {
    if (!text.trim() || this.data.styleBusy || this.data.clipBusy) return;
    if (this.data.consultMode && !extra.action) {
      return this.runConsult(this.data.consultMode, text.trim(), "", { preserveDraft });
    }
    return this.act(async (valid) => {
      const c = this.data.chat || (await this.create(valid));
      if (!valid()) return;
      const storage = "trupic.agent.message." + c.id;
      const payload = {
        text,
        options: {
          ...(!preserveDraft && this.data.asset ? { asset: this.data.asset.id, assetMode: this.data.asset.cutout ? "cutout" : "original", assetConfirmed: !!this.data.asset.cutout } : {}),
          ...(!preserveDraft && this.data.shotClips?.length ? { kind: "video", shotClips: this.data.shotClips.map(({id,shot,start}) => ({id,shot,start:Number(start || 0)})) } : {}),
          ...(!preserveDraft && this.data.cinematicVideo ? { kind: "video", videoMotion: "cinematic" } : {}),
          ...(!preserveDraft && this.data.styleReference ? { references: style.references(this.data.styleReference) } : {}),
          ...(this.data.blindBriefId && !preserveDraft && !extra.action ? { blindBriefId:this.data.blindBriefId } : {}),
        },
        ...extra,
      };
      if (!extra.action && c.tasks.length) {
        const current = c.tasks.find((t) => t.id === this.data.focusedTask) || c.tasks[c.tasks.length - 1];
        payload.task = current.id;
        payload.revision = current.revision;
      }
      const signature = JSON.stringify(payload);
      let last = wx.getStorageSync(storage);
      if (last?.signature !== signature) {
        last = { signature, key: key() };
        wx.setStorageSync(storage, last);
      }
      const reply = await api.request("agent/conversations/" + c.id + "/messages", "POST", {
          ...payload,
          requestKey: last.key,
        });
      if (!valid()) return;
      this.display(reply);
      wx.setStorageSync(storage, null);
      if (!preserveDraft) {
        this.ref = null;
        const home = this.homeSubmission;
        if (home?.workspace === this.workspace && home.text === text && home.asset?.id === this.data.asset?.id
            && home.styleReference?.id === this.data.styleReference?.id) home.onSent?.(this.workspace);
        this.homeSubmission = null;
      }
      const newest = reply.tasks.find((task) => !c.tasks.some((old) => old.id === task.id));
      this.setData({
        ...(!preserveDraft ? { text: "", asset: null, assetPhoto: "", styleReference: null, shotClips: [], showShotClips: false, cinematicVideo: false, blindBriefId: "" } : {}),
        focusedTask: newest?.id || (reply.id === c.id ? this.data.focusedTask : "") });
      return reply;
    });
  },
  send() {
    this.switchAudioOff();
    return this.sendText(
      this.data.text.trim() || (this.data.shotClips.length ? "用实拍素材制作商品短片" : this.data.cinematicVideo ? (this.data.asset ? "用这张商品图制作商业广告大片短片" : "制作一条商业广告大片短片") : this.data.asset ? "用这张商品图做一张海报" : ""),
      this.ref ? { action: "new", workRef: this.ref } : {},
      { preserveDraft: false },
    );
  },
  async loadSpokenChoices(cid, card, active) {
    await this.act(async (valid) => {
      await api.request("agent/tasks/" + card.id + "/options", "POST", { revision: card.revision });
      if (!active() || !valid()) return;
      const chat = await api.request("agent/conversations/" + cid);
      if (active() && valid()) this.display(chat);
    });
    if (active() && this.data.error) throw new Error(this.data.error);
  },
  topic(e) {
    this.switchAudioOff();
    const r = e.currentTarget.dataset.item;
    return this.sendText(r.brief, {
      action: "new",
      options: { topicId: r.topicId },
    });
  },
  switchTask(e) {
    this.switchAudioOff();
    const d = e.currentTarget.dataset;
    return this.sendText(d.item.text, {
      action: d.action,
      options: d.item.options,
    });
  },
  choose(e) {
    this.switchAudioOff();
    const d = e.currentTarget.dataset;
    return this.sendText("选第" + (d.index + 1) + "组", {
      action: "select",
      task: d.card.id,
      revision: d.card.revision,
      index: d.index,
    });
  },
  pickWork(e) {
    this.switchAudioOff();
    const { work, question } = e.currentTarget.dataset;
    if (question.needsInstruction) {
      this.ref = work;
      this.setData({ text: "照这个再做，" });
      return;
    }
    return this.sendText(question.instruction, {
      action: "new",
      workRef: work,
    });
  },
  retryItem(e) {
    const { job } = e.currentTarget.dataset;
    const chat = this.data.chat;
    if (!chat?.tasks.some(task => task.items?.some(item =>
      item.job === job && item.state === "failed" && Number.isInteger(item.cost)))) return;
    return this.act(async (valid) => {
      await api.request("jobs/" + job + "/retry", "POST", {});
      if (!valid()) return;
      const updated = await api.request("agent/conversations/" + chat.id);
      if (valid()) this.display(updated);
    });
  },
  stage(e) {
    const { card, action, style } = e.currentTarget.dataset;
    this.stopEnding();
    this.switchAudioOff();
    return this.act(async (valid) => {
      await api.request("agent/tasks/" + card.id + "/" + action, "POST", {
        revision: card.revision,
        ...(action === "ending-choice" || action === "voice-style" ? { style } : {}),
        quoteId: card.quoteId,
        confirmedCost: card.cost,
        approvalType: "production",
        requestKey: "approve-" + card.quoteId,
      });
      if (!valid()) return;
      const chat = await api.request("agent/conversations/" + this.data.chat.id);
      if (valid()) this.display(chat);
    });
  },
  stopEnding() {
    if (this.endingAudio) this.endingAudio.destroy();
    this.endingAudio = null;
  },
  playEnding(e) {
    this.switchAudioOff();
    this.stopEnding();
    return this.act(async (valid) => {
      const local = await api.download(e.currentTarget.dataset.url);
      if (!valid()) return;
      const player = wx.createInnerAudioContext();
      this.endingAudio = player;
      player.onEnded(() => { if (this.endingAudio === player) this.stopEnding(); });
      player.onError(() => {
        if (this.endingAudio === player) {
          this.stopEnding();
          this.setData({ error: "片尾未能播放，请再试一次。" });
        }
      });
      player.src = local;
      player.play();
    });
  },
  viewOfferPoster(e) {
    return this.act(async (valid) => {
      const local = await api.download(e.currentTarget.dataset.url);
      if (valid()) wx.previewImage({ urls: [local] });
    });
  },
  showOfferCheck(e) {
    const record = e.currentTarget.dataset.proof;
    wx.showModal({ title: "交付核对记录", showCancel: false, content: [
      "活动海报　" + record.poster, "成片听写　" + record.spoken,
      "画面字幕　" + record.burned, "字幕文件　" + record.subtitles, "发布配文　" + record.post,
    ].join("\n") });
  },
  copyPost(e) {
    return this.act(async (valid) => {
      const local = await api.download(e.currentTarget.dataset.url);
      const text = wx.getFileSystemManager().readFileSync(local, "utf8");
      if (valid()) await uptake.copy(text, uptake.work(e.currentTarget.dataset));
    });
  },
  requote(e) {
    this.switchAudioOff();
    const t = e.currentTarget.dataset.card;
    return this.sendText("刷新报价", {
      action: "refresh",
      task: t.id,
      revision: t.revision,
    });
  },
  addPhoto() {
    this.switchAudioOff();
    wx.chooseMedia({
      sizeType: ["original"],
      count: 1,
      mediaType: ["image"],
      success: (r) =>
        this.act(async (valid) => {
          const assetPhoto = r.tempFiles[0].tempFilePath;
          const asset = await api.upload(assetPhoto);
          if (valid()) this.setData({ asset, assetPhoto, cutoutReview: null });
        }),
    });
  },
  reviewCutout() {
    const asset = this.data.asset;
    if (!asset || asset.file !== "subject.png") return;
    if (asset.cutout) return this.setData({ asset: { ...asset, cutout: false } });
    return this.act(async (valid) => {
      const path = await api.download(asset.url);
      if (valid() && this.data.asset?.id === asset.id)
        this.setData({ cutoutReview: { id: asset.id, path } });
    });
  },
  selectSource(e) {
    const { asset, cutoutReview } = this.data;
    if (!asset || asset.id !== cutoutReview?.id) return;
    const cutout = e.currentTarget.dataset.mode === "cutout";
    this.setData({ asset: { ...asset, cutout, cutoutPath: cutoutReview.path }, cutoutReview: null });
  },
  removePhoto() { this.setData({ asset: null, assetPhoto: "", cutoutReview: null }); },
  result(e) {
    wx.navigateTo({
      url: "/pages/result/result?id=" + e.currentTarget.dataset.id,
    });
  },
  exportProof(e) {
    const {seq, format} = e.currentTarget.dataset;
    const design = this.data.turns.find(m => m.seq === seq)?.card?.design;
    if (!design?.layout || !["svg", "json"].includes(format)) return;
    const content = format === "svg" ? design.svg : JSON.stringify(design.layout, null, 2);
    if (typeof wx.shareFileMessage !== "function") return uptake.copy(content);
    const fs = wx.getFileSystemManager();
    const filePath = wx.env.USER_DATA_PATH + "/proof-" + key() + "." + format;
    try {
      fs.writeFileSync(filePath, content, "utf8");
      wx.shareFileMessage({
        filePath, fileName: "文字排样." + format,
        fail: err => {
          if (!/cancel/i.test(err.errMsg || "")) wx.showToast({title:"文件导出失败，请重试", icon:"none"});
        },
        complete: () => fs.unlink({filePath}),
      });
    } catch {
      wx.showToast({title:"无法导出，请检查存储空间", icon:"none"});
    }
  },
  copy(e) {
    const data = e.currentTarget.dataset;
    const target = data.work ? uptake.work(data) : data.seq ? { seq: data.seq, part: data.part } : null;
    return uptake.copy(data.text, target);
  },
  saveAndCopyOffer(e) {
    const data = e.currentTarget.dataset;
    return this.savePair(uptake.work(data), data.poster, async () => {
      if (!data.post) return "";
      const local = await api.download(data.post);
      return wx.getFileSystemManager().readFileSync(local, "utf8");
    });
  },
  quickRevise(e) {
    const { work, version, text } = e.currentTarget.dataset;
    this.switchAudioOff();
    return this.sendText(text, {
      action: "new",
      workRef: { id: work, version: Number(version) || 1 },
    });
  },
  blindReview(e) {
    this.switchAudioOff();
    this.stopEnding();
    const { work, version } = e.currentTarget.dataset;
    const query = work ? "?work="+encodeURIComponent(work)+"&version="+Number(version || 1) : "";
    wx.navigateTo({url:"/pages/blind/blind"+query});
  },
  decideMemory(e) {
    const cand = this.data.candidate;
    if (!cand) return;
    const accept = e.currentTarget.dataset.accept === "1";
    return this.act(async (valid) => {
      await api.request(
        "agent/memory/" + cand.id + (accept ? "/confirm" : "/dismiss"),
        "POST",
        { version: cand.version },
      );
      if (!valid() || !this.data.chat) return;
      const chat = await api.request("agent/conversations/" + this.data.chat.id);
      if (valid()) this.display(chat);
    });
  },
});
