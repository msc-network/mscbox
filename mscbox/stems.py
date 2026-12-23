"""Stem separation via demucs (Meta, MIT licence).

Splits a finished WAV into stems (vocals / drums / bass / other, or the 6-stem
htdemucs_6s variant) so they can be layered in the timeline editor or combined.
Weights download on first use (a few hundred MB into the torch hub cache).
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

# demucs pretrained model names we expose. "htdemucs" = 4 stems (default);
# "htdemucs_6s" adds guitar + piano; "htdemucs_ft" is the fine-tuned variant;
# "mdx_extra_q" is the best demucs-shipped 2-stem vocal model (vocals/none).
SPLIT_MODELS = ("htdemucs", "htdemucs_6s", "htdemucs_ft", "mdx_extra_q")

# human-readable info for the UI (stem counts etc.)
MODEL_INFO = {
    "htdemucs": "4 stems — drums, bass, other, vocals (default)",
    "htdemucs_6s": "6 stems — adds guitar and piano",
    "htdemucs_ft": "4 stems, fine-tuned variant of htdemucs",
    "mdx_extra_q": "2 stems — vocals / no vocals (best demucs vocal model)",
}


def demucs_available() -> bool:
    try:
        import demucs  # noqa: F401
        return True
    except ImportError:
        return False


def split_stems(
    src: Path,
    out_dir: Path,
    model: str = "htdemucs",
    overlap: float = 0.5,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Separate ``src`` into stems written to ``out_dir/<stem>.wav``.

    ``overlap`` is the fraction of crossfaded overlap between segments
    (0–0.9; higher = smoother seams, slower). Returns
    {"stems": [...], "out_dir": str, "model": str, "sample_rate": int}.
    """
    if model not in SPLIT_MODELS:
        model = "htdemucs"
    overlap = max(0.0, min(0.9, float(overlap)))
    if not src.exists():
        raise FileNotFoundError(f"source audio not found: {src}")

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