// Shared bits: html, toast, stage names, the native bridge, job timing and the progress bar.
import { h } from "preact";
import htm from "htm";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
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
  ["transcribed", "语音识别", "transcribe"],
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
  // seconds since this snapshot arrived; a paused job's clock stands still
  const age = job.status === "paused" ? 0 : (now - (job._at || now)) / 1000;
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
  if (job.status === "paused") {
    return { pct, step, elapsed, rest, text: `已暂停${rest != null && rest >= 5 ? `，继续后约需 ${fmtSpan(rest)}` : ""}` };
  }
  return { pct, step, elapsed, rest,
    text: rest == null ? "正在估算剩余时间…" : rest < 5 ? "即将完成" : `剩余约 ${fmtSpan(rest)}，预计 ${fmtClock(rest)} 完成` };
}

// the same, inside a panel (one line being voiced): bar, step, time left
export function JobLine({ job }) {
  const now = useNow(true);
  const t = jobTiming(job, now);
  return html`<div class="wait">
    <div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
    <span>${job.status === "queued" || job.status === "paused" ? t.text : `${t.step ? t.step + "，" : ""}${t.text}`}</span>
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

// 暂停 / 继续 / 终止 for a running job; a queued one can only be cancelled. The job acts on it at its next
// checkpoint (between two batches of lines, or at once while it waits on the language model).
export function JobControls({ job, onChange }) {
  const [sent, setSent] = useState("");
  useEffect(() => setSent(""), [job.status, job.control]);
  const ask = async (e, action) => {
    e.stopPropagation();
    if (action === "stop" && !confirm(job.status === "queued" ? "取消这项排队中的处理？"
      : "终止当前处理？已完成的台词保留，未完成的部分可稍后用「继续处理」补全。")) return;
    setSent(action);
    try { await api.post(`/api/jobs/${job.id}/${action}`); onChange && onChange(); }
    catch (err) { setSent(""); toast(err.message, true); }
  };
  const stopping = job.control === "stop" || sent === "stop";
  const pausing = job.status === "running" && (job.control === "pause" || sent === "pause");
  if (stopping) return html`<span class="job-ctl faint">正在终止…</span>`;
  if (job.status === "queued") return html`<span class="job-ctl"><button class="btn sm ghost" onClick=${(e) => ask(e, "stop")}>取消</button></span>`;
  return html`<span class="job-ctl">
    ${job.status === "paused"
      ? html`<button class="btn sm" disabled=${sent === "resume"} onClick=${(e) => ask(e, "resume")}>继续</button>`
      : html`<button class="btn sm" disabled=${pausing} title="在当前这批台词完成后暂停；暂停期间可照常编辑"
          onClick=${(e) => ask(e, "pause")}>${pausing ? "暂停中…" : "暂停"}</button>`}
    <button class="btn sm danger" title="已完成的台词保留，未完成的部分可稍后继续处理" onClick=${(e) => ask(e, "stop")}>终止</button></span>`;
}

export function JobBar({ job, onChange }) {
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
    <${JobControls} job=${job} onChange=${onChange}/>
  </div>`;
}

// ======================================================================= right-click menu

// keeps a fixed-position box inside the window: at (x, y), else shifted (or, for a submenu, flipped to the
// other side of its item `alt` px to the left)
function useInside(ref, x, y, alt) {
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    const r = ref.current.getBoundingClientRect();
    const left = x + r.width > innerWidth - 4 && alt != null ? alt - r.width : x;
    setPos({ left: Math.max(4, Math.min(left, innerWidth - r.width - 4)), top: Math.max(4, Math.min(y, innerHeight - r.height - 4)) });
  }, [x, y]);
  return { left: (pos ? pos.left : x) + "px", top: (pos ? pos.top : y) + "px", visibility: pos ? "visible" : "hidden" };
}

function MenuList({ items, x, y, alt, onClose, onBack }) {
  const ref = useRef(null);
  const style = useInside(ref, x, y, alt);
  const [open, setOpen] = useState(null); // {i, x, y, alt}: the item whose submenu is shown
  const show = (i, el) => { const r = el.getBoundingClientRect(); setOpen({ i, x: r.right + 4, y: r.top - 5, alt: r.left - 4 }); };
  useLayoutEffect(() => { if (onBack) ref.current.querySelector("button:not(:disabled)")?.focus(); }, []);
  const key = (e) => {
    if (e.key === "ArrowLeft" && onBack) { e.preventDefault(); e.stopPropagation(); onBack(); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault(); e.stopPropagation();
    const bs = [...ref.current.querySelectorAll(":scope > .menu-item > button:not(:disabled)")];
    const i = bs.indexOf(document.activeElement);
    bs[(i + (e.key === "ArrowDown" ? 1 : bs.length - 1)) % bs.length]?.focus();
  };
  return html`<div ref=${ref} class=${"menu" + (onBack ? " sub" : "")} role="menu" style=${style} onKeyDown=${key}>
    ${items.map((it, i) => it === "-" ? html`<div class="menu-sep"></div>` : html`<div class="menu-item"
        onMouseEnter=${(e) => (it.sub && !it.disabled ? show(i, e.currentTarget) : setOpen(null))}>
      <button role="menuitem" class=${it.danger ? "danger" : ""} disabled=${it.disabled} title=${it.title || ""}
        onKeyDown=${(e) => { if (it.sub && e.key === "ArrowRight") { e.preventDefault(); e.stopPropagation(); show(i, e.currentTarget.parentNode); } }}
        onClick=${(e) => { if (it.sub) return show(i, e.currentTarget.parentNode); onClose(); it.fn(); }}>
        <span class="grow">${it.label}</span>${it.sub && html`<span class="faint">▸</span>`}</button>
      ${it.sub && open && open.i === i && html`<${MenuList} items=${it.sub} x=${open.x} y=${open.y} alt=${open.alt} onClose=${onClose}
        onBack=${() => { setOpen(null); ref.current.querySelectorAll(":scope > .menu-item > button")[items.slice(0, i).filter((x) => x !== "-").length].focus(); }}/>`}
    </div>`)}</div>`;
}

// items: {label, fn, disabled, title, danger, sub: [items]} or "-" for a separator. Opens at (x, y), kept
// inside the window; closes on a click elsewhere, Esc, scrolling or resizing. ↑ ↓ move, → ← open and leave a submenu.
export function ContextMenu({ x, y, items, onClose }) {
  const ref = useRef(null);
  useLayoutEffect(() => { ref.current.querySelector("button:not(:disabled)")?.focus(); }, [x, y]);
  useEffect(() => {
    const away = (e) => !ref.current?.contains(e.target) && onClose();
    const key = (e) => e.key === "Escape" && onClose();
    addEventListener("mousedown", away, true); addEventListener("contextmenu", away, true); addEventListener("scroll", away, true);
    addEventListener("keydown", key); addEventListener("resize", onClose); addEventListener("blur", onClose);
    return () => {
      removeEventListener("mousedown", away, true); removeEventListener("contextmenu", away, true); removeEventListener("scroll", away, true);
      removeEventListener("keydown", key); removeEventListener("resize", onClose); removeEventListener("blur", onClose);
    };
  }, [onClose]);
  return html`<div ref=${ref} class="menu-root" onContextMenu=${(e) => e.preventDefault()}>
    <${MenuList} items=${items} x=${x} y=${y} onClose=${onClose}/></div>`;
}

// the take no longer matches the line: voiced as another character, or the English line changed since
export const takeStale = (s) => {
  const t = s.takes.find((t) => t.id === s.take_id);
  return !!t && ((t.speaker && t.speaker !== s.speaker) || (!!s.tgt && t.text.trim() !== s.tgt.trim()));
};
