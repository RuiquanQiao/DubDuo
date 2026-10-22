"""Languages. An episode has a source language (what is spoken in the video) and a dub language.

- Source: any language the multilingual speech recognition knows (Whisper, ~100), or "auto" (detected from
  the audio when the lines are recognised). Japanese keeps its own anime-trained recogniser.
- Dub: the languages the voice-cloning model can speak (Qwen3-TTS: 10).

Codes are Whisper's (ISO 639-1). Older episodes stored "Japanese" / "English": code() reads both.
"""
import re

# code: (Chinese label, English name for prompts, ISO 639-2 for video tracks)
LANGS = {
    "ja": ("日语", "Japanese", "jpn"),
    "zh": ("中文", "Chinese (Mandarin)", "chi"),
    "en": ("英语", "English", "eng"),
    "ko": ("韩语", "Korean", "kor"),
    "yue": ("粤语", "Cantonese", "chi"),
    "fr": ("法语", "French", "fre"),
    "de": ("德语", "German", "ger"),
    "es": ("西班牙语", "Spanish", "spa"),
    "it": ("意大利语", "Italian", "ita"),
    "pt": ("葡萄牙语", "Portuguese", "por"),
    "ru": ("俄语", "Russian", "rus"),
    "th": ("泰语", "Thai", "tha"),
    "vi": ("越南语", "Vietnamese", "vie"),
    "id": ("印尼语", "Indonesian", "ind"),
    "ar": ("阿拉伯语", "Arabic", "ara"),
    "hi": ("印地语", "Hindi", "hin"),
    "tr": ("土耳其语", "Turkish", "tur"),
    "pl": ("波兰语", "Polish", "pol"),
    "nl": ("荷兰语", "Dutch", "dut"),
    "uk": ("乌克兰语", "Ukrainian", "ukr"),
}
# what the voice-cloning model speaks (its own names for them)
DUB = {"en": "english", "zh": "chinese", "ja": "japanese", "ko": "korean", "fr": "french", "de": "german",
       "es": "spanish", "it": "italian", "pt": "portuguese", "ru": "russian"}
AUTO = "auto"

_OLD = {v[1].split(" ")[0].lower(): k for k, v in LANGS.items()} | {"mandarin": "zh"}


def code(x, default="ja"):
    """A language code from a code or an old stored name ("Japanese" → "ja")."""
    x = (x or "").strip()
    if not x:
        return default
    if x == AUTO or x in LANGS:
        return x
    return _OLD.get(x.lower(), default)


def name(c):
    """English name for prompts."""
    return LANGS[c][1] if c in LANGS else c


def label(c):
    """Chinese label for the interface."""
    return "自动识别" if c == AUTO else LANGS[c][0] if c in LANGS else c


WRITTEN = {"en": "英文", "zh": "中文", "ja": "日文", "ko": "韩文", "yue": "粤语", "ru": "俄文"}


def written(c):
    """How the interface names a language as text and in file names: 英文, 中文, 法语 …"""
    return WRITTEN.get(c) or label(c)


def iso3(c):
    return LANGS[c][2] if c in LANGS else "und"


def public():
    """Language choices as sent to the interface."""
    return {"source": [{"code": k, "label": v[0]} for k, v in LANGS.items()],
            "dub": [{"code": k, "label": LANGS[k][0]} for k in DUB]}


# ---------------------------------------------------------------- scripts and length

KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
HAN = re.compile(r"[一-鿿㐀-䶿]")
HANGUL = re.compile(r"[가-힣]")
CYRILLIC = re.compile(r"[А-яЁё]")
ARABIC = re.compile(r"[؀-ۿ]")
THAI = re.compile(r"[฀-๿]")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def script_of(text):
    """The writing system a text is mostly in: "ja" "zh" "ko" "ru" "ar" "th" "hi" or "latin" (or "")."""
    t = text or ""
    if KANA.search(t):
        return "ja"
    counts = {"zh": len(HAN.findall(t)), "ko": len(HANGUL.findall(t)), "ru": len(CYRILLIC.findall(t)),
              "ar": len(ARABIC.findall(t)), "th": len(THAI.findall(t)), "hi": len(DEVANAGARI.findall(t)),
              "latin": len(re.findall(r"[A-Za-zÀ-ɏ]", t))}
    best = max(counts, key=counts.get)
    return best if counts[best] else ""


SCRIPT = {"ja": "ja", "zh": "zh", "yue": "zh", "ko": "ko", "ru": "ru", "uk": "ru", "ar": "ar", "th": "th", "hi": "hi"}


def script(c):
    """The writing system a language is written in."""
    return SCRIPT.get(c, "latin")


# Speaking rate of natural dubbed speech in the units syllables() counts, per second. Recalibrated per
# episode from the voice takes (pipeline.calibrated_rate); these are the starting points.
RATE = {"en": 4.3, "zh": 4.6, "ja": 7.0, "ko": 6.0, "fr": 5.5, "de": 4.6, "es": 6.2, "it": 6.0, "pt": 5.6, "ru": 5.0}
_VOWELS = re.compile(r"[aeiouyàâäéèêëîïôöùûüáíóúãõåæøœ]+")
_RU_VOWELS = re.compile(r"[аеёиоуыэюяАЕЁИОУЫЭЮЯ]")


def rate(c):
    return RATE.get(c, 4.5)


def rate_range(c):
    """Plausible bounds of a calibrated rate."""
    r = rate(c)
    return r * 0.75, r * 1.3


def syllables(text, c="en"):
    """Spoken length of a line: syllables (Chinese characters, Korean blocks, Japanese morae)."""
    t = text or ""
    n = len(re.findall(r"\d+", t)) * 2
    s = script(c)
    if s == "zh":
        return n + len(HAN.findall(t)) + _latin(t)
    if s == "ja":
        small = len(re.findall(r"[ゃゅょャュョぁぃぅぇぉァィゥェォ]", t))
        return n + len(re.findall(r"[ぁ-ゖァ-ヺー]", t)) - small + 2 * len(HAN.findall(t)) + _latin(t)
    if s == "ko":
        return n + len(HANGUL.findall(t)) + _latin(t)
    if s == "ru":
        return n + sum(max(len(_RU_VOWELS.findall(w)), 1) for w in re.findall(r"[А-яЁё]+", t)) + _latin(t)
    return n + _latin(t, english=c == "en")


def _latin(t, english=True):
    n = 0
    for w in re.findall(r"[A-Za-zÀ-ɏ']+", t.lower()):
        k = len(_VOWELS.findall(w))
        if english and w.endswith("e") and not w.endswith(("le", "ee")) and k > 1:
            k -= 1
        n += max(k, 1)
    return n
