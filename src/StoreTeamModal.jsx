import React, { useEffect, useState } from "react";
import { api, copyText, Modal } from "./ui.jsx";

export default function StoreTeamModal({ onChanged, onClose, tip }) {
  const [state, setState] = useState(null);
  const [inviteLabel, setInviteLabel] = useState("");
  const [joinCode, setJoinCode] = useState("");
  const [joinLabel, setJoinLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    const res = await api("/store-team");
    setState(res);
  }

  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, []);

  async function run(fn, msg) {
    setBusy(true);
    setError("");
    try {
      const next = await fn();
      if (next && next.mode) setState(next);
      else await load();
      await onChanged?.();
      if (msg) tip?.(msg);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const activeInvites = (state?.invites || []).filter((i) => !i.revoked && !i.expired);

  return (
    <Modal title="门店团队与店员共享" onClose={onClose}>
      <div className="store-team-modal">
        {error && <p role="alert" className="error">{error}</p>}
        {!state ? (
          <p className="note">正在读取门店团队信息…</p>
        ) : state.mode === "member" ? (
          <div className="store-team-member-box">
            <h3>已加入门店：{state.membership?.storeName}</h3>
            <p className="note">
              当前身份：{state.membership?.roleLabel || "店长/销售"}。你可以直接使用老板确认过的商品卖点、活动口径与成品海报；修改店铺资料、品牌、记忆和账务需由老板操作。
            </p>
            <p className="note">
              积分消费权限：{state.membership?.allowSpend ? "老板已开启" : "未开启（免费答客、复制与查看作品不受影响）"}
            </p>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => run(() => api("/store-team/leave", "POST", {}), "已退出共享门店，回到自己的工作室")}
            >
              退出这家门店
            </button>
          </div>
        ) : (
          <>
            <section className="store-team-section">
              <h3>我是老板 · 邀请店员共用本店内容</h3>
              <p className="note">
                店员加入后共享你确认过的卖点、记忆与成品，默认不能改店铺底价、看账务或消耗积分。
              </p>
              <div className="store-team-row">
                <input
                  maxLength={40}
                  value={inviteLabel}
                  onChange={(e) => setInviteLabel(e.target.value)}
                  placeholder="备注（选填，如：前厅店员）"
                  disabled={busy}
                />
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      const res = await api("/store-team/invites", "POST", { label: inviteLabel.trim() });
                      setInviteLabel("");
                      if (res.code) copyText(res.code).catch(() => {});
                      return res;
                    }, "邀请码已生成并复制，有效期 7 天")
                  }
                >
                  生成邀请码
                </button>
              </div>
              {activeInvites.length > 0 && (
                <div className="store-team-list">
                  {activeInvites.map((inv) => (
                    <div key={inv.code} className="store-team-item">
                      <div>
                        <strong>{inv.code}</strong>
                        <small>
                          {inv.label ? inv.label + " · " : ""}已用 {inv.uses}/{inv.maxUses} · 有效至 {String(inv.expiresAt).slice(0, 10)}
                        </small>
                      </div>
                      <div className="store-team-actions">
                        <button
                          type="button"
                          className="textbtn"
                          onClick={() => copyText(inv.code).then(() => tip?.("已复制邀请码"))}
                        >
                          复制
                        </button>
                        <button
                          type="button"
                          className="textbtn"
                          disabled={busy}
                          onClick={() => run(() => api(`/store-team/invites/${inv.code}/revoke`, "POST", {}), "已停用邀请码")}
                        >
                          停用
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {(state.members || []).length > 0 && (
                <div className="store-team-list">
                  <h4>已加入的店员（{state.members.length}）</h4>
                  {state.members.map((m) => (
                    <div key={m.id} className="store-team-item">
                      <div>
                        <strong>{m.label}</strong>
                        <small>
                          {m.roleLabel} · {m.allowSpend ? "可消耗积分" : "仅使用免费功能与已确认成品"}
                        </small>
                      </div>
                      <div className="store-team-actions">
                        <button
                          type="button"
                          className="textbtn"
                          disabled={busy}
                          onClick={() =>
                            run(
                              () =>
                                api(`/store-team/members/${m.id}/permissions`, "POST", {
                                  allowSpend: !m.allowSpend,
                                }),
                              m.allowSpend ? "已关闭该店员积分消费权限" : "已开启该店员积分消费权限",
                            )
                          }
                        >
                          {m.allowSpend ? "关闭扣分权限" : "允许扣分"}
                        </button>
                        <button
                          type="button"
                          className="textbtn"
                          disabled={busy}
                          onClick={() =>
                            run(() => api(`/store-team/members/${m.id}/remove`, "POST", {}), "已移出门店")
                          }
                        >
                          移出
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="store-team-section">
              <h3>我是店员 · 输入老板邀请码加入门店</h3>
              <div className="store-team-row">
                <input
                  maxLength={16}
                  value={joinCode}
                  onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
                  placeholder="输入 8 位邀请码"
                  disabled={busy}
                />
                <input
                  maxLength={24}
                  value={joinLabel}
                  onChange={(e) => setJoinLabel(e.target.value)}
                  placeholder="你的称呼（选填）"
                  disabled={busy}
                />
                <button
                  type="button"
                  className="secondary"
                  disabled={busy || !joinCode.trim()}
                  onClick={() =>
                    run(
                      () =>
                        api("/store-team/join", "POST", {
                          code: joinCode.trim(),
                          label: joinLabel.trim(),
                        }),
                      "已加入门店，现在可共用本店内容",
                    )
                  }
                >
                  加入门店
                </button>
              </div>
            </section>
          </>
        )}
      </div>
    </Modal>
  );
}
