<p align="center">
  <img src="branding/mscbox-app-assets-v2/wordmarks/mscbox-light-640.png" alt="mscbox" width="380">
</p>

# mscbox

**[mscbox.com](https://mscbox.com)** · [API docs](website/api.html)

Local music generation and fine-tuning trained on **your own recordings** — an
LM Studio-style workflow for music: point it at your folders, tag your clips,
train style adapters ("LoRAs"), save them as a library, and generate new music
in your sound.

Built on [Meta's AudioCraft](https://github.com/facebookresearch/audiocraft)
(MusicGen + EnCodec) with a dependency-free dataset pipeline around it.

> 🎧 **[Hear an example](examples/generation_demo.wav)** — 8 seconds of music generated
> locally by mscbox, straight from the machine it runs on. No DAW, no cloud.
>
> Style adapters are trained **on your machine from your own library** and stay local —
> none ship with the repo.

> **Status: alpha.** Dataset pipeline, clip preparation, local web UI, training jobs,
> the adapter library and a native desktop shell (Tauri) with managed-environment
> bootstrap are working. Installers/Docker packaging are the current focus (see Roadmap).
> Full setup guide: **[docs/installation.md](docs/installation.md)**.

## Features

- **Dataset scanning** — recursively index any folder of audio (wav/flac/mp3/...),
  with duration/sample-rate/bit-depth probing, duplicate detection, and best-effort
  parsing of catalog-style filenames (`ABST013_02 - Artist - Title.wav`)
- **Manifest-based curation** — every track gets editable tags/captions and an
  include/exclude flag; your files are never moved or duplicated
- **Auto-caption suggestions** — CLAP zero-shot tagging suggests a caption per
  track (✨ button, or bulk "auto-caption untagged"); suggestions save directly
  into the manifest and stay fully editable (per-track ⌫ clear + bulk 🧹)
- **Local web app** (`mscbox serve`) — library browser with inline
caption/tag curation and text-to-music generation in the browser (the desktop shell
will wrap this same service)
- **Clip preparation** — loudness-normalized, resampled, sliced training segments via ffmpeg
- **Stem splitting & combining** — split any generation or library track into
  vocals/drums/bass/other (demucs), manage them in a waveform stems player, and stitch
  clips into one piece with crossfades via the combine tray
- **GPU generation & (coming soon) fine-tuning** — verified on RTX 4090, works with
  any NVIDIA GPU via CUDA; Apple Silicon via MPS; CPU fallback supported

## Requirements

| Component | Minimum | Recommended |
|---|---|---|
| OS | Windows / Linux / macOS | — |
| Python | 3.10 – 3.12 | 3.11 (best-supported by AudioCraft) |
| ffmpeg | any recent build (must be on `PATH`) | — |
| GPU | none (slow) | NVIDIA, 8 GB+ VRAM (tested: RTX 4090, 24 GB) |
| Disk | ~15 GB for the ML environment + model weights | — |

## Installation

**Just want to use it?** The desktop app sets itself up on first run — see the full
[installation guide](docs/installation.md) for installers, CPU-only setups, and
environment variables (`MSCBOX_HOME`, `MSCBOX_PIP`, …).

### One-command setup (recommended)

**Windows** (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
bash scripts/setup_unix.sh
source .venv/bin/activate
```

The scripts create a `.venv`, install PyTorch with the right CUDA build, install
AudioCraft and dependencies, and verify GPU availability. Expect several GB of
downloads on first run.

### Manual setup

<details>
<summary>Step-by-step (and the gotchas the scripts handle for you)</summary>

1. Create a virtual environment with Python 3.10–3.12:

   ```bash
   py -3.11 -m venv .venv        # Windows
   python3 -m venv .venv         # Linux/macOS
   ```

2. **Windows only:** PyPI serves *CPU-only* torch wheels, so install the CUDA
   build from PyTorch's index first:

   ```bash
   .venv/Scripts/pip install --index-url https://download.pytorch.org/whl/cu128 torch torchaudio
   ```

3. Install the rest (Linux/macOS: plain `pip install -r requirements.txt` gets a
   CUDA-enabled torch automatically when an NVIDIA driver is present):

   ```bash
   .venv/Scripts/pip install -r requirements.txt    # Windows
   pip install -r requirements.txt                  # Linux/macOS
   ```

4. Install this package and verify:

   ```bash
   pip install -e .
   python -c "import torch; print(torch.cuda.is_available())"
   ```

Known traps (all handled by the setup scripts):
- PyPI torch on Windows is CPU-only → use the `cu128` index above.
- xformers must stay at **0.0.35**; 0.0.36 moved `memory_efficient_attention`
  behind an empty `mslk` stub that AudioCraft cannot import yet (pinned in
  requirements.txt).
- torchaudio 2.11+ defaults to a TorchCodec save backend; this project writes
  WAV via `soundfile`.
- If pip is configured globally with NVIDIA's decommissioned index
  (`pypi.ngc.nvidia.com`), remove that `extra-index-url` from your `pip.ini`.

</details>

## Usage

Scan a music library into a manifest:

```bash
mscbox scan "C:/Music/My Releases"            # or: python -m mscbox scan ...
mscbox stats                                  # summarise the indexed library
```

This writes `data/manifest.json`: one entry per audio file with probed technical
stats, parsed artist/title/catalog metadata, and empty `tags` / `caption` fields
plus an `included` flag for curation. Exact duplicates are detected via a cheap
content hash and marked excluded by default.

The manifest is the backbone of everything downstream: captions become training
text-conditioning, `included` controls what trains, and the web app reads/writes
the same format.

### Web app (library curation + generation)

```bash
mscbox serve          # opens http://127.0.0.1:8765 in your browser
```

The UI lists every track with its duration, an include/exclude checkbox for
curation, and a caption field (saved on blur) that becomes the track's training
text-conditioning. **Load folder** opens a native OS directory dialog (a
paste-a-path panel is kept as fallback), preview playback helps while tagging,
and ✨ auto-caption suggests a draft caption per track — individually or for all
untagged tracks at once.

Each tab is its own page (`#/library`, `#/train`, `#/generate`, `#/settings`),
so refreshes and bookmarks land where you left off. The **Settings** page stores
your preferred base model server-side:

- **musicgen-small** — fast to train/generate; ~30 s context, long clips can lose focus.
- **musicgen-medium** — noticeably better long-form coherence; slower, and the first
  use downloads ~2.5 GB from Hugging Face. Batch size 2 is a safe training setting.

Adapters remember which base model they were trained on and always load on it;
the Train tab defaults to your saved preference (with an override dropdown).

The Generate tab runs text-to-music jobs on the GPU in
the background and plays results inline. Recent generations are read back from
disk (sidecar `.json` metadata), can be replayed with their exact settings, and
each row has an **⤳ Extend** button that continues the clip: audiocraft's
audio-continuation feeds the tail of the source as context and generates new
audio after it — the Duration slider then sets how many *extra* seconds to add.
Extended clips are saved as `<source>-ext-s<seed>.wav` with an `extends`
reference in their metadata.

### Prepare training clips + train your own adapters

```bash
mscbox prepare --segment 30        # normalize + slice all included tracks
mscbox tokenize                    # cache EnCodec tokens (fast, GPU)
mscbox train --name my-style --steps 500   # LoRA fine-tune -> adapters/my-style/
mscbox adapters                   # list saved adapters
```

`prepare` writes normalized (EBU R128, -16 LUFS), resampled (32 kHz) segments to
`data/clips/`. `train` injects low-rank adapters into MusicGen-small's transformer,
trains them teacher-forced on your clips (captions from the Library tab are used as
text-conditioning), and saves a portable adapter folder (`lora.pt` + `metadata.json`).
The same flow is available in the web app's **Train** tab, with live loss logs; trained
adapters can then be selected on the Generate tab or via the CLI.

### Guides

- **[Your Influence](docs/your-influence.md)** — how much of a generation is your music vs
  the base model, and which levers (rank, steps, captions) change that balance.
- **[Retraining Guide](docs/retraining-guide.md)** — caption workflow (and why caption edits
  need a re-prepare), recommended settings for a serious run, loss monitoring, and
  troubleshooting.
- **[Stems & Combine](docs/stems.md)** — stem splitting, the waveform stems player,
  separation settings, and the combine tray.
- **[Installation & Setup](docs/installation.md)** — desktop app first-run behaviour,
  environment variables, web-server mode, and the contributor development flow.
- **[Docker](docs/docker.md)** — run mscbox as a containerised server, with GPU
  passthrough for training and generation.

## Roadmap

1. ~~Dataset scan / probe / manifest pipeline~~ ✅
2. ~~Prepare stage~~ — normalize/slice into training segments ✅
3. ~~Local web UI alpha~~ — library/captioning/generation in browser ✅
4. ~~Training jobs~~ — MusicGen LoRA fine-tuning with streamed progress logs ✅
5. ~~Adapter library~~ — save/list/delete + selection at generation time ✅
6. ~~Auto-caption suggestions~~ — CLAP zero-shot tagging per track + bulk ✅
7. ~~Desktop shell~~ — Tauri shell with managed-environment bootstrap (uv) ✅
8. ~~Installers & distribution~~ — NSIS/deb installers, bundled `uv`, CI build matrix,
   web-server + Docker images ✅
9. ~~Stem splitting & combine tray~~ — demucs stems on generations + library tracks,
   waveform stems player, crossfade stitching ✅
10. **Stem Fission separation** — Meta's SOTA separation model as an alternative to demucs
11. **Timeline / DAW editor** — multi-track stem layering, A/B markers, export
12. **Train on stems** — adapters trained on isolated elements (drums, vocals, …)

## Project layout

```
mscbox/       Python package (dataset pipeline; stdlib + ffmpeg only)
scripts/               one-command setup scripts per platform
data/                  manifests and caches (gitignored except the example)
adapters/              saved LoRA fine-tunes with metadata (future stage)
requirements.txt       pinned, verified ML stack
```

## License & Terms

Code: [MIT](LICENSE). Full terms — including the as-is disclaimer and the copyright/responsibility
clauses around your training material and generated audio — in [docs/TERMS.md](docs/TERMS.md)
(also at [mscbox.com/terms.html](https://mscbox.com/terms.html)). Third-party licences in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Important:** mscbox's code is MIT, but the default base-model weights it downloads
(`facebook/musicgen-small` / `facebook/musicgen-medium`) are licensed **CC-BY-NC 4.0 —
non-commercial**. Adapters you train and audio you generate are not automatically cleared for
commercial use either; see section 6 of the terms before selling anything you make.