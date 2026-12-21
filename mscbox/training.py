"""LoRA fine-tuning of MusicGen on your own clips.

Pipeline:
  1. tokenize_clips()  — encode prepared clips with EnCodec once, cache tokens (data/tokens/)
  2. train_lora()      — teacher-forced next-token training of low-rank adapters
                         injected into the LM's transformer layers
  3. save/load         — adapters are portable folders: lora.pt + metadata.json

v1 scope notes:
  * LoRA is applied to each transformer layer's attention out_proj and both
    FFN linears (linear1/linear2). The fused QKV projection is left frozen —
    sufficient for style adaptation and keeps the implementation simple.
  * Only clips with a caption train meaningfully as text-conditioned data;
    uncaptioned clips fall back to an empty description (unconditional-style).

Requires the ML stack (audiocraft, torch). The rest of this package stays
dependency-free.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from . import paths

# selectable base models — all MusicGen sizes share the same EnCodec tokenizer,
# so cached tokens work across them without re-preparing.
BASE_MODELS = {
    "small": "facebook/musicgen-small",
    "medium": "facebook/musicgen-medium",
}
DEFAULT_BASE_MODEL = "facebook/musicgen-small"


def _hub_repo_dir(model_id: str) -> Path:
    """Local cache directory for a repo id (honours the Settings model folder)."""
    return paths.hub_cache_dir() / ("models--" + model_id.replace("/", "--"))


def _apply_audioocraft_cache():
    """Point audiocraft's checkpoint downloads at the configured models folder.

    audiocraft reads ``AUDIOCRAFT_CACHE_DIR`` on every load, so setting it here
    keeps downloads and probes consistent with :func:`_hub_repo_dir`.
    """
    import os
    override = paths.model_dir_override()
    if override is not None:
        os.environ["AUDIOCRAFT_CACHE_DIR"] = str(override)
    else:
        os.environ.pop("AUDIOCRAFT_CACHE_DIR", None)


def model_is_cached(model_id: str) -> bool:
    """True when a complete snapshot already exists locally (no download needed)."""
    root = _hub_repo_dir(model_id)
    snaps = root / "snapshots"
    if not (snaps.is_dir() and any(p.is_dir() for p in snaps.iterdir())):
        return False
    # an interrupted earlier download leaves .incomplete blobs behind
    return not any(root.rglob("*.incomplete"))


def ensure_base_model(model_id: str, progress=None):
    """Download a base model if needed, reporting size growth while it happens.

    First use of musicgen-medium pulls ~3.7GB; without this the job looks hung
    because audiocraft's own download output goes nowhere visible in the UI.
    """
    if progress is None or model_is_cached(model_id):
        return
    root = _hub_repo_dir(model_id)
    size_gb = {"facebook/musicgen-medium": 3.7}.get(model_id)
    hint = f" (~{size_gb}GB)" if size_gb else ""
    progress(f"first use — downloading {model_id}{hint} from Hugging Face (one-time)…")

    import threading
    stop = threading.Event()

    def poll():
        while not stop.wait(3.0):
            try:
                total = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
            except OSError:
                continue
            progress(f"downloading… {total / 1e6:.0f} MB so far")

    threading.Thread(target=poll, daemon=True).start()
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(model_id, cache_dir=str(paths.hub_cache_dir()))
    finally:
        stop.set()
    progress("download complete — continuing…")


def resolve_base_model(name_or_id: str | None) -> str:
    """Map 'small'/'medium'/full HF id to a HF model id (default: small)."""
    if not name_or_id:
        return DEFAULT_BASE_MODEL
    if name_or_id in BASE_MODELS:
        return BASE_MODELS[name_or_id]
    return name_or_id  # already a full id

# 30 s at MusicGen's 50 Hz frame rate. Frames longer than this are cropped to it.
MAX_FRAMES = 1500


# --------------------------------------------------------------------------
# LoRA plumbing
# --------------------------------------------------------------------------

class LoRALinear(torch.nn.Module):
    """Wraps a frozen nn.Linear with a low-rank additive adapter."""

    def __init__(self, base: torch.nn.Linear, rank: int = 8, alpha: float = 16.0):
        super().__init__()
        self.base = base
        for p in self.base.parameters():
            p.requires_grad_(False)
        self.rank = rank
        self.scale = alpha / rank
        in_f, out_f = base.in_features, base.out_features
        # NOTE: audiocraft loads musicgen-small in float16; keep the adapter as fp32
        # master weights (fp16 + AdamW eps=1e-8 underflows to NaN) and cast around it.
        dev = base.weight.device
        self.lora_a = torch.nn.Parameter(
            torch.randn(rank, in_f, device=dev, dtype=torch.float32) * (1.0 / in_f))
        self.lora_b = torch.nn.Parameter(torch.zeros(out_f, rank, device=dev, dtype=torch.float32))

    def forward(self, x):
        out = self.base(x)
        delta = F.linear(F.linear(x.to(self.lora_a.dtype), self.lora_a), self.lora_b) * self.scale
        return out + delta.to(out.dtype)


def _lora_targets(lm) -> list[tuple]:
    """(parent_module, attr_name) pairs to wrap with LoRA in the LM transformer."""
    targets = []
    for i, layer in enumerate(lm.transformer.layers):
        targets.append((layer.self_attn, "out_proj"))
        targets.append((layer, "linear1"))
        targets.append((layer, "linear2"))
    return targets


def inject_lora(model, rank: int = 8, alpha: float = 16.0) -> dict[str, LoRALinear]:
    """Freeze the model and wrap LoRA targets; returns {name: LoRALinear}."""
    lm = model.lm
    for p in lm.parameters():
        p.requires_grad_(False)

    injected: dict[str, LoRALinear] = {}
    for i, (parent, attr) in enumerate(_lora_targets(lm)):
        base = getattr(parent, attr)
        if isinstance(base, LoRALinear):
            continue
        wrapped = LoRALinear(base, rank=rank, alpha=alpha)
        setattr(parent, attr, wrapped)
        injected[f"layers.{i}.{attr}"] = wrapped
    return injected


def lora_state_dict(injected: dict[str, LoRALinear]) -> dict:
    return {
        name: {"a": mod.lora_a.detach().cpu(), "b": mod.lora_b.detach().cpu()}
        for name, mod in injected.items()
    }


def load_lora_weights(injected: dict[str, LoRALinear], state: dict) -> None:
    with torch.no_grad():
        for name, mod in injected.items():
            if name in state:
                mod.lora_a.copy_(state[name]["a"].to(mod.lora_a.device).float())
                mod.lora_b.copy_(state[name]["b"].to(mod.lora_b.device).float())


# --------------------------------------------------------------------------
# Adapter library (save / load / list)
# --------------------------------------------------------------------------

def save_adapter(name: str, injected: dict[str, LoRALinear], metadata: dict) -> Path:
    out_dir = paths.adapters_dir() / name
    out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(lora_state_dict(injected), out_dir / "lora.pt")
    meta_path = out_dir / "metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return out_dir


def load_adapter_metadata(name: str) -> dict | None:
    meta_path = paths.adapters_dir() / name / "metadata.json"
    if not meta_path.exists():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


def list_adapters() -> list[dict]:
    out = []
    root = paths.adapters_dir()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        # only real adapter folders count — stray files (e.g. README.md) don't
        if not d.is_dir() or d.name.startswith("."):
            continue
        meta = load_adapter_metadata(d.name) if (d / "metadata.json").exists() else None
        out.append({"name": d.name, "has_weights": (d / "lora.pt").exists(), "metadata": meta})
    return out


# --------------------------------------------------------------------------
# Tokenization stage
# --------------------------------------------------------------------------

def _clip_token_path(clip: dict) -> Path:
    import hashlib
    cid = hashlib.sha1(clip["path"].encode("utf-8")).hexdigest()[:16]
    return paths.tokens_dir() / f"{cid}.npy"


def tokenize_clips(clips_index_path: str | Path | None = None,
                   progress=print) -> dict:
    """Encode every prepared clip with EnCodec and cache tokens as .npy [K, T] int16."""
    from audiocraft.models import MusicGen

    clips_index_path = Path(clips_index_path or paths.clips_index())
    index = json.loads(Path(clips_index_path).read_text(encoding="utf-8"))
    clips = index["clips"]
    paths.tokens_dir().mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    _apply_audioocraft_cache()
    model = MusicGen.get_pretrained("facebook/musicgen-small", device=device)
    import soundfile as sf

    done = skipped = 0
    t0 = time.time()
    for n, clip in enumerate(clips, 1):
        tok_path = _clip_token_path(clip)
        if tok_path.exists():
            skipped += 1
            continue
        progress(f"[{n}/{len(clips)}] {Path(clip['path']).name}")
        audio, sr = sf.read(clip["path"], dtype="float32", always_2d=True)
        wav = torch.from_numpy(audio.mean(axis=1))[None, None]  # mono [1, 1, T]
        assert sr == model.sample_rate, f"unexpected sample rate {sr}"
        with torch.no_grad():
            codes, _ = model.compression_model.encode(wav.to(device))
        np.save(tok_path, codes[0].cpu().to(torch.int16).numpy())  # [K, T]
        done += 1

    progress(f"tokenized {done} clips ({skipped} already cached) in {time.time()-t0:.1f}s")
    return {"cached": len(list(paths.tokens_dir().glob('*.npy'))), "new": done}


# --------------------------------------------------------------------------
# Training stage
# --------------------------------------------------------------------------

def _load_captions_for_tokens(clips_index_path: str | Path) -> dict[str, str]:
    """Map token-cache filename stem -> caption for a clip."""
    import hashlib
    index = json.loads(Path(clips_index_path).read_text(encoding="utf-8"))
    out = {}
    for clip in index["clips"]:
        cid = hashlib.sha1(clip["path"].encode("utf-8")).hexdigest()[:16]
        out[cid] = clip.get("caption_source") or ""
    return out


def train_lora(
    name: str,
    steps: int = 500,
    lr: float = 1e-4,
    rank: int = 8,
    alpha: float = 16.0,
    batch_size: int = 4,
    clips_index_path: str | Path | None = None,
    base_model: str = DEFAULT_BASE_MODEL,
    progress=print,
    log_every: int = 10,
    should_stop=None,   # callable returning True → finish current step and stop early
) -> dict:
    """Fine-tune a LoRA adapter on the prepared/tokenized clip set."""
    from audiocraft.models import MusicGen
    from audiocraft.modules.conditioners import ConditioningAttributes

    # ---- gather training data -------------------------------------------------
    clips_index_path = Path(clips_index_path or paths.clips_index())
    index = json.loads(Path(clips_index_path).read_text(encoding="utf-8"))
    captions = _load_captions_for_tokens(clips_index_path)
    samples = []  # (token_array, caption)
    for clip in index["clips"]:
        tok_path = _clip_token_path(clip)
        if not tok_path.exists():
            continue
        codes = np.load(tok_path)          # [K, T]
        if codes.shape[1] < 100:           # need at least ~2 s
            continue
        import hashlib
        cid = hashlib.sha1(clip["path"].encode("utf-8")).hexdigest()[:16]
        samples.append((tok_path, captions.get(cid, "")))
    if not samples:
        raise RuntimeError("No tokenized clips found — run `mscbox tokenize` first")

    n_uncaptioned = sum(1 for _, c in samples if not c)
    progress(f"{len(samples)} training clips ({n_uncaptioned} without captions)")

    # ---- model + LoRA ----------------------------------------------------------
    base_model = resolve_base_model(base_model)
    progress(f"base model: {base_model}")
    ensure_base_model(base_model, progress)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    _apply_audioocraft_cache()
    model = MusicGen.get_pretrained(base_model, device=device)
    injected = inject_lora(model, rank=rank, alpha=alpha)
    lm = model.lm
    n_trainable = sum(p.numel() for p in lm.parameters() if p.requires_grad)
    progress(f"LoRA rank {rank} injected: {n_trainable/1e6:.2f}M trainable params")

    optimizer = torch.optim.AdamW(
        [p for p in lm.parameters() if p.requires_grad], lr=lr, weight_decay=0.01)

    def make_batch():
        picks = random.sample(samples, min(batch_size, len(samples)))
        wavs_codes, conds = [], []
        # crop everything to the shortest clip in the batch for simple batching
        lengths = [np.load(p).shape[1] for p, _ in picks]
        target_len = min(MAX_FRAMES, min(lengths))
        for path, caption in picks:
            codes = np.load(path)  # [K, T]
            if codes.shape[1] > target_len:
                start = random.randint(0, codes.shape[1] - target_len)
                codes = codes[:, start:start + target_len]
            wavs_codes.append(torch.from_numpy(codes.astype(np.int64)))
            conds.append(ConditioningAttributes(text={"description": caption}))
        return torch.stack(wavs_codes).to(device), conds

    # ---- training loop -----------------------------------------------------------
    lm.train()
    t0 = time.time()
    losses: list[float] = []
    stopped_early = False
    for step in range(1, steps + 1):
        if should_stop is not None and should_stop():
            # graceful stop: keep everything trained so far, save a partial adapter
            stopped_early = True
            progress(f"stop requested — saving at step {step - 1}/{steps}")
            break
        codes_b, conds = make_batch()
        with torch.autocast(device_type=device.type, dtype=torch.bfloat16,
                            enabled=(device.type == "cuda")):
            out = lm.compute_predictions(codes_b, conds)
            # NOTE: invalid positions carry NaN logits by design (audiocraft fills them
            # with nan); zero them out before masking or 0*NaN poisons the whole sum.
            logits = torch.nan_to_num(out.logits.float(), nan=-1e4)   # [B, K, T, card]
            mask = out.mask.float()                                      # [B, K, T]
            B, K, T, card = logits.shape
            loss = F.cross_entropy(
                logits.reshape(-1, card), codes_b.reshape(-1).clamp_(max=card - 1),
                reduction="none").reshape(B, K, T)
            loss = (loss * mask).sum() / mask.sum().clamp(min=1)

        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(
            [p for p in lm.parameters() if p.requires_grad], 1.0)
        optimizer.step()

        losses.append(loss.item())
        if step % log_every == 0 or step == steps:
            avg = sum(losses[-log_every:]) / len(losses[-log_every:])
            eta = (steps - step) * (time.time() - t0) / step
            progress(f"step {step}/{steps} | loss {avg:.4f} | elapsed {time.time()-t0:.0f}s "
                     f"| eta {eta:.0f}s")

    # ---- save ------------------------------------------------------------------
    if stopped_early and not losses:
        # stopped before a single step completed — nothing worth saving
        return {"cancelled": True}
    metadata = {
        "base_model": base_model,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "rank": rank, "alpha": alpha, "lr": lr, "steps": steps, "batch_size": batch_size,
        "stopped_early": stopped_early,
        "steps_completed": len(losses) if stopped_early else steps,
        "dataset": {
            "clips_index": str(clips_index_path),
            "n_clips": len(samples),
            "n_uncaptioned": n_uncaptioned,
        },
        "train_loss_first10": round(float(np.mean(losses[:10])), 4) if losses else None,
        "train_loss_last10": round(float(np.mean(losses[-10:])), 4) if losses else None,
    }
    out_dir = save_adapter(name, injected, metadata)
    progress(f"adapter saved to {out_dir}")
    return metadata


def get_model_with_adapter(adapter_name: str | None, base_model: str | None = None,
                           progress=None):
    """Load a MusicGen base (or the one an adapter was trained on) + LoRA."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    from audiocraft.models import MusicGen
    meta = load_adapter_metadata(adapter_name) or {} if adapter_name else {}
    # an adapter always loads on the base it was trained on
    base_model = resolve_base_model(meta.get("base_model") or base_model)
    ensure_base_model(base_model, progress)
    _apply_audioocraft_cache()
    model = MusicGen.get_pretrained(base_model, device=device)
    if adapter_name:
        state_path = paths.adapters_dir() / adapter_name / "lora.pt"
        meta = load_adapter_metadata(adapter_name) or {}
        injected = inject_lora(model, rank=meta.get("rank", 8), alpha=meta.get("alpha", 16.0))
        state = torch.load(state_path, map_location=device, weights_only=True)
        load_lora_weights(injected, state)
    model.lm.eval()
    return model