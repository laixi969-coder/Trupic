import React, { useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Calendar,
  Camera,
  Check,
  ChevronDown,
  Copy,
  Download,
  Eye,
  FileText,
  MessageCircle,
  RefreshCw,
  Ruler,
  ShieldAlert,
  Sparkles,
  Volume2,
} from "lucide-react";

function safeCopy(text, tip) {
  if (!text) return;
  const fallback = () => {
    const el = document.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.opacity = "0";
    document.body.appendChild(el);
    el.select();
    try {
      document.execCommand("copy");
      tip?.("已复制");
    } catch {
      tip?.("请长按文字复制");
    }
    document.body.removeChild(el);
  };
  if (navigator.clipboard?.writeText) {
    navigator.clipboard
      .writeText(text)
      .then(() => tip?.("已复制"))
      .catch(fallback);
  } else {
    fallback();
  }
}

function cleanSpokenWeb(raw) {
  return String(raw || "")
    .replace(/```[\s\S]*?```/g, "。")
    .replace(/\[([^\]]+)\]\((?:https?:\/\/|\/)[^)]+\)/g, "$1")
    .replace(/https?:\/\/[^\s)\]>]+/g, "")
    .replace(/^\s*#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•▪●◆◇]+\s+/gm, "")
    .replace(/^\s*(\d+)[.)]\s+/gm, "$1、")
    .replace(/[`*_~]+/g, "")
    .replace(/\|/g, "，")
    .replace(/→|->/g, "到")
    .replace(/\s+/g, " ")
    .trim();
}

function speakText(text) {
  if (!text || typeof window === "undefined" || !window.speechSynthesis) return;
  try {
    window.speechSynthesis.cancel();
    const cleaned = cleanSpokenWeb(text);
    if (!cleaned) return;
    const parts = cleaned
      .split(/(?<=[。！？!?；;])/)
      .map((s) => s.trim())
      .filter(Boolean);
    for (const part of parts.length ? parts : [cleaned]) {
      const u = new SpeechSynthesisUtterance(part);
      u.lang = "zh-CN";
      u.rate = 1.02;
      window.speechSynthesis.speak(u);
    }
  } catch {}
}

const ROLE_FRIENDLY = {
  store_owner: {
    title: "我是老板",
    desc: "开店经营，想拉新、发圈、搞活动",
  },
  staff_sales: {
    title: "我在店里卖货",
    desc: "接待顾客，需要顺口的对客话术",
  },
  solo_advisor: {
    title: "我独立接单 / 创作",
    desc: "自己接项目、做内容，或提供专业咨询",
  },
};

const TWEAK_CHIPS = [
  { kind: "softer", label: "说软一点", prompt: "把上面这段改得更温和、客气一点，不要像推销" },
  { kind: "shorter", label: "说短一点", prompt: "把上面这段改得更简短，两三句话说完，方便直接发微信" },
  { kind: "casual", label: "更像我平时说话", prompt: "把上面这段改得更口语、更像熟人聊天，去掉书面语" },
  { kind: "angle", label: "换一个角度", prompt: "换一个完全不同的角度重新给一版" },
];

export function QuickOnboardingCard({
  industryPresets = [],
  businessRoles = [],
  initialIndustry = "",
  initialRole = "store_owner",
  busy,
  onSubmit,
  onSkip,
  onRecognizePhoto,
}) {
  const [step, setStep] = useState(1);
  const [industry, setIndustry] = useState(initialIndustry || "");
  const initialPreset = industryPresets.find((p) => p.label === initialIndustry);
  const [category, setCategory] = useState(initialPreset?.category || "");
  const [search, setSearch] = useState(initialPreset ? "" : initialIndustry);
  const [role, setRole] = useState(initialRole || "store_owner");
  const [detectedProduct, setDetectedProduct] = useState("");
  const [recognizing, setRecognizing] = useState(false);
  const [photoHint, setPhotoHint] = useState("");
  const photoInputRef = useRef(null);

  const categories = [...new Set(industryPresets.map((p) => p.category).filter(Boolean))];
  const query = search.trim().toLowerCase();
  const presets = industryPresets.filter((p) =>
    query ? [p.label, p.category, ...(p.aliases || [])].some((v) => v?.toLowerCase().includes(query)) :
      category ? p.category === category : p.featured || !p.category,
  );
  const exactMatch = query && presets.find((p) => p.label.toLowerCase() === query);
  const pickIndustry = (label, defaultRole) => {
    if (!label || busy) return;
    if (industry !== label) {
      setDetectedProduct("");
      setPhotoHint("");
      setRole(defaultRole || initialRole || "store_owner");
    }
    setIndustry(label);
    setStep(2);
  };
  const roles = businessRoles.length
    ? businessRoles
    : [
        { id: "store_owner", label: "门店老板" },
        { id: "staff_sales", label: "店长 / 销售" },
        { id: "solo_advisor", label: "个人顾问" },
      ];

  const finishWith = (pickedRole) => {
    if (!industry || busy) return;
    setRole(pickedRole);
    onSubmit({
      industry,
      businessRole: pickedRole,
      product: detectedProduct,
    });
  };

  const handlePhotoFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f || !onRecognizePhoto) return;
    setRecognizing(true);
    setPhotoHint("");
    try {
      const res = await onRecognizePhoto(f);
      if (res?.recognized && res.industry) {
        setIndustry(res.industry);
        const preset = industryPresets.find((p) => p.label === res.industry);
        setCategory(preset?.category || "");
        setSearch(preset ? "" : res.industry);
        setDetectedProduct(res.product || "");
        if (res.businessRole) setRole(res.businessRole);
        setPhotoHint(res.summary || `看图猜你在做「${res.industry}」`);
        setStep(2);
      } else {
        setPhotoHint(res?.summary || "没看清具体行业，直接在上面点选就可以");
      }
    } catch {
      setPhotoHint("照片识别暂时不可用，直接点选行业就可以");
    } finally {
      setRecognizing(false);
    }
  };

  return (
    <section className="da-onboard" aria-label="选择行业与身份">
      <div className="da-onboard-head">
        <strong>
          {step === 1
            ? "第 1/2 步 · 你是做什么生意的？"
            : `第 2/2 步 · 你在「${industry}」里负责？`}
        </strong>
        <div className="da-onboard-head-right">
          {step === 2 && (
            <button
              type="button"
              className="da-link-muted"
              disabled={busy}
              onClick={() => setStep(1)}
            >
              <ArrowLeft size={13} /> 重选行业
            </button>
          )}
          {onSkip && (
            <button
              type="button"
              className="da-link-muted"
              disabled={busy}
              onClick={onSkip}
            >
              先随便看看
            </button>
          )}
        </div>
      </div>

      {step === 1 ? (
        <>
          <div className="da-industry-filters">
            <input
              type="search" className="da-text-input" maxLength={80} disabled={busy}
              aria-label="搜索或填写行业" placeholder="搜行业，如奶茶、汽修"
              value={search} onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && query && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault();
                  const match = exactMatch || (presets.length === 1 ? presets[0] : null);
                  pickIndustry(match?.label || search.trim(), match?.defaultRole);
                }
              }}
            />
            <select aria-label="按类别浏览行业" className="da-category-select" disabled={busy}
              value={category} onChange={(e) => { setCategory(e.target.value); setSearch(""); }}>
              <option value="">更多行业</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          {query && <p className="da-industry-count" role="status">
            {presets.length ? `找到 ${presets.length} 个行业` : "还没有匹配的行业，可以直接使用你填的名称。"}
          </p>}
          <div className="da-industry-grid">
            {presets.map((p) => {
              const active = industry === p.label;
              return (
                <button
                  key={p.id}
                  type="button"
                  className={"da-industry-tile" + (active ? " active" : "")}
                  disabled={busy}
                  onClick={() => pickIndustry(p.label, p.defaultRole)}
                >
                  <b>{p.label}</b>
                  {active && <Check size={15} aria-hidden="true" />}
                </button>
              );
            })}
          </div>

          {query && !exactMatch && (
            <button type="button" className="da-use-industry" disabled={busy}
              onClick={() => pickIndustry(search.trim())}>使用“{search.trim()}”作为我的行业</button>
          )}

          {onRecognizePhoto && (
            <div className="da-photo-rec-row">
              <input
                ref={photoInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                hidden
                onChange={handlePhotoFile}
              />
              <button
                type="button"
                className="da-photo-rec-btn"
                disabled={busy || recognizing}
                onClick={() => photoInputRef.current?.click()}
              >
                <Camera size={15} />
                {recognizing ? "正在看图识别行业…" : "懒得选？拍张店里商品图，我来认"}
              </button>
              {photoHint && <span className="da-photo-rec-hint">{photoHint}</span>}
            </div>
          )}
        </>
      ) : (
        <>
          {photoHint && <p className="da-photo-rec-hint">{photoHint}</p>}
          <div className="da-role-cards">
            {roles.map((r) => {
              const friendly = ROLE_FRIENDLY[r.id] || {
                title: r.label,
                desc: r.desc || "",
              };
              return (
                <button
                  key={r.id}
                  type="button"
                  className={"da-role-card" + (role === r.id ? " active" : "")}
                  disabled={busy}
                  onClick={() => finishWith(r.id)}
                >
                  <b>{friendly.title}</b>
                  <span>{friendly.desc}</span>
                </button>
              );
            })}
            {busy && (
              <p className="da-onboard-loading">正在帮你备好今天的 3 条内容…</p>
            )}
          </div>
        </>
      )}
    </section>
  );
}

export function ConsultCard({
  card,
  busy,
  onConvert,
  onConfirmCampaign,
  onTweak,
  onSignal,
  tip,
}) {
  if (!card) return null;
  const mode = card.mode || "knowledge";
  const isFictional = !!card.isFictionalCase;
  const risk = card.riskLevel || "L1";
  const [discountCap, setDiscountCap] = useState("");
  const [timeWindow, setTimeWindow] = useState("");
  const [participationLimit, setParticipationLimit] = useState("每桌限 1 次");
  const [safetyConfirmed, setSafetyConfirmed] = useState(!card.requiresSafetyCheck);
  const [selectedMats, setSelectedMats] = useState([]);
  const [campaignOpen, setCampaignOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [pairingOpen, setPairingOpen] = useState(false);

  const toggleMat = (id) =>
    setSelectedMats((old) =>
      old.includes(id) ? old.filter((x) => x !== id) : [...old, id],
    );

  const badgeText =
    mode === "screenshot_reply"
      ? "看截图回复"
      : mode === "sales_coach"
        ? "对客话术"
        : mode === "playbook"
          ? "门店玩法"
          : isFictional
            ? "虚构情景示例"
            : "教顾客懂行";

  const copyAndLog = (text, kind) => {
    safeCopy(text, tip);
    onSignal?.("copy", kind || mode);
  };

  return (
    <article className={"da-card da-mode-" + mode}>
      <header className="da-card-head">
        <div className="da-badges">
          <span className={"da-badge" + (isFictional ? " warn" : "")}>
            {badgeText}
          </span>
          {risk !== "L1" && (
            <span className="da-badge subtle">
              <ShieldAlert size={11} />
              {risk === "L3" ? "合规提示" : "服务边界"}
            </span>
          )}
          {card.learnedHabitHint && (
            <span className="da-badge habit">
              <Sparkles size={11} /> {card.learnedHabitHint}
            </span>
          )}
        </div>
        <span className="da-free-tag">免费</span>
      </header>

      <h3 className="da-card-title">{card.headline || card.title}</h3>

      {mode === "screenshot_reply" && (
        <div className="da-sales-body">
          {card.customerConcern && (
            <div className="da-detail-block">
              <b>顾客在顾虑什么</b>
              <p>{card.customerConcern}</p>
            </div>
          )}
          <div className="da-reply-stack">
            {(card.replies || []).map((rep, idx) => (
              <div key={rep.style || idx} className="da-say-box">
                <div className="da-box-label">
                  <MessageCircle size={13} />
                  {rep.label || `回复版本 ${idx + 1}`}
                </div>
                <p className="da-say-text">{rep.text}</p>
                <div className="da-inline-tools">
                  <button
                    type="button"
                    className="da-primary-btn da-compact-btn"
                    onClick={() => copyAndLog(rep.text, "sales_coach")}
                  >
                    <Copy size={14} /> 复制这句发微信
                  </button>
                  {typeof window !== "undefined" && window.speechSynthesis && (
                    <button
                      type="button"
                      className="da-ghost-btn da-compact-btn"
                      onClick={() => speakText(rep.text)}
                    >
                      <Volume2 size={14} /> 听一遍
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
          {card.followUp && (
            <div className="da-detail-block">
              <b>顺势接着问一句</b>
              <p>{card.followUp}</p>
            </div>
          )}
          {card.caution && (
            <div className="da-caution-box">
              <AlertTriangle size={13} />
              <span>{card.caution}</span>
            </div>
          )}
        </div>
      )}

      {mode === "sales_coach" && (
        <div className="da-sales-body">
          <div className="da-say-box">
            <div className="da-box-label">
              <MessageCircle size={13} />
              可以这样说
            </div>
            <p className="da-say-text">{card.sayDirectly}</p>
            <div className="da-inline-tools">
              <button
                type="button"
                className="da-primary-btn da-compact-btn"
                onClick={() => copyAndLog(card.sayDirectly, "sales_coach")}
              >
                <Copy size={14} /> 复制这句话
              </button>
              {typeof window !== "undefined" && window.speechSynthesis && (
                <button
                  type="button"
                  className="da-ghost-btn da-compact-btn"
                  onClick={() => speakText(card.sayDirectly)}
                >
                  <Volume2 size={14} /> 读给我听
                </button>
              )}
            </div>
          </div>

          {(card.followUp || card.whyExplain) && (
            <div className="da-fold-wrap">
              <button
                type="button"
                className="da-fold-toggle"
                aria-expanded={detailsOpen}
                onClick={() => setDetailsOpen((v) => !v)}
              >
                <span>{detailsOpen ? "收起思路和追问" : "看看为什么这么说 · 接着怎么问"}</span>
                <ChevronDown
                  size={15}
                  style={{
                    transform: detailsOpen ? "rotate(180deg)" : "none",
                    transition: "transform .15s ease",
                  }}
                />
              </button>
              {detailsOpen && (
                <div className="da-fold-body">
                  {card.followUp && (
                    <div className="da-detail-block">
                      <b>接着问顾客</b>
                      <p>{card.followUp}</p>
                    </div>
                  )}
                  {card.whyExplain && (
                    <div className="da-detail-block">
                      <b>为什么这样说</b>
                      <p>{card.whyExplain}</p>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {card.caution && (
            <div className="da-caution-box">
              <AlertTriangle size={13} />
              <span>{card.caution}</span>
            </div>
          )}
        </div>
      )}

      {mode === "knowledge" && (
        <div className="da-knowledge-body">
          {card.socialPost && (
            <div className="da-say-box">
              <div className="da-box-label">可直接发朋友圈</div>
              <p className="da-say-text">{card.socialPost}</p>
              <div className="da-inline-tools">
                <button
                  type="button"
                  className="da-primary-btn da-compact-btn"
                  onClick={() => copyAndLog(card.socialPost, "knowledge")}
                >
                  <Copy size={14} /> 复制配文
                </button>
              </div>
            </div>
          )}

          {Array.isArray(card.keyPoints) && card.keyPoints.length > 0 && (
            <ul className="da-points">
              {card.keyPoints.map((pt, i) => (
                <li key={i}>{pt}</li>
              ))}
            </ul>
          )}

          {card.sourceCaption && <p className="da-detail-block">
            {card.sourceLink ? <a href={card.sourceLink} target="_blank" rel="noreferrer">{card.sourceCaption} ↗</a> : card.sourceCaption}
          </p>}

          {Array.isArray(card.photoPairing) && card.photoPairing.length > 0 && (
            <div className="da-fold-wrap">
              <button
                type="button"
                className="da-fold-toggle"
                aria-expanded={pairingOpen}
                onClick={() => setPairingOpen((v) => !v)}
              >
                <span>{pairingOpen ? "收起配图建议" : "📷 朋友圈凑图搭子：手机随手拍哪 3 张更好看？"}</span>
                <ChevronDown
                  size={15}
                  style={{
                    transform: pairingOpen ? "rotate(180deg)" : "none",
                    transition: "transform .15s ease",
                  }}
                />
              </button>
              {pairingOpen && (
                <ul className="da-points da-pairing-list">
                  {card.photoPairing.map((tipItem, i) => (
                    <li key={i}>{tipItem}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      {mode === "playbook" && (
        <div className="da-playbook-body">
          {Array.isArray(card.steps) && card.steps.length > 0 && (
            <ol className="da-steps">
              {card.steps.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ol>
          )}
          {card.costEstimate && (
            <div className="da-detail-block">
              <b>预计成本</b>
              <p>{card.costEstimate}</p>
            </div>
          )}
          {card.safetyAndCompliance && (
            <div className="da-caution-box">
              <AlertTriangle size={13} />
              <span>{card.safetyAndCompliance}</span>
            </div>
          )}

          {onConfirmCampaign && Array.isArray(card.selectableMaterials) && (
            <div className="da-campaign-box">
              {!campaignOpen ? (
                <button
                  type="button"
                  className="da-primary-btn"
                  disabled={busy}
                  onClick={() => setCampaignOpen(true)}
                >
                  <Check size={14} /> 选用玩法 · 确认规则并选物料
                </button>
              ) : (
                <div className="da-campaign-form">
                  <div className="da-box-label">1. 确认规则</div>
                  <input
                    className="da-text-input"
                    maxLength={100}
                    placeholder={card.ruleDefaults?.discountCap || "优惠上限（必填）"}
                    value={discountCap}
                    onChange={(e) => setDiscountCap(e.target.value)}
                  />
                  <div className="da-compact-inputs">
                    <input
                      className="da-text-input"
                      maxLength={100}
                      placeholder={card.ruleDefaults?.timeWindow || "适用时段（必填）"}
                      value={timeWindow}
                      onChange={(e) => setTimeWindow(e.target.value)}
                    />
                    <input
                      className="da-text-input"
                      maxLength={100}
                      placeholder={card.ruleDefaults?.participationLimit || "参与限制"}
                      value={participationLimit}
                      onChange={(e) => setParticipationLimit(e.target.value)}
                    />
                  </div>
                  {card.requiresSafetyCheck && (
                    <label className="da-check-line">
                      <input
                        type="checkbox"
                        checked={safetyConfirmed}
                        onChange={(e) => setSafetyConfirmed(e.target.checked)}
                      />
                      <span>已确认场地安全与规则</span>
                    </label>
                  )}

                  <div className="da-box-label" style={{ marginTop: 4 }}>
                    2. 勾选要做的物料（未勾不生成）
                  </div>
                  <div className="da-pill-row">
                    {card.selectableMaterials.map((m) => {
                      const picked = selectedMats.includes(m.id);
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className={"da-choice-pill" + (picked ? " active" : "")}
                          onClick={() => toggleMat(m.id)}
                        >
                          {picked ? "✓ " : "+ "}
                          {m.label}
                        </button>
                      );
                    })}
                  </div>

                  <div className="da-inline-tools">
                    <button
                      type="button"
                      className="da-primary-btn"
                      disabled={
                        busy ||
                        !discountCap.trim() ||
                        !timeWindow.trim() ||
                        (card.requiresSafetyCheck && !safetyConfirmed) ||
                        !selectedMats.length
                      }
                      onClick={() =>
                        onConfirmCampaign(card, {
                          title: card.title,
                          requiresSafetyCheck: !!card.requiresSafetyCheck,
                          rules: {
                            discountCap: discountCap.trim(),
                            timeWindow: timeWindow.trim(),
                            participationLimit: participationLimit.trim(),
                            safetyConfirmed,
                          },
                          selectedMaterials: selectedMats,
                          allMaterials: card.selectableMaterials.map((m) => m.id),
                        })
                      }
                    >
                      确认并生成已选（{selectedMats.length} 项）
                    </button>
                    <button
                      type="button"
                      className="da-mini-btn muted"
                      onClick={() => setCampaignOpen(false)}
                    >
                      收起
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {risk !== "L1" && card.complianceNotice && (
        <footer className="da-card-note">{card.complianceNotice}</footer>
      )}

      {onTweak && (mode === "sales_coach" || mode === "knowledge") && (
        <div className="da-tweak-bar">
          <span>不合心意？点一下直接改刚才这段：</span>
          <div className="da-tweak-chips">
            {TWEAK_CHIPS.map((tw) => (
              <button
                key={tw.label}
                type="button"
                className="da-tweak-chip"
                disabled={busy}
                onClick={() => onTweak(card, tw.prompt, tw.kind)}
              >
                {tw.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {Array.isArray(card.convertActions) && card.convertActions.length > 0 && (
        <div className="da-convert-bar">
          <span>顺手还能做：</span>
          <div className="da-convert-btns">
            {card.convertActions.map((act) => (
              <button
                key={act.kind}
                type="button"
                className="pa-inline-chip"
                disabled={busy}
                onClick={() => onConvert(card, act.kind)}
              >
                {act.label}
              </button>
            ))}
          </div>
        </div>
      )}
    </article>
  );
}

const KC_THEMES = [
  { id: "paper", label: "纸感墨绿" },
  { id: "warm", label: "暖橘日常" },
  { id: "slate", label: "清爽灰蓝" },
];

export function KnowledgeCardResult({ knowledgeCard, busy, onRestyle, onSignal, tip }) {
  if (!knowledgeCard) return null;
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Sparkles size={11} /> {knowledgeCard.formatLabel || "干货知识卡"} · 3:4 朋友圈图
        </span>
        <span className="da-free-tag">免费</span>
      </header>
      <h3 className="da-card-title">{knowledgeCard.headline}</h3>
      <div className="da-mat-preview-wrap">
        <img
          src={knowledgeCard.imageUrl}
          alt={knowledgeCard.headline}
          className="da-mat-preview"
        />
        <div className="da-mat-meta">
          {onRestyle && knowledgeCard.sourceCard && (
            <div className="da-pill-row">
              {KC_THEMES.map((th) => (
                <button
                  key={th.id}
                  type="button"
                  disabled={busy}
                  className={
                    "da-choice-pill" + (knowledgeCard.theme === th.id ? " active" : "")
                  }
                  onClick={() => onRestyle(knowledgeCard.sourceCard, th.id, knowledgeCard.format || "knowledge_card")}
                >
                  {th.label}
                </button>
              ))}
            </div>
          )}
          <div className="da-inline-tools">
            <a
              className="da-primary-btn"
              href={knowledgeCard.imageUrl}
              download
              onClick={() => onSignal?.("download", "knowledge")}
            >
              <Download size={14} /> 保存图片
            </a>
            {knowledgeCard.svgUrl && <a className="da-ghost-btn da-compact-btn" href={knowledgeCard.svgUrl} download>下载 SVG</a>}
            {knowledgeCard.drawingUrl && <a className="da-ghost-btn da-compact-btn" href={knowledgeCard.drawingUrl} download>下载白板源稿</a>}
            {knowledgeCard.socialPost && (
              <button
                type="button"
                className="da-ghost-btn da-compact-btn"
                onClick={() => {
                  safeCopy(knowledgeCard.socialPost, tip);
                  onSignal?.("copy", "knowledge");
                }}
              >
                <Copy size={14} /> 复制配文
              </button>
            )}
          </div>
          {Array.isArray(knowledgeCard.photoPairing) &&
            knowledgeCard.photoPairing.length > 0 && (
              <ul className="da-points da-pairing-list">
                {knowledgeCard.photoPairing.map((p, i) => (
                  <li key={i}>{p}</li>
                ))}
              </ul>
            )}
        </div>
      </div>
    </article>
  );
}

export function ContentPlanCard({ plan, busy, onItemAction, creditGuide }) {
  if (!plan) return null;
  const copyCost = creditGuide?.copy ?? 0;
  const posterCost = creditGuide?.poster ?? 4;
  const videoCost = creditGuide?.video ?? 12;
  return (
    <article className="da-card da-plan-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Calendar size={11} /> {plan.days} 天选题
        </span>
      </header>
      <h3 className="da-card-title">{plan.title}</h3>
      <div className="da-plan-list">
        {(plan.items || []).map((item, idx) => (
          <div
            key={item.day + "-" + idx}
            className={"da-plan-item status-" + (item.status || "planned")}
          >
            <div className="da-plan-item-top">
              <span className="da-day-pill">第 {item.day} 天</span>
              <span className="da-angle-tag">{item.angle}</span>
              {item.status === "converted" && (
                <span className="da-status-done">
                  <Check size={11} /> 已转制作
                </span>
              )}
              {item.status === "skipped" && (
                <span className="da-status-skip">已跳过</span>
              )}
            </div>
            <div className="da-plan-item-title">{item.title}</div>
            {item.photoTip && (
              <div className="da-plan-photo-tip">📷 配图建议：{item.photoTip}</div>
            )}
            {item.status !== "skipped" && (
              <div className="da-plan-actions">
                <button
                  type="button"
                  className="da-mini-btn primary"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "convert", "copy")}
                >
                  配文 · {copyCost ? `${copyCost}分` : "免费"}
                </button>
                <button
                  type="button"
                  className="da-mini-btn primary"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "convert", "poster")}
                >
                  做图 · {posterCost}分
                </button>
                <button
                  type="button"
                  className="da-mini-btn"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "convert", "video")}
                >
                  短片 · {videoCost}分
                </button>
                <button
                  type="button"
                  className="da-mini-btn"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "replace")}
                >
                  <RefreshCw size={11} /> 换题
                </button>
                <button
                  type="button"
                  className="da-mini-btn muted"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "skip")}
                >
                  跳过
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </article>
  );
}

const DEFAULT_MAT_STYLES = [
  { id: "editorial", label: "高级质感风" },
  { id: "promo_bright", label: "醒目促销风" },
  { id: "clean_paper", label: "干净纸感风" },
];

export function MaterialQuoteCard({ quoteData, busy, onProduce, onRestyle }) {
  if (!quoteData) return null;
  const pf = quoteData.preflight || {};
  const styles = quoteData.styles || pf.styles || DEFAULT_MAT_STYLES;
  const activeStyle = pf.style || "editorial";
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Ruler size={11} /> {pf.specName}
        </span>
        <span className="da-free-tag">
          {pf.widthMm}×{pf.heightMm}mm · 预览免费
        </span>
      </header>
      <h3 className="da-card-title">{pf.title}</h3>
      {quoteData.previewDataUrl && (
        <div className="da-quote-preview-box">
          <img
            src={quoteData.previewDataUrl}
            alt="线下物料样稿预览"
            className="da-mat-preview"
          />
          {pf.kind !== "floor_sticker" && onRestyle && (
            <div className="da-style-switch">
              <span className="da-box-label">满意再扣积分 · 可先换风格看效果：</span>
              <div className="da-pill-row">
                {styles.map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    disabled={busy}
                    className={"da-choice-pill" + (activeStyle === st.id ? " active" : "")}
                    onClick={() => onRestyle(quoteData, st.id)}
                  >
                    {st.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      {Array.isArray(pf.warnings) && pf.warnings.length > 0 && (
        <div className="da-caution-box">
          <AlertTriangle size={13} />
          <span>{pf.warnings.join(" ")}</span>
        </div>
      )}
      <div className="da-inline-tools">
        <button
          type="button"
          className="da-primary-btn"
          disabled={busy}
          onClick={() => onProduce(quoteData)}
        >
          <FileText size={14} /> 满意，导出高清 PDF · {quoteData.cost} 积分
        </button>
      </div>
    </article>
  );
}

export function MaterialResultCard({ material, onSignal }) {
  const [showGuide, setShowGuide] = useState(false);
  if (!material) return null;
  const r = material.report || {};
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <div className="da-badges">
          <span className="da-badge">
            <Check size={11} /> 制作版 PDF 已就绪
          </span>
          {r.qrVerified === true && (
            <span className="da-badge subtle">矢量二维码已验真</span>
          )}
          {r.qrMode === "embedded_image" && (
            <span className="da-badge subtle">已嵌原二维码图</span>
          )}
        </div>
        <span className="da-free-tag">
          {r.widthMm}×{r.heightMm}mm
        </span>
      </header>
      <h3 className="da-card-title">{material.title}</h3>
      <div className="da-mat-preview-wrap">
        <img
          src={showGuide ? material.guideUrl : material.previewUrl}
          alt={material.title}
          className="da-mat-preview"
        />
        <div className="da-mat-meta">
          <div className="da-spec-grid">
            <div>
              <span>成品尺寸</span>
              <b>
                {r.widthMm}×{r.heightMm}mm（出血 {r.bleedMm}mm）
              </b>
            </div>
            <div>
              <span>印前规格</span>
              <b>{r.textMode} · {r.colorSpace}</b>
            </div>
          </div>
          {Array.isArray(r.calibrationChecks) &&
            r.calibrationChecks.length > 0 && (
              <div className="da-meta-note">
                1:1 刻度校准：{r.calibrationChecks.map((c) => c.label).join(" / ")}（误差 0mm）
              </div>
            )}
          <div className="da-inline-tools">
            <a
              className="da-primary-btn"
              href={material.pdfUrl}
              download
              onClick={() => onSignal?.("download", "material")}
            >
              <Download size={14} /> 下载 PDF 发给广告店
            </a>
            <button
              type="button"
              className="da-mini-btn"
              onClick={() => setShowGuide((v) => !v)}
            >
              <Eye size={13} /> {showGuide ? "隐藏安全线" : "安全区线"}
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}

function fmtCm(mm) {
  if (!mm) return "";
  return mm >= 1000 ? `${Number((mm / 1000).toFixed(3))}米` : `${Number((mm / 10).toFixed(2))}厘米`;
}

export function MaterialBuilderForm({
  specs = [],
  placements = [],
  initialKind,
  assets = [],
  busy,
  onQuote,
  onQuickPoster,
  onUploadQr,
}) {
  const [specKind, setSpecKind] = useState(initialKind || specs[0]?.kind);
  const activeSpec = specs.find((s) => s.kind === specKind) || specs[0];
  const [widthMm, setWidthMm] = useState(activeSpec?.widthMm || 600);
  const [heightMm, setHeightMm] = useState(activeSpec?.heightMm || 1600);
  const [style, setStyle] = useState("editorial");
  const [customSizeOpen, setCustomSizeOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [subtitle, setSubtitle] = useState("");
  const [details, setDetails] = useState("");
  const [qrUrl, setQrUrl] = useState("");
  const [qrAsset, setQrAsset] = useState("");
  const [qrHint, setQrHint] = useState("");
  const [qrUrlOpen, setQrUrlOpen] = useState(false);
  const [qrBusy, setQrBusy] = useState(false);
  const [asset, setAsset] = useState("");
  const qrFileRef = useRef(null);

  const pickSpec = (s) => {
    setSpecKind(s.kind);
    setWidthMm(s.widthMm);
    setHeightMm(s.heightMm);
  };

  const pickPlacement = (p) => {
    if (p.id === "phone") {
      onQuickPoster?.();
      return;
    }
    const matched = specs.find((s) => s.kind === p.specKind);
    if (matched) pickSpec(matched);
  };

  const handleQrFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f || !onUploadQr) return;
    setQrBusy(true);
    setQrHint("");
    try {
      const res = await onUploadQr(f);
      if (res?.decoded && res.url) {
        setQrUrl(res.url);
        setQrAsset(res.asset || "");
        setQrHint(res.message || "已识别二维码，将生成矢量超清码");
      } else if (res?.asset) {
        setQrUrl("");
        setQrAsset(res.asset);
        setQrHint(res.message || "已保存二维码截图，将原样高清嵌入");
      }
    } catch (err) {
      setQrHint(err?.message || "二维码读取失败，请换一张清晰截图");
    } finally {
      setQrBusy(false);
    }
  };

  const activePlace = placements.find((p) => p.kinds.includes(specKind));
  const subSpecs = activePlace ? specs.filter((s) => activePlace.kinds.includes(s.kind)) : specs;

  return (
    <div className="agent-fields">
      <div className="da-box-label">1. 你打算放在哪里用？</div>
      <div className="da-place-grid">
        {placements.map((p) => (
          <button
            key={p.id}
            type="button"
            className={"da-place-card" + (activePlace?.id === p.id ? " active" : "")}
            onClick={() => pickPlacement(p)}
          >
            <span aria-hidden="true">{p.emoji}</span>
            <b>{p.label}</b>
            <small>{p.desc}</small>
          </button>
        ))}
      </div>

      {subSpecs.length > 1 && (
        <div className="da-pill-row">
          {subSpecs.map((s) => (
            <button
              key={s.id}
              type="button"
              className={"da-choice-pill" + (specKind === s.kind ? " active" : "")}
              onClick={() => pickSpec(s)}
            >
              {s.name}
            </button>
          ))}
        </div>
      )}
      <div className="da-spec-summary">
        <span>
          已选：<b>{activeSpec?.name || "标准规格"}</b>（约宽 {fmtCm(widthMm)} × 高 {fmtCm(heightMm)}，拿给广告店就能印）
        </span>
        <button
          type="button"
          className="da-link-muted"
          onClick={() => setCustomSizeOpen((v) => !v)}
        >
          {customSizeOpen ? "收起尺寸" : "改尺寸 ▾"}
        </button>
      </div>

      {customSizeOpen && (
        <div className="da-custom-size-box">
          <div className="da-dim-row">
            <label>
              宽 (mm)
              <input
                type="number"
                min={80}
                max={3000}
                value={widthMm}
                onChange={(e) => setWidthMm(Number(e.target.value) || 0)}
              />
            </label>
            <label>
              高 (mm)
              <input
                type="number"
                min={activeSpec?.minHeightMm || 100}
                max={5000}
                value={heightMm}
                onChange={(e) => setHeightMm(Number(e.target.value) || 0)}
              />
            </label>
          </div>
        </div>
      )}

      {specKind !== "floor_sticker" && (
        <>
          <div className="da-box-label">2. 挑个喜欢的风格（免费看预览）</div>
          <div className="da-pill-row">
            {DEFAULT_MAT_STYLES.map((st) => (
              <button
                key={st.id}
                type="button"
                className={"da-choice-pill" + (style === st.id ? " active" : "")}
                onClick={() => setStyle(st.id)}
              >
                {st.label}
              </button>
            ))}
          </div>
        </>
      )}

      <div className="da-box-label">{specKind === "floor_sticker" ? "2. 上面写什么字？" : "3. 上面写什么字？"}</div>
      <input
        className="da-text-input"
        maxLength={40}
        placeholder={
          specKind === "floor_sticker"
            ? "主标题，如：立定跳远赢折扣"
            : "主标题，如：古树熟普免费试喝"
        }
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <input
        className="da-text-input"
        maxLength={80}
        placeholder="副标题、规格或价格（选填）"
        value={subtitle}
        onChange={(e) => setSubtitle(e.target.value)}
      />
      <textarea
        className="da-text-input"
        maxLength={240}
        rows={2}
        placeholder="项目与价格、使用说明或活动规则（每行一项）"
        value={details}
        onChange={(e) => setDetails(e.target.value)}
      />

      {specKind !== "floor_sticker" && (
        <div className="da-qr-upload-box">
          <input
            ref={qrFileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            onChange={handleQrFile}
          />
          <div className="da-inline-tools">
            {onUploadQr && (
              <button
                type="button"
                className="da-photo-rec-btn"
                disabled={busy || qrBusy}
                onClick={() => qrFileRef.current?.click()}
              >
                <Camera size={14} />
                {qrBusy
                  ? "正在识别二维码…"
                  : qrAsset || qrUrl
                    ? "已添加二维码（点此更换）"
                    : "放微信 / 群二维码？直接传截图（选填）"}
              </button>
            )}
            <button
              type="button"
              className="da-link-muted"
              onClick={() => setQrUrlOpen((v) => !v)}
            >
              {qrUrlOpen ? "收起网址" : "手填网址"}
            </button>
          </div>
          {qrHint && <span className="da-photo-rec-hint">{qrHint}</span>}
          {qrUrlOpen && (
            <input
              className="da-text-input"
              maxLength={300}
              placeholder="网址 https://...（选填）"
              value={qrUrl}
              onChange={(e) => {
                setQrUrl(e.target.value);
                setQrAsset("");
              }}
            />
          )}
        </div>
      )}

      {assets.length > 0 && specKind !== "floor_sticker" && (
        <select
          className="da-text-input"
          value={asset}
          onChange={(e) => setAsset(e.target.value)}
        >
          <option value="">选择本店配图（选填）</option>
          {assets.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
      )}
      <div className="da-inline-tools">
        <button
          type="button"
          className="da-primary-btn"
          disabled={busy || !title.trim()}
          onClick={() =>
            onQuote({
              specKind,
              widthMm,
              heightMm,
              style,
              title: title.trim(),
              subtitle: subtitle.trim(),
              details: details.trim(),
              qrUrl: qrUrl.trim(),
              qrAsset,
              asset,
              openChat: true,
            })
          }
        >
          <Ruler size={14} /> 免费看样稿预览（满意再扣 {activeSpec?.creditCost || 6} 积分）
        </button>
      </div>
    </div>
  );
}
