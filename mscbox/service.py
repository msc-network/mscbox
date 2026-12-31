"""Local web service powering the desktop-app experience.

Runs a small FastAPI server on localhost exposing:
  * library browsing / curation (manifest read + caption/tag/include edits)
  * music generation jobs (lazy-loaded MusicGen, background worker thread)
  * the bundled UI (static files in mscbox/ui/)

Start with:  mscbox serve [--port 8765]
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import acestep, paths

UI_DIR = Path(__file__).parent / "ui"


class TrackUpdate(BaseModel):
    caption: str | None = None
    tags: list[str] | None = None
    included: bool | None = None


class JobCancelled(Exception):
    """Raised inside the audiocraft progress callback to abort a generation."""


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=500)
    duration_s: float = Field(default=10.0, ge=2.0, le=600.0)  # up to 10 minutes
    adapter: str | None = None  # name from the adapter library; null = base model
    adapter_scale: float | None = Field(default=None, ge=0.0, le=1.0)  # ACE-Step LoRA strength (1.0 = as trained)
    temperature: float = Field(default=1.0, ge=0.5, le=1.5)
    cfg_coef: float = Field(default=3.0, ge=1.0, le=8.0)  # prompt adherence / guidance
    seed: int | None = Field(default=None, ge=0)  # null = random; reuse a seed to regenerate similar output
    base_model: str | None = None  # "small"/"medium"/"large"/"stereo-large" — ignored when an adapter pins its own base
    extend_from: str | None = None  # filename in the output dir to continue from (audio continuation)
    # --- alternative engine (ACE-Step 1.5); MusicGen ignores these ---
    engine: Literal["musicgen", "acestep"] = "musicgen"
    steps: int | None = Field(default=None, ge=1, le=100)  # ACE-Step inference steps (turbo: ~8)
    bpm: int | None = Field(default=None, ge=20, le=300)  # ACE-Step tempo hint
    key: str | None = Field(default=None, max_length=30)  # ACE-Step key/scale, e.g. "C major"
    lyrics: str | None = Field(default=None, max_length=2000)  # ACE-Step lyrics


class StemsRequest(BaseModel):
    source: str = Field(min_length=1)   # generated file name or absolute path
    model: Literal["htdemucs", "htdemucs_6s", "htdemucs_ft", "mdx_extra_q",
                   "fission-large", "fission-small", "fission-dereverb"] = "htdemucs"
    overlap: float = Field(default=0.5, ge=0.0, le=0.9)  # segment crossfade fraction (demucs only)
    quality: Literal["medium", "high", "highest"] | None = None  # Stem Fission only


class RevealRequest(BaseModel):
    path: str = Field(min_length=1)


class CombineRequest(BaseModel):
    sources: list[str] = Field(min_length=1, max_length=64)  # file names or absolute paths
    crossfade_ms: int = Field(default=80, ge=0, le=1000)     # equal-power crossfade at each seam


class ArrangeRenderRequest(BaseModel):
    # render a saved project by name, or an unsaved project sent whole
    name: str | None = None
    project: dict | None = None


class TrainRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[\w .-]+$")
    base_model: str = "small"
    steps: int = Field(default=500, ge=10, le=100_000)
    lr: float = Field(default=1e-4, gt=0.0, lt=0.01)
    rank: int = Field(default=8, ge=2, le=64)
    batch_size: int = Field(default=4, ge=1, le=32)
    dataset: Literal["library", "stems"] = "library"   # which prepared clip set to train on


class AceStepTrainRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[\w .-]+$")
    method: Literal["lora", "lokr"] = "lora"
    dataset: Literal["library", "stems"] = "library"   # full tracks or the marked stems
    epochs: int = Field(default=500, ge=1, le=5000)
    lr: float | None = Field(default=None, gt=0.0, lt=1.0)  # null = method default
    batch_size: int = Field(default=1, ge=1, le=8)
    # --- advanced tuning (null = ACE-Step engine default) ---
    rank: int | None = Field(default=None, ge=1, le=256)          # adapter dim (LoRA rank / LoKr linear dim)
    alpha: int | None = Field(default=None, ge=1, le=512)         # adapter alpha scaling
    dropout: float | None = Field(default=None, ge=0.0, le=1.0)   # LoRA only
    use_fp8: bool | None = None                                    # LoRA only
    lokr_factor: int | None = Field(default=None, ge=-1, le=8)    # LoKr only (-1 = auto)
    lokr_decompose_both: bool | None = None                        # LoKr only
    lokr_use_tucker: bool | None = None                            # LoKr only
    lokr_use_scalar: bool | None = None                            # LoKr only
    lokr_weight_decompose: bool | None = None                      # LoKr only (DoRA)
    gradient_accumulation: int | None = Field(default=None, ge=1, le=32)
    seed: int | None = None
    gradient_checkpointing: bool | None = None                     # trades speed for VRAM
    save_every: int | None = Field(default=None, ge=1, le=500)     # null = auto (5/10)


class MoveModelsRequest(BaseModel):
    target: str


class ScanRequest(BaseModel):
    folder: str = Field(min_length=1)
    restore_removed: bool = False


class SettingsUpdate(BaseModel):
    base_model: str | None = None
    caption_engine: str | None = None  # "clap" (default) or "moss"
    model_dir: str | None = None  # optional models-folder override (empty clears)
    hf_token: str | None = None  # optional Hugging Face token (empty clears); stored locally only
    acestep_dir: str | None = None  # optional ACE-Step engine folder override (empty clears)
    sep_model: str | None = None   # global default separation model
    sep_quality: str | None = None  # Stem Fission quality preset (medium/high/highest)
    sep_overlap: float | None = None  # demucs segment overlap (0-0.9)


class StemTrainingRequest(BaseModel):
    stem: str = Field(min_length=1, max_length=40)  # stem name, e.g. "drums"
    include: bool = True


class AceStepServerRequest(BaseModel):
    action: Literal["start", "stop"]


class HfDownloadRequest(BaseModel):
    model_id: str = Field(min_length=3, max_length=200)


def create_app(manifest_path: str | Path | None = None,
               output_dir: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="mscbox", docs_url=None, redoc_url=None)
    # paths resolve via mscbox.paths (MSCBOX_HOME / checkout / platform dir);
    # explicit args only exist for tests and unusual layouts
    manifest_path = Path(manifest_path) if manifest_path else paths.manifest_path()
    output_dir = Path(output_dir) if output_dir else paths.generated_dir()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    # models_cached[(adapter or "base")] -> loaded MusicGen; train_job tracks the
    # single allowed concurrent training run (one GPU, keep it simple).
    settings_path = manifest_path.parent / "settings.json"
    state = {"manifest": None, "models_cached": {}, "jobs": {}, "cancel_events": {},
             "train_busy": False, "prep_busy": False, "cap_busy": False,
             "settings": {"base_model": "small", "caption_engine": "clap",
                          "model_dir": "", "hf_token": "",
                          "hf_downloads": [], "acestep_dir": "",
                          "sep_model": "htdemucs", "sep_quality": "high",
                          "sep_overlap": 0.5},
             "acestep_proc": None, "acestep_port": None}
    try:
        if settings_path.exists():
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
            state["settings"].update({k: v for k, v in loaded.items()
                                      if k in ("base_model", "caption_engine",
                                               "model_dir", "hf_token",
                                               "hf_downloads", "acestep_dir",
                                               "sep_model", "sep_quality",
                                               "sep_overlap")})
        if not isinstance(state["settings"].get("hf_downloads"), list):
            state["settings"]["hf_downloads"] = []
    except (OSError, json.JSONDecodeError):
        pass
    jobs_lock = threading.Lock()

    # ---- helpers ----------------------------------------------------------
    def _load_manifest() -> dict:
        from .dataset import load_manifest
        if not manifest_path.exists():
            raise HTTPException(404, "No manifest yet — run `mscbox scan <folder>` first")
        return load_manifest(manifest_path)

    def _save_manifest(manifest: dict) -> None:
        from .dataset import save_manifest, TrackEntry
        entries = [TrackEntry(**t) for t in manifest["tracks"]]
        save_manifest(manifest_path, manifest["library_root"], entries)

    # ---- API: library ------------------------------------------------------
    @app.get("/api/manifest")
    def get_manifest():
        state["manifest"] = _load_manifest()
        m = state["manifest"]
        return {
            "library_root": m["library_root"],
            "track_count": len(m["tracks"]),
            "tracks": [
                {
                    "index": i,
                    "relpath": t["relpath"],
                    "artist": t.get("artist"),
                    "title": t.get("title"),
                    "duration_s": t.get("duration_s"),
                    "sample_rate": t.get("sample_rate"),
                    "tags": t.get("tags") or [],
                    "caption": t.get("caption"),
                    "included": t.get("included", True),
                    "path": t.get("path") or "",
                }
                for i, t in enumerate(m["tracks"])
            ],
            "prepared_sources": _prepared_sources(),
        }

    def _prepared_sources() -> list[str]:
        """Source relpaths that already have prepared clips (for status flags)."""
        idx = paths.clips_index()
        if not idx.exists():
            return []
        try:
            return sorted({c["source_relpath"] for c in
                           json.loads(idx.read_text(encoding="utf-8"))["clips"]})
        except (json.JSONDecodeError, KeyError):
            return []

    @app.get("/api/status")
    def get_status():
        """Dataset status: library curation counts + clip/token cache state."""
        from . import __version__
        tokens_dir = paths.tokens_dir()
        out = {"version": __version__,
               "tracks": 0, "included": 0, "removed": 0,
               "clips": None, "tokens_cached": 0, "prepare_stale": False}
        try:
            m = _load_manifest()
        except HTTPException:
            return out
        tracks = m["tracks"]
        out["tracks"] = len(tracks)
        out["included"] = sum(1 for t in tracks if t.get("included", True))
        out["removed"] = out["tracks"] - out["included"]

        idx = paths.clips_index()
        prepared = set(_prepared_sources())
        if idx.exists():
            try:
                ci = json.loads(idx.read_text(encoding="utf-8"))
                out["clips"] = {"clip_count": ci.get("clip_count", 0),
                                "generated_at": ci.get("generated_at")}
            except json.JSONDecodeError:
                pass
        # the stems dataset is separate — report its own count + staleness
        sidx = paths.stem_clips_index()
        out["stem_clips"] = 0
        out["stem_dataset_stale"] = False
        if sidx.exists():
            try:
                si = json.loads(sidx.read_text(encoding="utf-8"))
                out["stem_clips"] = si.get("clip_count", 0)
            except json.JSONDecodeError:
                pass
        # Stale if any included track has no clips, or the clip index predates
        # manifest edits (captions/removals changed after preparing).
        included_now = {t["relpath"] for t in tracks if t.get("included", True)}
        missing = included_now - prepared
        out["prepare_stale"] = bool(missing) or (
            idx.exists() and manifest_path.stat().st_mtime > idx.stat().st_mtime)
        # stem dataset stale if a training selection (meta.json) changed after
        # the stems index was written, or stems are marked but never prepared
        stems_root = paths.stems_dir()
        marked = 0
        if stems_root.is_dir():
            for d in stems_root.iterdir():
                mp = d / "meta.json"
                if not (d.is_dir() and mp.exists()):
                    continue
                try:
                    meta = json.loads(mp.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if meta.get("training"):
                    marked += len(meta["training"])
                    if sidx.exists() and mp.stat().st_mtime > sidx.stat().st_mtime:
                        out["stem_dataset_stale"] = True
        out["stems_marked"] = marked
        out["tokens_cached"] = len(list(tokens_dir.glob("*.npy"))) if tokens_dir.is_dir() else 0
        return out

    # ---- API: folder scan -----------------------------------------------------
    def _run_scan(job_id: str, req: ScanRequest):
        from .dataset import merge_entries, load_manifest, save_manifest, scan_library
        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "scanning"
            entries = scan_library(req.folder)
            if not entries:
                raise ValueError(f"No audio files found in {req.folder}")
            old_tracks: list[dict] = []
            if manifest_path.exists():
                old_tracks = load_manifest(manifest_path)["tracks"]
            entries, stats = merge_entries(old_tracks, entries,
                                           restore_removed=req.restore_removed)
            save_manifest(manifest_path, req.folder, entries)
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata={**stats, "total": len(entries)})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    @app.post("/api/scan")
    def start_scan(req: ScanRequest):
        folder = Path(req.folder)
        if not folder.is_dir():
            raise HTTPException(400, f"Not a directory: {req.folder}")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "scan",
                                     "folder": req.folder, "log": []}
        threading.Thread(target=_run_scan, args=(job_id, req), daemon=True).start()
        return {"job_id": job_id}

    # ---- API: prepare + tokenize ----------------------------------------------
    def _run_prepare(job_id: str):
        from dataclasses import asdict
        from .prepare import prepare_library, prepare_stems, prune_stem_clips, write_clips_index
        from .training import tokenize_clips

        log: list[str] = []

        def progress(msg: str):
            log.append(msg)
            if len(log) > 2000:
                del log[:500]
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "preparing"
                state["prep_busy"] = True
            manifest = _load_manifest()
            result = prepare_library(manifest["tracks"], out_root=str(paths.clips_dir()),
                                     segment_s=30.0, progress=progress)
            # stems marked for training (Stems tab) form their OWN dataset —
            # separate clip folder + index, so stem adapters are a distinct
            # training line instead of mixing into mainline runs
            import hashlib
            stem_clips, keep = prepare_stems(paths.stems_dir(), manifest["tracks"],
                                              paths.stem_clips_dir(), progress=progress)
            pruned = prune_stem_clips(paths.stem_clips_dir(), keep)
            stem_dicts = [asdict(c) for c in stem_clips]
            write_clips_index(paths.stem_clips_dir(), stem_dicts, segment_s=30.0)
            # drop token caches for clips that no longer exist (removed tracks,
            # unmarked stems) so the cache never trains on stale audio
            valid = ({hashlib.sha1(c["path"].encode("utf-8")).hexdigest()[:16]
                      for c in result["clips"]}
                     | {hashlib.sha1(c["path"].encode("utf-8")).hexdigest()[:16]
                        for c in stem_dicts})
            dropped_tokens = 0
            if paths.tokens_dir().is_dir():
                for t in paths.tokens_dir().glob("*.npy"):
                    if t.stem.removesuffix("_stereo") not in valid:
                        t.unlink(missing_ok=True)
                        dropped_tokens += 1
            if pruned:
                progress(f"pruned {len(pruned)} stale stem clip folders")
            if dropped_tokens:
                progress(f"pruned {dropped_tokens} stale token caches")
            if stem_clips:
                progress(f"{len(stem_clips)} stem clips prepared as a separate "
                         f"stems dataset (train with Dataset: Marked stems)")
            with jobs_lock:
                state["jobs"][job_id]["status"] = "tokenizing"
            tok = tokenize_clips(progress=progress)
            new_tokens = tok.get("new", 0)
            if stem_dicts:
                stem_tok = tokenize_clips(clips_index_path=paths.stem_clips_index(),
                                          progress=progress)
                new_tokens += stem_tok.get("new", 0)
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done",
                    metadata={"clip_count": result.get("clip_count", 0),
                              "stem_clip_count": len(stem_clips),
                              "new": new_tokens,
                              "tokens_cached": len(list(paths.tokens_dir().glob("*.npy")))
                              if paths.tokens_dir().is_dir() else 0})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            with jobs_lock:
                state["prep_busy"] = False

    @app.post("/api/prepare")
    def start_prepare():
        if not manifest_path.exists():
            raise HTTPException(409, "No manifest yet — load a folder first")
        with jobs_lock:
            if state["prep_busy"]:
                raise HTTPException(409, "Prepare is already running")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "prepare",
                                     "log": []}
        threading.Thread(target=_run_prepare, args=(job_id,), daemon=True).start()
        return {"job_id": job_id}

    # ---- API: auto-captioning ---------------------------------------------------
    def _ensure_model_files(model_id: str, log_fn) -> int:
        """Download a model's files with per-file progress (resumable).

        Returns the total size on disk afterwards. Used before captioning so
        the UI shows real progress instead of a silent multi-minute stall
        (previously from_pretrained downloaded with no feedback at all).
        """
        from huggingface_hub import hf_hub_download
        root = _model_repo_dir(model_id)
        token = (state["settings"].get("hf_token") or "").strip() or None
        info = _hf_api(f"models/{model_id}", {})
        files = [s["rfilename"] for s in info.get("siblings", [])
                 if s.get("rfilename")
                 and not s["rfilename"].endswith((".gitattributes", "README.md"))]
        for i, fn in enumerate(files, 1):
            log_fn(f"downloading {model_id} — file {i}/{len(files)} ({fn})\u2026")
            hf_hub_download(model_id, fn, cache_dir=str(paths.hub_cache_dir()),
                            token=token)
        size = _dir_size(root) if root.is_dir() else 0
        log_fn(f"{model_id} ready on disk ({_human(size)})")
        return size

    def _prepare_caption_engine(engine: str, log_fn) -> str:
        """Make sure the caption engine's weights are on disk, logging progress."""
        if engine == "clap":
            mid = "laion/clap-htsat-fused"
            if _dir_size(_model_repo_dir(mid)) <= 0:
                log_fn("CLAP is not downloaded yet — downloading it now "
                       "(~620 MB, one-time)\u2026")
                _ensure_model_files(mid, log_fn)
            log_fn("engine: CLAP (laion/clap-htsat-fused) — fast phrase suggestions")
            return mid
        from .captioning import moss_engine_info
        info = moss_engine_info(engine)
        log_fn(f"engine: {info['model_id']} — free-form descriptive captions")
        if not info["installed"]:
            log_fn(f"downloading model weights ({info['size']}) — one-time\u2026")
            _ensure_model_files(info["model_id"], log_fn)
        return info["model_id"]

    def _run_auto_caption_one(job_id: str, index: int):
        from .captioning import suggest_caption
        log: list[str] = []

        def _lg(msg: str):
            log.append(msg)
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "captioning"
                state["cap_busy"] = True
            manifest = _load_manifest()
            if index < 0 or index >= len(manifest["tracks"]):
                raise ValueError("Track not found")
            track = manifest["tracks"][index]
            engine = state["settings"].get("caption_engine", "clap")
            _prepare_caption_engine(engine, _lg)
            _lg(f"captioning {track['relpath']}\u2026")
            result = suggest_caption(track["path"], engine=engine)
            if result["caption"]:
                track["caption"] = result["caption"]
            # persist suggested phrases as keyword tags (strings only)
            if result["tags"]:
                track["tags"] = [p for p, _ in result["tags"]]
            _save_manifest(manifest)
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done",
                    metadata={"caption": result["caption"],
                              "tags": [p for p, _ in result["tags"]],
                              "relpath": track["relpath"]})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            with jobs_lock:
                state["cap_busy"] = False

    @app.post("/api/tracks/{index}/auto-caption")
    def auto_caption_track(index: int):
        # job-based so the UI can show live progress — including the one-time
        # model download, which previously happened silently inside the request
        manifest = _load_manifest()
        if index < 0 or index >= len(manifest["tracks"]):
            raise HTTPException(404, "Track not found")
        with jobs_lock:
            if state.get("cap_busy"):
                raise HTTPException(409, "Another caption is already running — "
                                        "wait for it to finish")
            job_id = uuid.uuid4().hex[:8]
            state["jobs"][job_id] = {"status": "queued", "kind": "caption",
                                     "log": []}
        threading.Thread(target=_run_auto_caption_one, args=(job_id, index),
                         daemon=True).start()
        return {"job_id": job_id}

    def _run_auto_caption_all(job_id: str):
        from .captioning import suggest_caption
        log: list[str] = []

        def _lg(msg: str):
            # mirror the log into the job state so the UI can show it live
            # (previously it only existed locally and never surfaced)
            log.append(msg)
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "captions"
                state["cap_busy"] = True
            manifest = _load_manifest()
            targets = [t for t in manifest["tracks"]
                       if t.get("included", True)
                       and (not t.get("caption") or not t.get("tags"))]
            _lg(f"{len(targets)} track(s) missing captions/tags")
            engine = state["settings"].get("caption_engine", "clap")
            _prepare_caption_engine(engine, _lg)
            done = failed = 0
            for n, track in enumerate(targets, 1):
                try:
                    result = suggest_caption(track["path"], engine=engine)
                    if result["caption"]:
                        track["caption"] = result["caption"]
                    # persist suggested phrases as keyword tags (strings only)
                    if result["tags"]:
                        track["tags"] = [p for p, _ in result["tags"]]
                    done += 1
                    _lg(f"[{n}/{len(targets)}] {track['relpath']} -> {result['caption']}")
                    # live progress for the UI: fill each track's row as soon
                    # as its caption lands, instead of only at job end
                    with jobs_lock:
                        state["jobs"][job_id]["progress"] = {
                            "done": n, "total": len(targets),
                            "last": {"relpath": track["relpath"],
                                     "caption": result["caption"],
                                     "tags": [p for p, _ in result["tags"]]}}
                except Exception as e:
                    failed += 1
                    _lg(f"[{n}/{len(targets)}] ! {Path(track['relpath']).name}: {e}")
                    with jobs_lock:
                        state["jobs"][job_id]["progress"] = {
                            "done": n, "total": len(targets), "last": None}
                if n % 5 == 0 or n == len(targets):
                    _save_manifest(manifest)  # checkpoint progress
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata={"captioned": done, "failed": failed,
                                             "total": len(targets)})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            with jobs_lock:
                state["cap_busy"] = False

    @app.post("/api/auto-caption-all")
    def auto_caption_all():
        if not manifest_path.exists():
            raise HTTPException(409, "No manifest yet — load a folder first")
        with jobs_lock:
            if state.get("cap_busy"):
                raise HTTPException(409, "Auto-captioning is already running")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "caption",
                                     "log": []}
        threading.Thread(target=_run_auto_caption_all, args=(job_id,), daemon=True).start()
        return {"job_id": job_id}

    # ---- API: native folder picker ----------------------------------------------
    def _run_pick_folder(job_id: str, title: str = "Choose your music folder"):
        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "picking"
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            folder = filedialog.askdirectory(title=title)
            root.destroy()
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata={"folder": folder or None})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-300:])

    @app.post("/api/pick-folder")
    def pick_folder(title: str = "Choose your music folder"):
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "pick",
                                     "log": []}
        threading.Thread(target=_run_pick_folder, args=(job_id, title),
                         daemon=True).start()
        return {"job_id": job_id}

    # ---- API: track audio preview ----------------------------------------------
    @app.get("/api/preview/{index}")
    def preview_track(index: int):
        import mimetypes
        manifest = _load_manifest()
        if index < 0 or index >= len(manifest["tracks"]):
            raise HTTPException(404, "Track not found")
        path = Path(manifest["tracks"][index]["path"])
        if not path.exists():
            raise HTTPException(404, "File missing on disk — rescan the folder")
        media = mimetypes.guess_type(path.name)[0] or "audio/wav"
        return FileResponse(path, media_type=media)

    @app.patch("/api/tracks/{index}")
    def update_track(index: int, update: TrackUpdate):
        manifest = _load_manifest()
        if index < 0 or index >= len(manifest["tracks"]):
            raise HTTPException(404, "Track not found")
        track = manifest["tracks"][index]
        if update.caption is not None:
            track["caption"] = update.caption.strip() or None
            # keep tags in sync with the caption: a saved caption is re-mined
            # with the same NLP used for MOSS auto-captions, so hand-written
            # MOSS-style prose also yields structured hints (BPM, key, …).
            # an emptied caption leaves tags alone (documented behaviour).
            if track["caption"]:
                from .captioning import extract_tags_from_caption
                track["tags"] = extract_tags_from_caption(track["caption"])
        if update.tags is not None:
            track["tags"] = [t.strip() for t in update.tags if t.strip()]
        if update.included is not None:
            track["included"] = update.included
        _save_manifest(manifest)
        return {"ok": True, "tags": track.get("tags", [])}

    @app.post("/api/clear-library")
    def clear_library():
        """Remove every track from the manifest — a fresh start.

        Audio files on disk are untouched; re-scanning any folder brings them back.
        Prepared clips and token caches are left alone (they're keyed by source).
        """
        try:
            manifest = _load_manifest()
        except HTTPException:
            return {"ok": True, "removed": 0}
        removed = len(manifest.get("tracks", []))
        manifest["tracks"] = []
        manifest["library_root"] = ""  # a clear is a full reset — forget the old root too
        if removed or manifest_path.exists():
            _save_manifest(manifest)
        return {"ok": True, "removed": removed}

    @app.post("/api/clear-captions")
    def clear_captions():
        """Clear the caption of every track (tags are kept)."""
        manifest = _load_manifest()
        cleared = 0
        for track in manifest["tracks"]:
            if track.get("caption"):
                track["caption"] = None
                cleared += 1
        _save_manifest(manifest)
        return {"ok": True, "cleared": cleared}

    # ---- API: caption export / import ------------------------------------------
    @app.get("/api/captions/export")
    def captions_export():
        """Download every non-empty caption/tags as a portable JSON file.

        Entries are keyed by content hash (the same key the manifest uses to
        merge on rescan), with filename and relpath recorded for humans, so
        they can be re-applied after a library reset — or on another machine.
        """
        from datetime import datetime, timezone
        manifest = _load_manifest()
        entries = []
        for t in manifest.get("tracks", []):
            caption = (t.get("caption") or "").strip()
            tags = [x for x in (t.get("tags") or []) if str(x).strip()]
            if not caption and not tags:
                continue
            entries.append({
                "content_hash": t.get("content_hash"),
                "filename": Path(t["path"]).name,
                "relpath": t.get("relpath"),
                "caption": caption or None,
                "tags": tags,
            })
        payload = {
            "schema_version": 1,
            "kind": "mscbox-captions",
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "library_root": manifest.get("library_root") or "",
            "tracks": entries,
        }
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return JSONResponse(payload, headers={
            "Content-Disposition": f'attachment; filename="mscbox-captions-{stamp}.json"'
        })

    @app.post("/api/captions/import")
    def captions_import(payload: dict, overwrite: bool = False):
        """Re-apply a previously exported caption file onto the current library.

        Matches by content hash first (irrefutable), then falls back to an exact
        filename match when exactly one candidate exists. Tracks that already
        have a caption are left alone unless ``overwrite=true``.
        """
        if payload.get("kind") != "mscbox-captions":
            raise HTTPException(400, "Not an mscbox captions file")
        entries = payload.get("tracks") or []
        manifest = _load_manifest()
        by_hash: dict[str, list] = {}
        by_name: dict[str, list] = {}
        for t in manifest.get("tracks", []):
            h = t.get("content_hash")
            if h:
                by_hash.setdefault(h, []).append(t)
            try:
                by_name.setdefault(Path(t["path"]).name, []).append(t)
            except KeyError:
                pass
        matched = applied = 0
        unmatched: list[str] = []
        for e in entries:
            candidates = []
            h = e.get("content_hash")
            if h and h in by_hash:
                candidates = by_hash[h]
            else:
                fn = e.get("filename")
                if fn and len(by_name.get(fn, [])) == 1:
                    candidates = by_name[fn]
            if not candidates:
                unmatched.append(e.get("filename") or "?")
                continue
            matched += 1
            for t in candidates:
                cap = (e.get("caption") or "").strip()
                if cap and (overwrite or not (t.get("caption") or "").strip()):
                    t["caption"] = cap
                    applied += 1
                tags = [x for x in (e.get("tags") or []) if str(x).strip()]
                if tags and (overwrite or not t.get("tags")):
                    t["tags"] = tags
        _save_manifest(manifest)
        return {"ok": True, "matched": matched, "applied": applied,
                "unmatched": unmatched[:20], "unmatched_count": len(unmatched)}

    # ---- API: adapters -------------------------------------------------------
    @app.get("/api/adapters")
    def list_adapters():
        from .training import list_adapters as _list
        from . import acestep_train
        out = []
        for a in _list():
            a["engine"] = "musicgen"
            out.append(a)
        out.extend(acestep_train.list_acestep_adapters())
        return {"adapters": out}

    @app.delete("/api/adapters/{name}")
    def delete_adapter(name: str):
        import shutil
        d = paths.adapters_dir() / name
        if d.is_dir():
            shutil.rmtree(d)
            with jobs_lock:
                state["models_cached"].pop(name, None)
            return {"ok": True}
        ad = paths.acestep_adapters_dir() / name
        if ad.is_dir():
            shutil.rmtree(ad)
            return {"ok": True}
        raise HTTPException(404, "Unknown adapter")

    # ---- API: training --------------------------------------------------------
    def _run_train(job_id: str, req: TrainRequest):
        from .training import train_lora
        log: list[str] = []

        def progress(msg: str):
            log.append(msg)
            if len(log) > 500:
                del log[:100]
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-20:])

        cancel_ev = threading.Event()
        state["cancel_events"][job_id] = cancel_ev  # lets /api/jobs/{id}/cancel stop training
        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "training"
                state["train_busy"] = True
            base = req.base_model or state["settings"].get("base_model", "small")
            meta = train_lora(
                name=req.name, steps=req.steps, lr=req.lr,
                rank=req.rank, batch_size=req.batch_size,
                clips_index_path=(paths.stem_clips_index()
                                  if req.dataset == "stems" else None),
                base_model=base, progress=progress,
                should_stop=lambda: cancel_ev.is_set())
            if meta.get("cancelled"):
                with jobs_lock:
                    state["jobs"][job_id].update(status="cancelled")
            else:
                with jobs_lock:
                    state["jobs"][job_id].update(status="done", metadata=meta,
                                                 adapter_name=req.name)
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            state["cancel_events"].pop(job_id, None)
            with jobs_lock:
                state["train_busy"] = False

    # ---- API: ACE-Step training (full-track LoRA/LoKr via the engine server) ---
    def _run_acestep_train(job_id: str, req: AceStepTrainRequest):
        from . import acestep_train
        cancel_ev = threading.Event()
        state["cancel_events"][job_id] = cancel_ev
        try:
            with jobs_lock:
                state["jobs"][job_id].update(status="training", log=[])
                state["train_busy"] = True

            def job_log(msg: str):
                with jobs_lock:
                    lg = list(state["jobs"][job_id].get("log") or [])
                    lg.append(msg)
                    state["jobs"][job_id]["log"] = lg[-20:]

            st = acestep.status(state["settings"], state.get("acestep_proc"),
                                state.get("acestep_port"))
            if not st["installed"]:
                raise acestep.AceStepError(
                    "ACE-Step engine is not installed — open Settings → Engines "
                    "and install it first")
            root = acestep.engine_dir(state["settings"])
            if not st["server_running"]:
                job_log("starting ACE-Step server (first model load can take a minute)…")
                proc, port = acestep.start_server(root, log=job_log)
                state["acestep_proc"], state["acestep_port"] = proc, port
            else:
                port = st.get("port") or acestep.API_PORT

            if req.dataset == "stems":
                from .prepare import marked_stem_tracks
                tracks = marked_stem_tracks(paths.stems_dir(),
                                            _load_manifest().get("tracks", []))
            else:
                tracks = _load_manifest().get("tracks", [])
            meta = acestep_train.run_acestep_training(
                name=req.name, method=req.method, port=port, tracks=tracks,
                epochs=req.epochs, lr=req.lr, batch_size=req.batch_size,
                rank=req.rank, alpha=req.alpha, dropout=req.dropout,
                use_fp8=req.use_fp8, lokr_factor=req.lokr_factor,
                lokr_decompose_both=req.lokr_decompose_both,
                lokr_use_tucker=req.lokr_use_tucker,
                lokr_use_scalar=req.lokr_use_scalar,
                lokr_weight_decompose=req.lokr_weight_decompose,
                gradient_accumulation=req.gradient_accumulation,
                seed=req.seed,
                gradient_checkpointing=req.gradient_checkpointing,
                save_every=req.save_every, engine_root=root,
                progress=job_log,
                should_stop=lambda: cancel_ev.is_set())
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata=meta, engine="acestep",
                    adapter_name=req.name)
        except acestep_train.Stopped:
            with jobs_lock:
                state["jobs"][job_id].update(status="cancelled")
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            state["cancel_events"].pop(job_id, None)
            with jobs_lock:
                state["train_busy"] = False

    @app.post("/api/acestep/train")
    def start_acestep_train(req: AceStepTrainRequest):
        tracks = _load_manifest().get("tracks", [])
        if req.dataset == "stems":
            from .prepare import marked_stem_tracks
            if not marked_stem_tracks(paths.stems_dir(), tracks):
                raise HTTPException(
                    409, "No stems marked for training — mark some on the "
                         "Stems tab first (click a stem chip)")
        else:
            n_inc = sum(1 for t in tracks if t.get("included", True) and t.get("path"))
            if n_inc < 1:
                raise HTTPException(409, "No included tracks in the library — scan a folder first")
        with jobs_lock:
            if state["train_busy"]:
                raise HTTPException(409, "Another training run is already in progress")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "acestep-train",
                                     "adapter_name": req.name, "engine": "acestep",
                                     "log": []}
        threading.Thread(target=_run_acestep_train, args=(job_id, req),
                         daemon=True).start()
        return {"job_id": job_id}

    @app.post("/api/train")
    def start_train(req: TrainRequest):
        clips_index = (paths.stem_clips_index() if req.dataset == "stems"
                       else paths.clips_index())
        if not clips_index.exists():
            raise HTTPException(
                409, "No stem clips prepared — mark stems on the Stems tab and run "
                     "Prepare & tokenize first" if req.dataset == "stems"
                else "No prepared clips yet — prepare the library first")
        with jobs_lock:
            if state["train_busy"]:
                raise HTTPException(409, "Another training run is already in progress")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "train",
                                     "adapter_name": req.name, "log": []}
        threading.Thread(target=_run_train, args=(job_id, req), daemon=True).start()
        return {"job_id": job_id}

    # ---- API: generation ---------------------------------------------------
    def _get_model(adapter: str | None = None, base: str | None = None,
                   progress=None):
        if adapter and not (paths.adapters_dir() / adapter / "lora.pt").exists():
            raise HTTPException(404, f"Unknown adapter '{adapter}'")
        key = f"{adapter or 'base'}|{base or ''}"
        model = state["models_cached"].get(key)
        if model is None:
            from .training import get_model_with_adapter
            model = get_model_with_adapter(adapter, base, progress=progress)
            state["models_cached"][key] = model
        return model

    def _slugify(text: str, maxlen: int = 60) -> str:
        s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
        return s[:maxlen].rstrip("-") or "generation"

    # ---- generation via the ACE-Step engine (alternative to MusicGen) ---------
    def _run_acestep_job(job_id: str, req: GenerateRequest):
        cancel_ev: threading.Event = state["cancel_events"][job_id]
        try:
            with jobs_lock:
                state["jobs"][job_id].update(status="generating", log=[],
                                             engine="acestep", adapter=req.adapter)
            st = acestep.status(state["settings"], state.get("acestep_proc"),
                                state.get("acestep_port"))
            if not st["installed"]:
                raise acestep.AceStepError(
                    "ACE-Step engine is not installed — open Settings → Engines "
                    "and install it first")
            root = acestep.engine_dir(state["settings"])

            def job_log(msg: str):
                with jobs_lock:
                    lg = list(state["jobs"][job_id].get("log") or [])
                    lg.append(msg)
                    state["jobs"][job_id]["log"] = lg[-20:]

            if not st["server_running"]:
                job_log("starting ACE-Step server (first model load can take a minute)…")
                proc, port = acestep.start_server(root, log=job_log)
                state["acestep_proc"], state["acestep_port"] = proc, port
            else:
                port = st.get("port") or acestep.API_PORT

            # make sure the server has exactly the requested adapter loaded.
            # Engine state can get wedged (e.g. a decoder left PEFT-wrapped by
            # a training run) so unload/load may fail — a full server restart
            # is the last-resort recovery, then retry once.
            def restart_engine(reason: str) -> int:
                job_log(f"{reason} — restarting the ACE-Step server…")
                acestep.stop_server(state.get("acestep_proc"))
                acestep.kill_port(port)
                time.sleep(2.0)
                state["acestep_proc"], state["acestep_port"] = None, None
                proc2, port2 = acestep.start_server(root, log=job_log)
                state["acestep_proc"], state["acestep_port"] = proc2, port2
                p = port2 or acestep.API_PORT
                acestep.ensure_model_ready(p, log=job_log)
                return p

            if req.adapter:
                from . import acestep_train
                apath = acestep_train.adapter_path(req.adapter)
                if apath is None:
                    raise acestep.AceStepError(
                        f"Unknown ACE-Step adapter '{req.adapter}'")
                try:
                    ls = acestep.lora_status(port)
                except acestep.AceStepError:
                    ls = {}
                loaded_now = str(ls.get("active_adapter") or "")
                already_active = bool(ls.get("lora_loaded")) and loaded_now == req.adapter
                if not already_active:
                    job_log(f"loading adapter “{req.adapter}”…")
                    if ls.get("lora_loaded"):
                        try:
                            acestep.lora_unload(port)
                        except acestep.AceStepError as exc:
                            port = restart_engine(f"adapter unload failed ({exc})")
                    try:
                        acestep.lora_load(port, str(apath))
                    except acestep.AceStepError as exc:
                        port = restart_engine(f"adapter load failed ({exc})")
                        acestep.lora_load(port, str(apath))
                    if req.adapter_scale is not None:
                        try:
                            acestep.lora_scale(port, req.adapter_scale)
                        except acestep.AceStepError:
                            job_log("warning: could not apply adapter scale — continuing")
            else:
                try:
                    ls = acestep.lora_status(port)
                except acestep.AceStepError:
                    ls = {}
                if ls.get("lora_loaded"):
                    job_log("unloading adapter — generating with the base model…")
                    try:
                        acestep.lora_unload(port)
                    except acestep.AceStepError:
                        port = restart_engine("adapter unload failed")

            used_seed = (req.seed if req.seed is not None
                         else int.from_bytes(uuid.uuid4().bytes[:4], "big"))
            with jobs_lock:
                state["jobs"][job_id]["seed"] = used_seed

            payload: dict = {
                "prompt": req.prompt,
                "audio_duration": int(max(10.0, min(req.duration_s, 600.0))),
                "inference_steps": req.steps or 8,
                "guidance_scale": req.cfg_coef,
                "audio_format": "wav",
            }
            if req.seed is not None:
                payload["use_random_seed"] = False
                payload["seed"] = req.seed
            else:
                payload["use_random_seed"] = True
            if req.bpm:
                payload["bpm"] = int(req.bpm)
            if req.key:
                payload["key_scale"] = req.key.strip()
            if req.lyrics:
                payload["lyrics"] = req.lyrics

            job_log("submitting generation task to ACE-Step…")
            task_id = acestep.release_task(port, payload)
            t0 = time.time()
            result = None
            while time.time() - t0 < 1800:  # 30-minute hard stop
                if cancel_ev.is_set():
                    raise JobCancelled()
                qr = acestep.query_result(port, task_id)
                if qr:
                    qs = qr.get("status")
                    if qs == 1:  # succeeded
                        result = qr
                        break
                    if qs == 2:  # failed
                        raise acestep.AceStepError(
                            "ACE-Step reported a generation failure — check the "
                            "prompt/lyrics and try again")
                    job_log(f"generating… ({int(time.time() - t0)}s)")
                time.sleep(2.0)
            if result is None:
                raise acestep.AceStepError(
                    "ACE-Step did not finish within 30 minutes — stop the job "
                    "and try a shorter duration")
            raw = result.get("result")
            try:
                items = json.loads(raw) if isinstance(raw, str) else (raw or [])
            except json.JSONDecodeError:
                items = []
            if not items:
                raise acestep.AceStepError("ACE-Step returned no audio")
            item = items[0]
            metas = item.get("metas") or {}
            # seed_value is a comma-separated string; use its first entry
            seed_str = str(item.get("seed_value") or used_seed).split(",")[0].strip()
            server_seed = int(seed_str) if seed_str.isdigit() else used_seed
            name = f"{_slugify(req.prompt)}-acestep-s{server_seed}.wav"
            stem, n = Path(name).with_suffix(""), 2
            while (output_dir / name).exists():
                name = f"{stem}-{n}.wav"
                n += 1
            out_path = output_dir / name
            job_log("downloading audio…")
            acestep.download_audio(port, item["file"], out_path)

            meta = {
                "prompt": req.prompt, "adapter": req.adapter, "engine": "ace-step",
                "duration_s": round(float(metas.get("duration") or req.duration_s)),
                "cfg_coef": req.cfg_coef, "steps": payload["inference_steps"],
                "bpm": req.bpm, "key": req.key, "lyrics": req.lyrics,
                "seed": server_seed, "file_name": name,
                "elapsed_s": round(time.time() - t0, 1),
                "created_at": time.time(),
            }
            try:
                (output_dir / f"{out_path.stem}.json").write_text(
                    json.dumps(meta, indent=2), encoding="utf-8")
            except OSError:
                pass
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", wav_url=f"/files/{out_path.name}",
                    file_name=name, engine="acestep",
                    elapsed_s=meta["elapsed_s"], finished_at=time.time(),
                    duration_s=meta["duration_s"])
            state["cancel_events"].pop(job_id, None)
        except JobCancelled:
            with jobs_lock:
                state["jobs"][job_id].update(status="cancelled")
            state["cancel_events"].pop(job_id, None)
        except Exception as e:
            state["cancel_events"].pop(job_id, None)
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    def _run_job(job_id: str, req: GenerateRequest):
        if req.engine == "acestep":
            _run_acestep_job(job_id, req)
            return
        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "generating"
                state["jobs"][job_id]["log"] = []
            cancel_ev: threading.Event = state["cancel_events"][job_id]
            if cancel_ev.is_set():
                raise JobCancelled()
            base_pref = req.base_model or state["settings"].get("base_model", "small")

            def job_log(msg: str):
                # surface first-time base-model downloads in the UI log instead of
                # letting the job look silently hung while gigabytes stream in
                with jobs_lock:
                    lg = list(state["jobs"][job_id].get("log") or [])
                    lg.append(msg)
                    state["jobs"][job_id]["log"] = lg[-20:]
            model = _get_model(req.adapter, base_pref, progress=job_log)
            # audiocraft samples from the global RNG, so seeding torch makes
            # runs reproducible: same seed + prompt ≈ same clip (prefix-stable
            # when extending a duration).
            used_seed = req.seed if req.seed is not None else int.from_bytes(
                uuid.uuid4().bytes[:4], "big")
            import torch
            torch.manual_seed(used_seed)
            if torch.cuda.is_available():
                torch.cuda.manual_seed_all(used_seed)
            with jobs_lock:
                state["jobs"][job_id]["seed"] = used_seed

            extend_src = None
            trim_samples = 0
            if req.extend_from:
                # audio-continuation mode: continue from the tail of an existing clip
                src_path = (output_dir / Path(req.extend_from).name)
                if not src_path.exists():
                    raise HTTPException(404, f"Source clip '{req.extend_from}' not found")
                import soundfile as _sf
                src_audio, src_sr = _sf.read(str(src_path), dtype="float32", always_2d=True)
                extend_src = torch.from_numpy(src_audio.T)  # [C, T] at src_sr
                # the model's context window is ~30 s — feed it only the tail;
                # leave a small margin under max_duration for safety
                ctx_s = min(extend_src.shape[-1] / src_sr, model.max_duration - 2.0)
                keep = int(ctx_s * src_sr)
                extend_src = extend_src[:, -keep:]
                with jobs_lock:
                    state["jobs"][job_id]["extends"] = src_path.name
                # duration for continuation = context + requested extra audio;
                # audiocraft returns the (re-decoded) prompt at the head, so we trim it after
                total_s = int(ctx_s) + int(req.duration_s)
                model.set_generation_params(
                    duration=total_s, temperature=req.temperature,
                    cfg_coef=max(req.cfg_coef, 1.0))
                # exact frame count of the trimmed context for trimming later
                with torch.no_grad():
                    tok, _ = model.compression_model.encode(
                        extend_src.to(model.device)[None])  # [1, K, T']
                trim_samples = int(round(tok.shape[-1] / model.frame_rate * model.sample_rate))
            else:
                model.set_generation_params(
                    duration=int(req.duration_s), temperature=req.temperature,
                    cfg_coef=req.cfg_coef)

            # audiocraft calls this with (generated_tokens, total_tokens) —
            # throttle to ~1 log line every 2s so long generations stay watchable
            last_log = [0.0]

            def progress(gen: int, total: int):
                if cancel_ev.is_set():
                    raise JobCancelled()
                now = time.time()
                if now - last_log[0] < 2.0 and gen < total:
                    return
                last_log[0] = now
                pct = round(100 * min(gen / max(total, 1), 1.0))
                with jobs_lock:
                    state["jobs"][job_id]["log"] = [f"generating {pct}%"]

            model.set_custom_progress_callback(progress)
            t0 = time.time()
            # progress=True makes audiocraft invoke our callback during the
            # sampling loop — that drives the % log AND gives us an interrupt point
            if extend_src is not None:
                wavs = model.generate_continuation(
                    extend_src.to(model.device), src_sr,
                    descriptions=[req.prompt or None], progress=True)
            else:
                wavs = model.generate([req.prompt], progress=True)
            import soundfile as sf
            if extend_src is not None:
                base_stem = Path(req.extend_from).stem
                name = f"{base_stem}-ext-s{used_seed}.wav"
            else:
                name = f"{_slugify(req.prompt)}-{_slugify(req.adapter or 'base')}-s{used_seed}.wav"
            # don't silently overwrite an earlier render with identical settings
            stem, n = Path(name).with_suffix(""), 2
            while (output_dir / name).exists():
                name = f"{stem}-{n}.wav"
                n += 1
            out_path = output_dir / name
            audio = wavs[0].cpu().numpy()  # (channels, samples)
            if trim_samples and audio.shape[-1] > trim_samples:
                audio = audio[..., trim_samples:]  # drop the re-decoded prompt head
            sf.write(out_path, audio.T, model.sample_rate)
            # sidecar metadata so settings can be reloaded from disk later
            meta = {
                "prompt": req.prompt, "adapter": req.adapter,
                "duration_s": int(req.duration_s),
                "temperature": req.temperature, "cfg_coef": req.cfg_coef,
                "seed": used_seed, "file_name": name,
                "elapsed_s": round(time.time() - t0, 1),
                "created_at": time.time(),
            }
            if extend_src is not None:
                meta["extends"] = Path(req.extend_from).name
                meta["base_model"] = base_pref
            try:
                (output_dir / f"{out_path.stem}.json").write_text(
                    json.dumps(meta, indent=2), encoding="utf-8")
            except OSError:
                pass  # metadata is a nice-to-have; never fail the job over it
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", wav_url=f"/files/{out_path.name}",
                    file_name=name,
                    elapsed_s=round(time.time() - t0, 1),
                    finished_at=time.time(), duration_s=req.duration_s)
            state["cancel_events"].pop(job_id, None)
        except JobCancelled:
            with jobs_lock:
                state["jobs"][job_id].update(status="cancelled")
            state["cancel_events"].pop(job_id, None)
        except Exception as e:  # surface errors in the UI instead of dying silently
            state["cancel_events"].pop(job_id, None)
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    @app.post("/api/generate")
    def generate(req: GenerateRequest):
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "prompt": req.prompt,
                                     "adapter": None if req.engine == "acestep"
                                     else req.adapter,
                                     "engine": req.engine, "log": []}
        state["cancel_events"][job_id] = threading.Event()
        threading.Thread(target=_run_job, args=(job_id, req), daemon=True).start()
        return {"job_id": job_id}

    @app.get("/api/settings")
    def get_settings():
        return dict(state["settings"])

    @app.get("/api/caption-engines")
    def caption_engines():
        """Available captioning backends and whether their weights are local."""
        from .captioning import MOSS_ENGINES, moss_engine_info
        clap_root = _model_repo_dir("laion/clap-htsat-fused")
        engines = [
            {"id": "clap", "name": "CLAP (fast)",
             "installed": clap_root.is_dir() and _dir_size(clap_root) > 0,
             "description": "laion/clap-htsat-fused \u2014 scores a fixed phrase vocabulary; instant, no download."},
        ]
        names = {"moss": "MOSS-Audio-4B", "moss-8b": "MOSS-Audio-8B"}
        for eid, (model_id, size) in MOSS_ENGINES.items():
            info = moss_engine_info(eid)
            engines.append(
                {"id": eid, "name": f"{names.get(eid, eid)} (descriptive)",
                 "installed": info["installed"], "model_id": model_id,
                 "description": (f"OpenMOSS-Team \u2014 writes free-form descriptions; {size} "
                                 f"download on first use, slower per track.")})
        return {"engines": engines}

    # ---- API: downloaded models (list / delete) ---------------------------------
    # The models mscbox knows about, wherever they live (default HF cache or a
    # user-configured models folder). Deleting removes that model's cache dir
    # and evicts any in-memory copy; it re-downloads on next use.
    KNOWN_MODELS = (
        {"key": "musicgen-small", "model_id": "facebook/musicgen-small",
         "label": "musicgen-small",
         "desc": "Base model — fast generation & training (~0.6 GB)"},
        {"key": "musicgen-medium", "model_id": "facebook/musicgen-medium",
         "label": "musicgen-medium",
         "desc": "Base model — better long-form coherence (~3.2 GB)"},
        {"key": "musicgen-large", "model_id": "facebook/musicgen-large",
         "label": "musicgen-large",
         "desc": "Base model — highest quality, slowest (~6.5 GB)"},
        {"key": "musicgen-stereo-large", "model_id": "facebook/musicgen-stereo-large",
         "label": "musicgen-stereo-large",
         "desc": "Base model — true stereo output, slowest (~6.7 GB)"},
        {"key": "clap", "model_id": "laion/clap-htsat-fused",
         "label": "CLAP",
         "desc": "Caption engine — fast phrase suggestions (~2 GB)"},
        {"key": "moss-4b", "model_id": "OpenMOSS-Team/MOSS-Audio-4B-Instruct",
         "label": "MOSS-Audio-4B",
         "desc": "Caption engine — descriptive captions (~10 GB)"},
        {"key": "moss-8b", "model_id": "OpenMOSS-Team/MOSS-Audio-8B-Instruct",
         "label": "MOSS-Audio-8B",
         "desc": "Caption engine — highest quality, large GPU (~16 GB)"},
    )

    def _model_repo_dir(model_id: str) -> Path:
        return paths.hub_cache_dir() / ("models--" + model_id.replace("/", "--"))

    def _dir_size(root: Path) -> int:
        """Total bytes under a model cache dir.

        We scan the whole repo dir, not just blobs/ — some caches hold real
        files directly under snapshots/ with empty blobs/.
        """
        total = 0
        scan = root
        for f in scan.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                continue
        return total

    @app.get("/api/models")
    def list_models():
        out = []
        known_roots = set()
        for m in KNOWN_MODELS:
            root = _model_repo_dir(m["model_id"])
            known_roots.add(root.name)
            size = _dir_size(root) if root.is_dir() else 0
            out.append({**m, "installed": size > 0, "size_bytes": size})
        # extras: only models mscbox itself downloaded via Discover (tracked in
        # settings). Dependency models that transformers pulls in silently
        # (encodec, CLIP-ViT, t5, …) live in the same cache but stay hidden —
        # they were never the user's choice to manage.
        tracked = set(state["settings"].get("hf_downloads") or [])
        hub = paths.hub_cache_dir()
        if hub.is_dir():
            for d in sorted(hub.glob("models--*")):
                if d.name in known_roots:
                    continue
                mid = d.name[len("models--"):].replace("--", "/", 1)
                if mid not in tracked:
                    continue
                size = _dir_size(d)
                if size <= 0:
                    continue
                out.append({"key": d.name, "model_id": mid, "label": mid,
                            "desc": "downloaded via Discover",
                            "installed": True, "size_bytes": size, "extra": True})
        return {"models": out, "cache_dir": str(paths.hub_cache_dir())}

    @app.delete("/api/models/{key}")
    def delete_model(key: str):
        m = next((x for x in KNOWN_MODELS if x["key"] == key), None)
        extra_mid = None
        if m is not None:
            root = _model_repo_dir(m["model_id"])
            label = m["label"]
        elif re.fullmatch(r"models--[\w.\-]+(--[\w.\-]+)+", key) \
                and (paths.hub_cache_dir() / key).is_dir():
            # arbitrary model downloaded via Discover — key is its cache dir name
            root = paths.hub_cache_dir() / key
            extra_mid = key[len("models--"):].replace("--", "/", 1)
            label = extra_mid
        else:
            raise HTTPException(404, "Unknown model")
        if not root.is_dir():
            raise HTTPException(404, f"{label} is not downloaded")
        with jobs_lock:
            active = [j for j in state["jobs"].values()
                      if j.get("status") in ("queued", "picking", "preparing",
                                             "training", "generating", "captioning",
                                             "downloading", "moving")]
            if active:
                raise HTTPException(
                    409, "A job is still running — stop or wait for it before deleting models")
        import shutil
        freed = _dir_size(root)
        try:
            shutil.rmtree(root)
        except OSError as e:
            raise HTTPException(500, f"could not delete {root}: {e}")
        # evict in-memory copies so the next use reloads (or re-downloads)
        with jobs_lock:
            for k in [k for k in state["models_cached"]
                      if (m or {}).get("model_id", "\0") in k]:
                state["models_cached"].pop(k, None)
            # forget Discover tracking for deleted extras
            if extra_mid is not None:
                dl = state["settings"].get("hf_downloads") or []
                if extra_mid in dl:
                    dl.remove(extra_mid)
                    state["settings"]["hf_downloads"] = dl
                    settings_path.write_text(
                        json.dumps(state["settings"], indent=2), encoding="utf-8")
        from . import captioning
        if m is not None:
            if key == "clap":
                captioning.unload(clap=True)
            elif key in ("moss-4b", "moss-8b"):
                captioning.unload(moss_model_id=m["model_id"])
        return {"ok": True, "freed_bytes": freed}

    # ---- API: move the whole models folder ------------------------------------
    def _run_move_models(job_id: str, target: Path):
        import shutil

        def _lg(msg: str):
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(
                    (state["jobs"][job_id].get("log") or [])[-15:] + [msg])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "moving"
            src = paths.hub_cache_dir()
            dirs = sorted(src.glob("models--*")) if src.is_dir() else []
            if target.resolve() == src.resolve():
                raise ValueError("that is already the models folder")
            target.mkdir(parents=True, exist_ok=True)
            for i, d in enumerate(dirs, 1):
                dest = target / d.name
                if dest.exists():
                    shutil.rmtree(dest)
                size = _dir_size(d)
                _lg(f"[{i}/{len(dirs)}] moving {d.name[len('models--'):]} ({_human(size)})\u2026")
                shutil.move(str(d), str(dest))  # same drive = rename; cross-drive = copy+delete
                _lg(f"[{i}/{len(dirs)}] moved {d.name[len('models--'):]}")
            state["settings"]["model_dir"] = str(target)
            settings_path.write_text(
                json.dumps(state["settings"], indent=2), encoding="utf-8")
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done",
                    metadata={"moved": len(dirs), "target": str(target)})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    @app.post("/api/models/move")
    def move_models(req: MoveModelsRequest):
        target = Path(req.target.strip()).expanduser()
        if not str(target):
            raise HTTPException(422, "target folder is required")
        with jobs_lock:
            active = [j for j in state["jobs"].values()
                      if j.get("status") in ("queued", "picking", "preparing",
                                             "training", "generating", "captioning",
                                             "downloading", "installing")]
            if active:
                raise HTTPException(
                    409, "A job is still running — stop or wait before moving models")
            job_id = uuid.uuid4().hex[:8]
            state["jobs"][job_id] = {"status": "queued", "kind": "move",
                                     "log": []}
        threading.Thread(target=_run_move_models, args=(job_id, target),
                         daemon=True).start()
        return {"job_id": job_id}

    # ---- API: ACE-Step engine (alternative generation engine) -----------------
    @app.get("/api/engines/acestep/status")
    def acestep_status():
        return acestep.status(state["settings"], state.get("acestep_proc"),
                              state.get("acestep_port"))

    def _run_acestep_install(job_id: str):
        def log(msg: str):
            with jobs_lock:
                job = state["jobs"].get(job_id)
                if job is None:
                    return
                lg = list(job.get("log") or [])
                lg.append(msg)
                job["log"] = lg[-20:]
        try:
            root = acestep.engine_dir(state["settings"])
            acestep.install(root, log)
            with jobs_lock:
                state["jobs"][job_id].update(status="done")
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            with jobs_lock:
                state["cancel_events"].pop(job_id, None)

    @app.post("/api/engines/acestep/install")
    def acestep_install():
        st = acestep.status(state["settings"], state.get("acestep_proc"))
        if st["installed"] and st["models_downloaded"]:
            raise HTTPException(409, "ACE-Step engine is already installed")
        with jobs_lock:
            active = [j for j in state["jobs"].values()
                      if j.get("kind") == "acestep-install"
                      and j.get("status") not in ("done", "error", "cancelled")]
            if active:
                raise HTTPException(409, "An ACE-Step install is already running")
            job_id = uuid.uuid4().hex[:8]
            state["jobs"][job_id] = {"status": "installing",
                                     "kind": "acestep-install", "log": []}
            state["cancel_events"][job_id] = threading.Event()
        threading.Thread(target=_run_acestep_install, args=(job_id,),
                         daemon=True).start()
        return {"job_id": job_id}

    @app.post("/api/engines/acestep/server")
    def acestep_server(req: AceStepServerRequest):
        st = acestep.status(state["settings"], state.get("acestep_proc"),
                            state.get("acestep_port"))
        if req.action == "start":
            if not st["installed"]:
                raise HTTPException(409, "ACE-Step engine is not installed yet")
            if st["server_running"]:
                return st
            try:
                proc, port = acestep.start_server(acestep.engine_dir(state["settings"]))
                state["acestep_proc"], state["acestep_port"] = proc, port
            except acestep.AceStepError as e:
                raise HTTPException(500, str(e))
            return acestep.status(state["settings"], state.get("acestep_proc"),
                                  state.get("acestep_port"))
        acestep.stop_server(state.get("acestep_proc"))
        state["acestep_proc"], state["acestep_port"] = None, None
        return acestep.status(state["settings"], None)

    @app.on_event("shutdown")
    def _stop_acestep_on_shutdown():
        acestep.stop_server(state.get("acestep_proc"))

    # ---- API: Hugging Face search + download --------------------------------
    HF_MODEL_ID_RE = re.compile(r"^[\w.\-]{1,96}/[\w.\-]{1,96}$")

    def _hf_api(path: str, params: dict):
        url = "https://huggingface.co/api/" + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": "mscbox"})
        token = (state["settings"].get("hf_token") or "").strip()
        if token:
            req.add_header("Authorization", "Bearer " + token)
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))

    def _human(n: int) -> str:
        gb = n / 1e9
        return f"{gb:.1f} GB" if gb >= 1 else f"{max(1, round(n / 1e6))} MB"

    def _remote_size(model_id: str) -> int:
        try:
            d = _hf_api(f"models/{model_id}", {"blobs": "true"})
            return sum(s.get("size") or 0 for s in d.get("siblings", []))
        except Exception:
            return 0

    @app.get("/api/hf/search")
    def hf_search(q: str = "", limit: int = 20):
        """Search Hugging Face for text-to-audio models (proxied, token stays server-side)."""
        limit = max(1, min(limit, 50))
        params = {"pipeline_tag": "text-to-audio", "sort": "downloads", "limit": limit}
        if q.strip():
            params["search"] = q.strip()
        try:
            results = _hf_api("models", params)
        except Exception as e:
            raise HTTPException(502, f"Hugging Face search failed: {e}")
        if not isinstance(results, list):
            raise HTTPException(502, "Unexpected response from Hugging Face")
        out = []
        for m in results[:limit]:
            mid = m.get("id", "")
            if not HF_MODEL_ID_RE.match(mid):
                continue
            root = _model_repo_dir(mid)
            local = _dir_size(root) if root.is_dir() else 0
            out.append({"id": mid, "downloads": m.get("downloads", 0),
                        "likes": m.get("likes", 0), "gated": bool(m.get("gated")),
                        "last_modified": m.get("lastModified"),
                        "installed": local > 0, "size_bytes": local})
        # fill in remote sizes for models not downloaded locally (best effort)
        missing = [m for m in out if not m["installed"]][:12]
        if missing:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(12, len(missing))) as ex:
                sizes = list(ex.map(lambda m: _remote_size(m["id"]), missing))
            for m, sz in zip(missing, sizes):
                m["remote_size_bytes"] = sz
        return {"models": out,
                "token_set": bool((state["settings"].get("hf_token") or "").strip())}

    def _track_hf_download(model_id: str):
        """Remember that mscbox (not another tool) downloaded this model, so the
        model manager lists it as a manageable extra instead of hiding it."""
        with jobs_lock:
            dl = state["settings"].get("hf_downloads") or []
            if model_id not in dl:
                dl.append(model_id)
                state["settings"]["hf_downloads"] = dl
                settings_path.write_text(
                    json.dumps(state["settings"], indent=2), encoding="utf-8")

    def _run_hf_download(job_id: str, model_id: str):
        from huggingface_hub import hf_hub_download
        root = _model_repo_dir(model_id)
        stop = state["cancel_events"].get(job_id)
        token = (state["settings"].get("hf_token") or "").strip() or None
        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "downloading"
            info = _hf_api(f"models/{model_id}", {})
            files = [s["rfilename"] for s in info.get("siblings", [])
                     if s.get("rfilename") and not s["rfilename"].endswith((".gitattributes", "README.md"))]
            if not files:
                raise ValueError(f"no downloadable files listed for {model_id}")
            for i, fn in enumerate(files):
                if stop is not None and stop.is_set():
                    raise JobCancelled()
                hf_hub_download(model_id, fn, cache_dir=str(paths.hub_cache_dir()),
                                token=token)
                size = _dir_size(root) if root.is_dir() else 0
                with jobs_lock:
                    state["jobs"][job_id]["log"] = [
                        f"{model_id}: file {i + 1}/{len(files)} — {_human(size)} downloaded"]
            size = _dir_size(root) if root.is_dir() else 0
            _track_hf_download(model_id)
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata={"size_bytes": size, "model_id": model_id})
        except JobCancelled:
            _track_hf_download(model_id)  # partial files are kept & resumable
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", metadata={"cancelled": True, "model_id": model_id,
                                             "note": "stopped early — cached files kept; "
                                                     "downloading again resumes where it left off"})
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])
        finally:
            with jobs_lock:
                state["cancel_events"].pop(job_id, None)

    @app.post("/api/hf/download")
    def hf_download(req: HfDownloadRequest):
        mid = req.model_id.strip()
        if not HF_MODEL_ID_RE.match(mid):
            raise HTTPException(400, f"Invalid model id: {mid}")
        root = _model_repo_dir(mid)
        if root.is_dir() and _dir_size(root) > 0:
            raise HTTPException(409, f"{mid} is already downloaded")
        with jobs_lock:
            active = [j for j in state["jobs"].values()
                      if j.get("kind") == "download"
                      and j.get("status") not in ("done", "error")]
            if active:
                raise HTTPException(409, "Another download is already running")
            job_id = uuid.uuid4().hex[:8]
            state["jobs"][job_id] = {"status": "queued", "kind": "download",
                                     "model_id": mid, "log": []}
            state["cancel_events"][job_id] = threading.Event()
        threading.Thread(target=_run_hf_download, args=(job_id, mid), daemon=True).start()
        return {"job_id": job_id}

    @app.post("/api/settings")
    def update_settings(upd: SettingsUpdate):
        if upd.caption_engine is not None:
            from .captioning import MOSS_ENGINES
            if upd.caption_engine != "clap" and upd.caption_engine not in MOSS_ENGINES:
                raise HTTPException(
                    422, f"caption_engine must be 'clap' or one of {sorted(MOSS_ENGINES)}")
            state["settings"]["caption_engine"] = upd.caption_engine
        if upd.base_model is not None:
            from .training import BASE_MODELS, resolve_base_model
            resolved = resolve_base_model(upd.base_model)
            state["settings"]["base_model"] = (
                next((k for k, v in BASE_MODELS.items() if v == resolved), resolved))
        if upd.model_dir is not None:
            state["settings"]["model_dir"] = upd.model_dir.strip()
        if upd.hf_token is not None:
            state["settings"]["hf_token"] = upd.hf_token.strip()
        if upd.acestep_dir is not None:
            state["settings"]["acestep_dir"] = upd.acestep_dir.strip()
            state["acestep_proc"] = None  # folder may have moved; restart on demand
        if upd.sep_model is not None:
            from .stems import SPLIT_MODELS, FISSION_MODELS
            if upd.sep_model not in SPLIT_MODELS and upd.sep_model not in FISSION_MODELS:
                raise HTTPException(422, f"unknown separation model: {upd.sep_model}")
            state["settings"]["sep_model"] = upd.sep_model
        if upd.sep_quality is not None:
            from .stems import FISSION_QUALITIES
            if upd.sep_quality not in FISSION_QUALITIES:
                raise HTTPException(422, f"quality must be one of {list(FISSION_QUALITIES)}")
            state["settings"]["sep_quality"] = upd.sep_quality
        if upd.sep_overlap is not None:
            state["settings"]["sep_overlap"] = max(0.0, min(0.9, float(upd.sep_overlap)))
        settings_path.write_text(json.dumps(state["settings"], indent=2), encoding="utf-8")
        return dict(state["settings"])

    @app.get("/api/history")
    def get_history(limit: int = 30):
        """Recent finished generation jobs, newest first (session-scoped)."""
        with jobs_lock:
            items = [
                {"job_id": k, "prompt": v.get("prompt"), "adapter": v.get("adapter"),
                 "duration_s": v.get("duration_s"), "elapsed_s": v.get("elapsed_s"),
                 "wav_url": v.get("wav_url"), "file_name": v.get("file_name"),
                 "seed": v.get("seed"),
                 "finished_at": v.get("finished_at", 0)}
                for k, v in state["jobs"].items()
                if v.get("status") == "done" and v.get("wav_url")
                   and (output_dir / v["file_name"]).exists()  # hide deleted files
            ]
        items.sort(key=lambda j: j["finished_at"], reverse=True)
        return {"history": items[:limit]}

    @app.get("/api/generations")
    def list_generations(limit: int = 60):
        """Everything on disk in the output folder — survives server restarts.

        Sidecar .json metadata wins where present; bare WAV files (older
        renders) are still listed with duration read from the file header and
        seed parsed back out of the filename when possible."""
        import soundfile as _sf
        seen: set[str] = set()
        out = []
        # 1. sidecar metadata (rich: prompt, adapter, temp/cfg/seed…)
        for p in sorted(output_dir.glob("*.json"), key=lambda q: q.stat().st_mtime, reverse=True):
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            fn = meta.get("file_name")
            if not fn or not (output_dir / fn).exists():
                continue
            seen.add(fn)
            out.append({**meta, "job_id": p.stem, "wav_url": f"/files/{fn}"})
        # 2. bare WAVs without metadata — still listable/playable/reusable
        for p in sorted(output_dir.glob("*.wav"), key=lambda q: q.stat().st_mtime, reverse=True):
            if p.name in seen:
                continue
            try:
                dur = round(float(_sf.info(str(p)).duration))
            except Exception:
                dur = None
            m = re.search(r"-s(\d+)(?:-\d+)?\.wav$", p.name)
            # infer the adapter from its name appearing in the filename slug
            adapter = None
            try:
                aroot = paths.adapters_dir()
                names = sorted([d.name for d in aroot.iterdir() if (d / "lora.pt").exists()],
                               key=len, reverse=True)
                stem_lower = p.stem.lower()
                adapter = next((n for n in names if _slugify(n) and _slugify(n) in stem_lower), None)
            except Exception:
                pass
            out.append({
                "job_id": p.stem, "file_name": p.name,
                "wav_url": f"/files/{p.name}",
                "prompt": None, "adapter": adapter,
                "seed": int(m.group(1)) if m else None,
                "duration_s": dur, "from_disk": True,
                "created_at": p.stat().st_mtime,
            })
        out.sort(key=lambda g: g.get("created_at") or 0, reverse=True)
        return {"generations": out[:limit]}

    @app.delete("/api/generations/{file_name}")
    def delete_generation(file_name: str):
        """Delete a generated wav and its sidecar metadata from the output folder."""
        name = Path(file_name).name          # strip any path components
        if not name.lower().endswith(".wav"):
            raise HTTPException(400, "Not a .wav file")
        wav = output_dir / name
        if not wav.exists():
            raise HTTPException(404, "File not found")
        try:
            wav.unlink()
        except OSError as e:
            raise HTTPException(500, f"Could not delete file: {e}")
        removed = [name]
        sidecar = output_dir / f"{wav.stem}.json"
        if sidecar.exists():
            try:
                sidecar.unlink()
                removed.append(sidecar.name)
            except OSError:
                pass  # wav is gone; a stray sidecar is harmless
        return {"ok": True, "removed": removed}

    # ---- API: stem separation (demucs / Stem Fission) ----------------------------
    def _run_stems(job_id: str, source: str, model: str, overlap: float,
                   quality: str | None = None):
        from .stems import split_stems
        log: list[str] = []

        def progress(msg: str):
            log.append(msg)
            if len(log) > 500:
                del log[:200]
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "separating"
            if model.startswith("fission-"):
                # not a wheel dependency (PyPI rejects direct-URL deps); it
                # installs itself on first use and reports progress via the job
                from .stems import ensure_stem_fission
                ensure_stem_fission(progress)
            # a bare file name resolves inside the generated output folder;
            # anything else is treated as a path (e.g. a library track)
            src = output_dir / Path(source).name
            if not src.exists():
                src = Path(source)
            if not src.exists():
                raise FileNotFoundError(f"file not found: {source}")
            out_dir = paths.stems_dir() / src.stem
            result = split_stems(src, out_dir, model=model, overlap=overlap,
                                 quality=quality, progress=progress)
            sidecar = {
                "source": str(src), "model": result["model"],
                "stems": result["stems"], "sample_rate": result["sample_rate"],
                "created_at": time.time(),
            }
            (out_dir / "meta.json").write_text(
                json.dumps(sidecar, indent=2), encoding="utf-8")
            progress("done")
            with jobs_lock:
                state["jobs"][job_id].update(status="done", metadata=result)
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    def _wav_duration(path):
        """Duration (seconds) from a WAV header — cheap, no full decode."""
        try:
            byte_rate = None
            data_len = None
            with open(path, "rb") as f:
                head = f.read(12)
                if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                    return None
                while True:
                    hdr = f.read(8)
                    if len(hdr) < 8:
                        break
                    cid, csz = hdr[:4], int.from_bytes(hdr[4:8], "little")
                    pos = f.tell()
                    if cid == b"fmt " and csz >= 12:
                        payload = f.read(min(csz, 64))
                        if len(payload) >= 12:
                            byte_rate = int.from_bytes(payload[8:12], "little")
                        if csz > len(payload):
                            f.seek(csz - len(payload), 1)
                    elif cid == b"data":
                        if csz == 0:  # streamed WAV — data runs to EOF
                            f.seek(0, 2)
                            data_len = f.tell() - pos
                        else:
                            data_len = csz
                        break
                    else:
                        f.seek(csz, 1)
            if byte_rate and data_len:
                return round(data_len / byte_rate, 2)
            return None
        except OSError:
            return None

    @app.get("/api/stems")
    def list_stems():
        """All stem splits on disk — source, model, and playable stem URLs."""
        root = paths.stems_dir()
        out = []
        for d in sorted(root.iterdir(), key=lambda q: q.stat().st_mtime,
                        reverse=True):
            if not d.is_dir():
                continue
            meta = {}
            meta_p = d / "meta.json"
            if meta_p.exists():
                try:
                    meta = json.loads(meta_p.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    pass
            stems = [{"name": w.stem, "url": f"/stems/{d.name}/{w.name}",
                      "duration": _wav_duration(w)}
                     for w in sorted(d.glob("*.wav"))]
            if not stems:
                continue
            out.append({
                "name": d.name,
                "source": meta.get("source"),
                "model": meta.get("model", "htdemucs"),
                "created_at": meta.get("created_at") or d.stat().st_mtime,
                "stems": stems,
                "training": meta.get("training") or [],
                "path": str(d),
            })
        return {"stems": out}

    @app.get("/stems/{folder}/{file_name}")
    def serve_stem(folder: str, file_name: str):
        """Serve a stem wav for playback/download in the stems modal."""
        p = paths.stems_dir() / Path(folder).name / Path(file_name).name
        if not p.exists():
            raise HTTPException(404, "Stem file not found")
        return FileResponse(p, media_type="audio/wav")

    @app.post("/api/reveal")
    def reveal_path(req: RevealRequest):
        """Open a folder (or file) in the system file manager.

        Runs on the machine hosting the service — the desktop app and local
        web-server mode both qualify; remote/Docker setups reveal on the
        server, which is noted in the UI tooltip."""
        import subprocess
        import sys as _sys
        p = Path(req.path)
        if not p.exists():
            raise HTTPException(404, "Path not found")
        try:
            if _sys.platform == "win32":
                import os
                os.startfile(str(p))  # opens the folder in Explorer
            elif _sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except OSError as e:
            raise HTTPException(500, f"Could not open folder: {e}")
        return {"ok": True}

    @app.post("/api/stems")
    def start_stems(req: StemsRequest):
        from .stems import demucs_available
        # stem-fission is not a wheel dependency (PyPI rejects direct-URL
        # deps); it installs itself on first use inside the job, so the only
        # preflight check here is for demucs.
        if not req.model.startswith("fission-") and not demucs_available():
            raise HTTPException(
                503, "Stem splitting needs the 'demucs' package — "
                     "install it with: uv pip install demucs")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "stems",
                                     "log": []}
        threading.Thread(target=_run_stems,
                         args=(job_id, req.source, req.model, req.overlap,
                               req.quality),
                         daemon=True).start()
        return {"job_id": job_id}

    @app.post("/api/stems/{name}/training")
    def set_stem_training(name: str, req: StemTrainingRequest):
        """Mark/unmark one stem of a split as training material.

        Persisted in the split's meta.json as a ``training`` list of stem
        names; the (future) stem-training flow consumes it."""
        d = paths.stems_dir() / Path(name).name
        if not d.is_dir():
            raise HTTPException(404, "Stem split not found")
        meta_p = d / "meta.json"
        meta = {}
        if meta_p.exists():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        tr = [str(t) for t in (meta.get("training") or [])]
        if req.include and req.stem not in tr:
            tr.append(req.stem)
        if not req.include and req.stem in tr:
            tr.remove(req.stem)
        meta["training"] = tr
        meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return {"ok": True, "training": tr}

    @app.delete("/api/stems/{name}")
    def delete_stems(name: str):
        """Delete a stem split (the whole data/stems/<name> folder)."""
        import shutil
        d = paths.stems_dir() / Path(name).name
        if not d.exists():
            raise HTTPException(404, "Stem split not found")
        shutil.rmtree(d, ignore_errors=True)
        return {"ok": True}

    # ---- API: Arrange (projects .boxp, waveform peaks, mixdown render) -----------
    @app.get("/api/arrange/projects")
    def arrange_list_projects():
        from . import arrange
        return {"projects": arrange.list_projects()}

    @app.get("/api/arrange/projects/{name}")
    def arrange_get_project(name: str):
        from . import arrange
        proj = arrange.load_project(name)
        if proj is None:
            raise HTTPException(404, "Project not found")
        return {"project": proj}

    @app.put("/api/arrange/projects/{name}")
    def arrange_save_project(name: str, proj: dict):
        from . import arrange
        arrange.save_project(name, proj)
        return {"ok": True, "name": arrange._safe_name(name)}

    @app.delete("/api/arrange/projects/{name}")
    def arrange_delete_project(name: str):
        from . import arrange
        if not arrange.delete_project(name):
            raise HTTPException(404, "Project not found")
        return {"ok": True}

    @app.get("/api/arrange/file")
    def arrange_file(src: str):
        """Stream any Arrange media locator (generated/…, stems/…, lib/…).

        One stable URL scheme for every pool item — library tracks resolve
        through the manifest, so rescans can't invalidate project clips.
        """
        import mimetypes
        from . import arrange
        try:
            p = arrange.resolve_src(src)
        except FileNotFoundError:
            raise HTTPException(404, f"media not found: {src}")
        media = mimetypes.guess_type(p.name)[0] or "audio/wav"
        return FileResponse(p, media_type=media)

    @app.get("/api/arrange/peaks")
    def arrange_peaks(src: str):
        from . import arrange
        try:
            return arrange.peaks_for(src)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        except Exception as e:
            raise HTTPException(500, f"peak computation failed: {e}")

    def _run_arrange_render(job_id: str, proj: dict):
        from . import arrange
        log: list[str] = []

        def progress(msg: str):
            log.append(msg)
            if len(log) > 500:
                del log[:200]
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "rendering"
            result = arrange.render_project(proj, progress=progress)
            with jobs_lock:
                state["jobs"][job_id].update(status="done", metadata=result)
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    @app.post("/api/arrange/render")
    def arrange_render(req: ArrangeRenderRequest):
        from . import arrange
        proj = req.project
        if proj is None:
            if not req.name:
                raise HTTPException(400, "provide a project name or full project JSON")
            proj = arrange.load_project(req.name)
        if not proj:
            raise HTTPException(404, "Project not found")
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "arrange-render",
                                     "log": []}
        threading.Thread(target=_run_arrange_render,
                         args=(job_id, proj), daemon=True).start()
        return {"job_id": job_id}

    # ---- API: combine (stitch clips with crossfades) ------------------------------
    def _run_combine(job_id: str, sources: list[str], crossfade_ms: int):
        import soundfile as sf
        import numpy as np
        log: list[str] = []

        def progress(msg: str):
            log.append(msg)
            with jobs_lock:
                state["jobs"][job_id]["log"] = list(log[-15:])

        def resolve(s: str) -> Path:
            p = output_dir / Path(s).name
            if p.exists():
                return p
            p2 = Path(s)
            if p2.exists():
                return p2
            raise FileNotFoundError(f"file not found: {s}")

        try:
            with jobs_lock:
                state["jobs"][job_id]["status"] = "combining"
            segs = []
            for s in sources:
                p = resolve(s)
                data, sr = sf.read(str(p), always_2d=True)
                segs.append((p.name, data, sr))
                progress(f"loaded {p.name} ({data.shape[0] / sr:.1f}s)")
            # resample everything to the first clip's rate (linear — seams are
            # crossfaded anyway, so phase-perfect resampling isn't needed)
            target_sr = segs[0][2]
            resampled = []
            for name, data, sr in segs:
                if sr != target_sr:
                    n_out = int(round(len(data) * target_sr / sr))
                    x_old = np.arange(len(data))
                    x_new = np.linspace(0, len(data) - 1, n_out)
                    data = np.stack(
                        [np.interp(x_new, x_old, data[:, c]) for c in range(data.shape[1])],
                        axis=1)
                    progress(f"resampled {name} {sr}→{target_sr} Hz")
                resampled.append((name, data.astype(np.float32)))
            # equal-power crossfade joins
            n_x = int(crossfade_ms / 1000 * target_sr)
            out = resampled[0][1]
            for i, (name, b) in enumerate(resampled[1:], start=2):
                n = min(n_x, out.shape[0] // 2, b.shape[0] // 2)
                if n <= 0:
                    out = np.concatenate([out, b], axis=0)
                else:
                    t = np.linspace(0, np.pi / 2, n, dtype=np.float32)
                    fade_out = np.cos(t)[:, None]
                    fade_in = np.sin(t)[:, None]
                    out = np.concatenate(
                        [out[:-n], out[-n:] * fade_out + b[:n] * fade_in, b[n:]],
                        axis=0)
                progress(f"joined clip {i} with {crossfade_ms} ms crossfade")
            name = f"combine-{time.strftime('%Y%m%d-%H%M%S')}.wav"
            stem, k = Path(name).with_suffix(""), 2
            while (output_dir / name).exists():
                name = f"{stem}-{k}.wav"
                k += 1
            out_path = output_dir / name
            sf.write(str(out_path), out, target_sr, subtype="PCM_16")
            dur = round(float(out.shape[0]) / target_sr)
            meta = {
                "file_name": name, "prompt": f"Combined {len(resampled)} clips",
                "combined": True,
                "sources": [n for n, _ in resampled],
                "crossfade_ms": crossfade_ms,
                "duration_s": dur, "seed": None,
                "elapsed_s": None, "created_at": time.time(),
            }
            try:
                (output_dir / f"{out_path.stem}.json").write_text(
                    json.dumps(meta, indent=2), encoding="utf-8")
            except OSError:
                pass
            progress("done")
            with jobs_lock:
                state["jobs"][job_id].update(
                    status="done", wav_url=f"/files/{name}", file_name=name,
                    duration_s=dur, finished_at=time.time())
        except Exception as e:
            with jobs_lock:
                state["jobs"][job_id].update(status="error", error=str(e)[-500:])

    @app.post("/api/combine")
    def start_combine(req: CombineRequest):
        """Stitch clips into one wav with equal-power crossfades."""
        job_id = uuid.uuid4().hex[:8]
        with jobs_lock:
            state["jobs"][job_id] = {"status": "queued", "kind": "combine",
                                     "log": []}
        threading.Thread(target=_run_combine,
                         args=(job_id, req.sources, req.crossfade_ms),
                         daemon=True).start()
        return {"job_id": job_id}

    @app.get("/api/active-jobs")
    def active_jobs():
        """Jobs still running — lets the UI reattach after a page refresh."""
        active = {"queued", "picking", "preparing", "tokenizing",
                  "captions", "training", "scanning", "downloading", "moving",
                  "installing", "separating"}
        with jobs_lock:
            return {"jobs": [
                {"job_id": jid,
                 **{k: v for k, v in job.items()
                    if k in ("kind", "status", "log", "metadata")}}
                for jid, job in state["jobs"].items()
                if job.get("status") in active
            ]}

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        """Ask a running generation to stop as soon as its sampling loop checks in."""
        with jobs_lock:
            job = state["jobs"].get(job_id)
        if job is None:
            raise HTTPException(404, "Unknown job")
        ev = state["cancel_events"].get(job_id)
        if ev is not None:
            ev.set()
        return {"ok": True, "job_id": job_id}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        with jobs_lock:
            job = state["jobs"].get(job_id)
        if job is None:
            raise HTTPException(404, "Unknown job")
        return {"job_id": job_id, **job}

    @app.get("/files/{name}")
    def get_file(name: str):
        path = (output_dir / name).resolve()
        if not str(path).startswith(str(output_dir.resolve())) or not path.exists():
            raise HTTPException(404, "Not found")
        return FileResponse(path, media_type="audio/wav")

    # ---- UI -----------------------------------------------------------------
    def _cors_origin_allowed(origin):
        """Desktop-shell and local origins only — no wildcard `*`.

        The Tauri shell's status page polls /api cross-origin (tauri:// or
        tauri.localhost; sandboxed webviews may send the literal origin
        "null"). Loopback http origins are allowed so local tooling keeps
        working; anything else is rejected.
        """
        if not origin:
            return False
        if origin == "null":  # sandboxed webview / file-based pages
            return True
        if origin.startswith("tauri://") or origin.startswith("http://tauri.localhost"):
            return True
        return origin.startswith(("http://localhost:", "http://127.0.0.1:"))

    @app.middleware("http")
    async def _no_cache_ui(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/ui/"):
            response.headers["Cache-Control"] = "no-store"
        # echo back only allowlisted origins (see _cors_origin_allowed) and
        # mark responses as origin-dependent so caches don't mix them up
        if request.url.path.startswith("/api/") or request.url.path.startswith("/files/"):
            origin = request.headers.get("origin")
            if _cors_origin_allowed(origin):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
        return response

    app.mount("/ui", StaticFiles(directory=UI_DIR, html=True), name="ui")

    @app.get("/")
    def root():
        return FileResponse(UI_DIR / "index.html")

    return app