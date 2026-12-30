<p align="center">
  <img src="docs/logo.svg" width="72" alt=""><br>
  <b>DubDuo</b> · 保留原声线的开源 AI 配音工作室
</p>

<p align="center"><a href="README.md">English</a> · 简体中文</p>

![编辑器：视频、台词、逐句修改与时间轴](docs/images/editor.png)

DubDuo 把视频的对白翻译成另一种语言（目前主打 日语 → 英语），**用原配音演员的声线和表演**重新念出来，并且让你能精修到每一句。

- **保留声线和表演**：用原片里角色自己的声音做克隆参考，再把这一句的原声当作「表演参考」，喊叫、哽咽、耳语会跟着走。
- **逐句精修**：点中任意一句 → 改日语原文 / 告诉 AI 哪里不对让它只重译这一句 / 重新配音并从多个版本里挑 / 拖动时间轴微调。锁定的句子不会被整体重跑覆盖。
- **为配音而翻译**：每句按原句时长给出「音节预算」，先靠改写措辞贴合时长，再小幅调速（上限 1.3×），最后才提示你处理；画面永远不动。
- **看画面**：自动判断哪些台词说的时候画面里没有人（画外音），这些句子的配音允许多拖一点；看得到嘴的句子严格卡时间。
- **回听检查**：配完用英语语音识别把每句听一遍，漏词、念错、被截断的句子会被标出来。
- **自动区分角色**：按声纹聚类说话人；角色可以存进**跨集声音库**，下一集自动认出来。
- **作品（多集）**：同一部动漫的各集放进一个作品，共用角色表、术语表和声音库。某个角色这集只说了两句，配音时会借用其他集里他的原声做参考。
- **读剧本**：AI 通读整集台词，像配音导演一样给角色认名字（附理由，不确定的只给建议），并标出每句的情绪、强度、语气（喊 / 耳语 / 哭腔…）和对谁说。翻译按它措辞，你可以逐句改。
- **情绪曲线**：测量每句原声随时间变化的激动程度、重音、拖音、破音和收尾，并连成整集的情绪走向。它用来帮助读剧本和翻译理解每句的表演，而不是让英文配音去贴合日语语调（两种语言语序不同）。原句很激动、配音却明显平淡的句子会被标出来。
- **版本记录**：每句配音、每次翻译都记下是哪个版本的 DubDuo 做的，旧版本做的内容会单独提示，可以只看、只重配这些。
- **选片段**：新建项目默认整集；也可以在胶片条上看画面、听声音，拖把手选范围，标出要跳过的段落（片头曲、下集预告）。
- **保留背景音乐和音效**：先把对白和 BGM/音效分离，只替换对白。
- **本机或自己的云端账户**：一个开关决定全部模型在哪里运行，包括翻译；翻译也可以改用自己的 API Key。
- **导出**：MKV（英配 + 日语原声双音轨 + 英/日/双语字幕，播放器里随时切换），或者烧录双语字幕的 MP4。
- **学英语**：双语字幕、单句循环、0.5× 慢放；AI 从台词里挑出值得学的表达并配中文解释，可导出成 Anki 卡片。
- **撤销 / 重做**（Ctrl+Z / Ctrl+Y）、术语表改了只重译用到它的句子、每个项目的 token 用量记账。

> ⚠️ 请只处理你有权使用的内容，并尊重配音演员对自己声音的权利。克隆他人声音前请取得同意；公开发布 AI 配音内容请标注。

## 快速开始（Windows）

需要 Python 3.10–3.12 和 [FFmpeg](https://www.gyan.dev/ffmpeg/builds/)（在 PATH 中）。显卡二选一：NVIDIA 显卡（显存 6 GB 或以上），或在设置中连接 Modal 云端账户（见下）。模型在第一次用到时自动下载。

```bash
git clone https://github.com/RuiquanQiao/DubDuo && cd DubDuo
start.bat
```

`start.bat` 第一次运行会在项目目录里建好虚拟环境、装好依赖，然后打开 DubDuo 窗口。

**自己打包 exe**：`scripts\build_exe.bat`，产物在 `dist\DubDuo\`。开发时执行一次 `git config core.hooksPath .githooks`，之后每次 commit 都会自动更新 exe（只改了 `dubduo/` 或 `web/` 时几秒钟完成）。

macOS / Linux：`./start.sh`（在浏览器里打开界面）

**Linux 服务器 / Docker**（NVIDIA 显卡）：

```bash
docker build -t dubduo .
docker run --gpus all -p 7860:7860 -v dubduo-data:/data -v /path/to/videos:/videos dubduo
```

**命令行，不开界面**：

```bash
python -m dubduo dub "video.mkv" --series 咒术回战 --format mkv          # 整集
python -m dubduo dub "video.mkv" --start 12:30 --duration 4:00            # 只配一段
```

## 处理位置：本机或云端

在 设置 › 模型 的「处理位置」中二选一：全部模型在本机运行，或全部在**你自己的** [Modal](https://modal.com) 账户中运行（每月有 30 美元免费额度），包括翻译、语音识别、分离人声和配音。选择云端后不需要 Ollama 或 API Key。云端接收声音、台词，以及用于判断人物是否出镜的低清无声画面（每秒 3 帧）；原视频不上传。

每个任务用了多少 token、多少显卡时间、大约多少费用，都记录在 设置 › 用量 中，可导出为 CSV。

## 配音模型

| 模型 | 运行位置 | 许可 |
|---|---|---|
| Qwen3-TTS 1.7B（默认）/ 0.6B | 本机或云端 | Apache-2.0 |
| IndexTTS-2.5 | 仅云端 | bilibili 模型使用许可，商用前须查阅条款 |
| Fish Audio Drama 3 | 仅云端 | 社区许可：未经本人同意，不得克隆可辨识的真人声音 |

实测数据见 [docs/voice-models.md](docs/voice-models.md)。

## 翻译用的大模型

在 设置 › 模型 中选择：

| 选项 | 说明 |
|---|---|
| Gemma 4 31B | 处理位置为云端时的默认选项，在你的 Modal 账户中运行 |
| Ollama | 处理位置为本机时的默认选项，默认模型 `gemma4:31b-cloud` |
| DeepSeek / OpenAI / OpenRouter | 填你自己的 API Key |
| 任意 OpenAI 兼容接口 | 填地址 + 模型名 |

## 流水线

| 步骤 | 默认模型 | 许可证 |
|---|---|---|
| 分离对白 / 背景音 | BS-RoFormer（audio-separator） | MIT |
| 日语识别 | [litagin/anime-whisper](https://huggingface.co/litagin/anime-whisper)（动漫/游戏台词专用） | MIT |
| 说话人声纹 | WeSpeaker ResNet293 | CC-BY-4.0 |
| 读剧本（认角色名、标情绪） / 翻译 | 任意 OpenAI 兼容 LLM | — |
| 语气测量（音高、起伏、明亮度） | librosa pYIN | ISC |
| 声音克隆配音 | [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) 1.7B / 0.6B | Apache-2.0 |
| 变速不变调 | WSOLA（audiotsm） | MIT |
| 画外音判断 | [deepghs 动漫人脸 / 头部检测](https://huggingface.co/deepghs/anime_face_detection) | MIT |
| 回听检查 | Whisper small.en | MIT |
| 画面字幕读取（校对可疑台词） | [RapidOCR](https://github.com/RapidAI/RapidOCR)（PP-OCR，中日英） | Apache-2.0 |
| 歌曲段落中对白与歌声分离 | [BandIt v2](https://github.com/kwatcharasupat/bandit-v2) 多语言权重（首次使用时下载） | 代码 Apache-2.0，权重 CC BY-SA 4.0 |

视频里内嵌的或放在视频旁边的字幕会被自动识别语言并选上：日文字幕直接作为台词（不经语音识别，只用声音校准时间）；英文字幕直接作为配音台词，只在与原句时长相差较大时调整措辞；带角色名的 ASS 字幕还能直接告诉 DubDuo 每句是谁说的。没有字幕数据时用语音识别，与上下文不符的句子由大模型挑出，再读取画面里烧录的字幕（如有）来更正。

## 开发

```bash
.venv\Scripts\python -m dubduo serve   # 不开桌面窗口，用浏览器调试前端
```

- `dubduo/`：Python 后端（FastAPI）。每个处理步骤一个模块，`pipeline.py` 负责编排，`server.py` 是 HTTP API。
- `web/`：前端，Preact + htm，**不需要构建**，改了刷新就行。
- `scripts/check.py`：自检。语法、API、以及用无头浏览器在 5 种窗口尺寸下打开每个界面，自动找溢出、文字被截、控件互相遮挡、区域太小、JS 报错和失败的请求（测试数据是 `tests/fixture.py` 造的极端情况，不碰你的项目）。commit 前自动运行，不通过就不让提交。截图在 `.cache/check/shots/`。
- `docs/ui-guidelines.md`：界面规范；`docs/voice-models.md`：配音模型的实测与接入方法。
- `scripts/readme_shots.py`：重新生成本页的截图（虚构的作品，不读取你的项目）。

欢迎 PR。提交的代码按 Apache-2.0 授权（见 LICENSE 第 5 条），不需要另外签协议。

## 许可证

Apache-2.0。注意：DubDuo 调用的第三方模型各有自己的许可证（见上表）。
