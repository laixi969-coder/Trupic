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
  const staff = createServer().listen(0, "127.0.0.1");
  await once(staff, "listening");
  const staffPort = staff.address().port;
  await new Promise((done) => staff.close(done));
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
daily_assistant.model.route = lambda *a, **k: dict(provider="local-rules",url="",key="",model="")
app.start()
`,
    ],
    {
      cwd: root,
      env: {
        ...process.env,
        PORT: String(port),
        TRUPIC_STAFF_PORT: String(staffPort),
        TRUPIC_ADMIN_KEY: "business-fixture-admin",
        TRUPIC_CONSULT_FREE_DAILY: "90",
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
      if ((await fetch(origin + "/api/state")).ok)
        return { origin, staffOrigin: "http://127.0.0.1:" + staffPort };
    } catch {}
    await delay(100);
  }
  throw new Error("Flask failed to start");
}

test("跨端待办、24 个经营入口、图片检查、复盘、排期、对练和发布前检查", { timeout: 90000 }, async (t) => {
  const { origin, staffOrigin } = await startServer(t);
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
    await page.waitForSelector(".da-role-card");
    assert.equal(await page.$(".da-industry-tile, .da-rec-copy, .biz-heading, .pa-bottom-dock"), null);
    await click("我是老板", ".da-role-card");
    await page.waitForSelector(".da-industry-tile");
    await click("换身份", ".da-onboard button");
    await click("先不选", ".da-onboard button");
    await page.waitForSelector(".biz-heading");
    const before = await credits();
    await browser
      .defaultBrowserContext()
      .overridePermissions(origin, ["clipboard-read", "clipboard-write"]);
    const used = () =>
      page.evaluate(async () => (await (await fetch("/api/agent")).json()).consultQuota.used);
    const checkDialog = async (name, material = false) => {
      const prior = page.viewport();
      await page.waitForSelector(".modal", { visible: true });
      for (const [width, height] of [[1200, 680], [320, 568], [390, 844]]) {
        await page.setViewport({ width, height });
        const fits = await page.$eval(".modal", (sheet, material) => {
          const frame = document.querySelector(".mp-phone")?.getBoundingClientRect() ||
            { left: 0, top: 0, bottom: innerHeight, right: innerWidth };
          const rect = sheet.getBoundingClientRect();
          if (rect.left < frame.left || rect.right > frame.right || rect.top < frame.top ||
              rect.bottom > frame.bottom || frame.top < 0 || frame.bottom > innerHeight ||
              sheet.scrollWidth > sheet.clientWidth) return false;
          if (!material) return true;
          const scroll = sheet.querySelector(".material-scroll");
          const close = sheet.querySelector("header button").getBoundingClientRect();
          const submit = sheet.querySelector(".material-footer button").getBoundingClientRect();
          const body = scroll.getBoundingClientRect();
          return close.top >= rect.top && close.bottom <= body.top &&
            submit.bottom <= rect.bottom && submit.top >= body.bottom &&
            scroll.scrollWidth <= scroll.clientWidth && sheet.scrollHeight <= sheet.clientHeight;
        }, material);
        assert.ok(fits, JSON.stringify({ name, width, height }));
      }
      await page.setViewport(prior);
    };
    for (const path of ["/#mp", "/"]) {
      await page.setViewport({ width: 390, height: 844 });
      await page.goto(origin + path);
      await page.reload();
      await page.waitForSelector(".da-rec-copy");
      const logo = await page.$("header .brand");
      for (const [width, height] of [[320, 650], [390, 844]]) {
        await page.setViewport({ width, height });
        const layout = await logo.evaluate(async (img) => {
          await img.decode();
          const bar = img.closest("header").getBoundingClientRect();
          const box = img.getBoundingClientRect();
          const heading = document.querySelector(".assistant-greeting h1");
          const tagline = document.querySelector(".assistant-greeting p");
          const canvas = getComputedStyle(heading.closest(".mp-phone, .pa-stage"));
          return {
            alt: img.alt,
            logoRatio: box.width / box.height,
            title: document.title,
            offset: Math.abs(box.left + box.width / 2 - innerWidth / 2),
            padding: Math.min(box.top - bar.top, bar.bottom - box.bottom),
            headerText: img.closest("header").innerText,
            tagline: tagline.innerText,
            backgroundColor: canvas.backgroundColor,
            backgroundImage: canvas.backgroundImage,
            greetingFits: heading.offsetHeight > 0 && heading.scrollWidth <= heading.clientWidth &&
              tagline.getBoundingClientRect().top >= heading.getBoundingClientRect().bottom &&
              tagline.getBoundingClientRect().bottom < innerHeight,
          };
        });
        assert.equal(layout.alt, "搭两把手");
        assert.ok(Math.abs(layout.logoRatio - 5) < 0.05, JSON.stringify(layout));
        assert.match(layout.title, /^搭两把手 · /);
        assert.equal(layout.tagline, "我是搭两把手，懂生意的随身助理。");
        assert.equal(layout.backgroundColor, "rgb(255, 255, 255)");
        assert.equal(layout.backgroundImage, "none");
        assert.doesNotMatch(layout.headerText, /懂生意的随身助理/);
        assert.ok(layout.greetingFits, JSON.stringify({ path, width, layout }));
        assert.ok(layout.offset < 1 && layout.padding >= 8, JSON.stringify({ path, width, layout }));
      }
      assert.equal(await page.$(".da-onboard"), null);
      const copy = await page.$eval(".da-rec-preview", (node) => node.textContent);
      await click("复制", ".da-rec-copy");
      await page.waitForFunction(() => document.querySelector(".da-rec-copy")?.textContent === "已复制");
      assert.equal(await page.evaluate(() => navigator.clipboard.readText()), copy);
      await click("选择行业", ".da-identity-pill, .mp-id-pill");
      await click("我是店员", ".da-role-card");
      await page.waitForSelector(".da-onboard .da-industry-tile");
      await click("先不选", ".da-onboard button");
      await page.waitForSelector(".da-onboard", { hidden: true });
      if (path === "/#mp") {
        for (const [tab, items] of [
          ["我的", ["记住的事", "积分余额", "账号登录"]],
          ["灵感库", [".gallery-cover", ".activity-entry.portrait", ".activity-entry.wide"]],
        ]) {
          await click(tab, ".mp-tabbar button");
          for (const item of items) {
            if (tab === "我的") await click(item, ".mp-menu-row");
            else await click("", item);
            await checkDialog(item);
            await page.keyboard.press("Escape");
            await page.waitForSelector(".modal", { hidden: true });
          }
        }
        await click("今天", ".mp-tabbar button");
      }
    }
    await click("选择行业", ".da-identity-pill");
    await click("我是独立创作者", ".da-role-card");
    assert.match(await page.$eval(".da-industry-grid", n => n.innerText), /自媒体/);
    await page.type(".da-onboard input[type=search]", "补胎");
    await click("汽车维修", ".da-industry-tile");
    await page.waitForSelector(".da-rec-copy");
    await page.goto(origin + "/#mp");
    await click("汽车维修", ".mp-id-pill");
    await page.waitForSelector(".da-industry-tile");
    assert.match(await page.$eval(".da-onboard-head", n => n.innerText), /我是独立创作者/);
    await page.type(".da-onboard input[type=search]", "奶茶");
    await click("奶茶", ".da-industry-tile");
    await page.waitForSelector(".da-rec-copy");
    const updated = await page.evaluate(async () => (await (await fetch("/api/agent")).json()));
    assert.equal(updated.businessRole, "solo_advisor");
    assert.equal(updated.industry, "奶茶 / 果饮");
    for (const mp of [true, false]) {
      await page.setViewport({ width: mp ? 390 : 1300, height: 844 });
      if (!mp) await page.goto(origin + "/");
      await page.waitForSelector(".role-solo_advisor .role-topics button");
      const title = await page.$eval(".role-topics button", el => el.textContent);
      await click(title, ".role-topics button");
      assert.equal(await page.$eval(".role-lead h2", el => el.textContent), title);
      const composer = mp ? ".mp-bottom-dock input[type=text]" : ".pa-bottom-dock textarea";
      await click(mp ? "做视频" : "做配图", ".role-formats button");
      const draft = await page.$eval(composer, el => el.value);
      assert.ok(draft.includes(title) && draft.includes(mp ? "短视频" : "海报"));
      await click(mp ? "做配图" : "做视频", ".role-formats button");
      assert.equal(await page.$eval(composer, el => el.value), draft);
    }
    await page.evaluate(async () => {
      const res = await fetch("/api/agent/profile/quick", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ industry: "茶叶 / 普洱", businessRole: "staff_sales" }),
      });
      if (!res.ok) throw Error(res.statusText);
    });
    for (const mp of [false, true]) {
      await page.setViewport({ width: mp ? 320 : 1300, height: mp ? 568 : 844 });
      await page.goto(origin + (mp ? "/#mp" : "/"));
      await page.reload();
      await page.waitForSelector(".role-staff_sales .role-shot");
      assert.equal(await page.$(".role-formats"), null);
      const [chooser] = await Promise.all([page.waitForFileChooser(), click("传聊天截图", ".role-shot")]);
      await chooser.cancel();
      await click("讲产品", ".role-tabs button");
      await click("复制讲解", ".role-actions button");
      await page.waitForFunction(() => document.querySelector(".da-rec-copy")?.textContent === "已复制");
      assert.equal(await page.evaluate(() => navigator.clipboard.readText()),
        await page.$eval(".role-lead p", el => el.textContent));
      assert.ok(await page.$eval(".role-home", el => el.scrollWidth <= el.clientWidth));
    }
    await page.goto(origin + "/");
    assert.equal(await used(), 0);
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
      await page.waitForSelector(".role-store_owner");
      await click("老客复购", ".role-tabs button");
      await page.waitForSelector(".role-tabs [aria-pressed=true]");
      assert.equal(await page.$eval(".da-rec-copy", el => el.textContent), "复制回访");
      await click("新客到店", ".role-tabs button");
      assert.equal(await page.$eval(".da-rec-copy", el => el.textContent), "复制邀约");
      if (!mp) {
        await click("经营待办", ".biz-heading");
        await click("新增待办", ".biz-tools button");
        await page.waitForSelector(".biz-editor input");
        await click("取消", ".biz-editor button");
        await page.waitForSelector(".biz-body > .biz-tools");
        await click("经营待办", ".biz-heading");
        await page.waitForSelector(".biz-body", { hidden: true });
        await click("记一件事", ".biz-add");
        await page.waitForSelector(".biz-editor input");
        assert.equal((await page.$$(".biz-editor input")).length, 2);
        await click("补充跟进信息");
        assert.equal((await page.$$(".biz-editor select")).length, 3);
        await click("收起跟进信息");
        await page.type(".biz-editor input", "小周确认周五试穿");
        await click("确认保存");
        await page.waitForSelector(".biz-row");
      } else {
        await click("小周确认", ".biz-row");
        await page.waitForSelector(".biz-editor select[aria-label=进度]");
        await page.select(".biz-editor select[aria-label=进度]", "已完成");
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

      // A new reply should expose its copy button without requiring a scroll through older turns.
      for (const [entry, pick, mode] of [
        ["顾客这么问", "嫌贵", "sales_coach"],
        ["教顾客懂行", "", "knowledge"],
      ]) {
        const sel = ".da-mode-" + mode;
        const count = (await page.$$(sel)).length;
        await click(entry);
        await click(pick, ".da-pick-chip");
        await page.waitForFunction(
          (s, n) => {
            const cards = document.querySelectorAll(s);
            const rect = cards[cards.length - 1]?.querySelector(".da-compact-btn")?.getBoundingClientRect();
            const dock = document.querySelector(".mp-scenario-strip, .pa-scenario-strip");
            return cards.length > n && rect?.top > 0 && rect.bottom <= dock.getBoundingClientRect().top;
          },
          {},
          sel,
          count,
        );
        const card = (await page.$$(sel)).at(-1);
        assert.equal(await card.$(".da-tweak-chip, .da-convert-btns"), null);
        const quota = await used();
        const [rewrite, convert] = await card.$$(".da-next-tools button");
        await rewrite.click();
        assert.equal((await card.$$(".da-tweak-chip")).length, 4);
        await convert.click();
        assert.ok((await card.$$(".da-convert-btns button")).length);
        assert.equal(await card.$(".da-tweak-chip"), null);
        assert.equal(await used(), quota);
        if (mode === "knowledge") {
          assert.ok(await card.$(".da-say-text"));
          assert.equal(await card.$(".da-points"), null);
          await (await card.$(".da-compact-btn[aria-expanded]")).click();
          assert.ok(await card.$(".da-points"));
        }
      }
      const designQuota = await used();
      for (const [index, label] of ["界面状态审查", "可编辑文字层"].entries()) {
        await click("搞个活动");
        await click("设计校样", ".biz-groups button");
        await click(label, ".da-pick-chip");
        const composer = mp ? ".mp-bottom-dock input[type=text]" : ".pa-bottom-dock textarea";
        assert.ok((await page.$eval(composer, el => el.value)).startsWith(label));
        assert.equal(await used(), designQuota + index);
        await click("", mp ? '[aria-label="发送"]' : '[aria-label="发送消息"]');
        await page.waitForFunction(n => document.querySelectorAll(".design-review").length === n, {}, index+1);
        const report = (await page.$$(".design-review")).at(-1);
        if (!index) {
          assert.equal((await report.$$("li")).length, 6);
          assert.match(await report.evaluate(el => el.innerText), /键盘验收[\s\S]+窄屏验收/);
        } else {
          await report.$eval("img", el => el.decode());
          const [svg, json] = await report.$$eval("a[download]", links => links.map(el => decodeURIComponent(el.href.split(",")[1])));
          assert.equal((svg.match(/<text /g) || []).length, 3);
          assert.equal(JSON.parse(json).layers.at(-1).text, "¥28");
        }
        assert.ok(await report.evaluate(el => el.scrollWidth <= el.clientWidth));
      }
      assert.equal(await used(), designQuota + 2);
      await click("今天发啥");
      const quota = await used();
      await click("30 天", ".da-pick-chip");
      await page.waitForSelector(".da-plan-actions");
      assert.equal((await page.$$(".da-plan-toggle")).length, 30);
      assert.equal((await page.$$(".da-plan-actions")).length, 1);
      await click("第 3 天", ".da-plan-toggle");
      const third = (await page.$$(".da-plan-item"))[2];
      assert.ok(await third.$(".da-plan-actions"));
      await click("跳过", ".da-plan-actions button");
      await page.waitForSelector(".da-plan-item:nth-child(3).status-skipped");
      assert.equal(await used(), quota + 1);

      const freeBefore = [await used(), await credits()];
      await click("做宣传物料");
      if (mp) await click("桌上点单", ".da-pick-chip");
      await page.waitForSelector(".material-simple");
      await page.select(".material-place select", "table");
      assert.equal((await page.$$(".material-types button")).length, 2);
      assert.equal(await page.$(".material-extra-body"), null);
      const copyFields = ".material-line input, .material-line textarea";
      const getDraft = () => page.$$eval(copyFields, inputs => inputs.map(el => el.value));
      const original = await getDraft();
      assert.ok(original.length === 3 && original.every(Boolean));
      await click("换一版", ".material-draft-bar button");
      assert.notDeepEqual(await getDraft(), original);
      await click("回到首稿", ".material-draft-bar button");
      assert.deepEqual(await getDraft(), original);
      const revised = ["午市套餐", "本店菜单", "双人餐 98元"];
      for (const [i, field] of (await page.$$(copyFields)).entries()) {
        await field.evaluate(el => { el.focus(); el.select(); });
        await page.keyboard.type(revised[i]);
      }
      await click("桌牌", ".material-types button");
      assert.notDeepEqual(await getDraft(), revised);
      await click("价目表", ".material-types button");
      assert.deepEqual(await getDraft(), revised);
      await click("风格", ".material-extra");
      assert.ok(await page.$(".material-extra-body .da-qr-upload-box"));
      await click("改尺寸", ".da-spec-summary button");
      await checkDialog(mp ? "小程序物料" : "网页物料", true);
      await click("收起尺寸", ".da-spec-summary button");
      await click("收起选填", ".material-extra");
      const preview = page.waitForResponse((r) => r.url().endsWith("/api/agent/materials/quote"));
      await click("免费预览", ".material-simple button");
      const offer = await (await preview).json();
      assert.equal(offer.spec.kind, "menu");
      assert.deepEqual([offer.params.title, offer.params.subtitle, offer.params.details], revised);
      await page.waitForSelector(".da-mat-preview");
      assert.match(await page.$eval(".da-material-card", (el) => el.innerText), /导出印刷 PDF/);
      await click("修改文案", ".da-material-card button");
      await page.waitForSelector(".material-simple");
      assert.deepEqual(await getDraft(), revised);
      await page.keyboard.press("Escape");
      await page.waitForSelector(".material-simple", {hidden: true});
      assert.deepEqual([await used(), await credits()], freeBefore);
    }
    // Check primary targets and page overflow in large text on a phone-sized screen.
    await page.evaluate(() => localStorage.setItem("trupic.largeText", "1"));
    for (const path of ["/#mp", "/"]) {
      await page.goto(origin + path);
      await page.reload();
      await page.waitForSelector(path === "/" ? 'html[data-large-text="1"]' : ".mp-large-text");
      await page.setViewport({ width: 320, height: 700 });
      await page.waitForSelector(
        ".mp-scenario-strip button:nth-child(5), .pa-scenario-strip button:nth-child(5)",
      );
      assert.deepEqual(
        await page.$eval(".mp-scenario-strip, .pa-scenario-strip", (el) =>
          [...el.children]
            .filter((b) => b.scrollWidth <= b.clientWidth && b.getBoundingClientRect().right <= 320)
            .map((b) => b.innerText.trim()),
        ),
        ["发圈", "做科普", "回顾客", "做活动", "做物料"],
      );
      await page.setViewport({ width: 390, height: 844 });
      for (const [entry, pick, target] of [
        ["搞个活动", "生意日历", ".practice-save"],
        ["顾客这么问", "模拟对练", "textarea"],
        ["顾客这么问", "发布前检查", ".copy-audit textarea"],
      ]) {
        await page.waitForSelector(
          ".mp-scenario-strip button:nth-child(5), .pa-scenario-strip button:nth-child(5)",
        );
        const strip = await page.$eval(".mp-scenario-strip, .pa-scenario-strip", (el) =>
          [...el.children].map((b) => [b.getBoundingClientRect().right, b.getBoundingClientRect().height]),
        );
        assert.ok(
          strip.length === 5 && strip.every(([right, h]) => right <= 390 && h >= 44),
          JSON.stringify(strip),
        );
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

    await t.test("网页和小程序预览随绑定切换每日咨询权益", async () => {
      const account = { login: "business-owner", password: "business-fixture-owner" };
      const registered = await page.evaluate(
        async (body) =>
          (
            await fetch("/api/account/register", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(body),
            })
          ).status,
        account,
      );
      assert.equal(registered, 200);
      const metered = await used();
      const ops = (path, body, cookie = "") =>
        fetch(staffOrigin + "/api/admin/" + path, {
          method: "POST",
          headers: { "Content-Type": "application/json", cookie },
          body: JSON.stringify(body),
        });
      const session = await ops("login", { password: "business-fixture-admin" });
      assert.equal(session.status, 200);
      const cookie = session.headers.get("set-cookie").split(";")[0];
      for (const bind of [true, false]) {
        assert.equal((await ops("creator", { ...account, bind }, cookie)).status, 200);
        for (const mp of [false, true]) {
          await page.setViewport({ width: mp ? 390 : 1300, height: 844 });
          await page.goto(origin + (mp ? "/#mp" : "/"));
          // Start on the home screen instead of resuming the preceding conversation.
          await page.evaluate(() => sessionStorage.clear());
          await page.reload();
          const badge = mp ? ".mp-quota-pill" : ".da-quota-badge";
          await page.waitForSelector(badge, { visible: true });
          const label = await page.$eval(badge, (e) => e.textContent.trim());
          assert.equal(label, bind ? "每日咨询不限量" : "咨询剩余 " + (90 - metered) + " 次");
          await page.waitForSelector(".da-rec-open");
          assert.equal(await page.evaluate(() => document.body.innerText.includes("1 次咨询")), !bind);
          if (!bind) continue;
          await click("今天发啥");
          await page.waitForSelector(".da-pick-chip");
          assert.equal(await page.evaluate(() => document.body.innerText.includes("共用 1 次咨询")), false);
          await click("30 天", ".da-pick-chip");
          await page.waitForSelector(".da-plan-actions");
          await click("顾客这么问");
          await click("发布前检查", ".da-pick-chip");
          await page.waitForSelector(".copy-audit textarea");
          assert.equal(await page.$eval(".audit-meta small", (e) => e.innerText), "每日咨询不限量");
          await page.type(".copy-audit textarea", "周末来店试喝熟普");
          await click("检查文案", ".copy-audit button");
          await page.waitForSelector(".audit-text");
          assert.equal(await used(), metered);
          assert.equal(await credits(), before);
        }
      }
    });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test("店里一件事在网页和小程序预览都能成稿、确认、纠正和撤回", {timeout:60000}, async t => {
  const {origin} = await startServer(t);
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless:true, args:["--disable-sync","--no-first-run","--disable-background-networking"],
  });
  t.after(() => browser.close());
  for (const mp of [false, true]) {
    const context = await browser.createBrowserContext();
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    const click = async (label, selector = "button") => {
      const h = await page.waitForFunction((s, label) =>
        [...document.querySelectorAll(s)].find(b => b.innerText.trim() === label && b.offsetWidth && !b.disabled),
        {timeout:5000}, selector, label);
      await h.asElement().click();
      await h.dispose();
    };
    const home = () => page.evaluate(async () => (await (await fetch("/api/agent")).json()));
    const panel = async () => {
      await click("经营", ".pa-bottom-dock button,.mp-bottom-dock button");
      await click("排几天", ".da-quick-panel button");
      await page.waitForSelector(".shop-story input", {visible:true});
      assert.ok(await page.$eval(".shop-story", e => e.scrollWidth <= e.clientWidth + 1));
    };
    try {
      await page.setViewport({width:mp ? 390 : 1280, height:844});
      await page.goto(origin + (mp ? "/#mp" : "/"));
      await page.waitForSelector(".da-role-card");
      await page.evaluate(async () => {
        const res = await fetch("/api/agent/profile/quick", {method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({industry:"火锅",product:"牛肉火锅",businessRole:"store_owner"})});
        if (!res.ok) throw Error(res.statusText);
      });
      await page.reload();
      await page.waitForSelector(".role-store_owner");
      await panel();
      await page.type(".shop-story input","今天我按人数帮顾客划掉了两道菜");
      await click("写成一条",".shop-story button");
      const bar = mp ? ".mp-cand-card" : ".agent-candidate-bar";
      await page.waitForSelector(bar);
      assert.match(await page.$eval(".post-copy",e => e.textContent),/划掉/);
      assert.equal((await home()).shopHabit,null);
      await click("记住",bar + " button");
      await page.waitForSelector(bar, {hidden:true});
      assert.match((await home()).shopHabit.value,/划掉/);
      const backToHome = async () => {
        if (mp) {
          await page.click('[aria-label="打开侧边抽屉"]');
          await page.locator(".mp-return-pill").click();
          await page.waitForFunction(() => document.querySelector(".mp-drawer").getBoundingClientRect().right <= 1);
        } else await click("回到今日推荐");
        await page.waitForSelector(".biz-add");
      };
      await backToHome();
      await click("记一件事",".biz-add");
      await page.waitForSelector(".biz-editor input");
      await page.type(".biz-editor input","核对来店转述");
      await click("补充跟进信息（选填）",".biz-extra");
      await page.type('.biz-editor input[maxlength="60"]',"听说老板会帮人看菜量");
      await click("确认是本店特色的反馈，用于选题",".story-confirm");
      await click("确认保存",".biz-save");
      await page.waitForSelector(".biz-editor", {hidden:true});
      assert.match((await home()).recommendations.at(-1).copyText, /菜量/);
      await panel();
      await click("7 天",".da-pick-chip");
      await page.waitForSelector(".da-plan-toggle");
      assert.equal((await page.$$(".da-plan-toggle")).length,7);
      assert.match(await page.$eval(".da-plan-item", el => el.innerText), /菜量/);
      await panel();
      await click("纠正",".shop-story button");
      await page.$eval(".shop-story input", input => input.select());
      await page.type(".shop-story input","先问顾客喜欢哪种锅底");
      await click("确认常做",".shop-story button");
      await page.waitForFunction(() => document.querySelector(".shop-story small")?.textContent.includes("锅底"));
      assert.equal((await home()).shopHabit.value,"先问顾客喜欢哪种锅底");
      await click("撤回",".shop-story button");
      await page.waitForFunction(() => document.querySelector(".shop-story small")?.textContent.includes("已停用"));
      assert.equal((await home()).shopHabit.active,0);
      await page.evaluate(async () => {
        const res = await fetch("/api/agent/profile/quick", {method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({industry:"服装 / 鞋包",product:"牛仔裤",businessRole:"store_owner"})});
        if (!res.ok) throw Error(res.statusText);
      });
      await page.reload();
      await page.waitForSelector(".da-plan-toggle,.role-store_owner");
      if (!await page.$(".role-store_owner")) await backToHome();
      await panel();
      assert.match(await page.$eval(".shop-story", e => e.textContent), /版型/);
      await page.type(".shop-story input","我让客人穿着牛仔裤坐下再量裤脚，因为我怕坐下露出脚踝");
      await click("写成一条",".shop-story button");
      await page.waitForSelector(bar);
      assert.match(await page.$eval(".post-copy",e => e.textContent),/坐下再量裤脚/);
      assert.match(await page.$eval("body",e => e.innerText),/顾客可能记住/);
      await click("记住",bar + " button");
      await page.waitForSelector(bar, {hidden:true});
      const clothing = await home();
      assert.match(clothing.shopHabit.value,/裤脚/);
      assert.doesNotMatch(clothing.recommendations.at(-1).copyText,/划掉/);
      await backToHome();
      await panel();
      await page.type(".shop-story input","我拿衬衫到窗边比颜色，因为我怕暖灯把白色照黄");
      await click("写成一条",".shop-story button");
      await page.waitForSelector(bar);
      await click("记住",bar+" button");
      await page.waitForSelector(bar,{hidden:true});
      await backToHome();
      await panel();
      const list = (await home()).shopHabits;
      assert.equal(list.length,2);
      await click("30 天",".da-pick-chip");
      await page.waitForFunction(() => document.querySelectorAll(".da-plan-toggle").length >= 30);
      const days = (await page.$$(".da-plan-toggle")).slice(-30);
      await days[29].click();
      assert.ok((await days[29].evaluate(el => el.parentElement.innerText)).includes("配图建议"));
      const responseButton = '.da-plan-item:last-child [aria-label="发后反馈"] button:last-child';
      const outcome = () => page.evaluate(async () =>
        (await (await fetch("/api/agent/content-plans")).json()).plans[0].items[29].outcome?.value || "");
      await page.click(responseButton);
      await page.waitForSelector(responseButton+'[aria-pressed="true"]');
      assert.equal(await outcome(),"成交");
      await page.click(responseButton);
      await page.waitForSelector(responseButton+'[aria-pressed="false"]');
      assert.equal(await outcome(),"");
      await panel();
      await click("下一条 1/2",".shop-story button");
      assert.ok((await page.$eval(".shop-story",e=>e.textContent)).includes(list[1].value));
      await click("撤回",".shop-story button");
      await page.waitForFunction(async () => (await (await fetch("/api/agent")).json()).shopHabits.filter(h=>h.active).length===1);
      assert.equal((await home()).shopHabit.id,list[0].id);
      assert.deepEqual(errors,[]);
    } catch (e) {
      console.error({mp,errors,screen:await page.evaluate(() => document.body.innerText.slice(-650))});
      throw e;
    }
    await context.close();
  }
});
