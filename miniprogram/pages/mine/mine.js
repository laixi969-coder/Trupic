const api = require("../../lib/api");
const labels = { poster: "营销海报", copy: "推广文案", video: "宣传短片" };
// The same list as the web profile; several can be chosen and custom names added.
const industries = [
  "茶饮咖啡",
  "餐饮火锅",
  "烘焙甜品",
  "休闲娱乐",
  "美容护理",
  "诊所",
  "健身运动",
  "零售服务",
  "生活用品",
  "其他",
];
const fields = [
  { key: "name", label: "商家名称" },
  { key: "product", label: "主营商品" },
  { key: "audience", label: "目标顾客" },
  { key: "city", label: "经营城市" },
  { key: "tone", label: "品牌语气" },
];
const emptyForm = () => ({ industryTags: [], customIndustry: "" });
const industryRows = (tags) =>
  [...new Set([...industries, ...tags])].map((name) => ({ name, on: tags.includes(name) }));

Page({
  data: {
    works: [],
    jobs: [],
    runs: [],
    profile: {},
    profileFields: fields,
    credits: 0,
    ledger: [],
    showLedger: false,
    trialNote: "",
    account: "",
    loaded: false,
    workspace: "",
    feedbackOpen: false,
    feedbackText: "",
    feedbackError: "",
    feedbackBusy: false,
    feedbackSent: false,
    error: "",
    largeText: false,
    dailyReminder: false,
    reminderTime:"08:30", reminderWorkspace:"", reminderBusy:false,
    posterApprox: null,
    edit: false,
    saving: false,
    // History is deleted at once and restored from a short-lived undo notice.
    managing: false,
    trash: null,
    login: "",
    password: "",
    mode: "register",
    showPasswordForm: false,
    currentPassword: "",
    newPassword: "",
    confirmPassword: "",
    resetToken: "",
  },
  onShow() {
    this.setData({ largeText: !!wx.getStorageSync("trupic.largeText") });
    return this.load();
  },
  toggleFeedback() {
    if (this.data.feedbackBusy) return;
    this.setData({ feedbackOpen: !this.data.feedbackOpen, feedbackSent: false, feedbackError: "" });
  },
  writeFeedback(e) {
    this.setData({ feedbackText: e.detail.value, feedbackError: "" });
  },
  async submitFeedback() {
    const { workspace, feedbackText, feedbackBusy } = this.data;
    const message = feedbackText.trim();
    if (!workspace || feedbackBusy) return;
    if (!message) return this.setData({ feedbackError: "请填写吐槽内容。" });
    this.setData({ feedbackBusy: true, feedbackError: "" });
    try {
      await api.request("feedback", "POST", { workspace, message });
      if (workspace === this.data.workspace) this.setData({ feedbackSent: true, feedbackText: "" });
    } catch (err) {
      if (workspace === this.data.workspace) this.setData({ feedbackError: err.message || "未能提交，请重试。" });
    } finally {
      if (workspace === this.data.workspace) this.setData({ feedbackBusy: false });
    }
  },
  toggleLargeText(e) {
    const val = !!e.detail.value;
    wx.setStorageSync("trupic.largeText", val);
    this.setData({ largeText: val });
  },
  toggleDailyReminder(e) {
    return this.saveReminder({ dailyReminder: !!e.detail.value });
  },
  changeReminderTime(e) {
    return this.saveReminder({ reminderTime: e.detail.value });
  },
  async saveReminder(change) {
    const workspace = this.data.reminderWorkspace;
    if (!workspace || this.data.reminderBusy) return;
    const previous = { dailyReminder:this.data.dailyReminder, reminderTime:this.data.reminderTime };
    this.setData({ reminderBusy:true, error:"" });
    try {
      const result = await api.request("agent/preferences", "POST", { workspace, ...change });
      if (this.data.reminderWorkspace !== workspace) return;
      if (result.workspace !== workspace) throw new Error("工作空间已切换，请刷新。");
      this.setData({ dailyReminder:result.dailyReminder, reminderTime:result.reminderTime });
      wx.showToast({title: result.dailyReminder ? "站内提醒 · 每天 " + result.reminderTime : "已关闭站内提醒", icon:"none"});
    } catch (err) {
      if (this.data.reminderWorkspace === workspace)
        this.setData({ ...previous, error:err.message || "提醒未能保存，请重试。" });
    } finally {
      if (this.data.reminderWorkspace === workspace) this.setData({ reminderBusy:false });
    }
  },
  onHide() {
    clearTimeout(this.trashTimer);
  },
  async load() {
    try {
      const [state, runs, agentHome] = await Promise.all([
        api.request("state"),
        api.request("creations").catch(() => []),
        api.request("agent").catch(() => null),
      ]);
      const posterCost = agentHome?.creditGuide?.poster || 0;
      const posterApprox = !state.unlimitedCredits && posterCost > 0 ? Math.floor((state.credits || 0) / posterCost) : null;
      this.setData({
        ...(this.data.workspace !== state.workspace ? {
          workspace: state.workspace, feedbackOpen: false, feedbackText: "", feedbackSent: false,
          feedbackBusy: false, feedbackError: "",
        } : {}),
        works: state.works.map(({ id, title, kind }) => ({ id, title, kind, label: labels[kind] })),
        runs: runs.map((run) => ({
          ...run,
          done: run.items.filter((item) => item.state === "complete").length,
        })),
        jobs: state.jobs,
        profile: state.profile,
        credits: state.credits,
        unlimitedCredits: !!state.unlimitedCredits,
        unlimitedConsults: !!state.unlimitedConsults,
        posterApprox,
        dailyReminder: !!agentHome?.reminders?.dailyReminder,
        reminderTime: agentHome?.reminders?.reminderTime || "08:30",
        reminderWorkspace: agentHome?.reminders?.workspace === state.workspace ? state.workspace : "",
        reminderBusy:false,
        ledger: state.ledger,
        trialNote: state.trialNote || "",
        account: state.login || "",
        error: "",
        loaded: true,
      });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  open(e) {
    wx.navigateTo({
      url:
        "/pages/result/result?" +
        e.currentTarget.dataset.key +
        "=" +
        e.currentTarget.dataset.id,
    });
  },
  openRun(e) {
    wx.navigateTo({ url: "/pages/run/run?run=" + e.currentTarget.dataset.id });
  },
  create() {
    wx.navigateTo({ url: "/pages/quick/quick" });
  },
  shop() {
    wx.navigateTo({ url: "/pages/shop/shop" });
  },
  toggleLedger() {
    this.setData({ showLedger: !this.data.showLedger });
  },
  edit() {
    const tags = this.data.profile.industryTags || (this.data.profile.industry || "").split("、").filter(Boolean);
    this.setData({
      edit: true,
      form: { ...this.data.profile, ...emptyForm(), industryTags: tags },
      industryRows: industryRows(tags),
    });
  },
  close() {
    if (this.data.saving) return;
    const changed = Object.keys(this.data.form).some(
      (key) => JSON.stringify(this.data.form[key]) !== JSON.stringify(this.data.profile[key] ?? (key === "industryTags" ? [] : "")),
    );
    if (!changed) return this.setData({ edit: false });
    wx.showModal({
      title: "放弃未保存的修改？",
      cancelText: "继续编辑",
      confirmText: "放弃修改",
      success: ({ confirm }) => { if (confirm) this.setData({ edit: false }); },
    });
  },
  field(e) {
    const { key } = e.currentTarget.dataset;
    this.setData({ form: { ...this.data.form, [key]: e.detail.value } });
  },
  toggleIndustry(e) {
    const name = e.currentTarget.dataset.name;
    const tags = this.data.form.industryTags;
    const next = tags.includes(name) ? tags.filter((t) => t !== name) : tags.length < 10 ? [...tags, name] : tags;
    this.setData({ form: { ...this.data.form, industryTags: next }, industryRows: industryRows(next) });
  },
  addIndustry() {
    const name = (this.data.form.customIndustry || "").trim().slice(0, 24);
    const tags = this.data.form.industryTags;
    if (!name || tags.includes(name) || tags.length >= 10) return;
    this.setData({
      form: { ...this.data.form, industryTags: [...tags, name], customIndustry: "" },
      industryRows: industryRows([...tags, name]),
    });
  },
  async save() {
    if (this.data.saving) return;
    this.setData({ saving: true });
    try {
      const { industryTags, customIndustry, ...rest } = this.data.form;
      await api.request("profile", "POST", { ...rest, industryTags, industry: industryTags.join("、") });
      this.setData({ edit: false });
      await this.load();
    } catch (e) {
      api.message(e);
    } finally {
      this.setData({ saving: false });
    }
  },
  manage() {
    if (this.data.trash) return;
    this.setData({ managing: !this.data.managing, selected: [] });
  },
  toggle(e) {
    const id = e.currentTarget.dataset.id;
    const selected = this.data.selected.includes(id)
      ? this.data.selected.filter((x) => x !== id)
      : [...this.data.selected, id];
    this.setData({ selected, works: this.data.works.map((w) => ({ ...w, checked: selected.includes(w.id) })) });
  },
  selectAll() {
    const all = this.data.selected.length === this.data.works.length;
    this.setData({ selected: all ? [] : this.data.works.map((w) => w.id), works: this.data.works.map((w) => ({ ...w, checked: !all })) });
  },
  async trash(body) {
    try {
      const result = await api.request("works/trash", "POST", body);
      this.setData({ selected: [], managing: false, trash: result });
      await this.load();
      clearTimeout(this.trashTimer);
      this.trashTimer = setTimeout(() => this.setData({ trash: null }), 8000);
    } catch (e) {
      api.message(e);
    }
  },
  removeSelected() {
    if (this.data.selected.length) return this.trash({ ids: this.data.selected });
  },
  removeAll() {
    const total = this.data.works.length;
    if (total) return new Promise(resolve => wx.showModal({
      title: "删除全部作品？",
      content: "将删除全部 " + total + " 件作品，包含未勾选的作品。",
      confirmText: "删除全部",
      success: ({confirm}) => resolve(confirm ? this.trash({ all: true, expectedTotal: total }) : null),
      fail: () => resolve(null),
    }));
  },
  async undo() {
    clearTimeout(this.trashTimer);
    const batch = this.data.trash?.batch;
    this.setData({ trash: null });
    if (!batch) return;
    try {
      await api.request("works/trash/" + batch + "/undo", "POST", {});
      await this.load();
      wx.showToast({ title: "已恢复", icon: "none" });
    } catch (e) {
      api.message(e);
    }
  },
  mode(e) {
    this.setData({ mode: e.currentTarget.dataset.mode, error: "" });
  },
  togglePasswordForm() {
    this.setData({
      showPasswordForm: !this.data.showPasswordForm,
      currentPassword: "",
      newPassword: "",
      confirmPassword: "",
      error: "",
    });
  },
  async bind() {
    if (this.data.saving) return;
    this.setData({ saving: true, error: "" });
    try {
      if (this.data.mode === "reset") {
        await api.request("account/reset-password", "POST", {
          token: this.data.resetToken,
          newPassword: this.data.newPassword,
          confirmPassword: this.data.confirmPassword,
        });
        this.setData({
          resetToken: "",
          newPassword: "",
          confirmPassword: "",
          mode: "login",
        });
        wx.showToast({ title: "密码已重设，请登录", icon: "none" });
      } else {
        await api.request("account/" + this.data.mode, "POST", { login: this.data.login, password: this.data.password });
        this.setData({ password: "" });
        await this.load();
      }
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ saving: false });
    }
  },
  async changePassword() {
    if (this.data.saving) return;
    this.setData({ saving: true, error: "" });
    try {
      await api.request("account/password", "POST", {
        currentPassword: this.data.currentPassword,
        newPassword: this.data.newPassword,
        confirmPassword: this.data.confirmPassword,
      });
      this.setData({
        showPasswordForm: false,
        currentPassword: "",
        newPassword: "",
        confirmPassword: "",
      });
      wx.showToast({ title: "密码已修改", icon: "none" });
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ saving: false });
    }
  },
  async revokeSessions() {
    if (this.data.saving) return;
    this.setData({ saving: true, error: "" });
    try {
      await api.request("account/revoke-sessions", "POST", {});
      await this.load();
      wx.showToast({ title: "已退出全部设备", icon: "none" });
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ saving: false });
    }
  },
  async logout() {
    if (this.data.saving) return;
    this.setData({ saving: true });
    try {
      await api.request("account/logout", "POST", {});
      await this.load();
    } catch (e) {
      this.setData({ error: e.message });
    } finally {
      this.setData({ saving: false });
    }
  },
});
