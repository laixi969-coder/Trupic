const api = require("../../lib/api");
const { createVoice } = require("../../lib/voice");

const kinds = { poster: "海报", video: "视频", copy: "文案", knowledge_card: "科普图", material_result: "线下物料", consult: "助理回复" };
const limit = 900 * 1024;
const compress = (src, quality) => new Promise((resolve, reject) => wx.compressImage({
  src, quality, compressedWidth: quality === 80 ? 1440 : 960,
  success: file => resolve(file.tempFilePath),
  fail: () => reject(new Error("图片压缩失败，请换一张图片。")),
}));
const read = filePath => new Promise((resolve, reject) => wx.getFileSystemManager().readFile({
  filePath, encoding: "base64", success: file => resolve(file.data),
  fail: () => reject(new Error("图片读取失败，请重新选择。")),
}));

async function prepare(file) {
  let path = file.tempFilePath;
  if (file.size > limit || !/\.(png|jpe?g|webp)$/i.test(path)) path = await compress(path, 80);
  for (const quality of [80, 55]) {
    const data = await read(path);
    if (data.length <= limit * 4 / 3) return { path, data };
    path = await compress(file.tempFilePath, quality);
  }
  const data = await read(path);
  if (data.length > limit * 4 / 3) throw new Error("图片太大，请先裁剪再添加。");
  return { path, data };
}

Page({
  data: {
    workspace: "", categories: ["功能异常", "出品不满意", "使用不方便", "功能建议", "其他"],
    reasons: ["文案太普通", "没有吸引力", "不符合我的行业", "图片不好看", "商品变形、失真", "答非所问", "其他问题"],
    category: "其他", reason: "", message: "", contact: "", images: [], options: ["不关联"], selected: 0,
    busy: false, error: "", sent: false, voice: "idle", voiceLabels: { idle: "按住说话", authorizing: "请允许录音", listening: "松开转文字", transcribing: "转文字中…" },
    history: false, items: [], more: false,
  },
  async onLoad(options = {}) {
    this.options = options;
    this.pictures = [];
    this.recorder = createVoice({
      purpose: "feedback",
      onState: voice => this.setData({ voice }),
      onText: v => this.setData({ message: [this.data.message, v].filter(Boolean).join(" ").slice(0, 500) }),
      onError: error => this.setData({ error }),
    });
    return this.loadWorks();
  },
  async loadWorks() {
    this.setData({ busy: true, error: "" });
    try {
      const state = await api.request("state");
      const { work, n, seq, kind, page } = this.options;
      const options = ["不关联"];
      this.targets = [null];
      if (work || seq) {
        const w = state.works.find(item => item.id === work);
        options.push(work ? (w?.title || "本次作品").slice(0, 32) + " · 第 " + n + " 版" : "本次" + (kinds[kind] || "结果") + (page ? " · 第 " + page + " 页" : ""));
        this.targets.push(work ? { work, n: Number(n) } : { seq: Number(seq), ...(page ? { page: Number(page) } : {}) });
      }
      for (const w of state.works) {
        if (w.id === work && w.current === Number(n)) continue;
        options.push(kinds[w.kind] + " · " + w.title.slice(0, 32) + " · 第 " + w.current + " 版");
        this.targets.push({ work: w.id, n: w.current });
      }
      this.setData({ workspace: state.workspace, options, selected: work || seq ? 1 : 0, category: work || seq ? "出品不满意" : "其他" });
    } catch (e) { this.setData({ error: e.message }); }
    finally { this.setData({ busy: false }); }
  },
  category(e) { this.setData({ category: this.data.categories[e.detail.value], reason: "" }); },
  chooseReason(e) {
    const reason = e.currentTarget.dataset.reason;
    this.setData({ reason: reason === this.data.reason ? "" : reason });
  },
  chooseWork(e) { this.setData({ selected: Number(e.detail.value) }); },
  write(e) { this.setData({ message: e.detail.value, error: "" }); },
  contact(e) { this.setData({ contact: e.detail.value }); },
  startVoice() {
    if (this.data.busy || this.data.voice !== "idle") return;
    this.setData({ error: "" });
    this.recorder.start();
  },
  stopVoice() { if (this.data.voice !== "transcribing") this.recorder.stop(); },
  cancelVoice() { this.recorder.cancel(); },
  onHide() { if (this.data.voice === "listening" || this.data.voice === "authorizing") this.cancelVoice(); },
  onUnload() { this.recorder.dispose(); this.pictures = []; },
  async addImages() {
    if (this.data.busy || this.pictures.length >= 9) return;
    this.setData({ busy: true, error: "" });
    try {
      const files = await new Promise((resolve, reject) => wx.chooseMedia({
        count: 9 - this.pictures.length, mediaType: ["image"], sourceType: ["album", "camera"],
        sizeType: ["compressed"], success: r => resolve(r.tempFiles),
        fail: err => /cancel/.test(err.errMsg) ? resolve([]) : reject(new Error("无法选图，请检查相册或相机权限。")),
      }));
      const prepared = [];
      for (const file of files) prepared.push(await prepare(file));
      // Keep base64 out of setData. Only temporary paths cross the view bridge.
      this.pictures.push(...prepared);
      this.setData({ images: this.pictures.map(item => item.path) });
    } catch (e) { this.setData({ error: e.message }); }
    finally { this.setData({ busy: false }); }
  },
  removeImage(e) {
    if (this.data.busy) return;
    this.pictures.splice(e.currentTarget.dataset.index, 1);
    this.setData({ images: this.pictures.map(item => item.path) });
  },
  preview(e) { wx.previewImage({ current: e.currentTarget.dataset.path, urls: this.data.images }); },
  async submit() {
    const { workspace, category, reason, message, contact, busy, selected, voice } = this.data;
    if (busy || voice !== "idle" || !workspace || this.data.sent) return;
    if (!message.trim() && !reason && !this.pictures.length) return this.setData({ error: "请描述问题、选择原因或添加图片。" });
    this.setData({ busy: true, error: "" });
    try {
      const info = wx.getAccountInfoSync().miniProgram;
      await api.request("feedback", "POST", {
        workspace, category, reason, contact: contact.trim(), message: message.trim(), version: info.version || info.envVersion,
        images: this.pictures.map(item => item.data), target: this.targets[selected],
      });
      this.pictures = [];
      this.setData({ sent: true, message: "", contact: "", images: [] });
    } catch (e) { this.setData({ error: e.message }); }
    finally { this.setData({ busy: false }); }
  },
  back() { this.setData({ history: false, error: "" }); },
  done() { wx.navigateBack(); },
  async history(e) {
    if (this.data.busy || this.data.voice !== "idle") return;
    const more = e?.currentTarget?.dataset.more;
    this.setData({ history: true, busy: true, error: "", ...(more ? {} : { items: [], more: false }) });
    try {
      const page = await api.request("feedback" + (more ? "?before=" + this.before : ""));
      const items = page.items.map(item => ({
        ...item, date: new Date(item.created).toLocaleDateString(), positions: Array.from({ length: item.photos }, (_, i) => i),
      }));
      this.before = page.before;
      this.setData({ items: this.data.items.concat(items), more: page.more });
    } catch (e) { this.setData({ error: e.message }); }
    finally { this.setData({ busy: false }); }
  },
  async attachment(e) {
    const { id, position } = e.currentTarget.dataset;
    try {
      const path = await api.download("/api/feedback/" + id + "/image/" + position);
      wx.previewImage({ urls: [path] });
    } catch (e) { this.setData({ error: e.message }); }
  },
});
