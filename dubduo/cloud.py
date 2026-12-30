"""Running the heavy steps on Modal instead of this computer's graphics card (设置 › 模型).

The user's own Modal account does the work: 30 dollars of computing a month are free, and with the spend limit at 0 it
simply refuses when they are used up. What runs there is cloud_app.py; this file signs in, puts it there, sends the
work and brings back the results. The voices, the lines and the sound go to that account, and of the picture a silent miniature
with three pictures a second (mouth.py) and the strip with burned-in subtitles (proofread.py).

Nothing here falls back to the other place by itself: a step the user sent to the cloud either runs there or fails with
a sentence that says why, and the user decides.
"""
import functools
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path

from . import control, paths, settings, usage

SEPARATORS = 6    # pieces of a soundtrack separated side by side
WORKERS = {"qwen": 32, "index": 7, "drama": 4}   # lines under way at once: two batches of Qwen, or one line per machine
TOKEN_FILE = Path(os.environ.get("MODAL_CONFIG_PATH") or Path.home() / ".modal.toml")
CLASSES = {"qwen": "Qwen", "index": "Index", "drama": "Drama"}


class CloudError(RuntimeError):
    """A sentence for the user."""


def on(cfg=None):
    """Whether the models run in the cloud. All of them or none: who chose the cloud wants it fast and this computer cool."""
    return (cfg or settings.load())["compute"]["where"] == "cloud"


def translates(cfg=None):
    """Whether the language model runs in the cloud account too: yes with the cloud, unless a service with its own key is chosen."""
    cfg = cfg or settings.load()
    return on(cfg) and cfg["llm"].get("via") != "api"


# ---------------------------------------------------------------- account

NONE = "-"   # settings compute.account: signed out in DubDuo


def _profiles():
    """The accounts signed in on this computer, from Modal's own file (the one its command line writes)."""
    try:
        import tomllib
        d = tomllib.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {n: p for n, p in d.items() if isinstance(p, dict) and p.get("token_id") and p.get("token_secret")}


def _from_env():
    return bool(os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET"))


def _token():
    """(token id, secret, workspace) of the account chosen in the settings, or None."""
    if _from_env():
        return os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"], ""
    all_, name = _profiles(), settings.load()["compute"]["account"]
    if name == NONE:
        return None
    if name not in all_:
        name = next((n for n, p in all_.items() if p.get("active")), next(iter(all_), None))
    p = all_.get(name)
    return (p["token_id"], p["token_secret"], name) if p else None


def choose(name):
    """Use this account of the ones signed in on this computer; "" signs out. Modal's own file is left as it is."""
    if name and name not in _profiles():
        raise CloudError("此电脑上没有该账户，请重新添加。")
    settings.save({"compute": {"account": name or NONE}})
    _seen.clear()
    if _deploy["state"] == "error":
        _deploy.update(state="idle", error="")


def _keep(token_id, secret, name):
    """A new account goes into Modal's file next to the others; which one its command line uses stays as it was."""
    from modal.config import _store_user_config
    old = _profiles()
    _store_user_config({"token_id": token_id, "token_secret": secret}, profile=name,
                       active_profile=None if any(p.get("active") for p in old.values()) else name)
    choose(name)


def add_token(token_id, secret):
    """An account by a token made on Modal's website, for a computer whose browser cannot sign in. Asked for its name first:
    a token that does not work is not kept."""
    import modal
    if not token_id.startswith("ak-") or not secret.startswith("as-"):
        raise CloudError("令牌格式不正确：Token ID 以 ak- 开头，Token Secret 以 as- 开头。")
    try:
        w = modal.Workspace.from_context(client=modal.Client.from_credentials(token_id, secret))
        w.hydrate()
        name = w.name or "default"
    except Exception as e:  # noqa: BLE001
        raise CloudError("Modal 未接受此令牌，请检查是否完整复制，或在 Modal 网站重新生成。" if isinstance(e, modal.exception.AuthError) else explain(e)) from e
    _keep(token_id, secret, name)


_client = {"id": None, "client": None}
_lock = threading.RLock()


def client():
    t = _token()
    if not t:
        raise CloudError("尚未连接 Modal 账号，请在「设置 › 模型」中连接。")
    with _lock:
        if _client["id"] != t[0]:
            import modal
            _client.update(client=modal.Client.from_credentials(t[0], t[1]), id=t[0])
        return _client["client"]


def explain(e):
    """What went wrong, as a sentence that says what can be done."""
    import modal.exception as m
    if isinstance(e, CloudError):
        return str(e)
    text = " ".join(str(e).split())
    low = text.lower()
    if isinstance(e, m.AuthError):
        return "Modal 拒绝了登录信息，令牌可能已撤销。请在「设置 › 模型」中重新连接账号。"
    if any(w in low for w in ("spend limit", "spending limit", "budget", "billing", "out of credit", "insufficient credit")):
        return "Modal 本月的免费额度已用完，或已达到账号的消费上限。可等待下月额度恢复，或在「设置 › 模型」中将处理位置改为本机。"
    if isinstance(e, (m.ConnectionError, ConnectionError, TimeoutError)) and not isinstance(e, m.FunctionTimeoutError):
        return "无法连接 Modal，请检查网络后重试，或在「设置 › 模型」中将处理位置改为本机。"
    if isinstance(e, m.ImageBuildError):
        return f"云端环境未能建立：{text[:300]}"
    if isinstance(e, m.FunctionTimeoutError):
        return "云端处理超时，请重试。"
    return f"云端处理出错：{text[:300] or type(e).__name__}"


_flow = {"state": "idle", "url": "", "code": "", "error": ""}


def connect():
    """Start Modal's sign-in: returns {url, code} for the browser; the token is stored when the user has agreed there."""
    if _flow["state"] == "waiting":
        return dict(_flow)
    _flow.update(state="starting", url="", code="", error="")
    ready = threading.Event()

    def run():
        try:
            import modal
            from modal.token_flow import TokenFlow
            with modal.Client.anonymous("https://api.modal.com") as c:
                flow = TokenFlow(c)
                with flow.start("dubduo") as (_, url, code):
                    _flow.update(state="waiting", url=url, code=code or "")
                    ready.set()
                    end, got = time.time() + 600, None
                    while got is None and time.time() < end and _flow["state"] == "waiting":
                        got = flow.finish(timeout=20)
            if got is None:
                _flow.update(state="idle" if _flow["state"] != "waiting" else "error", error="等待登录超时，请重新连接。")
                return
            _keep(got.token_id, got.token_secret, got.workspace_username or "default")
            _flow.update(state="done")
        except Exception as e:  # noqa: BLE001  (shown in the settings window)
            _flow.update(state="error", error=explain(e))
        finally:
            ready.set()
    threading.Thread(target=run, daemon=True, name="dubduo-modal-login").start()
    ready.wait(20)
    return dict(_flow)


def cancel_connect():
    if _flow["state"] == "waiting":
        _flow["state"] = "cancelled"


_seen = {}  # the last answer about the account: {"at", "ok", "error", "used", "credit"}


def _account(fresh=False):
    """Signed in, and what this month has used. Asked at most once a minute."""
    if not fresh and _seen and time.time() - _seen["at"] < 60:
        return _seen
    try:
        import modal
        s = modal.Workspace.from_context(client=client()).billing.summary()
        used = float(sum(-v for k, v in s.adjustments.items() if "credit" in str(k).lower())) + float(s.billed_cost)
        _seen.update(at=time.time(), ok=True, error="", used=round(max(used, 0.0), 2))
    except Exception as e:  # noqa: BLE001
        _seen.update(at=time.time(), ok=False, error=explain(e), used=None)
    return _seen


def status(fresh=False):
    """For the settings window. Answers at once except for the account, which takes about a second."""
    t = _token()
    out = {"connected": bool(t), "workspace": t[2] if t else "", "flow": dict(_flow), "deploy": deployment(),
           "limit": settings.load()["compute"]["limit"], "accounts": [] if _from_env() else list(_profiles()), "env": _from_env()}
    if t:
        a = _account(fresh)
        out.update(ok=a["ok"], error=a["error"], used=a["used"])
    return out


# ---------------------------------------------------------------- putting cloud_app.py there

MEMO = paths.WORKSPACE / "cloud.json"
SHIPPED = ("cloud_app.py", "cloud_machine.py", "separate.py", "asr.py", "media.py", "models.py", "paths.py", "control.py", "lazy.py",
           "analysis.py", "voiceprint.py", "prosody.py", "emotion.py", "mouth.py", "watermark.py", "dialogue.py", "proofread.py")
SHIPPED_LLM = ("cloud_llm.py", "cloud_machine.py")
_deploy = {"state": "idle", "error": "", "since": 0.0, "log": ""}
_deploying = threading.Lock()


@functools.lru_cache  # as this program was started: with files changed since, it would put its old code there under the new number
def _version(files=SHIPPED):
    here = Path(__file__).parent
    h = hashlib.sha256()
    for n in files:
        h.update((here / n).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def _remember(d):
    MEMO.parent.mkdir(parents=True, exist_ok=True)
    MEMO.write_text(json.dumps(d), encoding="utf-8")


_version(), _version(SHIPPED_LLM)


def _memo():
    try:
        return json.loads(MEMO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def deployment():
    """{state: ready / outdated / missing / working / error, …}"""
    if _deploy["state"] in ("working", "error"):
        return {**_deploy, "seconds": round(time.time() - _deploy["since"]), "first": not _memo().get("built")}
    t, m = _token(), _memo()
    if not t or m.get("account") != t[0]:
        return {"state": "missing"}
    llm = not translates() or m.get("llm") == _version(SHIPPED_LLM)
    return {"state": "ready" if m.get("version") == _version() and llm else "outdated"}


def deploy():
    """Put the current cloud_app.py into the account. The first time Modal builds the environments (about ten
    minutes, on its machines); afterwards seconds."""
    with _deploying:
        if deployment()["state"] == "ready":
            return
        t = _token()
        _deploy.update(state="working", error="", since=time.time())
        try:
            from . import cloud_app, cloud_llm
            old = _memo() if _memo().get("account") == t[0] else {}
            new = {"account": t[0], "built": True, "fetched": old.get("fetched", []), "llm": old.get("llm")}
            if old.get("version") != _version():
                cloud_app.app.deploy(client=client(), tag=_version())
            _remember({**new, "version": _version(), "at": round(time.time())})
            _function("fetch_small").spawn()   # weights from slower sources: not while a graphics card waits for them (430 MB, 5 minutes)
            if translates() and old.get("llm") != _version(SHIPPED_LLM):
                cloud_llm.app.deploy(client=client(), tag=_version(SHIPPED_LLM))
                _remember({**_memo(), "llm": _version(SHIPPED_LLM)})
                _llm(settings.load()["llm"]["cloud"]).chat.spawn(None)  # its first start is long and is stored: now, not when an episode waits
            _deploy.update(state="idle")
        except Exception as e:  # noqa: BLE001
            _deploy.update(state="error", error=explain(e))
            raise CloudError(_deploy["error"]) from e


def deploy_later():
    """The user chose the cloud: get it ready now, not when the first episode waits for it."""
    if os.environ.get("DUBDUO_CHECK_JOBS"):
        return  # the interface test server (scripts/check.py) never touches the account
    if _token() and _deploy["state"] != "working" and deployment()["state"] != "ready":
        _deploy.update(state="working", error="", since=time.time())
        threading.Thread(target=lambda: _quiet(deploy), daemon=True, name="dubduo-modal-deploy").start()


def _quiet(fn):
    try:
        fn()
    except CloudError as e:
        print("cloud:", e)


def within_limit():
    """The user's own limit for the month (设置 › 模型). Modal's figure is some hours behind, so it can be passed a little."""
    limit = settings.load()["compute"]["limit"]
    used = _account()["used"] if limit else None
    if used is not None and used >= limit:
        raise CloudError(f"本月云端用量 {used:.2f} 美元，已达到设定的上限 {limit:g} 美元。可在「设置 › 模型」中调整上限，或将处理位置改为本机。")


def ensure(say=lambda m: None):
    """Before work is sent: signed in, and the program there is the one this version of DubDuo expects."""
    client()
    within_limit()
    state = deployment()["state"]
    if state == "ready":
        return
    say("正在准备云端环境，首次约需 10 分钟…" if not _memo().get("built") else "正在更新云端环境…")
    err = []

    def run():
        try:
            deploy()
        except CloudError as e:
            err.append(e)
    t = threading.Thread(target=run, daemon=True, name="dubduo-modal-deploy")
    t.start()
    control.wait(t)
    if err:
        raise err[0]


# ---------------------------------------------------------------- calls

def _name():
    from .cloud_app import NAME
    return NAME


_calls, _leaving = set(), threading.Event()


def leave(wait=3.0):
    """The program is closing: end what is still at work in the account. The job itself is not told, so that it is found
    interrupted, not failed, when the program is opened again."""
    _leaving.set()
    left = [threading.Thread(target=_cancel, args=(c,), daemon=True) for c in list(_calls)]
    for t in left:
        t.start()
    end = time.monotonic() + wait
    for t in left:
        t.join(max(end - time.monotonic(), 0))


def _cancel(call):
    try:
        call.cancel()
    except Exception:  # noqa: BLE001  (already finished, or no connection: it ends on its own)
        pass


def _wait(call):
    """The result of a spawned call. Stopping the job cancels it there, so it costs nothing more."""
    _calls.add(call)
    try:
        while True:
            try:
                return call.get(timeout=1)
            except TimeoutError:
                control.check(pause=False)
    except BaseException as e:
        if _leaving.is_set():
            time.sleep(60)  # cancelled by leave(): the process ends any moment
        if isinstance(e, control.Stopped):
            _cancel(call)
        raise
    finally:
        _calls.discard(call)


_last = {"at": 0.0}   # when a voice model last answered


def warm_now():
    """Whether the voice model's machines are still up from the last line."""
    from .cloud_app import IDLE
    return time.time() - _last["at"] < IDLE - 15


def busy():
    """Calls under way in the account."""
    return len(_calls)


def _call(fn, *args, gpu=""):
    """gpu: the kind of work (cloud_app.GPU), to record the card it uses."""
    from .cloud_app import GPU, IDLE, SHORT, VoiceGone
    meter = usage.current() if gpu else None
    for attempt in range(3):
        try:
            out = _wait(fn.spawn(*args))
            if not gpu:
                return out
            if gpu in CLASSES:
                _last["at"] = time.time()
            # right after an update a machine with the previous version may still answer: it does not report its times
            out, machine = out if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], tuple) else (out, None)
            if meter and machine:
                meter.ran(gpu, GPU[gpu], SHORT if gpu == "separate" else 60 if gpu in ("tools", "speech") else IDLE, *machine)
            return out
        except VoiceGone:
            raise
        except Exception as e:  # noqa: BLE001
            import modal.exception as m
            # a dropped connection or a machine Modal took back: the same line again. Anything else is reported at once
            if attempt < 2 and isinstance(e, (m.ConnectionError, m.InternalFailure, m.ServiceError, ConnectionError)):
                control.sleep(2 + 4 * attempt)
                continue
            raise CloudError(explain(e)) from e


def _llm_name():
    from .cloud_llm import NAME
    return NAME


def _function(name, app=None):
    import modal
    return modal.Function.from_name(app or _name(), name, client=client())


def _flac(x, sr, depth=16):
    import numpy as np
    import soundfile as sf
    b = io.BytesIO()
    sf.write(b, np.clip(np.asarray(x, dtype=np.float32), -1, 1), sr, format="FLAC", subtype=f"PCM_{depth}")
    return b.getvalue()


def separate(audio, out_dir, model, overlap, say=lambda m: None, first=lambda: None, progress=lambda done, of: None):
    """The same files separate.run leaves behind, made in the cloud. vocals.flac last: its existing means it is done.

    One card takes almost half the video's length (12 minutes: 5.5, 2026-12-30). So the soundtrack is cut into pieces of about
    two minutes and several cards work side by side: the same card time, hardly dearer, and done as soon as one piece is."""
    import numpy as np
    import soundfile as sf

    from . import media
    from . import separate as sep
    ensure(say)
    out_dir, fn = Path(out_dir), _function("separate")
    x, sr = sf.read(str(audio), dtype="float32", always_2d=True)
    cuts = pieces(len(x), sr)
    jobs = [functools.partial(_piece, fn, x[max(a - MARGIN * sr, 0): b + MARGIN * sr], sr, model, overlap) for a, b in cuts]
    vocals, fade = np.zeros_like(x), FADE * sr
    began, back = threading.Event(), []
    progress(0, len(jobs))

    def noted(job):
        out = job()
        back.append(1)
        progress(len(back), len(cuts))
        if not began.is_set():
            began.set()
            first()  # the first piece is back: the others follow within seconds
        return out
    jobs = [functools.partial(noted, j) for j in jobs]
    for (a, b), v in zip(cuts, side_by_side(jobs)):
        lo = max(a - MARGIN * sr, 0)
        a0, b1 = max(a - fade, 0), min(b + fade, len(x), lo + len(v))  # neighbours overlap by 2 * fade and are blended there
        w = np.ones(b1 - a0, np.float32)
        if a:
            w[:2 * fade] = np.linspace(0, 1, 2 * fade, dtype=np.float32)
        if b < len(x):
            w[-2 * fade:] = np.linspace(1, 0, 2 * fade, dtype=np.float32)
        vocals[a0:b1] += v[a0 - lo:b1 - lo] * w[:, None]
    sf.write(str(out_dir / "bgm.part.flac"), x - vocals, sr, subtype="PCM_16")
    (out_dir / "bgm.peaks50.json").unlink(missing_ok=True)
    media.peaks(out_dir / "bgm.part.flac", cache=out_dir / "bgm.peaks50.json")
    (out_dir / "bgm.part.flac").unlink()
    # like audio-separator for a whole file: lowered as a whole when it is too loud for the file; sep.scale measures by how much
    vocals *= min(1.0, 0.9 / max(float(np.abs(vocals).max()), 1e-9))
    tmp = out_dir / "vocals.part.flac"
    sf.write(str(tmp), vocals, sr, subtype="PCM_24")
    paths.replace(tmp, out_dir / "vocals.flac")
    sep.scale(out_dir)
    return out_dir / "vocals.flac"


PIECE, MARGIN, FADE = 120, 4, 1   # seconds: one piece, what it hears beyond its ends, half of the blend between two


def pieces(n, sr):
    """Where to cut n samples: at most SEPARATORS pieces, none much shorter than PIECE seconds."""
    k = min(max(round(n / sr / PIECE), 1), SEPARATORS)
    edges = [n * i // k for i in range(k + 1)]
    return list(zip(edges, edges[1:]))


def _piece(fn, x, sr, model, overlap):
    """The voices of one piece, as loud as they are in the soundtrack: each piece may have been lowered by its own factor."""
    import numpy as np
    v, _ = _read(_call(fn, _flac(x, sr), model, overlap, gpu="separate")["vocals.flac"])
    n = min(len(x), len(v))
    x, v = x[:n], v[:n]
    if float(np.abs(v).max(initial=0)) > 0.89:
        v = v * min(max(float(np.sum(x * v)) / float(np.sum(v * v)), 1.0), 2.0)
    return v


def _read(data):
    import soundfile as sf
    return sf.read(io.BytesIO(data), dtype="float32", always_2d=True)


def side_by_side(jobs, at_once=10):
    """The results of several cloud calls made at once, in order. Stopping the job, or one that fails, ends them all."""
    from concurrent.futures import ThreadPoolExecutor
    outer, over = control.current(), threading.Event()

    def check(pause=True):
        if over.is_set():
            raise control.Stopped()
        if outer:
            outer(pause)

    def run(job):
        control.bind(check)
        try:
            return job()
        except BaseException:
            over.set()
            raise
    with ThreadPoolExecutor(min(len(jobs), at_once), thread_name_prefix="dubduo-cloud") as pool:
        done = [pool.submit(run, j) for j in jobs]
    failed = [f.exception() for f in done if f.exception()]
    if failed:  # the reason, not the calls that were ended because of it
        raise next((e for e in failed if not isinstance(e, control.Stopped)), failed[0])
    return [f.result() for f in done]


def whisper(what, model, clips, lang, progress=None, batch=64):
    """asr.on_model in the cloud: 16 kHz clips in, the same list out."""
    ensure()
    fn, out = _function("whisper"), []
    for i in range(0, len(clips), batch):
        out += _call(fn, what, model, [_flac(c, 16000) for c in clips[i:i + batch]], lang, gpu="whisper")
        if progress:
            progress(min(i + batch, len(clips)) / len(clips))
    return out


def _tools():
    import modal
    return modal.Cls.from_name(_name(), "Tools", client=client())()


def tools(what, clips, sr, batch, progress=None):
    """analysis.here in the cloud: the same list out. Several machines at once when there is much to measure."""
    from . import analysis
    ensure()
    card = what in analysis.GPU
    fn, kind = (_function("tools_gpu"), "speech") if card else (_tools().measure, "tools")
    done = [0]

    def some(part):  # 24 bits: in 16, the quiet parts of a clip are rounded so far that its voiceprint changes (0.97 alike)
        got = _call(fn, what, [_flac(c, sr, 24) for c in part] if sr else part, sr, gpu=kind)
        done[0] += len(part)
        if progress:
            progress(done[0] / len(clips))
        return got
    return [r for part in side_by_side([functools.partial(some, clips[i:i + batch]) for i in range(0, len(clips), batch)], 16) for r in part]


_warm = {"at": 0.0}


def warm(cfg=None):
    """Start the language model's machine ahead of the first question: it needs a while, and other steps are at work meanwhile."""
    if not translates(cfg) or time.time() - _warm["at"] < 60:
        return
    _warm["at"] = time.time()

    def run():
        try:
            ensure()
            _llm((cfg or settings.load())["llm"]["cloud"]).chat.spawn(None)
        except Exception as e:  # noqa: BLE001  (only a head start; the question itself reports what is wrong)
            print("cloud:", repr(e)[:300])
    threading.Thread(target=run, daemon=True, name="dubduo-llm-warm").start()


def ahead(step, cfg=None):
    """Start the machines of a step to come while the one before it is at work: each start is about 40 seconds of waiting."""
    cfg = cfg or settings.load()
    if not on(cfg):
        return

    def run():
        try:
            if step == "transcribe":
                _function("whisper").spawn("transcribe", cfg["asr"]["model"], [], "ja")
            elif step == "qc":
                from . import qc
                _function("whisper").spawn("listen", qc.ASR_MODEL, [], "en")
            elif step == "mix" and cfg.get("watermark", True):
                _function("tools_gpu").spawn("mark", [], 16000)
            elif step == "voice" and settings.TTS_MODELS[cfg["tts"]["model"]]["engine"] != "drama":  # that one has a single, dear machine
                v = Voice(cfg["tts"]["model"])
                for _ in range(1 if v.kind == "qwen" else WORKERS[v.kind]):
                    v.obj.speak.spawn(None)
        except Exception as e:  # noqa: BLE001  (only a head start)
            print("cloud:", repr(e)[:300])
    threading.Thread(target=run, daemon=True, name="dubduo-ahead").start()


def _fetched(fn, model):
    """The big models are fetched into the account once, without a graphics card waiting for them."""
    if model not in _memo().get("fetched", []):
        _call(_function(fn, _llm_name() if fn == "fetch_llm" else None), *([model] if fn == "fetch_llm" else []))
        _remember({**_memo(), "fetched": [*_memo().get("fetched", []), model]})


def _llm(model):
    import modal
    _fetched("fetch_llm", model)
    return modal.Cls.from_name(_llm_name(), "Llm", client=client())(model_id=model)


def chat(model, body):
    """One question to the language model in the cloud: an OpenAI request in, the answer in the same form out."""
    ensure()
    k = object()
    _asked[k] = time.time()
    try:
        return _call(_llm(model).chat, body, gpu="llm")
    finally:
        del _asked[k]


_asked = {}   # questions under way → since when


def starting():
    """What to tell the user when an answer takes longer than any question needs: the machine is still starting."""
    first = min(list(_asked.values()), default=None)
    return "云端翻译模型正在启动，首次使用约需 8 分钟，之后约需半分钟" if first and time.time() - first > 45 else ""


class Voice:
    """One voice model in the cloud. speak() may be called from several threads: each call gets a container."""

    def __init__(self, model_id):
        import modal
        self.info = settings.TTS_MODELS[model_id]
        self.kind, self.model_id = self.info["engine"], model_id
        ensure()
        if self.kind == "drama":
            _fetched("fetch_drama", model_id)
        cls = modal.Cls.from_name(_name(), CLASSES[self.kind], client=client())
        self.obj = cls(model_id=model_id) if self.kind == "qwen" else cls()
        self.dict = modal.Dict.from_name("dubduo-voices", create_if_missing=True, client=client())
        self.sent, self.lock = set(), threading.Lock()

    def _send(self, key, flac, again=False):
        with self.lock:
            if again or key not in self.sent:
                if again or not self.dict.contains(key):
                    self.dict.put(key, flac)
                self.sent.add(key)

    def speak(self, line, voice, sr):
        """line as in cloud_app (without "voice"); voice: the character's reference audio. → (samples, rate)"""
        import soundfile as sf

        from .cloud_app import VoiceGone
        flac = _flac(voice, sr)
        key = hashlib.sha256(flac).hexdigest()[:32]
        self._send(key, flac)
        line = {**line, "voice": key, "act": None if line.get("act") is None else _flac(line["act"], sr)}
        try:
            data = _call(self.obj.speak, line, gpu=self.kind)
        except VoiceGone:
            self._send(key, flac, again=True)
            data = _call(self.obj.speak, line, gpu=self.kind)
        x, rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        return x.mean(axis=1), rate
