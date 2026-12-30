// Episode overview (no line selected): status, characters, project, export, glossary.
import { Icon } from "./icons.js";
import { useEffect, useState } from "preact/hooks";
import { api, fmt, verName, FLAG_LABEL, INFO_FLAGS, langLabel, langText, SRC_LANGS, DUB_LANGS } from "./api.js";
import { toast, native, html, takeStale, takeUnspoken, Wait, KIND_LABEL, openExport, revealExport, ask, askText, ColorField, Select, IconButton, MoreButton, Switch, Modal, Segments, SoundButton, Btn, BUSY } from "./ui.js";
import { fmtWhen, fmtSize } from "./home.js";

const RUN_LABEL = { all: "整集处理", prepare: "分离人声", transcribe: "语音识别", diarize: "区分角色", script: "剧本分析", translate: "翻译", voice: "配音", "voice-line": "单句配音",
  qc: "回听校验", mix: "合成音轨", render: "导出视频", review: "复查台词" };

export function Overview({ p, base, load, setFilter, busy, merge, same = [], report, setP, onJump, series, versions, run }) {
  const [lib, setLib] = useState([]);
  const [savingChar, setSavingChar] = useState("");
  // the voices of this episode's project only: each project has its own voice library
  const saved = p.characters.map((c) => c.library_id).join();
  useEffect(() => { p.series_id ? api.get(`/api/series/${p.series_id}/voices`).then(setLib) : setLib([]); }, [p.series_id, saved]);
  const segsOf = (cid) => p.segments.filter((s) => s.speaker === cid);
  const patchChar = async (cid, data) => { try { await api.patch(`${base}/characters/${cid}`, data); load(); } catch (e) { toast(e.message, true); } };
  const live = (s) => s.mode !== "original" && !s.locked && (segChar(s)?.dub ?? true);
  const segChar = (s) => p.characters.find((c) => c.id === s.speaker);
  const run_ = async (stage, data) => { try { await api.post(`${base}/run/${stage}`, data || {}); load(); } catch (e) { toast(e.message, true); } };
  // takes that are out of date or read wrong: one list, one button, each line counted once under its first reason;
  // a misread line drawn three times already will not come out better by another draw
  const old = [["说话人或台词已更改", takeStale], ["数字可能按原声的语言读出", takeUnspoken], ["读音与台词不符", (s) => s.flags.includes("misread") && s.takes.length < 3]];
  const why = {}, again = [];
  for (const s of p.segments.filter(live)) { const r = old.find(([, is]) => is(s)); if (r) { why[r[0]] = (why[r[0]] || 0) + 1; again.push(s.id); } }
  // what needs a look, by reason: click to list those lines
  const looks = Object.entries(FLAG_LABEL).filter(([k]) => !INFO_FLAGS.has(k)).map(([k, [label]]) => [k, label, p.segments.filter((s) => s.flags.includes(k)).length])
    .filter(([, , n]) => n > 0).sort((a, b) => b[2] - a[2]);
  const voiced = p.segments.filter((s) => s.take_id).length;
  const sameIds = new Set(same.flat());
  const nameOf = (id) => p.characters.find((c) => c.id === id)?.name || "";
  const merge_ = async (ids, into, revoice) => {
    try {
      const r = await api.post(`${base}/characters/${ids[0]}/merge`, { into, also: ids.slice(1) });
      const stale = r.project.segments.filter((s) => takeStale(s) && s.mode !== "original" && !s.locked).map((s) => s.id);
      if (revoice && stale.length) await api.post(`${base}/run/voice`, { only: stale });
      toast(`已合并为「${nameOf(into)}」。` + (!stale.length ? "" : revoice ? `正在重新配音 ${stale.length} 句。` : `${stale.length} 句配音仍为合并前的声音，可在「概览」中重新配音。`));
      load();
    } catch (e) { toast(e.message, true); }
  };
  const saveVoice = async (c) => {
    setSavingChar(c.id);
    try { await api.post(`${base}/characters/${c.id}/save-to-library`); toast(`「${c.name}」已存入声音库`); load(); } catch (e) { toast(e.message, true); }
    setSavingChar("");
  };
  const addChar = async () => {
    const name = await askText("新角色名称", "", { ok: "添加角色" });
    if (name) { await api.post(`${base}/characters`, { name }); load(); }
  };
  const charMenu = (c) => {
    const others = p.characters.filter((x) => x.id !== c.id), near = merge.filter((m) => m.a === c.id || m.b === c.id).map((m) => (m.a === c.id ? m.b : m.a));
    others.sort((a, b) => near.includes(b.id) - near.includes(a.id));
    return [
      ...(c.name_source === "ai" ? [{ label: "确认此名称", title: "剧本分析依据：" + c.name_evidence, fn: () => patchChar(c.id, { confirm_name: true }) }, "-"] : []),
      { label: "合并至", disabled: !others.length, sub: others.map((x) => ({ label: x.name + (near.includes(x.id) ? "（声音相近）" : ""), title: "台词归入该角色，其声音从合并后的全部台词中重新选取。", fn: () => merge_([c.id], x.id) })) },
      ...(c.name_source !== "song" ? [{ label: "存入声音库", disabled: !!savingChar, title: "存入项目声音库，项目中的其他集可按声音自动识别该角色", fn: () => saveVoice(c) }] : []),
      ...(!segsOf(c.id).length ? ["-", { label: "删除角色", danger: true, title: "此角色没有台词。删除后可撤销。", fn: async () => { await api.del(`${base}/characters/${c.id}`); toast("角色已删除"); load(); } }] : []),
    ];
  };
  return html`
    <div class="box">
      <h4>概览 <span class="faint">${p.segments.length} 句，已配音 ${voiced} 句</span></h4>
      ${report.lines > 0 && html`<div class="qc">
        <div title="配音在原句时长内且未明显加速的比例"><b>${Math.round(report.fit_ok * 100)}%</b>时长吻合</div>
        <div title="加速超过 1.2 倍的台词比例，越低越自然"><b class=${report.fast > 0.15 ? "warn" : ""}>${Math.round(report.fast * 100)}%</b>明显加速</div>
        <div title="配音与原声说话时段的重合度。人工配音平均约 66%"><b>${Math.round(report.overlap * 100)}%</b>与原声重合</div>
        <div title="以语音识别逐句回听，与台词不一致的句数（漏词、误读、截断）"><b class=${report.misread ? "bad" : ""}>${report.checked ? report.misread : "–"}</b>${report.checked ? "句疑似误读" : "尚未回听校验"}</div>
      </div>`}
      ${!busy && again.length > 0 && html`<div class="notice"><span>${again.length} 句需要重新配音：${Object.entries(why).map(([k, n]) => `${k} ${n} 句`).join("，")}。原配音版本保留。</span>
        <${Btn} class=${"btn" + (same.length ? "" : " primary")} why=${busy ? BUSY : ""} onClick=${() => run_("voice", { only: again })}>重新配音<//></div>`}
      ${!busy && report.lines > 0 && report.checked < report.lines && html`<div class="notice"><span>${report.lines - report.checked} 句配音尚未回听校验。</span>
        <${Btn} class="btn" why=${busy ? BUSY : ""} title="以语音识别逐句核对配音，读音不符的自动重新配音" onClick=${() => run_("qc")}>回听校验<//></div>`}
      <${ReviewNote} p=${p} busy=${busy} run=${run}/>
      ${looks.length > 0 && html`<div class="chips" role="group" aria-label="按问题筛选台词">${looks.map(([k, label, n]) => html`<button class="btn sm" title="在列表中只显示这些台词" onClick=${() => setFilter("flag:" + k)}>${label}<span class="faint">${n}</span></button>`)}</div>`}
    </div>
    <div class="box">
      <h4>角色 <span class="faint">${p.characters.length} 个</span><div class="grow"></div>
        <${Btn} class="btn sm" why=${busy ? BUSY : ""} title="通读整集台词，识别仍为「角色 A」等占位名的角色，并标注每句的情绪和表达方式" onClick=${() => run("script")}>剧本分析<//></h4>
      ${same.map((g) => html`<div class="notice same"><span><b>以下 ${g.length} 个角色为同一人的声音</b>：${g.map(nameOf).join("、")}。合并后，声音从该角色的全部台词中重新选取。</span>
        <span class="acts"><${Btn} class="btn" why=${busy ? BUSY : ""} onClick=${() => merge_(g.slice(1), g[0])}>仅合并<//>
        <${Btn} class="btn primary" why=${busy ? BUSY : ""} title="合并后，仅重新配音原先归在其他角色名下的台词" onClick=${() => merge_(g.slice(1), g[0], true)}>合并并重新配音<//></span></div>`)}
      <div class="chars" data-rows>
        ${p.characters.map((c, i) => html`<div class="char" title=${`${c.name}，${segsOf(c.id).length} 句`}>
          <${ColorField} value=${c.color} title="更改角色颜色" onChange=${(e) => patchChar(c.id, { color: e.target.value })}/>
          <span class="kbd" title="选中台词后按此数字键，将其设为该角色">${i + 1}</span>
          <${SoundButton} url=${`${base}/characters/${c.id}/sample`} class="sm" size="meta" label="试听该角色最清晰的几句原声"/>
          <input type="text" value=${c.name} title=${c.name} aria-label="角色名称" onChange=${(e) => { const name = e.target.value.trim(); if (name) patchChar(c.id, { name }); else { e.target.value = c.name; toast("角色名称不能为空。", true); } }}/>
          <span class="faint mono count">${segsOf(c.id).length} 句</span>
          <span class="from">${c.library_id ? html`<span class="pill ok" title=${c.name_source === "library" ? "声音与声音库中的角色一致，已自动命名" : "已存入声音库"}>声音库</span>`
            : c.name_source === "song" ? html`<span class="pill blue" title="片头曲、片尾曲和插曲的歌词保留原唱，不翻译也不配音。选中单句后可改为台词。">歌词</span>`
            : c.name_source === "ai" ? html`<span class="pill blue" title=${"剧本分析依据：" + c.name_evidence}>剧本识别</span>` : ""}</span>
          <label class="dub" title="关闭后，该角色保留原声"><${Switch} checked=${c.dub} label=${`为「${c.name}」配音`} onChange=${(v) => patchChar(c.id, { dub: v })}/>配音</label>
          <${MoreButton} items=${() => charMenu(c)} size="text"/>
          ${c.ai_name && !sameIds.has(c.id) && c.ai_name.split("（")[0] !== c.name && html`<div class="suggest hint"><span>建议名称：${c.ai_name}${c.name_evidence ? "。依据：" + c.name_evidence : ""}</span>
            <${IconButton} icon="check" class="sm" size="text" label="采用此名称" onClick=${() => patchChar(c.id, { accept_ai_name: true })}/></div>`}
          ${savingChar === c.id && html`<div class="suggest"><${Wait} kind="save_char" label="正在存入声音库"/></div>`}
        </div>`)}
      </div>
      <div class="row"><button class="btn sm" onClick=${addChar}><${Icon} name="plus" size="tag"/>添加角色</button>
        <span class="hint grow">修改一句的说话人时，声音相近的台词同步修改。</span></div>
    </div>
    <${ExportBox} p=${p} base=${base}/>
    <${ArcBox} p=${p} onJump=${onJump}/>
    <div class="box">
      <h4>批量操作</h4>
      <div class="row" style="flex-wrap:wrap">
        <label class="field" title="视频中所说的语言。更改后需重新识别台词。">原声语言
          <${Select} why=${busy ? BUSY : ""} value=${p.src_lang} onChange=${async (e) => {
            const v = e.target.value;
            if (!(await ask(`将原声语言改为「${langLabel(v)}」并重新识别台词？未锁定的台词、译文和配音将被替换，识别完成后自动继续处理。`, { ok: "重新识别" }))) return;
            await api.patch(base, { src_lang: v });
            await api.post(`${base}/run/transcribe`); await api.post(`${base}/run/all`); load();
          }}>${SRC_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
        <label class="field" title="配音所用的语言。更改后需重新翻译并重新配音。">配音语言
          <${Select} why=${busy ? BUSY : ""} value=${p.tgt_lang} onChange=${async (e) => {
            const v = e.target.value;
            if (!(await ask(`将配音语言改为「${langLabel(v)}」并重新翻译、重新配音？已锁定的台词不受影响。`, { ok: "重新配音" }))) return;
            await api.patch(base, { tgt_lang: v });
            await api.post(`${base}/run/translate`, { only: p.segments.filter((s) => !s.locked).map((s) => s.id) });
            await api.post(`${base}/run/voice`, { regenerate: true }); load();
          }}>${DUB_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
        <label class="field">默认配音方式
          <${Select} value=${p.default_mode} onChange=${async (e) => { await api.patch(base, { default_mode: e.target.value }); load(); }}>
            <option value="performance">音色与情绪</option><option value="timbre">仅音色</option>
          <//></label>
        ${p.src_lang === "ja" && html`<label class="field" title="译为英文称呼：如 Kuroi-san 译为 Miss Kuroi，与正式英配一致。保留：译文中保留 -san、-kun 等后缀。">日语敬称
          <${Select} why=${busy ? BUSY : ""} value=${p.honorifics} onChange=${async (e) => {
            const r = await api.patch(base, { honorifics: e.target.value }); load();
            if (r.affected.length && await ask(`有 ${r.affected.length} 句${langText(p.tgt_lang)}台词含日语敬称，与新设置不符。是否重新翻译这些台词？已锁定的台词不受影响。`, { ok: "重新翻译" })) {
              await api.post(`${base}/run/translate`, { only: r.affected, fix: true }); load();
            }
          }}>
            <option value="adapt">译为${langText(p.tgt_lang)}称呼</option><option value="keep">保留日语敬称</option><option value="drop">省略</option>
          <//></label>`}
      </div>
      <div class="row" style="flex-wrap:wrap">
        <${Btn} class="btn" why=${busy ? BUSY : ""} onClick=${async () => { if (await ask("重新翻译所有未锁定的台词？现有译文将被替换，包括手动修改的译文；如需保留，请先锁定相应台词。翻译完成后，改动的台词需重新配音。", { ok: "全部重新翻译" })) { await api.post(`${base}/run/translate`, { only: p.segments.filter((s) => !s.locked).map((s) => s.id) }); load(); } }}>全部重新翻译<//>
        <${Btn} class="btn" why=${busy ? BUSY : ""} onClick=${async () => { if (await ask("重新配音所有未锁定的台词？原配音版本保留，可逐句切换。", { ok: "全部重新配音" })) run_("voice", { regenerate: true }); }}>全部重新配音<//>
        <${Btn} class="btn" why=${busy ? BUSY : ""} onClick=${() => run_("voice")}>补全未配音的台词<//>
        <${Btn} class="btn" why=${busy ? BUSY : ""} title=${REVIEW} onClick=${() => run("review")}>复查台词<//>
      </div>
      <div class="hint">已锁定的台词不受批量操作影响。</div>
    </div>
    <${SeriesBox} p=${p} base=${base} series=${series} load=${load} busy=${busy}/>
    ${versions && html`<div class="box"><h4>版本</h4>
      <div class="hint">本集由 ${verName(versions.created_with)} 创建，当前翻译与配音来自 ${versions.used.map(verName).join("、") || "—"}。DubDuo 当前版本为 ${verName(versions.current)}${versions.build ? `（构建 ${versions.build}）` : ""}。
        每句配音和译文均记录生成版本。</div>
      ${versions.runs.length > 0 && html`<details><summary>处理记录</summary>
        ${[...versions.runs].reverse().map((r) => html`<div class="hint mono">${fmtWhen(r.at)}　${RUN_LABEL[r.stage] || r.stage}　${verName(r.ver)}</div>`)}</details>`}
    </div>`}
    <${VocabBox} p=${p} base=${base} setP=${setP} onJump=${onJump}/>
    ${(p.usage.calls || 0) > 0 && html`<div class="hint">本集调用语言模型 ${p.usage.calls} 次，输入 ${((p.usage.prompt_tokens || 0) / 1000).toFixed(1)}k token，输出 ${((p.usage.completion_tokens || 0) / 1000).toFixed(1)}k token。</div>`}
    ${lib.length > 0 && html`<div class="box"><h4>声音库</h4><div class="chips">${lib.map((v) => html`<span class="pill">${v.name}，${v.n} 句</span>`)}</div></div>`}
`;
}

// lines the recogniser may have got wrong as a whole: missed lines, song lyrics, two speakers in one line
// The episode's emotional arc: each line's level (dots, in its character's colour), the scene's smoothed
// tension (line) and the turning points (lines that break from where the scene was heading). Click to open.
function ArcBox({ p, onJump }) {
  const lines = p.segments.filter((s) => s.emotion && s.emotion.level != null).sort((a, b) => a.start - b.start);
  if (lines.length < 8) return null;
  const W = 1000, H = 120, LO = -3, HI = 4, dur = Math.max(p.duration || 0, lines[lines.length - 1].end);
  const x = (t) => (t / dur) * W;
  const y = (v) => H - 8 - ((Math.max(LO, Math.min(HI, v)) - LO) / (HI - LO)) * (H - 16);
  const color = Object.fromEntries(p.characters.map((c) => [c.id, c.color]));
  const turns = lines.filter((s) => Math.abs(s.emotion.turn || 0) >= 2);
  const d = lines.map((s, i) => `${i ? "L" : "M"}${x(s.start).toFixed(1)},${y(s.emotion.tension ?? 0).toFixed(1)}`).join("");
  return html`<div class="box">
    <h4>情绪走向 <span class="faint">整集的情绪起伏，圆点为各句（角色颜色），曲线为场景整体，竖线为情绪转折</span></h4>
    <svg class="emo-arc" viewBox=${`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="整集情绪走向">
      <line x1="0" x2=${W} y1=${y(0)} y2=${y(0)} class="emo-zero"/>
      ${turns.map((s) => html`<line x1=${x(s.start)} x2=${x(s.start)} y1="4" y2=${H - 4} class="emo-turn" onClick=${() => onJump(s.id)}
        title=${`${fmt(s.start)} ${s.src}（${s.emotion.turn > 0 ? "情绪陡然升高" : "情绪骤然回落"}）`}/>`)}
      ${lines.map((s) => html`<line x1=${x(s.start)} x2=${x(s.start) + 0.01} y1=${y(s.emotion.level)} y2=${y(s.emotion.level)} class="emo-dot"
        style=${{ stroke: color[s.speaker] || "var(--faint)" }} onClick=${() => onJump(s.id)} title=${`${fmt(s.start)} ${s.src}`}/>`)}
      <path d=${d} class="emo-tension"/>
    </svg>
    <div class="hint">${turns.length} 处情绪转折。单击竖线或圆点可打开该句。</div>
  </div>`;
}

const REVIEW = "查找未被识别的台词、识别歌词并保留原唱、拆分含两人台词的句子；新增或拆分的台词自动翻译和配音";
function ReviewNote({ p, busy, run }) {
  const todo = ["recover", "songs", "split"].filter((k) => !(p.checked || {})[k]);
  if (!todo.length) return null;
  return html`<div class="notice"><span>本集由旧版本处理，尚未查找遗漏的台词、识别歌词和拆分含两人台词的句子。</span>
    <${Btn} class="btn" why=${busy ? BUSY : ""} title=${REVIEW} onClick=${() => run("review")}>复查台词<//></div>`;
}

export function SeriesBox({ p, base, series, load, busy }) {
  const [all, setAll] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.get("/api/series").then(setAll); }, [p.series_id]);
  const named = p.characters.filter((c) => !/^角色 /.test(c.name) && c.name !== "新角色");
  const move = async (sid) => {
    let id = sid;
    if (sid === p.series_id) return;
    if (sid === "__new__") {
      const name = await askText("新项目名称", p.name.replace(/[\[【].*?[\]】]/g, "").slice(0, 30), { ok: "移至新项目" });
      if (!name) { setAll([...all]); return; }
      id = (await api.post("/api/series", { name })).id;
    } else if (!(await ask(`将本集移至项目「${all.find((s) => s.id === sid).name}」？本集将改用该项目的角色表、术语表和声音库。`, { ok: "移至该项目" }))) { setAll([...all]); return; }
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
      <${Select} value=${p.series_id || ""} onChange=${(e) => move(e.target.value)} title="移至其他项目">
        ${(all || []).map((s) => html`<option value=${s.id}>${s.name}</option>`)}
        <option value="__new__">移至新项目…</option>
      <//>
      <input type="text" style="width:90px" placeholder="集数" title="集数" value=${p.episode} onChange=${async (e) => { await api.patch(base, { episode: e.target.value }); load(); }}/>
      <div class="grow"></div>
      <${Btn} disabled=${saving} why=${busy ? BUSY : !named.length ? "尚无已命名的角色。为角色命名后才能存入声音库。" : ""} onClick=${sync} title="将已命名角色（不含「角色 A」等占位名）的声纹和最清晰的原声片段存入声音库">
        ${saving ? "正在存入…" : `存入声音库（${named.length} 个角色）`}<//>
    </div>
    ${saving && html`<${Wait} kind="library" label="正在存入声音库"/>`}
    <div class="hint">项目中的各集共用角色表、术语表和声音库。其他集可按声音识别角色；角色在本集台词较少时，配音会参考其他集的原声。导出时自动存入。</div>
  </div>`;
}

export function VocabBox({ p, base, setP, onJump }) {
  const [busy, setBusy] = useState(false);
  const make = async () => {
    setBusy(true);
    try { const r = await api.post(`${base}/vocab`, {}); setP(r.project); toast(`已提取 ${r.project.vocab.length} 个表达`); } catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  if (!p.segments.some((s) => s.tgt) || p.tgt_lang === "zh") return null;  // the user is a Chinese speaker
  return html`<div class="box">
    <h4>${langLabel(p.tgt_lang)}学习 <div class="grow"></div>
      ${p.vocab.length > 0 && html`<a class="btn sm" href=${`${base}/vocab.csv`} download="vocab.csv" title="CSV 格式，可直接导入 Anki。正面为表达与原句，背面为释义与用法。">导出 Anki 卡片</a>`}
      <${Btn} class="btn sm" why=${busy ? BUSY : ""} onClick=${make}>${busy ? "正在提取…" : p.vocab.length ? "重新提取" : "提取表达"}<//></h4>
    ${busy && html`<${Wait} kind="vocab" label="正在提取表达"/>`}
    ${p.vocab.length === 0 ? html`<div class="hint">从本集${langText(p.tgt_lang)}台词中提取习语、短语动词和常用表达，并附中文释义。单击条目可跳转到对应台词，配合「循环播放所选台词」跟读。</div>`
      : html`<div class="vocab">${p.vocab.map((v) => html`<div class="v" onClick=${() => v.seg && onJump(v.seg)} title=${v.note}>
          <b>${v.en}</b><span>${v.zh}</span>${v.note && html`<span class="faint">${v.note}</span>`}</div>`)}</div>`}
  </div>`;
}

export function ExportBox({ p, base }) {
  const [files, setFiles] = useState(null);
  useEffect(() => { api.get(`/api/export/${encodeURIComponent(p.id)}`).then(setFiles); }, [p.stage, p.exports?.length, p.exports?.[0]?.at]);
  return html`<div class="box"><h4>导出视频</h4>
    ${files && files.files.map((f) => html`<div class="row">
      <span class="grow" style="min-width:0"><div>${KIND_LABEL[f.kind]}　<span class="faint">${fmtSize(f.size)}，${fmtWhen(f.at)}</span>
        <span class=${"pill " + (f.current ? "ok" : "warn")} style="margin-left:6px">${f.current ? "最新" : "导出后有修改"}</span></div>
        <div class="path">${f.path}</div></span>
      <button class="btn sm" onClick=${() => openExport(base, f)}>${native() ? "播放" : "下载"}</button>
      ${native() && html`<${IconButton} icon="folder" size="text" label="在文件夹中显示" onClick=${() => revealExport(f)}/>`}</div>`)}
    ${files && !files.files.length && html`<div class="hint">尚未导出。导出的视频将保存在 ${files.dir}。</div>`}
    ${files && html`<div class="row"><div class="hint grow">本集的工作文件（台词、配音、音轨、预览视频）占用 ${fmtSize(files.work_size)}，删除本集时一并删除；导出的视频不受影响。</div>
      ${native() && html`<${IconButton} icon="folder" size="text" label="打开工作文件夹" onClick=${() => native().reveal(files.work_dir)}/>`}</div>`}
  </div>`;
}

export function GlossaryButton({ p, base, setP, load, series }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(p.glossary);
  const [ctx, setCtx] = useState(p.context);
  const [shared, setShared] = useState(!!series);
  const [suggesting, setSuggesting] = useState(false);
  useEffect(() => { setRows(series && shared ? series.glossary : p.glossary); setCtx(p.context); }, [open, shared]);
  const dirty = () => ctx !== p.context || JSON.stringify(rows.filter((g) => g.src || g.tgt)) !== JSON.stringify(series && shared ? series.glossary : p.glossary);
  const leave = (then) => async () => { if (!dirty() || await ask("术语表的修改尚未保存。放弃这些修改？", { ok: "放弃修改", danger: true })) then(); };
  const close = leave(() => setOpen(false));
  const save = async () => {
    const good = rows.filter((g) => g.src && g.tgt);
    let r;
    if (series && shared) {
      const sr = await api.patch(`/api/series/${series.id}`, { glossary: good, pid: p.id });
      r = await api.patch(base, { context: ctx });
      r.affected = sr.affected || [];
    } else r = await api.patch(base, { glossary: good, context: ctx });
    setP(r.project); setOpen(false); load();
    if (r.affected.length && await ask(`有 ${r.affected.length} 句台词使用了修改后的术语。是否仅重新翻译这些台词？已锁定的台词不受影响。`, { ok: "重新翻译" })) {
      await api.post(`${base}/run/translate`, { only: r.affected });
      toast(`正在重新翻译 ${r.affected.length} 句`);
      load();
    } else toast("已保存。未使用新译名的台词将标记为「未使用术语表译名」。");
  };
  return html`<button class="btn" onClick=${() => setOpen(true)}>术语表${p.glossary.length ? `（${p.glossary.length}）` : ""}</button>
    ${open && html`<${Modal} title="术语表" width="900px" onClose=${close} foot=${html`<button class="btn" onClick=${close}>取消</button><button class="btn primary" onClick=${save}>保存</button>`}>
        <label class="field">本集背景说明
          <textarea rows="4" value=${ctx} onInput=${(e) => setCtx(e.target.value)} placeholder="例：夏油杰说话温和、冷静，略带讽刺；五条悟轻佻、自信。"></textarea></label>
        <div class="field-help">翻译时随每句提供给模型。</div>
        ${series && html`<div style="align-self:flex-start"><${Segments} label="术语范围" value=${shared} onChange=${(v) => leave(() => setShared(v))()}
          options=${[{ id: true, label: `项目术语（${series.glossary.length}）` }, { id: false, label: `本集术语（${p.glossary.length}）` }]}/></div>`}
        <div class="section-title">人名、招式与专有名词</div>
        ${rows.map((g, i) => html`<div class="row">
          <input type="text" style="width:9.5em;flex:none" value=${g.src} placeholder=${langText(p.src_lang)} onInput=${(e) => { const r = [...rows]; r[i] = { ...g, src: e.target.value }; setRows(r); }}/>
          <span>→</span>
          <input type="text" style="flex:1.6 1 17em;min-width:0" value=${g.tgt} placeholder=${langText(p.tgt_lang)} onInput=${(e) => { const r = [...rows]; r[i] = { ...g, tgt: e.target.value }; setRows(r); }}/>
          <textarea class="autogrow" rows="1" style="flex:1 1 9em;min-width:0;width:auto" value=${g.note || ""} placeholder="备注" onInput=${(e) => { const r = [...rows]; r[i] = { ...g, note: e.target.value }; setRows(r); }}></textarea>
          <${IconButton} icon="trash" size="text" label="删除此行" onClick=${() => setRows(rows.filter((_, j) => j !== i))}/>
        </div>`)}
        <div class="row">
          <button class="btn sm" onClick=${() => setRows([...rows, { src: "", tgt: "", note: "" }])}><${Icon} name="plus" size="tag"/>添加术语</button>
          <button class="btn sm" disabled=${suggesting} onClick=${async () => {
            setSuggesting(true);
            try { const r = await api.post(`${base}/glossary/suggest`); setRows([...rows, ...r.terms]); toast(`已提取 ${r.terms.length} 个术语，请核对后保存`); } catch (e) { toast(e.message, true); }
            setSuggesting(false);
          }}>${suggesting ? "正在提取…" : "从台词中提取术语"}</button>
          ${suggesting && html`<${Wait} kind="glossary" label="正在提取术语"/>`}
        </div><//>`}`;
}
