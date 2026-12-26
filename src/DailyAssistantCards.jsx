import { Dislike } from "./DeveloperFeedback.jsx";
import React, { useEffect, useRef, useState } from "react";
import DesignReview from "./DesignReview.jsx";
import { BusinessPractice } from "./BusinessPractice.jsx";
import { BusinessAction } from "./BusinessDesk.jsx";
export { BusinessDesk, BusinessPicks, ShopStory } from "./BusinessDesk.jsx";
import { copyContent, saveContent } from "./contentUse.js";
import { api, copyText } from "./ui.jsx";
import {
  AlertTriangle,
  ArrowLeft,
  Store,
  PenLine,
  Image as ImageIcon,
  Video,
  Calendar,
  Camera,
  Check,
  ChevronDown,
  ChevronRight,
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

let activeCardAudio = null;
let activeCardAudioUrl = "";

function stopCardAudio() {
  if (activeCardAudio) {
    try {
      activeCardAudio.pause();
    } catch {}
    activeCardAudio = null;
  }
  if (activeCardAudioUrl) {
    try {
      URL.revokeObjectURL(activeCardAudioUrl);
    } catch {}
    activeCardAudioUrl = "";
  }
  if (typeof window !== "undefined" && window.speechSynthesis) {
    try {
      window.speechSynthesis.cancel();
    } catch {}
  }
}

async function speakText(text) {
  const cleaned = cleanSpokenWeb(text);
  if (!cleaned || typeof window === "undefined") return;
  stopCardAudio();
  try {
    const resp = await fetch("/api/agent/voice/speak", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: cleaned.slice(0, 560), spoken: true }),
    });
    if (!resp.ok) throw new Error("voice_failed");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    activeCardAudioUrl = url;
    const player = new Audio(url);
    activeCardAudio = player;
    player.onended = () => {
      if (activeCardAudio === player) stopCardAudio();
    };
    player.onerror = () => {
      if (activeCardAudio === player) stopCardAudio();
    };
    await player.play();
    return;
  } catch {}
  if (!window.speechSynthesis) return;
  try {
    window.speechSynthesis.cancel();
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

const roleIcons = { store_owner: Store, staff_sales: MessageCircle, solo_advisor: PenLine };

const TWEAK_CHIPS = [
  { kind: "softer", label: "说软一点", prompt: "把上面这段改得更温和、客气一点，不要像推销" },
  { kind: "shorter", label: "说短一点", prompt: "把上面这段改得更简短，两三句话说完，方便直接发微信" },
  { kind: "casual", label: "更像我平时说话", prompt: "把上面这段改得更口语、更像熟人聊天，去掉书面语" },
  { kind: "angle", label: "换一个角度", prompt: "换一个完全不同的角度重新给一版" },
];

function CustomerPreview({ lead, creator, shop, text, open, tip }) {
  const [media, setMedia] = useState(null);
  const picker = useRef(null);
  const element = useRef(null);
  useEffect(() => () => { if (media) URL.revokeObjectURL(media.src); }, [media]);
  useEffect(() => {
    if (open) element.current?.scrollIntoView({block:"nearest"});
  }, [open]);
  const chat = lead.mode === "sales_coach";
  const name = shop || (creator ? "我的账号" : "我的小店");
  return <aside ref={element} className={"customer-preview" + (open ? " is-open" : "")}
    aria-label={chat ? "顾客看到的对话" : creator ? "作品预览" : "顾客看到的朋友圈"}>
    <div className="preview-head">
      <strong><Eye size={16}/>{chat ? "顾客看到的对话" : creator ? "作品预览" : "顾客看到的朋友圈"}</strong>
      {!chat && <>
        <input ref={picker} hidden type="file" accept="image/*,video/*" onChange={e => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (!file) return;
          if (!/^(image|video)\//.test(file.type)) return tip?.("请选择照片或视频");
          setMedia({src: URL.createObjectURL(file), video: file.type.startsWith("video/")});
        }}/>
        <button type="button" onClick={() => media ? setMedia(null) : picker.current?.click()}>
          {media ? "只看文字" : "配图或视频"}
        </button>
      </>}
    </div>
    {chat ? <div className="preview-chat">
      <small>{name}</small><p className="my-reply">{text || "填写回复后预览"}</p>
    </div> : <div className="preview-post">
      <span aria-hidden="true">{Array.from(name)[0]}</span>
      <div><b>{name}</b><p>{text || "填写文案后预览"}</p>
        {media && (media.video
          ? <video src={media.src} controls playsInline aria-label="本地视频预览" onError={() => tip?.("视频无法播放，请换个文件")}/>
          : <img src={media.src} alt="本地配图预览" onError={() => tip?.("图片无法显示，请换个文件")}/>)}
      </div>
    </div>}
    <small>{chat ? "只复制回复，店内提醒留给自己" : "素材只在本机预览，复制时只取文字"}</small>
  </aside>;
}

export function DailyRecommendations({ recommendations, busy, onRefresh, onOpen, tip, compact, unlimitedConsults,
  guide, role, shop, project, editor, setEditor, onDraft, children }) {
  const [preview, setPreview] = useState(false);
  const selected = editor.selected || 0;
  const setSelected = index => setEditor(old => ({ ...old, selected: index, todayKey: null }));
  const [copiedId, setCopiedId] = useState("");
  if (!recommendations?.length) return children || null;
  const creator = guide && role === "solo_advisor";
  const lead = recommendations[selected] || recommendations[0];
  const text = editor[lead.homeKey] ?? lead.copyText;
  const review = !project && !!lead.reviewConversation;
  const changed = text !== lead.copyText;
  function updateText(value) {
    setCopiedId("");
    setEditor(old => ({ ...old, selected, todayKey: null, [lead.homeKey]: value }));
  }
  const rest = recommendations.filter(item => item !== lead);
  const copyLabel = lead.copyLabel || (lead.mode === "sales_coach" ? "复制回复" : "复制配文");
  const cost = unlimitedConsults ? "" : " · 1 次咨询";
  async function copyLead() {
    try {
      if (!(await copyContent(text, { token: lead.useToken }))) throw new Error();
      setCopiedId(lead.id);
      tip?.("已复制");
      setTimeout(() => setCopiedId(id => id === lead.id ? "" : id), 1800);
    } catch {
      tip?.("没能复制，请选中上面的文字手动复制");
    }
  }
  if (guide) {
    return (
      <section className={"role-home role-" + role} aria-label={guide.section}>
        {children}
        <div className="role-editor">
          <div className="role-heading">
            <h1>{guide.heading}</h1>
            <button type="button" className="da-refresh-btn" disabled={busy} onClick={() => onRefresh(lead.kind)}>
              <RefreshCw size={14} /> {creator ? "换选题" : "换一批"}
            </button>
          </div>
          {!creator && <div className="role-tabs">
            {recommendations.map((item, index) => (
              <button type="button" key={item.id} disabled={busy} aria-pressed={item === lead}
                onClick={() => setSelected(index)}>{item.tab}</button>
            ))}
          </div>}
          <article className="role-lead" aria-live="polite">
            <div className="role-kicker">{lead.tag}</div>
            <h2>{lead.title}</h2>
            <textarea className="role-copy-edit" aria-label="编辑文案" maxLength={1200}
              rows={3} value={text} onChange={e => updateText(e.target.value)}/>
            <div className="role-copy-controls">
              <span>{changed ? "已编辑 · 制作使用当前文字" : "文字可改，免费复制"}</span>
              {changed && <button type="button" onClick={() => updateText(lead.copyText)}>恢复原文</button>}
              <button type="button" className="open-customer" aria-expanded={preview} onClick={() => setPreview(!preview)}>
                <Eye size={15}/>{preview ? "收起预览" : creator ? "预览作品" : "顾客视角"}
              </button>
            </div>
            <div className="role-actions">
              <button type="button" className="da-rec-copy" disabled={busy || !text.trim()} onClick={copyLead}>
                {copiedId === lead.id ? <Check size={16} /> : <Copy size={16} />}
                {copiedId === lead.id ? "已复制" : copyLabel}
              </button>
              {!changed && <button type="button" className="da-rec-open" disabled={busy} onClick={() => onOpen(lead)}>
                {review ? "回看建议 · 免费" : <>{lead.detail}{cost && <small>{cost}</small>}</>}
              </button>}
            </div>
            {(creator || changed) && <div className="role-formats">
              {["poster", "video"].map(kind => {
                const poster = kind === "poster";
                const original = poster ? lead.posterBrief : lead.videoBrief;
                const brief = original ? original.replace(lead.copyText, () => text.trim())
                  : (poster ? "做一张海报，使用这段文案：" : "做一条短视频，使用这段文案：") + text.trim();
                return <button key={kind} type="button" disabled={busy || !text.trim()}
                  onClick={()=>brief.length > 1200 ? tip?.("文字太长，请精简后再制作") : onDraft(brief,kind)}>
                  {poster ? <ImageIcon size={17}/> : <Video size={18}/>}
                  {poster ? "起草配图需求" : "起草视频需求"}
                </button>;
              })}
            </div>}
          </article>
          {creator && <div className="role-topics">
            <strong>其他选题</strong>
            {rest.map(item => <button type="button" key={item.id} disabled={busy}
              onClick={() => setSelected(recommendations.indexOf(item))}>{item.title}<ChevronRight size={16}/></button>)}
          </div>}
        </div>
        <CustomerPreview key={lead.homeKey || lead.id} lead={lead} creator={creator}
          shop={shop} text={text} open={preview} tip={tip}/>
      </section>
    );
  }
  return (
    <>
    {children}
    <section className={compact ? "mp-rec-sec" : "da-rec-section"} aria-label="今日推荐">
      <div className="da-rec-head">
        <strong>今日推荐</strong>
        <button type="button" className="da-refresh-btn" disabled={busy} onClick={() => onRefresh(lead.kind)}>
          <RefreshCw size={13} /> 换一批
        </button>
      </div>
      <div className="da-rec-lead">
        <div className="da-rec-lead-top"><span className="da-rec-tag">{lead.tag}</span></div>
        <h3>{lead.title}</h3>
        {(lead.copyText || lead.preview) && <p className="da-rec-preview">{lead.copyText || lead.preview}</p>}
        <div className="da-rec-lead-actions">
          {lead.copyText && <button type="button" className="da-primary-btn da-rec-copy" disabled={busy} onClick={copyLead}>
            {copiedId === lead.id ? <Check size={14} /> : <Copy size={14} />}
            {copiedId === lead.id ? "已复制" : copyLabel}
          </button>}
          <button type="button" className={(lead.copyText ? "da-ghost-btn" : "da-primary-btn") + " da-rec-open"}
            disabled={busy} onClick={() => onOpen(lead)}>
            {lead.mode === "playbook" ? "查看做法" : "查看详情"}{!unlimitedConsults && " · 1 次咨询"}
          </button>
        </div>
      </div>
      {rest.length > 0 && <div className={compact ? "mp-rec-sub" : "da-rec-subgrid"}>
        {rest.map(rec => (
          <button type="button" className="da-rec-card" key={rec.id} disabled={busy} onClick={() => onOpen(rec)}>
            <span className="da-rec-tag">{rec.tag}</span>
            <b>{rec.title}</b>
            <span className="da-rec-arrow">{!unlimitedConsults && "1 次咨询"}<ChevronRight size={14} aria-hidden="true" /></span>
          </button>
        ))}
      </div>}
    </section>
    </>
  );
}

// Ignore home requests started before a later profile change.
export function useAgentHome({ live, setHome, run, tip, refresh, offset = 0, resetScenario }) {
  const version = useRef(0);
  const [editing, setEditing] = useState(false);
  async function syncHome(next = offset) {
    const request = ++version.current;
    const h = await api("/agent" + (next ? "?refresh=" + next : ""));
    if (live.current && request === version.current) setHome(h);
    return h;
  }
  function saveQuickProfile(payload) {
    return run("profile", async () => {
      const result = await api("/agent/profile/" + (payload ? "quick" : "skip"), "POST", payload || {});
      if (!live.current) return;
      version.current++;
      setHome(h => ({ ...h, ...result }));
      setEditing(false);
      if (payload) {
        resetScenario();
        tip?.("已更新行业与今日推荐");
        // The response already includes the new scenarios and recommendations.
        refresh().catch(() => tip?.("行业已更新，其他工作台资料稍后同步"));
      }
    });
  }
  return { syncHome, editing, setEditing, saveQuickProfile };
}

export function QuickOnboardingCard({ home, busy, onSubmit, onSkip, onRecognizePhoto }) {
  const { industryPresets, businessRoles, industry: initialIndustry, businessRole: initialRole } = home;
  const [step, setStep] = useState(initialIndustry ? 2 : 1);
  const [industry, setIndustry] = useState(initialIndustry || "");
  const initialPreset = industryPresets.find((p) => p.label === initialIndustry);
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState(initialPreset ? "" : initialIndustry);
  const [role, setRole] = useState(initialIndustry ? initialRole : "");
  const [detectedProduct, setDetectedProduct] = useState("");
  const [recognizing, setRecognizing] = useState(false);
  const [photoHint, setPhotoHint] = useState("");
  const photoInputRef = useRef(null);
  const disabled = busy || recognizing;
  const categories = [...new Set(industryPresets.map((p) => p.category).filter(Boolean))];
  const query = search.trim().toLowerCase();
  const presets = industryPresets.filter((p) =>
    query ? [p.label, p.category, ...(p.aliases || [])].some((v) => v?.toLowerCase().includes(query)) :
      category ? p.category === category : p.featured || !p.category,
  );
  const exactMatch = query && presets.find((p) => p.label.toLowerCase() === query);
  const pickIndustry = (label) => {
    if (!label || !role || disabled) return;
    setIndustry(label);
    const product = label === industry ? detectedProduct : "";
    if (label !== industry) {
      setDetectedProduct("");
      setPhotoHint("");
    }
    onSubmit({ industry: label, businessRole: role, product });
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
    <section className="da-onboard" aria-label="选择身份与行业">
      <div className="da-onboard-head">
        {step === 1 ? <span>第一步 · 选身份</span> : (
          <button type="button" className="da-link-muted" disabled={disabled} onClick={() => setStep(1)}>
            <ArrowLeft size={16} /> {businessRoles.find(r => r.id === role)?.intro} · 换身份
          </button>
        )}
        <button type="button" className="da-link-muted" disabled={disabled} onClick={onSkip}>
          {initialIndustry ? "取消" : "先不选"}
        </button>
      </div>
      {step === 1 ? (
        <>
          <h1>你平时做什么工作？</h1>
          <p>选个最像你的，看看搭两把手能帮你做什么。</p>
          <div className="da-role-cards">
            {businessRoles.map(r => {
              const Icon = roleIcons[r.id] || Store;
              return (
                <button key={r.id} type="button" className={"da-role-card" + (role === r.id ? " active" : "")}
                  disabled={disabled} onClick={() => {
                    if (!industry && !query) setCategory(r.category || "");
                    setRole(r.id);
                    setStep(2);
                  }}>
                  <Icon size={25} strokeWidth={1.7} />
                  <span><b>{r.intro || r.label}</b><small>{r.example || r.desc}</small></span>
                  <ChevronRight size={18} />
                </button>
              );
            })}
          </div>
        </>
      ) : (
        <>
          <h1>你做哪个行业？</h1>
          <p role="status">{busy && industry ? `正在更新「${industry}」的推荐…` : "选好后，直接看适合你的内容。"}</p>
          <div className="da-industry-filters">
            <input
              type="search" className="da-text-input" maxLength={80} disabled={disabled}
              aria-label="搜索或填写行业" placeholder={role === "solo_advisor" ? "搜行业或填职业" : "搜行业或自己填"}
              value={search} onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && query && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                  e.preventDefault();
                  const match = exactMatch || (presets.length === 1 ? presets[0] : null);
                  pickIndustry(match?.label || search.trim());
                }
              }}
            />
            <select aria-label="按类别浏览行业" className="da-category-select" disabled={disabled}
              value={category} onChange={(e) => { setCategory(e.target.value); setSearch(""); }}>
              <option value="">更多行业</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          {query && <p className="da-industry-count" role="status">
            {presets.length ? `找到 ${presets.length} 个行业` : "未找到匹配行业"}
          </p>}
          <div className="da-industry-grid">
            {presets.map((p) => {
              const active = industry === p.label;
              return (
                <button
                  key={p.id}
                  type="button"
                  className={"da-industry-tile" + (active ? " active" : "")}
                  disabled={disabled}
                  onClick={() => pickIndustry(p.label)}
                >
                  <b>{p.label}</b>
                  {active && <Check size={15} aria-hidden="true" />}
                </button>
              );
            })}
          </div>

          {query && !exactMatch && (
            <button type="button" className="da-use-industry" disabled={disabled}
              onClick={() => pickIndustry(search.trim())}>使用“{search.trim()}”</button>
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
                disabled={disabled}
                onClick={() => photoInputRef.current?.click()}
              >
                <Camera size={15} />
                {recognizing ? "正在看图识别行业…" : "拍照识别行业"}
              </button>
              {photoHint && <span className="da-photo-rec-hint">{photoHint}</span>}
            </div>
          )}
        </>
      )}
    </section>
  );
}

function CustomerFollowup({ card, seq, busy, unlimited, submit }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const query = draft.trim();
  const replay = card.nextReplies?.some(item => item.label === query);
  return (
    <div className="customer-followup">
      <button type="button" className="da-ghost-btn" aria-expanded={open} disabled={busy}
        onClick={() => setOpen(!open)}>{open ? "收起追问" : "顾客又问了"}</button>
      {open && <>
        <textarea autoFocus rows={2} maxLength={180} disabled={busy} value={draft}
          aria-label="顾客的新消息" placeholder="贴上顾客的新消息，我接着帮你回"
          onChange={e => setDraft(e.target.value)} />
        <button type="button" className="da-ghost-btn" disabled={busy || !query}
          onClick={() => submit({mode:"sales_coach", query, replyTo:seq})}>
          {replay ? "回看下一句 · 免费" : unlimited ? "接着帮我回" : "接着帮我回 · 1 次咨询"}
        </button>
      </>}
    </div>
  );
}

export function ConsultCard({
  card,
  latest,
  busy,
  onConvert,
  onConfirmCampaign,
  onTweak,
  onFollowPick,
  onBusinessPhoto,
  todos,
  onTodosChange,
  workspace,
  onPracticeChange,
  onQuotaChange,
  copyAuditEnabled,
  unlimitedConsults,
  seq,
  onSpeak,
  speakingKey,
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
  const [showMaterials, setShowMaterials] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const showGuide = !!card.fromRecommendation && mode === "knowledge";
  const [pointsOpen, setPointsOpen] = useState(showGuide);
  const [branch, setBranch] = useState(0);
  const [group, setGroup] = useState(0);
  const follow = card.nextReplies?.[branch];
  const [tools, setTools] = useState("");
  const toolPanel = useRef(null);
  const canRewrite = onTweak && !card.practice && !card.businessAction?.internal &&
    card.businessAction?.kind !== "stop" && (mode === "sales_coach" || mode === "knowledge");
  const canConvert = !card.practice && !!card.convertActions?.length;
  function toggleTools(name) {
    const next = tools === name ? "" : name;
    setTools(next);
    if (next) requestAnimationFrame(() => toolPanel.current?.scrollIntoView({ block: "nearest" }));
  }
  const [pairingOpen, setPairingOpen] = useState(showGuide);
  const hasPoints = Array.isArray(card.keyPoints) && card.keyPoints.length > 0;

  if (card.design) return <DesignReview card={card} tip={tip} />;

  const toggleMat = (id) =>
    setSelectedMats((old) =>
      old.includes(id) ? old.filter((x) => x !== id) : [...old, id],
    );

  const badgeText =
    card.businessAction?.internal || (card.businessAction && mode === "playbook") ? "经营建议" :
    mode === "screenshot_reply"
      ? "聊天分析"
      : mode === "sales_coach"
        ? "对客话术"
        : mode === "playbook"
          ? "门店玩法"
          : isFictional
            ? "虚构情景示例"
            : "教顾客懂行";

  const copyAndLog = text => copyContent(text, { seq }, tip);
  const publicCopy = mode === "knowledge" ? card.socialPost : card.shareTemplate;
  const auditButton = copyAuditEnabled && publicCopy && onFollowPick && (
    <button type="button" className="practice-link audit-trigger" disabled={busy}
      onClick={() => onFollowPick({mode:"sales_coach", query:"发布前检查，朋友圈：" + publicCopy})}>
      检查配文{!unlimitedConsults && " · 1 次咨询"}
    </button>
  );

  const triggerSpeak = (text, key) => {
    if (!text) return;
    if (onSpeak) {
      onSpeak(cleanSpokenWeb(text), key);
    } else {
      speakText(text);
    }
  };

  const postCopy = mode === "knowledge" && card.socialPost && (
    <div className="post-copy">
      {showGuide && <strong>推荐原文</strong>}
      <p className="da-say-text">{card.socialPost}</p>
      <div className="da-inline-tools">
        <button type="button" className="da-primary-btn da-compact-btn"
          onClick={() => copyAndLog(card.socialPost)}>
          <Copy size={14} /> 复制配文
        </button>
        {!showGuide && hasPoints && <button type="button" className="da-ghost-btn da-compact-btn"
          aria-expanded={pointsOpen} onClick={() => setPointsOpen(!pointsOpen)}>
          {pointsOpen ? "收起要点" : "查看要点"}
        </button>}
        {auditButton}
      </div>
    </div>
  );

  return (
    <article id={"consult-" + seq} className={"da-card da-mode-" + mode + (showGuide ? " show-guide" : "")}>
      {!card.practice && <header className="da-card-head">
        <div className="da-badges">
          <span className={"da-badge" + (isFictional ? " warn" : "")}>
            {badgeText}
          </span>
          {card.businessSkill?.badge && (
            <span className="da-badge biz">
              {card.businessSkill.badge}
            </span>
          )}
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
        <span className="da-free-tag">{card.replayedReply ? "回看下一句 · 不扣咨询次数 · " : card.consultUnits != null && (card.consultUnits ? "本次 1 次咨询 · " : card.clarification ? "补充情况不扣次数 · " : "不限次 · ")}0 制作积分</span>
      </header>}
      <h3 className="da-card-title">{card.headline || card.title}</h3>

      {card.practice && (
        <BusinessPractice unlimitedConsults={unlimitedConsults} card={card} seq={seq} busy={busy} workspace={workspace} todos={todos}
          onTodosChange={onTodosChange} onFollowPick={onFollowPick} copy={copyAndLog}
          onQuotaChange={onQuotaChange} auditEnabled={copyAuditEnabled} auditButton={auditButton}
          speak={triggerSpeak} speaking={speakingKey === "practice"} onMaterials={setShowMaterials}
          onUpdate={(next, op) => {
            if (op === "plan") {
              setCampaignOpen(false);
              setTimeWindow("");
              setSafetyConfirmed(!next.requiresSafetyCheck);
            }
            onPracticeChange(next);
          }}
        />
      )}
      {mode === "screenshot_reply" && (
        <div className="da-sales-body">
          {card.customerConcern && (
            <div className="da-detail-block">
              {!card.clarification && <b>从对话看到什么</b>}
              <p>{card.customerConcern}</p>
            </div>
          )}
          {card.diagnosis && (card.diagnosis.bottleneck || card.diagnosis.nextMove) && (
            <div className="da-biz-box">
              <div className="da-biz-head">
                <b>卡点判断</b>
                {card.diagnosis.stage && <span>{card.diagnosis.stage}</span>}
              </div>
              {card.diagnosis.bottleneck && <p><b>卡在哪：</b>{card.diagnosis.bottleneck}</p>}
              {card.diagnosis.nextMove && <p><b>下一步：</b>{card.diagnosis.nextMove}</p>}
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
                    onClick={() => copyAndLog(rep.text)}
                  >
                    <Copy size={14} /> 复制这句发微信
                  </button>
                  <button
                    type="button"
                    className="da-ghost-btn da-compact-btn"
                    onClick={() => triggerSpeak(rep.text, `card-rep-${idx}-${rep.style || ""}`)}
                  >
                    <Volume2 size={14} /> {speakingKey === `card-rep-${idx}-${rep.style || ""}` ? "停止" : "听一遍"}
                  </button>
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

      {mode === "sales_coach" && !card.practice && (
        <div className="da-sales-body">
          <div className="da-say-box">
            <div className="da-box-label">
              <MessageCircle size={13} />
              {card.businessAction?.internal ? "处理建议" : "可以这样说"}
            </div>
            <p className="da-say-text">{card.sayDirectly}</p>
            {!card.businessAction?.internal && <div className="da-inline-tools">
              <button
                type="button"
                className="da-primary-btn da-compact-btn"
                onClick={() => copyAndLog(card.sayDirectly)}
              >
                <Copy size={14} /> 复制这句话
              </button>
              <button
                type="button"
                className="da-ghost-btn da-compact-btn"
                onClick={() => triggerSpeak(card.sayDirectly, `card-say-${card.title || ""}`)}
              >
                <Volume2 size={14} /> {speakingKey === `card-say-${card.title || ""}` ? "停止" : "读给我听"}
              </button>
            </div>}
          </div>

          {follow && <section className="next-reply">
            <strong>顾客接下来怎么说？</strong>
            <div className="role-tabs">
              {card.nextReplies.map((item, i) => <button key={item.label} type="button"
                aria-pressed={branch === i} onClick={() => setBranch(i)}>{item.label}</button>)}
            </div>
            <p className="da-say-text">{follow.text}</p>
            <button type="button" className="da-ghost-btn da-compact-btn" onClick={() => copyContent(follow.text, { seq, part: "follow" }, tip)}>
              <Copy size={14}/> 复制下一句
            </button>
          </section>}
          {latest && mode === "sales_coach" && card.salesIndustry != null && !card.salesClosed && onFollowPick &&
            <CustomerFollowup key={seq} card={card} seq={seq} busy={busy} unlimited={unlimitedConsults} submit={onFollowPick} />}
          {card.drillPack && (
            <div className="da-biz-box">
              <div className="da-biz-head">
                <b>模拟顾客提问</b>
                <span>3 分钟对练</span>
              </div>
              {card.drillPack.customerLine && (
                <p className="da-drill-quote">“{card.drillPack.customerLine}”</p>
              )}
              {card.drillPack.wrongReply && (
                <p className="da-drill-wrong"><b>最容易说错：</b>{card.drillPack.wrongReply}</p>
              )}
              {Array.isArray(card.drillPack.drillChecklist) && card.drillPack.drillChecklist.length > 0 && (
                <div className="da-pm-list">
                  <b>通关 3 条标准：</b>
                  <ul>
                    {card.drillPack.drillChecklist.map((c, i) => <li key={i}>{c}</li>)}
                  </ul>
                </div>
              )}
              {onFollowPick && Array.isArray(card.drillPack.drillQuestions) && card.drillPack.drillQuestions.length > 0 && (
                <div className="da-next-picks">
                  {card.drillPack.drillQuestions.map((q, i) => (
                    <button
                      key={i}
                      type="button"
                      className="da-ghost-btn da-compact-btn"
                      disabled={busy}
                      onClick={() => onFollowPick(q)}
                    >
                      {q.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {card.businessDiagnosis && (
            <div className="da-biz-box">
              <div className="da-biz-head">
                <b>四环找卡点</b>
                <span>{card.businessDiagnosis.ringLabel}</span>
              </div>
              <p>{card.businessDiagnosis.summary}</p>
              {Array.isArray(card.businessDiagnosis.checkQuestions) && card.businessDiagnosis.checkQuestions.length > 0 && (
                <div className="da-pm-list">
                  <b>先自查 2 个小问题：</b>
                  <ul>
                    {card.businessDiagnosis.checkQuestions.map((q, i) => <li key={i}>{q}</li>)}
                  </ul>
                </div>
              )}
              {onFollowPick && Array.isArray(card.businessDiagnosis.nextPicks) && card.businessDiagnosis.nextPicks.length > 0 && (
                <div className="da-next-picks">
                  {card.businessDiagnosis.nextPicks.map((p, i) => (
                    <button
                      key={i}
                      type="button"
                      className="da-primary-btn da-compact-btn"
                      disabled={busy}
                      onClick={() => onFollowPick(p)}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {card.diagnosis && (card.diagnosis.bottleneck || card.diagnosis.nextMove) && (
            <div className="da-biz-box">
              <div className="da-biz-head">
                <b>生意卡点判断</b>
                {card.diagnosis.stage && <span>{card.diagnosis.stage}</span>}
              </div>
              {card.diagnosis.bottleneck && <p><b>卡在哪：</b>{card.diagnosis.bottleneck}</p>}
              {card.diagnosis.nextMove && <p><b>下一步：</b>{card.diagnosis.nextMove}</p>}
            </div>
          )}

          {Array.isArray(card.actionChecklist) && card.actionChecklist.length > 0 && (
            <div className="da-detail-block">
              <b>处理 3 步走</b>
              <ol className="da-steps">
                {card.actionChecklist.map((step, i) => (
                  <li key={i}>{step}</li>
                ))}
              </ol>
            </div>
          )}

          {Array.isArray(card.followUpCadence) && card.followUpCadence.length > 0 && (
            <div className="da-cadence-box">
              <div className="da-box-label">分节奏跟进建议</div>
              {card.followUpCadence.map((step, idx) => (
                <div key={idx} className="da-cadence-row">
                  <div className="da-cadence-time">{step.timing}</div>
                  <p className="da-cadence-text">{step.text}</p>
                  <button
                    type="button"
                    className="da-ghost-btn da-compact-btn"
                    onClick={() => copyAndLog(step.text)}
                  >
                    <Copy size={13} /> 复制这句
                  </button>
                </div>
              ))}
            </div>
          )}

          {Array.isArray(card.alliancePartners) && card.alliancePartners.length > 0 && (
            <div className="da-detail-block">
              <b>优先找这 3 类互补搭档</b>
              <div className="da-partner-chips">
                {card.alliancePartners.map((p, i) => (
                  <span key={i} className="da-partner-chip">{p}</span>
                ))}
              </div>
            </div>
          )}

          {Array.isArray(card.groupSchedule) && card.groupSchedule.length > 0 && (
            <div className="da-cadence-box">
              <div className="da-box-label">一周微信群 3 节奏</div>
              {card.groupSchedule.map((step, idx) => (
                <div key={idx} className="da-cadence-row">
                  <div className="da-cadence-time">{step.timing}</div>
                  <p className="da-cadence-text">{step.text}</p>
                  <button
                    type="button"
                    className="da-ghost-btn da-compact-btn"
                    onClick={() => copyAndLog(step.text)}
                  >
                    <Copy size={13} /> 复制这句发群里
                  </button>
                </div>
              ))}
            </div>
          )}

          {card.shareTemplate && (
            <div className="da-say-box da-share-tpl">
              <div className="da-box-label">{card.shareTemplateLabel || "替老客写好的转发推荐语"}</div>
              <p className="da-say-text">{card.shareTemplate}</p>
              <div className="da-inline-tools">
                <button
                  type="button"
                  className="da-ghost-btn da-compact-btn"
                  onClick={() => copyAndLog(card.shareTemplate)}
                >
                  <Copy size={14} /> 一键复制
                </button>
                {auditButton}
              </div>
            </div>
          )}

          {(card.followUp || card.whyExplain) && (
            <div className="da-fold-wrap">
              <button
                type="button"
                className="da-fold-toggle"
                aria-expanded={detailsOpen}
                onClick={() => setDetailsOpen((v) => !v)}
              >
                <span>{detailsOpen ? "收起回复思路" : "回复思路与追问"}</span>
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
          {!showGuide && postCopy}
          {card.storyKind && card.shopInsight && <div className="da-detail-block">
            <b>{card.derivedFrom && !card.discovery ? "从你确认过的做法里发现" : "顾客可能记住"}</b>
            <p>{card.shopInsight.focus}</p>
            {card.discovery && <small>还发现一条 · {card.discovery.focus}</small>}
            {card.shopInsight.reason && <small>你的考虑 · {card.shopInsight.reason}</small>}
            {card.storyKind === "event" && <p>{card.shopInsight.question}</p>}
            {card.receptionOnly && <small>只谈接待过程，不提供专业建议或效果承诺。</small>}
          </div>}
          {card.storyKind && card.shot && <div className="da-detail-block">
            <b>{card.storyKind === "event" ? "只讲这一次" : card.feedbackUsed ? "参考了已确认的匿名反馈" : "拍摄建议"}</b>
            <p>{card.shot}</p>
            {card.storyKind === "event" && <small>这条只写进对话。确认平时也做，才会用在以后选题里。</small>}
          </div>}
          {showGuide && hasPoints && pointsOpen && <strong>讲解要点</strong>}
          {hasPoints && (!card.socialPost || pointsOpen) && (
            <ul className="da-points">
              {card.keyPoints.map((pt, i) => <li key={i}>{pt}</li>)}
            </ul>
          )}
          {card.sourceCaption && card.sourceLink && (
            <p className="da-detail-block">
              <a href={card.sourceLink} target="_blank" rel="noreferrer">{card.sourceCaption} ↗</a>
            </p>
          )}

          {Array.isArray(card.photoPairing) && card.photoPairing.length > 0 && (
            <div className="da-fold-wrap">
              <button
                type="button"
                className="da-fold-toggle"
                aria-expanded={pairingOpen}
                onClick={() => setPairingOpen((v) => !v)}
              >
                <span>{pairingOpen && !showGuide ? "收起配图建议" : "配图建议"}</span>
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
          {showGuide && postCopy}
        </div>
      )}

      {mode === "playbook" && (
        <div className="da-playbook-body">
          {!card.practice && <>
          {card.highlight && (
            <div className="da-playbook-lead">
              <b>{card.businessAction ? "先做什么" : "怎么玩"}</b>
              <p>{card.highlight}</p>
            </div>
          )}
          {Array.isArray(card.steps) && card.steps.length > 0 && (
            <div className="da-detail-block">
              <b>具体怎么做</b>
              <ol className="da-steps">
                {card.steps.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ol>
            </div>
          )}
          {card.economicsCheck && (
            <div className={"da-biz-box da-econ-" + (card.economicsCheck.verdict || "need_inputs")}>
              <div className="da-biz-head">
                <b>盈亏底线算账</b>
                <span>{card.economicsCheck.verdictLabel}</span>
              </div>
              {Array.isArray(card.economicsCheck.metrics) && card.economicsCheck.metrics.length > 0 && (
                <div className="da-econ-metrics">
                  {card.economicsCheck.metrics.map((m, idx) => (
                    <div key={idx} className="da-econ-chip">
                      <span>{m.label}</span>
                      <strong>{m.value}</strong>
                    </div>
                  ))}
                </div>
              )}
              <p>{card.economicsCheck.summary}</p>
              {Array.isArray(card.economicsCheck.missingInputs) && card.economicsCheck.missingInputs.length > 0 && (
                <p className="da-econ-missing">
                  补报这些实数可算得更准：{card.economicsCheck.missingInputs.join("、")}
                </p>
              )}
            </div>
          )}
          {card.businessDiagnosis && (
            <div className="da-biz-box">
              <div className="da-biz-head">
                <b>四环找卡点</b>
                <span>{card.businessDiagnosis.ringLabel}</span>
              </div>
              <p>{card.businessDiagnosis.summary}</p>
              {Array.isArray(card.businessDiagnosis.checkQuestions) && card.businessDiagnosis.checkQuestions.length > 0 && (
                <div className="da-pm-list">
                  <b>先自查 2 个小问题：</b>
                  <ul>
                    {card.businessDiagnosis.checkQuestions.map((q, i) => <li key={i}>{q}</li>)}
                  </ul>
                </div>
              )}
              {onFollowPick && Array.isArray(card.businessDiagnosis.nextPicks) && card.businessDiagnosis.nextPicks.length > 0 && (
                <div className="da-next-picks">
                  {card.businessDiagnosis.nextPicks.map((p, i) => (
                    <button
                      key={i}
                      type="button"
                      className="da-primary-btn da-compact-btn"
                      disabled={busy}
                      onClick={() => onFollowPick(p)}
                    >
                      {p.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {Array.isArray(card.calendarPlan) && card.calendarPlan.length > 0 && (
            <div className="da-cadence-box">
              <div className="da-box-label">未来两周蓄水排期</div>
              {card.calendarPlan.map((step, idx) => (
                <div key={idx} className="da-cadence-row">
                  <div className="da-cadence-time">{step.window}</div>
                  <p className="da-cadence-text">{step.text}</p>
                </div>
              ))}
            </div>
          )}
          {card.postmortem && (
            <div className={"da-biz-box da-econ-" + (card.postmortem.verdict || "need_inputs")}>
              <div className="da-biz-head">
                <b>5 分钟实数复盘</b>
                <span>{card.postmortem.verdictLabel}</span>
              </div>
              {Array.isArray(card.postmortem.metrics) && card.postmortem.metrics.length > 0 && (
                <div className="da-econ-metrics">
                  {card.postmortem.metrics.map((m, idx) => (
                    <div key={idx} className="da-econ-chip">
                      <span>{m.label}</span>
                      <strong>{m.value}</strong>
                    </div>
                  ))}
                </div>
              )}
              <p>{card.postmortem.summary}</p>
              {Array.isArray(card.postmortem.keepActions) && card.postmortem.keepActions.length > 0 && (
                <div className="da-pm-list">
                  <b>下轮保留：</b>
                  <ul>
                    {card.postmortem.keepActions.map((x, i) => <li key={i}>{x}</li>)}
                  </ul>
                </div>
              )}
              {Array.isArray(card.postmortem.adjustActions) && card.postmortem.adjustActions.length > 0 && (
                <div className="da-pm-list">
                  <b>下轮调整：</b>
                  <ul>
                    {card.postmortem.adjustActions.map((x, i) => <li key={i}>{x}</li>)}
                  </ul>
                </div>
              )}
              {Array.isArray(card.postmortem.missingInputs) && card.postmortem.missingInputs.length > 0 && (
                <p className="da-econ-missing">
                  补报这些实数可算得更准：{card.postmortem.missingInputs.join("、")}
                </p>
              )}
              {card.memoryCandidateId && (
                <p className="da-pm-mem-hint">
                  已为你提炼 1 条复盘经验候选，可在对话上方点「记住」存入长期记忆。
                </p>
              )}
            </div>
          )}
          {Array.isArray(card.alliancePartners) && card.alliancePartners.length > 0 && (
            <div className="da-detail-block">
              <b>优先找这 3 类互补搭档</b>
              <div className="da-partner-chips">
                {card.alliancePartners.map((p, i) => (
                  <span key={i} className="da-partner-chip">{p}</span>
                ))}
              </div>
            </div>
          )}
          {Array.isArray(card.groupSchedule) && card.groupSchedule.length > 0 && (
            <div className="da-cadence-box">
              <div className="da-box-label">一周微信群 3 节奏</div>
              {card.groupSchedule.map((step, idx) => (
                <div key={idx} className="da-cadence-row">
                  <div className="da-cadence-time">{step.timing}</div>
                  <p className="da-cadence-text">{step.text}</p>
                  <button
                    type="button"
                    className="da-ghost-btn da-compact-btn"
                    onClick={() => copyAndLog(step.text)}
                  >
                    <Copy size={13} /> 复制这句发群里
                  </button>
                </div>
              ))}
            </div>
          )}
          {card.shareTemplate && (
            <div className="da-say-box da-share-tpl">
              <div className="da-box-label">{card.shareTemplateLabel || "替老客写好的转发推荐语（发给老客直接转）"}</div>
              <p className="da-say-text">{card.shareTemplate}</p>
              <div className="da-inline-tools">
                <button
                  type="button"
                  className="da-ghost-btn da-compact-btn"
                  onClick={() => copyAndLog(card.shareTemplate)}
                >
                  <Copy size={14} /> 一键复制
                </button>
                {auditButton}
              </div>
            </div>
          )}
          {card.costEstimate && (
            <div className="da-detail-block">
              <b>大概花多少钱</b>
              <p>{card.costEstimate}</p>
            </div>
          )}
          {card.safetyAndCompliance && (
            <div className="da-caution-box">
              <AlertTriangle size={13} />
              <span>
                {/^(?:【|提前注意)/.test(card.safetyAndCompliance)
                  ? card.safetyAndCompliance
                  : `提前注意：${card.safetyAndCompliance}`}
              </span>
            </div>
          )}

          </>}
          {onConfirmCampaign && (!card.practice || showMaterials) && Array.isArray(card.selectableMaterials) && (
            <div className="da-campaign-box">
              {!campaignOpen ? (
                <button
                  type="button"
                  className={card.practice ? "practice-link" : "da-primary-btn"}
                  disabled={busy}
                  onClick={() => setCampaignOpen(true)}
                >
                  {card.practice ? "做活动物料" : <><Check size={14} /> 选规则和物料</>}
                </button>
              ) : (
                <div className="da-campaign-form">
                  <div className="da-box-label">活动规则</div>
                  <input
                    className="da-text-input"
                    maxLength={100}
                    placeholder={card.ruleDefaults?.discountCap || "最多优惠多少（必填）"}
                    value={discountCap}
                    onChange={(e) => setDiscountCap(e.target.value)}
                  />
                  <div className="da-compact-inputs">
                    <input
                      className="da-text-input"
                      maxLength={100}
                      placeholder={card.ruleDefaults?.timeWindow || "什么时候能参加（必填）"}
                      value={timeWindow}
                      onChange={(e) => setTimeWindow(e.target.value)}
                    />
                    <input
                      className="da-text-input"
                      maxLength={100}
                      placeholder={card.ruleDefaults?.participationLimit || "每人/每桌限几次"}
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
                    选择物料 · 仅制作所选项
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

      {card.businessAction && (
        <BusinessAction unlimitedConsults={unlimitedConsults} card={card} busy={busy} onFollowPick={onFollowPick}
          onPhoto={onBusinessPhoto} copy={copyAndLog} todos={todos} onChange={onTodosChange} />
      )}

      {risk !== "L1" && card.complianceNotice && (
        <footer className="da-card-note">{card.complianceNotice}</footer>
      )}

      {(canRewrite || canConvert) && (
        <div className="da-next-tools">
          {canRewrite && <button type="button" aria-expanded={tools === "rewrite"} onClick={() => toggleTools("rewrite")}>
            换个说法 <ChevronDown size={15} />
          </button>}
          {canConvert && <button type="button" aria-expanded={tools === "convert"} onClick={() => toggleTools("convert")}>
            {mode === "knowledge" ? "做图、视频与文案" : "更多用途"} <ChevronDown size={15} />
          </button>}
        </div>
      )}
      {canRewrite && tools === "rewrite" && (
        <div className="da-tweak-bar" ref={toolPanel}>
          {!unlimitedConsults && <span>每次改写用 1 次咨询</span>}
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

      {canConvert && tools === "convert" && (
        <div className="da-convert-bar" ref={toolPanel}>
          {card.convertGroups && <div className="role-tabs" aria-label="选择用途">
            {card.convertGroups.map((g, i) => <button type="button" key={g.label} aria-pressed={group === i}
              onClick={() => setGroup(i)}>{g.label}</button>)}
          </div>}
          <div className="da-convert-btns">
            {(card.convertGroups?.[group]?.actions || card.convertActions).map((act) => (
              <button
                key={act.kind}
                type="button"
                className="pa-inline-chip"
                disabled={busy}
                onClick={() => onConvert(card, act.kind)}
              >
                {act.label}{act.consultUnits && !unlimitedConsults ? " · 1 次咨询" : ""}
              </button>
            ))}
          </div>
        </div>
      )}
      {!card.practice && <Dislike seq={seq} title={card.title || card.headline || "助理回复"} />}
    </article>
  );
}

const KC_THEMES = [
  { id: "illustration", label: "手绘漫画" },
  { id: "photo", label: "清新生活感" },
  { id: "film", label: "干净胶片感" },
];
const KC_FORMATS = [
  { id: "story_single", label: "剧情科普单图" },
  { id: "story_comic", label: "四格小故事" },
  { id: "story_series", label: "3张连环故事图" },
  { id: "story_contrast", label: "反差对比剧情图" },
  { id: "story_dialogue", label: "门店对话小剧场" },
];
const KC_FORMAT_ALIASES = {
  knowledge_card: "story_single",
  knowledge_diagram: "story_single",
  knowledge_comic: "story_comic",
  knowledge_series: "story_series",
  knowledge_blueprint: "story_contrast",
};
const KC_THEME_ALIASES = {
  paper: "illustration",
  minimal: "illustration",
  swiss: "illustration",
  warm: "film",
  slate: "photo",
  blueprint: "photo",
};

// Reuse a conversion key if the server finished but its response was lost.
export function useConsultConversion(makeKey) {
  const pending = useRef(null);
  return async (payload) => {
    const signature = JSON.stringify(payload);
    if (pending.current?.signature !== signature)
      pending.current = { signature, requestKey: makeKey() };
    const { requestKey } = pending.current;
    const result = await api("/agent/consult/convert", "POST", { ...payload, requestKey });
    pending.current = null;
    return result;
  };
}

export function KnowledgeQuote({ turn, latest, busy, run, onResult }) {
  const q = turn.quote;
  const card = useRef(null);
  useEffect(() => {
    if (latest && (q.status === "quoted" || q.status === "failed"))
      card.current?.scrollIntoView({ block: "nearest" });
  }, [latest, q.quoteId, q.status]);
  const [acting, setActing] = useState("");
  const decide = (action) => run("send", async () => {
    setActing(action);
    try {
      const result = await api(`/agent/knowledge-images/${q.id}/${action}`, "POST", {
        quoteId: q.quoteId,
        confirmedCost: q.cost,
        requestKey: q.requestKey,
      });
      await onResult(result);
    } finally {
      setActing("");
    }
  });
  const quoted = q.status === "quoted";
  const price = q.cost ? `${q.cost} 积分` : "免费";
  return (
    <article ref={card} className="da-card da-image-quote" aria-live="polite">
      <header className="da-card-head">
        <span className="da-badge">{q.formatLabel}</span>
        <span>{q.styleLabel} · {q.count} 张</span>
      </header>
      <h3 className="da-card-title">{q.headline}</h3>
      {quoted ? (
        <>
          {q.notice && <div className="da-caution-box">{q.notice}</div>}
          <div className="da-card-head">
            <strong>合计 {price}</strong>
            <span>交付后结算，失败不扣分</span>
          </div>
          <div className="da-inline-tools">
            <button type="button" className="da-primary-btn" disabled={busy || !!acting} onClick={() => decide("approve")}>
              {acting === "approve" ? "正在制作…" : `确认制作 · ${price}`}
            </button>
            <button type="button" className="da-mini-btn" disabled={busy || !!acting} onClick={() => decide("cancel")}>取消制作</button>
          </div>
        </>
      ) : (
        <>
          <div>{turn.text}</div>
          {q.status === "failed" && <button type="button" className="da-mini-btn" disabled={busy || !!acting}
            onClick={() => decide("retry")}>重新报价</button>}
        </>
      )}
    </article>
  );
}

export function KnowledgeCardResult({ knowledgeCard, busy, modelVisualCost = 0, onRestyle, seq, tip }) {
  const [pageIdx, setPageIdx] = useState(0);
  if (!knowledgeCard) return null;
  const pages = Array.isArray(knowledgeCard.pages) && knowledgeCard.pages.length > 0 ? knowledgeCard.pages : null;
  const current = pages ? pages[Math.min(pageIdx, pages.length - 1)] : knowledgeCard;
  const rawFormat = knowledgeCard.format || "story_single";
  const currentFormat = KC_FORMAT_ALIASES[rawFormat] || rawFormat;
  const rawTheme = knowledgeCard.theme || "illustration";
  const currentTheme = KC_THEME_ALIASES[rawTheme] || rawTheme;
  const cardCost = Number(knowledgeCard.cost || 0);
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Sparkles size={11} /> {knowledgeCard.formatLabel || "剧情科普单图"} · {knowledgeCard.sourceLabel || "3:4 朋友圈图"}
        </span>
        <span className="da-free-tag">{cardCost > 0 ? `${cardCost} 积分` : "免费"}</span>
      </header>
      <h3 className="da-card-title">{knowledgeCard.headline}</h3>
      {pages && pages.length > 1 && (
        <div className="da-pill-row" role="tablist" aria-label="连环故事幕次">
          {pages.map((p, idx) => (
            <button
              key={p.id || idx}
              type="button"
              role="tab"
              aria-selected={Math.min(pageIdx, pages.length - 1) === idx}
              className={"da-choice-pill" + (Math.min(pageIdx, pages.length - 1) === idx ? " active" : "")}
              onClick={() => setPageIdx(idx)}
            >
              0{p.index || idx + 1} {p.label || `第 ${idx + 1} 张`}
            </button>
          ))}
        </div>
      )}
      <div className="da-mat-preview-wrap">
        <img
          src={current.imageUrl}
          alt={current.headline || knowledgeCard.headline}
          className="da-mat-preview"
        />
        <div className="da-mat-meta">
          {onRestyle && knowledgeCard.sourceCard && (
            <>
              <div className="da-pill-row" aria-label="切换故事玩法">
                {KC_FORMATS.map((fmt) => {
                  const fmtCost = Number(modelVisualCost || 0);
                  return (
                    <button
                      key={fmt.id}
                      type="button"
                      disabled={busy}
                      className={"da-choice-pill" + (currentFormat === fmt.id ? " active" : "")}
                      onClick={() => {
                        setPageIdx(0);
                        onRestyle(knowledgeCard.sourceCard, "", fmt.id);
                      }}
                    >
                      {fmt.label}{fmtCost > 0 ? ` · ${fmtCost}分` : " · 免费"}
                    </button>
                  );
                })}
              </div>
              {modelVisualCost > 0 && <span className="da-box-label">换画风需重新确认 · {modelVisualCost} 积分</span>}
              <div className="da-pill-row" aria-label="切换画风">
                {KC_THEMES.map((th) => (
                  <button
                    key={th.id}
                    type="button"
                    disabled={busy}
                    className={
                      "da-choice-pill" + (currentTheme === th.id ? " active" : "")
                    }
                    onClick={() => {
                      setPageIdx(0);
                      onRestyle(knowledgeCard.sourceCard, th.id, currentFormat);
                    }}
                  >
                    {th.label}
                  </button>
                ))}
              </div>
            </>
          )}
          <div className="da-inline-tools">
            <a
              className="da-primary-btn"
              href={current.imageUrl}
              download
              onClick={e => saveContent(e, { seq })}
            >
              <Download size={14} /> {pages ? `保存第 ${current.index || 1} 张` : "保存图片"}
            </a>
            {knowledgeCard.socialPost && (
              <button
                type="button"
                className="da-ghost-btn da-compact-btn"
                onClick={() => {
                  copyContent(knowledgeCard.socialPost, { seq }, tip);
                }}
              >
                <Copy size={14} /> 复制配文
              </button>
            )}
            {(current.svgUrl || current.drawingUrl) && (
              <details className="da-pro-exports">
                <summary>更多专业格式</summary>
                <div className="da-pro-exports-row">
                  {current.svgUrl && <a className="da-ghost-btn da-compact-btn" href={current.svgUrl} download onClick={e => saveContent(e, { seq })}>下载 SVG</a>}
                  {current.drawingUrl && <a className="da-ghost-btn da-compact-btn" href={current.drawingUrl} download onClick={e => saveContent(e, { seq })}>下载白板源稿</a>}
                </div>
              </details>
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
      <Dislike seq={seq} page={pages ? pageIdx + 1 : undefined} title={current.headline || knowledgeCard.headline || "科普图"} />
    </article>
  );
}

export function ContentPlanCard({
  plan,
  busy,
  onItemAction,
  creditGuide,
  copyAuditEnabled,
  unlimitedConsults,
  onAudit,
  onPollPlan,
  seq,
  tip,
}) {
  const [selectedDay, setSelectedDay] = useState(0);
  const [editingIdx, setEditingIdx] = useState(-1);
  const [draftText, setDraftText] = useState("");
  useEffect(() => {
    if (!plan?.enriching || !onPollPlan) return;
    const timer = setInterval(() => onPollPlan(plan.id), 3000);
    return () => clearInterval(timer);
  }, [plan?.id, plan?.enriching, onPollPlan]);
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
        {plan.enriching && (
          <span className="da-free-tag">前几天已可用 · 其余天数正在后台精修…</span>
        )}
      </header>
      <h3 className="da-card-title">{plan.title}</h3>
      <div className="da-plan-list">
        {(plan.items || []).map((item, idx) => {
          const postText = item.socialPost || item.brief || item.title || "";
          const isEditing = editingIdx === idx;
          return (
          <div key={item.day + "-" + idx} className={"da-plan-item status-" + (item.status || "planned")}>
            <button
              type="button"
              className="da-plan-toggle"
              aria-expanded={selectedDay === idx}
              disabled={busy}
              onClick={(e) => {
                const node = e.currentTarget;
                const next = selectedDay === idx ? -1 : idx;
                setSelectedDay(next);
                if (next !== idx) setEditingIdx(-1);
                if (next >= 0)
                  requestAnimationFrame(() => node.parentElement?.scrollIntoView({ block: "nearest" }));
              }}
            >
              <span className="da-plan-item-top">
                <span className="da-day-pill">第 {item.day} 天</span>
                <span className="da-angle-tag">{item.angle}</span>
                {item.published && (
                  <span className="da-status-done">
                    <Check size={11} /> 已发
                  </span>
                )}
                {item.edited && <span className="da-angle-tag">已改</span>}
                {item.status === "converted" && (
                  <span className="da-status-done">
                    <Check size={11} /> 已转制作
                  </span>
                )}
                {item.status === "skipped" && <span className="da-status-skip">已跳过</span>}
              </span>
              <span className="da-plan-item-title">{item.title}</span>
              <ChevronDown size={16} />
            </button>
            {selectedDay === idx && isEditing && (
              <div className="da-plan-edit-box">
                <textarea
                  className="da-plan-edit-input"
                  rows={4}
                  maxLength={1200}
                  aria-label={`编辑第 ${item.day} 天文案`}
                  value={draftText}
                  onChange={(e) => setDraftText(e.target.value)}
                  disabled={busy}
                />
                <div className="da-plan-actions">
                  <button
                    type="button"
                    className="da-mini-btn primary"
                    disabled={busy || !draftText.trim()}
                    onClick={async () => {
                      await onItemAction(plan.id, idx, "edit", { text: draftText.trim() });
                      setEditingIdx(-1);
                    }}
                  >
                    保存修改
                  </button>
                  <button
                    type="button"
                    className="da-mini-btn muted"
                    disabled={busy}
                    onClick={() => setEditingIdx(-1)}
                  >
                    取消
                  </button>
                </div>
              </div>
            )}
            {selectedDay === idx && !isEditing && postText && postText !== item.title && (
              <div className="da-plan-item-brief">{postText}</div>
            )}
            {selectedDay === idx && item.strategyHint && <div className="da-plan-photo-tip">{item.strategyHint}</div>}
            {selectedDay === idx && item.reviewHint && <div className="da-plan-photo-tip">{item.reviewHint}</div>}
            {selectedDay === idx && item.photoTip && (
              <div className="da-plan-photo-tip">📷 配图建议：{item.photoTip}</div>
            )}
            {selectedDay === idx && item.status !== "skipped" && !isEditing && (
              <div className="da-plan-actions">
                {postText && (
                  <button
                    type="button"
                    className="da-mini-btn primary"
                    disabled={busy}
                    onClick={() => copyContent(postText, { seq, planId: plan.id, day: item.day }, tip)}
                  >
                    <Copy size={11} /> 复制配文
                  </button>
                )}
                <button
                  type="button"
                  className="da-mini-btn"
                  disabled={busy}
                  onClick={() => {
                    setDraftText(postText);
                    setEditingIdx(idx);
                  }}
                >
                  <PenLine size={11} /> 改一改
                </button>
                <button
                  type="button"
                  className={"da-mini-btn" + (item.published ? " primary" : "")}
                  aria-pressed={!!item.published}
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "publish", { published: !item.published })}
                >
                  {item.published && <Check size={11} />} {item.published ? "已发" : "标为已发"}
                </button>
                {copyAuditEnabled && onAudit && postText && (
                  <button
                    type="button"
                    className="da-mini-btn"
                    disabled={busy}
                    onClick={() => onAudit(postText)}
                  >
                    检查配文{!unlimitedConsults && " · 1次"}
                  </button>
                )}
              </div>
            )}
            {selectedDay === idx && item.itemKey && item.dimension === "做法" && !item.alsoRef && item.status !== "skipped" && (
              <>
                <div className="da-plan-photo-tip">发后反馈 · 下次排题会参考，再点可取消</div>
                <div className="da-plan-actions" role="group" aria-label="发后反馈">
                  {["没回应", "有人问", "到店", "成交"].map(value => {
                    const selected = item.outcome?.value === value;
                    return (
                      <button type="button" key={value} aria-pressed={selected} disabled={busy}
                        className={"da-mini-btn" + (selected ? " primary" : "")}
                        onClick={() => onItemAction(plan.id, idx, "feedback", {
                          itemKey: item.itemKey, outcome: selected ? "" : value,
                        })}>
                        {selected && <Check size={12} />}{value}
                      </button>
                    );
                  })}
                </div>
              </>
            )}
            {selectedDay === idx && item.status !== "skipped" && (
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
                  做图 · {posterCost ? posterCost + "积分" : "免费"}
                </button>
                <button
                  type="button"
                  className="da-mini-btn"
                  disabled={busy}
                  onClick={() => onItemAction(plan.id, idx, "convert", "video")}
                >
                  短片 · {videoCost ? videoCost + "积分" : "免费"}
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
          );
        })}
      </div>
    </article>
  );
}

const DEFAULT_MAT_STYLES = [
  { id: "editorial", label: "高级质感风" },
  { id: "promo_bright", label: "醒目促销风" },
  { id: "clean_paper", label: "干净纸感风" },
];

export function MaterialQuoteCard({ quoteData, busy, onProduce, onRestyle, onEdit }) {
  if (!quoteData) return null;
  const pf = quoteData.preflight || {};
  const styles = quoteData.styles || pf.styles || DEFAULT_MAT_STYLES;
  const activeStyle = pf.style || "editorial";
  return (
    <article className="da-card da-material-card">
      <header className="da-card-head">
        <span className="da-badge">
          <Ruler size={11} /> {quoteData.spec?.shortName || shortNames[pf.kind] || pf.specName}
        </span>
        <span className="da-free-tag">
          {pf.widthMm}×{pf.heightMm}mm · 预览免费
        </span>
      </header>
      <h3 className="da-card-title">{pf.title}</h3>
      {pf.sourceLabel && <small className="visual-credit">{pf.sourceLabel}</small>}
      {quoteData.previewDataUrl && (
        <div className="da-quote-preview-box">
          <img
            src={quoteData.previewDataUrl}
            alt="线下物料样稿预览"
            className="da-mat-preview"
          />
          {pf.kind !== "floor_sticker" && onRestyle && (
            <div className="da-style-switch">
              <span className="da-box-label">样稿风格</span>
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
        {onEdit && <button type="button" className="da-ghost-btn" disabled={busy} onClick={() => onEdit(quoteData)}>修改文案</button>}
        {pf.imageResolutionOk === false && onRestyle && (
          <button type="button" className="da-ghost-btn" disabled={busy}
            onClick={() => onRestyle({...quoteData, params:{...(quoteData.params || pf), asset:""}}, pf.style)}>
            移除原图重新预览
          </button>
        )}
        <button
          type="button"
          className="da-primary-btn"
          disabled={busy || pf.imageResolutionOk === false}
          onClick={() => onProduce(quoteData)}
        >
          <FileText size={14} /> 导出印刷 PDF · {quoteData.cost} 积分
        </button>
      </div>
    </article>
  );
}

export function MaterialResultCard({ material, seq }) {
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
          {r.sourceLabel && <span className="da-badge subtle">{r.sourceLabel}</span>}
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
              onClick={e => saveContent(e, { seq })}
            >
              <Download size={14} /> 下载印刷 PDF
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
      <Dislike seq={seq} title={material.title || "线下物料"} />
    </article>
  );
}

function fmtCm(mm) {
  if (!mm) return "";
  return mm >= 1000 ? `${Number((mm / 1000).toFixed(3))}米` : `${Number((mm / 10).toFixed(2))}厘米`;
}

const shortNames = {
  x_stand: "X 展架", rollup: "易拉宝", board: "门口展板", table_card: "桌牌",
  menu: "菜单 / 价目表", coupon: "优惠券", flyer: "传单", business_card: "名片",
  shelf_tag: "价签", insert_card: "随单卡", wall_sticker: "墙贴", floor_sticker: "跳远地贴",
};

// Cached servers without draft support still get editable, price-free copy.
function fallbackDrafts(kind, profile) {
  const name = profile?.name || "欢迎到店咨询";
  const subject = profile?.product || profile?.industry || "";
  const intro = [name, subject].filter(Boolean).join(" · ").slice(0, 80);
  const [title, alternate, details] = {
    table_card: ["不知道怎么选？", "有问题，随时问", "告诉我们你的喜好，帮你一起选"],
    menu: ["店内价目表", "可选项目", [subject, "具体价格请向店员确认"].filter(Boolean).join("\n")],
    shelf_tag: [subject.slice(0, 40) || "商品信息", "选购参考", "规格与价格请询店员"],
    coupon: ["到店优惠券", "到店礼遇", "结账前请出示本券，使用条件请向店员确认"],
    insert_card: ["谢谢你的选择", "有问题，随时联系", "请核对商品和数量，如有疑问请保留订单信息"],
    business_card: [name.slice(0, 40), "保持联系", "说说你的需要，一起想办法"],
    floor_sticker: ["立定跳远挑战", "看看你能跳多远", "请等落地区域空出后再起跳"],
  }[kind] || ["进来看看，慢慢选", "第一次来，怎么选？", "说说你想找什么、预算是多少\n我们帮你比较一下，再决定也不迟"];
  return [title, alternate].map(text => ({
    title: text, subtitle: kind === "floor_sticker" ? "从起跳线开始测量" : intro, details,
  }));
}

export async function loadMaterialBuilder(data, kind, quote) {
  const res = await api("/agent/materials/specs");
  if (res.workspace && data.workspace !== res.workspace) throw new Error("工作区已切换，请刷新后重试。");
  if (!res.specs?.length) throw new Error("暂无可用物料，请稍后再试。");
  const initialKind = quote?.spec?.kind || quote?.preflight?.kind || kind || res.specs[0].kind;
  if (quote && !res.specs.some(s => s.kind === initialKind)) throw new Error("这款物料已下架，请重新选择。");
  const specs = res.specs.map(s => s.drafts?.length ? s : {
    ...s, shortName: shortNames[s.kind] || s.name, drafts: fallbackDrafts(s.kind, data.profile),
    legacy: true,
  });
  return { specs, initialKind, initialParams: quote?.params || quote?.preflight };
}

function materialForm(spec, params) {
  const versions = spec.drafts.slice();
  if (params) versions.unshift({ title: params.title, subtitle: params.subtitle || "", details: params.details || "" });
  return {
    versions, index: 0, widthMm: params?.widthMm ?? spec.widthMm, heightMm: params?.heightMm ?? spec.heightMm,
    style: params?.style || "editorial", qrUrl: params?.qrUrl || "", qrAsset: params?.qrAsset || "",
    qrHint: "", asset: params?.asset || "", assetMode: params?.assetMode || "original", bleedMm: params?.bleedMm,
    tiers: params?.tiers || (spec.legacy && spec.kind === "floor_sticker" ?
      [1.5, 1.8, 2].map(meters => ({meters, label: meters + "m"})) : undefined),
  };
}

export function MaterialBuilderForm({
  specs, placements = [], initialKind, initialParams, assets = [], busy, error, onQuote, onQuickPoster, onUploadQr,
}) {
  const [specKind, setSpecKind] = useState(() => specs.find(s => s.kind === initialKind)?.kind || specs[0].kind);
  const [forms, setForms] = useState(() => Object.fromEntries(
    specs.map(s => [s.kind, materialForm(s, s.kind === initialKind ? initialParams : null)]),
  ));
  const [extras, setExtras] = useState(false);
  const [customSizeOpen, setCustomSizeOpen] = useState(false);
  const [qrUrlOpen, setQrUrlOpen] = useState(!!initialParams?.qrUrl);
  const [qrBusy, setQrBusy] = useState(false);
  const qrFileRef = useRef(null);
  const photoInput = useRef(null);
  const [uploads, setUploads] = useState([]);
  const [addingPhoto, setAddingPhoto] = useState(false);
  const activeSpec = specs.find(s => s.kind === specKind);
  const activePlace = placements.find(p => p.kinds.includes(specKind));
  const subSpecs = activePlace ? activePlace.kinds.map(k => specs.find(s => s.kind === k)).filter(Boolean) : specs;
  const floor = specKind === "floor_sticker";
  const form = forms[specKind];
  const { widthMm, heightMm, style, qrUrl, qrAsset, qrHint, asset, index, versions } = form;
  const copy = versions[index];
  const [suggesting, setSuggesting] = useState(false);
  const suggestHeadline = async () => {
    setSuggesting(true);
    try {
      const next = await api("/agent/materials/suggest", "POST", {
        specKind, title: copy.title, subtitle: copy.subtitle, details: copy.details,
      });
      setForms(current => {
        const saved = current[specKind];
        if (saved !== form) return current;
        const drafts = versions.map((v, i) => i === index ? {...v, style} : v);
        drafts.push({...copy, title: next.title, style: next.style});
        return {...current, [specKind]: {...saved, index: drafts.length - 1, versions: drafts, style: next.style, draftError: ""}};
      });
    } catch (err) {
      update({draftError: err.message || "拟稿未完成，已保留原稿。"});
    } finally { setSuggesting(false); }
  };
  const update = patch => setForms(current => ({
    ...current, [specKind]: { ...current[specKind], ...patch },
  }));
  const changeCopy = (field, value) => update({
    versions: versions.map((v, i) => i === index ? {...v, [field]: value} : v),
  });
  const pickSpec = kind => {
    if (!forms[kind] || kind === specKind) return;
    setSpecKind(kind);
    setCustomSizeOpen(false);
    setQrUrlOpen(!!forms[kind].qrUrl);
    setExtras(false);
  };
  const pickPlacement = id => {
    const place = placements.find(p => p.id === id);
    if (id === "phone") return onQuickPoster?.();
    if (place) pickSpec(place.specKind);
  };
  const photos = [...uploads.filter(u => !assets.some(a => a.id === u.id)), ...assets];
  const selected = photos.find(a => a.id === asset);
  const addPhoto = async e => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setAddingPhoto(true);
    try {
      const upload = new FormData();
      upload.append("image", file);
      const photo = await api("/assets", "POST", upload);
      setUploads(rows => [photo, ...rows]);
      update({asset: photo.id, assetMode: "original", photoError: ""});
    } catch (err) {
      update({photoError: err.message || "原图上传失败，请重试。"});
    } finally {
      setAddingPhoto(false);
    }
  };
  const handleQrFile = async e => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !onUploadQr) return;
    setQrBusy(true);
    try {
      const res = await onUploadQr(file);
      update({
        qrUrl: res?.decoded ? res.url || "" : "", qrAsset: res?.asset || "",
        qrHint: res?.message || (res?.decoded ? "已识别二维码" : "已保存二维码截图"),
      });
    } catch (err) {
      update({ qrHint: err?.message || "二维码读取失败，请换一张清晰截图" });
    } finally {
      setQrBusy(false);
    }
  };
  const minHeight = activeSpec.minHeightMm || 100;
  const sizeInvalid = widthMm < 80 || widthMm > 3000 || heightMm < minHeight || heightMm > 5000;
  const preview = () => onQuote({
    specKind, widthMm, heightMm, style, title: copy.title.trim(),
    subtitle: copy.subtitle.trim(), details: copy.details.trim(),
    qrUrl: floor ? "" : qrUrl.trim(), qrAsset: floor ? "" : qrAsset, asset: floor ? "" : asset,
    assetMode: form.assetMode, bleedMm: form.bleedMm, tiers: form.tiers, openChat: true,
  });
  return (
    <div className="material-simple">
      <div className="material-scroll agent-fields">
        {placements.length > 0 && (
          <label className="material-place">
            用在哪里
            <select value={activePlace?.id || ""} disabled={busy || qrBusy} onChange={e => pickPlacement(e.target.value)}>
              {placements.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </label>
        )}
        {subSpecs.length > 1 && (
          <div className="da-pill-row material-types" role="group" aria-label="选择物料">
            {subSpecs.map(s => (
              <button key={s.kind} type="button" disabled={busy || qrBusy} aria-pressed={specKind === s.kind}
                className={"da-choice-pill" + (specKind === s.kind ? " active" : "")}
                onClick={() => pickSpec(s.kind)}>{s.shortName || s.name}</button>
            ))}
          </div>
        )}
        <div className="da-spec-summary">
          <span>宽 {fmtCm(widthMm) || "—"} × 高 {fmtCm(heightMm) || "—"}</span>
          <button type="button" className="da-link-muted" aria-expanded={customSizeOpen}
            onClick={() => setCustomSizeOpen(!customSizeOpen)}>{customSizeOpen ? "收起尺寸" : "改尺寸"}</button>
        </div>
        {customSizeOpen && (
          <div className="da-dim-row">
            <label>宽度（毫米）<input type="number" min={80} max={3000} value={widthMm || ""}
              onChange={e => update({widthMm: Number(e.target.value)})}/></label>
            <label>高度（毫米）<input type="number" min={minHeight} max={5000} value={heightMm || ""}
              onChange={e => update({heightMm: Number(e.target.value)})}/></label>
          </div>
        )}
        <div className="material-draft-bar">
          <span><Sparkles size={15} />{initialParams && specKind === initialKind && !index ? "原稿可直接修改" : "搭两把手拟稿，可直接修改"}</span>
          {activeSpec.canSuggest && <button type="button" disabled={busy || suggesting} onClick={suggestHeadline}>
            {suggesting ? "拟稿中…" : "AI 拟标题和配色"}
          </button>}
          {versions.length > 1 && <button type="button" disabled={busy || suggesting}
            onClick={() => {
              const next = (index + 1) % versions.length;
              update({index: next, style: versions[next].style || style, draftError: "",
                versions: versions.map((v, i) => i === index ? {...v, style} : v)});
            }}>
            <RefreshCw size={13}/>{index + 1 === versions.length ? "回到首稿" : "换一版"}
          </button>}
        </div>
        {form.draftError && <span role="alert" className="material-note">{form.draftError}</span>}
        <label className="material-line">主标题
          <input maxLength={40} value={copy.title} onChange={e => changeCopy("title", e.target.value)} />
        </label>
        <label className="material-line">副标题
          <input maxLength={80} placeholder="选填" value={copy.subtitle} onChange={e => changeCopy("subtitle", e.target.value)} />
        </label>
        <label className="material-line material-body">正文
          <textarea rows={3} maxLength={240} placeholder="价格、说明或规则，每行一项" value={copy.details}
            onChange={e => changeCopy("details", e.target.value)} />
        </label>
        {activeSpec.draftNote && <span className="material-note">{activeSpec.draftNote}</span>}
        {!floor && (
          <>
            <div className="da-inline-tools">
              <input type="file" accept="image/jpeg,image/png,image/webp" ref={photoInput} hidden onChange={addPhoto} />
              <button type="button" className="da-link-muted" disabled={busy || addingPhoto} onClick={() => photoInput.current?.click()}>
                {addingPhoto ? "上传中…" : asset ? "更换原图" : "添加本店原图"}
              </button>
              {asset && <button type="button" className="da-link-muted" disabled={addingPhoto || busy}
                onClick={() => update({asset:"", assetMode:"original", photoError:""})}>移除</button>}
            </div>
            {form.photoError && <div role="alert">{form.photoError}</div>}
            {asset && <div className="print-source">
              {selected && <img src={form.assetMode === "cutout" ? selected.url : selected.original} alt={selected.name} />}
              {selected?.file === "subject.png" ?
                <label><input type="checkbox" checked={form.assetMode === "cutout"}
                  onChange={e => update({assetMode:e.target.checked ? "cutout" : "original"})} /> 使用抠图</label>
                : <small>{form.assetMode === "cutout" ? "原图抠图" : "商家原图"}</small>}
            </div>}
            <button type="button" className="da-link-muted material-extra" aria-expanded={extras}
              onClick={() => setExtras(!extras)}>
              {extras ? "收起选填内容" : "风格、配图和二维码"} <ChevronDown size={15}/>
            </button>
            {extras && (
              <div className="material-extra-body">
                <div className="da-pill-row" role="group" aria-label="样稿风格">
                  {DEFAULT_MAT_STYLES.map(st => (
                    <button key={st.id} type="button" aria-pressed={style === st.id}
                      className={"da-choice-pill" + (style === st.id ? " active" : "")}
                      onClick={() => update({style: st.id})}>{st.label}</button>
                  ))}
                </div>
                {photos.length > 0 && (
                  <select aria-label="本店配图" value={asset} onChange={e => update({asset: e.target.value, assetMode: "original", photoError: ""})}>
                    <option value="">选择本店配图（选填）</option>
                    {photos.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                )}
                <div className="da-qr-upload-box">
                  <input ref={qrFileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={handleQrFile}/>
                  <div className="da-inline-tools">
                    {onUploadQr && <button type="button" className="da-photo-rec-btn" disabled={busy || qrBusy}
                      onClick={() => qrFileRef.current?.click()}>
                      <Camera size={14}/>{qrBusy ? "正在识别二维码…" : qrAsset || qrUrl ? "更换二维码" : "上传二维码（选填）"}
                    </button>}
                    <button type="button" className="da-link-muted" onClick={() => setQrUrlOpen(!qrUrlOpen)}>
                      {qrUrlOpen ? "收起网址" : "手填网址"}
                    </button>
                  </div>
                  {qrHint && <span className="da-photo-rec-hint">{qrHint}</span>}
                  {qrUrlOpen && <input aria-label="二维码网址" maxLength={300} placeholder="https://…" value={qrUrl}
                    onChange={e => update({qrUrl:e.target.value, qrAsset:"", qrHint:""})}/>}
                </div>
              </div>
            )}
          </>
        )}
      </div>
      <div className="material-footer">
        {(sizeInvalid || !copy.title.trim() || error) && <div role="alert">
          {sizeInvalid ? `宽度 80–3000 毫米，高度 ${minHeight}–5000 毫米` : !copy.title.trim() ? "请保留主标题，或换一版。" : error}
        </div>}
        <span>导出 PDF 需 {activeSpec.creditCost} 积分</span>
        <button type="button" className="da-primary-btn" disabled={busy || qrBusy || addingPhoto || !copy.title.trim() || sizeInvalid}
          onClick={preview}><Eye size={16}/> {busy ? "预览中…" : "免费预览"}</button>
      </div>
    </div>
  );
}

export function groupConversations(conversations = [], query = "", onlyWithWork = false) {
  const q = (query || "").trim().toLowerCase();
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 86400000;
  const buckets = {
    today: { key: "today", label: "今天", items: [] },
    yesterday: { key: "yesterday", label: "昨天", items: [] },
    week: { key: "week", label: "近 7 天", items: [] },
    older: { key: "older", label: "更早", items: [] },
  };
  for (const c of conversations) {
    if (onlyWithWork && !c.hasWork) continue;
    if (q) {
      const hay = `${c.title || ""} ${c.preview || ""}`.toLowerCase();
      if (!hay.includes(q)) continue;
    }
    const stamp = c.updated || c.created || "";
    const parsed = stamp ? new Date(stamp) : null;
    const ts = parsed && !Number.isNaN(parsed.getTime()) ? parsed.getTime() : 0;
    const diffDays = ts ? Math.floor((todayStart - new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()).getTime()) / dayMs) : 999;
    if (diffDays <= 0) buckets.today.items.push(c);
    else if (diffDays === 1) buckets.yesterday.items.push(c);
    else if (diffDays <= 7) buckets.week.items.push(c);
    else buckets.older.items.push(c);
  }
  return [buckets.today, buckets.yesterday, buckets.week, buckets.older].filter((g) => g.items.length > 0);
}

export function QaCard({ message, busy, onAction, onOpenMemory, tip }) {
  if (!message) return null;
  const facts = Array.isArray(message.facts) ? message.facts : [];
  const actions = Array.isArray(message.actions) ? message.actions : [];
  const recalled = Array.isArray(message.recalled) ? message.recalled : [];
  return (
    <div className={`da-card da-qa-card da-qa-${message.category || "general_qa"}`}>
      <div className="da-card-head">
        <span className="da-badge">{message.badge || "问答"}</span>
        <span className="da-free-tag">免费 · 不扣积分</span>
      </div>
      {message.title && <h4 className="da-qa-title">{message.title}</h4>}
      {facts.length > 0 && (
        <div className="da-qa-facts">
          {facts.map((f, i) => (
            <span key={i} className="da-qa-fact-pill">
              {f}
            </span>
          ))}
        </div>
      )}
      <div className="da-qa-body">{message.text}</div>
      {recalled.length > 0 && (
        <button
          type="button"
          className="agent-bubble-recalled"
          onClick={() => onOpenMemory?.()}
        >
          已参考记忆：{recalled.map((r) => r.name).join("、")}
        </button>
      )}
      {actions.length > 0 && (
        <div className="da-qa-actions">
          {actions.map((act, i) => (
            <button
              key={`${act.type}-${i}`}
              type="button"
              className={i === 0 ? "da-qa-btn primary" : "da-qa-btn"}
              disabled={busy}
              onClick={() => onAction?.(act)}
            >
              {act.label}
            </button>
          ))}
          {message.text && (
            <button
              type="button"
              className="da-qa-btn ghost"
              onClick={() => copyText(message.text).then(ok => tip?.(ok ? "已复制" : "请长按文字复制"))}
            >
              <Copy size={12} /> 复制
            </button>
          )}
        </div>
      )}
    </div>
  );
}
