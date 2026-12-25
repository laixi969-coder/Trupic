const config = require("../config");
function base() {
  const production = config.production.replace(/\/$/, "");
  if (production && !/^https:\/\//.test(production))
    throw new Error("业务域名需要使用 HTTPS");
  if (production) return production;
  if (wx.getAccountInfoSync().miniProgram.envVersion === "develop")
    return config.development;
  throw new Error("请先配置小程序的 HTTPS 业务域名");
}

const cookieKey = () => "trupic.session:" + base();
function header() {
  const cookie = wx.getStorageSync(cookieKey());
  return cookie ? { Cookie: cookie, "X-Trupic-Native": "1" } : { "X-Trupic-Native": "1" };
}
function persist(response) {
  const headers = response.header || {};
  const field = Object.keys(headers).find(
    (k) => k.toLowerCase() === "set-cookie",
  );
  const value = []
    .concat(response.cookies || [], field ? headers[field] : [])
    .join(", ");
  const match = value.match(/(?:^|,\s*)(trupic_workspace=([^;,\s]*))/);
  if (match) wx.setStorageSync(cookieKey(), match[2] ? match[1] : "");
}
function network(method, options) {
  return new Promise((resolve, reject) =>
    wx[method]({
      ...options,
      header: header(),
      timeout: 120000,
      success(response) {
        persist(response);
        if (response.statusCode >= 200 && response.statusCode < 300)
          return resolve(response);
        let data = response.data;
        try {
          if (Object.prototype.toString.call(data) === "[object ArrayBuffer]") {
            const bytes = new Uint8Array(data, 0, Math.min(data.byteLength, 8192));
            data = decodeURIComponent(Array.from(bytes, (byte) => "%" + byte.toString(16).padStart(2, "0")).join(""));
          }
          if (typeof data === "string") data = JSON.parse(data);
        } catch (_) {}
        reject(
          new Error((data && data.error) || "服务暂时无法完成此操作，请重试"),
        );
      },
      fail: () => reject(new Error("无法连接创作服务，请检查网络和业务域名")),
    }),
  );
}
// Requests and private downloads must share the same signed Flask workspace.
let starting;
let accountChange = Promise.resolve();
async function ready() {
  await accountChange;
  if (wx.getStorageSync(cookieKey())) return;
  if (!starting)
    starting = network("request", { url: base() + "/api/state" })
      .then(() => {
        if (!wx.getStorageSync(cookieKey()))
          throw new Error("工作空间会话未建立，请重试");
      })
      .finally(() => {
        starting = null;
      });
  await starting;
}
async function request(path, method = "GET", data) {
  const send = async () => (await network("request", { url: base() + "/api/" + path, method, data })).data;
  if (
    method === "POST" &&
    [
      "account/register",
      "account/login",
      "account/wechat-login",
      "account/logout",
      "account/revoke-sessions",
      "account/reset-password",
    ].includes(path)
  ) {
    // Finish any guest bootstrap before switching cookies. A cold sign-in needs no guest.
    const result = accountChange.then(async () => {
      if (starting) await starting;
      const response = await send();
      if (path !== "account/register") {
        for (const key of ["trupic.draft", "trupic.quick"]) wx.setStorageSync(key, null);
        Object.assign(getApp().globalData, {
          preview: null, quickPlan: null, handoff: null, agentEntry: null,
          sample: null, showSample: null, quickMode: null,
        });
      }
      return response;
    });
    // Subsequent calls can use the current workspace even if the credentials were rejected.
    accountChange = result.then(() => {}, () => {});
    return result;
  }
  await ready();
  const result = await send();
  // Only the collection pages follow the initial state. Never mix accounts across requests.
  if (path === "state" && method === "GET") {
    while (result.works.length < result.worksTotal || result.assets.length < result.assetsTotal) {
      const page = await request("state?collections=1&worksLimit=100&assetsLimit=100&worksOffset=" +
        result.works.length + "&assetsOffset=" + result.assets.length);
      if (page.workspace !== result.workspace || page.worksTotal !== result.worksTotal ||
          page.assetsTotal !== result.assetsTotal || !(page.works.length + page.assets.length))
        throw new Error("作品或素材已变化，请刷新重试。");
      for (const kind of ["works", "assets"]) {
        const ids = new Set(result[kind].map(row => row.id));
        if (page[kind].some(row => ids.has(row.id))) throw new Error("列表已更新，请刷新重试。");
        result[kind].push(...page[kind]);
      }
    }
  }
  return result;
}
async function upload(path, formData = {}) {
  await ready();
  const res = await network("uploadFile", {
    url: base() + "/api/assets",
    filePath: path,
    formData,
    name: "image",
  });
  return JSON.parse(res.data);
}
async function uploadFilmClip(path) {
  await ready();
  const response = await network("uploadFile", {
    url: base() + "/api/film-clips", filePath: path, name: "video",
    formData: { use: "include-in-film" },
  });
  return JSON.parse(response.data);
}
async function download(path) {
  if (!path.startsWith("/api/")) throw new Error("文件地址无效");
  await ready();
  return (await network("downloadFile", { url: base() + path })).tempFilePath;
}
async function transcribeVoice(filePath, purpose) {
  await ready();
  const response = await network("uploadFile", {
    url: base() + "/api/agent/voice/transcribe",
    filePath,
    name: "audio",
    ...(purpose ? { formData: { purpose } } : {}),
  });
  const data = typeof response.data === "string" ? JSON.parse(response.data) : response.data;
  if (!data || typeof data.text !== "string" || !data.text.trim())
    throw new Error("没有识别到清晰的语音，请再说一次");
  return data.text.trim();
}
async function prepareVoice(text) {
  await ready();
  const response = await network("request", {
    url: base() + "/api/agent/voice/prepare",
    method: "POST",
    data: { text },
  });
  return response.data;
}
async function speakVoice(text) {
  await ready();
  const response = await network("request", {
    url: base() + "/api/agent/voice/speak",
    method: "POST",
    data: { text },
    responseType: "arraybuffer",
  });
  if (!response.data || !response.data.byteLength)
    throw new Error("未收到朗读音频，请重试");
  return response.data;
}
function message(e) {
  wx.showModal({
    title: "搭两把手",
    content: e.message || "请重试",
    showCancel: false,
  });
}
module.exports = { base, request, upload, uploadFilmClip, download, transcribeVoice, prepareVoice, speakVoice, message };
