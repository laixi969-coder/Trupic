// node --test tests/miniprogram-today.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const { mkdtempSync, readFileSync, existsSync, rmSync } = require("node:fs");
const { join, resolve, dirname } = require("node:path");
const { tmpdir } = require("node:os");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { spawn, execFileSync } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");
const vm = require("node:vm");

const root = resolve(__dirname, "..");
const mini = join(root, "miniprogram");
const click = dataset => ({ currentTarget: { dataset } });
const input = value => ({ detail: { value } });
async function until(check) {
  for (let i = 0; i < 150 && !check(); i++) await delay(20);
  assert.ok(check(), check.toString());
}

// Keep one real Flask workspace, with no network listener or paid asset generation.
function fixture(t) {
  const dir = mkdtempSync(join(tmpdir(), "trupic-native-today-"));
  const server = spawn(join(root, ".venv/bin/python"), ["-u", "-c", `
import json, sys
from server import app, daily_assistant
daily_assistant.schedule_industry_assets = lambda *args: None
client = app.app.test_client()
for line in sys.stdin:
    path, method, data = json.loads(line)
    response = client.open('/api/'+path, method=method, json=data, headers={'X-Trupic-Native':'1'})
    print(json.dumps([response.status_code, response.json]))
`], { cwd: root, env: { ...process.env, TRUPIC_DATA: dir }, stdio: ["pipe", "pipe", "inherit"] });
  const replies = createInterface({ input: server.stdout })[Symbol.asyncIterator]();
  t.after(async () => {
    if (server.exitCode === null) {
      const closed = once(server, "exit");
      server.stdin.end();
      await closed;
    }
    rmSync(dir, { recursive: true, force: true });
  });
  return async (path, method = "GET", data) => {
    server.stdin.write(JSON.stringify([path, method, data]) + "\n");
    const [status, body] = JSON.parse((await replies.next()).value);
    if (status !== 200) throw Error(path + " " + status + " " + body.error);
    return body;
  };
}

function native(t, request, clock = Date) {
  const calls = [], clipboard = [], toasts = [];
  let home, desk;
  const wx = {
    getStorageSync() {}, setStorageSync() {},
    showToast: o => toasts.push(o.title),
    setClipboardData(o) { clipboard.push(o.data); o.success(); },
  };
  function setData(patch, callback) {
    for (const [key, value] of Object.entries(patch)) {
      const parts = key.split("."), prop = parts.pop();
      parts.reduce((object, part) => object[part], this.data)[prop] = value;
    }
    if (this === home && "businessTodos" in patch) desk.data.summary = patch.businessTodos;
    callback?.();
  }
  const context = vm.createContext({
    wx, Date: clock, setTimeout, clearTimeout, console, getApp: () => ({ globalData: {} }),
    Page: p => { home = { ...p, setData, selectComponent: () => desk }; },
    Component: c => {
      desk = { ...c.methods, data: c.data, setData, triggerEvent(name, detail) {
        if (name === "editing") home.homeDeskState({ detail });
        if (name === "changed") home.updateBusinessTodos({ detail });
      }};
    },
  });
  const cache = new Map([[join(mini, "lib/api.js"), { request(path, method, data) {
    calls.push({ path, method, ...data });
    return request(path, method, data);
  } }]]);
  function load(file) {
    if (cache.has(file)) return cache.get(file);
    const mod = { exports: {} };
    const fn = vm.runInContext("(function(module,require){" + readFileSync(file, "utf8") + "\n})", context, { filename: file });
    fn(mod, id => load(resolve(dirname(file), id + ".js")));
    cache.set(file, mod.exports);
    return mod.exports;
  }
  load(join(mini, "pages/home/home.js"));
  load(join(mini, "components/business-desk/business-desk.js"));
  home.onLoad();
  t.after(() => home.onUnload());
  return { home, desk, clipboard, calls, toasts };
}

// Render the actual WXML where the developer tools are installed. Else run identical handlers directly.
const compiler = process.env.TRUPIC_WCC_DIR ||
  "/Applications/wechatwebdevtools.app/Contents/Resources/app.asar.unpacked/node_modules/wcc-exec";
function todayButtons() {
  const page = "./pages/home/home";
  const compile = (name, ext) => execFileSync(join(compiler, name), [page + "." + ext], { cwd: mini, encoding: "utf8" });
  compile("wcsc", "wxss");
  const ctx = { window: {}, console };
  vm.runInNewContext(compile("wcc", "wxml"), ctx);
  const render = ctx.$gwx(page + ".wxml");
  function buttons(node) {
    return node.tag === "wx-button" ? [node.attr] : (node.children || []).flatMap(buttons);
  }
  return data => buttons(render(data, {}));
}

test("微信首页明确确认才记完成，能补记、撤销，待办与今日事项双向同步", { timeout: 20000 }, async t => {
  const request = fixture(t);
  const { home, desk, clipboard, calls } = native(t, request);
  const buttons = existsSync(join(compiler, "wcc")) ? todayButtons() : null;
  const tap = (handler, dataset) => {
    if (buttons) {
      const button = buttons(home.data).find(b => b.bindtap === handler &&
        Object.entries(dataset).every(([k,v]) => b["data-" + k] === v));
      assert.ok(button && !button.disabled, handler + JSON.stringify(dataset));
    }
    return home[handler](click(dataset));
  };
  const today = () => home.data.homeToday;
  const focus = () => today()?.focus;
  const panel = panel => tap("toggleTodayPanel", { panel });
  const act = (action, extra) => tap("syncToday", { key: focus().key, action, ...extra });
  const choose = kind => { panel("choices"); return act("choose", { kind }); };
  await home.onShow();
  assert.ok(home.data.homeNeedsOnboarding);
  assert.ok(!calls.some(c => c.path === "agent/today"));
  await home.homeSkipOnboarding();
  await until(() => focus());
  assert.equal(today().completedCount, 0);
  home.homeToggleProfile();
  home.homePickRole(click({ id: "store_owner" }));
  await home.homePickIndustry(click({ label: "茶叶 / 普洱" }));
  await until(() => focus()?.kind === "invite");
  const quota = home.data.homeConsultQuota.remaining;
  await choose("return");
  assert.equal(home.data.homeLeadRec.tab, "老客复购");
  home.homeEditRec(input("新茶喝得怎么样？"));
  await home.homeCopyRec(click({ text: home.data.homeRecText }));
  assert.equal(clipboard[0], "新茶喝得怎么样？");
  await choose("profit");
  const prompt = () => tap("startToday", { key: focus().key });
  home.homeInput(input("已有草稿"));
  prompt();
  assert.equal(home.data.homeText, "已有草稿");
  home.homeInput(input(""));
  prompt();
  assert.equal(home.data.homeText, focus().prompt);
  assert.equal(home.data.homeDraftFocus, true);
  assert.equal(today().completedCount, 0);
  await choose("return");
  assert.equal(home.data.homeRecText, "新茶喝得怎么样？");
  const first = act("complete");
  await home.syncToday(click({ action: "complete", key: focus().key }));
  await first;
  assert.equal(calls.filter(c => c.action === "complete").length, 1);
  assert.equal(today().completedCount, 1);
  assert.ok(focus().done);
  panel("feedback");
  await act("feedback", { feedback: "order" });
  assert.equal(focus().feedback, "order");
  panel("feedback");
  await act("feedback", { feedback: "" });
  assert.equal(focus().feedback, "");
  await act("undo");
  assert.equal(today().completedCount, 0);
  await act("complete");
  await choose("post");
  assert.equal(home.data.homeLeadRec.id, home.data.homeRecommendations[2].id);
  panel("review");
  await act("feedback", { key: today().review.key, feedback: "visit" });
  assert.equal(today().review.feedback, "visit");
  assert.equal((await request("agent")).consultQuota.remaining, quota);

  await desk.idea(click({}));
  desk.input({ ...click({ key: "title" }), ...input("核对试穿时间") });
  await desk.save();
  await until(() => focus()?.kind === "todo");
  assert.equal(today().choices.length, 0);
  await tap("startToday", { key: focus().key });
  assert.equal(desk.data.draft.title, "核对试穿时间");
  await desk.cancel();
  await act("complete");
  assert.equal(home.data.businessTodos.dueCount, 0);
  assert.equal(desk.data.rows.length, 0);
  assert.equal(today().completedCount, 2);
  await act("undo");
  assert.equal(home.data.businessTodos.dueCount, 1);
  assert.equal(desk.data.rows[0].title, "核对试穿时间");
  assert.equal(today().completedCount, 1);
  home.onHide();
  await home.onShow();
  await until(() => focus()?.kind === "todo");
  assert.equal(home.data.homeRecText, home.data.homeRecommendations[2].copyText);

  // Another device edits the obligation before the merchant confirms the old text.
  const title = "核对取货时间";
  await request("agent/business-todos", "POST", {
    ...home.data.businessTodos.top[0], workspace: home.workspace, title,
  });
  await act("complete");
  await until(() => focus()?.title === title && desk.data.rows[0]?.title === title);
  assert.equal(today().completedCount, 1);
  assert.ok(!focus().done);
  await tap("startToday", { key: focus().key });
  desk.input({ ...click({ key: "status" }), ...input("已完成") });
  await desk.save();
  await until(() => focus()?.done);
  assert.equal(today().completedCount, 2);
  assert.equal(home.data.businessTodos.dueCount, 0);
});

test("微信首页按北京时间换日，不重复提交超时操作，也不显示另一家店的结果", async t => {
  let now = Date.parse("2026-11-30T15:59:59Z");
  class Clock extends Date { static now() { return now; } }
  let workspace = "A", enabled = false, done = false, hold = null, failHome = false;
  let releaseSearch;
  const day = () => new Date(now + 8 * 3600000).toISOString().slice(0, 10);
  const request = async (path, method, payload) => {
    if (path === "moments/price") return { personalAgent: true, workspace };
    if (path.startsWith("agent?q=")) return new Promise(resolve => { releaseSearch = resolve; });
    if (path === "agent") {
      if (failHome) throw Error("offline");
      return {
        workspace, businessTodos: enabled ? { workspace, clock: day() + "T00:00", top: [] } : null,
        recommendations: ["一", "二", "三"].map(id => ({ id, homeKey: id, copyText: workspace + id })),
        conversations: [{ title: workspace + "店的对话" }], shopName: workspace + "店",
      };
    }
    assert.equal(path, "agent/today");
    if (payload.action === "complete") {
      done = true; // The server committed before the reply was lost.
      throw Error("timeout");
    }
    const state = { workspace, day: day(), version: day() + done, completedCount: Number(done),
      focus: { title: workspace, key: day() + "-post", done, recIndex: 2 }, choices: [], feedbackOptions: [] };
    if (hold) await hold;
    return state;
  };
  const { home, calls } = native(t, request, Clock);
  await home.onShow();
  assert.equal(home.data.homeToday, null);
  assert.ok(!calls.some(c => c.path === "agent/today"));
  enabled = true;
  let release;
  hold = new Promise(resolve => { release = resolve; });
  await home.loadHomePending();
  home.homeSelectRec(click({ id: "二" }));
  home.homeEditRec(input("手改文案"));
  release();
  hold = null;
  await until(() => home.data.homeToday);
  assert.equal(home.data.homeRecText, "手改文案");

  const complete = () => home.syncToday(click({ action: "complete", key: home.data.homeToday.focus.key }));
  await complete();
  assert.equal(home.data.homeToday.completedCount, 1);
  assert.equal(calls.filter(c => c.action === "complete").length, 1);
  assert.equal(calls.at(-1).action, "open");
  assert.equal(home.data.homeRecText, "手改文案");

  hold = new Promise(resolve => { release = resolve; });
  const late = home.syncToday();
  now += 2000;
  done = false;
  release();
  hold = null;
  await late;
  assert.equal(home.data.homeToday.day, "2026-12-01");
  assert.equal(home.data.homeToday.completedCount, 0);

  home.homeHistorySearchInput(input("对话"));
  await until(() => releaseSearch);
  hold = new Promise(resolve => { release = resolve; });
  const lateToday = home.syncToday();
  home.onHide();
  workspace = "B";
  failHome = true;
  await home.onShow();
  assert.equal(home.data.homeHistoryQuery, "");
  home.homeHistorySearchInput(input("对话"));
  releaseSearch({ workspace: "A", conversations: [{ title: "旧店搜索结果" }] });
  release();
  await lateToday;
  assert.equal(home.data.homePendingState, "error");
  assert.equal(home.data.homeToday, null);
  assert.ok(!home.data.homeHistoryGroups.length && !home.data.homeConversations.length);
  assert.ok(!home.data.homeRecommendations.length && !home.data.homeShopName);
  assert.equal(home.data.businessTodos, null);
  assert.equal(home.data.homeRecText, "");
  assert.equal(home.data.homeText, "");
});
