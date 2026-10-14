"""App settings: which backend each stage uses. Local models, the user's own API key and the
hosted DubDuo service are all just backends, so they can be mixed per stage."""
import json
from copy import deepcopy

from .paths import SETTINGS_FILE

# LLM providers all speak the OpenAI chat-completions protocol.
LLM_PRESETS = {
    "ollama": {"label": "Ollama（本地 / Ollama Cloud）", "base_url": "http://localhost:11434/v1", "model": "gemma4:31b-cloud"},
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat"},
    "dubduo": {"label": "DubDuo 官方托管（即将推出）", "base_url": "https://api.dubduo.ai/v1", "model": "dubduo-translate"},
    "custom": {"label": "自定义 OpenAI 兼容接口", "base_url": "", "model": ""},
}

TTS_MODELS = {
    "Qwen/Qwen3-TTS-12Hz-1.7B-Base": "Qwen3-TTS 1.7B（音质更好，约 4.2GB 显存）",
    "Qwen/Qwen3-TTS-12Hz-0.6B-Base": "Qwen3-TTS 0.6B（更快，约 2.3GB 显存）",
}

DEFAULTS = {
    "ui_lang": "zh",
    "llm": {"provider": "ollama", "base_url": LLM_PRESETS["ollama"]["base_url"], "model": LLM_PRESETS["ollama"]["model"], "api_key": ""},
    "asr": {"backend": "local", "model": "litagin/anime-whisper"},
    "tts": {"backend": "local", "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base"},
    "separator": {"model": "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "overlap": 2},
    "watermark": True,
}


def _merge(base, over):
    out = deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load():
    if SETTINGS_FILE.exists():
        return _merge(DEFAULTS, json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    return deepcopy(DEFAULTS)


def save(data):
    merged = _merge(load(), data)
    SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def public(data):
    """Settings as sent to the browser: API keys are masked."""
    out = deepcopy(data)
    key = out["llm"].get("api_key") or ""
    out["llm"]["api_key"] = ("•" * 8 + key[-4:]) if key else ""
    return out
