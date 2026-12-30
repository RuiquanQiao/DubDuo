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

# The language models that run in the user's cloud account (cloud_app.py); they read the script and translate.
LLM_MODELS = {
    "RedHatAI/gemma-4-31B-it-FP8-block": {"name": "Gemma 4 31B", "gpu": "H100", "license": "Apache 2.0，可商用",
                                          "summary": "Google 的开源模型，译文准确自然。在云端显卡上运行，无需 Ollama 或 API Key。"},
}
CLOUD_LLM = "RedHatAI/gemma-4-31B-it-FP8-block"

# The voice models to choose from (设置 › 模型 › 配音). engine: which code speaks (tts.py on this computer, cloud_app.py on
# Modal); local: runs on this computer too; langs: dub languages it speaks. Similarity, misread rate and pace were
# measured on 14 lines of Jujutsu Kaisen, Japanese to English, 2026-12 (docs/voice-models.md).
_ALL = ["en", "zh", "ja", "ko", "fr", "de", "es", "it", "pt", "ru"]
QWEN, QWEN_SMALL = "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
TTS_MODELS = {
    QWEN: {"name": "Qwen3-TTS 1.7B", "engine": "qwen", "local": True, "vram": 4.2, "gpu": "L40S", "langs": _ALL,
           "summary": "声线与原角色最接近，并沿用原句的表演。", "note": "", "license": "Apache 2.0，可商用",
           "measured": {"similarity": 0.58, "wer": 0.12, "pace": 1.01}},
    QWEN_SMALL: {"name": "Qwen3-TTS 0.6B", "engine": "qwen", "local": True, "vram": 2.3, "gpu": "L40S", "langs": _ALL,
                 "summary": "速度较快，显存占用较低，音质略逊于 1.7B。", "note": "", "license": "Apache 2.0，可商用", "measured": None},
    "IndexTeam/IndexTTS-2.5": {"name": "IndexTTS-2.5", "engine": "index", "local": False, "vram": None, "gpu": "L4", "langs": ["en", "zh", "ja", "es"],
                               "summary": "音色与情绪分别取自两段参考音频，情绪起伏较明显。", "note": "",
                               "license": "bilibili 模型使用许可，商用前须查阅条款", "measured": {"similarity": 0.56, "wer": 0.15, "pace": 0.99}},
    "fishaudio/drama-3": {"name": "Fish Audio Drama 3", "engine": "drama", "local": False, "vram": None, "gpu": "H100", "langs": _ALL,
                          "summary": "发音最清晰，语气由剧本分析的情绪标注控制；语速偏慢，声线相似度较低。",
                          "note": "需要 H100 显卡，每次启动约 4 分钟，额度消耗明显高于其他模型。",
                          "license": "Fish Audio 社区许可：未经本人同意，不得克隆可辨识的真人声音", "measured": {"similarity": 0.47, "wer": 0.02, "pace": 1.38}},
}

DEFAULTS = {
    "ui_lang": "zh",
    "style": "linear",     # themes.STYLES: the design (colours, corners, titles); "theme" of older versions is mapped once (_upgrade)
    "mode": "system",      # themes.MODES: system / light / dark
    "editor_layout": "stack",  # stack: picture, timeline and lines on the left, detail on the right; split: picture and detail on the left; picture: a large picture
    "rev": 2,  # settings format: what _upgrade has already converted
    "ui_size": "standard",  # themes.SIZES: compact / standard / large (the type scale, web/style.css)
    "llm": {"provider": "ollama", "base_url": LLM_PRESETS["ollama"]["base_url"], "model": LLM_PRESETS["ollama"]["model"], "api_key": "",
            "via": "auto",        # auto: goes with the place (cloud: LLM_MODELS on Modal; this computer: Ollama); api: the service above
            "cloud": CLOUD_LLM},
    "asr": {"backend": "local", "model": "litagin/anime-whisper", "multi": "openai/whisper-large-v3-turbo"},  # Japanese; every other language
    # where: local (every model on this computer) or cloud (every model on Modal, cloud.py), never a mixture. account: which of the
    # Modal accounts signed in on this computer, "" = the one its own command line uses, "-" = none. limit: US dollars a month
    # after which no work is sent (0: no limit)
    "compute": {"where": "local", "account": "", "limit": 30},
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
        return {"tts": QWEN_SMALL, "level": "cpu",
                "text": "未检测到 NVIDIA 显卡，本地配音每句约需 1–2 分钟。建议翻译使用 API，配音先以 0.6B 模型处理短片段。"}
    total = gpu.get("total_gb", 0)
    if total >= 5.5:
        return {"tts": QWEN, "level": "good",
                "text": f"{total} GB 显存，可在本机完成全部处理步骤，推荐使用 Qwen3-TTS 1.7B 配音。"}
    if total >= 3.5:
        return {"tts": QWEN_SMALL, "level": "ok",
                "text": f"{total} GB 显存，不足以运行 Qwen3-TTS 1.7B，推荐使用 0.6B。"}
    return {"tts": QWEN_SMALL, "level": "low",
            "text": f"{total} GB 显存，分离人声和配音时可能不足，建议先处理短片段。"}


def _merge(base, over):
    out = deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _upgrade(d):
    """Settings of older versions. Until 0.2 one "theme" held both the design and light or dark; the light-or-dark half
    is kept, the design becomes the new default (the old ones are still in the list)."""
    if "theme" in d and "mode" not in d:
        d["mode"] = {"graphite": "dark", "midnight": "dark", "daylight": "light", "paper": "light"}.get(d["theme"], "system")
    d.pop("theme", None)
    if d.get("rev", 1) < 2:  # 2026-12-30: the new layout is shown once to everybody; what is chosen afterwards stays
        d.pop("editor_layout", None)
        d["rev"] = 2
    # until 2026-12-30 the cloud could be chosen per step, and translation stayed with its own service whatever was chosen
    if isinstance(d.get("compute"), dict):
        d["compute"] = {"where": "local", **{k: v for k, v in d["compute"].items() if k in ("where", "account", "limit")}}
    if isinstance(d.get("llm"), dict) and "via" not in d["llm"]:
        d["llm"]["via"] = "auto" if d["llm"].get("provider", "ollama") == "ollama" else "api"
    return d


def load():
    if SETTINGS_FILE.exists():
        return _merge(DEFAULTS, _upgrade(json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))))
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
