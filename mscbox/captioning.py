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
    from . import paths
    cache = paths.model_dir_override()
    cache_dir = str(cache) if cache else None
    # use_kernels=False: transformers v5 auto-selects kernel packages that are
    # often absent ("Kernels are not available") — the pure-Python path is fine here
    _MODEL = ClapModel.from_pretrained(name, use_kernels=False,
                                       cache_dir=cache_dir).to(device).eval()
    proc = ClapProcessor.from_pretrained(name, cache_dir=cache_dir)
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


def suggest_caption(path: str | Path, engine: str = "clap",
                    top_k: int = 4, threshold: float = 0.20) -> dict:
    """Return {"caption": str, "tags": [(phrase, score), ...]} for a track.

    ``engine`` selects the captioning backend: "clap" (default, fast,
    zero-shot phrase vocabulary) or one of the MOSS engine ids in
    :data:`MOSS_ENGINES` (free-form descriptive captions).
    """
    if engine in MOSS_ENGINES:
        return moss_caption(path, engine=engine)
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


# ---------------------------------------------------------------------------
# Optional heavyweight engine: MOSS-Audio-4B free-form captions.
# Generates a natural-language description (genre, mood, instrumentation,
# tempo feel, production) instead of picking from the fixed phrase list above.
# ~10 GB weights, downloaded on first use; roughly 30-60 s per track on GPU.
# ---------------------------------------------------------------------------

# Available MOSS caption engines: id -> (HuggingFace model id, approx
# download size). All share the vendored MossAudioModel architecture; the
# larger variant just needs more VRAM (~17 GB for 8B in bf16).
MOSS_ENGINES = {
    "moss": ("OpenMOSS-Team/MOSS-Audio-4B-Instruct", "~10 GB"),
    "moss-8b": ("OpenMOSS-Team/MOSS-Audio-8B-Instruct", "~16 GB"),
}
MOSS_MODEL_ID = MOSS_ENGINES["moss"][0]  # default variant
_MOSS_SNIFF_SECONDS = 30.0
_MOSS_PROMPT = (
    "You are writing a training caption for an AI music generator. "
    "Describe this music in one or two detailed sentences: genre and style, "
    "mood, instrumentation, tempo and rhythmic feel, and production "
    "characteristics. Do not use bullet points."
)
_MOSS: dict[str, tuple] = {}  # model id -> (model, processor) singletons


def unload(clap: bool = False, moss_model_id: str | None = None):
    """Drop loaded engine instances from memory (used when deleting a model)."""
    global _MODEL, _TEXT_EMB
    if clap:
        _MODEL = None
        _TEXT_EMB = None
    if moss_model_id is not None:
        _MOSS.pop(moss_model_id, None)


def moss_installed(model_id: str | None = None) -> bool:
    """True when the given MOSS variant's weights are in the local model folder."""
    from . import paths
    model_id = model_id or MOSS_MODEL_ID
    snap_dir = paths.hub_cache_dir() / f"models--{model_id.replace('/', '--')}" / "snapshots"
    if not snap_dir.exists():
        return False
    for snapshot in snap_dir.iterdir():
        for f in snapshot.rglob("*.safetensors"):
            try:
                if f.stat().st_size > 100_000_000:  # a real weight shard, not a pointer
                    return True
            except OSError:
                continue
    return False


def moss_engine_info(engine: str) -> dict:
    """Registry info for a MOSS engine id, for API/UI reporting."""
    model_id, size = MOSS_ENGINES.get(engine, MOSS_ENGINES["moss"])
    return {"model_id": model_id, "size": size,
            "installed": moss_installed(model_id)}


def _get_moss(model_id: str | None = None):
    model_id = model_id or MOSS_MODEL_ID
    if model_id in _MOSS:
        return _MOSS[model_id]
    import torch
    from . import paths
    from .moss.modeling_moss_audio import MossAudioModel
    from .moss.processing_moss_audio import MossAudioProcessor
    device = "cuda" if torch.cuda.is_available() else "cpu"
    cache = paths.model_dir_override()
    cache_dir = str(cache) if cache else None
    # transformers v5 defaults to compiled hub "kernels" (rotary, activation…)
    # whose lazy loading verifies publisher trust via the HF API — which fails
    # outright on rate limits. MOSS runs fine on native torch paths, so ask
    # for no kernels; fall back for older transformers that lack the kwarg.
    try:
        model = MossAudioModel.from_pretrained(
            model_id, trust_remote_code=True, torch_dtype="auto",
            device_map=device, use_kernels=False, cache_dir=cache_dir)
    except (TypeError, ValueError):
        model = MossAudioModel.from_pretrained(
            model_id, trust_remote_code=True, torch_dtype="auto",
            device_map=device, cache_dir=cache_dir)
    model.eval()
    proc = MossAudioProcessor.from_pretrained(model_id, trust_remote_code=True,
                                              cache_dir=cache_dir)
    _MOSS[model_id] = (model, proc)
    return _MOSS[model_id]


# ---------------------------------------------------------------------------
# Lightweight NLP over MOSS free-form captions: mine the prose for reusable
# prompt hints (BPM, musical key, tempo feel, genre/mood/instrument/production
# keywords) so a descriptive caption also yields tags for the prompt helpers.
# Deterministic regex + vocabulary matching — no extra model downloads.
# ---------------------------------------------------------------------------

_MOSS_TAG_VOCAB = [
    # genre / style
    "ambient", "drone", "noise", "experimental", "electronic", "electronica",
    "techno", "house", "IDM", "glitch", "breakbeat", "synthwave", "retrowave",
    "trip hop", "downtempo", "hip hop", "drum and bass", "cinematic",
    "film score", "lo-fi", "industrial", "abstract", "post-rock", "shoegaze",
    "minimal", "classical", "jazz", "blues", "soul", "funk", "metal",
    "punk", "folk", "reggae", "dub", "trap", "video game music", "pop",
    "rock",
    # mood / character
    "dark", "atmospheric", "brooding", "melancholic", "uplifting", "calm",
    "peaceful", "energetic", "driving", "dreamy", "ethereal", "aggressive",
    "intense", "mysterious", "eerie", "warm", "nostalgic", "hypnotic",
    "meditative", "tense", "soothing", "bright", "melancholy", "haunting",
    # instrumentation
    "synthesizer", "synth", "piano", "electric guitar", "guitar", "bass",
    "drums", "percussion", "strings", "violin", "cello", "saxophone",
    "trumpet", "flute", "organ", "choir", "arpeggios", "pads",
    # production / texture
    "reverb", "delay", "distortion", "granular", "sidechain", "stereo",
    "sparse", "layered", "textural", "polished production", "raw recording",
]

_MOSS_TEMPO_PHRASES = ["slow tempo", "fast tempo", "moderate tempo",
                       "uptempo", "downtempo", "mid-tempo"]


def extract_tags_from_caption(text: str) -> list[str]:
    """Mine a free-form description for reusable prompt-hint tags.

    Extracts (in priority order): BPM value, musical key, tempo-feel
    phrases, vocals vs instrumental, then vocabulary keywords (genre, mood,
    instrumentation, production). Matching is case-insensitive with word
    boundaries; redundant shorter tags contained in a longer matched phrase
    are dropped (e.g. "synth" when "synthesizer" matched).
    """
    import re
    if not text:
        return []
    low = text.lower()
    found: list[str] = []

    # numeric tempo + key are the most valuable, most specific hints
    m = re.search(r"(\d{2,3})\s*(?:bpm|beats per minute)", low)
    if m:
        found.append(f"{m.group(1)} BPM")
    # case-sensitive on purpose: note names are capitalised, so the English
    # article "a major" is not mistaken for the note A major
    m = re.search(r"key of ([A-G](?:[#b\u266f\u266d])?\s?(?:major|minor))", text)
    if not m:
        m = re.search(r"\b([A-G](?:[#b\u266f\u266d])?\s(?:major|minor))\b", text)
    if m:
        found.append("key of " + " ".join(m.group(1).split()))

    for phrase in _MOSS_TEMPO_PHRASES:
        if re.search(r"\b" + re.escape(phrase) + r"\b", low):
            found.append(phrase)

    if re.search(r"\b(?:no|without) vocals\b|\binstrumental\b", low):
        found.append("instrumental, no vocals")
    elif re.search(r"\bvocal(?:s|led)?\b|\bsung\b", low):
        found.append("vocals")

    for phrase in _MOSS_TAG_VOCAB:
        # allow a trailing plural ("synthesizers", "drones", "pads")
        if re.search(r"\b" + re.escape(phrase) + r"s?\b", low):
            found.append(phrase)

    # de-duplicate (case-insensitive) and drop tags fully contained in a
    # longer matched tag ("synth" inside "synthesizer", "noise" inside
    # "granular noise")
    seen: set[str] = set()
    deduped: list[str] = []
    for tag in found:
        key = tag.lower()
        if key in seen or any(key in other.lower() and key != other.lower()
                              for other in found):
            continue
        seen.add(key)
        deduped.append(tag)
    return deduped[:15]


def moss_caption(path: str | Path, engine: str = "moss") -> dict:
    """Free-form caption via MOSS-Audio. Returns the same shape as CLAP."""
    import torch
    model_id = MOSS_ENGINES.get(engine, MOSS_ENGINES["moss"])[0]
    model, proc = _get_moss(model_id)
    sr = int(getattr(proc.config, "mel_sr", 16000) or 16000)
    audio = _load_audio(path, seconds=_MOSS_SNIFF_SECONDS)
    with torch.no_grad():
        inputs = proc(text=_MOSS_PROMPT, audios=[audio], return_tensors="pt")
        inputs = {k: (v.to(model.device) if hasattr(v, "to") else v)
                  for k, v in inputs.items()}
        if inputs.get("audio_data") is not None:
            inputs["audio_data"] = inputs["audio_data"].to(model.dtype)
        audio_input_mask = inputs["input_ids"] == proc.audio_token_id
        inputs["audio_input_mask"] = audio_input_mask
        generated_ids = model.generate(**inputs, max_new_tokens=256,
                                       num_beams=1, use_cache=True,
                                       do_sample=False)
        input_len = inputs["input_ids"].shape[1]
        new_tokens = generated_ids[0, input_len:]
        # did the model stop on its own (EOS) or run out of budget?
        eos = getattr(model.generation_config, "eos_token_id", None)
        eos_ids = set() if eos is None else ({eos} if isinstance(eos, int) else set(eos))
        truncated = bool(eos_ids) and len(new_tokens) and int(new_tokens[-1]) not in eos_ids
        text = proc.decode(new_tokens, skip_special_tokens=True)
    text = " ".join(str(text).split()).strip()
    if truncated and text:
        text += " \u2026"  # make a cut-off caption obvious instead of ending mid-word
    # mine the prose for reusable prompt hints (BPM, key, genre, mood, …)
    tags = [(tag, 1.0) for tag in extract_tags_from_caption(text)]
    return {"caption": text or None, "tags": tags}