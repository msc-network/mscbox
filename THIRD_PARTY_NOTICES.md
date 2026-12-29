# Third-Party Notices & Licences

mscbox's own source code is MIT licensed (see [LICENSE](LICENSE)). The components below are
downloaded at runtime or bundled with the desktop installer and remain subject to **their own**
licences. This file covers the material components; always check upstream for authoritative terms.

## Models (downloaded on demand from Hugging Face)

| Model | Used for | Licence | Commercial use of weights |
|---|---|---|---|
| `facebook/musicgen-small` | Base generation model (default) | [CC-BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) © Meta | **No — non-commercial only** |
| `facebook/musicgen-medium` | Base generation model (optional) | [CC-BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) © Meta | **No — non-commercial only** |
| `facebook/musicgen-large`, `facebook/musicgen-stereo-large` | Base generation models (optional) | [CC-BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) © Meta | **No — non-commercial only** |
| `laion/clap-htsat-fused` | Auto-captioning (audio↔text embeddings) | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) | Yes, per Apache-2.0 |
| `facebook/stem-fission` | Stem separation (Stem Fission Large / Small / Dereverb) | [MIT](https://huggingface.co/facebook/stem-fission) © Meta (audio encoders derived from PupuM2D, also MIT) | Yes, per MIT |
| demucs pretrained weights (htdemucs family) | Stem separation (default) | MIT © Meta | Yes, per MIT |

Note on the MusicGen weights: the CC-BY-NC licence covers the **model weights** distributed by
Meta under their research release. Fine-tuned adapters and LoRA deltas trained with mscbox depend
on those upstream rights, and generated audio is not automatically cleared for commercial use
either — see section 6 of [docs/TERMS.md](docs/TERMS.md). The AudioCraft *source code* is MIT; it
is the checkpoints that are non-commercial.

## Bundled in the desktop installer

| Component | Licence | Notes |
|---|---|---|
| `uv` (Astral) | MIT OR Apache-2.0 (dual) | Bundled as `uv.exe`/binary for one-time dependency setup; © Astral Software Inc. Upstream: https://github.com/astral-sh/uv. Full licence texts are shipped in the repository's [`licenses/`](licenses/) directory (`LICENSE-MIT.txt`, `LICENSE-APACHE.txt`) |

Bundled binaries ship with their upstream copyright and licence notices — for `uv` these are the
texts in [`licenses/`](licenses/); when redistributing modified installer builds, keep these
notices with the distribution.

## Python dependencies (installed by setup)

| Package | Licence | Notes |
|---|---|---|
| PyTorch (`torch`) | BSD 3-Clause | Core tensor/deep-learning framework © Meta and contributors |
| `torchaudio` | BSD 2-Clause | Audio I/O and processing |
| `audiocraft` | MIT | Meta's audio library; provides the MusicGen implementation |
| `demucs` | MIT | Meta's source separation; pretrained weights download on first use |
| `stem-fission` | MIT | Meta's SOTA source separation (installed from a pinned git commit); weights download on first use into the mscbox models folder |
| `torchcodec` | BSD 3-Clause | FFmpeg-based audio decoding used by stem-fission © Meta |
| `xformers` | BSD 3-Clause | Attention kernels (pinned to 0.0.35 for audiocraft compatibility) |
| `transformers` | Apache-2.0 | Pulls in CLAP captioning model support © Hugging Face |
| `soundfile` (Python bindings) | BSD-style | WAV read/write wrapper © PyPI contributors |
| `libsndfile` (C library) | **LGPL-2.1** | The underlying audio I/O library — LGPL, not permissive; dynamically linked via `soundfile`, so standard LGPL relink/replacement terms apply |

Plus standard transitive dependencies (numpy, scipy, FastAPI/uvicorn, etc.), each under its own
permissive licence. The full dependency tree can be inspected with `uv pip list` in the app's
managed environment.

## System packages (Docker image only)

| Component | Licence | Notes |
|---|---|---|
| FFmpeg (`ffmpeg` apt package) | LGPL-2.1+ or GPL-2+, depending on build configuration | Installed in the Docker image for audio decoding; not bundled with the desktop installer. Debian/Ubuntu builds are LGPL by default unless GPL components (e.g. x264/x265) are enabled |

The exact licence of an FFmpeg build is determined by its configure flags — check
`ffmpeg -L` / `ffmpeg -version` on the binary you distribute or install.

## Website assets & fonts

- Inter font family — SIL Open Font License 1.1
- mscbox logo and wordmark — © Cromon Ltd

*Last reviewed: December 2026 against the licences published on Hugging Face, PyPI and upstream
repositories.*