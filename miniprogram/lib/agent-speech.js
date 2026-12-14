const { createVoice, createSpeaker } = require("./voice");

const recordingLabels = {
  idle: "",
  authorizing: "正在打开麦克风",
  listening: "正在听",
  transcribing: "正在转写",
};

function spokenReply(turns) {
  const last = turns.slice().reverse().find((item) => item.role === "assistant");
  if (!last) return "";
  if (last.kind === "task" && last.card) {
    const card = last.card;
    if (card.status === "quoted")
      return "本次制作需要" + card.cost + "积分。核对定稿后，请点确认制作。";
    if (card.status === "waiting_copy") {
      return card.options.length
        ? "请选择文案。" + card.options.map((item, i) => "第" + (i + 1) + "组，" + item.title).join("。")
        : "需要先选文案，请点获取候选文案。";
    }
    return card.note || card.stateText || "";
  }
  if (last.kind === "consult" && last.card) {
    const c = last.card;
    if (c.practice?.kind === "audit") return c.practice.report?.summary || "请粘贴要检查的文案";
    if (c.practice?.kind === "drill") return c.drillPack.customerLine;
    if (c.practice?.kind === "calendar") return c.highlight;
    if (c.sayDirectly) return c.sayDirectly + (c.followUp ? "。可以顺势追问：" + c.followUp : "");
    if (c.socialPost) return (c.headline || c.title || "") + "。" + c.socialPost;
    if (c.steps && c.steps.length) return (c.title || "") + "。" + (c.highlight ? c.highlight + "。" : "") + c.steps.join("。");
    return c.title || "";
  }
  if (last.kind === "content_plan" && last.plan) {
    return "已生成" + last.plan.days + "天轻量选题计划，共" + (last.plan.items || []).length + "条，点哪条再做哪条。";
  }
  if (last.kind === "topics") return "本周可以试试这些主题。" + last.items.map((i) => i.title).join("。");
  if (last.kind === "switch") return "这是一个新任务。请在屏幕上选另开对话或留在这里。";
  return last.text || "";
}

function cleanSpoken(raw) {
  let text = String(raw || "").replace(/\r\n?/g, "\n");
  text = text
    .replace(/```[\s\S]*?```/g, "。")
    .replace(/\[([^\]]+)\]\((?:https?:\/\/|\/)[^)]+\)/g, "$1")
    .replace(/https?:\/\/[^\s)\]>]+/g, "")
    .replace(/^\s*#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•▪●◆◇]+\s+/gm, "")
    .replace(/^\s*(\d+)[.)]\s+/gm, "$1、")
    .replace(/[`*_~]+/g, "")
    .replace(/\|/g, "，")
    .replace(/→|->/g, "到");
  const lines = text
    .split("\n")
    .map((line) => line.replace(/[ \t]+/g, " ").trim())
    .filter(Boolean)
    .map((line) => (/[。！？!?；;，,：:]$/.test(line) ? line : line + "。"));
  return lines.join("").replace(/。{2,}/g, "。").trim();
}

function splitUtterances(text, firstMax = 48, maxChars = 90) {
  const cleaned = cleanSpoken(text);
  if (!cleaned) return [];
  const pieces = cleaned.split(/(?<=[。！？!?；;])/).map((s) => s.trim()).filter(Boolean);
  const out = [];
  let current = "";
  for (const piece of pieces) {
    const target = out.length === 0 ? firstMax : maxChars;
    if (!current) current = piece;
    else if (current.length + piece.length <= target) current += piece;
    else { out.push(current); current = piece; }
  }
  if (current) out.push(current);
  return out;
}

async function readAll(speaker, text) {
  const utterances = splitUtterances(text);
  if (!utterances.length) return true;
  if (typeof speaker.speakUtterances === "function") {
    return speaker.speakUtterances(utterances);
  }
  for (const part of utterances) {
    if (!(await speaker.speak(part))) return false;
  }
  return true;
}

module.exports = {
  spokenReply,
  data: { callActive: false, voiceState: "idle", voiceNote: "", speaking: false },
  methods: {
    setupAudio() {
      this.switchAudioOff();
      this.mic = createVoice({
        onState: (voiceState) => {
          if (this.visible) this.setData({ voiceState, voiceNote: recordingLabels[voiceState] || "" });
        },
        onError: (message) => {
          if (!this.visible) return;
          this.switchAudioOff();
          this.setData({ voiceNote: message });
        },
        onText: (text) => {
          if (!this.visible || !text.trim()) return;
          if (this.data.callActive) {
            this.continueCall(text);
          } else {
            this.setData({ text: (this.data.text + text).slice(0, 1200), voiceNote: "已转成文字，核对后发送。" });
          }
        },
      });
      this.speaker = createSpeaker();
    },
    switchAudioOff() {
      this.audioRound = (this.audioRound || 0) + 1;
      if (this.mic) this.mic.dispose();
      if (this.speaker) this.speaker.dispose();
      this.mic = null;
      this.speaker = null;
      this.setData({ callActive: false, speaking: false, voiceState: "idle", voiceNote: "" });
    },
    dictate() {
      if (this.data.callActive || this.data.busy || this.data.speaking) return;
      if (!this.mic) this.setupAudio();
      if (this.data.voiceState === "listening") return this.mic.stop();
      if (this.data.voiceState === "idle") return this.mic.start();
    },
    toggleCall() {
      if (this.data.callActive) {
        this.switchAudioOff();
        this.setData({ voiceNote: "语音对话已结束。" });
        return;
      }
      if (this.data.busy || this.data.voiceState !== "idle") return;
      this.setupAudio();
      this.setData({ callActive: true, error: "" });
      return this.mic.start({ autoStop: true });
    },
    async continueCall(text) {
      const round = this.audioRound;
      const active = () => this.visible && this.audioRound === round && this.data.callActive;
      const phrase = text.trim().slice(0, 1200);
      if (!active() || !phrase) return;
      this.setData({ voiceNote: "已听到，正在等助理回复…" });
      const response = await this.sendText(phrase, {}, { preserveDraft: true });
      if (!active()) return;
      if (!response) {
        this.switchAudioOff();
        this.setData({
          text: (this.data.text + phrase).slice(0, 1200),
          voiceNote: "这次没有收到回复，语音已保留在草稿中。",
        });
        return;
      }
      try {
        const last = this.data.turns[this.data.turns.length - 1];
        if (last?.card?.status === "waiting_copy" && !last.card.options.length) {
          this.setData({ voiceNote: "正在准备候选文案…" });
          await this.loadSpokenChoices(response.id, last.card, active);
          if (!active()) return;
        }
        const reply = spokenReply(this.data.turns);
        if (reply) {
          this.setData({ speaking: true, voiceNote: "助理正在回复…" });
          const completed = await readAll(this.speaker, reply);
          if (active() && !completed) {
            this.switchAudioOff();
            this.setData({ voiceNote: "播放已中断，语音对话已结束。" });
            return;
          }
        }
        if (active()) {
          this.setData({ speaking: false });
          await this.mic.start({ autoStop: true });
        }
      } catch (e) {
        if (!active()) return;
        this.switchAudioOff();
        this.setData({ voiceNote: e.message || "播报中断，可以查看文字回复。" });
      }
    },
    async readText(e) {
      if (this.data.speaking) return this.switchAudioOff();
      if (this.data.busy || this.data.callActive || this.data.voiceState !== "idle") return;
      const text = (e && e.currentTarget && e.currentTarget.dataset && e.currentTarget.dataset.text) || "";
      if (!String(text).trim()) return;
      this.setupAudio();
      const round = this.audioRound;
      this.setData({ speaking: true, voiceNote: "正在朗读…" });
      try {
        await readAll(this.speaker, String(text));
        if (round === this.audioRound) this.setData({ speaking: false, voiceNote: "" });
      } catch (err) {
        if (round === this.audioRound)
          this.setData({ speaking: false, voiceNote: err.message || "播报中断，可以重试。" });
      }
    },
    async readReply() {
      if (this.data.speaking) return this.switchAudioOff();
      if (this.data.busy || this.data.callActive || this.data.voiceState !== "idle") return;
      const reply = spokenReply(this.data.turns);
      if (!reply) return;
      this.setupAudio();
      const round = this.audioRound;
      this.setData({ speaking: true, voiceNote: "正在朗读回复…" });
      try {
        await readAll(this.speaker, reply);
        if (round === this.audioRound) this.setData({ speaking: false, voiceNote: "" });
      } catch (e) {
        if (round === this.audioRound)
          this.setData({ speaking: false, voiceNote: e.message || "播报中断，可以重试。" });
      }
    },
  },
};
