// The window controls and the window menu of DubDuo's own title bar. A plain script, not a module: the start-up page
// (dubduo/app.py) carries it inline, and the window can be closed even if the rest of the page fails to load.
// It talks to dubduo/frame/Frame.cs with short strings ("frame:…"); in a browser (Docker) there is no frame and it does nothing.
(() => {
  const host = window.chrome && window.chrome.webview;
  if (!host) return;
  const root = document.documentElement;
  const say = (s) => host.postMessage("frame:" + s);
  root.dataset.frame = "normal"; // or "maximized"

  const icon = (body) => `<svg viewBox="0 0 10 10" aria-hidden="true">${body}</svg>`;
  const ICONS = {
    min: icon('<path data-crisp d="M0 5h10"/>'),
    max: icon('<rect data-crisp x=".5" y=".5" width="9" height="9"/>'),
    restore: icon('<path data-crisp d="M.5 2.5h7v7h-7zM2.5 2.5v-2h7v7h-2"/>'),
    close: icon('<path d="M.3.3l9.4 9.4M9.7.3L.3 9.7"/>'),
  };

  // ---- controls: not tab stops, as in every Windows program (Alt+Space opens the window menu for the keyboard)
  const bar = document.createElement("div");
  bar.className = "win-controls";
  const button = (cls, cmd) => {
    const b = document.createElement("button");
    b.className = "win-btn " + cls;
    b.tabIndex = -1;
    b.addEventListener("mousedown", (e) => e.preventDefault()); // the text field being edited keeps the focus
    b.addEventListener("click", () => say(cmd));
    bar.append(b);
    return b;
  };
  const name = (b, text) => { b.setAttribute("aria-label", text); if (window.__boot && b !== max) b.title = text; }; // maximise shows the snap layouts instead of a tip
  const min = button("min", "min"), max = button("max", "toggle"), close = button("close", "close");
  min.innerHTML = ICONS.min;
  close.innerHTML = ICONS.close;
  name(min, "最小化");
  name(close, "关闭");

  function drawState() {
    const zoomed = root.dataset.frame === "maximized";
    max.innerHTML = zoomed ? ICONS.restore : ICONS.max;
    name(max, zoomed ? "向下还原" : "最大化");
  }
  drawState();
  document.body.append(bar);

  // Windows 11 shows the snap layouts only over a native maximise button: Frame.cs lays an invisible one exactly here
  let sent = "";
  function measure() {
    const r = max.getBoundingClientRect(), k = devicePixelRatio, px = (v) => Math.round(v * k);
    root.style.setProperty("--win-line", Math.max(1, Math.round(k)) / k + "px"); // whole device pixels: sharp at 125 % and 150 %
    const s = `button:${px(root.clientWidth - r.right)},${px(r.top)},${px(r.width)},${px(r.height)}`;
    if (s !== sent) { sent = s; say(s); }
  }
  addEventListener("resize", measure);
  measure();

  // ---- window menu: right click on the bar, Alt+Space
  let menu = null, before = null;
  function closeMenu(refocus = true) {
    if (!menu) return;
    menu.remove();
    menu = null;
    if (refocus && before && before.isConnected) before.focus();
  }
  function openMenu(x, y) {
    closeMenu(false);
    const zoomed = root.dataset.frame === "maximized";
    const items = [["还原", "toggle", ICONS.restore, zoomed], ["移动", "move", "", !zoomed], ["大小", "size", "", !zoomed],
      ["最小化", "min", ICONS.min, true], ["最大化", "toggle", ICONS.max, !zoomed], null, ["关闭", "close", ICONS.close, true, "Alt+F4"]];
    before = document.activeElement;
    menu = document.createElement("div");
    menu.className = "win-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-label", "窗口菜单");
    for (const it of items) {
      if (!it) { menu.append(document.createElement("hr")); continue; }
      const [text, cmd, svg, on, key] = it, b = document.createElement("button");
      b.setAttribute("role", "menuitem");
      b.disabled = !on;
      b.innerHTML = `<span>${svg}</span><span>${text}</span>${key ? `<kbd>${key}</kbd>` : ""}`;
      b.addEventListener("pointermove", () => b.focus());
      b.addEventListener("click", () => { closeMenu(); say(cmd); });
      menu.append(b);
    }
    document.body.append(menu);
    const r = menu.getBoundingClientRect();
    menu.style.left = Math.max(4, Math.min(x, innerWidth - r.width - 4)) + "px";
    menu.style.top = Math.max(4, Math.min(y, innerHeight - r.height - 4)) + "px";
    menu.querySelector("button:enabled").focus();
  }
  addEventListener("keydown", (e) => {
    if (e.altKey && e.code === "Space") { e.preventDefault(); e.stopPropagation(); openMenu(8, bar.offsetHeight); return; }
    if (e.altKey && e.key === "F4") { e.preventDefault(); say("close"); return; } // the browser does not always hand it to the window
    if (!menu) return;
    const all = [...menu.querySelectorAll("button:enabled")], i = all.indexOf(document.activeElement);
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: all.length - 1 }[e.key];
    e.stopPropagation(); // the editor's shortcuts are not for the menu
    if (to != null) all[(to + all.length) % all.length].focus();
    else if (e.key === "Escape" || e.key === "Tab") closeMenu();
    else return; // Enter and Space press the button
    e.preventDefault();
  }, true);
  addEventListener("pointerdown", (e) => { if (menu && !menu.contains(e.target)) closeMenu(false); }, true);
  addEventListener("blur", () => closeMenu(false));

  // ---- full screen: the page fills the browser by itself, the window has to be told to fill the screen
  document.addEventListener("fullscreenchange", () => {
    const on = !!document.fullscreenElement;
    root.toggleAttribute("data-full", on);
    closeMenu(false);
    say("full:" + (on ? 1 : 0));
    if (!on) requestAnimationFrame(measure);
  });

  // ---- from the window
  host.addEventListener("message", ({ data }) => {
    if (typeof data !== "string" || !data.startsWith("frame:")) return;
    const s = data.slice(6);
    if (s === "maximized" || s === "normal") { root.dataset.frame = s; drawState(); measure(); }
    else if (s === "active") delete root.dataset.windowIdle;
    else if (s === "inactive") root.dataset.windowIdle = "";
    else if (s.startsWith("max:")) { max.classList.toggle("hover", s === "max:hover"); max.classList.toggle("press", s === "max:press"); }
    else if (s === "menu") openMenu(8, bar.offsetHeight);
    else if (s.startsWith("menu:")) { const [x, y] = s.slice(5).split(",").map(Number); openMenu(x / devicePixelRatio, y / devicePixelRatio); }
    else if (s === "grab") { // the bar was pressed to move the window: the page gets no click there, so close what a click would close
      closeMenu(false);
      for (const t of ["pointerdown", "mousedown"]) document.body.dispatchEvent(new MouseEvent(t, { bubbles: true }));
    }
  });
  say("hello");
})();
