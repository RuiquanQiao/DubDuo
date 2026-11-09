// Episode editor: layout, line list, playback, timeline, stage bar.
import { useEffect, useRef, useState, useCallback, useMemo } from "preact/hooks";
import { api, fmt, FLAG_LABEL, STATUS_LABEL, EMOTION, DELIVERY, verOld, verName, hasIssue, langText, epTitle } from "./api.js";
import { Timeline } from "./timeline.js";
import { toast, STAGES, ORDER, crumbBus, JobBar, html, takeStale, native, KIND_LABEL, openExport, revealExport, ask, Select } from "./ui.js";
import { Inspector } from "./inspector.js";
import { Overview, GlossaryButton } from "./overview.js";

// 撤销 / 重做 above the lines they act on. Greyed out they still say why when hovered (aria-disabled, not
// disabled: a disabled button gets no pointer events in some windows, so its tooltip would never show).
const UNDO_SCOPE = "撤销和重做针对你在编辑器里的修改：台词、译文、说话人、拆分与合并、角色、本集设置。后台处理（识别、翻译、配音）的结果不在其中，可用暂停或终止控制。修改记录保存在本集文件夹，关闭程序后仍可撤销。";
const UndoArrow = ({ flip }) => html`<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" style=${flip ? "transform:scaleX(-1)" : ""}>
  <path d="M6 3.5 2.5 7 6 10.5M3 7h6.5a4 4 0 0 1 0 8H8" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
function UndoRedo({ hist, undoRedo }) {
  const b = (which, label, key) => {
    const what = hist[which];
    return html`<button class="btn sm ghost undo-btn" aria-disabled=${!what} onClick=${() => what && undoRedo(which)}
      title=${what ? `${label}「${what}」（${key}）` : `没有可${label}的修改。\n\n${UNDO_SCOPE}`}><${UndoArrow} flip=${which === "redo"}/>${label}</button>`;
  };
  return html`<span class="undo-group">${b("undo", "撤销", "Ctrl+Z")}${b("redo", "重做", "Ctrl+Y")}</span>`;
}

// ======================================================================= Editor

export function useProject(pid) {
  const [p, setP] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [rate, setRate] = useState(4.3);
  const [merge, setMerge] = useState([]);
  const [hist, setHist] = useState({ undo: "", redo: "" });
  const [report, setReport] = useState({});
  const [extra, setExtra] = useState({ versions: null, series: null, arousal: {}, exports: null });
  const load = useCallback(async () => {
    const r = await api.get(`/api/projects/${encodeURIComponent(pid)}`);
    setP(r.project); setJobs(r.jobs.map((j) => ({ ...j, _at: Date.now() }))); setRate(r.rate); setMerge(r.merge || []); setHist(r.history || { undo: "", redo: "" }); setReport(r.report || {});
    setExtra({ versions: r.versions, series: r.series, arousal: r.arousal || {}, exports: r.exports });
    return r;
  }, [pid]);
  useEffect(() => { load().catch((e) => toast(e.message, true)); }, [load]);
  const active = jobs.find((j) => j.status === "running" || j.status === "paused" || j.status === "queued");
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => load().catch(() => {}), 1500);
    return () => clearInterval(id);
  }, [active && active.id, load]);
  return { p, setP, jobs, active, load, rate, merge, hist, setHist, report, ...extra };
}

// ticks once a second between polls, so the clock and the countdown move smoothly
export function Editor({ pid }) {
  const { p, setP, jobs, active, load, rate, merge, hist, setHist, report, versions, series, arousal, exports } = useProject(pid);
  const [exporting, setExporting] = useState(false);
  useEffect(() => { if (p) crumbBus.set({ project: series?.name || "", episode: p.episode, name: epTitle(p.name), full: p.name }); }, [p?.name, p?.episode, series?.name]);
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
      else if (last.status === "done" && last.kind === "render") {
        // say where the video is and offer it right away, instead of a bare 已导出
        load().then((r) => {
          const files = (r.exports?.files || []).filter((f) => f.current);
          toast(html`已导出${files.map((f) => html`<div class="path">${f.path}</div>`)}`, false,
            files.flatMap((f) => [{ label: `播放 ${KIND_LABEL[f.kind]}`, fn: () => openExport(base, f) }])
              .concat(native() && files.length ? [{ label: "在文件夹中显示", fn: () => revealExport(files[0]) }] : []));
        });
      } else if (last.status === "done") toast("处理完成");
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
    if (!hist[which]) return toast(which === "undo" ? "没有可撤销的修改" : "没有可重做的修改");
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
    issues: segs.filter(hasIssue).length,
    untranslated: segs.filter((s) => !s.tgt).length,
  };
  const oldIds = new Set(versions ? [...versions.old_voice, ...versions.old_text] : []);
  const shown = segs.filter((s) => filter === "all" || (filter === "issues" ? hasIssue(s) : filter === "untranslated" ? !s.tgt
    : filter === "old" ? oldIds.has(s.id) : s.speaker === filter));
  const audioSrc = listen === "orig" || !hasDub ? mediaV("audio.m4a") : mediaV("dub.m4a", p.mixed_at);
  const cur = playing && subs !== "none" && html`<div class="subtitle-overlay">
    ${(subs === "both" || subs === "tgt") && playing.tgt && html`<span>${playing.tgt}</span>`}
    ${(subs === "both" || subs === "src") && html`<span class=${"srctext" + (subs === "both" ? " ja" : "")}>${playing.src}</span>`}</div>`;

  return html`<div class="editor" data-src-lang=${p.src_lang} ref=${editorRef} style=${layout.left ? { gridTemplateColumns: `minmax(380px, ${layout.left}px) minmax(380px, 1fr)` } : {}}>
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
      <${GlossaryButton} p=${p} base=${base} setP=${edited} load=${load} series=${series}/>
      ${(() => {
        // an export that still matches the episode is opened, not made again; 重新导出 stays available
        const cur = (exports?.files || []).filter((f) => f.current);
        const old = (exports?.files || []).length > 0 && !cur.length;
        return cur.length ? html`<button class="btn primary" title=${cur.map((f) => f.path).join("\n")} onClick=${() => openExport(base, cur[0])}>播放导出视频</button>
            <button class="btn" disabled=${!!active} onClick=${() => setExporting(true)}>重新导出</button>`
          : html`<button class="btn" disabled=${!!active || !hasDub} title=${old ? "导出后本集又有修改，导出的视频已不是最新" : ""}
            onClick=${() => setExporting(true)}>${old ? "重新导出" : "导出视频"}</button>`;
      })()}
    </div>
    ${active && html`<${JobBar} job=${active} onChange=${load}/>`}
    ${!active && jobs.at(-1)?.status === "error" && html`<div class="jobbar" style="color:var(--bad)">处理未完成：${jobs.at(-1).error}</div>`}
    ${!active && jobs.at(-1)?.status === "stopped" && html`<div class="banner">
      <span>处理已终止。已完成的台词已保存，继续处理将补全未完成的步骤和台词。</span>
      <button class="btn sm" onClick=${() => run("all")}>继续处理</button></div>`}
    ${!active && !jobs.length && (p.running?.kind || p.failed?.kind) && html`<div class="banner">
      <span>${p.running?.kind ? "上次处理在应用关闭时尚未完成。" : `上次处理失败：${p.failed.error}`}继续处理将补全未完成的步骤和台词，已完成的部分保持不变。</span>
      <button class="btn sm" onClick=${() => run("all")}>继续处理</button></div>`}
    ${versions && (versions.old_voice.length > 0 || versions.old_text.length > 0) && html`<div class="banner">
      <span>本集有${versions.old_voice.length ? ` ${versions.old_voice.length} 句配音` : ""}${versions.old_voice.length && versions.old_text.length ? "、" : ""}${versions.old_text.length ? ` ${versions.old_text.length} 句翻译` : ""}由 ${versions.used.filter((v) => verOld(v, versions.current)).map(verName).join("、")} 生成，当前版本为 ${verName(versions.current)}。</span>
      <button class="btn sm" onClick=${() => setShowChanges(!showChanges)}>${showChanges ? "收起" : "查看更新内容"}</button>
      <button class="btn sm" onClick=${() => setFilter("old")}>筛选这些台词</button>
      ${versions.old_voice.length > 0 && html`<button class="btn sm" disabled=${!!active} title="已锁定的台词不受影响。原配音版本保留，可在每句中切换对比。"
        onClick=${async () => (await ask(`使用 ${verName(versions.current)} 重新生成 ${versions.old_voice.length} 句配音？原配音版本将保留，可随时切换对比。`, { ok: "重新配音" })) && run("voice", { only: versions.old_voice.filter((id) => !p.segments.find((s) => s.id === id)?.locked) })}>用当前版本重新配音</button>`}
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
          <button class=${listen === "dub" ? "on" : ""} disabled=${!hasDub} onClick=${() => setListen("dub")}>${langText(p.tgt_lang)}配音</button>
          <button class=${listen === "orig" ? "on" : ""} onClick=${() => setListen("orig")}>原声</button>
        </div>
        ${stale && html`<button class="btn sm" disabled=${!!active} onClick=${() => run("mix")} title="修改已在单句试听中生效；连续播放需重新合成音轨。">重新合成音轨</button>`}
        <${Select} class="btn sm" value=${subs} onChange=${(e) => setSubs(e.target.value)} title="画面字幕">
          <option value="both">双语字幕</option><option value="tgt">${langText(p.tgt_lang)}字幕</option><option value="src">${langText(p.src_lang)}字幕</option><option value="none">关闭字幕</option>
        <//>
        <button class="btn sm ${loop ? "on" : ""}" disabled=${!seg} onClick=${() => { setLoop(!loop); if (!loop && seg) seek(seg.start - 0.4, true); }} title="循环播放所选台词（L）">单句循环</button>
        <${Select} class="btn sm" onChange=${(e) => videoRef.current && (videoRef.current.playbackRate = Number(e.target.value))} title="播放速度">
          <option value="1">1×</option><option value="0.75">0.75×</option><option value="0.5">0.5×</option>
        <//>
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
        <div class="grow"></div>
        ${p.characters.length > 0 && html`<label class="char-filter" title="只看某个角色的台词">
          ${chars[filter] && html`<span class="dot" style=${{ background: chars[filter].color }}></span>`}
          <${Select} class=${chars[filter] ? "on" : ""} value=${chars[filter] ? filter : ""} onChange=${(e) => setFilter(e.target.value || "all")}>
            <option value="">全部角色</option>
            ${p.characters.map((c) => html`<option value=${c.id}>${c.name}（${segs.filter((s) => s.speaker === c.id).length} 句）</option>`)}
          <//></label>`}
        <${UndoRedo} hist=${hist} undoRedo=${undoRedo}/>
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
      ${multi.length > 0 && html`<div class="listbar" style="border-top:1px solid var(--line);border-bottom:0;background:var(--multi-bar);max-height:30vh;overflow-y:auto;flex:0 1 auto;min-height:2.6em">
        <span>已选择 ${multi.length} 句，设为：</span>
        ${p.characters.map((c, k) => html`<button class="btn sm" onClick=${() => bulkSpeaker(c.id)}><span class="kbd">${k + 1}</span><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
        <div class="grow"></div><button class="btn sm ghost" onClick=${() => setMulti([])} title="Esc">取消选择</button>
      </div>`}
    </div>

    <${Timeline} p=${p} segs=${segs} chars=${chars} base=${base} now=${now} sel=${sel} onSeek=${seek}
      onSelect=${(id) => setSel(id)} patchSeg=${patchSeg} folded=${!!layout.timelineFolded} onFold=${(v) => setLayout((l) => ({ ...l, timelineFolded: v }))}/>
    ${exporting && html`<${ExportDialog} p=${p} exports=${exports} onClose=${() => setExporting(false)} onExport=${(kind) => { setExporting(false); run("render", { kind }); }}/>`}
  </div>`;
}

// 导出视频: the formats, where the files go (the project's 导出 folder), and what this episode already exported
function ExportDialog({ p, exports, onClose, onExport }) {
  const [cfg, setCfg] = useState(null);
  const [kinds, setKinds] = useState(null);
  useEffect(() => { api.get("/api/settings").then((d) => { setCfg(d); setKinds(d.settings.export_kinds?.length ? d.settings.export_kinds : ["mkv"]); }); }, []);
  if (!cfg) return null;
  const dir = exports?.dir || "";
  const toggle = (k) => setKinds(kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k]);
  const go = async () => {
    await api.put("/api/settings", { export_kinds: kinds }).catch(() => {});
    onExport(kinds.length === 2 ? "all" : kinds[0]);
  };
  const prev = exports?.files || [];
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && onClose()}>
    <div class="modal" style="width:min(620px,94vw)">
      <header>导出视频<div class="grow"></div><button class="btn ghost" onClick=${onClose}>✕</button></header>
      <div class="body">
        <div class="section-title">格式</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${kinds.includes("mkv")} onChange=${() => toggle("mkv")}/>MKV</label>
        <div class="field-help">${langText(p.tgt_lang)}配音与原声两条音轨，附${langText(p.tgt_lang)}、${langText(p.src_lang)}和双语字幕，可在播放器中切换。画面直接复制，不损失画质，约 1 分钟完成。</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${kinds.includes("mp4")} onChange=${() => toggle("mp4")}/>MP4</label>
        <div class="field-help">${langText(p.tgt_lang)}配音，双语字幕嵌入画面，适合手机和不支持切换字幕的播放器。需要重新编码画面，一集约需数分钟。</div>
        <div class="section-title">保存位置</div>
        <div class="row"><span class="path grow">${dir}</span>${native() && dir && html`<button class="btn sm" onClick=${() => native().reveal(dir)}>打开</button>`}</div>
        <div class="field-help">导出的视频保存在项目文件夹的「导出」中，数据文件夹可在「设置」中更改。再次导出同一集时替换上次导出的同格式文件。</div>
        ${prev.length > 0 && html`<div class="section-title">本集已导出</div>
          ${prev.map((f) => html`<div class="row"><span class="path grow">${f.path}</span>
            <span class=${"pill " + (f.current ? "ok" : "warn")}>${f.current ? "最新" : "导出后有修改"}</span></div>`)}`}
      </div>
      <footer><button class="btn" onClick=${onClose}>取消</button><button class="btn primary" disabled=${!kinds.length} onClick=${go}>导出</button></footer>
    </div></div>`;
}

export function EmoTag({ d }) {
  if (!d || !d.emotion) return null;
  const [label, color] = EMOTION[d.emotion] || [d.emotion, "#9aa1b1"];
  const dl = d.delivery && d.delivery !== "normal" ? "，" + (DELIVERY[d.delivery] || d.delivery) : "";
  return html`<span class="emo" style=${{ color, borderColor: color + "66" }} title=${[d.note, d.to && "对象：" + d.to, d.by === "user" ? "已手动修改" : "剧本分析标注"].filter(Boolean).join("；")}>
    ${["", "略", "", "强烈"][d.intensity || 0] || ""}${label}${dl}</span>`;
}


export function LineRow({ s, n, c, sel, playing, picked, onClick }) {
  const ref = useRef();
  useEffect(() => { if (sel && ref.current) ref.current.scrollIntoView({ block: "nearest" }); }, [sel]);
  const kept = (c && !c.dub) || s.mode === "original";
  const st = s.fit && s.fit.status && STATUS_LABEL[s.fit.status];
  // the list shows the single most serious problem (+N more on hover); everything is in the inspector
  const SEV = { bad: 0, warn: 1, blue: 2 };
  const issues = [
    ...s.flags.filter((f) => f !== "overflow" && f !== "tight" && f !== "short" && FLAG_LABEL[f]).map((f) => FLAG_LABEL[f]),
    ...(st && !kept && st[1] !== "ok" ? [[st[0] + (s.fit.speed > 1.02 ? " " + s.fit.speed.toFixed(2) + "x" : ""), st[1]]] : []),
    ...(takeStale(s) && !kept ? [["需重新配音", "bad"]] : []),
  ].sort((a, b) => (SEV[a[1]] ?? 3) - (SEV[b[1]] ?? 3));
  const extra = [s.takes.length > 1 && `${s.takes.length} 个配音版本`, s.note && "译注：" + s.note].filter(Boolean);
  return html`<div ref=${ref} class=${["line", sel && "sel", picked && "picked", playing && "playing", s.locked && "locked", kept && "kept"].filter(Boolean).join(" ")} onClick=${onClick}>
    <div class="n">${n}</div>
    <div class="t">${fmt(s.start)}<br/><span class="who" style=${{ color: c ? c.color : "var(--faint)" }}>${c ? c.name : "?"}</span></div>
    <div>
      <div class="src srctext">${s.src || html`<span class="faint">无识别结果</span>`}</div>
      <div class=${"tgt" + (s.tgt ? "" : " empty")}>${s.flags.includes("song") ? html`<span class="faint">歌词 · 保留原唱</span>` : kept ? html`<span class="faint">保留原声</span>` : s.tgt || "未翻译"}</div>
      <div class="meta">
        ${issues[0] && html`<span class="pill ${issues[0][1]}">${issues[0][0]}</span>`}
        ${issues.length > 1 && html`<span class="pill" title=${issues.map((i) => i[0]).join("\n")}>另有 ${issues.length - 1} 项</span>`}
        ${!s.flags.includes("song") && html`<${EmoTag} d=${s.direction}/>`}
        ${extra.length > 0 && !s.flags.includes("song") && html`<span class="faint line-extra" title=${extra.join("\n")}>${[s.takes.length > 1 && `${s.takes.length} 版`, s.note && "译注"].filter(Boolean).join(" · ")}</span>`}
      </div>
    </div>
  </div>`;
}

// ---------------------------------------------------------------------- Inspector (one line)
