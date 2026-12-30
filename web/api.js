// What went wrong, as the server says it. An action nobody catches it for is still reported (app.js).
export class ApiError extends Error {}

let saving = 0; // changes on their way to the server: the window waits for them before it closes (app.js)
export const isSaving = () => saving > 0;

async function req(method, url, body) {
  let r;
  if (method !== "GET") saving++;
  try {
    r = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch { throw new ApiError("DubDuo 的后台服务没有响应，请重新启动 DubDuo。"); } // the browser says "Failed to fetch"
  finally { if (method !== "GET") saving--; }
  if (!r.ok) {
    let msg = "";
    try { msg = (await r.json()).detail; } catch {}
    // a value of the wrong form comes back as a list of technical notes, not as a sentence
    throw new ApiError(typeof msg === "string" && msg && msg !== r.statusText ? msg : r.status === 422 ? "输入的内容格式不正确，请检查后重试。" : r.status === 404 ? "请求的内容不存在，可能已被删除。" : `操作未完成（错误 ${r.status}）。`);
  }
  return r.json();
}

export const api = {
  get: (u) => req("GET", u),
  post: (u, b = {}) => req("POST", u, b),
  put: (u, b) => req("PUT", u, b),
  patch: (u, b) => req("PATCH", u, b),
  del: (u) => req("DELETE", u),
  // the top bar, the first-run check and the settings window all ask at start-up: one request serves them
  system: () => {
    if (!sysAsk || Date.now() - sysAsk.at > 3000) {
      const first = sysBoot;
      sysBoot = null;
      sysAsk = { at: Date.now(), p: first ? Promise.resolve(first) : req("GET", "/api/system") };
    }
    return sysAsk.p;
  },
};
let sysAsk = null;
// the page arrived with /api/system's answer (the top bar's badge and the first-run check): drawn in the first
// frame instead of appearing a moment later and pushing the cards down (2026-11-10)
let sysBoot = (window.__boot || {}).system || null;
export const sysNow = () => sysBoot;

// What the page arrived with (dubduo/server.py _boot_json): the home page's first frame is drawn from it, without
// waiting for requests. Each part is handed out once; a later visit to the home page asks the server as before.
export const boot = (key) => {
  const b = window.__boot;
  if (!b || !(key in b)) return undefined;
  const v = b[key];
  delete b[key];
  return v;
};

export const fmt = (t) => {
  if (t == null || isNaN(t)) return "--:--";
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${String(m).padStart(2, "0")}:${s.toFixed(1).padStart(4, "0")}`;
};

// a span of time for people: "48 秒", "12 分钟", "1 小时 5 分" (rounded so a countdown doesn't look falsely precise)
export const fmtSpan = (sec) => {
  if (sec == null || isNaN(sec)) return "";
  if (sec < 15) return `${Math.max(1, Math.round(sec))} 秒`;
  if (sec < 60) return `${Math.round(sec / 5) * 5} 秒`;
  if (sec < 595) { const t = Math.round(sec / 10) * 10, r = t % 60; return `${Math.floor(t / 60)} 分${r ? ` ${r} 秒` : "钟"}`; } // whole minutes stand still for a minute
  const m = sec < 1800 ? Math.round(sec / 60) : Math.round(sec / 300) * 5;
  if (m < 60) return `${m} 分钟`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} 小时 ${r} 分` : `${h} 小时`;
};
// a clock time for the finish: "02:35", or "明天 09:10"
export const fmtClock = (sec) => {
  const d = new Date(Date.now() + sec * 1000), now = new Date();
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date(now).setHours(0, 0, 0, 0)) / 864e5);
  return days === 0 ? hm : days === 1 ? `明天 ${hm}` : `${d.getMonth() + 1} 月 ${d.getDate()} 日 ${hm}`;
};

// languages (dubduo/langs.py): an episode's source language (src_lang, "auto" until detected) and dub language
const LANG_LABEL = { ja: "日语", zh: "中文", en: "英语", ko: "韩语", yue: "粤语", fr: "法语", de: "德语", es: "西班牙语", it: "意大利语",
  pt: "葡萄牙语", ru: "俄语", th: "泰语", vi: "越南语", id: "印尼语", ar: "阿拉伯语", hi: "印地语", tr: "土耳其语", pl: "波兰语", nl: "荷兰语", uk: "乌克兰语" };
const WRITTEN = { en: "英文", zh: "中文", ja: "日文", ko: "韩文", ru: "俄文" };
// An episode's name as shown: episodes added before 2026-10-23 were named with the whole release file name
// ('【字幕组】咒术回战.Jujutsu.Kaisen.S02E16.BD1080P.x265…'); those show its title, as dubduo/series.py
// episode_name names new ones. A name the user gave stays as it is; the full name is in the tooltip.
const RELEASE = /(?:^|[^a-z0-9])(?:\d{3,4}p|x26[45]|hevc|avc|bd-?rip|web-?(?:dl|rip)|aac|flac|10-?bit|bd\d{3,4}p)(?![a-z0-9])/i;
export function epTitle(name) {
  if (!name || !RELEASE.test(name)) return name;
  const tech = /raws|rip|\d{3,4}p|hevc|avc|x26\d|flac|aac|bit|mkv|mp4|字幕|简|繁|双语|^\d+$/i;
  let t = name.replace(/\.(mkv|mp4|webm|mov|avi|flv|ts|m2ts)$/i, "")
    .replace(/[\[【(（][^\]】)）]*[\]】)）]/g, " ").replace(/[\[【(（][^\]】)）]*$/, "")
    .replace(/[Ss]\d{1,2}[ ._-]?[Ee]\d{1,3}.*$|\s-\s*\d{1,3}\b.*$|\s-\s*$/, "")
    .replace(/[\s._]+/g, " ").trim().replace(/^[\s_-]+|[\s_-]+$/g, "");
  if (t.length < 2) t = ([...name.matchAll(/[\[【(（]([^\]】)）]+)/g)].map((m) => m[1].trim()).find((p) => p.length >= 2 && !tech.test(p))) || "";
  return t || name;
}

export const langLabel = (c) => (c === "auto" ? "自动识别" : LANG_LABEL[c] || c || "");
// as text: 英文台词, 日文原文, 法语台词 …
export const langText = (c) => (c === "auto" || !c ? "原文" : WRITTEN[c] || LANG_LABEL[c] || c);
export const SRC_LANGS = ["auto", ...Object.keys(LANG_LABEL)];
export const DUB_LANGS = ["en", "zh", "ja", "ko", "fr", "de", "es", "it", "pt", "ru"];

// spoken length in the dub language: syllables; Chinese characters; Japanese morae; Hangul blocks
const HAN = /[一-鿿㐀-䶿]/g;
const latin = (t, en) => {
  let n = 0;
  for (const w of t.toLowerCase().match(/[a-zà-ɏ']+/g) || []) {
    let c = (w.match(/[aeiouyàâäéèêëîïôöùûüáíóúãõåæøœ]+/g) || []).length;
    if (en && w.endsWith("e") && !w.endsWith("le") && !w.endsWith("ee") && c > 1) c--;
    n += Math.max(c, 1);
  }
  return n;
};
export const syllables = (text, lang = "en") => {
  const t = text || "";
  const count = (re) => (t.match(re) || []).length;
  const n = count(/\d+/g) * 2;
  if (lang === "zh" || lang === "yue") return n + count(HAN) + latin(t, false);
  if (lang === "ja") return n + count(/[ぁ-ゖァ-ヺー]/g) - count(/[ゃゅょャュョぁぃぅぇぉァィゥェォ]/g) + 2 * count(HAN) + latin(t, false);
  if (lang === "ko") return n + count(/[가-힣]/g) + latin(t, false);
  if (lang === "ru" || lang === "uk") return n + (t.match(/[А-яЁё]+/g) || []).reduce((k, w) => k + Math.max(1, (w.match(/[аеёиоуыэюяАЕЁИОУЫЭЮЯ]/g) || []).length), 0) + latin(t, false);
  return n + latin(t, lang === "en");
};
// what that length is counted in, for the interface
export const sylUnit = (lang) => ({ zh: "字", yue: "字", ja: "拍", ko: "字" }[lang] || "音节");

export const FLAG_LABEL = {
  asr_low: ["识别不确定", "warn"],
  speaker_guess: ["说话人待确认", "warn"],
  untranslated: ["未翻译", "bad"],
  overflow: ["超出时长", "bad"],
  tight: ["语速偏快", "warn"],
  short: ["明显偏短", "blue"],
  voice_error: ["配音失败", "bad"],
  glossary: ["未使用术语表译名", "warn"],
  misread: ["疑似误读", "bad"],
  emo_flat: ["情绪不足", "warn"],
  voice_off: ["音色不像", "warn"],
  asr_screen: ["已按画面字幕校正", "blue"],
  asr_fixed: ["已按上下文更正", "blue"],
  asr_guess: ["识别存疑", "warn"],
  ja_left: ["译文含原文", "bad"],
  recovered: ["补充识别", "blue"],
  over_song: ["与歌曲重叠", "blue"],
  lyrics_cut: ["已去除歌词", "blue"],
};
// flags that describe a line rather than a problem with it
export const INFO_FLAGS = new Set(["short", "song", "not_song", "split", "recovered", "over_song", "lyrics_cut", "asr_screen", "asr_fixed"]);
export const hasIssue = (s) => s.flags.some((f) => !INFO_FLAGS.has(f));

// script reading (dubduo/script.py)
export const EMOTION = {
  neutral: ["平静", "#9aa1b1"], happy: ["开心", "#f5b942"], playful: ["调侃", "#f08c00"], tender: ["温柔", "#e599f7"],
  sad: ["悲伤", "#74c0fc"], angry: ["愤怒", "#ff5d6c"], fear: ["害怕", "#b197fc"], surprise: ["惊讶", "#ffd43b"],
  determined: ["坚定", "#3ccf91"], smug: ["得意", "#ff922b"], cold: ["冷淡", "#66d9e8"], pain: ["痛苦", "#e64980"],
};
export const DELIVERY = {
  normal: "常规", soft: "轻声", whisper: "耳语", shout: "喊叫", scream: "尖叫", sobbing: "哭腔", laughing: "带笑", mumble: "低语含糊", strained: "吃力",
};

// how a take's delivery compares with the original line (prosody.py arousal, in "audible units")
export const emoCompare = (orig, take) => {
  if (orig == null || take == null) return null;
  const d = take - orig;
  return d <= -1.2 ? ["较原句平淡", "warn"] : d >= 1.2 ? ["较原句激动", "blue"] : ["情绪接近原句", "ok"];
};
export const verOld = (v, cur) => {
  const k = (x) => (x || "0.1.0").split("+")[0].split(".").map(Number);
  const a = k(v), b = k(cur);
  for (let i = 0; i < 3; i++) if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0);
  return false;
};
export const verName = (v) => "v" + (v || "0.1.0").split("+")[0];

export const STATUS_LABEL = {
  ok: ["时长吻合", "ok"],
  stretched: ["轻微加速", "ok"],
  tight: ["语速偏快", "warn"],
  overflow: ["超出时长", "bad"],
  short: ["明显偏短", "blue"],
};

// failures stored by earlier versions start with the name of a Python class
export const plainError = (s) => String(s || "").replace(/^[\w.]*(Error|Exception): */, "");
