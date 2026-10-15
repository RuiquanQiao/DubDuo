// Layout audit, run inside the page. Returns [[kind, where, detail], ...].
// Generic rules, so new components are covered without writing a test for each:
//   spill      an element sticks out of the visible box (card, button, pill, panel …) it sits in
//   clipped    a box hides overflowing content without a scrollbar or an ellipsis (text cut off)
//   hscroll    an unexpected horizontal scrollbar (only the timeline and file lists may scroll sideways)
//   page       the whole page is wider than the window
//   overlap    two controls (buttons, inputs, pills …) cover each other
//   cramped    a main editor region got too small to use
(() => {
  const TOL = 2;
  const HSCROLL_OK = ".tl-scroll, .fs";              // meant to scroll sideways
  const CLIP_OK = ".clip-strip, .player, .clip-frame, .tl-canvas, .progress, .thumbs, .wave, canvas, .tl-seg";
  const issues = [];
  const seen = new Set();
  const add = (kind, el, detail = "") => {
    const where = describe(el);
    const key = kind + where;
    if (!seen.has(key)) { seen.add(key); issues.push([kind, where, detail]); }
  };
  const describe = (el) => {
    if (!el || !el.tagName) return "";
    const path = [];
    for (let e = el; e && e !== document.body && path.length < 4; e = e.parentElement) {
      const cls = typeof e.className === "string" && e.className.trim() ? "." + e.className.trim().split(/\s+/).slice(0, 2).join(".") : "";
      path.unshift(e.tagName.toLowerCase() + cls);
    }
    const text = (el.innerText || el.value || el.getAttribute("title") || "").trim().replace(/\s+/g, " ").slice(0, 50);
    return path.join(" > ") + (text ? ` "${text}"` : "");
  };
  const css = (el) => getComputedStyle(el);
  const visible = (el) => {
    const d = el.closest("details:not([open])");
    if (d && !el.closest("summary")) return false; // collapsed <details> content still reports a box in Chrome
    const s = css(el);
    if (s.display === "none" || s.visibility === "hidden" || +s.opacity === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const scrolls = (s, axis) => ["auto", "scroll"].includes(axis === "x" ? s.overflowX : s.overflowY);
  const hides = (s) => ["hidden", "clip"].includes(s.overflowX);
  const isFrame = (el) => {
    const s = css(el);
    if (el === document.body || el === document.documentElement) return false;
    const bg = s.backgroundColor;
    const hasBg = bg && bg !== "transparent" && !/rgba\(.*,\s*0\)$/.test(bg);
    return hasBg || parseFloat(s.borderLeftWidth) > 0 || parseFloat(s.borderTopWidth) > 0 || s.overflowX !== "visible" || s.backgroundImage !== "none";
  };

  if (document.documentElement.scrollWidth > innerWidth + TOL)
    issues.push(["page", "document", `${document.documentElement.scrollWidth}px wide in a ${innerWidth}px window`]);

  const all = [...document.querySelectorAll("body *")].filter(visible);
  for (const el of all) {
    const s = css(el);
    if (el.closest(".tl-canvas, svg") && el.tagName !== "DIV") continue;
    // clipped text / content
    if (hides(s) && !scrolls(s, "x") && !["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName) && el.scrollWidth > el.clientWidth + TOL + 2 && s.textOverflow !== "ellipsis" && !el.matches(CLIP_OK) && !el.closest(".tl-canvas"))
      add("clipped", el, `${el.scrollWidth - el.clientWidth}px hidden`);
    // unexpected sideways scrolling
    if (scrolls(s, "x") && el.scrollWidth > el.clientWidth + TOL && !el.matches(HSCROLL_OK) && !["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))
      add("hscroll", el, `${el.scrollWidth - el.clientWidth}px`);
    // spill out of the nearest visible box
    if (["OPTION", "BR"].includes(el.tagName) || s.position === "fixed") continue;
    let frame = el.parentElement;
    while (frame && !isFrame(frame)) frame = frame.parentElement;
    if (!frame || frame === document.body) continue;
    const fs = css(frame);
    if (scrolls(fs, "x") || scrolls(fs, "y") || hides(fs)) continue; // scrolling / clipping containers are judged by the rules above
    if (el.closest(".tl-canvas")) continue;
    const r = el.getBoundingClientRect(), f = frame.getBoundingClientRect();
    const out = Math.max(f.left - r.left, r.right - f.right, f.top - r.top, r.bottom - f.bottom);
    if (out > TOL) add("spill", el, `${Math.round(out)}px outside ${describe(frame).split(" \"")[0].split(" > ").pop()}`);
  }

  // controls covering each other
  // only controls you can actually see: on top at their own centre (not behind a dialog, not scrolled under a header)
  const onTop = (el, r) => { const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return h && (el === h || el.contains(h) || h.contains(el)); };
  const ctrls = all.filter((el) => el.matches("button, a, input, select, textarea, .pill, .emo, .kbd") && !el.closest(".tl-canvas, .clip-strip"))
    .map((el) => [el, el.getBoundingClientRect()])
    .filter(([el, r]) => r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth && onTop(el, r));
  for (let i = 0; i < ctrls.length; i++)
    for (let j = i + 1; j < ctrls.length; j++) {
      const [a, ra] = ctrls[i], [b, rb] = ctrls[j];
      if (a.contains(b) || b.contains(a)) continue;
      const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (w > 3 && h > 3) {
        // only real overlaps on screen: something in a scroll container behind a sticky bar is fine if one is hidden by clipping
        const hit = document.elementFromPoint(Math.max(ra.left, rb.left) + w / 2, Math.max(ra.top, rb.top) + h / 2);
        if (hit && (a.contains(hit) || b.contains(hit))) add("overlap", a, "covers " + describe(b));
      }
    }

  // main regions must stay usable
  const need = { ".inspector": [260, 140], ".list": [300, 160], ".player": [200, 90], ".timeline": [300, 100], ".modal .body": [300, 120] };
  for (const [sel, [w, h]] of Object.entries(need))
    for (const el of document.querySelectorAll(sel)) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < w || r.height < h) add("cramped", el, `${Math.round(r.width)}×${Math.round(r.height)}, needs ≥ ${w}×${h}`);
    }
  return issues;
})();
