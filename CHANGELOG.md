# Changelog

All notable changes to mscbox are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Terms & License page: `docs/TERMS.md` + `website/terms.html` — as-is/no-support disclaimer, limitation of liability, copyright/responsibility clauses for training material and generated audio (no endorsement of infringement), user indemnity; shown in the app under Settings, on the website (linked from all footers) and in docs + README
- Marketing/product website (`website/`): landing page, full REST API reference at `api.html`, deployed to GitHub Pages and served live at https://mscbox.com (custom domain verified); mscbox.net acts as a backup alias that redirects to the .com domain
- Docker support: `Dockerfile` + docs/docker.md (GPU passthrough via `--gpus all`, state volume at `/data`)
- GitHub Actions release pipeline: pushing a `v*` tag builds Windows/Linux/macOS installers and attaches them to the GitHub release automatically
- `mscbox serve --host` flag (needed for containerised deployments; defaults to 127.0.0.1 as before)

## [0.1.0] - 2026-12-20

mscbox — local music generation and fine-tuning trained on your own recordings.

### Added
- **Library**: scan any folder for audio, curate tracks (include/remove), caption tracks manually or with auto-captioning; Clear library button resets everything without touching files on disk; persistent scan progress in the toolbar
- **Training**: LoRA fine-tuning of MusicGen (small/medium) on your prepared clip set; graceful Stop training that saves a partial adapter with all progress so far; adapter library with metadata; base-model download surfaced in the UI log
- **Generation**: text-prompted generation with prompt helpers, temperature / CFG / seed controls, durations up to 10 minutes, audio continuation ("extend"), stop/interrupt mid-generation (reliably re-armable)
- **Outputs**: filename includes prompt slug + adapter + seed; sidecar JSON metadata for every clip; Recent generations list reads from disk and survives restarts; save/load generation settings as JSON; delete button removes a clip and its metadata from disk
- **Desktop app**: Tauri shell with one-time dependency install (bundled `uv`, no Python prerequisite), NSIS installer for Windows
- Dark / Light / System theme picker, teal brand accent
- CLI (`mscbox serve`, etc.), FastAPI service, web UI served locally; app version exposed via `/api/status` and shown in Settings

[Unreleased]: https://github.com/msc-network/mscbox/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/msc-network/mscbox/releases/tag/v0.1.0