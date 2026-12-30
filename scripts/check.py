"""DubDuo self-check. GitHub runs all of it after every push, the pre-commit hook only --syntax.

  python scripts/check.py            everything
  python scripts/check.py --syntax   syntax, wording and class names only: seconds, no test is run
  python scripts/check.py --fast     skip the UI audit (syntax, unit tests, API)
  python scripts/check.py --no-units --no-looks --size=1366x768   one part of the screen audit, as GitHub runs it
  python scripts/check.py --keep     keep the fixture and server logs for inspection
  python scripts/check.py --accept   (post-commit hook) record the last full clean run's screenshots as the last commit's

1. syntax     every Python module compiles; every web/*.js parses (node --check, if node is installed)
2. fixture    a throw-away DubDuo home with worst-case data (tests/fixture.py) — never your real projects
3. api        every read endpoint answers 200 on that data, plus a few edits and undo
4. ui         headless Chrome/Edge opens every view at several window sizes and runs tests/audit.js:
              nothing spills out of its box, no text is cut off, no stray sideways scrollbars, controls
              don't cover each other, main panes stay usable; no JS errors, no failed requests.
              Screenshots of every view × size go to .cache/check/shots/ for a human look.
              Every screen region that differs from the last commit's screenshots is listed, with a
              before | after picture in .cache/check/changes/: unintended changes are found here.
1c. css       one class name per component (a global .x rule and a .parent .x rule both shaping .x is a clash)
Exit code 0 = clean.
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / ".cache" / "check"
SHOTS = OUT / "shots"
PY = sys.executable
SIZES = [(1100, 700), (1366, 768), (1500, 940), (1920, 1080), (2560, 1440)]
problems = []
ui_problems = {}   # (view, problem) -> [sizes]: the same issue at five window sizes is one issue


def say(msg):
    print(msg, flush=True)


def fail(where, what):
    problems.append(f"{where}: {what}")
    say(f"  ✗ {where}: {what}")


def ui_fail(view, size, what):
    problems.append(f"{view} @{size}: {what}")
    ui_problems.setdefault((view, what), []).append(size)


# ---------------------------------------------------------------- 1. syntax

def check_syntax():
    say("1/4 syntax")
    r = subprocess.run([PY, "-m", "compileall", "-q", str(ROOT / "dubduo"), str(ROOT / "tests"), str(ROOT / "scripts")], capture_output=True, text=True)
    if r.returncode:
        fail("python", r.stdout[-800:] + r.stderr[-800:])
    node = subprocess.run(["node", "--version"], capture_output=True, shell=os.name == "nt").returncode == 0
    if node:
        for f in sorted((ROOT / "web").glob("*.js")):
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, shell=os.name == "nt")
            if r.returncode:
                fail(f"web/{f.name}", r.stderr.strip()[-600:])
    else:
        say("  (node not installed: JS syntax is only checked by the UI step)")
    # the windowed exe must not flash a console window for every ffmpeg/ffprobe call
    r = subprocess.run([PY, "-c", "import subprocess, sys; seen = []; o = subprocess.Popen.__init__\n"
                        "def spy(s, *a, **k): seen.append(k.get('creationflags', 0)); o(s, *a, **k)\n"
                        "subprocess.Popen.__init__ = spy\n"
                        "from dubduo import winproc; winproc.install(); subprocess.run([sys.executable, '-c', ''])\n"
                        "sys.exit(0 if sys.platform != 'win32' or seen[-1] & 0x08000000 else 1)"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        fail("dubduo/winproc.py", "child processes would open a console window " + r.stderr[-300:])


def check_units():
    # unit tests on simulated inputs: remaining-time estimate, language-model retries
    tests = (("test_eta.py", "remaining-time estimate is off"), ("test_llm.py", "language-model calls do not survive failures"),
                       ("test_errors.py", "a failure is not told in plain words, or splitting a line loses text"),
                       ("test_lines.py", "line checks (missed speech, voice tails, songs, subtitles, leftover Japanese) are wrong"),
                       ("test_exports.py", "exported videos: folder, naming, up-to-date check or moving old exports is wrong"),
                       ("test_download.py", "videos from a link: kept, deleted after export or fetched again at the wrong time"),
                       ("test_layout.py", "data folder: moving the old work, folders following their project, or a new data folder is wrong"),
                       ("test_history.py", "undo / redo: lost when the program closes, unbounded, or the voice of a deleted line is gone"),
                       ("test_window.py", "the window: title bar, moving, resizing, snapping, its size after maximising, or its menu is wrong"),
                       ("test_progress.py", "what a job reports: encoding says how far it is, each step counts its lines, the bar never goes back"),
                       ("test_control.py","pausing or stopping a job: it does not wait, does not stop, or loses the lines already done"),
                       ("test_appearance.py", "home page: episode summaries parsed again on every request or stale; or a style / text size not applied"),
                       ("test_usage.py", "what a task used: tokens or rented seconds are lost, counted twice or booked on another task"),
                       ("test_sync.py", "updating the exe: an open program is touched, or a new build does not take its place"),
                       ("test_analysis.py", "cloud mode measures on this computer, or a soundtrack separated in pieces is not whole"),
                       ("test_models_folder.py", "the models are lost, or downloaded again, when they leave .cache"),
                       ("test_speakers.py", "one person becomes several characters, merging leaves doubts, or a misread take is kept"),
                       ("test_series.py", "deleting a project: exported videos are lost, a working episode is deleted, or splitting deletes something"),
                       ("test_cloud.py", "local or cloud: a step runs in the wrong place, or lines voiced side by side are lost"))
    for f in (ROOT / "tests").glob("test_*.py"):  # test_control once wrote made-up tasks into the user's own usage record
        text = f.read_text(encoding="utf-8")
        if "from dubduo" in text and "DUBDUO_HOME" not in text and "home" not in re.findall(r"^(?:import|from) (\w+)", text, re.M):
            fail(f"tests/{f.name}", "runs in the user's own workspace: import home first")
    run = lambda t: subprocess.run([PY, str(ROOT / "tests" / t[0])], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    with ThreadPoolExecutor(4) as pool:  # each has a throw-away home of its own
        results = list(pool.map(run, tests))
    for (test, what), r in zip(tests, results):
        if r.returncode:
            fail(f"tests/{test}", f"{what}: " + (next((x for x in r.stdout.splitlines()[::-1] if "FAIL" in x), "") or (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or [""])[-1])[:300])
    if "winproc import install" not in (ROOT / "dubduo" / "app.py").read_text(encoding="utf-8"):
        fail("dubduo/app.py", "the exe must call winproc.install() so ffmpeg runs without a console window")


# ---------------------------------------------------------------- 1b. copy (docs/ui-guidelines.md §2)

# colloquial words and emoji that don't belong in a professional interface
BANNED = [
    (r"(?<!重)做的", "口语：做的 → 生成 / 创建"), (r"跑(?!步)", "口语：跑 → 处理 / 执行"), (r"搞|弄", "口语：搞 / 弄"),
    (r"(?<![选])挑", "口语：挑 → 选择"), (r"看一眼|顺手|听听|一下下", "口语"), (r"啥|咋|呗", "口语"),
    (r"您", "称呼用户用「你」"), (r"[吧呢啦哦嘛](?=[，。！？」”\"'`）)\s]|$)", "语气词"),
    (r"[\U0001F300-\U0001FAFF☀-⛿✀-➿](?<![✓✕▶▸])", "不用 emoji 作图标"),
    # concepts (§3): two levels only, 项目 › 集
    (r"所属作品|新建作品|作品设置|作品名称|作品术语|作品背景|同一作品|归入作品|未归入|单集术语", "概念：一部作品是「项目」，不用「作品」作界面概念"),
    (r"本项目|打开项目|项目由|记录在项目|此后的项目", "概念：指单个视频时说「本集」"),
]
UI_STRING_SOURCES = [*(f"web/{f.name}" for f in sorted((ROOT / "web").glob("*.js"))),  # every UI module, including new ones
                     "dubduo/pipeline.py", "dubduo/server.py", "dubduo/settings.py", "dubduo/versions.py", "dubduo/llm.py",
                     "dubduo/tts.py", "dubduo/voicelib.py", "dubduo/cloud.py"]


def check_copy():
    import re
    say("1b   copy")
    lit = re.compile(r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)", re.S)
    for rel in UI_STRING_SOURCES:
        src = (ROOT / rel).read_text(encoding="utf-8")
        for m in lit.finditer(src):
            s = m.group()
            if not re.search(r"[一-鿿]", s):
                continue
            for pat, why in BANNED:
                hit = re.search(pat, s)
                if hit:
                    line = src.count("\n", 0, m.start()) + 1
                    fail(f"{rel}:{line}", f"{why}: …{s[max(0, hit.start() - 12):hit.end() + 12]}…")


RULES = [  # (pattern, only outside this file, why)
    (r"new Audio\(", "ui.js", "a sound of its own: use playSound / SoundButton, so that only one is heard at a time and it can be stopped"),
    (r"toLocale(Date|Time)?String\(", "", "the system's date or number format: use fmtWhen / fmtCount"),
    (r"class=\"scrim\"", "ui.js", "a window of its own: use Modal (Esc, focus, press outside, title, footer)"),
    (r"type=[\"']?color", "", "the system's colour window: use ColorField"),
    (r"<title>", "", "a title drawn by the system: use the title attribute"),
    (r"(?<![\w.])(alert|confirm|prompt)\(", "", "a system dialog: use toast / ask / askText"),
]


def check_rules():
    say("1b\"  one way to do each thing")
    for f in sorted((ROOT / "web").glob("*.js")):
        for n, x in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for pat, home, why in RULES:
                if f.name != home and not x.strip().startswith("//") and re.search(pat, x):
                    fail(f"web/{f.name}:{n}", why)


def check_actions():
    """An action looks like a button: bordered, or an icon with its name in a tooltip, or an entry of a ⋯ menu; never a bare
    coloured word (docs/ui-guidelines.md §控件). Links are for places: a web page, or a project in the top bar."""
    say("1b'  text buttons")
    for f in sorted((ROOT / "web").glob("*.js")):
        for n, x in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r'<a href="#"[^>]*onClick', x) or re.search(r'class=.{0,12}btn[^>]{0,20}\bghost\b', x):
                fail(f"web/{f.name}:{n}", "a text button: use a bordered button, an IconButton or a MoreButton menu")


# ---------------------------------------------------------------- 1c. css

def check_css():
    """One class name, one component. `.num` was the stage bar's step circle (`.stage .num`: inline-grid, 16×16, round)
    and later also the number box (`.num`: inline-flex, min-height 30px, dark frame): the second rule reached the circles
    too and drew them as ovals (2026-10-23). Sizing one component differently in a context (`.card .progress` wider)
    is fine; a context rule that makes it a different kind of box (another display, round vs. not) is two components."""
    say("1c   css")
    kind = lambda d: (d.get("display"), None if "border-radius" not in d else d["border-radius"].strip() == "50%")
    for f in sorted((ROOT / "web").glob("*.css")):
        src = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group().count("\n"), f.read_text(encoding="utf-8"), flags=re.S)
        bare, scoped = {}, {}
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", src):
            decl = dict((k.strip(), v.strip()) for k, _, v in (p.partition(":") for p in m.group(2).split(";") if ":" in p))
            if decl.get("display") == "none":
                decl.pop("display")  # hiding in a state is not a different box
            if not ({"display", "border-radius"} & decl.keys()):
                continue
            line = src.count("\n", 0, m.start() + len(m.group(1)) - len(m.group(1).lstrip())) + 1
            for sel in m.group(1).split(","):
                sel = sel.strip()
                parts = re.split(r"\s*[>+~]\s*|\s+", sel)
                subject = re.sub(r":not\([^)]*\)|::?[\w-]+(\([^)]*\))?", "", parts[-1])
                for c in re.findall(r"\.([\w-]+)", subject):
                    if len(parts) == 1 and subject == "." + c:
                        bare.setdefault(c, []).append((line, sel, decl))
                    elif len(parts) > 1:
                        scoped.setdefault(c, []).append((line, sel, decl))
        for c, roots in bare.items():
            for line, sel, d in scoped.get(c, []):
                for rline, _, rd in roots:
                    (a1, r1), (a2, r2) = kind(rd), kind(d)
                    if (a1 and a2 and a1 != a2) or (r1 is not None and r2 is not None and r1 != r2):
                        what = lambda a, r: " ".join(x for x in (a, {True: "round", False: "not round"}.get(r)) if x)
                        fail(f"web/{f.name}:{line}", f"「{sel}」 makes .{c} a different kind of box ({what(a2, r2)}) than 「.{c}」 "
                                                     f"(line {rline}: {what(a1, r1)}): two components share one class name, give one a new name")
                        break


# ---------------------------------------------------------------- 2. fixture + server

def start_server(home, log="server.log"):
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, DUBDUO_HOME=str(home), MODAL_CONFIG_PATH=str(Path(home) / "no_account.toml"),  # never the real cloud account
               DUBDUO_CACHE=str(Path(home) / ".cache"), PYTHONIOENCODING="utf-8",
               DUBDUO_CHECK_JOBS="whole_episode_s2:running,long_names_s1:paused,standalone_s3:queued")
    log = open(OUT / log, "w", encoding="utf-8")
    proc = subprocess.Popen([PY, "-m", "dubduo", "serve", "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(300):
        try:
            urllib.request.urlopen(base + "/api/version", timeout=1)
            return proc, base
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("server did not start, see " + str(OUT / "server.log"))


def req(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# ---------------------------------------------------------------- 3. api

def check_api(base, fx):
    say("3/4 api")
    q = urllib.parse.quote
    src = str(Path(fx["videos"]) / next(p.name for p in Path(fx["videos"]).glob("*.mp4")))
    gets = ["/api/system", "/api/version", "/api/settings", "/api/projects", "/api/series", f"/api/series/{q(fx['series'])}", f"/api/series/{q(fx['series'])}/voices",
            f"/api/series/{q(fx['series'])}/voices/v0/sample", f"/api/fs?path={q(fx['videos'])}", f"/api/probe?path={q(src)}",
            f"/api/preview/frame?path={q(src)}&t=10", f"/api/preview/envelope?path={q(src)}", f"/api/preview/snippet?path={q(src)}&t=5"]
    for pid in ("long_names_s1", "whole_episode_s2", "standalone_s3"):
        gets += [f"/api/projects/{pid}", f"/api/projects/{pid}/history", f"/api/projects/{pid}/peaks/vocals", f"/api/projects/{pid}/peaks/bgm",
                 f"/api/export/{pid}", f"/api/projects/{pid}/stale-voices", f"/api/projects/{pid}/vocab.csv",
                 f"/api/projects/{pid}/segments/s0/preview", f"/api/projects/{pid}/characters/c0/sample", f"/api/projects/{pid}/media/video.mp4"]
    for g in gets:
        code, body = req(base, "GET", g)
        if code != 200:
            fail("GET " + g.split("?")[0], f"{code} {body[:200]!r}")
    # edits on the fixture, then undo
    p = "/api/projects/long_names_s1"
    for method, path, body in [("PATCH", p + "/segments/s1", {"direction": {"emotion": "sad", "intensity": 2, "delivery": "soft", "to": "", "note": "x"}}),
                               ("PATCH", p + "/segments/s1", {"tgt": "Edited."}),
                               ("PATCH", p + "/characters/c3", {"name": "Renamed"}),
                               ("PATCH", p + "/characters/c4", {"accept_ai_name": True}),
                               ("POST", p + "/undo", {}), ("POST", p + "/redo", {}),
                               ("PATCH", f"/api/series/{q(fx['series'])}", {"context": "edited"})]:
        code, out = req(base, method, path, body)
        if code != 200:
            fail(f"{method} {path}", f"{code} {out[:200]!r}")
    # line checks: a song line turned into dialogue and back; Japanese left in English is offered for fixing
    for body, want in (({"song": False}, lambda s: "song" not in s["flags"] and s["mode"] == "" and "not_song" in s["flags"]),
                       ({"song": True}, lambda s: "song" in s["flags"] and s["mode"] == "original")):
        code, out = req(base, "PATCH", p + "/segments/s4", body)
        if code != 200 or not want(json.loads(out)["segment"]):
            fail("PATCH segments/s4 " + json.dumps(body), f"{code} {out[:200]!r}")
    code, out = req(base, "PATCH", "/api/projects/long_names_s1", {"honorifics": "adapt"})
    if code != 200 or "s5" not in json.loads(out).get("affected", []):
        fail("PATCH honorifics", f"「Kuroi-san」 not offered for re-translation: {out[:200]!r}")
    code, out = req(base, "GET", p + "/stale-voices")
    if code != 200 or "s5" not in json.loads(out)["ids"]:
        fail("GET stale-voices", f"a line whose English changed after voicing is not reported: {out[:200]!r}")
    code, out = req(base, "GET", "/api/timing")
    if code != 200 or json.loads(out) != {}:
        fail("GET /api/timing", f"a time is given for what this machine has never done: {out[:200]!r}")
    code, out = req(base, "GET", "/api/busy")
    if code != 200 or json.loads(out)["jobs"] != 3 or not json.loads(out)["name"]:
        fail("GET /api/busy", f"closing would cut off three episodes: {code} {out[:200]!r}")
    # a failed or no-op edit leaves no undo step; errors are explained in Chinese, never a bare 500 / "Not Found"
    _, h0 = req(base, "GET", p + "/history")
    _, cur = req(base, "GET", p)
    segs = sorted(json.loads(cur)["project"]["segments"], key=lambda s: s["start"])
    for method, path, body, want in [("POST", f"{p}/segments/{segs[-1]['id']}/merge-next", {}, 400),
                                     ("POST", f"{p}/segments/no_such_line/merge-next", {}, 404),
                                     ("PATCH", f"{p}/segments/no_such_line", {"tgt": "x"}, 404),
                                     ("POST", f"{p}/segments/{segs[0]['id']}/split", {"at": "middle"}, 400),
                                     ("PATCH", f"{p}/characters/c0", {"name": " "}, 400),
                                     ("DELETE", f"{p}/characters/c0", None, 409),
                                     ("GET", "/api/probe?path=" + q(str(OUT / "no_such.mp4")), None, 404),
                                     ("GET", "/api/probe?path=" + q(str(Path(__file__))), None, 400),
                                     ("PATCH", f"{p}/segments/{segs[0]['id']}", {"tgt": segs[0]["tgt"]}, 200)]:
        code, out = req(base, method, path, body)
        detail = json.loads(out).get("detail", "") if code != 200 else ""
        if code != want or (code != 200 and not re.search(r"[一-鿿]", detail)):
            fail(f"{method} {path.split('/segments/')[-1]}", f"expected {want} with a Chinese message, got {code} {out[:120]!r}")
    _, h1 = req(base, "GET", p + "/history")
    if h1 != h0:
        fail("undo history", f"a failed or no-op edit left an undo step: {h0!r} → {h1!r}")
    # a line split in two keeps text in both halves; a character without lines can go and has nothing to listen to
    code, out = req(base, "POST", f"{p}/segments/s1/split", {"at": sum(next((s["start"], s["end"]) for s in segs if s["id"] == "s1")) / 2})
    line = next(s for s in segs if s["id"] == "s1")
    halves = [s for s in json.loads(out)["project"]["segments"] if line["start"] <= s["start"] < line["end"]] if code == 200 else []
    if len(halves) < 2 or not all(s["src"] and s["tgt"] for s in halves):
        fail("split", f"{code}: {[(s['src'], s['tgt']) for s in halves]}")
    req(base, "POST", p + "/undo", {})
    code, out = req(base, "POST", p + "/characters", {"name": "Nobody"})
    cid = next((c["id"] for c in json.loads(out)["project"]["characters"] if c["name"] == "Nobody"), "") if code == 200 else ""
    if req(base, "GET", f"{p}/characters/{cid}/sample")[0] != 404 or req(base, "DELETE", f"{p}/characters/{cid}")[0] != 200:
        fail("characters", f"one without lines: {code} {out[:120]!r}")
    # every episode (集) belongs to a project (series); the fixture's standalone episode must have been given one
    code, eps = req(base, "GET", "/api/projects")
    code2, ss = req(base, "GET", "/api/series")
    if code == 200 and code2 == 200:
        have = {s["id"] for s in json.loads(ss)}
        loose = [e["id"] for e in json.loads(eps) if e["series_id"] not in have]
        if loose:
            fail("projects", f"episodes outside any project: {loose}")
    code, out = req(base, "GET", p)
    if code == 200:
        d = json.loads(out)["project"]
        s1 = next(s for s in d["segments"] if s["id"] == "s1")
        if s1["direction"].get("by") != "user" or s1["tgt"] != "Edited." or not s1["tgt_ver"]:
            fail("edit round-trip", "segment edits not stored as expected")


# ---------------------------------------------------------------- 4. ui

# the page as the program shows it: with its own title bar (web/window.js draws it only where WebView2 is)
FRAME_STUB = "window.chrome = Object.assign(window.chrome || {}, {webview: {postMessage() {}, addEventListener() {}}})"


LANES = 3   # window sizes and looks are checked side by side, each lane with a copy of the fixture, a server and a browser


def check_ui(fx):
    say("4/4 ui")
    sys.path.insert(0, str(ROOT / "tests"))
    from cdp import find_browser
    if not find_browser():
        say("  (no Chrome / Edge found: UI audit skipped)")
        return
    SHOTS.mkdir(parents=True, exist_ok=True)
    for f in SHOTS.glob("*.png"):
        f.unlink()
    only = any(a.startswith(("--only=", "--at=")) for a in sys.argv)
    sizes = next(([tuple(map(int, a.split("=", 1)[1].split("x")))] for a in sys.argv if a.startswith("--size=")), SIZES[2:3] if only else SIZES)
    jobs = queue.Queue()
    for wh in [] if "--looks" in sys.argv else sizes[::-1]:  # --looks: only the looks pass (4a)
        jobs.put(("size", wh))
    if not only and "--no-looks" not in sys.argv:
        for i in range(0, len(LOOK_RUNS), 4):
            jobs.put(("looks", LOOK_RUNS[i:i + 4]))

    def lane(n):
        home = OUT / f"lane{n}"
        shutil.rmtree(home, ignore_errors=True)
        shutil.copytree(OUT / "home", home)
        f = home / "workspace" / "settings.json"  # it names the data folder: each lane its own, or they get in each other's way
        f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "data_dir": str(home / "data")}), encoding="utf-8")
        proc, base = start_server(home, f"server{n}.log")
        try:
            ui_lane(base, fx, jobs)
        finally:
            proc.terminate()
            proc.wait()
            shutil.rmtree(home, ignore_errors=True)
    with ThreadPoolExecutor(LANES) as pool:
        for r in [pool.submit(lane, n) for n in range(min(LANES, jobs.qsize()))]:
            r.result()
    for (view, what), at in sorted(ui_problems.items()):
        say(f"  ✗ {view} @{'/'.join(at) if len(at) < len(SIZES) else 'all sizes'}: {what}")
    if not only and "--looks" not in sys.argv:
        report_changes()


def ui_lane(base, fx, jobs):
    from cdp import Browser
    audit = (ROOT / "tests" / "audit.js").read_text(encoding="utf-8")
    click = lambda text, sel="button": f"[...document.querySelectorAll('{sel}')].find(e => e.textContent.includes({json.dumps(text)})).click()"
    pid = lambda p: f"{base}/#p/{p}"

    def home(b):
        b.goto(base + "/")
        b.until("document.querySelectorAll('.card.project').length > 0")

    def project(b):  # one project and its episodes
        b.goto(f"{base}/#s/{fx['series']}")
        b.until("document.querySelectorAll('[data-episode]').length > 3")

    def home_cards(b):  # 2026-12-30: a project looked like a heading the program had put there: it is a card with a menu of its own
        home(b)
        b.until("[...document.querySelectorAll('.card.project .cover img')].some((e) => e.complete && e.naturalWidth)", 15)
        for want in ("排队中", "剩余约"):  # what is at work is seen without opening the project
            if want not in b.js("document.querySelector('.home').innerText"):
                raise AssertionError(f"home page lacks 「{want}」")
        b.js("document.querySelector('.card.project').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 300, clientY: 200}))")
        b.until("document.querySelector('.menu-root')")
        text = b.js("document.querySelector('.menu-root').innerText")
        for want in ("打开", "添加一集", "重命名", "项目设置", "删除项目"):
            if want not in text:
                raise AssertionError(f"a project's menu lacks 「{want}」")
        b.shot(str(SHOTS / f"{b.js('innerWidth')}x{b.js('innerHeight')}_home_menu_open.png"))
        b.js("dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        b.until("!document.querySelector('.menu-root')")
        b.js("document.querySelector('.card.project .more-btn').click()")  # the same menu, without opening the project
        b.until("document.querySelector('.menu-root')")
        if b.js("location.hash"):
            raise AssertionError("the ⋯ of a project opens the project")
        b.js("dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        b.wait(0.3)

    def home_all(b):  # the projects with their episodes below them, as before 2026-12-30
        home(b)
        b.js("document.querySelectorAll('.home-head [role=radio]')[1].click()")
        try:
            b.until("document.querySelectorAll('.series [data-episode]').length > 3")
            b.wait(0.3)
        finally:
            b.js("localStorage.removeItem('homeView')")

    def entry(b, title, ok=None, forbid=()):
        """A button and the window it opens must speak of the same thing (docs/ui-guidelines.md §2.9):
        「添加一集」 opens 「添加一集」 confirmed by 「添加」, never a 「新建项目」 window."""
        got = b.js("(() => { const m = document.querySelector('.modal'); return m && {title: (m.querySelector('.paged-title') || m.querySelector('header')).innerText, "
                   "ok: (m.querySelector('footer .btn.primary') || {}).innerText || '', text: m.innerText}; })()")
        if not got:
            raise AssertionError(f"「{title}」 did not open a window")
        if not got["title"].strip().startswith(title):
            raise AssertionError(f"entry 「{title}」 opens a window titled 「{got['title'].strip()[:30]}」")
        if ok and got["ok"].strip() not in (ok, ok + "…"):
            raise AssertionError(f"window 「{title}」 is confirmed by 「{got['ok'].strip()}」, expected 「{ok}」")
        for w in forbid:
            if w in got["text"]:
                raise AssertionError(f"window 「{title}」 mentions 「{w}」")

    def pick_video(b):
        b.until("document.querySelector('.modal input.mono')")
        b.js(f"const i = document.querySelector('.modal input.mono'); i.value = {json.dumps(fx['videos'])}; i.dispatchEvent(new Event('change', {{bubbles: true}}))")
        b.until("[...document.querySelectorAll('.fs div')].some(d => d.textContent.includes('.mp4'))")
        b.js("[...document.querySelectorAll('.fs div')].find(d => d.textContent.includes('.mp4')).click()")
        b.until("document.querySelector('.clip-strip')", 20)
        b.wait(1.5)

    def new_project(b):  # a name, nothing else: the videos are added with 添加一集
        home(b)
        b.js(click("新建项目"))
        b.until("document.querySelector('.modal')")
        entry(b, "新建项目", "创建项目", forbid=("视频", "集数", "字幕", "配音", "敬称", "背景说明", "用途"))

    def add_episode(b):
        project(b)
        b.js(click("添加一集", ".btn"))
        pick_video(b)
        entry(b, "添加一集", "添加", forbid=("新建项目", "创建项目", "项目名称", "所属"))

    def series_panel(b):
        project(b)
        b.js(click("项目设置"))
        b.until("document.querySelector('.modal')")
        b.wait(0.5)
        entry(b, "项目设置")

    def episode_menu(b):  # right-click on the last card, near the window's edge: the menu stays inside the window
        project(b)
        b.js("[...document.querySelectorAll('.card:not(.new)')].filter(c => !c.querySelector('.card-job')).pop().scrollIntoView({block: 'end'})")
        b.wait(0.3)  # the scroll event has fired (it would close an open menu)
        b.js("(() => { const c = [...document.querySelectorAll('.card:not(.new)')].filter(c => !c.querySelector('.card-job')).pop(); const r = c.getBoundingClientRect(); c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, "
             "clientX: r.right - 4, clientY: r.bottom - 4})); })()")
        b.until("document.querySelector('.menu-root')")
        b.js("[...document.querySelectorAll('.menu-item > button')].find(e => e.textContent.includes('移到项目')).click()")
        b.until("document.querySelector('.menu.sub')")
        b.wait(0.3)
        got = b.js("(() => ({r: [...document.querySelectorAll('.menu')].every((m) => { const r = m.getBoundingClientRect(); "
                   "return r.width > 0 && r.right <= innerWidth && r.bottom <= innerHeight && r.left >= 0 && r.top >= 0; }), "
                   "text: document.querySelector('.menu-root').innerText}))()")
        if not got["r"]:
            raise AssertionError("the episode menu or its submenu reaches outside the window")
        for want in ("打开", "重命名", "移到项目", "删除本集"):
            if want not in got["text"]:
                raise AssertionError(f"episode menu lacks 「{want}」")

    def rename_episode(b):
        project(b)
        b.js("document.querySelector('.card:not(.new)').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 200, clientY: 200}))")
        b.until("document.querySelector('.menu-root')")
        b.js(click("重命名", ".menu-item > button"))
        b.until("document.querySelector('.modal')")
        entry(b, "重命名", "重命名")

    def settings(page, ready="true"):
        """设置 opened at a section; ready: what arrives with a request of its own (else the picture depends on which came first)."""
        def f(b):
            home(b)
            b.js("document.querySelector('.settings-btn').click()")
            b.until("document.querySelector('.modal')")
            b.js(f"document.querySelector('[data-settings-page={page}]').click()")
            b.until(ready, 15)
            b.wait(0.4)
            entry(b, "设置")
            no_system_controls(b)
            n = b.js("[...document.querySelectorAll('.modal, .modal *, .page *')].filter((e) => !['none', undefined].includes(getComputedStyle(e).appRegion)).length")
            if n:
                raise AssertionError(f"{n} elements inside scrolling areas carry app-region: each is reported to the window at every scroll step (web/window.css)")
            if b.js("[...document.querySelectorAll('.modal .btn')].some((e) => ['取消', '保存'].includes(e.innerText.trim()))"):
                raise AssertionError("the settings still ask to be saved: every change applies at once")
        return f

    def settings_apply(b):  # a switch is stored by itself, a style shows at once, and Esc closes
        settings("look")(b)
        before = b.js("document.documentElement.dataset.style")
        b.js("[...document.querySelectorAll('.looks [role=radio]')].find((e) => e.getAttribute('aria-checked') !== 'true').click()")
        b.wait(0.6)
        now, stored = b.js("fetch('/api/settings').then((r) => r.json()).then((r) => [document.documentElement.dataset.style, r.settings.style])")
        req(base, "PUT", "/api/settings", {"style": before})
        if now == before or now != stored:
            raise AssertionError(f"a style chosen in the settings: the page shows {now}, stored {stored}, it was {before}")
        b.call("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape")
        b.wait(0.4)
        if b.js("!!document.querySelector('.modal')"):
            raise AssertionError("Esc does not close the settings")

    def settings_cloud(b):  # 云端 chosen without an account: what to do next is on the page
        req(base, "PUT", "/api/settings", {"compute": {"where": "cloud"}})
        try:
            settings("models", "document.querySelector('.modal').innerText.includes('尚未连接')")(b)
            if "连接" not in b.js("document.querySelector('.modal').innerText"):
                raise AssertionError("no way to connect an account")
        finally:
            req(base, "PUT", "/api/settings", {"compute": {"where": "local"}})

    def models_with(part, back, wants):
        """设置 › 模型 with other choices made: what it offers must fit them."""
        def f(b):
            req(base, "PUT", "/api/settings", part)
            try:
                settings("models", "document.querySelector('[aria-label=\"配音模型\"] .choice')")(b)
                text = b.js("document.querySelector('.modal').innerText")
                for want, there in wants.items():
                    if (want in text) != there:
                        raise AssertionError(f"{want!r} {'is missing' if there else 'must not be'} on the page")
            finally:
                req(base, "PUT", "/api/settings", back)
        return f
    def settings_account(b):  # an account at work: changed, signed out and limited here (2026-12-30: it looked wired into the program)
        req(base, "PUT", "/api/settings", {"compute": {"where": "cloud"}})
        answer = {"connected": True, "workspace": "studio-one", "accounts": ["studio-one", "studio-two"], "env": False, "ok": True, "error": "",
                  "used": 12.4, "limit": 30, "flow": {"state": "idle", "url": "", "code": "", "error": ""}, "deploy": {"state": "ready"}}
        try:
            home(b)
            b.js(f"window.__fetch = window.fetch; window.fetch = (u, o) => u.startsWith('/api/cloud') ? Promise.resolve(new Response(JSON.stringify({json.dumps(answer)}), {{status: 200}})) : window.__fetch(u, o)")
            b.js("document.querySelector('.settings-btn').click()")
            b.until("document.querySelector('[data-settings-page=models]')")
            b.js("document.querySelector('[data-settings-page=models]').click()")
            b.until("document.querySelector('.modal').innerText.includes('studio-one')")
            text = b.js("document.querySelector('.modal').innerText")
            for want in ("已连接", "添加账户", "每月用量上限", "Modal 控制台", "$12.40 / $30"):
                if want not in text:
                    raise AssertionError(f"the account section lacks 「{want}」")
            b.js("[...document.querySelectorAll('.modal .select')].find((e) => e.innerText.includes('studio-one')).click()")
            b.until("document.querySelector('.select-list')")
            if "断开连接" not in b.js("document.querySelector('.select-list').innerText") or "studio-two" not in b.js("document.querySelector('.select-list').innerText"):
                raise AssertionError("no way to change the account or to sign out")
            b.shot(str(SHOTS / f"{b.js('innerWidth')}x{b.js('innerHeight')}_account_open.png"))
            b.js("[...document.querySelectorAll('.modal .select')].find((e) => e.innerText.includes('studio-one')).click()")
        finally:
            req(base, "PUT", "/api/settings", {"compute": {"where": "local"}})

    def settings_token(b):  # a new account by its token: a form on the page; a wrong token is refused with the reason and not kept
        req(base, "PUT", "/api/settings", {"compute": {"where": "cloud"}})
        try:
            settings("models", "document.querySelector('.modal').innerText.includes('使用令牌')")(b)
            b.js(click("使用令牌", ".modal .btn"))
            b.until("document.querySelector('.token-form')")
            b.js("document.querySelectorAll('.token-form input').forEach((e, i) => { e.value = ['x', 'y'][i]; e.dispatchEvent(new Event('input', {bubbles: true})); })")
            b.wait(0.2)
            b.js("document.querySelector('.token-form .btn').click()")
            b.until("document.body.innerText.includes('令牌格式不正确')")
            b.errors = [e for e in b.errors if not (e[0] == "http-400" and e[1].endswith("/api/cloud/account"))]  # the refusal asked for
            b.js("document.querySelector('.token-form').scrollIntoView({block: 'center'})")
        finally:
            req(base, "PUT", "/api/settings", {"compute": {"where": "local"}})

    models_cloud = models_with({"compute": {"where": "cloud"}}, {"compute": {"where": "local"}}, {"Gemma 4 31B": True, "使用此电脑上 Ollama": False, "API Key": True, "接口地址": False, "Fish Audio Drama 3": True, "所需显存": False, "浏览器登录": True, "使用令牌": True, "每月用量上限": True, "其他语言识别模型": True, "分离精度": True})
    models_local = models_with({"compute": {"where": "local"}}, {}, {"使用此电脑上 Ollama": True, "Gemma 4 31B": False, "还可选用 IndexTTS-2.5、Fish Audio Drama 3": True, "语速偏慢": False, "所需显存": True, "连接账户": False})
    models_api = models_with({"llm": {"via": "api", "provider": "deepseek"}}, {"llm": {"via": "auto", "provider": "ollama"}}, {"接口地址": True, "DeepSeek": True})

    def settings_place(b):  # 处理位置 decides what the page below offers, at once, and a voice that cannot run there is replaced
        req(base, "PUT", "/api/settings", {"compute": {"where": "cloud"}, "tts": {"model": "fishaudio/drama-3"}})
        try:
            settings("models", "document.querySelector('[aria-label=\"配音模型\"] .choice')")(b)
            pick = lambda name: b.js("[...document.querySelectorAll('[aria-label=\"处理位置\"] [role=radio]')].find((e) => e.querySelector('.choice-name').textContent === '%s').click()" % name)
            names = lambda: b.js("[...document.querySelectorAll('[aria-label=\"配音模型\"] .choice-name')].map((e) => e.textContent)")
            cloud = names()
            pick("本机")
            b.wait(0.8)
            local, stored = names(), b.js("fetch('/api/settings').then((r) => r.json()).then((r) => r.settings.tts.model)")
            chosen = b.js("document.querySelectorAll('[aria-label=\"配音模型\"] [aria-checked=true]').length")
            if len(cloud) != 4 or local != ["Qwen3-TTS 1.7B", "Qwen3-TTS 0.6B"] or not stored.startswith("Qwen/") or chosen != 1:
                raise AssertionError(f"cloud offers {cloud}, this computer {local}, stored {stored}, {chosen} chosen")
            pick("云端")
            b.wait(0.8)
            if len(names()) != 4:
                raise AssertionError("back in the cloud its voices are missing")
        finally:
            req(base, "PUT", "/api/settings", {"compute": {"where": "local"}, "tts": {"model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base"}})

    def fullscreen(b):
        """The player fills the screen, the controls leave while it plays, and leaving gives the page back (2026-12-30)."""
        editor("long_names_s1")(b)
        tops = b.js("['.vol .icon-btn', '.seg-toggle', '.loop-btn', '.full-btn'].map((s) => { const r = document.querySelector('.transport ' + s).getBoundingClientRect(); return r.top + r.height / 2; })")
        if max(tops) - min(tops) > 3:  # 2026-12-30: 全屏 was pushed to a second line of its own at 1366 px
            raise AssertionError(f"the player's controls do not fit on one line: {tops}")
        tap = lambda js: b.call("Runtime.evaluate", expression=js, userGesture=True)
        tap("document.querySelector('.full-btn').click()")
        b.until("document.fullscreenElement && document.documentElement.hasAttribute('data-stage')", 4)
        b.wait(0.4)
        r = b.js("(() => { const r = document.querySelector('.player').getBoundingClientRect(); return [r.x, r.y, r.width - innerWidth, r.height - innerHeight]; })()")
        if any(abs(v) > 1 for v in r):
            raise AssertionError(f"full screen, but the player does not fill it: {r}")
        b.shot(str(SHOTS / f"{b.js('innerWidth')}x{b.js('innerHeight')}_fullscreen_open.png"))
        tap("document.querySelector('.screen .icon-btn').click()")
        b.until("document.querySelector('.screen').classList.contains('quiet')", 8)
        tap("document.querySelector('.full-btn').click()")
        b.until("!document.fullscreenElement && !document.documentElement.hasAttribute('data-stage')", 4)
        b.js("document.querySelector('video').pause(); document.querySelector('video').currentTime = 0")
        b.wait(0.4)

    def editor_seek(b):  # one progress control: the whole episode above the timeline jumps, and the timeline below follows
        editor("long_names_s1")(b)
        if b.js("!!document.querySelector('.transport .seek')"):
            raise AssertionError("a second progress bar under the picture")
        b.js("(() => { const e = document.querySelector('.tl-whole'), r = e.getBoundingClientRect(); e.setPointerCapture = () => {}; "
             "e.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, button: 0, pointerId: 1, clientX: r.left + r.width / 2, clientY: r.top + 8})); })()")
        b.wait(0.6)
        at, total, left = b.js("[+document.querySelector('.tl-whole').getAttribute('aria-valuenow'), +document.querySelector('.tl-whole').getAttribute('aria-valuemax'), document.querySelector('.tl-scroll').scrollLeft]")
        if abs(at / total - 0.5) > 0.02 or left < 100:
            raise AssertionError(f"a click in the middle went to {at:.0f} of {total:.0f} s, the timeline to {left:.0f} px")

    def editor_folded(b):  # 收起台词: only their bar stays, the picture takes the room
        editor("long_names_s1")(b)
        h = "document.querySelector('.player').getBoundingClientRect().height"
        before = b.js(h)
        b.js("document.querySelector('.listbar .icon-btn').click()")
        b.wait(0.3)
        try:
            if b.js(h) < before + 60 or b.js("!!document.querySelector('.list')"):
                raise AssertionError(f"folding the lines leaves the picture at {b.js(h):.0f} px (before: {before:.0f})")
        finally:
            b.shot(str(SHOTS / f"{b.js('innerWidth')}x{b.js('innerHeight')}_editor_folded_open.png"))
            b.js("document.querySelector('.listbar .icon-btn').click()")

    def editor_split(b):  # 编辑页布局：并排, the default until 2026-12-30
        req(base, "PUT", "/api/settings", {"editor_layout": "split"})
        try:
            editor_line(0)(b)
        finally:
            req(base, "PUT", "/api/settings", {"editor_layout": "stack"})

    def editor_picture(b):  # 编辑页布局：画面优先
        req(base, "PUT", "/api/settings", {"editor_layout": "picture"})
        try:
            editor_line(0)(b)
            if b.js("document.querySelector('.player').getBoundingClientRect().width / innerWidth") < 0.5:
                raise AssertionError("画面优先, but the picture has less than half of the window")
        finally:
            req(base, "PUT", "/api/settings", {"editor_layout": "stack"})

    def editor(p):
        def f(b):
            b.goto(pid(p))
            b.until("document.querySelectorAll('.line').length > 0", 15)
            b.wait(1.0)
            low = b.js("(() => { const t = document.querySelector('.tl-row.label span'), s = document.querySelector('.tl-scroll'); if (!t || !s.clientHeight) return 0;"
                       " return Math.round(t.getBoundingClientRect().bottom - s.getBoundingClientRect().top - s.clientHeight); })()")
            if low > 0:
                raise AssertionError(f"the times under the timeline are cut off by {low} px")
        return f

    def job_running(b):  # an episode being processed: the user must see step, progress, time used and time left
        editor("whole_episode_s2")(b)
        b.until("document.querySelector('.jobbar')")
        b.wait(1.2)
        text = b.js("document.querySelector('.jobbar').innerText")
        for want in ("%", "步骤 6/8：配音", "173/400 句", "每分钟 43 句", "剩余约", "完成"):
            if want not in text:
                raise AssertionError(f"progress bar lacks 「{want}」: {text[:120]!r}")
        if b.js("document.querySelector('.stagebar .cur')?.innerText.includes('配音')") is not True:
            raise AssertionError("配音 is at work but not shown as the current step")
        # the system's own tooltip: no title may be left on what the pointer rests on, also after a key and a redraw
        left = b.js("(async () => { const e = document.querySelector('.stagebar button'); e.dispatchEvent(new PointerEvent('pointerover', {bubbles: true}));"
                    " dispatchEvent(new Event('blur')); e.setAttribute('title', 'again'); await new Promise(r => setTimeout(r, 50));"
                    " const t = e.getAttribute('title'); document.body.dispatchEvent(new PointerEvent('pointerover', {bubbles: true})); return [t, e.getAttribute('title')]; })()")
        if left != [None, "again"]:
            raise AssertionError(f"the system tooltip can appear: {left}")

    def job_details(b):  # what the time left is taken from
        job_running(b)
        b.js("document.querySelector('.job-more').click()")
        b.wait(0.6)
        text = b.js("document.querySelector('.job-pop').innerText")
        for want in ("剩余时间的依据", "尚有 227 句", "每分钟 43 句", "173/400 句", "7 台 L40S", "最近一次完成"):
            if want not in text:
                raise AssertionError(f"details lack 「{want}」: {text[:400]!r}")

    def inspector_follows(b):  # a line open in the inspector while a job writes to it: no stale text saved back
        editor("whole_episode_s2")(b)
        b.js("document.querySelectorAll('.line')[2].click()")
        b.until("document.querySelector('.inspector textarea:not(.srctext)')")
        b.js("document.querySelector('.inspector textarea:not(.srctext)').focus()")
        new = "Updated by a background job."
        seg = b.js("fetch('/api/projects/whole_episode_s2').then(r => r.json()).then(d => d.project.segments.sort((a, b) => a.start - b.start)[2].id)")
        b.js(f"fetch('/api/projects/whole_episode_s2/segments/{seg}', {{method: 'PATCH', headers: {{'Content-Type': 'application/json'}}, "
             f"body: JSON.stringify({{tgt: {json.dumps(new)}}})}})")
        b.wait(2.5)  # the editor polls every 1.5 s while a job runs
        shown = b.js("document.querySelector('.inspector textarea:not(.srctext)').value")
        b.js("document.querySelector('.inspector textarea:not(.srctext)').blur()")
        b.wait(0.8)
        saved = b.js(f"fetch('/api/projects/whole_episode_s2').then(r => r.json()).then(d => d.project.segments.find(s => s.id === '{seg}').tgt)")
        if shown != new or saved != new:
            raise AssertionError(f"inspector kept stale text: field shows {shown!r}, saved {saved!r}, expected {new!r}")

    def project_jobs(b):
        project(b)
        text = b.js("document.querySelector('.home').innerText")
        for want in ("173/400 句", "剩余约"):
            if want not in text:
                raise AssertionError(f"project page lacks 「{want}」 for episodes being processed")

    def editor_line(n):
        def f(b):
            editor("long_names_s1")(b)
            b.js(f"document.querySelectorAll('.line')[{n}].click()")
            b.until("document.querySelector('.inspector textarea:not(.srctext)')")
            b.wait(0.5)
        return f

    def editor_multi(b):
        editor("long_names_s1")(b)
        b.js("document.querySelectorAll('.line')[0].click()")
        b.wait(0.3)
        b.js("document.querySelectorAll('.line')[6].dispatchEvent(new MouseEvent('click', {bubbles: true, shiftKey: true}))")
        b.wait(0.5)

    def glossary(b):
        editor("long_names_s1")(b)
        b.js(click("术语表"))
        b.until("document.querySelector('.modal')")

    def same_person(b):  # one voice split into several characters: one notice, joined by one click
        editor("whole_episode_s2")(b)
        b.until("document.querySelector('.inspector').innerText.includes('同一人的声音')")
        b.js("document.querySelector('.chars').scrollIntoView({block: 'center'})")

    def flag_filter(b):  # a problem in the overview lists its lines
        editor("whole_episode_s2")(b)
        b.js("[...document.querySelectorAll('.inspector .btn')].find((x) => x.innerText.includes('疑似误读')).click()")
        b.wait(0.3)
        assert b.js("[...document.querySelectorAll('.lines .btn.on, .left .btn.on')].some((x) => x.innerText.includes('疑似误读'))"), "the list is not filtered"

    def char_menu(b):
        editor("whole_episode_s2")(b)
        b.js("document.querySelectorAll('.char .more-btn, .char .icon-btn:last-of-type')[2].click()")
        b.wait(0.3)

    def banner_open(b):
        editor("long_names_s1")(b)
        b.js(click("更新内容"))
        b.wait(0.3)
        over = b.js("document.documentElement.scrollHeight - innerHeight")
        if over > 0:
            raise AssertionError(f"the list of changes pushes the editor {over} px out of the window")

    def update_dialog(b):
        """Made by an earlier version: seen on the card, and one button that says everything it will do."""
        project_jobs(b)
        b.js("(() => { const n = [...document.querySelectorAll('.old-note .btn')]; if (!n.length) throw new Error('no card offers 全部更新'); n[0].click(); })()")
        b.until("document.querySelector('.modal')?.innerText.includes('全部更新')")
        text = b.js("document.querySelector('.modal').innerText")
        for want in ("重新翻译", "重新配音", "回听校验", "重新合成音轨", "预计约", "已锁定"):
            if want not in text:
                raise AssertionError(f"the update dialog lacks 「{want}」: {text}")

    # controls DubDuo draws itself instead of the system's (2026-10-23: the system drop-down list looked cheap)
    inside = ("(sel) => [...document.querySelectorAll(sel)].every((m) => { const r = m.getBoundingClientRect(); "
              "return r.width > 0 && r.right <= innerWidth && r.bottom <= innerHeight && r.left >= 0 && r.top >= 0; })")

    def no_system_controls(b):
        left = b.js("document.querySelectorAll('select, input[type=color]').length")
        if left:
            raise AssertionError(f"{left} drop-down list(s) or colour input(s) drawn by the system are still on the page")

    def dropdown(b):  # the 角色 list of a line: opens under (or over) its field, inside the window, current choice ticked
        editor_line(0)(b)
        no_system_controls(b)
        b.js("document.querySelector('.inspector .select').click()")
        b.until("document.querySelector('.select-list')")
        b.wait(0.3)
        got = b.js(f"({{r: ({inside})('.select-list'), n: document.querySelectorAll('.select-item').length, "
                   "cur: document.querySelectorAll('.select-item.cur').length})")
        if not got["r"]:
            raise AssertionError("the drop-down list reaches outside the window")
        if got["n"] < 2 or got["cur"] != 1:
            raise AssertionError(f"the drop-down list shows {got['n']} options with {got['cur']} ticked")

    def ask_dialog(b):  # 删除 on a line asks in a DubDuo window whose button names the action
        editor_line(0)(b)
        b.js("document.querySelector('.inspector .more-btn').click()")
        b.until("document.querySelector('.menu-root')")
        b.js(click("删除", ".menu-item > button"))
        b.until("document.querySelector('.ask-scrim')")
        b.wait(0.3)
        btns = b.js("[...document.querySelectorAll('.ask footer .btn')].map((e) => e.innerText.trim())")
        if btns != ["取消", "删除"]:
            raise AssertionError(f"the delete question offers {btns}, expected ['取消', '删除']")

    def undo_hint(b):  # 撤销 greyed out still explains itself to a real pointer (2026-10-23: 「撤销重做点不了」)
        editor("long_names_s1")(b)
        r = b.js("(() => { const e = document.querySelector('.listbar .undo-btn[aria-disabled=true]') || document.querySelector('.listbar .undo-btn');e.scrollIntoView({block: 'nearest'}); const r = e.getBoundingClientRect(); "
                 "return {x: r.left + r.width / 2, y: r.top + r.height / 2, off: e.getAttribute('aria-disabled')}; })()")
        b.call("Input.dispatchMouseEvent", type="mouseMoved", x=r["x"], y=r["y"])
        b.until("document.querySelector('.tip')", 3)
        b.wait(0.2)
        text = b.js("document.querySelector('.tip').innerText")
        if r["off"] == "true" and "处理结果无法撤销" not in text:
            raise AssertionError(f"greyed-out 撤销 says 「{text[:40]}」 instead of what it covers")

    def color_pop(b):  # a character's colour: the palette opens beside the dot, inside the window
        editor("long_names_s1")(b)
        no_system_controls(b)
        b.js("document.querySelector('.swatch-btn').scrollIntoView({block: 'center'})")
        b.wait(0.3)
        b.js("document.querySelector('.swatch-btn').click()")
        b.until("document.querySelector('.color-pop')")
        b.wait(0.3)
        if not b.js(f"({inside})('.color-pop')"):
            raise AssertionError("the colour palette reaches outside the window")

    def drag(handle, x, y):
        """Drag a splitter to (x, y) in window coordinates; fractions of the window size."""
        def f(b):
            editor_line(0)(b)
            b.js(f"document.querySelector('{handle}').dispatchEvent(new PointerEvent('pointerdown', {{bubbles: true}}))")
            b.wait(0.1)
            b.js(f"dispatchEvent(new PointerEvent('pointermove', {{clientX: innerWidth * {x}, clientY: innerHeight * {y}}}))")
            b.wait(0.1)
            b.js("dispatchEvent(new PointerEvent('pointerup', {}))")
            b.wait(0.4)
        return f

    def behaviour(b):  # things a picture does not show
        def said(what, js, want=True):
            got = b.js(js)
            if got != want:
                raise AssertionError(f"{what}: {got!r}")
        editor("long_names_s1")(b)
        calls = "window.__calls = []; window.__fetch ||= fetch; window.fetch = (u, o) => { if (o?.method && o.method !== 'GET') { __calls.push(String(u)); return new Promise(() => {}); } return __fetch(u, o); }; 1"
        b.js(calls)
        try:  # this episode has a paused job: the steps say why they cannot be used, and a press does nothing
            b.js("document.querySelectorAll('.stagebar .stage')[1].click()")
            b.wait(0.3)
            said("a step is started while the episode is being processed", "__calls.length", 0)
            said("a button that cannot be used does not say why", "[...document.querySelectorAll('.stagebar .stage')].every((e) => e.getAttribute('aria-disabled') === 'true')")
            editor("standalone_s3")(b)
        finally:
            b.js("window.fetch = window.__fetch || window.fetch; 1")
        # nothing at work: a finished step asks before it is done again, 导出 opens its window
        idle = ("window.__fetch ||= fetch; window.__calls = []; window.fetch = async (u, o) => { if (o?.method && o.method !== 'GET') { __calls.push(String(u)); return new Promise(() => {}); }"
                " const r = await __fetch(u, o); if (!/projects\\/[^/]+$/.test(String(u))) return r; const d = await r.json(); return new Response(JSON.stringify({...d, jobs: []}), {status: r.status, headers: r.headers}); }; 1")
        home(b)
        b.js(idle)
        b.js("location.hash = 'p/standalone_s3'; 1")
        b.until("document.querySelector('.stagebar .stage') && !document.querySelector('.stagebar .stage[aria-disabled=true]:nth-child(1)')", 8)
        b.js("[...document.querySelectorAll('.stagebar .stage')].find((e) => e.innerText.includes('语音识别')).click(); 1")
        b.wait(0.4)
        said("a finished step starts again without asking", "[__calls.length, !!document.querySelector('.modal'), document.querySelector('.modal')?.innerText.includes('重新识别')]", [0, True, True])
        b.js("[...document.querySelectorAll('.modal .btn')].find((e) => e.innerText.trim() === '取消').click(); 1")
        # one sound at a time, and the same button stops it
        editor("long_names_s1")(b)
        b.js("document.querySelector('.line').click()")
        b.until("document.querySelector('.inspector')")
        listen = "[...document.querySelectorAll('.inspector .btn')].find((e) => e.innerText.trim() === '原声')"
        b.js(f"{listen}.click(); 1")
        b.until(f"{listen}.classList.contains('hearing')", 5)
        b.js(f"{listen}.click(); 1")
        b.wait(0.3)
        said("a second press does not stop the sound", f"{listen}.classList.contains('hearing')", False)
        # Alt+← goes back a page and does not move the video
        b.js("document.querySelector('video').currentTime = 20; 1")
        b.wait(0.3)
        b.js("dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', altKey: true, bubbles: true})); 1")
        b.wait(0.3)
        said("Alt+← also moves the video", "location.hash.length < 3 || document.querySelector('video').currentTime > 19")
        # pressing outside a window closes it; a drag that started inside does not
        home(b)
        b.js("document.querySelector('.settings-btn').click()")
        b.until("document.querySelector('.modal')")
        b.js("document.querySelector('.modal').dispatchEvent(new MouseEvent('mousedown', {bubbles: true})); document.querySelector('.scrim').dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));"
             " document.querySelector('.scrim').dispatchEvent(new MouseEvent('click', {bubbles: true})); 1")
        b.wait(0.3)
        said("a drag that ends outside the window closes it", "!!document.querySelector('.modal')")
        b.js("document.querySelector('.scrim').dispatchEvent(new MouseEvent('mousedown', {bubbles: true})); 1")
        b.wait(0.3)
        said("a press outside the window does not close it", "!document.querySelector('.modal')")
        # an episode that cannot be opened says so and offers a way on
        b.goto(b.js("location.origin") + "/#p/no_such_episode")
        b.wait(1)
        said("an episode that cannot be opened", "document.body.innerText.includes('无法打开本集') && document.body.innerText.includes('重试')")
        b.errors = [e for e in b.errors if not (e[0] == "http-404" and e[1].endswith("no_such_episode"))]  # asked for
        # a failure stored by an earlier version starts with the name of a Python class
        project_jobs(b)
        said("the name of a Python class is shown", "/\\w(Error|Exception):/.test(document.body.innerText)", False)
        # closing while episodes are processed asks first
        home(b)
        b.js("window.__closing(); 1")
        b.until("[...document.querySelectorAll('.modal .btn')].some((e) => e.innerText.trim() === '关闭')", 6)
        said("closing does not say what it cuts off", "document.querySelector('.modal').innerText.includes('正在处理')")

    def window_menu(b):
        home(b)
        b.js("dispatchEvent(new KeyboardEvent('keydown', {code: 'Space', key: ' ', altKey: true}))")
        b.until("document.querySelector('.win-menu')")
    views = {"home": home_cards, "home_all": home_all, "project": project_jobs, "job_running": job_running, "job_details": job_details, "inspector_follows": inspector_follows,
             "split_left_min": drag(".vsplit", 0.0, 0.5), "split_left_max": drag(".vsplit", 1.0, 0.5),
             "split_player_max": drag(".hsplit", 0.3, 1.0), "split_player_min": drag(".hsplit", 0.3, 0.0), "new_project": new_project, "add_episode": add_episode, "series_panel": series_panel,
             "episode_menu": episode_menu, "rename_episode": rename_episode,
             "settings_look": settings("look"), "settings_cloud": settings_cloud, "settings_place": settings_place, "settings_models": models_local, "settings_models_api": models_api, "settings_models_cloud": models_cloud, "settings_token": settings_token, "settings_account": settings_account,
             "settings_output": settings("output"), "settings_storage": settings("storage", "document.querySelector('.modal').innerText.includes('各集工作文件')"),
             "settings_usage": settings("usage", "document.querySelectorAll('.use-table').length === 2"), "settings_about": settings("about"), "settings_apply": settings_apply, "fullscreen": fullscreen, "editor_picture": editor_picture, "editor_split": editor_split, "editor_seek": editor_seek, "editor_folded": editor_folded, "editor": editor("long_names_s1"), "editor_whole_episode": editor("whole_episode_s2"),
             "editor_standalone": editor("standalone_s3"), "editor_line_full": editor_line(0), "editor_line_short": editor_line(1),
             "editor_line_song": editor_line(4), "editor_line_ja_left": editor_line(5), "editor_line_over_song": editor_line(11),
             "editor_line_asr_screen": editor_line(12), "editor_line_asr_guess": editor_line(13),
             "editor_multiselect": editor_multi, "glossary": glossary, "same_person": same_person, "flag_filter": flag_filter, "char_menu": char_menu, "banner_changes": banner_open, "update_dialog": update_dialog,
             "behaviour": behaviour, "window_menu": window_menu, "dropdown": dropdown, "ask_dialog": ask_dialog, "color_pop": color_pop, "undo_hint": undo_hint}
    # --only view1,view2: just those views, at one size (quick re-check while fixing)
    only = next((a.split("=", 1)[1].split(",") for a in sys.argv if a.startswith("--only=")), None)
    if only:
        views = {k: v for k, v in views.items() if k in only}
    pre_scroll = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--at=")), None)
    b = Browser()
    b.call("Page.addScriptToEvaluateOnNewDocument", source=FRAME_STUB)

    def one_size(w, h):
        b.size(w, h)
        for name, fn in views.items():
            try:
                fn(b)
                issues = b.js(audit) or []
                if name in ("dropdown", "job_details", "color_pop", "episode_menu", "undo_hint"):  # popups close on the scrolling below: a shot while open
                    b.shot(str(SHOTS / f"{w}x{h}_{name}_open.png"))
                if pre_scroll:  # --at=<css selector>: also a shot with that element scrolled into view
                    try:
                        b.until(f"document.querySelector({json.dumps(pre_scroll)})", 8)
                    except Exception:  # noqa: BLE001  (not on this view: the shot shows where it should be)
                        pass
                    b.js(f"(document.querySelector({json.dumps(pre_scroll)}) || document.body).scrollIntoView({{block: 'center'}})")
                    b.wait(0.3)
                    b.shot(str(SHOTS / f"{w}x{h}_{name}_at.png"))
                # scroll every scroll container to the end and audit again: content below the fold counts too
                b.js("document.querySelectorAll('.inspector, .list, .modal .body').forEach(e => e.scrollTop = e.scrollHeight)")
                b.wait(0.2)
                issues += [i for i in (b.js(audit) or []) if i not in issues]
            except Exception as e:  # a view that can't even be opened is a failure too
                issues = [["broken", str(e)[:300], ""]]
            b.shot(str(SHOTS / f"{w}x{h}_{name}.png"))
            for kind, el, detail in issues:
                ui_fail(name, f"{w}×{h}", f"[{kind}] {el} {detail}".strip())
            for kind, detail in b.take_errors():
                ui_fail(name, f"{w}×{h}", f"[{kind}] {detail}")
            # leave modals / selections behind
            b.js("localStorage.clear()")

    try:
        while True:
            try:
                kind, what = jobs.get_nowait()
            except queue.Empty:
                break
            one_size(*what) if kind == "size" else check_looks(b, views, base, what)
    finally:
        b.close()


# ---------------------------------------------------------------- 4a. themes and text sizes (设置 › 外观, 2026-11-10)

LOOK_VIEWS = ["home", "settings_look", "editor_line_full"]   # in every look
MORE_VIEWS = LOOK_VIEWS + ["window_menu", "settings_models", "series_panel", "editor_whole_episode", "dropdown", "ask_dialog", "color_pop", "editor_picture"]
STYLES = ["linear", "notion", "github", "things", "pi", "classic", "midnight", "paper"]  # dubduo/themes.py (tests/test_appearance.py keeps them in step with the CSS)
# (style, mode, size, views): every look at the standard size; the other sizes in two unlike looks
LOOK_RUNS = [(st, m, "standard", LOOK_VIEWS) for m in ("dark", "light") for st in STYLES] + \
    [("linear", "light", "large", MORE_VIEWS), ("paper", "dark", "large", MORE_VIEWS), ("linear", "dark", "compact", MORE_VIEWS), ("things", "light", "compact", LOOK_VIEWS)]
# text and its background, in every theme: normal text needs 4.5:1 (WCAG AA); text on the accent colour 3:1 (buttons, bold)
CONTRAST = [(fg, bg, 4.5) for fg in ("--text", "--dim", "--faint") for bg in ("--bg", "--panel")] + \
    [("--text", "--raised", 4.5), ("--dim", "--raised", 4.5), ("--text", "--field", 4.5), ("--tip-text", "--tip-bg", 4.5), ("--on-soft", "--accent-soft", 4.5),
     ("--ok-text", "--ok-tint", 4.5), ("--warn-text", "--warn-tint", 4.5), ("--bad-text", "--bad-tint", 4.5), ("--blue-text", "--blue-tint", 4.5),
     ("--accent", "--panel", 3), ("--on-accent", "--accent", 3), ("--on-accent", "--bad", 3)]


def contrast_js(look, fg, bg):
    """JS giving the contrast ratio of two colour tokens as the look `look` defines them (resolved by the browser)."""
    return ("(() => { const d = document.createElement('div'); d.dataset.look = %s; document.body.appendChild(d); "
            "const rgb = (v) => { d.style.color = `var(${v})`; const c = document.createElement('canvas').getContext('2d'); "
            "for (const x of v === '--panel' ? ['--panel'] : ['--panel', v]) { d.style.color = `var(${x})`; c.fillStyle = getComputedStyle(d).color; c.fillRect(0, 0, 1, 1); } "  # a tint is see-through: as it looks on a panel
            "return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3); }; "
            "const L = (c) => { const [r, g, b] = c.map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; }; "
            "const a = L(rgb(%s)), b = L(rgb(%s)); d.remove(); return Math.round((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) * 100) / 100; })()"
            % (json.dumps(look), json.dumps(fg), json.dumps(bg)))


def check_looks(b, views, base, runs):
    """Each look: its colours readable (contrast of every text token on its backgrounds), and the main views audited
    and photographed in it. The large text size: nothing cut off or spilling out."""
    audit = (ROOT / "tests" / "audit.js").read_text(encoding="utf-8")
    w, h = 1366, 768
    b.size(w, h)
    b.goto(base + "/")  # the tokens exist only on a DubDuo page
    b.until("document.querySelector('.home')")
    for style, mode, size, names in runs:
        look = f"{style}-{mode}"
        for fg, bg, need in CONTRAST if size == "standard" else []:
            r = b.js(contrast_js(look, fg, bg))
            if r is None or r < need:
                ui_fail("look_" + look, "colours", f"[contrast] {fg} on {bg} is {r}:1, needs {need}:1")
        # as the server would serve it: through the settings, so the page is drawn in it from the start
        req(base, "PUT", "/api/settings", {"style": style, "mode": mode, "ui_size": size})
        for name in names:
            tag = f"{name}@{look}-{size}"
            try:
                views[name](b)
                got = b.js("[document.documentElement.dataset.look, document.documentElement.dataset.size]")
                if got != [look, size]:
                    raise AssertionError(f"page shows {got}, settings say {[look, size]}")
                issues = b.js(audit) or []
                b.shot(str(SHOTS / f"{w}x{h}_{name}_{look}_{size}.png"))
            except Exception as e:  # noqa: BLE001
                issues = [["broken", str(e)[:300], ""]]
            for kind, el, detail in issues:
                ui_fail(tag, f"{w}×{h}", f"[{kind}] {el} {detail}".strip())
            for kind, detail in b.take_errors():
                ui_fail(tag, f"{w}×{h}", f"[{kind}] {detail}")
            b.js("location.protocol.startsWith('http') && localStorage.clear()")
    req(base, "PUT", "/api/settings", {"style": "linear", "mode": "light", "ui_size": "standard"})


# ---------------------------------------------------------------- 4b. what the screens look like now vs. the last commit

BASE = OUT / "baseline"      # the screenshots of the last commit (written by the post-commit hook: check.py --accept)
CHANGES = OUT / "changes"    # before | after of every region that changed, red frame around it


def report_changes():
    """Rules catch the kinds of defect someone thought of; this catches the rest. Every region of every screen that
    looks different from the last commit is listed with a before | after picture, so a change nobody meant to make
    (a restyled control that also restyles something elsewhere) is seen before the commit, not by the user."""
    try:
        from PIL import Image, ImageChops, ImageDraw
    except ImportError:
        say("  (Pillow not installed: no comparison with the last commit)")
        return
    if CHANGES.exists():
        for f in CHANGES.glob("*.png"):
            f.unlink()
    if not BASE.exists():
        say("  (no screenshots of the last commit yet: the next commit records them)")
        return
    CHANGES.mkdir(parents=True, exist_ok=True)
    changed = {}
    for shot in sorted(SHOTS.glob("*.png")):
        old = BASE / shot.name
        if not old.exists():
            changed.setdefault(shot.stem.split("_", 1)[1], []).append("new screen")
            continue
        a, b = Image.open(old).convert("RGB"), Image.open(shot).convert("RGB")
        if a.size != b.size:
            changed.setdefault(shot.stem.split("_", 1)[1], []).append("size changed")
            continue
        diff = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 24 else 0)
        box = diff.getbbox()
        if not box:
            continue
        x0, y0, x1, y1 = box
        pad = 24
        crop = (max(0, x0 - pad), max(0, y0 - pad), min(a.width, x1 + pad), min(a.height, y1 + pad))
        ca, cb = a.crop(crop), b.crop(crop)
        for im in (ca, cb):
            ImageDraw.Draw(im).rectangle((x0 - crop[0], y0 - crop[1], x1 - crop[0], y1 - crop[1]), outline=(255, 40, 40), width=2)
        pair = Image.new("RGB", (ca.width * 2 + 12, ca.height), (255, 255, 255))
        pair.paste(ca, (0, 0))
        pair.paste(cb, (ca.width + 12, 0))
        pair.save(CHANGES / shot.name)
        changed.setdefault(shot.stem.split("_", 1)[1], []).append(f"{shot.stem.split('_')[0]} at ({x0},{y0})–({x1},{y1})")
    if not changed:
        say("  screens: identical to the last commit")
        return
    say(f"  screens that look different from the last commit (before | after in {CHANGES}) — look at every one; "
        "each change must be one this commit means to make:")
    for view, where in sorted(changed.items()):
        say(f"    · {view}: {where[0]}" + (f" (+{len(where) - 1} more sizes)" if len(where) > 1 else ""))


def accept_shots():
    """post-commit: the screenshots of the run that let this commit through become the new 'last commit'."""
    import shutil
    run = json.loads((OUT / "last_run.json").read_text(encoding="utf-8")) if (OUT / "last_run.json").exists() else {}
    head = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if not run.get("full") or not run.get("clean") or run.get("tree") != head:
        say("[DubDuo] the last check run was partial, failed or of other files: screenshots of this commit not recorded")
        return 0
    if BASE.exists():
        shutil.rmtree(BASE)
    shutil.copytree(SHOTS, BASE)
    say(f"[DubDuo] screenshots of this commit recorded ({len(list(BASE.glob('*.png')))})")
    return 0


def main():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    if "--accept" in sys.argv:
        return accept_shots()
    quick = any(a.startswith(("--only=", "--at=")) for a in sys.argv)  # a look at some views while fixing: no unit tests
    check_syntax()
    if not quick and "--no-units" not in sys.argv and "--syntax" not in sys.argv:
        check_units()
    check_copy()
    check_actions()
    check_rules()
    check_css()
    if "--syntax" in sys.argv:
        return finish(t0)
    say("2/4 fixture")
    sys.path.insert(0, str(ROOT / "tests"))
    fx = subprocess.run([PY, str(ROOT / "tests" / "fixture.py"), str(OUT / "home")], cwd=ROOT, capture_output=True, text=True,
                        encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if fx.returncode:
        fail("fixture", fx.stderr[-800:])
        return finish(t0)
    fx = json.loads((OUT / "home" / "fixture.json").read_text(encoding="utf-8"))
    proc, base = start_server(OUT / "home")
    try:
        check_api(base, fx)
        if "--fast" not in sys.argv:
            proc.terminate()
            proc.wait()
            check_ui(fx)
    finally:
        proc.terminate()
    return finish(t0)


def finish(t0):
    full = not any(a in ("--fast", "--syntax") or a.startswith(("--only=", "--at=", "--size=", "--no-", "--looks")) for a in sys.argv)
    tree = subprocess.run(["git", "write-tree"], cwd=ROOT, capture_output=True, text=True).stdout.strip()  # the staged files
    (OUT / "last_run.json").write_text(json.dumps({"full": full, "clean": not problems, "tree": tree}), encoding="utf-8")
    say("")
    if problems:
        say(f"✗ {len(problems)} problem(s) in {time.time() - t0:.0f}s. Screenshots: {SHOTS}")
        return 1
    say(f"✓ all checks passed in {time.time() - t0:.0f}s. Screenshots: {SHOTS}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
