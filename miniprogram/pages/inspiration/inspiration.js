const api = require("../../lib/api");
const { confirmBriefChange } = require("../../lib/draft");

Page({
  data: { categories: [], category: "全部", samples: [], selected: null, showPhotoPrompt: false, showPosterPrompt: false, loading: false, error: "" },
  async onShow() {
    if (this.data.loading) return;
    if (!this.catalog) {
      this.setData({ loading: true, error: "" });
      try {
        const recipes = await api.request("poster-recipes");
        this.catalog = recipes.map(recipe => ({ ...recipe, img: api.base() + recipe.image }));
        this.setData({
          categories: ["全部", ...new Set(this.catalog.map(recipe => recipe.category))],
          samples: this.catalog,
        });
      } catch (e) {
        this.setData({ error: e.message });
        return;
      } finally {
        this.setData({ loading: false });
      }
    }
    const app = getApp();
    if (app.globalData.showSample) {
      this.setData({ selected: this.catalog.find(s => s.id === app.globalData.showSample) || null, showPhotoPrompt: false, showPosterPrompt: false });
      app.globalData.showSample = null;
    }
  },
  filter(e) {
    const category = e.currentTarget.dataset.cat;
    this.setData({ category, samples: this.catalog.filter(s => category === "全部" || s.category === category) });
  },
  open(e) {
    this.setData({ selected: this.catalog.find(s => s.id === e.currentTarget.dataset.id), showPhotoPrompt: false, showPosterPrompt: false });
  },
  togglePosterPrompt() {
    this.setData({ showPosterPrompt: !this.data.showPosterPrompt });
  },
  togglePhotoPrompt() {
    this.setData({ showPhotoPrompt: !this.data.showPhotoPrompt });
  },
  close() {
    this.setData({ selected: null });
  },
  use() {
    const sample = this.data.selected;
    const draft = wx.getStorageSync("trupic.draft");
    confirmBriefChange(draft?.brief, sample.brief, () => {
      getApp().globalData.sample = sample;
      this.close();
      this.create();
    });
  },
  create() {
    wx.switchTab({ url: "/pages/home/home" });
  },
});
