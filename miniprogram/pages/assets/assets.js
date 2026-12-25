const api = require("../../lib/api");

const PRESET_COLORS = ["#315744", "#bb4115", "#1f3a5f", "#6b3e26", "#222222", "#8b2635"];

Page({
  data: {
    largeText: false,
    pickMode: false,
    pickTarget: "home",
    loaded: false,
    busy: false,
    savingBrand: false,
    uploading: false,
    error: "",
    brand: { name: "", color: "#315744", logo: "", font: "", address: "", hours: "", contact: "" },
    presetColors: PRESET_COLORS,
    assets: [],
    thumbs: {},
  },
  onLoad(query = {}) {
    this.setData({
      pickMode: query.pick === "1",
      pickTarget: query.target || "home",
    });
    if (query.pick === "1" && wx.setNavigationBarTitle) {
      wx.setNavigationBarTitle({ title: "从本店素材库选图" });
    }
  },
  onShow() {
    this.setData({ largeText: !!wx.getStorageSync("trupic.largeText") });
    return this.load();
  },
  async load() {
    this.setData({ busy: true, error: "" });
    try {
      const [state, kit] = await Promise.all([
        api.request("state?collections=1&assetsLimit=40&worksLimit=1"),
        api.request("brand-kit").catch(() => ({ name: "", color: "#315744", logo: "", font: "" })),
      ]);
      const assets = (state.assets || []).filter((a) => !a.styleProfile);
      this.setData({
        workspace: state.workspace,
        assets,
        brand: {
          name: kit.name || state.profile?.name || "",
          color: kit.color || "#315744",
          logo: kit.logo || "",
          font: kit.font || "",
          address: kit.address || "",
          hours: kit.hours || "",
          contact: kit.contact || "",
        },
        loaded: true,
      });
      this.loadThumbs(assets);
    } catch (e) {
      this.setData({ error: e.message || "暂时无法加载店铺资产，请重试。" });
    } finally {
      this.setData({ busy: false });
    }
  },
  loadThumbs(assets) {
    for (const a of assets.slice(0, 24)) {
      if (this.data.thumbs[a.id]) continue;
      api.download(a.original || a.url).then((path) => {
        this.setData({ ["thumbs." + a.id]: path });
      }).catch(() => {});
    }
  },
  brandInput(e) {
    const key = e.currentTarget.dataset.key;
    this.setData({ ["brand." + key]: e.detail.value });
  },
  pickColor(e) {
    this.setData({ "brand.color": e.currentTarget.dataset.color });
  },
  async saveBrand() {
    if (this.data.savingBrand) return;
    const brand = this.data.brand;
    if (!(brand.name || "").trim()) return this.setData({ error: "请填写品牌或门店名称。" });
    this.setData({ savingBrand: true, error: "" });
    try {
      const saved = await api.request("brand-kit", "POST", brand);
      this.setData({ brand: { ...brand, ...saved } });
      wx.showToast({ title: "品牌规范已保存", icon: "none" });
    } catch (e) {
      this.setData({ error: e.message || "保存失败，请重试。" });
    } finally {
      this.setData({ savingBrand: false });
    }
  },
  async uploadAsset() {
    if (this.data.uploading) return;
    try {
      const res = await new Promise((resolve, reject) =>
        wx.chooseMedia({ count: 1, mediaType: ["image"], sourceType: ["album", "camera"], success: resolve, fail: reject }),
      );
      const filePath = res.tempFiles?.[0]?.tempFilePath;
      if (!filePath) return;
      this.setData({ uploading: true, error: "" });
      const uploaded = await api.upload("assets", {}, filePath, "image");
      wx.showToast({ title: "已存入本店素材库", icon: "none" });
      await this.load();
      if (this.data.pickMode && uploaded?.id) {
        this.finishPick(uploaded.id, filePath);
      }
    } catch (e) {
      if (e && !String(e.errMsg || "").includes("cancel")) {
        this.setData({ error: e.message || "上传失败，请重试。" });
      }
    } finally {
      this.setData({ uploading: false });
    }
  },
  setLogo(e) {
    const id = e.currentTarget.dataset.id;
    this.setData({ "brand.logo": this.data.brand.logo === id ? "" : id });
  },
  useAsset(e) {
    const id = e.currentTarget.dataset.id;
    const photo = this.data.thumbs[id] || "";
    this.finishPick(id, photo);
  },
  finishPick(id, photo) {
    const app = getApp();
    app.globalData.pickedAsset = {
      workspace: this.data.workspace,
      target: this.data.pickTarget,
      id,
      photo,
    };
    if (this.data.pickMode) {
      wx.navigateBack();
    } else {
      wx.switchTab({ url: "/pages/home/home" });
    }
  },
});
