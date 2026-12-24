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

test("小程序标题、启动页、首页和对话使用搭两把手标志", () => {
  const read = (path) => readFileSync(join(__dirname, "../miniprogram", path), "utf8");
  assert.equal(JSON.parse(read("app.json")).window.navigationBarTitleText, "搭两把手");
  assert.equal(JSON.parse(read("pages/home/home.json")).navigationBarTitleText, "搭两把手");
  const home = read("pages/home/home.wxml");
  assert.match(home, /我是搭两把手，懂生意的随身助理。/);
  for (const name of ["connection-logo", "bar-logo"]) {
    const logo = home.match(new RegExp('<image [^>]*class="' + name + '"[^>]*>'))?.[0];
    assert.ok(logo?.includes('src="/images/brand.png"') && logo.includes('aria-label="搭两把手"'), name);
  }
  assert.match(read("pages/agent/agent.wxml"), /class="turn-avatar"[^>]*assistant-mark\.png[^>]*aria-label="搭两把手"/);
});

test("小程序科普图确认、经营场景、图片检查、分组咨询、待办和发布前检查", { timeout: 60000 }, async (t) => {
  const root = resolve(__dirname, "..");
  const temp = mkdtempSync(join(tmpdir(), "trupic-wx-consult-"));
  const listener = createServer().listen(0, "127.0.0.1");
  await once(listener, "listening");
  const port = listener.address().port;
  await new Promise((done) => listener.close(done));
  const origin = "http://127.0.0.1:" + port;

  // Use a local renderer behind the paid route. Keep the real quote, wallet and HTTP stack.
  const fixture = `
from server import app, knowledge_model_art, knowledge_visuals
knowledge_model_art.active_image_route = lambda: ("image", {"model": "fixture"})
def render(tenant, card, kind, profile=None, theme=None, *, cost, route):
    if kind == "story_dialogue":
        raise ValueError("模拟服务失败")
    return knowledge_visuals.render_card(tenant, card, kind, profile, theme)
knowledge_model_art.render_with_model = render
app.start()
`;
  const server = spawn(join(root, ".venv/bin/python"), ["-c", fixture], {
    cwd: root,
    env: {
      ...process.env,
      PORT: String(port), TRUPIC_STAFF_PORT: "0", TRUPIC_CONSULT_FREE_DAILY:"80",
      TRUPIC_DATA: temp,
      NO_PROXY: "127.0.0.1,localhost",
      no_proxy: "127.0.0.1,localhost",
    },
    stdio: ["ignore", "ignore", "inherit"],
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
  let pageDefinition, componentDefinition;
  let clipboard = "";
  const uses = [];
  const toasts = [];

  let imageUpload;
  const wx = {
    chooseMedia({success}) {
      imageUpload=success({ tempFiles:[{tempFilePath: join(root,"miniprogram/images/assistant-mark.png")}] });
    },
    async uploadFile(options) {
      const form=new FormData();
      form.append(options.name,new Blob([readFileSync(options.filePath)],{type:"image/png"}),"view.png");
      const response=await fetch(options.url,{method:"POST",headers:options.header,body:form});
      options.success({statusCode:response.status,data:await response.text()});
    },
    getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
    getStorageSync: (k) => (storage.has(k) ? storage.get(k) : ""),
    setStorageSync: (k, v) => storage.set(k, v),
    removeStorageSync: (k) => storage.delete(k),
    setClipboardData: ({ data, success }) => {
      clipboard = data;
      success && success();
    },
    showToast: ({ title }) => toasts.push(title),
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
        if (options.url.endsWith("/content-use")) uses.push({ ...options.data, status: res.status });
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
      def => { componentDefinition = def; },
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
  assert.ok(kTurn.canRewrite && kTurn.canConvert);
  assert.equal(agent.data.replyTools["s" + kTurn.seq], undefined);
  agent.toggleReplyTools(click({seq:kTurn.seq, tool:"convert"}));
  assert.equal(agent.data.replyTools["s" + kTurn.seq], "convert");
  agent.toggleReplyTools(click({seq:kTurn.seq, tool:"rewrite"}));
  assert.equal(agent.data.replyTools["s" + kTurn.seq], "rewrite");
  agent.toggleReplyTools(click({seq:kTurn.seq, tool:"rewrite"}));
  assert.equal(agent.data.replyTools["s" + kTurn.seq], "");
  agent.togglePost(click({ seq: kTurn.seq }));
  assert.equal(agent.data.openPosts[kTurn.seq], true);
  await agent.copy(click({ seq:kTurn.seq, text: kTurn.card.socialPost, kind: "knowledge" }));
  assert.equal(clipboard, kTurn.card.socialPost);

  // A quote survives a lost approval response. Replaying that card retrieves the same image.
  for (const action of ["approve", "cancel", "retry"])
    assert.ok(wxml.includes(`data-action="${action}" bindtap="decideKnowledgeImage"`));
  const balance = (await api.request("state")).credits;
  const convert = click({ card: kTurn.card, kind: "story_series" });
  await Promise.all([agent.convertConsult(convert), agent.convertConsult(convert)]);
  const quoteTurn = agent.data.turns.at(-1);
  assert.equal(quoteTurn.kind, "knowledge_quote");
  assert.equal(quoteTurn.quote.count, 3);
  assert.equal(quoteTurn.quote.cost, 4);
  assert.equal(agent.data.turns.filter(t => t.kind === "knowledge_quote").length, 1);
  assert.equal((await api.request("state")).credits, balance);
  const approve = click({ quote: quoteTurn.quote, action: "approve" });
  await agent.decideKnowledgeImage(approve);
  const drawing = agent.data.turns.at(-1).knowledgeCard;
  assert.equal(drawing.pages.length, 3);
  const seq = agent.data.turns.at(-1).seq;
  const oldDownload = api.download;
  api.download = async () => "/tmp/mock";
  wx.saveImageToPhotosAlbum = o => o.fail({ errMsg: "deny" });
  wx.getSetting = o => o.success({ authSetting: { "scope.writePhotosAlbum":false } });
  wx.showModal = o => o.success({ confirm:false });
  await agent.saveKnowledgeCard(click({ seq, url:drawing.pages[0].imageUrl }));
  assert.match(agent.data.error, /未允许保存/);
  assert.ok(!toasts.some(label => label.includes("已保存到相册")));
  wx.saveImageToPhotosAlbum = o => o.success();
  await agent.saveKnowledgeCard(click({ seq, url:drawing.pages[0].imageUrl }));
  assert.equal(toasts.at(-1), "已保存到相册");
  wx.shareFileMessage = o => o.fail({ errMsg:"shareFileMessage:fail cancel" });
  await agent.shareDrawing(click({seq, url:drawing.pages[0].svgUrl, name:"sample.svg"}));
  api.download = oldDownload;
  const oldClipboard = wx.setClipboardData;
  wx.setClipboardData = o => o.fail({errMsg:"failure"});
  await agent.copy(click({seq:kTurn.seq, text:kTurn.card.socialPost}));
  wx.setClipboardData = oldClipboard;
  for (let n=0;n<50 && uses.length<10;n++) await delay(20);
  assert.deepEqual(uses.filter(u => u.outcome !== "click").map(u=>u.outcome).sort(),
    ["cancelled","denied","failed","success","success"]);
  assert.equal(uses.length,10);
  assert.ok(uses.every(u=>u.status===200 && !u.text && !u.url));
  assert.equal(new Set(uses.map(u=>u.attempt)).size,5);
  await agent.decideKnowledgeImage(approve);
  assert.equal(agent.data.turns.at(-1).knowledgeCard.id, drawing.id);
  assert.equal((await api.request("state")).credits, balance - 4);
  await agent.restyleKnowledgeCard(click({ card: kTurn.card, format: "story_series", theme: "film" }));
  const restyle = agent.data.turns.at(-1).quote;
  assert.equal(restyle.theme, "film");
  await agent.decideKnowledgeImage(click({ quote: restyle, action: "cancel" }));
  assert.equal(agent.data.turns.at(-1).quote.status, "cancelled");
  assert.equal((await api.request("state")).credits, balance - 4);

  await agent.convertConsult(click({ card: kTurn.card, kind: "story_dialogue" }));
  const first = agent.data.turns.at(-1).quote;
  await agent.decideKnowledgeImage(click({ quote: first, action: "approve" }));
  const failed = agent.data.turns.at(-1).quote;
  assert.equal(failed.status, "failed");
  await agent.decideKnowledgeImage(click({ quote: failed, action: "retry" }));
  const renewed = agent.data.turns.at(-1).quote;
  assert.equal(renewed.status, "quoted");
  assert.notEqual(renewed.quoteId, first.quoteId);
  assert.equal((await api.request("state")).credits, balance - 4);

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
  assert.ok(pbTurn.card.campaignId && pbTurn.card.selectableMaterials.length);

  // 5. Speech readback includes highlight + steps
  const { spokenReply } = load(join(root, "miniprogram/lib/agent-speech.js"));
  assert.match(spokenReply([quoteTurn]), /4 积分.*确认制作/);
  const spoken = spokenReply([pbTurn]);
  assert.ok(spoken.includes(pbTurn.card.highlight));
  assert.ok(spoken.includes(pbTurn.card.steps[0]));

  assert.ok(!agent.data.scenarios.some(s => s.id === "sales"));
  await agent.runConsult("sales_coach", "顾客对比两份不同规格的报价，怎么回？");
  const reply = agent.data.turns.at(-1);
  assert.ok(reply.card.sayDirectly);
  await agent.copy(click({seq:reply.seq,text:reply.card.sayDirectly}));
  assert.equal(clipboard,reply.card.sayDirectly);

  // 6. P0 Business Skills on Native MiniProgram: economics check, referral shareTemplate, and follow-up cadence
  const econPick = playbookSc.picks.find((p) => p.label === "先算账再搞");
  assert.ok(econPick, "economics quick pick present");
  await agent.tapScenario(click({ item: playbookSc }));
  await agent.tapConsultPick(click({ item: econPick }));
  const econTurn = agent.data.turns.at(-1);
  assert.equal(econTurn.card.businessSkill.id, "business_offer_economics");
  assert.ok(econTurn.card.economicsCheck && econTurn.card.economicsCheck.summary);

  const refPick = playbookSc.picks.find((p) => p.label === "老带新");
  assert.ok(refPick);
  await agent.tapConsultPick(click({ item: refPick }));
  const refTurn = agent.data.turns.at(-1);
  assert.equal(refTurn.card.businessSkill.id, "business_retention_referral");
  assert.ok(refTurn.card.shareTemplate);
  await agent.copy(click({ seq: refTurn.seq, text: refTurn.card.shareTemplate, kind: "playbook" }));
  assert.equal(clipboard, refTurn.card.shareTemplate);

  const followupPick = playbookSc.picks.find((p) => p.label === "聊完没下文");
  assert.ok(followupPick, "follow-up quick pick present");
  await agent.tapScenario(click({ item: playbookSc }));
  await agent.tapConsultPick(click({ item: followupPick }));
  const fuTurn = agent.data.turns.at(-1);
  assert.equal(fuTurn.card.businessSkill.id, "business_sales_followup");
  assert.equal(fuTurn.card.followUpCadence.length, 3);
  await agent.copy(click({ seq: fuTurn.seq, text: fuTurn.card.followUpCadence[0].text, kind: "sales_coach" }));
  assert.equal(clipboard, fuTurn.card.followUpCadence[0].text);

  // 7. P1 Business Skills on Native MiniProgram: group ops, local alliance, and 5-min postmortem candidate memory
  const groupPick = playbookSc.picks.find((p) => p.label === "微信群活跃");
  assert.ok(groupPick, "group ops quick pick present");
  await agent.tapScenario(click({ item: playbookSc }));
  await agent.tapConsultPick(click({ item: groupPick }));
  const groupTurn = agent.data.turns.at(-1);
  assert.equal(groupTurn.card.businessSkill.id, "business_private_group_ops");
  assert.equal(groupTurn.card.groupSchedule.length, 3);
  assert.ok(groupTurn.card.shareTemplate);
  await agent.copy(click({ seq: groupTurn.seq, text: groupTurn.card.groupSchedule[0].text, kind: "playbook" }));
  assert.equal(clipboard, groupTurn.card.groupSchedule[0].text);

  const alliancePick = playbookSc.picks.find((p) => p.label === "异业互推");
  assert.ok(alliancePick, "local alliance quick pick present");
  await agent.tapConsultPick(click({ item: alliancePick }));
  const allianceTurn = agent.data.turns.at(-1);
  assert.equal(allianceTurn.card.businessSkill.id, "business_local_alliance");
  assert.equal(allianceTurn.card.alliancePartners.length, 3);
  assert.ok(allianceTurn.card.shareTemplate);

  await agent.runConsult("playbook", "周末活动来了 30 个人，成交 6 单，花了 240 元，帮我复盘划不划算");
  const pmTurn = agent.data.turns.at(-1);
  assert.equal(pmTurn.card.businessSkill.id, "business_campaign_postmortem");
  assert.equal(pmTurn.card.postmortem.verdict, "healthy");
  assert.ok(pmTurn.card.memoryCandidateId);
  assert.ok(
    agent.data.candidate && agent.data.candidate.id === pmTurn.card.memoryCandidateId,
    "postmortem candidate memory surfaced for 1-tap confirmation",
  );

  // 8. P2 Business Skills + Diagnosis Router on Native MiniProgram: diagnosis -> tapNextPick, calendar & drill
  const diagPick = playbookSc.picks.find((p) => p.label === "生意诊断");
  assert.ok(diagPick, "business diagnosis pick present");
  await agent.tapConsultPick(click({ item: diagPick }));
  const diagTurn = agent.data.turns.at(-1);
  assert.equal(diagTurn.card.businessSkill.id, "business_diagnosis");
  assert.equal(diagTurn.card.businessDiagnosis.nextPicks.length, 3);
  await agent.tapNextPick(click({ item: diagTurn.card.businessDiagnosis.nextPicks[1] }));
  const calTurn = agent.data.turns.at(-1);
  assert.equal(calTurn.card.businessSkill.id, "business_seasonal_calendar");
  assert.equal(calTurn.card.calendarPlan.length, 3);
  assert.ok(calTurn.card.shareTemplate);

  const drillPick = playbookSc.picks.find((p) => p.label === "模拟对练");
  assert.ok(drillPick, "staff drill pick present");
  await agent.tapScenario(click({ item: playbookSc }));
  await agent.tapConsultPick(click({ item: drillPick }));
  const drillTurn = agent.data.turns.at(-1);
  assert.equal(drillTurn.card.businessSkill.id, "business_staff_drill");
  assert.equal(drillTurn.card.drillPack.drillQuestions.length, 3);

  // Native entry and follow-up form use the real API and the page's workspace.
  const helper = load(join(root, "miniprogram/pages/home/assistant.js"));
  const home = {
    ...helper.methods,
    data: structuredClone(helper.data),
    setData: agent.setData,
    workspace: agent.workspace,
    openHomeAgent(route, entry) {
      this.entry = entry;
    },
  };
  const practiceWxml = readFileSync(join(root, "miniprogram/pages/agent/practice.wxml"), "utf8");
  for (const m of practiceWxml.matchAll(/bind(?:tap|input|change)="(\w+)"/g)) {
    assert.equal(typeof agent[m[1]], "function", m[1]);
  }
  assert.equal(spokenReply([drillTurn]), drillTurn.card.drillPack.customerLine);
  assert.equal(spokenReply([calTurn]), calTurn.card.highlight);
  for (const [sc, label] of [[playbookSc, "生意日历"], [playbookSc, "模拟对练"]]) {
    home.homeTapScenario(click({item: sc}));
    assert.ok(home.data.homeFoldPicks && !home.data.homeMorePicks);
    home.homeToggleMorePicks();
    assert.equal(home.data.homeMorePicks, true);
    const pick = home.data.homeActivePicks.find(p => p.label === label);
    assert.ok(pick);
    home.homeTapPick(click({item: pick}));
    assert.equal(home.entry.consult.query, pick.query);
  }
  const groupCases = require("./business-picks.json");
  assert.ok(wxml.includes('bindtap="pickGroup"') && wxml.includes("data-photo-kind"));
  assert.ok(
    readFileSync(join(root, "miniprogram/pages/home/home.wxml"), "utf8").includes(
      'bindtap="homePickGroup"',
    ),
  );
  for (const [label, kind, group] of groupCases) {
    const scenario = playbookSc;
    home.homeTapScenario(click({ item: scenario }));
    home.homePickGroup(click({ group }));
    assert.ok(home.data.homePickGroups.includes(group));
    const item = home.data.homeActivePicks.find(
      (p) => p.group === home.data.homePickGroupName && p.label === label,
    );
    assert.ok(item, label);
    home.homeTapPick(click({ item }));
    assert.equal(home.entry.consult.mode, item.mode || scenario.mode);
    assert.equal(home.entry.consult.query, item.query);
    await agent.tapScenario(click({ item: scenario }));
    agent.pickGroup(click({ group }));
    assert.ok(agent.data.pickGroups.includes(group));
    const pick = agent.data.consultPicks.find(
      (p) => p.group === agent.data.pickGroupName && p.label === label,
    );
    await agent.tapConsultPick(click({ item: pick }));
    const turn = agent.data.turns.at(-1);
    assert.equal(turn.card.businessAction.kind, kind);
    assert.deepEqual([...turn.card.convertActions], []);
    if (kind === "storefront" || kind === "deal_page") {
      agent.uploadScreenshotReply(click({ photoKind: kind, seq: turn.seq }));
      await imageUpload;
      const photo = agent.data.turns.at(-1);
      assert.notEqual(photo.seq, turn.seq);
      assert.equal(photo.card.businessAction.kind, kind);
      assert.ok(photo.card.businessAction.checks[0].includes("未能读清"));
    }
    if (kind === "redemption") {
      const refine = click({
        seq: turn.seq,
        mode: turn.card.mode,
        prefix: turn.card.businessAction.prefix,
      });
      refine.detail.value = "售出100张，退款5张，核销20张";
      agent.businessInput(refine);
      await agent.businessRefine(refine);
      const output = agent.data.turns.at(-1).card.businessAction.metrics;
      assert.equal(output.find((m) => m.label === "核销率").value, "21.05%");
    }
  }
  for (const [scenario, label, kind] of [
    [playbookSc,"今日待办","todo"], [playbookSc,"内容获客","leads"],
    [playbookSc,"帮顾客选","decision"], [playbookSc,"首购到二购","second"],
    [playbookSc,"空档补位","slots"], [playbookSc,"分段复盘","review"],
  ]) {
    const pick = scenario.picks.find(p => p.label === label);
    assert.ok(pick, label);
    await agent.tapScenario(click({item:scenario}));
    await agent.tapConsultPick(click({item:pick}));
    const turn = agent.data.turns.at(-1);
    assert.equal(turn.card.businessAction.kind,kind);
    const script = turn.card.businessAction.scripts[0];
    if (script) {
      await agent.copy(click({seq:turn.seq,text:script.text,kind:turn.card.mode}));
      assert.equal(clipboard,script.text);
    }
  }
  const review = agent.data.turns.at(-1);
  const event = click({seq:review.seq,mode:review.card.mode,prefix:review.card.businessAction.prefix});
  event.detail.value = "咨询40人，预约15人，到店10人，成交6单，花了300元";
  agent.businessInput(event);
  await agent.businessRefine(event);
  assert.match(agent.data.turns.at(-1).card.postmortem.summary,/37.5%.*66.7%.*60%/);

  await agent.runConsult("playbook","明天下午3点提醒我给小周发报价");
  const draft = agent.data.turns.at(-1).card.businessAction.drafts[0];
  assert.match(draft.due,/T15:00$/);
  assert.ok(wxml.includes('bindtap="businessRefine"') && wxml.includes('<business-desk'));
  assert.ok(readFileSync(join(root, "miniprogram/pages/home/home.wxml"),"utf8").includes("<business-desk"));
  const deskPath = join(root, "miniprogram/components/business-desk/business-desk");
  load(deskPath+".js");
  const desk = {...componentDefinition.methods, setData:agent.setData,
    triggerEvent(name,detail) {
      if (name === "editing") return agent.deskState({detail});
      assert.equal(name,"changed");
      agent.updateBusinessTodos({detail});
    },
    data:{...structuredClone(componentDefinition.data),summary:agent.data.businessTodos}};
  for (const m of readFileSync(deskPath+".wxml","utf8").matchAll(/bind(?:tap|input|change)="(\w+)"/g)) {
    assert.equal(typeof desk[m[1]],"function",m[1]);
  }
  await desk.idea(click({}));
  assert.equal(agent.data.deskEditing, true);
  assert.equal(desk.data.draft.title, "");
  assert.equal(desk.data.extra, false);
  desk.moreFields();
  assert.equal(desk.data.extra, true);
  await desk.cancel();
  assert.equal(agent.data.deskEditing, false);
  await desk.idea(click({item:draft}));
  assert.equal(desk.data.draft.title,draft.title);
  assert.equal(desk.data.rows.length,0);
  const input = (key,value,list) => desk.input({...click({key,list}),detail:{value}});
  input("day",desk.data.board.clock.slice(0,10));
  input("time","00:00");
  await desk.save();
  assert.equal(desk.data.error,"");
  assert.equal(agent.data.businessTodos.dueCount,1);
  const firstTodo = desk.data.rows[0];
  desk.edit(click({item:firstTodo}));
  assert.equal(desk.data.draft.id, firstTodo.id);
  await desk.cancel();
  desk.toggle();
  await desk.idea(click({item:firstTodo}));
  assert.equal(desk.data.draft.id, firstTodo.id);
  assert.equal(desk.data.extra, true);
  input("status",2,"statuses");
  input("outcome","已发报价");
  await desk.save();
  assert.equal(desk.data.rows.length,0);
  desk.more();
  assert.equal(desk.data.rows[0].outcome,"已发报价");
  assert.equal(desk.data.rows[0].status,"已完成");
  assert.equal((await api.request("agent")).businessTodos.dueCount,0);

  const practice = seq => agent.data.turns.find(t => t.seq === seq).card.practice;
  const update = (seq, field, value) =>
    agent.practiceInput({...click({seq, field}), detail:{value}});
  const cal = calTurn.seq, drill = drillTurn.seq;
  const quota = agent.data.consultQuota;
  agent.practiceToggle(click({seq:cal, field:"edit"}));
  update(cal, "day", "8");
  update(cal, "goal", "1");
  await agent.practiceSubmit(click({seq:cal, op:"plan"}));
  assert.equal(practice(cal).goal, "复购");
  assert.equal(practice(cal).date, practice(cal).dates[8].date);
  assert.equal((await api.request("agent/business-todos")).items.length, 0);
  await agent.practiceSubmit(click({seq:cal, op:"save"}));
  assert.ok(practice(cal).saved);
  assert.equal((await api.request("agent/business-todos")).items.length, 3);
  agent.practiceToggle(click({seq:drill, field:"demo"}));
  assert.ok(agent.data.practiceDrafts["s"+drill].demo);
  update(drill, "answer", "别想了，网上都是假货");
  await agent.practiceSubmit(click({seq:drill, op:"answer"}));
  assert.match(practice(drill).feedback.warning, /贬低/);
  update(drill, "answer", "理解，方便一起看看规格吗？");
  await agent.practiceSubmit(click({seq:drill, op:"answer"}));
  assert.equal(practice(drill).revision, 2);
  assert.equal(practice(drill).feedback.score, 3);
  assert.deepEqual((await api.request("agent")).consultQuota, quota);
  await agent.tapNextPick(click({item:drillTurn.card.drillPack.drillQuestions[0]}));
  assert.equal(agent.data.turns.at(-1).card.practice.scenario,"pressure");

  const auditPick = playbookSc.picks.slice(0, 6).find(p => p.label === "发布前检查");
  assert.ok(auditPick && agent.data.copyAuditEnabled);
  assert.ok(wxml.includes('bindtap="checkCopy"') && practiceWxml.includes('bindtap="checkCopy"'));
  const used = agent.data.consultQuota.used;
  await agent.tapScenario(click({item:playbookSc}));
  await agent.tapConsultPick(click({item:auditPick}));
  const audit = agent.data.turns.at(-1).seq;
  assert.equal(practice(audit).report, null);
  assert.equal(agent.data.consultQuota.used, used);
  const original = "全网最好的茶，加微信下单。";
  update(audit, "text", original);
  update(audit, "channel", "2");
  await agent.practiceSubmit(click({seq:audit, op:"audit"}));
  assert.equal(practice(audit).channel, "小红书");
  assert.equal(practice(audit).report.edits, 2);
  assert.equal(spokenReply(agent.data.turns), practice(audit).report.summary);
  agent.editAudit(click({seq:audit, suggest:true}));
  assert.equal(agent.data.practiceDrafts["s"+audit].text, "茶，加微信下单。");
  update(audit, "channel", "1");
  await agent.practiceSubmit(click({seq:audit, op:"audit"}));
  assert.equal(practice(audit).report.edits, 0);
  assert.equal(practice(audit).original, original);
  assert.equal(agent.data.consultQuota.used, used+1);
  const existing = agent.data.turns.find(t => t.seq === cal).card.shareTemplate;
  await agent.checkCopy(click({text:existing}));
  const checked = agent.data.turns.at(-1).card.practice;
  assert.equal(checked.channel, "朋友圈");
  assert.equal(checked.report.text, existing);
  assert.equal((await api.request("agent")).consultQuota.used, used+2);

  await agent.generatePlan(7);
  const planTurn = agent.data.turns.at(-1);
  const plan = planTurn.plan;
  assert.equal(plan.items.length, 7);
  agent.togglePlanDay(click({seq:planTurn.seq, index:2}));
  assert.equal(agent.data.planDays["s"+planTurn.seq], 2);
  await agent.planAction(click({planId:plan.id,index:2,action:"replace"}));
  const updatedTitle = agent.data.turns.at(-1).plan.items[2].title;
  assert.notEqual(updatedTitle, plan.items[2].title);
  await agent.planAction(click({planId:plan.id,index:3,action:"skip"}));
  const savedPlan = agent.data.turns.at(-1).plan;
  assert.equal(savedPlan.items[2].title, updatedTitle);
  assert.equal(savedPlan.items[3].status, "skipped");
  assert.equal(savedPlan.items[0].title, plan.items[0].title);
  assert.equal((await api.request("agent")).consultQuota.used, used+3);
  assert.equal((await api.request("state")).credits, balance-4);
  const designs = playbookSc.picks.filter(p => p.group === "设计校样");
  assert.equal(designs.length, 7);
  for (const item of designs.slice(-2)) {
    home.setData({homeText:""});
    home.homeTapScenario(click({item:playbookSc}));
    home.homePickGroup(click({group:item.group}));
    home.homeTapPick(click({item}));
    assert.equal(home.data.homeText, item.query);
    agent.setData({text:""});
    agent.tapScenario(click({item:playbookSc}));
    agent.tapConsultPick(click({item}));
    assert.equal(agent.data.consultMode, "");
    assert.equal(agent.data.text, item.query);
    await agent.send();
    const turn = agent.data.turns.at(-1);
    const report = turn.card.design;
    if (report.states) {
      assert.equal(report.states.length, 6);
      assert.match(turn.reviewText, /键盘验收/);
    } else {
      assert.ok(turn.proofScale > 0);
      let fileText, cleaned;
      wx.env = {USER_DATA_PATH:temp};
      wx.getFileSystemManager = () => ({
        writeFileSync: (file, text) => { fileText = text; },
        unlink: ({filePath}) => { cleaned = filePath; },
      });
      wx.shareFileMessage = o => {
        assert.match(o.fileName, /\.svg$/);
        o.complete();
        assert.equal(cleaned, o.filePath);
      };
      agent.exportProof(click({seq:turn.seq,format:"svg"}));
      assert.match(fileText, /<text [^>]+>¥28<\/text>/);
      delete wx.shareFileMessage;
      await agent.exportProof(click({seq:turn.seq,format:"json"}));
      assert.equal(JSON.parse(clipboard).layers.at(-1).text, "¥28");
    }
  }
  assert.equal((await api.request("agent")).consultQuota.used, used+5);
  assert.equal((await api.request("state")).credits, balance-4);
  agent.onHide();

  // Sales support is available on request in regular chat, outside the home recommendations.
  await api.request("agent/profile/quick", "POST", { industry: "蔬菜 / 生鲜商超", businessRole: "staff_sales" });
  home.homeVisible = true;
  home.setData({ homeVerified: true, personalAgent: true, homeRefreshOffset: 0 });
  await home.loadHomePending();
  const produce = home.data.homeLeadRec;
  assert.equal(produce.tab, "讲产品");
  assert.ok(!home.data.homeScenarios.some(item => item.id === "sales"));
  const dock = home.data.homeDock;
  assert.deepEqual(Array.from(dock, x => x.id), ["poster", "knowledge", "video", "material", "playbook"]);
  home.setData({homeText:"本周主推"});
  home.homeTapScenario(click({item:dock[0]}));
  assert.equal(home.data.homeText, "做一张海报，本周主推");
  home.homeTapScenario(click({item:dock[2]}));
  assert.equal(home.data.homeText, "做一条短视频，本周主推");
  home.homeTapScenario(click({item:dock[1]}));
  home.homeTapPick(click({item:home.data.homeActivePicks[0]}));
  assert.equal(home.data.homeText, "图解科普，本周主推");
  home.setData({homeText:"",homeHasText:false,homeDraftFocus:false});
  await home.homeCopyRec(click({ text: home.data.homeRecText }));
  assert.equal(clipboard, produce.copyText);
  home.homeTapRec(click({ item: produce }));
  app.globalData.agentEntry = home.entry;
  const produceChat = page("agent");
  produceChat.onLoad({ mode: "new" });
  await produceChat.onShow();
  assert.equal(produceChat.data.turns.at(-1).card.socialPost, clipboard);
  produceChat.input({detail:{value:"顾客担心这菜打过药吗，怎么回？"}});
  await produceChat.send();
  const answer = produceChat.data.turns.at(-1);
  assert.match(answer.card.sayDirectly, /农残.*检测记录/);
  produceChat.selectSuggestion(click({ seq: answer.seq, index: 1 }));
  const follow = answer.card.nextReplies[produceChat.data.replySelection["s" + answer.seq]];
  assert.match(follow.label, /查不到/);
  await produceChat.copy(click({ seq: answer.seq, text: follow.text, part: "follow" }));
  assert.match(clipboard, /没法确认/);
  assert.doesNotMatch(clipboard, /零农残|最在意|预算/);
  produceChat.setData({ text:"未发出的海报草稿" });
  produceChat.toggleCustomerFollow();
  produceChat.inputCustomerFollow({ detail:{ value:"如果这批查不到报告怎么办？" } });
  await produceChat.sendCustomerFollow(click({ seq:answer.seq }));
  const next = produceChat.data.turns.at(-1);
  assert.match(next.card.sayDirectly, /没法确认农残/);
  assert.equal(produceChat.data.text, "未发出的海报草稿");
  assert.equal(produceChat.data.customerFollowText, "");
  assert.equal(produceChat.data.customerFollowOpen, false);
  const beforeReview = produceChat.data.consultQuota;
  const option = next.card.nextReplies[0];
  produceChat.toggleCustomerFollow();
  produceChat.inputCustomerFollow({ detail:{ value:option.label } });
  assert.equal(produceChat.data.customerFollowFree, true);
  await produceChat.sendCustomerFollow(click({ seq:answer.seq }));
  assert.equal(produceChat.data.turns.at(-1).seq, next.seq);
  await produceChat.sendCustomerFollow(click({ seq:next.seq }));
  assert.equal(produceChat.data.turns.at(-1).card.sayDirectly, option.text);
  assert.deepEqual(produceChat.data.consultQuota, beforeReview);
  produceChat.setData({text:""});
  await produceChat.fresh();
  produceChat.input({detail:{value:"老客要求插单，会耽误其他订单，怎么办？"}});
  await produceChat.send();
  const decision = produceChat.data.turns.at(-1).card;
  assert.equal(decision.businessAction.internal, true);
  assert.match(decision.sayDirectly, /已确认/);
  assert.equal(decision.convertActions.length, 0);
  produceChat.input({detail:{value:"他可以多付加急费呢"}});
  await produceChat.send();
  assert.match(produceChat.data.turns.at(-1).card.sayDirectly, /失约/);
  produceChat.input({detail:{value:"那怎么跟顾客说"}});
  await produceChat.send();
  const orderDraft = produceChat.data.turns.at(-1).card;
  assert.equal(orderDraft.businessAction.internal, false);
  assert.doesNotMatch(orderDraft.sayDirectly, /利润|成本|返工余量/);
  produceChat.onHide();

  await api.request("agent/profile/quick", "POST", {industry:"火锅", product:"牛肉火锅", businessRole:"store_owner"});
  await home.loadHomePending();
  home.homeTapScenario(click({item:home.data.homeDock.find(x => x.id === "playbook")}));
  home.homeTapPick(click({item:home.data.homeActivePicks.find(x => x.target === "today")}));
  assert.equal(home.data.homeActiveScenario, "today");
  assert.ok(home.data.storyEnabled);
  home.storyInput({detail:{value:"今天我按人数帮顾客划掉了两道菜"}});
  home.writeStory();
  app.globalData.agentEntry = home.entry;
  const storyPage = page("agent");
  t.after(() => storyPage.onHide());
  storyPage.onLoad({mode:"new"});
  await storyPage.onShow();
  const story = storyPage.data.turns.at(-1).card;
  assert.match(story.socialPost, /划掉/);
  assert.match(story.shot, /手/);
  assert.ok(storyPage.data.candidate.shopHabit);
  assert.equal((await api.request("agent")).shopHabit, null);
  await storyPage.decideMemory(click({accept:"1"}));
  storyPage.onHide();
  await home.loadHomePending();
  assert.match(home.data.shopHabit.value, /划掉/);
  await desk.idea(click({}));
  input("title","核对店里听到的反馈");
  input("day",desk.data.board.clock.slice(0,10));
  desk.reasonInput({detail:{value:"听说老板会帮人看菜量"}});
  assert.ok(desk.data.board.habitRef);
  desk.confirmReason();
  await desk.save();
  assert.equal(desk.data.error,"");
  assert.equal(desk.data.board.items.find(x => x.reason).reason_ref, desk.data.board.habitRef);
  home.homeStartPlan(click({days:7}));
  app.globalData.agentEntry = home.entry;
  const weekPage = page("agent");
  t.after(() => weekPage.onHide());
  weekPage.onLoad({mode:"new"});
  await weekPage.onShow();
  const week = weekPage.data.turns.find(turn => turn.kind === "content_plan").plan;
  assert.equal(week.items.length,7);
  assert.match(week.items[0].title,/菜量/);
  weekPage.onHide();
  home.editHabit();
  home.habitInput({detail:{value:"先问顾客喜欢哪种锅底"}});
  await home.saveHabit(click({active:"1"}));
  assert.equal(home.data.shopHabit.value,"先问顾客喜欢哪种锅底");
  await home.saveHabit(click({active:"0"}));
  assert.equal((await api.request("agent")).shopHabit.active,0);

  await api.request("agent/profile/quick", "POST", {industry:"服装 / 鞋包", product:"牛仔裤", businessRole:"store_owner"});
  await home.loadHomePending();
  assert.match(home.data.shopQuestion, /版型/);
  assert.equal(home.data.shopHabit, null);
  home.storyInput({detail:{value:"我让客人坐下再量裤脚，因为我怕露出脚踝"}});
  home.writeStory();
  app.globalData.agentEntry = home.entry;
  const garment = page("agent");
  t.after(() => garment.onHide());
  garment.onLoad({mode:"new"});
  await garment.onShow();
  assert.match(garment.data.turns.at(-1).card.shopInsight.focus, /裤脚/);
  await garment.decideMemory(click({accept:"1"}));
  garment.onHide();
  await home.loadHomePending();
  assert.match(home.data.shopHabit.value,/露出脚踝/);
  home.storyInput({detail:{value:"我拿衬衫到窗边比颜色，因为我怕暖灯把白色照黄"}});
  home.writeStory();
  app.globalData.agentEntry = home.entry;
  const shirt = page("agent");
  t.after(() => shirt.onHide());
  shirt.onLoad({mode:"new"});
  await shirt.onShow();
  await shirt.decideMemory(click({accept:"1"}));
  shirt.onHide();
  await home.loadHomePending();
  assert.equal(home.data.shopHabits.length, 2);
  home.homeStartPlan(click({days:30}));
  app.globalData.agentEntry = home.entry;
  const monthPage = page("agent");
  t.after(() => monthPage.onHide());
  monthPage.onLoad({mode:"new"});
  await monthPage.onShow();
  const month = monthPage.data.turns.find(turn => turn.kind === "content_plan");
  assert.equal(month.plan.items.length,30);
  assert.equal(new Set(month.plan.items.map(i=>i.shopRef)).size,2);
  monthPage.togglePlanDay(click({seq:month.seq,index:29}));
  assert.equal(monthPage.data.planDays["s"+month.seq],29);
  for (const outcome of ["有人问","成交",""]) {
    await monthPage.planAction(click({planId:month.plan.id,index:29,action:"feedback",
      itemKey:month.plan.items[29].itemKey,outcome}));
    const refreshed = monthPage.data.turns.find(turn => turn.kind === "content_plan");
    assert.equal(refreshed.plan.items[29].outcome?.value || "",outcome);
  }
  monthPage.onHide();
  const firstId = home.data.shopHabit.id;
  home.switchHabit();
  assert.notEqual(home.data.shopHabit.id,firstId);
  await home.saveHabit(click({active:"0"}));
  assert.equal(home.data.shopHabit.id,firstId);
  assert.equal(home.data.shopHabits.filter(h=>h.active).length,1);

  // Exercise the native ballot controls separately from the server-side eligibility tests.
  const ballot = page("blind");
  ballot.setData({ review:{id:"fixture"}, samples:["A","B"].map(slot=>({slot,reason:""})) });
  ballot.rate(click({slot:"A",answer:"yes"}));
  ballot.rate(click({slot:"B",answer:"no"}));
  assert.equal(ballot.data.readyToSubmit,false);
  ballot.reason({...click({slot:"B"}),detail:{value:"口播不自然"}});
  ballot.slotMinutes({...click({slot:"A"}),detail:{value:"0"}});
  ballot.slotMinutes({...click({slot:"B"}),detail:{value:"2.5"}});
  ballot.choose(click({key:"A"}));
  assert.equal(ballot.data.readyToSubmit,true);
  const request = api.request;
  api.request = async (path,method,answer) => {
    assert.equal(path,"agent/blind-reviews/fixture/answer");
    assert.equal(method,"POST");
    return {reveal:{...answer, versions:{A:{version:2},B:{version:3}},baseSlot:"A",
      endingComparison:{eligible:true}}};
  };
  await ballot.submit();
  api.request = request;
  assert.equal(ballot.data.shown[0].minutes,0);
  assert.equal(ballot.data.shown[1].minutes,2.5);
  assert.equal(ballot.data.shown[1].reason,"口播不自然");
});

test("截图只有编辑完成且明确确认后才能发送", async () => {
  const wx = {};
  const sandbox = { wx, module: { exports: {} } };
  vm.runInNewContext(readFileSync(resolve(__dirname, "../miniprogram/lib/review-shot.js"), "utf8"), sandbox);
  const {reviewShot} = sandbox.module.exports;
  wx.showModal = () => {};
  assert.equal(await reviewShot("raw"), null);
  wx.editImage = opts => opts.fail();
  assert.equal(await reviewShot("raw"), null);
  wx.editImage = opts => opts.success({tempFilePath:opts.src});
  assert.equal(await reviewShot("raw"), null);
  wx.editImage = opts => opts.success({tempFilePath:"cropped"});
  for (const confirm of [false, true]) {
    wx.showModal = opts => opts.success({confirm});
    assert.equal(await reviewShot("raw"), confirm ? "cropped" : null);
  }
});
