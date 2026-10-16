async function req(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

export const api = {
  get: (u) => req("GET", u),
  post: (u, b = {}) => req("POST", u, b),
  put: (u, b) => req("PUT", u, b),
  patch: (u, b) => req("PATCH", u, b),
  del: (u) => req("DELETE", u),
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
  const m = sec < 600 ? Math.round(sec / 60) : Math.round(sec / 300) * 5;
  if (m < 60) return `${m} 分钟`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} 小时 ${r} 分` : `${h} 小时`;
};
// a clock time for the finish: "02:35", or "明天 09:10"
export const fmtClock = (sec) => {
  const d = new Date(Date.now() + sec * 1000), now = new Date();
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return d.toDateString() === now.toDateString() ? hm : `明天 ${hm}`;
};

export const syllables = (text) => {
  let n = 0;
  for (const w of (text || "").toLowerCase().match(/[a-z']+/g) || []) {
    let c = (w.match(/[aeiouy]+/g) || []).length;
    if (w.endsWith("e") && !w.endsWith("le") && !w.endsWith("ee") && c > 1) c--;
    n += Math.max(c, 1);
  }
  return n + ((text || "").match(/\d+/g) || []).length * 2;
};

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
  asr_guess: ["识别存疑", "warn"],
  ja_left: ["译文含日语", "bad"],
  recovered: ["补充识别", "blue"],
  over_song: ["与歌曲重叠", "blue"],
  lyrics_cut: ["已去除歌词", "blue"],
};
// flags that describe a line rather than a problem with it
const INFO_FLAGS = new Set(["short", "song", "not_song", "split", "recovered", "over_song", "lyrics_cut", "asr_screen"]);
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
