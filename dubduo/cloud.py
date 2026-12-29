"""Running the heavy steps on Modal instead of this computer's graphics card (设置 › 处理位置).

The user's own Modal account does the work: 30 dollars of computing a month are free, and with the spend limit at 0 it
simply refuses when they are used up. What runs there is cloud_app.py; this file signs in, puts it there, sends the
work and brings back the results. The voices, the lines and the sound go to that account, the picture never does.

Nothing here falls back to the other place by itself: a step the user sent to the cloud either runs there or fails with
a sentence that says why, and the user decides.
"""
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path

from . import control, paths, settings, usage

STEPS = ("separate", "asr", "voice")
WORKERS = 4       # voice containers side by side (cloud_app max_containers)
TOKEN_FILE = Path(os.environ.get("MODAL_CONFIG_PATH") or Path.home() / ".modal.toml")
CLASSES = {"qwen": "Qwen", "index": "Index", "drama": "Drama"}


class CloudError(RuntimeError):
    """A sentence for the user."""


def uses(step, cfg=None):
    """Whether this step runs in the cloud with the current settings."""
    c = (cfg or settings.load())["compute"]
    return c["where"] == "cloud" and bool(c.get(step, True))


# ---------------------------------------------------------------- account

def _token():
    """(token id, secret, workspace) from Modal's own file (the one its command line writes), or None."""
    if os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET"):
        return os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"], ""
    try:
        import tomllib
        profiles = tomllib.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name = next((n for n, p in profiles.items() if isinstance(p, dict) and p.get("active")), next(iter(profiles), None))
    p = profiles.get(name) or {}
    return (p["token_id"], p["token_secret"], name) if p.get("token_id") and p.get("token_secret") else None


_client = {"id": None, "client": None}
_lock = threading.RLock()


def client():
    t = _token()
    if not t:
        raise CloudError("尚未连接 Modal 账号，请在「设置 › 处理位置」中连接。")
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
        return "Modal 拒绝了登录信息，令牌可能已撤销。请在「设置 › 处理位置」中重新连接账号。"
    if any(w in low for w in ("spend limit", "spending limit", "budget", "billing", "out of credit", "insufficient credit")):
        return "Modal 本月的免费额度已用完，或已达到账号的消费上限。可等待下月额度恢复，或在「设置 › 处理位置」中改为本机处理。"
    if isinstance(e, (m.ConnectionError, ConnectionError, TimeoutError)) and not isinstance(e, m.FunctionTimeoutError):
        return "无法连接 Modal，请检查网络后重试，或在「设置 › 处理位置」中改为本机处理。"
    if isinstance(e, m.ImageBuildError):
        return f"云端环境未能建立：{text[:300]}"
    if isinstance(e, m.FunctionTimeoutError):
        return "云端处理超时，请重试。"
    return f"云端处理出错：{type(e).__name__}: {text[:300]}"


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
            from modal.config import _store_user_config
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
            name = got.workspace_username or "default"
            _store_user_config({"token_id": got.token_id, "token_secret": got.token_secret}, profile=name, active_profile=name)
            _seen.clear()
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
    out = {"connected": bool(t), "workspace": t[2] if t else "", "flow": dict(_flow), "deploy": deployment(), "credit": 30}
    if t:
        a = _account(fresh)
        out.update(ok=a["ok"], error=a["error"], used=a["used"])
    return out


# ---------------------------------------------------------------- putting cloud_app.py there

MEMO = paths.WORKSPACE / "cloud.json"
SHIPPED = ("cloud_app.py", "separate.py", "asr.py", "media.py", "models.py", "paths.py", "control.py", "lazy.py")
_deploy = {"state": "idle", "error": "", "since": 0.0, "log": ""}
_deploying = threading.Lock()


def _version():
    here = Path(__file__).parent
    h = hashlib.sha256()
    for n in SHIPPED:
        h.update((here / n).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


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
    return {"state": "ready" if m.get("version") == _version() else "outdated"}


def deploy():
    """Put the current cloud_app.py into the account. The first time Modal builds the three environments (about ten
    minutes, on its machines); afterwards seconds."""
    with _deploying:
        if deployment()["state"] == "ready":
            return
        t = _token()
        _deploy.update(state="working", error="", since=time.time())
        try:
            from . import cloud_app
            cloud_app.app.deploy(client=client(), tag=_version())
            MEMO.parent.mkdir(parents=True, exist_ok=True)
            MEMO.write_text(json.dumps({"account": t[0], "version": _version(), "built": True, "at": round(time.time())}), encoding="utf-8")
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


def ensure(say=lambda m: None):
    """Before work is sent: signed in, and the program there is the one this version of DubDuo expects."""
    client()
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


def _wait(call):
    """The result of a spawned call. Stopping the job cancels it there, so it costs nothing more."""
    try:
        while True:
            try:
                return call.get(timeout=1)
            except TimeoutError:
                control.check(pause=False)
    except BaseException as e:
        if isinstance(e, control.Stopped):
            try:
                call.cancel()
            except Exception:  # noqa: BLE001  (already finished, or no connection: it ends on its own)
                pass
        raise


def _call(fn, *args, gpu=""):
    """gpu: the kind of work (cloud_app.GPU), to record the card it uses."""
    from .cloud_app import GPU, IDLE, VoiceGone
    meter = usage.current() if gpu else None
    for attempt in range(3):
        try:
            out = _wait(fn.spawn(*args))
            if not gpu:
                return out
            # right after an update a machine with the previous version may still answer: it does not report its times
            out, machine = out if isinstance(out, tuple) and len(out) == 2 and isinstance(out[1], tuple) else (out, None)
            if meter and machine:
                meter.ran(gpu, GPU[gpu], IDLE, *machine)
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


def _function(name):
    import modal
    return modal.Function.from_name(_name(), name, client=client())


def _flac(x, sr):
    import numpy as np
    import soundfile as sf
    b = io.BytesIO()
    sf.write(b, np.clip(np.asarray(x, dtype=np.float32), -1, 1), sr, format="FLAC")
    return b.getvalue()


def separate(audio, out_dir, model, overlap, say=lambda m: None):
    """The same files separate.run leaves behind, made in the cloud. vocals.flac last: its existing means it is done."""
    from . import media
    from . import separate as sep
    ensure(say)
    audio, out_dir = Path(audio), Path(out_dir)
    data = audio.read_bytes() if audio.suffix == ".flac" else _as_flac(audio)
    got = _call(_function("separate"), data, model, overlap, gpu="separate")
    media.write_atomic(out_dir / "bgm.peaks50.json", got["bgm.peaks50.json"])
    media.write_atomic(out_dir / "vocals.flac", got["vocals.flac"])
    sep.scale(out_dir)
    return out_dir / "vocals.flac"


def _as_flac(f):
    import soundfile as sf
    x, sr = sf.read(str(f), dtype="float32")
    return _flac(x, sr)


def whisper(what, model, clips, lang, progress=None, batch=64):
    """asr.on_model in the cloud: 16 kHz clips in, the same list out."""
    ensure()
    fn, out = _function("whisper"), []
    for i in range(0, len(clips), batch):
        out += _call(fn, what, model, [_flac(c, 16000) for c in clips[i:i + batch]], lang, gpu="whisper")
        if progress:
            progress(min(i + batch, len(clips)) / len(clips))
    return out


class Voice:
    """One voice model in the cloud. speak() may be called from several threads: each call gets a container."""

    def __init__(self, model_id):
        import modal
        self.info = settings.TTS_MODELS[model_id]
        self.kind = self.info["engine"]
        ensure()
        if self.kind == "drama" and not _memo().get("drama"):
            _call(_function("fetch_drama"))
            MEMO.write_text(json.dumps({**_memo(), "drama": True}), encoding="utf-8")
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
