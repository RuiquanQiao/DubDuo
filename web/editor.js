// Episode editor: layout, line list, playback, timeline, stage bar.
import { useEffect, useRef, useState, useCallback, useMemo } from "preact/hooks";
import { api, fmt, FLAG_LABEL, STATUS_LABEL, EMOTION, DELIVERY, verName, hasIssue, langText, epTitle, plainError } from "./api.js";
import { Timeline } from "./timeline.js";
import { toast, STAGES, ORDER, crumbBus, JobBar, html, takeStale, native, KIND_LABEL, openExport, revealExport, ask, Select, Icon, IconButton, Segments, Slider, useLayout, Modal, Pop, Btn, BUSY, sound, playSound, stopSound } from "./ui.js";
import { Inspector } from "./inspector.js";
import { Overview, GlossaryButton } from "./overview.js";
import { oldText, reasonsText, updateAll } from "./refresh.js";

const OLD = new Set(["text", "version", "model", "numbers"]); // refresh.py OLD

// 撤销 / 重做 above the lines they act on. Greyed out they still say why when hovered (aria-disabled, not
// disabled: a disabled button gets no pointer events in some windows, so its tooltip would never show).
const UNDO_SCOPE = "可撤销和重做的内容：对台词、译文、说话人、角色和本集设置的修改，以及拆分与合并。「全部更新」前的译文可以恢复，其他识别、翻译、配音等处理结果无法撤销。修改记录随本集保存，关闭程序后仍可撤销。";
function UndoRedo({ hist, undoRedo }) {
  const b = (which, label, key) => {
    const what = hist[which];
    return html`<button class="icon-btn undo-btn" aria-label=${label} aria-disabled=${!what} onClick=${() => what && undoRedo(which)}
      title=${what ? `${label}「${what}」（${key}）` : `没有可${label}的修改。\n\n${UNDO_SCOPE}`}><${Icon} name=${which}/></button>`;
  };
  return html`<span class="undo-group">${b("undo", "撤销", "Ctrl+Z")}${b("redo", "重做", "Ctrl+Y")}</span>`;
}

const KEYS = [["空格", "播放或暂停"], ["← →", "后退或前进 5 秒"], ["↑ ↓", "上一句、下一句台词"], ["Enter", "试听所选台词的配音"], ["O", "试听所选台词的原声"],
  ["Tab", "切换配音与原声"], ["L", "循环所选台词"], ["M", "静音"], ["F", "全屏"], ["1–9", "将所选台词设为对应编号的角色"], ["Shift+单击", "选择连续的多句台词"],
  ["Ctrl+单击", "逐句选择多句台词"], ["Ctrl+Z", "撤销"], ["Ctrl+Y", "重做"]];

// What a press on a step does. A step that replaces finished work asks first: its button also is the sign of how far the
// episode is, and is easily pressed by mistake.
const RERUN = {
  prepare: { tip: "补全缺少的音轨与预览画面，已有的文件保持不变。" },
  transcribe: { tip: "重新识别台词。", ok: "重新识别", then: true, ask: "重新识别台词？未锁定的台词、译文和配音将全部被替换，无法撤销。识别完成后自动继续后续步骤。" },
  diarize: { tip: "重新按声音区分角色。", ok: "重新区分", ask: "重新区分角色？未锁定台词的说话人将重新指定，无法撤销。译文保持不变，说话人改变的台词需重新配音。" },
  script: { tip: "通读整集台词，识别角色名，并标注每句的情绪、表达方式和对象。", ok: "重新分析", ask: "重新进行剧本分析？自动标注的情绪与表达方式将被替换，手动修改的标注、译文和配音保持不变。" },
  translate: { tip: "翻译尚未翻译的台词，已有译文保持不变。" },
  voice: { tip: "为尚未配音的台词生成配音，已有配音保持不变。" },
  render: { tip: "选择格式并导出视频。" },
};
const stop = (raw, s = plainError(raw)) => (/[。！？.!?]$/.test(s.trim()) ? s : s + "。");

// Full screen: the picture and its controls fill the screen (the page asks the browser; the program's own window follows in
// window.js / Frame.cs). The whole page goes full screen, not only the player, so lists and tooltips still show above it.
// Returns [on, controls hidden, toggle]: the controls go after a moment without the mouse while the video plays.
function useStage() {
  const [on, setOn] = useState(false), [quiet, setQuiet] = useState(false);
  useEffect(() => {
    const change = () => { const f = !!document.fullscreenElement; document.documentElement.toggleAttribute("data-stage", f); setOn(f); };
    document.addEventListener("fullscreenchange", change);
    return () => { document.removeEventListener("fullscreenchange", change); document.documentElement.removeAttribute("data-stage"); if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); };
  }, []);
  useEffect(() => {
    setQuiet(false);
    if (!on) return;
    let id;
    const wake = () => {
      setQuiet(false);
      clearTimeout(id);
      id = setTimeout(function rest() { // not while a list is open, a control has the pointer or the video stands still
        if (document.querySelector(".select-list") || document.querySelector(".screen .transport:hover") || document.querySelector(".screen video")?.paused) id = setTimeout(rest, 800);
        else setQuiet(true);
      }, 2500);
    };
    wake();
    const all = ["pointermove", "pointerdown", "keydown"];
    all.forEach((e) => addEventListener(e, wake));
    return () => { clearTimeout(id); all.forEach((e) => removeEventListener(e, wake)); };
  }, [on]);
  const toggle = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => toast("无法进入全屏", true));
  return [on, quiet, toggle];
}

// ======================================================================= Editor

export function useProject(pid) {
  const [p, setP] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [rate, setRate] = useState(4.3);
  const [merge, setMerge] = useState([]), [same, setSame] = useState([]); // characters that sound alike; that are one person
  const [hist, setHist] = useState({ undo: "", redo: "" });
  const [report, setReport] = useState({});
  const [extra, setExtra] = useState({ versions: null, series: null, arousal: {}, exports: null });
  const load = useCallback(async () => {
    const r = await api.get(`/api/projects/${encodeURIComponent(pid)}`);
    setP(r.project); setJobs(r.jobs.map((j) => ({ ...j, _at: Date.now() }))); setRate(r.rate); setMerge(r.merge || []); setSame(r.same || []); setHist(r.history || { undo: "", redo: "" }); setReport(r.report || {});
    setExtra({ versions: r.versions, series: r.series, arousal: r.arousal || {}, exports: r.exports, outdated: r.outdated });
    return r;
  }, [pid]);
  const [failed, setFailed] = useState(""); // the episode could not be opened
  const open = useCallback(() => { setFailed(""); load().catch((e) => setFailed(e.message)); }, [load]);
  useEffect(open, [open]);
  const active = jobs.find((j) => j.status === "running" || j.status === "paused" || j.status === "queued");
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => load().catch(() => {}), 1500);
    return () => clearInterval(id);
  }, [active && active.id, load]);
  return { p, setP, jobs, active, load, failed, open, rate, merge, same, hist, setHist, report, setExtra, ...extra };
}

// ticks once a second between polls, so the clock and the countdown move smoothly
export function Editor({ pid, openSettings }) {
  const { p, setP, jobs, active, load, failed, open, rate, merge, same, hist, setHist, report, versions, series, arousal, exports, outdated, setExtra } = useProject(pid);
  const [exporting, setExporting] = useState(false);
  useEffect(() => { if (p) crumbBus.set({ project: series?.name || "", sid: series?.id || "", episode: p.episode, name: epTitle(p.name), full: p.name }); }, [p?.name, p?.episode, series?.name]);
  const [showChanges, setShowChanges] = useState(false);
  const [putAway, setPutAway] = useState("");
  const [sel, setSel] = useState(null);
  const [listen, setListen] = useState("dub"); // dub | orig
  const [subs, setSubs] = useState(localStorage.subs || "both"); // both | tgt | src | none
  const arrange = useLayout(); // 设置 › 外观 › 编辑页布局
  const [speed, setSpeed] = useState(1);
  const [vol, setVol] = useState(() => { try { return { level: 1, muted: false, ...JSON.parse(localStorage.volume || "{}") }; } catch { return { level: 1, muted: false }; } });
  const [full, quiet, toggleFull] = useStage();
  const [loop, setLoop] = useState(false); // learning: repeat the current line
  useEffect(() => { localStorage.subs = subs; }, [subs]);
  const [filter, setFilter] = useState("all");
  const [now, setNow] = useState(0);
  const [paused, setPaused] = useState(true);
  // pane sizes the user dragged (remembered per machine); null = automatic
  // kept apart for each 编辑页布局: a height that suits one leaves no room in another
  const [sizes, setSizes] = useState(() => { try { const s = JSON.parse(localStorage.editorLayout || "{}"); return s.stack || s.split || s.picture ? s : { split: s, picture: s }; } catch { return {}; } });
  const layout = sizes[arrange] || {};
  const setLayout = (f) => setSizes((s) => ({ ...s, [arrange]: f(s[arrange] || {}) }));
  useEffect(() => { try { localStorage.editorLayout = JSON.stringify(sizes); } catch {} }, [sizes]);
  const editorRef = useRef();
  const playerRef = useRef();
  const controlsRef = useRef();
  useEffect(() => { // one to three rows, depending on the width: the column keeps exactly that much for them
    const el = controlsRef.current;
    if (!el) return;
    const o = new ResizeObserver(() => el.parentElement.style.setProperty("--controls", el.offsetHeight + "px"));
    o.observe(el);
    return () => o.disconnect();
  }, [!!p]);
  const [dragging, setDragging] = useState(null);
  const e0 = useRef({ top: 0, bottom: 0 }); // where the splitter and the picture's lower edge were when the drag began
  const dragPlayer = (e) => { e.preventDefault(); e0.current = { top: e.currentTarget.getBoundingClientRect().top, bottom: playerRef.current.getBoundingClientRect().bottom }; setDragging("player"); };
  useEffect(() => {
    if (!dragging) return;
    const move = (e) => {
      if (dragging === "cols") {
        const r = editorRef.current.getBoundingClientRect();
        setLayout((l) => ({ ...l, left: Math.round(Math.min(Math.max(e.clientX - r.left, 380), r.width - 380)) }));
      } else if (dragging === "detail") {
        const r = editorRef.current.querySelector(".right").getBoundingClientRect();
        setLayout((l) => ({ ...l, detail: Math.round(Math.min(Math.max(r.bottom - e.clientY, 160), r.height - 200)) }));
      } else {
        // the splitter may have the controls and the timeline between itself and the picture: it follows the pointer all the same
        const r = playerRef.current.getBoundingClientRect(), rest = e0.current.top - e0.current.bottom;
        setLayout((l) => ({ ...l, player: Math.round(Math.min(Math.max(e.clientY - r.top - rest, 90), innerHeight * 0.75)) })); // what is below keeps its least height (CSS)
      }
    };
    const up = () => setDragging(null);
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
    return () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  }, [dragging]);
  const videoRef = useRef();
  const audioRef = useRef();
  useEffect(() => stopSound, []);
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
  const old = useRef(0), toldOld = useRef(0); // the track playing leaves out later changes: said once per track
  old.current = stale && hasDub && listen !== "orig" && !active ? p.mixed_at : 0;
  const mediaV = (name, t) => `${base}/media/${name}?v=${t || 0}`;

  // keep the separate audio element in sync with the (muted) video
  useEffect(() => {
    const v = videoRef.current, a = audioRef.current;
    if (!v || !a) return;
    const sync = () => { if (Math.abs(a.currentTime - v.currentTime) > 0.12) a.currentTime = v.currentTime; };
    const onPlay = () => {
      if (old.current && old.current !== toldOld.current) { toldOld.current = old.current; toast("当前播放的是上次合成的音轨，不含此后的修改。单击「重新合成音轨」后生效。"); }
      stopSound(); sync(); a.play().catch(() => {}); setPaused(false); };
    const onPause = () => { a.pause(); setPaused(true); };
    const onTime = () => { setNow(v.currentTime); sync(); };
    const onRate = () => (a.playbackRate = v.playbackRate);
    onRate();
    v.addEventListener("play", onPlay); v.addEventListener("pause", onPause); v.addEventListener("seeking", sync);
    v.addEventListener("timeupdate", onTime); v.addEventListener("ratechange", onRate);
    return () => { v.removeEventListener("play", onPlay); v.removeEventListener("pause", onPause); v.removeEventListener("seeking", sync); v.removeEventListener("timeupdate", onTime); v.removeEventListener("ratechange", onRate); };
  }, [p && p.stage !== "created", listen]);

  useEffect(() => { // one volume for the episode and for single lines
    try { localStorage.volume = JSON.stringify(vol); } catch {}
    for (const a of [audioRef.current, sound]) if (a) { a.volume = vol.level; a.muted = vol.muted; }
  }, [vol, p && p.stage !== "created", listen]);
  useEffect(() => { if (videoRef.current) videoRef.current.playbackRate = speed; }, [speed, p && p.stage !== "created"]);

  const playPause = () => { const v = videoRef.current; if (v) v.paused ? v.play() : v.pause(); };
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
  const markEdited = () => { api.get(`${base}/history`).then(setHist).catch(() => {}); api.get(`${base}/outdated`).then((outdated) => setExtra((x) => ({ ...x, outdated }))).catch(() => {}); };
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
  const playLine = (s, orig) => {
    playSound(`${base}/segments/${s.id}/preview?orig=${orig ? 1 : 0}`);
    const v = videoRef.current;
    if (v) { v.currentTime = Math.max(0, s.start - 0.6); }
  };

  // keyboard
  useEffect(() => {
    const on = (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) || document.querySelector(".scrim")) return; // typing, or a dialog is open
      if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z")) { e.preventDefault(); undoRedo(e.shiftKey ? "redo" : "undo"); return; }
      if ((e.ctrlKey || e.metaKey) && e.key === "y") { e.preventDefault(); undoRedo("redo"); return; }
      if (e.ctrlKey || e.metaKey || e.altKey) return; // Alt+← goes back a page, as everywhere
      const i = segs.findIndex((s) => s.id === sel);
      if (e.key === "ArrowDown" || e.key === "j") { e.preventDefault(); const n = segs[Math.min(i + 1, segs.length - 1)]; if (n) { setSel(n.id); seek(n.start - 0.3); } }
      if (e.key === "ArrowUp" || e.key === "k") { e.preventDefault(); const n = segs[Math.max(i - 1, 0)]; if (n) { setSel(n.id); seek(n.start - 0.3); } }
      if (e.key === " ") { e.preventDefault(); playPause(); }
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); const v = videoRef.current; v && seek(Math.min(v.duration || 1e9, v.currentTime + (e.key === "ArrowLeft" ? -5 : 5))); }
      if (e.key.toLowerCase() === "f") { e.preventDefault(); toggleFull(); }
      if (e.key.toLowerCase() === "m") setVol((x) => ({ ...x, muted: !x.muted }));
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

  if (!p) return failed ? html`<div class="empty-state" role="alert">无法打开本集：${failed}<div class="row" style="justify-content:center;margin-top:12px">
    <button class="btn" onClick=${open}>重试</button><button class="btn" onClick=${() => (location.hash = "")}>全部项目</button></div></div>` : html`<div class="empty-state">正在加载…</div>`;
  const press = async (stage, done) => {
    const r = RERUN[stage];
    if (stage === "render") return setExporting(true);
    if (stage === "translate" && !p.segments.some((s) => s.src && !s.tgt && !s.locked && !s.flags.includes("song"))) return toast("没有尚未翻译的台词。如需重新翻译全部台词，请使用概览中的「批量操作」。");
    if (stage === "voice" && done && !p.segments.some((s) => s.tgt && !s.take_id && !s.locked && s.mode !== "original" && (chars[s.speaker]?.dub ?? true))) return toast("没有尚未配音的台词。如需重新配音全部台词，请使用概览中的「批量操作」。");
    if (done && r.ask && !(await ask(r.ask, { ok: r.ok, danger: true }))) return;
    await run(stage, stage === "voice" ? { regenerate: false } : {});
    if (done && r.then) await run("all");
  };
  const stageIdx = ORDER.indexOf(p.stage);
  const counts = {
    all: segs.length,
    issues: segs.filter(hasIssue).length,
    untranslated: segs.filter((s) => !s.tgt).length,
  };
  const oldIds = new Set((outdated?.reasons || []).filter((r) => OLD.has(r.key)).flatMap((r) => r.ids));
  const flag = filter.startsWith("flag:") && filter.slice(5); // one kind of problem, picked in the overview
  const shown = segs.filter((s) => filter === "all" || (filter === "issues" ? hasIssue(s) : filter === "untranslated" ? !s.tgt
    : filter === "old" ? oldIds.has(s.id) : flag ? s.flags.includes(flag) : s.speaker === filter));
  const oldKey = versions && `oldnote:${pid}:${versions.current}`;
  const oldNote = active?.kind !== "update" && versions && outdated?.old && putAway !== oldKey && !localStorage.getItem(oldKey);
  const update = async () => { if (await updateAll([pid])) load(); };
  const audioSrc = listen === "orig" || !hasDub ? mediaV("audio.m4a") : mediaV("dub.m4a", p.mixed_at);
  const cur = playing && subs !== "none" && html`<div class="subtitle-overlay">
    ${(subs === "both" || subs === "tgt") && playing.tgt && html`<span>${playing.tgt}</span>`}
    ${(subs === "both" || subs === "src") && html`<span class=${"srctext" + (subs === "both" ? " ja" : "")}>${playing.src}</span>`}</div>`;

  // several lines picked: what can be done with all of them, beside the detail (it squeezed the list to one line when it stood below it)
  const several = multi.length > 0 && html`<div class="listbar" style="border-top:1px solid var(--line);background:var(--multi-bar);max-height:30vh;overflow-y:auto;flex:0 1 auto;min-height:2.6em">
    <span>已选择 ${multi.length} 句，设为：</span>
    ${p.characters.map((c, k) => html`<button class="btn sm" onClick=${() => bulkSpeaker(c.id)}><span class="kbd">${k + 1}</span><span class="dot" style=${{ background: c.color }}></span>${c.name}</button>`)}
    <div class="grow"></div><${IconButton} icon="close" size="text" class="sm" label="取消选择（Esc）" onClick=${() => setMulti([])}/>
  </div>`;
  const detail = html`<div class="inspector" key="detail" style=${arrange === "picture" ? { flex: `0 0 ${layout.detail ? layout.detail + "px" : "46%"}` } : {}}>
    ${seg ? html`<${Inspector} key=${seg.id} p=${p} seg=${seg} chars=${chars} base=${base} rate=${rate} patchSeg=${patchSeg} playLine=${playLine} load=${load} busy=${!!active} setP=${edited} onClose=${() => setSel(null)} now=${now}
            arousal=${arousal} versions=${versions}/>`
          : html`<${Overview} p=${p} base=${base} load=${load} setFilter=${setFilter} busy=${!!active} merge=${merge} same=${same} report=${report} setP=${setP} series=${series} versions=${versions} run=${run} outdated=${outdated} update=${update}
            onJump=${(id) => { const s = segs.find((x) => x.id === id); if (s) { setSel(id); seek(s.start - 0.3); } }}/>`}
  </div>`;

  const timeline = html`<${Timeline} key="timeline" p=${p} segs=${segs} chars=${chars} base=${base} now=${now} sel=${sel} onSeek=${seek}
      onSelect=${(id) => setSel(id)} patchSeg=${patchSeg} folded=${!!layout.timelineFolded} onFold=${(v) => setLayout((l) => ({ ...l, timelineFolded: v }))}/>`;
  const linesFolded = arrange === "stack" && !!layout.linesFolded;
  const lines = html`<div class=${flag ? "lines flagged" : "lines"} key="lines">
      <div class="listbar">
        ${arrange === "stack" && html`<${IconButton} icon=${linesFolded ? "right" : "down"} size="text" class="sm" label=${linesFolded ? "展开台词" : "收起台词，画面占用其空间"} onClick=${() => setLayout((l) => ({ ...l, linesFolded: !linesFolded }))}/>`}
        <button class="btn sm ${filter === "all" ? "on" : ""}" onClick=${() => setFilter("all")}>全部 ${counts.all}</button>
        <button class="btn sm ${filter === "issues" ? "on" : ""}" onClick=${() => setFilter("issues")}>待处理 ${counts.issues}</button>
        ${flag && html`<button class="btn sm on" title="单击恢复显示全部台词" onClick=${() => setFilter("all")}>${FLAG_LABEL[flag]?.[0]} ${shown.length}<${Icon} name="close" size="tag"/></button>`}
        ${counts.untranslated > 0 && html`<button class="btn sm ${filter === "untranslated" ? "on" : ""}" onClick=${() => setFilter("untranslated")}>未翻译 ${counts.untranslated}</button>`}
        ${oldIds.size > 0 && html`<button class="btn sm ${filter === "old" ? "on" : ""}" onClick=${() => setFilter("old")} title="由旧版本生成的翻译或配音">旧版本 ${oldIds.size}</button>`}
        <div class="grow"></div>
        ${p.characters.length > 0 && html`<label class="char-filter" title="只看某个角色的台词">
          ${chars[filter] && html`<span class="dot" style=${{ background: chars[filter].color }}></span>`}
          <${Select} class=${"btn sm" + (chars[filter] ? " on" : "")} value=${chars[filter] ? filter : ""} onChange=${(e) => setFilter(e.target.value || "all")}>
            <option value="">全部角色</option>
            ${p.characters.map((c) => html`<option value=${c.id}>${c.name}（${segs.filter((s) => s.speaker === c.id).length} 句）</option>`)}
          <//></label>`}
        <${UndoRedo} hist=${hist} undoRedo=${undoRedo}/>
      </div>
      ${!linesFolded && html`<div class="list">
        ${shown.length === 0 && html`<div class="empty-state">${p.stage === "created" || p.stage === "separated" ? (active ? "正在处理。台词识别完成后将显示在此处。" : "台词尚未识别。单击上方的步骤或「继续处理」开始。") : segs.length ? "没有符合条件的台词。" : "本集没有识别到台词。"}</div>`}
        ${shown.map((s) => html`<${LineRow} key=${s.id} s=${s} n=${segs.indexOf(s) + 1} c=${chars[s.speaker]} sel=${s.id === sel} playing=${playing && playing.id === s.id} follow=${!paused}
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
      </div>`}
      ${arrange !== "stack" && several}
  </div>`;

  // the step at work, also when it was passed long ago (lines voiced again): not shown as finished while it runs
  const step = active && active.status !== "queued" ? active.steps?.[active.step]?.key : "";
  const working = { qc: "voice", fix: "voice", voice_line: "voice", voice_load: "voice", mix: "render" }[step] || step;
  return html`<div class="editor" data-src-lang=${p.src_lang} ref=${editorRef} data-arrange=${arrange} data-lines=${linesFolded ? "folded" : "open"} style=${layout.left ? { gridTemplateColumns: `minmax(380px, ${layout.left}px) minmax(380px, 1fr)` } : {}}>
    <div class="stagebar" data-at=${working || ""}>
      ${STAGES.map(([st, label, stage], i) => {
        // projects from before script reading went straight past it
        const done = working !== stage && stageIdx > i && (stage !== "script" || p.segments.some((s) => s.direction && s.direction.emotion));
        return html`<${Btn} class=${"stage " + (done ? "done" : (working ? working === stage : stageIdx === i) ? "cur" : "")}
          title=${RERUN[stage].tip} why=${active ? BUSY : i > stageIdx ? `请先完成「${STAGES[stageIdx][1]}」。` : ""} onClick=${() => press(stage, stageIdx > i)}>
          <span class="num">${done ? html`<${Icon} name="check" size="tag"/>` : i + 1}</span>${label}<//>`;
      })}
      <div class="grow"></div>
      <${GlossaryButton} p=${p} base=${base} setP=${edited} load=${load} series=${series}/>
      ${(() => {
        // an export that still matches the episode is opened, not made again; 重新导出 stays available
        const cur = (exports?.files || []).filter((f) => f.current);
        const old = (exports?.files || []).length > 0 && !cur.length;
        return cur.length ? html`<button class="btn primary" title=${cur.map((f) => f.path).join("\n")} onClick=${() => openExport(base, cur[0])}>播放导出视频</button>
            <${Btn} class="btn" why=${active ? BUSY : ""} onClick=${() => setExporting(true)}>重新导出<//>`
          : html`<${Btn} why=${active ? BUSY : !hasDub ? "尚无配音，配音完成后才能导出。" : ""} title=${old ? "导出后本集又有修改，导出的视频已不是最新" : ""}
            onClick=${() => setExporting(true)}>${old ? "重新导出" : "导出视频"}<//>`;
      })()}
    </div>
    ${active && html`<${JobBar} job=${active} onChange=${load}/>`}
    ${!active && jobs.at(-1)?.status === "error" && jobs.at(-1).kind !== "voice-line" && html`<div class="banner" role="alert">
      <span>${jobs.at(-1).kind === "render" ? "导出失败" : "处理失败"}：${stop(jobs.at(-1).error)}${jobs.at(-1).kind === "render" ? "" : "已完成的部分已保存。"}</span>
      ${jobs.at(-1).kind === "render" ? html`<button class="btn sm" onClick=${() => setExporting(true)}>重新导出</button>` : html`<button class="btn sm" onClick=${() => run("all")}>继续处理</button>`}</div>`}
    ${!active && jobs.at(-1)?.status === "stopped" && html`<div class="banner">
      <span>处理已终止。已完成的台词已保存，继续处理将补全未完成的步骤和台词。</span>
      <button class="btn sm" onClick=${() => run("all")}>继续处理</button></div>`}
    ${!active && !jobs.length && (p.running?.kind || p.failed?.kind) && html`<div class="banner">
      <span>${p.running?.kind ? "上次处理在应用关闭时尚未完成。" : `上次处理失败：${stop(p.failed.error)}`}继续处理将补全未完成的步骤和台词，已完成的部分保持不变。</span>
      <button class="btn sm" onClick=${() => run("all")}>继续处理</button></div>`}
    ${oldNote && html`<div class="banner">
      <span title=${reasonsText(outdated) + "。"}><b>本集含旧版本内容：</b>${oldText(outdated)}需要更新。</span>
      <${Btn} class="btn sm primary" why=${active ? BUSY : ""} title="一次完成翻译、配音、回听校验、合成音轨和重新导出" onClick=${update}>全部更新<//>
      ${versions.changes.length > 0 && html`<button class="btn sm" aria-expanded=${showChanges} onClick=${() => setShowChanges(!showChanges)}>${showChanges ? "收起更新内容" : "更新内容"}</button>`}
      <div class="grow"></div><${IconButton} icon="close" size="text" label="关闭此提示。仍可在「概览」中更新，或以「旧版本」筛选相关台词。" onClick=${() => { localStorage.setItem(oldKey, "1"); setPutAway(oldKey); }}/>
      ${showChanges && html`<div class="changes">${versions.changes.map((c) => html`<div><b>${verName(c.version)}</b><ul style="margin:2px 0 4px 18px;padding:0">${c.notes.map((n) => html`<li>${n}</li>`)}</ul></div>`)}</div>`}
    </div>`}

    <div class="left">
      <div class=${"vsplit" + (dragging === "cols" ? " on" : "")} title="拖动调整宽度，双击恢复默认"
        onPointerDown=${(e) => { e.preventDefault(); setDragging("cols"); }} onDblClick=${() => setLayout((l) => ({ ...l, left: null }))}></div>
      <div class=${"screen" + (quiet ? " quiet" : "")}>
      <div class="player" ref=${playerRef} style=${layout.player && arrange !== "picture" && !linesFolded ? { height: layout.player + "px" } : {}}>
        ${p.stage !== "created" ? html`<video ref=${videoRef} src=${mediaV("video.mp4")} muted playsinline onClick=${playPause} onDblClick=${toggleFull}></video>` : html`<div class="empty-state">${active ? "正在准备画面…" : "尚无画面。分离人声步骤完成后将显示在此处。"}</div>`}
        <audio ref=${audioRef} src=${audioSrc} preload="auto"></audio>
        ${cur}
      </div>
      <div class="transport" ref=${controlsRef}>
        ${full && html`<${Slider} class="seek" label="播放位置" value=${now} max=${p.duration || 1} step=${5} text=${`${fmt(now)} / ${fmt(p.duration)}`} onChange=${(t) => { setNow(t); seek(t); }}/>`}
        <${IconButton} icon=${paused ? "play" : "pause"} label=${paused ? "播放（空格）" : "暂停（空格）"} onClick=${playPause}/>
        <span class="vol"><${IconButton} icon=${vol.muted || !vol.level ? "muted" : "volume"} label=${vol.muted ? "取消静音（M）" : "静音（M）"} onClick=${() => setVol((x) => ({ level: x.level || 1, muted: !x.muted && x.level > 0 }))}/>
        <${Slider} class="volume" label="音量" value=${vol.muted ? 0 : vol.level} text=${`${Math.round((vol.muted ? 0 : vol.level) * 100)}%`} onChange=${(v) => setVol({ level: v, muted: false })}/></span>
        <span class="time">${fmt(now)} / ${fmt(p.duration)}</span>
        <div class="grow"></div>
        ${stale && html`<${Btn} class="btn sm" why=${active ? BUSY : ""} onClick=${() => run("mix")} title="修改已在单句试听中生效；连续播放需重新合成音轨。">重新合成音轨<//>`}
        <${Segments} small label="音轨" value=${hasDub ? listen : "orig"} onChange=${setListen} options=${[{ id: "dub", label: `${langText(p.tgt_lang)}配音`, disabled: !hasDub, title: "切换音轨（Tab）" }, { id: "orig", label: "原声", title: "切换音轨（Tab）" }]}/>
        <${Select} class="btn sm" value=${subs} onChange=${(e) => setSubs(e.target.value)} title="画面字幕">
          <option value="both">双语字幕</option><option value="tgt">${langText(p.tgt_lang)}字幕</option><option value="src">${langText(p.src_lang)}字幕</option><option value="none">关闭字幕</option>
        <//>
        <${Select} class="btn sm" value=${String(speed)} onChange=${(e) => setSpeed(Number(e.target.value))} title="播放速度">
          ${[2, 1.5, 1.25, 1, 0.75, 0.5].map((v) => html`<option value=${String(v)}>${v}×</option>`)}
        <//>
        <${IconButton} icon="loop" class="loop-btn" label="循环播放所选台词（L）" on=${loop} disabled=${!seg} onClick=${() => { setLoop(!loop); if (!loop && seg) seek(seg.start - 0.4, true); }}/>
        <${Pop} icon="keyboard" class="keys-btn" label="键盘快捷键"><h4>键盘快捷键</h4><div class="key-list">${KEYS.map(([k, d]) => html`<span><span class="kbd">${k}</span></span><span>${d}</span>`)}</div><//>
        <${IconButton} icon=${full ? "unfull" : "full"} label=${full ? "退出全屏（F 或 Esc）" : "全屏（F，或双击画面）"} class="full-btn" onClick=${toggleFull}/>
      </div>
      </div>
      ${arrange === "split" && html`<div class=${"hsplit" + (dragging === "player" ? " on" : "")} title="拖动调整画面高度，双击恢复默认"
        onPointerDown=${dragPlayer} onDblClick=${() => setLayout((l) => ({ ...l, player: null }))}></div>${detail}`}
      ${arrange === "stack" && html`${timeline}${!linesFolded && html`<div class=${"hsplit" + (dragging === "player" ? " on" : "")} title="拖动调整画面高度，双击恢复默认"
        onPointerDown=${dragPlayer} onDblClick=${() => setLayout((l) => ({ ...l, player: null }))}></div>`}${lines}`}
    </div>

    <div class="right">
      ${arrange === "stack" ? html`${several}${detail}` : lines}
      ${arrange === "picture" && html`<div class=${"hsplit" + (dragging === "detail" ? " on" : "")} title="拖动调整详情高度，双击恢复默认"
        onPointerDown=${(e) => { e.preventDefault(); setDragging("detail"); }} onDblClick=${() => setLayout((l) => ({ ...l, detail: null }))}></div>${detail}`}
    </div>

    ${arrange !== "stack" && timeline}
    ${exporting && html`<${ExportDialog} p=${p} exports=${exports} onClose=${() => setExporting(false)} onExport=${(kind) => { setExporting(false); run("render", { kind }); }}/>`}
  </div>`;
}

// 导出视频: the formats, where the files go (the project's 导出 folder), and what this episode already exported
function ExportDialog({ p, exports, onClose, onExport }) {
  const [cfg, setCfg] = useState(null);
  const [kinds, setKinds] = useState(null);
  useEffect(() => { api.get("/api/settings").then((d) => { setCfg(d); setKinds(d.settings.export_kinds?.length ? d.settings.export_kinds : ["mkv"]); }).catch((e) => { toast(e.message, true); onClose(); }); }, []);
  if (!cfg) return null;
  const dir = exports?.dir || "";
  const toggle = (k) => setKinds(kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k]);
  const go = async () => {
    await api.put("/api/settings", { export_kinds: kinds }).catch(() => {});
    onExport(kinds.length === 2 ? "all" : kinds[0]);
  };
  const prev = exports?.files || [];
  return html`<${Modal} title="导出视频" width="620px" onClose=${onClose} foot=${html`<button class="btn" onClick=${onClose}>取消</button><${Btn} class="btn primary" why=${kinds.length ? "" : "请至少选择一种格式。"} onClick=${go}>导出<//>`}>
        <div class="section-title">格式</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${kinds.includes("mkv")} onChange=${() => toggle("mkv")}/>MKV</label>
        <div class="field-help">${langText(p.tgt_lang)}配音与原声两条音轨，附${langText(p.tgt_lang)}、${langText(p.src_lang)}和双语字幕，可在播放器中切换。画面直接复制，不损失画质，速度较快。</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${kinds.includes("mp4")} onChange=${() => toggle("mp4")}/>MP4</label>
        <div class="field-help">${langText(p.tgt_lang)}配音，双语字幕嵌入画面，适合手机和不支持切换字幕的播放器。需要重新编码画面，用时较长。</div>
        <div class="section-title">保存位置</div>
        <div class="row"><span class="path grow">${dir}</span>${native() && dir && html`<button class="btn sm" onClick=${() => native().reveal(dir)}>打开</button>`}</div>
        <div class="field-help">导出的视频保存在项目文件夹的「导出」中，数据文件夹可在「设置 › 存储空间」中更改。再次导出同一集时替换上次导出的同格式文件。</div>
        ${prev.length > 0 && html`<div class="section-title">本集已导出</div>
          ${prev.map((f) => html`<div class="row"><span class="path grow">${f.path}</span>
            <span class=${"pill " + (f.current ? "ok" : "warn")}>${f.current ? "最新" : "导出后有修改"}</span></div>`)}`}<//>`;
}

export function EmoTag({ d }) {
  if (!d || !d.emotion) return null;
  const [label, color] = EMOTION[d.emotion] || [d.emotion, "#9aa1b1"];
  const dl = d.delivery && d.delivery !== "normal" ? "，" + (DELIVERY[d.delivery] || d.delivery) : "";
  return html`<span class="emo" title=${[d.note, d.to && "对象：" + d.to, d.by === "user" ? "已手动修改" : "剧本分析标注"].filter(Boolean).join("；")}>
    <i style=${{ background: color }}></i>${["", "略", "", "强烈"][d.intensity || 0] || ""}${label}${dl}</span>`;
}


export function LineRow({ s, n, c, sel, playing, follow, picked, onClick }) {
  const ref = useRef();
  useEffect(() => { if (sel && ref.current) ref.current.scrollIntoView({ block: "nearest" }); }, [sel]);
  useEffect(() => { if (playing && follow && ref.current) ref.current.scrollIntoView({ block: "nearest" }); }, [playing, follow]); // the list keeps up with the picture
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
    <div class="t">${fmt(s.start)}<br/><span class="who" style=${{ "--who": c ? c.color : "var(--faint)" }}>${c ? c.name : "?"}</span></div>
    <div class="text">
      <div class="src srctext">${s.src || html`<span class="faint">无识别结果</span>`}</div>
      <div class=${"tgt" + (s.tgt ? "" : " empty")}>${s.flags.includes("song") ? html`<span class="faint">歌词 · 保留原唱</span>` : kept ? html`<span class="faint">保留原声</span>` : s.tgt || "未翻译"}</div>
      <div class="meta">
        ${issues[0] && html`<span class="pill ${issues[0][1]}">${issues[0][0]}</span>`}
        ${issues.length > 1 && html`<span class="pill" title=${issues.map((i) => i[0]).join("\n")}>+${issues.length - 1}</span>`}
        ${!s.flags.includes("song") && html`<${EmoTag} d=${s.direction}/>`}
        ${extra.length > 0 && !s.flags.includes("song") && html`<span class="pill" title=${extra.join("\n")}>${s.takes.length > 1 && `${s.takes.length} 版`}${s.note && html`<${Icon} name="note" size="tag"/>`}</span>`}
      </div>
    </div>
  </div>`;
}

// ---------------------------------------------------------------------- Inspector (one line)
