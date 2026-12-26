// npm run build && node --test scripts/proof-merchant-day.cjs
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdtempSync, rmSync, mkdirSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");
const { createInterface } = require("node:readline");
const puppeteer = require("puppeteer-core");

async function startServer(t) {
  const data = mkdtempSync(join(tmpdir(), "trupic-day-"));
  const root = resolve(__dirname, "..");
  // Bind an ephemeral local port. No background jobs, model calls or merchant data.
  const server = spawn(join(root, ".venv/bin/python"), ["-c", `
from werkzeug.serving import make_server
from server.app import app
from server import daily_assistant
daily_assistant._try_model_consult = lambda *a, **k: None
daily_assistant.model.route = lambda *a, **k: dict(provider="local-rules",url="",key="",model="")
server = make_server("127.0.0.1", 0, app, threaded=True)
print(server.server_port, flush=True)
server.serve_forever()
`], { cwd: root, env: { ...process.env, TRUPIC_DATA: data, TRUPIC_USAGE_MODE: "test" } });
  server.stderr.resume();
  t.after(async () => {
    if (server.exitCode === null && server.signalCode === null) {
      const exit = once(server, "exit");
      server.kill();
      await exit;
    }
    rmSync(data, { recursive: true, force: true });
  });
  for await (const line of createInterface({ input: server.stdout })) {
    if (/^\d+$/.test(line)) return "http://127.0.0.1:" + line;
  }
  throw Error("测试服务未启动");
}

test("商家今天先做一件事 · Web 与小程序预览共用进度", { timeout: 60000 }, async t => {
  const origin = await startServer(t);
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: true,
    args: ["--disable-sync", "--no-first-run", "--disable-background-networking"],
  });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(6500);
  await page.browserContext().overridePermissions(origin, ["clipboard-read", "clipboard-write"]);
  const errors = [], actions = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => {
    if (r.url() === origin + "/api/agent/today") actions.push(JSON.parse(r.postData()).action);
  });
  const wait = selector => page.waitForSelector(selector, { visible: true });
  async function click(selector) {
    const button = await wait(selector + ":not(:disabled)");
    await button.evaluate(el => el.scrollIntoView({ block: "center", behavior: "instant" }));
    await button.click();
  }
  const value = selector => page.$eval(selector, el => el.value);
  const label = selector => page.$eval(selector, el => el.innerText);
  const capture = async name => {
    if (!process.env.TRUPIC_PROOF_DIR) return;
    mkdirSync(process.env.TRUPIC_PROOF_DIR, { recursive: true });
    await page.evaluate(() => document.fonts.ready);
    await page.evaluate(() => Promise.all(document.getAnimations().filter(a => a.effect.getComputedTiming().endTime < 1200)
      .map(a => a.finished.catch(() => {}))));
    await page.waitForSelector(".toast", { hidden: true });
    await page.screenshot({ path: join(process.env.TRUPIC_PROOF_DIR, name + ".png") });
  };
  const budget = () => page.evaluate(async () => [
    (await (await fetch("/api/state")).json()).credits,
    (await (await fetch("/api/agent")).json()).consultQuota.used,
  ]);
  async function choose(kind) {
    await click(".today-exchange");
    await click('.today-choices [data-kind="' + kind + '"]');
    await wait('.today-action[data-kind="' + kind + '"]');
  }

  await page.setViewport({ width: 390, height: 844 });
  await page.goto(origin);
  await wait(".da-role-card");
  assert.deepEqual(actions, []);
  await click(".da-onboard-head button");
  await wait(".today-title");
  await page.evaluate(async () => {
    const res = await fetch("/api/agent/profile/quick", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ industry: "茶叶 / 普洱", businessRole: "store_owner", product: "熟普" }),
    });
    if (!res.ok) throw Error(res.statusText);
  });
  const before = await budget();
  // A background tab must not manufacture a visit, including after midnight.
  const foreground = await browser.newPage();
  await foreground.bringToFront();
  const count = actions.length;
  await page.reload({ waitUntil: "networkidle0" });
  assert.equal(await page.evaluate(() => document.hidden), true);
  assert.equal(actions.length, count);
  await page.bringToFront();
  await wait(".today-title");
  await foreground.close();
  for (const mp of [false, true]) {
    if (mp) await page.goto(origin + "/#mp");
    await page.setViewport({ width: 320, height: 650 });
    await page.evaluate(() => localStorage.setItem("trupic.largeText", "1"));
    await page.reload();
    await wait(".today-title");
    await wait(".role-copy-edit");
    const checkType = async large => {
      const layout = await page.evaluate(async () => {
        await document.fonts.ready;
        const size = selector => parseFloat(getComputedStyle(document.querySelector(selector)).fontSize);
        const tabs = [...document.querySelectorAll(".role-tabs button")];
        const home = document.querySelector(".role-home");
        return {
          title: size(".today-title"), topic: size(".role-lead h2"), body: size(".role-copy-edit"),
          hint: size(".role-copy-controls span"), cost: size(".role-actions small"),
          rows: new Set(tabs.map(b => b.offsetTop)).size, overflow: home.scrollWidth > home.clientWidth,
        };
      });
      assert.ok(layout.title > layout.topic && layout.topic > layout.body, "今日事项、配文标题和正文层次分明");
      assert.ok(layout.body >= (large ? 18 : 16) && Math.min(layout.hint, layout.cost) >= (large ? 16 : 14),
        "大字模式覆盖正文、复制提示和咨询费用");
      assert.equal(layout.rows, 1, "三个场景在窄屏仍能排在一行");
      assert.equal(layout.overflow, false);
    };
    await checkType(true);
    await capture(mp ? "preview-large" : "web-large");
    await page.evaluate(() => localStorage.removeItem("trupic.largeText"));
    await page.setViewport({ width: 390, height: 844 });
    await page.reload();
    await wait('.today-action[data-kind="invite"][data-done="false"]');
    await wait(".da-rec-copy");
    await capture(mp ? "preview" : "web");
    await checkType(false);
    assert.ok(await page.$eval(".da-rec-copy", el => {
      const { x, y, width, height } = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(x + width / 2, y + height / 2));
    }), "首屏能直接点复制");

    await page.$eval(".role-copy-edit", el => el.select());
    await page.type(".role-copy-edit", "今天来试试熟普吗？");
    await click(".da-rec-copy");
    await page.waitForFunction(() => document.querySelector(".da-rec-copy").textContent === "已复制");
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "今天来试试熟普吗？");
    assert.ok(!actions.includes("complete"), "复制不计办完");
    await choose("return");
    assert.equal(await label(".role-tabs [aria-pressed=true]"), "老客复购");
    await choose("invite");
    assert.equal(await value(".role-copy-edit"), "今天来试试熟普吗？");

    await choose("profit");
    const input = mp ? ".mp-bottom-dock input[type=text]" : ".pa-bottom-dock textarea";
    await click(".today-prepare");
    await wait(input + ":focus");
    assert.match(await value(input), /售价/);
    await page.type(input, "我的草稿");
    const draft = await value(input);
    await click(".today-prepare");
    assert.equal(await value(input), draft);
    await choose("invite");
    assert.ok(await page.$(".today-complete"), "预填不计办完");
  }
  await click(".today-complete");
  await wait('.today-action[data-done=true]');
  assert.match(await label(".today-head"), /今日已办 1 件/);
  assert.equal(await page.$(".today-results"), null);
  await click(".today-record");
  await click(".today-results [data-feedback=inquiry]");
  await wait('.today-results [data-feedback=inquiry][aria-pressed=true]');
  await click(".today-results [data-feedback=inquiry]");
  await wait('.today-results [data-feedback=inquiry][aria-pressed=false]');
  await click(".today-results [data-feedback=order]");
  await wait('.today-results [data-feedback=order][aria-pressed=true]');
  await capture("result");

  await page.setViewport({ width: 1300, height: 844 });
  await page.goto(origin);
  await page.reload();
  await wait(".today-record");
  assert.match(await label(".today-record"), /有成交/);
  await click(".today-undo");
  await wait(".today-complete");
  assert.doesNotMatch(await label(".today-head"), /今日已办/);
  await capture("desktop");
  // Another client switches the task. An old confirmation must never complete the new one.
  await page.evaluate(async () => {
    const { workspace } = await (await fetch("/api/agent")).json();
    const post = async values => {
      const res = await fetch("/api/agent/today", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace, ...values }) });
      if (!res.ok) throw Error(res.statusText);
      return res.json();
    };
    const { day, version, focus } = await post({ action: "open" });
    await post({ action: "choose", day, version, key: focus.key, kind: "profit" });
  });
  const conflict = page.waitForResponse(r => r.url() === origin + "/api/agent/today" && r.status() === 409);
  await click(".today-complete");
  await conflict;
  await wait('.today-action[data-kind="profit"][data-done=false]');
  assert.doesNotMatch(await label(".today-head"), /今日已办/);
  await choose("invite");
  await click(".today-complete");
  await wait(".today-record");
  await choose("post");
  await click(".today-review");
  await click(".today-results [data-feedback=visit]");
  await wait('.today-results [data-feedback=visit][aria-pressed=true]');
  assert.match(await label(".today-review"), /有人到店/);

  await click(".biz-add");
  await wait(".biz-editor input");
  await page.type(".biz-editor input", "核对试泡时间");
  await click(".biz-save");
  await wait(".today-edit");
  assert.equal(await label(".today-title"), "核对试泡时间");
  await click(".today-edit");
  await wait(".biz-editor input");
  assert.equal(await value(".biz-editor input"), "核对试泡时间");
  await page.type(".biz-editor input", "草稿");
  await wait(".today-complete:disabled");
  assert.match(await value(".biz-editor input"), /草稿/);
  await click(".biz-editor .biz-tools button:nth-child(2)");
  await click(".today-complete");
  await wait(".today-record");
  assert.match(await label(".today-head"), /今日已办 2 件/);
  assert.equal(await page.$(".biz-row"), null);
  await click(".today-undo");
  await wait(".today-edit");
  assert.match(await label(".biz-row"), /核对试泡时间/);
  await click(".today-edit");
  await wait(".biz-editor select[aria-label=进度]");
  await page.select(".biz-editor select[aria-label=进度]", "已完成");
  await click(".biz-save");
  await wait(".today-record");
  assert.match(await label(".today-head"), /今日已办 2 件/);

  // A future item isn't in the homepage rows. Completing and deleting it still affect today's total.
  await click(".biz-body > .biz-tools button:first-child");
  await page.type(".biz-editor input", "提前备货");
  await page.$eval(".biz-editor input[type=datetime-local]", input => {
    input.stepUp(24 * 60);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(".biz-save");
  await wait(".biz-body > .biz-tools");
  assert.equal(await page.$(".biz-row"), null);
  await click(".biz-body > .biz-tools button:nth-child(2)");
  await click(".biz-row");
  assert.equal(await value(".biz-editor input"), "提前备货");
  await page.select(".biz-editor select[aria-label=进度]", "已完成");
  await click(".biz-save");
  await page.waitForFunction(() => document.querySelector(".today-head")?.innerText.includes("今日已办 3 件"));
  await click(".biz-row");
  page.once("dialog", d => d.accept());
  await click(".biz-editor .biz-tools button:last-child");
  await page.waitForFunction(() => document.querySelector(".today-head")?.innerText.includes("今日已办 2 件"));
  assert.deepEqual(await budget(), before);
  assert.deepEqual(errors, []);
});
