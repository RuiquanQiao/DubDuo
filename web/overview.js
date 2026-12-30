// Episode overview (no line selected): status, characters, project, export, glossary.
import { Icon } from "./icons.js";
import { useEffect, useState } from "preact/hooks";
import { api, fmt, verName, hasIssue, langLabel, langText, SRC_LANGS, DUB_LANGS } from "./api.js";
import { toast, native, html, takeStale, takeUnspoken, Wait, KIND_LABEL, openExport, revealExport, ask, askText, ColorField, Select, CloseButton, IconButton } from "./ui.js";

export function Overview({ p, base, load, setFilter, busy, merge, report, setP, onJump, series, versions, run }) {
  const [lib, setLib] = useState([]);
  const [savingChar, setSavingChar] = useState("");
  // the voices of this episode's project only: each project has its own voice library
  const saved = p.characters.map((c) => c.library_id).join();
  useEffect(() => { p.series_id ? api.get(`/api/series/${p.series_id}/voices`).then(setLib) : setLib([]); }, [p.series_id, saved]);
  const segsOf = (cid) => p.segments.filter((s) => s.speaker === cid);
  const patchChar = async (cid, data) => { try { await api.patch(`${base}/characters/${cid}`, data); load(); } catch (e) { toast(e.message, true); } };
  const issues = p.segments.filter(hasIssue);
  const stale = p.segments.filter((s) => takeStale(s));
  const unspoken = p.segments.filter((s) => !takeStale(s) && takeUnspoken(s) && s.mode !== "original");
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
        <div title="配音与原声说话时段的重合度。人工配音平均约 66%"><b>${Math.round(report.overlap * 100)}%</b>与原声重合</div>
        <div title="经语音识别回听，与台词不一致的句数（漏词、误读、截断）"><b class=${report.misread ? "bad" : ""}>${report.checked ? report.misread : "–"}</b>${report.checked ? "句疑似误读" : "尚未回听校验"}</div>
      </div>
      ${report.emo_checked > 0 && html`<div class="row hint"><span>情绪校验：已检查 ${report.emo_checked} 句，其中 <b style=${{ color: report.emo_flat ? "var(--warn)" : "inherit" }}>${report.emo_flat}</b> 句原句情绪强烈而配音明显平淡。</span>
        ${report.emo_flat > 0 && html`<button class="btn sm" onClick=${() => setFilter("issues")}>查看</button>`}</div>`}
      <div class="row hint">
        ${report.checked < report.lines && html`<button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/qc`); load(); }}>回听校验其余 ${report.lines - report.checked} 句</button>`}
        <span>回听校验以语音识别逐句核对配音，找出漏词、误读和截断。</span>
      </div>`}
      <${ReviewNote} p=${p} busy=${busy} run=${run}/>
      ${issues.length > 0 && html`<div class="row"><span class="hint">${issues.length} 句待处理。</span><button class="btn sm" onClick=${() => setFilter("issues")}>筛选这些台词</button></div>`}
      <div class="hint">在列表中选择一句台词，即可修改原文、按要求重新翻译、重新配音、选择配音版本或调整时长。</div>
    </div>
    <${ExportBox} p=${p} base=${base}/>
    <${ArcBox} p=${p} onJump=${onJump}/>
    <div class="box">
      <h4>角色 <div class="grow"></div>
        <button class="btn sm" disabled=${busy} title="通读整集台词，识别仍为「角色 A」等占位名的角色，并标注每句的情绪和表达方式"
          onClick=${() => run("script")}>剧本分析</button></h4>
      <div class="hint">
        建议顺序：试听每个角色并修改名称；将被拆分的同一角色合并；在列表中处理「说话人待确认」的台词，选中后按数字键修改。
        修改一句的说话人时，声音相近的台词会同步修改。按住 Shift 或 Ctrl 单击可多选。
      </div>
      ${guesses.length > 0 && html`<div class="hint">${guesses.length} 句说话人待确认。</div>`}
      ${stale.length > 0 && html`<div class="row"><span class="hint" style="color:var(--warn)">${stale.length} 句的说话人或${langText(p.tgt_lang)}台词已更改，配音仍为修改前的版本。</span>
        <button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { only: stale.map((s) => s.id) }); load(); }}>重新配音 ${stale.length} 句</button></div>`}
      ${unspoken.length > 0 && html`<div class="row"><span class="hint" style="color:var(--warn)">${unspoken.length} 句含数字或符号，配音时可能按原声的语言读出（如 2025 读成中文）。重新配音后按${langText(p.tgt_lang)}读法读出。</span>
        <button class="btn sm" disabled=${busy} onClick=${async () => { await api.post(`${base}/run/voice`, { only: unspoken.map((s) => s.id) }); load(); }}>重新配音 ${unspoken.length} 句</button></div>`}
      ${merge.length > 0 && html`<div class="hint">以下角色声音相近，可能为同一人（如同一角色的平静与喊叫被分开）：
        <div class="chips" style="margin-top:4px">${merge.filter((m) => p.characters.find((c) => c.id === m.a) && p.characters.find((c) => c.id === m.b)).map((m) => {
          const a = p.characters.find((c) => c.id === m.a), b = p.characters.find((c) => c.id === m.b);
          return html`<button class="btn sm" title=${`声纹相似度 ${m.sim}`} onClick=${async () => { await api.post(`${base}/characters/${b.id}/merge`, { into: a.id }); load(); }}>
            <span class="dot" style=${{ background: a.color }}></span>${a.name} ＋ <span class="dot" style=${{ background: b.color }}></span>${b.name}</button>`;
        })}</div></div>`}
      <div class="chars">
        ${p.characters.map((c) => html`<div class="char">
          <${ColorField} value=${c.color} title="更改角色颜色" onChange=${(e) => patchChar(c.id, { color: e.target.value })}/>
          <div class="row">
            <span class="kbd" title="选中台词后按此数字键，将其设为该角色">${p.characters.indexOf(c) + 1}</span>
            <${IconButton} icon="play" class="sm" size="meta" label="试听该角色最清晰的几句原声" onClick=${() => new Audio(`${base}/characters/${c.id}/sample?t=${Date.now()}`).play()}/>
            <input type="text" value=${c.name} style="flex:1 1 18.5em;min-width:18.5em;max-width:24em" onChange=${(e) => patchChar(c.id, { name: e.target.value })}/>
            <span class="faint">${segsOf(c.id).length} 句</span>
            ${c.library_id && html`<span class="pill ok" title="已存入声音库">声音库</span>`}
            ${c.name_source === "library" && html`<span class="pill ok" title="声音与声音库中的角色一致，已自动命名">声音识别</span>`}
            ${c.name_source === "song" && html`<span class="pill blue" title="片头曲、片尾曲和插曲的歌词保留原唱，不翻译也不配音。选中单句后可改为台词。">歌词</span>`}
            ${c.name_source === "ai" && html`<span class="pill blue" title=${"剧本分析依据：" + c.name_evidence}>剧本识别</span>
              <${IconButton} icon="check" class="sm" size="text" label="确认此名称" onClick=${() => patchChar(c.id, { confirm_name: true })}/>`}
          </div>
          ${c.ai_name && html`<div class="row hint" style="grid-column:2/4">
            <span title=${c.name_evidence}>建议名称：${c.ai_name}${c.name_evidence ? "。依据：" + c.name_evidence : ""}</span>
            <button class="btn sm" onClick=${() => patchChar(c.id, { accept_ai_name: true })}>采用</button></div>`}
          <div class="row">
            <label class="row" style="gap:4px;font-size:var(--fs-meta)" title="取消勾选则该角色保留原声"><input type="checkbox" checked=${c.dub} onChange=${(e) => patchChar(c.id, { dub: e.target.checked })}/>配音</label>
            <${Select} class="btn sm" value="" onChange=${async (e) => { if (e.target.value) { await api.post(`${base}/characters/${c.id}/merge`, { into: e.target.value }); load(); } }}>
              <option value="">合并至…</option>
              ${p.characters.filter((x) => x.id !== c.id).map((x) => html`<option value=${x.id}>${x.name}</option>`)}
            <//>
            ${c.name_source !== "song" && html`<button class="btn sm" disabled=${!!savingChar} title="存入项目声音库，项目中的其他集可按声音自动识别该角色" onClick=${async () => {
              setSavingChar(c.id);
              try { await api.post(`${base}/characters/${c.id}/save-to-library`); toast(`「${c.name}」已存入声音库`); load(); } catch (e) { toast(e.message, true); }
              setSavingChar("");
            }}>存入声音库</button>`}
          </div>
          ${savingChar === c.id && html`<${Wait} kind="save_char" label="正在存入声音库"/>`}
        </div>`)}
        <button class="btn sm" style="align-self:flex-start" onClick=${async () => { await api.post(`${base}/characters`, { name: "新角色" }); load(); }}><${Icon} name="plus" size="tag"/>添加角色</button>
      </div>
    </div>
    <div class="box">
      <h4>批量操作</h4>
      <div class="row" style="flex-wrap:wrap">
        <label class="field" title="视频中所说的语言。更改后需重新识别台词。">原声语言
          <${Select} value=${p.src_lang} onChange=${async (e) => {
            const v = e.target.value;
            if (!(await ask(`将原声语言改为「${langLabel(v)}」并重新识别台词？未锁定的台词、译文和配音将被替换，识别完成后自动继续处理。`, { ok: "重新识别" }))) return;
            await api.patch(base, { src_lang: v });
            await api.post(`${base}/run/transcribe`); await api.post(`${base}/run/all`); load();
          }}>${SRC_LANGS.map((c) => html`<option value=${c}>${langLabel(c)}</option>`)}<//></label>
        <label class="field" title="配音所用的语言。更改后需重新翻译并重新配音。">配音语言
          <${Select} value=${p.tgt_lang} onChange=${async (e) => {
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
          <${Select} value=${p.honorifics} onChange=${async (e) => {
            const r = await api.patch(base, { honorifics: e.target.value }); load();
            if (r.affected.length && await ask(`有 ${r.affected.length} 句${langText(p.tgt_lang)}台词含日语敬称，与新设置不符。是否重新翻译这些台词？已锁定的台词不受影响。`, { ok: "重新翻译" })) {
              await api.post(`${base}/run/translate`, { only: r.affected, fix: true }); load();
            }
          }}>
            <option value="adapt">译为${langText(p.tgt_lang)}称呼</option><option value="keep">保留日语敬称</option><option value="drop">省略</option>
          <//></label>`}
      </div>
      <div class="row" style="flex-wrap:wrap">
        <button class="btn" disabled=${busy} onClick=${async () => { if (await ask("重新翻译所有未锁定的台词？", { ok: "全部重新翻译" })) { await api.post(`${base}/run/translate`, { only: p.segments.filter((s) => !s.locked).map((s) => s.id) }); load(); } }}>全部重新翻译</button>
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
      ${turns.map((s) => html`<line x1=${x(s.start)} x2=${x(s.start)} y1="4" y2=${H - 4} class="emo-turn" onClick=${() => onJump(s.id)}>
        <title>${fmt(s.start)} ${s.src}（${s.emotion.turn > 0 ? "情绪陡然升高" : "情绪骤然回落"}）</title></line>`)}
      ${lines.map((s) => html`<line x1=${x(s.start)} x2=${x(s.start) + 0.01} y1=${y(s.emotion.level)} y2=${y(s.emotion.level)} class="emo-dot"
        style=${{ stroke: color[s.speaker] || "var(--faint)" }} onClick=${() => onJump(s.id)}><title>${fmt(s.start)} ${s.src}</title></line>`)}
      <path d=${d} class="emo-tension"/>
    </svg>
    <div class="hint">${turns.length} 处情绪转折。单击竖线或圆点可打开该句。</div>
  </div>`;
}

function ReviewNote({ p, busy, run }) {
  const todo = ["recover", "songs", "split"].filter((k) => !(p.checked || {})[k]);
  const sung = p.segments.filter((s) => s.flags.includes("song")).length;
  const btn = html`<button class="btn sm" disabled=${busy} onClick=${() => run("review")}
    title="查找未被识别的台词、识别歌词并保留原唱、拆分含两人台词的句子；新增或拆分的台词会自动翻译和配音">复查台词</button>`;
  if (todo.length) return html`<div class="notice"><span>本集由旧版本处理，尚未查找遗漏的台词、识别歌词和拆分含两人台词的句子。</span>${btn}</div>`;
  return html`<div class="row hint"><span>${sung ? `${sung} 句识别为歌词，保留原唱。` : "未识别到歌词。"}已检查遗漏台词和含两人台词的句子。</span>${btn}</div>`;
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
      <button class="btn sm" disabled=${busy || saving || !named.length} onClick=${sync} title="将已命名角色（不含「角色 A」等占位名）的声纹和最清晰的原声片段存入声音库">
        ${saving ? "正在存入…" : `存入声音库（${named.length} 个角色）`}</button>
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
      <button class="btn sm" disabled=${busy} onClick=${make}>${busy ? "正在提取…" : p.vocab.length ? "重新提取" : "提取表达"}</button></h4>
    ${busy && html`<${Wait} kind="vocab" label="正在提取表达"/>`}
    ${p.vocab.length === 0 ? html`<div class="hint">从本集${langText(p.tgt_lang)}台词中提取习语、短语动词和常用表达，并附中文释义。单击条目可跳转到对应台词，配合「单句循环」跟读。</div>`
      : html`<div class="vocab">${p.vocab.map((v) => html`<div class="v" onClick=${() => v.seg && onJump(v.seg)} title=${v.note}>
          <b>${v.en}</b><span>${v.zh}</span>${v.note && html`<span class="faint">${v.note}</span>`}</div>`)}</div>`}
  </div>`;
}

export function ExportBox({ p, base }) {
  const [files, setFiles] = useState(null);
  useEffect(() => { api.get(`/api/export/${encodeURIComponent(p.id)}`).then(setFiles); }, [p.stage, p.exports?.length, p.exports?.[0]?.at]);
  const fmtMB = (b) => (b >= 2 ** 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${(b / 2 ** 20).toFixed(0)} MB`);
  return html`<div class="box"><h4>导出视频</h4>
    ${files && files.files.map((f) => html`<div class="row">
      <span class="grow" style="min-width:0"><div>${KIND_LABEL[f.kind]}　<span class="faint">${fmtMB(f.size)}，${new Date(f.at * 1000).toLocaleString()}</span>
        <span class=${"pill " + (f.current ? "ok" : "warn")} style="margin-left:6px">${f.current ? "最新" : "导出后有修改"}</span></div>
        <div class="path">${f.path}</div></span>
      <button class="btn sm" onClick=${() => openExport(base, f)}>${native() ? "播放" : "下载"}</button>
      ${native() && html`<${IconButton} icon="folder" size="text" label="在文件夹中显示" onClick=${() => revealExport(f)}/>`}</div>`)}
    ${files && !files.files.length && html`<div class="hint">尚未导出。导出的视频将保存在 ${files.dir}。</div>`}
    ${files && html`<div class="row"><div class="hint grow">本集的工作文件（台词、配音、音轨、预览视频）占用 ${fmtMB(files.work_size)}，删除本集时一并删除；导出的视频不受影响。</div>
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
    ${open && html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && setOpen(false)}><div class="modal" style="width:min(900px,96vw)">
      <header>术语表<div class="grow"></div><${CloseButton} onClick=${() => setOpen(false)}/></header>
      <div class="body">
        <label class="field">本集背景说明
          <textarea rows="4" value=${ctx} onInput=${(e) => setCtx(e.target.value)} placeholder="例：夏油杰说话温和、冷静，略带讽刺；五条悟轻佻、自信。"></textarea></label>
        <div class="field-help">翻译时随每句提供给模型。</div>
        ${series && html`<div class="seg-toggle" style="align-self:flex-start">
          <button class=${shared ? "on" : ""} onClick=${() => setShared(true)}>项目术语（${series.glossary.length}）</button>
          <button class=${!shared ? "on" : ""} onClick=${() => setShared(false)}>本集术语（${p.glossary.length}）</button></div>`}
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
        </div>
      </div>
      <footer><button class="btn" onClick=${() => setOpen(false)}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`}`;
}
