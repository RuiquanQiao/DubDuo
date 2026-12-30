// Clip picker for a new project: see the whole episode as a strip of frames + loudness, drag the
// two handles to choose a range (default: the whole episode), mark stretches to skip (opening song,
// next-episode preview …), and check any point by looking at the frame or listening to it.
import { Icon } from "./icons.js";
import { IconButton } from "./ui.js";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { api, fmt } from "./api.js";

const html = htm.bind(h);
const THUMBS = 24;
const SONG = /\b(op|ed|opening|ending)\b|オープニング|エンディング|片头|片尾|主题曲|予告|preview/i;

const clock = (t) => {
  t = Math.max(0, t || 0);
  const hh = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60);
  return (hh ? hh + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(s).padStart(2, "0");
};

export function ClipPicker({ path, info, stream, value, onChange }) {
  const dur = info.duration;
  const { start, end, skip } = value;
  const strip = useRef();
  const [cur, setCur] = useState(start);       // where the preview frame is
  const [shown, setShown] = useState(start);   // debounced: the frame actually requested
  const [env, setEnv] = useState(null);
  const [drag, setDrag] = useState(null);      // {kind: "start"|"end"|"skip", i, edge}
  const audio = useRef(new Audio());
  const q = (o) => Object.entries(o).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");

  useEffect(() => { setEnv(null); api.get(`/api/preview/envelope?${q({ path, stream })}`).then(setEnv).catch(() => {}); }, [path, stream]);
  useEffect(() => { const id = setTimeout(() => setShown(cur), 140); return () => clearTimeout(id); }, [cur]);
  useEffect(() => () => audio.current.pause(), []);

  const tAt = (clientX) => {
    const r = strip.current.getBoundingClientRect();
    return Math.min(dur, Math.max(0, ((clientX - r.left) / r.width) * dur));
  };
  const pct = (t) => (100 * t) / dur + "%";
  const set = (patch) => onChange({ ...value, ...patch });

  useEffect(() => {
    if (!drag) return;
    const move = (e) => {
      const t = Math.round(tAt(e.clientX) * 10) / 10;
      setCur(t);
      if (drag.kind === "start") set({ start: Math.min(t, end - 5) });
      else if (drag.kind === "end") set({ end: Math.max(t, start + 5) });
      else {
        const s = skip.map((x) => [...x]);
        const [a, b] = s[drag.i];
        s[drag.i] = drag.edge === 0 ? [Math.min(t, b - 1), b] : [a, Math.max(t, a + 1)];
        set({ skip: s });
      }
    };
    const up = () => setDrag(null);
    addEventListener("pointermove", move);
    addEventListener("pointerup", up, { once: true });
    return () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  }, [drag, value]);

  const listen = (t) => {
    const a = audio.current;
    a.src = `/api/preview/snippet?${q({ path, t: t.toFixed(1), stream })}`;
    a.play().catch(() => {});
  };
  const addSkip = (a, b) => set({ skip: [...skip, [Math.max(0, a), Math.min(dur, b)]].sort((x, y) => x[0] - y[0]) });
  const songs = (info.chapters || []).filter((c) => SONG.test(c.title));
  const kept = Math.max(0, end - start - skip.reduce((n, [a, b]) => n + Math.max(0, Math.min(b, end) - Math.max(a, start)), 0));
  const whole = start <= 0.05 && end >= dur - 0.05;

  return html`<div class="clip">
    <div class="clip-top">
      <div class="clip-frame">
        <img src=${`/api/preview/frame?${q({ path, t: shown.toFixed(1), w: 480 })}`} alt=""/>
        <span class="mono">${clock(cur)}</span>
      </div>
      <div class="col grow">
        <div class="row" style="flex-wrap:wrap">
          <span class="clip-range">${whole ? "整集" : `${clock(start)} – ${clock(end)}`}</span>
          <span class="dim">配音时长 ${clock(kept)}${skip.length ? `，已排除 ${skip.length} 段` : ""}</span>
        </div>
        <div class="row" style="flex-wrap:wrap">
          <button class="btn sm" onClick=${() => listen(cur)} title="从当前帧开始试听 6 秒"><${Icon} name="play" size="tag"/>试听</button>
          <button class="btn sm" onClick=${() => set({ start: Math.min(cur, end - 5) })}>设为起点</button>
          <button class="btn sm" onClick=${() => set({ end: Math.max(cur, start + 5) })}>设为终点</button>
          <button class="btn sm" onClick=${() => addSkip(cur, cur + 90)} title="从当前位置排除一段（默认 90 秒，约一首片头曲长度），之后可拖动红色区域两端调整">排除一段</button>
          <button class="btn sm" disabled=${whole && !skip.length} onClick=${() => set({ start: 0, end: dur, skip: [] })}>重置为整集</button>
        </div>
        ${songs.length > 0 && html`<div class="row hint">视频章节：${songs.map((c) => html`<button class="btn sm" onClick=${() => addSkip(c.start, c.end)}>排除「${c.title}」${clock(c.start)}</button>`)}</div>`}
        <div class="hint">在下方时间条上移动鼠标可预览画面，拖动两端的白色手柄选择范围。排除的段落（红色）不识别、不配音，保留原声。</div>
      </div>
    </div>
    <div class="clip-strip" ref=${strip}
      onPointerMove=${(e) => !drag && setCur(tAt(e.clientX))}
      onPointerDown=${(e) => { if (e.target === e.currentTarget || e.target.classList.contains("th")) setCur(tAt(e.clientX)); }}>
      <div class="thumbs">${Array.from({ length: THUMBS }, (_, i) => html`<div class="th"
        style=${{ backgroundImage: `url("/api/preview/frame?${q({ path, t: (((i + 0.5) * dur) / THUMBS).toFixed(1), w: 160 })}")` }}></div>`)}</div>
      ${env && html`<${Envelope} env=${env} dur=${dur}/>`}
      ${(info.chapters || []).map((c) => html`<div class="chap" style=${{ left: pct(c.start), width: pct(c.end - c.start) }} title=${c.title}>${c.title}</div>`)}
      <div class="dimmed" style=${{ left: 0, width: pct(start) }}></div>
      <div class="dimmed" style=${{ left: pct(end), right: 0 }}></div>
      ${skip.map(([a, b], i) => html`<div class="skip" style=${{ left: pct(a), width: pct(b - a) }} title=${`排除 ${clock(a)}–${clock(b)}`}>
        <i class="edge l" onPointerDown=${(e) => { e.stopPropagation(); setDrag({ kind: "skip", i, edge: 0 }); }}></i>
        <i class="edge r" onPointerDown=${(e) => { e.stopPropagation(); setDrag({ kind: "skip", i, edge: 1 }); }}></i></div>`)}
      <div class="handle" style=${{ left: pct(start) }} onPointerDown=${(e) => { e.stopPropagation(); setDrag({ kind: "start" }); }} title="起点"></div>
      <div class="handle" style=${{ left: pct(end) }} onPointerDown=${(e) => { e.stopPropagation(); setDrag({ kind: "end" }); }} title="终点"></div>
      <div class="cursor" style=${{ left: pct(cur) }}></div>
    </div>
    <div class="clip-ticks">${Array.from({ length: 7 }, (_, i) => html`<span style=${{ left: pct((i * dur) / 6) }}>${clock((i * dur) / 6)}</span>`)}</div>
    ${skip.length > 0 && html`<div class="chips">${skip.map(([a, b], i) => html`<span class="pill bad">排除 ${clock(a)}–${clock(b)}
      <${IconButton} icon="play" class="xs" size="tag" label="试听" onClick=${() => { setCur(a); listen(a); }}/>
      <${IconButton} icon="close" class="xs" size="tag" label="取消排除此段" onClick=${() => set({ skip: skip.filter((_, j) => j !== i) })}/></span>`)}</div>`}
  </div>`;
}

function Envelope({ env, dur }) {
  const ref = useRef();
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const W = c.clientWidth || 700, H = 26;
    c.width = W; c.height = H;
    const g = c.getContext("2d");
    g.fillStyle = "#4a8cff88";
    const n = env.peaks.length;
    for (let x = 0; x < W; x++) {
      const i0 = Math.floor((x / W) * n), i1 = Math.max(i0 + 1, Math.floor(((x + 1) / W) * n));
      let m = 0;
      for (let i = i0; i < i1; i++) m = Math.max(m, env.peaks[i]);
      const hh = (m / 255) * H;
      g.fillRect(x, H - hh, 1, hh);
    }
  }, [env]);
  return html`<canvas ref=${ref} class="env"></canvas>`;
}

export { clock };
