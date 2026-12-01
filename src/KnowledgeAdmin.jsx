import React, { useEffect, useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { api, Blank, Modal } from "./ui.jsx";

const kindLabels = {
  science: "行业科普",
  pain_point: "消费者痛点",
  sales_script: "对客话术",
  fictional_case: "虚构情景案例",
  playbook: "营销玩法",
};

const statusLabels = {
  approved: "已审核启用",
  draft: "待审核",
  disabled: "已停用",
};

export default function KnowledgeAdmin({ tip }) {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({
    industry: "茶叶 / 普洱",
    businessRole: "all",
    kind: "science",
    riskLevel: "L1",
    title: "",
    body: "",
    sourceUrl: "",
  });

  const load = async () => {
    setBusy(true);
    setErr("");
    try {
      const res = await api(
        "/admin/knowledge" + (filter ? "?industry=" + encodeURIComponent(filter) : ""),
      );
      setItems(res.items || []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const toggleStatus = async (item) => {
    const next = item.reviewStatus === "approved" ? "disabled" : "approved";
    setBusy(true);
    try {
      await api("/admin/knowledge/" + item.id, "PATCH", { reviewStatus: next });
      await load();
      tip?.(next === "approved" ? "已启用该知识资产" : "已停用该知识资产");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const createItem = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const payload =
        form.kind === "sales_script"
          ? { sayDirectly: form.body, whyExplain: "运营审核话术", followUp: "", caution: "" }
          : form.kind === "playbook"
            ? { highlight: form.body, steps: [form.body], costEstimate: "按门店实际核定", safetyAndCompliance: "活动前确认规则与安全" }
            : {
                painPoint: form.body,
                keyPoints: [form.body],
                socialPost: form.body,
                isFictionalCase: form.kind === "fictional_case",
              };
      await api("/admin/knowledge", "POST", {
        industry: form.industry,
        businessRole: form.businessRole,
        kind: form.kind,
        riskLevel: form.riskLevel,
        title: form.title,
        sourceUrl: form.sourceUrl,
        payload,
      });
      setCreating(false);
      setForm({ ...form, title: "", body: "", sourceUrl: "" });
      await load();
      tip?.("已入库知识与玩法资产");
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <div className="between" style={{ marginBottom: 12, flexWrap: "wrap", gap: 8 }}>
        <div className="inline" style={{ gap: 8 }}>
          <input
            placeholder="按行业筛选，如 普洱、保险、火锅…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <button type="button" className="secondary" disabled={busy} onClick={load}>
            <RefreshCw size={14} /> 筛选
          </button>
        </div>
        <button type="button" className="primary" onClick={() => setCreating(true)}>
          <Plus size={14} /> 新增知识 / 话术 / 玩法
        </button>
      </div>
      {err && <p className="error">{err}</p>}
      {!items.length && !busy && <Blank title="暂无知识资产" note="点击右上角新增或清除筛选条件。" />}
      <div className="stack" style={{ gap: 10 }}>
        {items.map((item) => (
          <div
            key={item.id}
            className="card"
            style={{
              padding: 14,
              border: "1px solid #d7e2d5",
              borderRadius: 12,
              background: "#fff",
              display: "flex",
              justifyContent: "space-between",
              gap: 12,
              alignItems: "flex-start",
              flexWrap: "wrap",
            }}
          >
            <div style={{ flex: 1, minWidth: 220 }}>
              <div className="inline" style={{ gap: 6, marginBottom: 4, flexWrap: "wrap" }}>
                <span className="pill">{item.industry}</span>
                <span className="pill">{kindLabels[item.kind] || item.kind}</span>
                <span className="pill">{item.riskLevel}</span>
                <span className="pill">{statusLabels[item.reviewStatus] || item.reviewStatus}</span>
              </div>
              <strong style={{ display: "block", fontSize: 15, marginBottom: 4 }}>
                {item.title}
              </strong>
              <small style={{ color: "#5c7260" }}>
                版本 v{item.version} · 来源：{item.sourceUrl || item.evidenceType}
              </small>
            </div>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => toggleStatus(item)}
            >
              {item.reviewStatus === "approved" ? "停用" : "启用"}
            </button>
          </div>
        ))}
      </div>

      {creating && (
        <Modal title="新增行业知识 / 话术 / 玩法" onClose={() => setCreating(false)}>
          <form className="agent-fields" onSubmit={createItem}>
            <label>
              适用行业
              <input
                required
                value={form.industry}
                onChange={(e) => setForm({ ...form, industry: e.target.value })}
              />
            </label>
            <label>
              类型
              <select
                value={form.kind}
                onChange={(e) => setForm({ ...form, kind: e.target.value })}
              >
                {Object.entries(kindLabels).map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <label>
              风险等级
              <select
                value={form.riskLevel}
                onChange={(e) => setForm({ ...form, riskLevel: e.target.value })}
              >
                <option value="L1">L1 通用低风险</option>
                <option value="L2">L2 服务边界护栏（养生/美业）</option>
                <option value="L3">L3 强合规护栏（保险/医疗）</option>
              </select>
            </label>
            <label>
              标题
              <input
                required
                maxLength={120}
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
              />
            </label>
            <label>
              核心内容 / 话术 / 玩法说明
              <textarea
                required
                rows={4}
                value={form.body}
                onChange={(e) => setForm({ ...form, body: e.target.value })}
              />
            </label>
            <label>
              证据来源（选填）
              <input
                value={form.sourceUrl}
                onChange={(e) => setForm({ ...form, sourceUrl: e.target.value })}
              />
            </label>
            <button className="primary" disabled={busy}>
              保存并审核启用
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
