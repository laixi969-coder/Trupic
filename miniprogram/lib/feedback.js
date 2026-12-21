// Pass identifiers only. The server resolves the selected version in this workspace.
module.exports = function dislike(e) {
  const { work, n, seq, kind, page } = e.currentTarget.dataset;
  const target = work ? "work=" + encodeURIComponent(work) + "&n=" + Number(n || 1) :
    "seq=" + Number(seq) + "&kind=" + encodeURIComponent(kind) + (kind === "knowledge_card" ? "&page=" + Number(page || 1) : "");
  wx.navigateTo({ url: "/pages/feedback/feedback?" + target });
};
