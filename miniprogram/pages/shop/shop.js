// Plans and credit packs. Uses native WeChat Pay when configured (non-iOS), with browser link fallback.
const api = require("../../lib/api");

const cycles = { month: "月付", year: "年付", pack: "积分包" };
const states = { pending: "待付款", paid: "已付款", closed: "已关闭", cancelled: "已关闭", refunded: "已退款" };

function isIOS() {
  try {
    const info = wx.getDeviceInfo ? wx.getDeviceInfo() : wx.getSystemInfoSync();
    return String(info?.platform || "").toLowerCase() === "ios";
  } catch (_) {
    return false;
  }
}

Page({
  data: { offers: [], orders: [], subscription: "", account: "", canPay: false, busy: "", error: "" },
  async onShow() {
    if (this.pendingOrderId) {
      const oid = this.pendingOrderId;
      this.pendingOrderId = "";
      try { await api.request("orders/" + oid + "/check", "POST", {}); } catch (_) {}
    }
    return this.load();
  },
  async load() {
    try {
      const [shop, state] = await Promise.all([api.request("shop"), api.request("state")]);
      this.setData({
        offers: shop.offers.map((o) => ({
          ...o,
          cycleName: cycles[o.cycle],
          money: (o.cents / 100).toFixed(2),
        })),
        orders: shop.orders.map((o) => ({ ...o, stateName: states[o.state] || o.state, money: (o.cents / 100).toFixed(2) })),
        subscription: shop.subscription ? "有效期至 " + String(shop.subscription.ends).slice(0, 10) : "",
        canPay: shop.canPay,
        canCheck: shop.canCheck,
        account: state.login || "",
        credits: state.credits,
        unlimitedCredits: !!state.unlimitedCredits,
        unlimitedConsults: !!state.unlimitedConsults,
        error: "",
      });
    } catch (e) {
      this.setData({ error: e.message });
    }
  },
  async buy(e) {
    const offer = this.data.offers.find((o) => o.id === e.currentTarget.dataset.id);
    if (this.data.busy || !offer) return;
    this.setData({ busy: offer.id });
    try {
      if (!this.requestKey || this.offer !== offer.id) {
        this.offer = offer.id;
        this.requestKey = "wx-" + Date.now() + "-" + Math.random().toString(36).slice(2);
      }
      const order = await api.request("orders", "POST", {
        offer: offer.id,
        cents: offer.cents,
        credits: offer.credits,
        bonus: offer.bonus,
        requestKey: this.requestKey,
      });
      if (order.wxPay && !isIOS() && wx.requestPayment) {
        try {
          await new Promise((resolve, reject) =>
            wx.requestPayment({ ...order.wxPay, success: resolve, fail: reject }),
          );
          try { await api.request("orders/" + order.id + "/check", "POST", {}); } catch (_) {}
          wx.showToast({ title: "支付完成，正在更新积分", icon: "none" });
          await this.load();
          return;
        } catch (payErr) {
          if (String(payErr?.errMsg || "").includes("cancel")) {
            wx.showToast({ title: "已取消支付，订单保留在下方", icon: "none" });
            await this.load();
            return;
          }
        }
      }
      if (!order.checkout) throw new Error("订单已创建，付款链接暂时无法生成，请稍后在订单列表重试。");
      this.pendingOrderId = order.id;
      wx.setClipboardData({ data: order.checkout });
      wx.showModal({
        title: "订单已创建",
        content: isIOS()
          ? "受苹果系统规则限制，付款链接已复制到剪贴板。请在手机浏览器打开付款，切回小程序会自动刷新积分。"
          : "付款链接已复制，请在手机浏览器打开并完成支付。付款后切回这里会自动刷新积分。",
        showCancel: false,
      });
      await this.load();
    } catch (e) {
      api.message(e);
    } finally {
      this.setData({ busy: "" });
    }
  },
  async checkPayment(e) {
    const id = e.currentTarget.dataset.id;
    if (this.data.busy) return;
    this.setData({ busy: id });
    try {
      if (this.data.checking !== id) await api.request("orders/" + id + "/check", "POST", {});
      this.setData({ checking: this.data.checking === id ? "" : id });
      await this.load();
    } catch (e) { api.message(e); }
    finally { this.setData({ busy: "" }); }
  },
  copyOrder(e) {
    const order = this.data.orders.find((o) => o.id === e.currentTarget.dataset.id);
    if (order?.checkout) wx.setClipboardData({ data: order.checkout });
  },
  account() {
    wx.navigateTo({ url: "/pages/promotion/promotion" });
  },
});
