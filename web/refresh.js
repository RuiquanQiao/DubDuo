// What of an episode is out of date (dubduo/refresh.py) and 全部更新, which brings all of it up to date in one run.
import { api, fmtSpan } from "./api.js";
import { ask, toast } from "./ui.js";

const NAME = { mkv: "MKV", mp4: "MP4" };
const REVIEW = "尚未查找遗漏的台词、识别歌词和拆分含两人台词的句子";

// "配音由旧版本生成 91 句，…"
export const reasonsText = (r) => [...r.reasons.map((x) => `${x.label} ${x.ids.length} 句`), ...(r.review ? [REVIEW] : [])].join("；");

// on an episode's card, where only the numbers are known
export const oldText = (o) => [o.voices && `${o.voices} 句配音`, o.texts && `${o.texts} 句翻译`].filter(Boolean).join("、") || "台词检查";

// Asks once, says everything that will be done and for how long, and queues it. Returns whether it was queued.
export async function updateAll(pids) {
  try {
    const got = (await Promise.all(pids.map(async (id) => ({ id, ...(await api.get(`/api/projects/${encodeURIComponent(id)}/outdated`)) })))).filter((r) => r.reasons);
    if (!got.length) { toast("所选内容均为最新，无需更新。"); return false; }
    const sum = (k) => got.reduce((n, r) => n + r[k], 0);
    const kinds = [...new Set(got.flatMap((r) => r.exports))].map((k) => NAME[k] || k);
    const steps = [got.some((r) => r.review) && "检查遗漏的台词和歌词", sum("texts") && `重新翻译 ${sum("texts")} 句`, sum("voices") && `重新配音 ${sum("voices")} 句`, "回听校验", "重新合成音轨",
      kinds.length && `重新导出 ${kinds.join("、")} 视频（替换原导出文件）`].filter(Boolean);
    if (!(await ask(`更新${got.length > 1 ? `全部 ${got.length} 集` : "本集"}？将依次${steps.join("、")}，预计约 ${fmtSpan(sum("seconds"))}。原配音版本保留；已锁定的台词不受影响，如需保留某句译文，请先锁定。`, { ok: "全部更新" }))) return false;
    for (const r of got) await api.post(`/api/projects/${encodeURIComponent(r.id)}/run/update`);
    toast("已加入处理队列");
    return true;
  } catch (e) { toast(e.message, true); return false; }
}
