const api = require("../../lib/api");

function rows(board, all) {
  const entries = all ? board.items.concat(board.recent) : board.top;
  return entries.map((item) => ({
    ...item,
    when:
      (item.due <= board.clock && ["待处理", "等回复"].includes(item.status) ? "已到期 · " : "") +
      item.due.replace("T", " ") +
      " · " +
      item.status,
  }));
}
Component({
  properties: {
    heading: { type: String, value: "经营待办" },
    focusId: { type: String, value: "" },
    summary: { type: Object, value: null },
    action: { type: Object, value: null },
  },
  data: {
    open: false,
    all: false,
    saving: false,
    error: "",
    notice: "",
    board: null,
    rows: [],
    draft: null,
  },
  lifetimes: {
    attached() {
      this.startClock();
    },
    detached() {
      this.closed = true;
      clearInterval(this.timer);
    },
  },
  pageLifetimes: {
    show() {
      this.startClock();
    },
    hide() {
      clearInterval(this.timer);
    },
  },
  methods: {
    acceptBoard(board) {
      if (!this.closed && board.workspace === this.data.summary?.workspace) {
        this.setData({ board, rows: rows(board, this.data.all) });
      }
    },
    startClock() {
      clearInterval(this.timer);
      if (!this.data.action)
        this.timer = setInterval(() => {
          if (!this.data.draft && this.data.summary) this.load();
        }, 60000);
    },
    async load(payload, idea) {
      if (this.data.saving) return;
      const workspace = this.data.summary.workspace;
      const previous = this.data.board;
      this.setData({ saving: true, error: "", notice: "" });
      try {
        const board = await api.request("agent/business-todos", payload ? "POST" : "GET", payload);
        if (this.closed || this.data.summary?.workspace !== workspace) return;
        if (!payload && previous !== this.data.board) return;
        if (board.workspace !== workspace) throw new Error("工作空间已切换，请重新进入。");
        const notice = payload ? (payload.delete ? "已删除" : "已保存，可在「全部及近期结果」中查看") : "";
        if (this.data.draft) this.triggerEvent("editing", { open: false });
        this.acceptBoard(board);
        this.setData({ draft: null, notice });
        this.triggerEvent("changed", {
          workspace,
          modified: !!payload,
          clock: board.clock,
          top: board.top,
          todayCount: board.todayCount,
          dueCount: board.dueCount,
        });
        if (idea?.id) {
          const current = board.items.concat(board.recent).find(row => row.id === idea.id);
          if (current) this.begin(current);
          else this.setData({ error: "这条待办已移除，请从列表重新选择。" });
        } else if (idea) this.begin(idea);
      } catch (e) {
        if (!this.closed) this.setData({ error: e.message || "同步失败，请重试。" });
      } finally {
        if (!this.closed) this.setData({ saving: false });
      }
    },
    toggle() {
      const open = !this.data.open;
      this.setData({ open });
      if (this.data.draft) this.triggerEvent("editing", { open });
      if (open && !this.data.draft) return this.load();
    },
    more() {
      this.setData({ all: !this.data.all, rows: rows(this.data.board, !this.data.all) });
    },
    idea(e) {
      return this.openItem(e.currentTarget.dataset.item || {});
    },
    openItem(item) {
      this.setData({ open: true });
      return this.load(null, item);
    },
    begin(item) {
      const board = this.data.board;
      const draft = {
        workspace: board.workspace,
        requestKey: Date.now() + "-" + Math.random().toString(36).slice(2),
        title: "",
        due: board.clock,
        stage: board.stages[0],
        status: board.statuses[0],
        contact: board.contacts[0],
        outcome: "",
        ...item,
      };
      const [day = "", time = "09:00"] = draft.due.split("T");
      this.triggerEvent("editing", { open: true });
      this.setData({ draft, day, time, extra: !!draft.id, error: "", notice: "" });
    },
    edit(e) {
      this.begin(e.currentTarget.dataset.item || {});
    },
    moreFields() {
      this.setData({ extra: !this.data.extra });
    },
    input(e) {
      const key = e.currentTarget.dataset.key;
      const list = e.currentTarget.dataset.list;
      const value = list ? this.data.board[list][Number(e.detail.value)] : e.detail.value;
      if (key === "day" || key === "time") {
        this.setData({ [key]: value });
        this.setData({ "draft.due": this.data.day ? this.data.day + "T" + this.data.time : "" });
      } else this.setData({ ["draft." + key]: value });
    },
    reasonInput(e) {
      this.setData({"draft.reason":e.detail.value, "draft.reason_ref":""});
    },
    confirmReason(e) {
      const {draft, board} = this.data;
      const ref = e?.currentTarget?.dataset?.ref || board.habitRef;
      this.setData({"draft.reason_ref":draft.reason_ref === ref ? "" : ref});
    },
    cancel() {
      this.triggerEvent("editing", { open: false });
      this.setData({ draft: null });
      return this.load();
    },
    save() {
      return this.load(this.data.draft);
    },
    remove() {
      const draft = this.data.draft;
      wx.showModal({
        title: "删除这条待办和处理结果？",
        success: (res) => {
          if (res.confirm && !this.closed) this.load({ ...draft, delete: true });
        },
      });
    },
  },
});
