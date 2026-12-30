"""Filesystem layout for mscbox — one place that decides where everything lives.

Resolution order (first match wins):

1. ``$MSCBOX_HOME``          explicit override; use this to point the app at a
                             custom data folder (portable installs, shared drives)
2. source checkout           when running from a git/pip-source clone, all data
                             stays repo-local in ``data/`` and ``adapters/`` —
                             keeps contributor workflows unchanged
3. platform data directory   packaged/desktop installs:
                               Windows  %APPDATA%\\mscbox
                               macOS    ~/Library/Application Support/mscbox
                               Linux    $XDG_DATA_HOME/mscbox or ~/.local/share/mscbox

Everything else derives from the resolved home, so swapping one of the three
above relocates manifests, clips, token caches, adapters and generations.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENV_VAR = "MSCBOX_HOME"


def platform_home() -> Path:
    """Per-user data directory for packaged installs."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "mscbox"


def _source_checkout_root() -> Path | None:
    """Repo root when this package is imported from a source checkout.

    A PyInstaller-frozen sidecar sets ``sys.frozen``; a pip-installed wheel sits
    in site-packages next to neither .git nor pyproject.toml — both fall through
    to the platform directory.
    """
    if getattr(sys, "frozen", False):
        return None
    root = Path(__file__).resolve().parent.parent
    if (root / ".git").is_dir() or (root / "pyproject.toml").is_file():
        return root
    return None


def home(create: bool = True) -> Path:
    """Resolved mscbox data home. Set ``create=False`` for read-only probes."""
    env = os.environ.get(ENV_VAR)
    if env:
        path = Path(env).expanduser()
    else:
        dev = _source_checkout_root()
        path = dev if dev is not None else platform_home()
    path = path.resolve()
    if create:
        (path / "data").mkdir(parents=True, exist_ok=True)
        (path / "adapters").mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    return home(create=False) / "data"


def manifest_path() -> Path:
    """Library manifest (track list + captions)."""
    return data_dir() / "manifest.json"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def clips_dir() -> Path:
    """Prepared training clips (sliced/normalised wavs + clips.json index)."""
    return data_dir() / "clips"


def clips_index() -> Path:
    return clips_dir() / "clips.json"


def stem_clips_dir() -> Path:
    """Prepared training clips derived from stems marked for training
    (kept separate from the library dataset so stem adapters are their own
    training line, not mixed into mainline runs)."""
    return data_dir() / "stem_clips"


def stem_clips_index() -> Path:
    return stem_clips_dir() / "clips.json"


def tokens_dir() -> Path:
    """Cached EnCodec token arrays (.npy), shared across base models."""
    return data_dir() / "tokens"


def adapters_dir() -> Path:
    """Saved LoRA adapters — each is a portable folder (lora.pt + metadata)."""
    return home(create=False) / "adapters"


def acestep_adapters_dir() -> Path:
    """ACE-Step LoRA/LoKr adapters — portable folders with a metadata.json,
    same convention as the MusicGen adapter library above."""
    return home(create=False) / "acestep_adapters"


def generated_dir() -> Path:
    """Finished generations (.wav + sidecar .json metadata)."""
    return data_dir() / "generated"


def stems_dir() -> Path:
    """Stem splits (data/stems/<source-name>/{vocals,drums,bass,other}.wav)."""
    d = data_dir() / "stems"
    d.mkdir(parents=True, exist_ok=True)
    return d


def projects_dir() -> Path:
    """Arrange projects — human-editable ``.boxp`` JSON documents."""
    d = data_dir() / "projects"
    d.mkdir(parents=True, exist_ok=True)
    return d


def peaks_dir() -> Path:
    """Cached waveform peak files (min/max buckets) for the Arrange timeline."""
    d = data_dir() / "peaks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def model_dir_override() -> Path | None:
    """User-configured models folder (settings.json ``model_dir``), if set.

    Lets people point mscbox at a folder that already contains models — e.g.
    another app's Hugging Face cache — instead of downloading again.
    """
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    d = data.get("model_dir")
    if not d:
        return None
    return Path(str(d)).expanduser()


def hub_cache_dir() -> Path:
    """Directory mscbox reads and downloads Hugging Face model caches in.

    Resolution order:

    1. the user-configured models folder (settings ``model_dir``)
    2. ``HF_HOME/hub`` when the environment explicitly sets one
    3. mscbox's own dedicated folder: ``<mscbox home>/models/hub``

    The default is dedicated on purpose — a shared ``~/.cache/huggingface/hub``
    also holds models downloaded by other tools, and listing those as mscbox
    models confused everyone. The layout inside matches the HF hub cache:
    ``models--org--name/`` subfolders.
    """
    override = model_dir_override()
    if override is not None:
        return override
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home) / "hub"
    return home(create=False) / "models" / "hub"