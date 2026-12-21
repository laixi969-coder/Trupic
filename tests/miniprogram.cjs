// Run with node --test tests/miniprogram.cjs after npm run setup.
// Native wx network/storage calls are adapted to Node. All API traffic hits real Flask.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { resolve, join, dirname } = require("node:path");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const { createServer } = require("node:net");
const { setTimeout: delay } = require("node:timers/promises");
const vm = require("node:vm");

test(
  "朋友圈拍照直出、成品后选稿与换版，以及原有创作和导出",
  { timeout: 300000 },
  async (t) => {
    const root = resolve(__dirname, "..");
    const temp = mkdtempSync(join(tmpdir(), "trupic-wx-"));
    const listener = createServer().listen(0, "127.0.0.1");
    await once(listener, "listening");
    const port = listener.address().port;
    await new Promise((done) => listener.close(done));
    const origin = "http://127.0.0.1:" + port;
    const staff = createServer().listen(0, "127.0.0.1");
    await once(staff, "listening");
    const staffPort = staff.address().port;
    await new Promise((done) => staff.close(done));
    const writer = require("node:http").createServer(async (req, res) => {
      let raw = "";
      for await (const chunk of req) raw += chunk;
      const { messages } = JSON.parse(raw);
      const input = JSON.parse(messages[1].content);
      const draft = { title: "今天这一杯，留给你", body: "看看杯中的颜色。", cta: "转一下杯子，看看奶纹绕到哪儿。" };
      let result = {};
      if (input["候选"]) result = {
        approved: [0, 1, 2],
        hooks: Object.entries(input["候选"]).map(([index, copy]) =>
          ({index: Number(index), hookFact: "杯壁", hookLine: copy.cta})),
      };
      else if ("优惠" in input) result = {
        options: ["今天这一杯，留给你", "慢慢喝，也一起慢慢聊", "杯边藏着一圈春天的绿"].map(title =>
          ({ ...draft, title, shareTo: "午休常一起喝茶的同事", reply: "帮我留个座。" })),
      };
      else if ("writingBrief" in input) result = input.plan?.original?.includes("店里的招牌")
        ? { title: "周末和老朋友坐一桌", body: "邀老朋友来尝尝店里的招牌。", cta: "问问朋友周末想点哪道招牌。" }
        : draft;
      else if (input.draft) result = { ok: true, headlineOk: true, closingOk: true,
        hookFact: input.source.includes("店里的招牌") ? "店里的招牌" : "杯壁", hookLine: input.draft.cta };
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ choices: [{ message: { content: JSON.stringify(result) } }] }));
    }).listen(0, "127.0.0.1");
    await once(writer, "listening");
    t.after(() => writer.close());
    const server = spawn(join(root, ".venv/bin/python"), ["-m", "server.app"], {
      cwd: root,
      env: { ...process.env, PORT: String(port), TRUPIC_STAFF_PORT: String(staffPort), TRUPIC_DATA: temp, TRUPIC_ADMIN_KEY: "wx-fixture-admin",
        TRUPIC_MODEL: "fixture-writer", TRUPIC_MODEL_URL: "http://127.0.0.1:" + writer.address().port + "/v1/chat/completions" },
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
    assert.ok(up, "service started");
    const storage = new Map(),
      app = { globalData: {} },
      downloads = [],
      errors = [],
      confirmations = [];
    let confirmChange = true;
    let route = "",
      pageDefinition, componentDefinition,
      album,
      clipboard;
    function transport(type) {
      return async (options) => {
        try {
          const headers = { ...options.header };
          let body;
          if (type === "upload") {
            body = new FormData();
            for (const [key, value] of Object.entries(options.formData || {})) body.append(key, value);
            const video = options.name === "video";
            body.append(
              options.name,
              new Blob([readFileSync(options.filePath)], {
                type: video ? "video/mp4" : "image/jpeg",
              }),
              video ? "sample.mp4" : "sample.jpg",
            );
          } else if (options.data) {
            headers["Content-Type"] = "application/json";
            body = JSON.stringify(options.data);
          }
          const res = await fetch(options.url, {
            method: type === "upload" ? "POST" : options.method || "GET",
            headers,
            body,
          });
          const response = {
            statusCode: res.status,
            header: Object.fromEntries(res.headers),
          };
          if (type === "file") {
            const path = join(temp, "file-" + require("node:crypto").randomUUID());
            require("node:fs").writeFileSync(
              path,
              Buffer.from(await res.arrayBuffer()),
            );
            downloads.push(path);
            response.tempFilePath = path;
          } else
            response.data =
              type === "upload" ? await res.text() : await res.json();
          options.success(response);
        } catch (e) {
          options.fail(e);
        }
      };
    }
    const wx = {
      request: transport("request"),
      uploadFile: transport("upload"),
      downloadFile: transport("file"),
      getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
      getStorageSync: (k) => storage.get(k),
      setStorageSync: (k, v) => storage.set(k, structuredClone(v)),
      switchTab: (o) => (route = o.url),
      navigateTo: (o) => (route = o.url),
      redirectTo: (o) => (route = o.url),
      navigateBack: () => (route = "back"),
      showToast: () => {},
      showModal(o) {
        if (!o.success) return errors.push(o.content);
        confirmations.push(o.title);
        o.success({ confirm: confirmChange, cancel: !confirmChange });
      },
      pageScrollTo: () => {},
      setClipboardData: (o) => { clipboard = o.data; o.success?.(); },
      saveVideoToPhotosAlbum: (o) => {
        album = o.filePath;
        o.success();
      },
      saveImageToPhotosAlbum: (o) => {
        album = o.filePath;
        o.success();
      },
      chooseMedia: (o) =>
        o.success({
          tempFiles: [
            { tempFilePath: o.mediaType?.includes("video") ? join(temp, "sample.mp4") : join(root, "miniprogram/images/tea.jpg") },
          ],
        }),
    };
    const modules = new Map();
    function load(file) {
      if (modules.has(file)) return modules.get(file);
      const module = { exports: {} };
      if (file.endsWith("/config.js"))
        return { development: origin, production: "" };
      const sandbox = {
        module,
        wx,
        require: (id) => load(resolve(dirname(file), id + ".js")),
        getApp: () => app,
        Page: (def) => (pageDefinition = def),
        Component: (def) => (componentDefinition = def),
        setTimeout,
        clearTimeout,
        console,
      };
      vm.runInNewContext(readFileSync(file, "utf8"), sandbox, {
        filename: file,
      });
      modules.set(file, module.exports);
      return module.exports;
    }
    function page(name) {
      const file = join(root, "miniprogram/pages", name, name + ".js");
      modules.delete(file);
      load(file);
      return {
        ...pageDefinition,
        data: structuredClone(pageDefinition.data),
        setData(data) {
          for (const [path, value] of Object.entries(data)) {
            const parts = path.split(".");
            const field = parts.pop();
            let target = this.data;
            for (const name of parts) target = target[name] ??= {};
            target[field] = value;
          }
        },
      };
    }
    const click = (data) => ({ currentTarget: { dataset: data } });
    const input = (value) => ({ detail: { value } });
    const api = load(join(root, "miniprogram/lib/api.js"));
    const firstVisit = page("home");
    firstVisit.onLoad();
    await firstVisit.onShow();
    assert.equal(firstVisit.data.homeShowProfile, true);
    assert.equal(firstVisit.data.homeOnboardStep, 1);
    assert.equal(firstVisit.data.homeDraftRole, "");
    firstVisit.homePickRole(click({id: "staff_sales"}));
    assert.equal(firstVisit.data.homeOnboardStep, 2);
    assert.equal((await api.request("agent")).industry, "");
    firstVisit.homeBackOnboardStep();
    assert.equal(firstVisit.data.homeOnboardStep, 1);
    firstVisit.homePickRole(click({id: "solo_advisor"}));
    assert.ok(firstVisit.data.homeIndustryResults.some(p => p.label.includes("自媒体")));
    await firstVisit.homeSkipOnboarding();
    await firstVisit.loadHomePending();
    assert.equal(firstVisit.data.homeShowProfile, false);
    firstVisit.onHide();
    const growth = page("promotion");
    growth.onLoad({});
    await growth.onShow();
    growth.setData({login:"wechat-owner",password:"wechat-fixture"});
    await growth.bind();
    assert.equal(growth.data.registered,true);
    const shared = growth.onShareAppMessage({target:{dataset:{query:growth.data.links[0].query}}});
    const invite = new URL("https://fixture.invalid"+shared.path).searchParams.get("invite");
    assert.ok(invite);
    app.globalData.handoff = { brief: "上一工作室的商品" };
    storage.set("trupic.quick", { brief: "上一工作室的草稿" });
    await growth.logout();
    assert.equal(app.globalData.handoff, null);
    assert.equal(storage.get("trupic.quick"), null);
    const joined = page("promotion");
    joined.onLoad({invite});
    joined.setData({login:"wechat-guest",password:"wechat-fixture"});
    await joined.bind();
    assert.equal(joined.data.registered,true);
    assert.equal(joined.data.error,"");
    app.globalData.quickPlan = { requestKey: "old-workspace" };
    storage.set("trupic.draft", { brief: "当前店铺的草稿" });
    await assert.rejects(api.request("account/login","POST",{login:"wechat-owner",password:"incorrect-password"}));
    assert.equal(storage.get("trupic.draft").brief, "当前店铺的草稿");
    const [signedIn, signedInState] = await Promise.all([
      api.request("account/login","POST",{login:"wechat-owner",password:"wechat-fixture"}),
      api.request("state"),
    ]);
    assert.equal(signedIn.ok, true);
    assert.equal(signedInState.login, "wechat-owner");
    assert.equal(app.globalData.quickPlan, null);
    assert.equal(storage.get("trupic.draft"), null);
    await growth.load();
    assert.equal(growth.data.invites[0].login,"wechat-guest");
    const home = page("home");
    home.onLoad();
    await home.toggleStudio();
    await home.preview();
    assert.ok(home.data.focusBrief);
    assert.match(home.data.briefError, /至少/);
    home.input(input("保留我的原创需求"));
    assert.equal(home.data.briefError, "");
    const gallery = page("inspiration");
    await gallery.onShow();
    assert.equal(gallery.data.samples.length, 20);
    for (const sample of gallery.data.samples.filter(row => row.id !== "style-product")) {
      gallery.open(click({ id: sample.id }));
      assert.ok(gallery.data.selected.sampleClosing);
      assert.ok(gallery.data.selected.typesetting.merchantFrame);
      gallery.use();
      await home.onShow();
      assert.equal(home.data.recipeId, sample.id);
      assert.equal(home.data.brief, sample.brief);
    }
    home.input(input("保留我的原创需求"));
    const style = gallery.data.samples.find(s => s.id === "style-riso");
    assert.match(style.prompt, /印色/);
    assert.equal(style.steps.length, 3);
    assert.equal((await fetch(style.img)).headers.get("content-type"), "image/webp");
    gallery.filter(click({ cat: "茶饮" }));
    assert.equal(gallery.data.samples.length, 1);
    gallery.open(click({ id: "industry-tea" }));
    gallery.togglePhotoPrompt();
    assert.equal(gallery.data.showPhotoPrompt, true);
    assert.match(gallery.data.selected.photoPrompt, /菱纹玻璃杯/);
    gallery.pickFont(input(gallery.data.selected.fontOptions.length + 1));
    assert.equal(gallery.data.selected.fontId, "art-title");
    assert.match(gallery.data.selected.previewPrompt, /黑纸/);
    gallery.use();
    assert.equal(app.globalData.sample.fontId, "art-title");
    await home.onShow();
    assert.equal(home.data.fontId, "art-title");
    home.input(input("保留我的原创需求"));
    route = "";
    gallery.open(click({ id: "industry-tea" }));
    const fontIndex = gallery.data.selected.fontOptions.findIndex(f => f.id === "oblique") + 1;
    gallery.pickFont(input(fontIndex));
    assert.equal(gallery.data.selected.previewFont, "得意黑");
    assert.match(gallery.data.selected.previewPrompt, /得意黑/);
    assert.equal((await fetch(gallery.data.selected.previewImage)).headers.get("content-type"), "image/webp");
    confirmChange = false;
    gallery.use();
    assert.equal(gallery.data.selected.id, "industry-tea");
    assert.equal(storage.get("trupic.draft").brief, "保留我的原创需求");
    assert.equal(route, "");
    assert.equal(app.globalData.sample, null);
    confirmChange = true;
    gallery.use();
    await home.onShow();
    assert.equal(home.data.topics.length, 2);
    assert.equal(route, "/pages/home/home");
    assert.match(home.data.brief, /抹茶/);
    home.addPhoto();
    for (let i = 0; i < 100 && !home.data.assetImage; i++) await delay(50);
    assert.ok(home.data.assetImage);
    const originalDownload = api.download;
    api.download = async () => { throw new Error("图片连接中断"); };
    await home.showPhoto();
    assert.equal(home.data.assetImage, "");
    assert.equal(home.data.photoError, "图片连接中断");
    api.download = originalDownload;
    await home.showPhoto();
    assert.equal(home.data.photoError, "");
    assert.ok(home.data.assetImage);
    await home.startMark();
    home.createSelectorQuery = () => ({
      select() {
        return this;
      },
      boundingClientRect(cb) {
        cb({ left: 0, top: 0, width: 400, height: 600 });
        return this;
      },
      exec() {},
    });
    home.markPoint({ changedTouches: [{ clientX: 100, clientY: 120 }] });
    home.markPoint({ changedTouches: [{ clientX: 300, clientY: 480 }] });
    assert.deepEqual(
      Array.from(home.data.identityRegion),
      [0.25, 0.2, 0.75, 0.8],
    );
    home.acceptPhoto();
    assert.equal(home.data.assetConfirmed, true);
    for (const kind of ["poster", "video", "copy"]) {
      home.changeKind(click({ kind }));
      if (kind === "poster") {
        home.selectFormat({ ...click({ key: "ratio" }), ...input(1) });
        home.selectFormat({ ...click({ key: "dpi" }), ...input(1) });
      }
      if (kind === "video") {
        await home.showPhoto();
        await home.startMark(click({ target: "detail" }));
        home.markPoint({ changedTouches: [{ clientX: 240, clientY: 300 }] });
        home.markPoint({ changedTouches: [{ clientX: 312, clientY: 390 }] });
        home.detailLabel(input("杯壁上的茶奶纹路"));
        home.acceptPhoto();
        assert.deepEqual(Array.from(home.data.identityRegion), [0.25, 0.2, 0.75, 0.8]);
        home.selectFormat({ ...click({ key: "ratio" }), ...input(4) });
        home.selectFormat({ ...click({ key: "resolution" }), ...input(0) });
      }
      await home.preview();
      assert.equal(route, "/pages/confirm/confirm");
      const confirm = page("confirm");
      confirm.onLoad();
      const p = confirm.data.preview;
      assert.equal(p.kind, kind);
      if (kind === "poster") {
        assert.equal(p.plan.posterRecipe.id, "industry-tea");
        assert.equal(p.plan.design.titleFace, "oblique");
        assert.ok(p.fullPosterPrompt.includes(gallery.data.samples[0].prompt));
      } else {
        assert.equal(p.plan.posterRecipe, undefined);
      }
      if (kind === "video") assert.equal(p.plan.markedDetail.label, "杯壁上的茶奶纹路");
      assert.equal(
        p.plan.design?.id,
        kind === "copy" ? undefined : gallery.data.samples[0].style,
      );
      if (p.requiresCopyChoice) {
        await confirm.submit();
        assert.equal(route, "/pages/confirm/confirm");
        await confirm.loadOptions();
        assert.ok(confirm.data.options.length >= 2, confirm.data.error);
        confirm.chooseCopy(input(confirm.data.options[1].token));
      }
      await confirm.submit();
      assert.ok(
        route.startsWith("/pages/result/result?job="),
        confirm.data.error,
      );
      const job = route.split("=").pop();
      await confirm.submit();
      assert.equal(route.split("=").pop(), job);
      const result = page("result");
      result.onLoad({ job });
      for (let i = 0; i < 1200; i++) {
        await result.refresh();
        result.stop();
        if (result.data.state === "complete") break;
        assert.notEqual(result.data.state, "failed", result.data.error);
        await delay(60);
      }
      assert.equal(result.data.state, "complete", result.data.error);
      assert.ok(result.data.version.title);
      if (kind === "copy") {
        result.copy();
        assert.ok(clipboard.includes(result.data.version.title));
      } else {
        await result.save();
        assert.ok(album);
        if (kind === "poster") {
          const bytes = readFileSync(album);
          assert.equal(bytes.readUInt32BE(16), 1080);
          assert.equal(bytes.readUInt32BE(20), 1080);
          assert.equal(p.plan.output.dpi, 150);
        } else {
          const probe = execFileSync(
            "ffprobe",
            [
              "-v",
              "error",
              "-select_streams",
              "v:0",
              "-show_entries",
              "stream=width,height",
              "-of",
              "csv=p=0",
              album,
            ],
            { encoding: "utf8" },
          );
          assert.equal(probe.trim(), "1280,720");
        }
      }
      if (kind === "poster") {
        const first = result.data.version;
        const originalImage = readFileSync(result.data.media);
        await result.revise(click({ action: "layout" }));
        while (result.job) {
          result.stop();
          assert.notEqual(result.data.state, "failed", result.data.error);
          await delay(80);
          await result.refresh();
        }
        assert.equal(result.data.version.n, 2);
        assert.equal(
          result.data.version.plan.design.id,
          first.layoutSuggestion.id,
        );
        assert.equal(result.data.version.body, first.body);
        assert.equal(
          originalImage.equals(readFileSync(result.data.media)),
          false,
        );
        await result.selectVersion(input(1));
        assert.equal(result.data.version.n, 1);
        await result.restore();
        assert.equal(result.data.work.current, 1);
        assert.equal(result.data.work.versions.length, 2);
      }
      if (kind === "video") {
        confirmChange = false;
        const existing = home.data.brief;
        home.useTopic(click({ id: home.data.topics[0].topicId }));
        assert.equal(home.data.brief, existing);
        confirmChange = true;
        home.useTopic(click({ id: home.data.topics[0].topicId }));
        assert.equal(home.data.brief, home.data.topics[0].brief);
      }
    }
    const mine = page("mine");
    await mine.load();
    mine.openFeedback();
    assert.equal(route, "/pages/feedback/feedback");
    const report = page("feedback");
    await report.onLoad();
    report.write(input("  "));
    await report.submit();
    assert.ok(report.data.error);
    const currentWorkspace = report.data.workspace;
    report.write(input("希望历史作品能加标签"));
    report.category(input("3"));
    report.contact(input("例子@example.test"));
    report.setData({workspace: "expired"});
    await report.submit();
    assert.ok(report.data.error);
    assert.equal(report.data.message, "希望历史作品能加标签");
    report.setData({workspace: currentWorkspace});
    wx.getFileSystemManager = () => ({
      readFile: o => o.success({data:readFileSync(o.filePath, o.encoding)}),
    });
    let seen = "";
    wx.previewImage = o => { seen = o.current || o.urls[0]; };
    await report.addImages();
    report.preview(click({path:report.data.images[0]}));
    assert.equal(seen, join(root, "miniprogram/images/tea.jpg"));
    report.removeImage(click({index:0}));
    assert.equal(report.data.images.length, 0);
    await report.addImages();
    report.chooseWork(input("1"));
    await Promise.all([report.submit(), report.submit()]);
    assert.equal(report.data.sent, true);
    assert.equal(report.data.message, "");
    await report.history();
    assert.equal(report.data.items.length, 1);
    const firstReport = report.data.items[0];
    assert.equal(firstReport.status, "待处理");
    assert.equal(firstReport.photos, 1);
    assert.ok(firstReport.result.title);
    await report.attachment(click({id:firstReport.id,position:0}));
    assert.equal(readFileSync(seen)[0], 0xff);
    report.onUnload();
    const workId = mine.data.works[0].id;
    page("result").dislike(click({work:workId,n:1}));
    assert.equal(route, "/pages/feedback/feedback?work=" + workId + "&n=1");
    const quickFeedback = page("feedback");
    await quickFeedback.onLoad({work:workId,n:"1"});
    assert.equal(quickFeedback.data.category, "出品不满意");
    quickFeedback.chooseReason(click({reason:"没有吸引力"}));
    await quickFeedback.submit();
    assert.ok(quickFeedback.data.sent, quickFeedback.data.error);
    quickFeedback.onUnload();
    mine.edit();
    mine.setData({ form: { ...mine.data.form, name: "修改中的店名" } });
    confirmChange = false;
    mine.close();
    assert.equal(mine.data.edit, true);
    assert.equal(mine.data.form.name, "修改中的店名");
    confirmChange = true;
    mine.close();
    assert.equal(mine.data.edit, false);
    assert.match(confirmations.at(-1), /未保存/);
    assert.equal(mine.data.works.length, 3);
    assert.equal(mine.data.credits, 103);
    const state = await api.request("state");
    assert.equal(state.assets.length, 1);
    assert.ok(state.recs.find((r) => r.topicId === home.data.topicId).adopted);
    const reopened = page("home");
    reopened.onLoad();
    reopened.changeKind(click({ kind: "poster" }));
    assert.equal(reopened.data.format.ratio, "1:1");
    async function waitForMoment(result) {
      for (let i = 0; i < 1200; i++) {
        await result.refresh();
        result.stop();
        assert.notEqual(result.data.state, "failed", result.data.error);
        assert.notEqual(result.data.state, "error", result.data.error);
        if (result.data.state === "complete" && result.data.media) return;
        await delay(60);
      }
      assert.fail("朋友圈没有交付");
    }
    await reopened.onShow();
    assert.equal(reopened.data.studio, false);
    assert.equal(reopened.data.momentRatio, "portrait");
    assert.equal(reopened.data.momentCost, state.prices.poster);
    await reopened.makeMoment();
    assert.equal(reopened.data.momentJob, "");
    reopened.takeMomentPhoto();
    for (let i = 0; i < 300 && reopened.data.busy; i++) await delay(60);
    assert.ok(reopened.data.momentAsset, reopened.data.momentError);
    await assert.rejects(api.request("moments", "POST", {
      asset: reopened.data.momentAsset.id, confirmed: true, confirmedCost: state.prices.poster + 1, requestKey: "stale-price",
    }), /用量已更新/);
    const note = "今天多做了 10 杯抹茶，下午 4 点能取。";
    for (const message of ["", note]) {
      if (message) {
        reopened.momentFormat(click({ ratio: "story" }));
        assert.equal(reopened.data.momentJob, "");
        reopened.momentInput(input(message));
        const request = api.request;
        api.request = async (path, ...args) => {
          const response = await request(path, ...args);
          if (path === "moments") throw new Error("提交后连接中断");
          return response;
        };
        try {
          await reopened.makeMoment();
          assert.equal(reopened.data.momentError, "提交后连接中断");
          assert.equal(reopened.data.momentJob, "");
        } finally {
          api.request = request;
        }
      }
      await Promise.all([reopened.makeMoment(), reopened.makeMoment()]);
      const job = reopened.data.momentJob;
      assert.ok(job, reopened.data.momentError);
      assert.equal(route, "/pages/result/result?job=" + job);
      const result = page("result");
      result.onLoad({ job });
      await waitForMoment(result);
      assert.equal(result.data.isMoment, true);
      assert.equal(result.data.version.asset, reopened.data.momentAsset.id);
      result.copy();
      assert.ok(clipboard.trim());
      if (message) assert.ok(clipboard.includes(message));
      else assert.doesNotMatch(clipboard, /元|折|限量|促销|分享今天的店里实拍/);
      await result.save();
      const picture = readFileSync(album);
      assert.equal(picture.readUInt32BE(16), 1080);
      assert.equal(picture.readUInt32BE(20), message ? 1920 : 1440);
      assert.equal(result.data.version.plan.moment.workflowVersion, 2);
      assert.ok(result.data.version.writingSkill);
      assert.ok(result.data.version.plan.skillPlan.skills.some(skill => skill.name === "海报设计"));
      assert.doesNotMatch(JSON.stringify(result.data.version.quality), /文案 Skill|hiccai-|审美外挂/);
      const resumed = page("home");
      resumed.onLoad();
      await resumed.onShow();
      await resumed.makeMoment();
      assert.equal(resumed.data.momentJob, job);
      assert.equal(resumed.data.momentRatio, message ? "story" : "portrait");
      if (message) {
        await result.openCopies();
        assert.ok(result.data.copyMenu.options.length >= 2);
        const option = result.data.copyMenu.options.length - 1;
        const selected = result.data.copyMenu.options[option];
        await result.revise(click({ action: "moment-copy", option }));
        await waitForMoment(result);
        assert.equal(result.data.version.n, 2);
        assert.equal(result.data.version.body, selected.body);
        result.copy();
        const chosenCopy = clipboard;
        const beforeLayout = readFileSync(result.data.media);
        await result.revise(click({ action: "layout" }));
        await waitForMoment(result);
        assert.equal(result.data.version.n, 3);
        assert.equal(beforeLayout.equals(readFileSync(result.data.media)), false);
        result.copy();
        assert.equal(clipboard, chosenCopy);
        await result.save();
        await result.selectVersion(input(2));
        await result.restore();
        assert.equal(result.data.work.current, 1);
      }
    }
    const afterMoments = await api.request("state");
    assert.equal(afterMoments.works.length, state.works.length + 2);
    assert.equal(state.credits - afterMoments.credits, 2 * state.prices.poster + 2 * state.prices.revision);
    // One-tap entries: two square images with copy, then a 15-second video with copy.
    const settle = async (quick) => {
      for (let i = 0; i < 400 && quick.data.planning; i++) await delay(25);
      assert.equal(quick.data.planning, false, quick.data.planError);
    };
    const priced = (await api.request("state")).prices;
    app.globalData.quickMode = "image";
    const quick = page("quick");
    quick.onLoad();
    await quick.onShow();
    assert.equal(quick.data.mode, "image");
    assert.equal(quick.data.total, priced.copy + priced.poster);
    quick.pick(click({ key: "imageCount", value: 2 }));
    quick.pick(click({ key: "ratioKey", value: "square" }));
    assert.equal(quick.data.total, priced.copy + 2 * priced.poster);
    assert.equal(String(quick.data.shapeStyles[0]), "width:28rpx;height:28rpx;");
    await quick.input(input("周末台球组局，双人台球"));
    const componentPath = "/components/style-reference/style-reference";
    for (const name of ["home", "agent", "quick"]) {
      const prefix = join(root, "miniprogram/pages", name, name);
      assert.equal(JSON.parse(readFileSync(prefix + ".json")).usingComponents["style-reference"], componentPath);
      assert.match(readFileSync(prefix + ".wxml", "utf8"), /<style-reference\b[^>]*bind:upload="uploadStyle"[^>]*bind:change="changeStyle"/);
    }
    load(join(root, "miniprogram", componentPath + ".js"));
    const picker = { ...componentDefinition.methods, data: { ...componentDefinition.data, workspace: quick.data.styleWorkspace },
      setData: quick.setData, triggerEvent: (event, detail) => event === "upload" ? quick.uploadStyle() : quick.changeStyle({detail}) };
    await picker.toggle();
    picker.upload();
    for (let i = 0; quick.data.styleBusy && i < 300; i++) await delay(60);
    const savedStyle = quick.data.styleReference;
    assert.ok(savedStyle?.palette.length);
    picker.remove();
    assert.equal(quick.data.styleReference, null);
    await picker.toggle();
    await picker.toggle();
    const styleIndex = picker.data.saved.findIndex(asset => asset.id === savedStyle.id);
    assert.ok(styleIndex >= 0);
    await picker.reuse(input(styleIndex));
    assert.equal(quick.request().references[0].id, savedStyle.id);
    await settle(quick);
    assert.equal(quick.data.plan?.ready, true, quick.data.plan?.message || quick.data.planError);
    assert.deepEqual(quick.data.plan.deliveries.map((d) => d.kind), ["copy", "poster", "poster"]);
    assert.equal(quick.data.plan.cost, quick.data.total);
    quick.go();
    assert.equal(route, "/pages/quick-confirm/quick-confirm");
    const confirmRun = page("quick-confirm");
    confirmRun.onLoad();
    assert.equal(confirmRun.data.cost, quick.data.plan.cost);
    await confirmRun.submit();
    assert.equal(route, "/pages/quick-confirm/quick-confirm");
    await confirmRun.loadOptions();
    assert.ok(confirmRun.data.options.length >= 2, confirmRun.data.error);
    confirmRun.choose(input(confirmRun.data.options[1].token));
    await confirmRun.submit();
    assert.ok(route.startsWith("/pages/run/run?run="), confirmRun.data.error);
    const progress = page("run");
    progress.onLoad({ run: route.split("=").pop() });
    await progress.onShow();
    for (let i = 0; i < 1200 && progress.data.run?.active; i++) {
      await delay(60);
      await progress.refresh();
    }
    assert.equal(progress.data.run.complete, true, JSON.stringify(progress.data.items.map((i) => i.error)));
    assert.equal(progress.data.done, 3);
    const delivered = progress.data.run.items.find((i) => i.kind === "copy");
    progress.copy({ currentTarget: { dataset: { text: delivered.text } } });
    assert.ok(clipboard.includes(confirmRun.data.options[1].title));
    const picture = progress.data.items.filter((i) => i.kind === "poster");
    assert.ok(picture.every((i) => i.media));
    for (const item of picture) {
      const version = (await api.request("works/" + item.work)).versions[0];
      assert.equal(version.plan.references[0].id, savedStyle.id);
      assert.ok(!version.asset);
    }
    await progress.save(click({ job: picture[0].job }));
    assert.equal(album, picture[0].media);
    assert.equal(readFileSync(album).readUInt32BE(16), 1080);
    progress.onHide();
    app.globalData.quickMode = "video";
    const clip = page("quick");
    clip.onLoad();
    await clip.onShow();
    assert.equal(clip.data.mode, "video");
    assert.equal(clip.request().references.length, 0);
    // The same device, same account: the earlier brief is still there to reuse.
    assert.match(clip.data.brief, /台球/);
    clip.pick(click({ key: "duration", value: 30 }));
    assert.deepEqual(Array.from(clip.data.durations), [15]);
    assert.equal(clip.data.duration, 15);
    const clipComponent = "/components/shot-clips/shot-clips";
    for (const pageName of ["quick", "agent"]) {
      const prefix = join(root, "miniprogram/pages", pageName, pageName);
      assert.equal(JSON.parse(readFileSync(prefix + ".json")).usingComponents["shot-clips"], clipComponent);
      assert.match(readFileSync(prefix + ".wxml", "utf8"), /<shot-clips\b[^>]*bind:change="changeClips"/);
    }
    execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=24:d=2",
      "-c:v", "libx264", join(temp, "sample.mp4")]);
    load(join(root, "miniprogram", clipComponent + ".js"));
    const filmPicker = { ...componentDefinition.methods, data: { ...componentDefinition.data, clips: [] },
      setData: clip.setData, triggerEvent(event, detail) {
        if (event === "change") {
          this.setData({ clips: detail.clips, current: detail.clips[0] });
          clip.changeClips({ detail });
        } else clip.clipBusy({ detail });
      } };
    filmPicker.choose();
    for (let i = 0; i < 100 && !clip.data.shotClips.length; i++) await delay(50);
    assert.equal(clip.data.shotClips[0]?.frames, 48, filmPicker.data.error);
    filmPicker.start(input("0.75"));
    assert.equal(clip.request().shotClips[0].start, .75);
    await settle(clip);
    assert.deepEqual(clip.data.plan.deliveries.map((d) => d.kind), ["copy", "video"]);
    clip.go();
    const confirmClip = page("quick-confirm");
    confirmClip.onLoad();
    await confirmClip.submit();
    assert.ok(route.startsWith("/pages/run/run?run="), confirmClip.data.error);
    progress.onLoad({ run: route.split("=").pop() });
    await progress.onShow();
    for (let i = 0; i < 1200 && progress.data.run?.active; i++) {
      await delay(60);
      await progress.refresh();
    }
    assert.equal(progress.data.run.complete, true, JSON.stringify(progress.data.items.map((i) => i.error)));
    const film = progress.data.items.find((i) => i.kind === "video");
    const filmVersion = (await api.request("works/" + film.work)).versions[0];
    assert.equal(filmVersion.storyboard[1].footage.startFrame, 18);
    assert.ok(film.media);
    assert.equal(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", film.media], { encoding: "utf8" }).trim().split(".")[0], "15");
    await progress.save(click({ job: film.job }));
    assert.equal(album, film.media);
    progress.onHide();
    // History: delete one, undo, delete all, undo; industry as several tags plus a custom one.
    const shelf = page("works");
    await shelf.onShow();
    assert.ok(shelf.data.works.length, shelf.data.error);
    assert.ok(shelf.data.visibleGroups.length);
    const product = shelf.data.visibleGroups[0].items[0];
    assert.ok(product.work);
    shelf.edit(click({file:product}));
    await shelf.save(click({later:1}));
    assert.equal(shelf.data.visibleGroups[0].items[0].review.status, "待处理", shelf.data.error);
    shelf.edit(click({file:shelf.data.visibleGroups[0].items[0]}));
    shelf.outcome(input("6 人体验，3 人购买"));
    await shelf.save(click({}));
    assert.equal(shelf.data.visibleGroups[0].items[0].review.outcome,"6 人体验，3 人购买", shelf.data.error);
    shelf.open(click({id:product.work}));
    assert.equal(route,"/pages/result/result?id="+product.work);
    const history = page("mine");
    await history.load();
    assert.equal(history.data.account, "wechat-owner");
    assert.equal(history.data.runs.length, 2);
    const kept = history.data.works.length;
    history.manage();
    history.toggle(click({ id: history.data.works[0].id }));
    assert.equal(history.data.works[0].checked, true);
    await history.removeSelected();
    assert.equal(history.data.works.length, kept - 1);
    assert.equal(history.data.trash.count, 1);
    await history.undo();
    assert.equal(history.data.works.length, kept);
    confirmChange = false;
    await history.removeAll();
    assert.equal(history.data.works.length, kept);
    confirmChange = true;
    await history.removeAll();
    assert.equal(history.data.works.length, 0);
    assert.equal(history.data.trash.count, kept);
    await history.undo();
    assert.equal(history.data.works.length, kept);
    history.toggleLedger();
    assert.ok(history.data.ledger.some((row) => row.delta < 0));
    history.edit();
    history.toggleIndustry(click({ name: "休闲娱乐" }));
    history.field({ ...click({ key: "customIndustry" }), ...input("台球") });
    history.addIndustry();
    await history.save();
    assert.deepEqual(Array.from(history.data.profile.industryTags), ["休闲娱乐", "台球"]);
    const shop = page("shop");
    await shop.load();
    // No payment bridge is configured here, so nothing can be bought by accident.
    assert.equal(shop.data.canPay, false);
    assert.equal(shop.data.account, "wechat-owner");
    const ops = (path, body, cookie = "") => fetch("http://127.0.0.1:" + staffPort + "/api/admin/" + path, {
      method: "POST", headers: { "Content-Type": "application/json", cookie }, body: JSON.stringify(body),
    });
    const adminSession = await ops("login", {password:"wx-fixture-admin"});
    assert.equal(adminSession.status, 200);
    const adminCookie = adminSession.headers.get("set-cookie").split(";")[0];
    const inbox = await fetch("http://127.0.0.1:" + staffPort + "/api/admin/feedback?unread=1", {
      headers: { cookie: adminCookie },
    });
    assert.equal(inbox.status, 200);
    const { items } = await inbox.json();
    assert.deepEqual(items.map(r => [r.source, r.message]), [["native", ""], ["native", "希望历史作品能加标签"]]);
    assert.equal(items[0].result.work, workId);
    assert.equal(items[0].result.n, 1);
    assert.equal(items[0].reason, "没有吸引力");
    assert.equal(items[1].photos, 1);
    assert.equal(items[1].contact, "例子@example.test");
    assert.equal(items[1].category, "功能建议");
    const assistantHome = page("home");
    assistantHome.onLoad();
    for (const bind of [true, false]) {
      const result = await ops("creator", {login:"wechat-owner", password:"wechat-fixture", bind}, adminCookie);
      assert.equal(result.status, 200);
      await Promise.all([history.load(), shop.load(), assistantHome.onShow()]);
      assert.equal(history.data.unlimitedConsults, bind);
      assert.equal(shop.data.unlimitedConsults, bind);
      const quota = assistantHome.data.homeConsultQuota;
      assert.equal(quota.unlimited, bind);
      if (bind) {
        assert.equal(quota.remaining, null);
        const plan = await api.request("agent/content-plans", "POST", { days: 3 });
        assert.deepEqual(plan.consultQuota, quota);
      } else {
        assert.equal(typeof quota.remaining, "number");
      }
      assert.equal(history.data.unlimitedCredits, bind);
      assert.equal(shop.data.unlimitedCredits, bind);
      assert.equal(history.data.posterApprox === null, bind);
    }
    assert.equal(assistantHome.data.homeShowProfile, false);
    assert.match(assistantHome.data.homeGreeting, /^(早上好|中午好|下午好|晚上好)，.+？$/);
    assert.equal(assistantHome.data.homeScenarios.length, 4);
    assert.ok(assistantHome.data.homeScenarios.every(s => s.shortLabel?.length <= 3));
    const initialQuota = (await api.request("agent")).consultQuota;
    // The native home and settings screen share a real server-side daily receipt.
    await history.toggleDailyReminder(input(true));
    assert.equal(history.data.dailyReminder, true);
    await history.changeReminderTime(input("00:00"));
    assert.equal(history.data.reminderTime, "00:00");
    await history.changeReminderTime(input("25:00"));
    assert.equal(history.data.reminderTime, "00:00");
    assert.match(history.data.error, /提醒时间/);
    await assistantHome.loadHomePending();
    assert.equal(assistantHome.data.homeReminder.due, true);
    await assistantHome.acknowledgeReminder();
    assert.equal(assistantHome.data.homeReminder.due, false);
    assert.equal((await api.request("agent/reminders")).due, false);
    await history.toggleDailyReminder(input(false));
    await assistantHome.loadHomePending();
    assert.equal(assistantHome.data.homeReminder.dailyReminder, false);
    const lead = assistantHome.data.homeLeadRec;
    assert.ok(lead.copyText);
    await assistantHome.homeCopyRec(click({ text: lead.copyText }));
    assert.equal(clipboard, lead.copyText);
    assert.deepEqual((await api.request("agent")).consultQuota, initialQuota);
    assistantHome.homeToggleProfile();
    assert.equal(assistantHome.data.homeShowProfile, true);
    const previousProfile = (await api.request("state")).profile;
    assert.equal(assistantHome.data.homeOnboardStep, 2);
    assistantHome.homeBackOnboardStep();
    assistantHome.homePickRole(click({id: "solo_advisor"}));
    assert.equal(assistantHome.data.homeOnboardStep, 2);
    const sector = assistantHome.data.homeIndustryCategories.indexOf("科技与互联网");
    assert.ok(sector > 0);
    assistantHome.homePickIndustryCategory({detail: {value: sector}});
    assert.ok(assistantHome.data.homeIndustryResults.every((p) => p.category === "科技与互联网"));
    assistantHome.homeInputIndustry(input("补胎"));
    await assistantHome.homeConfirmIndustry();
    assert.equal(assistantHome.data.homeDraftIndustry, "汽车维修 / 保养");
    assert.equal(assistantHome.data.homeRole, "solo_advisor");
    assert.equal(assistantHome.data.homeShowProfile, false);
    assistantHome.homeToggleProfile();
    assert.equal(assistantHome.data.homeOnboardStep, 2);
    assistantHome.homeInputIndustry(input("社区乐谱修复"));
    assert.equal(assistantHome.data.homeIndustryResults.length, 0);
    await assistantHome.homeUseTypedIndustry();
    assert.equal(assistantHome.data.homeDraftIndustry, "社区乐谱修复");
    assert.equal(assistantHome.data.homeRole, "solo_advisor");
    assert.match(assistantHome.data.homeGreeting, /今天想和客户分享什么？$/);
    assert.equal((await api.request("agent")).industry, "社区乐谱修复");
    assert.equal(assistantHome.data.homeGuide.role, "独立创作者");
    const idea = assistantHome.data.homeRestRecs[0];
    assistantHome.homeSelectRec(click({id: idea.id}));
    assert.equal(assistantHome.data.homeLeadRec.title, idea.title);
    assistantHome.homePrepareDraft(click({kind: "video"}));
    assert.ok(assistantHome.data.homeText.includes(idea.title));
    assert.match(assistantHome.data.homeText, /短视频/);
    assistantHome.homePrepareDraft(click({kind: "poster"}));
    assert.equal(assistantHome.data.homeText, idea.videoBrief);
    assistantHome.homeInput(input(""));
    assistantHome.homePrepareDraft(click({kind: "poster"}));
    assert.equal(assistantHome.data.homeText, idea.posterBrief);
    assistantHome.homeInput(input(""));
    for (const [id, tab, copyLabel] of [["staff_sales", "讲产品", "复制讲解"], ["store_owner", "老客复购", "复制回访"]]) {
      assistantHome.homeToggleProfile();
      assistantHome.homeBackOnboardStep();
      assistantHome.homePickRole(click({id}));
      await assistantHome.homePickIndustry(click({label:"茶叶 / 普洱"}));
      assert.equal(assistantHome.data.homeRole, id);
      assert.equal(assistantHome.data.homeLeadRec.id, assistantHome.data.homeRecommendations[0].id);
      const rec = assistantHome.data.homeRecommendations.find(item => item.tab === tab);
      assistantHome.homeSelectRec(click({id: rec.id}));
      assert.equal(assistantHome.data.homeLeadRec.copyLabel, copyLabel);
      await assistantHome.homeCopyRec(click({text: rec.copyText}));
      assert.equal(clipboard, rec.copyText);
      await assistantHome.homeRefreshRecs();
      assert.equal(assistantHome.data.homeLeadRec.tab, tab);
      assert.notEqual(assistantHome.data.homeLeadRec.id, rec.id);
    }
    assert.deepEqual((await api.request("agent")).consultQuota, initialQuota);
    // Edited customer copy and the production request are independent drafts.
    const follow = assistantHome.data.homeLeadRec;
    assistantHome.homeInput(input("留到回来的海报草稿"));
    assistantHome.homeEditRec(input("最近这饼茶喝得怎么样？"));
    assistantHome.homeSelectRec(click({ id: assistantHome.data.homeRecommendations[0].id }));
    assistantHome.homeSelectRec(click({ id: follow.id }));
    await assistantHome.homeCopyRec(click({ text: assistantHome.data.homeRecText }));
    assert.equal(clipboard, "最近这饼茶喝得怎么样？");
    assistantHome.homeTapRec(click({ item: follow }));
    assistantHome.onHide();
    const advice = page("agent");
    advice.onLoad({ mode: "new" });
    await advice.onShow();
    const savedAdvice = advice.data.chat.id;
    advice.input(input("这个对话里的草稿"));
    advice.setData({ styleReference: savedStyle });
    await advice.fresh();
    assert.equal(advice.data.text, "");
    assert.equal(advice.data.styleReference, null);
    await advice.open(click({ id: savedAdvice }));
    assert.equal(advice.data.text, "这个对话里的草稿");
    assert.equal(advice.data.styleReference.id, savedStyle.id);
    advice.onHide();
    await assistantHome.onShow();
    assert.equal(assistantHome.data.homeText, "留到回来的海报草稿");
    assert.equal(assistantHome.data.homeRecText, "最近这饼茶喝得怎么样？");
    assert.equal(assistantHome.data.homeLeadRec.reviewConversation, savedAdvice);
    const afterAdvice = assistantHome.data.homeConsultQuota;
    assistantHome.homeTapRec(click({ item: assistantHome.data.homeLeadRec }));
    assistantHome.onHide();
    const review = page("agent");
    review.onLoad({ mode: "new" });
    await review.onShow();
    assert.equal(review.data.chat.id, savedAdvice);
    assert.equal(review.data.text, "这个对话里的草稿");
    assert.deepEqual(review.data.consultQuota, afterAdvice);
    review.onHide();
    await assistantHome.onShow();
    assistantHome.homeRestoreRec();
    assert.equal(assistantHome.data.homeRecText, follow.copyText);
    assistantHome.homeInput(input(""));
    const autoProfile = await api.request("agent/profile/quick", "POST", {industry: "汽车维修 / 保养", businessRole: "store_owner"});
    const science = autoProfile.scenarios.find(s => s.id === "knowledge");
    const tire = science.picks.find(p => p.assetId === "topic-auto_repair-pressure");
    assert.ok(tire);
    assistantHome.setData({homeActiveMode: "knowledge"});
    assistantHome.homeTapPick(click({item: tire}));
    assert.equal(app.globalData.agentEntry.consult.assetId, tire.assetId);
    assistantHome.onHide();
    const knowledgeChat = page("agent");
    knowledgeChat.onLoad({mode: "new"});
    await knowledgeChat.onShow();
    const turn = knowledgeChat.data.turns.find(t => t.kind === "consult");
    const topic = turn.card;
    knowledgeChat.togglePost(click({seq: turn.seq}));
    assert.equal(knowledgeChat.data.openPosts[turn.seq], true);
    knowledgeChat.copy(click({text: topic.socialPost, kind: "knowledge"}));
    assert.equal(clipboard, topic.socialPost);
    knowledgeChat.togglePost(click({seq: turn.seq}));
    assert.equal(knowledgeChat.data.openPosts[turn.seq], false);
    knowledgeChat.togglePhotoPairing(click({seq: turn.seq}));
    assert.equal(knowledgeChat.data.openPairings[turn.seq], true);
    assert.equal(knowledgeChat.data.openPosts[turn.seq], false);
    assert.equal(topic.assetId, tire.assetId);
    assert.ok(topic.keyPoints.some(point => point.includes("冷胎")));
    knowledgeChat.copy(click({text: topic.sourceLink}));
    assert.match(clipboard, /nhtsa[.]gov/);
    await knowledgeChat.convertConsult(click({card: topic, kind: "story_comic"}));
    const drawing = knowledgeChat.data.turns.find(turn => turn.kind === "knowledge_card").knowledgeCard;
    assert.equal(drawing.format, "story_comic");
    assert.equal(drawing.theme, "illustration");
    assert.deepEqual(drawing.sourceCard.keyPoints, topic.keyPoints);
    let sharedFile;
    wx.shareFileMessage = async (options) => { sharedFile = options; options.success?.(); };
    await knowledgeChat.shareDrawing(click({url: drawing.drawingUrl, name: "胎压问答.excalidraw"}));
    assert.equal(sharedFile.fileName, "胎压问答.excalidraw");
    assert.equal(JSON.parse(readFileSync(sharedFile.filePath, "utf8")).type, "excalidraw");
    await knowledgeChat.convertConsult(click({card: topic, kind: "story_contrast"}));
    const contrastTurn = [...knowledgeChat.data.turns].reverse().find(t => t.kind === "knowledge_card");
    assert.equal(contrastTurn.knowledgeCard.format, "story_contrast");
    assert.equal(contrastTurn.storyFormat, "story_contrast");
    assert.equal(contrastTurn.storyTheme, "illustration");
    await knowledgeChat.convertConsult(click({card: topic, kind: "story_dialogue"}));
    const dialogueTurn = [...knowledgeChat.data.turns].reverse().find(t => t.kind === "knowledge_card");
    assert.equal(dialogueTurn.knowledgeCard.format, "story_dialogue");
    assert.equal(dialogueTurn.storyTheme, "illustration");
    await knowledgeChat.convertConsult(click({card: topic, kind: "story_series"}));
    const serTurn = [...knowledgeChat.data.turns].reverse().find(t => t.kind === "knowledge_card");
    assert.equal(serTurn.knowledgeCard.format, "story_series");
    assert.equal(serTurn.knowledgeCard.pages.length, 3);
    assert.equal(serTurn.activePage.id, serTurn.knowledgeCard.pages[0].id);
    knowledgeChat.pickSeriesPage(click({cardId: serTurn.knowledgeCard.id, index: 2}));
    const serTurnAfter = [...knowledgeChat.data.turns].reverse().find(t => t.kind === "knowledge_card");
    assert.equal(serTurnAfter.activePageIndex, 2);
    assert.equal(serTurnAfter.activePage.id, serTurn.knowledgeCard.pages[2].id);
    await knowledgeChat.restyleKnowledgeCard(click({card: topic, format: "story_series", theme: "film"}));
    const filmTurn = [...knowledgeChat.data.turns].reverse().find(t => t.kind === "knowledge_card");
    assert.equal(filmTurn.storyFormat, "story_series");
    assert.equal(filmTurn.storyTheme, "film");
    await knowledgeChat.convertConsult(click({card: topic, kind: "knowledge_animation"}));
    assert.equal(knowledgeChat.data.chat.tasks[0].status, "quoted");
    await knowledgeChat.openMaterialBuilder("menu");
    const firstDraft = knowledgeChat.data.materialForm;
    assert.ok(firstDraft.title && firstDraft.subtitle && firstDraft.details);
    assert.ok(knowledgeChat.data.materialChoices.every(s => !s.label.includes("mm")));
    knowledgeChat.materialInput({...click({key:"title"}), ...input("轮胎服务价目表")});
    knowledgeChat.nextMaterialDraft();
    assert.notEqual(knowledgeChat.data.materialForm.title, "轮胎服务价目表");
    assert.equal(knowledgeChat.data.canSuggestHeadline, false);
    knowledgeChat.nextMaterialDraft();
    assert.equal(knowledgeChat.data.materialForm.title, "轮胎服务价目表");
    assert.equal(knowledgeChat.data.materialExtras, false);
    assert.equal(knowledgeChat.data.materialChoices.length, 2);
    assert.ok(knowledgeChat.data.materialCost >= 0);
    knowledgeChat.toggleMaterialExtras();
    assert.ok(knowledgeChat.data.materialExtras);
    knowledgeChat.toggleMaterialExtras();
    knowledgeChat.toggleMaterialSize();
    knowledgeChat.materialInput({...click({key:"widthMm"}), ...input("220")});
    assert.equal(knowledgeChat.data.materialForm.widthMm, "220");
    knowledgeChat.pickMaterialSpec(click({kind:"table_card"}));
    assert.notEqual(knowledgeChat.data.materialForm.title, "轮胎服务价目表");
    assert.equal(knowledgeChat.data.canSuggestHeadline, true);
    const originalTable = {...knowledgeChat.data.materialForm};
    const savedRequest = api.request;
    try {
      api.request = async (path, method, data) => {
        if (path !== "agent/materials/suggest") return savedRequest(path, method, data);
        assert.equal(method, "POST");
        assert.equal(data.specKind, "table_card");
        return {title: "谁坐副驾，谁来读胎压", style: "clean_paper"};
      };
      await knowledgeChat.suggestMaterialHeadline();
      assert.deepEqual({...knowledgeChat.data.materialForm}, {...originalTable, title: "谁坐副驾，谁来读胎压", style: "clean_paper"});
      knowledgeChat.nextMaterialDraft();
      assert.deepEqual({...knowledgeChat.data.materialForm}, originalTable);
    } finally {
      api.request = savedRequest;
    }
    assert.equal(knowledgeChat.data.materialSizeOpen, false);
    knowledgeChat.pickMaterialPlace({detail:{value:knowledgeChat.data.materialPlaces.findIndex(p => p.id==="table")}});
    assert.equal(knowledgeChat.data.materialForm.specKind, "menu");
    assert.equal(Number(knowledgeChat.data.materialForm.widthMm), 220);
    assert.equal(knowledgeChat.data.materialForm.title, "轮胎服务价目表");
    for (const kind of ["flyer", "menu", "coupon", "shelf_tag", "insert_card", "business_card"])
      assert.ok(knowledgeChat.data.materialSpecs.some(spec => spec.kind === kind), kind);
    knowledgeChat.materialInput({...click({key: "subtitle"}), ...input("先检查，再报价")});
    knowledgeChat.materialInput({...click({key: "details"}), ...input("胎压检查 10 元；补胎 50 元")});
    await knowledgeChat.submitMaterialQuote();
    const sheet = knowledgeChat.data.turns.find(turn => turn.kind === "material_quote").quote;
    assert.equal(sheet.spec.kind, "menu");
    assert.match(sheet.previewDataUrl, /^data:image[/]jpeg/);
    await knowledgeChat.editMaterialQuote(click({ quote: sheet }));
    assert.equal(knowledgeChat.data.materialForm.title, "轮胎服务价目表");
    assert.equal(knowledgeChat.data.materialForm.subtitle, "先检查，再报价");
    assert.equal(knowledgeChat.data.materialForm.details, "胎压检查 10 元；补胎 50 元");
    assert.equal(knowledgeChat.data.materialForm.widthMm, 220);
    knowledgeChat.closeMaterialBuilder();
    knowledgeChat.onHide();
    await assistantHome.onShow();
    await api.request("profile", "POST", previousProfile);
    await assistantHome.loadHomePending();
    assistantHome.homeOpenShotClips();
    assert.ok(app.globalData.agentEntry.showShotClips);
    assistantHome.onHide();
    const clipAssistant = page("agent");
    clipAssistant.onLoad({mode: "new"});
    await clipAssistant.onShow();
    assert.ok(clipAssistant.data.showShotClips);
    clipAssistant.changeClips({ detail: { clips: clip.data.shotClips } });
    clipAssistant.setData({ text: "用实拍素材制作商品短片" });
    await clipAssistant.send();
    assert.equal(clipAssistant.data.chat.tasks.at(-1).storyboard[1].footage.startFrame, 18);
    clipAssistant.onHide();
    await assistantHome.onShow();
    assistantHome.changeStyle({detail:{value:savedStyle}});
    assistantHome.setData({homeText: "给茶馆做一张海报，文案用「今晚来喝茶」", homeHasText: true});
    assistantHome.sendHome();
    assert.equal(route, "/pages/agent/agent?mode=new");
    assert.equal(app.globalData.agentEntry.workspace, assistantHome.workspace);
    assert.equal(app.globalData.agentEntry.styleReference.id, savedStyle.id);
    assistantHome.onHide();
    const assistant = page("agent");
    assistant.onLoad({mode: "new"});
    await assistant.onShow();
    const card = assistant.data.chat.tasks[0];
    assert.equal(card.locked.title, "今晚来喝茶");
    assert.equal(card.status, "quoted");
    assistant.onHide();
    await assistantHome.onShow();
    assert.equal(assistantHome.data.homeText, "");
    assert.equal(assistantHome.data.styleReference, null);
    assert.equal(assistantHome.data.homePending.cost,card.cost);
    assistantHome.homeResume();
    assert.ok(route.endsWith("task=" + card.id));
    assistantHome.onHide();
    const restored = page("agent");
    restored.onLoad({conversation: assistant.data.chat.id, task: card.id});
    await restored.onShow();
    assert.equal(restored.data.focusedTask,card.id);
    assert.equal(restored.data.chat.tasks[0].quoteId, card.quoteId);
    await restored.stage(click({card, action:"approve"}));
    assert.ok(restored.data.chat.tasks[0].items.length);
    const styledTask = restored.data.chat.tasks[0];
    let finalCard;
    for (let i = 0; i < 200; i++) {
      finalCard = (await api.request("agent/tasks/" + styledTask.id + "/events")).task;
      if (finalCard.status === "delivered") break;
      assert.notEqual(finalCard.status, "failed");
      await delay(60);
    }
    assert.equal(finalCard.status, "delivered");
    const styledWork = await api.request("works/" + finalCard.items.find(item => item.kind === "poster").work);
    assert.equal(styledWork.versions[0].plan.references[0].id, savedStyle.id);
    restored.onUnload();
    // A catalog brief opens as an editable draft, travels with the quote and matches the delivered work.
    const index = page("blind");
    await index.onLoad({});
    index.selectSector(2);
    index.briefChanged(input(3));
    const brief = index.data.groupBriefs[3];
    await index.useBrief();
    assert.equal(route, "/pages/agent/agent?mode=new");
    index.onHide();
    const composer = page("agent");
    composer.onLoad({mode:"new"});
    await composer.onShow();
    assert.equal(composer.data.text, brief.creationDraft);
    assert.equal(composer.data.blindBriefId, brief.id);
    assert.equal(composer.data.chat, null);
    composer.input(input("只写推广文案，文案用「周五到店看看」"));
    await composer.send();
    const linkedCard = composer.data.chat.tasks[0];
    assert.equal(linkedCard.status,"quoted");
    assert.equal(composer.data.blindBriefId, "");
    await composer.stage(click({card:linkedCard,action:"approve"}));
    const linkedWork = composer.data.chat.tasks[0].items[0].work;
    for (let n=0; n<100; n++) {
      const result=await api.request("agent/tasks/"+linkedCard.id+"/events");
      if (result.task.status==="delivered") break;
      assert.notEqual(result.task.status,"failed");
      await delay(100);
    }
    composer.onUnload();
    await index.onShow();
    const workIndex = index.data.works.findIndex(w=>w.work===linkedWork);
    assert.notEqual(workIndex,-1);
    assert.equal(index.data.works[workIndex].briefId, brief.id);
    index.selectSector(0);
    index.workChanged(input(workIndex));
    assert.equal(index.data.groupBriefs[index.data.briefIndex].id,brief.id);
    index.onHide();
    const feedback=await api.request("agent/blind-reviews","POST",{
      work:linkedWork,briefId:brief.id,revisionVersion:1,source:"demo",
    });
    await api.request("agent/blind-reviews/"+feedback.id+"/answer","POST",{
      ratings:{A:{publish:true,reason:""}},preference:null,
    });
    await index.onShow();
    assert.equal(index.data.reviews.find(r=>r.id===feedback.id).status,"submitted");
    index.onUnload();
    // Losing the session between visits can leave an older merchant's drafts on the device.
    storage.delete("trupic.session:" + api.base());
    await api.request("account/register", "POST", { login: "wechat-stranger", password: "wechat-fixture" });
    const stranger = page("home");
    stranger.onLoad();
    assert.ok(stranger.data.brief, "the stored draft is restored until the workspace is known");
    await stranger.onShow();
    assert.equal(stranger.data.brief, "");
    assert.equal(stranger.data.asset, null);
    assert.equal(stranger.data.briefError, "");
    assert.deepEqual(stranger.data.shapeStyles, [
      "width:21rpx;height:28rpx;",
      "width:28rpx;height:28rpx;",
      "width:16rpx;height:28rpx;",
      "width:22rpx;height:28rpx;",
      "width:28rpx;height:16rpx;",
    ]);
    const strangerQuick = page("quick");
    strangerQuick.onLoad();
    await strangerQuick.onShow();
    assert.equal(strangerQuick.data.brief, "");
    assert.equal(strangerQuick.data.asset, null);
    assert.equal(strangerQuick.data.styleReference, null);
    await api.request("account/login", "POST", { login: "wechat-owner", password: "wechat-fixture" });
    const owner = page("home");
    owner.onLoad();
    await owner.onShow();
    assert.equal(owner.data.brief, "");

    // Verify native miniprogram read-only QA turns, actions, and grouped searchable history
    const qaPage = page("agent");
    qaPage.onLoad({ mode: "new" });
    await qaPage.onShow();
    qaPage.input(input("积分怎么充值"));
    await qaPage.send();
    assert.equal(qaPage.data.chat.tasks.length, 0);
    const qaTurn = qaPage.data.turns[qaPage.data.turns.length - 1];
    assert.equal(qaTurn.kind, "qa");
    assert.equal(qaTurn.category, "account_help");
    assert.ok(qaTurn.actions.some((a) => a.type === "open_credits"));
    qaPage.tapQaAction(click({ action: { type: "open_credits" } }));
    assert.equal(route, "/pages/shop/shop");
    qaPage.input(input("我刚才问的那个问题再说详细点"));
    await qaPage.send();
    assert.equal(qaPage.data.chat.tasks.length, 0);
    assert.equal(qaPage.data.turns[qaPage.data.turns.length - 1].kind, "qa");
    await qaPage.history();
    assert.equal(qaPage.data.showHistory, true);
    assert.ok(qaPage.data.historyGroups.length >= 1);
    assert.ok(qaPage.data.historyWorkCount >= 1);
    qaPage.toggleHistoryWorkFilter(click({ only: "1" }));
    assert.ok(qaPage.data.historyGroups.every((g) => g.items.every((i) => i.hasWork)));
    qaPage.toggleHistoryWorkFilter(click({ only: "0" }));
    qaPage.historySearchInput(input("积分"));
    assert.ok(qaPage.data.historyGroups.some((g) => g.items.some((i) => i.id === qaPage.data.chat.id)));
    qaPage.historySearchClear();
    qaPage.onUnload();

    // Send only a photo, check the actual delivered matte before switching sources.
    const photoChat = page("agent");
    photoChat.onLoad({mode:"new"});
    await photoChat.onShow();
    const target = join(temp, "source.png");
    execFileSync(join(root, ".venv/bin/python"), ["-c", [
      "from PIL import Image, ImageDraw",
      "import sys",
      "im = Image.new('RGBA', (1200, 1500), (255, 255, 255, 0))",
      "d = ImageDraw.Draw(im)",
      "d.rectangle((220, 220, 980, 1280), '#225249')",
      "d.ellipse((352, 490, 870, 1008), '#db4d27')",
      "im.save(sys.argv[1])",
    ].join("\n"), target]);
    const source = await api.upload(target);
    assert.equal(source.file, "subject.png");
    photoChat.setData({asset:source, assetPhoto:target, text:""});
    await photoChat.reviewCutout();
    assert.equal(photoChat.data.cutoutReview.id, source.id);
    assert.ok(readFileSync(photoChat.data.cutoutReview.path).length > 500);
    photoChat.selectSource(click({mode:"cutout"}));
    assert.equal(photoChat.data.asset.cutout, true);
    await photoChat.reviewCutout();
    assert.equal(photoChat.data.asset.cutout, false);
    await photoChat.reviewCutout();
    photoChat.selectSource(click({mode:"cutout"}));
    await photoChat.send();
    assert.equal(photoChat.data.chat.tasks.at(-1).asset, source.id);
    assert.equal(photoChat.data.asset, null);
    photoChat.onUnload();

    assert.deepEqual(errors, []);
  },
);
