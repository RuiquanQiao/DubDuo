// Right-hand inspector for the selected line(s).
import { Icon } from "./icons.js";
import { useEffect, useRef, useState } from "preact/hooks";
import { api, fmt, syllables, sylUnit, langText, STATUS_LABEL, EMOTION, DELIVERY, emoCompare, verOld, verName } from "./api.js";
import { toast, html, Wait, JobLine, ask, askText, NumberField, Select, IconButton, MoreButton, Segments, SoundButton, Btn, BUSY, useSound, stopSound } from "./ui.js";

export function Inspector({ p, seg, chars, base, rate, patchSeg, playLine, load, busy, setP, arousal = {}, versions, onClose, now = 0 }) {
  const [src, setSrc] = useState(seg.src);
  const [tgt, setTgt] = useState(seg.tgt);
  // The line can change underneath while it is open (translation arriving, script reading, undo).
  // Untouched fields follow it; only what the user actually typed counts as an edit to save.
  const seen = useRef({ src: seg.src, tgt: seg.tgt });
  useEffect(() => {
    if (src === seen.current.src) setSrc(seg.src);
    if (tgt === seen.current.tgt) setTgt(seg.tgt);
    seen.current = { src: seg.src, tgt: seg.tgt };
  }, [seg.src, seg.tgt]);
  const [instr, setInstr] = useState("");
  const [opts, setOpts] = useState(seg.candidates || []);
  const [thinking, setThinking] = useState("");   // "" | "retranslate" | "refit": which request is running
  const [voicing, setVoicing] = useState(false);
  const [vjob, setVjob] = useState(null);         // the voicing job, polled: its progress is shown in the panel
  const dirty = src !== seg.src || tgt !== seg.tgt;
  const budget = Math.max(1, Math.round((seg.end - seg.start) * rate));
  const syl = syllables(tgt, p.tgt_lang), unit = sylUnit(p.tgt_lang);
  const take = seg.takes.find((t) => t.id === seg.take_id);
  const c = chars[seg.speaker];

  const here = useRef(true); // this line is still the one open
  useEffect(() => () => { here.current = false; }, []);
  const heard = useSound().key, lineUrl = (orig) => `${base}/segments/${seg.id}/preview?orig=${orig ? 1 : 0}`;
  const Listen = (orig, label, tip, off) => { const on = heard === lineUrl(orig);
    return html`<button class=${"btn sm" + (on ? " hearing" : "")} disabled=${off} onClick=${() => (on ? stopSound() : playLine(seg, orig))} title=${on ? "停止" : tip}><${Icon} name=${on ? "stop" : "play"} size="tag"/>${label}</button>`; };
  const noVoice = busy ? BUSY : !tgt ? "此句尚无译文，请先翻译或填写台词。" : seg.mode === "original" ? "此句设置为保留原声。" : "";
  const saveText = async () => {
    const changed = {};
    if (src !== seg.src && src !== seen.current.src) changed.src = src;
    if (tgt !== seg.tgt && tgt !== seen.current.tgt) changed.tgt = tgt;
    if (Object.keys(changed).length) await patchSeg(seg.id, changed);
    return changed;
  };
  const askAI = async (instruction) => {
    setThinking("retranslate");
    try {
      await saveText();
      const r = await api.post(`${base}/segments/${seg.id}/retranslate`, { instruction: instruction ?? instr, n: 3 });
      setOpts(r.options);
    } catch (e) { toast(e.message, true); }
    setThinking("");
  };
  const refit = async () => {
    setThinking("refit");
    try { const r = await api.post(`${base}/segments/${seg.id}/refit`); setOpts(r.options); toast(`已按约 ${r.target} ${sylUnit(p.tgt_lang)}${r.longer ? "扩写" : "缩写"}`); } catch (e) { toast(e.message, true); }
    setThinking("");
  };
  const revoice = async (mode, n = 1) => {
    setVoicing(true);
    try {
      await saveText();
      const j = await api.post(`${base}/segments/${seg.id}/voice`, { mode, n });
      setVjob({ ...j, _at: Date.now() });
      for (;;) {
        await new Promise((r) => setTimeout(r, 1000));
        const s = await api.get(`/api/jobs/${j.id}`);
        setVjob({ ...s, _at: Date.now() });
        if (s.status === "done") break;
        if (s.status === "error" || s.status === "stopped") { if (s.status === "error") toast(s.error, true); await load(); setVoicing(false); setVjob(null); return; }
      }
      const r = await load();
      const fresh = r.project.segments.find((x) => x.id === seg.id);
      if (fresh && here.current) playLine(fresh, false); // another line has been opened since: no voice out of nowhere
    } catch (e) { toast(e.message, true); }
    setVoicing(false);
    setVjob(null);
  };
  const useOpt = async (o) => { const t = o.tgt || o.en; setTgt(t); await patchSeg(seg.id, { tgt: t, note: o.note || seg.note }); };
  const fitInfo = seg.fit && seg.fit.status ? STATUS_LABEL[seg.fit.status] : null;

  const split = async () => {
    const at = await askText("拆分位置（秒）", (now > seg.start + 0.1 && now < seg.end - 0.1 ? now : (seg.start + seg.end) / 2).toFixed(2), { ok: "拆分", hint: `本句从 ${seg.start.toFixed(2)} 秒到 ${seg.end.toFixed(2)} 秒。原文和译文按时间比例在停顿处分开，配音需重新生成。` });
    if (at && isNaN(Number(at))) return toast("请输入以秒为单位的数字。", true);
    if (at) setP((await api.post(`${base}/segments/${seg.id}/split`, { at: Number(at) })).project);
  };
  const remove = async () => { if (await ask("删除此句台词？原声将保留。", { ok: "删除", danger: true })) setP((await api.del(`${base}/segments/${seg.id}`)).project); };
  const tell = (f) => () => f().catch((e) => toast(e.message, true));
  const menu = () => [
    { label: "与下一句合并", fn: tell(async () => setP((await api.post(`${base}/segments/${seg.id}/merge-next`)).project)) },
    { label: "拆分…", fn: tell(split) },
    ...(seg.flags.includes("song") ? [] : [{ label: "标记为歌词", title: "歌词保留原唱，不翻译也不配音", fn: () => patchSeg(seg.id, { song: true }) }]),
    "-", { label: "删除…", danger: true, fn: tell(remove) }];

  // the text keeps "2025" for the subtitles; the voice reads it written out
  const spokenAs = take && take.said && take.said !== take.text && take.text.trim() === tgt.trim()
    ? html`<div class="hint" title="字幕使用上方的写法，配音按此处的读法朗读">朗读文本：${take.said}</div>`
    : !take && /[0-9０-９%％$€£¥]/.test(tgt) ? html`<div class="hint">配音时，数字和符号将自动按${langText(p.tgt_lang)}读法写出。</div>` : "";

  return html`
    <div class="box">
      <h4 class="line-head">
        <span>第 ${p.segments.indexOf(seg) + 1} 句</span>
        <span class="mono faint span" title=${`${fmt(seg.start)} – ${fmt(seg.end)}，${(seg.end - seg.start).toFixed(2)} 秒`}>${fmt(seg.start)} – ${fmt(seg.end)}，${(seg.end - seg.start).toFixed(2)} 秒</span>
        <div class="grow"></div>
        ${Listen(true, "原声", "试听原声（O）")}
        ${Listen(false, "配音", "试听配音（Enter）", !take)}
        <${IconButton} icon="lock" class="sm" size="text" on=${!!seg.locked} label=${(seg.locked ? "已锁定，单击解除" : "锁定此句") + "。锁定的台词不会被批量重新翻译或配音覆盖。"} onClick=${() => patchSeg(seg.id, { locked: !seg.locked })}/>
        <${MoreButton} class="sm" size="text" items=${menu}/>
        ${onClose && html`<${IconButton} icon="close" class="sm" size="text" label="返回本集概览" onClick=${onClose}/>`}
      </h4>
      <div class="row" style="align-items:flex-start">
        <label class="field" style="width:180px" title="选中台词后按数字键 1–9 可快速设置">角色
          <${Select} value=${seg.speaker} onChange=${async (e) => {
            if (e.target.value !== "__new__") return patchSeg(seg.id, { speaker: e.target.value });
            const name = await askText("新角色名称", "", { ok: "添加角色" });
            if (!name) { e.target.value = seg.speaker; return; }
            const r = await api.post(`${base}/characters`, { name });
            setP(r.project);
            await patchSeg(seg.id, { speaker: r.project.characters.at(-1).id });
          }}>
            <option value="">未指定</option>
            ${p.characters.map((c, k) => html`<option value=${c.id}>${k + 1}. ${c.name}</option>`)}
            <option value="__new__">新建角色…</option>
          <//>
          ${seg.flags.includes("speaker_guess") && html`<button class="btn sm" style="align-self:flex-start;max-width:100%" onClick=${() => patchSeg(seg.id, { confirm_speaker: true })}>确认为「${c ? c.name : "此角色"}」</button>`}
        </label>
        <label class="field grow" title="识别有误时可直接修改">${langText(p.src_lang)}原文
          <textarea class="srctext autogrow" rows="1" value=${src} onInput=${(e) => setSrc(e.target.value)} onBlur=${saveText}></textarea></label>
      </div>
      ${seg.ref && html`<div class="hint">参考译文：${seg.ref}</div>`}
      ${seg.heard && (seg.flags.includes("asr_screen") || !seg.flags.includes("lyrics_cut")
        ? html`<div class="row hint" title="语音识别结果与上下文不符，已更正">语音识别原文：${seg.heard}（${seg.flags.includes("asr_screen") ? "已按画面字幕更正" : "已按上下文更正"}）
            <${IconButton} icon="undo" class="sm" size="text" label="还原为语音识别原文" onClick=${() => { setSrc(seg.heard); patchSeg(seg.id, { src: seg.heard }).catch((e) => toast(e.message, true)); }}/></div>`
        : html`<div class="hint" title="歌曲渐入时，语音识别把台词和歌词识别在了同一句；翻译和配音只使用上方的台词部分">识别原文（含歌词）：${seg.heard}</div>`)}
      ${seg.guess && html`<div class="notice"><span>此句识别结果与上下文不符，可能是「${seg.guess}」（由上下文推断，未经画面字幕核实）。翻译已参考此推断。</span>
        <button class="btn sm" onClick=${() => { setSrc(seg.guess); patchSeg(seg.id, { src: seg.guess }).catch((e) => toast(e.message, true)); }}>采用</button></div>`}
      ${seg.flags.includes("over_song") && html`<div class="hint">此句与歌曲重叠：配音时只去除说话声，歌声保留。</div>`}
      <label class="field">${langText(p.tgt_lang)}台词
        <textarea rows="2" value=${tgt} onInput=${(e) => setTgt(e.target.value)} onBlur=${saveText}></textarea></label>
      ${spokenAs}
      <div class="row hint">
        <span class=${Math.abs(syl - budget) > budget * 0.25 ? "" : ""} style=${{ color: syl > budget * 1.25 ? "var(--bad)" : syl < budget * 0.6 ? "var(--accent2)" : "var(--ok)" }}>${syl} ${unit}</span>
        <span>/ 原句时长约 ${budget} ${unit}</span>
        ${seg.note && html`<span>译注：${seg.note}</span>`}
        ${dirty && html`<span style="color:var(--warn)">未保存，离开输入框时自动保存</span>`}
      </div>
    </div>

    <${Direction} p=${p} seg=${seg} patchSeg=${patchSeg} arousal=${arousal[seg.id]}/>
    <${EmotionCurve} base=${base} seg=${seg}/>

    <div class="box">
      <h4>重新翻译</h4>
      ${thinking && html`<${Wait} kind=${thinking} label=${thinking === "refit" ? "正在按时长改写" : "正在生成译文"}/>`}
      <div class="row">
        <input type="text" class="grow" placeholder="修改要求，例：语气更冷淡；此处为双关语；「領域展開」译为 Domain Expansion"
          value=${instr} onInput=${(e) => setInstr(e.target.value)} onKeyDown=${(e) => e.key === "Enter" && askAI()}/>
        <button class="btn primary" disabled=${!!thinking} onClick=${() => askAI()}>生成译文</button>
      </div>
      <div class="chips">${QUICK.map((q) => html`<button class="btn sm" disabled=${!!thinking} onClick=${() => { setInstr(q); askAI(q); }}>${q}</button>`)}
        ${take && html`<button class="btn sm" disabled=${!!thinking} onClick=${refit} title="根据实际配音时长改写译文，使其恰好容纳在原句时长内">按时长改写</button>`}</div>
      ${opts.length > 0 && html`<div class="col">
        ${opts.map((o) => html`<div class="opt" role="button" tabindex="0" onClick=${() => useOpt(o)} onKeyDown=${(e) => { if (e.key === "Enter") { e.stopPropagation(); useOpt(o); } }}>
          <div class="grow"><div>${o.tgt || o.en}</div>${o.note && html`<div class="note">${o.note}</div>`}</div>
          <span class="pill ${Math.abs(o.syllables - budget) <= budget * 0.2 ? "ok" : "warn"}">${o.syllables} ${unit}</span>
        </div>`)}
        <div class="hint">单击选项即可替换译文，不会自动重新配音。</div>
      </div>`}
    </div>

    <div class="box">
      <h4>配音</h4>
      ${vjob && vjob.status !== "done" && html`<${JobLine} job=${vjob}/>`}
      ${seg.flags.includes("song") ? html`<div class="row"><div class="hint grow">此句识别为歌词，保留原唱，不翻译也不配音。</div>
          <button class="btn sm" onClick=${() => patchSeg(seg.id, { song: false })} title="改为普通台词，按声音自动指定说话人">不是歌词，改为台词</button></div>`
      : c && !c.dub ? html`<div class="hint">「${c.name}」设置为保留原声。</div>` : html`
      <div class="row">
        <${Segments} label="配音方式" value=${seg.mode || p.default_mode} onChange=${(m) => patchSeg(seg.id, { mode: m })}
          options=${[{ id: "performance", label: "音色与情绪" }, { id: "timbre", label: "仅音色" }, { id: "original", label: "保留原声" }]}/>
        <div class="grow"></div>
        <${Btn} class="btn primary" disabled=${voicing} why=${voicing ? "" : noVoice} onClick=${() => revoice(seg.mode || undefined)}>${take ? "重新配音" : "生成配音"}<//>
        <${Btn} disabled=${voicing} why=${voicing ? "" : noVoice} onClick=${() => revoice(seg.mode || undefined, 3)} title="生成 3 个版本，自动选出音色最像角色的一个，其余保留可试听比较">生成 3 个<//>
      </div>
      <div class="hint">「音色与情绪」以本句原声作为表演参考，喊叫、哽咽和耳语会随之保留。若生成的声音与角色不符，请改用「仅音色」。</div>
      <label class="field">情绪参考
        <${Select} value=${seg.perf_ref} onChange=${(e) => patchSeg(seg.id, { perf_ref: e.target.value })}>
          <option value="">本句原声（默认）</option>
          ${p.segments.filter((s) => s.speaker === seg.speaker && s.id !== seg.id).map((s) => html`<option value=${s.id}>${fmt(s.start)} ${s.src.slice(0, 24)}</option>`)}
        <//></label>`}
      ${seg.flags.includes("misread") && take && html`<div class="hint" style="color:var(--bad)">回听校验识别为「${take.heard.trim()}」，与台词不一致。可生成多个版本择优，或简化台词。</div>`}
      ${seg.flags.includes("voice_off") && take && html`<div class="hint" style="color:var(--warn)">此版本与角色音色的相似度为 ${Math.round(take.similarity * 100)}%，听起来不像该角色（常见于模仿原句的嘶喊）。可重新生成，或将配音方式改为「仅音色」。</div>`}
      ${seg.flags.includes("emo_flat") && take && html`<div class="hint" style="color:var(--warn)">原句情绪强烈，此版本明显平淡。可重新生成，或在「情绪参考」中改用一句同样强烈的台词。</div>`}
      ${seg.takes.length > 0 && html`<div class="takes">
        ${[...seg.takes].reverse().map((t, i) => html`<div class=${"take" + (t.id === seg.take_id ? " sel" : "")}>
          <input type="radio" checked=${t.id === seg.take_id} onChange=${() => patchSeg(seg.id, { take_id: t.id })}/>
          <${SoundButton} url=${`${base}/media/${t.file}`} class="sm" size="meta" label="试听此版本"/>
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
        <label class="field">起点偏移（秒）<${NumberField} step="0.05" value=${seg.offset} style="width:110px" onChange=${(e) => patchSeg(seg.id, { offset: Number(e.target.value) })}/></label>
        <label class="field">语速<${NumberField} step="0.02" min="0.8" max="1.5" value=${seg.speed} style="width:110px" onChange=${(e) => patchSeg(seg.id, { speed: Number(e.target.value) })}/></label>
        <label class="field" title="说话人口型可见时严格对齐时长；画外音允许配音延长 1.5 秒">口型可见性
          <${Select} value=${seg.offscreen === null || seg.offscreen === undefined ? "" : seg.offscreen ? "off" : "on"}
            onChange=${(e) => patchSeg(seg.id, { offscreen: e.target.value === "" ? null : e.target.value === "off" })}>
            <option value="">自动（${seg.auto_offscreen ? "画外音" : "画面内"}）</option>
            <option value="on">口型可见</option>
            <option value="off">画外音或背对镜头</option>
          <//></label>
      </div>
    </div>`}`;
}

export const QUICK = [
  "更口语化",
  "更符合角色性格",
  "更简短",
  "情绪更强烈",
  "更冷淡克制",
  "更贴近原文",
  "保留双关语",
];

export function Direction({ p, seg, patchSeg, arousal }) {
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
        <${Select} value=${d.emotion || ""} onChange=${(e) => set({ emotion: e.target.value })}>
          ${!d.emotion && html`<option value="">—</option>`}
          ${Object.entries(EMOTION).map(([k, [l]]) => html`<option value=${k}>${l}</option>`)}<//></label>
      <label class="field">强度
        <${Select} value=${d.intensity ?? 1} onChange=${(e) => set({ intensity: Number(e.target.value) })}>
          ${["0 平淡", "1 轻微", "2 明显", "3 强烈"].map((l, i) => html`<option value=${i}>${l}</option>`)}<//></label>
      <label class="field">表达方式
        <${Select} value=${d.delivery || "normal"} onChange=${(e) => set({ delivery: e.target.value })}>
          ${Object.entries(DELIVERY).map(([k, l]) => html`<option value=${k}>${l}</option>`)}<//></label>
    </div>
    <div class="row">
      <label class="field" style="flex:1 1 18.5em;min-width:min(19em, 100%)">对象<input type="text" value=${to} onInput=${(e) => setTo(e.target.value)} onBlur=${() => to !== (d.to || "") && set({ to })}/></label>
      <label class="field" style="flex:2 1 300px">表演说明<textarea class="autogrow" rows="1" value=${note} placeholder="例：强忍怒气，压低声音"
        onInput=${(e) => setNote(e.target.value)} onBlur=${() => note !== (d.note || "") && set({ note })}></textarea></label>
    </div>
    ${d.speaker_hint && html`<div class="hint" style="color:var(--warn)">根据台词内容，此句可能由「${d.speaker_hint}」说出。说话人未作更改。</div>`}
    <div class="hint">翻译按此处的情绪与表达方式选择措辞和标点，修改后需重新翻译。配音的情绪主要取自本句原声，可在「情绪参考」中改用其他台词。</div>
  </div>`;
}

// The emotion of the original line as a curve over the line (how worked up, against this character's usual
// voice) with the Japanese under it: where the original rises, peaks, breaks off. It helps understanding the
// performance; the English take is not drawn against it, since it is not meant to copy the Japanese contour.
export function EmotionCurve({ base, seg }) {
  const [c, setC] = useState(null);
  useEffect(() => {
    setC(null);
    let gone = false;
    api.get(`${base}/segments/${seg.id}/curve`).then((r) => !gone && setC(r)).catch(() => {});
    return () => { gone = true; };
  }, [seg.id, (seg.emotion || {}).level]);
  if (!c || !c.orig) return null;
  const W = 600, H = 96, LO = -3, HI = 4;
  const y = (v) => H - 14 - ((Math.max(LO, Math.min(HI, v)) - LO) / (HI - LO)) * (H - 22);
  const path = (a) => {
    const n = a.length;
    let d = "", pen = false;
    a.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${((i / Math.max(n - 1, 1)) * W).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  // the Japanese along the time axis (spread evenly, as the measurement places them); long lines show every
  // few characters so the row fits the narrowest panel
  const all = [...(seg.src || "")].filter((ch) => !"…・、。，,.!?！？～〜「」『』()（）　 ".includes(ch));
  const MAXC = 16;
  const chars = all.length <= MAXC ? all : Array.from({ length: MAXC }, (_, i) => all[Math.round((i * (all.length - 1)) / (MAXC - 1))]);
  const e = c.emotion || {};
  const fmt = (v) => (v > 0 ? "+" : "") + v.toFixed(1);
  return html`<div class="box">
    <h4>原声情绪曲线 <span class="faint">0 为该角色的平常状态</span></h4>
    <svg class="emo-curve" viewBox=${`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="原声情绪曲线">
      <line x1="0" x2=${W} y1=${y(0)} y2=${y(0)} class="emo-zero"/>
      <path d=${path(c.orig.A)} class="emo-orig"/>
      ${(e.peaks || []).filter((pk) => pk[2] >= 0.8).map((pk) => html`<line x1=${((pk[0] + 1) / 2) * W} x2=${((pk[0] + 1) / 2) * W} y1=${y(pk[1]) - 7} y2=${y(pk[1]) + 7} class="emo-peak"/>`)}
    </svg>
    <div class="emo-chars">${chars.map((ch) => html`<span>${ch}</span>`)}</div>
    <div class="hint">${c.describe || "与该角色平常的状态接近"}${e.level != null ? `（激动程度 ${fmt(e.level)}` + (e.turn != null ? `，相对前后文 ${fmt(e.turn)}）` : "）") : ""}</div>
  </div>`;
}
