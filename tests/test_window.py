"""The window without Windows' title bar (2026-12-29; dubduo/frame/Frame.cs, web/window.js), tried on the real window:
no caption but still a normal window, resizing from the top, snap layouts, buttons, the window menu, the same size
after every maximise and minimise, closing. The window runs on a desktop of its own (window_host.py): nothing appears
on the screen, and the mouse and keyboard are not used. Windows only. Run: python tests/test_window.py
With --exe it tries dist/DubDuo/DubDuo.exe instead of this source tree."""
import atexit
import shutil
import sys
import tempfile
import time
from pathlib import Path

if sys.platform != "win32":
    print("skipped: Windows only")
    sys.exit(0)

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "scripts")]
from build_frame import FRAME, source_hash  # noqa: E402
from window_host import Page, Window, ctypes, point, user32, wintypes  # noqa: E402

(ROOT / ".cache").mkdir(exist_ok=True)
home = Path(tempfile.mkdtemp(prefix="test-window-", dir=ROOT / ".cache"))
atexit.register(shutil.rmtree, home, ignore_errors=True)
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def soon(cond, sec=5.0):
    """True as soon as cond() holds; what it last gave if it never does."""
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return bool(cond())


check((FRAME / "built_from.txt").read_text().strip() == source_hash(), "DubDuoFrame.dll belongs to the current Frame.cs (else: python scripts/build_frame.py)")

NCHITTEST, KEYDOWN, SYSCOMMAND = 0x84, 0x100, 0x112
exe = [str(ROOT / "dist" / "DubDuo" / "DubDuo.exe")] if "--exe" in sys.argv else None
w = Window(home, exe)
try:
    try:
        p = Page(w.port)
    except OSError:  # what the program itself says about it
        print("FAIL no page in the window; dubduo.log:\n" + (w.log.read_text(encoding="utf-8", errors="replace")[-3000:] if w.log.exists() else "(none)"))
        import subprocess
        print(subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | "
                              "Where-Object CommandLine -notmatch '--type=' | ForEach-Object CommandLine"], capture_output=True, text=True).stdout[-2500:])
        raise
    p.until("document.querySelector('.home') && document.querySelector('.win-btn.max')", 30)
    frame = lambda: p.js("document.documentElement.dataset.frame")
    btn = lambda name: f"document.querySelector('.win-btn.{name}')"
    menu = "document.querySelector('.win-menu')"
    item = lambda text: f"[...document.querySelectorAll('.win-menu button')].find((b) => b.innerText.includes('{text}'))"
    k = p.js("devicePixelRatio")
    soon(lambda: len(w.overlays()) == 2 and w.overlays()[1][1][2] - w.overlays()[1][1][0] > 20)

    # ---- the frame
    win, cl = w.rect(), w.client()
    check(cl[1] == win[1], f"no title bar of Windows above the page (page starts {cl[1] - win[1]} px below the window's top)")
    style = user32.GetWindowLongW(w.hwnd, -16) & 0xFFFFFFFF
    check(style & 0x00CF0000 == 0x00CF0000, "still a normal window to Windows: caption, border, system menu, minimise and maximise styles (snapping, shadow, animation)")
    work = wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
    check(win[2] - win[0] <= work.right - work.left and win[3] - win[1] <= work.bottom - work.top, "the first size fits the screen without the taskbar")

    # ---- what the mouse finds
    def hit(x, y):
        h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        return w.send(NCHITTEST, 0, point(int(x), int(y)), h)
    centre = lambda sel: p.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
    page_hit = lambda x, y: hit(cl[0] + x * k, cl[1] + y * k)
    check(soon(lambda: page_hit(*centre(".top > .grow")) == 2), "the empty part of the bar moves the window")
    for sel in (".top .logo", ".settings-btn", ".win-btn.min", ".win-btn.close"):
        check(page_hit(*centre(sel)) == 1, f"{sel} takes clicks")
    check(page_hit(*centre(".win-btn.max")) == 9, "the maximise button is one to Windows (snap layouts)")
    def told_right():
        """The answer to Windows' question matches the buttons the page draws (within a pixel)."""
        x, y = w.client()[:2]
        for name, told in zip(("min", "max", "close"), w.told_buttons()):
            r = p.js(f"(() => {{ const r = {btn(name)}.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }})()")
            if any(abs(a - b) > 1 for a, b in zip(told, (x + r[0] * k, y + r[1] * k, x + r[2] * k, y + r[3] * k))):
                return False
        return True
    check(soon(told_right), f"Windows is told where the buttons are (it said a maximise button 1 px high: no snap layouts; now {w.told_buttons()[1]})")
    mid = (cl[0] + cl[2]) // 2
    check([hit(x, cl[1] + 2) for x in (cl[0] + 2, mid, cl[2] - 3)] == [13, 12, 14], "the top edge and its corners resize the window")

    # ---- maximise, minimise, and back to the same size
    maxbtn = w.overlays()[1][0]  # once: for a moment during a resize the order of the two is reversed

    def press_max():
        for msg in (0xA1, 0xA2):  # WM_NCLBUTTONDOWN / UP, as Windows sends them for a press on the button
            w.post(msg, 9, 0, maxbtn)
    for n in range(3):
        press_max()
        ok = soon(lambda: w.zoomed and frame() == "maximized")
        top = w.client()[1]
        told = soon(told_right, 2)
        press_max()
        ok = ok and soon(lambda: not w.zoomed and frame() == "normal")
        p.js(btn("min") + ".click()")
        ok = ok and soon(lambda: w.iconic)
        w.post(SYSCOMMAND, 0xF120)
        ok = ok and soon(lambda: not w.iconic)
        time.sleep(0.2)
        if not ok:
            break
    check(ok, "the buttons maximise, restore and minimise the window, and the page knows")
    check(told, "the buttons are told correctly for a maximised window too")
    check(top == 0, f"a maximised window's bar starts at the screen's edge (at {top})")
    check(w.rect() == win, f"after three rounds the window is where and as large as it was ({win} -> {w.rect()})")

    # ---- full screen (编辑页的全屏按钮): the window covers its screen without a frame, and comes back as it was
    scr = wintypes.RECT(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    go = lambda on: p.call("Runtime.evaluate", expression="document.documentElement.requestFullscreen()" if on else "document.exitFullscreen()", userGesture=True, awaitPromise=False)
    for state in ("normal", "maximized"):
        if state == "maximized":
            press_max()
            soon(lambda: w.zoomed)
            time.sleep(0.3)
        before = w.rect()
        go(True)
        ok = soon(lambda: w.rect() == w.client() == (0, 0, scr.right, scr.bottom))
        check(ok, f"full screen from a {state} window: the page covers the whole screen (window {w.rect()}, page {w.client()}, screen {(scr.right, scr.bottom)})")
        check(soon(lambda: all(abs(a - b) <= 2 for a, b in zip(p.js("[innerWidth * devicePixelRatio, innerHeight * devicePixelRatio]"), (scr.right, scr.bottom)))) and p.js("getComputedStyle(document.querySelector('.win-controls')).display") == "none",
              f"the page has the screen's size and hides the window's buttons ({p.js('[innerWidth, innerHeight, devicePixelRatio, !!document.fullscreenElement, getComputedStyle(document.querySelector(`.win-controls`)).display]')})")
        go(False)
        check(soon(lambda: w.rect() == before and w.zoomed == (state == "maximized") and frame() == state), f"leaving full screen gives back the {state} window ({before} -> {w.rect()})")
    press_max()
    soon(lambda: not w.zoomed)
    check(soon(lambda: w.rect() == win and w.client()[1] == win[1]), f"and after all that the first size ({win} -> {w.rect()})")

    # ---- the window menu
    w.post(0xA5, 2, point(cl[0] + round(300 * k), cl[1] + round(20 * k)))  # right click on the bar
    check(soon(lambda: p.js(menu + " && Math.round(" + menu + ".getBoundingClientRect().x)") == 300), "a right click on the bar opens DubDuo's window menu there")
    check(p.js(f"[{item('还原')}.disabled, {item('移动')}.disabled, {item('最大化')}.disabled]") == [True, False, False], "the menu offers what the window can do now")
    w.post(0xA1, 2, point(0, 0))  # pressing the bar closes it (the page gets no click there); ESC ends the move
    time.sleep(0.3)
    w.post(KEYDOWN, 0x1B)
    check(soon(lambda: not p.js("!!" + menu)), "pressing the bar closes the menu")
    w.post(SYSCOMMAND, 0xF100, 32)
    check(soon(lambda: p.js("!!" + menu)), "Alt+Space opens the window menu")
    p.js(item("移动") + ".click()")
    time.sleep(0.4)
    for key in (0x25, 0x25, 0x0D):
        w.post(KEYDOWN, key)
    check(soon(lambda: w.rect()[0] < win[0]), "移动 lets the arrow keys move the window")

    # ---- dialogs keep clear of the controls
    p.js("document.querySelector('.settings-btn').click()")
    p.until("document.querySelector('.modal')")
    check(p.js("(() => { const m = document.querySelector('.modal').getBoundingClientRect(), c = document.querySelector('.win-controls').getBoundingClientRect(); "
               "return m.top >= c.bottom && document.elementFromPoint(c.right - 10, c.top + 10).closest('.win-btn') !== null; })()"),
          "a dialog leaves the window controls free and usable")
    errors = p.take_errors()
    check(not errors, f"no errors on the page {errors}")
    # ---- closing
    p.js("window.__said = []; const send = chrome.webview.postMessage.bind(chrome.webview); chrome.webview.postMessage = (s) => __said.push(s); "
         "dispatchEvent(new KeyboardEvent('keydown', {key: 'F4', code: 'F4', altKey: true})); chrome.webview.postMessage = send; 1")
    check(p.js("window.__said") == ["frame:close"], "Alt+F4 closes the window like the button")
    # an episode at work: the window asks and stays; nothing at work: it closes
    p.js("window.__fetch = fetch; window.fetch = (u, o) => String(u).endsWith('/api/busy') ? Promise.resolve(new Response('{\"jobs\": 1, \"name\": \"第 1 集\"}', {headers: {'Content-Type': 'application/json'}})) : __fetch(u, o); 1")
    p.js(f"setTimeout(() => {btn('close')}.click(), 50)")
    no = "[...document.querySelectorAll('.modal .btn')].find((e) => e.innerText.trim() === '取消')"
    check(soon(lambda: p.js("document.body.innerText.includes('将中断处理')"), 8), "closing asks while an episode is being processed")
    p.js(f"{no}.click(); window.fetch = window.__fetch; 1")
    time.sleep(1)
    check(w.running(), "取消 keeps the window open")
    p.js(f"setTimeout(() => {btn('close')}.click(), 50)")
    p.close()
    check(soon(lambda: not w.running(), 10), "the close button ends the program")
finally:
    w.close()

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
