import { h, render } from "preact";
import { useEffect, useRef, useState, useCallback, useMemo } from "preact/hooks";
import htm from "htm";
import { api, fmt, fmtSpan, fmtClock, syllables, FLAG_LABEL, STATUS_LABEL, EMOTION, DELIVERY, emoCompare, verOld, verName } from "./api.js";
import { Timeline } from "./timeline.js";
import { ClipPicker } from "./clip.js";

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
  ["scripted", "剧本分析", "script"],
  ["translated", "翻译", "translate"],
  ["voiced", "配音", "voice"],
  ["rendered", "导出", "render"],
];
const ORDER = ["created", ...STAGES.map((s) => s[0])];

// ======================================================================= App

// the editor tells the top bar where we are: 项目 › 集
let setCrumb = () => {};

function App() {
  const [route, setRoute] = useState(location.hash.slice(1));
  const [crumb, _setCrumb] = useState(null);
  setCrumb = _setCrumb;
  useEffect(() => _setCrumb(null), [route]);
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
      <div class="crumb">${!pid ? html`保留原声的 AI 配音工作室` : crumb ? html`/ <a href="#" title="返回项目列表">${crumb.project}</a> / <b>${crumb.episode && `${crumb.episode}　`}${crumb.name}</b>` : ""}</div>
      <div class="grow"></div>
      <${SystemBadge}/>
      <button class="btn ghost" onClick=${() => setShowSettings(true)}>设置</button>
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
  return html`<span class="pill ${g.cuda ? "ok" : "warn"}" title=${g.cuda ? `${g.name}，可用显存 ${g.free_gb} / ${g.total_gb} GB` : "未检测到 NVIDIA 显卡。本地模型运行较慢，建议在设置中改用 API。"}>
    ${g.cuda ? `GPU ${g.total_gb} GB` : "CPU 模式"}</span>`;
}

// ======================================================================= Home

// First-run checklist: everything a non-technical user needs before the first project.
function SetupCheck({ openSettings }) {
  const [s, set] = useState(null);
  useEffect(() => { api.get("/api/system").then(set).catch(() => {}); }, []);
  if (!s) return null;
  const items = [
    [s.ffmpeg, "FFmpeg", s.ffmpeg ? "已安装" : html`未找到。请安装 <a href="https://www.gyan.dev/ffmpeg/builds/" target="_blank">FFmpeg</a> 并加入 PATH（或在命令行运行 <span class="path">winget install Gyan.FFmpeg</span>），然后重启 DubDuo。`],
    [s.gpu.cuda, "显卡", s.recommend.text],
    [s.llm_ok === true, "翻译模型", s.llm_ok === true ? "连接正常" : s.llm_ok === false ? html`上次连接测试未通过。<a href="#" onClick=${(e) => { e.preventDefault(); openSettings(); }}>打开设置</a>` : html`尚未配置。<a href="#" onClick=${(e) => { e.preventDefault(); openSettings(); }}>打开设置</a>，选择一个服务（本地 Ollama、DeepSeek、OpenAI 等）并测试连接。`],
  ];
  if (items.every((i) => i[0])) return null;
  return html`<div class="box setup"><h4>使用前检查</h4>
    ${items.map(([ok, name, text]) => html`<div class="row"><span class=${"pill " + (ok ? "ok" : "warn")}>${ok ? "✓" : "!"} ${name}</span><span class="hint">${text}</span></div>`)}
  </div>`;
}

function Home({ openSettings }) {
  const [list, setList] = useState(null);
  const [series, setSeries] = useState([]);
  const [ver, setVer] = useState(null);
  const [creating, setCreating] = useState(null); // null | {series_id}
  const [managing, setManaging] = useState(null); // series id
  const loadList = () => api.get("/api/projects").then((l) => setList(l.map((p) => (p.job ? { ...p, job: { ...p.job, _at: Date.now() } } : p))));
  const load = () => { loadList(); api.get("/api/series").then(setSeries); };
  useEffect(() => { load(); api.get("/api/version").then(setVer); }, []);
  const busy = (list || []).some((p) => p.job);
  useEffect(() => { // episodes being processed: keep their progress current
    if (!busy) return;
    const id = setInterval(() => loadList().catch(() => {}), 3000);
    return () => clearInterval(id);
  }, [busy]);
  const now = useNow(busy);
  const stageName = (st) => (STAGES.find((s) => s[0] === st) || [, "已创建"])[1];
  const card = (p) => {
    const vers = [p.created_with, ...(p.voice_versions || [])].filter((v) => v !== undefined);
    const old = ver && vers.some((v) => verOld(v, ver.version));
    return html`<div class="card" onClick=${() => (location.hash = "p/" + encodeURIComponent(p.id))}>
      <div class="title">${p.episode && html`<span class="ep">${p.episode}</span>`}${p.name}</div>
      <div class="dim mono">${fmt(p.duration)}　${p.lines} 句台词</div>
      ${p.job ? (() => {
        const t = jobTiming(p.job, now);
        return html`<div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
          <div class="dim" title=${p.job.message}>${p.job.status === "queued"
            ? `排队中${p.job.wait != null ? `，约 ${fmtSpan(Math.max(0, p.job.wait - (now - p.job._at) / 1000))}后开始` : ""}`
            : `${t.pct}%${t.step ? " · " + t.step.replace(/^步骤 \S+：/, "") : ""}　${t.rest == null ? "正在估算剩余时间" : `剩余约 ${fmtSpan(t.rest)}`}`}</div>`;
      })() : html`<div class="row"><span class="pill ${p.stage === "rendered" ? "ok" : "blue"}">${stageName(p.stage)}</span>
        ${old && html`<span class="pill warn" title="部分翻译或配音由旧版本生成。打开本集可查看涉及的台词和此后的改进。">${verName(p.voice_versions?.[0] || p.created_with)} 生成</span>`}</div>`}
    </div>`;
  };
  return html`<div class="home">
    <div class="row"><h1 class="grow">项目</h1>${ver && html`<span class="faint" title=${ver.build ? "构建 " + ver.build : ""}>DubDuo ${verName(ver.version)}</span>`}
      <button class="btn primary" onClick=${() => setCreating({})}>新建项目</button></div>
    <div class="lead">将视频对白译为英文，并以原配音演员的声线与表演重新配音。每句台词均可单独修改。一部作品为一个项目，各集共用角色、术语和声音库。</div>
    <${SetupCheck} openSettings=${openSettings}/>
    ${list && series.length === 0 && html`<div class="empty-state">尚无项目。选择「新建项目」并打开第一集的视频文件即可开始。</div>`}
    ${series.map((s) => html`<div class="series">
      <div class="series-head">
        <h2>${s.name}</h2>
        <span class="meta">${s.episodes.length} 集，声音库 ${s.voices.length} 个角色${s.cast.length ? `，角色表 ${s.cast.length} 人` : ""}</span>
        <div class="grow"></div>
        <button class="btn sm" onClick=${() => setManaging(s.id)}>项目设置</button>
      </div>
      <div class="cards" style="margin-top:10px">
        ${s.episodes.map((e) => card((list || []).find((p) => p.id === e.id) || e))}
        <div class="card new" onClick=${() => setCreating({ series_id: s.id })}><div style="font-size:20px">＋</div>添加一集</div>
      </div>
    </div>`)}
    ${creating && html`<${NewProject} preset=${creating} series=${series} onClose=${() => setCreating(null)}/>`}
    ${managing && html`<${SeriesPanel} sid=${managing} onClose=${() => { setManaging(null); load(); }}/>`}
  </div>`;
}

// ======================================================================= Project settings (a series: one show, many episodes)

function SeriesPanel({ sid, onClose }) {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState("");
  useEffect(() => { api.get(`/api/series/${sid}`).then(setS).catch((e) => toast(e.message, true)); }, [sid]);
  if (!s) return null;
  const upd = (k, v) => setS({ ...s, [k]: v });
  const rowEdit = (k, i, field, v) => { const r = [...s[k]]; r[i] = { ...r[i], [field]: v }; upd(k, r); };
  const save = async () => {
    try {
      await api.patch(`/api/series/${sid}`, { name: s.name, context: s.context, honorifics: s.honorifics,
        cast: s.cast.filter((c) => c.name), glossary: s.glossary.filter((g) => g.src && g.tgt) });
      toast("已保存"); onClose();
    } catch (e) { toast(e.message, true); }
  };
  const suggestCast = async () => {
    setBusy("cast");
    try { const r = await api.post(`/api/series/${sid}/cast/suggest`); upd("cast", [...s.cast, ...r.cast]); toast(r.cast.length ? `已列出 ${r.cast.length} 个角色，请核对后保存` : "模型未能识别这部作品，请手动添加角色"); }
    catch (e) { toast(e.message, true); }
    setBusy("");
  };
  const voice = async (v, act) => {
    if (act === "play") return new Audio(`/api/library/${v.id}/sample?t=${Date.now()}`).play();
    if (act === "del" && confirm(`从声音库删除「${v.name}」？已生成的配音不受影响。`)) {
      await api.del(`/api/library/${v.id}`); setS(await api.get(`/api/series/${sid}`));
    }
    if (act === "rename") {
      const name = prompt("新名称", v.name);
      if (name) { await api.patch(`/api/library/${v.id}`, { name }); setS(await api.get(`/api/series/${sid}`)); }
    }
  };
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal" style="width:min(900px,96vw)">
      <header>项目设置<span class="faint" style="font-weight:400">${s.name}</span><div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="row">
          <label class="field grow">项目名称<input type="text" value=${s.name} onInput=${(e) => upd("name", e.target.value)}/></label>
          <label class="field" title="新添加的集默认采用此设置">日语敬称
            <select value=${s.honorifics} onChange=${(e) => upd("honorifics", e.target.value)}>
              <option value="keep">保留</option><option value="adapt">意译</option><option value="drop">省略</option></select></label>
        </div>
        <label class="field">背景说明
          <textarea rows="3" value=${s.context} onInput=${(e) => upd("context", e.target.value)} placeholder="例：咒术回战第二季。怀玉篇为五条、夏油的高专时期回忆。"></textarea></label>
        <div class="field-help">翻译和剧本分析时随每一集提供给模型。</div>

        <div class="section-title">角色表</div>
        <div class="field-help">剧本分析识别角色名时从此表中选择；说话风格用于翻译。</div>
        <div class="table">
          ${s.cast.map((c, i) => html`<div class="row">
            <input type="text" style="flex:1 1 200px;min-width:0" value=${c.name} placeholder="英文名" onInput=${(e) => rowEdit("cast", i, "name", e.target.value)}/>
            <input type="text" style="flex:0 1 150px;min-width:0" value=${c.ja || ""} placeholder="日文写法" onInput=${(e) => rowEdit("cast", i, "ja", e.target.value)}/>
            <input type="text" style="flex:2 1 260px;min-width:0" value=${c.notes || ""} placeholder="说话风格，如自称、语气、口癖" onInput=${(e) => rowEdit("cast", i, "notes", e.target.value)}/>
            <button class="btn sm ghost" onClick=${() => upd("cast", s.cast.filter((_, j) => j !== i))}>✕</button></div>`)}
        </div>
        <div class="row">
          <button class="btn sm" onClick=${() => upd("cast", [...s.cast, { name: "", ja: "", notes: "" }])}>＋ 添加角色</button>
          <button class="btn sm" disabled=${!!busy} onClick=${suggestCast}>${busy === "cast" ? "生成中…" : "由 AI 列出主要角色"}</button>
          <span class="hint">导出一集时，已命名的角色会自动加入此表。</span>
        </div>

        <div class="section-title">声音库</div>
        <div class="field-help">从各集收集的角色原声片段。配音时可跨集选用参考音频。</div>
        ${s.voices.length === 0 ? html`<div class="hint">暂无角色。导出一集时，已命名角色的声音会自动存入；也可在编辑器的角色面板中手动存入。</div>`
          : html`<div class="table">${s.voices.map((v) => html`<div class="row">
              <button class="btn sm ghost" onClick=${() => voice(v, "play")} title="试听">▶</button>
              <b style="width:140px">${v.name}</b>
              <span class="faint grow">${v.clips} 个片段，来自 ${(v.episodes || []).length || 1} 集，声纹样本 ${v.n} 句</span>
              <button class="btn sm ghost" onClick=${() => voice(v, "rename")}>重命名</button>
              <button class="btn sm ghost" onClick=${() => voice(v, "del")}>删除</button></div>`)}</div>`}

        <div class="section-title">术语表</div>
        <div class="field-help">所有集共用。某一集的术语表中有同名条目时，该集以自己的为准。</div>
        <div class="table">
          ${s.glossary.map((g, i) => html`<div class="row">
            <input type="text" style="width:130px;flex:none" value=${g.src} placeholder="日文" onInput=${(e) => rowEdit("glossary", i, "src", e.target.value)}/><span>→</span>
            <input type="text" style="flex:1.2" value=${g.tgt} placeholder="英文" onInput=${(e) => rowEdit("glossary", i, "tgt", e.target.value)}/>
            <input type="text" style="flex:1.6;min-width:0" value=${g.note || ""} placeholder="备注" onInput=${(e) => rowEdit("glossary", i, "note", e.target.value)}/>
            <button class="btn sm ghost" onClick=${() => upd("glossary", s.glossary.filter((_, j) => j !== i))}>✕</button></div>`)}
        </div>
        <div class="row"><button class="btn sm" onClick=${() => upd("glossary", [...s.glossary, { src: "", tgt: "", note: "" }])}>＋ 添加术语</button></div>

        <div class="section-title">各集</div>
        <div class="table">${s.episodes.map((e) => html`<div class="row"><a class="grow" href=${"#p/" + encodeURIComponent(e.id)} onClick=${onClose}>${e.episode && `${e.episode}　`}${e.name}</a>
          <span class="faint" style="flex:none;white-space:nowrap">${e.lines} 句，${verName(e.created_with)} 创建</span></div>`)}</div>
        ${s.episodes.length !== 1 && html`<div class="row"><button class="btn sm ghost" onClick=${async () => {
          const ask = s.episodes.length ? `拆分项目「${s.name}」？每一集将各自成为一个项目，不再共用角色表和术语表。各集内容与声音库均保留。` : `删除空项目「${s.name}」？`;
          if (confirm(ask)) { await api.del(`/api/series/${sid}`); onClose(); }
        }}>${s.episodes.length ? "拆分项目" : "删除项目"}</button></div>`}
      </div>
      <footer><button class="btn" onClick=${onClose}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`;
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
    <button class="btn primary" onClick=${pick}>选择视频文件…</button>
    <span class="mono dim grow" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${props.value || "未选择"}</span>
  </div>`;
}

function WebFileBrowser({ value, onPick, accept = "video" }) {
  const [dir, setDir] = useState(null);
  const [path, setPath] = useState(localStorage.lastDir || "");
  useEffect(() => { api.get("/api/fs?path=" + encodeURIComponent(path)).then(setDir).catch((e) => { toast(e.message, true); setPath(""); }); }, [path]);
  const isVideo = (n) => /\.(mkv|mp4|webm|mov|avi|flv|ts|m2ts)$/i.test(n);
  const isSub = (n) => /\.(ass|ssa|srt)$/i.test(n);
  const join = (a, b) => (a.endsWith("\\") ? a + b : a + "\\" + b);
  if (!dir) return html`<div class="fs"><div class="dim">正在加载…</div></div>`;
  return html`<div>
    <div class="row" style="margin-bottom:6px">
      <input type="text" class="grow mono" value=${path} placeholder="文件夹路径，如 E:\\video" onChange=${(e) => setPath(e.target.value)}/>
      ${dir.parent !== undefined && html`<button class="btn sm" onClick=${() => setPath(dir.parent || "")}>上一级</button>`}
    </div>
    <div class="fs">
      ${dir.dirs.map((d) => html`<div onClick=${() => { const p = dir.path ? join(dir.path, d) : d; localStorage.lastDir = p; setPath(p); }}><span class="faint">▸</span>${d}</div>`)}
      ${dir.files.filter((f) => (accept === "video" ? isVideo(f.name) : isSub(f.name))).map((f) => {
        const full = join(dir.path, f.name);
        return html`<div class=${value === full ? "sel" : ""} onClick=${() => onPick(full)}><span class="grow">${f.name}</span><span class="faint mono">${(f.size / 2 ** 20).toFixed(0)} MB</span></div>`;
      })}
    </div>
  </div>`;
}

function NewProject({ onClose, preset = {}, series = [] }) {
  const [src, setSrc] = useState("");
  const [info, setInfo] = useState(null);
  // two jobs, never mixed: "新建项目" = a new show with its first episode; "添加一集" = one more episode of the show `series_id`
  const [f, setF] = useState({ name: "", audio_stream: 0, sub_ja: "", sub_ref: "", sub_ref_stream: null, honorifics: "keep", context: "", purpose: "private",
    series_id: preset.series_id || "", new_series: "", episode: "" });
  const [range, setRange] = useState(null); // {start, end, skip}
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target ? e.target.value : e });
  const inSeries = series.find((s) => s.id === f.series_id);
  const guessed = info && !inSeries && series.find((s) => s.id === info.series_guess);
  useEffect(() => {
    if (!src) return;
    setInfo(null); setRange(null);
    api.get("/api/probe?path=" + encodeURIComponent(src)).then((i) => {
      setInfo(i);
      setRange({ start: 0, end: i.duration, skip: [] });
      const en = i.subtitles.find((s) => s.lang === "eng");
      const ja = i.sidecars.find((x) => /\.(ass|srt)$/i.test(x));
      setF((f) => ({ ...f, name: src.split("\\").pop().replace(/\.[^.]+$/, "").slice(0, 60), sub_ref_stream: en ? en.index : null,
        audio_stream: Math.max(0, i.audio.findIndex((a) => (a.tags || {}).language === "jpn")), sub_ja: ja && !en ? ja : "",
        new_series: f.new_series || i.title_guess || "", episode: i.episode_guess || "" }));
    }).catch((e) => toast(e.message, true));
  }, [src]);
  const go = async () => {
    setBusy(true);
    try {
      const whole = range.start <= 0.05 && range.end >= info.duration - 0.05;
      const body = { ...f, source: src, start: range.start, duration: whole ? 0 : range.end - range.start, skip: range.skip,
        sub_ref_stream: f.sub_ref_stream === "" ? null : f.sub_ref_stream, series_id: inSeries ? inSeries.id : "",
        new_series: inSeries ? "" : f.new_series.trim() || f.name };
      if (inSeries) delete body.honorifics; // the series decides
      const r = await api.post("/api/projects", body);
      location.hash = "p/" + encodeURIComponent(r.project.id);
      onClose();
    } catch (e) { toast(e.message, true); setBusy(false); }
  };
  const minutes = range ? (range.end - range.start - range.skip.reduce((n, [a, b]) => n + Math.max(0, Math.min(b, range.end) - Math.max(a, range.start)), 0)) / 60 : 0;
  const [est, setEst] = useState(null); // {seconds, measured}: expected processing time on this machine
  useEffect(() => {
    if (!minutes) return;
    const id = setTimeout(() => api.get(`/api/estimate?minutes=${minutes.toFixed(2)}`).then(setEst).catch(() => {}), 250);
    return () => clearTimeout(id);
  }, [minutes.toFixed(1)]);
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal" style="width:min(940px,96vw)">
      <header>${inSeries ? "添加一集" : "新建项目"}${inSeries && html`<span class="faint" style="font-weight:400">${inSeries.name}</span>`}<div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="section-title">${inSeries ? "视频" : "第一集的视频"}</div>
        <${FileBrowser} value=${src} onPick=${setSrc}/>
        ${src && !info && html`<div class="dim">正在读取视频信息…</div>`}
        ${guessed && html`<div class="notice"><span>此视频可能是项目「${guessed.name}」的一集。添加到该项目后，可共用其角色表、术语表和声音库。</span>
          <button class="btn sm" onClick=${() => setF({ ...f, series_id: guessed.id })}>添加到该项目</button></div>`}
        ${info && html`
          ${!inSeries && html`<div class="section-title">项目</div>
            <div class="row"><label class="field grow">项目名称<input type="text" placeholder="例：咒术回战" value=${f.new_series} onInput=${set("new_series")}/></label></div>
            <div class="field-help">一部作品为一个项目。之后在项目中「添加一集」，各集即可共用角色表、术语表和声音库。</div>`}
          <div class="section-title">本集</div>
          <div class="row">
            <label class="field" style="width:110px">集数<input type="text" placeholder="S02E01" value=${f.episode} onInput=${set("episode")}/></label>
            <label class="field grow">标题<input type="text" value=${f.name} onInput=${set("name")}/></label>
          </div>
          ${inSeries && html`<div class="field-help">${inSeries.voices.length
            ? `项目声音库中已有 ${inSeries.voices.length} 个角色（${inSeries.voices.map((v) => v.name).join("、")}），本集可按声音自动识别。`
            : "本集与项目中的其他集共用角色表、术语表和声音库。"}</div>`}
          ${inSeries && !preset.series_id && html`<div class="row"><button class="btn sm ghost" onClick=${() => setF({ ...f, series_id: "" })}>改为新建项目</button></div>`}
          <div class="section-title">配音范围</div>
          <${ClipPicker} path=${src} info=${info} stream=${f.audio_stream} value=${range} onChange=${setRange}/>
          <div class="field-help">配音时长 ${fmtSpan(minutes * 60)}，预计处理 ${est ? fmtSpan(est.seconds) : "…"}${est && !est.measured ? "（按 6 GB 显卡估算，处理过一集后按本机实际速度估算）" : "（按本机此前的处理速度估算）"}。处理在后台进行，台词识别完成后即可开始编辑。</div>
          <div class="row">
            <label class="field grow">原声音轨
              <select value=${f.audio_stream} onChange=${(e) => setF({ ...f, audio_stream: Number(e.target.value) })}>
                ${info.audio.map((a, i) => html`<option value=${i}>#${i} ${a.codec_name} ${(a.tags || {}).language || ""} ${(a.tags || {}).title || ""}</option>`)}
              </select></label>
          </div>
          <div class="section-title">字幕（可选）</div>
          <label class="field">参考译文
            <select value=${f.sub_ref_stream ?? ""} onChange=${(e) => setF({ ...f, sub_ref_stream: e.target.value === "" ? null : Number(e.target.value) })}>
              <option value="">不使用</option>
              ${info.subtitles.map((s) => html`<option value=${s.index}>内嵌字幕 #${s.index} ${s.lang} ${s.title}</option>`)}
            </select></label>
          <div class="field-help">官方英文字幕等，用于理解语义和统一译名。带角色名的 ASS 字幕还可直接确定说话人。</div>
          <label class="field">日文台词字幕
            <select value=${f.sub_ja} onChange=${set("sub_ja")}>
              <option value="">不使用（语音识别）</option>
              ${info.sidecars.map((p) => html`<option value=${p}>${p.split("\\").pop()}</option>`)}
            </select></label>
          <div class="field-help">提供日文字幕时跳过语音识别，台词更准确。</div>
          <div class="section-title">翻译</div>
          <div class="row">
            ${!inSeries && html`<label class="field">日语敬称
              <select value=${f.honorifics} onChange=${set("honorifics")}>
                <option value="keep">保留（Megumi-kun、Gojo-sensei）</option>
                <option value="adapt">意译为英文语气</option>
                <option value="drop">省略</option>
              </select></label>`}
            <label class="field grow">${inSeries ? "本集备注" : "背景说明"}
              <input type="text" placeholder=${inSeries ? "例：本集为夏油离开高专的一集" : "例：咒术回战第二季，怀玉篇。夏油说话冷静克制。"} value=${f.context} onInput=${set("context")}/></label>
          </div>
          <div class="field-help">${inSeries ? "项目的背景说明会自动提供给模型，此处只需补充本集的情况。" : "保存为项目的背景说明，翻译和剧本分析时随每一集提供给模型。"}</div>
          <label class="field">用途
            <select value=${f.purpose} onChange=${set("purpose")}>
              <option value="private">个人观看与学习</option>
              <option value="own">本人原创内容或本人声音</option>
              <option value="licensed">已获版权方及配音演员授权</option>
            </select></label>
          <div class="field-help">仅记录在本集中，供日后查阅。配音中会嵌入人耳不可闻的 AI 水印（可在设置中关闭）。公开发布克隆声音前，请确认已获授权。</div>`}
      </div>
      <footer>
        <span class="hint grow">${inSeries ? "添加" : "创建"}后自动依次执行：分离人声、日语识别、区分角色、剧本分析、翻译、配音。处理期间即可编辑已完成的部分。</span>
        <button class="btn" onClick=${onClose}>取消</button>
        <button class="btn primary" disabled=${!info || !range || busy} onClick=${go}>${busy ? (inSeries ? "正在添加…" : "正在创建…") : inSeries ? "添加" : "创建项目"}</button>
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
    setTest(r.ok ? "连接正常：" + JSON.stringify(r.reply) : "连接失败：" + r.error);
  };
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal">
      <header>设置<div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="hint">每个环节可分别选择本地模型（免费，使用本机显卡）、自有 API Key 或 DubDuo 托管服务，并可混合使用。</div>
        <div class="section-title">翻译与剧本分析模型</div>
        <div class="chips">
          ${Object.entries(d.llm_presets).map(([k, p]) => html`<button class="btn sm ${s.llm.provider === k ? "on" : ""}" disabled=${k === "dubduo"} onClick=${() => preset(k)}>${p.label}</button>`)}
        </div>
        <div class="row">
          <label class="field grow">接口地址<input type="text" class="mono" value=${s.llm.base_url} onInput=${(e) => upd("llm.base_url", e.target.value)}/></label>
          <label class="field" style="width:220px">模型<input type="text" class="mono" value=${s.llm.model} onInput=${(e) => upd("llm.model", e.target.value)}/></label>
        </div>
        <div class="row">
          <label class="field grow" title="仅保存在本机 workspace/settings.json">API Key<input type="password" value=${s.llm.api_key} placeholder=${s.llm.provider === "ollama" ? "本地 Ollama 无需填写" : "sk-…"} onInput=${(e) => upd("llm.api_key", e.target.value)}/></label>
          <button class="btn" style="align-self:flex-end" onClick=${runTest}>测试连接</button>
        </div>
        ${test && html`<div class="path" style="white-space:pre-wrap">${test}</div>`}
        <div class="section-title">配音模型</div>
        <label class="field">声音克隆模型
          <select value=${s.tts.model} onChange=${(e) => upd("tts.model", e.target.value)}>
            ${Object.entries(d.tts_models).map(([k, v]) => html`<option value=${k}>${v}${rec && rec.tts === k ? "（推荐）" : ""}</option>`)}
          </select></label>
        ${rec && html`<div class="hint">${rec.text}</div>`}
        <div class="section-title">语音识别</div>
        <label class="field">日语识别模型<input type="text" class="mono" value=${s.asr.model} onInput=${(e) => upd("asr.model", e.target.value)}/></label>
        <div class="field-help">默认 litagin/anime-whisper。该模型以动画与游戏台词训练，识别喊叫、喘息和口癖的准确率高于通用 Whisper。</div>
        <div class="section-title">模型下载源</div>
        <label class="field">下载源
          <select value=${s.hf_endpoint} onChange=${(e) => upd("hf_endpoint", e.target.value)}>
            <option value="">Hugging Face 官方</option>
            <option value="https://hf-mirror.com">hf-mirror.com（国内镜像）</option>
          </select></label>
        <div class="field-help">模型在首次使用时自动下载，共约 10 GB。更改后需重启 DubDuo。</div>
        <div class="section-title">AI 水印</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.watermark} onChange=${(e) => upd("watermark", e.target.checked)}/>
          在配音中嵌入人耳不可闻的 AI 水印（Meta AudioSeal），用于识别 AI 生成的声音</label>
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
  const [extra, setExtra] = useState({ versions: null, series: null, arousal: {} });
  const load = useCallback(async () => {
    const r = await api.get(`/api/projects/${encodeURIComponent(pid)}`);
    setP(r.project); setJobs(r.jobs.map((j) => ({ ...j, _at: Date.now() }))); setRate(r.rate); setMerge(r.merge || []); setHist(r.history || { undo: "", redo: "" }); setReport(r.report || {});
    setExtra({ versions: r.versions, series: r.series, arousal: r.arousal || {} });
    return r;
  }, [pid]);
  useEffect(() => { load().catch((e) => toast(e.message, true)); }, [load]);
  const active = jobs.find((j) => j.status === "running" || j.status === "queued");
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => load().catch(() => {}), 1500);
    return () => clearInterval(id);
  }, [active && active.id, load]);
  return { p, setP, jobs, active, load, rate, merge, hist, setHist, report, ...extra };
}

// ticks once a second between polls, so the clock and the countdown move smoothly
function useNow(on) {
  const [, setT] = useState(0);
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setT((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [on]);
  return Date.now();
}

// what the user needs while a job runs: how far, which step, how long it has taken, how long it will still take
function jobTiming(job, now) {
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

function JobBar({ job }) {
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

function Editor({ pid }) {
  const { p, setP, jobs, active, load, rate, merge, hist, setHist, report, versions, series, arousal } = useProject(pid);
  useEffect(() => { if (p) setCrumb({ project: series?.name || "", episode: p.episode, name: p.name }); }, [p?.name, p?.episode, series?.name]);
  const [showChanges, setShowChanges] = useState(false);
  const [sel, setSel] = useState(null);
  const [listen, setListen] = useState("dub"); // dub | orig
  const [subs, setSubs] = useState(localStorage.subs || "both"); // both | tgt | src | none
  const [loop, setLoop] = useState(false); // learning: repeat the current line
  useEffect(() => { localStorage.subs = subs; }, [subs]);
  const [filter, setFilter] = useState("all");
  const [now, setNow] = useState(0);
  const [paused, setPaused] = useState(true);
  // pane sizes the user dragged (remembered per machine); null = automatic
  const [layout, setLayout] = useState(() => { try { return JSON.parse(localStorage.editorLayout || "{}"); } catch { return {}; } });
  useEffect(() => { try { localStorage.editorLayout = JSON.stringify(layout); } catch {} }, [layout]);
  const editorRef = useRef();
  const playerRef = useRef();
  const [dragging, setDragging] = useState(null);
  useEffect(() => {
    if (!dragging) return;
    const move = (e) => {
      if (dragging === "cols") {
        const r = editorRef.current.getBoundingClientRect();
        setLayout((l) => ({ ...l, left: Math.round(Math.min(Math.max(e.clientX - r.left, 380), r.width - 380)) }));
      } else {
        const r = playerRef.current.getBoundingClientRect();
        setLayout((l) => ({ ...l, player: Math.round(Math.min(Math.max(e.clientY - r.top, 90), innerHeight * 0.75)) })); // the inspector keeps ≥160px (CSS)
      }
    };
    const up = () => setDragging(null);
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
    return () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  }, [dragging]);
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
      else if (last.status === "done") toast(last.kind === "render" ? "已导出" : "处理完成");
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
    const onPlay = () => { sync(); a.play().catch(() => {}); setPaused(false); };
    const onPause = () => { a.pause(); setPaused(true); };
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
      if (r.moved && r.moved.length) toast(`声音相近的 ${r.moved.length} 句已同步修改，并标记为「说话人待确认」`);
      markEdited();
      return r.segment;
    } catch (e) { toast(e.message, true); }
  };
  // result of an edit request: show it and enable undo (labels are refreshed on the next load)
  const markEdited = () => api.get(`${base}/history`).then(setHist).catch(() => {});
  const edited = (proj) => { setP(proj); markEdited(); };
  const [multi, setMulti] = useState([]); // shift-click range selection
  const bulkSpeaker = async (cid) => {
    try { const r = await api.post(`${base}/speakers/bulk`, { ids: multi, speaker: cid }); edited(r.project); toast(`已将 ${multi.length} 句设为 ${chars[cid].name}`); setMulti([]); }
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

  if (!p) return html`<div class="empty-state">正在加载…</div>`;
  const stageIdx = ORDER.indexOf(p.stage);
  const counts = {
    all: segs.length,
    issues: segs.filter((s) => s.flags.some((f) => f !== "short")).length,
    untranslated: segs.filter((s) => !s.tgt).length,
  };
  const oldIds = new Set(versions ? [...versions.old_voice, ...versions.old_text] : []);
  const shown = segs.filter((s) => filter === "all" || (filter === "issues" ? s.flags.some((f) => f !== "short") : filter === "untranslated" ? !s.tgt
    : filter === "old" ? oldIds.has(s.id) : s.speaker === filter));
  const audioSrc = listen === "orig" || !hasDub ? mediaV("audio.m4a") : mediaV("dub.m4a", p.mixed_at);
  const cur = playing && subs !== "none" && html`<div class="subtitle-overlay">
    ${(subs === "both" || subs === "tgt") && playing.tgt && html`<span>${playing.tgt}</span>`}
    ${(subs === "both" || subs === "src") && html`<span class=${subs === "both" ? "ja" : ""}>${playing.src}</span>`}</div>`;

  return html`<div class="editor" ref=${editorRef} style=${layout.left ? { gridTemplateColumns: `minmax(380px, ${layout.left}px) minmax(380px, 1fr)` } : {}}>
    <div class="stagebar">
      ${STAGES.map(([st, label, stage], i) => {
        // projects from before script reading went straight past it
        const done = stageIdx > i && (stage !== "script" || p.segments.some((s) => s.direction && s.direction.emotion));
        return html`<button class=${"stage " + (done ? "done" : stageIdx === i ? "cur" : "")}
          title=${stage === "script" ? "通读整集台词，识别角色名，并标注每句的情绪、表达方式和对象。单击重新执行。" : "单击重新执行此步骤。已锁定的台词不受影响。"}
          disabled=${!!active} onClick=${() => run(stage, stage === "voice" ? { regenerate: false } : {})}>
          <span class="num">${done ? "✓" : i + 1}</span>${label}</button>`;
      })}
      <div class="grow"></div>
      <button class="btn sm ghost" disabled=${!hist.undo} onClick=${() => undoRedo("undo")} title=${hist.undo ? `撤销：${hist.undo}（Ctrl+Z）` : "无可撤销的操作"}>撤销</button>
      <button class="btn sm ghost" disabled=${!hist.redo} onClick=${() => undoRedo("redo")} title=${hist.redo ? `重做：${hist.redo}（Ctrl+Y）` : "无可重做的操作"}>重做</button>
      <${GlossaryButton} p=${p} base=${base} setP=${edited} load=${load} series=${series}/>
      <button class="btn" disabled=${!!active || !hasDub} onClick=${() => run("render", { kind: "all" })}>导出视频</button>
    </div>
    ${active && html`<${JobBar} job=${active}/>`}
    ${!active && jobs.at(-1)?.status === "error" && html`<div class="jobbar" style="color:var(--bad)">处理未完成：${jobs.at(-1).error}</div>`}
    ${versions && (versions.old_voice.length > 0 || versions.old_text.length > 0) && html`<div class="banner">
      <span>本集有${versions.old_voice.length ? ` ${versions.old_voice.length} 句配音` : ""}${versions.old_voice.length && versions.old_text.length ? "、" : ""}${versions.old_text.length ? ` ${versions.old_text.length} 句翻译` : ""}由 ${versions.used.filter((v) => verOld(v, versions.current)).map(verName).join("、")} 生成，当前版本为 ${verName(versions.current)}。</span>
      <button class="btn sm" onClick=${() => setShowChanges(!showChanges)}>${showChanges ? "收起" : "查看更新内容"}</button>
      <button class="btn sm" onClick=${() => setFilter("old")}>筛选这些台词</button>
      ${versions.old_voice.length > 0 && html`<button class="btn sm" disabled=${!!active} title="已锁定的台词不受影响。原配音版本保留，可在每句中切换对比。"
        onClick=${() => confirm(`使用 ${verName(versions.current)} 重新生成 ${versions.old_voice.length} 句配音？原配音版本将保留，可随时切换对比。`) && run("voice", { only: versions.old_voice.filter((id) => !p.segments.find((s) => s.id === id)?.locked) })}>用当前版本重新配音</button>`}
      ${showChanges && html`<div class="changes">${versions.changes.map((c) => html`<div><b>${verName(c.version)}</b><ul style="margin:2px 0 4px 18px;padding:0">${c.notes.map((n) => html`<li>${n}</li>`)}</ul></div>`)}</div>`}
    </div>`}

    <div class="left">
      <div class=${"vsplit" + (dragging === "cols" ? " on" : "")} title="拖动调整宽度，双击恢复默认"
        onPointerDown=${(e) => { e.preventDefault(); setDragging("cols"); }} onDblClick=${() => setLayout((l) => ({ ...l, left: null }))}></div>
      <div class="player" ref=${playerRef} style=${layout.player ? { height: layout.player + "px" } : {}}>
        ${p.stage !== "created" ? html`<video ref=${videoRef} src=${mediaV("video.mp4")} muted playsinline onClick=${(e) => (e.target.paused ? e.target.play() : e.target.pause())}></video>` : html`<div class="empty-state">正在准备…</div>`}
        <audio ref=${audioRef} src=${audioSrc} preload="auto"></audio>
        ${cur}
      </div>
      <div class="transport">
        <button class="btn" title=${paused ? "播放（空格）" : "暂停（空格）"} style="width:34px;justify-content:center" onClick=${() => { const v = videoRef.current; v && (v.paused ? v.play() : v.pause()); }}>
          ${paused ? html`<svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 1l9 5-9 5z" fill="currentColor"/></svg>`
                   : html`<svg width="12" height="12" viewBox="0 0 12 12"><path d="M2 1h3v10H2zM7 1h3v10H7z" fill="currentColor"/></svg>`}</button>
        <span class="time">${fmt(now)} / ${fmt(p.duration)}</span>
        <div class="seg-toggle" title="切换音轨（Tab）">
          <button class=${listen === "dub" ? "on" : ""} disabled=${!hasDub} onClick=${() => setListen("dub")}>英文配音</button>
          <button class=${listen === "orig" ? "on" : ""} onClick=${() => setListen("orig")}>日文原声</button>
        </div>
        ${stale && html`<button class="btn sm" disabled=${!!active} onClick=${() => run("mix")} title="修改已在单句试听中生效；连续播放需重新合成音轨。">重新合成音轨</button>`}
        <select class="btn sm" value=${subs} onChange=${(e) => setSubs(e.target.value)} title="画面字幕">
          <option value="both">双语字幕</option><option value="tgt">英文字幕</option><option value="src">日文字幕</option><option value="none">关闭字幕</option>
        </select>
        <button class="btn sm ${loop ? "on" : ""}" disabled=${!seg} onClick=${() => { setLoop(!loop); if (!loop && seg) seek(seg.start - 0.4, true); }} title="循环播放所选台词（L）">单句循环</button>
        <select class="btn sm" onChange=${(e) => videoRef.current && (videoRef.current.playbackRate = Number(e.target.value))} title="播放速度">
          <option value="1">1×</option><option value="0.75">0.75×</option><option value="0.5">0.5×</option>
        </select>
        <div class="grow"></div>
        <span class="faint keys"><span class="kbd">↑↓</span> 选择 <span class="kbd">Enter</span> 试听配音 <span class="kbd">O</span> 试听原声 <span class="kbd">Tab</span> 切换音轨</span>
      </div>
      <div class=${"hsplit" + (dragging === "player" ? " on" : "")} title="拖动调整画面高度，双击恢复默认"
        onPointerDown=${(e) => { e.preventDefault(); setDragging("player"); }} onDblClick=${() => setLayout((l) => ({ ...l, player: null }))}></div>
      <div class="inspector">
        ${seg ? html`<${Inspector} key=${seg.id} p=${p} seg=${seg} chars=${chars} base=${base} rate=${rate} patchSeg=${patchSeg} playLine=${playLine} load=${load} busy=${!!active} setP=${edited}
                arousal=${arousal} versions=${versions}/>`
              : html`<${Overview} p=${p} base=${base} load=${load} setFilter=${setFilter} busy=${!!active} merge=${merge} report=${report} setP=${setP} series=${series} versions=${versions} run=${run}
                onJump=${(id) => { const s = segs.find((x) => x.id === id); if (s) { setSel(id); seek(s.start - 0.3); } }}/>`}
      </div>
    </div>

    <div class="right">
      <div class="listbar">
        <button class="btn sm ${filter === "all" ? "on" : ""}" onClick=${() => setFilter("all")}>全部 ${counts.all}</button>
        <button class="btn sm ${filter === "issues" ? "on" : ""}" onClick=${() => setFilter("issues")}>待处理 ${counts.issues}</button>
        ${counts.untranslated > 0 && html`<button class="btn sm ${filter === "untranslated" ? "on" : ""}" onClick=${() => setFilter("untranslated")}>未翻译 ${counts.untranslated}</button>`}
        ${oldIds.size > 0 && html`<button class="btn sm ${filter === "old" ? "on" : ""}" onClick=${() => setFilter("old")} title="由旧版本生成的翻译或配音">旧版本 ${oldIds.size}</button>`}
        ${p.characters.map((c) => html`<button class="btn sm ${filter === c.id ? "on" : ""}" onClick=${() => setFilter(c.id)}><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
      </div>
      <div class="list">
        ${shown.length === 0 && html`<div class="empty-state">${p.stage === "created" || p.stage === "separated" ? "正在处理。台词识别完成后将显示在此处。" : "没有符合条件的台词。"}</div>`}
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
        <span>已选择 ${multi.length} 句，设为：</span>
        ${p.characters.map((c, k) => html`<button class="btn sm" onClick=${() => bulkSpeaker(c.id)}><span class="kbd">${k + 1}</span><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
        <div class="grow"></div><button class="btn sm ghost" onClick=${() => setMulti([])} title="Esc">取消选择</button>
      </div>`}
    </div>

    <${Timeline} p=${p} segs=${segs} chars=${chars} base=${base} now=${now} sel=${sel} onSeek=${seek}
      onSelect=${(id) => setSel(id)} patchSeg=${patchSeg} folded=${!!layout.timelineFolded} onFold=${(v) => setLayout((l) => ({ ...l, timelineFolded: v }))}/>
  </div>`;
}

function EmoTag({ d }) {
  if (!d || !d.emotion) return null;
  const [label, color] = EMOTION[d.emotion] || [d.emotion, "#9aa1b1"];
  const dl = d.delivery && d.delivery !== "normal" ? "，" + (DELIVERY[d.delivery] || d.delivery) : "";
  return html`<span class="emo" style=${{ color, borderColor: color + "66" }} title=${[d.note, d.to && "对象：" + d.to, d.by === "user" ? "已手动修改" : "剧本分析标注"].filter(Boolean).join("；")}>
    ${["", "略", "", "强烈"][d.intensity || 0] || ""}${label}${dl}</span>`;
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
      <div class="src">${s.src || html`<span class="faint">无识别结果</span>`}</div>
      <div class=${"tgt" + (s.tgt ? "" : " empty")}>${kept ? html`<span class="faint">保留原声</span>` : s.tgt || "未翻译"}</div>
      <div class="meta">
        ${s.flags.filter((f) => f !== "overflow" && f !== "tight" && f !== "short").map((f) => FLAG_LABEL[f] && html`<span class="pill ${FLAG_LABEL[f][1]}">${FLAG_LABEL[f][0]}</span>`)}
        ${st && !kept && html`<span class="pill ${st[1]}">${st[0]}${s.fit.speed > 1.02 ? " " + s.fit.speed.toFixed(2) + "x" : ""}</span>`}
        ${s.takes.length > 1 && html`<span class="pill">${s.takes.length} 个配音版本</span>`}
        ${takeStale(s) && !kept && html`<span class="pill bad" title="说话人已更改，当前配音仍为原角色的声音">需重新配音</span>`}
        ${s.note && html`<span class="pill blue" title=${s.note}>译注</span>`}
        <${EmoTag} d=${s.direction}/>
      </div>
    </div>
  </div>`;
}

// ---------------------------------------------------------------------- Inspector (one line)

const QUICK = [
  "更口语化",
  "更符合角色性格",
  "更简短",
  "情绪更强烈",
  "更冷淡克制",
  "更贴近原文",
  "保留双关语",
];

function Direction({ p, seg, patchSeg, arousal }) {
  const d = seg.direction || {};
  const [note, setNote] = useState(d.note || "");
  const [to, setTo] = useState(d.to || "");
  const set = (patch) => patchSeg(seg.id, { direction: { emotion: "neutral", intensity: 1, delivery: "normal", to, note, ...d, ...patch } });
  const loud = arousal == null ? null : arousal >= 1.5 ? "原声音量与音高明显提高" : arousal >= 0.7 ? "原声较平常激动" : arousal <= -0.7 ? "原声较平常轻、低" : "原声与该角色平常一致";
  return html`<div class="box">
    <h4>表演 <span class="faint">${d.emotion ? (d.by === "user" ? "已手动修改" : "剧本分析标注") : "尚未进行剧本分析"}</span>
      <div class="grow"></div>${loud && html`<span class="faint" title=${"根据音高、音高起伏和明亮度测量，与该角色其他台词比较。测量值：" + arousal}>${loud}</span>`}</h4>
    <div class="row" style="flex-wrap:wrap">
      <label class="field">情绪
        <select value=${d.emotion || ""} onChange=${(e) => set({ emotion: e.target.value })}>
          ${!d.emotion && html`<option value="">—</option>`}
          ${Object.entries(EMOTION).map(([k, [l]]) => html`<option value=${k}>${l}</option>`)}</select></label>
      <label class="field">强度
        <select value=${d.intensity ?? 1} onChange=${(e) => set({ intensity: Number(e.target.value) })}>
          ${["0 平淡", "1 轻微", "2 明显", "3 强烈"].map((l, i) => html`<option value=${i}>${l}</option>`)}</select></label>
      <label class="field">表达方式
        <select value=${d.delivery || "normal"} onChange=${(e) => set({ delivery: e.target.value })}>
          ${Object.entries(DELIVERY).map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select></label>
    </div>
    <div class="row">
      <label class="field" style="flex:1 1 240px">对象<input type="text" value=${to} onInput=${(e) => setTo(e.target.value)} onBlur=${() => to !== (d.to || "") && set({ to })}/></label>
      <label class="field" style="flex:2 1 300px">表演说明<input type="text" value=${note} placeholder="例：强忍怒气，压低声音" onInput=${(e) => setNote(e.target.value)} onBlur=${() => note !== (d.note || "") && set({ note })}/></label>
    </div>
    ${d.speaker_hint && html`<div class="hint" style="color:var(--warn)">根据台词内容，此句可能由「${d.speaker_hint}」说出。说话人未作更改。</div>`}
    <div class="hint">翻译按此处的情绪与表达方式选择措辞和标点，修改后需重新翻译。配音的情绪主要取自本句日文原声，可在「情绪参考」中改用其他台词。</div>
  </div>`;
}

function Inspector({ p, seg, chars, base, rate, patchSeg, playLine, load, busy, setP, arousal = {}, versions }) {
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
    try { const r = await api.post(`${base}/segments/${seg.id}/refit`); setOpts(r.options); toast(`已按约 ${r.target} 个音节${r.longer ? "扩写" : "缩写"}`); } catch (e) { toast(e.message, true); }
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
        <span>第 ${p.segments.indexOf(seg) + 1} 句</span>
        <span class="mono faint">${fmt(seg.start)} – ${fmt(seg.end)}，${(seg.end - seg.start).toFixed(2)} 秒</span>
        <div class="grow"></div>
        <button class="btn sm" onClick=${() => playLine(seg, true)} title="试听原声（O）">▶ 原声</button>
        <button class="btn sm" disabled=${!take} onClick=${() => playLine(seg, false)} title="试听配音（Enter）">▶ 配音</button>
        <button class="btn sm ${seg.locked ? "on" : ""}" onClick=${() => patchSeg(seg.id, { locked: !seg.locked })} title="锁定后，批量重新翻译或配音时不会覆盖此句">${seg.locked ? "已锁定" : "锁定"}</button>
      </h4>
      <div class="row">
        <label class="field" style="width:180px" title="选中台词后按数字键 1–9 可快速设置">角色
          <select value=${seg.speaker} onChange=${async (e) => {
            if (e.target.value !== "__new__") return patchSeg(seg.id, { speaker: e.target.value });
            const name = prompt("新角色名称", "");
            if (!name) { e.target.value = seg.speaker; return; }
            const r = await api.post(`${base}/characters`, { name });
            setP(r.project);
            await patchSeg(seg.id, { speaker: r.project.characters.at(-1).id });
          }}>
            <option value="">未指定</option>
            ${p.characters.map((c, k) => html`<option value=${c.id}>${k + 1}. ${c.name}</option>`)}
            <option value="__new__">新建角色…</option>
          </select>
          ${seg.flags.includes("speaker_guess") && html`<button class="btn sm" style="margin-top:4px" onClick=${() => patchSeg(seg.id, { confirm_speaker: true })}>确认为 ${c ? c.name : "此角色"}</button>`}
        </label>
        <label class="field grow" title="识别有误时可直接修改">日文原文
          <input type="text" value=${src} onInput=${(e) => setSrc(e.target.value)} onBlur=${saveText}/></label>
      </div>
      ${seg.ref && html`<div class="hint">参考译文：${seg.ref}</div>`}
      <label class="field">英文台词
        <textarea rows="2" value=${tgt} onInput=${(e) => setTgt(e.target.value)} onBlur=${saveText}></textarea></label>
      <div class="row hint">
        <span class=${Math.abs(syl - budget) > budget * 0.25 ? "" : ""} style=${{ color: syl > budget * 1.25 ? "var(--bad)" : syl < budget * 0.6 ? "var(--accent2)" : "var(--ok)" }}>${syl} 音节</span>
        <span>/ 原句时长约 ${budget} 音节</span>
        ${seg.note && html`<span>译注：${seg.note}</span>`}
        ${dirty && html`<span style="color:var(--warn)">未保存，离开输入框时自动保存</span>`}
      </div>
    </div>

    <${Direction} p=${p} seg=${seg} patchSeg=${patchSeg} arousal=${arousal[seg.id]}/>

    <div class="box">
      <h4>重新翻译 ${thinking && html`<span class="faint">正在生成…</span>`}</h4>
      <div class="row">
        <input type="text" class="grow" placeholder="修改要求，例：语气更冷淡；此处为双关语；「領域展開」译为 Domain Expansion"
          value=${instr} onInput=${(e) => setInstr(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && askAI()}/>
        <button class="btn primary" disabled=${thinking} onClick=${() => askAI()}>生成译文</button>
      </div>
      <div class="chips">${QUICK.map((q) => html`<button class="btn sm" disabled=${thinking} onClick=${() => { setInstr(q); askAI(q); }}>${q}</button>`)}
        ${take && html`<button class="btn sm" disabled=${thinking} onClick=${refit} title="根据实际配音时长改写译文，使其恰好容纳在原句时长内">按时长改写</button>`}</div>
      ${opts.length > 0 && html`<div class="col">
        ${opts.map((o) => html`<div class="opt" onClick=${() => useOpt(o)}>
          <div class="grow"><div>${o.en}</div>${o.note && html`<div class="note">${o.note}</div>`}</div>
          <span class="pill ${Math.abs(o.syllables - budget) <= budget * 0.2 ? "ok" : "warn"}">${o.syllables} 音节</span>
        </div>`)}
        <div class="hint">单击选项即可替换译文，不会自动重新配音。</div>
      </div>`}
    </div>

    <div class="box">
      <h4>配音 ${voicing && html`<span class="faint">正在生成，每句约 5–15 秒…</span>`}</h4>
      ${c && !c.dub ? html`<div class="hint">「${c.name}」设置为保留日文原声。</div>` : html`
      <div class="row">
        <div class="seg-toggle">
          ${[["performance", "音色与情绪"], ["timbre", "仅音色"], ["original", "保留原声"]].map(([m, l]) => html`
            <button class=${(seg.mode || p.default_mode) === m ? "on" : ""} onClick=${() => patchSeg(seg.id, { mode: m })}>${l}</button>`)}
        </div>
        <div class="grow"></div>
        <button class="btn primary" disabled=${voicing || busy || !tgt || seg.mode === "original"} onClick=${() => revoice(seg.mode || undefined)}>${take ? "重新配音" : "生成配音"}</button>
        <button class="btn" disabled=${voicing || busy || !tgt || seg.mode === "original"} onClick=${() => revoice(seg.mode || undefined, 3)} title="生成 3 个版本，自动选出最接近原句的一个">生成 3 个</button>
      </div>
      <div class="hint">「音色与情绪」以本句日文原声作为表演参考，喊叫、哽咽和耳语会随之保留。若生成的声音与角色不符，请改用「仅音色」。</div>
      <label class="field">情绪参考
        <select value=${seg.perf_ref} onChange=${(e) => patchSeg(seg.id, { perf_ref: e.target.value })}>
          <option value="">本句原声（默认）</option>
          ${p.segments.filter((s) => s.speaker === seg.speaker && s.id !== seg.id).map((s) => html`<option value=${s.id}>${fmt(s.start)} ${s.src.slice(0, 24)}</option>`)}
        </select></label>`}
      ${seg.flags.includes("misread") && take && html`<div class="hint" style="color:var(--bad)">回听校验识别为「${take.heard}」，与台词不一致。可生成多个版本择优，或简化台词。</div>`}
      ${seg.flags.includes("emo_flat") && take && html`<div class="hint" style="color:var(--warn)">原句情绪强烈，此版本明显平淡。可生成多个版本（自动选出情绪最接近的），或在「情绪参考」中改用一句同样强烈的台词。</div>`}
      ${seg.takes.length > 0 && html`<div class="takes">
        ${[...seg.takes].reverse().map((t, i) => html`<div class=${"take" + (t.id === seg.take_id ? " sel" : "")}>
          <input type="radio" checked=${t.id === seg.take_id} onChange=${() => patchSeg(seg.id, { take_id: t.id })}/>
          <button class="btn sm ghost" title="试听" onClick=${() => { const a = new Audio(`${base}/media/${t.file}`); a.play(); }}>▶</button>
          <span class="text" title=${t.text}>${t.text}</span>
          <span class="pill">${t.mode === "performance" ? "音色与情绪" : "仅音色"}</span>
          <span class="pill" title="与角色声纹的相似度">相似度 ${(t.similarity * 100).toFixed(0)}%</span>
          ${(() => { const c = emoCompare(arousal[seg.id], t.arousal); return c && html`<span class=${"pill " + c[1]} title=${`情绪强度测量值：原句 ${arousal[seg.id]}，此版本 ${t.arousal}。数值越高越激动，0 表示该角色的平常状态。`}>${c[0]}</span>`; })()}
          ${versions && verOld(t.ver, versions.current) && html`<span class="pill warn" title="由旧版本生成">${verName(t.ver)}</span>`}
          ${t.wer >= 0 && html`<span class=${"pill " + (t.wer > 0.35 ? "bad" : "ok")} title=${"回听校验识别结果：" + t.heard}>${t.wer > 0.35 ? "疑似误读" : "校验通过"}</span>`}
          <span class="mono faint">${t.duration.toFixed(2)} 秒</span>
        </div>`)}
      </div>`}
    </div>

    ${take && html`<div class="box">
      <h4>时长 ${fitInfo && html`<span class="pill ${fitInfo[1]}">${fitInfo[0]}</span>`}</h4>
      <div class="hint">
        原句 ${(seg.end - seg.start).toFixed(2)} 秒，配音 ${take.duration.toFixed(2)} 秒，可用时长 ${(seg.fit.window || 0).toFixed(2)} 秒
        ${seg.fit.speed > 1.01 ? `，已加速至 ${seg.fit.speed.toFixed(2)} 倍` : ""}
        ${seg.fit.overflow > 0 ? `，仍超出 ${seg.fit.overflow.toFixed(2)} 秒` : ""}
      </div>
      ${seg.fit.status === "overflow" && html`<div class="hint" style="color:var(--bad)">配音超出可用时长。可使用「按时长改写」缩短译文，将此句设为画外音以放宽时长，或手动提高语速。</div>`}
      ${seg.fit.status === "short" && html`<div class="hint">配音明显短于原句。可使用「按时长改写」适当扩写；较短的配音通常也可接受。</div>`}
      <div class="row">
        <label class="field">起点偏移（秒）<input type="number" step="0.05" value=${seg.offset} style="width:90px" onChange=${(e) => patchSeg(seg.id, { offset: Number(e.target.value) })}/></label>
        <label class="field">语速<input type="number" step="0.02" min="0.8" max="1.5" value=${seg.speed} style="width:90px" onChange=${(e) => patchSeg(seg.id, { speed: Number(e.target.value) })}/></label>
        <label class="field" title="说话人口型可见时严格对齐时长；画外音允许配音延长 1.5 秒">口型可见性
          <select value=${seg.offscreen === null || seg.offscreen === undefined ? "" : seg.offscreen ? "off" : "on"}
            onChange=${(e) => patchSeg(seg.id, { offscreen: e.target.value === "" ? null : e.target.value === "off" })}>
            <option value="">自动（${seg.auto_offscreen ? "画外音" : "画面内"}）</option>
            <option value="on">口型可见</option>
            <option value="off">画外音或背对镜头</option>
          </select></label>
      </div>
    </div>`}

    <div class="row">
      <button class="btn sm ghost" onClick=${async () => { const r = await api.post(`${base}/segments/${seg.id}/merge-next`); setP(r.project); }}>与下一句合并</button>
      <button class="btn sm ghost" onClick=${async () => {
        const at = prompt("拆分位置（秒）", ((seg.start + seg.end) / 2).toFixed(2));
        if (at) { try { const r = await api.post(`${base}/segments/${seg.id}/split`, { at: Number(at) }); setP(r.project); } catch (e) { toast(e.message, true); } }
      }}>拆分</button>
      <button class="btn sm ghost" onClick=${async () => { if (confirm("删除此句台词？原声将保留。")) { const r = await api.del(`${base}/segments/${seg.id}`); setP(r.project); } }}>删除</button>
    </div>`;
}

// ---------------------------------------------------------------------- Overview (no line selected)

function Overview({ p, base, load, setFilter, busy, merge, report, setP, onJump, series, versions, run }) {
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
        <span class="pill">共 ${p.segments.length} 句</span>
        <span class="pill">已配音 ${voiced} 句</span>
        ${voiced > 0 && html`<span class="pill ok">时长吻合 ${st("ok") + st("stretched")}</span>
        <span class="pill warn">语速偏快 ${st("tight")}</span>
        <span class="pill bad">超出时长 ${st("overflow")}</span>
        <span class="pill blue">明显偏短 ${st("short")}</span>`}
      </div>
      ${report.lines > 0 && html`<div class="qc">
        <div title="配音在原句时长内且未明显加速的比例"><b>${Math.round(report.fit_ok * 100)}%</b>时长吻合</div>
        <div title="加速超过 1.2 倍的台词比例，越低越自然"><b class=${report.fast > 0.15 ? "warn" : ""}>${Math.round(report.fast * 100)}%</b>加速超过 1.2 倍</div>
        <div title="英文配音与原声说话时段的重合度。人工配音平均约 66%"><b>${Math.round(report.overlap * 100)}%</b>与原声重合</div>
        <div title="经英文语音识别回听，与台词不一致的句数（漏词、误读、截断）"><b class=${report.misread ? "bad" : ""}>${report.checked ? report.misread : "–"}</b>${report.checked ? "句疑似误读" : "尚未回听校验"}</div>
      </div>
      ${report.emo_checked > 0 && html`<div class="row hint"><span>情绪校验：已检查 ${report.emo_checked} 句，其中 <b style=${{ color: report.emo_flat ? "var(--warn)" : "inherit" }}>${report.emo_flat}</b> 句原句情绪强烈而配音明显平淡。</span>
        ${report.emo_flat > 0 && html`<a href="#" onClick=${(e) => { e.preventDefault(); setFilter("issues"); }}>查看</a>`}</div>`}
      <div class="row hint">
        ${report.checked < report.lines && html`<button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/qc`); load(); }}>回听校验其余 ${report.lines - report.checked} 句</button>`}
        <span>回听校验以英文语音识别逐句核对配音，找出漏词、误读和截断。</span>
      </div>`}
      ${issues.length > 0 && html`<div class="hint">${issues.length} 句待处理。<a href="#" onClick=${(e) => { e.preventDefault(); setFilter("issues"); }}>筛选这些台词</a></div>`}
      <div class="hint">在右侧选择一句台词，即可修改原文、按要求重新翻译、重新配音、选择配音版本或调整时长。</div>
    </div>
    <div class="box">
      <h4>角色 <div class="grow"></div>
        <button class="btn sm" disabled=${busy} title="通读整集台词，识别仍为「角色 A」等占位名的角色，并标注每句的情绪和表达方式"
          onClick=${() => run("script")}>剧本分析</button></h4>
      <div class="hint">
        建议顺序：试听每个角色并修改名称；将被拆分的同一角色合并；在列表中处理「说话人待确认」的台词，选中后按数字键修改。
        修改一句的说话人时，声音相近的台词会同步修改。按住 Shift 或 Ctrl 单击可多选。
      </div>
      ${guesses.length > 0 && html`<div class="hint">${guesses.length} 句说话人待确认。</div>`}
      ${stale.length > 0 && html`<div class="row"><span class="hint" style="color:var(--warn)">${stale.length} 句的说话人已更改，配音仍为原角色的声音。</span>
        <button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { only: stale.map((s) => s.id) }); load(); }}>重新配音 ${stale.length} 句</button></div>`}
      ${merge.length > 0 && html`<div class="hint">以下角色声音相近，可能为同一人（如同一角色的平静与喊叫被分开）：
        <div class="chips" style="margin-top:4px">${merge.filter((m) => p.characters.find((c) => c.id === m.a) && p.characters.find((c) => c.id === m.b)).map((m) => {
          const a = p.characters.find((c) => c.id === m.a), b = p.characters.find((c) => c.id === m.b);
          return html`<button class="btn sm" title=${`声纹相似度 ${m.sim}`} onClick=${async () => { await api.post(`${base}/characters/${b.id}/merge`, { into: a.id }); load(); }}>
            <span class="dot" style=${{ background: a.color }}></span>${a.name} ＋ <span class="dot" style=${{ background: b.color }}></span>${b.name}</button>`;
        })}</div></div>`}
      <div class="chars">
        ${p.characters.map((c) => html`<div class="char">
          <input type="color" value=${c.color} style="width:14px;height:14px;padding:0;border:0;background:none" onChange=${(e) => patchChar(c.id, { color: e.target.value })}/>
          <div class="row">
            <span class="kbd" title="选中台词后按此数字键，将其设为该角色">${p.characters.indexOf(c) + 1}</span>
            <button class="btn sm ghost" title="试听该角色最清晰的几句原声" onClick=${() => new Audio(`${base}/characters/${c.id}/sample?t=${Date.now()}`).play()}>▶</button>
            <input type="text" value=${c.name} style="flex:1 1 250px;min-width:250px;max-width:340px" onChange=${(e) => patchChar(c.id, { name: e.target.value })}/>
            <span class="faint">${segsOf(c.id).length} 句</span>
            ${c.library_id && html`<span class="pill ok" title="已存入声音库">声音库</span>`}
            ${c.name_source === "library" && html`<span class="pill ok" title="声音与声音库中的角色一致，已自动命名">声音识别</span>`}
            ${c.name_source === "ai" && html`<span class="pill blue" title=${"剧本分析依据：" + c.name_evidence}>剧本识别</span>
              <button class="btn sm ghost" title="确认此名称" onClick=${() => patchChar(c.id, { confirm_name: true })}>确认</button>`}
          </div>
          ${c.ai_name && html`<div class="row hint" style="grid-column:2/4">
            <span title=${c.name_evidence}>建议名称：${c.ai_name}${c.name_evidence ? "。依据：" + c.name_evidence : ""}</span>
            <button class="btn sm" onClick=${() => patchChar(c.id, { accept_ai_name: true })}>采用</button></div>`}
          <div class="row">
            <label class="row" style="gap:4px;font-size:12px" title="取消勾选则该角色保留日文原声"><input type="checkbox" checked=${c.dub} onChange=${(e) => patchChar(c.id, { dub: e.target.checked })}/>配音</label>
            <select class="btn sm" value="" onChange=${async (e) => { if (e.target.value) { await api.post(`${base}/characters/${c.id}/merge`, { into: e.target.value }); load(); } }}>
              <option value="">合并至…</option>
              ${p.characters.filter((x) => x.id !== c.id).map((x) => html`<option value=${x.id}>${x.name}</option>`)}
            </select>
            <button class="btn sm" title="存入项目声音库，项目中的其他集可按声音自动识别该角色" onClick=${async () => {
              try { await api.post(`${base}/characters/${c.id}/save-to-library`, { series: "" }); toast(`「${c.name}」已存入声音库`); load(); } catch (e) { toast(e.message, true); }
            }}>存入声音库</button>
          </div>
        </div>`)}
        <button class="btn sm" style="align-self:flex-start" onClick=${async () => { await api.post(`${base}/characters`, { name: "新角色" }); load(); }}>＋ 添加角色</button>
      </div>
    </div>
    <div class="box">
      <h4>批量操作</h4>
      <div class="row" style="flex-wrap:wrap">
        <label class="field">默认配音方式
          <select value=${p.default_mode} onChange=${async (e) => { await api.patch(base, { default_mode: e.target.value }); load(); }}>
            <option value="performance">音色与情绪</option><option value="timbre">仅音色</option>
          </select></label>
        <label class="field">日语敬称
          <select value=${p.honorifics} onChange=${async (e) => { await api.patch(base, { honorifics: e.target.value }); load(); }}>
            <option value="keep">保留</option><option value="adapt">意译</option><option value="drop">省略</option>
          </select></label>
      </div>
      <div class="row" style="flex-wrap:wrap">
        <button class="btn" disabled=${busy} onClick=${async () => { if (confirm("重新翻译所有未锁定的台词？")) { await api.post(`${base}/run/translate`, { only: p.segments.filter((s) => !s.locked).map((s) => s.id) }); load(); } }}>全部重新翻译</button>
        <button class="btn" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { regenerate: true }); load(); }}>全部重新配音</button>
        <button class="btn" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, {}); load(); }}>补全未配音的台词</button>
      </div>
      <div class="hint">已锁定的台词不受批量操作影响。</div>
    </div>
    <${SeriesBox} p=${p} base=${base} series=${series} load=${load} busy=${busy}/>
    ${versions && html`<div class="box"><h4>版本</h4>
      <div class="hint">本集由 ${verName(versions.created_with)} 创建，当前翻译与配音来自 ${versions.used.map(verName).join("、") || "—"}。DubDuo 当前版本为 ${verName(versions.current)}${versions.build ? `（构建 ${versions.build}）` : ""}。
        每句配音和译文均记录生成版本。</div>
      ${versions.runs.length > 0 && html`<details><summary>处理记录</summary>
        ${[...versions.runs].reverse().map((r) => html`<div class="hint mono">${new Date(r.at * 1000).toLocaleString()}　${r.stage}　${r.ver}</div>`)}</details>`}
    </div>`}
    <${VocabBox} p=${p} base=${base} setP=${setP} onJump=${onJump}/>
    ${(p.usage.calls || 0) > 0 && html`<div class="hint">本集调用语言模型 ${p.usage.calls} 次，输入 ${((p.usage.prompt_tokens || 0) / 1000).toFixed(1)}k token，输出 ${((p.usage.completion_tokens || 0) / 1000).toFixed(1)}k token。本地识别与配音不产生费用。</div>`}
    ${lib.length > 0 && html`<div class="box"><h4>声音库</h4><div class="chips">${lib.map((v) => html`<span class="pill">${v.name}，${v.n} 句</span>`)}</div></div>`}
    <${ExportBox} p=${p} base=${base}/>`;
}

function SeriesBox({ p, base, series, load, busy }) {
  const [all, setAll] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.get("/api/series").then(setAll); }, [p.series_id]);
  const named = p.characters.filter((c) => !/^角色 /.test(c.name) && c.name !== "新角色");
  const move = async (sid) => {
    let id = sid;
    if (sid === p.series_id) return;
    if (sid === "__new__") {
      const name = prompt("新项目名称", p.name.replace(/[\[【].*?[\]】]/g, "").slice(0, 30));
      if (!name) { setAll([...all]); return; }
      id = (await api.post("/api/series", { name })).id;
    } else if (!confirm(`将本集移至项目「${all.find((s) => s.id === sid).name}」？本集将改用该项目的角色表、术语表和声音库。`)) { setAll([...all]); return; }
    await api.patch(base, { series_id: id }); load();
  };
  const sync = async () => {
    setSaving(true);
    try { const r = await api.post(`${base}/library-sync`); toast(`已将 ${r.saved} 个角色存入${series ? "「" + series.name + "」" : ""}声音库`); load(); }
    catch (e) { toast(e.message, true); }
    setSaving(false);
  };
  return html`<div class="box"><h4>所属项目</h4>
    <div class="row">
      <select value=${p.series_id || ""} onChange=${(e) => move(e.target.value)} title="移至其他项目">
        ${(all || []).map((s) => html`<option value=${s.id}>${s.name}</option>`)}
        <option value="__new__">移至新项目…</option>
      </select>
      <input type="text" style="width:90px" placeholder="集数" title="集数" value=${p.episode} onChange=${async (e) => { await api.patch(base, { episode: e.target.value }); load(); }}/>
      <div class="grow"></div>
      <button class="btn sm" disabled=${busy || saving || !named.length} onClick=${sync} title="将已命名角色（不含「角色 A」等占位名）的声纹和最清晰的原声片段存入声音库">
        ${saving ? "正在存入…" : `存入声音库（${named.length} 个角色）`}</button>
    </div>
    <div class="hint">项目中的各集共用角色表、术语表和声音库。其他集可按声音识别角色；角色在本集台词较少时，配音会参考其他集的原声。导出时自动存入。</div>
  </div>`;
}

function VocabBox({ p, base, setP, onJump }) {
  const [busy, setBusy] = useState(false);
  const make = async () => {
    setBusy(true);
    try { const r = await api.post(`${base}/vocab`, {}); setP(r.project); toast(`已提取 ${r.project.vocab.length} 个表达`); } catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  if (!p.segments.some((s) => s.tgt)) return null;
  return html`<div class="box">
    <h4>英语学习 <div class="grow"></div>
      ${p.vocab.length > 0 && html`<a class="btn sm" href=${`${base}/vocab.csv`} download="vocab.csv" title="CSV 格式，可直接导入 Anki。正面为表达与原句，背面为释义与用法。">导出 Anki 卡片</a>`}
      <button class="btn sm" disabled=${busy} onClick=${make}>${busy ? "正在提取…" : p.vocab.length ? "重新提取" : "提取表达"}</button></h4>
    ${p.vocab.length === 0 ? html`<div class="hint">从本集英文台词中提取习语、短语动词和常用表达，并附中文释义。单击条目可跳转到对应台词，配合「单句循环」跟读。</div>`
      : html`<div class="vocab">${p.vocab.map((v) => html`<div class="v" onClick=${() => v.seg && onJump(v.seg)} title=${v.note}>
          <b>${v.en}</b><span>${v.zh}</span>${v.note && html`<span class="faint">${v.note}</span>`}</div>`)}</div>`}
  </div>`;
}

function ExportBox({ p, base }) {
  const [files, setFiles] = useState(null);
  useEffect(() => { api.get(`/api/export/${encodeURIComponent(p.id)}`).then(setFiles); }, [p.stage]);
  if (!files || !files.files.length) return null;
  return html`<div class="box"><h4>导出文件 <div class="grow"></div>${native() && html`<button class="btn sm" onClick=${() => native().reveal(files.dir)}>在资源管理器中打开</button>`}</h4>
    <div class="path">${files.dir}</div>
    ${files.files.map((f) => html`<div class="row"><a href=${`${base}/media/export/${f.name}`} download>${f.name}</a><span class="faint">${(f.size / 2 ** 20).toFixed(1)} MB</span></div>`)}
    <div class="hint">MKV：英文配音与日文原声两条音轨（可在播放器中切换），附英文、日文和双语字幕。MP4：英文配音，双语字幕嵌入画面，适合移动设备。</div>
  </div>`;
}

function GlossaryButton({ p, base, setP, load, series }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(p.glossary);
  const [ctx, setCtx] = useState(p.context);
  const [shared, setShared] = useState(!!series);
  const [suggesting, setSuggesting] = useState(false);
  useEffect(() => { setRows(series && shared ? series.glossary : p.glossary); setCtx(p.context); }, [open, shared]);
  const save = async () => {
    const good = rows.filter((g) => g.src && g.tgt);
    let r;
    if (series && shared) {
      const sr = await api.patch(`/api/series/${series.id}`, { glossary: good, pid: p.id });
      r = await api.patch(base, { context: ctx });
      r.affected = sr.affected || [];
    } else r = await api.patch(base, { glossary: good, context: ctx });
    setP(r.project); setOpen(false); load();
    if (r.affected.length && confirm(`有 ${r.affected.length} 句台词使用了修改后的术语。是否仅重新翻译这些台词？已锁定的台词不受影响。`)) {
      await api.post(`${base}/run/translate`, { only: r.affected });
      toast(`正在重新翻译 ${r.affected.length} 句`);
      load();
    } else toast("已保存。未使用新译名的台词将标记为「未使用术语表译名」。");
  };
  return html`<button class="btn" onClick=${() => setOpen(true)}>术语表${p.glossary.length ? `（${p.glossary.length}）` : ""}</button>
    ${open && html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && setOpen(false)}><div class="modal" style="width:min(900px,96vw)">
      <header>术语表<div class="grow"></div><button class="btn ghost" onClick=${() => setOpen(false)}>✕</button></header>
      <div class="body">
        <label class="field">本集背景说明
          <textarea rows="4" value=${ctx} onInput=${(e) => setCtx(e.target.value)} placeholder="例：夏油杰说话温和、冷静，略带讽刺；五条悟轻佻、自信。"></textarea></label>
        <div class="field-help">翻译时随每句提供给模型。</div>
        ${series && html`<div class="seg-toggle" style="align-self:flex-start">
          <button class=${shared ? "on" : ""} onClick=${() => setShared(true)}>项目术语（${series.glossary.length}）</button>
          <button class=${!shared ? "on" : ""} onClick=${() => setShared(false)}>本集术语（${p.glossary.length}）</button></div>`}
        <div class="section-title">人名、招式与专有名词</div>
        ${rows.map((g, i) => html`<div class="row">
          <input type="text" style="width:130px;flex:none" value=${g.src} placeholder="日文" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, src: e.target.value }; setRows(r); }}/>
          <span>→</span>
          <input type="text" style="flex:1.2;min-width:0" value=${g.tgt} placeholder="英文" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, tgt: e.target.value }; setRows(r); }}/>
          <input type="text" style="flex:1.6;min-width:0" value=${g.note || ""} placeholder="备注" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, note: e.target.value }; setRows(r); }}/>
          <button class="btn sm ghost" onClick=${() => setRows(rows.filter((_, j) => j !== i))}>✕</button>
        </div>`)}
        <div class="row">
          <button class="btn sm" onClick=${() => setRows([...rows, { src: "", tgt: "", note: "" }])}>＋ 添加术语</button>
          <button class="btn sm" disabled=${suggesting} onClick=${async () => {
            setSuggesting(true);
            try { const r = await api.post(`${base}/glossary/suggest`); setRows([...rows, ...r.terms]); toast(`已提取 ${r.terms.length} 个术语，请核对后保存`); } catch (e) { toast(e.message, true); }
            setSuggesting(false);
          }}>${suggesting ? "正在提取…" : "从台词中提取术语"}</button>
        </div>
      </div>
      <footer><button class="btn" onClick=${() => setOpen(false)}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`}`;
}

render(html`<${App}/>`, document.getElementById("app"));
