// node --test tests/miniprogram-delivery-ui.cjs
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const { createElement } = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

const copy = { title: "今日茶席", dealLine: "满100元减20元 · 仅周五，不与其他优惠同享" };
const items = [
  { job: "one", label: "配文", state: "complete", cost: 1, kind: "copy", text: "今日茶席" },
  { job: "two", label: "海报", state: "failed", cost: 4 },
];

test("网页与小程序预览的候选和定稿显示活动条件，重试只显示失败项费用", async t => {
  const { createServer } = await import("vite");
  const server = await createServer({
    root: join(__dirname, ".."), configFile: false, optimizeDeps: { noDiscovery: true },
    server: { middlewareMode: true, ws: false, watch: null },
  });
  t.after(() => server.close());
  const { default: AgentTask } = await server.ssrLoadModule("/src/AgentTask.jsx");
  const { default: CopyChoices } = await server.ssrLoadModule("/src/CopyChoices.jsx");
  const render = (component, props) => renderToStaticMarkup(createElement(component, props)).replace(/<[^>]+>/g, "");
  const chat = fields => render(AgentTask, { task: { kind: "poster", cost: 5, deliveries: ["海报", "配文"], ...fields } });
  for (const text of [
    render(CopyChoices, { recipeChoice: { ...copy, token: "first" } }),
    chat({ status: "waiting_copy", options: [copy] }),
    chat({ status: "quoted", locked: copy }),
  ]) assert.ok(text.includes("活动信息 · " + copy.dealLine), text);
  assert.match(chat({ status: "quoted", locked: copy }), /已定文案.*刷新报价 · 不扣积分/s);
  const failed = chat({ status: "failed", items });
  assert.deepEqual(failed.match(/重试此项 · 预占 \d+ 积分/g), ["重试此项 · 预占 4 积分"]);
  assert.match(chat({ status: "failed", items: [{ ...items[1], cost: 0 }] }), /重试此项 · 不扣积分/);
});

function nativePage(name, request, copy) {
  let page;
  const filename = join(__dirname, "../miniprogram/pages", name, name + ".js");
  vm.runInNewContext(readFileSync(filename, "utf8"), {
    Page: value => { page = value; },
    getApp: () => ({ globalData: {} }),
    require: path => path.endsWith("/api") ? { request } : { copy },
    wx: { setStorageSync() {} }, setTimeout() {}, clearTimeout() {},
  }, { filename });
  page.setData = patch => Object.assign(page.data, patch);
  page.visible = true;
  return page;
}

test("原生对话和进度页只重试选中的失败项，双击不重复提交", async () => {
  for (const name of ["agent", "run"]) {
    const requests = [];
    const chat = { id: "chat", messages: [{ task: "task", seq: 1 }], tasks: [{ id: "task", items }] };
    const page = nativePage(name, async (path, method = "GET") => {
      requests.push(method + " " + path);
      if (method === "GET") return name === "agent" ? chat : { items };
    });
    page.onLoad({ run: "run" });
    if (name === "agent") page.display(chat);
    else page.setData({ items });
    const retry = job => page[name === "agent" ? "retryItem" : "retry"]({ currentTarget: { dataset: { job } } });
    await retry("one");
    await retry("unknown");
    await Promise.all([retry("two"), retry("two")]);
    assert.deepEqual(requests, ["POST jobs/two/retry", "GET " +
      (name === "agent" ? "agent/conversations/chat" : "creations/run")]);
  }
});

test("原生结果页读取失败只刷新，制作失败按单项费用重试，复制含完整条件", async () => {
  const requests = [];
  const result = nativePage("result", async (path, method = "GET") => {
    requests.push(method + " " + path);
    if (requests.length === 1) throw new Error("网络中断");
    return { state: "failed", cost: 4 };
  }, text => text);
  result.onLoad({ job: "two" });
  await result.onShow();
  assert.equal(result.data.state, "error");
  await result.retry();
  await result.refresh();
  assert.deepEqual(requests, ["GET jobs/two", "GET jobs/two"]);
  assert.equal(result.data.retryCost, 4);
  await result.retry();
  assert.deepEqual(requests.slice(2), ["POST jobs/two/retry", "GET jobs/two"]);
  result.setData({ version: copy });
  assert.equal(result.copy(), copy.title + "\n\n" + copy.dealLine);
});
