import { h, render } from "preact";
import { useEffect, useRef, useState, useCallback, useMemo } from "preact/hooks";
import htm from "htm";
import { api, fmt, syllables, FLAG_LABEL, STATUS_LABEL } from "./api.js";
import { Timeline } from "./timeline.js";

const html = htm.bind(h);

const Logo = () => html`<svg viewBox="0 0 32 32"><circle cx="11" cy="16" r="9" fill="#ff6b4a"/><circle cx="21" cy="16" r="9" fill="#4a8cff" fill-opacity=".85"/></svg>`;

let toastSet = () => {};
export const toast = (msg, err = false) => toastSet({ msg, err, t: Date.now() });

function Toast() {
  const [t, set] = useState(null);
  toastSet = set;
  useEffect(() => { if (t) { const id = setTimeout(() => set(null), t.err ? 7000 : 3000); return () => clearTimeout(id); } }, [t]);
  return t && html`<div class=${"toast" + (t.err ? " err" : "")} onClick=${() => set(null)}>${t.msg}</div>`;
}

const STAGES = [
  ["separated", "分离人声", "prepare"],
  ["transcribed", "日语识别", "transcribe"],
  ["diarized", "区分角色", "diarize"],
  ["translated", "翻译", "translate"],
  ["voiced", "配音", "voice"],
  ["rendered", "导出", "render"],
];
const ORDER = ["created", ...STAGES.map((s) => s[0])];

// ======================================================================= App

function App() {
  const [route, setRoute] = useState(location.hash.slice(1));
  useEffect(() => {
    const on = () => setRoute(location.hash.slice(1));
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const [showSettings, setShowSettings] = useState(false);
  const pid = route.startsWith("p/") ? decodeURIComponent(route.slice(2)) : null;
  return html`
    <div class="top">
      <div class="logo" onClick=${() => (location.hash = "")}><${Logo}/> DubDuo</div>
      <div class="crumb">${pid ? html`/ <b>${pid.replace(/_[0-9a-f]{8}$/, "")}</b>` : html`保留原声线的 AI 配音工作室`}</div>
      <div class="grow"></div>
      <${SystemBadge}/>
      <button class="btn ghost" onClick=${() => setShowSettings(true)}>⚙ 设置</button>
    </div>
    ${pid ? html`<${Editor} pid=${pid} key=${pid}/>` : html`<${Home} openSettings=${() => setShowSettings(true)} key=${showSettings}/>`}
    ${showSettings && html`<${Settings} onClose=${() => setShowSettings(false)}/>`}
    <${Toast}/>
  `;
}

function SystemBadge() {
  const [s, set] = useState(null);
  useEffect(() => { api.get("/api/system").then(set).catch(() => {}); }, []);
  if (!s) return null;
  const g = s.gpu;
  return html`<span class="pill ${g.cuda ? "ok" : "warn"}" title=${g.cuda ? `${g.name}，可用显存 ${g.free_gb}/${g.total_gb} GB` : "没检测到 NVIDIA 显卡，本地模型会很慢，建议在设置里使用 API"}>
    ${g.cuda ? `GPU ${g.total_gb}GB` : "CPU 模式"}</span>`;
}

// ======================================================================= Home

// First-run checklist: everything a non-technical user needs before the first project.
function SetupCheck({ openSettings }) {
  const [s, set] = useState(null);
  useEffect(() => { api.get("/api/system").then(set).catch(() => {}); }, []);
  if (!s) return null;
  const items = [
    [s.ffmpeg, "FFmpeg", s.ffmpeg ? "已找到" : html`没找到。下载 <a href="https://www.gyan.dev/ffmpeg/builds/" target="_blank">FFmpeg</a> 并加入 PATH，或在命令行运行 <span class="mono">winget install Gyan.FFmpeg</span>，然后重启 DubDuo。`],
    [s.gpu.cuda, "显卡", s.recommend.text],
    [s.llm_ok === true, "翻译模型", s.llm_ok === true ? "连接正常" : s.llm_ok === false ? html`上次测试失败。<a href="#" onClick=${(e) => { e.preventDefault(); openSettings(); }}>去设置</a>` : html`还没测试过。<a href="#" onClick=${(e) => { e.preventDefault(); openSettings(); }}>去设置里选一个并点「测试连接」</a>（本地 Ollama、DeepSeek、OpenAI 等都行）`],
  ];
  if (items.every((i) => i[0])) return null;
  return html`<div class="box setup"><h4>开始之前</h4>
    ${items.map(([ok, name, text]) => html`<div class="row"><span class=${"pill " + (ok ? "ok" : "warn")}>${ok ? "✓" : "!"} ${name}</span><span class="hint">${text}</span></div>`)}
  </div>`;
}

function Home({ openSettings }) {
  const [list, setList] = useState(null);
  const [creating, setCreating] = useState(false);
  const load = () => api.get("/api/projects").then(setList);
  useEffect(() => { load(); }, []);
  const stageName = (st) => (STAGES.find((s) => s[0] === st) || [, "新建"])[1];
  return html`<div class="home">
    <h1>你的配音项目</h1>
    <div class="dim">选一个视频，DubDuo 会把对白翻成英文，并尽量保留原配音演员的声线和表演。每一句都能单独改。</div>
    <${SetupCheck} openSettings=${openSettings}/>
    <div class="cards">
      <div class="card new" onClick=${() => setCreating(true)}><div style="font-size:26px">＋</div>新建项目</div>
      ${(list || []).map((p) => html`
        <div class="card" onClick=${() => (location.hash = "p/" + encodeURIComponent(p.id))}>
          <b>${p.name}</b>
          <div class="dim">${fmt(p.duration)} · ${p.lines} 句</div>
          <div><span class="pill ${p.stage === "rendered" ? "ok" : "blue"}">${stageName(p.stage)}</span></div>
        </div>`)}
    </div>
    ${creating && html`<${NewProject} onClose=${() => setCreating(false)}/>`}
  </div>`;
}

// ======================================================================= New project

const native = () => window.pywebview && window.pywebview.api;

function FileBrowser(props) {
  const [nat, setNat] = useState(!!native());
  useEffect(() => {
    if (nat) return;
    const on = () => setNat(true);
    addEventListener("pywebviewready", on);
    return () => removeEventListener("pywebviewready", on);
  }, []);
  if (!nat) return html`<${WebFileBrowser} ...${props}/>`;
  const pick = async () => { const p = await native().pick_file(props.accept || "video"); if (p) props.onPick(p); };
  return html`<div class="row">
    <button class="btn primary" onClick=${pick}>📂 选择视频文件…</button>
    <span class="mono dim grow" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${props.value || "还没选"}</span>
  </div>`;
}

function WebFileBrowser({ value, onPick, accept = "video" }) {
  const [dir, setDir] = useState(null);
  const [path, setPath] = useState(localStorage.lastDir || "");
  useEffect(() => { api.get("/api/fs?path=" + encodeURIComponent(path)).then(setDir).catch((e) => { toast(e.message, true); setPath(""); }); }, [path]);
  const isVideo = (n) => /\.(mkv|mp4|webm|mov|avi|flv|ts|m2ts)$/i.test(n);
  const isSub = (n) => /\.(ass|ssa|srt)$/i.test(n);
  const join = (a, b) => (a.endsWith("\\") ? a + b : a + "\\" + b);
  if (!dir) return html`<div class="fs"><div class="dim">加载中…</div></div>`;
  return html`<div>
    <div class="row" style="margin-bottom:6px">
      <input type="text" class="grow mono" value=${path} placeholder="路径，例如 E:\\video" onChange=${(e) => setPath(e.target.value)}/>
      ${dir.parent !== undefined && html`<button class="btn sm" onClick=${() => setPath(dir.parent || "")}>上一级</button>`}
    </div>
    <div class="fs">
      ${dir.dirs.map((d) => html`<div onClick=${() => { const p = dir.path ? join(dir.path, d) : d; localStorage.lastDir = p; setPath(p); }}>📁 ${d}</div>`)}
      ${dir.files.filter((f) => (accept === "video" ? isVideo(f.name) : isSub(f.name))).map((f) => {
        const full = join(dir.path, f.name);
        return html`<div class=${value === full ? "sel" : ""} onClick=${() => onPick(full)}>${accept === "video" ? "🎬" : "💬"} ${f.name} <span class="faint">${(f.size / 2 ** 20).toFixed(0)} MB</span></div>`;
      })}
    </div>
  </div>`;
}

const parseTime = (s) => {
  if (!s) return 0;
  const p = String(s).split(":").map(Number);
  return p.reduce((a, b) => a * 60 + b, 0);
};

function NewProject({ onClose }) {
  const [src, setSrc] = useState("");
  const [info, setInfo] = useState(null);
  const [f, setF] = useState({ name: "", start: "", duration: "05:00", audio_stream: 0, sub_ja: "", sub_ref: "", sub_ref_stream: null, honorifics: "keep", context: "", purpose: "private" });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target ? e.target.value : e });
  useEffect(() => {
    if (!src) return;
    setInfo(null);
    api.get("/api/probe?path=" + encodeURIComponent(src)).then((i) => {
      setInfo(i);
      const en = i.subtitles.find((s) => s.lang === "eng");
      const ja = i.sidecars.find((x) => /\.(ass|srt)$/i.test(x));
      setF((f) => ({ ...f, name: src.split("\\").pop().replace(/\.[^.]+$/, "").slice(0, 60), sub_ref_stream: en ? en.index : null,
        audio_stream: Math.max(0, i.audio.findIndex((a) => (a.tags || {}).language === "jpn")), sub_ja: ja && !en ? ja : "" }));
    }).catch((e) => toast(e.message, true));
  }, [src]);
  const go = async () => {
    setBusy(true);
    try {
      const r = await api.post("/api/projects", { ...f, source: src, start: parseTime(f.start), duration: parseTime(f.duration), sub_ref_stream: f.sub_ref_stream === "" ? null : f.sub_ref_stream });
      location.hash = "p/" + encodeURIComponent(r.project.id);
      onClose();
    } catch (e) { toast(e.message, true); setBusy(false); }
  };
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal">
      <header>新建配音项目<div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="section-title">1 · 选择视频</div>
        <${FileBrowser} value=${src} onPick=${setSrc}/>
        ${src && !info && html`<div class="dim">读取视频信息…</div>`}
        ${info && html`
          <div class="section-title">2 · 范围与轨道</div>
          <div class="row">
            <label class="field grow">项目名<input type="text" value=${f.name} onInput=${set("name")}/></label>
          </div>
          <div class="row">
            <label class="field">从（分:秒）<input type="text" placeholder="00:00" value=${f.start} onInput=${set("start")} style="width:110px"/></label>
            <label class="field">时长（分:秒，留空=整集）<input type="text" value=${f.duration} onInput=${set("duration")} style="width:110px"/></label>
            <span class="hint" style="align-self:flex-end">全片 ${fmt(info.duration)}。先做一小段试效果最快：5 分钟片段在 6GB 显卡上大约 15–25 分钟出完。</span>
          </div>
          <div class="row">
            <label class="field grow">原声音轨
              <select value=${f.audio_stream} onChange=${set("audio_stream")}>
                ${info.audio.map((a, i) => html`<option value=${i}>#${i} ${a.codec_name} ${(a.tags || {}).language || ""} ${(a.tags || {}).title || ""}</option>`)}
              </select></label>
          </div>
          <div class="section-title">3 · 字幕（可选，但很有用）</div>
          <label class="field">参考译文字幕（官方英文字幕等，用来帮 AI 理解意思和统一译名；带角色名的 ASS 还能直接认出谁在说话）
            <select value=${f.sub_ref_stream ?? ""} onChange=${(e) => setF({ ...f, sub_ref_stream: e.target.value === "" ? null : Number(e.target.value) })}>
              <option value="">不用内嵌字幕</option>
              ${info.subtitles.map((s) => html`<option value=${s.index}>内嵌 #${s.index} ${s.lang} ${s.title}</option>`)}
            </select></label>
          <label class="field">日语台词字幕（有的话就不用语音识别了，更准）
            <select value=${f.sub_ja} onChange=${set("sub_ja")}>
              <option value="">没有 · 用语音识别</option>
              ${info.sidecars.map((p) => html`<option value=${p}>${p.split("\\").pop()}</option>`)}
            </select></label>
          <div class="section-title">4 · 翻译风格</div>
          <div class="row">
            <label class="field">日语敬称
              <select value=${f.honorifics} onChange=${set("honorifics")}>
                <option value="keep">保留（Megumi-kun、Gojo-sensei）</option>
                <option value="adapt">意译成英语语气</option>
                <option value="drop">去掉</option>
              </select></label>
            <label class="field grow">作品 / 场景备注（给翻译的提示）
              <input type="text" placeholder="例：咒术回战第二季，怀玉篇。夏油说话冷静克制。" value=${f.context} onInput=${set("context")}/></label>
          </div>
          <label class="field">用途（只记录在项目里，方便你以后自己查）
            <select value=${f.purpose} onChange=${set("purpose")}>
              <option value="private">私人观看 / 学习</option>
              <option value="own">我自己的作品 / 我自己的声音</option>
              <option value="licensed">已获得版权方和配音演员授权</option>
            </select></label>
          <div class="hint">配音里会加一个人耳听不到的 AI 水印（可在设置里关掉）。公开发布 AI 克隆的声音前，请先确认你有权这么做。</div>`}
      </div>
      <footer>
        <span class="hint grow">创建后会自动跑完：分离人声 → 识别 → 区分角色 → 翻译 → 配音。中途随时可以开始改。</span>
        <button class="btn" onClick=${onClose}>取消</button>
        <button class="btn primary" disabled=${!info || busy} onClick=${go}>${busy ? "创建中…" : "开始"}</button>
      </footer>
    </div></div>`;
}

// ======================================================================= Settings

function Settings({ onClose }) {
  const [d, setD] = useState(null);
  const [test, setTest] = useState(null);
  const [rec, setRec] = useState(null);
  useEffect(() => { api.get("/api/settings").then(setD); api.get("/api/system").then((s) => setRec(s.recommend)); }, []);
  if (!d) return null;
  const s = d.settings;
  const upd = (path, v) => {
    const n = structuredClone(d);
    let o = n.settings;
    const ks = path.split(".");
    ks.slice(0, -1).forEach((k) => (o = o[k]));
    o[ks.at(-1)] = v;
    setD(n);
  };
  const preset = (k) => {
    const p = d.llm_presets[k];
    const n = structuredClone(d);
    n.settings.llm = { ...n.settings.llm, provider: k, base_url: p.base_url || n.settings.llm.base_url, model: p.model || n.settings.llm.model };
    setD(n);
  };
  const save = async () => {
    try { const r = await api.put("/api/settings", s); setD({ ...d, settings: r.settings }); toast("已保存"); onClose(); } catch (e) { toast(e.message, true); }
  };
  const runTest = async () => {
    setTest("…");
    await api.put("/api/settings", s);
    const r = await api.post("/api/settings/test-llm");
    setTest(r.ok ? "✓ " + JSON.stringify(r.reply) : "✗ " + r.error);
  };
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal">
      <header>设置<div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="hint">每个环节都可以单独选后端：本地模型（免费，用你的显卡）、你自己的 API Key、或 DubDuo 官方托管服务。可以混着用。</div>
        <div class="section-title">翻译模型（大语言模型）</div>
        <div class="chips">
          ${Object.entries(d.llm_presets).map(([k, p]) => html`<button class="btn sm ${s.llm.provider === k ? "on" : ""}" disabled=${k === "dubduo"} onClick=${() => preset(k)}>${p.label}</button>`)}
        </div>
        <div class="row">
          <label class="field grow">接口地址<input type="text" class="mono" value=${s.llm.base_url} onInput=${(e) => upd("llm.base_url", e.target.value)}/></label>
          <label class="field" style="width:220px">模型<input type="text" class="mono" value=${s.llm.model} onInput=${(e) => upd("llm.model", e.target.value)}/></label>
        </div>
        <div class="row">
          <label class="field grow">API Key（只存在本机 workspace/settings.json）<input type="password" value=${s.llm.api_key} placeholder=${s.llm.provider === "ollama" ? "Ollama 本地不需要" : "sk-…"} onInput=${(e) => upd("llm.api_key", e.target.value)}/></label>
          <button class="btn" style="align-self:flex-end" onClick=${runTest}>测试连接</button>
        </div>
        ${test && html`<div class="mono dim" style="white-space:pre-wrap">${test}</div>`}
        <div class="section-title">配音模型</div>
        <label class="field">本地声音克隆模型
          <select value=${s.tts.model} onChange=${(e) => upd("tts.model", e.target.value)}>
            ${Object.entries(d.tts_models).map(([k, v]) => html`<option value=${k}>${v}${rec && rec.tts === k ? "　← 推荐" : ""}</option>`)}
          </select></label>
        ${rec && html`<div class="hint">${rec.text}</div>`}
        <div class="section-title">语音识别</div>
        <label class="field">日语识别模型<input type="text" class="mono" value=${s.asr.model} onInput=${(e) => upd("asr.model", e.target.value)}/></label>
        <div class="hint">默认 litagin/anime-whisper：专门用动漫/游戏台词训练，对喊叫、喘息、口癖比通用 Whisper 准。</div>
        <div class="section-title">模型下载源</div>
        <label class="field">第一次用到时自动下载模型（约 10GB）。国内下载慢可以换镜像，重启 DubDuo 后生效。
          <select value=${s.hf_endpoint} onChange=${(e) => upd("hf_endpoint", e.target.value)}>
            <option value="">Hugging Face 官方</option>
            <option value="https://hf-mirror.com">hf-mirror.com（国内镜像）</option>
          </select></label>
        <div class="section-title">AI 水印</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.watermark} onChange=${(e) => upd("watermark", e.target.checked)}/>
          给配音加人耳听不到的 AI 水印（Meta AudioSeal），便于日后识别这是 AI 生成的声音</label>
      </div>
      <footer><button class="btn" onClick=${onClose}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`;
}

// ======================================================================= Editor

function useProject(pid) {
  const [p, setP] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [rate, setRate] = useState(4.3);
  const [merge, setMerge] = useState([]);
  const [hist, setHist] = useState({ undo: "", redo: "" });
  const [report, setReport] = useState({});
  const load = useCallback(async () => {
    const r = await api.get(`/api/projects/${encodeURIComponent(pid)}`);
    setP(r.project); setJobs(r.jobs); setRate(r.rate); setMerge(r.merge || []); setHist(r.history || { undo: "", redo: "" }); setReport(r.report || {});
    return r;
  }, [pid]);
  useEffect(() => { load().catch((e) => toast(e.message, true)); }, [load]);
  const active = jobs.find((j) => j.status === "running" || j.status === "queued");
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => load().catch(() => {}), 1500);
    return () => clearInterval(id);
  }, [active && active.id, load]);
  return { p, setP, jobs, active, load, rate, merge, hist, setHist, report };
}

function Editor({ pid }) {
  const { p, setP, jobs, active, load, rate, merge, hist, setHist, report } = useProject(pid);
  const [sel, setSel] = useState(null);
  const [listen, setListen] = useState("dub"); // dub | orig
  const [subs, setSubs] = useState(localStorage.subs || "both"); // both | tgt | src | none
  const [loop, setLoop] = useState(false); // learning: repeat the current line
  useEffect(() => { localStorage.subs = subs; }, [subs]);
  const [filter, setFilter] = useState("all");
  const [now, setNow] = useState(0);
  const videoRef = useRef();
  const audioRef = useRef();
  const lastJob = useRef(null);
  const base = `/api/projects/${encodeURIComponent(pid)}`;

  // notify on job completion
  useEffect(() => {
    const last = jobs.at(-1);
    if (!last) return;
    if (lastJob.current && lastJob.current.id === last.id && lastJob.current.status !== last.status) {
      if (last.status === "error") toast(last.error, true);
      else if (last.status === "done") toast(last.kind === "render" ? "导出完成" : "完成：" + last.kind);
    }
    lastJob.current = last;
  }, [jobs]);

  const segs = useMemo(() => (p ? [...p.segments].sort((a, b) => a.start - b.start) : []), [p]);
  const chars = useMemo(() => Object.fromEntries((p?.characters || []).map((c) => [c.id, c])), [p]);
  const seg = segs.find((s) => s.id === sel);
  const stale = p && p.edited_at > p.mixed_at;
  const hasDub = p && p.mixed_at > 0;
  const mediaV = (name, t) => `${base}/media/${name}?v=${t || 0}`;

  // keep the separate audio element in sync with the (muted) video
  useEffect(() => {
    const v = videoRef.current, a = audioRef.current;
    if (!v || !a) return;
    const sync = () => { if (Math.abs(a.currentTime - v.currentTime) > 0.12) a.currentTime = v.currentTime; };
    const onPlay = () => { sync(); a.play().catch(() => {}); };
    const onPause = () => a.pause();
    const onTime = () => { setNow(v.currentTime); sync(); };
    const onRate = () => (a.playbackRate = v.playbackRate);
    v.addEventListener("play", onPlay); v.addEventListener("pause", onPause); v.addEventListener("seeking", sync);
    v.addEventListener("timeupdate", onTime); v.addEventListener("ratechange", onRate);
    return () => { v.removeEventListener("play", onPlay); v.removeEventListener("pause", onPause); v.removeEventListener("seeking", sync); v.removeEventListener("timeupdate", onTime); v.removeEventListener("ratechange", onRate); };
  }, [p && p.stage !== "created", listen]);

  const seek = (t, play = false) => {
    const v = videoRef.current;
    if (!v) return;
    v.currentTime = Math.max(0, t);
    if (play) v.play();
  };

  const patchSeg = async (sid, data) => {
    try {
      const r = await api.patch(`${base}/segments/${sid}`, data);
      const upd = Object.fromEntries([r.segment, ...(r.moved || [])].map((s) => [s.id, s]));
      setP((p) => ({ ...p, segments: p.segments.map((s) => upd[s.id] || s), edited_at: Date.now() / 1000 }));
      if (r.moved && r.moved.length) toast(`另外 ${r.moved.length} 句声音几乎一样的也跟着改了（已标「说话人待确认」，可以顺手检查）`);
      markEdited();
      return r.segment;
    } catch (e) { toast(e.message, true); }
  };
  // result of an edit request: show it and enable undo (labels are refreshed on the next load)
  const markEdited = () => api.get(`${base}/history`).then(setHist).catch(() => {});
  const edited = (proj) => { setP(proj); markEdited(); };
  const [multi, setMulti] = useState([]); // shift-click range selection
  const bulkSpeaker = async (cid) => {
    try { const r = await api.post(`${base}/speakers/bulk`, { ids: multi, speaker: cid }); edited(r.project); toast(`已把 ${multi.length} 句设为 ${chars[cid].name}`); setMulti([]); }
    catch (e) { toast(e.message, true); }
  };
  const undoRedo = async (which) => {
    try {
      const r = await api.post(`${base}/${which}`);
      setP(r.project); setHist(r.history);
      toast(`${which === "undo" ? "已撤销" : "已重做"}：${r.label}`);
    } catch (e) { toast(e.message, true); }
  };
  const run = async (stage, body = {}) => {
    try { await api.post(`${base}/run/${stage}`, body); await load(); } catch (e) { toast(e.message, true); }
  };

  // play just this line in the chosen mode
  const lineAudio = useRef(new Audio());
  const playLine = (s, orig) => {
    const a = lineAudio.current;
    videoRef.current?.pause();
    a.src = `${base}/segments/${s.id}/preview?orig=${orig ? 1 : 0}&t=${Date.now()}`;
    a.play();
    const v = videoRef.current;
    if (v) { v.currentTime = Math.max(0, s.start - 0.6); }
  };

  // keyboard
  useEffect(() => {
    const on = (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName)) return;
      if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z")) { e.preventDefault(); undoRedo(e.shiftKey ? "redo" : "undo"); return; }
      if ((e.ctrlKey || e.metaKey) && e.key === "y") { e.preventDefault(); undoRedo("redo"); return; }
      const i = segs.findIndex((s) => s.id === sel);
      if (e.key === "ArrowDown" || e.key === "j") { e.preventDefault(); const n = segs[Math.min(i + 1, segs.length - 1)]; if (n) { setSel(n.id); seek(n.start - 0.3); } }
      if (e.key === "ArrowUp" || e.key === "k") { e.preventDefault(); const n = segs[Math.max(i - 1, 0)]; if (n) { setSel(n.id); seek(n.start - 0.3); } }
      if (e.key === " ") { e.preventDefault(); const v = videoRef.current; v && (v.paused ? v.play() : v.pause()); }
      if (e.key === "Enter" && seg) { e.preventDefault(); playLine(seg, false); }
      if (e.key === "o" && seg) { playLine(seg, true); }
      if (e.key === "Tab") { e.preventDefault(); setListen((l) => (l === "dub" ? "orig" : "dub")); }
      if (e.key === "l") setLoop((x) => !x);
      if (e.key === "Escape") setMulti([]);
      // 1–9: set the selected line's speaker to character #n and jump to the next line
      if (/^[1-9]$/.test(e.key) && p) {
        const c = p.characters[Number(e.key) - 1];
        if (!c) return;
        if (multi.length) { bulkSpeaker(c.id); return; }
        if (seg) {
          patchSeg(seg.id, { speaker: c.id });
          const n = segs[i + 1];
          if (n) { setSel(n.id); seek(n.start - 0.3); }
        }
      }
    };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, [segs, sel, seg, multi, p]);

  // follow playback in the list
  const playing = segs.find((s) => now >= s.start && now <= s.end);

  // learning mode: loop the selected line
  useEffect(() => {
    if (!loop || !seg) return;
    const v = videoRef.current;
    if (v && now > seg.end + 0.5) { v.currentTime = Math.max(0, seg.start - 0.4); }
  }, [loop, seg && seg.id, Math.floor(now * 10)]);

  if (!p) return html`<div class="empty-state">加载中…</div>`;
  const stageIdx = ORDER.indexOf(p.stage);
  const counts = {
    all: segs.length,
    issues: segs.filter((s) => s.flags.some((f) => f !== "short")).length,
    untranslated: segs.filter((s) => !s.tgt).length,
  };
  const shown = segs.filter((s) => filter === "all" || (filter === "issues" ? s.flags.some((f) => f !== "short") : filter === "untranslated" ? !s.tgt : s.speaker === filter));
  const audioSrc = listen === "orig" || !hasDub ? mediaV("audio.m4a") : mediaV("dub.m4a", p.mixed_at);
  const cur = playing && subs !== "none" && html`<div class="subtitle-overlay">
    ${(subs === "both" || subs === "tgt") && playing.tgt && html`<span>${playing.tgt}</span>`}
    ${(subs === "both" || subs === "src") && html`<span class=${subs === "both" ? "ja" : ""}>${playing.src}</span>`}</div>`;

  return html`<div class="editor">
    <div class="stagebar">
      ${STAGES.map(([st, label, stage], i) => html`
        <button class=${"stage " + (stageIdx > i ? "done" : stageIdx === i ? "cur" : "")} title="点击单独重跑这一步（锁定的句子不会被覆盖）"
          disabled=${!!active} onClick=${() => run(stage, stage === "voice" ? { regenerate: false } : {})}>
          ${stageIdx > i ? "✓" : i + 1} ${label}</button>`)}
      <div class="grow"></div>
      <button class="btn sm ghost" disabled=${!hist.undo} onClick=${() => undoRedo("undo")} title=${hist.undo ? `撤销（Ctrl+Z）：${hist.undo}` : "没有可撤销的操作"}>↶ 撤销</button>
      <button class="btn sm ghost" disabled=${!hist.redo} onClick=${() => undoRedo("redo")} title=${hist.redo ? `重做（Ctrl+Y）：${hist.redo}` : "没有可重做的操作"}>↷ 重做</button>
      <${GlossaryButton} p=${p} base=${base} setP=${edited} load=${load}/>
      <button class="btn" disabled=${!!active || !hasDub} onClick=${() => run("render", { kind: "all" })}>⤓ 导出视频</button>
    </div>
    ${active && html`<div class="jobbar"><div class="progress"><i style=${{ width: (active.progress * 100).toFixed(0) + "%" }}></i></div>
      <span>${active.message}</span><span class="faint">（可以一边改已完成的句子）</span></div>`}
    ${!active && jobs.at(-1)?.status === "error" && html`<div class="jobbar" style="color:var(--bad)">上一步出错：${jobs.at(-1).error}</div>`}

    <div class="left">
      <div class="player">
        ${p.stage !== "created" ? html`<video ref=${videoRef} src=${mediaV("video.mp4")} muted playsinline onClick=${(e) => (e.target.paused ? e.target.play() : e.target.pause())}></video>` : html`<div class="empty-state">准备中…</div>`}
        <audio ref=${audioRef} src=${audioSrc} preload="auto"></audio>
        ${cur}
      </div>
      <div class="transport">
        <button class="btn" onClick=${() => { const v = videoRef.current; v && (v.paused ? v.play() : v.pause()); }}>⏯</button>
        <span class="mono dim">${fmt(now)} / ${fmt(p.duration)}</span>
        <div class="seg-toggle" title="Tab 切换">
          <button class=${listen === "dub" ? "on" : ""} disabled=${!hasDub} onClick=${() => setListen("dub")}>英配</button>
          <button class=${listen === "orig" ? "on" : ""} onClick=${() => setListen("orig")}>日语原声</button>
        </div>
        ${stale && html`<button class="btn sm" disabled=${!!active} onClick=${() => run("mix")} title="改动过的句子在单句试听里已生效；整段播放需要重新合成">↻ 更新整段英配</button>`}
        <select class="btn sm" value=${subs} onChange=${(e) => setSubs(e.target.value)} title="画面字幕">
          <option value="both">双语字幕</option><option value="tgt">英文字幕</option><option value="src">日文字幕</option><option value="none">无字幕</option>
        </select>
        <button class="btn sm ${loop ? "on" : ""}" disabled=${!seg} onClick=${() => { setLoop(!loop); if (!loop && seg) seek(seg.start - 0.4, true); }} title="学英语：循环播放选中的这一句">🔁 单句循环</button>
        <select class="btn sm" onChange=${(e) => videoRef.current && (videoRef.current.playbackRate = Number(e.target.value))} title="播放速度">
          <option value="1">1×</option><option value="0.75">0.75×</option><option value="0.5">0.5×</option>
        </select>
        <div class="grow"></div>
        <span class="faint" style="font-size:11px"><span class="kbd">↑↓</span> 选句 <span class="kbd">Enter</span> 试听 <span class="kbd">O</span> 原声 <span class="kbd">Tab</span> 切换</span>
      </div>
      <div class="inspector">
        ${seg ? html`<${Inspector} key=${seg.id} p=${p} seg=${seg} chars=${chars} base=${base} rate=${rate} patchSeg=${patchSeg} playLine=${playLine} load=${load} busy=${!!active} setP=${edited}/>`
              : html`<${Overview} p=${p} base=${base} load=${load} setFilter=${setFilter} busy=${!!active} merge=${merge} report=${report} setP=${setP} onJump=${(id) => { const s = segs.find((x) => x.id === id); if (s) { setSel(id); seek(s.start - 0.3); } }}/>`}
      </div>
    </div>

    <div class="right">
      <div class="listbar">
        <button class="btn sm ${filter === "all" ? "on" : ""}" onClick=${() => setFilter("all")}>全部 ${counts.all}</button>
        <button class="btn sm ${filter === "issues" ? "on" : ""}" onClick=${() => setFilter("issues")}>⚠ 需要看 ${counts.issues}</button>
        ${counts.untranslated > 0 && html`<button class="btn sm ${filter === "untranslated" ? "on" : ""}" onClick=${() => setFilter("untranslated")}>未翻译 ${counts.untranslated}</button>`}
        ${p.characters.map((c) => html`<button class="btn sm ${filter === c.id ? "on" : ""}" onClick=${() => setFilter(c.id)}><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
      </div>
      <div class="list">
        ${shown.length === 0 && html`<div class="empty-state">${p.stage === "created" || p.stage === "separated" ? "正在处理，台词出来后会显示在这里。" : "没有符合条件的句子。"}</div>`}
        ${shown.map((s) => html`<${LineRow} key=${s.id} s=${s} n=${segs.indexOf(s) + 1} c=${chars[s.speaker]} sel=${s.id === sel} playing=${playing && playing.id === s.id}
          picked=${multi.includes(s.id)}
          onClick=${(e) => {
            if (e.shiftKey && sel) {
              const a = shown.findIndex((x) => x.id === sel), b = shown.indexOf(s);
              setMulti(shown.slice(Math.min(a, b), Math.max(a, b) + 1).map((x) => x.id));
              return;
            }
            if (e.ctrlKey) { setMulti((m) => (m.includes(s.id) ? m.filter((x) => x !== s.id) : [...m, s.id])); return; }
            setMulti([]);
            setSel(s.id === sel ? null : s.id); seek(s.start - 0.3);
          }}/>`)}
      </div>
      ${multi.length > 0 && html`<div class="listbar" style="border-top:1px solid var(--line);border-bottom:0;background:#172033">
        <span>已选 ${multi.length} 句，设为：</span>
        ${p.characters.map((c, k) => html`<button class="btn sm" onClick=${() => bulkSpeaker(c.id)}><span class="kbd">${k + 1}</span><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
        <div class="grow"></div><button class="btn sm ghost" onClick=${() => setMulti([])}>取消 Esc</button>
      </div>`}
    </div>

    <${Timeline} p=${p} segs=${segs} chars=${chars} base=${base} now=${now} sel=${sel} onSeek=${seek}
      onSelect=${(id) => setSel(id)} patchSeg=${patchSeg}/>
  </div>`;
}

const takeStale = (s) => { const t = s.takes.find((t) => t.id === s.take_id); return t && t.speaker && t.speaker !== s.speaker; };

function LineRow({ s, n, c, sel, playing, picked, onClick }) {
  const ref = useRef();
  useEffect(() => { if (sel && ref.current) ref.current.scrollIntoView({ block: "nearest" }); }, [sel]);
  const kept = (c && !c.dub) || s.mode === "original";
  const st = s.fit && s.fit.status && STATUS_LABEL[s.fit.status];
  return html`<div ref=${ref} class=${["line", sel && "sel", picked && "picked", playing && "playing", s.locked && "locked", kept && "kept"].filter(Boolean).join(" ")} onClick=${onClick}>
    <div class="n">${n}</div>
    <div class="t">${fmt(s.start)}<br/><span class="who" style=${{ color: c ? c.color : "var(--faint)" }}>${c ? c.name : "?"}</span></div>
    <div>
      <div class="src">${s.src || html`<span class="faint">（无识别结果）</span>`}</div>
      <div class=${"tgt" + (s.tgt ? "" : " empty")}>${kept ? html`<span class="faint">保留原声</span>` : s.tgt || "未翻译"}</div>
      <div class="meta">
        ${s.flags.filter((f) => f !== "overflow" && f !== "tight" && f !== "short").map((f) => FLAG_LABEL[f] && html`<span class="pill ${FLAG_LABEL[f][1]}">${FLAG_LABEL[f][0]}</span>`)}
        ${st && !kept && html`<span class="pill ${st[1]}">${st[0]}${s.fit.speed > 1.02 ? " " + s.fit.speed.toFixed(2) + "x" : ""}</span>`}
        ${s.takes.length > 1 && html`<span class="pill">${s.takes.length} 个版本</span>`}
        ${takeStale(s) && !kept && html`<span class="pill bad" title="改了说话人，现在的配音还是用原来那个角色的声音生成的">换了角色·需重配</span>`}
        ${s.note && html`<span class="pill blue" title=${s.note}>译注</span>`}
      </div>
    </div>
  </div>`;
}

// ---------------------------------------------------------------------- Inspector (one line)

const QUICK = [
  "更口语、更自然",
  "更符合这个角色的性格",
  "更短一点",
  "更有情绪",
  "更冷淡克制",
  "直译一点，别加戏",
  "这里有双关/梗，换个英语里也成立的说法",
];

function Inspector({ p, seg, chars, base, rate, patchSeg, playLine, load, busy, setP }) {
  const [src, setSrc] = useState(seg.src);
  const [tgt, setTgt] = useState(seg.tgt);
  const [instr, setInstr] = useState("");
  const [opts, setOpts] = useState(seg.candidates || []);
  const [thinking, setThinking] = useState(false);
  const [voicing, setVoicing] = useState(false);
  const dirty = src !== seg.src || tgt !== seg.tgt;
  const budget = Math.max(1, Math.round((seg.end - seg.start) * rate));
  const syl = syllables(tgt);
  const take = seg.takes.find((t) => t.id === seg.take_id);
  const c = chars[seg.speaker];

  const saveText = async () => {
    const changed = {};
    if (src !== seg.src) changed.src = src;
    if (tgt !== seg.tgt) changed.tgt = tgt;
    if (Object.keys(changed).length) await patchSeg(seg.id, changed);
    return changed;
  };
  const askAI = async (instruction) => {
    setThinking(true);
    try {
      await saveText();
      const r = await api.post(`${base}/segments/${seg.id}/retranslate`, { instruction: instruction ?? instr, n: 3 });
      setOpts(r.options);
    } catch (e) { toast(e.message, true); }
    setThinking(false);
  };
  const refit = async () => {
    setThinking(true);
    try { const r = await api.post(`${base}/segments/${seg.id}/refit`); setOpts(r.options); toast(`目标约 ${r.target} 个音节（${r.longer ? "加长" : "缩短"}）`); } catch (e) { toast(e.message, true); }
    setThinking(false);
  };
  const revoice = async (mode, n = 1) => {
    setVoicing(true);
    try {
      await saveText();
      const j = await api.post(`${base}/segments/${seg.id}/voice`, { mode, n });
      // poll job
      for (;;) {
        await new Promise((r) => setTimeout(r, 1000));
        const s = await api.get(`/api/jobs/${j.id}`);
        if (s.status === "done") break;
        if (s.status === "error") { toast(s.error, true); break; }
      }
      const r = await load();
      const fresh = r.project.segments.find((x) => x.id === seg.id);
      if (fresh) playLine(fresh, false);
    } catch (e) { toast(e.message, true); }
    setVoicing(false);
  };
  const useOpt = async (o) => { setTgt(o.en); await patchSeg(seg.id, { tgt: o.en, note: o.note || seg.note }); };
  const fitInfo = seg.fit && seg.fit.status ? STATUS_LABEL[seg.fit.status] : null;

  return html`
    <div class="box">
      <h4>
        <span>#${p.segments.indexOf(seg) + 1}</span>
        <span class="mono">${fmt(seg.start)} → ${fmt(seg.end)}（${(seg.end - seg.start).toFixed(2)}s）</span>
        <div class="grow"></div>
        <button class="btn sm" onClick=${() => playLine(seg, true)} title="O">▶ 原声</button>
        <button class="btn sm" disabled=${!take} onClick=${() => playLine(seg, false)} title="Enter">▶ 英配</button>
        <button class="btn sm ${seg.locked ? "on" : ""}" onClick=${() => patchSeg(seg.id, { locked: !seg.locked })} title="锁定后，整体重新翻译/配音时不会覆盖这一句">${seg.locked ? "🔒 已锁定" : "🔓 锁定"}</button>
      </h4>
      <div class="row">
        <label class="field" style="width:170px">角色 <span class="faint">（数字键 1–9 快速改）</span>
          <select value=${seg.speaker} onChange=${async (e) => {
            if (e.target.value !== "__new__") return patchSeg(seg.id, { speaker: e.target.value });
            const name = prompt("新角色叫什么？（只说了一两句的配角也可以单独建）", "");
            if (!name) { e.target.value = seg.speaker; return; }
            const r = await api.post(`${base}/characters`, { name });
            setP(r.project);
            await patchSeg(seg.id, { speaker: r.project.characters.at(-1).id });
          }}>
            <option value="">？未知</option>
            ${p.characters.map((c, k) => html`<option value=${c.id}>${k + 1}. ${c.name}</option>`)}
            <option value="__new__">＋ 新角色…</option>
          </select>
          ${seg.flags.includes("speaker_guess") && html`<button class="btn sm" style="margin-top:4px" onClick=${() => patchSeg(seg.id, { confirm_speaker: true })}>✓ 没错，就是 ${c ? c.name : "?"}</button>`}
        </label>
        <label class="field grow">日语原文（听错了就直接改）
          <input type="text" value=${src} onInput=${(e) => setSrc(e.target.value)} onBlur=${saveText}/></label>
      </div>
      ${seg.ref && html`<div class="hint">参考字幕：${seg.ref}</div>`}
      <label class="field">英文台词
        <textarea rows="2" value=${tgt} onInput=${(e) => setTgt(e.target.value)} onBlur=${saveText}></textarea></label>
      <div class="row hint">
        <span class=${Math.abs(syl - budget) > budget * 0.25 ? "" : ""} style=${{ color: syl > budget * 1.25 ? "var(--bad)" : syl < budget * 0.6 ? "var(--accent2)" : "var(--ok)" }}>${syl} 音节</span>
        <span>/ 原句时长约容纳 ${budget} 音节</span>
        ${seg.note && html`<span>· 译注：${seg.note}</span>`}
        ${dirty && html`<span style="color:var(--warn)">· 未保存（失焦自动保存）</span>`}
      </div>
    </div>

    <div class="box">
      <h4>让 AI 改这一句 ${thinking && html`<span class="faint">思考中…</span>`}</h4>
      <div class="row">
        <input type="text" class="grow" placeholder="哪里不对？例：夏油不会这么说话，更冷淡一点 / 这是双关 / “领域展开”要译成 Domain Expansion"
          value=${instr} onInput=${(e) => setInstr(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && askAI()}/>
        <button class="btn primary" disabled=${thinking} onClick=${() => askAI()}>重译</button>
      </div>
      <div class="chips">${QUICK.map((q) => html`<button class="btn sm" disabled=${thinking} onClick=${() => { setInstr(q); askAI(q); }}>${q}</button>`)}
        ${take && html`<button class="btn sm" disabled=${thinking} onClick=${refit} title="根据实际配音长度，让 AI 改写到刚好放得下">✂ 按时长改写</button>`}</div>
      ${opts.length > 0 && html`<div class="col">
        ${opts.map((o) => html`<div class="opt" onClick=${() => useOpt(o)}>
          <div class="grow"><div>${o.en}</div>${o.note && html`<div class="note">${o.note}</div>`}</div>
          <span class="pill ${Math.abs(o.syllables - budget) <= budget * 0.2 ? "ok" : "warn"}">${o.syllables} 音节</span>
        </div>`)}
        <div class="hint">点一条即可替换（不会自动重新配音）。</div>
      </div>`}
    </div>

    <div class="box">
      <h4>配音 ${voicing && html`<span class="faint">生成中…（单句约 5–15 秒）</span>`}</h4>
      ${c && !c.dub ? html`<div class="hint">「${c.name}」设置为保留日语原声。</div>` : html`
      <div class="row">
        <div class="seg-toggle">
          ${[["performance", "带原句情绪"], ["timbre", "只要音色"], ["original", "保留日语原声"]].map(([m, l]) => html`
            <button class=${(seg.mode || p.default_mode) === m ? "on" : ""} onClick=${() => patchSeg(seg.id, { mode: m })}>${l}</button>`)}
        </div>
        <div class="grow"></div>
        <button class="btn primary" disabled=${voicing || busy || !tgt || seg.mode === "original"} onClick=${() => revoice(seg.mode || undefined)}>${take ? "↻ 重新配音" : "生成配音"}</button>
        <button class="btn" disabled=${voicing || busy || !tgt || seg.mode === "original"} onClick=${() => revoice(seg.mode || undefined, 3)} title="一次生成 3 个版本挑最好的">×3</button>
      </div>
      <div class="hint">「带原句情绪」会把这一句的日语原声当作表演参考（喊叫、哽咽、耳语会跟着走）；如果声音变得不像角色，换成「只要音色」。</div>
      <label class="field">情绪参考用哪一句（默认用本句原声）
        <select value=${seg.perf_ref} onChange=${(e) => patchSeg(seg.id, { perf_ref: e.target.value })}>
          <option value="">本句原声</option>
          ${p.segments.filter((s) => s.speaker === seg.speaker && s.id !== seg.id).map((s) => html`<option value=${s.id}>${fmt(s.start)} ${s.src.slice(0, 24)}</option>`)}
        </select></label>`}
      ${seg.flags.includes("misread") && take && html`<div class="hint" style="color:var(--bad)">回听听到的是「${take.heard}」，和台词对不上。可以 ×3 多生成几个版本挑，或者把台词改简单一点。</div>`}
      ${seg.takes.length > 0 && html`<div class="takes">
        ${[...seg.takes].reverse().map((t, i) => html`<div class=${"take" + (t.id === seg.take_id ? " sel" : "")}>
          <input type="radio" checked=${t.id === seg.take_id} onChange=${() => patchSeg(seg.id, { take_id: t.id })}/>
          <button class="btn sm ghost" onClick=${() => { const a = new Audio(`${base}/media/${t.file}`); a.play(); }}>▶</button>
          <span class="grow" title=${t.text}>${t.text.slice(0, 48)}</span>
          <span class="pill">${t.mode === "performance" ? "带情绪" : "音色"}</span>
          <span class="pill" title="和角色声纹的相似度">像 ${(t.similarity * 100).toFixed(0)}%</span>
          ${t.wer >= 0 && html`<span class=${"pill " + (t.wer > 0.35 ? "bad" : "ok")} title=${"回听听到的是：" + t.heard}>${t.wer > 0.35 ? "念错?" : "念对"}</span>`}
          <span class="mono faint">${t.duration.toFixed(2)}s</span>
        </div>`)}
      </div>`}
    </div>

    ${take && html`<div class="box">
      <h4>时间 ${fitInfo && html`<span class="pill ${fitInfo[1]}">${fitInfo[0]}</span>`}</h4>
      <div class="hint">
        原句 ${(seg.end - seg.start).toFixed(2)}s · 配音 ${take.duration.toFixed(2)}s · 可用窗口 ${(seg.fit.window || 0).toFixed(2)}s
        ${seg.fit.speed > 1.01 ? ` · 已加速 ${seg.fit.speed.toFixed(2)}x` : ""}
        ${seg.fit.overflow > 0 ? ` · 仍溢出 ${seg.fit.overflow.toFixed(2)}s` : ""}
      </div>
      ${seg.fit.status === "overflow" && html`<div class="hint" style="color:var(--bad)">放不下：建议点上面的「✂ 按时长改写」，或者把这句标成画外音（允许多拖一点），或者手动加快。</div>`}
      ${seg.fit.status === "short" && html`<div class="hint">配音比原句短不少，可以「按时长改写」让 AI 加点语气词，或者不管它（很多时候短一点也自然）。</div>`}
      <div class="row">
        <label class="field">起点微调（秒）<input type="number" step="0.05" value=${seg.offset} style="width:90px" onChange=${(e) => patchSeg(seg.id, { offset: Number(e.target.value) })}/></label>
        <label class="field">语速<input type="number" step="0.02" min="0.8" max="1.5" value=${seg.speed} style="width:90px" onChange=${(e) => patchSeg(seg.id, { speed: Number(e.target.value) })}/></label>
        <label class="field">画面里能看到说话人的嘴吗
          <select value=${seg.offscreen === null || seg.offscreen === undefined ? "" : seg.offscreen ? "off" : "on"}
            onChange=${(e) => patchSeg(seg.id, { offscreen: e.target.value === "" ? null : e.target.value === "off" })}>
            <option value="">自动（${seg.auto_offscreen ? "画面里没人 → 画外音" : "画面里有人"}）</option>
            <option value="on">看得到嘴：严格卡时间</option>
            <option value="off">画外音 / 背对镜头：允许拖长 1.5 秒</option>
          </select></label>
      </div>
    </div>`}

    <div class="row">
      <button class="btn sm ghost" onClick=${async () => { const r = await api.post(`${base}/segments/${seg.id}/merge-next`); setP(r.project); }}>与下一句合并</button>
      <button class="btn sm ghost" onClick=${async () => {
        const at = prompt("在第几秒拆开？", ((seg.start + seg.end) / 2).toFixed(2));
        if (at) { try { const r = await api.post(`${base}/segments/${seg.id}/split`, { at: Number(at) }); setP(r.project); } catch (e) { toast(e.message, true); } }
      }}>拆分</button>
      <button class="btn sm ghost" onClick=${async () => { if (confirm("删除这一句？（原声会保留）")) { const r = await api.del(`${base}/segments/${seg.id}`); setP(r.project); } }}>删除</button>
    </div>`;
}

// ---------------------------------------------------------------------- Overview (no line selected)

function Overview({ p, base, load, setFilter, busy, merge, report, setP, onJump }) {
  const [lib, setLib] = useState([]);
  useEffect(() => { api.get("/api/library").then(setLib); }, []);
  const segsOf = (cid) => p.segments.filter((s) => s.speaker === cid);
  const patchChar = async (cid, data) => { try { await api.patch(`${base}/characters/${cid}`, data); load(); } catch (e) { toast(e.message, true); } };
  const issues = p.segments.filter((s) => s.flags.some((f) => f !== "short"));
  const stale = p.segments.filter((s) => takeStale(s));
  const guesses = p.segments.filter((s) => s.flags.includes("speaker_guess"));
  const st = (k) => p.segments.filter((s) => s.fit && s.fit.status === k).length;
  const voiced = p.segments.filter((s) => s.take_id).length;
  return html`
    <div class="box">
      <h4>概览</h4>
      <div class="row" style="flex-wrap:wrap;gap:6px">
        <span class="pill">${p.segments.length} 句</span>
        <span class="pill">${voiced} 句已配音</span>
        ${voiced > 0 && html`<span class="pill ok">贴合 ${st("ok") + st("stretched")}</span>
        <span class="pill warn">偏快 ${st("tight")}</span>
        <span class="pill bad">溢出 ${st("overflow")}</span>
        <span class="pill blue">偏短 ${st("short")}</span>`}
      </div>
      ${report.lines > 0 && html`<div class="qc">
        <div title="配音放进原句时间里、没有明显加速的比例"><b>${Math.round(report.fit_ok * 100)}%</b>贴合</div>
        <div title="加速超过 1.2 倍的句子比例（越低越自然）"><b class=${report.fast > 0.15 ? "warn" : ""}>${Math.round(report.fast * 100)}%</b>加速 >1.2×</div>
        <div title="英配响起的时间和原声优说话时间的重合度。人类配音平均约 66%"><b>${Math.round(report.overlap * 100)}%</b>与原声重合</div>
        <div title="用英语识别回听配音，和台词对不上的句子（漏词、念错、被截断）"><b class=${report.misread ? "bad" : ""}>${report.checked ? report.misread : "–"}</b>${report.checked ? "句念错" : "还没回听"}</div>
      </div>
      <div class="row hint">
        ${report.checked < report.lines && html`<button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/qc`); load(); }}>🎧 回听检查剩下的 ${report.lines - report.checked} 句</button>`}
        <span>回听用英语语音识别听一遍每句配音，找出漏词、念错、念到一半被截断的句子。</span>
      </div>`}
      ${issues.length > 0 && html`<div class="hint">有 ${issues.length} 句值得看一眼。<a href="#" onClick=${(e) => { e.preventDefault(); setFilter("issues"); }}>只看这些</a></div>`}
      <div class="hint">在右边点任意一句就能单独修改：改原文、让 AI 带着你的意见重译、重新配音、挑版本、调时间。</div>
    </div>
    <div class="box">
      <h4>角色</h4>
      <div class="hint">
        整理顺序：① 点 ▶ 听听每个角色是谁，改好名字 ② 同一个人被拆成两个就「合并到」 ③ 在右边列表里看「说话人待确认」的句子，选中后按数字键改。
        改一句时，声音几乎一样的其他句子会跟着改。Shift / Ctrl 点击可以多选，再按数字键一起改。
      </div>
      ${guesses.length > 0 && html`<div class="hint">还有 ${guesses.length} 句说话人不确定。</div>`}
      ${stale.length > 0 && html`<div class="row"><span class="hint" style="color:var(--warn)">${stale.length} 句改了角色，配音还是旧角色的声音。</span>
        <button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { only: stale.map((s) => s.id) }); load(); }}>重新配这 ${stale.length} 句</button></div>`}
      ${merge.length > 0 && html`<div class="hint">声音很像、可能是同一个人（比如同一角色平静时和喊叫时被分开了）：
        <div class="chips" style="margin-top:4px">${merge.filter((m) => p.characters.find((c) => c.id === m.a) && p.characters.find((c) => c.id === m.b)).map((m) => {
          const a = p.characters.find((c) => c.id === m.a), b = p.characters.find((c) => c.id === m.b);
          return html`<button class="btn sm" title=${`声纹相似度 ${m.sim}`} onClick=${async () => { await api.post(`${base}/characters/${b.id}/merge`, { into: a.id }); load(); }}>
            <span class="dot" style=${{ background: a.color }}></span>${a.name} ＋ <span class="dot" style=${{ background: b.color }}></span>${b.name}</button>`;
        })}</div></div>`}
      <div class="chars">
        ${p.characters.map((c) => html`<div class="char">
          <input type="color" value=${c.color} style="width:14px;height:14px;padding:0;border:0;background:none" onChange=${(e) => patchChar(c.id, { color: e.target.value })}/>
          <div class="row">
            <span class="kbd" title="选中一句后按这个数字键 = 设为这个角色">${p.characters.indexOf(c) + 1}</span>
            <button class="btn sm ghost" title="听听这个角色是谁（拼几句最清楚的原声）" onClick=${() => new Audio(`${base}/characters/${c.id}/sample?t=${Date.now()}`).play()}>▶</button>
            <input type="text" value=${c.name} style="width:120px" onChange=${(e) => patchChar(c.id, { name: e.target.value })}/>
            <span class="faint">${segsOf(c.id).length} 句</span>
            ${c.library_id && html`<span class="pill ok" title="已在跨集声音库中">声音库</span>`}
          </div>
          <div class="row">
            <label class="row" style="gap:4px;font-size:12px" title="关掉 = 这个角色保留日语原声"><input type="checkbox" checked=${c.dub} onChange=${(e) => patchChar(c.id, { dub: e.target.checked })}/>配音</label>
            <select class="btn sm" value="" onChange=${async (e) => { if (e.target.value) { await api.post(`${base}/characters/${c.id}/merge`, { into: e.target.value }); load(); } }}>
              <option value="">合并到…</option>
              ${p.characters.filter((x) => x.id !== c.id).map((x) => html`<option value=${x.id}>${x.name}</option>`)}
            </select>
            <button class="btn sm" title="存进跨集声音库：以后的项目会自动认出这个角色" onClick=${async () => {
              try { await api.post(`${base}/characters/${c.id}/save-to-library`, { series: "" }); toast(`「${c.name}」已存入声音库`); load(); } catch (e) { toast(e.message, true); }
            }}>存入声音库</button>
          </div>
        </div>`)}
        <button class="btn sm" style="align-self:flex-start" onClick=${async () => { await api.post(`${base}/characters`, { name: "新角色" }); load(); }}>＋ 添加角色</button>
      </div>
    </div>
    <div class="box">
      <h4>整体操作</h4>
      <div class="row" style="flex-wrap:wrap">
        <label class="field">默认配音方式
          <select value=${p.default_mode} onChange=${async (e) => { await api.patch(base, { default_mode: e.target.value }); load(); }}>
            <option value="performance">带原句情绪</option><option value="timbre">只要音色</option>
          </select></label>
        <label class="field">日语敬称
          <select value=${p.honorifics} onChange=${async (e) => { await api.patch(base, { honorifics: e.target.value }); load(); }}>
            <option value="keep">保留</option><option value="adapt">意译</option><option value="drop">去掉</option>
          </select></label>
      </div>
      <div class="row" style="flex-wrap:wrap">
        <button class="btn" disabled=${busy} onClick=${async () => { if (confirm("重新翻译所有未锁定的句子？")) { await api.post(`${base}/run/translate`, { only: p.segments.filter((s) => !s.locked).map((s) => s.id) }); load(); } }}>全部重译</button>
        <button class="btn" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { regenerate: true }); load(); }}>全部重新配音</button>
        <button class="btn" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, {}); load(); }}>补齐没配音的</button>
      </div>
      <div class="hint">锁定（🔒）的句子在整体操作中不会被改动。</div>
    </div>
    <${VocabBox} p=${p} base=${base} setP=${setP} onJump=${onJump}/>
    ${(p.usage.calls || 0) > 0 && html`<div class="hint">这个项目调用翻译模型 ${p.usage.calls} 次，共 ${((p.usage.prompt_tokens || 0) / 1000).toFixed(1)}k 输入 + ${((p.usage.completion_tokens || 0) / 1000).toFixed(1)}k 输出 token。本地配音、识别不花钱。</div>`}
    ${lib.length > 0 && html`<div class="box"><h4>跨集声音库</h4><div class="chips">${lib.map((v) => html`<span class="pill">${v.name} · ${v.n} 句</span>`)}</div></div>`}
    <${ExportBox} p=${p} base=${base}/>`;
}

function VocabBox({ p, base, setP, onJump }) {
  const [busy, setBusy] = useState(false);
  const make = async () => {
    setBusy(true);
    try { const r = await api.post(`${base}/vocab`, {}); setP(r.project); toast(`挑出 ${r.project.vocab.length} 个值得学的表达`); } catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  if (!p.segments.some((s) => s.tgt)) return null;
  return html`<div class="box">
    <h4>学英语：生词和表达 <div class="grow"></div>
      ${p.vocab.length > 0 && html`<a class="btn sm" href=${`${base}/vocab.csv`} download="vocab.csv" title="CSV，可以直接导入 Anki（正面：表达 + 原句，背面：中文 + 用法）">⤓ 导出 Anki 卡片</a>`}
      <button class="btn sm" disabled=${busy} onClick=${make}>${busy ? "AI 挑选中…" : p.vocab.length ? "重新挑" : "✨ 让 AI 从台词里挑"}</button></h4>
    ${p.vocab.length === 0 ? html`<div class="hint">从这集的英文台词里挑出值得学的习语、短语动词和地道说法，配中文解释。点一条会跳到那句台词，配合「🔁 单句循环」跟读。</div>`
      : html`<div class="vocab">${p.vocab.map((v) => html`<div class="v" onClick=${() => v.seg && onJump(v.seg)} title=${v.note}>
          <b>${v.en}</b><span>${v.zh}</span>${v.note && html`<span class="faint">${v.note}</span>`}</div>`)}</div>`}
  </div>`;
}

function ExportBox({ p, base }) {
  const [files, setFiles] = useState(null);
  useEffect(() => { api.get(`/api/export/${encodeURIComponent(p.id)}`).then(setFiles); }, [p.stage]);
  if (!files || !files.files.length) return null;
  return html`<div class="box"><h4>导出文件 ${native() && html`<button class="btn sm" onClick=${() => native().reveal(files.dir)}>在资源管理器中打开</button>`}</h4>
    <div class="hint mono">${files.dir}</div>
    ${files.files.map((f) => html`<div class="row"><a href=${`${base}/media/export/${f.name}`} download>${f.name}</a><span class="faint">${(f.size / 2 ** 20).toFixed(1)} MB</span></div>`)}
    <div class="hint">.mkv：英配 + 日语原声两条音轨（播放器里可切换）+ 英/日/双语字幕。.mp4：英配 + 烧录双语字幕，方便手机看。</div>
  </div>`;
}

function GlossaryButton({ p, base, setP, load }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(p.glossary);
  const [ctx, setCtx] = useState(p.context);
  const [suggesting, setSuggesting] = useState(false);
  useEffect(() => { setRows(p.glossary); setCtx(p.context); }, [open]);
  const save = async () => {
    const r = await api.patch(base, { glossary: rows.filter((g) => g.src && g.tgt), context: ctx });
    setP(r.project); setOpen(false);
    if (r.affected.length && confirm(`术语改了，有 ${r.affected.length} 句用到这些词。现在只重译这 ${r.affected.length} 句吗？（锁定的句子不动）`)) {
      await api.post(`${base}/run/translate`, { only: r.affected });
      toast(`正在重译 ${r.affected.length} 句`);
      load();
    } else toast("已保存。没用上新译名的句子会标「没用术语表译名」。");
  };
  return html`<button class="btn" onClick=${() => setOpen(true)}>📖 术语表 ${p.glossary.length ? `(${p.glossary.length})` : ""}</button>
    ${open && html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && setOpen(false)}><div class="modal">
      <header>术语表与作品设定<div class="grow"></div><button class="btn ghost" onClick=${() => setOpen(false)}>✕</button></header>
      <div class="body">
        <label class="field">作品 / 角色设定（翻译时每次都会带上）
          <textarea rows="4" value=${ctx} onInput=${(e) => setCtx(e.target.value)} placeholder="例：夏油杰：说话温和、冷静、略带讽刺，不用粗口。五条悟：轻佻、自信。"></textarea></label>
        <div class="section-title">人名 / 招式 / 专有名词</div>
        ${rows.map((g, i) => html`<div class="row">
          <input type="text" value=${g.src} placeholder="日语" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, src: e.target.value }; setRows(r); }}/>
          <span>→</span>
          <input type="text" value=${g.tgt} placeholder="英文" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, tgt: e.target.value }; setRows(r); }}/>
          <input type="text" class="grow" value=${g.note || ""} placeholder="备注（可选）" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, note: e.target.value }; setRows(r); }}/>
          <button class="btn sm ghost" onClick=${() => setRows(rows.filter((_, j) => j !== i))}>✕</button>
        </div>`)}
        <div class="row">
          <button class="btn sm" onClick=${() => setRows([...rows, { src: "", tgt: "", note: "" }])}>＋ 添加</button>
          <button class="btn sm" disabled=${suggesting} onClick=${async () => {
            setSuggesting(true);
            try { const r = await api.post(`${base}/glossary/suggest`); setRows([...rows, ...r.terms]); toast(`AI 找到 ${r.terms.length} 个词，检查一下再保存`); } catch (e) { toast(e.message, true); }
            setSuggesting(false);
          }}>${suggesting ? "AI 提取中…" : "✨ 让 AI 从台词里提取人名和术语"}</button>
        </div>
      </div>
      <footer><button class="btn" onClick=${() => setOpen(false)}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`}`;
}

render(html`<${App}/>`, document.getElementById("app"));
