// Home page: projects and their episodes, project settings, new project / add an episode.
import { useEffect, useState } from "preact/hooks";
import { api, fmt, fmtSpan, verOld, verName } from "./api.js";
import { ClipPicker } from "./clip.js";
import { toast, native, useNow, jobTiming, html, Wait, revealExport } from "./ui.js";

// ======================================================================= Home

const LANG = { jpn: "ja", ja: "ja", eng: "en", en: "en", chi: "zh", zho: "zh", chs: "zh", cht: "zh", zh: "zh" };
const LANG_NAME = { ja: "日文", en: "英文", zh: "中文" };

// subtitle sources with text: streams in the video and files next to it, with their language
function subSources(info) {
  if (!info) return [];
  const streams = info.subtitles.filter((s) => s.text).map((s) => {
    const lang = LANG[(s.lang || "").toLowerCase()] || "";
    return { key: "s:" + s.index, langs: lang ? [lang] : [], label: `内嵌字幕 #${s.index}${lang ? " · " + LANG_NAME[lang] : s.lang ? " · " + s.lang : ""}${s.title ? " · " + s.title : ""}` };
  });
  const files = info.sidecars.map((p) => {
    const langs = (info.sidecar_langs || {})[p] || [];
    return { key: "f:" + p, langs, label: `${p.split("\\").pop()}${langs.length ? " · " + langs.map((l) => LANG_NAME[l]).join("、") : ""}` };
  });
  return [...streams, ...files];
}

const LOW_DISK = 20 * 2 ** 30;

// length of a video: "24:00", "1:02:05"
const fmtLen = (s) => {
  s = Math.round(s || 0);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`;
};

export const fmtSize = (b) => (b >= 2 ** 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 2 ** 20))} MB`);

// "3 分钟前", "2 小时前", "昨天 21:30", "10-14 15:20", "2025-12-01"
export function fmtWhen(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), now = new Date();
  const s = (now - d) / 1000;
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const md = `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(now) - day(d)) / 86400000);
  if (days === 0) return `${Math.floor(s / 3600)} 小时前`;
  if (days === 1) return `昨天 ${hm}`;
  if (d.getFullYear() === now.getFullYear()) return `${md} ${hm}`;
  return `${d.getFullYear()}-${md}`;
}

// What an episode card says when no job is running: one status, whether 「继续处理」 applies, and why.
export function cardState(p) {
  if (!p.steps) return { label: "已创建", tone: "blue" };
  const next = p.steps.find((s) => !s.done);
  if (p.interrupted) {
    return { label: "处理中断", tone: "bad", resume: true, bad: true, at: next?.key,
      detail: `「${p.running.label}」未完成时应用已关闭。继续处理将从「${next ? next.label : "合成音轨"}」开始。` };
  }
  if (p.failed && p.failed.kind) {
    return { label: "处理失败", tone: "bad", resume: !p.complete, bad: true, at: next?.key,
      detail: `「${p.failed.label}」失败：${p.failed.error}`, full: `「${p.failed.label}」失败（${fmtWhen(p.failed.at)}）：${p.failed.error}` };
  }
  const left = next && next.left ? `，尚有 ${next.left} 句` : "";
  const rest = next ? `「${next.label}」尚未完成${left}。` : "";
  // an exported episode is 已导出 even when a later step (回听校验…) has not run: that is a note, not its state
  if (p.exported_at) {
    const when = `导出于 ${fmtWhen(p.exported_at)}${p.export_stale ? "，此后又有修改" : ""}。`;
    return { label: p.export_stale ? "需重新导出" : "已导出", tone: p.export_stale ? "warn" : "ok", resume: !p.complete, detail: when + rest };
  }
  if (!p.complete) return { label: "未完成", tone: "warn", resume: true, detail: `下一步：${next ? next.label : "合成音轨"}${left}。` };
  return { label: "已完成", tone: "ok", detail: "可在编辑器中试看并导出视频。" };
}

// First-run checklist: everything a non-technical user needs before the first project.
export function SetupCheck({ openSettings }) {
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

export function Home({ openSettings }) {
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
  const [disk, setDisk] = useState(null);
  useEffect(() => { api.get("/api/storage").then(setDisk).catch(() => {}); }, [list && list.length]);
  const resume = async (e, p) => {
    e.stopPropagation();
    try { await api.post(`/api/projects/${encodeURIComponent(p.id)}/run/all`); toast("已加入处理队列"); loadList(); }
    catch (err) { toast(err.message, true); }
  };
  const card = (p) => {
    const vers = [p.created_with, ...(p.voice_versions || [])].filter((v) => v !== undefined);
    const old = ver && vers.some((v) => verOld(v, ver.version));
    const st = cardState(p);
    const curKey = p.job && p.job.status === "running" && p.job.steps?.[p.job.step]?.key;
    return html`<div class="card" onClick=${() => (location.hash = "p/" + encodeURIComponent(p.id))}>
      <div class="title" title=${(p.episode ? p.episode + " " : "") + p.name}>${p.episode && html`<span class="ep">${p.episode}</span>`}${p.name}</div>
      <div class="dim mono">${fmtLen(p.duration)}　${p.lines} 句台词${p.size ? `　${fmtSize(p.size)}` : ""}</div>
      ${p.steps && html`<div class="steps-row">
        <div class="steps" role="img" aria-label="处理步骤">${p.steps.map((s) => html`<i
        class=${s.key === curKey ? "cur" : s.skipped ? "skip" : s.done ? "done" : s.left ? "left" : st.bad && s.key === st.at ? "bad" : ""}
        title=${`${s.label}：${s.key === curKey ? "处理中" : s.skipped ? "未执行（本集早于此功能），可在编辑器中单独执行" : s.done ? "已完成" : s.left ? `尚有 ${s.left} 句未完成` : "未完成"}`}></i>`)}</div>
        <span class="faint mono" title="已完成的处理步骤，悬停在色块上可查看每一步">${p.steps.filter((s) => s.done).length}/${p.steps.length} 步</span></div>`}
      ${p.job ? (() => {
        const t = jobTiming(p.job, now);
        return html`<div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
          <div class="dim" title=${p.job.message}>${p.job.status === "queued"
            ? `排队中${p.job.wait != null ? `，约 ${fmtSpan(Math.max(0, p.job.wait - (now - p.job._at) / 1000))}后开始` : ""}`
            : `${t.pct}%${t.step ? " · " + t.step.replace(/^步骤 \S+：/, "") : ""}　${t.rest == null ? "正在估算剩余时间" : `剩余约 ${fmtSpan(t.rest)}`}`}</div>`;
      })() : html`<div class="row"><span class=${"pill " + st.tone}>${st.label}</span>
          ${st.resume && html`<button class="btn sm" onClick=${(e) => resume(e, p)}>继续处理</button>`}</div>
        ${st.detail && html`<div class="hint card-detail" title=${st.full || st.detail}>${st.detail}</div>`}`}
      ${(p.issues > 0 || p.source_missing || old) && html`<div class="row">
        ${p.issues > 0 && html`<span class="pill warn" title="有问题标记的台词，打开本集后可用「待处理」筛选">${p.issues} 句待处理</span>`}
        ${p.source_missing && html`<span class="pill bad" title=${"原视频文件已移动或删除：" + p.source + "。已完成的部分可以继续编辑，导出需要原视频。"}>原视频缺失</span>`}
        ${old && html`<span class="pill warn" title="部分翻译或配音由旧版本生成。打开本集可查看涉及的台词和此后的改进。">${verName(p.voice_versions?.[0] || p.created_with)} 生成</span>`}</div>`}
      ${p.created && html`<div class="card-foot"><div class="faint card-dates mono"><div>添加于 ${fmtWhen(p.created)}</div>${p.updated && p.updated - p.created > 60 && html`<div>更新于 ${fmtWhen(p.updated)}</div>`}</div>
        ${p.exports?.length > 0 && native() && html`<button class="btn sm ghost" title=${"在资源管理器中显示导出的视频：" + p.exports[0].path}
          onClick=${(e) => { e.stopPropagation(); revealExport(p.exports[0]); }}>导出的视频</button>`}</div>`}
    </div>`;
  };
  const counts = (eps) => {
    const ps = eps.map((e) => (list || []).find((p) => p.id === e.id)).filter(Boolean);
    // the same words as the cards say, so the summary and the cards never disagree
    const by = {};
    for (const p of ps) { const l = p.job ? "处理中" : cardState(p).label; by[l] = (by[l] || 0) + 1; }
    return ["处理中", "处理中断", "处理失败", "未完成", "需重新导出", "已导出", "已完成"].filter((l) => by[l]).map((l) => `${l} ${by[l]} 集`).join("，");
  };
  const used = (list || []).reduce((n, p) => n + (p.size || 0), 0);
  return html`<div class="home">
    <div class="row"><h1 class="grow">项目</h1>${ver && html`<span class="faint" title=${ver.build ? "构建 " + ver.build : ""}>DubDuo ${verName(ver.version)}</span>`}
      <button class="btn primary" onClick=${() => setCreating({})}>新建项目</button></div>
    <div class="lead">将视频对白译为英文，并以原配音演员的声线与表演重新配音。每句台词均可单独修改。一部作品为一个项目，各集共用角色、术语和声音库。</div>
    <${SetupCheck} openSettings=${openSettings}/>
    ${disk && used > 0 && html`<div class=${"hint" + (disk.free < LOW_DISK ? " warn-text" : "")}>
      各集共占用 ${fmtSize(used)}，所在磁盘剩余 ${fmtSize(disk.free)}。${disk.free < LOW_DISK ? "剩余空间不足，处理一整集约需 3～4 GB，导出另需 1～2 GB。可在「项目设置」中删除不再需要的集。" : ""}</div>`}
    ${list && series.length === 0 && html`<div class="empty-state">尚无项目。选择「新建项目」并打开第一集的视频文件即可开始。</div>`}
    ${series.map((s) => html`<div class="series">
      <div class="series-head">
        <h2>${s.name}</h2>
        <span class="meta">${s.episodes.length} 集${counts(s.episodes) ? `（${counts(s.episodes)}）` : ""}，声音库 ${s.voices.length} 个角色${s.cast.length ? `，角色表 ${s.cast.length} 人` : ""}</span>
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

export function SeriesPanel({ sid, onClose }) {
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
          <label class="field" title="新添加的集默认采用此设置。译为英文称呼：如 Kuroi-san 译为 Miss Kuroi，与正式英配一致。保留：英文中保留 -san、-kun 等后缀。">日语敬称
            <select value=${s.honorifics} onChange=${(e) => upd("honorifics", e.target.value)}>
              <option value="adapt">译为英文称呼</option><option value="keep">保留日语敬称</option><option value="drop">省略</option></select></label>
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
        ${busy === "cast" && html`<${Wait} kind="cast" label="正在列出主要角色"/>`}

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
        <div class="field-help">删除一集会移除其台词、译文和配音，原视频、导出的视频与声音库不受影响。</div>
        <div class="table">${s.episodes.map((e) => html`<div class="row"><a class="grow" href=${"#p/" + encodeURIComponent(e.id)} onClick=${onClose}>${e.episode && `${e.episode}　`}${e.name}</a>
          <span class="faint mono" style="flex:none;white-space:nowrap">${e.lines} 句，添加于 ${fmtWhen(e.created)}${e.size ? `，${fmtSize(e.size)}` : ""}</span>
          <button class="btn sm ghost" onClick=${async () => {
            if (!confirm(`删除「${e.episode ? e.episode + " " : ""}${e.name}」？台词、译文和配音将被移除${e.size ? `，释放 ${fmtSize(e.size)}` : ""}，此操作无法撤销。原视频、导出的视频与声音库不受影响。`)) return;
            try { await api.del(`/api/projects/${encodeURIComponent(e.id)}`); toast("已删除"); setS(await api.get(`/api/series/${sid}`)); }
            catch (err) { toast(err.message, true); }
          }}>删除</button></div>`)}</div>
      </div>
      <footer>
        ${s.episodes.length !== 1 && html`<button class="btn danger" onClick=${async () => {
          const ask = s.episodes.length ? `拆分项目「${s.name}」？每一集将各自成为一个项目，不再共用角色表和术语表。各集内容与声音库均保留。` : `删除空项目「${s.name}」？`;
          if (confirm(ask)) { await api.del(`/api/series/${sid}`); onClose(); }
        }}>${s.episodes.length ? "拆分项目" : "删除项目"}</button>`}
        <div class="grow"></div>
        <button class="btn" onClick=${onClose}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`;
}

// ======================================================================= New project


export function FileBrowser(props) {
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

export function WebFileBrowser({ value, onPick, accept = "video" }) {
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

// A video from a link (dubduo/download.py): downloaded into the app's working folder, then used like a picked file.
function LinkDownload({ onDone }) {
  const [url, setUrl] = useState("");
  const [task, setTask] = useState(null);
  useEffect(() => {
    if (!task || task.status !== "running") return;
    const id = setTimeout(() => api.get("/api/download/" + task.id).then((t) => {
      setTask(t);
      if (t.status === "done") onDone(t.path, t.url);
    }).catch((e) => { toast(e.message, true); setTask(null); }), 700);
    return () => clearTimeout(id);
  }, [task]);
  useEffect(() => () => { if (task && task.status === "running") api.del("/api/download/" + task.id).catch(() => {}); }, [task && task.id]);
  const go = async () => {
    try { setTask(await api.post("/api/download", { url })); } catch (e) { toast(e.message, true); }
  };
  const running = task && task.status === "running";
  return html`<div class="col" style="gap:6px">
    <div class="row">
      <input type="text" class="grow mono" placeholder="https://…" value=${url} disabled=${running}
        onInput=${(e) => setUrl(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && url.trim() && !running && go()}/>
      ${running ? html`<button class="btn" onClick=${() => api.del("/api/download/" + task.id).then(setTask).catch(() => {})}>取消下载</button>`
        : html`<button class="btn primary" disabled=${!url.trim()} onClick=${go}>${task && task.status === "done" ? "重新下载" : "下载"}</button>`}
    </div>
    ${running && html`<div class="wait"><div class="progress"><i style=${{ width: Math.round(task.progress * 100) + "%" }}></i></div><span>${task.message}</span></div>`}
    ${task && task.status === "error" && html`<div class="hint" style="color:var(--bad)">${task.error}</div>`}
    ${task && task.status === "done" && html`<div class="hint">已下载：${task.path.split("\\").pop()}</div>`}
    <div class="field-help">支持 YouTube、哔哩哔哩、niconico 等上千个网站，以及大多数直接播放视频的网页。视频最高下载 1080p，网站提供的日文、英文和中文字幕一并下载。下载的视频在本集导出后自动删除，需要时从原链接重新下载。需要登录的视频，请在「设置 › 下载」中选择已登录该网站的浏览器。</div>
  </div>`;
}

export function NewProject({ onClose, preset = {}, series = [] }) {
  const [src, setSrc] = useState("");
  const [from, setFrom] = useState(localStorage.addFrom || "file"); // "file" | "link"
  const [srcUrl, setSrcUrl] = useState("");
  const [info, setInfo] = useState(null);
  // two jobs, never mixed: "新建项目" = a new show with its first episode; "添加一集" = one more episode of the show `series_id`
  const [f, setF] = useState({ name: "", audio_stream: 0, sub_ja: "", ref: "", honorifics: "adapt", context: "", purpose: "private",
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
      // subtitle data in the file or next to it: Japanese replaces speech recognition, English is the dub script
      const subs = subSources(i);
      const ja = subs.find((s) => s.langs[0] === "ja") || subs.find((s) => s.langs.includes("ja"));
      const ref = subs.find((s) => s.langs[0] === "en") || subs.find((s) => s.langs.includes("zh"));
      setF((f) => ({ ...f, name: i.name_guess || src.split("\\").pop().replace(/\.[^.]+$/, ""), ref: ref ? ref.key : "",
        audio_stream: Math.max(0, i.audio.findIndex((a) => (a.tags || {}).language === "jpn")), sub_ja: ja ? ja.key : "",
        new_series: f.new_series || i.title_guess || "", episode: i.episode_guess || "" }));
    }).catch((e) => toast(e.message, true));
  }, [src]);
  const go = async () => {
    setBusy(true);
    try {
      const whole = range.start <= 0.05 && range.end >= info.duration - 0.05;
      const body = { ...f, source: src, source_url: from === "link" ? srcUrl : "", start: range.start, duration: whole ? 0 : range.end - range.start, skip: range.skip,
        sub_ja: f.sub_ja.startsWith("s:") ? "stream:" + f.sub_ja.slice(2) : f.sub_ja.replace(/^f:/, ""),
        sub_ref_stream: f.ref.startsWith("s:") ? Number(f.ref.slice(2)) : null, sub_ref: f.ref.startsWith("f:") ? f.ref.slice(2) : "",
        series_id: inSeries ? inSeries.id : "",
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
        <div class="seg-toggle" style="align-self:flex-start">
          ${[["file", "本地文件"], ["link", "视频链接"]].map(([k, l]) => html`<button class=${from === k ? "on" : ""}
            onClick=${() => { setFrom(k); localStorage.addFrom = k; setSrc(""); setInfo(null); setSrcUrl(""); }}>${l}</button>`)}
        </div>
        ${from === "file" ? html`<${FileBrowser} value=${src} onPick=${setSrc}/>` : html`<${LinkDownload} onDone=${(p, u) => { setSrcUrl(u); setSrc(p); }}/>`}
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
          <label class="field">日文台词字幕
            <select value=${f.sub_ja} onChange=${set("sub_ja")}>
              <option value="">不使用（语音识别）</option>
              ${subSources(info).map((s) => html`<option value=${s.key}>${s.label}</option>`)}
            </select></label>
          <div class="field-help">${f.sub_ja ? "台词直接取自字幕，不经语音识别。" : "未提供字幕时使用语音识别；与上下文不符的句子会自动对照画面中的字幕（如有）校正。"}</div>
          <label class="field">参考译文
            <select value=${f.ref} onChange=${set("ref")}>
              <option value="">不使用</option>
              ${subSources(info).map((s) => html`<option value=${s.key}>${s.label}</option>`)}
            </select></label>
          <div class="field-help">${((subSources(info).find((s) => s.key === f.ref) || {}).langs || [])[0] === "en"
            ? "英文字幕将直接用作配音台词，仅在与原句时长相差较大时调整措辞。"
            : "用于理解语义和统一译名。带角色名的 ASS 字幕还可直接确定说话人。"}</div>
          <div class="section-title">翻译</div>
          <div class="row">
            ${!inSeries && html`<label class="field">日语敬称
              <select value=${f.honorifics} onChange=${set("honorifics")}>
                <option value="adapt">译为英文称呼（Miss Kuroi）</option>
                <option value="keep">保留日语敬称（Kuroi-san）</option>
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
