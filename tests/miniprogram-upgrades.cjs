const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const net = require("node:net");
const vm = require("node:vm");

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
  throw new Error("Server did not start in time");
}

function makeWx(baseUrl, { navigated = [], toasts = [], clipboard = [] } = {}) {
  const storage = new Map();
  return {
    getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
    getDeviceInfo: () => ({ platform: "android" }),
    getSystemInfoSync: () => ({ platform: "android", windowHeight: 844 }),
    getStorageSync: (k) => storage.get(k) || "",
    setStorageSync: (k, v) => storage.set(k, v),
    navigateTo: (o) => navigated.push(o.url),
    switchTab: (o) => navigated.push(o.url),
    navigateBack: () => navigated.push("BACK"),
    setNavigationBarTitle: () => {},
    showToast: (o) => toasts.push(o.title),
    showModal: (o) => o.success && o.success({ confirm: true }),
    setClipboardData: (o) => {
      clipboard.push(o.data);
      o.success && o.success();
    },
    request(o) {
      const url = o.url.replace(/^http:\/\/127\.0\.0\.1:\d+/, baseUrl);
      fetch(url, {
        method: o.method || "GET",
        headers: {
          ...(o.header || {}),
          ...(o.data ? { "Content-Type": "application/json" } : {}),
        },
        body: o.data ? JSON.stringify(o.data) : undefined,
      })
        .then(async (res) => {
          const text = await res.text();
          let data = text;
          try { data = JSON.parse(text); } catch (_) {}
          const setCookie = res.headers.getSetCookie ? res.headers.getSetCookie() : [];
          o.success && o.success({
            statusCode: res.status,
            data,
            cookies: setCookie,
            header: { "set-cookie": setCookie.join(", ") },
          });
        })
        .catch((err) => o.fail && o.fail(err));
    },
    downloadFile(o) {
      o.success && o.success({ statusCode: 200, tempFilePath: "/tmp/mock-file" });
    },
    saveImageToPhotosAlbum(o) {
      o.success && o.success();
    },
  };
}

function makeLoader(origin, wxMock) {
  const appState = { globalData: {} };
  const modules = new Map();
  modules.set(path.join(ROOT, "miniprogram/config.js"), {
    exports: { development: origin, production: "" },
  });
  let pageDef = null;

  function load(abs) {
    if (modules.has(abs)) return modules.get(abs).exports;
    const mod = { exports: {} };
    modules.set(abs, mod);
    const code = fs.readFileSync(abs, "utf8");
    const fn = vm.runInThisContext(
      `(function(require,module,exports,wx,Page,Component,getApp,console,setTimeout,clearTimeout,URLSearchParams){\n${code}\n})`,
      { filename: abs },
    );
    fn(
      (id) => {
        if (id.startsWith(".")) {
          const target = path.resolve(path.dirname(abs), id);
          return load(target.endsWith(".js") ? target : target + ".js");
        }
        return require(id);
      },
      mod,
      mod.exports,
      wxMock,
      (def) => { pageDef = def; },
      () => {},
      () => appState,
      console,
      setTimeout,
      clearTimeout,
      URLSearchParams,
    );
    return mod.exports;
  }

  function loadPage(name) {
    pageDef = null;
    const abs = path.join(ROOT, "miniprogram/pages", name, name + ".js");
    modules.delete(abs);
    load(abs);
    return {
      ...pageDef,
      data: structuredClone(pageDef.data || {}),
      setData(patch, cb) {
        for (const [k, v] of Object.entries(patch || {})) {
          if (k.includes(".")) {
            const parts = k.split(".");
            let cur = this.data;
            for (let i = 0; i < parts.length - 1; i++) {
              if (!cur[parts[i]] || typeof cur[parts[i]] !== "object") cur[parts[i]] = {};
              cur = cur[parts[i]];
            }
            cur[parts[parts.length - 1]] = v;
          } else {
            this.data[k] = v;
          }
        }
        cb && cb();
      },
    };
  }
  return { loadPage, appState };
}

test("原生小程序记住的事页面、资产与品牌页、内容计划改字复制及门店团队闭环", async () => {
  const appJson = JSON.parse(fs.readFileSync(path.join(ROOT, "miniprogram/app.json"), "utf8"));
  assert.ok(appJson.pages.includes("pages/memory/memory"));
  assert.ok(appJson.pages.includes("pages/assets/assets"));
  for (const p of ["pages/memory/memory", "pages/assets/assets"]) {
    for (const ext of [".js", ".json", ".wxml", ".wxss"]) {
      assert.ok(fs.existsSync(path.join(ROOT, "miniprogram", p + ext)), `missing ${p}${ext}`);
    }
  }
  const homeWxml = fs.readFileSync(path.join(ROOT, "miniprogram/pages/home/home.wxml"), "utf8");
  assert.ok(homeWxml.includes('bindtap="homeMemory"'), "记住的事应绑定 homeMemory");
  assert.ok(homeWxml.includes('bindtap="homePickAssetFromLibrary"'), "相机菜单应支持从本店素材库选用");

  const port = await freePort();
  const dataDir = fs.mkdtempSync("/tmp/trupic-mp-upgrades-");
  const baseUrl = `http://127.0.0.1:${port}`;
  const proc = spawn(
    path.join(ROOT, ".venv/bin/python"),
    ["-c", `import os; os.environ['PORT']='${port}'; from server.app import app; app.run(host='127.0.0.1', port=${port}, use_reloader=False)`],
    {
      cwd: ROOT,
      env: { ...process.env, TRUPIC_DATA: dataDir, TRUPIC_USAGE_MODE: "test" },
      stdio: "ignore",
    },
  );
  try {
    await waitReady(`${baseUrl}/api/health`);
    const navigated = [];
    const toasts = [];
    const clipboard = [];
    const wxMock = makeWx(baseUrl, { navigated, toasts, clipboard });
    const { loadPage } = makeLoader(baseUrl, wxMock);

    // 1. Memory page: add -> edit -> delete
    const memPage = loadPage("memory");
    await memPage.onShow();
    assert.equal(memPage.data.loaded, true);
    memPage.toggleAdd();
    memPage.inputField({ currentTarget: { dataset: { key: "newName" } }, detail: { value: "拿手招牌" } });
    memPage.inputField({ currentTarget: { dataset: { key: "newValue" } }, detail: { value: "每锅现炒牛油底料" } });
    await memPage.submitNew();
    assert.equal(memPage.data.confirmed.length, 1);
    const savedMem = memPage.data.confirmed[0];
    memPage.startEdit({ currentTarget: { dataset: { id: savedMem.id, value: savedMem.value, version: savedMem.version } } });
    memPage.inputEdit({ detail: { value: "每锅现炒三小时牛油底料" } });
    await memPage.saveEdit();
    assert.equal(memPage.data.confirmed[0].value, "每锅现炒三小时牛油底料");

    // 2. Assets & Brand Kit page
    const assetsPage = loadPage("assets");
    await assetsPage.onShow();
    assetsPage.brandInput({ currentTarget: { dataset: { key: "name" } }, detail: { value: "老灶火锅" } });
    assetsPage.pickColor({ currentTarget: { dataset: { color: "#bb4115" } } });
    assetsPage.brandInput({ currentTarget: { dataset: { key: "address" } }, detail: { value: "人民路 18 号" } });
    await assetsPage.saveBrand();
    assert.equal(assetsPage.data.brand.name, "老灶火锅");
    assert.equal(assetsPage.data.brand.color, "#bb4115");

    // 3. Mine page Store Team invite creation
    const minePage = loadPage("mine");
    await minePage.onShow();
    await minePage.createTeamInvite();
    assert.equal(minePage.data.storeTeam.invites.length, 1);
    const inviteCode = minePage.data.storeTeam.invites[0].code;
    assert.equal(inviteCode.length, 8);
    assert.ok(clipboard.includes(inviteCode));

    // 4. Agent page content plan inline edit & publish & copy
    const agentPage = loadPage("agent");
    agentPage.onLoad({ mode: "new" });
    await agentPage.onShow();
    await agentPage.generatePlan(3);
    const planTurn = agentPage.data.turns.find((t) => t.kind === "content_plan");
    assert.ok(planTurn && planTurn.plan, "应生成 3 天计划卡片");
    const pid = planTurn.plan.id;

    agentPage.startEditPlanItem({
      currentTarget: { dataset: { planId: pid, index: 0, text: "旧正文" } },
    });
    agentPage.inputPlanEdit({ detail: { value: "今晚到店点双人锅，现炒底料看得见。" } });
    await agentPage.saveEditPlanItem({ currentTarget: { dataset: { planId: pid, index: 0 } } });
    const updatedTurn = agentPage.data.turns.find((t) => t.kind === "content_plan");
    assert.equal(updatedTurn.plan.items[0].socialPost, "今晚到店点双人锅，现炒底料看得见。");

    await agentPage.togglePlanPublish({ currentTarget: { dataset: { planId: pid, index: 0, published: true } } });
    const pubTurn = agentPage.data.turns.find((t) => t.kind === "content_plan");
    assert.equal(pubTurn.plan.items[0].published, true);
    agentPage.onHide();
  } finally {
    proc.kill();
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
});
