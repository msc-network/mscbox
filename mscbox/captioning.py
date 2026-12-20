"""Auto-caption suggestions via CLAP zero-shot classification.

Loads a small audio-text model (laion/clap-htsat-fused) once, embeds the first
~15 s of a track, and scores it against a fixed vocabulary of genre / mood /
instrumentation phrases. The top-scoring phrases become a caption suggestion
the user can edit before keeping.

The model is lazy-loaded on first use and kept as a module-level singleton so
repeated calls are cheap (a few hundred ms per track on GPU).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

# Zero-shot vocabulary: phrases scored against the audio. Kept deliberately
# small and broad — users refine with their own words afterwards.
TAG_PHRASES = [
    # genres / styles
    "ambient electronic music", "IDM glitch electronic music",
    "intelligent drum and bass", "breakbeat electronic music",
    "synthwave retrowave music", "dark techno music", "minimal techno",
    "downtempo trip hop music", "industrial experimental music",
    "abstract experimental electronica", "cinematic film score music",
    "lo-fi hip hop beat", "house music", "drum and bass",
    # mood / character
    "dark brooding atmosphere", "bright uplifting atmosphere",
    "melancholic sad mood", "calm peaceful mood", "energetic driving rhythm",
    "dreamy ethereal atmosphere", "aggressive intense music",
    "mysterious eerie atmosphere", "warm nostalgic feeling",
    # musical traits
    "slow tempo with sparse beats", "fast complex drum patterns",
    "prominent synthesized pads", "piano led melody", "guitar driven",
    "deep sub bass", "crisp electronic percussion", "heavy distortion",
    "noisy experimental textures", "smooth polished production",
    "raw demo recording quality", "instrumental without vocals",
]

_MODEL = None
_TEXT_EMB = None
_SAMPLE_RATE = 48000
_SNIFF_SECONDS = 15.0


def _get_model():
    global _MODEL, _TEXT_EMB
    if _MODEL is not None:
        return _MODEL
    import torch
    from transformers import ClapModel, ClapProcessor

    device = "cuda" if torch.cuda.is_available() else "cpu"
    name = "laion/clap-htsat-fused"
    _MODEL = ClapModel.from_pretrained(name).to(device).eval()
    proc = ClapProcessor.from_pretrained(name)
    # Pre-compute text embeddings for the vocabulary (cached forever).
    with torch.no_grad():
        tin = proc(text=TAG_PHRASES, return_tensors="pt", padding=True).to(device)
        temb = _embeddings(_MODEL.get_text_features(**tin))
        _TEXT_EMB = (temb / temb.norm(dim=-1, keepdim=True)).cpu()
    # stash processor on the model object for later calls
    _MODEL._proc = proc
    return _MODEL


def _load_audio(path: str | Path, seconds: float = _SNIFF_SECONDS) -> np.ndarray:
    """Decode the first `seconds` of audio to mono float32 via ffmpeg."""
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "0", "-t", f"{seconds:.1f}",
         "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(_SAMPLE_RATE), "-"],
        capture_output=True, timeout=60,
    )
    if result.returncode != 0 or not result.stdout:
        err = (result.stderr or b"").decode("utf-8", "replace")[-300:]
        raise RuntimeError(f"ffmpeg decode failed for {path}: {err}")
    return np.frombuffer(result.stdout, dtype=np.float32)


def _embeddings(out):
    """Extract the embedding tensor across transformers versions.

    v4 returns the tensor directly (or .text_embeds/.audio_embeds);
    v5 wraps it in BaseModelOutputWithPooling.pooler_output.
    """
    import torch
    if torch.is_tensor(out):
        return out
    for attr in ("text_embeds", "audio_embeds", "pooler_output"):
        val = getattr(out, attr, None)
        if val is not None:
            return val
    raise RuntimeError(f"cannot extract CLAP embeddings from {type(out)}")


def suggest_caption(path: str | Path, top_k: int = 4,
                    threshold: float = 0.20) -> dict:
    """Return {"caption": str, "tags": [(phrase, score), ...]} for a track."""
    import torch

    model = _get_model()
    proc = model._proc
    audio = _load_audio(path)
    with torch.no_grad():
        try:
            ain = proc(audio=audio, sampling_rate=_SAMPLE_RATE,
                       return_tensors="pt")
        except (TypeError, ValueError):
            ain = proc(audios=audio, sampling_rate=_SAMPLE_RATE,
                       return_tensors="pt")
        ain = ain.to(next(model.parameters()).device)
        aemb = _embeddings(model.get_audio_features(**ain))
        aemb = aemb / aemb.norm(dim=-1, keepdim=True)
        sims = (aemb @ _TEXT_EMB.T.to(aemb.device)).squeeze(0).float().cpu()

    order = np.argsort(sims.numpy())[::-1]
    top = [(TAG_PHRASES[i], round(float(sims[i]), 3)) for i in order[:top_k]]
    kept = [p for p, s in top if s >= threshold][:top_k]
    return {"caption": ", ".join(kept), "tags": top}