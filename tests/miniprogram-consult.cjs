// Fast native MiniProgram verification for 「教顾客懂行」 concise copy & 「门店玩法」 plain-language cards.
// Run with: NO_PROXY=127.0.0.1,localhost node --test tests/miniprogram-consult.cjs
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { resolve, join, dirname } = require("node:path");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createServer } = require("node:net");
const { setTimeout: delay } = require("node:timers/promises");
const vm = require("node:vm");

test("小程序「教顾客懂行」配文精简与「门店玩法」大白话展示", { timeout: 60000 }, async (t) => {
  const root = resolve(__dirname, "..");
  const temp = mkdtempSync(join(tmpdir(), "trupic-wx-consult-"));
  const listener = createServer().listen(0, "127.0.0.1");
  await once(listener, "listening");
  const port = listener.address().port;
  await new Promise((done) => listener.close(done));
  const origin = "http://127.0.0.1:" + port;

  const server = spawn(join(root, ".venv/bin/python"), ["-m", "server.app"], {
    cwd: root,
    env: {
      ...process.env,
      PORT: String(port), TRUPIC_STAFF_PORT: "0",
      TRUPIC_DATA: temp,
      NO_PROXY: "127.0.0.1,localhost",
      no_proxy: "127.0.0.1,localhost",
    },
    stdio: "ignore",
  });
  t.after(async () => {
    if (server.exitCode === null && !server.signalCode) {
      const closed = once(server, "exit");
      server.kill();
      await closed;
    }
    rmSync(temp, { recursive: true, force: true });
  });

  let up = false;
  for (let i = 0; i < 80 && !up; i++) {
    try {
      up = (await fetch(origin + "/api/state")).ok;
    } catch {
      await delay(100);
    }
  }
  assert.ok(up, "Flask backend started");

  const storage = new Map();
  const app = { globalData: {} };
  let pageDefinition;
  let clipboard = "";

  const wx = {
    getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
    getStorageSync: (k) => (storage.has(k) ? storage.get(k) : ""),
    setStorageSync: (k, v) => storage.set(k, v),
    removeStorageSync: (k) => storage.delete(k),
    setClipboardData: ({ data, success }) => {
      clipboard = data;
      success && success();
    },
    showToast: () => {},
    showModal: ({ success }) => success && success({ confirm: true }),
    navigateTo: () => {},
    switchTab: () => {},
    pageScrollTo: () => {},
    createInnerAudioContext: () => ({
      onEnded: () => {},
      onError: () => {},
      onStop: () => {},
      stop: () => {},
      destroy: () => {},
    }),
    getRecorderManager: () => ({
      onStart: () => {},
      onStop: () => {},
      onError: () => {},
      onFrameRecorded: () => {},
    }),
    request: async (options) => {
      try {
        const method = options.method || "GET";
        const headers = { ...(options.header || {}) };
        if (options.data && method !== "GET" && !headers["Content-Type"] && !headers["content-type"]) {
          headers["Content-Type"] = "application/json";
        }
        const res = await fetch(options.url, {
          method,
          headers,
          body: options.data && method !== "GET" ? JSON.stringify(options.data) : undefined,
        });
        const text = await res.text();
        let data = text;
        try {
          data = JSON.parse(text);
        } catch {}
        const cookies = typeof res.headers.getSetCookie === "function" ? res.headers.getSetCookie() : [];
        const header = {};
        if (cookies.length) header["Set-Cookie"] = cookies.join("; ");
        options.success &&
          options.success({ statusCode: res.status, data, header, cookies });
      } catch (e) {
        options.fail && options.fail({ errMsg: e.message });
      }
    },
  };

  const modules = new Map();
  function load(file) {
    const abs = resolve(file);
    if (modules.has(abs)) return modules.get(abs).exports;
    const mod = { exports: {} };
    modules.set(abs, mod);
    const code = readFileSync(abs, "utf8");
    const fn = vm.runInNewContext(
      `(function(require,module,exports,wx,Page,Component,getApp,console,setTimeout,clearTimeout,URLSearchParams){${code}\n})`,
      { filename: abs },
    );
    fn(
      (id) => {
        if (id.startsWith(".")) {
          const target = resolve(dirname(abs), id);
          return load(target.endsWith(".js") ? target : target + ".js");
        }
        return require(id);
      },
      mod,
      mod.exports,
      wx,
      (def) => {
        pageDefinition = def;
      },
      () => {},
      () => app,
      console,
      setTimeout,
      clearTimeout,
      URLSearchParams,
    );
    return mod.exports;
  }

  modules.set(join(root, "miniprogram/config.js"), {
    exports: { development: origin, production: "" },
  });
  function page(name) {
    pageDefinition = null;
    const abs = join(root, "miniprogram/pages", name, name + ".js");
    modules.delete(abs);
    load(abs);
    const inst = {
      ...pageDefinition,
      data: structuredClone(pageDefinition.data || {}),
      setData(patch) {
        for (const [k, v] of Object.entries(patch || {})) {
          if (k.includes(".")) {
            const parts = k.split(".");
            let cur = this.data;
            for (let i = 0; i < parts.length - 1; i++) {
              cur[parts[i]] = cur[parts[i]] || {};
              cur = cur[parts[i]];
            }
            cur[parts[parts.length - 1]] = v;
          } else {
            this.data[k] = v;
          }
        }
      },
    };
    return inst;
  }
  const click = (dataset) => ({ currentTarget: { dataset }, detail: {} });

  // 1. Verify agent.wxml renders plain-language playbook headings and omits internal/system noise
  const wxml = readFileSync(join(root, "miniprogram/pages/agent/agent.wxml"), "utf8");
  for (const label of ["怎么玩", "具体怎么做", "大概花多少钱", "提前注意", 'bindtap="readText"']) {
    assert.ok(wxml.includes(label), `agent.wxml missing '${label}'`);
  }
  for (const noise of ["大模型直出", "这是通用建议", "智能匹配版式", "图像模型会把定稿文字"]) {
    assert.ok(!wxml.includes(noise), `agent.wxml should not show internal label '${noise}'`);
  }

  // 2. Quick-set industry to tea shop via API & open agent page
  const api = load(join(root, "miniprogram/lib/api.js"));
  await api.request("agent/profile/quick", "POST", {
    industry: "茶叶 / 普洱",
    businessRole: "store_owner",
    product: "古树熟普",
  });

  const agent = page("agent");
  t.after(() => agent.onHide && agent.onHide());
  agent.onLoad({ mode: "new" });
  await agent.onShow();

  // 3. Knowledge scenario: pick a topic -> concise socialPost + togglePost + copy
  const knowledgeSc = agent.data.scenarios.find((s) => s.id === "knowledge");
  assert.ok(knowledgeSc && knowledgeSc.picks.length >= 2);
  await agent.tapScenario(click({ item: knowledgeSc }));
  assert.equal(agent.data.consultMode, "knowledge");
  await agent.tapConsultPick(click({ item: knowledgeSc.picks[0] }));
  const kTurn = agent.data.turns.find((x) => x.kind === "consult" && x.card.mode === "knowledge");
  assert.ok(kTurn, "knowledge consult card returned");
  assert.ok(kTurn.card.socialPost.length > 0 && kTurn.card.socialPost.length <= 68, kTurn.card.socialPost);
  agent.togglePost(click({ seq: kTurn.seq }));
  assert.equal(agent.data.openPosts[kTurn.seq], true);
  agent.copy(click({ text: kTurn.card.socialPost, kind: "knowledge" }));
  assert.equal(clipboard, kTurn.card.socialPost);

  // 4. Playbook scenario: tapping "搞个活动" opens plain picks -> tapping "清库存" returns clear plain playbook
  const playbookSc = agent.data.scenarios.find((s) => s.id === "playbook");
  assert.ok(playbookSc && playbookSc.picks.length >= 4);
  await agent.tapScenario(click({ item: playbookSc }));
  assert.equal(agent.data.consultMode, "playbook");
  assert.ok(agent.data.consultPicks.length >= 4);
  const clearPick = agent.data.consultPicks.find((p) => p.label === "清库存");
  assert.ok(clearPick);
  await agent.tapConsultPick(click({ item: clearPick }));
  const pbTurn = [...agent.data.turns].reverse().find((x) => x.kind === "consult" && x.card.mode === "playbook");
  assert.ok(pbTurn, "playbook consult card returned");
  assert.ok(pbTurn.card.highlight && pbTurn.card.highlight.length >= 22);
  assert.equal(pbTurn.card.steps.length, 3);
  assert.ok(pbTurn.card.costEstimate && pbTurn.card.safetyAndCompliance);

  // 5. Speech readback includes highlight + steps
  const { spokenReply } = load(join(root, "miniprogram/lib/agent-speech.js"));
  const spoken = spokenReply([pbTurn]);
  assert.ok(spoken.includes(pbTurn.card.highlight));
  assert.ok(spoken.includes(pbTurn.card.steps[0]));

  agent.onHide();
});
