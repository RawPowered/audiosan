# Public preview validation

Version: `0.1.0-dev.4`.

## Verified in a Linux development environment

- 13 automated tests passed using Python 3.13 and FFmpeg/FFprobe: lossless text segmentation, chapter parsing, persistence, revision and take protection, interrupted queue recovery, authenticated HTTP/range access, human recording upload and idempotency, mixed-rate mastering, all four export formats, chapter metadata, empty first-run state, and human-only recovery/export with no new AI jobs. Test audio consists of generated tones, not production narration.
- Real loopback launcher test: authenticated state reports the new version and blank library, duplicate launch respects the library lock, graceful shutdown completes.
- JavaScript syntax checks for the application and Voiceover scripts.
- Release allowlist: application source, Windows launchers, graphical installer, README, license, technical documentation and isolated tests. No manuscript templates, prefilled narration descriptions or audition text, private project data, recordings, model weights, logs or credentials.

Reproduce: `python -m unittest discover -s tests -p 'test_*.py' -v`. FFmpeg-dependent tests require FFmpeg and FFprobe on PATH. The optional Qwen worker is not exercised with real model weights by these tests.

## Outstanding acceptance

Actual Windows installer and shortcut execution, Windows microphone permissions and physical recording, real Qwen GPU generation, browser visual QA for this exact public revision, long-book listening and production throughput. Earlier development revisions had Chromium fixture UI tests; those are not a substitute for current real-device validation. This is a preview, not a signed or fully qualified production release.
