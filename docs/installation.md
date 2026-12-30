# Installing & Setting Up mscbox

This guide covers every way to get mscbox running, from "double-click an installer"
to hacking on the source. Pick the path that matches you:

| I am… | Go to |
|---|---|
| a **user** who wants the desktop app | [Desktop app (recommended)](#desktop-app-recommended) |
| a **user/server person** who wants the web UI only | [Web server mode](#web-server-mode) |
| a **contributor** working from a git checkout | [Contributing / development setup](#contributing--development-setup) |

---

## Desktop app (recommended)

The desktop app is a small native shell (~5 MB) with your taskbar icon and window.
It does **not** bundle Python, PyTorch or the model weights — the installer ships only a
tiny helper, [uv](https://docs.astral.sh/uv/) (a fast Python package manager), which on
first run downloads Python and sets up a private environment for you. You need **no other
prerequisites**; afterwards everything runs fully offline.

### First run

1. Run the installer / executable for your platform (Windows `.exe`, Linux `.deb`).
2. You'll see a branded splash page with live progress:

   ```
   first run — setting up your mscbox environment…
   installing mscbox[app,ml] (one-time download, then offline)…
   spawning <home>\env\Scripts\python.exe -m mscbox serve
   environment ready — starting mscbox…
   ```

3. The first run downloads several GB (PyTorch with CUDA on NVIDIA machines, plus the
   MusicGen weights on first generation). Expect 10–30 minutes depending on your
   connection; **subsequent launches take seconds** (a marker file skips setup).

4. Everything lives under one folder — your data home:

   | Platform | Data home |
   |---|---|
   | Windows | `%APPDATA%\mscbox` |
   | Linux / macOS | `~/.local/share/mscbox` (Linux) / `~/Library/Application Support/mscbox` (macOS) |

   Inside it: `env\` (the managed Python environment), `data\` (manifest, clips,
   generations), `adapters\`, and `logs\server.log` (backend output — check this
   first when something goes wrong).

### GPU handling (automatic)

PyPI only serves *CPU-only* torch wheels on Windows. The desktop shell detects an
NVIDIA GPU (`nvidia-smi`) at install time and adds PyTorch's CUDA wheel index, so GPU
machines get `torch +cu128` automatically — no configuration needed. CPU-only machines
simply take the smaller download.

### CPU-only or custom installs

If you want a slimmer install without CUDA torch (or a specific pip spec), set the
`MSCBOX_PIP` environment variable **before** first run, e.g.:

```
set MSCBOX_PIP=mscbox[app]                          rem slim install (CPU torch)
set MSCBOX_PIP=mscbox[app,ml] --index-url ...      rem any extra uv flags are passed through
```

The value is split on whitespace and handed to `uv pip install`, so you can pin torch
builds or choose your own index (an `--index-url`/`--extra-index-url` in the spec
disables the automatic CUDA index). The managed environment re-resolves
idempotently, so you can also change the spec later and just relaunch — but do it
while no other mscbox instance is running.

### Environment variables (all optional)

| Variable | Purpose | Default |
|---|---|---|
| `MSCBOX_HOME` | Data home: managed env, data, adapters, logs. Overrides the platform dir. Same variable is honoured by the Python service and CLI. | platform dir (see above) |
| `MSCBOX_PIP` | pip spec (plus any extra uv flags, whitespace-split) installed into the managed environment. Setting your own index disables auto CUDA-index detection. | `mscbox[app,ml]` |
| `MSCBOX_UV` | Path to a `uv` binary if it isn't bundled/found next to the app or on PATH | auto-detected |
| `MSCBOX_PYTHON` | Python version requested for the managed venv | `3.11` |
| `MSCBOX_BACKEND` | Full command to launch the backend instead of everything above (contributors!) — e.g. `"D:\dev\mscbox\.venv\Scripts\python.exe -m mscbox"`. The shell appends `serve --port 8765 --no-browser` if no subcommand is present. | unset |

### Troubleshooting

- **Splash page never advances** — open `<MSCBOX_HOME>\logs\server.log`; it contains
  everything the backend printed, including install errors.
- **"the `uv` helper is missing"** — set `MSCBOX_UV` to any uv executable, or install
  from `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows) /
  `curl -LsSf https://astral.sh/uv/install.sh | sh` (Linux/macOS).
- **Port already in use** — mscbox uses a single fixed port (`8765`). If another
  mscbox instance (or your dev server) holds it, the new one waits/falls through.
  Find and close strays: `netstat -ano | findstr :8765` then `taskkill /F /PID <pid>`.
- **No ffmpeg?** — not required to install anything: mscbox uses your system ffmpeg
  when present, otherwise falls back to the binary bundled in the `imageio-ffmpeg`
  package (pulled in by `mscbox[ml]`).
- **First Stem Fission split is slow to start** — the `stem-fission` package (not
  on PyPI) is installed automatically the first time you use a Stem Fission model:
  a one-time ~1 min download (GitHub tarball, via uv or a bootstrapped pip; no git
  needed). Progress appears in the split's job feed. Contributors can pre-install it
  with `uv pip install "stem-fission @ git+https://github.com/facebookresearch/stem-fission@68b464ecb92f6d6b60747e52a46279b77e401db5"`.

---

## Web server mode

The desktop shell is just a wrapper — the whole app is also a local web service:

```bash
pip install "mscbox[app,ml]"        # or your venv of choice
mscbox serve                       # opens http://127.0.0.1:8765
```

Use this on a home server, in a container, or over SSH with port forwarding. The
same `MSCBOX_HOME` variable relocates data there too.

---

## Contributing / development setup

Contributors work from the git checkout; nothing is installed system-wide and the
checkout doubles as the data home (no `%APPDATA%` copy — your repo *is* the app).

### 1. Python environment

```bash
git clone https://github.com/msc-network/mscbox && cd mscbox

# Windows (PowerShell):
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
.venv\Scripts\Activate.ps1

# Linux / macOS:
bash scripts/setup_unix.sh
source .venv/bin/activate
```

The scripts create `.venv`, install the right CUDA build of torch, and pin a known-good
dependency set (`requirements.txt`). Manual steps and known traps (PyPI CPU-only torch
on Windows, xformers pinning, torchaudio backend) are documented in the
[README](../README.md#installation).

Verify:

```bash
python -c "import torch; print(torch.cuda.is_available())"   # GPU check (optional)
mscbox stats                                                  # package works
```

### 2. Run the app

**Fastest:** just serve and use the browser —

```bash
mscbox serve          # http://127.0.0.1:8765
```

**With the desktop shell** (Windows, one command):

```bat
run-mscbox.cmd
```

This builds `desktop\src-tauri\target\debug\mscbox-desktop.exe` if needed and launches
it with `MSCBOX_BACKEND` pointed at the repo's `.venv`, so UI changes in
`desktop/web/` are picked up on rebuild. On Linux/macOS set the equivalent yourself:

```bash
MSCBOX_BACKEND="$PWD/.venv/bin/python -m mscbox" \
  ./desktop/src-tauri/target/debug/mscbox-desktop
```

### 3. Frontend development

The web UI is plain static files in `desktop/web/` (no bundler). The Tauri window
loads them from disk; rebuild the shell (`cargo build`) after changing
`src-tauri/`, but pure HTML/CSS/JS edits appear on reload. The splash/status page is
`desktop/web/index.html`; it also works standalone in a plain browser (it polls the
same `/api/status`).

### 4. Packaging installers

```bash
cd desktop
npm install                       # once — pulls @tauri-apps/cli
npx tauri build                   # NSIS .exe / .deb per platform
```

Artifacts land in `desktop/src-tauri/target/release/bundle/`. The vendored
`src-tauri/uv.exe` is declared under `bundle.resources` in `tauri.conf.json`, so NSIS / `.deb`
packages place it next to the app binary (the shell looks for it there, beside it in a
`resources/` folder, or on PATH). Code signing remains a release-stage concern.

### Project conventions

- Python package: `mscbox/` — dataset pipeline is stdlib-only; ML extras live behind
  `[app]` / `[ml]` extras in `pyproject.toml`.
- Data-dir resolution order (`mscbox/paths.py`, mirrored by the Rust shell):
  `$MSCBOX_HOME` → source checkout (when running from a git tree) → platform dir.
- Commit style: small focused commits; release docs live under `docs/`.

---

## Related guides

- [Your Influence](your-influence.md) — how much of a generation is your music vs the base model
- [Retraining Guide](retraining-guide.md) — caption workflow, recommended training settings