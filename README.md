# Audiosan

**Your words. Your voice. Your audiobook.**

Audiosan is a local-first audiobook production studio for Windows. Import a manuscript, record your own narration or generate speech with a locally installed Qwen3-TTS model, review individual takes, and export a finished audiobook. No account, cloud voice subscription, or bundled sample book is required.

> **Public preview — v0.1.0-dev.4.** The core recording, project, export and local-server workflows have automated tests. Native Windows installation, physical microphone capture and actual Qwen GPU inference are not certified by those tests. See [release validation](docs/VALIDATION.md) before using it for irreplaceable production work.

## Get started

[Download the latest source ZIP](https://github.com/RawPowered/audiosan/archive/refs/heads/main.zip), extract it to a normal writable folder, and open `Install_Audiosan.cmd`. Choose **Install & launch** for per-user shortcuts, or **Run without installing** for portable use. You can also double-click `Run_Audiosan.cmd` in the extracted folder.

**Requirements**

- Windows 10/11, Python 3.10+ with Tk (Python 3.12 recommended), and a modern Edge or Chrome browser. [Get Python](https://www.python.org/downloads/windows/).
- A microphone for human narration. Allow microphone access in Windows and the local browser window when prompted.
- FFmpeg and FFprobe for mastered exports. Install a trusted [FFmpeg build](https://ffmpeg.org/download.html), or use `winget install -e --id Gyan.FFmpeg`; select both executables in Setup if they are not detected.
- **Optional AI narration:** a working [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) Python environment with a locally downloaded CustomVoice checkpoint. CUDA is recommended for NVIDIA acceleration. Human narration does not need Qwen or a GPU.

Audiosan itself uses Python's standard library and a locally served web interface. It does not install or upgrade your AI runtime, download model weights, or require Node.js.

## Make an audiobook

1. **Library:** import a UTF-8 TXT or Markdown file or paste your own manuscript. Inspect the detected chapters and passages, then create a project. The source manuscript is retained separately from editable spoken text.
2. **Voiceover:** select a passage, choose your microphone, adjust the teleprompter, record, stop and save, listen, then approve and continue. Retakes preserve earlier audio. Use focus mode for distraction-free reading.
3. **Studio:** edit spoken text and review selected audio, waveform and take history. Unlock an approved take before changing it. Audio from incompatible text revisions is not silently reused.
4. **Mastering:** explicitly choose **My voice only**, **Selected takes**, or **AI only**. Select the whole book, one chapter, a range from the beginning through a chapter, or a passage. Inspect the source counts and omissions. Export WAV, FLAC, MP3 or chaptered M4B. Export assembles saved audio; it does not start speech synthesis.

## Optional: generate with local AI

Open **Setup**, select the Python executable from your working Qwen environment, then select a locally cached [Qwen3-TTS 1.7B CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) checkpoint or supported local CustomVoice directory. Choose CUDA or CPU and run the environment check. In **Voice Lab**, choose a built-in voice, enter your own audition text and optional delivery instructions, and generate a short audition. Apply the voice to a project only after reviewing the result.

The separate inference worker retains the loaded model between passages. **Generate missing AI** starts the queue; **Mastering** only exports existing recordings. Pause after the current passage, resume pending jobs, or retry interrupted work. Existing human recordings are protected from replacement by AI jobs. Actual speed and resource use depend on the local model and hardware.

## What's inside

| Workspace | Purpose |
| --- | --- |
| Library | Local projects, chapter detection and import preview |
| Studio | Original/spoken text, playback, waveform, approvals and take history |
| Voiceover | Microphone recording, teleprompter, auto-scroll, live levels and review |
| Voice Lab | Local CustomVoice auditions and voice/delivery settings |
| Production | Recoverable AI queue, sampled GPU power, energy and cost estimates |
| Mastering | Explicit source and scope selection, pauses, loudness normalization and exports |
| Setup | Runtime detection, local paths, model configuration and theme settings |

Dark, light and system themes are supported. Mastering targets mono narration at approximately -19 LUFS and -2 dBTP, then measures the encoded result. Distributor-specific requirements may differ. GPU measurements are sampled; total workstation cost is an estimate based on the configured wall draw and tariff, not a utility meter reading.

## Data ownership and safe updates

The application folder and your library are separate. On Windows the default library is `%LOCALAPPDATA%\Audiosan\data` (the exact resolved path is displayed in Setup; packaged Python installations may redirect it). The `AUDIOSAN_DATA_DIR` environment variable or `launch.py --data-dir PATH` can select a different location. Use the same data location when upgrading.

Before updating, save any active recording, pause or cancel pending inference, wait for the current operation to finish, and select **Exit Audiosan**. Back up the entire library folder while the app is closed. Extract a new release over a portable application directory, or install a new side-by-side version. Never delete the data directory or re-import a book merely to upgrade the application. A running older backend must be exited before an updated application can open the same library. Closing the browser alone does not stop the backend.

Manuscripts, settings, raw WAVs, previews, database files and exports are stored locally, not in the repository. Unsaved microphone capture is held in memory until saved; recover a failed save by retrying or downloading the WAV before leaving. Individual recordings are limited to five minutes. The application is a single-user authenticated loopback service, not a network server. Do not expose its port to the internet. Local software running under the same account is outside its security boundary.

## Development

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
python launch.py --no-browser --data-dir ./local-test-data
```

The second command prints a private session URL for local development; do not share it. Tests use generated tones as isolated fixtures rather than synthetic production voices. FFmpeg-dependent tests skip when the executables are missing. See [architecture](docs/ARCHITECTURE.md) and [validation](docs/VALIDATION.md).

Current limitations: TXT/Markdown import, CustomVoice inference only, no voice cloning or automatic transcription, no full multitrack timeline, no automatic scientific rewriting, no bundled models or executables, no signed standalone installer. Windows hardware and listening quality require real-device testing. Report issues with version, OS, reproduction steps and sanitized diagnostics; never attach private books, recording files, session tokens or credentials.

## License and upstream components

Audiosan's original application code is offered under the [MIT License](LICENSE). Qwen3-TTS, model weights, PyTorch, FFmpeg and other optional runtimes are separately acquired and governed by their own licenses. None is bundled. Only record or generate content you have permission to use.

- [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)
- [FFmpeg documentation](https://ffmpeg.org/documentation.html)
- [SQLite WAL](https://www.sqlite.org/wal.html)
