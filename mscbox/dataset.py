"""Dataset scanning, probing and manifest management.

Zero-dependency by design (stdlib + ffprobe via subprocess) so the dataset
stage can run anywhere without the ML stack installed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

AUDIO_EXTENSIONS = {".wav", ".flac", ".aiff", ".aif", ".mp3", ".ogg", ".m4a"}

MANIFEST_SCHEMA_VERSION = 1


@dataclass
class TrackEntry:
    """One audio file in the dataset manifest."""

    path: str                      # absolute path
    relpath: str                   # path relative to library root
    size_bytes: int
    duration_s: float | None = None
    sample_rate: int | None = None
    channels: int | None = None
    bit_depth: int | None = None
    codec: str | None = None
    catalog_code: str | None = None   # e.g. ABST013, ANT004 (parsed from filename)
    artist: str | None = None         # parsed from filename
    title: str | None = None          # parsed from filename
    tags: list[str] = field(default_factory=list)  # manual/auto tags for training captions
    caption: str | None = None        # final text-conditioning caption (editable)
    included: bool = True             # user can exclude clips without deleting files
    content_hash: str | None = None   # short hash of first bytes + size, for dedupe

    @property
    def track_id(self) -> str:
        """Stable id derived from the relative path."""
        return hashlib.sha1(self.relpath.encode("utf-8")).hexdigest()[:12]


def _parse_filename(name: str) -> tuple[str | None, str | None, str | None]:
    """Best-effort parse of 'CATnnn_nn - Artist - Title' style filenames.

    Returns (catalog_code, artist, title); any element may be None.
    Handles patterns seen in real-world music libraries:
      ABST013_02 - Artist Name - Brknhrt.wav
      MYLBL004_01 - Artist Name - 1964 Takedown.wav
      1. Artist Name - 20240210 v.2.wav
    """
    stem = Path(name).stem

    catalog_match = re.search(r"\b([A-Z]{2,8}\d{3})", stem)
    catalog_code = catalog_match.group(1) if catalog_match else None

    # Strip leading track numbers like "1. " or "01 - "
    stem_clean = re.sub(r"^\s*\d{1,3}[.\-]\s*", "", stem)

    parts = [p.strip() for p in re.split(r"\s+-\s+", stem_clean)]
    if len(parts) >= 3:
        # catalog - artist - title (catalog part may itself contain the code + track no.)
        return catalog_code, parts[1], " - ".join(parts[2:])
    if len(parts) == 2:
        # If the first part looks like a catalogue entry ("ABST013_02"), treat second as title
        if catalog_code and re.search(r"_\d{2}$", parts[0]):
            return catalog_code, None, parts[1]
        return catalog_code, parts[0], parts[1]
    return catalog_code, None, stem_clean


def _to_int_or_none(value) -> int | None:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return None


def probe(path: Path) -> dict | None:
    """Run ffprobe and extract the fields we care about."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-print_format", "json",
                "-show_format", "-show_streams",
                str(path),
            ],
            capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace",
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None

    if result.returncode != 0:
        return None

    try:
        info = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None

    fmt = info.get("format", {})
    stream = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "audio"),
        {},
    )

    def _to_float(value) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    duration = _to_float(fmt.get("duration")) or _to_float(stream.get("duration"))
    bit_depth = _to_int_or_none(
        stream.get("bits_per_raw_sample")
        or stream.get("bits_per_sample")
    )

    return {
        "duration_s": duration,
        "sample_rate": _to_int_or_none(stream.get("sample_rate")),
        "channels": _to_int_or_none(stream.get("channels")),
        "bit_depth": bit_depth,
        "codec": stream.get("codec_name"),
    }


def quick_content_hash(path: Path) -> str | None:
    """Cheap content fingerprint: size + hash of the first 64KB.

    Good enough to catch exact duplicates and most re-exports; not a full
    audio fingerprint (we can add chromaprint/fpcalc later if needed).
    """
    try:
        h = hashlib.sha1()
        h.update(str(path.stat().st_size).encode())
        with open(path, "rb") as f:
            h.update(f.read(65536))
        return h.hexdigest()[:16]
    except OSError:
        return None


def scan_library(root: str | Path) -> list[TrackEntry]:
    """Recursively scan a folder for audio files and build manifest entries."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    entries: list[TrackEntry] = []
    seen_hashes: dict[str, str] = {}  # content_hash -> relpath of first occurrence

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue

        stat = path.stat()
        catalog_code, artist, title = _parse_filename(path.name)
        probe_info = probe(path) or {}
        content_hash = quick_content_hash(path)

        entry = TrackEntry(
            path=str(path),
            relpath=str(path.relative_to(root)),
            size_bytes=stat.st_size,
            catalog_code=catalog_code,
            artist=artist,
            title=title,
            content_hash=content_hash,
            **probe_info,
        )

        if content_hash and content_hash in seen_hashes:
            entry.included = False  # mark later duplicates as excluded by default
            entry.tags.append(f"dup_of:{seen_hashes[content_hash]}")
        elif content_hash:
            seen_hashes[content_hash] = entry.relpath

        entries.append(entry)

    return entries


def merge_entries(old_tracks: list[dict], new_entries: list[TrackEntry],
                  restore_removed: bool = False) -> tuple[list[TrackEntry], dict]:
    """Merge a fresh scan with a previous manifest so curation survives rescans.

    Files are matched by content hash (fallback: relpath + size). Captions carry
    over for unchanged files; removals persist unless restore_removed=True forces
    previously-removed tracks back to included. New files keep their default state.
    """
    old_by_key: dict[str, dict] = {}
    for t in old_tracks:
        key = t.get("content_hash")
        if not key and t.get("relpath") is not None:
            key = f"{t['relpath']}:{t.get('size_bytes')}"
        if key:
            old_by_key[key] = t

    kept_captions = carried_removed = added = 0
    merged: list[TrackEntry] = []
    for e in new_entries:
        key = e.content_hash or f"{e.relpath}:{e.size_bytes}"
        prev = old_by_key.get(key)
        if prev is not None:
            if prev.get("caption") and not e.caption:
                e.caption = prev["caption"]
                kept_captions += 1
            was_removed = not prev.get("included", True)
            if restore_removed and was_removed:
                e.included = True
                carried_removed += 1
            elif not restore_removed and was_removed:
                e.included = False
        else:
            added += 1
        merged.append(e)
    stats = {"kept_captions": kept_captions, "restored": carried_removed,
             "new_files": added}
    return merged, stats


def load_manifest(manifest_path: str | Path) -> dict:
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_manifest(manifest_path: str | Path, library_root: str, entries: list[TrackEntry]) -> None:
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        # an explicitly cleared library has no root — don't let Path("").resolve()
        # silently turn it into the cwd
        "library_root": str(Path(library_root).resolve()) if library_root else "",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "track_count": len(entries),
        "tracks": [asdict(e) for e in entries],
    }
    manifest_path = Path(manifest_path)
    # unique per write so two processes (e.g. overlapping servers) can never
    # collide on the temp name and trip a WinError 32 on replace()
    tmp = manifest_path.with_name(f"{manifest_path.name}.{os.getpid()}-{time.time_ns()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    tmp.replace(manifest_path)


def summarise(entries: list[TrackEntry]) -> str:
    """Human-readable summary of a scanned library."""
    total = len(entries)
    included = sum(1 for e in entries if e.included)
    dupes = total - sum(1 for e in entries if f"dup_of:" not in " ".join(e.tags))
    durations = [e.duration_s for e in entries if e.duration_s]
    srs = {}
    for e in entries:
        if e.sample_rate:
            srs[e.sample_rate] = srs.get(e.sample_rate, 0) + 1

    lines = [
        f"Tracks scanned:   {total} ({included} included)",
        f"Total duration:   {sum(durations)/3600:.2f} hours",
        f"Avg duration:     {sum(durations)/max(len(durations),1):.1f}s",
    ]
    if len(srs) > 1 or (srs and list(srs)[0] != 44100):
        lines.append(f"Sample rates:     {dict(sorted(srs.items()))}")

    artists = {}
    for e in entries:
        key = e.artist or "(unknown artist)"
        artists[key] = artists.get(key, 0) + 1
    if len(artists) > 1:
        lines.append(f"Artists found:   {artists}")

    unprobed = sum(1 for e in entries if e.duration_s is None)
    if unprobed:
        lines.append(f"! Unreadable:     {unprobed} file(s) — check ffprobe errors")

    return "\n".join(lines)