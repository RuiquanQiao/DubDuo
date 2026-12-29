// Shared bits: html, toast, stage names, the native bridge, job timing and the progress bar.
import { h, render, toChildArray } from "preact";
import htm from "htm";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { api, fmtSpan, fmtClock } from "./api.js";

export const html = htm.bind(h);

// settings of something (a project): a gear, drawn in the text colour
export const GearIcon = () => html`<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.3">
  <circle cx="8" cy="8" r="2.2"/><path d="M8 1.6v1.8M8 12.6v1.8M1.6 8h1.8M12.6 8h1.8M3.5 3.5l1.3 1.3M11.2 11.2l1.3 1.3M3.5 12.5l1.3-1.3M11.2 4.8l1.3-1.3" stroke-linecap="round"/>
  <circle cx="8" cy="8" r="4.6"/></svg>`;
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

// ======================================================================= Appearance (设置 › 外观; dubduo/themes.py)
// <html data-theme> is the choice, data-look the colours shown (跟随系统 resolves to 石墨 or 日光), data-size the type scale.
export const THEMES = [
  { id: "graphite", label: "石墨", help: "深色中性灰，与剪辑软件相同，长时间看画面不刺眼。" },
  { id: "midnight", label: "午夜", help: "深色偏蓝，比石墨更冷静。" },
  { id: "daylight", label: "日光", help: "浅色中性，适合明亮的环境。" },
  { id: "paper", label: "纸本", help: "浅色暖灰，像打印的配音台本，直角。" },
  { id: "system", label: "跟随系统", help: "Windows 使用深色模式时为石墨，使用浅色模式时为日光。" },
];
export const SIZES = [{ id: "compact", label: "紧凑" }, { id: "standard", label: "标准" }, { id: "large", label: "大" }];
const lightOS = () => matchMedia("(prefers-color-scheme: light)").matches;
export const lookOf = (theme) => (theme === "system" ? (lightOS() ? "daylight" : "graphite") : THEMES.some((t) => t.id === theme) ? theme : "graphite");

export function applyAppearance(theme, size) {
  const el = document.documentElement;
  if (theme) el.dataset.theme = theme;
  if (size) el.dataset.size = size;
  const look = lookOf(el.dataset.theme);
  if (el.dataset.look !== look) { el.dataset.look = look; dispatchEvent(new Event("dubduo-look")); }
  native()?.set_look?.(look);
}
// the frame around the window follows once the native bridge is there; 跟随系统 follows Windows while the program runs
addEventListener("pywebviewready", () => applyAppearance());
matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => document.documentElement.dataset.theme === "system" && applyAppearance());
applyAppearance();

// the current look, for what CSS can't colour by itself (canvas drawings read the tokens)
export function useLook() {
  const [look, set] = useState(document.documentElement.dataset.look);
  useEffect(() => { const on = () => set(document.documentElement.dataset.look); addEventListener("dubduo-look", on); return () => removeEventListener("dubduo-look", on); }, []);
  return look;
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
  if (job.status === "queued") return html`<span class="job-ctl"><button class="btn sm ghost" onClick=${(e) => send(e, "stop")}>取消</button></span>`;
  return html`<span class="job-ctl">
    ${job.status === "paused"
      ? html`<button class="btn sm" disabled=${sent === "resume"} onClick=${(e) => send(e, "resume")}>继续</button>`
      : html`<button class="btn sm" disabled=${pausing} title="在当前这批台词完成后暂停；暂停期间可照常编辑"
          onClick=${(e) => send(e, "pause")}>${pausing ? "暂停中…" : "暂停"}</button>`}
    <button class="btn sm danger" title="已完成的台词保留，未完成的部分可稍后继续处理" onClick=${(e) => send(e, "stop")}>终止</button></span>`;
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
// voiced before numbers and symbols were written out for the voice model (spoken.py NEEDS): the voice model
// read "2025" or "12k" in the language of the voice it imitates
export const takeUnspoken = (s) => {
  const t = s.takes.find((t) => t.id === s.take_id);
  return !!t && !t.said && /[0-9０-９%％$€£¥@&#+=＋/]/.test(t.text);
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
function place(anchor, box) {
  const a = anchor.getBoundingClientRect(), h = box.scrollHeight;
  const below = innerHeight - a.bottom - 8, above = a.top - 8;
  const up = h > below && above > below;
  const room = Math.max(120, Math.min(up ? above : below, 360));
  const w = Math.max(a.width, box.offsetWidth), tall = Math.min(h, room);
  const edge = (v) => Math.max(4, Math.min(v, innerHeight - tall - 4)); // an opener half out of view still gets a whole popup
  return { left: Math.max(4, Math.min(a.left, innerWidth - w - 4)) + "px", minWidth: a.width + "px", maxHeight: room + "px",
    [up ? "bottom" : "top"]: edge(up ? innerHeight - a.top + 4 : a.bottom + 4) + "px" };
}

const textOf = (c) => Array.isArray(c) ? c.map(textOf).join("") : c == null || typeof c === "boolean" ? "" : typeof c === "object" ? textOf(c.props && c.props.children) : String(c);

// A drop-down list. Written like a <select>: <${Select} value=… onChange=${(e) => …e.target.value}> with
// <option value=…> children. ↑ ↓ Home End move, Enter or Space picks, a letter jumps, Esc closes.
export function Select({ value, onChange, children, class: cls, disabled, title, style }) {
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
  const show = () => { if (disabled) return; setAct(at >= 0 ? at : opts.findIndex((o) => !o.disabled)); setOpen(true); };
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
  return html`<button type="button" ref=${btn} class=${"select" + (cls ? " " + cls : "") + (open ? " open" : "")} style=${style} disabled=${disabled}
      title=${title} role="combobox" aria-expanded=${open} onClick=${() => (open ? close() : show())} onKeyDown=${key}>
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

// A colour well: the character colours to pick from, any colour as #rrggbb, or the full picker.
export const SWATCHES = ["#e8590c", "#f08c00", "#fab005", "#74b816", "#2f9e44", "#0ca678", "#1098ad", "#1c7ed6",
  "#4263eb", "#7048e8", "#ae3ec9", "#d6336c", "#e03131", "#868e96"];
export function ColorField({ value, onChange, title = "更改颜色" }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [hex, setHex] = useState(value);
  const btn = useRef(null), box = useRef(null), more = useRef(null);
  const close = () => { setOpen(false); setPos(null); };
  useDismiss(open, [btn, box], close);
  useLayoutEffect(() => { if (open && box.current) setPos(place(btn.current, box.current)); }, [open]);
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
          onKeyDown=${(e) => e.key === "Enter" && typed()} onBlur=${typed}/>
        <button type="button" class="btn sm ghost" onClick=${() => more.current.click()}>更多颜色…</button>
        <input type="color" ref=${more} value=${value} class="hidden-color" tabindex="-1" onChange=${(e) => pick(e.target.value)}/>
      </div></div><//>`}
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
    const restore = () => { if (el && el.dataset.tip != null) { if (!el.hasAttribute("title")) el.setAttribute("title", el.dataset.tip); delete el.dataset.tip; } };
    const hide = () => { clearTimeout(timer); restore(); el = null; setTip(null); };
    const over = (e) => {
      const t = e.target.closest ? e.target.closest("[title]") : null;
      if (t === el) return;
      hide();
      const text = t && t.getAttribute("title");
      if (!text || !text.trim()) return;
      el = t;
      t.dataset.tip = text; t.removeAttribute("title");
      timer = setTimeout(() => { if (el === t && t.isConnected) setTip({ text, r: t.getBoundingClientRect() }); }, 450);
    };
    const opts = [["pointerover", over], ["pointerdown", hide], ["scroll", hide], ["keydown", hide]];
    opts.forEach(([k, f]) => addEventListener(k, f, true));
    addEventListener("blur", hide);
    document.documentElement.addEventListener("pointerleave", hide);
    return () => {
      hide();
      opts.forEach(([k, f]) => removeEventListener(k, f, true));
      removeEventListener("blur", hide);
      document.documentElement.removeEventListener("pointerleave", hide);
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
