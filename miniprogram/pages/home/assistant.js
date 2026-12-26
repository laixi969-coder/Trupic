const { creationDock, stage } = require("../../lib/creation-dock");
const { reviewShot } = require("../../lib/review-shot");
const uptake = require("../../lib/content-use");
const api = require("../../lib/api");
const { createVoice } = require("../../lib/voice");
const style = require("../../lib/style-reference");

const emptyToday = { homeToday: null, todayPanel: "", todaySaving: false, todayError: false };
const beijingDay = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const emptyHistory = {
  homeDrawerOpen: false,
  homeConversations: [],
  homeHistoryGroups: [],
  homeHistoryQuery: "",
  homeHistoryOnlyWork: false,
  homeHistoryWorkCount: 0,
};
const emptyDraft = {
  homeText: "",
  homeDraftFocus: false,
  homeHasText: false,
  homePhoto: "",
  homeAsset: null,
  styleReference: null,
  styleBusy: false,
  homePhotoError: "",
  homeUploading: false,
  homeError: "",
};
const voiceLabels = {
  idle: "说需求",
  authorizing: "授权中",
  listening: "说完了",
  transcribing: "转写中",
};
const pendingLabels = {
  planning: ["正在规划", "查看任务"],
  queued: ["排队中", "查看进度"],
  running: ["正在制作", "查看进度"],
  reviewing: ["正在审核", "查看进度"],
  waiting_input: ["需要补充", "补充需求"],
  waiting_copy: ["待选文案", "去选文案"],
  waiting_script: ["待核对脚本", "查看脚本"],
  quoted: ["等待确认", "查看确认"],
};

function homeCards(recs, index = 0, edits = {}, previous) {
  const homeLeadRec = recs[index] || recs[0] || null;
  return {
    homeRecommendations: recs, homeLeadRec,
    homeRecText: edits[homeLeadRec?.homeKey] ?? homeLeadRec?.copyText ?? "",
    ...(homeLeadRec?.homeKey && previous?.homeKey === homeLeadRec.homeKey ? {} : { homePreviewOpen: false, homeMedia: null }),
    homeRestRecs: recs.filter(item => item !== homeLeadRec),
  };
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
    ? `${timeWord}，今天想为${shopName}做点什么？`
    : industry
      ? `${timeWord}，今天「${industry}」想发点什么？`
      : `${timeWord}，今天想做什么？`;
}

const roleLabels = {
  store_owner: "我是老板",
  staff_sales: "我是店员",
  solo_advisor: "我是独立创作者",
};

function industryList(presets, category = "", search = "") {
  const categories = ["常用行业", ...new Set(presets.map((p) => p.category).filter(Boolean))];
  const query = search.trim().toLowerCase();
  const results = presets.filter((p) => query
    ? [p.label, p.category, ...(p.aliases || [])].some((s) => s && s.toLowerCase().includes(query))
    : category ? p.category === category : p.featured || !p.category);
  return {
    homeIndustrySearch: search, homeSearchLabel: search.trim(), homeIndustryCategories: categories,
    homeIndustryCategory: category, homeCategoryIndex: Math.max(0, categories.indexOf(category)),
    homeIndustryResults: results, homeIndustryExact: results.some((p) => p.label.toLowerCase() === query),
  };
}

function groupHomeHistory(list = [], query = "", onlyWork = false) {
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
      workBadge: c.hasWork ? (c.workCount > 1 ? c.workCount + "份成品" : "含成品") : "",
    };
    if (diffDays <= 0) buckets.today.items.push(enriched);
    else if (diffDays === 1) buckets.yesterday.items.push(enriched);
    else if (diffDays <= 7) buckets.week.items.push(enriched);
    else buckets.older.items.push(enriched);
  });
  return [buckets.today, buckets.yesterday, buckets.week, buckets.older].filter((g) => g.items.length > 0);
}

module.exports = {
  data: {
    ...emptyDraft,
    ...emptyToday,
    ...emptyHistory,
    homeVerified: false,
    homePending: null,
    businessTodos: null,
    homeReminder:null, reminderSaving:false, reminderDesk:false,
    homePendingState: "loading",
    homeVoiceState: "idle",
    homeVoiceLabel: voiceLabels.idle,
    homeNavigating: false,
    homeGreeting: greetingText(),
    homeIndustry: "",
    homeRole: "store_owner",
    homeRoleLabel: roleLabels.store_owner,
    homeNeedsOnboarding: false,
    homeShowProfile: false,
    homeOnboardStep: 1,
    homeLargeText: false,
    homeDraftIndustry: "",
    homeDraftProduct: "",
    homeDraftRole: "",
    homeDraftRoleLabel: "",
    homeRecognizingPhoto: false,
    homePhotoRecHint: "",
    homeIndustryPresets: [],
    ...industryList([]),
    homeBusinessRoles: [],
    homeGuide: null,
    storyText: "", storyEnabled: false, shopQuestion:"", shopHabit: null, shopHabits:[], habitIndex:0, habitEdit: null, habitSaving:false,
    ...homeCards([]),
    homeWeekStrip: [],
    homeUpcomingNode: null,
    homeScenarios: [], homeDock: [],
    homeActiveScenario: "",
    homeActivePicks: [],
    homeActiveMode: "",
    homeConsultQuota: null,
    homeRefreshOffset: 0,
    homeSavingProfile: false,
    homeMaterialPlaces: [],
    homeCameraMenu: false,
    homePlusMenu: false,
    homeShowRefPicker: false,
  },
  methods: {
    ...style.methods,
    updateBusinessTodos(e) {
      if (!this.homeIsReady() || !this.data.businessTodos || this.workspace !== e.detail.workspace) return;
      const before = this.data.businessTodos, { modified, ...board } = e.detail;
      this.setData({ businessTodos: board });
      // Saving outside the first three rows can still change today's completed count.
      if (modified || before.dueCount !== board.dueCount || before.todayCount !== board.todayCount ||
          before.clock?.slice(0, 10) !== board.clock?.slice(0, 10) ||
          JSON.stringify(before.top) !== JSON.stringify(board.top)) this.syncToday();
    },
    homeIsReady() {
      return this.homeVisible && this.data.homeVerified && this.data.personalAgent &&
        !this.data.studio && !this.data.legacyMoment && !this.data.homeNavigating;
    },
    todayReady() {
      return this.homeIsReady() && this.workspace && this.workspace === this.data.businessTodos?.workspace &&
        this.data.homePendingState === "ready" && !this.data.homeShowProfile && !this.data.homeNeedsOnboarding;
    },
    toggleTodayPanel(e) {
      const panel = e.currentTarget.dataset.panel;
      this.setData({ todayPanel: this.data.todayPanel === panel ? "" : panel });
    },
    async syncToday(e) {
      if (!this.todayReady() || this.data.todaySaving) return;
      const { action = "open", key, kind, feedback } = e?.currentTarget.dataset || {};
      const workspace = this.workspace, day = beijingDay();
      const today = this.data.homeToday;
      const payload = { workspace, action };
      if (action !== "open") {
        if (!today || !key || (key !== today.focus.key && !(action === "feedback" && key === today.review?.key))) return;
        if (today.day !== day) {
          this.setData(emptyToday);
          return this.syncToday();
        }
        if (action === "complete" || action === "undo") {
          if (today.focus.done === (action === "complete")) return;
          if (today.focus.kind === "todo" && this.selectComponent?.("#today-desk")?.data.draft) {
            this.showReminderTodos();
            return wx.showToast({ title: "请先处理正在编辑的待办", icon: "none" });
          }
        }
        Object.assign(payload, { key, day, version: today.version });
        if (action === "choose") payload.kind = kind;
        if (action === "feedback") payload.feedback = feedback;
        this.setData({ todaySaving: true });
      }
      // A new visit, store or profile invalidates the pending response, even if the user switches back.
      const request = this.todayRequest = {};
      const current = () => this.todayRequest === request && this.todayReady() && workspace === this.workspace;
      if (action === "choose") this.recTouched = false;
      try {
        const { businessTodos, ...next } = await api.request("agent/today", "POST", payload);
        if (!current()) return;
        if (day !== beijingDay()) {
          this.setData(emptyToday);
          return this.syncToday();
        }
        if (next.workspace !== workspace || next.day !== day || !next.version || !next.focus?.key ||
            (businessTodos && businessTodos.workspace !== workspace)) throw new Error("今日事项已变化");
        const index = next.focus.recIndex;
        const recs = this.data.homeRecommendations;
        const select = !this.recTouched && Number.isInteger(index) && recs[index] &&
          (action === "choose" || next.focus.key !== today?.focus.key);
        this.setData({
          ...emptyToday, homeToday: next,
          ...(select ? homeCards(recs, index, this.homeEdits, this.data.homeLeadRec) : {}),
          ...(businessTodos ? { businessTodos } : {}),
          ...(action === "open" && today?.version === next.version ? { todayPanel: this.data.todayPanel } : {}),
        });
        if (businessTodos) this.selectComponent?.("#today-desk")?.acceptBoard(businessTodos);
        if (action === "feedback") wx.showToast({ title: feedback ? "已记下结果" : "已取消记录", icon: "none" });
      } catch (_) {
        if (!current()) return;
        this.setData({ ...emptyToday, todayError: action === "open" });
        if (action !== "open") {
          // A timed-out write may have succeeded. Re-read instead of repeating it.
          wx.showToast({ title: "正在核对最新进度", icon: "none" });
          const desk = today.focus.kind === "todo" && this.selectComponent?.("#today-desk");
          if (desk && !desk.data.draft) desk.load();
          return this.syncToday();
        }
      }
    },
    startToday(e) {
      const focus = this.data.homeToday?.focus;
      if (!this.todayReady() || !focus || focus.done || this.data.todaySaving || focus.key !== e.currentTarget.dataset.key) return;
      if (this.data.homeToday.day !== beijingDay()) return this.syncToday();
      if (focus.kind === "todo") {
        const desk = this.selectComponent("#today-desk");
        if (!desk || !focus.todoId) return;
        if (desk.data.saving) return wx.showToast({ title: "待办正在同步，请稍后重试", icon: "none" });
        if (desk.data.draft) {
          this.showReminderTodos();
          return wx.showToast({ title: "请先处理正在编辑的待办", icon: "none" });
        }
        return desk.openItem({ id: focus.todoId });
      }
      if (!focus.prompt || this.data.homeVoiceState !== "idle") return;
      if (this.data.homeText.trim() || this.data.homePhoto || this.data.homeAsset ||
          this.data.styleReference || this.data.homeUploading || this.data.styleBusy)
        return wx.showToast({ title: "请先处理已有草稿或素材", icon: "none" });
      this.setData({
        homeText: focus.prompt, homeHasText: true, homeDraftFocus: true, homeError: "",
        homeCameraMenu: false, homePlusMenu: false, homeActiveScenario: "", homeActivePicks: [],
      });
    },
    scheduleReminder() {
      clearTimeout(this.reminderClock);
      const workspace = this.workspace, visit = this.homeVisit;
      const active = () => this.homeIsReady() && this.workspace === workspace && this.homeVisit === visit;
      this.reminderClock = setTimeout(async () => {
        if (!active()) return;
        if (this.data.homeToday && this.data.homeToday.day !== beijingDay()) {
          this.setData(emptyToday);
          this.syncToday();
        }
        try {
          const serial = this.reminderSerial;
          const item = await api.request("agent/reminders");
          if (active() && serial === this.reminderSerial && !this.data.reminderSaving && item.workspace === workspace)
            this.setData({ homeReminder:item });
        } catch (_) { /* A temporary disconnect must not interrupt typing. */ }
        if (active()) this.scheduleReminder();
      }, this.data.homeReminder?.dailyReminder ? 30000 : 60000);
      this.reminderClock?.unref?.();
    },
    showReminderTodos() {
      const desk = this.selectComponent("#today-desk");
      if (!desk) return;
      if (!desk.data.open) desk.toggle();
      this.setData({ reminderDesk:false }, () => this.setData({ reminderDesk:true }));
    },
    async acknowledgeReminder() {
      const item = this.data.homeReminder;
      if (!item?.due || this.data.reminderSaving || item.workspace !== this.workspace) return;
      const serial = this.reminderSerial = (this.reminderSerial || 0) + 1;
      this.setData({ reminderSaving:true });
      try {
        const result = await api.request("agent/reminders/seen","POST",{ workspace:this.workspace, day:item.day });
        if (this.reminderSerial === serial && result.workspace === this.workspace) this.setData({ homeReminder:result });
      } catch (err) {
        if (this.reminderSerial === serial) api.message(err);
      } finally {
        if (this.reminderSerial === serial) this.setData({ reminderSaving:false });
      }
    },
    homeDeskState(e) {
      this.setData({ homeDeskEditing: e.detail.open });
    },
    resetHomeAccount() {
      clearTimeout(this.reminderClock);
      clearTimeout(this._homeSearchTimer);
      this.todayRequest = null;
      this.recTouched = false;
      this.homeProduct = "";
      this.reminderSerial = (this.reminderSerial || 0) + 1;
      this.homeEdits = {};
      this.endHomeVoice();
      this.homePhotoPicker = null;
      this.homePhotoVersion = (this.homePhotoVersion || 0) + 1;
      this.homeSummaryVersion = (this.homeSummaryVersion || 0) + 1;
      this.setData({ ...emptyDraft, ...emptyToday, ...emptyHistory, ...industryList([]), homeShowProfile: false, homeNeedsOnboarding: false,
        homeActiveScenario: "", homeActivePicks: [], homeActiveMode: "", homeMaterialPlaces: [],
        homeWeekStrip: [], homeUpcomingNode: null, homeConsultQuota: null, homeIndustryPresets: [], homeBusinessRoles: [],
        homeRole: "store_owner", homeRoleLabel: roleLabels.store_owner,
        homeCameraMenu: false, homePlusMenu: false, homeShowRefPicker: false,
        homeGreeting: greetingText(), storyText:"", shopHabit:null, shopHabits:[], habitIndex:0, habitEdit:null, habitSaving:false, storyEnabled:false, shopQuestion:"", homeOnboardStep: 1, homeDraftProduct: "", homePhotoRecHint: "",
        homeSavingProfile: false, homeRecognizingPhoto: false, homeDraftRole: "", homeDraftRoleLabel: "",
        homeIndustry: "", homeDraftIndustry: "", homeGuide: null, ...homeCards([]), homeScenarios: [], homeDock: [],
        homeRefreshOffset: 0, homeDeskEditing: false, homeReminder:null, reminderSaving:false, reminderDesk:false, homeShopName: "", businessTodos:null, homePending: null, homePendingState: "loading", legacyMoment: false });
    },
    startHomeVoiceController() {
      if (!this.homeIsReady() || this.homeVoice) return;
      const owner = this.workspace;
      const active = () => this.homeVoice === control && owner === this.workspace && this.homeIsReady();
      const control = createVoice({
        onState: (state) => {
          if (active()) this.setData({ homeVoiceState: state, homeVoiceLabel: voiceLabels[state] });
        },
        onText: (text) => {
          if (!active() || !String(text || "").trim()) return;
          const before = this.data.homeText.trimEnd();
          const addition = String(text).trim();
          const combined = before ? before + "\n" + addition : addition;
          this.setData({
            homeText: combined.slice(0, 1200),
            homeHasText: true,
            homeError: combined.length > 1200 ? "需求最长 1200 字，请核对后发送。" : "",
          });
        },
        onError: (err) => {
          if (active()) this.setData({ homeError: err?.message || String(err || "未能听清，请再试一次或直接打字。") });
        },
      });
      this.homeVoice = control;
    },
    endHomeVoice() {
      const voice = this.homeVoice;
      this.homeVoice = null;
      if (voice) voice.dispose();
      if (this.data.homeVoiceState !== "idle")
        this.setData({ homeVoiceState: "idle", homeVoiceLabel: voiceLabels.idle });
    },
    toggleHomeVoice() {
      if (!this.homeIsReady()) return;
      if (this._holdingHomeVoice) {
        this._holdingHomeVoice = false;
        return;
      }
      if (this.data.homeVoiceState === "listening") return this.homeVoice?.stop();
      if (this.data.homeVoiceState !== "idle") return;
      this.setData({ homeError: "" });
      this.startHomeVoiceController();
      this.homeVoice?.start();
    },
    holdHomeVoiceStart() {
      if (!this.homeIsReady() || this.data.homeVoiceState !== "idle") return;
      this._holdingHomeVoice = true;
      this.setData({ homeError: "" });
      this.startHomeVoiceController();
      this.homeVoice?.start();
    },
    holdHomeVoiceEnd() {
      if (!this._holdingHomeVoice) return;
      if (this.data.homeVoiceState === "listening") {
        this.homeVoice?.stop();
      }
      setTimeout(() => {
        this._holdingHomeVoice = false;
      }, 200);
    },
    homeInput(e) {
      if (!this.homeIsReady()) return;
      const homeText = e.detail.value;
      this.setData({ homeText, homeHasText: !!homeText.trim(), homeError: "" });
    },
    async loadHomePending() {
      if (!this.homeIsReady()) return;
      const owner = this.workspace;
      const revision = (this.homeSummaryVersion || 0) + 1;
      this.homeSummaryVersion = revision;
      const current = () => this.homeIsReady() && this.workspace === owner && this.homeSummaryVersion === revision;
      this.todayRequest = null;
      this.setData({ ...emptyToday, homePendingState: "loading", homeDeskEditing: false });
      try {
        const offset = this.data.homeRefreshOffset;
        const result = await api.request(offset ? "agent?refresh=" + offset : "agent");
        if (!current()) return;
        if (result.workspace !== owner) {
          // The account changed while this page was open. Recheck before showing private data.
          this.setData({ homeVerified: false, homePending: null, momentError: "工作区已切换，请重新连接。" });
          return;
        }
        const pending = result.pending;
        const labels = pending && pendingLabels[pending.status];
        const homePending = pending?.conversation && pending.task && labels ? {
          ...pending, label: labels[0], action: labels[1],
          showCost: pending.status === "quoted" && typeof pending.cost === "number",
        } : null;
        const recs = result.recommendations || [];
        const convs = result.conversations || [];
        const role = result.businessRole || "store_owner";
        const industry = result.industry || "";
        if (role !== this.data.homeRole || industry !== this.data.homeIndustry || result.product !== this.homeProduct)
          this.recTouched = false;
        this.homeProduct = result.product;
        const presets = result.industryPresets || [];
        const editing = this.data.homeShowProfile && (!this.data.homeNeedsOnboarding || result.needsOnboarding);
        const draftRole = editing ? this.data.homeDraftRole : industry ? role : "";
        this.setData({
          homePending,
          businessTodos:result.businessTodos || null,
          homeReminder:result.reminders || null,
          homePendingState: "ready",
          homeLargeText: !!wx.getStorageSync("trupic.largeText"),
          homeGreeting: greetingText(result.shopName, role, industry),
          homeIndustry: industry,
          storyEnabled: !!result.storyEnabled, shopQuestion:result.shopQuestion || "", shopHabit:result.shopHabit || null,
          shopHabits:result.shopHabits || [], habitIndex:0,
          homeRole: role,
          homeRoleLabel: roleLabels[role] || roleLabels.store_owner,
          homeNeedsOnboarding: !!result.needsOnboarding,
          homeDraftIndustry: editing ? this.data.homeDraftIndustry : industry,
          homeShowProfile: editing || !!result.needsOnboarding,
          homeOnboardStep: editing ? this.data.homeOnboardStep : industry ? 2 : 1,
          homeDraftRole: draftRole,
          homeDraftRoleLabel: roleLabels[draftRole] || "",
          homeIndustryPresets: presets,
          ...industryList(presets, this.data.homeIndustryCategory, this.data.homeIndustrySearch),
          homeBusinessRoles: result.businessRoles || [],
          homeGuide: result.homeGuide || null, homeShopName: result.shopName || "",
          ...homeCards(recs, recs.findIndex(r => r.homeKey === this.data.homeLeadRec?.homeKey), this.homeEdits, this.data.homeLeadRec),
          homeWeekStrip: result.weekStrip || [],
          homeUpcomingNode: null,
          homeScenarios: result.scenarios || [], homeDock: creationDock(result),
          homeConsultQuota: result.consultQuota || null,
          homeConversations: convs,
          homeHistoryWorkCount: convs.filter((c) => c.hasWork).length,
          homeHistoryGroups: groupHomeHistory(convs, this.data.homeHistoryQuery, this.data.homeHistoryOnlyWork),
        });
        this.scheduleReminder();
        this.syncToday();
      } catch (_) {
        if (current()) this.setData({ homePending: null, homePendingState: "error" });
      }
    },
    pickHomePhoto() {
      if (!this.homeIsReady() || this.data.homeVoiceState !== "idle" || this.homePhotoPicker) return;
      const owner = this.workspace;
      const picker = {};
      this.homePhotoPicker = picker;
      wx.chooseMedia({
        count: 1, mediaType: ["image"], sourceType: ["camera", "album"], sizeType: ["compressed"],
        success: ({ tempFiles }) => {
          if (this.homePhotoPicker !== picker || owner !== this.workspace || this.homeDestroyed) return;
          const file = tempFiles?.[0]?.tempFilePath;
          if (!file) return;
          this.setData({ homePhoto: file, homeAsset: null, homePhotoError: "", homeError: "" });
          return this.uploadHomePhoto();
        },
        fail: (err) => {
          if (this.homePhotoPicker === picker && owner === this.workspace && !this.homeDestroyed && !/cancel/i.test(err?.errMsg || ""))
            this.setData({ homeError: "无法打开相机或相册，请检查微信权限后重试。" });
        },
        complete: () => { if (this.homePhotoPicker === picker) this.homePhotoPicker = null; },
      });
    },
    async uploadHomePhoto() {
      const path = this.data.homePhoto;
      if (!path || !this.workspace) return;
      const owner = this.workspace;
      const revision = (this.homePhotoVersion || 0) + 1;
      this.homePhotoVersion = revision;
      const current = () => !this.homeDestroyed && this.workspace === owner && this.homePhotoVersion === revision;
      this.setData({ homeUploading: true, homePhotoError: "", homeAsset: null });
      try {
        const asset = await api.upload(path);
        if (current()) this.setData({ homeAsset: asset });
      } catch (err) {
        if (current()) this.setData({ homePhotoError: err.message || "商品图未能上传。" });
      } finally {
        if (current()) this.setData({ homeUploading: false });
      }
    },
    previewHomePhoto() {
      const path = this.data.homePhoto;
      if (this.homeIsReady() && path && this.data.homeVoiceState === "idle") wx.previewImage({ current: path, urls: [path] });
    },
    removeHomePhoto() {
      if (!this.homeIsReady()) return;
      this.homePhotoVersion = (this.homePhotoVersion || 0) + 1;
      this.setData({ homePhoto: "", homeAsset: null, homeUploading: false, homePhotoError: "", homeError: "" });
    },
    openHomeAgent(query, entry) {
      if (!this.homeIsReady() || this.data.homeVoiceState !== "idle") return;
      const shared = getApp().globalData;
      if (entry) shared.agentEntry = entry;
      this.setData({ homeNavigating: true, homeError: "" });
      wx.navigateTo({
        url: "/pages/agent/agent?" + query,
        fail: () => {
          if (entry && shared.agentEntry === entry) shared.agentEntry = null;
          this.setData({ homeNavigating: false, homeError: "未能打开对话，请重试。" });
        },
      });
    },
    sendHome() {
      const text = this.data.homeText.trim() || (this.data.homeAsset ? "用这张商品图做一张海报。" : "");
      if (!text || this.data.styleBusy || this.data.homeUploading || (this.data.homePhoto && !this.data.homeAsset)) return;
      this.openHomeAgent("mode=new", { workspace: this.workspace, text, asset: this.data.homeAsset, photo: this.data.homePhoto,
        styleReference: this.data.styleReference, send: true,
        onSent: workspace => {
          if (!this.homeDestroyed && this.workspace === workspace) this.setData({ ...emptyDraft });
        },
      });
    },
    homeCall() {
      if (this.data.styleBusy || this.data.homeUploading || (this.data.homePhoto && !this.data.homeAsset)) return;
      const text = this.data.homeText.trim(), asset = this.data.homeAsset;
      const styleReference = this.data.styleReference;
      this.openHomeAgent("mode=call", text || asset || styleReference ? { workspace: this.workspace, text, asset, photo: this.data.homePhoto, styleReference, send: false } : null);
    },
    homeHistory() { this.openHomeAgent("mode=history"); },
    homeMemory() {
      this.setData({ homeDrawerOpen: false });
      wx.navigateTo({ url: "/pages/memory/memory" });
    },
    homeGoAssets() {
      this.setData({ homeDrawerOpen: false });
      wx.navigateTo({ url: "/pages/assets/assets" });
    },
    homeResume() {
      const row = this.data.homePending;
      if (row) this.openHomeAgent("conversation=" + encodeURIComponent(row.conversation) + "&task=" + encodeURIComponent(row.task));
    },
    homeToggleProfile() {
      if (!this.homeIsReady()) return;
      this.todayRequest = null;
      const industry = this.data.homeIndustry;
      const role = industry ? this.data.homeRole : "";
      const preset = this.data.homeIndustryPresets.find((p) => p.label === industry);
      this.setData({
        ...emptyToday, homeShowProfile: true, homeOnboardStep: industry ? 2 : 1,
        homeDraftIndustry: industry, homeDraftRole: role, homeDraftRoleLabel: roleLabels[role] || "",
        homeDraftProduct: "", homePhotoRecHint: "", homeError: "",
        ...industryList(this.data.homeIndustryPresets, "", preset ? "" : industry),
      });
    },
    homePickIndustry(e) {
      return this.setHomeIndustry(e.currentTarget.dataset.label);
    },
    setHomeIndustry(label) {
      if (!label || !this.data.homeDraftRole || this.data.homeSavingProfile || this.data.homeRecognizingPhoto) return;
      this.setData({
        homeDraftIndustry: label,
        ...(label === this.data.homeDraftIndustry ? {} : { homeDraftProduct: "", homePhotoRecHint: "" }),
      });
      return this.homeSaveQuickProfile();
    },
    homeUseTypedIndustry() {
      return this.setHomeIndustry(this.data.homeSearchLabel);
    },
    homeConfirmIndustry() {
      const results = this.data.homeIndustryResults;
      const query = this.data.homeSearchLabel.toLowerCase();
      if (!query) return;
      const match = results.find((p) => p.label.toLowerCase() === query) || (results.length === 1 ? results[0] : null);
      return this.setHomeIndustry(match?.label || this.data.homeSearchLabel);
    },
    homePickIndustryCategory(e) {
      const index = Number(e.detail.value);
      this.setData(industryList(this.data.homeIndustryPresets, index ? this.data.homeIndustryCategories[index] : ""));
    },
    homeBackOnboardStep() {
      this.setData({ homeOnboardStep: 1 });
    },
    homeSkipOnboarding() {
      if (this.data.homeNeedsOnboarding) return this.homeSaveQuickProfile(true);
      this.setData({ homeShowProfile: false, homeError: "" });
      this.syncToday();
    },
    homePickRole(e) {
      const role = e.currentTarget.dataset.id;
      const selected = this.data.homeBusinessRoles.find(item => item.id === role);
      this.setData({
        homeDraftRole: role, homeDraftRoleLabel: roleLabels[role], homeOnboardStep: 2,
        ...(!this.data.homeDraftIndustry && !this.data.homeSearchLabel
          ? industryList(this.data.homeIndustryPresets, selected?.category || "") : {}),
      });
    },
    homeInputIndustry(e) {
      this.setData(industryList(this.data.homeIndustryPresets, this.data.homeIndustryCategory, e.detail.value));
    },
    async homeSaveQuickProfile(skip = false) {
      const industry = (this.data.homeDraftIndustry || "").trim();
      if ((!skip && !industry) || this.data.homeSavingProfile) return;
      const owner = this.workspace;
      this.homeSummaryVersion = (this.homeSummaryVersion || 0) + 1;
      this.setData({ homeSavingProfile: true, homeError: "" });
      try {
        const res = await api.request(skip ? "agent/profile/skip" : "agent/profile/quick", "POST", skip ? {} : {
          industry,
          businessRole: this.data.homeDraftRole || "store_owner",
          product: this.data.homeDraftProduct || "",
        });
        if (this.workspace !== owner) return;
        this.homeSummaryVersion++;
        this.recTouched = false;
        if (skip) {
          this.setData({ homeNeedsOnboarding: false, homeShowProfile: false, homePendingState: "ready" });
          this.syncToday();
          return;
        }
        this.homeProduct = res.product;
        const recs = res.recommendations || [];
        const role = res.businessRole || "store_owner";
        this.setData({
          homeGreeting: greetingText(res.profile?.name, role, res.industry || industry),
          homeIndustry: res.industry || industry,
          homeRole: role,
          homeRoleLabel: roleLabels[role] || roleLabels.store_owner,
          homeNeedsOnboarding: false, homeRefreshOffset: 0, homePendingState: "ready",
          homeShowProfile: false,
          homePhotoRecHint: "",
          homeGuide: res.homeGuide || null, homeShopName: res.profile?.name || "",
          ...homeCards(recs, 0, this.homeEdits),
          homeWeekStrip: res.weekStrip || this.data.homeWeekStrip,
          homeUpcomingNode: (res.weekStrip || this.data.homeWeekStrip || []).slice(0, 5).find((d) => d.badge && d.badge !== "周末") || null,
          homeScenarios: res.scenarios || this.data.homeScenarios, homeDock: creationDock(res),
          homeConsultQuota: res.consultQuota || this.data.homeConsultQuota,
          homeActiveScenario: "",
          homeActivePicks: [],
        });
        this.syncToday();
      } catch (err) {
        if (this.workspace === owner) this.setData({ homeError: err?.message || "保存失败，请再试一次。" });
      } finally {
        if (this.workspace === owner) this.setData({ homeSavingProfile: false });
      }
    },
    async homeRefreshRecs() {
      if (!this.homeIsReady()) return;
      this.recTouched = true;
      const next = (this.data.homeRefreshOffset || 0) + 1;
      const revision = this.homeSummaryVersion;
      const owner = this.workspace;
      const leadKind = this.data.homeLeadRec?.kind || "";
      if (leadKind) api.request("agent/signals", "POST", { signalType: "refresh_skip", kind: leadKind }).catch(() => {});
      try {
        const result = await api.request("agent?refresh=" + next);
        if (revision !== this.homeSummaryVersion || result.workspace !== owner || owner !== this.workspace) return;
        if (result.industry !== this.data.homeIndustry || result.businessRole !== this.data.homeRole ||
            result.product !== this.homeProduct || !!result.businessTodos !== !!this.data.businessTodos) return this.loadHomePending();
        const recs = result.recommendations || [];
        const tab = this.data.homeLeadRec?.tab;
        const selected = tab ? recs.findIndex(item => item.tab === tab) : 0;
        this.setData({
          homeRefreshOffset: next,
          ...homeCards(recs, selected, this.homeEdits),
          homeWeekStrip: result.weekStrip || [],
          homeUpcomingNode: (result.weekStrip || []).slice(0, 5).find((d) => d.badge && d.badge !== "周末") || null,
          homeConsultQuota: result.consultQuota || this.data.homeConsultQuota,
        });
      } catch (_) {
        if (revision === this.homeSummaryVersion) this.setData({ homeError: "暂时没换出来，请再点一次。" });
      }
    },
    homeSelectRec(e) {
      const recs = this.data.homeRecommendations;
      const index = recs.findIndex(item => item.id === e.currentTarget.dataset.id);
      if (index >= 0) {
        this.recTouched = true;
        this.setData(homeCards(recs, index, this.homeEdits));
      }
    },
    homeEditRec(e) {
      this.recTouched = true;
      const value = e.detail.value;
      const edits = this.homeEdits || (this.homeEdits = {});
      edits[this.data.homeLeadRec.homeKey] = value;
      this.setData({ homeRecText: value });
    },
    homeRestoreRec() {
      const lead = this.data.homeLeadRec;
      if (this.homeEdits) delete this.homeEdits[lead.homeKey];
      this.setData({ homeRecText: lead.copyText });
    },
    homeTogglePreview() {
      this.setData({ homePreviewOpen: !this.data.homePreviewOpen });
    },
    homePickPreviewMedia() {
      if (this.data.homeMedia) return this.setData({ homeMedia: null });
      const owner = this.workspace;
      const key = this.data.homeLeadRec.homeKey;
      wx.chooseMedia({
        count: 1, mediaType: ["image", "video"], sourceType: ["album"],
        success: res => {
          const file = res.tempFiles[0];
          if (!file || this.homeDestroyed || owner !== this.workspace || key !== this.data.homeLeadRec?.homeKey) return;
          this.setData({ homePreviewOpen: true, homeMedia: { path: file.tempFilePath, video: file.fileType === "video" } });
        },
      });
    },
    homeDraftBlur() {
      this.setData({ homeDraftFocus: false });
    },
    homePrepareDraft(e) {
      const lead = this.data.homeLeadRec;
      const poster = e.currentTarget.dataset.kind === "poster";
      const original = poster ? lead?.posterBrief : lead?.videoBrief;
      const text = this.data.homeRecText.trim();
      const brief = text && (original ? original.replace(lead.copyText, () => text)
        : (poster ? "做一张海报，使用这段文案：" : "做一条短视频，使用这段文案：") + text);
      if (brief.length > 1200) return wx.showToast({title:"文字太长，请精简后再制作",icon:"none"});
      if (!brief || !this.homeIsReady() || this.data.homeVoiceState !== "idle") return;
      if (this.data.homeText.trim()) return wx.showToast({ title: "请先处理已有草稿", icon: "none" });
      this.setData({
        homeText: brief, homeHasText: true, homeError: "", homeDraftFocus: true,
        homeCameraMenu: false, homePlusMenu: false, homeActiveScenario: "", homeActivePicks: [],
      });
      wx.showToast({ title: poster ? "已填入配图需求，尚未制作" : "已填入视频需求，尚未制作", icon: "none" });
    },
    homeCopyRec(e) {
      const text = e.currentTarget.dataset.text;
      if (!text) return;
      return uptake.copy(text, { token: this.data.homeLeadRec?.useToken });
    },
    homeScreenshotReply() {
      if (!this.homeIsReady()) return;
      wx.chooseMedia({
        count: 1,
        mediaType: ["image"],
        sourceType: ["album", "camera"],
        sizeType: ["compressed"],
        success: async ({ tempFiles }) => {
          const path = tempFiles?.[0]?.tempFilePath;
          if (!path) return;
          this.setData({ homeError: "", homeActiveScenario: "", homeActivePicks: [] });
          try {
            const reviewed = await reviewShot(path);
            if (!reviewed || !this.homeIsReady()) return;
            const uploaded = await api.upload(reviewed);
            this.openHomeAgent("mode=new", {
              workspace: this.workspace,
              screenshotAsset: uploaded.id,
            });
          } catch (err) {
            this.setData({ homeError: err?.message || "截图上传失败，请再试一次。" });
          }
        },
      });
    },
    homeTapRec(e) {
      const rec = e.currentTarget.dataset.item;
      if (!rec) return;
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        consult: {
          mode: rec.mode || "knowledge",
          query: rec.query || rec.title,
          assetId: rec.assetId || "",
          homeKey: rec.homeKey, homeOffset: rec.homeOffset,
          reviewConversation: rec.reviewConversation, reviewSeq: rec.reviewSeq,
        },
      });
    },
    homePickGroup(e) {
      this.setData({ homePickGroupName: e.currentTarget.dataset.group || "", homeMorePicks:false });
    },
    homeToggleMorePicks() {
      this.setData({ homeMorePicks:!this.data.homeMorePicks });
    },
    homeTapScenario(e) {
      const sc = e.currentTarget.dataset.item;
      if (!sc) return;
      if (sc.prompt) {
        const draft = stage(sc.prompt, this.data.homeText);
        if (draft.length > 1200) return wx.showToast({title:"请先精简草稿",icon:"none"});
        this.setData({homeText:draft, homeHasText:true, homeDraftFocus:true, homeActiveScenario:"",
          homeCameraMenu:false, homePlusMenu:false, homeActiveMode:"", homeActivePicks:[]});
        return;
      }
      const next = this.data.homeActiveScenario === sc.id ? "" : sc.id;
      this.setData({
        homeCameraMenu: false,
        homePlusMenu: false,
        homeActiveScenario: next,
        homePanelHeading: sc.panelHeading || "",
        homeActivePicks: next ? sc.picks || [] : [],
        homePickGroups: sc.pickGroups || [],
        homeMorePicks:false,
        homeFoldPicks:["sales","playbook"].includes(sc.id) && (sc.picks || []).filter(p=>!p.group).length>6,
        homePickGroupName: "",
        homeMaterialPlaces: next ? sc.placements || [] : [],
        homeActiveMode: next ? sc.mode || "" : "",
      });
    },
    homeTapMaterialPlace(e) {
      const place = e.currentTarget.dataset.item;
      if (!place) return;
      this.setData({ homeActiveScenario: "", homeActivePicks: [] });
      if (place.specKind && place.specKind !== "phone") {
        this.openHomeAgent("mode=new", {
          workspace: this.workspace,
          materialSpecKind: place.specKind,
        });
        return;
      }
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        text: place.text,
        send: true,
      });
    },
    homeTapWeekDay(e) {
      const day = e.currentTarget.dataset.item;
      if (!day) return;
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        consult: {
          mode: day.mode || "knowledge",
          query: day.query,
          assetId: "",
        },
      });
    },
    homeRecognizePhoto() {
      if (!this.homeIsReady() || this.data.homeRecognizingPhoto) return;
      const owner = this.workspace;
      wx.chooseMedia({
        count: 1,
        mediaType: ["image"],
        sourceType: ["camera", "album"],
        sizeType: ["compressed"],
        success: async ({ tempFiles }) => {
          const path = tempFiles?.[0]?.tempFilePath;
          if (!path || owner !== this.workspace) return;
          this.setData({ homeRecognizingPhoto: true, homePhotoRecHint: "", homeError: "" });
          try {
            const uploaded = await api.upload(path);
            if (owner !== this.workspace) return;
            const res = await api.request("agent/recognize-photo", "POST", { asset: uploaded.id });
            if (owner !== this.workspace) return;
            if (res?.recognized && res.industry) {
              const preset = this.data.homeIndustryPresets.find((p) => p.label === res.industry);
              this.setData({
                ...industryList(this.data.homeIndustryPresets, preset?.category || "", preset ? "" : res.industry),
                homeDraftIndustry: res.industry,
                homeDraftProduct: res.product || "",
                homePhotoRecHint: res.summary || `看图猜你在做「${res.industry}」`,
                homeOnboardStep: 2,
              });
            } else {
              this.setData({ homePhotoRecHint: res?.summary || "没看清行业，直接点选就可以" });
            }
          } catch (_) {
            if (owner === this.workspace) this.setData({ homePhotoRecHint: "识别暂时不可用，直接点选行业就可以" });
          } finally {
            if (owner === this.workspace) this.setData({ homeRecognizingPhoto: false });
          }
        },
      });
    },
    homeTapPick(e) {
      const pick = e.currentTarget.dataset.item;
      if (!pick) return;
      if (pick.prompt) return this.homeTapScenario(e);
      if (pick.target) return this.homeTapScenario({currentTarget:{dataset:{item:this.data.homeScenarios.find(s=>s.id===pick.target)}}});
      if (pick.draft) {
        if (this.data.homeText.trim()) return wx.showToast({title:"请先处理已有草稿", icon:"none"});
        this.setData({homeText:pick.query, homeHasText:true, homeDraftFocus:true, homeActiveScenario:"",
          homeActivePicks:[], homeActiveMode:"", homeError:""});
        return wx.showToast({title:"已填示例，请编辑后发送" + (this.data.homeConsultQuota?.unlimited ? "" : " · 1 次咨询"), icon:"none"});
      }
      this.setData({ homeActiveScenario: "", homeActivePicks: [] });
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        consult: {
          mode: pick.mode || this.data.homeActiveMode || "knowledge",
          query: pick.query,
          assetId: pick.assetId || "",
        },
      });
    },
    storyInput(e) {
      this.setData({storyText:e.detail.value});
    },
    writeStory() {
      const text = this.data.storyText.trim();
      this.setData({homeActiveScenario:"", storyText:""});
      this.openHomeAgent("mode=new", {workspace:this.workspace,
        consult:{mode:"knowledge", query:text ? "今天店里发生了什么：" + text : "今天发啥"}});
    },
    switchHabit() {
      const {shopHabits, habitIndex} = this.data;
      if (!shopHabits.length || this.data.habitSaving || this.data.habitEdit) return;
      const index = (habitIndex + 1) % shopHabits.length;
      this.setData({habitIndex:index, shopHabit:shopHabits[index]});
    },
    editHabit() {
      const {id, value, version} = this.data.shopHabit;
      this.setData({habitEdit:{id, value, version}});
    },
    habitInput(e) {
      this.setData({"habitEdit.value":e.detail.value});
    },
    cancelHabit() {
      this.setData({habitEdit:null});
    },
    async saveHabit(e) {
      const active = e.currentTarget.dataset.active === "1";
      const item = active ? this.data.habitEdit : this.data.shopHabit;
      if (!item || this.data.habitSaving) return;
      const workspace = this.workspace;
      this.setData({habitSaving:true});
      try {
        await api.request("agent/memory/" + item.id + "/edit", "POST", {
          version:item.version, active, ...(active ? {value:item.value.trim()} : {}),
        });
        if (workspace !== this.workspace) return;
        this.cancelHabit();
        await this.loadHomePending();
      } catch (err) {
        if (workspace === this.workspace) api.message(err);
      } finally {
        if (workspace === this.workspace) this.setData({habitSaving:false});
      }
    },
    homeStartPlan(e) {
      const days = Number(e.currentTarget.dataset.days) || 7;
      this.setData({ homeActiveScenario: "", homeActivePicks: [] });
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        planDays: days,
      });
    },
    showAssistant() {
      this.setData({ studio: false, legacyMoment: false });
      this.startHomeVoiceController();
      return this.loadHomePending();
    },
    showLegacy() {
      if (this.data.homeVoiceState !== "idle") return;
      this.endHomeVoice();
      this.setData({ legacyMoment: true, homePlusMenu: false, homeCameraMenu: false, homeDrawerOpen: false });
    },
    homeOpenDrawer() {
      if (!this.homeIsReady()) return;
      this.setData({ homeDrawerOpen: true, homeCameraMenu: false, homePlusMenu: false });
      this.loadHomePending();
    },
    homeCloseDrawer() {
      this.setData({ homeDrawerOpen: false });
    },
    homeNewChat() {
      this.setData({ homeDrawerOpen: false, homeActiveScenario: "", homeActivePicks: [] });
      this.openHomeAgent("mode=new");
    },
    homeHistorySearchInput(e) {
      const q = (e.detail && e.detail.value) || "";
      this.setData({
        homeHistoryQuery: q,
        homeHistoryGroups: groupHomeHistory(this.data.homeConversations, q, this.data.homeHistoryOnlyWork),
      });
      if (this._homeSearchTimer) clearTimeout(this._homeSearchTimer);
      if (!q.trim()) return;
      const owner = this.workspace, visit = this.homeVisit;
      this._homeSearchTimer = setTimeout(async () => {
        try {
          const res = await api.request("agent?q=" + encodeURIComponent(q.trim()));
          if (this.homeIsReady() && visit === this.homeVisit && owner === this.workspace &&
              res.workspace === owner && this.data.homeHistoryQuery === q) {
            this.setData({
              homeHistoryGroups: groupHomeHistory(res.conversations || [], "", this.data.homeHistoryOnlyWork),
            });
          }
        } catch (_) {}
      }, 240);
    },
    homeHistorySearchClear() {
      this.setData({
        homeHistoryQuery: "",
        homeHistoryGroups: groupHomeHistory(this.data.homeConversations, "", this.data.homeHistoryOnlyWork),
      });
    },
    homeToggleHistoryWork(e) {
      const only = e.currentTarget.dataset.only === "1";
      this.setData({
        homeHistoryOnlyWork: only,
        homeHistoryGroups: groupHomeHistory(this.data.homeConversations, this.data.homeHistoryQuery, only),
      });
    },
    homeOpenConversation(e) {
      const id = e.currentTarget.dataset.id;
      if (!id) return;
      this.setData({ homeDrawerOpen: false });
      this.openHomeAgent("conversation=" + encodeURIComponent(id));
    },
    homeGoInspiration() {
      this.setData({ homeDrawerOpen: false });
      wx.navigateTo({ url: "/pages/inspiration/inspiration" });
    },
    homeGoMine() {
      this.setData({ homeDrawerOpen: false });
      wx.switchTab && wx.switchTab({ url: "/pages/mine/mine" });
    },
    homeGoWorks() {
      this.setData({ homeDrawerOpen: false });
      wx.switchTab && wx.switchTab({ url: "/pages/works/works" });
    },
    homeToggleLargeText() {
      const next = !this.data.homeLargeText;
      try { wx.setStorageSync && wx.setStorageSync("trupic.largeText", next); } catch (_) {}
      this.setData({ homeLargeText: next });
    },
    homeToggleCameraMenu() {
      if (!this.homeIsReady()) return;
      this.setData({
        homeCameraMenu: !this.data.homeCameraMenu,
        homePlusMenu: false,
        homeActiveScenario: "",
        homeActivePicks: [],
      });
    },
    homeTogglePlusMenu() {
      if (!this.homeIsReady()) return;
      this.setData({
        homePlusMenu: !this.data.homePlusMenu,
        homeCameraMenu: false,
        homeActiveScenario: "",
        homeActivePicks: [],
      });
    },
    homeCloseDockMenus() {
      this.setData({
        homeCameraMenu: false,
        homePlusMenu: false,
        homeActiveScenario: "",
        homeActivePicks: [],
      });
    },
    homeOpenShotClips() {
      this.setData({ homeCameraMenu: false });
      this.openHomeAgent("mode=new", { workspace: this.workspace, showShotClips: true,
        text: this.data.homeText, asset: this.data.homeAsset, photo: this.data.homePhoto });
    },
    homePickProductFromMenu() {
      this.setData({ homeCameraMenu: false });
      this.pickHomePhoto();
    },
    homePickAssetFromLibrary() {
      this.setData({ homeCameraMenu: false });
      wx.navigateTo({ url: "/pages/assets/assets?pick=1&target=home" });
    },
    homePickScreenshotFromMenu() {
      this.setData({ homeCameraMenu: false });
      this.homeScreenshotReply();
    },
    homeToggleRefPicker() {
      this.setData({ homePlusMenu: false, homeShowRefPicker: !this.data.homeShowRefPicker });
    },
    homeOpenMaterialFromMenu() {
      this.setData({ homePlusMenu: false });
      this.openHomeAgent("mode=new", { workspace: this.workspace, materialSpecKind: "x_stand" });
    },
  },
};
