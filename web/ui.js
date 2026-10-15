// Shared bits: html, toast, stage names, the native bridge, job timing and the progress bar.
import { h } from "preact";
import htm from "htm";
import { useEffect, useState } from "preact/hooks";
import { fmtSpan, fmtClock } from "./api.js";

export const html = htm.bind(h);

export const Logo = () => html`<svg viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/><circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg>`;

export let toastSet = () => {};
export const toast = (msg, err = false) => toastSet({ msg, err, t: Date.now() });

export function Toast() {
  const [t, set] = useState(null);
  toastSet = set;
  useEffect(() => { if (t) { const id = setTimeout(() => set(null), t.err ? 7000 : 3000); return () => clearTimeout(id); } }, [t]);
  return t && html`<div class=${"toast" + (t.err ? " err" : "")} onClick=${() => set(null)}>${t.msg}</div>`;
}

export const STAGES = [
  ["separated", "分离人声", "prepare"],
  ["transcribed", "日语识别", "transcribe"],
  ["diarized", "区分角色", "diarize"],
  ["scripted", "剧本分析", "script"],
  ["translated", "翻译", "translate"],
  ["voiced", "配音", "voice"],
  ["rendered", "导出", "render"],
];
export const ORDER = ["created", ...STAGES.map((s) => s[0])];

// the editor tells the top bar where we are: 项目 › 集
export const crumbBus = { set: () => {} };

export const native = () => window.pywebview && window.pywebview.api;

export function useNow(on) {
  const [, setT] = useState(0);
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setT((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [on]);
  return Date.now();
}

// what the user needs while a job runs: how far, which step, how long it has taken, how long it will still take
export function jobTiming(job, now) {
  const age = (now - (job._at || now)) / 1000; // seconds since this snapshot arrived
  const pct = Math.round(job.progress * 100);
  const steps = job.steps || [];
  const step = steps.length > 1 ? `步骤 ${Math.min(job.step + 1, steps.length)}/${steps.length}：${steps[job.step]?.label || ""}` : "";
  if (job.status === "queued") {
    const wait = job.wait != null ? `，预计等待约 ${fmtSpan(Math.max(0, job.wait - age))}` : "";
    return { pct, step, text: `排队中：前面还有 ${job.ahead || 0} 个任务${wait}`, rest: job.eta };
  }
  const elapsed = (job.elapsed || 0) + age;
  const rest = job.eta == null ? null : Math.max(0, job.eta - age);
  return { pct, step, elapsed, rest,
    text: rest == null ? "正在估算剩余时间…" : rest < 5 ? "即将完成" : `剩余约 ${fmtSpan(rest)}，预计 ${fmtClock(rest)} 完成` };
}

export function JobBar({ job }) {
  const now = useNow(true);
  const t = jobTiming(job, now);
  const plan = (job.steps || []).map((s, i) => `${i < job.step ? "✓" : i === job.step ? "▸" : "　"} ${s.label}　约 ${fmtSpan(s.expect)}`).join("\n");
  return html`<div class="jobbar" title=${"处理期间可编辑已完成的台词。" + (plan ? "\n\n各步骤预计耗时（按本机此前的处理速度）：\n" + plan : "")}>
    <div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
    <span class="mono" style="flex:none">${t.pct}%</span>
    ${t.step && html`<b class="job-step">${t.step}</b>`}
    <span class="job-msg">${job.message}</span>
    ${t.elapsed != null && html`<span class="faint" style="flex:none">已用 ${fmtSpan(t.elapsed)}</span>`}
    <span class="job-eta">${t.text}</span>
  </div>`;
}

// the take was voiced as a different character than the line now has
export const takeStale = (s) => { const t = s.takes.find((t) => t.id === s.take_id); return t && t.speaker && t.speaker !== s.speaker; };
