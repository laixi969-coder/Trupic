const api = require("../../lib/api");

Component({
  properties: {
    clips: { type: Array, value: [] },
    duration: Number,
    brief: String,
    disabled: Boolean,
    workspace: { type: String, observer() { this.ticket = {}; this.setData({ uploading: false, error: "" }); } },
  },
  data: { shot: 2, labels: [], current: null, uploading: false, error: "" },
  observers: {
    "clips, duration, brief, shot"(clips, duration, brief, shot) {
      const seconds = duration || Number((brief || "").match(/(15|30|45)\s*秒/)?.[1]) || 15;
      const count = seconds === 45 ? 7 : seconds === 30 ? 5 : 3;
      const total = Math.max(count, ...(clips || []).map((c) => c.shot));
      if (shot > total) { this.setData({ shot: 2 }); return; }
      const labels = Array.from({ length: total }, (_, i) => {
        const clip = (clips || []).find((c) => c.shot === i+1);
        return `第 ${i+1} 镜 · ${clip?.name || "原有画面"}${i+1 > count ? "（超出时长）" : ""}`;
      });
      this.setData({ labels, count, current: (clips || []).find((c) => c.shot === shot) || null });
    },
  },
  lifetimes: {
    detached() {
      this.ticket = {};
      if (this.data.uploading) this.triggerEvent("busychange", { busy: false });
    },
  },
  methods: {
    pickShot(e) { this.setData({ shot: Number(e.detail.value) + 1 }); },
    replace(clip) {
      const clips = this.data.clips.filter((item) => item.shot !== this.data.shot);
      this.triggerEvent("change", { clips: clip ? [...clips, clip] : clips });
    },
    start(e) { this.replace({ ...this.data.current, start: e.detail.value }); },
    remove() { this.replace(null); },
    choose() {
      if (this.data.uploading || this.data.disabled) return;
      const ticket = this.ticket = {};
      const shot = this.data.shot;
      wx.chooseMedia({ count: 1, mediaType: ["video"], sourceType: ["album", "camera"], maxDuration: 60,
        success: async ({ tempFiles }) => {
          if (this.ticket !== ticket || !tempFiles?.length) return;
          this.setData({ uploading: true, error: "" });
          this.triggerEvent("busychange", { busy: true });
          try {
            const file = tempFiles[0];
            if (file.size >= 12 * 1024 * 1024) throw new Error("请选择小于 12 MB 的实拍视频。");
            const clip = await api.uploadFilmClip(file.tempFilePath);
            if (this.ticket === ticket) this.replace({ ...clip, shot, start: 0 });
          } catch (e) {
            if (this.ticket === ticket) this.setData({ error: e.message });
          } finally {
            if (this.ticket === ticket) {
              this.setData({ uploading: false });
              this.triggerEvent("busychange", { busy: false });
            }
          }
        },
      });
    },
  },
});
