// Layout audit, run inside the page. Returns [[kind, where, detail], ...].
// Generic rules, so new components are covered without writing a test for each:
//   spill      an element sticks out of the visible box (card, button, pill, panel …) it sits in
//   clipped    a box hides overflowing content without a scrollbar or an ellipsis (text cut off)
//   hscroll    an unexpected horizontal scrollbar (only the timeline and file lists may scroll sideways)
//   page       the whole page is wider than the window
//   overlap    two controls (buttons, inputs, pills …) cover each other
//   cramped    a main editor region got too small to use
//   float-scrollbar  a page-wide scroll area's scrollbar is not at the edge of its region
//   resized    a box with a fixed width / height in CSS is drawn at another size (a shared class name, a min-height …)
//   bare       a value the template let through: a lone 0, NaN, undefined, [object Object]
//   uneven     framed controls standing in one row (button, field, list, segments) differ in height or are not on one line
//   names      the names of fields standing side by side are not on one line
//   ragged     repeated rows: the same control starts at a different place in each
//   oval       a border-radius: 50% circle drawn with unequal sides
(() => {
  const TOL = 2;
  const HSCROLL_OK = ".tl-scroll, .fs";              // meant to scroll sideways
  const FLOATS = ".layer, .banner .changes, .menu-root";               // popups drawn over the page
  const CLIP_OK =".clip-strip, .player, .clip-frame, .tl-canvas, .progress, .thumbs, .wave, canvas, .tl-seg";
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
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (texts.nextNode()) {
    const t = texts.currentNode, el = t.parentElement, s = t.data.trim();
    if (!s || !el.checkVisibility() || el.closest("script, style, textarea")) continue;
    const alone = [...el.childNodes].every((n) => n === t || n.nodeType !== 3 || !n.data.trim());
    if (/^(NaN|undefined|null|\[object Object\])$/.test(s) || (s === "0" && alone && el.children.length)) add("bare", el, `"${s}"`);
  }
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
    // a scroll area narrower than the region it sits in: its scrollbar floats in the middle of the window
    // (2026-10-17: the home page scrolled its centred column, the bar sat 330px from the window's edge)
    if (scrolls(s, "y") && el.scrollHeight > el.clientHeight + TOL && el.parentElement && el.parentElement !== document.body) {
      const r = el.getBoundingClientRect(), pr = el.parentElement.getBoundingClientRect();
      if (pr.right - r.right > 24 && pr.width > innerWidth * 0.6)
        add("float-scrollbar", el, `scrollbar ${Math.round(pr.right - r.right)}px left of its region's edge`);
    }
    // unexpected sideways scrolling
    if (scrolls(s, "x") && el.scrollWidth > el.clientWidth + TOL && !el.matches(HSCROLL_OK) && !["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))
      add("hscroll", el, `${el.scrollWidth - el.clientWidth}px`);
    // spill out of the nearest visible box
    if (["OPTION", "BR"].includes(el.tagName) || s.position === "fixed" || el.matches(FLOATS)) continue;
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
  // the part of an element actually on screen: its box cut by every ancestor that clips (scroll areas, overflow:hidden)
  const shown = (el) => {
    let r = el.getBoundingClientRect(), L = r.left, T = r.top, R = r.right, B = r.bottom;
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      if (css(a).overflowX === "visible" && css(a).overflowY === "visible") continue;
      const q = a.getBoundingClientRect();
      L = Math.max(L, q.left); T = Math.max(T, q.top); R = Math.min(R, q.right); B = Math.min(B, q.bottom);
    }
    return { left: L, top: T, right: R, bottom: B, width: R - L, height: B - T };
  };
  const ctrls = all.filter((el) => el.matches("button, a, input, select, textarea, .pill, .emo, .kbd") && !el.closest(".tl-canvas, .clip-strip"))
    .map((el) => [el, shown(el)]).filter(([, r]) => r.width > 0 && r.height > 0)
    .filter(([el, r]) => r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth && onTop(el, r));
  for (let i = 0; i < ctrls.length; i++)
    for (let j = i + 1; j < ctrls.length; j++) {
      const [a, ra] = ctrls[i], [b, rb] = ctrls[j];
      if (a.contains(b) || b.contains(a)) continue;
      // a drop-down list, palette or menu is meant to float over the page
      if (!!a.closest(FLOATS) !== !!b.closest(FLOATS)) continue;
      const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (w > 3 && h > 3) {
        // only real overlaps on screen: something in a scroll container behind a sticky bar is fine if one is hidden by clipping
        const hit = document.elementFromPoint(Math.max(ra.left, rb.left) + w / 2, Math.max(ra.top, rb.top) + h / 2);
        if (hit && (a.contains(hit) || b.contains(hit))) add("overlap", a, "covers " + describe(b));
      }
    }

  // framed controls in one row share one height and one middle line (2026-12-30: the head of the home page had a list of
  // 38px, a segmented control of 28px and a button of 36px side by side). A row is what stands side by side in one flex or
  // grid container, however deep the control itself is wrapped (a label around a field).
  const FRAMED = ".btn, .select, .seg-toggle, .numfield, input[type=text], input[type=number], input[type=password]";
  const framed = all.filter((el) => el.matches(FRAMED) && !el.parentElement.closest(FRAMED) && !el.closest(".tl-canvas, .player, .banner, .line .meta"));
  const covered = (el) => { const r = el.getBoundingClientRect(), y = r.top + r.height / 2; return y > 0 && y < innerHeight && !onTop(el, r); };
  const LAYERS = [FLOATS, ".modal", ".inspector", ".stagebar"];
  for (let i = 0; i < framed.length; i++)
    for (let j = i + 1; j < framed.length; j++) {
      const [a, b] = [framed[i], framed[j]];
      // the same layer and the same scrolled area only: a page behind a dialog or under a fixed bar is not beside it
      if (LAYERS.some((q) => a.closest(q) !== b.closest(q)) || covered(a) || covered(b)) continue;
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
      const gap = Math.max(ra.left, rb.left) - Math.min(ra.right, rb.right);
      const shared = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (gap < 0 || gap > 40 || shared < Math.min(ra.height, rb.height) * 0.5) continue; // not side by side
      const mid = Math.abs((ra.top + ra.bottom - rb.top - rb.bottom) / 2);
      if (Math.abs(ra.height - rb.height) > 1 || mid > 1.5)
        add("uneven", a, `${Math.round(ra.height)}px next to ${Math.round(rb.height)}px (${describe(b)})${mid > 1.5 ? `, ${mid.toFixed(1)}px off its middle` : ""}`);
    }
  // rows of the same kind: the n-th control of a kind stands at the same x in every row (0.6–40px apart reads as a mistake)
  for (const list of new Set([...document.querySelectorAll("[data-rows]")]))
    for (const kind of ["input[type=text]", ".select", ".switch, input[type=checkbox]", ".btn", ".icon-btn"]) {
      const cols = [...list.children].filter(visible).map((r) => [...r.querySelectorAll(kind)].filter(visible)).filter((c) => c.length);
      const at = (c) => Math.round(c.getBoundingClientRect().left);
      const xs = cols.map((c) => at(c[0]));
      if (xs.length > 1 && Math.max(...xs) - Math.min(...xs) > 1) add("ragged", list, `${kind} starts at ${[...new Set(xs)].join(" / ")}`);
    }

  // short UI text (labels, buttons, tags, times, headings) must sit on one line: "作品（同一部…）" broken over two
  // lines, or "23:56" stacked one character per line, means the text or the layout is wrong
  // fields side by side: their names on one line, whatever the height of what is under them
  for (const row of new Set([...document.querySelectorAll("label.field")].map((e) => e.parentElement))) {
    const f = [...row.children].filter((e) => e.matches("label.field") && e.offsetParent).map((e) => [e, e.getBoundingClientRect()]);
    for (let i = 1; i < f.length; i++) {
      const a = f[i - 1][1], b = f[i][1];
      if (Math.abs(a.top - b.top) > 1 && a.right <= b.left + 1 && Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top)) add("names", f[i][0], `${Math.round(Math.abs(a.top - b.top))}px off the field beside it`);
    }
  }
  const PROSE = ".hint, .choice-text, .paged-note, .field-help, .src, .tgt, .note, .opt, .subtitle-overlay, textarea, li, .vocab, .changes, .dim, .card b, .banner > span, .notice > span, .modal header";
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = n.textContent.trim();
    const el = n.parentElement;
    if (!t || t.length > 30 || !el || !visible(el) || el.closest(PROSE) || el.closest("option, select, script, style")) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    const tops = new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top)));
    if (tops.size > 1) add("wrapped", el, `"${t.slice(0, 30)}" breaks over ${tops.size} lines`);
  }

  // inputs too narrow for an ordinary value (a name, a term): long notes may scroll, short values must be readable
  for (const el of all) {
    if (el.tagName !== "INPUT" || !["text", "number", ""].includes(el.type) || !el.value || el.value.length > 40) continue;
    if (el.scrollWidth > el.clientWidth + 2 && !(getComputedStyle(el).textOverflow === "ellipsis" && el.title === el.value && el.clientWidth > 90)) add("narrow-input", el, `"${el.value}" does not fit (${el.clientWidth}px)`);
  }

  // images: an inline url() that the browser rejected (e.g. unquoted path with parentheses) shows nothing at all
  for (const el of all) {
    const st = el.getAttribute("style") || "";
    if (/url\(/.test(st) && css(el).backgroundImage === "none") add("broken-image", el, "background url() was rejected");
    if (el.tagName === "IMG" && el.complete && !el.naturalWidth) add("broken-image", el, el.src.slice(0, 120));
  }

  // a box given a fixed size in CSS (a dot, an icon, a step circle, a swatch) must be drawn at that size; another size means
  // some other rule reached it — a shared class name, a min-height, a flex squeeze (2026-10-23: the step circles of the
  // stage bar became 16×30 ovals because the new number box was also called .num and brought min-height: 30px)
  const declared = new Map();
  const note = (el, dim, v) => {
    if (!declared.has(el)) declared.set(el, { width: new Set(), height: new Set() });
    declared.get(el)[dim].add(/^[\d.]+px$/.test(v) ? parseFloat(v) : NaN); // auto, %, calc …: the size is not fixed
  };
  const walk = (rules) => {
    for (const rule of rules) {
      if (rule.cssRules && rule.media) { if (matchMedia(rule.conditionText || rule.media.mediaText).matches) walk(rule.cssRules); continue; }
      if (!rule.selectorText || rule.selectorText.includes("::")) continue;
      const dims = ["width", "height"].filter((d) => rule.style.getPropertyValue(d));
      if (!dims.length) continue;
      let els;
      try { els = document.querySelectorAll(rule.selectorText); } catch { continue; }
      for (const el of els) for (const d of dims) note(el, d, rule.style.getPropertyValue(d));
    }
  };
  for (const sheet of document.styleSheets) { try { walk(sheet.cssRules); } catch { /* another origin */ } }
  for (const el of all) for (const d of ["width", "height"]) if (el.style[d]) note(el, d, el.style[d]); // inline sizes win too
  for (const [el, dims] of declared) {
    if (!visible(el) || el.closest("svg") && el.tagName !== "svg") continue;
    const s = css(el);
    if (s.display === "inline" || s.display === "contents") continue; // width / height do not apply
    for (const d of ["width", "height"]) {
      if (!dims[d].size || [...dims[d]].some((v) => isNaN(v))) continue;
      const got = parseFloat(s[d]);
      if ([...dims[d]].some((v) => Math.abs(v - got) < 0.6)) continue;
      const cap = d === "width" ? "Width" : "Height";
      const why = [`min${cap}`, `max${cap}`].filter((p) => s[p] !== "0px" && s[p] !== "none" && s[p] !== "auto").map((p) => `${p.replace(cap, "-" + d)} ${s[p]}`);
      add("resized", el, `${d} ${[...dims[d]].join("/")}px in CSS, drawn ${Math.round(got * 10) / 10}px${why.length ? " (" + why.join(", ") + ")" : ""}`);
    }
  }
  // a box rounded with border-radius: 50% is meant to be a circle: drawn wider than tall (or the reverse) it reads as squashed
  for (const el of all) {
    if (css(el).borderTopLeftRadius !== "50%") continue;
    const r = el.getBoundingClientRect();
    if (Math.abs(r.width - r.height) > 1) add("oval", el, `${Math.round(r.width)}×${Math.round(r.height)}, a circle needs equal sides`);
  }

  // main regions must stay usable
  const need = { ".inspector": [260, 120], ".list": [300, 160], ".player": [200, 90], ".timeline": [300, 100], ".modal:not(.small) .body": [300, 120] }; // .small: a one-field window (新建项目)
  for (const [sel, [w, h]] of Object.entries(need))
    for (const el of document.querySelectorAll(sel)) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < w || r.height < h) add("cramped", el, `${Math.round(r.width)}×${Math.round(r.height)}, needs ≥ ${w}×${h}`);
    }
  return issues;
})();
