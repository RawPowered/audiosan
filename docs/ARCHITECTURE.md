# Architecture

- `launch.py`, `installer.py`, `*.cmd`: Windows portable and per-user launch. Application code and library storage remain separate.
- `audiosan/server.py`: standard-library authenticated loopback HTTP service, session bootstrap, same-origin mutation checks, bounded uploads and opaque audio IDs. A library lock prevents competing writers. Version and path checks prevent accidental reconnection to an outdated runtime.
- `audiosan/core.py`: manuscript parsing, segmentation, SQLite project/take/job state, WAV validation and FFmpeg assembly. Audio is validated before atomic promotion. Human recordings and AI takes are bound to spoken text revisions; AI takes also bind model/profile. Source-aware export selection never enqueues synthesis or mutates active selections.
- `audiosan/runtime.py`: persistent queue and separate inference subprocess, sampled GPU telemetry and estimated energy budget. Failed jobs require explicit retry; unfinished work is marked interrupted on restart.
- `audiosan/worker.py`: optional Qwen adapter in a user-selected runtime, local-only checkpoint resolution and CustomVoice inference.
- `audiosan/web/`: local HTML/CSS/JavaScript, AudioWorklet PCM16 microphone capture, teleprompter, waveform playback, source-aware mastering and themes.
- `tests/`: isolated generated audio fixtures and regression tests. No production manuscript, audio or model data.

Trust boundary: a single local user, trusted executable/model paths and OS account. No internet-facing service, authentication federation, automatic cloud uploads or multi-user isolation. Preserve the entire closed library for backup and recovery.
