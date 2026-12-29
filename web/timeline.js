import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { api, fmt } from "./api.js";
import { useLook, token, IconButton } from "./ui.js";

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
      <span>时间轴</span><span class="legend" title="上行为原声台词：拖动两端调整起止，虚线框表示画外音。下行为配音的实际位置：拖动可调整起点，红色表示超出时长，黄色表示语速偏快。">上行：原声台词　下行：配音　红色：超出时长　黄色：语速偏快</span>
      <div class="grow"></div>
      <button class="btn sm ghost" title="缩小时间轴" aria-label="缩小时间轴" onClick=${() => setZoom((z) => Math.max(10, z / 1.5))}>－</button>
      <button class="btn sm ghost" title="放大时间轴" aria-label="放大时间轴" onClick=${() => setZoom((z) => Math.min(400, z * 1.5))}>＋</button>
    </div>
    <div class="tl-scroll" ref=${scroller}>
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
