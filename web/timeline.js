import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { api, fmt } from "./api.js";
import { useLook, token, Icon, IconButton } from "./ui.js";

const html = htm.bind(h);

// Waveform drawn from server-side peaks, in tiles: a single canvas wider than ~32k px stops
// rendering, and a whole episode at a close zoom is far wider than that.
const TILE = 4000;

function Wave({ base, name, pxPerSec, width, color, version }) {
  const [peaks, setPeaks] = useState(null);
  useEffect(() => { api.get(`${base}/peaks/${name}?v=${version || 0}`).then(setPeaks).catch(() => setPeaks(null)); }, [base, name, version]);
  const n = Math.ceil(width / TILE);
  return html`${Array.from({ length: n }, (_, k) => html`<${WaveTile} key=${k} x0=${k * TILE} w=${Math.min(TILE, width - k * TILE)}
    peaks=${peaks} pxPerSec=${pxPerSec} color=${color}/>`)}`;
}

function WaveTile({ x0, w, peaks, pxPerSec, color }) {
  const ref = useRef();
  const look = useLook(); // the colour is a theme token (--wave-vocals): drawn again when the theme changes
  useEffect(() => {
    const c = ref.current;
    if (!c || !peaks) return;
    const H = 28;
    c.width = w;
    c.height = H;
    const g = c.getContext("2d");
    g.clearRect(0, 0, w, H);
    g.fillStyle = color.startsWith("--") ? token(color) : color;
    const per = peaks.per_sec;
    for (let px = 0; px < w; px++) {
      const x = x0 + px;
      const i0 = Math.floor((x / pxPerSec) * per), i1 = Math.max(i0 + 1, Math.floor(((x + 1) / pxPerSec) * per));
      let m = 0;
      for (let i = i0; i < i1 && i < peaks.peaks.length; i++) m = Math.max(m, peaks.peaks[i]);
      const hgt = (m / 255) * (H - 2);
      g.fillRect(px, (H - hgt) / 2, 1, Math.max(hgt, 0.5));
    }
  }, [peaks, pxPerSec, w, x0, look]);
  return html`<canvas ref=${ref} class="wave" style=${{ left: x0 + "px", width: w + "px", height: "28px" }}></canvas>`;
}

// The whole episode in one line: where speech is, which part the timeline below shows, and the position. It is the seek
// bar and the timeline's scroll bar in one; with the timeline folded it is what is left. ← → while it has the focus.
function Whole({ segs, duration, now, view, onSeek }) {
  const ref = useRef(), canvas = useRef(), look = useLook(), [w, setW] = useState(0);
  useEffect(() => { const o = new ResizeObserver(() => setW(ref.current?.clientWidth || 0)); o.observe(ref.current); return () => o.disconnect(); }, []);
  useEffect(() => {
    const c = canvas.current, k = devicePixelRatio || 1, H = 20;
    if (!w) return;
    c.width = Math.round(w * k); c.height = H * k;
    const g = c.getContext("2d");
    g.scale(k, k);
    g.fillStyle = token("--wave-vocals");
    for (const s of segs) g.fillRect((s.start / duration) * w, 5, Math.max(((s.end - s.start) / duration) * w, 1), H - 10);
  }, [segs, duration, w, look]);
  const at = (e) => { const r = ref.current.getBoundingClientRect(); onSeek(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * duration); };
  const key = (e) => { const d = { ArrowLeft: -5, ArrowRight: 5 }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); onSeek(Math.min(duration, Math.max(0, now + d))); } };
  const pct = (t) => (duration ? Math.min(1, Math.max(0, t / duration)) * 100 : 0) + "%";
  return html`<div ref=${ref} class="tl-whole" role="slider" tabindex="0" aria-label="播放位置" aria-valuemin="0" aria-valuemax=${duration} aria-valuenow=${now} aria-valuetext=${`${fmt(now)} / ${fmt(duration)}`}
    onKeyDown=${key} onPointerDown=${(e) => { if (e.button) return; e.currentTarget.setPointerCapture(e.pointerId); at(e); }} onPointerMove=${(e) => e.currentTarget.hasPointerCapture(e.pointerId) && at(e)}>
    <canvas ref=${canvas}></canvas>
    ${view && html`<i class="tl-view" style=${{ left: pct(view[0]), width: pct(view[1] - view[0]) }}></i>`}
    <i class="tl-played" style=${{ width: pct(now) }}></i><i class="tl-knob" style=${{ left: pct(now) }}></i></div>`;
}

const LEGEND = `时间轴

顶部长条　整集，单击或拖动可跳转，浅色框为下方显示的范围
上行　原声台词，拖动两端可调整起止，虚线框为画外音
下行　配音的实际位置，拖动可调整起点
红色　超出时长
黄色　语速偏快

滚轮　左右移动
Ctrl+滚轮　缩放`;

export function Timeline({ p, segs, chars, base, now, sel, onSeek, onSelect, patchSeg, folded, onFold }) {
  const [zoom, setZoom] = useState(60); // px per second
  const scroller = useRef();
  const [drag, setDrag] = useState(null);
  const width = Math.ceil(p.duration * zoom) + 40;
  const x = (t) => t * zoom;

  // auto-scroll to keep the cursor visible while playing
  useEffect(() => {
    const s = scroller.current;
    if (!s || drag) return;
    const cx = x(now);
    if (cx < s.scrollLeft + 40 || cx > s.scrollLeft + s.clientWidth - 80) s.scrollLeft = cx - 120;
  }, [Math.floor(now * 2), zoom]);

  // drag: move dub start (offset) or resize line edges
  useEffect(() => {
    if (!drag) return;
    const move = (e) => setDrag((d) => ({ ...d, dx: (e.clientX - d.x0) / zoom }));
    const up = async () => {
      const d = drag;
      setDrag(null);
      if (Math.abs(d.dx || 0) < 0.01) return;
      const s = segs.find((s) => s.id === d.id);
      if (d.kind === "dub") await patchSeg(d.id, { offset: +(s.offset + d.dx).toFixed(3) });
      if (d.kind === "l") await patchSeg(d.id, { start: +(s.start + d.dx).toFixed(3) });
      if (d.kind === "r") await patchSeg(d.id, { end: +(s.end + d.dx).toFixed(3) });
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up, { once: true });
    return () => { removeEventListener("mousemove", move); removeEventListener("mouseup", up); };
  }, [drag && drag.id, drag && drag.kind]);

  // what part of the episode is in sight, for the line above
  const [view, setView] = useState(null);
  const look = () => { const s = scroller.current; if (s && s.clientWidth) setView([s.scrollLeft / zoom, (s.scrollLeft + s.clientWidth) / zoom]); };
  useEffect(() => { look(); const o = new ResizeObserver(look); o.observe(scroller.current); return () => o.disconnect(); }, [zoom, folded]);
  const zoomed = (f) => setZoom((z) => Math.min(400, Math.max(10, z * f)));
  useEffect(() => { // the wheel moves along the time, with Ctrl it zooms
    const s = scroller.current;
    const on = (e) => { e.preventDefault(); if (e.ctrlKey) zoomed(e.deltaY < 0 ? 1.25 : 0.8); else s.scrollLeft += e.deltaY + e.deltaX; };
    s.addEventListener("wheel", on, { passive: false });
    return () => s.removeEventListener("wheel", on);
  }, []);

  const click = (e) => {
    if (e.target !== e.currentTarget && !e.target.classList.contains("wave")) return;
    const r = scroller.current.getBoundingClientRect();
    onSeek((e.clientX - r.left + scroller.current.scrollLeft) / zoom);
  };
  const dd = (s, kind) => (drag && drag.id === s.id && drag.kind === kind ? drag.dx || 0 : 0);
  const ready = p.stage !== "created";

  return html`<div class=${"timeline" + (folded ? " folded" : "")}>
    <div class="tl-head">
      <${IconButton} icon=${folded ? "right" : "down"} size="text" class="sm" label=${folded ? "展开时间轴" : "收起时间轴"} onClick=${() => onFold(!folded)}/>
      <${Whole} segs=${segs} duration=${p.duration} now=${now} view=${folded ? null : view} onSeek=${onSeek}/>
      ${!folded && html`<${IconButton} icon="minus" size="text" class="sm" label="缩小（Ctrl+滚轮）" onClick=${() => zoomed(1 / 1.5)}/>
      <${IconButton} icon="plus" size="text" class="sm" label="放大（Ctrl+滚轮）" onClick=${() => zoomed(1.5)}/>
      <span class="tl-legend" title=${LEGEND} aria-label="时间轴说明"><${Icon} name="info"/></span>`}
    </div>
    <div class="tl-scroll" ref=${scroller} onScroll=${look}>
      <div class="tl-canvas" style=${{ width: width + "px" }} onMouseDown=${click}>
        ${ready && html`<div class="tl-row" style="top:0"><${Wave} base=${base} name="vocals" pxPerSec=${zoom} width=${width} color="--wave-vocals"/></div>`}
        ${segs.map((s) => {
          const c = chars[s.speaker];
          const l = x(s.start + dd(s, "l")), r = x(s.end + dd(s, "r"));
          const off = s.offscreen ?? s.auto_offscreen;
          return html`<div class=${"tl-seg" + (s.id === sel ? " sel" : "") + (off ? " off" : "")} title=${`${s.src}\n${s.tgt}${off ? "\n画外音：配音可延长 1.5 秒" : ""}`}
              style=${{ left: l + "px", width: Math.max(r - l, 3) + "px", top: "32px", background: (c ? c.color : "#555") + "55", borderColor: c ? c.color : "#555" }}
              onMouseDown=${(e) => { e.stopPropagation(); onSelect(s.id); onSeek(s.start - 0.2); }}>
            <div class="h l" onMouseDown=${(e) => { e.stopPropagation(); setDrag({ id: s.id, kind: "l", x0: e.clientX }); }}></div>
            <span class="srctext">${s.src}</span>
            <div class="h r" onMouseDown=${(e) => { e.stopPropagation(); setDrag({ id: s.id, kind: "r", x0: e.clientX }); }}></div>
          </div>`;
        })}
        ${segs.map((s) => {
          const t = s.takes.find((t) => t.id === s.take_id);
          if (!t || !s.fit || s.fit.start == null || s.mode === "original" || (chars[s.speaker] && !chars[s.speaker].dub)) return null;
          const st = s.fit.start + dd(s, "dub");
          const len = t.duration / (s.fit.speed || 1);
          return html`<div class=${"tl-dub " + (s.fit.status === "overflow" ? "overflow" : s.fit.status === "tight" ? "tight" : "")}
            title=${`${s.tgt}\n${len.toFixed(2)}s @ ${s.fit.speed}x`}
            style=${{ left: x(st) + "px", width: Math.max(x(len), 3) + "px", top: "64px" }}
            onMouseDown=${(e) => { e.stopPropagation(); onSelect(s.id); setDrag({ id: s.id, kind: "dub", x0: e.clientX }); }}></div>`;
        })}
        ${ready && html`<div class="tl-row" style="top:90px"><${Wave} base=${base} name="bgm" pxPerSec=${zoom} width=${width} color="--wave-bgm"/></div>`}
        <div class="tl-row label" style="top:118px">${Array.from({ length: Math.ceil(p.duration / 5) + 1 }, (_, i) => html`<span style=${{ position: "absolute", left: x(i * 5) + 2 + "px" }}>${fmt(i * 5)}</span>`)}</div>
        <div class="tl-cursor" style=${{ left: x(now) + "px" }}></div>
      </div>
    </div>
  </div>`;
}
