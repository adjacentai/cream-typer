# Changelog

All notable changes to this project are tracked in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/), and the project
adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] — 2027-01-02

### Fixed
- Crash (`Abort trap: 6` / NSException) when the transcription "too short" branch fired. Tray UI updates (`set_title`, `set_status`, checkmark refresh) were happening on background threads (CGEventTap CFRunLoop, `_finish` daemon, whisper health check); AppKit requires `NSStatusItem` / `NSMenuItem` mutations on the main thread. Now wrapped in `PyObjCTools.AppHelper.callAfter`.

### Added
- **TinyASR engine** (`make run-tiny`): text is typed at the cursor while you speak. A key press, click or app switch stops the typing, and the rest is pasted at the end. Runs inside the app (`src/tinyasr.py`) with IP networking blocked by a macOS sandbox. Russian, English and Ukrainian; no translation. TinyASR is Apache-2.0; it is downloaded and built into `vendor/tiny`, not bundled. `make run-whisper` is the explicit name for the default engine.
- **Transcript history.** Every transcription is appended to `transcripts.txt` in the project root (gitignored) *before* it is pasted, so a Cmd+V that lands in the wrong window (or nowhere) never loses text. Errors are logged too. New menu-bar item «📜 History» opens the file. `CREAM_TYPER_HISTORY` overrides the path; empty disables.
- **One-command launch.** Plain `make` starts whisper-server if it isn't running, waits for the model to load, launches the app, and stops the server it started when the app quits (`KEEP_WHISPER=1` to keep it warm). A server that was already running is never touched.
- `scripts/whisper_server.sh` — whisper-server lifecycle: `start` / `stop` / `restart` / `status` / `wait` / `ensure` / `release` / `logs`, plus `install-service` / `uninstall-service` for a launchd agent that keeps the server up across logins. The server is started in its own session so a Ctrl+C in the launching terminal can't take it down.
- Makefile targets: `status`, `logs`, `doctor`, `help`, `app`, `whisper-start` / `whisper-stop` / `whisper-restart`, `service-install` / `service-uninstall`. Every target is self-documented via `make help`.
- `WHISPER_URL` (or `WHISPER_HOST` + `WHISPER_PORT`) can be set in the environment; the Makefile exports them so `make WHISPER_PORT=9000` moves the server and the client together.

### Changed
- The whisper request timeout now grows with the clip (`WHISPER_TIMEOUT` + audio seconds). A fixed 30 s was enough for a sentence but not for a five-minute dictation.
- `make run` (the default target) now manages whisper-server itself; the two-terminal `make whisper` + `make run` flow is no longer needed (`make whisper` still runs the server in the foreground). The "Whisper not running" hints point at `make whisper-start`.
- Runtime state (pidfile, logs) lives in `.run/` (gitignored; `RUN_DIR` to override).

## [0.1.0] — 2026-04-26

### Added
- First public release.
- Caps Lock toggle via CGEventTap (macOS).
- Whisper.cpp HTTP client for local transcription.
- Bidirectional translation by swapping `language` (sidesteps the broken `task=translate` on large-v3-turbo).
- Previous clipboard contents are saved and restored after Cmd+V.
- `make setup` — clones, builds whisper.cpp, and downloads the model in a single command.
- Platform abstraction layer (`src/backend/`) with Protocol contracts.
- pyproject.toml, ruff config, pytest config.
- LICENSE (MIT), CONTRIBUTING, CHANGELOG.
- GitHub Actions CI: lint + smoke imports on macOS.
- «🌍 Languages» submenu with 17 languages (Thai and Vietnamese added; total 18 modes including the flagship `→ English` shortcut).

### Changed
- Project restructure: source moved into `src/`, mapped to the `cream_typer` package via setuptools `package-dir`.
- Install via `pip install -e .[macos,dev]` instead of a raw `requirements.txt`.
- All UI strings, comments, and documentation translated to English (language picker labels remain as endonyms).
