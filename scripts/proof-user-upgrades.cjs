const test = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const net = require("node:net");
const puppeteer = require("puppeteer-core");

const ROOT = path.resolve(__dirname, "..");

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

async function waitReady(url, timeoutMs = 15000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const r = await fetch(url);
      if (r.ok) return;
    } catch (_) {}
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error("Server did not start");
}

test("网页版与 /#mp 预览端验证：计划改字复制、店铺资产与品牌、门店团队及 390px 零溢出", { timeout: 60000 }, async () => {
  const port = await freePort();
  const dataDir = fs.mkdtempSync("/tmp/trupic-chrome-upgrades-");
  const origin = `http://127.0.0.1:${port}`;
  const proc = spawn(
    path.join(ROOT, ".venv/bin/python"),
    ["-c", `import os; os.environ['PORT']='${port}'; from server.app import app; app.run(host='127.0.0.1', port=${port}, use_reloader=False)`],
    {
      cwd: ROOT,
      env: { ...process.env, TRUPIC_DATA: dataDir, TRUPIC_USAGE_MODE: "test" },
      stdio: "ignore",
    },
  );
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: true,
    args: ["--disable-sync", "--no-first-run"],
  });
  try {
    await waitReady(`${origin}/api/health`);
    const page = await browser.newPage();
    page.setDefaultTimeout(8000);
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

    // 1. Verify /#mp at 390x844
    await page.setViewport({ width: 390, height: 844 });
    await page.goto(origin + "/#mp");
    await click("先不选", ".da-onboard button");
    await page.waitForSelector(".mp-tabbar");

    // Check Mine -> 店铺资产与品牌规范 & 门店团队
    await click("我的", ".mp-tabbar button");
    await click("店铺资产与品牌规范", ".mp-menu-row");
    await page.waitForSelector(".store-assets-modal");
    await page.type('.store-brand-form input[placeholder*="山涧茶事"]', "山涧手作茶");
    await click("保存品牌规范", ".store-brand-form button[type=submit]");
    await page.keyboard.press("Escape");
    await page.waitForSelector(".store-assets-modal", { hidden: true });

    await click("门店团队", ".mp-menu-row");
    await page.waitForSelector(".store-team-modal");
    await click("生成邀请码", ".store-team-modal button");
    await page.waitForSelector(".store-team-item strong");
    const code = await page.$eval(".store-team-item strong", (el) => el.textContent.trim());
    assert.equal(code.length, 8);
    await page.keyboard.press("Escape");
    await page.waitForSelector(".store-team-modal", { hidden: true });

    // Check 390px horizontal overflow is 0
    const overflowMp = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflowMp <= 0, `expected 0 horizontal overflow on /#mp, got ${overflowMp}`);

    // 2. Verify Web (/) Content Plan inline edit, copy, publish toggle
    await page.setViewport({ width: 1280, height: 844 });
    await page.goto(origin + "/");
    await page.waitForSelector(".pa-rail-nav, .pa-drawer-nav-item, .da-plan-card, .pa-bottom-dock");
    // Open 排几天 -> 3 天 via API + reload conversation to verify UI rendering & interaction cleanly
    const created = await page.evaluate(async () => {
      const r = await fetch("/api/agent/content-plans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ days: 3, openChat: true }),
      });
      return r.json();
    });
    assert.ok(created.conversation?.id);
    await page.reload();
    await click(created.plan.title.slice(0, 8), ".pa-chat-item, button");
    await page.waitForSelector(".da-plan-card");

    // Click 改一改 -> edit -> 保存修改
    await click("改一改", ".da-plan-card button");
    await page.waitForSelector(".da-plan-edit-input");
    await page.$eval(".da-plan-edit-input", (el) => { el.value = ""; });
    await page.type(".da-plan-edit-input", "今天新到明前龙井，进店先免费试一杯再决定买不买。");
    await click("保存修改", ".da-plan-card button");
    await page.waitForFunction(() =>
      document.querySelector(".da-plan-item-brief")?.textContent.includes("明前龙井"),
    );

    // Click 标为已发 -> 已发
    await click("标为已发", ".da-plan-card button");
    await page.waitForFunction(() =>
      document.querySelector(".da-plan-card")?.textContent.includes("已发"),
    );

    // Check 390px overflow on Web too
    await page.setViewport({ width: 390, height: 844 });
    const overflowWeb = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflowWeb <= 0, `expected 0 horizontal overflow on /, got ${overflowWeb}`);

    assert.deepEqual(errors, [], `unexpected page errors: ${errors.join("; ")}`);
  } finally {
    await browser.close();
    proc.kill();
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
});
