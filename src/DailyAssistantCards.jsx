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

const INDUSTRY_ICONS = {
  tea: "🍵",
  wellness: "🌿",
  hotpot: "🍲",
  insurance: "🛡️",
  beauty: "💇",
};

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
    title: "我自己接单（顾问）",
    desc: "靠专业科普和案例赢得客户信任",
  },
};

const TWEAK_CHIPS = [
  { label: "说软一点", prompt: "把上面这段改得更温和、客气一点，不要像推销" },
  { label: "说短一点", prompt: "把上面这段改得更简短，两三句话说完，方便直接发微信" },
  { label: "更像我平时说话", prompt: "把上面这段改得更口语、更像熟人聊天，去掉书面语" },
  { label: "换一个角度", prompt: "换一个完全不同的角度重新给一版" },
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
  const [customIndustry, setCustomIndustry] = useState(
    initialIndustry &&
      !industryPresets.some((p) => p.label === initialIndustry)
      ? initialIndustry
      : "",
  );
  const [role, setRole] = useState(initialRole || "store_owner");
  const [detectedProduct, setDetectedProduct] = useState("");
  const [recognizing, setRecognizing] = useState(false);
  const [photoHint, setPhotoHint] = useState("");
  const photoInputRef = useRef(null);

  const effectiveIndustry = customIndustry.trim() || industry;
  const presets = [
    ...industryPresets,
    ...(industryPresets.some((p) => p.id === "beauty")
      ? []
      : [{ id: "beauty", label: "美容美发", defaultRole: "store_owner" }]),
  ];
  const roles = businessRoles.length
    ? businessRoles
    : [
        { id: "store_owner", label: "门店老板" },
        { id: "staff_sales", label: "店长 / 销售" },
        { id: "solo_advisor", label: "个人顾问" },
      ];

  const finishWith = (pickedRole) => {
    if (!effectiveIndustry || busy) return;
    setRole(pickedRole);
    onSubmit({
      industry: effectiveIndustry,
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
        setCustomIndustry(
          presets.some((p) => p.label === res.industry) ? "" : res.industry,
        );
        if (res.product) setDetectedProduct(res.product);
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
            : `第 2/2 步 · 你在「${effectiveIndustry}」里负责？`}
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
          <div className="da-industry-grid">
            {presets.map((p) => {
              const active = !customIndustry.trim() && industry === p.label;
              return (
                <button
                  key={p.id}
                  type="button"
                  className={"da-industry-tile" + (active ? " active" : "")}
                  disabled={busy}
                  onClick={() => {
                    setCustomIndustry("");
                    setIndustry(p.label);
                    if (p.defaultRole) setRole(p.defaultRole);
                    setStep(2);
                  }}
                >
                  <span className="da-industry-emoji" aria-hidden="true">
                    {INDUSTRY_ICONS[p.id] || "🏪"}
                  </span>
                  <b>{p.label}</b>
                </button>
              );
            })}
          </div>

          <div className="da-custom-row">
            <input
              className="da-text-input"
              maxLength={60}
              disabled={busy}
              placeholder="上面没有？直接写你的行业，比如：水果店、服装店…"
              value={customIndustry}
              onChange={(e) => setCustomIndustry(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && customIndustry.trim()) {
                  e.preventDefault();
                  setStep(2);
                }
              }}
            />
            <button
              type="button"
              className="da-primary-btn"
              disabled={busy || !customIndustry.trim()}
              onClick={() => setStep(2)}
            >
              下一步
            </button>
          </div>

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

  const toggleMat = (id) =>
    setSelectedMats((old) =>
      old.includes(id) ? old.filter((x) => x !== id) : [...old, id],
    );

  const badgeText =
    mode === "sales_coach"
      ? "对客话术"
      : mode === "playbook"
        ? "门店玩法"
        : isFictional
          ? "虚构情景示例"
          : "教顾客懂行";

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
        </div>
        <span className="da-free-tag">免费</span>
      </header>

      <h3 className="da-card-title">{card.headline || card.title}</h3>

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
                onClick={() => safeCopy(card.sayDirectly, tip)}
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
                  onClick={() => safeCopy(card.socialPost, tip)}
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
          <span>不合心意？点一下改：</span>
          <div className="da-tweak-chips">
            {TWEAK_CHIPS.map((tw) => (
              <button
                key={tw.label}
                type="button"
                className="da-tweak-chip"
                disabled={busy}
                onClick={() => onTweak(card, tw.prompt)}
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
            {card.convertActions.slice(0, 3).map((act) => (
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

export function MaterialQuoteCard({ quoteData, busy, onProduce }) {
  if (!quoteData) return null;
  const pf = quoteData.preflight || {};
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Ruler size={11} /> {pf.specName}
        </span>
        <span className="da-free-tag">
          {pf.widthMm}×{pf.heightMm}mm · 出血 {pf.bleedMm}mm
        </span>
      </header>
      <h3 className="da-card-title">{pf.title}</h3>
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
          <FileText size={14} /> 确认生成 · {quoteData.cost} 积分
        </button>
      </div>
    </article>
  );
}

export function MaterialResultCard({ material }) {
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
            <span className="da-badge subtle">二维码已验证</span>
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
            <a className="da-primary-btn" href={material.pdfUrl} download>
              <Download size={14} /> 下载制作版 PDF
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

const MATERIAL_PLACEMENTS = [
  {
    id: "door",
    emoji: "🚪",
    label: "门口立着",
    desc: "X展架 / 易拉宝 / 门口牌",
    kinds: ["x_stand", "rollup", "board"],
    defaultKind: "x_stand",
  },
  {
    id: "table",
    emoji: "🍽️",
    label: "桌上摆着",
    desc: "桌牌 / 收银台卡",
    kinds: ["table_card"],
    defaultKind: "table_card",
  },
  {
    id: "wall",
    emoji: "🧱",
    label: "贴墙上",
    desc: "墙贴 / 玻璃橱窗贴",
    kinds: ["wall_sticker"],
    defaultKind: "wall_sticker",
  },
  {
    id: "floor",
    emoji: "👣",
    label: "贴地上",
    desc: "跳远地贴 / 引导贴",
    kinds: ["floor_sticker"],
    defaultKind: "floor_sticker",
  },
  {
    id: "phone",
    emoji: "📱",
    label: "发手机",
    desc: "朋友圈 / 微信群海报",
    kinds: [],
    defaultKind: "phone",
  },
];

function fmtCm(mm) {
  if (!mm) return "";
  return mm >= 1000 ? `${(mm / 1000).toFixed(mm % 1000 === 0 ? 0 : 1)}米` : `${Math.round(mm / 10)}厘米`;
}

export function MaterialBuilderForm({ specs = [], assets = [], busy, onQuote, onQuickPoster }) {
  const [placement, setPlacement] = useState("door");
  const [specKind, setSpecKind] = useState(specs[0]?.kind || "x_stand");
  const activeSpec = specs.find((s) => s.kind === specKind) || specs[0];
  const [widthMm, setWidthMm] = useState(activeSpec?.widthMm || 600);
  const [heightMm, setHeightMm] = useState(activeSpec?.heightMm || 1600);
  const [customSizeOpen, setCustomSizeOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [subtitle, setSubtitle] = useState("");
  const [details, setDetails] = useState("");
  const [qrUrl, setQrUrl] = useState("");
  const [asset, setAsset] = useState("");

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
    setPlacement(p.id);
    const matched = specs.find((s) => s.kind === p.defaultKind) || specs.find((s) => p.kinds.includes(s.kind));
    if (matched) pickSpec(matched);
    else setSpecKind(p.defaultKind);
  };

  const activePlaceObj = MATERIAL_PLACEMENTS.find((p) => p.id === placement) || MATERIAL_PLACEMENTS[0];
  const subSpecs = specs.filter((s) => activePlaceObj.kinds.includes(s.kind));

  return (
    <div className="agent-fields">
      <div className="da-box-label">1. 你打算放在哪里用？</div>
      <div className="da-place-grid">
        {MATERIAL_PLACEMENTS.map((p) => (
          <button
            key={p.id}
            type="button"
            className={"da-place-card" + (placement === p.id ? " active" : "")}
            onClick={() => pickPlacement(p)}
          >
            <span aria-hidden="true">{p.emoji}</span>
            <b>{p.label}</b>
            <small>{p.desc}</small>
          </button>
        ))}
      </div>

      <div className="da-spec-summary">
        <span>
          已选：<b>{activeSpec?.name || "标准规格"}</b>（约宽 {fmtCm(widthMm)} × 高 {fmtCm(heightMm)}，拿给广告店就能印）
        </span>
        <button
          type="button"
          className="da-link-muted"
          onClick={() => setCustomSizeOpen((v) => !v)}
        >
          {customSizeOpen ? "收起尺寸" : "换款式 / 改尺寸 ▾"}
        </button>
      </div>

      {customSizeOpen && (
        <div className="da-custom-size-box">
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
                min={100}
                max={5000}
                value={heightMm}
                onChange={(e) => setHeightMm(Number(e.target.value) || 0)}
              />
            </label>
          </div>
        </div>
      )}

      <div className="da-box-label">2. 上面写什么字？</div>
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
        placeholder="优惠或亮点，如：最高 7.8 折（仅限菜品）"
        value={subtitle}
        onChange={(e) => setSubtitle(e.target.value)}
      />
      <textarea
        className="da-text-input"
        maxLength={240}
        rows={2}
        placeholder="活动规则（选填，分号隔开更清晰）"
        value={details}
        onChange={(e) => setDetails(e.target.value)}
      />
      <input
        className="da-text-input"
        maxLength={300}
        placeholder="二维码链接 https://...（选填）"
        value={qrUrl}
        onChange={(e) => setQrUrl(e.target.value)}
      />
      {assets.length > 0 && specKind !== "floor_sticker" && (
        <select
          className="da-text-input"
          value={asset}
          onChange={(e) => setAsset(e.target.value)}
        >
          <option value="">自动匹配商业主视觉（或选本店实拍）</option>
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
              title: title.trim(),
              subtitle: subtitle.trim(),
              details: details.trim(),
              qrUrl: qrUrl.trim(),
              asset,
              openChat: true,
            })
          }
        >
          <Ruler size={14} /> 预览并生成 · {activeSpec?.creditCost || 6} 积分
        </button>
      </div>
    </div>
  );
}
