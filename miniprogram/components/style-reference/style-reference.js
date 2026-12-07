const api = require("../../lib/api");
const { selection } = require("../../lib/style-reference");

Component({
  properties: {
    brief: { type: String, value: "", observer(brief) {
      const next = brief.trim().replace(/([^。！？；])$/, "$1。") + "使用像素拼贴风格。";
      this.setData({ pixelBrief: !brief.includes("使用像素拼贴风格。") && next.length <= 1200 ? next : "" });
    } },
    selected: { type: Object, value: null },
    disabled: Boolean,
    workspace: { type: String, observer() { this.reset(); } },
  },
  data: { open: false, saved: [], error: "", pixelBrief: "使用像素拼贴风格。" },
  lifetimes: { detached() { this.ticket = {}; } },
  methods: {
    reset() {
      this.ticket = {};
      this.setData({ open: false, saved: [], error: "" });
    },
    async toggle() {
      if (this.data.disabled) return;
      if (this.data.open) return this.reset();
      const ticket = this.ticket = {};
      this.setData({ open: true, error: "" });
      try {
        const state = await api.request("state");
        if (ticket === this.ticket && state.workspace === this.data.workspace)
          this.setData({ saved: state.assets.filter(a => a.styleProfile).map(selection) });
      } catch (err) {
        if (ticket === this.ticket) this.setData({ error: err.message });
      }
    },
    pixel() {
      if (!this.data.disabled && this.data.pixelBrief) this.triggerEvent("briefchange", { value: this.data.pixelBrief });
    },
    upload() { this.triggerEvent("upload"); },
    reuse(e) {
      const value = this.data.saved[Number(e.detail.value)];
      if (value) this.triggerEvent("change", { value });
    },
    remove() { this.triggerEvent("change", { value: null }); },
  },
});
