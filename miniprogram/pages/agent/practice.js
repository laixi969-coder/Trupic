const api = require("../../lib/api");

function reveal(seq, field) {
  if (!wx.createSelectorQuery || !wx.pageScrollTo) return;
  const selector = "#practice-" + field + "-" + seq;
  wx.createSelectorQuery()
    .select(selector)
    .boundingClientRect((rect) => {
      const win = wx.getWindowInfo ? wx.getWindowInfo() : wx.getSystemInfoSync();
      if (rect && rect.bottom > win.windowHeight - 95) wx.pageScrollTo({ selector, duration: 180 });
    })
    .exec();
}

module.exports = {
  checkCopy(e) {
    const text = e.currentTarget.dataset.text;
    if (text) return this.runConsult("sales_coach", "发布前检查，朋友圈：" + text);
  },
  editAudit(e) {
    const { seq, suggest, cancel } = e.currentTarget.dataset;
    const p = this.data.turns.find((t) => t.seq === seq)?.card?.practice;
    if (!p?.report) return;
    this.setData({
      ["practiceDrafts.s" + seq]: cancel
        ? {}
        : {
            edit: true,
            channel: p.channelIndex,
            suggestion: !!suggest,
            text: suggest ? p.report.draft : p.report.text,
          },
    });
  },
  practiceToggle(e) {
    const { seq, field } = e.currentTarget.dataset;
    const open = this.data.practiceDrafts["s" + seq] || {};
    const patch = {
      ["practiceDrafts.s" + seq + ".error"]: "",
      ["practiceDrafts.s" + seq + "." + field]: !open[field],
    };
    if (field === "edit" && !open.edit) {
      const p = this.data.turns.find((t) => t.seq === seq).card.practice;
      const idx = p.dates.findIndex((d) => d.date === p.date);
      patch["practiceDrafts.s" + seq + ".more"] = false;
      patch["practiceDrafts.s" + seq + ".day"] = idx < 0 ? 7 : idx;
      patch["practiceDrafts.s" + seq + ".goal"] = p.goals.indexOf(p.goal);
    }
    const opening = !open[field] && field !== "edit";
    this.setData(patch, () => {
      if (this.visible && opening) reveal(seq, field);
    });
  },
  practiceInput(e) {
    const { seq, field } = e.currentTarget.dataset;
    const value = e.detail.value;
    this.setData({
      ["practiceDrafts.s" + seq + "." + field]:
        field === "answer" || field === "text" ? value : Number(value),
    });
  },
  practiceSubmit(e) {
    const { seq, op } = e.currentTarget.dataset;
    const card = this.data.turns.find((t) => t.seq === seq)?.card;
    if (!card?.practice) return;
    const p = card.practice;
    const draft = this.data.practiceDrafts["s" + seq] || {};
    const data = { op, seq, workspace: this.workspace, revision: p.revision };
    if (op === "plan") {
      data.date = p.dates[draft.day].date;
      data.goal = p.goals[draft.goal];
    }
    if (op === "answer") data.answer = draft.answer;
    if (op === "audit") {
      data.text = draft.text;
      data.channel = p.channels[draft.channel ?? p.channelIndex];
    }
    return this.act(async (valid) => {
      try {
        const result = await api.request("agent/business-practice", "POST", data);
        if (!valid()) return;
        const chat = this.data.chat;
        this.display({
          ...chat,
          messages: chat.messages.map((m) => (m.seq === seq ? { ...m, card: result.card } : m)),
        });
        this.setData(
          {
            ["practiceDrafts.s" + seq]:
              op === "audit" ? {} : { ...draft, error: "", edit: false, demo: false },
            ...(result.consultQuota ? { consultQuota: result.consultQuota } : {}),
            ...(result.businessTodos ? { businessTodos: result.businessTodos } : {}),
            ...(op === "plan" && this.data.campaignSeq === seq ? { campaignSeq: null } : {}),
          },
          () => {
            if (valid() && op === "answer") reveal(seq, "feedback");
            if (valid() && op === "audit" && wx.pageScrollTo)
              wx.pageScrollTo({ selector: "#turn-" + seq, duration: 180 });
          },
        );
      } catch (err) {
        if (valid()) this.setData({ ["practiceDrafts.s" + seq + ".error"]: err.message });
      }
    });
  },
};
