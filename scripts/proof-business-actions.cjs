// npm run build && node --test scripts/proof-business-actions.cjs
// Use a fresh local database. Never save test data to a configured merchant workspace.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdtempSync, rmSync } = require("node:fs");
const { createServer } = require("node:net");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const puppeteer = require("puppeteer-core");

async function startServer(t) {
  const listener = createServer().listen(0, "127.0.0.1");
  await once(listener, "listening");
  const port = listener.address().port;
  await new Promise((done) => listener.close(done));
  const origin = "http://127.0.0.1:" + port;
  const temp = mkdtempSync(join(tmpdir(), "trupic-business-"));
  const root = resolve(__dirname, "..");
  const server = spawn(
    join(root, ".venv/bin/python"),
    [
      "-c",
      `
from server import app, daily_assistant
daily_assistant._try_model_consult = lambda *a, **k: None
daily_assistant.model.route = lambda *a, **k: None
app.start()
`,
    ],
    {
      cwd: root,
      env: {
        ...process.env,
        PORT: String(port),
        TRUPIC_STAFF_PORT: "0",
        TRUPIC_CONSULT_FREE_DAILY: "80",
        TRUPIC_DATA: temp,
      },
      stdio: "ignore",
    },
  );
  t.after(async () => {
    if (server.exitCode === null && !server.signalCode) {
      const closed = once(server, "exit");
      server.kill();
      await closed;
    }
    rmSync(temp, { recursive: true, force: true });
  });
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(origin + "/api/state")).ok) return origin;
    } catch {}
    await delay(100);
  }
  throw new Error("Flask failed to start");
}

test("跨端待办、24 个经营入口、图片检查和复盘", { timeout: 60000 }, async (t) => {
  const origin = await startServer(t);
  const browser = await puppeteer.launch({
    executablePath:
      process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: true,
    args: ["--disable-sync", "--no-first-run", "--disable-background-networking"],
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const click = async (label, selector = "button") => {
      const handle = await page.waitForFunction(
        (s, name) =>
          Array.from(document.querySelectorAll(s)).find(
            (b) => b.textContent.includes(name) && b.offsetWidth && !b.disabled,
          ),
        {},
        selector,
        label,
      );
      await handle.asElement().click();
      await handle.dispose();
    };
    const credits = () => page.evaluate(async () => (await (await fetch("/api/state")).json()).credits);
    await page.goto(origin + "/");
    await page.waitForSelector(".biz-heading");
    const before = await credits();
    await page.evaluate(async () => {
      const res = await fetch("/api/agent/profile/quick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ industry: "茶叶 / 普洱", businessRole: "store_owner", product: "熟普" }),
      });
      if (!res.ok) throw Error(res.statusText);
    });
    for (const mp of [false, true]) {
      await page.setViewport({ width: mp ? 390 : 1300, height: 844 });
      if (mp) await page.goto(origin + "/#mp");
      await page.reload();
      await click("经营待办", ".biz-heading");
      if (!mp) {
        await click("新增待办");
        await page.type(".biz-editor input", "小周确认周五试穿");
        await click("确认保存");
        await page.waitForSelector(".biz-row");
      } else {
        await click("小周确认", ".biz-row");
        await page.select(".biz-editor label:nth-child(5) select", "已完成");
        await click("确认保存");
        await click("全部及近期结果");
        await page.waitForFunction(() => document.querySelector(".biz-body").innerText.includes("已完成"));
      }
      await click("经营待办", ".biz-heading");
      await page.waitForSelector(".biz-body", { hidden: true });
      for (const [label, kind, group] of [
        ...require("../tests/business-picks.json"),
        ["今日待办", "todo"],
        ["内容获客", "leads"],
        ["帮顾客选", "decision"],
        ["首购到二购", "second"],
        ["空档补位", "slots"],
        ["分段复盘", "review"],
      ]) {
        const n = await page.$$eval(".biz-follow", (els) => els.length);
        const isSales = ["decision", "second"].includes(kind) || ["促成交", "留客户"].includes(group);
        await click(isSales ? "顾客这么问" : "搞个活动");
        if (group) await click(group, ".biz-groups button");
        const response = page.waitForResponse(
          (r) => r.url().endsWith("/api/agent/consult") && r.request().method() === "POST",
        );
        await click(label, "button.da-pick-chip");
        const res = await (await response).json();
        assert.equal(res.card.businessAction.kind, kind);
        await page.waitForFunction((k) => document.querySelectorAll(".biz-follow").length === k, {}, n + 1);
        const overflow = await page.evaluate(() =>
          Math.max(
            document.documentElement.scrollWidth - innerWidth,
            ...Array.from(document.querySelectorAll(".biz-follow,.biz-script,.biz-desk")).map(
              (x) => x.scrollWidth - x.clientWidth,
            ),
          ),
        );
        assert.ok(overflow < 3, label + " overflow");
        if (kind === "storefront" || kind === "deal_page") {
          const photoResp = page.waitForResponse(
            (r) => r.url().endsWith("/api/agent/consult/screenshot") && r.request().method() === "POST",
          );
          const file = (await page.$$('.biz-follow input[type="file"]')).at(-1);
          await file.uploadFile(resolve(__dirname, "../miniprogram/images/assistant-mark.png"));
          const imageCard = (await (await photoResp).json()).card.businessAction;
          assert.equal(imageCard.kind, kind);
          assert.ok(imageCard.checks[0].includes("未能读清"));
          await page.waitForFunction(
            (k) => document.querySelectorAll(".biz-follow").length === k,
            {},
            n + 2,
          );
        }
        if (kind === "shift") {
          const title = res.card.businessAction.drafts[0].title;
          const idea = (await page.$$(".biz-follow .biz-idea")).at(-1);
          await idea.click();
          await page.waitForSelector(".biz-editor input");
          assert.equal(await page.$eval(".biz-editor input", (el) => el.value), title);
          const saved = page.waitForResponse(
            (r) => r.url().endsWith("/api/agent/business-todos") && r.request().method() === "POST",
          );
          await click("确认保存", ".biz-editor button");
          const board = await (await saved).json();
          assert.equal(board.items.filter((item) => item.title === title).length, mp ? 2 : 1);
          await page.waitForSelector(".biz-editor", { hidden: true });
        }
        if (kind === "redemption") {
          await (await page.$$(".biz-follow textarea")).at(-1).type("售出100张，已核销20张，退款5张");
          await (await page.$$(".biz-follow>button")).at(-1).click();
          await page.waitForFunction(
            (k) =>
              document.querySelectorAll(".biz-follow").length === k &&
              [...document.querySelectorAll(".biz-results")].at(-1).innerText.includes("21.05%"),
            {},
            n + 2,
          );
        }
      }
      await (
        await page.$$(".biz-follow textarea")
      )
        .at(-1)
        .type("咨询40人，预约15人，到店10人，成交6单，花了300元");
      const n = await page.$$eval(".biz-follow", (els) => els.length);
      await (await page.$$(".biz-follow>button")).at(-1).click();
      await page.waitForFunction(
        (count) =>
          document.querySelectorAll(".biz-follow").length > count &&
          document.body.innerText.includes("37.5%"),
        {},
        n,
      );
      assert.match(await page.evaluate(() => document.body.innerText), /66.7%/);
    }
    assert.equal(await credits(), before);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
