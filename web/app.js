// Entry: top bar and routing between the home page and the editor.
import { render } from "preact";
import { useEffect, useState } from "preact/hooks";
import { ApiError, api, isSaving } from "./api.js";
import { Logo, Toast, Dialogs, Tooltips, crumbBus, html, IconButton, toast, ask, native } from "./ui.js";
import { Home } from "./home.js";
import { Settings } from "./settings.js";
import { Editor } from "./editor.js";

// a request that failed and that nothing on the page answers for: said, instead of a button that seems to do nothing
addEventListener("unhandledrejection", (e) => { if (e.reason instanceof ApiError) { e.preventDefault(); toast(e.reason.message, true); } });

// The window is about to close (dubduo/app.py asks): what is being typed is stored first, and work under way is not cut off
// by an accidental press. Answers with native().quit().
let leaving = false;
window.__closing = async () => {
  if (leaving) return;
  leaving = true;
  try {
    document.activeElement?.blur?.();
    for (let i = 0; i < 30 && (i < 2 || isSaving()); i++) await new Promise((r) => setTimeout(r, 50));
    const b = await api.get("/api/busy").catch(() => ({}));
    const what = [b.jobs && `${b.name ? `「${b.name}」` : ""}正在处理${b.jobs > 1 ? `，另有 ${b.jobs - 1} 项任务` : ""}`, b.downloads && "视频正在下载"].filter(Boolean).join("，");
    if (what && !(await ask(`${what}。关闭 DubDuo 将中断${b.jobs ? "处理。已完成的部分会保留，下次打开后可继续处理。" : "下载。"}`, { ok: "关闭", no: "取消", danger: true }))) return;
    native()?.quit?.();
  } finally { leaving = false; }
};

// ======================================================================= App

// the editor tells the top bar where we are: 项目 › 集
function App() {
  const [route, setRoute] = useState(location.hash.slice(1));
  const [crumb, _setCrumb] = useState(null);
  crumbBus.set = _setCrumb;
  useEffect(() => { if (!route.startsWith("s/")) _setCrumb(null); }, [route]); // a project page has named itself by then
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
  const sid = route.startsWith("s/") ? decodeURIComponent(route.slice(2)) : null; // one project and its episodes
  return html`
    <div class="top">
      <div class="logo" title="全部项目" role="link" tabindex="0" onClick=${() => (location.hash = "")} onKeyDown=${(e) => e.key === "Enter" && (location.hash = "")}><${Logo}/> DubDuo</div>
      <div class="crumb">${!pid && !sid ? html`保留原声的 AI 配音工作室` : sid ? html`/ <a href="#" title="全部项目">项目</a> / <b>${crumb?.project}</b>`
        : crumb ? html`/ <a href=${"#s/" + encodeURIComponent(crumb.sid)} title="返回项目">${crumb.project}</a> / <b title=${crumb.full || crumb.name}>${crumb.episode && !crumb.name.startsWith(crumb.episode) && `${crumb.episode}　`}${crumb.name}</b>` : ""}</div>
      <div class="grow"></div>
      <${IconButton} icon="gear" label="设置（Ctrl+,）" class="settings-btn" onClick=${() => setSettings("look")}/>
    </div>
    ${pid ? html`<${Editor} pid=${pid} key=${pid} openSettings=${setSettings}/>` : html`<div class="page"><${Home} sid=${sid} openSettings=${(page) => setSettings(page || "look")} key=${closed}/></div>`}
    ${settings && html`<${Settings} page=${settings} onClose=${() => { setSettings(null); setClosed((n) => n + 1); }}/>`}
    <${Toast}/>
    <${Dialogs}/>
    <${Tooltips}/>
  `;
}

render(html`<${App}/>`, document.getElementById("app"));
