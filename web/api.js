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
  overflow: ["时长溢出", "bad"],
  tight: ["语速偏快", "warn"],
  short: ["配音偏短", "blue"],
  voice_error: ["配音失败", "bad"],
  glossary: ["没用术语表译名", "warn"],
  misread: ["配音念的和台词对不上", "bad"],
  emo_flat: ["情绪不够", "warn"],
};

// script reading (dubduo/script.py)
export const EMOTION = {
  neutral: ["平静", "#9aa1b1"], happy: ["开心", "#f5b942"], playful: ["调侃", "#f08c00"], tender: ["温柔", "#e599f7"],
  sad: ["悲伤", "#74c0fc"], angry: ["愤怒", "#ff5d6c"], fear: ["害怕", "#b197fc"], surprise: ["惊讶", "#ffd43b"],
  determined: ["坚定", "#3ccf91"], smug: ["得意", "#ff922b"], cold: ["冷淡", "#66d9e8"], pain: ["痛苦", "#e64980"],
};
export const DELIVERY = {
  normal: "正常说", soft: "轻声", whisper: "耳语", shout: "喊", scream: "尖叫", sobbing: "哭腔", laughing: "笑着说", mumble: "嘟囔", strained: "用力/憋着",
};

// how a take's delivery compares with the original line (prosody.py arousal, in "audible units")
export const emoCompare = (orig, take) => {
  if (orig == null || take == null) return null;
  const d = take - orig;
  return d <= -1.2 ? ["比原句平淡", "warn"] : d >= 1.2 ? ["比原句激动", "blue"] : ["情绪接近原句", "ok"];
};
export const verOld = (v, cur) => {
  const k = (x) => (x || "0.1.0").split("+")[0].split(".").map(Number);
  const a = k(v), b = k(cur);
  for (let i = 0; i < 3; i++) if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0);
  return false;
};
export const verName = (v) => "v" + (v || "0.1.0").split("+")[0];

export const STATUS_LABEL = {
  ok: ["贴合", "ok"],
  stretched: ["轻微加速", "ok"],
  tight: ["语速偏快", "warn"],
  overflow: ["溢出", "bad"],
  short: ["偏短", "blue"],
};
