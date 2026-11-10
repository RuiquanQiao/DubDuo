// Entry: top bar and routing between the home page and the editor.
import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { api, sysNow } from "./api.js";
import { Logo, Toast, Dialogs, Tooltips, crumbBus, html } from "./ui.js";
import { Home } from "./home.js";
import { Settings } from "./settings.js";
import { Editor } from "./editor.js";

// ======================================================================= App

// the editor tells the top bar where we are: 项目 › 集
function App() {
  const [route, setRoute] = useState(location.hash.slice(1));
  const [crumb, _setCrumb] = useState(null);
  crumbBus.set = _setCrumb;
  useEffect(() => _setCrumb(null), [route]);
  useEffect(() => {
    const on = () => setRoute(location.hash.slice(1));
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const [showSettings, setShowSettings] = useState(false);
  const [closed, setClosed] = useState(0); // the home page reloads after the settings window closes (the data folder may have moved), not when it opens
  const pid = route.startsWith("p/") ? decodeURIComponent(route.slice(2)) : null;
  return html`
    <div class="top">
      <div class="logo" onClick=${() => (location.hash = "")}><${Logo}/> DubDuo</div>
      <div class="crumb">${!pid ? html`保留原声的 AI 配音工作室` : crumb ? html`/ <a href="#" title="返回项目列表">${crumb.project}</a> / <b title=${crumb.full || crumb.name}>${crumb.episode && `${crumb.episode}　`}${crumb.name}</b>` : ""}</div>
      <div class="grow"></div>
      <${SystemBadge}/>
      <button class="btn ghost" onClick=${() => setShowSettings(true)}>设置</button>
    </div>
    ${pid ? html`<${Editor} pid=${pid} key=${pid}/>` : html`<div class="page"><${Home} openSettings=${() => setShowSettings(true)} key=${closed}/></div>`}
    ${showSettings && html`<${Settings} onClose=${() => { setShowSettings(false); setClosed((n) => n + 1); }}/>`}
    <${Toast}/>
    <${Dialogs}/>
    <${Tooltips}/>
  `;
}

function SystemBadge() {
  const [s, set] = useState(sysNow);
  useEffect(() => { api.system().then(set).catch(() => {}); }, []);
  if (!s) return null;
  const g = s.gpu;
  return html`<span class="pill ${g.cuda ? "ok" : "warn"}" title=${g.cuda ? `${g.name}，可用显存 ${g.free_gb} / ${g.total_gb} GB` : "未检测到 NVIDIA 显卡。本地模型运行较慢，建议在设置中改用 API。"}>
    ${g.cuda ? `GPU ${g.total_gb} GB` : "CPU 模式"}</span>`;
}


render(html`<${App}/>`, document.getElementById("app"));
