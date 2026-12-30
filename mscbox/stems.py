"""Stem separation — demucs (Meta) or Stem Fission (Meta), both MIT.

Splits a finished WAV into stems (vocals / drums / bass / other, or the 6-stem
htdemucs_6s variant, or Stem Fission's SOTA models) so they can be layered in
the timeline editor, combined, or used as training material. Weights download
on first use into mscbox's models folder.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

# demucs pretrained model names we expose. "htdemucs" = 4 stems (default);
# "htdemucs_6s" adds guitar + piano; "htdemucs_ft" is the fine-tuned variant;
# "mdx_extra_q" is the best demucs-shipped 2-stem vocal model (vocals/none).
SPLIT_MODELS = ("htdemucs", "htdemucs_6s", "htdemucs_ft", "mdx_extra_q")

# Stem Fission (facebook/stem-fission, MIT) — SOTA separation, human-rated on
# par with ground-truth stems. "fission-large" is the quality model (~7 GB
# VRAM at bf16); "fission-small" runs ~40x faster (~4 GB VRAM); "dereverb"
# splits an isolated vocal into dry vocal + reverb.
FISSION_MODELS = {
    "fission-large": "v1-Large",
    "fission-small": "v1-Small",
    "fission-dereverb": "dereverb-v1-Large",
}
FISSION_STEMS = {
    "fission-large": ["vocals", "drums", "bass", "other"],
    "fission-small": ["vocals", "drums", "bass", "other"],
    "fission-dereverb": ["vocals", "reverb"],
}
FISSION_QUALITIES = ("medium", "high", "highest")

# human-readable info for the UI (stem counts etc.)
MODEL_INFO = {
    "htdemucs": "4 stems — drums, bass, other, vocals (default)",
    "htdemucs_6s": "6 stems — adds guitar and piano",
    "htdemucs_ft": "4 stems, fine-tuned variant of htdemucs",
    "mdx_extra_q": "2 stems — vocals / no vocals (best demucs vocal model)",
    "fission-large": "4 stems — Stem Fission Large, SOTA quality (~7 GB VRAM; weights download on first use)",
    "fission-small": "4 stems — Stem Fission Small, ~40x faster (~4 GB VRAM)",
    "fission-dereverb": "2 stems — dry vocal + reverb (run it on an isolated vocal stem)",
}


def demucs_available() -> bool:
    try:
        import demucs  # noqa: F401
        return True
    except ImportError:
        return False


def fission_available() -> bool:
    try:
        import stem_fission  # noqa: F401
        return True
    except ImportError:
        return False


# Stem Fission is installed on first use, not shipped as a wheel dependency:
# PyPI rejects direct-URL dependencies (git+https) in package metadata, so the
# pin cannot live in the [ml] extra. The tarball form needs no git.
STEM_FISSION_PIN = "68b464ecb92f6d6b60747e52a46279b77e401db5"
STEM_FISSION_URL = (
    "https://github.com/facebookresearch/stem-fission/archive/"
    f"{STEM_FISSION_PIN}.tar.gz"
)


def _find_uv() -> str | None:
    """Locate a uv executable (MSCBOX_UV → PATH → common user locations)."""
    import os
    import shutil
    env = os.environ.get("MSCBOX_UV")
    if env and Path(env).is_file():
        return env
    uv = shutil.which("uv")
    if uv:
        return uv
    win = os.name == "nt"
    for cand in (Path.home() / ".local" / "bin" / ("uv.exe" if win else "uv"),
                 Path.home() / ".cargo" / "bin" / ("uv.exe" if win else "uv")):
        if cand.is_file():
            return str(cand)
    return None


def ensure_stem_fission(progress: Callable[[str], None] = lambda _: None) -> None:
    """Make ``stem_fission`` importable, installing it on first use.

    Uses uv when one can be found, otherwise bootstraps pip into the managed
    environment via ensurepip (uv venvs ship without pip). Installation goes
    through the GitHub release tarball, so git is not required.
    """
    import importlib
    import subprocess
    import sys

    if fission_available():
        return

    uv = _find_uv()
    if uv:
        cmd = [uv, "pip", "install", "--python", sys.executable, STEM_FISSION_URL]
        how = "uv"
    else:
        progress("bootstrapping pip into the mscbox environment (one-time)…")
        try:
            subprocess.run(
                [sys.executable, "-m", "ensurepip", "--default-pip", "--upgrade"],
                capture_output=True, timeout=300)
        except Exception:
            pass  # pip may already exist; the install below will report back
        cmd = [sys.executable, "-m", "pip", "install", STEM_FISSION_URL]
        how = "pip"

    progress(f"installing stem-fission package via {how} (one-time, first use)…")
    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace")
    except OSError as exc:
        raise RuntimeError(
            f"could not start the stem-fission installer ({exc}) — install uv "
            "(https://docs.astral.sh/uv/) and retry") from exc
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            tail.append(line[-200:])
            del tail[:-6]
            progress(line[-200:])
    try:
        proc.wait(timeout=1800)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError("stem-fission install timed out after 30 minutes")
    if proc.returncode != 0:
        raise RuntimeError(
            "stem-fission install failed (exit "
            f"{proc.returncode}): " + " | ".join(tail[-3:]))
    importlib.invalidate_caches()
    if not fission_available():
        raise RuntimeError(
            "stem-fission installed but is still not importable — last output: "
            + " | ".join(tail[-3:]))
    progress("stem-fission package ready ✓")


def split_stems(
    src: Path,
    out_dir: Path,
    model: str = "htdemucs",
    overlap: float = 0.5,
    quality: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Separate ``src`` into stems written to ``out_dir/<stem>.wav``.

    ``overlap`` is the fraction of crossfaded overlap between segments
    (0–0.9; higher = smoother seams, slower) — demucs models only; Stem
    Fission derives its overlap from ``quality`` instead. ``quality``
    ("medium"/"high"/"highest") applies to Stem Fission models. Returns
    {"stems": [...], "out_dir": str, "model": str, "sample_rate": int}.
    """
    if not src.exists():
        raise FileNotFoundError(f"source audio not found: {src}")
    if model in FISSION_MODELS:
        return _split_fission(src, out_dir, model, quality, progress)
    if model not in SPLIT_MODELS:
        model = "htdemucs"
    overlap = max(0.0, min(0.9, float(overlap)))
    return _split_demucs(src, out_dir, model, overlap, progress)


def _split_demucs(
    src: Path,
    out_dir: Path,
    model: str,
    overlap: float,
    progress: Callable[[str], None] | None,
) -> dict:
    def log(msg: str):
        if progress:
            progress(msg)

    import torch
    import soundfile as sf
    from demucs.pretrained import get_model
    from demucs.apply import apply_model
    from demucs.audio import AudioFile

    device = "cuda" if torch.cuda.is_available() else "cpu"
    log(f"loading separation model '{model}' ({device})…")
    net = get_model(model).to(device)
    net.eval()

    log("reading audio…")
    wav = AudioFile(str(src)).read(
        streams=0, samplerate=net.samplerate, channels=net.audio_channels
    ).to(device)

    # demucs inference convention: normalise, separate, denormalise
    ref = wav.mean(0)
    wav_n = (wav - ref.mean()) / ref.std()

    # demucs calls back with {"state": "start"|"end", ...} per chunk — count
    # the finished chunks for a coarse progress signal in the job log
    done = {"n": 0}

    def cb(info: dict):
        if isinstance(info, dict) and info.get("state") == "end":
            done["n"] += 1
            log(f"separating… {done['n']} chunks done")

    log("separating stems…")
    with torch.no_grad():
        sources = apply_model(
            net, wav_n[None], device=device, split=True, overlap=overlap,
            callback=cb,
        )[0]
    sources = sources * ref.std() + ref.mean()

    out_dir.mkdir(parents=True, exist_ok=True)
    stems: list[str] = []
    for name, sig in zip(net.sources, sources.cpu().numpy()):
        out = out_dir / f"{name}.wav"
        sf.write(str(out), sig.T, net.samplerate)
        stems.append(name)
        log(f"saved {out.name}")

    return {
        "stems": stems,
        "out_dir": str(out_dir),
        "model": model,
        "sample_rate": net.samplerate,
    }


def _split_fission(
    src: Path,
    out_dir: Path,
    model: str,
    quality: str | None,
    progress: Callable[[str], None] | None,
) -> dict:
    """Separate with Meta's Stem Fission (SOTA source separation, MIT)."""

    def log(msg: str):
        if progress:
            progress(msg)

    import torch
    import soundfile as sf
    from stem_fission import StemSeparator

    if quality is not None and quality not in FISSION_QUALITIES:
        quality = None
    spec_name = FISSION_MODELS[model]
    stems_wanted = FISSION_STEMS[model]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "cuda" else torch.float32

    # weights land in mscbox's models folder (settings override honoured),
    # never in the shared torch-hub cache
    try:
        from .paths import hub_cache_dir
        weights_dir = hub_cache_dir() / "stem-fission"
    except Exception:
        weights_dir = None
    if weights_dir is not None:
        weights_dir.mkdir(parents=True, exist_ok=True)

    log(
        f"loading Stem Fission '{spec_name}' ({device}"
        + (f", {dtype}" if device == "cuda" else "")
        + ")… first run downloads the weights"
    )
    sep = StemSeparator.from_pretrained(
        spec_name,
        stems=stems_wanted,
        quality=quality,
        device=torch.device(device),
        dtype=dtype,
        weights_dir=str(weights_dir) if weights_dir else None,
    )

    # coarse progress: the pipeline processes overlapping 8 s chunks with no
    # callback of its own, so count completed chunks on the internal hook
    done = {"n": 0}
    _orig_chunk = sep._separate_chunk

    def _counted_chunk(chunk):
        out = _orig_chunk(chunk)
        done["n"] += 1
        if done["n"] % 4 == 0:
            log(f"separating… {done['n']} chunks done")
        return out

    sep._separate_chunk = _counted_chunk

    log("reading audio…")
    try:
        data, sr = sf.read(str(src), always_2d=True)  # [samples, channels]
        waveform = torch.from_numpy(data.T).float()   # [channels, samples]
    except Exception:
        # non-wav formats (mp3 etc.) go through stem_fission's decoder,
        # which needs FFmpeg available to torchcodec
        from stem_fission import load_audio
        waveform, sr = load_audio(src)
        waveform = waveform.float()

    log(f"separating {len(stems_wanted)} stems with Stem Fission…")
    result = sep.separate(waveform, sr)

    out_dir.mkdir(parents=True, exist_ok=True)
    stems: list[str] = []
    for name in stems_wanted:
        sig = result[name]
        out = out_dir / f"{name}.wav"
        sf.write(str(out), sig.cpu().numpy().T.astype("float32"), sr)
        stems.append(name)
        log(f"saved {out.name}")

    return {
        "stems": stems,
        "out_dir": str(out_dir),
        "model": model,
        "sample_rate": sr,
    }