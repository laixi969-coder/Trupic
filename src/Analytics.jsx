import React, { useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  CalendarDays,
  ChartNoAxesColumn,
  CheckCheck,
  CircleDollarSign,
  ClipboardList,
  Cpu,
  GitFork,
  Layers3,
  LayoutDashboard,
  RefreshCw,
  Settings2,
  Users,
  Wallet,
} from "lucide-react";
import {
  ComparisonBars,
  CurrencySelect,
  DeliveryMix,
  ModelRanking,
  ModelTimeline,
  ProviderSpend,
  RetentionHeatmap,
  useBillCurrency,
} from "./AnalyticsCharts.jsx";
import { api } from "./ui.jsx";
import "./analytics.css";

const pages = {
  overview: ["经营总览", LayoutDashboard],
  merchants: ["商家分析", Users],
  growth: ["裂变与渠道", GitFork],
  delivery: ["创作与交付", Layers3],
  models: ["模型用量与费用", Cpu],
  finance: ["收入与积分", Wallet],
  operations: ["运营与治理", ClipboardList],
};
const names = {
  sales_script: "答客脚本", science: "科普", pain_point: "消费疑问", fictional_case: "情景示例",
  package: "整套交付", bundle: "商品套图", plan: "计划转制作",
  task: "助理交付", work: "作品详情", creation: "一键创作", recommendation: "今日推荐",
  consult: "快答", follow_reply: "顾客接话", material_result: "印刷物料", success: "成功", denied: "拒绝", demo: "演示",
  food: "餐饮", retail: "零售", bright: "轻快明亮", warm: "温暖亲切",
  model_total: "按模型出账",
  merchant: "商家邀请",
  agent: "代理渠道",
  both: "联合推广",
  unattributed: "无已知归属",
  production: "业务调用",
  test: "后台测试",
  service: "后台服务",
  unknown: "未记录",
  store_owner: "门店老板",
  staff_sales: "店长 / 销售",
  solo_advisor: "独立从业者",
  subscribed: "订阅中",
  guest: "访客",
  standard: "已绑定 · 无有效订阅",
  native: "微信小程序",
  preview: "小程序网页预览",
  web: "网页",
  text: "文案",
  copy: "文案",
  poster: "海报",
  video: "视频",
  image: "图片",
  edit: "图像编辑",
  vision: "视觉审核",
  open: "邀请落地到访",
  share: "发起微信分享",
  paid: "首次实付",
  generate: "首次有效生成",
  first: "首次购买订阅",
  repeat: "再次购买订阅",
  pack: "积分包",
  complete: "已交付",
  running: "制作中",
  queued: "排队中",
  failed: "失败",
  cancelled: "已取消",
  settled: "已结算",
  pending: "待结算",
  reversed: "已冲回",
  recovery_due: "待追回",
  recovered: "已追回",
  payer_review: "付款待核对",
  rejected: "已驳回",
  download: "下载",
  convert: "转制",
  tweak: "修改",
  playbook_confirm: "确认玩法",
  knowledge_card: "制作知识卡",
  refresh_skip: "跳过推荐",
  screenshot_reply: "截图答疑",
  knowledge: "行业科普",
  sales_coach: "销售话术",
  playbook: "活动玩法",
  material: "经营物料",
};
const name = (v) => (Object.hasOwn(names, v) ? names[v] : v || "—");
const num = (v) => (v == null ? "—" : Number(v).toLocaleString("zh-CN"));
const money = (v, scale = 100) =>
  v == null
    ? "待对账"
    : "¥" +
      (v / scale).toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: scale === 100 ? 2 : 6,
      });
const pct = (a, b) => (b ? ((100 * a) / b).toFixed(1) + "%" : "—");
const sec = (ms) => (ms == null ? "—" : num(Math.round(ms) / 1000) + " 秒");
const day = (d) => d.toISOString().slice(0, 10);
const ago = (n) => day(new Date(Date.now() - n * 86400000));
const sum = (rows, key) => rows.reduce((n, r) => n + (r[key] ?? 0), 0);
const path = (page, filters) =>
  "#admin/" + page + (filters.toString() ? "?" + filters : "");
const routes = {
  merchants: "merchants",
  growth: "growth",
  models: "platforms",
  delivery: "works",
  finance: "finance",
  operations: "audit",
  overview: "merchants",
};

function Card({ label, value, note, icon: Icon = ChartNoAxesColumn, onClick }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag className="an-stat" onClick={onClick}>
      <span className="an-stat-label">
        {label}
        <Icon size={16} />
      </span>
      <strong>{value}</strong>
      <small>{note}</small>
    </Tag>
  );
}
function Panel({ title, note, children, action }) {
  return (
    <section className="an-panel">
      <header>
        <div>
          <h2>{title}</h2>
          {note && <p>{note}</p>}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}
function Table({ title, note, cols, rows, empty = "所选范围暂无记录", onRow, action }) {
  return (
    <Panel title={title} note={note} action={action}>
      <div className="an-scroll">
        <table>
          <thead>
            <tr>
              {cols.map(([h]) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {cols.map(([h, key], j) => {
                  const value =
                    typeof key === "function" ? key(r) : num(r[key]);
                  return (
                    <td key={h}>
                      {j === 0 && onRow ? (
                        <button className="an-text" onClick={() => onRow(r)}>
                          {value}
                        </button>
                      ) : (
                        value
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <div className="an-empty">{empty}</div>}
    </Panel>
  );
}
function Issues({ data, manage }) {
  const items = [
    ["waiting", "提交超 1 小时仍在制作或排队", "works"],
    ["models", "模型连续失败冷却中", "platforms"],
    ["payments", "付款待核对", "growth"],
    ["ownership", "推广归属待核查", "growth"],
    ["recovery", "退款佣金待追回", "growth"],
    ["support", "商家反馈待回复", "merchants"],
    ["storage", "云文件同步异常", "platforms"],
  ];
  return (
    <Panel title="当前待处理" note="按当前状态统计">
      <div className="an-issues">
        {items
          .sort((a, b) => data[b[0]] - data[a[0]])
          .map(([k, label, target]) => (
            <button key={k} onClick={() => manage(target, k)}>
              <i className={data[k] ? "attention" : ""} />
              <span>{label}</span>
              <b>{num(data[k])}</b>
              <ArrowRight size={14} />
            </button>
          ))}
      </div>
    </Panel>
  );
}
function Trend({ rows, start, end, since, selectDay }) {
  const [series, setSeries] = useState("delivered");
  const stamps = new Map(rows.map((r) => [r.day, r]));
  const points = [];
  for (let t = Date.parse(start); t <= Date.parse(end); t += 86400000) {
    const date = day(new Date(t));
    points.push({
      date,
      value:
        series === "registered" && date < since.slice(0, 10)
          ? null
          : (stamps.get(date)?.[series] ?? 0),
    });
  }
  const max = Math.max(1, ...points.map((p) => p.value || 0));
  return (
    <Panel title="商家增长趋势" note="每日首次达成的商家数 · UTC">
      <div className="an-series">
        {[
          ["registered", "绑定账号"],
          ["delivered", "收到首作"],
          ["paying", "首次实付"],
        ].map(([k, t]) => (
          <button
            key={k}
            aria-pressed={series === k}
            onClick={() => setSeries(k)}
          >
            {t}
          </button>
        ))}
      </div>
      <div className="an-plot">
        <div className="an-scale">
          <span>{num(max)}</span>
          <span>0</span>
        </div>
        <div className="an-bars" data-dense={points.length > 60}>
          {points.map((p) => (
            <button
              key={p.date}
              disabled={p.value === null}
              title={
                p.date +
                " · " +
                (p.value === null ? "采集前" : num(p.value) + " 家")
              }
              aria-label={p.date + " 查看当日"}
              onClick={() => selectDay(p.date)}
            >
              <i
                style={{
                  height: p.value
                    ? Math.max(2, (100 * p.value) / max) + "%"
                    : p.value === null
                      ? 0
                      : "1px",
                }}
              />
            </button>
          ))}
        </div>
      </div>
      <div className="an-axis">
        <span>{start}</span>
        <span>{end}</span>
      </div>
    </Panel>
  );
}
function Filters({ label, field, options, value, update }) {
  return (
    <label className="an-filter">
      {label}
      <select
        value={value || ""}
        onChange={(e) => update(field, e.target.value)}
      >
        <option value="">全部</option>
        {options.map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}
const col = (label, key) => [label, (r) => name(r[key])];
const cash = (label, key) => [label, (r) => money(r[key])];

const followupGroups = {
  renew: ["订阅即将到期", "未来 7 天内订阅到期，优先查看最早到期的账号。"],
  inactive: [
    "已付费待召回",
    "距最近一次有效使用和未退款付款都已满 14 天，优先查看累计付款较高的账号。",
  ],
  activate: [
    "新商家待激活",
    "绑定满 3 天且在最近 30 天内，尚无制作、物料或采纳记录，也无未退款付款。",
  ],
};

function CustomerFollowups({ rows, inspect, reload }) {
  const [chosen, choose] = useState(null);
  const [deferred, setDeferred] = useState(false);
  const [entry, edit] = useState(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const groups = Object.keys(followupGroups);
  const visible = rows.filter((r) => Boolean(r.deferred) === deferred);
  const first = groups.find((k) => visible.some((r) => r.segment === k));
  const selected = chosen || first || "renew";
  const list = visible.filter((r) => r.segment === selected);
  async function save(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await api("/admin/merchant-followup", "POST", entry);
      choose(entry.segment);
      setDeferred(true);
      edit(null);
      reload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Table
        title="今日商家跟进名单"
        note={
          followupGroups[selected][1] +
          " 按今天的状态和页面商家筛选计算，每组最多显示 50 家。到期、召回、激活依次优先。"
        }
        action={
          <div className="an-followup-controls">
            <label className="an-filter">
              跟进类型
              <select value={selected} onChange={(e) => choose(e.target.value)}>
                {groups.map((k) => (
                  <option key={k} value={k}>
                    {followupGroups[k][0]}（
                    {visible.find((r) => r.segment === k)?.total || 0} 家）
                  </option>
                ))}
              </select>
            </label>
            <label className="an-filter">
              名单
              <select
                value={deferred ? "later" : "due"}
                onChange={(e) => setDeferred(e.target.value === "later")}
              >
                <option value="due">待跟进</option>
                <option value="later">已安排回访</option>
              </select>
            </label>
          </div>
        }
        rows={list}
        empty={
          deferred
            ? "当前分组没有已安排回访的商家"
            : "当前分组没有需要跟进的已绑定商家"
        }
        onRow={(r) => inspect(r.login)}
        cols={[
          ["商家账号", (r) => r.login],
          col("来源", "channel"),
          [
            selected === "renew"
              ? "到期日"
              : selected === "inactive"
                ? "最近有效付款"
                : "绑定日",
            (r) =>
              (r.expires && selected === "renew"
                ? r.expires
                : selected === "inactive"
                  ? r.lastPaid
                  : r.boundAt
              )?.slice(0, 10) || "—",
          ],
          ["最近有效使用", (r) => r.lastActive?.slice(0, 10) || "暂无记录"],
          ["累计未退款付款", (r) => money(r.paidCents || 0)],
          ["回访日期", (r) => r.nextDay || "—"],
          [
            "最近跟进结果",
            (r) => <span className="an-followup-note">{r.note || "—"}</span>,
          ],
          [
            "操作",
            (r) => (
              <button
                className="an-text"
                disabled={busy}
                onClick={() => {
                  edit({
                    tenant: r.tenant,
                    login: r.login,
                    segment: r.segment,
                    revision: r.revision,
                    note: r.note || "",
                    nextDay: r.deferred ? r.nextDay : ago(-7),
                  });
                  setError("");
                }}
              >
                记录跟进
              </button>
            ),
          ],
        ]}
      />
      {entry && (
        <Panel
          title={"记录跟进 · " + entry.login}
          note="回访日前该商家列在已安排回访中，到期仍符合条件时重新列入待跟进。"
        >
          <form className="an-followup-form" onSubmit={save}>
            <label>
              跟进结果
              <textarea
                autoFocus
                required
                maxLength={500}
                value={entry.note}
                onChange={(e) => edit({ ...entry, note: e.target.value })}
              />
            </label>
            <label>
              下次回访（UTC）
              <input
                type="date"
                required
                min={ago(-1)}
                value={entry.nextDay}
                onChange={(e) => edit({ ...entry, nextDay: e.target.value })}
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <div>
              <button className="primary" disabled={busy}>
                保存回访安排
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => edit(null)}
              >
                取消
              </button>
            </div>
          </form>
        </Panel>
      )}
    </>
  );
}

function MerchantReport({ d, inspect, reload, reconcile }) {
  const customers = d.customers || [];
  return (
    <>
      <div className="an-cards">
        <Card
          label="新绑定商家"
          value={num(d.registered)}
          note="按账号实际绑定时间"
          icon={Users}
        />
        <Card
          label="经营助理采纳商家"
          value={num(d.advice)}
          note="复制、下载或采纳建议"
          icon={CheckCheck}
        />
        <Card
          label="发起制作商家"
          value={num(d.creators)}
          note="按工作空间去重"
          icon={Layers3}
        />
        <Card
          label="收到首作商家"
          value={num(d.firstWorks)}
          note="首次成功交付作品"
          icon={Activity}
        />
      </div>
      <CustomerFollowups
        rows={d.followups || []}
        inspect={inspect}
        reload={reload}
      />
      <Table
        title="商家收入与交付成本"
        note={`所选期间发起且已结束的任务已核对 ${customers[0]?.allBilled || 0} / ${customers[0]?.allJobs || 0} 项。按已核对成本列出前 50 家，未绑定工作室合并显示。净实收按收退款日期统计。`}
        rows={customers}
        action={
          customers[0]?.allBilled < customers[0]?.allJobs && (
            <button className="an-text" onClick={reconcile}>
              核对任务成本
            </button>
          )
        }
        empty="所选期间没有已结束的制作任务或收退款记录"
        cols={[
          [
            "商家",
            (r) =>
              r.login ? (
                <button className="an-text" onClick={() => inspect(r.login)}>
                  {r.login}
                </button>
              ) : (
                `未绑定工作室（${r.workspaces} 家）`
              ),
          ],
          cash("净实收", "netCents"),
          ["成功交付", "delivered"],
          ["已核对 / 已结束任务", (r) => r.billed + " / " + r.jobs],
          ["已核对制作成本", (r) => (r.jobs ? money(r.cost, 1e6) : "—")],
          [
            "平均每份交付",
            (r) =>
              !r.delivered
                ? "—"
                : r.billed === r.jobs
                  ? money(r.cost / r.delivered, 1e6)
                  : "待完整核对",
          ],
        ]}
      />
      <div className="an-split">
        <Panel
          title="新商家行为覆盖率"
          note="同批绑定商家中，完成各项行为的比例。"
        >
          <ComparisonBars
            labels={["商家占比"]}
            ceiling={100}
            format={(v) => v.toFixed(1) + "%"}
            rows={
              d.activation?.registered
                ? [
                    ["采纳助理建议", "adopted"],
                    ["确认制作", "confirmed"],
                    ["获得首作", "delivered"],
                    ["实际付费", "paying"],
                  ].map(([label, key]) => ({
                    label,
                    values: [
                      (100 * d.activation[key]) / d.activation.registered,
                    ],
                    detail:
                      num(d.activation[key]) +
                      " / " +
                      num(d.activation.registered) +
                      " 家",
                  }))
                : []
            }
          />
        </Panel>
        <Panel
          title="商家留存热力图"
          note="按首次使用周比较，单元格显示回来的商家数和观察期已满的商家数。"
        >
          <RetentionHeatmap rows={d.retention} />
        </Panel>
      </div>
      <Table
        title="新绑定商家的激活与付费"
        note="跟踪所选期间绑定账号的同一批商家至今，包含绑定前在同一工作室的体验。"
        rows={d.activation ? [d.activation] : []}
        empty="所选时段尚未采集账号绑定事件"
        cols={[
          ["绑定账号", "registered"],
          ["采纳助理建议", "adopted"],
          ["签发报价", "quoted"],
          ["确认制作", "confirmed"],
          ["拿到首作", "delivered"],
          ["实际付费", "paying"],
        ]}
      />
      <Table
        title="商家留存"
        note="按首次有效使用周分组。次周为第 7–13 天，第四周为第 21–27 天；只用观察期已满的商家计算留存。"
        rows={d.retention}
        cols={[
          ["首次使用周", (r) => r.week],
          ["首次使用商家", "activated"],
          ["次周回来 / 可观察", (r) => r.retained2 + " / " + r.eligible2],
          ["次周留存", (r) => pct(r.retained2, r.eligible2)],
          ["第四周回来 / 可观察", (r) => r.retained4 + " / " + r.eligible4],
          ["第四周留存", (r) => pct(r.retained4, r.eligible4)],
        ]}
      />
      <div className="an-split">
        <Table
          title="行业分布"
          note="一家商家可归入多个行业。"
          rows={d.industries}
          cols={[
            col("档案行业", "industry"),
            ["有效使用", "active"],
            ["获得成品", "creators"],
            ["付款商家", "paying"],
          ]}
        />
        <Table
          title="使用入口"
          note="同一商家可在多个入口活跃。"
          rows={d.surfaces}
          cols={[
            col("入口", "surface"),
            ["活跃商家", "active"],
            ["制作及采纳次数", "actions"],
          ]}
        />
      </div>
      <p className="an-note">
        自 {d.trackingSince.slice(0, 10)} 起记录绑定时间与入口。所选分群中有{" "}
        {num(d.legacy)} 家历史账号缺少绑定时间。
      </p>
    </>
  );
}
function GrowthReport({ d }) {
  const rows = d.channels;
  return (
    <>
      <div className="an-cards">
        <Card
          label="新增归属商家"
          value={num(sum(rows, "bound"))}
          note="按首次归属日去重"
          icon={GitFork}
        />
        <Card
          label="首作转化"
          value={pct(sum(rows, "activated"), sum(rows, "bound"))}
          note="完成图文或视频首作"
          icon={Layers3}
        />
        <Card
          label="实付转化"
          value={pct(sum(rows, "paying"), sum(rows, "bound"))}
          note="已归属商家中有实付记录"
          icon={Wallet}
        />
        <Card
          label="每百家带来新首作商家"
          value={
            d.fission.eligible
              ? num(
                  Math.round(
                    (1000 * d.fission.activated) / d.fission.eligible,
                  ) / 10,
                )
              : "—"
          }
          note={"30 天观察期已满 " + num(d.fission.eligible) + " 家"}
          icon={Users}
        />
      </div>
      <Panel
        title="各渠道首作与实付转化率"
        note="两项都以本渠道同期新增归属商家为分母。"
      >
        <ComparisonBars
          labels={["完成首作", "首次实付"]}
          ceiling={100}
          format={(v) => v.toFixed(1) + "%"}
          rows={rows
            .filter((r) => r.bound > 0)
            .map((r) => ({
              label: name(r.channel),
              detail: num(r.bound) + " 家归属商家",
              values: [
                (100 * r.activated) / r.bound,
                (100 * r.paying) / r.bound,
              ],
            }))}
        />
      </Panel>
      <Table
        title="渠道转化与次月留存"
        note="跟踪所选期间首次归属的商家至今天，联合推广只计一次。次月留存仅统计已观察完整次月的商家。"
        rows={rows}
        cols={[
          col("归属", "channel"),
          ["归属商家", "bound"],
          ["首作", "activated"],
          ["实付", "paying"],
          ["多次付款", "repaid"],
          ["再次邀请", "reinviters"],
          ["次月留存", (r) => pct(r.retained, r.mature)],
        ]}
      />
      <Table
        title="同批商家的收入与成本"
        rows={rows}
        cols={[
          col("归属", "channel"),
          cash("净实收", "netCents"),
          cash("应计佣金", "commission"),
          ["已核对模型费", (r) => money(r.cost, 1e6)],
          ["任务成本覆盖", (r) => r.reconciled + " / " + r.jobs],
          [
            "扣除佣金与任务模型费",
            (r) =>
              r.reconciled === r.jobs
                ? money(
                    (r.netCents - r.commission) * 10000 - (r.cost || 0),
                    1e6,
                  )
                : "待完整核对",
          ],
        ]}
      />
      <Table
        title="推广触达"
        note={
          "全平台链接行为，按事件、入口、推广类型去重。自 " +
          d.trackingSince.slice(0, 10) +
          " 开始采集。"
        }
        rows={d.touches}
        cols={[
          [
            "行为",
            (r) => (r.event === "copy" ? "复制邀请链接" : name(r.event)),
          ],
          col("入口", "surface"),
          col("推广类型", "kind"),
          ["去重工作空间", "people"],
        ]}
      />
      <Table
        title="代理与团队"
        note="按订单实付日筛选，展示当前退款和佣金状态。"
        rows={d.agents}
        cols={[
          col("推广账号", "owner"),
          col("团队", "team"),
          ["付款商家", "paying"],
          ["订单", "orders"],
          cash("退款后实收", "netCents"),
          cash("应计佣金", "commission"),
          cash("待追回", "recovery"),
        ]}
      />
      <Table
        title="两阶段邀请奖励"
        note="该批商家累计触发与发放记录，积分为邀请双方合计。"
        rows={d.rewards}
        cols={[
          col("阶段", "stage"),
          ["触发商家", "reached"],
          ["已处理阶段", "issued"],
          ["累计发放积分", "credits"],
          ["实际使用积分", "consumed"],
        ]}
      />
    </>
  );
}
const billAmount = (amount) =>
  amount == null
    ? "无账单记录"
    : (amount / 1e6).toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 6,
      });

function CostChangeReport({ d, drill }) {
  const changes = d.billChanges || [];
  const selection = useBillCurrency(changes);
  const list = changes.filter((r) => r.currency === selection.currency);
  return (
    <Table
      title="哪些模型的费用在上涨"
      note={`对比等长的上期（${d.previousStart} 至 ${d.previousEnd}），按费用增加额排序。天数表示有账单的日期数，当期金额仍可能调整。`}
      action={selection.currency && <CurrencySelect {...selection} />}
      rows={list}
      empty="两个期间均无账单记录"
      onRow={drill}
      cols={[
        col("模型", "model"),
        col("供应商", "platform"),
        ["本期金额", (r) => billAmount(r.current)],
        ["上期金额", (r) => billAmount(r.previous)],
        [
          "金额变化",
          (r) => {
            if (r.current == null || r.previous == null) return "待两期账单";
            const delta = r.current - r.previous;
            return (delta > 0 ? "+" : "") + billAmount(delta);
          },
        ],
        [
          "变化率",
          (r) =>
            r.current != null && r.previous > 0
              ? pct(r.current - r.previous, r.previous)
              : "—",
        ],
        [
          "有账天数（本期 / 上期）",
          (r) => r.currentDays + " / " + r.previousDays,
        ],
      ]}
    />
  );
}

function ModelReport({ d, drill, manage, start, end }) {
  const calls = sum(d.usage, "calls"),
    current = d.budget;
  const totals = new Map();
  for (const row of d.bills) totals.set(row.currency, (totals.get(row.currency) || 0) + row.amount);
  const amounts = [...totals.entries()].sort().map(([currency, amount]) =>
    (amount / 1e6).toLocaleString("zh-CN", { maximumFractionDigits: 6 }) + " " + currency);
  const daily = new Map();
  for (const r of d.dailyBills || []) {
    if (!daily.has(r.day)) daily.set(r.day, new Map());
    daily.get(r.day).set(r.currency, r.amount);
  }

  return (
    <>
      <div className="an-cards">
        <Card
          label="模型请求"
          value={num(calls)}
          note="含生产、测试与服务调用"
          icon={Cpu}
        />
        <Card
          label="请求成功率"
          value={pct(sum(d.usage, "ok"), calls)}
          note={num(calls - sum(d.usage, "ok")) + " 次失败"}
          icon={Activity}
        />
        <Card
          label="模型账单金额"
          value={amounts.length ? amounts.join(" / ") : "暂无账单"}
          note="各币种单独汇总"
          icon={Wallet}
        />
        <Card
          label="今日预算预留 · 全平台"
          value={
            current.limit == null
              ? "未设上限"
              : money(current.reserved || 0, 1e6)
          }
          note={
            current.limit == null
              ? "按已配置的调用限制执行"
              : "预算 " + money(current.limit, 1e6)
          }
          icon={CircleDollarSign}
        />
      </div>
      <Panel
        title="模型消耗排行"
        note="按同币种账单金额排名。自动账单包含该密钥在供应商处的全部费用，调用占比仅统计本地记录。"
      >
        <ModelRanking usage={d.usage} bills={d.bills} />
        <details className="an-bill-sync" open={d.billSync?.some((s) => s.state === "error") || undefined}>
          <summary>账单同步状态{d.billSync?.some((s) => s.platform === "bailian" && s.state === "setup") && " · 百炼待连接"}</summary>
          <p>服务每小时更新最近 35 个账单日。Atlas 使用 UTC，百炼采用供应商账单日期，当期金额可能随出账调整。</p>
          {[["atlas", "Atlas Cloud"], ["bailian", "阿里云百炼"]].map(([id, label]) => {
            const sync = d.billSync?.find((s) => s.platform === id);
            const state = { ok: "已同步", running: "正在同步", setup: "待配置", error: "同步失败" }[sync?.state] || "等待首次同步";
            return <p key={id}><strong>{label} · {state}</strong>
              {sync?.success && " · 上次成功 " + new Date(sync.success).toLocaleString()}
              {sync?.message && " · " + sync.message}
              {id === "bailian" && sync?.state === "setup" &&
                <button className="an-text" onClick={() => manage("platforms", null, {billing: "bailian"})}>配置账单连接</button>}</p>;
          })}
        </details>
      </Panel>
      <div className="an-split">
        <Panel
          title="模型日趋势"
          note="调用按 UTC 日统计，费用按供应商账单日和原币种显示。缺账日期留空。"
        >
          <ModelTimeline rows={d.days} dailyBills={d.dailyBills} start={start} end={end} />
        </Panel>
        <Panel title="供应商费用分布" note="按所选币种比较供应商账单金额。">
          <ProviderSpend bills={d.bills} />
        </Panel>
      </div>
      <CostChangeReport d={d} drill={drill} />
      <Table
        title="模型调用明细"
        note="点击模型可筛选其费用与失败原因。时延按请求统计，视频记录提交响应。"
        rows={d.usage}
        onRow={drill}
        cols={[
          col("模型", "model"),
          col("供应商", "platform"),
          col("能力", "kind"),
          ["请求", "calls"],
          ["成功率", (r) => pct(r.ok, r.calls)],
          ["输入 Token", "inputTokens"],
          ["输出 Token", "outputTokens"],
          ["上报输入 / 请求", (r) => r.tokenReports + " / " + r.calls],
          ["中位耗时", (r) => sec(r.medianMs)],
          ["P95 耗时", (r) => sec(r.p95Ms)],
          ["成功图像", "images"],
          ["视频提交秒数", "videoSeconds"],
          ["备用连接", "backup"],
        ]}
      />
      <Table
        title="模型账单明细"
        note="同日、模型和币种有自动账单时，采用供应商金额。覆盖天数指有账单记录的日期数。"
        rows={d.bills}
        onRow={drill}
        cols={[
          col("模型", "model"),
          col("供应商", "platform"),
          col("能力", "kind"),
          col("币种", "currency"),
          [
            "金额",
            (r) =>
              (r.amount / 1e6).toLocaleString("zh-CN", {
                maximumFractionDigits: 6,
              }),
          ],
          [
            "同币种占比",
            (r) =>
              pct(
                r.amount,
                sum(
                  d.bills.filter((b) => b.currency === r.currency),
                  "amount",
                ),
              ),
          ],
          ["账单来源", (r) => r.origins === "api" ? "自动同步" : r.origins === "manual" ? "手工核对" : "自动同步、手工核对"],
          ["覆盖天数", "days"],
          ["最近账期", (r) => r.lastDay],
        ]}
      />
      <div className="an-split">
        <Table
          title="调用来源"
          note="重跑指同一制作任务第二次及以后的执行。"
          rows={d.purposes}
          cols={[
            col("来源", "origin"),
            ["调用", "calls"],
            ["其中任务重跑", "retry"],
          ]}
        />
        <Table
          title="失败原因"
          rows={d.reasons}
          cols={[col("原因", "reason"), col("能力", "kind"), ["次数", "calls"]]}
        />
      </div>
      <Table
        title="每份交付的模型成本 · 全平台"
        note="按任务发起日和规格分组，包含失败与重跑成本。该组已结束任务全部核对后才计算单价。"
        rows={d.units}
        cols={[
          col("品类", "kind"),
          ["时长", (r) => (r.duration ? num(r.duration) + " 秒" : "—")],
          ["成功交付", "delivered"],
          ["成本覆盖", (r) => r.billed + " / " + r.jobs],
          ["已核对金额", (r) => money(r.cost, 1e6)],
          [
            "每份交付",
            (r) =>
              r.billed === r.jobs && r.delivered
                ? money(r.cost / r.delivered, 1e6)
                : "待完整核对",
          ],
        ]}
      />
      <Table
        title="每日用量与账单费用"
        rows={d.days}
        cols={[
          ["日期", (r) => r.day],
          ["调用", "calls"],
          ["失败", "failed"],
          ...[...totals.keys()].sort().map((currency) => [
            "费用 · " + currency, (r) => billAmount(daily.get(r.day)?.get(currency)),
          ]),
        ]}
      />
      <Table
        title="关联制作任务"
        note="调用数遵循模型筛选，任务成本包括该任务的所有模型。"
        rows={d.jobs}
        cols={[
          ["任务", (r) => r.id],
          col("商家", "merchant"),
          col("品类", "kind"),
          col("状态", "state"),
          ["记录调用", "calls"],
          ["失败", "failed"],
          ["任务账单", (r) => money(r.cost, 1e6)],
        ]}
      />
      <button className="an-link" onClick={() => manage("platforms")}>
        管理模型与核对账单 <ArrowRight size={15} />
      </button>
    </>
  );
}
function DeliveryReport({ d }) {
  return (
    <>
      <div className="an-cards">
        <Card
          label="助理创作需求"
          value={num(d.quotes.demands)}
          note="按发起日统计"
        />
        <Card
          label="已签发报价"
          value={num(d.quotes.quoted)}
          note="所选批次的对话任务"
        />
        <Card
          label="已确认制作"
          value={num(d.quotes.confirmed)}
          note="已关联制作批次"
        />
        <Card
          label="首稿可直接发布"
          value={pct(d.blind.firstDraftPublish, d.blind.firstDraftResponses)}
          note={
            d.blind.firstDraftPublish +
            " / " +
            d.blind.firstDraftResponses +
            " 份有效正式评价"
          }
        />
      </div>
      <Table title="同店文案重复率" rows={d.copyRepetition || []}
        note="同店同品类至少两件才比较。只看本期交付且仍在使用的版本。忽略排版空白，完全相同的文案从第二份起计为重复。主动复用定稿也会计入。"
        cols={[col("品类","kind"), ["可比较商家","merchants"], ["可比较作品","works"],
          ["重复份数","repeats"], ["重复率", r => pct(r.repeats, r.works)]]} />
      <Table title="同一作品的片尾读法对照" rows={d.blind.endingStyles || []}
        note="每件作品取期内首组核验通过的正式对照。工时只算已填写的版本，积分按结算流水汇总。"
        cols={[["行业", r => r.sector === "service" ? "到店服务" : name(r.sector)], col("读法","style"),
          ["份数","count"], ["直接发", r => pct(r.accepted,r.count)], ["有工时","timed"],
          ["平均改稿分钟", r => r.timed ? num(r.minutes / r.timed) : "—"], ["已结算积分","credits"]]} />
      <Table title="按行业看退稿原因" rows={d.blind.rejections || []}
        note="同一行业每版取首次反馈，排除演示和事实变化。自由填写的原因仅显示分类。"
        cols={[["行业", r => r.sector === "service" ? "到店服务" : name(r.sector)], ["退稿原因", r => r.reason], ["版本数","count"]]} />
      <Table title="每周取用内容的商家" rows={d.weeklyUse || []}
        note="按 UTC 周一分组，仅含所选日期。跨端去重，排除演示和测试。复用商家指一周内至少两天成功取用的商家。无法确认的下载列为未知。"
        cols={[["周一", r => r.week], ["商家", "merchants"], ["复用商家", "repeatMerchants"], ["不同结果", "results"], ["点击", "attempts"], ["成功", "successes"], ["失败", "failed"], ["取消", "cancelled"], ["拒绝", "denied"], ["未知", "unresolved"]]} />
      <Table title="每周按身份和入口看取用" rows={d.weeklyUseByRole || []}
        note="仅统计确认成功的操作。按操作时的身份分组，历史身份缺失时列为未记录。同一商家可能出现在多组。"
        cols={[["周一", "week"], ["身份", r => r.role ? name(r.role) : "未记录"], col("入口", "entry"), ["商家", "merchants"], ["复制", "copies"], ["保存或分享", "saves"]]} />
      <Table title="取用明细" rows={d.useBreakdown || []} note="按入口核对操作结果，未回传结果的点击归入未知。"
        cols={[col("端", "surface"), col("入口", "entry"), col("内容", "kind"), ["操作", r => r.action === "copy" ? "复制" : "保存或分享"], ["结果", r => r.result === "unknown" ? "未知" : name(r.result)], ["来源", r => r.source === "merchant" ? "正式" : name(r.source)], ["次数", "attempts"]]} />
      <Panel
        title="各品类交付进度"
        note="每条代表一个品类提交的全部任务，按当前状态拆分。"
      >
        <DeliveryMix rows={d.kinds} labelFor={name} />
      </Panel>
      <Table
        title="按品类看交付"
        note="按发起日统计任务当前进度。耗时从提交至成功交付。"
        rows={d.kinds}
        cols={[
          col("品类", "kind"),
          ["提交", "submitted"],
          ["已交付", "complete"],
          ["失败", "failed"],
          ["进行中", "open"],
          ["修改任务", "revisions"],
          ["成功率", (r) => pct(r.complete, r.complete + r.failed)],
          [
            "平均交付",
            (r) => (r.meanSeconds == null ? "—" : num(r.meanSeconds) + " 秒"),
          ],
        ]}
      />
      <Table
        title="线下物料"
        rows={d.materials}
        cols={[col("物料规格", "kind"), ["制作记录", "total"]]}
      />
      <Table
        title="最近制作任务"
        rows={d.recent}
        cols={[
          ["任务编号", (r) => r.id],
          col("商家", "merchant"),
          col("品类", "kind"),
          col("状态", "state"),
          ["发起时间", (r) => r.created.slice(0, 16).replace("T", " ")],
        ]}
      />
    </>
  );
}
function FinanceReport({ d }) {
  return (
    <>
      <div className="an-cards">
        <Card
          label="订单收款"
          value={money(sum(d.sales, "received"))}
          note="按实付日统计"
          icon={Wallet}
        />
        <Card
          label="退款"
          value={money(sum(d.sales, "refunded"))}
          note="按实际退款日统计"
        />
        <Card
          label="净实收"
          value={money(sum(d.sales, "net"))}
          note="本期收款减本期退款"
        />
        <Card
          label="制作已消耗积分"
          value={num(sum(d.credits, "consumed"))}
          note="按交付结算流水统计"
        />
      </div>
      <div className="an-split">
        <Panel
          title="各购买类型收款与退款"
          note="收款按实付日，退款按退款发生日。"
        >
          <ComparisonBars
            rows={d.sales.map((r) => ({
              label: name(r.kind),
              values: [r.received, r.refunded],
              detail: "净实收 " + money(r.net),
            }))}
            labels={["收款", "退款"]}
            format={(v) => money(v)}
          />
        </Panel>
        <Panel
          title="各来源积分发放与消耗"
          note="按本期流水展示，消耗可来自以前发放的积分。"
        >
          <ComparisonBars
            rows={d.credits.map((r) => ({
              label: r.source,
              values: [r.granted, r.consumed],
            }))}
            labels={["发放", "制作消耗"]}
            format={(v) => num(v) + " 分"}
          />
        </Panel>
      </div>
      <Table
        title="收款与退款"
        rows={d.sales}
        cols={[
          col("购买类型", "kind"),
          ["实付订单", "orders"],
          cash("收款", "received"),
          cash("退款", "refunded"),
          cash("净实收", "net"),
        ]}
      />
      <Table
        title="积分钱包流水"
        rows={d.credits}
        cols={[
          col("积分来源", "source"),
          ["发放", "granted"],
          ["预占", "reserved"],
          ["消耗", "consumed"],
          ["释放预占", "released"],
          ["到期", "expired"],
        ]}
      />
      <Table
        title="佣金结算状态"
        note="按订单实付日期选取，显示当前状态。"
        rows={d.commissions}
        cols={[
          col("状态", "status"),
          ["订单", "orders"],
          cash("佣金", "cents"),
        ]}
      />
    </>
  );
}
function OperationsReport({ d, manage }) {
  return (
    <>
      <div className="an-cards">
        {[
          ["待审案例", "casesPending", "cases"],
          ["待审知识", "knowledgePending", "knowledge"],
          ["灰度技能", "skillPilot", "skills"],
          ["灰度策略", "rulePilot", "rules"],
        ].map(([l, k, t]) => (
          <Card
            key={k}
            label={l}
            value={num(d.governance[k])}
            note="查看当前记录"
            onClick={() => manage(t)}
          />
        ))}
      </div>
      <Issues data={d.issues} manage={manage} />
      <Panel
        title="高频经营行为"
        note="按操作次数取前六个场景与行为组合，商家数在每个组合内去重。"
      >
        <ComparisonBars
          labels={["操作次数"]}
          rows={d.signals.slice(0, 6).map((r) => ({
            label:
              name(r.kind) +
              " · " +
              (r.event === "copy" ? "复制" : name(r.event)),
            detail: num(r.merchants) + " 家商家",
            values: [r.total],
          }))}
          format={(v) => num(v) + " 次"}
        />
      </Panel>
      <Table
        title="经营内容使用"
        rows={d.signals}
        cols={[
          col("场景", "kind"),
          ["行为", (r) => (r.event === "copy" ? "复制" : name(r.event))],
          ["操作次数", "total"],
          ["商家数", "merchants"],
        ]}
      />
      <Table
        title="商家回填的营销效果"
        note="按作品版本交付日期筛选。数据来源及统计区间由运营登记。"
        rows={d.effects}
        cols={[
          ["作品", (r) => r.work],
          ["版本", "n"],
          col("品类", "kind"),
          ["展示", "views"],
          ["点击", "clicks"],
          ["咨询", "inquiries"],
          ["到店", "visits"],
          ["来源与区间", (r) => r.source],
        ]}
      />
      <Table
        title="经营助理使用概况"
        note="当前累计记录"
        rows={[d.assistant]}
        cols={[
          ["对话", "conversations"],
          ["对话任务", "tasks"],
          ["等待确认", (r) => num(r.states?.quoted || 0)],
          ["已确认记忆", (r) => num(r.memories?.confirmed || 0)],
          ["待确认记忆", (r) => num(r.memories?.candidate || 0)],
          ["已压缩对话", "compactedConversations"],
        ]}
      />
      <Table
        title="管理操作"
        rows={d.actions}
        cols={[
          col("操作", "action"),
          ["次数", "total"],
          ["最近发生", (r) => r.latest.slice(0, 16).replace("T", " ")],
        ]}
      />
    </>
  );
}

function DailyOutcomes({ rows }) {
  const [feedback, setFeedback] = useState(false);
  const title = "每天办成事的商家";
  if (!rows) return <Panel title={title} note="暂时无法读取商家确认的办事记录。" />;
  const peak = Math.max(1, ...rows.map((r) => r.merchants));
  const columns = feedback
    ? [
        ["办成件数", "tasks"],
        ["明确反馈", "known"],
        ["有人问", "inquiry"],
        ["到店", "visit"],
        ["成交", "order"],
        ["没反应", "none"],
        ["说不准", "unknown"],
        ["未反馈", "unreported"],
      ]
    : [
        [
          "办成商家",
          (r) => (
            <span className="an-daily-count">
              <strong>{num(r.merchants)} 家</strong>
              <i aria-hidden="true" style={{ transform: `scaleX(${r.merchants / peak})` }} />
            </span>
          ),
        ],
        ["办成件数", "tasks"],
        [
          "首次办成耗时中位数",
          (r) => r.elapsedSamples
            ? num(r.medianSeconds) + " 秒 · " + num(r.elapsedSamples) + " 家"
            : "—",
        ],
        [
          "次日回访",
          (r) => {
            if (!r.merchants) return "—";
            if (r.nextDayRate == null) return "待观察";
            return num(r.nextDayMerchants) + " 家 · " + pct(r.nextDayRate, 1);
          },
        ],
        ["明确反馈", (r) => num(r.known) + " 件"],
      ];
  return (
    <div className="an-daily">
      <Table
        title={title}
        note={feedback
          ? "按办成日统计商家自报的最新结果，每件计一次。明确反馈包含没反应，不含说不准和未反馈。"
          : "只计商家确认办成的事，同店跨端每天算一家。耗时从当天首次打开首页算起，缺少起点的店不计。次日回访统计办成后第二天又打开首页的商家。"}
        action={
          <div className="an-series">
            <button aria-pressed={!feedback} onClick={() => setFeedback(false)}>办事情况</button>
            <button aria-pressed={feedback} onClick={() => setFeedback(true)}>商家自报结果</button>
          </div>
        }
        cols={[["日期（北京时间）", (r) => r.day], ...columns]}
        rows={rows}
      />
    </div>
  );
}

function OverviewReport({ d, go, manage, start, end, selectDay }) {
  return (
    <>
      <DailyOutcomes rows={d.dailyOutcomes} />
      <div className="an-cards overview">
        {[
          [
            "有效使用商家",
            num(d.active),
            "采纳建议或发起制作",
            Users,
            "merchants",
          ],
          [
            "收到首作商家",
            num(d.firstWorks),
            "首次收到成品",
            Layers3,
            "merchants",
          ],
          [
            "邀请带来首作",
            num(d.referred),
            "含商家与渠道联合推广",
            GitFork,
            "growth",
          ],
          [
            "成功交付任务",
            num(d.deliveries),
            "作品版本与已交付印刷物料",
            CheckCheck,
            "delivery",
          ],
          [
            "净实收",
            money(d.netCents),
            "按收款与退款发生日",
            Wallet,
            "finance",
          ],
          [
            "模型账单费用",
            money(d.billed, 1e6),
            d.billDay ? "最近账期 " + d.billDay : "本期暂无人民币账单",
            Cpu,
            "models",
          ],
        ].map(([l, v, n, I, p]) => (
          <Card
            key={l}
            label={l}
            value={v}
            note={n}
            icon={I}
            onClick={() => go(p)}
          />
        ))}
      </div>
      <div className="an-overview-grid">
        <Trend
          rows={d.trend}
          start={start}
          end={end}
          since={d.trackingSince}
          selectDay={selectDay}
        />
        <Issues data={d.issues} manage={manage} />
      </div>
    </>
  );
}

export function Analytics({ hash, managementTabs }) {
  const [slug, query = ""] = hash.replace(/^#admin\/?/, "").split("?");
  const page = Object.hasOwn(pages, slug) ? slug : "overview";
  const params = new URLSearchParams(query);
  const start = params.get("start") || ago(6),
    end = params.get("end") || ago(0);
  const dailyPreset = params.get("dailyPreset") === "1" || (!params.has("start") && !params.has("end"));
  const [dateForm, setDateForm] = useState(null),
    [error, setError] = useState(""),
    [result, setResult] = useState(null),
    [version, refresh] = useState(0);
  function navigate(p, changes = {}) {
    const next = new URLSearchParams({ start, end });
    if (dailyPreset && !changes.start && !changes.end) next.set("dailyPreset", "1");
    if (
      ["merchants", "growth"].includes(p) &&
      ["merchants", "growth"].includes(page)
    ) {
      for (const k of ["industry", "channel", "role", "plan"])
        if (params.get(k)) next.set(k, params.get(k));
    }
    if (p === "models" && page === "models") {
      for (const k of ["platform", "model", "kind"])
        if (params.get(k)) next.set(k, params.get(k));
    }
    for (const [k, v] of Object.entries(changes))
      v ? next.set(k, v) : next.delete(k);
    if (p === "growth" && next.get("channel") === "unattributed")
      next.delete("channel");
    location.hash = path(p, next);
    setDateForm(null);
  }
  function manage(target, issue, options = {}) {
    if (issue) return navigate("operations", { issue });
    const next = new URLSearchParams(params);
    if (dailyPreset) next.set("dailyPreset", "1");
    next.set("start", start);
    next.set("end", end);
    next.set("from", page);
    for (const [k, v] of Object.entries(options)) next.set(k, v);
    location.hash = path("manage/" + target, next);
  }
  const apiQuery = new URLSearchParams({ start, end });
  if (page === "overview" && dailyPreset) apiQuery.set("dailyPreset", "1");
  for (const k of [
    "industry",
    "channel",
    "role",
    "plan",
    "platform",
    "kind",
    "model",
    "issue",
  ])
    if (params.get(k)) apiQuery.set(k, params.get(k));
  const key = page + "?" + apiQuery;
  useEffect(() => {
    let live = true;
    setError("");
    api("/admin/analytics/" + key)
      .then((data) => {
        if (live) setResult({ key, data });
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [key, version]);
  const d = result?.key === key ? result.data : null;
  const update = (k, v) => navigate(page, { [k]: v });
  const period = (days) =>
    navigate(page, { start: ago(days - 1), end: ago(0), dailyPreset: "1" });
  useEffect(() => {
    if (page === "operations" && params.get("issue") && d?.details)
      document
        .querySelector(".an-issue-detail")
        ?.scrollIntoView({ block: "start" });
  }, [page, key, d]);
  const issueTarget = {
    models: "platforms",
    support: "merchants",
    payments: "growth",
    ownership: "growth",
    recovery: "growth",
  };
  const render = () => {
    switch (page) {
      case "overview":
        return (
          <OverviewReport
            d={d}
            go={navigate}
            manage={manage}
            start={start}
            end={end}
            selectDay={(v) => navigate("overview", { start: v, end: v })}
          />
        );
      case "merchants":
        return <MerchantReport d={d} inspect={(login) => manage("merchants", null, {login})}
          reload={() => refresh((v) => v + 1)} reconcile={() => manage("finance", null, {taskCosts:"1"})} />;
      case "growth":
        return <GrowthReport d={d} />;
      case "models":
        return (
          <ModelReport
            start={start}
            end={end}
            d={d}
            manage={manage}
            drill={(r) =>
              navigate("models", {
                model: r.model,
                platform: r.platform,
                kind: "",
              })
            }
          />
        );
      case "delivery":
        return <DeliveryReport d={d} />;
      case "finance":
        return <FinanceReport d={d} />;
      case "operations":
        return <OperationsReport d={d} manage={manage} />;
    }
  };
  const choices = d?.choices || [];
  const options = (k) =>
    [...new Set(choices.map((r) => r[k]))].map((v) => [v, name(v)]);
  return (
    <div className="an-workspace">
      <div className="an-heading">
        <div>
          <div className="an-eyebrow">
            <span />
            超级管理员
          </div>
          <h1>{pages[page][0]}</h1>
        </div>
        <label className="an-manage">
          <Settings2 size={15} />
          <select
            aria-label="管理工具"
            value=""
            onChange={(e) => manage(e.target.value)}
          >
            <option value="" disabled>
              管理工具
            </option>
            {managementTabs.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </div>
      <nav className="an-nav" aria-label="经营分析页面">
        {Object.entries(pages).map(([k, [l, I]]) => (
          <button
            key={k}
            aria-current={k === page ? "page" : undefined}
            onClick={() => navigate(k)}
          >
            <I size={16} />
            {l}
          </button>
        ))}
      </nav>
      <div className="an-toolbar">
        <div className="an-period">
          {[
            [1, "今天"],
            [7, "近 7 天"],
            [30, "近 30 天"],
          ].map(([n, l]) => (
            <button
              key={n}
              aria-pressed={(page !== "overview" || dailyPreset) && start === ago(n - 1) && end === ago(0)}
              onClick={() => period(n)}
            >
              {l}
            </button>
          ))}
        </div>
        <button
          className="an-range"
          aria-expanded={!!dateForm}
          onClick={() => setDateForm(dateForm ? null : { start, end })}
        >
          <CalendarDays size={15} />
          {start} 至 {end}
          <small>UTC</small>
        </button>
        <button
          className="an-refresh"
          aria-label="刷新数据"
          title="刷新数据"
          onClick={() => {
            setResult(null);
            refresh((v) => v + 1);
          }}
        >
          <RefreshCw size={15} />
        </button>
      </div>
      {dateForm && (
        <form
          className="an-filters"
          onSubmit={(e) => {
            e.preventDefault();
            navigate(page, dateForm);
          }}
        >
          <label>
            开始日期
            <input
              type="date"
              required
              max={dateForm.end}
              value={dateForm.start}
              onChange={(e) =>
                setDateForm({ ...dateForm, start: e.target.value })
              }
            />
          </label>
          <label>
            结束日期
            <input
              type="date"
              required
              min={dateForm.start}
              max={ago(0)}
              value={dateForm.end}
              onChange={(e) =>
                setDateForm({ ...dateForm, end: e.target.value })
              }
            />
          </label>
          <button className="an-link">应用日期</button>
        </form>
      )}
      {d && ["merchants", "growth"].includes(page) && (
        <div className="an-filters">
          <Filters
            label="行业"
            field="industry"
            value={params.get("industry")}
            options={d.industryOptions.map((v) => [v, v])}
            update={update}
          />
          <Filters
            label="经营身份"
            field="role"
            value={params.get("role")}
            options={[
              "store_owner",
              "staff_sales",
              "solo_advisor",
              "unknown",
            ].map((v) => [v, name(v)])}
            update={update}
          />
          <Filters
            label="当前套餐"
            field="plan"
            value={params.get("plan")}
            options={["subscribed", "standard", "guest"].map((v) => [
              v,
              name(v),
            ])}
            update={update}
          />
          <Filters
            label="归属"
            field="channel"
            value={params.get("channel")}
            options={[
              "merchant",
              "agent",
              "both",
              ...(page === "merchants" ? ["unattributed"] : []),
            ].map((v) => [v, name(v)])}
            update={update}
          />
        </div>
      )}
      {d && page === "models" && (
        <div className="an-filters">
          {[
            ["platform", "供应商"],
            ["kind", "能力"],
            ["model", "模型"],
          ].map(([k, l]) => (
            <Filters
              key={k}
              label={l}
              field={k}
              value={params.get(k)}
              options={options(k)}
              update={update}
            />
          ))}
          {(params.has("model") ||
            params.has("platform") ||
            params.has("kind")) && (
            <button
              className="an-text"
              onClick={() =>
                navigate(page, { model: "", platform: "", kind: "" })
              }
            >
              清除筛选
            </button>
          )}
        </div>
      )}
      {error ? (
        <div role="alert" className="an-empty">
          {error}{" "}
          <button className="an-text" onClick={() => refresh((v) => v + 1)}>
            重试
          </button>
        </div>
      ) : d ? (
        <>
          {render()}
          {page === "operations" && d.details && (
            <div className="an-issue-detail">
              <Table
                title={d.details.title}
                rows={d.details.rows}
                cols={[
                  ["关联记录", (r) => r.record],
                  ["商家 / 对象", (r) => r.subject],
                  ["状态", (r) => r.detail],
                  [
                    "发生时间",
                    (r) => r.stamp?.slice(0, 16).replace("T", " ") || "—",
                  ],
                ]}
              />
              {issueTarget[params.get("issue")] && (
                <button
                  className="an-link"
                  onClick={() => manage(issueTarget[params.get("issue")])}
                >
                  前往处理 <ArrowRight size={14} />
                </button>
              )}
            </div>
          )}
          <footer className="an-footer">
            <span>{page === "overview" ? "办事数据按北京时间，其余按 UTC" : "统计时区 UTC"}</span>
            <button onClick={() => manage(routes[page])}>
              打开{managementTabs.find(([k]) => k === routes[page])?.[1]}{" "}
              <ArrowRight size={14} />
            </button>
          </footer>
        </>
      ) : (
        <div className="an-empty" role="status">
          正在读取经营数据…
        </div>
      )}
    </div>
  );
}
