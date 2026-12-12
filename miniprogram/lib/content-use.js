const api = require("./api");
const { saveToAlbum } = require("./album");

function begin(target, action) {
  if (!target) return () => {};
  const attempt = Array.from({ length: 4 }, () =>
    Math.floor(Math.random() * 0x100000000).toString(16).padStart(8, "0")).join("");
  const report = outcome => api.request("agent/content-use", "POST",
    { ...target, attempt, action, outcome }).catch(() => {});
  report("click");
  return report;
}

function failure(error) {
  const reason = error?.errMsg || error?.message || "";
  if (/cancel|取消/i.test(reason)) return "cancelled";
  if (/deny|denied|auth|未允许|权限/i.test(reason)) return "denied";
  return "failed";
}

function copy(text, target, quiet = false) {
  if (!text) return Promise.resolve(false);
  const finish = begin(target, "copy");
  return new Promise(resolve => wx.setClipboardData({
    data: text,
    success() {
      finish("success");
      resolve(true);
    },
    fail(error) {
      finish(failure(error));
      if (!quiet) wx.showToast({ title: "复制未完成，请长按文字复制", icon: "none" });
      resolve(false);
    },
  }));
}

async function save(target, path, video, valid = () => true) {
  const finish = begin(target, "save");
  try {
    const file = typeof path === "function" ? await path() : path;
    if (!valid()) {
      finish("cancelled");
      return "";
    }
    const message = await saveToAlbum(file, video);
    finish(message === "已保存到相册" ? "success" : "failed");
    return message;
  } catch (error) {
    finish(failure(error));
    throw error;
  }
}

async function share(target, url, fileName, valid, pdf = false) {
  const finish = begin(target, "save");
  try {
    const filePath = await api.download(url);
    if (!valid()) return finish("cancelled");
    if (typeof wx.shareFileMessage === "function") {
      try {
        await new Promise((success, fail) => wx.shareFileMessage({ filePath, fileName, success, fail }));
        return finish("success");
      } catch (error) {
        if (failure(error) !== "failed" || !pdf || !wx.openDocument) throw error;
      }
    }
    if (!pdf || !wx.openDocument) throw new Error("请在支持文件分享的微信版本中导出。");
    await new Promise((success, fail) => wx.openDocument({ filePath, fileType: "pdf", showMenu: true, success, fail }));
    finish("unknown");
  } catch (error) {
    const result = failure(error);
    finish(result);
    if (result !== "cancelled") throw new Error("文件未能分享，请检查权限或重试。");
  }
}

function work({ work, version }, entry = "task") {
  return { work, version, entry };
}
module.exports = { copy, save, share, work };
