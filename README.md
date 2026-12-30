<p align="center">
  <img src="docs/logo.svg" width="72" alt=""><br>
  <b>DubDuo</b> · open-source AI dubbing that keeps the original actors' voices
</p>

<p align="center">English · <a href="README.zh-CN.md">简体中文</a></p>

![The editor: video, lines, one line being edited, timeline](docs/images/editor.png)

DubDuo translates the dialogue of a video and speaks it again **in each character's own voice, with the performance of the original line**, then lets you refine every single line. It was built for Japanese animation dubbed into English; other languages can be selected.

The interface is in Chinese for now.

## What it does

- **Keeps voice and performance.** The character's own lines are the reference for the voice, and the original line itself is the reference for how it is acted: shouting, sobbing and whispering carry over.
- **Tells the characters apart.** Speakers are grouped by voice. A language model reads the script, names them with its reasons, and notes the emotion of every line. Characters are kept in a voice library and recognised in the next episode.
- **Translates for dubbing.** Every line has a syllable budget from the length of the original. Wording is adapted first, the speed is changed only a little, and the picture never moves. Lines spoken off screen are detected and may run longer.
- **Checks its own work.** Every dubbed line is listened to again by speech recognition; missing, misread or cut-off words are flagged.
- **Editing line by line.** Change the text, give the translator an instruction, voice a line again and pick from the versions, drag it on the timeline. Locked lines are never overwritten.
- **Keeps music and effects.** Dialogue is separated from the soundtrack, and only the dialogue is replaced.
- **Uses subtitles when there are any.** Embedded, separate, or burned into the picture.
- **Exports** MKV with both sound tracks and selectable subtitles, or MP4 with burned-in bilingual subtitles.
- **Runs here or in your own cloud account.** One switch runs every model, translation included, on your graphics card or in your own [Modal](https://modal.com) account. The cloud needs neither Ollama nor an API key. Tokens, graphics-card time and estimated cost of every task are recorded.
- **Eight looks**, light and dark.

| | |
|---|---|
| ![Projects and episodes](docs/images/home.png) | ![Choosing a look in the settings](docs/images/styles.png) |

The series in these pictures is made up.

> ⚠️ Only process material you are entitled to use, and respect the rights voice actors have in their voices. Get consent before cloning somebody's voice, and label AI dubbing when you publish it.

## Quick start (Windows)

You need Python 3.10–3.12, [FFmpeg](https://www.gyan.dev/ffmpeg/builds/) on the PATH, and either an NVIDIA card with 6 GB of memory or a Modal account.

```bash
git clone https://github.com/RuiquanQiao/DubDuo && cd DubDuo
start.bat
```

The first start creates a virtual environment in the project folder, installs the dependencies and opens the DubDuo window. Models are downloaded when they are first needed. `scripts\build_exe.bat` builds a program folder with `DubDuo.exe`.

macOS and Linux: `./start.sh` (opens in the browser). Linux server with an NVIDIA card:

```bash
docker build -t dubduo .
docker run --gpus all -p 7860:7860 -v dubduo-data:/data -v /path/to/videos:/videos dubduo
```

Without the interface: `python -m dubduo dub "video.mkv" --format mkv`

## Models

| Step | Default | Licence |
|---|---|---|
| Separating dialogue from music | BS-RoFormer (audio-separator) | MIT |
| Japanese speech recognition | [litagin/anime-whisper](https://huggingface.co/litagin/anime-whisper) | MIT |
| Speaker voiceprints | WeSpeaker ResNet293 | CC-BY-4.0 |
| Script reading, translation | Gemma 4 31B in the cloud; any OpenAI-compatible model: Ollama, DeepSeek, OpenAI, OpenRouter … | — |
| Voices | [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) 1.7B or 0.6B | Apache-2.0 |
| Voices, cloud only | IndexTTS-2.5, Fish Audio Drama 3 | their own licences, see [voice-models.md](docs/voice-models.md) |
| Listening back | Whisper small.en | MIT |
| Heads on screen | [deepghs anime face / head detection](https://huggingface.co/deepghs/anime_face_detection) | MIT |
| Reading burned-in subtitles | [RapidOCR](https://github.com/RapidAI/RapidOCR) | Apache-2.0 |
| Dialogue under songs | [BandIt v2](https://github.com/kwatcharasupat/bandit-v2) | code Apache-2.0, weights CC BY-SA 4.0 |

## Development

- `dubduo/`: Python back end (FastAPI), one module per step; `pipeline.py` runs them, `server.py` is the HTTP API.
- `web/`: front end in Preact and htm, no build step.
- `scripts/check.py`: unit tests, API checks and a layout audit of every screen at five window sizes and in every look, on made-up data. `git config core.hooksPath .githooks` runs it before each commit; GitHub Actions runs it on every push.

Pull requests are welcome.

## Licence

Apache-2.0. The models DubDuo uses have licences of their own (see above).
