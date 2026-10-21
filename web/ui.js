// Shared bits: html, toast, stage names, the native bridge, job timing and the progress bar.
import { h } from "preact";
import htm from "htm";
import { useEffect, useState } from "preact/hooks";
import { api, fmtSpan, fmtClock } from "./api.js";

export const html = htm.bind(h);

export const Logo = () => html`<svg viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/><circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg>`;

export let toastSet = () => {};
// actions: [{label, fn}] buttons under the message (it then stays longer)
export const toast = (msg, err = false, actions = []) => toastSet({ msg, err, actions, t: Date.now() });

export function Toast() {
  const [t, set] = useState(null);
  toastSet = set;
  useEffect(() => { if (t) { const id = setTimeout(() => set(null), t.actions?.length ? 15000 : t.err ? 7000 : 3000); return () => clearTimeout(id); } }, [t]);
  return t && html`<div class=${"toast" + (t.err ? " err" : "")} onClick=${() => set(null)}>${t.msg}
    ${t.actions?.length > 0 && html`<div class="row toast-actions">${t.actions.map((a) => html`<button class="btn sm" onClick=${a.fn}>${a.label}</button>`)}</div>`}</div>`;
}

// ======================================================================= exported videos

export const KIND_LABEL = { mkv: "MKV", mp4: "MP4" };

// play / show in folder for an exported video; a download link where there is no desktop window (Docker)
export function openExport(base, f) { native() ? native().open(f.path) : window.open(`${base}/exports/${f.kind}?v=${f.at}`); }
export function revealExport(f) { native() && native().reveal(f.path); }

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
  const elapsed0 = (job.elapsed || 0) + age, rest0 = job.eta == null ? null : Math.max(0, job.eta - age);
  // a step that reports no progress of its own (voicing one line) still moves: time spent / time expected
  const byTime = job.status === "running" && rest0 != null ? elapsed0 / (elapsed0 + rest0) : 0;
  const pct = Math.min(99, Math.round(Math.max(job.progress, byTime) * 100));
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

// the same, inside a panel (one line being voiced): bar, step, time left
export function JobLine({ job }) {
  const now = useNow(true);
  const t = jobTiming(job, now);
  return html`<div class="wait">
    <div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
    <span>${job.status === "queued" ? t.text : `${t.step ? t.step + "，" : ""}${t.text}`}</span>
  </div>`;
}

// Waiting on one request (a translation suggestion, the voice library …): the server says how long such a
// request usually takes on this machine, and the bar fills over that time, so a 15 s wait never looks stuck.
export function Wait({ kind, label, n = 1 }) {
  const [since] = useState(Date.now());
  const [expect, setExpect] = useState(null);
  useEffect(() => { api.get("/api/timing").then((t) => setExpect((t[kind] || 10) * n)).catch(() => setExpect(10 * n)); }, [kind, n]);
  const now = useNow(true);
  const el = (now - since) / 1000;
  const e = expect || 10 * n;
  const pct = el < e ? 90 * el / e : 90 + 9 * (1 - Math.exp(-(el - e) / e));
  return html`<div class="wait">
    <div class="progress"><i style=${{ width: pct + "%" }}></i></div>
    <span>${label}：${el < e ? `通常需要约 ${fmtSpan(e)}，剩余约 ${fmtSpan(Math.max(1, e - el))}` : "比平时稍久，仍在处理…"}</span>
  </div>`;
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

// the take no longer matches the line: voiced as another character, or the English line changed since
export const takeStale = (s) => {
  const t = s.takes.find((t) => t.id === s.take_id);
  return !!t && ((t.speaker && t.speaker !== s.speaker) || (!!s.tgt && t.text.trim() !== s.tgt.trim()));
};
