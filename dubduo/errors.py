"""What went wrong, as a sentence that says what can be done. Whatever is written for the user is passed on as it is; what
comes from a library ("RuntimeError: CUDA out of memory …") is put into words here. The full text goes to the log."""
import errno
import re

_CJK = re.compile(r"[一-鿿]")


def _ffmpeg(text):
    low = text.lower()
    if "no space left" in low:
        return "磁盘空间不足，请清理磁盘后重试。"
    if "permission denied" in low:
        return "无法写入文件：文件正被其他程序使用，或没有写入权限。"
    if "no such file" in low:
        return "找不到所需的文件，可能已被移动或删除。"
    if any(w in low for w in ("invalid data found", "moov atom", "could not find codec", "end of file", "invalid argument")):
        return "视频文件已损坏，或格式不受支持。"
    last = next((x.strip() for x in reversed(text.splitlines()) if x.strip()), "")
    return f"处理视频时出错（FFmpeg：{last[:200]}）。"


def explain(e):
    text = str(e).strip()
    name = type(e).__name__
    low = text.lower()
    if text.startswith("ffmpeg failed"):
        return _ffmpeg(text)
    if isinstance(e, OSError):
        if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
            return "磁盘空间不足，请清理磁盘后重试。"
        if isinstance(e, PermissionError):
            return f"无法读写文件：{e.filename or text}。文件正被其他程序使用，或没有相应权限。"
        if isinstance(e, FileNotFoundError) and e.filename:
            return "未安装 FFmpeg，或未加入 PATH。" if str(e.filename) in ("ffmpeg", "ffprobe") else f"找不到文件：{e.filename}。可能已被移动或删除。"
    if "out of memory" in low:
        return "显存或内存不足。请关闭其他占用显卡的程序后重试，或在「设置 › 模型」中选择较小的模型，或改用云端处理。"
    # before the general case: these carry an address and a page of technical notes, also in Chinese (Windows' own messages)
    if name in ("LocalEntryNotFoundError", "HfHubHTTPError", "OfflineModeIsEnabled", "RepositoryNotFoundError") or "huggingface" in low or "hf-mirror" in low:
        return "模型下载失败，请检查网络后重试，或在「设置 › 存储空间」中更换下载源。"
    if _CJK.search(text) and not (isinstance(e, OSError) and e.errno):
        return text
    if isinstance(e, (ConnectionError, TimeoutError)) or name in ("ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError", "SSLError"):
        return "网络连接失败，请检查网络后重试。"
    return f"程序内部错误（{name}{': ' + text[:200] if text else ''}）。请重试；如反复出现，请将此信息反馈给开发者。"
