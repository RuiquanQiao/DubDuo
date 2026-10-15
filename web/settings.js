// Settings window.
import { useEffect, useState } from "preact/hooks";
import { api } from "./api.js";
import { toast, html, Wait } from "./ui.js";

// ======================================================================= Settings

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
        <div class="section-title">AI 水印</div>
        <label class="row" style="gap:8px"><input type="checkbox" checked=${s.watermark} onChange=${(e) => upd("watermark", e.target.checked)}/>
          在配音中嵌入人耳不可闻的 AI 水印（Meta AudioSeal），用于识别 AI 生成的声音</label>
      </div>
      <footer><button class="btn" onClick=${onClose}>取消</button><button class="btn primary" onClick=${save}>保存</button></footer>
    </div></div>`;
}
