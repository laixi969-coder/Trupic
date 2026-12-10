import React, { useState } from "react";

const palette = ["#2874bd", "#178477", "#bc6727", "#8795a5"];
const count = (value) => value.toLocaleString("zh-CN");
const percent = (value) => value.toFixed(1) + "%";

function Empty({ children = "所选范围暂无记录" }) {
  return <p className="an-chart-empty">{children}</p>;
}

function Legend({ labels }) {
  return (
    <div className="an-chart-legend">
      {labels.map((label, i) => (
        <span key={label}>
          <i style={{ background: palette[i] }} />
          {label}
        </span>
      ))}
    </div>
  );
}

// Each group uses the same zero baseline and scale. Null is an unobserved value.
export function ComparisonBars({ rows, labels, format = count, ceiling }) {
  if (!rows.length) return <Empty />;
  const max =
    ceiling ??
    Math.max(0, ...rows.flatMap((row) => row.values).filter(Number.isFinite));
  return (
    <div className="an-chart">
      {labels.length > 1 && <Legend labels={labels} />}
      <div className="an-chart-scroll">
        {rows.map(({ label, values, detail }) => (
          <div className="an-bar-group" key={label}>
            <div className="an-group-label">
              <strong>{label}</strong>
              {detail && <small>{detail}</small>}
            </div>
            {values.map((value, i) => (
              <div
                className="an-bar-row"
                key={labels[i]}
                title={
                  labels[i] + " · " + (value == null ? "未记录" : format(value))
                }
              >
                <span className="an-bar-track">
                  <i
                    style={{
                      width:
                        (max && value != null ? Math.max(0, Math.min(100, (100 * value) / max)) : 0) + "%",
                      background: palette[i],
                    }}
                  />
                </span>
                <span>
                  <span className="an-sr">{labels[i]} </span>
                  {value == null ? "—" : format(value)}
                </span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function RetentionHeatmap({ rows }) {
  if (!rows.length) return <Empty />;
  return (
    <div className="an-chart an-heatmap">
      <table>
        <thead>
          <tr>
            <th scope="col">首次使用周</th>
            <th scope="col">次周</th>
            <th scope="col">第四周</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.week}>
              <th scope="row">
                {row.week}
                <small>{count(row.activated)} 家首次使用</small>
              </th>
              {[2, 4].map((week) => {
                const n = row["eligible" + week],
                  returning = row["retained" + week];
                const ratio = n ? returning / n : null;
                return (
                  <td key={week}>
                    <div
                      className="an-heat-cell"
                      style={
                        ratio === null
                          ? undefined
                          : {
                              backgroundColor: `hsl(208 62% ${96 - ratio * 58}%)`,
                              color: ratio > 0.81 ? "white" : "#091b2a",
                            }
                      }
                    >
                      {n ? (
                        <>
                          <strong>{percent(100 * ratio)}</strong>
                          <small>
                            {returning} / {n} 家
                          </small>
                        </>
                      ) : (
                        <small>观察期未满</small>
                      )}
                    </div>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DeliveryMix({ rows, labelFor }) {
  if (!rows.length) return <Empty />;
  const labels = ["已交付", "进行中", "失败", "其他状态"];
  return (
    <div className="an-chart">
      <Legend labels={labels} />
      {rows.map((r) => {
        const values = [
          r.complete,
          r.open,
          r.failed,
          r.submitted - r.complete - r.open - r.failed,
        ];
        return (
          <div className="an-bar-group" key={r.kind}>
            <div className="an-group-label">
              <strong>{labelFor(r.kind)}</strong>
              <small>{count(r.submitted)} 项</small>
            </div>
            <div className="an-stack">
              {values.map(
                (v, i) =>
                  v > 0 && (
                    <span
                      key={i}
                      style={{
                        width: (100 * v) / r.submitted + "%",
                        background: palette[i],
                      }}
                      title={labels[i] + " " + v + " 项"}
                    />
                  ),
              )}
            </div>
            <div className="an-stack-values">
              {values.map(
                (v, i) =>
                  (i < 3 || v > 0) && (
                    <span key={i}>
                      {labels[i]} {count(v)}
                    </span>
                  ),
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function useBillCurrency(bills) {
  const currencies = [...new Set(bills.map((b) => b.currency))].sort();
  const [choice, setChoice] = useState("CNY");
  const currency = currencies.includes(choice) ? choice : currencies[0];
  return { currencies, currency, setChoice };
}

export function CurrencySelect({ currencies, currency, setChoice }) {
  return (
    <label>
      账单币种{" "}
      <select value={currency} onChange={(e) => setChoice(e.target.value)}>
        {currencies.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
    </label>
  );
}

export function ProviderSpend({ bills }) {
  const selection = useBillCurrency(bills);
  const { currency } = selection;
  if (!currency) return <Empty>所选范围暂无供应商账单</Empty>;
  const totals = new Map();
  for (const b of bills)
    if (b.currency === currency)
      totals.set(b.platform, (totals.get(b.platform) || 0) + b.amount);
  const total = [...totals.values()].reduce((a, b) => a + b, 0);
  const rows = [...totals.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([platform, amount]) => ({
      label: platform,
      values: [amount / 1e6],
      detail: total ? "占 " + percent((100 * amount) / total) : undefined,
    }));
  return (
    <>
      <div className="an-chart-controls">
        <CurrencySelect {...selection} />
      </div>
      <ComparisonBars
        rows={rows}
        labels={["账单金额"]}
        format={(v) =>
          v.toLocaleString("zh-CN", { maximumFractionDigits: 6 }) +
          " " +
          currency
        }
      />
    </>
  );
}

const modelMetrics = {
  calls: "调用次数",
  inputTokens: "输入 Token",
  outputTokens: "输出 Token",
  images: "成功图像数",
  videoSeconds: "视频提交秒数",
  amount: "账单费用",
};

function modelTotals(rows, metric) {
  const totals = new Map();
  for (const row of rows) {
    if (row[metric] == null) continue;
    const key = JSON.stringify([row.platform, row.model]);
    if (!totals.has(key)) {
      totals.set(key, {
        key,
        model: row.model,
        platform: row.platform,
        value: 0,
      });
    }
    totals.get(key).value += row[metric];
  }
  return totals;
}

export function ModelRanking({ usage, bills }) {
  const [metric, setMetric] = useState(bills.length ? "amount" : "calls");
  const selection = useBillCurrency(bills);
  const isCost = metric === "amount";
  const source = isCost
    ? bills.filter((b) => b.currency === selection.currency)
    : usage;
  const ranked = [...modelTotals(source, metric).values()].sort(
    (a, b) => b.value - a.value ||
      a.model.localeCompare(b.model) || a.platform.localeCompare(b.platform),
  );
  const total = ranked.reduce((n, r) => n + r.value, 0);
  const calls = modelTotals(usage, "calls");
  const totalCalls = usage.reduce((n, r) => n + r.calls, 0);
  const rows = ranked.map(({ key, model, platform, value }) => {
    const label = model + " · " + platform;
    const share = total > 0 ? (100 * value) / total : null;
    if (isCost) {
      const callShare = totalCalls
        ? (100 * (calls.get(key)?.value ?? 0)) / totalCalls
        : null;
      return {
        label,
        detail: (value / 1e6).toLocaleString("zh-CN", {
          maximumFractionDigits: 6,
        }) + " " + selection.currency,
        values: [share, callShare],
      };
    }
    return {
      label,
      values: [value],
      detail: share == null ? undefined : "占 " + percent(share),
    };
  });
  const leader = ranked[0];
  let summary;
  if (leader && leader.value > 0) {
    const tied = ranked.filter((r) => r.value === leader.value).length;
    const names = rows.slice(0, Math.min(tied, 2)).map((r) => r.label).join("、");
    const amount = isCost ? rows[0].detail : count(leader.value);
    const share = total > 0 ? percent((100 * leader.value) / total) : null;
    summary = (
      <>
        <strong>{names}{tied > 2 && " 等 " + tied + " 个模型"}</strong>
        {"的" + modelMetrics[metric] + (tied > 1 ? "并列最高，各为 " : "最高，为 ")}
        {amount}{share && "（" + (tied > 1 ? "各占 " : "占 ") + share + "）"}。
        {isCost && tied === 1 && totalCalls > 0 &&
          "该模型占同期本地调用的 " + percent(rows[0].values[1]) + "。"}
      </>
    );
  } else if (leader) {
    summary = "本期" + modelMetrics[metric] + "合计为 " + (isCost ? (total / 1e6).toLocaleString("zh-CN", { maximumFractionDigits: 6 }) : count(total)) +
      (isCost ? " " + selection.currency : "") + "。";
  }
  return (
    <>
      <div className="an-chart-controls">
        <label>
          排名指标{" "}
          <select value={metric} onChange={(e) => setMetric(e.target.value)}>
            {Object.entries(modelMetrics).map(([k, label]) => (
              <option key={k} value={k}>{label}</option>
            ))}
          </select>
        </label>
        {isCost && selection.currency && <CurrencySelect {...selection} />}
      </div>
      {summary && <p className="an-ranking-summary" aria-live="polite">{summary}</p>}
      {rows.length ? (
        <ComparisonBars
          rows={rows}
          labels={isCost ? ["同币种费用占比", "本地调用占比"] : [modelMetrics[metric]]}
          format={isCost ? percent : count}
          ceiling={isCost ? 100 : undefined}
        />
      ) : (
        <Empty>
          {isCost ? "所选范围暂无模型账单" : "所选范围暂无" + modelMetrics[metric] + "记录"}
        </Empty>
      )}
    </>
  );
}

const dayMs = 86400000;
export function ModelTimeline({ rows, dailyBills = [], start, end }) {
  const [metric, setMetric] = useState(dailyBills.length ? "amount" : "calls"),
    [selected, setSelected] = useState(null);
  const selection = useBillCurrency(dailyBills);
  const isBill = metric === "amount";
  const amounts = new Map(
    dailyBills
      .filter((r) => r.currency === selection.currency)
      .map((r) => [r.day, r.amount]),
  );
  const byDay = new Map(rows.map((r) => [r.day, r]));
  const points = [];
  for (let t = Date.parse(start); t <= Date.parse(end); t += dayMs) {
    const date = new Date(t).toISOString().slice(0, 10);
    const row = byDay.get(date);
    points.push({
      date,
      value: isBill ? (amounts.get(date) ?? null) : (row?.[metric] ?? 0),
    });
  }
  const format = (v) =>
    isBill
      ? (v / 1e6).toLocaleString("zh-CN", { maximumFractionDigits: 6 }) +
        " " +
        selection.currency
      : count(v) + " 次";
  const max = Math.max(0, ...points.map((p) => p.value ?? 0));
  const min = Math.min(0, ...points.map((p) => p.value ?? 0));
  const display =
    points.length && rows.length && points.some((p) => p.value !== null);
  const lastObserved = points.findLastIndex((p) => p.value != null);
  const index =
    selected == null
      ? Math.max(0, lastObserved)
      : Math.min(selected, points.length - 1);
  const at = points[index];
  const x = (i) => (points.length === 1 ? 50 : (100 * i) / (points.length - 1));
  const y = (v) => (max > min ? 96 - (92 * (v - min)) / (max - min) : 96);
  const path = points
    .map((p, i) =>
      p.value === null
        ? ""
        : (i === 0 || points[i - 1].value === null ? "M" : "L") +
          x(i) +
          "," +
          y(p.value),
    )
    .join(" ");
  return (
    <div className="an-chart">
      <div className="an-series" aria-label="趋势指标">
        {[
          ["calls", "请求数"],
          ["failed", "失败数"],
          ["amount", "账单费用"],
        ].map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={metric === k}
            onClick={() => {
              setMetric(k);
              setSelected(null);
            }}
          >
            {label}
          </button>
        ))}
        {isBill && selection.currency && <CurrencySelect {...selection} />}
      </div>
      {!display ? (
        <Empty>{isBill ? "所选范围暂无账单" : "所选范围暂无记录"}</Empty>
      ) : (
        <>
          <div className="an-line-readout">
            <small>{at.date}</small>
            <strong>{at.value === null ? "待对账" : format(at.value)}</strong>
          </div>
          <div className="an-timeline">
            <div className="an-line-scale">
              <span>{format(max)}</span>
              {max > min && <span>{format(min)}</span>}
            </div>
            <div
              className="an-line-area"
              onPointerMove={(e) => {
                if (e.pointerType !== "mouse") return;
                const bounds = e.currentTarget.getBoundingClientRect();
                setSelected(
                  Math.min(
                    points.length - 1,
                    Math.max(
                      0,
                      Math.round(
                        ((e.clientX - bounds.left) / bounds.width) *
                          (points.length - 1),
                      ),
                    ),
                  ),
                );
              }}
            >
              <svg
                viewBox="0 0 100 100"
                preserveAspectRatio="none"
                aria-hidden="true"
              >
                <path
                  d={path}
                  fill="none"
                  stroke={palette[0]}
                  strokeWidth="2"
                  vectorEffect="non-scaling-stroke"
                />
              </svg>
              {points.map(
                (p, i) =>
                  p.value !== null &&
                  (i === index ||
                    ((i === 0 || points[i - 1].value === null) &&
                      (i === points.length - 1 ||
                        points[i + 1].value === null))) && (
                    <i
                      className="an-line-point"
                      key={p.date}
                      style={{ left: x(i) + "%", top: y(p.value) + "%" }}
                    />
                  ),
              )}
            </div>
          </div>
          <div className="an-timeline-dates">
            <span>{start}</span>
            {start !== end && <span>{end}</span>}
          </div>
          {points.length > 1 && (
            <label className="an-day-slider">
              查看日期
              <input
                type="range"
                min={0}
                max={points.length - 1}
                value={index}
                aria-valuetext={
                  at.date +
                  "，" +
                  (at.value === null ? "待对账" : format(at.value))
                }
                onChange={(e) => setSelected(Number(e.target.value))}
              />
            </label>
          )}
        </>
      )}
    </div>
  );
}
