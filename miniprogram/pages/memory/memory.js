const api = require("../../lib/api");

const kindLabel = { fact: "经营事实", preference: "创作偏好", asset: "共享素材" };
const statusLabel = { confirmed: "使用中", candidate: "待确认", expired: "已过期", revoked: "已撤销" };

Page({
  data: {
    largeText: false,
    loaded: false,
    busy: false,
    error: "",
    candidates: [],
    confirmed: [],
    editingId: "",
    editingValue: "",
    editingVersion: 0,
    adding: false,
    newName: "",
    newValue: "",
    newKind: "fact",
  },
  onShow() {
    this.setData({ largeText: !!wx.getStorageSync("trupic.largeText") });
    return this.load();
  },
  async load() {
    this.setData({ busy: true, error: "" });
    try {
      const res = await api.request("agent/memory");
      const entries = (res.entries || []).map((r) => ({
        ...r,
        kindText: kindLabel[r.kind] || r.kind,
        statusText: r.status === "expired" ? "已过期" : r.active ? statusLabel[r.status] || "使用中" : "已停用",
      }));
      this.setData({
        candidates: entries.filter((r) => r.status === "candidate"),
        confirmed: entries.filter((r) => r.status !== "candidate"),
        loaded: true,
      });
    } catch (e) {
      this.setData({ error: e.message || "暂时无法读取记忆，请重试。" });
    } finally {
      this.setData({ busy: false });
    }
  },
  async run(fn, toast) {
    if (this.data.busy) return;
    this.setData({ busy: true, error: "" });
    try {
      await fn();
      await this.load();
      if (toast) wx.showToast({ title: toast, icon: "none" });
    } catch (e) {
      this.setData({ error: e.message || "操作未完成，请重试。" });
    } finally {
      this.setData({ busy: false });
    }
  },
  confirmCandidate(e) {
    const { id, version } = e.currentTarget.dataset;
    return this.run(() => api.request("agent/memory/" + id + "/confirm", "POST", { version }), "已记住");
  },
  dismissCandidate(e) {
    const { id, version } = e.currentTarget.dataset;
    return this.run(() => api.request("agent/memory/" + id + "/dismiss", "POST", { version }), "已忽略");
  },
  startEdit(e) {
    const { id, value, version } = e.currentTarget.dataset;
    this.setData({ editingId: id, editingValue: value || "", editingVersion: version });
  },
  inputEdit(e) {
    this.setData({ editingValue: e.detail.value });
  },
  cancelEdit() {
    this.setData({ editingId: "", editingValue: "", editingVersion: 0 });
  },
  saveEdit() {
    const { editingId, editingValue, editingVersion } = this.data;
    const value = (editingValue || "").trim();
    if (!editingId || !value) return;
    return this.run(async () => {
      await api.request("agent/memory/" + editingId + "/edit", "POST", {
        version: editingVersion,
        value,
      });
      this.setData({ editingId: "", editingValue: "", editingVersion: 0 });
    }, "已更新");
  },
  toggleActive(e) {
    const { id, version, active } = e.currentTarget.dataset;
    return this.run(
      () => api.request("agent/memory/" + id + "/edit", "POST", { version, active: !active }),
      active ? "已停用" : "已启用",
    );
  },
  remove(e) {
    const { id, version, name } = e.currentTarget.dataset;
    wx.showModal({
      title: "删除这条记忆？",
      content: "删除后，助理在后续创作中不再引用「" + (name || "这条记录") + "」。",
      confirmText: "删除",
      success: ({ confirm }) => {
        if (!confirm) return;
        this.run(() => api.request("agent/memory/" + id + "/delete", "POST", { version }), "已删除");
      },
    });
  },
  toggleAdd() {
    this.setData({ adding: !this.data.adding, newName: "", newValue: "", newKind: "fact", error: "" });
  },
  inputField(e) {
    this.setData({ [e.currentTarget.dataset.key]: e.detail.value });
  },
  pickKind(e) {
    this.setData({ newKind: e.currentTarget.dataset.kind });
  },
  submitNew() {
    const name = (this.data.newName || "").trim();
    const value = (this.data.newValue || "").trim();
    if (!name || !value) return this.setData({ error: "请填写名称和具体内容。" });
    return this.run(async () => {
      await api.request("agent/memory", "POST", { name, value, kind: this.data.newKind });
      this.setData({ adding: false, newName: "", newValue: "" });
    }, "已记住");
  },
});
