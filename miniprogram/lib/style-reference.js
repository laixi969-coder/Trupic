const api = require("./api");

function selection(asset) {
  return { id: asset.id, name: asset.name, palette: asset.styleProfile.palette };
}

function references(selected) {
  return selected ? [{ role: "style", id: selected.id, authorized: true }] : [];
}

const methods = {
  changeStyle(e) {
    this.setData({ styleReference: e.detail.value });
    return this.onStyleChange?.();
  },
  uploadStyle() {
    const workspace = this.data.styleWorkspace;
    if (!workspace || this.data.styleBusy) return;
    // The system album can hide the page and remount its controls. Keep the
    // upload on the page and accept its result only in the original workspace.
    const current = () => workspace === this.data.styleWorkspace;
    this.setData({ styleBusy: true });
    wx.chooseMedia({
      count: 1, mediaType: ["image"], sourceType: ["album", "camera"], sizeType: ["original"],
      success: async ({ tempFiles }) => {
        if (!current()) return;
        try {
          const asset = await api.upload(tempFiles[0].tempFilePath, { purpose: "style", authorized: "true" });
          if (current()) await this.changeStyle({ detail: { value: selection(asset) } });
        } catch (err) {
          if (current()) api.message(err);
        } finally {
          if (current()) this.setData({ styleBusy: false });
        }
      },
      fail: err => {
        if (!current()) return;
        this.setData({ styleBusy: false });
        if (!/cancel/i.test(err.errMsg || "")) api.message(new Error("无法打开相册，请重试。"));
      },
    });
  },
};

module.exports = { selection, references, methods };
