// Home page: projects and their episodes, project settings, new project / add an episode.
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { api, boot, sysNow, fmtSpan, verOld, verName, langLabel, langText, epTitle, SRC_LANGS, DUB_LANGS, plainError } from "./api.js";
import { ClipPicker } from "./clip.js";
import { oldText, updateAll } from "./refresh.js";
import { toast, native, useNow, jobTiming, html, Wait, revealExport, JobControls, ContextMenu, ask, askText, Select, Modal, SoundButton, Icon, IconButton, MoreButton, Segments, PagedDialog, crumbBus } from "./ui.js";

// ======================================================================= Home

const LANG = { jpn: "ja", ja: "ja", eng: "en", en: "en", chi: "zh", zho: "zh", chs: "zh", cht: "zh", zh: "zh" };
const LANG_NAME = { ja: "日文", en: "英文", zh: "中文" };

// subtitles to use by default: those in the source language become the lines (no speech recognition),
// those in the dub language (else another language) the reference / dub script
function pickSubs(subs, src, tgt) {
  const line = src === "auto" ? null : subs.find((s) => s.langs[0] === src) || subs.find((s) => s.langs.includes(src));
  const ref = subs.find((s) => s !== line && s.langs[0] === tgt) || subs.find((s) => s !== line && s.langs.length && !s.langs.includes(src));
  return { sub_ja: line ? line.key : "", ref: ref ? ref.key : "" };
}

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

const TRACK = { ja: "日语", en: "英语", zh: "中文" };
const trackName = (a, i) => { const t = a.tags || {}, l = (t.language || "").toLowerCase();
  return [`音轨 ${i + 1}`, l && l !== "und" ? TRACK[LANG[l]] || t.language : "", t.title, (a.codec_name || "").toUpperCase()].filter(Boolean).join(" · "); };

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
      detail: `「${p.failed.label}」失败：${plainError(p.failed.error)}`, full: `「${p.failed.label}」失败（${fmtWhen(p.failed.at)}）：${plainError(p.failed.error)}` };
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

// Deleting an episode, from its card's menu or from 项目设置: asks first. Returns whether it was deleted.
async function deleteEpisode(e) {
  if (!(await ask(`删除「${e.episode ? e.episode + " " : ""}${epTitle(e.name)}」？台词、译文和配音将被移除${e.size ? `，释放 ${fmtSize(e.size)}` : ""}，此操作无法撤销。原视频、导出的视频与声音库不受影响。`, { ok: "删除", danger: true }))) return false;
  try { await api.del(`/api/projects/${encodeURIComponent(e.id)}`); toast("已删除"); return true; }
  catch (err) { toast(err.message, true); return false; }
}

// 重命名 from an episode card's menu: its number and name, as the card shows them
function RenameEpisode({ p, onClose }) {
  const [episode, setEpisode] = useState(p.episode || "");
  const [name, setName] = useState(p.name);
  const field = useRef(null);
  useEffect(() => { field.current.focus(); field.current.select(); }, []);
  const save = async () => {
    try { await api.patch(`/api/projects/${encodeURIComponent(p.id)}`, { episode: episode.trim(), name: name.trim() }); toast("已重命名"); onClose(true); }
    catch (e) { toast(e.message, true); }
  };
  const key = (e) => e.key === "Enter" && name.trim() && save();
  return html`<${Modal} title="重命名" onClose=${() => onClose()} foot=${html`<button class="btn" onClick=${() => onClose()}>取消</button><button class="btn primary" disabled=${!name.trim()} onClick=${save}>重命名</button>`}>
        <div class="row">
          <label class="field" style="width:96px;flex:none">集数<input type="text" value=${episode} placeholder="例：E05" onInput=${(e) => setEpisode(e.target.value)} onKeyDown=${key}/></label>
          <label class="field grow">名称<input type="text" value=${name} ref=${field}
            onInput=${(e) => setName(e.target.value)} onKeyDown=${key}/></label>
        </div>
        <div class="field-help">集数显示在名称前，可留空。只改变 DubDuo 中显示的名称，视频文件与工作文件夹不会改名。</div>
        ${p.source && html`<div class="hint mono" style="overflow-wrap:anywhere">原视频：${p.source.split(/[\\/]/).pop()}</div>`}<//>`;
}

// First-run checklist: everything a non-technical user needs before the first project.
export function SetupCheck({ openSettings }) {
  const [s, set] = useState(sysNow);
  useEffect(() => { api.system().then(set).catch(() => {}); }, []);
  if (!s) return null;
  const items = [
    [s.ffmpeg, "FFmpeg", s.ffmpeg ? "已安装" : html`未找到。请安装 <a href="https://www.gyan.dev/ffmpeg/builds/" target="_blank">FFmpeg</a> 并加入 PATH（或在命令行运行 <span class="path">winget install Gyan.FFmpeg</span>），然后重启 DubDuo。`],
    [s.compute !== "cloud" || s.cloud_account, "云端", "尚未连接 Modal 账户，云端处理无法开始。", "连接账户"],
    [s.gpu.cuda || s.compute === "cloud", "显卡", `${s.recommend.text}也可改用云端处理，无需本机显卡。`, "选择处理位置"],
    [s.llm_ok === true || s.llm_cloud, "翻译模型", s.llm_ok === true ? "连接正常" : s.llm_ok === false ? "上次连接测试未通过。" : "尚未配置。请选择一个服务（本地 Ollama、DeepSeek、OpenAI 等）并测试连接。", "设置模型"],
  ];
  const todo = items.filter((i) => !i[0]);
  if (!todo.length) return null;
  return html`<div class="box setup"><h4>使用前检查</h4>
    ${todo.map(([, name, text, act]) => html`<div class="row"><span class="pill warn">${name}</span><span class="hint grow">${text}</span>${act && html`<button class="btn sm" onClick=${() => openSettings("models")}>${act}</button>`}</div>`)}
  </div>`;
}

const stampJobs = (l) => l.map((p) => (p.job ? { ...p, job: { ...p.job, _at: Date.now() } } : p));

// how the home page shows the projects: as cards, or each with its episodes below it
const VIEWS = [{ id: "cards", label: html`<${Icon} name="grid"/>`, title: "仅显示项目" }, { id: "all", label: html`<${Icon} name="episodes"/>`, title: "展开各项目的剧集" }];
const SORTS = [["updated", "最近更新"], ["created", "创建时间"], ["name", "名称"]];

// a picture from the project's newest episode; the first letter of its name while there is none
function Cover({ s, eps, old }) {
  const [bad, setBad] = useState(false), e = [...eps].reverse().find((x) => x.lines > 0) || eps[eps.length - 1];
  useEffect(() => setBad(false), [e?.id]);
  return html`<div class="cover">${e && !bad ? html`<img src=${`/api/projects/${encodeURIComponent(e.id)}/cover`} alt="" loading="lazy" onError=${() => setBad(true)}/>` : html`<span class="initial">${[...s.name.trim()][0] || ""}</span>`}
    ${old > 0 && html`<span class="old-count" title="部分翻译或配音由旧版本或其他模型生成">旧版本 ${old} 集</span>`}
    <span class="count">${s.episodes.length} 集</span></div>`;
}

export function Home({ sid, openSettings }) {
  const [view, setView] = useState(localStorage.homeView || "cards"), [sort, setSort] = useState(localStorage.homeSort || "updated");
  const [first] = useState(() => ({ projects: boot("projects"), series: boot("series"), version: boot("version"), disk: boot("disk") }));
  const [list, setList] = useState(() => (first.projects ? stampJobs(first.projects) : null));
  const [series, setSeries] = useState(() => first.series || []);
  const [ver, setVer] = useState(() => first.version || null);
  const [creating, setCreating] = useState(false); // 新建项目: only its name
  const [adding, setAdding] = useState(null); // series id an episode is being added to
  const [managing, setManaging] = useState(null); // series id
  const [menu, setMenu] = useState(null); // {x, y, items}: a card's right-click menu
  const [renaming, setRenaming] = useState(null); // the episode being renamed
  const loadList = () => api.get("/api/projects").then((l) => setList(stampJobs(l)));
  const load = () => { loadList(); api.get("/api/series").then(setSeries); };
  useEffect(() => {
    if (!first.projects) loadList();
    if (!first.series) api.get("/api/series").then(setSeries);
    if (!first.version) api.get("/api/version").then(setVer);
  }, []);
  const busy = (list || []).some((p) => p.job);
  useEffect(() => { // episodes being processed: keep their progress current
    if (!busy) return;
    const id = setInterval(() => loadList().catch(() => {}), 3000);
    return () => clearInterval(id);
  }, [busy]);
  const now = useNow(busy);
  const [disk, setDisk] = useState(() => first.disk || null);
  const count = list && list.length, seen = useRef(first.disk ? count : undefined);
  useEffect(() => { // space left: again when episodes were added or removed
    if (seen.current === count) return;
    seen.current = count;
    api.get("/api/disk").then(setDisk).catch(() => {});
  }, [count]);
  const resume = async (e, p) => {
    e.stopPropagation();
    try { await api.post(`/api/projects/${encodeURIComponent(p.id)}/run/all`); toast("已加入处理队列"); loadList(); }
    catch (err) { toast(err.message, true); }
  };
  const update = async (ps) => { if (await updateAll(ps.map((p) => p.id))) loadList(); };
  const oldOf = (s) => epsOf(s).filter((p) => p.outdated?.old);
  const move = async (p, sid) => {
    try { await api.patch(`/api/projects/${encodeURIComponent(p.id)}`, { series_id: sid }); toast(sid ? "已移动" : "已移到新项目"); load(); }
    catch (err) { toast(err.message, true); }
  };
  // what can be done to one episode: the card's right-click menu
  const menuItems = (p) => {
    const st = cardState(p), nat = !!native(), others = series.filter((s) => s.id !== p.series_id);
    const items = [
      { label: "打开", fn: () => (location.hash = "p/" + encodeURIComponent(p.id)) },
      ...(!p.job && st.resume ? [{ label: "继续处理", fn: () => resume({ stopPropagation() {} }, p) }] : []),
      ...(!p.job && p.outdated?.old ? [{ label: "全部更新…", title: "翻译、配音和音轨一次更新到当前版本", fn: () => update([p]) }] : []),
      "-",
      { label: "重命名…", fn: () => setRenaming(p) },
      { label: "移到项目", disabled: !!p.job, title: p.job ? "本集正在处理或排队，处理结束后才能移动。" : "",
        sub: [...others.map((s) => ({ label: s.name, fn: () => move(p, s.id) })), ...(others.length ? ["-"] : []),
          { label: "新项目", title: "本集单独成为一个项目，以本集名称命名", fn: () => move(p, "") }] },
    ];
    if (nat) {
      items.push("-", { label: "显示工作文件夹", title: p.dir || "", disabled: !p.dir, fn: () => native().reveal(p.dir) });
      if (p.source && !p.source_missing && !p.source_url) items.push({ label: "显示原视频", title: p.source, fn: () => native().reveal(p.source) });
      if (p.exports?.length) items.push({ label: "显示导出的视频", title: p.exports[0].path, fn: () => revealExport(p.exports[0]) });
    }
    items.push("-", { label: "删除本集…", danger: true, disabled: !!p.job, title: p.job ? "本集正在处理或排队，处理结束后才能删除。" : "",
      fn: async () => { if (await deleteEpisode(p)) load(); } });
    return items;
  };
  const card = (p) => {
    const old = p.outdated?.old && p.outdated;
    const st = cardState(p);
    const curKey = p.job && p.job.status === "running" && p.job.steps?.[p.job.step]?.key;
    return html`<div class="card" data-episode=${p.id} tabindex="0" role="link" aria-label=${`${p.episode || ""} ${epTitle(p.name)}`.trim()} onClick=${() => (location.hash = "p/" + encodeURIComponent(p.id))}
      onKeyDown=${(e) => e.key === "Enter" && e.target === e.currentTarget && (location.hash = "p/" + encodeURIComponent(p.id))}
      onContextMenu=${(e) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, items: menuItems(p) }); }}>
      <div class="title-row">${p.episode ? html`<div class="ep grow">${p.episode}</div>` : html`<div class="title" title=${p.name}>${epTitle(p.name)}</div>`}
        <${MoreButton} items=${() => menuItems(p)} size="text"/></div>
      ${p.episode && html`<div class="title" title=${p.episode + " " + p.name}>${epTitle(p.name)}</div>`}
      <div class="dim mono">${fmtLen(p.duration)}　${p.lines} 句台词${p.size ? `　${fmtSize(p.size)}` : ""}</div>
      ${p.steps && html`<div class="steps-row">
        <div class="steps" role="img" aria-label="处理步骤">${p.steps.map((s) => html`<i
        class=${s.key === curKey ? "cur" : s.skipped ? "skip" : s.done ? "done" : s.left ? "left" : st.bad && s.key === st.at ? "bad" : ""}
        title=${`${s.label}：${s.key === curKey ? "处理中" : s.skipped ? "未执行（本集早于此功能），可在编辑器中单独执行" : s.done ? "已完成" : s.left ? `尚有 ${s.left} 句未完成` : "未完成"}`}></i>`)}</div>
        <span class="faint mono" title="已完成的处理步骤，悬停在色块上可查看每一步">${p.steps.filter((s) => s.done).length}/${p.steps.length} 步</span></div>`}
      ${p.job ? (() => {
        const t = jobTiming(p.job, now);
        return html`<div class="progress"><i style=${{ width: t.pct + "%" }}></i></div>
          <div class="row card-job"><div class="dim grow" title=${p.job.message}>${p.job.status === "queued"
            ? `排队中${p.job.wait != null ? `，约 ${fmtSpan(Math.max(0, p.job.wait - (now - p.job._at) / 1000))}后开始` : ""}`
            : `${t.pct}%${t.step ? " · " + t.step.replace(/^步骤 \S+：/, "") : ""}${t.work ? ` ${t.work}` : ""}`}${p.job.status !== "queued" && html`<div>${p.job.status === "paused" ? "已暂停" : t.rest == null ? "正在估算剩余时间" : `剩余约 ${fmtSpan(t.rest)}`}</div>`}</div>
            <${JobControls} job=${p.job} onChange=${loadList}/></div>`;
      })() : html`<div class="row"><span class=${"pill " + st.tone}>${st.label}</span>
          ${st.resume && html`<button class="btn sm" onClick=${(e) => resume(e, p)}>继续处理</button>`}</div>
        ${st.detail && html`<div class="hint card-detail" title=${st.full || st.detail}>${st.detail}</div>`}`}
      ${(p.issues > 0 || p.source_missing) && html`<div class="row">
        ${p.issues > 0 && html`<span class="pill warn" title="有问题标记的台词，打开本集后可用「待处理」筛选">${p.issues} 句待处理</span>`}
        ${p.source_missing && html`<span class="pill bad" title=${"原视频文件已移动或删除：" + p.source + "。已完成的部分可以继续编辑，导出需要原视频。"}>原视频缺失</span>`}
</div>`}
      ${old && html`<div class="old-note"><span title=${[...old.reasons, ...(old.review ? ["尚未查找遗漏的台词和歌词"] : [])].join("；")}><b>旧版本生成</b>${oldText(old)}</span>
        ${!p.job && html`<button class="btn sm primary" onClick=${(e) => { e.stopPropagation(); update([p]); }}>全部更新</button>`}</div>`}
      ${p.created && html`<div class="card-foot"><div class="faint card-dates mono"><div>添加于 ${fmtWhen(p.created)}</div>${p.updated && p.updated - p.created > 60 && html`<div>更新于 ${fmtWhen(p.updated)}</div>`}</div>
        ${p.exports?.length > 0 && native() && html`<${IconButton} icon="folder" size="text" label=${"在资源管理器中显示导出的视频：" + p.exports[0].path} onClick=${(e) => { e.stopPropagation(); revealExport(p.exports[0]); }}/>`}</div>`}
    </div>`;
  };
  const counts = (eps) => {
    const ps = eps.map((e) => (list || []).find((p) => p.id === e.id)).filter(Boolean);
    // the same words as the cards say, so the summary and the cards never disagree
    const by = {};
    for (const p of ps) { const l = p.job ? (p.job.status === "paused" ? "已暂停" : "处理中") : cardState(p).label; by[l] = (by[l] || 0) + 1; }
    return ["处理中", "已暂停", "处理中断", "处理失败", "未完成", "需重新导出", "已导出", "已完成"].filter((l) => by[l]).map((l) => `${l} ${by[l]} 集`).join("，");
  };
  const closeMenu = useCallback(() => setMenu(null), []);
  // ---- projects
  const epsOf = (s) => s.episodes.map((e) => (list || []).find((p) => p.id === e.id) || e);
  const lastOf = (s) => Math.max(s.created || 0, ...epsOf(s).map((p) => p.updated || p.created || 0));
  const openSeries = (s) => (location.hash = "s/" + encodeURIComponent(s.id));
  const rename = async (s) => {
    const name = await askText("项目名称", s.name, { ok: "重命名" });
    if (!name || name === s.name) return;
    try { await api.patch(`/api/series/${s.id}`, { name }); load(); } catch (e) { toast(e.message, true); }
  };
  const removeSeries = async (s) => {
    const n = s.episodes.length;
    if (!(await ask(n ? `删除项目「${s.name}」及其 ${n} 集？台词、译文、配音与声音库将一并删除，无法恢复。原视频与已导出的视频不受影响。` : `删除空项目「${s.name}」？`, { ok: "删除项目", danger: true }))) return;
    try { await api.del(`/api/series/${s.id}?episodes=1`); toast("项目已删除"); if (sid) location.hash = ""; else load(); } catch (e) { toast(e.message, true); }
  };
  const seriesMenu = (s) => {
    const working = epsOf(s).some((p) => p.job);
    return [
      ...(sid ? [] : [{ label: "打开", fn: () => openSeries(s) }]),
      { label: "添加一集…", fn: () => setAdding(s.id) },
      ...(oldOf(s).some((p) => !p.job) ? [{ label: "更新旧版本剧集…", title: "将旧版本生成的翻译、配音和音轨全部更新", fn: () => update(oldOf(s).filter((p) => !p.job)) }] : []), "-",
      { label: "重命名…", fn: () => rename(s) },
      { label: "项目设置…", title: "角色表、术语表、声音库、默认语言与各集管理", fn: () => setManaging(s.id) },
      ...(native() && s.dir ? [{ label: "显示项目文件夹", title: s.dir, fn: () => native().reveal(s.dir) }] : []),
      "-", { label: "删除项目…", danger: true, disabled: working, title: working ? "项目中有集正在处理或排队，处理结束后才能删除。" : "", fn: () => removeSeries(s) }];
  };
  const seriesCard = (s) => {
    const eps = epsOf(s), run = eps.find((p) => p.job?.status === "running") || eps.find((p) => p.job), t = run && jobTiming(run.job, now), state = counts(s.episodes);
    return html`<div class="card project" key=${s.id} data-series=${s.id} tabindex="0" role="link" aria-label=${s.name} onClick=${() => openSeries(s)} onKeyDown=${(e) => e.key === "Enter" && e.target === e.currentTarget && openSeries(s)}
      onContextMenu=${(e) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, items: seriesMenu(s) }); }}>
      <${Cover} s=${s} eps=${eps} old=${oldOf(s).length}/>
      <div class="info"><div class="title-row"><div class="title" title=${s.name}>${s.name}</div><${MoreButton} items=${() => seriesMenu(s)} size="text"/></div>
        ${run ? html`<div class="progress"><i style=${{ width: t.pct + "%" }}></i></div><div class="dim">${run.episode || epTitle(run.name)}　${run.job.status === "queued" ? "排队中" : `${t.pct}%${run.job.status === "paused" ? "，已暂停" : t.rest == null ? "" : `，剩余约 ${fmtSpan(t.rest)}`}`}</div>`
          : html`<div class="dim">${state || "尚未添加视频"}</div>`}
        <div class="faint card-dates mono">更新于 ${fmtWhen(lastOf(s))}</div></div></div>`;
  };
  const episodes = (s) => html`<div class="cards">
    ${epsOf(s).map(card)}
    ${(!sid || !s.episodes.length) && html`<button type="button" class="card new" onClick=${() => setAdding(s.id)}><${Icon} name="plus" size="btn"/>添加一集</button>`}</div>`; // the project's own page has the button at its head
  const about = (s) => `${s.episodes.length} 集${counts(s.episodes) ? `（${counts(s.episodes)}）` : ""}，声音库 ${s.voices.length} 个角色${s.cast.length ? `，角色表 ${s.cast.length} 人` : ""}`;
  const one = sid && series.find((s) => s.id === sid);
  useEffect(() => { if (one) crumbBus.set({ project: one.name }); }, [one?.name, sid]);
  const sorted = [...series].sort((a, b) => (sort === "name" ? a.name.localeCompare(b.name, "zh-CN") : sort === "created" ? (b.created || 0) - (a.created || 0) : lastOf(b) - lastOf(a)));
  const notices = html`<${SetupCheck} openSettings=${openSettings}/>
    ${disk && disk.free < LOW_DISK && html`<div class="box setup low-disk"><h4>磁盘空间不足</h4><div class="row"><span class="hint grow">所在磁盘剩余 ${fmtSize(disk.free)}，处理一整集约需 3～4 GB，导出另需 1～2 GB。</span>
      <button class="btn" onClick=${() => openSettings("storage")}>管理存储空间</button></div></div>`}`;
  return html`<div class="home">
    ${sid ? (one ? html`
      <div class="home-head"><div class="project-name"><h1>${one.name}</h1><${IconButton} icon="edit" size="text" label="重命名项目" onClick=${() => rename(one)}/></div>
        <button class="btn" title="角色表、术语表、声音库、默认语言与各集管理" onClick=${() => setManaging(one.id)}><${Icon} name="sliders"/>项目设置</button>
        <button class="btn primary" onClick=${() => setAdding(one.id)}><${Icon} name="plus"/>添加一集</button><${MoreButton} items=${() => seriesMenu(one)}/></div>
      <div class="lead">${about(one)}</div>${notices}${episodes(one)}`
      : list && html`<div class="empty-state">该项目不存在，可能已被删除。<div style="margin-top:12px"><button class="btn" onClick=${() => (location.hash = "")}>全部项目</button></div></div>`)
    : html`
      <div class="home-head"><h1 class="grow">项目</h1>
        ${series.length > 1 && html`<${Select} title="排序方式" value=${sort} onChange=${(e) => { setSort(e.target.value); localStorage.homeSort = e.target.value; }}>${SORTS.map(([k, l]) => html`<option value=${k}>${l}</option>`)}<//>`}
        <${Segments} label="显示方式" value=${view} options=${VIEWS} onChange=${(v) => { setView(v); localStorage.homeView = v; }}/>
        <button class="btn primary" onClick=${() => setCreating(true)}><${Icon} name="plus"/>新建项目</button></div>
      <div class="lead">一部作品为一个项目，各集共用角色、术语和声音库。</div>${notices}
      ${view === "cards" ? html`<div class="cards">${sorted.map(seriesCard)}
          ${!sorted.length && html`<button type="button" class="card new" onClick=${() => setCreating(true)}><${Icon} name="plus" size="btn"/>新建项目</button>`}</div>`
        : sorted.map((s) => html`<div class="series" key=${s.id}>
          <div class="series-head"><div class="grow"><h2>${s.name}</h2><div class="meta">${about(s)}</div></div>
            <button class="btn" onClick=${() => openSeries(s)}>打开</button><${MoreButton} items=${() => seriesMenu(s)}/></div>
          ${episodes(s)}</div>`)}`}
    ${creating && html`<${NewSeries} onClose=${(made) => { setCreating(false); if (made) location.hash = "s/" + encodeURIComponent(made.id); }}/>`}
    ${adding && html`<${NewProject} preset=${{ series_id: adding }} series=${series} onClose=${() => setAdding(null)}/>`}
    ${managing && html`<${SeriesPanel} sid=${managing} onClose=${() => { setManaging(null); load(); }}/>`}
    ${menu && html`<${ContextMenu} x=${menu.x} y=${menu.y} items=${menu.items} onClose=${closeMenu}/>`}
    ${renaming && html`<${RenameEpisode} p=${renaming} onClose=${(done) => { setRenaming(null); if (done) load(); }}/>`}
  </div>`;
}

// ======================================================================= Project settings (a series: one show, many episodes)

export function SeriesPanel({ sid, onClose }) {
  const [s, setS] = useState(null);
  const [page, setPage] = useState("info");
  const saved = useRef(null); // as stored: what 保存 would change
  const pick = (x) => [x.name, x.context, x.honorifics, x.src_lang, x.tgt_lang, x.cast, x.glossary];
  const [busy, setBusy] = useState("");
  useEffect(() => { api.get(`/api/series/${sid}`).then((r) => { saved.current = r; setS(r); }).catch((e) => toast(e.message, true)); }, [sid]);
  if (!s) return null;
  const upd = (k, v) => setS({ ...s, [k]: v });
  const rowEdit = (k, i, field, v) => { const r = [...s[k]]; r[i] = { ...r[i], [field]: v }; upd(k, r); };
  const refresh = async () => { const r = await api.get(`/api/series/${sid}`); setS((x) => ({ ...x, voices: r.voices, episodes: r.episodes })); };
  const save = async () => {
    try {
      await api.patch(`/api/series/${sid}`, { name: s.name, context: s.context, honorifics: s.honorifics, src_lang: s.src_lang, tgt_lang: s.tgt_lang,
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
    if (act === "del" && await ask(`从声音库删除「${v.name}」？已生成的配音不受影响。`, { ok: "删除", danger: true })) {
      await api.del(`/api/series/${sid}/voices/${v.id}`); await refresh();
    }
    if (act === "rename") {
      const name = await askText("新名称", v.name, { ok: "重命名" });
      if (name) { await api.patch(`/api/series/${sid}/voices/${v.id}`, { name }); await refresh(); }
    }
  };
  const pages = [{ id: "info", label: "基本信息", icon: "sliders" }, { id: "cast", label: "角色表", icon: "users" }, { id: "voices", label: "声音库", icon: "voice" },
    { id: "glossary", label: "术语表", icon: "book" }, { id: "episodes", label: "各集", icon: "episodes" }];
  const close = async () => { // changes wait for 保存: leaving with some asks first
    if (JSON.stringify(pick(s)) !== JSON.stringify(pick(saved.current)) && !(await ask("项目设置的修改尚未保存。放弃这些修改？", { ok: "放弃修改", danger: true }))) return;
    onClose();
  };
  return html`<${PagedDialog} title="项目设置" note=${s.name} pages=${pages} page=${page} onPage=${setPage} onClose=${close}
    foot=${html`${s.episodes.length !== 1 && html`<button class="btn danger" onClick=${async () => {
          const msg = s.episodes.length ? `拆分项目「${s.name}」？每一集将各自成为一个项目，不再共用角色表和术语表。各集内容与声音库均保留。` : `删除空项目「${s.name}」？`;
          if (await ask(msg, { ok: s.episodes.length ? "拆分项目" : "删除项目", danger: true })) { await api.del(`/api/series/${sid}`); toast(s.episodes.length ? "项目已拆分" : "项目已删除"); onClose(); }
        }}>${s.episodes.length ? "拆分项目" : "删除项目"}</button>`}<div class="grow"></div><button class="btn" onClick=${close}>取消</button><button class="btn primary" disabled=${!s.name.trim()} onClick=${save}>保存</button>`}>
    ${page === "info" && html`
        <div class="row">
          <label class="field grow">项目名称<input type="text" value=${s.name} onInput=${(e) => upd("name", e.target.value)}/></label>
        </div>
        <div class="row">
          <label class="field" title="新添加的集默认采用此设置，添加时可逐集更改。">原声语言
            <${Select} value=${s.src_lang || "auto"} onChange=${(e) => upd("src_lang", e.target.value)}>
              ${SRC_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
          <label class="field" title="新添加的集默认采用此设置，添加时可逐集更改。">配音语言
            <${Select} value=${s.tgt_lang || "en"} onChange=${(e) => upd("tgt_lang", e.target.value)}>
              ${DUB_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
          <label class="field" title="仅用于日语视频。新添加的集默认采用此设置。译为英文称呼：如 Kuroi-san 译为 Miss Kuroi，与正式英配一致。保留：译文中保留 -san、-kun 等后缀。">日语敬称
            <${Select} value=${s.honorifics} onChange=${(e) => upd("honorifics", e.target.value)}>
              <option value="adapt">译为${langText(s.tgt_lang || "en")}称呼</option><option value="keep">保留日语敬称</option><option value="drop">省略</option><//></label>
        </div>
        <div class="field-help">原声语言设为「自动识别」时，从台词的声音判断视频的语言。</div>
        <label class="field">背景说明
          <textarea rows="3" value=${s.context} onInput=${(e) => upd("context", e.target.value)} placeholder="例：咒术回战第二季。怀玉篇为五条、夏油的高专时期回忆。"></textarea></label>
        <div class="field-help">翻译和剧本分析时随每一集提供给模型。</div>`}
    ${page === "cast" && html`
        <div class="field-help">剧本分析识别角色名时从此表中选择；说话风格用于翻译。</div>
        <div class="table">
          ${s.cast.map((c, i) => html`<div class="row">
            <input type="text" style="flex:1 1 15em;min-width:min(19em, 100%)" value=${c.name} placeholder="译名" onInput=${(e) => rowEdit("cast", i, "name", e.target.value)}/>
            <input type="text" style="flex:0 1 10.5em;min-width:0" value=${c.ja || ""} placeholder="原文写法" onInput=${(e) => rowEdit("cast", i, "ja", e.target.value)}/>
            <input type="text" style="flex:2 1 260px;min-width:0" value=${c.notes || ""} placeholder="说话风格，如自称、语气、口癖" onInput=${(e) => rowEdit("cast", i, "notes", e.target.value)}/>
            <${IconButton} icon="trash" size="text" label="删除此行" onClick=${() => upd("cast", s.cast.filter((_, j) => j !== i))}/></div>`)}
        </div>
        <div class="row">
          <button class="btn" onClick=${() => upd("cast", [...s.cast, { name: "", ja: "", notes: "" }])}><${Icon} name="plus" size="tag"/>添加角色</button>
          <button class="btn" disabled=${!!busy} onClick=${suggestCast}>${busy === "cast" ? "生成中…" : "由 AI 列出主要角色"}</button>
          <span class="hint">导出一集时，已命名的角色会自动加入此表。</span>
        </div>
        ${busy === "cast" && html`<${Wait} kind="cast" label="正在列出主要角色"/>`}`}
    ${page === "voices" && html`
        <div class="field-help">从各集收集的角色原声片段。配音时可跨集选用参考音频。</div>
        ${s.voices.length === 0 ? html`<div class="hint">暂无角色。导出一集时，已命名角色的声音会自动存入；也可在编辑器的角色面板中手动存入。</div>`
          : html`<div class="table">${s.voices.map((v) => html`<div class="row">
              <${SoundButton} url=${`/api/series/${sid}/voices/${v.id}/sample`} label=${`试听「${v.name}」`}/>
              <b style="width:140px">${v.name}</b>
              <span class="faint grow">${v.clips} 个片段，来自 ${(v.episodes || []).length || 1} 集，声纹样本 ${v.n} 句</span>
              <${IconButton} icon="edit" size="text" label="重命名" onClick=${() => voice(v, "rename")}/>
              <${IconButton} icon="trash" size="text" label="删除" onClick=${() => voice(v, "del")}/></div>`)}</div>`}`}
    ${page === "glossary" && html`
        <div class="field-help">所有集共用。某一集的术语表中有同名条目时，该集以自己的为准。</div>
        <div class="table">
          ${s.glossary.map((g, i) => html`<div class="row">
            <input type="text" style="width:9.5em;flex:none" value=${g.src} placeholder="原文" onInput=${(e) => rowEdit("glossary", i, "src", e.target.value)}/><span>→</span>
            <input type="text" style="flex:1.6 1 17em;min-width:0" value=${g.tgt} placeholder="译文" onInput=${(e) => rowEdit("glossary", i, "tgt", e.target.value)}/>
            <textarea class="autogrow" rows="1" style="flex:1 1 9em;min-width:0;width:auto" value=${g.note || ""} placeholder="备注" onInput=${(e) => rowEdit("glossary", i, "note", e.target.value)}></textarea>
            <${IconButton} icon="trash" size="text" label="删除此行" onClick=${() => upd("glossary", s.glossary.filter((_, j) => j !== i))}/></div>`)}
        </div>
        <div class="row"><button class="btn" onClick=${() => upd("glossary", [...s.glossary, { src: "", tgt: "", note: "" }])}><${Icon} name="plus" size="tag"/>添加术语</button></div>`}
    ${page === "episodes" && html`
        <div class="field-help">删除一集会移除其台词、译文和配音，原视频、导出的视频与声音库不受影响。</div>
        <div class="table">${s.episodes.map((e) => html`<div class="row"><a class="grow" href=${"#p/" + encodeURIComponent(e.id)} onClick=${onClose} title=${e.name}>${e.episode && `${e.episode}　`}${epTitle(e.name)}</a>
          <span class="faint mono" style="flex:none;white-space:nowrap">${e.lines} 句，添加于 ${fmtWhen(e.created)}${e.size ? `，${fmtSize(e.size)}` : ""}</span>
          <${IconButton} icon="trash" size="text" label="删除本集" onClick=${async () => { if (await deleteEpisode(e)) await refresh(); }}/></div>`)}</div>`}<//>`;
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
  useEffect(() => { api.get("/api/fs?path=" + encodeURIComponent(path)).then(setDir).catch((e) => { toast(e.message, true); if (path) setPath(""); else setDir({ dirs: [], files: [] }); }); }, [path]);
  const isVideo = (n) => /\.(mkv|mp4|webm|mov|avi|flv|ts|m2ts)$/i.test(n);
  const isSub = (n) => /\.(ass|ssa|srt)$/i.test(n);
  const join = (a, b) => (a.endsWith("\\") ? a + b : a + "\\" + b);
  if (!dir) return html`<div class="fs"><div class="dim">正在加载…</div></div>`;
  return html`<div>
    <div class="row" style="margin-bottom:6px">
      <input type="text" class="grow mono" value=${path} placeholder="文件夹路径，例：D:\\Videos" onChange=${(e) => setPath(e.target.value)}/>
      ${dir.parent !== undefined && html`<button class="btn" onClick=${() => setPath(dir.parent || "")}>上一级</button>`}
    </div>
    <div class="fs">
      ${dir.dirs.map((d) => html`<div onClick=${() => { const p = dir.path ? join(dir.path, d) : d; localStorage.lastDir = p; setPath(p); }}><${Icon} name="folder" size="text"/>${d}</div>`)}
      ${dir.files.filter((f) => (accept === "video" ? isVideo(f.name) : isSub(f.name))).map((f) => {
        const full = join(dir.path, f.name);
        return html`<div class=${value === full ? "sel" : ""} onClick=${() => onPick(full)}><span class="grow">${f.name}</span><span class="faint mono">${(f.size / 2 ** 20).toFixed(0)} MB</span></div>`;
      })}
    </div>
  </div>`;
}

// A video from a link (dubduo/download.py): downloaded into the app's working folder, then used like a picked file.
function LinkDownload({ sid, onDone, onRunning }) {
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
    try { setTask(await api.post("/api/download", { url, series_id: sid })); } catch (e) { toast(e.message, true); }
  };
  const running = task && task.status === "running";
  useEffect(() => { onRunning(!!running); return () => onRunning(false); }, [!!running]);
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
    <div class="field-help">支持 YouTube、哔哩哔哩、niconico 等上千个网站，以及大多数直接播放视频的网页。视频最高下载 1080p，网站提供的字幕一并下载。下载的视频在本集导出后自动删除，需要时从原链接重新下载。</div>
  </div>`;
}

// 新建项目 asks for the name only: the show's notes, honorifics, cast and glossary live in 项目设置, and
// each video is added afterwards with 添加一集
function NewSeries({ onClose }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    try { onClose(await api.post("/api/series", { name: name.trim() })); } catch (e) { toast(e.message, true); setBusy(false); }
  };
  const field = useRef(null);
  useEffect(() => field.current.focus(), []);
  return html`<${Modal} title="新建项目" width="480px" onClose=${onClose} foot=${html`<button class="btn" onClick=${onClose}>取消</button>
        <button class="btn primary" disabled=${!name.trim() || busy} onClick=${go}>${busy ? "正在创建…" : "创建项目"}</button>`}>
        <label class="field">项目名称<input type="text" placeholder="例：咒术回战" value=${name} ref=${field}
          onInput=${(e) => setName(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && go()}/></label><//>`;
}

export function NewProject({ onClose, preset = {}, series = [] }) {
  const [src, setSrc] = useState("");
  const [from, setFrom] = useState(localStorage.addFrom || "file"); // "file" | "link"
  const [srcUrl, setSrcUrl] = useState("");
  const [info, setInfo] = useState(null);
  // 添加一集: one more episode of the project `series_id` (新建项目 only names the project: NewSeries)
  const [f, setF] = useState({ name: "", audio_stream: 0, sub_ja: "", ref: "", context: "", purpose: "private", episode: "", src_lang: "auto", tgt_lang: "en" });
  const [range, setRange] = useState(null); // {start, end, skip}
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target ? e.target.value : e });
  const inSeries = series.find((s) => s.id === preset.series_id) || { id: preset.series_id, name: "", voices: [] };
  useEffect(() => setF((f) => ({ ...f, src_lang: inSeries.src_lang || "auto", tgt_lang: inSeries.tgt_lang || "en" })), [inSeries.id]);
  const setLang = (k) => (e) => {
    const next = { ...f, [k]: e.target.value };
    setF(info ? { ...next, ...pickSubs(subSources(info), next.src_lang, next.tgt_lang) } : next);
  };
  const [unread, setUnread] = useState(""); // why the picked file cannot be read
  const [loading, setLoading] = useState(false); // a link is being downloaded
  // a press beside the dialog must not throw away a download or a range chosen with care
  const close = async () => {
    if ((loading || info) && !(await ask(loading ? "视频正在下载。关闭后下载将取消。" : "本集尚未添加。关闭后所选的视频和设置不会保留。", { ok: "关闭", no: "返回", danger: true }))) return;
    onClose();
  };
  useEffect(() => {
    if (!src) return;
    setInfo(null); setRange(null); setUnread("");
    api.get("/api/probe?path=" + encodeURIComponent(src)).then((i) => {
      if (!i.audio.length) return setUnread("视频中没有音轨，无法配音。");
      setInfo(i);
      setRange({ start: 0, end: i.duration, skip: [] });
      // subtitle data in the file or next to it: the source language's replaces speech recognition, the dub
      // language's is the dub script
      setF((f) => ({ ...f, name: i.name_guess || src.split("\\").pop().replace(/\.[^.]+$/, ""), ...pickSubs(subSources(i), f.src_lang, f.tgt_lang),
        audio_stream: Math.max(0, i.audio.findIndex((a) => (a.tags || {}).language === "jpn")),
        episode: i.episode_guess || "" }));
    }).catch((e) => setUnread(e.message));
  }, [src]);
  const go = async () => {
    setBusy(true);
    try {
      const whole = range.start <= 0.05 && range.end >= info.duration - 0.05;
      const body = { ...f, source: src, source_url: from === "link" ? srcUrl : "", start: range.start, duration: whole ? 0 : range.end - range.start, skip: range.skip,
        sub_ja: f.sub_ja.startsWith("s:") ? "stream:" + f.sub_ja.slice(2) : f.sub_ja.replace(/^f:/, ""),
        sub_ref_stream: f.ref.startsWith("s:") ? Number(f.ref.slice(2)) : null, sub_ref: f.ref.startsWith("f:") ? f.ref.slice(2) : "",
        series_id: inSeries.id };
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
  const switchTo = async (k) => {
    if (loading && !(await ask("视频正在下载。切换后下载将取消。", { ok: "切换", no: "返回", danger: true }))) return;
    setFrom(k); localStorage.addFrom = k; setSrc(""); setInfo(null); setSrcUrl(""); setUnread("");
  };
  return html`<${Modal} title="添加一集" note=${inSeries.name} width="940px" onClose=${close} foot=${html`
        <span class="hint grow">添加后自动依次执行：分离人声、语音识别、区分角色、剧本分析、翻译、配音。处理期间即可编辑已完成的部分。</span>
        <button class="btn" onClick=${close}>取消</button>
        <button class="btn primary" disabled=${!info || !range || busy} onClick=${go}>${busy ? "正在添加…" : "添加"}</button>`}>
        <div class="section-title">视频</div>
        <div style="align-self:flex-start"><${Segments} label="视频来源" value=${from} options=${[{ id: "file", label: "本地文件" }, { id: "link", label: "视频链接" }]} onChange=${switchTo}/></div>
        ${from === "file" ? html`<${FileBrowser} value=${src} onPick=${setSrc}/>` : html`<${LinkDownload} sid=${inSeries.id} onRunning=${setLoading} onDone=${(p, u) => { setSrcUrl(u); setSrc(p); }}/>`}
        ${src && !info && (unread ? html`<div class="hint" role="alert" style="color:var(--bad)">无法读取此视频：${unread}</div>` : html`<div class="dim">正在读取视频信息…</div>`)}
        ${info && html`
          <div class="section-title">本集</div>
          <div class="row">
            <label class="field" style="width:110px">集数<input type="text" placeholder="S02E01" value=${f.episode} onInput=${set("episode")}/></label>
            <label class="field grow">标题<input type="text" value=${f.name} onInput=${set("name")}/></label>
          </div>
          <div class="field-help">${inSeries.voices.length
            ? `项目声音库中已有 ${inSeries.voices.length} 个角色（${inSeries.voices.map((v) => v.name).join("、")}），本集可按声音自动识别。`
            : "本集与项目中的其他集共用角色表、术语表和声音库。"}</div>
          <div class="section-title">语言</div>
          <div class="row">
            <label class="field grow">原声语言
              <${Select} value=${f.src_lang} onChange=${setLang("src_lang")}>${SRC_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
            <span style="align-self:flex-end;padding-bottom:6px">→</span>
            <label class="field grow">配音语言
              <${Select} value=${f.tgt_lang} onChange=${setLang("tgt_lang")}>${DUB_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
          </div>
          <div class="field-help">${f.src_lang === "auto" ? "识别台词时从声音判断视频的语言，识别完成后可在本集概览中查看和更改。" : `台词按${langLabel(f.src_lang)}识别。`}配音语言可选 ${DUB_LANGS.length} 种，即配音模型支持的全部语言。</div>
          <div class="section-title">配音范围</div>
          <${ClipPicker} path=${src} info=${info} stream=${f.audio_stream} value=${range} onChange=${setRange}/>
          <div class="field-help">配音时长 ${fmtSpan(minutes * 60)}，预计处理 ${est ? fmtSpan(est.seconds) : "…"}${!est ? "" : est.measured ? `（依据此前${est.cloud ? "云端" : "本机"}处理的实际速度）` : est.cloud ? "（依据云端处理的测试记录，处理过一集后改按实际速度）" : "（按 6 GB 显存的显卡估算，处理过一集后改按本机实际速度）"}。处理在后台进行，台词识别完成后即可开始编辑。</div>
          <div class="row">
            <label class="field grow">原声音轨
              <${Select} value=${f.audio_stream} onChange=${(e) => setF({ ...f, audio_stream: Number(e.target.value) })}>
                ${info.audio.map((a, i) => html`<option value=${i}>${trackName(a, i)}</option>`)}
              <//></label>
          </div>
          <div class="section-title">字幕（可选）</div>
          <label class="field">原文台词字幕
            <${Select} value=${f.sub_ja} onChange=${set("sub_ja")}>
              <option value="">不使用（语音识别）</option>
              ${subSources(info).map((s) => html`<option value=${s.key}>${s.label}</option>`)}
            <//></label>
          <div class="field-help">${f.sub_ja ? "台词直接取自字幕，不经语音识别。" : "未提供字幕时使用语音识别；与上下文不符的句子会自动对照画面中的字幕（如有）校正。"}</div>
          <label class="field">参考译文
            <${Select} value=${f.ref} onChange=${set("ref")}>
              <option value="">不使用</option>
              ${subSources(info).map((s) => html`<option value=${s.key}>${s.label}</option>`)}
            <//></label>
          <div class="field-help">${((subSources(info).find((s) => s.key === f.ref) || {}).langs || [])[0] === f.tgt_lang
            ? `${langText(f.tgt_lang)}字幕将直接用作配音台词，仅在与原句时长相差较大时调整措辞。`
            : "用于理解语义和统一译名。带角色名的 ASS 字幕还可直接确定说话人。"}</div>
          <div class="section-title">翻译</div>
          <div class="row">
            <label class="field grow">本集备注
              <input type="text" placeholder="例：本集为夏油离开高专的一集" value=${f.context} onInput=${set("context")}/></label>
          </div>
          <div class="field-help">项目的背景说明会自动提供给模型，此处只需补充本集的情况。</div>
          <label class="field">用途
            <${Select} value=${f.purpose} onChange=${set("purpose")}>
              <option value="private">个人观看与学习</option>
              <option value="own">本人原创内容或本人声音</option>
              <option value="licensed">已获版权方及配音演员授权</option>
            <//></label>
          <div class="field-help">仅记录在本集中，供日后查阅。配音中会嵌入人耳不可闻的 AI 水印（可在设置中关闭）。公开发布克隆声音前，请确认已获授权。</div>`}<//>`;
}
