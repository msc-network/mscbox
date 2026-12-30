"""Prepare stage: turn library tracks into training-ready clips.

For every included track in the manifest:
  * loudness-normalize (EBU R128, one-pass)
  * resample to the model's training rate (32 kHz for MusicGen/EnCodec)
  * slice into fixed-length segments suitable for fine-tuning

Outputs data/clips/<track_id>/seg_NN.wav plus a clips index JSON that the
training stage consumes. Dependency-free: ffmpeg does all the audio work.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

TRAIN_SAMPLE_RATE = 32000


@dataclass
class ClipEntry:
    path: str                # absolute path to the prepared clip wav
    source_relpath: str      # library-relative path of the source track
    caption_source: str | None   # caption/tags from the manifest, for training
    start_s: float
    duration_s: float


def _ffmpeg_exe() -> str:
    """System ffmpeg when available; otherwise the binary bundled with
    imageio-ffmpeg (so managed desktop installs need no system packages)."""
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError(
            "ffmpeg not found — install ffmpeg on your PATH or the "
            "'imageio-ffmpeg' package (pip install mscbox[ml])")


def _run_ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
    )


def prepare_track(
    track_path: Path,
    out_dir: Path,
    segment_s: float = 30.0,
    min_segment_s: float = 10.0,
) -> list[ClipEntry]:
    """Normalize + resample a track once into a temp file, then slice it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_full = out_dir / "_normalized.wav"

    result = _run_ffmpeg([
        "-i", str(track_path),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",  # one-pass EBU R128 normalization
        "-ar", str(TRAIN_SAMPLE_RATE),
        "-ac", "2",
        str(tmp_full),
    ])
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg normalize failed for {track_path.name}: {result.stderr[-400:]}")

    # The normalized temp file is a plain PCM wav we just wrote — soundfile
    # reads its duration directly, so ffprobe isn't needed either.
    import soundfile as _sf
    total_s = float(_sf.info(str(tmp_full)).duration)

    clips: list[ClipEntry] = []
    n_segments = max(1, int(total_s // segment_s))
    # Keep a short remainder only if it is still meaningful.
    if total_s - n_segments * segment_s >= min_segment_s:
        n_segments += 1

    for i in range(n_segments):
        start = i * segment_s
        seg_len = min(segment_s, total_s - start)
        out_path = out_dir / f"seg_{i:03d}.wav"
        result = _run_ffmpeg([
            "-ss", f"{start:.3f}", "-t", f"{seg_len:.3f}",
            "-i", str(tmp_full), "-c", "copy", str(out_path),
        ])
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg slice failed for {track_path.name}: {result.stderr[-400:]}")
        clips.append(ClipEntry(
            path=str(out_path),
            source_relpath="",       # filled in by caller (needs manifest context)
            caption_source=None,     # ditto
            start_s=start,
            duration_s=seg_len,
        ))

    tmp_full.unlink(missing_ok=True)
    return clips


def prepare_library(
    tracks: list[dict],
    out_root: str | Path = "data/clips",
    segment_s: float = 30.0,
    limit: int | None = None,
    progress=print,
) -> dict:
    """Prepare all included tracks. `tracks` are manifest track dicts."""
    out_root = Path(out_root)
    index: list[ClipEntry] = []
    included = [t for t in tracks if t.get("included", True)]
    if limit:
        included = included[:limit]

    t0 = time.time()
    for n, track in enumerate(included, 1):
        src = Path(track["path"])
        out_dir = out_root / track["track_id"] if "track_id" in track else None
        # Recompute id the same way TrackEntry does.
        import hashlib
        tid = track.get("track_id") or hashlib.sha1(
            track["relpath"].encode("utf-8")).hexdigest()[:12]
        out_dir = out_root / tid

        progress(f"[{n}/{len(included)}] {Path(track['relpath']).name}")
        try:
            clips = prepare_track(src, out_dir, segment_s=segment_s)
        except RuntimeError as e:
            progress(f"  ! {e}")
            continue
        caption = track.get("caption") or ", ".join(track.get("tags") or []) or None
        for c in clips:
            c.source_relpath = track["relpath"]
            c.caption_source = caption
            index.append(c)

    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "segment_s": segment_s,
        "sample_rate": TRAIN_SAMPLE_RATE,
        "clip_count": len(index),
        "clips": [asdict(c) for c in index],
    }
    out_root.mkdir(parents=True, exist_ok=True)
    index_path = out_root / "clips.json"
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    progress(f"\nPrepared {len(index)} clips from {min(len(included), len(tracks))} tracks "
             f"in {time.time()-t0:.1f}s -> {index_path}")
    return manifest


def write_clips_index(out_root: str | Path, clips: list[dict],
                      segment_s: float = 30.0) -> dict:
    """Write data/clips/clips.json from a list of clip dicts (library + stems)."""
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "segment_s": segment_s,
        "sample_rate": TRAIN_SAMPLE_RATE,
        "clip_count": len(clips),
        "clips": clips,
    }
    with open(out_root / "clips.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    return manifest


def _norm_path(p: str) -> str:
    return str(p).replace("\\", "/").rstrip("/").lower()


def marked_stem_tracks(
    stems_root: str | Path,
    tracks: list[dict],
) -> list[dict]:
    """Every stem marked for training, as ready-to-use track dicts.

    Each split's ``meta.json`` may carry a ``"training"`` list of stem names
    (set from the Stems tab). Returns ``{"path", "caption", "stage_name"}``
    per marked stem — ``stage_name`` is unique across splits
    (``<split>__<stem>.wav``) so same-named stems never collide when staged.
    The caption is the stem type plus the source track's caption when the
    split came from a library track.
    """
    stems_root = Path(stems_root)
    cap_by_path: dict[str, str | None] = {}
    for t in tracks or []:
        cap = t.get("caption") or ", ".join(t.get("tags") or []) or None
        for key in (t.get("path"), t.get("relpath")):
            if key:
                cap_by_path[_norm_path(key)] = cap
    out: list[dict] = []
    if not stems_root.is_dir():
        return out
    for d in sorted(stems_root.iterdir()):
        meta_p = d / "meta.json"
        if not d.is_dir() or not meta_p.exists():
            continue
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        training = meta.get("training") or []
        if not training:
            continue
        source_cap = cap_by_path.get(_norm_path(meta.get("source") or ""))
        for stem in training:
            wav = d / f"{stem}.wav"
            if not wav.exists():
                continue
            out.append({
                "path": str(wav),
                "caption": f"{stem} stem" + (f", {source_cap}" if source_cap else ""),
                "stage_name": f"{d.name}__{stem}.wav",
            })
    return out


def prepare_stems(
    stems_root: str | Path,
    tracks: list[dict],
    out_root: str | Path,
    progress=print,
    segment_s: float = 30.0,
) -> tuple[list[ClipEntry], set[str]]:
    """Prepare every stem marked as training material (MusicGen clip set).

    Every marked stem from :func:`marked_stem_tracks` is normalised and
    sliced like a library track into ``<out_root>/stem-<split>-<stem>/``.
    Returns (clips, used-directory-names) — the directory names feed
    :func:`prune_stem_clips`.
    """
    out_root = Path(out_root)
    clips: list[ClipEntry] = []
    used: set[str] = set()
    for item in marked_stem_tracks(stems_root, tracks):
        split, stem = item["stage_name"][:-4].rsplit("__", 1)
        out_dir = out_root / f"stem-{split}-{stem}"
        used.add(out_dir.name)
        progress(f"stem: {split} / {stem}")
        try:
            segs = prepare_track(Path(item["path"]), out_dir, segment_s=segment_s)
        except RuntimeError as e:
            progress(f"  ! {e}")
            continue
        for c in segs:
            c.source_relpath = f"stems/{split}/{stem}.wav"
            c.caption_source = item["caption"]
            clips.append(c)
    return clips, used


def prune_stem_clips(out_root: str | Path, keep: set[str]) -> list[str]:
    """Remove ``stem-*`` clip directories no longer marked for training."""
    removed: list[str] = []
    out_root = Path(out_root)
    if not out_root.is_dir():
        return removed
    for d in out_root.iterdir():
        if d.is_dir() and d.name.startswith("stem-") and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    return removed


def clip_stats(clips_index: dict) -> str:
    total = sum(c["duration_s"] for c in clips_index["clips"])
    return (f"{clips_index['clip_count']} clips, {total/3600:.2f} hours of training audio "
            f"at {clips_index['sample_rate']} Hz")