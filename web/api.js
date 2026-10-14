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
};

export const STATUS_LABEL = {
  ok: ["贴合", "ok"],
  stretched: ["轻微加速", "ok"],
  tight: ["语速偏快", "warn"],
  overflow: ["溢出", "bad"],
  short: ["偏短", "blue"],
};
