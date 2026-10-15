"""OpenAI-compatible chat client. Works with Ollama, DeepSeek, OpenAI, OpenRouter, the future DubDuo
hosted API, or anything else that speaks /chat/completions."""
import json
import re

import httpx

from . import settings


class LLMError(RuntimeError):
    pass


def chat(messages, temperature=0.3, json_mode=True, cfg=None, timeout=180, usage=None):
    """usage: optional dict; prompt/completion token counts and call count are added to it."""
    cfg = cfg or settings.load()["llm"]
    if not cfg.get("base_url") or not cfg.get("model"):
        raise LLMError("尚未配置语言模型。请在「设置 → 翻译与剧本分析模型」中配置")
    headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}
    body = {"model": cfg["model"], "messages": messages, "temperature": temperature, "stream": False}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        r = httpx.post(cfg["base_url"].rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=timeout)
    except httpx.HTTPError as e:
        raise LLMError(f"无法连接语言模型 {cfg['base_url']}：{e}") from e
    if r.status_code >= 400:
        raise LLMError(f"语言模型返回错误 {r.status_code}：{r.text[:300]}")
    data = r.json()
    if usage is not None:
        u = data.get("usage") or {}
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] = usage.get(k, 0) + int(u.get(k) or 0)
        usage["calls"] = usage.get("calls", 0) + 1
    content = data["choices"][0]["message"]["content"] or ""
    return parse_json(content) if json_mode else content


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
