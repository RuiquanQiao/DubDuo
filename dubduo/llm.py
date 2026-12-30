"""The language model: in the user's cloud account when the cloud is chosen (cloud.py), otherwise an OpenAI-compatible
service. Works with Ollama, DeepSeek, OpenAI, OpenRouter, the future DubDuo
hosted API, or anything else that speaks /chat/completions."""
import json
import re
import threading

import httpx

from . import control, settings, usage as ledger


class LLMError(RuntimeError):
    pass


RETRIES = 3          # attempts after the first, for errors that are usually gone a moment later
_PERMANENT = (400, 401, 402, 403, 404)  # wrong key / no credit / model name / request: retrying won't help
_MEANING = {401: "API Key 无效或已过期", 402: "该模型的可用额度不足，请在模型服务的网站充值，或在「设置 › 模型」中更换翻译模型"}


def chat(messages, temperature=0.3, json_mode=True, cfg=None, timeout=180, usage=None, retries=RETRIES):
    """usage: optional dict; prompt/completion token counts and call count are added to it.
    A whole episode makes dozens of calls over an hour: network hiccups, rate limits (429), server
    errors and the occasional malformed JSON are retried with backoff instead of failing the job."""
    import time
    last = None
    for attempt in range(retries + 1):
        if attempt:
            control.sleep(min(30, 3 * 2 ** (attempt - 1)))  # 3, 6, 12 s
        try:
            return _chat_once(messages, temperature, json_mode, cfg, timeout, usage)
        except LLMError as e:
            last = e
            if getattr(e, "status", None) in _PERMANENT or getattr(e, "config", False):
                raise
    raise last


def _chat_once(messages, temperature, json_mode, cfg, timeout, usage):
    from . import cloud
    if cfg is None:
        full = settings.load()
        cfg = full["llm"]
        if cloud.translates(full):
            return _answer(_in_cloud(cfg["cloud"], messages, temperature, json_mode), cfg["cloud"], json_mode, usage)
    if not cfg.get("base_url") or not cfg.get("model"):
        e = LLMError("尚未配置语言模型。请在「设置 › 模型」中配置")
        e.config = True
        raise e
    headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}
    body = {"model": cfg["model"], "messages": messages, "temperature": temperature, "stream": False}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = _post(_base(cfg).rstrip("/") + "/chat/completions", body, headers, timeout)
    if r.status_code >= 400:
        why = _MEANING.get(r.status_code)
        e = LLMError(f"语言模型返回错误 {r.status_code}：{why + '。' if why else ''}{_said(r)}")
        e.status = r.status_code
        raise e
    try:
        data = r.json()
    except ValueError as e:
        raise LLMError(f"语言模型的回复格式无法识别：{r.text[:200]}") from e
    return _answer(data, cfg["model"], json_mode, usage)


def _said(r):
    """The service's own reason, without the JSON around it."""
    try:
        e = r.json()
        e = e.get("error", e) if isinstance(e, dict) else e
        return str(e.get("message") or e.get("detail") or e if isinstance(e, dict) else e)[:300]
    except ValueError:
        return " ".join(re.sub(r"<[^>]+>", " ", r.text).split())[:200]


def _in_cloud(model, messages, temperature, json_mode):
    from . import cloud
    body = {"messages": messages, "temperature": temperature, "max_tokens": 16000}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        return cloud.chat(model, body)
    except cloud.CloudError as e:  # cloud.py has already repeated what is worth repeating
        err = LLMError(str(e))
        err.config = True
        raise err from e


def _answer(data, model, json_mode, usage):
    try:
        content = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:
        raise LLMError(f"语言模型的回复格式无法识别：{str(data)[:200]}") from e
    u = data.get("usage") or {}
    meter = ledger.current()
    if meter:
        meter.tokens(model, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
    if usage is not None:
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] = usage.get(k, 0) + int(u.get(k) or 0)
        usage["calls"] = usage.get("calls", 0) + 1
    return parse_json(content) if json_mode else content


_own = {"url": "", "proc": None}
_own_lock = threading.Lock()  # several questions at once start one Ollama, not one each


def _base(cfg):
    with _own_lock:
        return _reach(cfg)


def end_own():
    """Stop the Ollama this program started. One that was already running is the user's."""
    if _own["proc"] and _own["proc"].poll() is None:
        _own["proc"].kill()


def _reach(cfg):
    """The service's address. Windows sometimes keeps Ollama's port for itself (Hyper-V reserves ranges at every start), and
    Ollama then cannot start at all: DubDuo starts it on a free port, without a window, until DubDuo is closed."""
    url = cfg["base_url"]
    if cfg.get("provider") != "ollama" or not re.match(r"https?://(localhost|127\.0\.0\.1):", url):
        return url
    if _own["proc"] and _own["proc"].poll() is None:
        return _own["url"]
    import shutil
    import socket
    import subprocess
    import time
    from urllib.parse import urlsplit
    try:
        socket.create_connection(("127.0.0.1", urlsplit(url).port), 1).close()
        return url
    except OSError:
        exe = shutil.which("ollama")
    if not exe:
        return url
    import atexit
    import os
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([exe, "serve"], env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    atexit.register(end_own)
    _own.update(url=f"http://127.0.0.1:{port}/v1", proc=p)
    for _ in range(60):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return _own["url"]
        except OSError:
            if p.poll() is not None:
                return url
            time.sleep(0.25)
    return _own["url"]


def _post(url, body, headers, timeout):
    """The request runs in a helper thread so a job stopped by the user does not wait up to minutes for the
    answer (control.wait); a pause lets the request in flight finish."""
    got = {}

    def run():
        try:
            got["r"] = httpx.post(url, json=body, headers=headers, timeout=timeout)
        except httpx.HTTPError as e:
            got["e"] = e
    t = threading.Thread(target=run, daemon=True, name="dubduo-llm")
    t.start()
    control.wait(t)
    if "e" in got:
        at = url.rsplit("/chat/", 1)[0]
        if isinstance(got["e"], httpx.TimeoutException) and not isinstance(got["e"], httpx.ConnectTimeout):
            raise LLMError(f"语言模型在 {timeout} 秒内没有响应（{at}）。请稍后重试，或更换模型。") from got["e"]
        own = re.match(r"https?://(localhost|127\.0\.0\.1)[:/]", url)
        raise LLMError(f"无法连接语言模型 {at}。" + ("请确认 Ollama 等本地服务已启动。" if own else "请检查网络，以及「设置 › 模型」中的接口地址。")) from got["e"]
    return got["r"]


def parse_json(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise LLMError(f"语言模型未返回 JSON：{text[:200]}")
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        # tolerate trailing junk after the JSON value
        dec = json.JSONDecoder()
        try:
            return dec.raw_decode(text[start:])[0]
        except json.JSONDecodeError as e:
            raise LLMError(f"语言模型返回的 JSON 无法解析：{e}") from e
