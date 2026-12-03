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
        this.catalog = recipes.map(recipe => ({ ...recipe, img: api.base() + recipe.image,
          fontLabels: ["样张用字 · " + recipe.fontName, ...(recipe.fontOptions || []).map(font => font.name), ...(recipe.artTitleAvailable ? ["独立艺术标题 · 制作时生成"] : [])] }));
        this.setData({
          guideCover: api.base() + "/designs/monthly-guide.webp",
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
    if (!this.data.portraits) {
      try {
        const catalog = await api.request("portrait-templates");
        const all = Object.entries(catalog).map(([id,t]) => ({id,name:t.name,group:t.group||"品牌画报",cover:api.base()+"/designs/"+id+".webp"}));
        this.allPortraits = all;
        this.setData({ portraitGroups:["全部","餐饮茶饮","促销价签","活动快闪","品牌画报","社交爆款"], portraitGroup:"全部", portraits:all });
      } catch(e) { this.setData({error:e.message}); }
    }
    const app = getApp();
    if (app.globalData.showSample) {
      this.setData({ selected: this.catalog.find(s => s.id === app.globalData.showSample) || null, showPhotoPrompt: false, showPosterPrompt: false });
      app.globalData.showSample = null;
    }
  },
  switchPortraitGroup(e) {
    const group = e.currentTarget.dataset.group;
    const all = this.allPortraits || [];
    this.setData({ portraitGroup: group, portraits: group === "全部" ? all : all.filter(item => item.group === group) });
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
  pickFont(e) {
    const selected = this.data.selected;
    if (!selected) return;
    const index = Number(e.detail.value);
    const face = selected.fontOptions[index - 1];
    const art = selected.artTitleAvailable && index === selected.fontOptions.length + 1;
    this.setData({ selected: { ...selected, fontId: art ? "art-title" : face ? "face:" + face.id : "profile",
      previewFont: art ? "独立艺术标题 · 制作时生成" : face?.name || "", fontIndex: index,
      fontGuide: face?.id.startsWith("hunter-") ? face.guide : "",
      previewPrompt: art ? selected.artTitlePrompt : face ? selected.samplePrompt.replace(selected.typeGuide, face.guide) : "",
      previewImage: face ? api.base() + "/api/poster-recipes/" + selected.id + "/type/" + face.id + ".webp?v=9" : "" } });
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
