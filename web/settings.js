// The settings window: pages on the left, one page at a time. Every change is saved at once; only moving the data folder,
// signing in to the cloud account and deleting things are actions of their own.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, fmtSpan } from "./api.js";
import { fmtSize, fmtWhen } from "./home.js";
import { toast, html, Wait, native, ask, askText, NumberField, Select, Icon, Switch, Segments, PagedDialog, STYLES, MODES, SIZES, LAYOUTS, modeNow, applyAppearance } from "./ui.js";

const PAGES = [
  { id: "look", label: "外观", icon: "look" },
  { id: "models", label: "模型", icon: "voice" },
  { id: "output", label: "导出与下载", icon: "output" },
  { id: "usage", label: "用量", icon: "usage" },
  { id: "storage", label: "存储空间", icon: "disk" },
  { id: "about", label: "关于", icon: "info" },
];

// ======================================================================= building blocks

const Section = ({ title, help, children }) => html`<section class="set-sec"><h3>${title}</h3>${help && html`<p class="set-help">${help}</p>`}${children}</section>`;
// one setting: what it is and what it does on the left, its control on the right
const Item = ({ label, help, children }) => html`<div class="set-item"><div class="set-text"><div class="set-label">${label}</div>${help && html`<div class="set-help">${help}</div>`}</div><div class="set-ctl">${children}</div></div>`;
// a choice shown as a card: selected mark, name, tags, description
const Choice = ({ on, onPick, name, tags, children, sample, disabled, class: cls = "" }) => html`<button type="button" role="radio" aria-checked=${on} disabled=${disabled} class=${"choice " + cls + (on ? " on" : "")} onClick=${() => !on && onPick()}>
  ${sample}<span class="choice-head"><span class="choice-mark">${on && html`<${Icon} name="check" size="tag"/>`}</span><span class="choice-name">${name}</span>${tags}</span>${children && html`<span class="choice-text">${children}</span>`}</button>`;
const Tag = ({ kind = "", children }) => html`<span class=${"pill " + kind}>${children}</span>`;
// a text field that is saved when it is left or Enter is pressed
const Text = ({ value, onSave, type = "text", label, placeholder }) => html`<input type=${type} class="mono" aria-label=${label} value=${value} placeholder=${placeholder} spellcheck=${false} autocomplete="off"
  onChange=${(e) => e.target.value !== value && onSave(e.target.value.trim())} onKeyDown=${(e) => e.key === "Enter" && e.target.blur()}/>`;

// ======================================================================= 外观

// a small piece of the program, drawn with the tokens of the look it shows (data-look on the sample)
const Sample = ({ look }) => html`<span class="look-sample" data-look=${look} aria-hidden="true">
  <span class="ls-bar"><i></i><b>DubDuo</b><em>新建</em></span>
  <span class="ls-body"><span class="ls-card"><b>第 3 集</b><u></u><s>已完成</s></span><span class="ls-card"><b>第 4 集</b><u class="half"></u><s class="run">处理中</s></span></span></span>`;
const LayoutSample = ({ id }) => html`<span class=${"layout-sample " + id} aria-hidden="true"><i class="v"></i><i class="d"></i><i class="l"></i><i class="t"></i></span>`;

function Look({ s, save }) {
  const [os, setOs] = useState(0); // 跟随系统: the samples follow a change of Windows
  useEffect(() => { const on = () => setOs((n) => n + 1); addEventListener("dubduo-look", on); return () => removeEventListener("dubduo-look", on); }, []);
  const pick = (d) => { applyAppearance({ style: d.style, mode: d.mode, size: d.ui_size, layout: d.editor_layout }); save(d); };
  return html`
    <${Section} title="界面风格"><div class="choice-grid looks" role="radiogroup" aria-label="界面风格">${STYLES.map((t) => html`
      <${Choice} key=${t.id} on=${s.style === t.id} name=${t.label} onPick=${() => pick({ style: t.id })} sample=${html`<${Sample} look=${`${t.id}-${modeNow(s.mode)}`}/>`}>${t.help}<//>`)}</div><//>
    <div class="set-group">
      <${Item} label="明暗模式" help="视频画面始终以深色背景显示。"><${Segments} label="明暗模式" value=${s.mode} options=${MODES} onChange=${(v) => pick({ mode: v })}/><//>
      <${Item} label="字号"><${Segments} label="字号" value=${s.ui_size} options=${SIZES} onChange=${(v) => pick({ ui_size: v })}/><//>
    </div>
    <${Section} title="编辑页布局"><div class="choice-grid looks" role="radiogroup" aria-label="编辑页布局">${LAYOUTS.map((t) => html`
      <${Choice} key=${t.id} on=${s.editor_layout === t.id} name=${t.label} onPick=${() => pick({ editor_layout: t.id })} sample=${html`<${LayoutSample} id=${t.id}/>`}>${t.help}<//>`)}</div><//>`;
}

// ======================================================================= 模型: where they run, then what there is to choose from there

const cloudOnly = (d) => d.tts_models[d.settings.tts.model] && !d.tts_models[d.settings.tts.model].local;

function useCloud() {
  const [c, set] = useState(null);
  const load = (fresh) => api.get("/api/cloud" + (fresh ? "?fresh=1" : "")).then(set).catch(() => {});
  const busy = c && (c.flow.state === "waiting" || c.flow.state === "starting" || c.deploy.state === "working");
  useEffect(() => { load(); }, []);
  useEffect(() => { if (!busy) return; const id = setInterval(load, 2000); return () => clearInterval(id); }, [busy]);
  return [c, load];
}

// The cloud account, all of it done here: sign in (browser or token), choose among the accounts of this computer, sign out,
// a limit for the month, and DubDuo's program in the account.
function Account({ c, load, s, save }) {
  const [adding, setAdding] = useState(""), [token, setToken] = useState({ id: "", secret: "" }), [sending, setSending] = useState(false);
  if (!c) return html`<div class="set-group"><${Item} label="Modal 账户" help="正在读取账户状态…"/></div>`;
  const act = (f) => async () => { try { await f(); } catch (e) { toast(e.message, true); } load(); };
  const connect = act(() => { setAdding(""); return api.post("/api/cloud/connect"); });
  const choose = (name) => act(() => api.put("/api/cloud/account", { name }))();
  const leave = async () => { if (await ask(`断开账户「${c.workspace}」？断开后无法进行云端处理。登录信息仍保存在此电脑上，可随时重新选用。`, { ok: "断开连接" })) choose(""); };
  const deploy = act(() => api.post("/api/cloud/deploy"));
  const sendToken = async () => {
    setSending(true);
    try { await api.put("/api/cloud/account", token); setAdding(""); setToken({ id: "", secret: "" }); toast("账户已添加"); } catch (e) { toast(e.message, true); }
    setSending(false); load();
  };
  const waiting = c.flow.state === "waiting" || c.flow.state === "starting";
  const dep = c.deploy, open = adding || (!c.connected && !c.accounts.length && "how");
  const state = { ready: ["已就绪", "ok"], working: ["正在准备", "blue"], error: ["准备失败", "bad"], outdated: ["待更新", "warn"], missing: ["尚未准备", "warn"] }[dep.state];
  return html`<div class="set-group">
    <${Item} label="云端服务" help="Modal，按用量计费的云端显卡服务，每月赠送 30 美元额度。账户与账单由 Modal 管理。">
      <a class="btn" href="https://modal.com/settings" target="_blank" rel="noreferrer"><${Icon} name="link"/>Modal 控制台</a><//>
    <${Item} label=${html`账户 ${c.connected ? html`<${Tag} kind=${c.ok ? "ok" : "bad"}>${c.ok ? "已连接" : "无法连接"}<//>` : html`<${Tag} kind="warn">尚未连接<//>`}`}
      help=${c.env ? "由环境变量 MODAL_TOKEN_ID 指定，须在系统中更改。" : c.connected ? (c.ok ? "云端处理使用此账户的额度。" : c.error) : c.accounts.length ? "请选择此电脑上已登录的账户，或添加新账户。" : "请登录已有账户，或在登录页面注册。"}>
      ${!c.env && c.accounts.length > 0 && html`<${Select} title="使用的账户" value=${c.connected ? c.workspace : ""} onChange=${(e) => (e.target.value ? choose(e.target.value) : leave())}>
          ${c.accounts.map((n) => html`<option value=${n}>${n}</option>`)}<option value="">${c.connected ? "断开连接" : "未连接"}</option><//>
        ${!waiting && html`<button class="btn" aria-expanded=${!!adding} onClick=${() => setAdding(adding ? "" : "how")}><${Icon} name="plus"/>添加账户</button>`}`}<//>
    ${open && !waiting && html`<${Item} label="登录方式" help="浏览器登录会打开 Modal 的登录页面，同意授权后自动完成；令牌可在 Modal 控制台的 API Tokens 页面创建。">
      <button class="btn primary" onClick=${connect}>浏览器登录</button><button class=${"btn" + (adding === "token" ? " on" : "")} aria-expanded=${adding === "token"} onClick=${() => setAdding(adding === "token" ? "how" : "token")}>使用令牌</button><//>`}
    ${adding === "token" && !waiting && html`<div class="set-item stack token-form">
      <label class="field">Token ID<input type="text" class="mono" placeholder="ak-…" spellcheck=${false} autocomplete="off" value=${token.id} onInput=${(e) => { const v = e.target.value; setToken((t) => ({ ...t, id: v })); }}/></label>
      <label class="field">Token Secret<input type="password" class="mono" placeholder="as-…" autocomplete="off" value=${token.secret} onInput=${(e) => { const v = e.target.value; setToken((t) => ({ ...t, secret: v })); }}/></label>
      <div class="set-line"><span class="set-help">令牌仅保存在此电脑上。</span><button class="btn primary" disabled=${sending || !token.id.trim() || !token.secret.trim()} onClick=${sendToken}>${sending ? "正在验证…" : "添加账户"}</button></div></div>`}
    ${waiting && html`<div class="set-item"><div class="set-text"><div class="set-label">等待在浏览器中确认</div>
      <div class="set-help">请在 Modal 页面登录并同意授权，完成后此处自动更新。${c.flow.code && html`确认码：<b class="mono">${c.flow.code}</b>`}</div></div>
      <div class="set-ctl">${c.flow.url && html`<a class="btn primary" href=${c.flow.url} target="_blank" rel="noreferrer">打开登录页面</a>`}
        <button class="btn" onClick=${act(() => api.del("/api/cloud/connect"))}>取消</button></div></div>`}
    ${c.flow.state === "error" && html`<div class="set-item bad-text">${c.flow.error}</div>`}
    ${c.connected && c.ok && c.used != null && html`<div class="set-item stack"><div class="set-line"><span class="set-label">本月用量</span><span class="mono">$${c.used.toFixed(2)}${s.compute.limit ? ` / $${s.compute.limit}` : ""}</span></div>
      ${s.compute.limit > 0 && html`<div class=${"meter" + (c.used >= s.compute.limit ? " full" : "")}><i style=${{ width: Math.min(100, (c.used / s.compute.limit) * 100) + "%" }}></i></div>`}
      <div class="set-help">由 Modal 统计，约有数小时延迟。</div></div>`}
    <${Item} label="每月用量上限（美元）" help="达到上限后不再开始新的云端处理，填 0 表示不限制。如需由 Modal 强制停止，请在其控制台设置支出上限。">
      <${NumberField} min="0" step="5" value=${s.compute.limit} style="width:120px" onChange=${(e) => save({ compute: { limit: Math.max(0, Number(e.target.value) || 0) } })}/><//>
    ${c.connected && html`<${Item} label=${html`云端程序 <${Tag} kind=${state[1]}>${state[0]}<//>`}
      help=${dep.state === "working" ? (dep.first ? "首次准备约需 10 分钟，可关闭此窗口，准备在后台继续。" : "正在更新，通常在 1 分钟内完成。") + (dep.since ? `已等待 ${fmtSpan(Date.now() / 1000 - dep.since)}。` : "") : dep.state === "error" ? dep.error : dep.state === "ready" ? "已部署至此账户，仅在处理时启动显卡并计费。" : "开始云端处理前自动完成。"}>
      ${(dep.state === "error" || dep.state === "missing" || dep.state === "outdated") && html`<button class="btn" onClick=${deploy}>${dep.state === "error" ? "重试" : "立即准备"}</button>`}<//>`}
  </div>`;
}

// where a change of place leaves a voice model that only runs in the cloud: the local one recommended for this computer
const localVoice = (d, sys) => {
  const id = sys?.recommend?.tts || Object.keys(d.tts_models).find((k) => d.tts_models[k].local);
  toast(`${d.tts_models[d.settings.tts.model].name} 仅可在云端运行，配音模型已改为 ${d.tts_models[id].name}`);
  return { tts: { model: id } };
};

function Place({ d, s, save, sys }) {
  const [c, load] = useCloud();
  const cloud = s.compute.where === "cloud";
  const g = sys?.gpu;
  const place = async (where) => { await save({ compute: { where }, ...(where === "local" && cloudOnly(d) ? localVoice(d, sys) : {}) }); load(); };
  return html`<${Section} title="处理位置" help="对全部模型生效，更改后应用于之后开始的处理。">
    <div class="choice-grid two" role="radiogroup" aria-label="处理位置">
      <${Choice} on=${!cloud} name="本机" onPick=${() => place("local")}>全部模型在此电脑上运行，免费，音频不离开本机。处理时显卡满载，机身温度与风扇噪声会升高。${g && html`<span class="choice-meta">${g.cuda ? `${g.name}，${g.total_gb} GB 显存` : "未检测到 NVIDIA 显卡"}</span>`}<//>
      <${Choice} on=${cloud} name="云端" onPick=${() => place("cloud")}>全部模型在 Modal 的云端显卡上运行，包括翻译、语音识别与配音，速度较快，并可使用更大的模型。需要联网，音频与台词将上传至你的 Modal 账户。<span class="choice-meta">每月赠送 30 美元额度</span><//>
    </div>
    ${cloud && html`<${Account} c=${c} load=${load} s=${s} save=${save}/>
    <p class="set-help">本机仅负责读取视频、合成音轨与导出。原视频不会上传，仅发送声音、台词和用于检测人物的低清画面。</p>`}<//>`;
}

const LANG = { en: "英语", zh: "中文", ja: "日语", ko: "韩语", fr: "法语", de: "德语", es: "西班牙语", it: "意大利语", pt: "葡萄牙语", ru: "俄语" };

function Voice({ d, s, save, sys }) {
  const inCloud = s.compute.where === "cloud";
  const all = Object.entries(d.tts_models), here = all.filter(([, m]) => m.local || inCloud), away = all.filter(([, m]) => !m.local && !inCloud);
  return html`<${Section} title="配音" help="以角色的声音生成译文配音。更换模型后，新生成的配音使用新模型，已有配音保留。">
    <div class="choice-grid one" role="radiogroup" aria-label="配音模型">${here.map(([id, m]) => html`
      <${Choice} key=${id} on=${s.tts.model === id} name=${m.name} onPick=${() => save({ tts: { model: id } })} class="model"
        tags=${!inCloud && sys?.recommend?.tts === id && html`<${Tag} kind="ok">推荐<//>`}>
        ${m.summary}${m.note && html`<span class="choice-note">${m.note}</span>`}
        <span class="facts">
          ${m.measured && html`<span><b>${Math.round(m.measured.similarity * 100)}%</b>声线相似度</span><span><b>${Math.round(m.measured.wer * 100)}%</b>误读率</span><span><b>${m.measured.pace.toFixed(2)}</b>时长比</span>`}
          ${m.vram && !inCloud && html`<span><b>${m.vram} GB</b>所需显存</span>`}<span><b>${m.langs.length} 种</b>配音语言</span></span>
        <span class="choice-meta">${m.langs.map((l) => LANG[l]).join("、")}。许可：${m.license}。</span><//>`)}</div>
    ${away.length > 0 && html`<p class="set-help">处理位置为云端时，还可选用 ${away.map(([, m]) => m.name).join("、")}。</p>`}
    <p class="set-help">声线相似度、误读率与时长比以 14 句日译英动画台词测得，仅供参考。时长比为配音时长与原句时长之比，1.00 表示等长。</p><//>`;
}

function Llm({ d, s, save }) {
  const [test, setTest] = useState(null);
  const cloud = s.compute.where === "cloud", api_ = s.llm.via === "api";
  const preset = (k) => { const p = d.llm_presets[k]; setTest(null); save({ llm: { provider: k, ...(p.base_url ? { base_url: p.base_url } : {}), ...(p.model ? { model: p.model } : {}) } }); };
  const run = async () => {
    setTest({ busy: true });
    try { await save({}); setTest(await api.post("/api/settings/test-llm")); } catch (e) { setTest({ ok: false, error: e.message }); }
  };
  const field = (k) => (v) => { setTest(null); save({ llm: { [k]: v } }); };
  const via = (v) => { const k = v === "api" ? "deepseek" : "ollama", p = d.llm_presets[k]; setTest(null);
    save({ llm: { via: v, ...((s.llm.provider === "ollama") === (v === "api") ? { provider: k, base_url: p.base_url, model: p.model } : {}) } }); };
  const useCloudModel = (id) => { setTest(null); save({ llm: { via: "auto", cloud: id } }); };
  return html`<${Section} title="翻译与剧本分析" help="通读剧本、判断每句的情绪与表达方式，并翻译台词。">
    <div class="choice-grid one" role="radiogroup" aria-label="翻译与剧本分析模型">
      ${cloud ? Object.entries(d.llm_models).map(([id, m]) => html`<${Choice} key=${id} on=${!api_ && s.llm.cloud === id} name=${m.name} onPick=${() => useCloudModel(id)} class="model">
          ${m.summary}<span class="choice-meta">许可：${m.license}。</span><//>`)
        : html`<${Choice} on=${!api_} name="Ollama" onPick=${() => via("auto")} class="model">使用此电脑上 Ollama 中的模型。翻译质量取决于所选模型的大小。<//>`}
      <${Choice} on=${api_} name="API 服务" onPick=${() => via("api")} class="model" tags=${html`<${Tag}>需要 API Key<//>`}>使用 DeepSeek、OpenAI 等付费服务，费用由服务方按 token 收取。<//>
    </div>
    <div class="set-group form">
      ${api_ && html`<${Item} label="服务"><${Select} value=${s.llm.provider} onChange=${(e) => preset(e.target.value)}>${Object.entries(d.llm_presets).filter(([k]) => k !== "ollama").map(([k, p]) => html`<option value=${k} disabled=${k === "dubduo"}>${p.label}</option>`)}<//><//>`}
      ${(api_ || !cloud) && html`
      <${Item} label="接口地址"><${Text} label="接口地址" value=${s.llm.base_url} onSave=${field("base_url")}/><//>
      <${Item} label="模型名称" help=${!api_ && "名称以 -cloud 结尾的模型由 Ollama 的云端服务运行，需要联网。"}><${Text} label="模型名称" value=${s.llm.model} onSave=${field("model")}/><//>
`}
      ${api_ && html`<${Item} label="API Key" help="仅保存在本机。"><${Text} label="API Key" type="password" value=${s.llm.api_key} placeholder="sk-…" onSave=${field("api_key")}/><//>`}
      <${Item} label="连接测试" help=${test && !test.busy ? html`<span class=${test.ok ? "ok-text" : "bad-text"}>${test.ok ? "连接正常，模型可用。" : "连接失败：" + test.error}</span>` : cloud && !api_ ? "发送一句示例台词，首次启动需数分钟。" : "发送一句示例台词，检查上述设置是否可用。"}>
        ${test?.busy ? html`<${Wait} kind="test_llm" label="正在测试"/>` : html`<button class="btn" onClick=${run}>测试连接</button>`}<//>
    </div><//>`;
}

const Asr = ({ s, save }) => html`<${Section} title="语音识别" help="识别原声台词，并回听配音以检查误读。"><div class="set-group form">
    <${Item} label="日语识别模型" help="默认为 litagin/anime-whisper，以动画与游戏台词训练，识别喊叫、喘息和口癖的准确率高于通用 Whisper。"><${Text} label="日语识别模型" value=${s.asr.model} onSave=${(v) => save({ asr: { model: v || "litagin/anime-whisper" } })}/><//>
    <${Item} label="其他语言识别模型" help="支持约 100 种语言，也用于自动判断视频的语言。large-v3 通常更准确，耗时更长。">
      <${Select} title="其他语言识别模型" value=${s.asr.multi} onChange=${(e) => save({ asr: { multi: e.target.value } })}>
        <option value="openai/whisper-large-v3-turbo">whisper-large-v3-turbo</option><option value="openai/whisper-large-v3">whisper-large-v3</option><//><//>
  </div><//>
  <${Section} title="人声分离" help="从原声中分离人声与背景音乐。"><div class="set-group form">
    <${Item} label="分离精度" help="使用 BS-RoFormer 模型。精细模式对每段声音重复计算更多次并取平均，耗时约为标准的 2 倍。"><${Segments} label="分离精度" value=${s.separator.overlap >= 4 ? 4 : 2}
      options=${[{ id: 2, label: "标准" }, { id: 4, label: "精细" }]} onChange=${(v) => save({ separator: { overlap: v } })}/><//></div><//>`;

const Models = (x) => html`<${Place} ...${x}/><${Llm} ...${x}/><${Voice} ...${x}/><${Asr} ...${x}/>`;

// ======================================================================= 导出与下载

const Output = ({ s, save }) => html`
  <${Section} title="导出"><div class="set-group">
    <${Item} label="AI 水印" help="在配音中嵌入人耳不可闻的水印（Meta AudioSeal），用于识别 AI 生成的声音。"><${Switch} label="AI 水印" checked=${s.watermark} onChange=${(v) => save({ watermark: v })}/><//>
  </div><//>
  <${Section} title="链接下载"><div class="set-group">
    <${Item} label="导出后删除原视频" help="仅适用于从链接下载的视频。导出的 MKV 已包含原画面和原声；再次导出或重新处理时，会从原链接重新下载。"><${Switch} label="导出后删除原视频" checked=${s.download_cleanup} onChange=${(v) => save({ download_cleanup: v })}/><//>
  </div><//>`;

// ======================================================================= 存储空间

// ======================================================================= 用量 (dubduo/usage.py)

const fmtTokens = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));
const fmtUsd = (n) => (n === 0 ? "—" : n < 0.01 ? "< $0.01" : `$${n.toFixed(2)}`);
const GROUPS = [{ id: "kind", label: "任务" }, { id: "step", label: "步骤" }, { id: "name", label: "视频" }, { id: "model", label: "模型" }];
const PERIODS = [{ id: "30", label: "近 30 天" }, { id: "all", label: "全部" }];
const sum = (list, f) => list.reduce((n, x) => n + f(x), 0);

function Usage() {
  const [d, setD] = useState(null), [cloud, setCloud] = useState(null), [failed, setFailed] = useState("");
  const [by, setBy] = useState("kind"), [period, setPeriod] = useState("30"), [more, setMore] = useState(false);
  useEffect(() => { api.get("/api/usage").then(setD).catch((e) => setFailed(e.message)); api.get("/api/cloud").then(setCloud).catch(() => {}); }, []);
  if (!d) return html`<p class="set-help">${failed ? `无法读取用量记录：${failed}` : "正在统计…"}</p>`;
  const since = period === "all" ? 0 : Date.now() / 1000 - 30 * 86400;
  const rows = d.rows.filter((r) => r.at >= since);
  // one entry per model and step (or card) of a task, then added up by what the user asked for
  const parts = rows.flatMap((r) => [...r.llm.map((u) => ({ r, step: u.step, model: u.model || "未记录", in: u.prompt, out: u.completion, calls: u.calls, sec: 0, usd: 0 })),
    ...r.cloud.map((u) => ({ r, step: u.step, model: `云端显卡 ${u.gpu}`, in: 0, out: 0, calls: 0, sec: u.seconds, usd: u.usd }))]);
  const label = { kind: (p) => d.tasks[p.r.kind] || p.r.kind, step: (p) => d.tasks[p.step || p.r.kind] || p.r.kind, name: (p) => p.r.name || "不属于任何视频", model: (p) => p.model }[by];
  const groups = Object.values(parts.reduce((m, p) => {
    const k = label(p), g = m[k] || (m[k] = { k, in: 0, out: 0, sec: 0, usd: 0, tasks: new Set() });
    g.in += p.in; g.out += p.out; g.sec += p.sec; g.usd += p.usd; g.tasks.add(p.r);
    return m;
  }, {})).sort((a, b) => b.in + b.out - a.in - a.out || b.usd - a.usd);
  const tokens = sum(parts, (p) => p.in + p.out), usd = sum(parts, (p) => p.usd);
  const recent = [...rows].reverse().filter((r) => r.kind !== "earlier");
  return html`
    <${Section} title="合计"><div class="set-group">
      <div class="set-item"><div class="set-text"><div class="set-label">统计范围</div></div><div class="set-ctl"><${Segments} label="统计范围" value=${period} options=${PERIODS} onChange=${setPeriod}/></div></div>
      <${Item} label="语言模型" help=${`共调用 ${sum(parts, (p) => p.calls)} 次，输入 ${fmtTokens(sum(parts, (p) => p.in))}，输出 ${fmtTokens(sum(parts, (p) => p.out))}。`}><span class="mono">${fmtTokens(tokens)} token</span><//>
      <${Item} label="云端显卡" help=${`共使用 ${fmtSpan(sum(parts, (p) => p.sec)) || "0 秒"}。按显卡单价估算，未计处理器、内存与流量（约占一成）。`}><span class="mono">${usd ? fmtUsd(usd) : "$0"}</span><//>
      ${cloud?.connected && cloud.ok && cloud.used != null && html`<${Item} label="Modal 账户本月实际用量" help=${`每月免费额度为 $${cloud.credit}。`}><span class="mono">$${cloud.used.toFixed(2)}</span><//>`}
    </div><//>
    <${Section} title="用量分布">
      <div class="set-line"><${Segments} label="分类方式" value=${by} options=${GROUPS} onChange=${setBy}/><a class="btn" href="/api/usage.csv" download="dubduo-usage.csv">导出 CSV</a></div>
      ${groups.length ? html`<div class="use-scroll"><table class="use-table"><thead><tr><th>${GROUPS.find((g) => g.id === by).label}</th><th>次数</th><th>输入 token</th><th>输出 token</th><th>显卡时长</th><th>估算费用</th></tr></thead>
        <tbody>${groups.map((g) => html`<tr key=${g.k}><td>${g.k}</td><td>${g.tasks.size}</td><td>${g.in ? fmtTokens(g.in) : "—"}</td><td>${g.out ? fmtTokens(g.out) : "—"}</td><td>${g.sec ? fmtSpan(g.sec) : "—"}</td><td>${fmtUsd(g.usd)}</td></tr>`)}</tbody></table></div>`
      : html`<p class="set-help">此范围内暂无记录。</p>`}<//>
    ${recent.length > 0 && html`<${Section} title="任务记录"><div class="use-scroll"><table class="use-table"><thead><tr><th>任务</th><th>开始时间</th><th>用时</th><th>token</th><th>估算费用</th></tr></thead>
      <tbody>${recent.slice(0, more ? 500 : 10).map((r) => html`<tr><td>${d.tasks[r.kind] || r.kind}${r.status !== "done" && html` <${Tag} kind=${r.status === "error" ? "bad" : "warn"}>${d.status[r.status]}<//>`}<div class="set-help">${r.name}</div></td>
        <td>${fmtWhen(r.at)}</td><td>${fmtSpan(r.seconds)}</td><td>${r.llm.length ? fmtTokens(sum(r.llm, (u) => u.prompt + u.completion)) : "—"}</td><td>${fmtUsd(sum(r.cloud, (u) => u.usd))}</td></tr>`)}</tbody></table></div>
      ${recent.length > 10 && !more && html`<div><button class="btn" onClick=${() => setMore(true)}>显示全部 ${Math.min(recent.length, 500)} 条</button></div>`}<//>`}`;
}

const USE = { in_use: ["使用中", "ok"], optional: ["可选", "blue"], unused: ["不再使用", "warn"] };

function Storage({ d, s, save, reload }) {
  const [u, setU] = useState(null);
  const [busy, setBusy] = useState("");
  const load = () => api.get("/api/storage").then(setU).catch((e) => toast(e.message, true));
  useEffect(() => { load(); }, []);
  const tidy = async () => {
    setBusy("tidy");
    try { const r = await api.post("/api/storage/tidy"); toast(r.freed > 2 ** 20 ? `已释放 ${fmtSize(r.freed)}` : "暂无可清理的文件"); load(); } catch (e) { toast(e.message, true); }
    setBusy("");
  };
  const del = async (m) => {
    if (!(await ask(`删除模型 ${m.id}（${fmtSize(m.size)}）？${m.use === "optional" ? "再次选用时将重新下载。" : ""}`, { ok: "删除", danger: true }))) return;
    try { const r = await api.del(`/api/models/${m.id}`); toast(`已释放 ${fmtSize(r.freed)}`); load(); } catch (e) { toast(e.message, true); }
  };
  const move = async () => {
    const to = native() ? await native().pick_folder(d.data_dir) : await askText("请输入新的数据文件夹路径", d.data_dir);
    if (!to || to === d.data_dir) return;
    if (!(await ask(`将数据文件夹改为 ${to}？现有的全部项目会一并移动，移动到其他磁盘可能需要数分钟。`, { ok: "移动" }))) return;
    setBusy("move");
    try { await api.put("/api/settings", { data_dir: to }); toast("数据文件夹已移动"); } catch (e) { toast(e.message, true); }
    await reload(); load(); setBusy("");
  };
  const models = u ? u.models.reduce((n, m) => n + m.size, 0) : 0;
  const parts = u ? [["各集工作文件", u.episodes, "a"], ["导出的视频", u.exports, "b"], ["下载的视频", u.downloads, "c"], ["模型", models, "d"]] : [];
  const own = parts.reduce((n, p) => n + p[1], 0);
  return html`
    <${Section} title="占用情况">
      ${!u ? html`<p class="set-help">正在统计…</p>` : html`<div class="set-group"><div class="set-item stack">
        <div class="set-line"><span class="set-label">DubDuo 共占用 ${fmtSize(own)}</span><span class="set-help">所在磁盘剩余 ${fmtSize(u.free)}</span></div>
        <div class="usage" role="img" aria-label=${parts.map((p) => `${p[0]} ${fmtSize(p[1])}`).join("，")}>${parts.filter((p) => p[1] > 0).map((p) => html`<i class=${"use-" + p[2]} style=${{ flexGrow: p[1] }}></i>`)}</div>
        <div class="usage-legend">${parts.map((p) => html`<span><i class=${"use-" + p[2]}></i>${p[0]}<b>${fmtSize(p[1])}</b></span>`)}</div></div>
        <${Item} label="中间文件" help="处理完成后与程序启动时自动清理。"><button class="btn" disabled=${!!busy} onClick=${tidy}>${busy === "tidy" ? "正在清理…" : "立即清理"}</button><//></div>`}<//>
    <${Section} title="数据文件夹" help="每个项目在此有一个子文件夹，存放各集的工作文件、导出的视频和下载的视频。"><div class="set-group"><div class="set-item">
      <div class="set-text path">${d.data_dir}</div><div class="set-ctl">${native() && html`<button class="btn" onClick=${() => native().reveal(d.data_dir)}>打开</button>`}<button class="btn" disabled=${!!busy} onClick=${move}>${busy === "move" ? "正在移动…" : "更改位置"}</button></div></div></div><//>
    <${Section} title="已下载的模型"><div class="set-group">
      <${Item} label="下载源" help="模型在首次使用时自动下载。更改后需重启 DubDuo。"><${Select} value=${s.hf_endpoint} onChange=${(e) => save({ hf_endpoint: e.target.value })}>
        <option value="">Hugging Face 官方</option><option value="https://hf-mirror.com">hf-mirror.com（国内镜像）</option><//><//>
      ${u?.models.map((m) => html`<div class="set-item model-row" key=${m.id}><span class="path" title=${m.id}>${m.id}</span><${Tag} kind=${USE[m.use][1]}>${USE[m.use][0]}<//><span class="mono size">${fmtSize(m.size)}</span>
        <button class="icon-btn" disabled=${m.use === "in_use"} aria-label=${`删除 ${m.id}`} title=${m.use === "in_use" ? "当前设置正在使用此模型，不能删除" : "删除此模型"} onClick=${() => del(m)}><${Icon} name="trash"/></button></div>`)}
    </div><//>`;
}

// ======================================================================= 关于

function About() {
  const [v, setV] = useState(null), [sys, setSys] = useState(null);
  useEffect(() => { api.get("/api/system?full=1").then(setSys).catch((e) => toast(e.message, true)); api.get("/api/version").then(setV).catch(() => {}); }, []);
  if (!sys) return html`<p class="set-help">正在检测…</p>`;
  const g = sys.gpu;
  return html`
    <${Section} title="此电脑"><div class="set-group">
      <${Item} label="显卡" help=${sys.recommend.text}><span>${g.cuda ? g.name : html`<${Tag} kind="warn">未检测到 NVIDIA 显卡<//>`}</span><//>
      ${g.cuda && html`<${Item} label="可用显存"><span>${g.free_gb} GB</span><//>`}
      <${Item} label="视频组件" help="FFmpeg，用于读取、合成和导出视频。"><${Tag} kind=${sys.ffmpeg ? "ok" : "bad"}>${sys.ffmpeg ? "正常" : "未安装"}<//><//>
      <${Item} label="显卡视频编码" help="导出 MP4 时使用显卡编码，速度较快。"><${Tag} kind=${sys.nvenc ? "ok" : ""}>${sys.nvenc ? "可用" : "不可用"}<//><//>
    </div><//>
    <${Section} title="版本"><div class="set-group"><${Item} label="DubDuo"><span>${sys.version}（${sys.build}）</span><//></div>
      ${v?.changes?.length > 0 && html`<details><summary>查看处理流程的更新记录</summary><div class="changes-list">${v.changes.map((c) => html`<div><b>版本 ${c.version}</b><ul>${c.notes.map((n) => html`<li>${n}</li>`)}</ul></div>`)}</div></details>`}<//>`;
}

// ======================================================================= the window

const merge = (a, b) => { const o = { ...a }; for (const [k, v] of Object.entries(b)) o[k] = v && typeof v === "object" && !Array.isArray(v) ? merge(o[k] || {}, v) : v; return o; };

export function Settings({ page: first = "look", onClose }) {
  const [page, setPage] = useState(PAGES.some((p) => p.id === first) ? first : "look");
  const [d, setD] = useState(null);
  const [sys, setSys] = useState(null);
  const queue = useRef(Promise.resolve());
  const reload = () => api.get("/api/settings").then(setD).catch((e) => toast(e.message, true));
  useEffect(() => { reload(); api.system().then(setSys).catch(() => {}); }, []);
  // shown at once, stored one after another; if storing fails the page shows what is stored
  const save = (part) => {
    if (Object.keys(part).length) {
      setD((x) => ({ ...x, settings: merge(x.settings, part) }));
      queue.current = queue.current.then(() => api.put("/api/settings", part)).then(() => dispatchEvent(new CustomEvent("dubduo-settings", { detail: part })), (e) => { toast("设置未能保存：" + e.message, true); return reload(); });
    }
    return queue.current;
  };
  const Page = { look: Look, models: Models, output: Output, usage: Usage, storage: Storage, about: About }[page];
  // a field still being edited is saved by leaving it
  const close = () => { document.activeElement?.blur?.(); queue.current.then(onClose); };
  return html`<${PagedDialog} title="设置" pages=${PAGES} page=${page} onPage=${setPage} onClose=${close}>
    ${d ? html`<${Page} key=${page} d=${d} s=${d.settings} save=${save} sys=${sys} reload=${reload}/>` : ""}<//>`;
}
