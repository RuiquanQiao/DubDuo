"""Which DubDuo made what.

Every stage run, translation and voice take is stamped with the version that produced it, so an old
project can be told apart from what the current version would do ("this line was voiced by 0.1.0,
before emotion matching existed"). Projects from before stamping existed count as 0.1.0.

VERSION is bumped for every batch of user-visible changes and described in CHANGES. BUILD is the git
commit (source checkout) or the commit the exe was synced from (written by scripts/sync_exe.py).
"""
import subprocess
from functools import lru_cache
from pathlib import Path

from . import __version__

VERSION = __version__
LEGACY = "0.1.0"

# newest first; shown to the user when a project was made with an older version
CHANGES = [
    ("0.2.0", [
        "项目：一部作品为一个项目，各集共用角色表、术语表和声音库，配音参考音频可跨集选用",
        "剧本分析：通读整集台词，识别角色名，并标注每句的情绪、表达方式和对象",
        "情绪校验：原句情绪强烈而配音明显平淡时标记出来",
        "翻译参考每句的情绪与表达方式",
        "添加一集时默认处理整集，可在时间条上选择范围并排除段落",
        "版本记录：每句配音和译文均记录生成版本",
        "处理进度：显示当前步骤、已用时间和剩余时间，按本机实际处理速度估算；单句配音、重新翻译等操作也显示进度",
        "歌曲识别：结合歌词内容与演唱特征识别片头曲、片尾曲和插曲，保留原唱，不翻译、不配音",
        "台词检查：补充识别在音乐中被漏掉的台词；一句中有两人说话时自动拆分；配音时连同原句拖尾一起去除日语",
        "敬称：默认译为英文称呼（Kuroi-san 译为 Miss Kuroi），译文中残留的日语会自动修正",
        "字幕：两人快速对话的短句合并为一条，以破折号区分说话人",
        "英文台词修改后，提示对应配音需要重新生成",
        "歌曲渐入：与歌曲重叠的台词配音时只去除说话声、保留歌声；片尾曲提前作为插曲出现时，按重复的歌词识别；混入台词的歌词片段在翻译前去除",
        "字幕优先：自动识别视频内嵌及同目录字幕的语言；日文字幕直接作为台词，英文字幕直接作为配音台词",
        "校对语音识别：语言模型找出与上下文不符的台词，对照画面中的字幕更正；仅由上下文推断的更正作为建议，可一键采用",
        "配音校验：配音长度远超台词应有长度时重新生成，嘶喊模仿失真时改用仅音色生成，仍不像角色的标记「音色不像」",
        "情绪曲线：逐句测量原声随时间变化的激动程度、重音位置、拖音、破音、气声与收尾方式，单句面板显示原声曲线",
        "情绪走向：按场景平滑出每个角色与整场戏的情绪轨迹，标出情绪转折；剧本分析与翻译据此理解每句的表演",
        "配音不再以贴合原句语调为目标：英语语序与日语不同，贴合日语语调适得其反；多次生成只按音色是否像角色择优",
        "配音音轨保留原片立体声：仅在被配音的台词处去除日语人声，音乐和保留原声的部分与原片完全一致",
        "主页：每集显示处理步骤、中断或失败原因、待处理句数、导出状态、原视频是否存在、占用空间以及添加和更新时间；处理中断或失败的集可继续处理，补全未完成的步骤和台词",
        "项目设置中可删除一集；主页显示各集占用空间与磁盘剩余空间",
        "存储空间：中间文件自动清理，人声与原声改存无损 FLAC，一整集的工作文件由约 1.6 GB 降至约 0.7 GB；导出视频的日语音轨直接复制原片；设置中可查看占用并删除不用的模型",
        "界面：可调整的面板布局、统一的视觉与文案规范",
    ]),
    ("0.1.0", ["首个版本：人声分离、语音识别、角色区分、翻译、配音、逐句编辑器、导出"]),
]


@lru_cache(maxsize=1)
def build():
    here = Path(__file__).resolve().parent
    f = here / "_build.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()[:12]
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=here.parent, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def stamp():
    """'0.2.0' or '0.2.0+abc1234' — what gets stored on takes and runs."""
    b = build()
    return f"{VERSION}+{b}" if b else VERSION


def base(v):
    """'0.2.0+abc1234' → '0.2.0'; '' (made before stamping) → LEGACY."""
    return (v or LEGACY).split("+")[0]


def key(v):
    return tuple(int(x) if x.isdigit() else 0 for x in base(v).split("."))


def older(v):
    return key(v) < key(VERSION)


def changes_since(v):
    """What changed after version v: [(version, [notes])]."""
    return [(ver, notes) for ver, notes in CHANGES if key(ver) > key(v)]


def info():
    return {"version": VERSION, "build": build(), "stamp": stamp(), "changes": [{"version": v, "notes": n} for v, n in CHANGES]}
