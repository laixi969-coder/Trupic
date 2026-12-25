import { Dislike } from "./DeveloperFeedback.jsx";
import { copyContent, saveContent, workTarget } from "./contentUse.js";
import React, { useState } from "react";
import {
  BookOpen,
  Check,
  Copy,
  Download,
  FileText,
  Film,
  Image as ImageIcon,
  RefreshCw,
  Scissors,
  Sparkles,
} from "lucide-react";
import { shapes } from "./CreationSpecs.jsx";
import { copyText, RetryJob } from "./ui.jsx";

export const states = {
  planning: "正在梳理需求",
  waiting_input: "需要补充",
  waiting_script: "准备脚本",
  waiting_copy: "选择文案",
  quoted: "等待确认",
  queued: "已排队",
  running: "正在制作",
  reviewing: "正在审核",
  failed: "制作未全部完成",
  cancelled: "已取消",
  delivered: "已交付",
};
export const kinds = {
  poster: "营销海报",
  copy: "推广文案",
  video: "宣传短片",
};

const STEPS = [
  { key: "plan", label: "梳理需求" },
  { key: "copy", label: "确认文案" },
  { key: "quote", label: "确认积分" },
  { key: "deliver", label: "制作交付" },
];

function stepIndex(status) {
  if (status === "planning" || status === "waiting_input") return 0;
  if (status === "waiting_copy" || status === "waiting_script") return 1;
  if (status === "quoted") return 2;
  if (["queued", "running", "reviewing", "delivered"].includes(status)) return 3;
  return -1;
}

export default function AgentTask({
  task: t,
  busy,
  writing,
  writingError,
  action,
  send,
  edit,
  tip,
  onOpenMemory,
}) {
  const [shortOption, setShortOption] = useState(0);
  const [newPrice, setNewPrice] = useState("");
  const Icon = { poster: ImageIcon, copy: FileText, video: Film }[t.kind];
  const open = [
    "waiting_copy",
    "waiting_script",
    "quoted",
    "waiting_input",
    "planning",
  ].includes(t.status);
  const sendAction = (text, name, extra = {}) =>
    send(text, { action: name, task: t.id, revision: t.revision, ...extra });
  const activeStep = stepIndex(t.status);
  const doneAll = t.status === "delivered";

  const quickRevise = (item, text) => {
    const workRef = item?.work
      ? { id: item.work, version: item.version || 1 }
      : undefined;
    send(text, workRef ? { action: "new", workRef } : {}, {});
  };

  return (
    <section
      className={"agent-task status-" + t.status}
      aria-label={kinds[t.kind]}
    >
      <div className="agent-task-title">
        <span>
          <Icon size={18} />
          <strong>{t.workRef ? "修改" + kinds[t.kind] : kinds[t.kind]}</strong>
        </span>
        <small className={"agent-badge " + t.status}>{states[t.status]}</small>
      </div>
      <div className="agent-task-meta">
        <span className="agent-spec">
          {t.kind === "copy"
            ? "发布文案"
            : shapes[t.ratio] +
              " · " +
              (t.kind === "video" ? t.duration + " 秒" : t.imageCount + " 张")}
        </span>
        {t.recalledMemories?.length > 0 && (
          <button
            type="button"
            className="agent-recalled-pill"
            onClick={onOpenMemory}
            title="查看助理参考的记忆"
          >
            <BookOpen size={12} />
            已参考：{t.recalledMemories.slice(0, 2).map((m) => m.name).join("、")}
            {t.recalledMemories.length > 2 ? ` 等${t.recalledMemories.length}条` : ""}
          </button>
        )}
      </div>

      {t.credits && (
        <div className="task-credit-receipt" aria-label="本次制作积分">
          <span>预占 {t.credits.held}</span><span>已用 {t.credits.spent}</span>
          <span>已退回 {t.credits.returned} 积分</span>
        </div>
      )}
      {activeStep >= 0 && (
        <ol className="agent-steps" aria-label="任务阶段">
          {STEPS.map((s, idx) => (
            <li
              key={s.key}
              className={
                doneAll || idx < activeStep
                  ? "done"
                  : idx === activeStep
                    ? "current"
                    : ""
              }
            >
              <span>{s.label}</span>
            </li>
          ))}
        </ol>
      )}

      {t.posterRecipe && <details className="shot-list"><summary>同款 · {t.posterRecipe.name}</summary>
        <p>{t.posterRecipe.prompt}</p></details>}
      {t.note && (
        <p className="agent-note-box" role="status">
          {t.note}
        </p>
      )}
      {t.concept && open && (
        <details>
          <summary>创意构思</summary>
          <p>{t.concept}</p>
        </details>
      )}
      {open && t.storyboard?.map((shot, i) => shot.footage && (
        <p key={shot.start} className="agent-feedback">第 {i + 1} 镜 · {shot.purpose}</p>
      ))}
      {t.productNarration && t.locked && open ? (
        <div className="agent-locked-tiers">
          <strong>逐镜口播</strong>
          {t.storyboard.map((s) => (
            <p key={s.start}><small>{s.start}–{s.end} 秒</small>　{s.narration || "仅展示商品"}</p>
          ))}
          {t.locked.dealLine && <p><strong>活动信息</strong> · {t.locked.dealLine}</p>}
        </div>
      ) : t.storyboard?.length > 0 && open && (
        <details>
          <summary>查看短片分镜</summary>
          {t.storyboard.map((shot, i) => (
            <p key={i}>{shot.line || shot.shot || shot.scene}</p>
          ))}
        </details>
      )}
      {writing && (
        <p className="agent-feedback" role="status">
          正在创作并复核，可以继续其他对话。
        </p>
      )}
      {writingError &&
        ["waiting_copy", "waiting_script"].includes(t.status) && (
          <p className="error" role="alert">
            {writingError}
          </p>
        )}
      {t.status === "waiting_script" && (
        <div className="agent-links">
          <button
            className="agent-chip-primary"
            disabled={busy || writing}
            onClick={() => action(t, "options")}
          >
            生成并复核脚本
          </button>
          <button disabled={busy} onClick={() => edit(t, true)}>
            使用我的文案
          </button>
        </div>
      )}
      {t.status === "waiting_copy" && (
        <div className="agent-choices">
          {t.options.map((o, i) => (
            <button
              key={i}
              className="agent-choice-card"
              disabled={busy}
              onClick={() =>
                sendAction("选第" + (i + 1) + "组", "select", { index: i })
              }
            >
              <span className="agent-choice-head">
                <small>方案 {i + 1}{o.archetypeLabel ? ` · ${o.archetypeLabel}` : ""}{o.angle ? ` · ${o.angle}` : ""}</small>
                <em>点此选用</em>
              </span>
              <b>{o.title}</b>
              {o.englishAccent && <small className="agent-choice-body">{o.englishAccent}</small>}
              {o.body && <span className="agent-choice-body">{o.body}</span>}
              {o.dealLine && <span className="agent-choice-body"><strong>活动信息</strong> · {o.dealLine}</span>}
              {o.cta && <span className="agent-choice-cta">{o.cta}</span>}
              {o.shareTo && (
                <small className="agent-choice-social">
                  适合发给「{o.shareTo}」
                  {o.reply ? ` · 对方可能会回「${o.reply}」` : ""}
                </small>
              )}
            </button>
          ))}
          {t.options.every(o => o.recipeCopy) && (
            <button
              className="secondary"
              disabled={busy || writing}
              onClick={() => action(t, "options")}
            >
              获取候选文案
            </button>
          )}
          <div className="agent-links">
            {t.options.length > 0 && (
              <button
                disabled={busy}
                onClick={() => sendAction("都由你决定", "select", { index: 0 })}
              >
                <Sparkles size={14} />
                都由你决定
              </button>
            )}
            <button disabled={busy} onClick={() => edit(t, true)}>
              使用我的文案
            </button>
          </div>
        </div>
      )}
      {t.locked && !t.productNarration && (
        <div className="agent-locked-tiers">
          <strong>已定文案</strong>
          <blockquote>
            {[t.locked.title, t.locked.body].filter(Boolean).join("\n")}
            {t.locked.dealLine && <div><strong>活动信息</strong> · {t.locked.dealLine}</div>}
            {t.locked.cta && <div>{t.locked.cta}</div>}
          </blockquote>
          {t.locked.socialPost && (
            <div className="agent-social-post">
              <div className="agent-social-post-head">
                <small>配发社媒正文（朋友圈 / 小红书）</small>
                <button
                  type="button"
                  onClick={async () =>
                    tip(
                      (await copyText(t.locked.socialPost))
                        ? "发帖正文已复制"
                        : "请长按复制",
                    )
                  }
                >
                  <Copy size={12} />
                  复制发帖文案
                </button>
              </div>
              <p>{t.locked.socialPost}</p>
            </div>
          )}
        </div>
      )}
      {t.status === "quoted" && (
        <div className="agent-quote">
          {t.videoMotion && (
            <p>
              {t.videoMotion === "economy"
                ? "动态氛围背景 · 商品与字幕合成（省积分）"
                : t.videoMotion === "cinematic"
                  ? `广告大片运镜${t.cinematicPreset ? ` · ${t.cinematicPreset}` : ""} · 末镜原图定版`
                  : "商品实拍轻动效 · 画面清晰稳定"}
            </p>
          )}
          {t.merchantOffer && (
            <div className="agent-offer-summary">
              <strong>{t.merchantOffer.product} · {t.merchantOffer.weekday}{t.merchantOffer.channel}价</strong>
              <p>{t.previousOffer && t.previousOffer.amount !== t.merchantOffer.amount && (
                <><del>¥{t.previousOffer.amount}</del> → </>)}¥{t.merchantOffer.amount}</p>
              <small>这次确认的金额用于活动海报、口播、字幕和配文。</small>
            </div>
          )}
          {t.productNarration && !t.voiceRevision && (
            <fieldset className="agent-ending-picker">
              <legend>口播配音口吻（下单前可选）</legend>
              <div className="agent-ending-take">
                {[
                  ["warm", "温和介绍"],
                  ["bright", "轻快招呼"],
                ].map(([code, label]) => (
                  <button
                    key={code}
                    type="button"
                    disabled={busy}
                    aria-pressed={(t.voiceStyle || "warm") === code}
                    onClick={() => action(t, "voice-style", code)}
                  >
                    {(t.voiceStyle || "warm") === code ? "✓ " : ""}{label}
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          {t.productNarration && t.storyboard?.at(-1)?.narration && (
            <fieldset className="agent-ending-picker">
              <legend>片尾读法</legend>
              <p>「{t.storyboard.at(-1).narration}」</p>
              {t.endingTakes?.length ? t.endingTakes.map((take) => (
                <div key={take.style} className="agent-ending-take">
                  <button type="button" disabled={busy} aria-pressed={t.selectedEnding === take.style}
                    onClick={() => action(t, "ending-choice", take.style)}>
                    {t.selectedEnding === take.style ? "已选" : "选用"}{take.label}
                  </button>
                  <audio controls preload="none" aria-label={take.label} src={take.url} />
                </div>
              )) : <button type="button" disabled={busy} onClick={() => action(t, "ending-previews")}>
                {busy === "ending-previews" ? "正在生成试听…" : "试听两种片尾读法"}
              </button>}
            </fieldset>
          )}
          <div className="agent-quote-summary">
            <span>{t.deliveries.join(" + ")}</span>
            <strong>{t.cost} 积分</strong>
          </div>
          {t.shortOptions?.length > 0 && (
            <fieldset className="agent-short-picker">
              <legend>没选就用短版，可随时修改</legend>
              {t.shortOptions.map((v, i) => (
                <label key={i} className={shortOption === i ? "selected" : ""}>
                  <input
                    type="radio"
                    name={"short-" + t.id}
                    checked={shortOption === i}
                    onChange={() => setShortOption(i)}
                  />
                  <span>{v}</span>
                </label>
              ))}
            </fieldset>
          )}
          <button
            className="primary agent-approve-btn"
            disabled={busy || (t.voiceRevision && !t.selectedEnding)}
            onClick={() => action(t, "approve", null, shortOption)}
          >
            <Check size={17} />
            确认制作 · {t.cost} 积分
          </button>
          <small>
            确认后预占积分，交付后结算。排队可取消，取消或失败项自动退回。
          </small>
        </div>
      )}
      {open && (
        <div className="agent-links">
          {t.status === "planning" && (
            <button disabled={busy} onClick={() => action(t, "prepare")}>
              继续整理
            </button>
          )}
          {t.status !== "planning" && (
            <button disabled={busy} onClick={() => edit(t, false)}>
              补充或修改
            </button>
          )}
          {t.status === "quoted" && t.productNarration && (
            <button disabled={busy} onClick={() => edit(t, true)}>改口播台词</button>
          )}
          {t.status === "quoted" && (
            <button
              disabled={busy}
              onClick={() => sendAction("刷新报价", "refresh")}
            >
              刷新报价 · 不扣积分
            </button>
          )}
          <button disabled={busy} onClick={() => action(t, "cancel")}>
            取消任务
          </button>
        </div>
      )}
      {t.status === "queued" && t.items?.every((i) => i.state === "queued") && (
        <button
          className="textbtn"
          disabled={busy}
          onClick={() => action(t, "cancel")}
        >
          取消排队（退回积分）
        </button>
      )}
      {t.items?.map((i) => (
        <div className="agent-output" key={i.job}>
          <div className="agent-output-head">
            <strong>{i.label}</strong>
            {i.state !== "complete" && i.state !== "failed" && (
              <span className="agent-live-stage">
                {i.stage ||
                  (i.state === "queued"
                    ? "等待制作"
                    : i.state === "cancelled"
                      ? "已取消"
                      : "正在制作")}
              </span>
            )}
          </div>
          {i.state === "complete" ? (
            <>
              {i.video ? (
                <video
                  src={i.video}
                  poster={i.preview}
                  controls
                  muted={!i.subtitles}
                  playsInline
                />
              ) : (
                i.preview && (
                  <a href={"#work/" + i.work} className="agent-preview-link">
                    <img src={i.modelPoster || i.preview} alt={i.modelPoster ? "模型整张创意稿" : i.label} />
                  </a>
                )
              )}
              {i.sourceLabel && <small className="visual-credit">{i.sourceLabel}</small>}
              {i.text && <p className="agent-copy-result">{i.text}</p>}
              {i.modelPosterReview && i.modelPosterReview.status !== "matched" && <p>创意稿读字 · {i.modelPosterReview.reason}</p>}
              {i.modelPosterReview?.appearance && i.modelPosterReview.appearance.status !== "pass" && <p>创意稿画面对照 · {i.modelPosterReview.appearance.reason}</p>}
              {i.offerReadback && (
                <details>
                  <summary>查看交付核对记录</summary>
                  <p>海报读字　{i.offerReadback.poster}</p>
                  <p>成片听写　{i.offerReadback.spoken}</p>
                  <p>画面字幕　{i.offerReadback.burned}</p>
                  <p>字幕文件　{i.offerReadback.subtitles}</p>
                  <p>发布配文　{i.offerReadback.post}</p>
                </details>
              )}
              <div className="agent-delivery-primary">
                {i.download && i.text && (
                  <a
                    className="primary agent-dl-btn"
                    href={i.download}
                    download
                    onClick={async (e) => {
                      saveContent(e, workTarget(i));
                      const ok = await copyContent(i.text, workTarget(i));
                      tip(ok ? "已开始下载成品并复制配文" : "已开始下载成品");
                    }}
                  >
                    <Download size={16} />
                    保存并复制配文
                  </a>
                )}
                {i.download && (
                  <a className={i.text ? "secondary agent-copy-btn" : "primary agent-dl-btn"} href={i.download} download onClick={e => saveContent(e, workTarget(i))}>
                    <Download size={16} />
                    {i.modelPoster ? "保存分层交付稿" : "保存成品"}
                  </a>
                )}
                {i.text && (
                  <button
                    type="button"
                    className="secondary agent-copy-btn"
                    onClick={async () =>
                      tip(
                        (await copyContent(i.text, workTarget(i)))
                          ? "文案已复制"
                          : "请长按文案复制",
                      )
                    }
                  >
                    <Copy size={15} />
                    复制文案
                  </button>
                )}
                {i.offerPoster && <a className="secondary agent-copy-btn" href={i.offerPoster} download onClick={e => saveContent(e, workTarget(i))}>保存活动海报</a>}
              </div>
              {i.titleArtReview && <p>{i.titleArtReview.reason}</p>}
              {(i.titleLayer || i.modelPoster || i.subtitles || i.post) && (
                <details className="agent-pro-exports">
                  <summary>更多专业导出</summary>
                  <div className="agent-delivery-primary">
                    {i.subtitles && (
                      <a className="secondary agent-copy-btn" href={i.subtitles} download onClick={e => saveContent(e, workTarget(i))}>
                        下载字幕
                      </a>
                    )}
                    {i.titleLayer && <a className="secondary agent-copy-btn" href={i.titleLayer} download onClick={e => saveContent(e, workTarget(i))}>保存透明标题 PNG</a>}
                    {i.modelPoster && <a className="secondary agent-copy-btn" href={i.modelPoster} download onClick={e => saveContent(e, workTarget(i))}>保存模型创意稿</a>}
                    {i.post && <a className="secondary agent-copy-btn" href={i.post} download onClick={e => saveContent(e, workTarget(i))}>保存发布配文</a>}
                  </div>
                </details>
              )}
              <div className="agent-quick-edits">
                <Dislike work={i.work} n={i.version || 1} title={i.title || i.text || "本次作品"} />
                <a href={"#blind-setup/" + i.work + "/" + (i.version || 1)}>{i.version > 1 ? "盲评这两版" : "评价首稿"}</a>
                {i.subtitles && (
                  <button type="button" disabled={busy} onClick={() => quickRevise(i, "只换片尾口吻")}>
                    只换片尾口吻
                  </button>
                )}
                {i.kind !== "copy" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => quickRevise(i, "换一张")}
                  >
                    <RefreshCw size={13} />
                    换一张
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => quickRevise(i, "文案短一点")}
                >
                  <Scissors size={13} />
                  文案短一点
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => quickRevise(i, "换个创意")}
                >
                  <Sparkles size={13} />
                  换个创意
                </button>
                <a href={"#work/" + i.work}>精修与旧版</a>
              </div>
              {i.offerPoster && t.merchantOffer && (
                <form className="agent-offer-edit" onSubmit={(e) => {
                  e.preventDefault();
                  quickRevise(i, t.merchantOffer.weekday + "价从" + t.merchantOffer.amount + "改成" + newPrice + "，试听两种片尾读法");
                }}>
                  <label>{t.merchantOffer.weekday}新价（元）
                    <input inputMode="decimal" required pattern="[0-9]{1,8}(\.[0-9]{1,2})?"
                      value={newPrice} placeholder={t.merchantOffer.amount} onChange={(e) => setNewPrice(e.target.value)} />
                  </label>
                  <button type="submit" disabled={busy || !newPrice}>改价并试听片尾</button>
                </form>
              )}
            </>
          ) : i.state === "failed" ? (
            <div className="agent-failed-box">
              <p role="alert">此项失败，预占积分已退回。{i.error}</p>
              <RetryJob cost={i.cost} busy={busy} onClick={() => action(t, "retry", i.job)} />
            </div>
          ) : null}
        </div>
      ))}
      {t.download && (
        <a className="secondary agent-bundle-dl" href={t.download} download onClick={e => saveContent(e, { batch: t.runId, entry: "creation" })}>
          <Download size={16} />
          打包下载整套成品
        </a>
      )}
    </section>
  );
}
