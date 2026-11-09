"""App settings: which backend each stage uses. Local models, the user's own API key and the
hosted DubDuo service are all just backends, so they can be mixed per stage."""
import json
from copy import deepcopy

from .paths import SETTINGS_FILE

# LLM providers all speak the OpenAI chat-completions protocol.
LLM_PRESETS = {
    "ollama": {"label": "Ollama（本地或云端）", "base_url": "http://localhost:11434/v1", "model": "gemma4:31b-cloud"},
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat"},
    "dubduo": {"label": "DubDuo 托管服务（即将推出）", "base_url": "https://api.dubduo.ai/v1", "model": "dubduo-translate"},
    "custom": {"label": "自定义 OpenAI 兼容接口", "base_url": "", "model": ""},
}

TTS_MODELS = {
    "Qwen/Qwen3-TTS-12Hz-1.7B-Base": "Qwen3-TTS 1.7B（音质较好，约需 4.2 GB 显存）",
    "Qwen/Qwen3-TTS-12Hz-0.6B-Base": "Qwen3-TTS 0.6B（速度较快，约需 2.3 GB 显存）",
}

DEFAULTS = {
    "ui_lang": "zh",
    "theme": "graphite",   # themes.THEMES: system / graphite / midnight / daylight / paper
    "ui_size": "standard",  # themes.SIZES: compact / standard / large (the type scale, web/style.css)
    "llm": {"provider": "ollama", "base_url": LLM_PRESETS["ollama"]["base_url"], "model": LLM_PRESETS["ollama"]["model"], "api_key": ""},
    "asr": {"backend": "local", "model": "litagin/anime-whisper"},
    "tts": {"backend": "local", "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base"},
    "separator": {"model": "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "overlap": 2},
    "watermark": True,
    "llm_ok": None,   # result of the last "测试连接"
    "hf_endpoint": "",  # model download mirror; "" = huggingface.co (takes effect after restart)
    "data_dir": "",     # the data folder: every project, its exports and downloads (paths.data, layout.py)
    "export_kinds": ["mkv"],  # formats ticked in the export dialog last time
    "download_cleanup": True,  # delete a video downloaded from a link once the episode is exported (download.py)
}


def recommend(gpu):
    """Model choice by hardware. Peak VRAM measured on an RTX 4050 6 GB: separation ~3 GB,
    anime-whisper ~2 GB, Qwen3-TTS 1.7B 4.2 GB / 0.6B 2.3 GB; only one is loaded at a time."""
    if not gpu.get("cuda"):
        return {"tts": "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "level": "cpu",
                "text": "未检测到 NVIDIA 显卡，本地配音每句约需 1–2 分钟。建议翻译使用 API，配音先以 0.6B 模型处理短片段。"}
    total = gpu.get("total_gb", 0)
    if total >= 5.5:
        return {"tts": "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "level": "good",
                "text": f"{gpu.get('name', '显卡')}，{total} GB 显存。全部模型均可在本地运行，推荐使用 1.7B 配音模型。"}
    if total >= 3.5:
        return {"tts": "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "level": "ok",
                "text": f"{total} GB 显存，不足以运行 1.7B 模型，推荐使用 0.6B 配音模型。"}
    return {"tts": "Qwen/Qwen3-TTS-12Hz-0.6B-Base", "level": "low",
            "text": f"{total} GB 显存，分离人声和配音时可能不足，建议先处理短片段。"}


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
