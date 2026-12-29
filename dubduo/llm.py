"""OpenAI-compatible chat client. Works with Ollama, DeepSeek, OpenAI, OpenRouter, the future DubDuo
hosted API, or anything else that speaks /chat/completions."""
import json
import re

import httpx

from . import control, settings, usage as ledger


class LLMError(RuntimeError):
    pass


RETRIES = 3          # attempts after the first, for errors that are usually gone a moment later
_PERMANENT = (400, 401, 402, 403, 404)  # wrong key / no credit / model name / request: retrying won't help
_MEANING = {401: "API Key 无效或已过期", 402: "该模型的可用额度不足，请在模型服务的网站充值，或在「设置 › 翻译模型」中更换模型"}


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
    cfg = cfg or settings.load()["llm"]
    if not cfg.get("base_url") or not cfg.get("model"):
        e = LLMError("尚未配置语言模型。请在「设置 › 翻译模型」中配置")
        e.config = True
        raise e
    headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}
    body = {"model": cfg["model"], "messages": messages, "temperature": temperature, "stream": False}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = _post(cfg["base_url"].rstrip("/") + "/chat/completions", body, headers, timeout)
    if r.status_code >= 400:
        why = _MEANING.get(r.status_code)
        e = LLMError(f"语言模型返回错误 {r.status_code}：{why + '。' if why else ''}{r.text[:300]}")
        e.status = r.status_code
        raise e
    try:
        data = r.json()
        content = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LLMError(f"语言模型的回复格式无法识别：{r.text[:200]}") from e
    u = data.get("usage") or {}
    meter = ledger.current()
    if meter:
        meter.tokens(cfg["model"], int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
    if usage is not None:
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] = usage.get(k, 0) + int(u.get(k) or 0)
        usage["calls"] = usage.get("calls", 0) + 1
    return parse_json(content) if json_mode else content


def _post(url, body, headers, timeout):
    """The request runs in a helper thread so a job stopped by the user does not wait up to minutes for the
    answer (control.wait); a pause lets the request in flight finish."""
    import threading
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
        raise LLMError(f"无法连接语言模型 {url.rsplit('/chat/', 1)[0]}：{got['e']}") from got["e"]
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
