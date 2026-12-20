import React, { useState, useEffect } from "react";
import { Support } from "./Support.jsx";
import { api, copyText, dateText } from "./ui.jsx";
const taskStates = { queued: "等待制作", running: "正在制作", failed: "制作中断", complete: "已完成" };
const orderStates = { pending: "待支付", paid: "已支付", refunded: "已退款", cancelled: "已关闭" };
const money = (cents) => "¥" + (cents / 100).toFixed(2);
export default function Merchants({ role, tip, initialLogin = "" }) {
  const [list, setList] = useState([]),
    [search, setSearch] = useState(""),
    [offset, setOffset] = useState(0),
    [detail, setDetail] = useState(null),
    [resetInfo, setResetInfo] = useState(null),
    [f, set] = useState({
      login: initialLogin,
      role: "",
      reason: "",
      ref: "",
      amount: "",
    }),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  // The superuser, finance and support may read one merchant's profile, tasks, orders and ledger.
  const canInspect = !role || role === "finance" || role === "support";
  const listUrl = "/admin/merchants?limit=100&offset=" + offset + "&q=" + encodeURIComponent(search.trim());
  async function load() {
    setList(await api(listUrl));
  }
  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => api(listUrl).then(rows => {
      if (active) setList(rows);
    }).catch(e => active && setErr(e.message)), 180);
    return () => { active = false; clearTimeout(timer); };
  }, [listUrl]);
  useEffect(() => {
    setDetail(null);
    setResetInfo(null);
    if (!f.login || !canInspect) return;
    let active = true;
    api("/admin/merchants/" + encodeURIComponent(f.login))
      .then((d) => {
        if (active) setDetail(d);
      })
      .catch((e) => {
        if (active) setErr(e.message);
      });
    return () => {
      active = false;
    };
  }, [f.login, canInspect]);
  const creator = list.find((item) => item.unlimitedCredits);
  const selected = list.find((item) => item.login === f.login);
  async function act(path, values = f) {
    setBusy(true);
    setErr("");
    try {
      await api("/admin/" + path, "POST", values);
      await load();
      tip("操作已记录");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="formpanel">
      <h2>商家与权限</h2>
      {!role && creator && (
        <div className="datarows">
          <div>
            <span>我的创作账号 · {creator.login} · 制作积分和每日咨询不限量</span>
            <button className="secondary" disabled={busy} onClick={() => {
              if (window.confirm("解除 " + creator.login + " 的绑定？将恢复原有咨询额度和制作计费。"))
                act("creator", { login: creator.login, bind: false });
            }}>解除绑定</button>
          </div>
        </div>
      )}
      <label className="field">搜索商家
        <input type="search" placeholder="输入账号或邮箱" value={search}
          onChange={e => { setSearch(e.target.value); setOffset(0); }} />
      </label>
      <div className="actions">
        <button disabled={!offset} onClick={() => setOffset(offset - 100)}>上一页</button>
        <span>第 {1 + offset/100} 页</span>
        <button disabled={list.length < 100} onClick={() => setOffset(offset + 100)}>下一页</button>
      </div>
      <label className="field">
        商家账号
        <select
          value={f.login}
          disabled={busy}
          onChange={(e) => set({ ...f, login: e.target.value })}
        >
          <option value="">选择商家</option>
          {list.map((m) => (
            <option key={m.login}>{m.login}</option>
          ))}
        </select>
      </label>
      {list
        .filter((m) => m.login === f.login)
        .map((m) => (
          <p key={m.login}>
            {m.unlimitedCredits ? "制作积分和每日咨询不限量" : m.credits + " 积分"} · {m.tasks} 个任务 · {m.orders} 笔已付订单
          </p>
        ))}
      {!role && !creator && (
        <details className="creator-link">
          <summary>绑定我的创作账号 · 制作积分和每日咨询不限量</summary>
          <p>请在上方选择自己的商家账号。三端共用这两项权益。绑定不会授予后台权限。</p>
          {selected?.role ? <p>员工账号无法绑定。</p> : selected && (
            <form key={f.login} onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const password = new FormData(form).get("password");
              form.reset();
              act("creator", { login: selected.login, bind: true, password });
            }}>
              <input type="hidden" name="username" autoComplete="username" value={selected.login} />
              <label className="field">
                {selected.login} 的商家密码
                <input type="password" name="password" autoComplete="current-password" required maxLength={160} />
              </label>
              <button type="submit" className="primary" disabled={busy}>验证并绑定</button>
            </form>
          )}
        </details>
      )}
      {err && <p role="alert" className="error">{err}</p>}
      {detail && (
        <details open>
          <summary>商家档案与记录</summary>
          <div className="datarows">
            {[
              ["商家名称", detail.profile.name || "未填写"],
              ["经营行业", detail.profile.industryTags?.join("、") || detail.profile.industry || "未填写"],
              ["主要商品或服务", detail.profile.product || "未填写"],
              ["所在地区", detail.profile.city || "未填写"],
              ["注册时间", dateText(detail.created)],
              ["后台角色", detail.role === "operations" ? "运营" : detail.role === "finance" ? "财务" : detail.role === "support" ? "客服" : "无"],
            ].map(([k, v]) => (
              <div key={k}>
                <span>{k}</span>
                <b>{v}</b>
              </div>
            ))}
          </div>
          {(!role || role === "support") && (
            <div className="inline" style={{ marginTop: 10, marginBottom: 10 }}>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => {
                  if (!window.confirm("强制让 " + detail.login + " 的全部网页和小程序设备下线？")) return;
                  act("merchants/" + encodeURIComponent(detail.login) + "/revoke-sessions", {});
                }}
              >
                强制退出全部设备
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  setErr("");
                  try {
                    const res = await api("/admin/merchants/" + encodeURIComponent(detail.login) + "/reset-link", "POST", {});
                    setResetInfo(res);
                    tip("已生成 30 分钟有效的一次性重置码");
                  } catch (e) {
                    setErr(e.message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                生成一次性重置码（30分钟）
              </button>
            </div>
          )}
          {resetInfo && (
            <div className="datarows" style={{ marginBottom: 10 }}>
              <div>
                <span>一次性重置码（仅一次有效，到期 {resetInfo.expires}）</span>
                <code>{resetInfo.token}</code>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => copyText(resetInfo.token).then(() => tip("已复制重置码"))}
                >
                  复制重置码
                </button>
              </div>
            </div>
          )}
          <h3>最近任务</h3>
          {detail.jobs.length ? detail.jobs.map((j) => (
            <p key={j.id}>
              {taskStates[j.state] || j.state} · {j.brief} · {j.cost} 积分 · {dateText(j.created)}
              {j.state === "failed" && j.error ? " · " + j.error : ""}
              {j.state === "running" && j.stage ? " · " + j.stage : ""}
            </p>
          )) : <p>暂无任务</p>}
          <h3>订单</h3>
          {detail.orders.length ? detail.orders.map((o) => (
            <p key={o.id}>{o.name} · {money(o.cents)} · {orderStates[o.state]} · {dateText(o.created)}</p>
          )) : <p>暂无订单</p>}
          <h3>积分流水</h3>
          {detail.ledger.length ? detail.ledger.map((l, i) => (
            <p key={i}>{l.note} · {l.delta > 0 ? "+" : ""}{l.delta} · {dateText(l.created)}</p>
          )) : <p>暂无流水</p>}
        </details>
      )}
      {!role && (
        <>
          <label className="field">
            管理员角色
            <select
              value={f.role}
              onChange={(e) => set({ ...f, role: e.target.value })}
            >
              {[
                ["", "无"],
                ["operations", "运营"],
                ["finance", "财务"],
                ["support", "客服"],
              ].map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={busy || !f.login}
            onClick={() => act("staff")}
          >
            保存权限
          </button>
        </>
      )}
      {role !== "support" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            act("credits");
          }}
        >
          <h3>积分调整</h3>
          {[
            ["amount", "积分（扣减填负数）"],
            ["ref", "关联任务或业务单号"],
            ["reason", "调整原因"],
          ].map(([k, l]) => (
            <label className="field" key={k}>
              {l}
              <input
                required
                type={k === "amount" ? "number" : "text"}
                value={f[k]}
                onChange={(e) =>
                  set({
                    ...f,
                    [k]:
                      k === "amount" ? Number(e.target.value) : e.target.value,
                  })
                }
              />
            </label>
          ))}
          <button className="secondary" disabled={busy || !f.login}>
            确认调整
          </button>
        </form>
      )}
      {(!role || role === "support") && <Support admin />}
    </section>
  );
}
