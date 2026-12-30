"""Command line.

  python -m dubduo serve [--host 0.0.0.0] [--port 7860]   web UI for servers / Docker (desktop users run DubDuo.exe)
  python -m dubduo dub VIDEO [--src-lang auto] [--tgt-lang en] [--start 12:30] [--duration 4:00] [--sub-ja FILE] [--format mkv|mp4|all] [--series 咒术回战]
                                                          whole pipeline without any UI, prints progress, exports
"""
import argparse
import sys
from pathlib import Path


def _secs(s):
    if not s:
        return 0.0
    out = 0.0
    for part in str(s).split(":"):
        out = out * 60 + float(part)
    return out


def serve(a):
    import uvicorn
    if a.browser:
        import threading
        import webbrowser
        threading.Timer(2.0, lambda: webbrowser.open(f"http://{a.host}:{a.port}")).start()
    uvicorn.run("dubduo.server:app", host=a.host, port=a.port, log_level="warning")


def dub(a):
    from . import layout, pipeline, series
    from .project import Project
    layout.migrate()
    title = a.series or series.title_from(a.name or Path(a.video).stem)
    sid = (next((x for x in series.all_series() if x.name == title), None) or series.create(title)).id
    sub_ja, sub_ref, ref_stream = a.sub_ja or "", a.sub_ref or "", None
    if not a.no_subs:  # subtitle data in or next to the video, unless given explicitly
        from . import media, subtitles
        ja, ref = subtitles.pick(a.video, media.probe(a.video), a.src_lang, a.tgt_lang)
        if not sub_ja and ja:
            sub_ja = ja["file"] or f"stream:{ja['stream']}"
        if not sub_ref and ref:
            sub_ref, ref_stream = ref["file"], ref["stream"]
        for what, s in (("原文台词", ja), ("参考译文", ref)):
            if s:
                print(f"{what}字幕：{s['file'] or '内嵌字幕 #' + str(s['stream'])}")
    p = pipeline.create(a.video, a.name or "", _secs(a.start), _secs(a.duration), a.audio_stream, sub_ja, sub_ref, ref_stream,
                        series_id=sid, episode=a.episode or "", src_lang=a.src_lang, tgt_lang=a.tgt_lang)
    p.honorifics, p.context = a.honorifics, a.context or ""
    p.save()

    import time

    from .eta import LABELS

    class Job(pipeline.Job):
        """Prints progress instead of feeding the UI; same planning and remaining-time estimate."""
        last = ""

        def say(self, msg, progress=None):
            super().say(msg, progress)
            rem = self.remaining()
            step = f"{LABELS.get(self.steps[self.step][0], '')} " if self.steps else ""
            left = f"剩余约 {rem / 60:.0f} 分钟  " if rem is not None else ""
            line = f"[{self.progress * 100:5.1f}%] {step}{left}{msg}"
            if line != self.last:
                print(line, flush=True)
                self.last = line

    job = Job(p.id, "auto", None)
    job.status, job.started = "running", time.time()
    from . import usage
    meter, status = usage.begin("auto", p.id, step=lambda: job.steps[job.step][0] if job.steps else "", job=True), "error"
    try:
        pipeline.stage_all(Project.load(p.id), job)
        pipeline.stage_render(Project.load(p.id), job, kind=a.format)
        status = "done"
    finally:
        usage.finish(meter, status)
    print(f"已完成。可在 DubDuo 的项目「{series.load(sid).name}」中打开本集，逐句修改。")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dubduo")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="web UI (servers, Docker)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=7860)
    s.add_argument("--browser", action="store_true", help="open a browser tab")
    d = sub.add_parser("dub", help="dub a video end to end without UI")
    d.add_argument("video")
    d.add_argument("--name")
    d.add_argument("--start", help="mm:ss")
    d.add_argument("--duration", help="mm:ss (default: to the end)")
    d.add_argument("--audio-stream", type=int, default=0)
    d.add_argument("--src-lang", default="auto", help="language spoken in the video (ja, zh, en, ko …; default: detected)")
    d.add_argument("--tgt-lang", default="en", help="dub language (en, zh, ja, ko, fr, de, es, it, pt, ru)")
    d.add_argument("--sub-ja", help="subtitle file in the source language (skips speech recognition)")
    d.add_argument("--sub-ref", help="reference translation subtitles (official subs in the dub language: used as the dub script)")
    d.add_argument("--no-subs", action="store_true", help="ignore subtitles in or next to the video (found and used by default)")
    d.add_argument("--honorifics", choices=["keep", "adapt", "drop"], default="adapt")
    d.add_argument("--context", help="series / scene notes for the translator")
    d.add_argument("--format", choices=["mkv", "mp4", "all"], default="mkv")
    d.add_argument("--series", help="project (the show) this episode belongs to; created if new. Default: from the file name. "
                                           "Episodes of one project share voices, names and glossary")
    d.add_argument("--episode", help="episode label, e.g. S02E05 (guessed from the file name if omitted)")
    a = ap.parse_args(argv)
    if a.cmd == "dub":
        dub(a)
    elif a.cmd == "serve":
        serve(a)
    else:
        ap.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
