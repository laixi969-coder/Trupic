import { api, copyText } from "./ui.jsx";

function begin(target, action) {
  const attempt = Array.from(crypto.getRandomValues(new Uint8Array(16)),
    n => n.toString(16).padStart(2, "0")).join("");
  const report = outcome => api("/agent/content-use", "POST", {
    ...target, attempt, action, outcome,
  }).catch(() => {});
  report("click");
  return report;
}

export function workTarget(item, entry = "task") {
  return { work: item.work, version: item.version, entry };
}

export async function copyContent(text, target, tip) {
  if (!text) return false;
  const finish = begin(target, "copy");
  const ok = await copyText(text).catch(() => false);
  finish(ok ? "success" : "failed");
  tip?.(ok ? "已复制" : "复制失败，请长按文字复制");
  return ok;
}

// A normal download link cannot confirm that the browser wrote a file.
export function saveContent(event, target) {
  const link = event.currentTarget;
  const finish = begin(target, "save");
  if (!window.showSaveFilePicker || event.metaKey || event.ctrlKey || event.shiftKey) {
    finish("unknown");
    return;
  }
  event.preventDefault();
  const url = link.href;
  const name = link.download;
  let picking = true;
  (async () => {
    const response = await fetch(url);
    if (!response.ok || !response.body) throw new Error("文件暂不可用，请稍后再试。");
    const disposition = response.headers.get("Content-Disposition") || "";
    const filename = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1] ||
      disposition.match(/filename="?([^";]+)/i)?.[1];
    const ext = { "application/pdf":"pdf", "image/png":"png", "video/mp4":"mp4",
      "image/svg+xml":"svg", "application/zip":"zip", "text/plain":"txt" }[response.headers.get("Content-Type")?.split(";")[0]];
    const suggestedName = name || (filename && decodeURIComponent(filename)) || ("Minipro." + (ext || "bin"));
    const file = await window.showSaveFilePicker({ suggestedName });
    picking = false;
    await response.body.pipeTo(await file.createWritable());
    finish("success");
  })().catch(error => {
    if (error.name === "AbortError") return finish("cancelled");
    if (picking && (error.name === "SecurityError" || error.name === "TypeError")) {
      // Embedded frames and expired user activation can block the picker.
      const fallback = document.createElement("a");
      fallback.href = url;
      fallback.download = name;
      fallback.click();
      finish("unknown");
      return;
    }
    finish(error.name === "NotAllowedError" ? "denied" : "failed");
    window.alert("保存未完成，请检查文件和保存权限后重试。");
  });
}
