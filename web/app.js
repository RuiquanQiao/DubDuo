// Entry: top bar and routing between the home page and the editor.
import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { Logo, Toast, Dialogs, Tooltips, crumbBus, html, IconButton } from "./ui.js";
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
  const [settings, setSettings] = useState(null); // the page it is open at
  const [closed, setClosed] = useState(0); // the home page reloads after the settings window closes (the data folder may have moved), not when it opens
  useEffect(() => { // Ctrl+, opens the settings, as in most desktop programs
    const on = (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "," && !document.querySelector(".scrim")) { e.preventDefault(); setSettings("look"); } };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, []);
  const pid = route.startsWith("p/") ? decodeURIComponent(route.slice(2)) : null;
  return html`
    <div class="top">
      <div class="logo" onClick=${() => (location.hash = "")}><${Logo}/> DubDuo</div>
      <div class="crumb">${!pid ? html`保留原声的 AI 配音工作室` : crumb ? html`/ <a href="#" title="返回项目列表">${crumb.project}</a> / <b title=${crumb.full || crumb.name}>${crumb.episode && `${crumb.episode}　`}${crumb.name}</b>` : ""}</div>
      <div class="grow"></div>
      <${IconButton} icon="gear" label="设置（Ctrl+,）" class="settings-btn" onClick=${() => setSettings("look")}/>
    </div>
    ${pid ? html`<${Editor} pid=${pid} key=${pid} openSettings=${setSettings}/>` : html`<div class="page"><${Home} openSettings=${(page) => setSettings(page || "look")} key=${closed}/></div>`}
    ${settings && html`<${Settings} page=${settings} onClose=${() => { setSettings(null); setClosed((n) => n + 1); }}/>`}
    <${Toast}/>
    <${Dialogs}/>
    <${Tooltips}/>
  `;
}

render(html`<${App}/>`, document.getElementById("app"));
