const api = require("../../lib/api");
const { createVoice } = require("../../lib/voice");
const style = require("../../lib/style-reference");

const emptyDraft = {
  homeText: "",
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
  quoted: ["等待确认", "核对报价"],
};

const roleLabels = {
  store_owner: "门店老板",
  staff_sales: "店长/销售",
  solo_advisor: "个人顾问",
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

module.exports = {
  data: {
    ...emptyDraft,
    homeVerified: false,
    homePending: null,
    homePendingState: "loading",
    homeVoiceState: "idle",
    homeVoiceLabel: voiceLabels.idle,
    homeNavigating: false,
    homeIndustry: "",
    homeRole: "store_owner",
    homeRoleLabel: roleLabels.store_owner,
    homeNeedsOnboarding: false,
    homeOnboardingDismissed: false,
    homeShowProfile: false,
    homeOnboardStep: 1,
    homeLargeText: false,
    homeDraftIndustry: "",
    homeDraftProduct: "",
    homeDraftRole: "store_owner",
    homeRecognizingPhoto: false,
    homePhotoRecHint: "",
    homeIndustryPresets: [],
    ...industryList([]),
    homeBusinessRoles: [],
    homeRecommendations: [],
    homeWeekStrip: [],
    homeUpcomingNode: null,
    homeLeadRec: null,
    homeRestRecs: [],
    homeScenarios: [],
    homeActiveScenario: "",
    homeActivePicks: [],
    homeActiveMode: "",
    homeConsultQuota: null,
    homeRefreshOffset: 0,
    homeSavingProfile: false,
    homeMaterialPlaces: [],
  },
  methods: {
    ...style.methods,
    homeIsReady() {
      return this.homeVisible && this.data.homeVerified && this.data.personalAgent &&
        !this.data.studio && !this.data.legacyMoment && !this.data.homeNavigating;
    },
    resetHomeAccount() {
      this.endHomeVoice();
      this.homePhotoPicker = null;
      this.homePhotoVersion = (this.homePhotoVersion || 0) + 1;
      this.homeSummaryVersion = (this.homeSummaryVersion || 0) + 1;
      this.setData({ ...emptyDraft, ...industryList([]), homeShowProfile: false, homeNeedsOnboarding: false,
        homeOnboardingDismissed: false, homeOnboardStep: 1, homeDraftProduct: "", homePhotoRecHint: "",
        homePending: null, homePendingState: "loading", legacyMoment: false });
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
      this.setData({ homePendingState: "loading" });
      try {
        const result = await api.request("agent");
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
        const role = result.businessRole || "store_owner";
        const industry = result.industry || "";
        const presets = result.industryPresets || [];
        const editing = this.data.homeShowProfile || (this.data.homeNeedsOnboarding && !this.data.homeOnboardingDismissed);
        this.setData({
          homePending,
          homePendingState: "ready",
          homeLargeText: !!wx.getStorageSync("trupic.largeText"),
          homeIndustry: industry,
          homeRole: role,
          homeRoleLabel: roleLabels[role] || roleLabels.store_owner,
          homeNeedsOnboarding: !!result.needsOnboarding,
          homeDraftIndustry: editing ? this.data.homeDraftIndustry : industry,
          homeDraftRole: editing ? this.data.homeDraftRole : role,
          homeIndustryPresets: presets,
          ...industryList(presets, this.data.homeIndustryCategory, this.data.homeIndustrySearch),
          homeBusinessRoles: result.businessRoles || [],
          homeRecommendations: recs,
          homeWeekStrip: result.weekStrip || [],
          homeUpcomingNode: (result.weekStrip || []).slice(0, 5).find((d) => d.badge && d.badge !== "周末") || null,
          homeLeadRec: recs[0] || null,
          homeRestRecs: recs.slice(1),
          homeScenarios: result.scenarios || [],
          homeConsultQuota: result.consultQuota || null,
        });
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
        success: () => {
          if (entry && this.workspace === entry.workspace) this.setData({ ...emptyDraft });
        },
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
        styleReference: this.data.styleReference, send: true });
    },
    homeCall() {
      if (this.data.styleBusy || this.data.homeUploading || (this.data.homePhoto && !this.data.homeAsset)) return;
      const text = this.data.homeText.trim(), asset = this.data.homeAsset;
      const styleReference = this.data.styleReference;
      this.openHomeAgent("mode=call", text || asset || styleReference ? { workspace: this.workspace, text, asset, photo: this.data.homePhoto, styleReference, send: false } : null);
    },
    homeHistory() { this.openHomeAgent("mode=history"); },
    homeResume() {
      const row = this.data.homePending;
      if (row) this.openHomeAgent("conversation=" + encodeURIComponent(row.conversation) + "&task=" + encodeURIComponent(row.task));
    },
    homeToggleProfile() {
      if (!this.homeIsReady()) return;
      const preset = this.data.homeIndustryPresets.find((p) => p.label === this.data.homeIndustry);
      this.setData({
        homeShowProfile: !this.data.homeShowProfile,
        homeOnboardStep: 1,
        homeDraftIndustry: this.data.homeIndustry,
        homeDraftRole: this.data.homeRole || "store_owner",
        homeDraftProduct: "", homePhotoRecHint: "",
        ...industryList(this.data.homeIndustryPresets, preset?.category || "", preset ? "" : this.data.homeIndustry),
      });
    },
    homePickIndustry(e) {
      const { label, role } = e.currentTarget.dataset;
      this.setHomeIndustry(label, role);
    },
    setHomeIndustry(label, role) {
      this.setData({
        homeDraftIndustry: label || "",
        ...(label === this.data.homeDraftIndustry ? {} : {
          homeDraftRole: role || this.data.homeRole || "store_owner", homeDraftProduct: "", homePhotoRecHint: "",
        }),
        homeOnboardStep: 2,
      });
    },
    homeUseTypedIndustry() {
      if (!this.data.homeSearchLabel) return;
      this.setHomeIndustry(this.data.homeSearchLabel);
    },
    homeConfirmIndustry() {
      const results = this.data.homeIndustryResults;
      const query = this.data.homeSearchLabel.toLowerCase();
      if (!query) return;
      const match = results.find((p) => p.label.toLowerCase() === query) || (results.length === 1 ? results[0] : null);
      if (match) this.setHomeIndustry(match.label, match.defaultRole);
      else this.homeUseTypedIndustry();
    },
    homePickIndustryCategory(e) {
      const index = Number(e.detail.value);
      this.setData(industryList(this.data.homeIndustryPresets, index ? this.data.homeIndustryCategories[index] : ""));
    },
    homeBackOnboardStep() {
      this.setData({ homeOnboardStep: 1 });
    },
    homeSkipOnboarding() {
      this.setData({ homeOnboardingDismissed: true, homeShowProfile: false });
    },
    homePickRole(e) {
      const role = e.currentTarget.dataset.id || "store_owner";
      this.setData({ homeDraftRole: role });
      return this.homeSaveQuickProfile();
    },
    homeInputIndustry(e) {
      this.setData(industryList(this.data.homeIndustryPresets, this.data.homeIndustryCategory, e.detail.value));
    },
    async homeSaveQuickProfile() {
      const industry = (this.data.homeDraftIndustry || "").trim();
      if (!industry || this.data.homeSavingProfile) return;
      this.setData({ homeSavingProfile: true, homeError: "" });
      try {
        const res = await api.request("agent/profile/quick", "POST", {
          industry,
          businessRole: this.data.homeDraftRole || "store_owner",
          product: this.data.homeDraftProduct || "",
        });
        const recs = res.recommendations || [];
        const role = res.businessRole || "store_owner";
        this.setData({
          homeIndustry: res.industry || industry,
          homeRole: role,
          homeRoleLabel: roleLabels[role] || roleLabels.store_owner,
          homeNeedsOnboarding: false,
          homeShowProfile: false,
          homePhotoRecHint: "",
          homeRecommendations: recs,
          homeWeekStrip: res.weekStrip || this.data.homeWeekStrip,
          homeUpcomingNode: (res.weekStrip || this.data.homeWeekStrip || []).slice(0, 5).find((d) => d.badge && d.badge !== "周末") || null,
          homeLeadRec: recs[0] || null,
          homeRestRecs: recs.slice(1),
          homeScenarios: res.scenarios || this.data.homeScenarios,
          homeConsultQuota: res.consultQuota || this.data.homeConsultQuota,
          homeActiveScenario: "",
          homeActivePicks: [],
        });
      } catch (err) {
        this.setData({ homeError: err?.message || "保存失败，请再试一次。" });
      } finally {
        this.setData({ homeSavingProfile: false });
      }
    },
    async homeRefreshRecs() {
      if (!this.homeIsReady()) return;
      const next = (this.data.homeRefreshOffset || 0) + 1;
      const leadKind = this.data.homeLeadRec?.kind || "";
      if (leadKind) api.request("agent/signals", "POST", { signalType: "refresh_skip", kind: leadKind }).catch(() => {});
      try {
        const result = await api.request("agent?refresh=" + next);
        const recs = result.recommendations || [];
        this.setData({
          homeRefreshOffset: next,
          homeRecommendations: recs,
          homeWeekStrip: result.weekStrip || [],
          homeUpcomingNode: (result.weekStrip || []).slice(0, 5).find((d) => d.badge && d.badge !== "周末") || null,
          homeLeadRec: recs[0] || null,
          homeRestRecs: recs.slice(1),
          homeConsultQuota: result.consultQuota || this.data.homeConsultQuota,
        });
      } catch (_) {
        this.setData({ homeError: "暂时没换出来，请再点一次。" });
      }
    },
    homeCopyRec(e) {
      const text = e.currentTarget.dataset.text;
      if (!text) return;
      const leadKind = this.data.homeLeadRec?.kind || "knowledge";
      api.request("agent/signals", "POST", { signalType: "copy", kind: leadKind }).catch(() => {});
      wx.setClipboardData({
        data: text,
        success: () => wx.showToast && wx.showToast({ title: "已复制，去发圈吧", icon: "none" }),
      });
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
            const uploaded = await api.upload(path);
            this.openHomeAgent("mode=new", {
              workspace: this.workspace,
              screenshotAsset: uploaded.id,
              screenshotNote: this.data.homeText.trim(),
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
        },
      });
    },
    homeTapScenario(e) {
      const sc = e.currentTarget.dataset.item;
      if (!sc) return;
      const next = this.data.homeActiveScenario === sc.id ? "" : sc.id;
      this.setData({
        homeActiveScenario: next,
        homeActivePicks: next ? sc.picks || [] : [],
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
      wx.chooseMedia({
        count: 1,
        mediaType: ["image"],
        sourceType: ["camera", "album"],
        sizeType: ["compressed"],
        success: async ({ tempFiles }) => {
          const path = tempFiles?.[0]?.tempFilePath;
          if (!path) return;
          this.setData({ homeRecognizingPhoto: true, homePhotoRecHint: "", homeError: "" });
          try {
            const uploaded = await api.upload(path);
            const res = await api.request("agent/recognize-photo", "POST", { asset: uploaded.id });
            if (res?.recognized && res.industry) {
              const preset = this.data.homeIndustryPresets.find((p) => p.label === res.industry);
              this.setData({
                ...industryList(this.data.homeIndustryPresets, preset?.category || "", preset ? "" : res.industry),
                homeDraftIndustry: res.industry,
                homeDraftProduct: res.product || "",
                homeDraftRole: res.businessRole || "store_owner",
                homePhotoRecHint: res.summary || `看图猜你在做「${res.industry}」`,
                homeOnboardStep: 2,
              });
            } else {
              this.setData({ homePhotoRecHint: res?.summary || "没看清行业，直接点选就可以" });
            }
          } catch (_) {
            this.setData({ homePhotoRecHint: "识别暂时不可用，直接点选行业就可以" });
          } finally {
            this.setData({ homeRecognizingPhoto: false });
          }
        },
      });
    },
    homeTapPick(e) {
      const pick = e.currentTarget.dataset.item;
      if (!pick) return;
      this.setData({ homeActiveScenario: "", homeActivePicks: [] });
      this.openHomeAgent("mode=new", {
        workspace: this.workspace,
        consult: {
          mode: this.data.homeActiveMode || "knowledge",
          query: pick.query,
          assetId: pick.assetId || "",
        },
      });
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
      this.setData({ legacyMoment: true });
    },
  },
};
