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

test("跨端待办、24 个经营入口、图片检查、复盘、排期、对练和发布前检查", { timeout: 90000 }, async (t) => {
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

      // Keep the first step visible, even in a long thread on a narrow screen.
      const latest = async () => (await page.$$(".biz-practice")).at(-1);
      const practiceClick = async (text) => {
        const buttons = await (await latest()).$$("button");
        const labels = await Promise.all(buttons.map((b) => b.evaluate((el) => el.textContent)));
        assert.ok(labels.includes(text), labels.join(", "));
        await buttons[labels.indexOf(text)].click();
      };
      const change = async (label) => {
        const result = page.waitForResponse((r) => r.url().endsWith("/api/agent/business-practice"));
        await practiceClick(label);
        const response = await result;
        assert.ok(response.ok(), String(response.status()));
        const { card } = await response.json();
        await page.waitForFunction(
          (rev) => [...document.querySelectorAll(".biz-practice")].at(-1)?.dataset.revision === String(rev),
          {},
          card.practice.revision,
        );
        return card;
      };
      const next = async (pick) => {
        const count = (await page.$$(".biz-practice")).length;
        await pick();
        await page.waitForFunction((n) => document.querySelectorAll(".biz-practice").length > n, {}, count);
        await page.waitForFunction(() => {
          const node = [...document.querySelectorAll(".biz-practice")].at(-1);
          const box = node.querySelector("textarea, .practice-save")?.getBoundingClientRect();
          const dock = document
            .querySelector(".mp-scenario-strip, .pa-scenario-strip")
            ?.getBoundingClientRect();
          return (
            box &&
            box.top > 0 &&
            box.bottom <= (dock?.top || innerHeight) &&
            node.scrollWidth <= node.clientWidth + 1
          );
        });
      };
      await click("搞个活动");
      await click("更多问题", ".da-pick-chip");
      await page.waitForSelector(".da-pick-chip[aria-expanded=true]");
      await click("收起", ".da-pick-chip");
      await next(() => click("生意日历", ".da-pick-chip"));
      assert.equal(await (await latest()).$("select"), null);
      await practiceClick("改日期或目标");
      const [day, goal] = await (await latest()).$$("select");
      const date = await day.evaluate((e) => e.options[8].value);
      await day.select(date);
      await goal.select("复购");
      const updated = await change("更新排期");
      assert.equal(updated.practice.date, date);
      assert.equal(updated.practice.goal, "复购");
      assert.ok((await change("把这 3 项加入待办")).practice.saved);
      await practiceClick("查看预热文案和物料");
      assert.ok((await (await latest()).evaluate((e) => e.innerText)).includes("复制预告"));
      const audited = (await page.$$(".audit-text")).length;
      await practiceClick("检查配文 · 1 次咨询");
      await page.waitForFunction((n) => document.querySelectorAll(".audit-text").length > n, {}, audited);
      assert.equal(
        await (await latest()).$eval(".audit-text", (el) => el.textContent),
        updated.shareTemplate,
      );
      assert.match(await (await latest()).evaluate((el) => el.innerText), /朋友圈/);

      await click("顾客这么问");
      if (mp) {
        await page.waitForSelector(".da-pick-chip[aria-expanded=false]");
        const clipped = await page.$eval(
          ".mp-dock-tray .da-quick-chips",
          (tray) => tray.scrollHeight - tray.clientHeight,
        );
        assert.ok(clipped <= 1, "常用问题的最后一行应可直接看到");
      }
      await next(() => click("发布前检查", ".da-pick-chip"));
      const auditBox = await latest();
      await (await auditBox.$("select")).select("小红书");
      const raw = "全网最好的熟普，原价100元，八折，现价70元，加微信下单。";
      await (await auditBox.$("textarea")).type(raw);
      const auditedCard = await change("检查文案");
      assert.equal(auditedCard.practice.channel, "小红书");
      assert.equal(await (await latest()).$eval("mark.audit-edit", (el) => el.textContent), "全网最好的");
      assert.doesNotMatch(await (await latest()).evaluate((el) => el.innerText), /复制文案/);
      assert.equal((await (await latest()).$$(".audit-issue")).length, 2);
      await practiceClick("再看 3 项（含折扣数字）");
      assert.match(await (await latest()).evaluate((el) => el.innerText), /80.00/);
      await practiceClick("用建议稿修改");
      const revisionBox = await (await latest()).$("textarea");
      assert.equal(await revisionBox.evaluate((el) => el.value), raw.replace("全网最好的", ""));
      await revisionBox.evaluate((el) => el.select());
      await page.keyboard.type("今天全店熟普打八折，每人限购两饼。");
      assert.equal((await change("再检查")).practice.report.issues.length, 0);
      await practiceClick("对照原稿");
      const resultText = await (await latest()).evaluate((el) => el.innerText);
      assert.ok(resultText.includes(raw) && resultText.includes("复制文案"));
      await practiceClick("修改或换平台");
      await (await (await latest()).$("select")).select("线下海报");
      assert.equal((await change("再检查")).practice.channel, "线下海报");

      await click("顾客这么问");
      await next(() => click("模拟对练", ".da-pick-chip"));
      assert.equal(await (await latest()).$(".practice-note"), null);
      await practiceClick("看示范");
      assert.match(await (await latest()).evaluate((e) => e.innerText), /读给我听/);
      await practiceClick("收起示范");
      const field = await (await latest()).$("textarea");
      await field.type("网上都是假货");
      assert.ok((await change("看看怎么改")).practice.feedback.warning);
      await field.evaluate((el) => el.select());
      await page.keyboard.type("理解您想比较，方便一起看看规格和费用吗？");
      assert.equal((await change("再练一次")).practice.feedback.score, 3);
      await practiceClick("换个场景练");
      await next(() => practiceClick("生气要退款"));
      assert.match(await (await latest()).evaluate((e) => e.innerText), /全额退/);
    }
    // Check primary targets and page overflow in large text on a phone-sized screen.
    await page.evaluate(() => localStorage.setItem("trupic.largeText", "1"));
    for (const path of ["/#mp", "/"]) {
      await page.goto(origin + path);
      await page.reload();
      await page.waitForSelector(path === "/" ? 'html[data-large-text="1"]' : ".mp-large-text");
      for (const [entry, pick, target] of [
        ["搞个活动", "生意日历", ".practice-save"],
        ["顾客这么问", "模拟对练", "textarea"],
        ["顾客这么问", "发布前检查", ".copy-audit textarea"],
      ]) {
        await click(entry);
        const beforeCount = (await page.$$(".biz-practice")).length;
        await click(pick, ".da-pick-chip");
        await page.waitForFunction(
          (n, selector) => {
            const cards = document.querySelectorAll(".biz-practice");
            return cards.length > n && cards[cards.length - 1].querySelector(selector);
          },
          {},
          beforeCount,
          target,
        );
        const metrics = await page.evaluate(() => {
          const card = [...document.querySelectorAll(".biz-practice")].at(-1);
          return {
            height: card.querySelector(".da-primary-btn").getBoundingClientRect().height,
            page: document.documentElement.scrollWidth,
            overflow: card.scrollWidth - card.clientWidth,
          };
        });
        assert.ok(
          metrics.height >= 44 && metrics.page <= 390 && metrics.overflow <= 1,
          JSON.stringify({ path, pick, metrics }),
        );
      }
    }
    assert.equal(await credits(), before);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
