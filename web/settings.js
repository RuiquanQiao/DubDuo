// Settings window.
import { useEffect, useRef, useState } from "preact/hooks";
import { api } from "./api.js";
import { fmtSize } from "./home.js";
import { toast, html, Wait, native, ask, Select, THEMES, SIZES, applyAppearance } from "./ui.js";

// ======================================================================= Storage

const USE = { in_use: ["使用中", "ok"], optional: ["可选，未使用", "blue"], unused: ["DubDuo 不使用", "warn"] };

// Disk space: what episodes and models take, the downloaded models that can go (dubduo/storage.py).
function Storage() {
  const [u, setU] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/api/storage").then(setU).catch(() => {});
  useEffect(() => { load(); }, []);
  if (!u) return null;
  const models = u.models.reduce((n, m) => n + m.size, 0);
  const tidy = async () => {
    setBusy(true);
    try { const r = await api.post("/api/storage/tidy"); toast(r.freed > 2 ** 20 ? `已释放 ${fmtSize(r.freed)}` : "没有可清理的文件"); load(); }
    catch (e) { toast(e.message, true); }
    setBusy(false);
  };
  const del = async (m) => {
    if (!(await ask(`删除模型 ${m.id}（${fmtSize(m.size)}）？${m.use === "optional" ? "之后在设置中选用时会重新下载。" : ""}`, { ok: "删除", danger: true }))) return;
    try { const r = await api.del(`/api/models/${m.id}`); toast(`已释放 ${fmtSize(r.freed)}`); load(); } catch (e) { toast(e.message, true); }
  };
  return html`
    <div class="section-title">存储空间</div>
    <div class="hint">各集工作文件共占用 ${fmtSize(u.episodes)}${u.exports ? `，导出的视频 ${fmtSize(u.exports)}` : ""}${u.downloads ? `，下载的视频 ${fmtSize(u.downloads)}` : ""}，模型 ${fmtSize(models)}，所在磁盘剩余 ${fmtSize(u.free)}。</div>
    <div class="field-help">处理过程中的中间文件会自动清理：人声与原声以无损 FLAC 保存，背景音乐分轨、导出用的临时音轨和字幕、被替换的配音版本不再保留。程序启动时和每次处理完成后自动执行。</div>
    <div class="row"><button class="btn sm" disabled=${busy} onClick=${tidy}>${busy ? "清理中…" : "立即清理"}</button></div>
    <div class="table storage-models">${u.models.map((m) => html`<div class="row">
      <span class="mono grow" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title=${m.id}>${m.id}</span>
      <span class=${"pill " + USE[m.use][1]}>${USE[m.use][0]}</span>
      <span class="faint mono" style="width:64px;text-align:right">${fmtSize(m.size)}</span>
      <button class="btn sm ghost" disabled=${m.use === "in_use"} title=${m.use === "in_use" ? "当前设置正在使用此模型" : "删除此模型"} onClick=${() => del(m)}>删除</button>
    </div>`)}</div>`;
}

// ======================================================================= Appearance

// Each tile is drawn in its own theme (data-look on the tile: the tokens apply inside it), so it shows the real colours.
function Mini({ look }) {
  return html`<span class="theme-mini" data-look=${look}><i class="tm-bar"></i><i class="tm-card"><b></b><em></em></i><i class="tm-card"><b></b><em class="tm-ok"></em></i></span>`;
}

function Appearance({ theme, size, onTheme, onSize }) {
  const cur = THEMES.find((t) => t.id === theme) || THEMES[0];
  return html`
    <div class="section-title">外观</div>
    <div class="theme-pick" role="radiogroup" aria-label="主题">${THEMES.map((t) => html`
      <button class=${"theme-tile" + (t.id === theme ? " on" : "")} role="radio" aria-checked=${t.id === theme} onClick=${() => onTheme(t.id)}>
        ${t.id === "system" ? html`<span class="theme-split"><${Mini} look="graphite"/><${Mini} look="daylight"/></span>` : html`<${Mini} look=${t.id}/>`}
        <span class="theme-name">${t.label}</span></button>`)}</div>
    <div class="field-help">${cur.help}视频画面始终以深色背景显示。</div>
    <div class="row"><span class="dim">字号</span>
      <div class="seg-toggle">${SIZES.map((z) => html`<button class=${z.id === size ? "on" : ""} onClick=${() => onSize(z.id)}>${z.label}</button>`)}</div></div>
    <div class="field-help">选择后立即预览，保存后生效；取消则恢复原来的外观。</div>`;
}

// ======================================================================= Settings

export function Settings({ onClose }) {
  const [d, setD] = useState(null);
  const [test, setTest] = useState(null);
  const [rec, setRec] = useState(null);
  const orig = useRef(null); // the appearance when the window opened: put back on 取消
  useEffect(() => {
    api.get("/api/settings").then((r) => { orig.current = { theme: r.settings.theme, size: r.settings.ui_size }; setD(r); });
    api.system().then((s) => setRec(s.recommend));
  }, []);
  const cancel = () => { if (orig.current) applyAppearance(orig.current.theme, orig.current.size); onClose(); };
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
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true); // a new data folder moves every project: can take a while on another drive
    try { const r = await api.put("/api/settings", s); setD({ ...d, settings: r.settings }); toast("已保存"); onClose(); } catch (e) { toast(e.message, true); }
    setSaving(false);
  };
  const runTest = async () => {
    setTest("…");
    // the model settings are saved to be tested; a theme only being previewed is not (取消 still puts the old one back)
    await api.put("/api/settings", { ...s, theme: orig.current.theme, ui_size: orig.current.size });
    const r = await api.post("/api/settings/test-llm");
    setTest(r.ok ? "连接正常：" + JSON.stringify(r.reply) : "连接失败：" + r.error);
  };
  return html`<div class="scrim" onClick=${(e) => e.target === e.currentTarget && cancel()}>
    <div class="modal">
      <header>设置<div class="grow"></div><button class="btn ghost" onClick=${cancel}>✕</button></header>
      <div class="body">
        <${Appearance} theme=${s.theme} size=${s.ui_size} onTheme=${(t) => { upd("theme", t); applyAppearance(t, null); }}
          onSize=${(z) => { upd("ui_size", z); applyAppearance(null, z); }}/>
        <div class="section-title">翻译与剧本分析模型</div>
        <div class="hint">每个环节可分别选择本地模型（免费，使用本机显卡）、自有 API Key 或 DubDuo 托管服务，并可混合使用。</div>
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
        ${test === "…" ? html`<${Wait} kind="test_llm" label="正在测试连接"/>` : test && html`<div class="path" style="white-space:pre-wrap">${test}</div>`}
        <div class="section-title">配音模型</div>
        <label class="field">声音克隆模型
          <${Select} value=${s.tts.model} onChange=${(e) => upd("tts.model", e.target.value)}>
            ${Object.entries(d.tts_models).map(([k, v]) => html`<option value=${k}>${v}${rec && rec.tts === k ? "（推荐）" : ""}</option>`)}
          <//></label>
        ${rec && html`<div class="hint">${rec.text}</div>`}
        <div class="section-title">语音识别</div>
        <label class="field">日语识别模型<input type="text" class="mono" value=${s.asr.model} onInput=${(e) => upd("asr.model", e.target.value)}/></label>
        <div class="field-help">日语视频默认使用 litagin/anime-whisper。该模型以动画与游戏台词训练，识别喊叫、喘息和口癖的准确率高于通用 Whisper。其他语言使用 openai/whisper-large-v3-turbo（约 1.6 GB，首次使用时下载），支持约 100 种语言，并在原声语言设为「自动识别」时判断视频的语言。</div>
        <div class="section-title">模型下载源</div>
        <label class="field">下载源
          <${Select} value=${s.hf_endpoint} onChange=${(e) => upd("hf_endpoint", e.target.value)}>
            <option value="">Hugging Face 官方</option>
            <option value="https://hf-mirror.com">hf-mirror.com（国内镜像）</option>
          <//></label>
        <div class="field-help">模型在首次使用时自动下载，共约 10 GB。更改后需重启 DubDuo。</div>
        <div class="section-title">数据文件夹</div>
        <div class="row">
          <label class="field grow">位置<input type="text" class="mono" value=${s.data_dir} onInput=${(e) => upd("data_dir", e.target.value)}/></label>
          ${native() && html`<button class="btn" style="align-self:flex-end" onClick=${async () => { const p = await native().pick_folder(s.data_dir); if (p) upd("data_dir", p); }}>选择文件夹</button>`}
          ${native() && html`<button class="btn ghost" style="align-self:flex-end" onClick=${() => native().reveal(d.data_dir)}>打开</button>`}
        </div>
        <div class="field-help">每个项目在此文件夹中有一个子文件夹，存放各集的工作文件、导出的视频（「导出」）和从链接下载的视频（「下载」）。更改位置后，已有的项目会一并移到新位置。</div>
        <div class="section-title">下载</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.download_cleanup} onChange=${(e) => upd("download_cleanup", e.target.checked)}/>
          导出后删除从链接下载的原视频</label>
        <div class="field-help">导出的 MKV 已包含原画面和原声。删除后若再次导出或重新处理，会从原链接重新下载。</div>
        <div class="section-title">AI 水印</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.watermark} onChange=${(e) => upd("watermark", e.target.checked)}/>
          在配音中嵌入人耳不可闻的 AI 水印（Meta AudioSeal），用于识别 AI 生成的声音</label>
        <${Storage}/>
      </div>
      <footer><button class="btn" onClick=${cancel}>取消</button><button class="btn primary" disabled=${saving} onClick=${save}>${saving ? "保存中…" : "保存"}</button></footer>
    </div></div>`;
}
