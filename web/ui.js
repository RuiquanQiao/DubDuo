// Shared bits: html, toast, stage names, the native bridge, job timing and the progress bar.
import { h, render, toChildArray } from "preact";
import htm from "htm";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { api, fmtSpan, fmtClock } from "./api.js";
import { Icon } from "./icons.js";

// Popups start below the window's own title bar (window.css says why); in a browser there is none.
const topEdge = () => 4 + (document.documentElement.hasAttribute("data-frame") ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--bar-h")) : 0);

export { Icon };
export const html = htm.bind(h);

export const Logo = () => html`<svg viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/><circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg>`;

export let toastSet = () => {};
// actions: [{label, fn}] buttons under the message (it then stays longer)
export const toast = (msg, err = false, actions = []) => toastSet({ msg, err, actions, t: Date.now() });

export function Toast() {
  const [t, set] = useState(null);
  toastSet = set;
  useEffect(() => { if (t) { const id = setTimeout(() => set(null), t.actions?.length ? 15000 : t.err ? 7000 : 3000); return () => clearTimeout(id); } }, [t]);
  return t && html`<div class=${"toast" + (t.err ? " err" : "")} role=${t.err ? "alert" : "status"} onClick=${() => set(null)}>${t.msg}
    ${t.actions?.length > 0 && html`<div class="row toast-actions">${t.actions.map((a) => html`<button class="btn sm" onClick=${a.fn}>${a.label}</button>`)}</div>`}</div>`;
}

// ======================================================================= listening to a voice
// One voice at a time: a sample, a take and a line in the editor share one player, so a second one replaces the first
// instead of sounding over it, and the video pauses. The button that started it stops it.
export const sound = new Audio();
let heard = { key: "", state: "" }; // state: "load" (the server is still cutting it out) | "play"
const hear = (key, state) => { heard = { key, state }; dispatchEvent(new Event("dubduo-sound")); };
sound.addEventListener("playing", () => hear(heard.key, "play"));
sound.addEventListener("ended", () => hear("", ""));
sound.addEventListener("pause", () => heard.state === "play" && hear("", ""));
sound.addEventListener("error", async () => {
  const url = sound.src;
  if (!heard.key) return;
  hear("", "");
  try { await api.get(url); } catch (e) { return toast(e.message, true); } // the player does not say why; the server does
  toast("无法播放此音频。", true);
});
export function stopSound() { if (!heard.key) return; hear("", ""); sound.pause(); }
export function playSound(url, key = url) {
  for (const v of document.querySelectorAll("video")) v.pause();
  sound.pause();
  hear(key, "load");
  sound.src = url + (url.includes("?") ? "&" : "?") + "t=" + Date.now();
  sound.play().catch(() => {}); // replaced by the next one, or an error: reported above
}
export function useSound() {
  const [s, set] = useState(heard);
  useEffect(() => { const on = () => set(heard); addEventListener("dubduo-sound", on); return () => removeEventListener("dubduo-sound", on); }, []);
  return s;
}
export function SoundButton({ url, label, class: cls = "", size = "text", text }) {
  const s = useSound(), on = s.key === url;
  const click = (e) => { e.stopPropagation(); on ? stopSound() : playSound(url); };
  const mark = html`<${Icon} name=${on ? "stop" : "play"} size=${text ? "tag" : size}/>`;
  return html`<button type="button" class=${(text ? "btn sm " : "icon-btn ") + cls + (on ? ` hearing ${s.state}` : "")} title=${on ? "停止" : label} aria-label=${on ? "停止" : label} onClick=${click}>${mark}${text}</button>`;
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

// ======================================================================= Appearance (设置 › 外观; dubduo/themes.py)
// <html data-style data-mode> is the choice, data-look the colours shown ("linear-dark"), data-size the type scale,
// data-layout the editor's arrangement.
export const STYLES = [
  { id: "linear", label: "Linear", help: "中性灰，细线分隔，紫色强调" },
  { id: "notion", label: "Notion", help: "白纸暖灰，粗体标题" },
  { id: "github", label: "GitHub", help: "边框分区，绿色主按钮" },
  { id: "things", label: "Things", help: "大圆角卡片，柔和阴影" },
  { id: "pi", label: "Pi", help: "黑白单色，直角，细体标题" },
  { id: "classic", label: "石墨", help: "中性灰，与剪辑软件相近" },
  { id: "midnight", label: "午夜", help: "蓝调背景，更为冷静" },
  { id: "paper", label: "纸本", help: "暖灰纸色，直角" },
];
export const MODES = [{ id: "system", label: "跟随系统" }, { id: "light", label: "浅色" }, { id: "dark", label: "深色" }];
export const SIZES = [{ id: "compact", label: "紧凑" }, { id: "standard", label: "标准" }, { id: "large", label: "大" }];
export const LAYOUTS = [
  { id: "stack", label: "上下", help: "画面、时间轴与台词在左侧自上而下排列，详情在右。" },
  { id: "split", label: "并排", help: "画面与台词详情在左，台词列表在右。" },
  { id: "picture", label: "画面优先", help: "画面占据左侧，台词列表与详情在右。" },
];
const lightOS = () => matchMedia("(prefers-color-scheme: light)").matches;
export const modeNow = (mode) => (mode === "light" || mode === "dark" ? mode : lightOS() ? "light" : "dark");

// a: any of { style, mode, size, layout }
export function applyAppearance(a = {}) {
  const el = document.documentElement;
  for (const k of ["style", "mode", "size", "layout"]) if (a[k]) el.dataset[k] = a[k];
  const look = `${el.dataset.style}-${modeNow(el.dataset.mode)}`;
  const changed = el.dataset.look !== look || a.layout;
  el.dataset.look = look;
  if (changed) dispatchEvent(new Event("dubduo-look"));
  native()?.set_look?.(look);
}
// the frame around the window follows once the native bridge is there; 跟随系统 follows Windows while the program runs
addEventListener("pywebviewready", () => applyAppearance());
matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => document.documentElement.dataset.mode === "system" && applyAppearance());
applyAppearance();

// the current look, for what CSS can't colour by itself (canvas drawings read the tokens)
export function useLook() {
  const [look, set] = useState(document.documentElement.dataset.look);
  useEffect(() => { const on = () => set(document.documentElement.dataset.look); addEventListener("dubduo-look", on); return () => removeEventListener("dubduo-look", on); }, []);
  return look;
}
export function useLayout() {
  const [v, set] = useState(document.documentElement.dataset.layout || "split");
  useEffect(() => { const on = () => set(document.documentElement.dataset.layout || "split"); addEventListener("dubduo-look", on); return () => removeEventListener("dubduo-look", on); }, []);
  return v;
}
export const token = (name, el = document.documentElement) => getComputedStyle(el).getPropertyValue(name).trim();

export function useNow(on) {
  const [, setT] = useState(0);
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setT((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [on]);
  return Date.now();
}

const fmtCount = (n) => (Number.isInteger(n) ? String(n) : n.toFixed(1));

// what the user needs while a job runs: how far, which step, how long it has taken, how long it will still take
export function jobTiming(job, now) {
  // seconds since this snapshot arrived; a paused job's clock stands still
  const age = job.status === "paused" ? 0 : (now - (job._at || now)) / 1000;
  const pct = Math.min(99, Math.round((job.share ?? job.progress) * 100));
  const steps = job.steps || [];
  const step = steps.length > 1 ? `步骤 ${Math.min(job.step + 1, steps.length)}/${steps.length}：${steps[job.step]?.label || ""}` : "";
  const w = job.work, work = w && w.total ? `${fmtCount(w.done)}/${fmtCount(w.total)} ${w.unit}` : "";
  if (job.status === "queued") {
    const wait = job.wait != null ? `，预计等待约 ${fmtSpan(Math.max(0, job.wait - age))}` : "";
    return { pct, step, text: `排队中：前面还有 ${job.ahead || 0} 个任务${wait}`, rest: job.eta };
  }
  const elapsed = (job.elapsed || 0) + age;
  const rest = job.eta == null ? null : Math.max(0, job.eta - age);
  if (job.status === "paused") {
    return { pct, step, work, elapsed, rest, text: `已暂停${rest != null && rest >= 5 ? `，继续后约需 ${fmtSpan(rest)}` : ""}` };
  }
  return { pct, step, work, elapsed, rest,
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

// Waiting on one request (a translation suggestion, the voice library …). A single request reports nothing until its
// answer is there, so the bar only shows that it is at work, and the line gives the time waited; beside it the time such a
// request took before on this computer, once there is one.
export function Wait({ kind, label, n = 1 }) {
  const [since] = useState(Date.now());
  const [e, setExpect] = useState(null);
  useEffect(() => { api.get("/api/timing").then((t) => setExpect(t[kind] ? t[kind] * n : null)).catch(() => {}); }, [kind, n]);
  const now = useNow(true);
  const el = (now - since) / 1000;
  return html`<div class="wait" role="status">
    <div class="progress running"><i></i></div>
    <span>${label}：已等待 ${fmtSpan(el)}${e ? `，通常约 ${fmtSpan(e)}` : ""}${e && el > 1.5 * e ? "，此次较久，仍在处理" : ""}</span>
  </div>`;
}

// 暂停 / 继续 / 终止 for a running job; a queued one can only be cancelled. The job acts on it at its next
// checkpoint (between two batches of lines, or at once while it waits on the language model).
export function JobControls({ job, onChange }) {
  const [sent, setSent] = useState("");
  useEffect(() => setSent(""), [job.status, job.control]);
  const send = async (e, action) => {
    e.stopPropagation();
    if (action === "stop" && !(await ask(job.status === "queued" ? "取消这项排队中的处理？"
      : "终止当前处理？已完成的台词保留，未完成的部分可稍后用「继续处理」补全。", job.status === "queued" ? { ok: "取消处理", no: "保留" } : { ok: "终止", no: "继续处理", danger: true }))) return;
    setSent(action);
    try { await api.post(`/api/jobs/${job.id}/${action}`); onChange && onChange(); }
    catch (err) { setSent(""); toast(err.message, true); }
  };
  const stopping = job.control === "stop" || sent === "stop";
  const pausing = job.status === "running" && (job.control === "pause" || sent === "pause");
  if (stopping) return html`<span class="job-ctl faint">正在终止…</span>`;
  if (job.status === "queued") return html`<span class="job-ctl"><${IconButton} icon="close" size="text" class="sm" label="取消排队" onClick=${(e) => send(e, "stop")}/></span>`;
  return html`<span class="job-ctl">
    ${job.status === "paused"
      ? html`<${IconButton} icon="play" size="text" class="sm" label="继续处理" disabled=${sent === "resume"} onClick=${(e) => send(e, "resume")}/>`
      : html`${pausing && html`<span class="faint">暂停中…</span>`}<${IconButton} icon="pause" size="text" class="sm" disabled=${pausing} label="暂停处理。在当前这批台词完成后暂停，暂停期间可照常编辑。" onClick=${(e) => send(e, "pause")}/>`}
    <${IconButton} icon="stop" size="text" class="sm stop" label="终止处理。已完成的台词保留，未完成的部分可稍后继续处理。" onClick=${(e) => send(e, "stop")}/></span>`;
}

// What a time left is worth depends on what it is taken from, so the bar says what is finished and how fast, and 处理明细 shows
// the sum: pieces left, measured speed, later steps, the machines at work.
export function JobBar({ job, onChange }) {
  const now = useNow(true);
  const t = jobTiming(job, now), w = job.work, age = job.status === "paused" ? 0 : (now - (job._at || now)) / 1000;
  const waiting = w && !w.done && (w.state === "starting" || w.state === "late");
  return html`<div class="jobbar">
    <div class="progress" role="progressbar" aria-valuenow=${t.pct} aria-valuemin="0" aria-valuemax="100" aria-label="处理进度"><i style=${{ width: t.pct + "%" }}></i></div>
    <span class="mono" style="flex:none">${t.pct}%</span>
    ${t.step && html`<b class="job-step">${t.step}</b>`}
    ${t.work && !waiting && html`<span class="job-work mono">${t.work}</span>`}
    <span class="job-msg" title=${job.message}>${waiting && w.setup ? `${job.message.replace(/…$/, "")}，已等待 ${fmtSpan(w.in_step + age)}，通常约 ${fmtSpan(w.setup)}`
      : t.work && w.speed ? `每分钟 ${fmtRate(w.speed)} ${w.unit}` : job.message}</span>
    ${t.elapsed != null && html`<span class="faint job-used">已用 ${fmtSpan(t.elapsed)}</span>`}
    <span class="job-eta">${t.text}</span>
    ${w && html`<${JobDetails} job=${job} t=${t} age=${age}/>`}
    <${JobControls} job=${job} onChange=${onChange}/>
  </div>`;
}
const fmtRate = (n) => (n < 10 ? n.toFixed(1) : String(Math.round(n)));

const JobDetails = (x) => html`<${Pop} icon="info" size="text" class="sm job-more" label="处理明细：剩余时间的依据、各步骤用时"><${JobSum} ...${x}/><//>`;

// An icon button with a card of information under it, open until a press elsewhere or Esc
export function Pop({ icon, label, class: cls = "", size = "btn", children }) {
  const [open, setOpen] = useState(false), [pos, setPos] = useState(null);
  const btn = useRef(null), box = useRef(null);
  const close = () => { setOpen(false); setPos(null); };
  useDismiss(open, [btn, box], close);
  useLayoutEffect(() => { if (open && box.current) setPos(place(btn.current, box.current, true)); }, [open]);
  return html`<button type="button" ref=${btn} class=${"icon-btn " + cls + (open ? " on" : "")} title=${label} aria-label=${label} aria-expanded=${open}
      onClick=${(e) => { e.currentTarget.blur(); open ? close() : setOpen(true); }}><${Icon} name=${icon} size=${size}/></button>
    ${open && html`<${Layer}><div ref=${box} class="job-pop" role="dialog" aria-label=${label} style=${{ ...(pos || {}), visibility: pos ? "visible" : "hidden" }}>${children}</div><//>`}`;
}

function JobSum({ job, t, age }) {
  const w = job.work, c = job.cloud, steps = job.steps || [], paused = job.status === "paused";
  const rest = Math.max(0, w.rest - age), later = Math.max(0, (t.rest || 0) - rest);
  const basis = paused ? "处理已暂停，时间停止计算。"
    : w.state === "starting" ? `正在等待首个结果。启动通常约需 ${fmtSpan(w.setup || rest)}，已等待 ${fmtSpan(w.in_step + age)}。此时的剩余时间依据以往记录估算，首批结果返回后改按实际速度计算。`
    : w.state === "late" ? (w.done ? `已有 ${fmtSpan(w.last + age)}未返回新结果，比此前慢，尚有 ${fmtCount(Math.round((w.total - w.done) * 10) / 10)} ${w.unit}。剩余时间可能延长。` : `已等待 ${fmtSpan(w.in_step + age)}，比通常的 ${fmtSpan(w.setup || rest)}更久。剩余时间待首个结果返回后更新。`)
    : w.state === "measured" && w.speed ? `尚有 ${fmtCount(Math.round((w.total - w.done) * 10) / 10)} ${w.unit}，按最近的实际速度每分钟 ${fmtRate(w.speed)} ${w.unit}计算，此步骤约需 ${fmtSpan(rest)}${later >= 5 ? `；后续步骤约需 ${fmtSpan(later)}` : ""}。`
    : w.state === "measured" ? "依据此步骤已完成的部分和实际用时计算。" : "此步骤无法逐项计数，剩余时间依据以往记录估算。";
  const top = Math.max(1, ...w.bars), cards = c ? Object.entries(c.machines) : [];
  return html`
    <h4>剩余时间的依据</h4>
    <p>${basis}</p>
    ${w.bars.length > 0 && html`<div class="job-chart">
      <div class="cap"><span>本步骤各时段完成数量</span><span class="mono">${paused || w.last == null ? "" : `最近一次完成：${fmtSpan(w.last + age)}前`}</span></div>
      <div class="bars" role="img" aria-label=${`已完成 ${t.work}`}>${w.bars.map((n) => html`<i style=${{ height: n ? Math.max(6, 100 * n / top) + "%" : "0" }}></i>`)}</div>
      <div class="cap mono"><span>本步骤开始</span><span>现在</span></div></div>`}
    ${steps.length > 0 && html`<h4>步骤</h4><div class="job-steps">${steps.map((s, i) => {
      const at = i < job.step ? "done" : i === job.step ? "now" : "next";
      return html`<div class=${at}><span class="mark">${at === "done" ? html`<${Icon} name="check" size="tag"/>` : ""}</span><span>${s.label}</span>
        <span class="mono">${at === "now" ? t.work : ""}</span>
        <span class="mono">${at === "done" ? (s.used != null ? `用时 ${fmtSpan(s.used)}` : "已完成") : at === "now" ? `剩余约 ${fmtSpan(Math.max(1, rest))}` : `预计 ${fmtSpan(Math.max(1, s.expect))}`}</span></div>`;
    })}</div>`}
    ${c && html`<h4>云端用量</h4><p>${cards.length ? `已使用 ${cards.map(([g, n]) => `${n} 台 ${g === "CPU" ? "处理器服务器" : g}`).join("、")}，累计计费约 ${fmtSpan(c.seconds)}，约 $${c.usd.toFixed(2)}（估算）。` : "尚无已完成的云端请求。"}${c.calls ? `当前有 ${c.calls} 个请求正在处理。` : ""}</p>`}
    <p class="faint">处理期间可编辑已完成的台词。</p>`;
}

// ======================================================================= right-click menu

// keeps a fixed-position box inside the window: at (x, y), else shifted (or, for a submenu, flipped to the
// other side of its item `alt` px to the left)
function useInside(ref, x, y, alt) {
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    const r = ref.current.getBoundingClientRect();
    const left = x + r.width > innerWidth - 4 && alt != null ? alt - r.width : x;
    setPos({ left: Math.max(4, Math.min(left, innerWidth - r.width - 4)), top: Math.max(topEdge(), Math.min(y, innerHeight - r.height - 4)) });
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
        <span class="grow">${it.label}</span>${it.sub && html`<${Icon} name="right" size="tag"/>`}</button>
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
// voiced before numbers and symbols were written out for the voice model (spoken.py NEEDS): the voice model
// read "2025" or "12k" in the language of the voice it imitates
export const takeUnspoken = (s) => {
  const t = s.takes.find((t) => t.id === s.take_id);
  return !!t && (t.said ? /[0-9０-９]/.test(t.said) : /[0-9０-９%％$€£¥@&#+=＋/]/.test(t.text));
};

// ======================================================================= controls drawn by DubDuo
// The window's own <select> list, confirm() / prompt() boxes, colour picker and tooltips are drawn by the
// system and look like it. These replace them in the app's palette and type.

// renders its children at the end of <body>: a popup is not cut off by a scrolling box, and clicks in it do
// not reach the <label> or dialog the opener sits in
function Layer({ children }) {
  const host = useRef(null);
  if (!host.current) { host.current = document.createElement("div"); host.current.className = "layer"; }
  useLayoutEffect(() => { document.body.appendChild(host.current); const el = host.current; return () => { render(null, el); el.remove(); }; }, []);
  useLayoutEffect(() => { render(children, host.current); });
  return null;
}

// closes a popup on a press outside `refs`, Esc, scrolling outside it, resizing or leaving the window
function useDismiss(open, refs, onClose) {
  useEffect(() => {
    if (!open) return;
    const inside = (t) => refs.some((r) => r.current && r.current.contains(t));
    const away = (e) => !inside(e.target) && onClose();
    const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    addEventListener("mousedown", away, true); addEventListener("scroll", away, true); addEventListener("keydown", key, true);
    addEventListener("resize", onClose); addEventListener("blur", onClose);
    return () => {
      removeEventListener("mousedown", away, true); removeEventListener("scroll", away, true); removeEventListener("keydown", key, true);
      removeEventListener("resize", onClose); removeEventListener("blur", onClose);
    };
  }, [open]);
}

// where a popup goes: under its opener (over it when there is more room above), at least as wide as it
function place(anchor, box, right) { // right: the right edges meet, for an opener at the right end of its row
  const a = anchor.getBoundingClientRect(), h = box.scrollHeight;
  const below = innerHeight - a.bottom - 8, above = a.top - topEdge() - 4;
  const up = h > below && above > below;
  const room = Math.max(120, Math.min(up ? above : below, right ? 640 : 360));
  const w = Math.max(a.width, box.offsetWidth), tall = Math.min(h, room);
  const edge = (v) => Math.max(up ? 4 : topEdge(), Math.min(v, innerHeight - tall - (up ? topEdge() : 4))); // an opener half out of view still gets a whole popup
  return { left: Math.max(4, Math.min(right ? a.right - w : a.left, innerWidth - w - 4)) + "px", minWidth: a.width + "px", maxHeight: room + "px",
    [up ? "bottom" : "top"]: edge(up ? innerHeight - a.top + 4 : a.bottom + 4) + "px" };
}

const textOf = (c) => Array.isArray(c) ? c.map(textOf).join("") : c == null || typeof c === "boolean" ? "" : typeof c === "object" ? textOf(c.props && c.props.children) : String(c);

// A drop-down list. Written like a <select>: <${Select} value=… onChange=${(e) => …e.target.value}> with
// <option value=…> children. ↑ ↓ Home End move, Enter or Space picks, a letter jumps, Esc closes.
export function Select({ value, onChange, children, class: cls, disabled, why, title, style }) { // why: as in Btn
  const opts = toChildArray(children).filter((c) => c && c.type === "option")
    .map((c) => ({ value: String(c.props.value ?? textOf(c.props.children)), label: textOf(c.props.children), disabled: !!c.props.disabled }));
  const [own, setOwn] = useState(null); // the choice of a list nobody controls (no value given)
  const cur = value === undefined ? (own ?? opts[0]?.value) : String(value);
  const at = opts.findIndex((o) => o.value === cur);
  const [open, setOpen] = useState(false);
  const [act, setAct] = useState(-1);
  const [pos, setPos] = useState(null);
  const btn = useRef(null), list = useRef(null);
  const close = () => { setOpen(false); setPos(null); };
  useDismiss(open, [btn, list], close);
  useLayoutEffect(() => { if (open && list.current) setPos(place(btn.current, list.current)); }, [open]);
  useLayoutEffect(() => { open && pos && list.current?.children[act]?.scrollIntoView({ block: "nearest" }); }, [act, !!pos]);
  const show = () => { if (disabled || why) return; setAct(at >= 0 ? at : opts.findIndex((o) => !o.disabled)); setOpen(true); };
  const pick = (i) => {
    const o = opts[i];
    if (!o || o.disabled) return;
    close();
    if (o.value === cur) return;
    if (value === undefined) setOwn(o.value);
    onChange && onChange({ target: { value: o.value }, currentTarget: { value: o.value } });
  };
  const step = (from, d) => { for (let i = from + d; i >= 0 && i < opts.length; i += d) if (!opts[i].disabled) return i; return from; };
  const key = (e) => {
    if (e.key === "Tab") { open && close(); return; }
    if (e.key === "Escape" && !open) return;
    e.stopPropagation(); // the editor's shortcuts (↑ ↓, number keys) do not act while a list has the focus
    if (!open) { if (["ArrowDown", "ArrowUp", "Enter", " ", "F4"].includes(e.key)) { e.preventDefault(); show(); } return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAct(step(act, e.key === "ArrowDown" ? 1 : -1)); }
    else if (e.key === "Home" || e.key === "End") { e.preventDefault(); setAct(e.key === "Home" ? step(-1, 1) : step(opts.length, -1)); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(act); }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key.length === 1) {
      const k = e.key.toLowerCase(), n = opts.length;
      for (let j = 1; j <= n; j++) { const i = (act + j) % n; if (!opts[i].disabled && opts[i].label.trim().toLowerCase().startsWith(k)) { setAct(i); break; } }
    }
  };
  return html`<button type="button" ref=${btn} class=${"select" + (cls ? " " + cls : "") + (open ? " open" : "")} style=${style} disabled=${disabled} aria-disabled=${why ? "true" : undefined}
      title=${why || title} role="combobox" aria-expanded=${open} onClick=${() => (open ? close() : show())} onKeyDown=${key}>
    <span class="select-box">${opts.map((o, i) => html`<span class=${"select-opt" + (i === at ? " cur" : "")}>${o.label}</span>`)}
      ${at < 0 && html`<span class="select-opt cur">—</span>`}</span>
    <svg class="chev" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.8 5 6.8 8 3.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
    ${open && html`<${Layer}><div ref=${list} class="select-list" role="listbox" style=${{ ...(pos || {}), visibility: pos ? "visible" : "hidden" }}
        onMouseDown=${(e) => e.preventDefault()}>
      ${opts.map((o, i) => html`<div role="option" aria-selected=${i === at} aria-disabled=${o.disabled}
          class=${"select-item" + (i === act ? " act" : "") + (i === at ? " cur" : "") + (o.disabled ? " off" : "")} title=${o.label.length > 40 ? o.label : null}
          onMouseMove=${() => i !== act && !o.disabled && setAct(i)} onClick=${() => pick(i)}>
        <svg class="tick" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 6.2 5 8.6 9.5 3.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
        <span>${o.label}</span></div>`)}</div><//>`}
  </button>`;
}

// ---- buttons that are an icon only: the name shows on hover and is read aloud
export const IconButton = ({ icon, label, onClick, class: cls = "", on, disabled, size = "btn" }) => html`<button type="button" class=${"icon-btn " + cls + (on ? " on" : "")}
  title=${label} aria-label=${label} aria-pressed=${on == null ? undefined : !!on} disabled=${disabled} onClick=${onClick}><${Icon} name=${icon} size=${size}/></button>`;

// A button that says why it cannot be used now. `why`: the reason, "" while it can. Not `disabled` then: a disabled button
// gets no pointer, so its tooltip would never show.
export const BUSY = "本集正在处理，处理结束或终止后可用。";
export const Btn = ({ why, title, onClick, disabled, class: cls = "btn", children, ...rest }) => html`<button type="button" ...${rest} class=${cls} title=${why || title}
  aria-disabled=${why ? "true" : undefined} disabled=${!why && disabled} onClick=${(e) => (why ? e.stopPropagation() : onClick(e))}>${children}</button>`;

// ⋯: the further actions of one thing, in the same menu as a right-click on it. items: a function, asked when it opens
export function MoreButton({ items, label = "更多操作", class: cls = "", size = "btn" }) {
  const [at, setAt] = useState(null), shut = useRef(0);
  const close = useCallback(() => { shut.current = Date.now(); setAt(null); }, []);
  const show = (e) => {
    e.stopPropagation();
    if (Date.now() - shut.current < 250) return; // the press that closed it
    const r = e.currentTarget.getBoundingClientRect();
    setAt({ x: r.left, y: r.bottom + 4 });
  };
  return html`<${IconButton} icon="more" size=${size} label=${label} class=${"more-btn " + cls + (at ? " on" : "")} onClick=${show}/>
    ${at && html`<${Layer}><${ContextMenu} x=${at.x} y=${at.y} items=${items()} onClose=${close}/><//>`}`;
}

// the ✕ of a dialog; Esc does the same for the dialog on top (an open list, menu or question takes Esc first)
export function CloseButton({ onClick }) {
  const ref = useRef(null), fn = useRef(onClick);
  fn.current = onClick;
  useEffect(() => {
    const on = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented || document.querySelector(".select-list, .color-pop, .menu, .ask-scrim, .win-menu")) return;
      const all = document.querySelectorAll(".scrim");
      if (all[all.length - 1]?.contains(ref.current)) { e.preventDefault(); e.stopPropagation(); fn.current(); }
    };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, []);
  return html`<button type="button" ref=${ref} class="icon-btn close-btn" title="关闭（Esc）" aria-label="关闭" onClick=${onClick}><${Icon} name="close" size="btn"/></button>`;
}

export const Switch = ({ checked, onChange, disabled, label }) => html`<button type="button" class="switch" role="switch" aria-checked=${!!checked} aria-label=${label}
  disabled=${disabled} onClick=${() => onChange(!checked)}><i></i></button>`;

// one of a few words side by side
export const Segments = ({ value, options, onChange, label, small }) => html`<div class=${"seg-toggle" + (small ? " sm" : "")} role="radiogroup" aria-label=${label}>${options.map((o) => html`
  <button type="button" role="radio" aria-checked=${o.id === value} class=${o.id === value ? "on" : ""} disabled=${o.disabled} title=${o.title} onClick=${() => o.id !== value && onChange(o.id)}>${o.label}</button>`)}</div>`;

// A value along a line: playback position, volume. Drag or click; ← → while it has the focus.
export function Slider({ value, max = 1, step, onChange, label, text, class: cls = "" }) {
  const ref = useRef(null);
  const set = (e) => { const r = ref.current.getBoundingClientRect(); onChange(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * max); };
  const key = (e) => {
    const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (d) { e.preventDefault(); e.stopPropagation(); onChange(Math.min(max, Math.max(0, value + d * (step || max / 20)))); }
  };
  return html`<div ref=${ref} class=${"slider " + cls} role="slider" tabindex="0" aria-label=${label} aria-valuemin="0" aria-valuemax=${max} aria-valuenow=${value} aria-valuetext=${text}
    onKeyDown=${key} onPointerDown=${(e) => { if (e.button) return; e.currentTarget.setPointerCapture(e.pointerId); set(e); }} onPointerMove=${(e) => e.currentTarget.hasPointerCapture(e.pointerId) && set(e)}>
    <span class="slider-track"><i style=${{ width: (max ? Math.min(1, value / max) * 100 : 0) + "%" }}></i></span></div>`;
}

// A plain dialog. A press on the dark area closes it (a press, not a click: selecting text and letting go outside is a click there)
export function Modal({ title, note, width = "520px", onClose, foot, children }) {
  return html`<div class="scrim" onMouseDown=${(e) => e.target === e.currentTarget && onClose()}>
    <div class=${"modal" + (parseInt(width) <= 520 ? " small" : "")} role="dialog" aria-modal="true" aria-label=${title} style=${{ width: `min(${width}, 96vw)` }}>
      <header>${title}${note && html`<span class="faint modal-note">${note}</span>`}<div class="grow"></div><${CloseButton} onClick=${onClose}/></header>
      <div class="body">${children}</div>
      <footer>${foot}</footer>
    </div></div>`;
}
// Tab stays in the dialog on top: what is behind it is not to be operated
addEventListener("keydown", (e) => {
  if (e.key !== "Tab" || e.defaultPrevented) return;
  const top = [...document.querySelectorAll(".scrim")].pop();
  if (!top || document.activeElement?.closest(".layer")) return;
  const all = [...top.querySelectorAll("button, input, textarea, a[href], [tabindex]")].filter((x) => !x.disabled && x.tabIndex >= 0 && x.offsetParent);
  if (!all.length) return;
  const first = all[0], last = all[all.length - 1], at = document.activeElement;
  if (!top.contains(at) || at === (e.shiftKey ? first : last)) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
});

// A dialog with pages: names with icons on the left, one page on the right (设置, 项目设置)
export function PagedDialog({ title, note, pages, page, onPage, onClose, foot, children }) {
  const body = useRef(null), nav = useRef(null);
  useLayoutEffect(() => { if (body.current) body.current.scrollTop = 0; }, [page]);
  const at = pages.findIndex((p) => p.id === page);
  const key = (e) => {
    const d = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!d) return;
    e.preventDefault(); e.stopPropagation();
    onPage(pages[(at + d + pages.length) % pages.length].id);
    requestAnimationFrame(() => nav.current?.querySelector("[aria-selected=true]")?.focus());
  };
  return html`<div class="scrim" onMouseDown=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal paged" role="dialog" aria-modal="true" aria-label=${title}>
      <div class="paged-nav" role="tablist" aria-orientation="vertical" ref=${nav} onKeyDown=${key}>
        <div class="paged-title">${title}</div>
        ${note && html`<div class="paged-note">${note}</div>`}
        ${pages.map((p) => html`<button type="button" role="tab" aria-selected=${p.id === page} tabindex=${p.id === page ? 0 : -1} data-settings-page=${p.id}
          class=${"paged-tab" + (p.id === page ? " on" : "")} onClick=${() => onPage(p.id)}><${Icon} name=${p.icon}/><span>${p.label}</span></button>`)}
      </div>
      <div class="paged-main">
        <header>${pages[at]?.label}<div class="grow"></div><${CloseButton} onClick=${onClose}/></header>
        <div class="body" ref=${body} role="tabpanel">${children}</div>
        ${foot && html`<footer>${foot}</footer>`}
      </div>
    </div></div>`;
}

// A number box with − / ＋ steps drawn in the app's style (the system's spin arrows are tiny and grey).
// Typing and ↑ ↓ in the box work as before. onChange gets {target: {value}}.
export function NumberField({ value, step = 1, min, max, onChange, style, title }) {
  const dp = (String(step).split(".")[1] || "").length;
  const nudge = (d) => {
    let v = Math.round(((Number(value) || 0) + d * step) * 10 ** dp) / 10 ** dp;
    if (min != null) v = Math.max(Number(min), v);
    if (max != null) v = Math.min(Number(max), v);
    onChange({ target: { value: v.toFixed(dp) } });
  };
  return html`<span class="numstep" style=${style} title=${title}>
    <input type="number" step=${step} min=${min} max=${max} value=${value} onChange=${onChange}/>
    <button type="button" tabindex="-1" title="减小" onClick=${() => nudge(-1)}>−</button>
    <button type="button" tabindex="-1" title="增大" onClick=${() => nudge(1)}>＋</button></span>`;
}

const toHsv = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255), v = Math.max(r, g, b), d = v - Math.min(r, g, b);
  const h = !d ? 0 : v === r ? ((g - b) / d + 6) % 6 : v === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, v ? d / v : 0, v];
};
const toHex = ([h, s, v]) => "#" + [5, 3, 1].map((n) => { const k = (n + h / 60) % 6; return Math.round(255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1)))).toString(16).padStart(2, "0"); }).join("");
// any colour: saturation and brightness in the field, the hue in the strip below. Arrow keys move both.
function ColorPad({ value, onChange }) {
  const [c, setC] = useState(() => toHsv(value)); // kept here: a grey has no hue of its own to come back to
  useEffect(() => { if (toHex(c) !== value.toLowerCase()) setC(toHsv(value)); }, [value]);
  const set = (n) => { setC(n); onChange(toHex(n)); };
  const lim = (x) => Math.min(1, Math.max(0, x));
  const drag = (f) => ({
    onPointerDown: (e) => { if (e.button) return; e.currentTarget.setPointerCapture(e.pointerId); f(e); },
    onPointerMove: (e) => e.currentTarget.hasPointerCapture(e.pointerId) && f(e) });
  const at = (e) => { const r = e.currentTarget.getBoundingClientRect(); return [lim((e.clientX - r.left) / r.width), lim((e.clientY - r.top) / r.height)]; };
  const keys = (f) => (e) => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    if (d) { e.preventDefault(); e.stopPropagation(); f(d); }
  };
  return html`<div class="color-pad" tabindex="0" role="slider" aria-label="饱和度与明度" aria-valuenow=${Math.round(c[1] * 100)} aria-valuetext=${`饱和度 ${Math.round(c[1] * 100)}%，明度 ${Math.round(c[2] * 100)}%`}
      style=${{ background: `linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, ${toHex([c[0], 1, 1])})` }}
      ...${drag((e) => { const [x, y] = at(e); set([c[0], x, 1 - y]); })} onKeyDown=${keys(([x, y]) => set([c[0], lim(c[1] + x * 0.02), lim(c[2] + y * 0.02)]))}>
      <i style=${{ left: c[1] * 100 + "%", top: (1 - c[2]) * 100 + "%", background: toHex(c) }}></i></div>
    <div class="color-hue" tabindex="0" role="slider" aria-label="色相" aria-valuemin="0" aria-valuemax="360" aria-valuenow=${Math.round(c[0])}
      ...${drag((e) => set([Math.min(359.9, at(e)[0] * 360), c[1], c[2]]))} onKeyDown=${keys(([x, y]) => set([(c[0] + (x + y) * 4 + 360) % 360, c[1], c[2]]))}><i style=${{ left: (c[0] / 360) * 100 + "%" }}></i></div>`;
}

// A colour well: the character colours to pick from, any colour as #rrggbb, or the full picker.
export const SWATCHES = ["#e8590c", "#f08c00", "#fab005", "#74b816", "#2f9e44", "#0ca678", "#1098ad", "#1c7ed6",
  "#4263eb", "#7048e8", "#ae3ec9", "#d6336c", "#e03131", "#868e96"];
export function ColorField({ value, onChange, title = "更改颜色" }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [hex, setHex] = useState(value);
  const [more, setMore] = useState(false);
  const btn = useRef(null), box = useRef(null);
  const close = () => { setOpen(false); setPos(null); setMore(false); };
  useDismiss(open, [btn, box], close);
  useLayoutEffect(() => { if (open && box.current) setPos(place(btn.current, box.current)); }, [open, more]);
  useEffect(() => setHex(value), [value, open]);
  const ok = (c) => /^#[0-9a-f]{6}$/i.test(c);
  const pick = (c) => { close(); c.toLowerCase() !== (value || "").toLowerCase() && onChange({ target: { value: c } }); };
  const typed = () => ok(hex.trim()) && hex.trim().toLowerCase() !== (value || "").toLowerCase() && pick(hex.trim());
  return html`<button type="button" ref=${btn} class="swatch-btn" title=${title} style=${{ background: value }} onClick=${() => (open ? close() : setOpen(true))}>
    ${open && html`<${Layer}><div ref=${box} class="color-pop" style=${{ ...(pos || {}), visibility: pos ? "visible" : "hidden" }}>
      <div class="swatches">${SWATCHES.map((c) => html`<button type="button" class=${"swatch" + (c.toLowerCase() === (value || "").toLowerCase() ? " cur" : "")}
        style=${{ background: c }} title=${c} onClick=${() => pick(c)}></button>`)}</div>
      <div class="color-row">
        <span class="swatch" style=${{ background: ok(hex.trim()) ? hex.trim() : value, cursor: "default" }}></span>
        <input type="text" class="mono" value=${hex} spellcheck="false" onInput=${(e) => setHex(e.target.value)}
          aria-label="颜色代码" onKeyDown=${(e) => e.key === "Enter" && typed()} onBlur=${() => !more && typed()}/>
        ${more ? html`<button type="button" class="btn primary" disabled=${!ok(hex.trim())} onClick=${() => pick(hex.trim())}>使用</button>`
          : html`<button type="button" class="btn" onClick=${() => setMore(true)}>更多颜色</button>`}
      </div>
      ${more && html`<${ColorPad} value=${ok(hex.trim()) ? hex.trim() : value} onChange=${setHex}/>`}</div><//>`}
  </button>`;
}

// ---- confirm and prompt in a DubDuo window instead of the system's box
let dialogSet = () => {};
// resolves to true / false. ok: the action on the button (「删除」, not 「确定」); danger: it removes something
// no: the button that keeps things as they are (「取消」 unless that reads as the action itself)
export const ask = (msg, { ok = "确定", no = "取消", danger = false } = {}) => new Promise((res) => dialogSet({ msg, ok, no, danger, res }));
// resolves to the text typed, or null when cancelled
export const askText = (label, value = "", { ok = "确定", hint = "" } = {}) => new Promise((res) => dialogSet({ msg: label, input: String(value ?? ""), ok, no: "取消", hint, res }));

export function Dialogs() {
  const [d, set] = useState(null);
  const [text, setText] = useState("");
  const okRef = useRef(null), noRef = useRef(null), inRef = useRef(null);
  dialogSet = (v) => { setText(v.input ?? ""); set(v); };
  // Enter answers with the focused button: the action, except for a removal, where it keeps things as they are
  useLayoutEffect(() => { if (d) { if (d.input != null) { inRef.current.focus(); inRef.current.select(); } else (d.danger ? noRef : okRef).current.focus(); } }, [d]);
  if (!d) return null;
  const done = (v) => { set(null); d.res(v); };
  const ok = () => done(d.input != null ? (text.trim() || null) : true);
  const cancel = () => done(d.input != null ? null : false);
  const key = (e) => {
    e.stopPropagation(); // the editor's shortcuts and the window behind do not act while this asks
    if (e.key === "Escape") { e.preventDefault(); cancel(); }
    if (e.key === "Enter" && d.input != null && text.trim()) { e.preventDefault(); ok(); }
  };
  return html`<div class="scrim ask-scrim" onMouseDown=${(e) => e.target === e.currentTarget && cancel()} onKeyDown=${key}>
    <div class="modal small ask" role="alertdialog" aria-modal="true">
      <div class="body">
        ${d.input != null ? html`<label class="field">${d.msg}
          <input type="text" ref=${inRef} value=${text} onInput=${(e) => setText(e.target.value)}/></label>
          ${d.hint && html`<div class="hint">${d.hint}</div>`}` : html`<div class="ask-msg">${d.msg}</div>`}
      </div>
      <footer><button ref=${noRef} class="btn" onClick=${cancel}>${d.no}</button>
        <button ref=${okRef} class=${"btn " + (d.danger ? "bad" : "primary")} disabled=${d.input != null && !text.trim()} onClick=${ok}>${d.ok}</button></footer>
    </div></div>`;
}

// ---- tooltips: every title="…" shows in a DubDuo box after the pointer rests on it, instead of the system's
// box. The text stays on the element (moved to data-tip while the pointer is on it, so the system box stays away).
export function Tooltips() {
  const [tip, setTip] = useState(null);
  const [pos, setPos] = useState(null);
  const ref = useRef(null);
  useEffect(() => {
    let el = null, timer = 0;
    // the text is off the element for as long as the pointer is on it, also after the box is gone (a click, a key, another
    // window in front) and when a redraw writes it again: else the system shows its own box
    const take = () => { if (el && el.getAttribute("title")) { el.dataset.tip = el.getAttribute("title"); el.removeAttribute("title"); } };
    const seen = new MutationObserver(take);
    const restore = () => { seen.disconnect(); if (el && el.dataset.tip != null) { if (!el.hasAttribute("title")) el.setAttribute("title", el.dataset.tip); delete el.dataset.tip; } };
    const hide = () => { clearTimeout(timer); setTip(null); };
    const leave = () => { hide(); restore(); el = null; };
    const over = (e) => {
      const t = e.target.closest ? e.target.closest("[title], [data-tip]") : null;
      if (t === el) return;
      leave();
      const text = t && t.getAttribute("title");
      if (!text || !text.trim()) return;
      el = t; take();
      seen.observe(t, { attributes: true, attributeFilter: ["title"] });
      timer = setTimeout(() => { if (el === t && t.isConnected) setTip({ text: t.dataset.tip, r: t.getBoundingClientRect() }); }, 450);
    };
    const opts = [["pointerover", over], ["pointerdown", hide], ["scroll", hide], ["keydown", hide]];
    opts.forEach(([k, f]) => addEventListener(k, f, true));
    addEventListener("blur", hide);
    document.documentElement.addEventListener("pointerleave", leave);
    return () => {
      leave();
      opts.forEach(([k, f]) => removeEventListener(k, f, true));
      removeEventListener("blur", hide);
      document.documentElement.removeEventListener("pointerleave", leave);
    };
  }, []);
  useLayoutEffect(() => {
    if (!tip) { setPos(null); return; }
    const b = ref.current.getBoundingClientRect(), r = tip.r;
    const top = r.bottom + 6 + b.height < innerHeight - 4 ? r.bottom + 6 : r.top - 6 - b.height;
    setPos({ left: Math.max(4, Math.min(r.left + r.width / 2 - b.width / 2, innerWidth - b.width - 4)), top: Math.max(4, top) });
  }, [tip]);
  return tip && html`<div ref=${ref} class="tip" role="tooltip"
    style=${{ left: (pos ? pos.left : 0) + "px", top: (pos ? pos.top : 0) + "px", visibility: pos ? "visible" : "hidden" }}>${tip.text}</div>`;
}
