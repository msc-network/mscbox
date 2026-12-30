"""ACE-Step training pipeline — dataset staging + LoRA/LoKr training runs.

ACE-Step ships a complete training API inside its own server (dataset scan,
tensor preprocessing, LoRA/LoKr training with status + stop, and adapter
load/unload for generation). This module drives that API on the user's behalf:

1. **stage** — build a dataset folder from the mscbox library manifest:
   hard-linked audio (copy fallback), ``<stem>.caption.txt`` and
   ``<stem>.json`` annotations (caption + mined BPM/key), which is exactly
   the layout ACE-Step's scanner expects
2. **train** — scan → async tensor preprocess → LoRA/LoKr training, polling
   the server for progress and honouring a stop request
3. **collect** — copy the final checkpoint into the shared adapter library
   (``acestep_adapters/<name>/`` + ``metadata.json``) so it lists, deletes
   and generates like any other mscbox adapter

No MusicGen clip tokenisation is involved — ACE-Step trains on the full
tracks, straight from your library.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Callable

from . import acestep, paths
from .acestep import AceStepError

ProgressFn = Callable[[str], None]

_BPM_RE = re.compile(r"\b(\d{2,3})\s*bpm\b", re.IGNORECASE)
_KEY_RE = re.compile(r"\b([A-G][#b]?(?:m)?(?:aj(?:or)?|in(?:or)?)?)\b")
_KEY_WORDS = re.compile(
    r"\b(?:key(?:ed)?\s+in\s+the\s+key\s+of\s+)?([A-G][#b]?\s*(?:major|minor))\b",
    re.IGNORECASE)


def mine_bpm_key(texts: list[str]) -> tuple[int | None, str | None]:
    """Best-effort BPM/key extraction from caption/tag free text.

    MOSS-style captions often state tempo and key explicitly ("60 BPM",
    "C major"); CLAP-style phrase tags rarely do. We only take values that
    look unambiguous so we never poison the annotation with guesses.
    """
    bpm = keyscale = None
    joined = " . ".join(t for t in texts if t)
    for m in _BPM_RE.finditer(joined):
        v = int(m.group(1))
        if 20 <= v <= 300:
            bpm = v
            break
    m = _KEY_WORDS.search(joined)
    if m:
        keyscale = re.sub(r"\s+", " ", m.group(1)).title()
    return bpm, keyscale


# --------------------------------------------------------------------------
# dataset staging
# --------------------------------------------------------------------------

def stage_dataset(tracks: list[dict], dest_root: Path, log: ProgressFn) -> dict:
    """Materialise an ACE-Step dataset directory for the given manifest tracks.

    ``dest_root`` must live inside the ACE-Step engine folder: the engine
    server validates all training paths against its own working directory
    (its "safe root") and rejects anything outside it.

    Returns ``{"audio_dir": str, "n_tracks": int}``. Audio files are
    hard-linked when possible (same volume — free and instant) and copied
    otherwise. Existing staging at ``dest_root`` is replaced.
    """
    included = [t for t in tracks if t.get("included", True) and t.get("path")]
    if not included:
        raise AceStepError("No included tracks in the library — add some first")
    root = Path(dest_root)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    n = 0
    for i, t in enumerate(included, 1):
        src = Path(str(t["path"]))
        if not src.is_file():
            log(f"skip (missing on disk): {src.name}")
            continue
        # stage_name lets callers (stem training) give unique filenames when
        # source names would collide (e.g. two splits both having vocals.wav)
        name = str(t.get("stage_name") or src.name)
        dest = root / name
        stem = Path(name).stem
        try:
            os.link(src, dest)
            # hard links share the source's attributes — a read-only original
            # would otherwise make the staged file (and later cleanup) fail
            import stat as _stat
            os.chmod(dest, _stat.S_IWRITE)
        except OSError:
            shutil.copy2(src, dest)
            os.chmod(dest, 0o666)
        caption = (t.get("caption") or "").strip()
        tags = [str(x) for x in (t.get("tags") or [])]
        bpm, keyscale = mine_bpm_key([caption] + tags)
        if caption:
            (root / f"{stem}.caption.txt").write_text(caption, encoding="utf-8")
        ann: dict = {}
        if bpm:
            ann["bpm"] = bpm
        if keyscale:
            ann["keyscale"] = keyscale
        if ann:
            (root / f"{stem}.json").write_text(json.dumps(ann), encoding="utf-8")
        n += 1
        if i % 10 == 0 or i == len(included):
            log(f"staged {i}/{len(included)} tracks…")
    if n == 0:
        raise AceStepError("No readable audio files could be staged")
    return {"audio_dir": str(root), "n_tracks": n}


# --------------------------------------------------------------------------
# training run
# --------------------------------------------------------------------------

def run_acestep_training(
    *,
    name: str,
    method: str,                       # "lora" | "lokr"
    port: int,
    tracks: list[dict],
    epochs: int = 500,
    lr: float | None = None,
    batch_size: int = 1,
    rank: int | None = None,          # adapter dim (None = engine default)
    alpha: int | None = None,
    dropout: float | None = None,     # LoRA only
    use_fp8: bool | None = None,      # LoRA only
    lokr_factor: int | None = None,   # LoKr only (-1 = auto)
    lokr_decompose_both: bool | None = None,
    lokr_use_tucker: bool | None = None,
    lokr_use_scalar: bool | None = None,
    lokr_weight_decompose: bool | None = None,   # LoKr only (DoRA)
    gradient_accumulation: int | None = None,
    seed: int | None = None,
    gradient_checkpointing: bool | None = None,
    save_every: int | None = None,    # None = auto (5, or 10 for long runs)
    engine_root: str | Path = "",
    progress: ProgressFn = lambda _: None,
    should_stop: Callable[[], bool] = lambda: False,
) -> dict:
    """Full ACE-Step training run against a live API server. Returns metadata."""
    method = "lokr" if method == "lokr" else "lora"
    # The engine server only accepts paths under its own folder (its cwd),
    # so all training work happens there; only the finished adapter is copied
    # back into the mscbox adapter library.
    work = Path(engine_root) / "mscbox" / name
    audio_dir = work / "audio"
    tensor_dir = work / "tensors"
    train_out = work / "train_out"

    # 1. stage the dataset from the library manifest
    progress(f"staging dataset from {len(tracks)} library tracks…")
    staged = stage_dataset(tracks, audio_dir, progress)
    n_tracks = staged["n_tracks"]

    # 2. scan it into the server's dataset builder
    progress("scanning dataset…")
    scan = acestep.dataset_scan(port, staged["audio_dir"], name)
    scanned = int(scan.get("num_samples") or 0)
    if scanned < 1:
        raise AceStepError("ACE-Step found no usable audio in the staged dataset")
    progress(f"dataset ready — {scanned} tracks")

    # 2b. the training routes need the model loaded up front — the server
    # only lazy-initialises for generation jobs
    acestep.ensure_model_ready(port, progress)

    # 3. preprocess to tensors (async, poll for progress)
    progress("preprocessing audio to tensors (this can take a while)…")
    tensor_dir.mkdir(parents=True, exist_ok=True)
    task_id = acestep.preprocess_start(port, str(tensor_dir))
    last = ""
    while True:
        if should_stop():
            raise Stopped("stopped before preprocessing finished — nothing was saved")
        st = acestep.preprocess_status(port, task_id)
        state = str(st.get("status") or "")
        cur, total = st.get("current"), st.get("total")
        msg = f"preprocessing tensors… {cur}/{total}" if total else f"preprocessing tensors… {state}"
        if msg != last:
            progress(msg)
            last = msg
        if state in ("completed", "done", "finished", "success"):
            break
        if state in ("failed", "error"):
            raise AceStepError(f"tensor preprocessing failed: {st.get('error') or state}")
        time.sleep(3.0)
    progress("tensors ready ✓")

    # 4. start training
    lr = lr if lr else (0.03 if method == "lokr" else 1e-4)
    # checkpoint often enough that stopping at any point keeps progress —
    # the ACE-Step docs' own default is every 5 epochs
    save_every = save_every if save_every else (5 if epochs <= 100 else 10)
    # shared extras — only sent when set, so unset options keep the
    # ACE-Step engine's own defaults (no hidden gatekeeping)
    extras: dict = {"save_every_n_epochs": save_every}
    if gradient_accumulation is not None:
        extras["gradient_accumulation"] = gradient_accumulation
    if seed is not None:
        extras["training_seed"] = seed
    if gradient_checkpointing is not None:
        extras["gradient_checkpointing"] = gradient_checkpointing
    if method == "lokr":
        payload = {
            "tensor_dir": str(tensor_dir), "output_dir": str(train_out),
            "learning_rate": lr, "train_epochs": epochs,
            "train_batch_size": batch_size, **extras,
        }
        if rank is not None:
            payload["lokr_linear_dim"] = rank
        if alpha is not None:
            payload["lokr_linear_alpha"] = alpha
        for key, val in (("lokr_factor", lokr_factor),
                     ("lokr_decompose_both", lokr_decompose_both),
                     ("lokr_use_tucker", lokr_use_tucker),
                     ("lokr_use_scalar", lokr_use_scalar),
                     ("lokr_weight_decompose", lokr_weight_decompose)):
            if val is not None:
                payload[key] = val
        acestep.training_start_lokr(port, payload)
    else:
        payload = {
            "tensor_dir": str(tensor_dir), "lora_output_dir": str(train_out),
            "learning_rate": lr, "train_epochs": epochs,
            "train_batch_size": batch_size, **extras,
        }
        if rank is not None:
            payload["lora_rank"] = rank
        if alpha is not None:
            payload["lora_alpha"] = alpha
        if dropout is not None:
            payload["lora_dropout"] = dropout
        if use_fp8 is not None:
            payload["use_fp8"] = use_fp8
        acestep.training_start_lora(port, payload)
    progress(f"training started ({method.upper()}, {epochs} epochs)…")

    # 5. poll training status
    stopped_early = False
    last_epoch = None
    start_ts = time.time()
    while True:
        if should_stop():
            progress("stopping after the current step…")
            try:
                acestep.training_stop(port)
            except AceStepError:
                pass
            stopped_early = True
        st = acestep.training_status(port)
        if st.get("error"):
            raise AceStepError(f"training error: {st['error']}")
        epoch, loss = st.get("current_epoch"), st.get("current_loss")
        training = bool(st.get("is_training"))
        if training:
            if epoch is not None and epoch != last_epoch:
                last_epoch = epoch
                loss_txt = f" · loss {float(loss):.4f}" if loss is not None else ""
                progress(f"epoch {epoch}/{epochs}{loss_txt}")
        if not training:
            if stopped_early or last_epoch is not None:
                break  # finished (or stopped after checkpoints exist)
            if time.time() - start_ts > 60:
                raise AceStepError(
                    "training did not start — check the ACE-Step server log")
        time.sleep(3.0)

    # 6. collect the finished adapter into the shared adapter library
    progress("saving adapter…")
    meta = _collect_adapter(name, train_out, method=method, epochs=epochs,
                            lr=lr, batch_size=batch_size, rank=rank, alpha=alpha,
                            n_tracks=n_tracks, stopped_early=stopped_early,
                            epochs_completed=last_epoch)
    progress(f"adapter “{name}” saved ✓")
    return meta


class Stopped(AceStepError):
    """Raised when the user stops a training run before anything was saved."""


def _latest_checkpoint(train_out: Path) -> Path | None:
    final = train_out / "final"
    if final.is_dir():
        return final
    ck = train_out / "checkpoints"
    if not ck.is_dir():
        return None
    best = None
    for d in ck.iterdir():
        m = re.match(r"epoch_(\d+)", d.name)
        if d.is_dir() and m and (best is None or int(m.group(1)) > int(best[0])):
            best = (int(m.group(1)), d)
    return best[1] if best else None


def _adapter_weights(dir: Path) -> bool:
    """ACE-Step adapters load from a folder containing safetensors/bin weights."""
    return any(dir.rglob("*.safetensors")) or any(dir.rglob("*.pt")) \
        or (dir / "lora_weights.pt").exists()


_ADAPTER_MARKERS = ("adapter_config.json", "lokr_weights.safetensors")


def _flatten_adapter_dir(d: Path) -> None:
    """ACE-Step saves PEFT weights inside an ``adapter/`` subfolder of the
    checkpoint, but the server's loader expects ``adapter_config.json`` /
    ``lokr_weights.safetensors`` at the top level of the adapter directory.
    Move the marker files (and their siblings) up one level when nested."""
    if any((d / m).exists() for m in _ADAPTER_MARKERS):
        return
    for sub in d.iterdir():
        if sub.is_dir() and any((sub / m).exists() for m in _ADAPTER_MARKERS):
            for f in sub.iterdir():
                shutil.move(str(f), str(d / f.name))
            try:
                sub.rmdir()
            except OSError:
                pass
            break


def _collect_adapter(name: str, train_out: Path, **kw) -> dict:
    src = _latest_checkpoint(train_out)
    if src is None or not _adapter_weights(src):
        raise AceStepError(
            "training finished but no checkpoint was found — if you stopped "
            "before the first checkpoint interval, nothing could be saved")
    dest = paths.acestep_adapters_dir() / name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    _flatten_adapter_dir(dest)
    meta = {
        "engine": "acestep",
        "method": kw["method"],
        "epochs": kw["epochs"],
        "epochs_completed": kw.get("epochs_completed"),
        "learning_rate": kw["lr"],
        "batch_size": kw["batch_size"],
        "rank": kw["rank"] if kw["method"] == "lora" else None,
        "alpha": kw["alpha"] if kw["method"] == "lora" else None,
        "n_tracks": kw["n_tracks"],
        "stopped_early": kw.get("stopped_early", False),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (dest / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


# --------------------------------------------------------------------------
# adapter library
# --------------------------------------------------------------------------

def adapter_path(name: str) -> Path | None:
    """Resolve an ACE-Step adapter name to its folder, or None.
    Self-heals adapters collected before the nesting fix."""
    d = paths.acestep_adapters_dir() / name
    if not (d.is_dir() and _adapter_weights(d)):
        return None
    _flatten_adapter_dir(d)
    return d


def list_acestep_adapters() -> list[dict]:
    out = []
    root = paths.acestep_adapters_dir()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        meta = None
        try:
            meta = json.loads((d / "metadata.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        out.append({"name": d.name, "has_weights": _adapter_weights(d),
                    "engine": "acestep", "metadata": meta})
    return out