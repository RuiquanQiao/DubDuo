// Settings window.
import { useEffect, useState } from "preact/hooks";
import { api } from "./api.js";
import { fmtSize } from "./home.js";
import { toast, html, Wait, native } from "./ui.js";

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
    if (!confirm(`删除模型 ${m.id}（${fmtSize(m.size)}）？${m.use === "optional" ? "之后在设置中选用时会重新下载。" : ""}`)) return;
    try { const r = await api.del(`/api/models/${m.id}`); toast(`已释放 ${fmtSize(r.freed)}`); load(); } catch (e) { toast(e.message, true); }
  };
  return html`
    <div class="section-title">存储空间</div>
    <div class="hint">各集共占用 ${fmtSize(u.episodes)}${u.downloads ? `，下载的视频 ${fmtSize(u.downloads)}` : ""}，模型 ${fmtSize(models)}，所在磁盘剩余 ${fmtSize(u.free)}。</div>
    <div class="field-help">处理过程中的中间文件会自动清理：人声与原声以无损 FLAC 保存，背景音乐分轨、导出用的临时音轨和字幕、被替换的配音版本不再保留。程序启动时和每次处理完成后自动执行。</div>
    <div class="row"><span class="path grow">各集工作文件：${u.projects}</span>${native() && html`<button class="btn sm" onClick=${() => native().reveal(u.projects)}>打开</button>`}</div>
    <div class="row"><button class="btn sm" disabled=${busy} onClick=${tidy}>${busy ? "清理中…" : "立即清理"}</button></div>
    <div class="table storage-models">${u.models.map((m) => html`<div class="row">
      <span class="mono grow" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title=${m.id}>${m.id}</span>
      <span class=${"pill " + USE[m.use][1]}>${USE[m.use][0]}</span>
      <span class="faint mono" style="width:64px;text-align:right">${fmtSize(m.size)}</span>
      <button class="btn sm ghost" disabled=${m.use === "in_use"} title=${m.use === "in_use" ? "当前设置正在使用此模型" : "删除此模型"} onClick=${() => del(m)}>删除</button>
    </div>`)}</div>`;
}

// ======================================================================= Settings

// Whose sign-in a download uses: says right away whether DubDuo can read that browser and where it is signed in.
function SignIn({ value, browsers, onChange }) {
  const [r, setR] = useState(null);
  const run = (b) => { setR(b ? "…" : null); if (b) api.get("/api/download/sign-in?browser=" + b).then(setR).catch((e) => setR({ ok: false, error: e.message })); };
  useEffect(() => run(value), []);
  return html`
    <div class="row">
      <label class="field grow">登录信息来源
        <select value=${value} onChange=${(e) => { onChange(e.target.value); run(e.target.value); }}>
          ${Object.entries(browsers).map(([k, v]) => html`<option value=${k}>${v}</option>`)}
        </select></label>
      ${value && html`<button class="btn" style="align-self:flex-end" disabled=${r === "…"} onClick=${() => run(value)}>重新检查</button>`}
    </div>
    ${r === "…" ? html`<div class="hint">正在读取该浏览器的登录信息…</div>`
      : r && (r.ok ? html`<div class="hint" style=${{ color: r.sites.length ? "var(--ok)" : "var(--warn)" }}>${r.sites.length
          ? `可以使用。已在该浏览器中登录：${r.sites.join("、")}。`
          : "可以读取，但该浏览器中未登录哔哩哔哩、YouTube、niconico、Vimeo 或 X。请先在该浏览器中登录要下载的网站。"}</div>`
        : html`<div class="hint" style="color:var(--bad)">${r.error}</div>`)}
    <div class="field-help">需要登录才能观看的视频（会员视频、年龄限制等），以及在海外下载哔哩哔哩视频，需要使用你在浏览器中的登录状态。新版 Chrome 和 Edge 的登录信息无法被其他程序读取，请使用 Firefox。登录信息只在本机读取。</div>`;
}

export function Settings({ onClose }) {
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
        ${test === "…" ? html`<${Wait} kind="test_llm" label="正在测试连接"/>` : test && html`<div class="path" style="white-space:pre-wrap">${test}</div>`}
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
        <div class="section-title">导出</div>
        <div class="row">
          <label class="field grow">保存位置<input type="text" class="mono" value=${s.export_dir} placeholder=${d.export_default}
            onInput=${(e) => upd("export_dir", e.target.value)}/></label>
          ${native() && html`<button class="btn" style="align-self:flex-end" onClick=${async () => { const p = await native().pick_folder(s.export_dir || d.export_default); if (p) upd("export_dir", p); }}>选择文件夹</button>`}
          ${s.export_dir && html`<button class="btn ghost" style="align-self:flex-end" onClick=${() => upd("export_dir", "")}>恢复默认</button>`}
        </div>
        <div class="field-help">导出的视频保存在此文件夹，留空则保存到「下载」文件夹。更改后，已导出的视频保留在原处，主页和编辑器仍可找到。</div>
        <div class="section-title">下载</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.download_cleanup} onChange=${(e) => upd("download_cleanup", e.target.checked)}/>
          导出后删除从链接下载的原视频</label>
        <div class="field-help">导出的 MKV 已包含原画面和日文原声。删除后若再次导出或重新处理，会从原链接重新下载。</div>
        <${SignIn} value=${s.download_cookies} browsers=${d.browsers} onChange=${(v) => upd("download_cookies", v)}/>
        <div class="section-title">AI 水印</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.watermark} onChange=${(e) => upd("watermark", e.target.checked)}/>
          在配音中嵌入人耳不可闻的 AI 水印（Meta AudioSeal），用于识别 AI 生成的声音</label>
        <${Storage}/>
      </div>
      <footer><button class="btn" onClick=${onClose}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`;
}
