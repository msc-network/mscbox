"""Arrange tab backend — projects (``.boxp``), waveform peaks, mixdown render.

Projects are human-editable JSON documents (Reaper's .RPP in spirit) that
reference media by *locator* — a stable, mscbox-relative identifier resolved
against the live data folders at render time:

  ``generated/<file>.wav``      a finished generation (data/generated/)
  ``stems/<split>/<file>.wav``  a stem from a split   (data/stems/<split>/)
  ``lib/<relpath>.wav``         a library track, resolved via the manifest's
                                library_root (with a manifest-path fallback)

All edits are non-destructive: source files are never modified, and the
mixdown render materialises the arrangement into a new WAV through the
existing jobs infrastructure. See ``docs/arrange.md`` for the full spec.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable

from . import paths

PROJECT_VERSION = 1
RENDER_SAMPLE_RATE = 44100
PEAK_BUCKETS = 20000     # cap; real resolution is PEAKS_PER_SEC below
PEAKS_PER_SEC = 200      # ~5 ms buckets — smooth waveforms at any sane zoom
_PEAK_CACHE_VERSION = "v2"


# --------------------------------------------------------------------------
# project names & files
# --------------------------------------------------------------------------

def _safe_name(name: str) -> str:
    """Sanitise a project name for use as a filename (no path separators)."""
    name = re.sub(r'[\\/:*?"<>|\s]+', "-", str(name)).strip("-.")
    return name[:80] or "untitled"


def project_path(name: str) -> Path:
    return paths.projects_dir() / f"{_safe_name(name)}.boxp"


def list_projects() -> list[dict]:
    out = []
    for p in sorted(paths.projects_dir().glob("*.boxp"),
                    key=lambda q: q.stat().st_mtime, reverse=True):
        try:
            proj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            out.append({"name": p.stem, "broken": True,
                        "modified": p.stat().st_mtime})
            continue
        tracks = proj.get("tracks") or []
        out.append({
            "name": proj.get("name") or p.stem,
            "modified": p.stat().st_mtime,
            "bpm": proj.get("bpm"),
            "tracks": len(tracks),
            "clips": sum(len(t.get("clips") or []) for t in tracks),
        })
    return out


def load_project(name: str) -> dict | None:
    p = project_path(name)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_project(name: str, proj: dict) -> Path:
    proj = dict(proj)
    proj["name"] = _safe_name(name)
    proj["version"] = PROJECT_VERSION
    p = project_path(name)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(proj, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def delete_project(name: str) -> bool:
    p = project_path(name)
    if p.exists():
        p.unlink()
        return True
    return False


# --------------------------------------------------------------------------
# media locators
# --------------------------------------------------------------------------

def resolve_src(locator: str) -> Path:
    """Resolve a project clip locator to a real file, or raise FileNotFoundError."""
    loc = str(locator).replace("\\", "/").lstrip("/")
    parts = [q for q in loc.split("/") if q]
    if not parts:
        raise FileNotFoundError(f"empty locator: {locator!r}")

    if Path(loc).is_absolute() and Path(loc).exists():
        return Path(loc)

    if parts[0] == "generated":
        cand = paths.generated_dir() / Path(*parts[1:])
    elif parts[0] == "stems":
        cand = paths.stems_dir() / Path(*parts[1:])
    elif parts[0] == "lib":
        rel = Path(*parts[1:])
        cand = _resolve_lib(rel)
    else:
        raise FileNotFoundError(f"unknown locator scheme in {locator!r}")

    if not cand.exists():
        raise FileNotFoundError(f"media not found: {locator}")
    return cand


def _resolve_lib(rel: Path) -> Path:
    """Library track by manifest-relative path; fall back to manifest paths."""
    manifest = paths.manifest_path()
    if manifest.exists():
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            m = {}
        root = m.get("library_root")
        if root:
            cand = Path(root) / rel
            if cand.exists():
                return cand
        for t in m.get("tracks") or []:
            if Path(str(t.get("relpath", ""))) == rel:
                cand = Path(str(t.get("path", "")))
                if cand.exists():
                    return cand
    raise FileNotFoundError(f"library track not found: {rel}")


# --------------------------------------------------------------------------
# waveform peaks (cached)
# --------------------------------------------------------------------------

def _cache_key(path: Path) -> str:
    st = path.stat()
    h = hashlib.sha256(
        f"{_PEAK_CACHE_VERSION}|{path}|{st.st_mtime_ns}|{st.st_size}".encode())
    return h.hexdigest()[:32]


def peaks_for(locator: str, buckets: int = PEAK_BUCKETS) -> dict:
    """Min/max waveform envelope for a locator, computed once and cached.

    Returns ``{"peaks": [[min, max], ...], "duration": s, "sample_rate": Hz,
    "channels": n, "src": locator}``. Peaks are per-bucket across channels —
    enough resolution for timeline waveform drawing at any sane zoom.
    """
    src = resolve_src(locator)
    cache = paths.peaks_dir() / f"{_cache_key(src)}.json"
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            data["src"] = locator
            return data
        except (OSError, json.JSONDecodeError):
            pass  # recompute below

    import numpy as np
    import soundfile as sf

    info = sf.info(str(src))
    duration = float(info.duration)
    n = max(64, min(buckets, max(64, int(duration * PEAKS_PER_SEC))))
    peaks = np.full((n, 2), np.nan, dtype=np.float32)
    per_bucket = max(1.0, info.frames / n)

    block = max(1, int(info.samplerate))  # ~1 s blocks
    frame0 = 0
    with sf.SoundFile(str(src)) as f:
        while True:
            data = f.read(block, dtype="float32", always_2d=True)
            if not len(data):
                break
            b0 = int(frame0 / per_bucket)
            b1 = min(n - 1, int((frame0 + len(data) - 1) / per_bucket))
            for b in range(b0, b1 + 1):
                s = max(0, int(b * per_bucket) - frame0)
                e = min(len(data), int((b + 1) * per_bucket) - frame0)
                if e <= s:
                    continue
                seg = data[s:e]
                lo, hi = float(seg.min()), float(seg.max())
                if np.isnan(peaks[b, 0]):
                    peaks[b] = (lo, hi)
                else:
                    peaks[b, 0] = min(peaks[b, 0], lo)
                    peaks[b, 1] = max(peaks[b, 1], hi)
            frame0 += len(data)
    # any bucket missed by rounding — fill from neighbours
    for b in range(n):
        if np.isnan(peaks[b, 0]):
            peaks[b] = peaks[max(0, b - 1)] if not np.isnan(peaks[max(0, b - 1), 0]) else (0.0, 0.0)

    out = {
        "peaks": [[round(float(a), 4), round(float(b), 4)] for a, b in peaks],
        "duration": duration,
        "sample_rate": info.samplerate,
        "channels": info.channels,
        "src": locator,
    }
    try:
        cache.write_text(json.dumps(out), encoding="utf-8")
    except OSError:
        pass
    return out


# --------------------------------------------------------------------------
# mixdown render
# --------------------------------------------------------------------------

def render_project(proj: dict,
                   progress: Callable[[str], None] = lambda _: None,
                   out_dir: Path | None = None) -> dict:
    """Render a project to a WAV in the generated folder (+ sidecar metadata).

    Positions, trims, gains, fades, track pan/mute/solo and master gain are
    applied deterministically — with no FX in Phase A/B this is exactly what
    the Web Audio preview plays, so WYSIWYG holds by construction.
    """
    import numpy as np
    import soundfile as sf

    SR = RENDER_SAMPLE_RATE
    tracks = proj.get("tracks") or []
    any_solo = any(t.get("solo") for t in tracks)

    plan: list[tuple[dict, dict]] = []
    total = 1.0
    for t in tracks:
        if t.get("mute"):
            continue
        if any_solo and not t.get("solo"):
            continue
        for c in t.get("clips") or []:
            try:
                start = float(c.get("start", 0.0))
                length = float(c.get("length", 0.0))
            except (TypeError, ValueError):
                continue
            if length <= 0:
                continue
            plan.append((t, c))
            total = max(total, start + length)

    if not plan:
        raise ValueError("project has no audible clips to render")

    n = int(np.ceil(total * SR))
    mix = np.zeros((n, 2), dtype=np.float32)
    buf_cache: dict[str, np.ndarray] = {}
    missing: list[str] = []

    progress(f"rendering {len(plan)} clip(s) from {len(tracks)} track(s)…")
    for i, (t, c) in enumerate(plan):
        try:
            src = resolve_src(c.get("src", ""))
        except FileNotFoundError:
            missing.append(str(c.get("src")))
            continue
        key = str(src)
        if key not in buf_cache:
            data, nat_sr = sf.read(key, always_2d=True, dtype="float32")
            if data.shape[1] == 1:
                data = np.repeat(data, 2, axis=1)
            elif data.shape[1] > 2:
                data = data[:, :2]
            if nat_sr != SR:
                # linear resample (same approach as the combine tray — phase
                # perfection isn't needed for arrangement mixdowns)
                n_out = int(round(len(data) * SR / nat_sr))
                x_old = np.arange(len(data))
                x_new = np.linspace(0, len(data) - 1, n_out)
                data = np.stack(
                    [np.interp(x_new, x_old, data[:, c])
                     for c in range(data.shape[1])], axis=1)
                progress(f"resampled {src.name} {nat_sr}→{SR} Hz")
            buf_cache[key] = data.astype(np.float32)
            progress(f"decoded {src.name}")
        data = buf_cache[key]

        start = float(c.get("start", 0.0))
        length = float(c.get("length", 0.0))
        rate = max(0.25, min(4.0, float(c.get("rate", 1.0) or 1.0)))
        off = int(float(c.get("srcOffset", 0.0)) * SR)
        # rate != 1 → tape-style tempo match: consume `rate`× more (or less)
        # source per timeline second, then resample back to timeline length
        seg = data[off: off + int(round(length * rate * SR))]
        if not len(seg):
            continue
        if abs(rate - 1.0) > 1e-3:
            want = int(round(length * SR))
            if len(seg) > 1 and want > 1:
                x_old = np.arange(len(seg))
                x_new = np.linspace(0, len(seg) - 1, want)
                seg = np.stack(
                    [np.interp(x_new, x_old, seg[:, ch])
                     for ch in range(seg.shape[1])], axis=1).astype(np.float32)

        fi = int(float(c.get("fadeIn", 0.0)) * SR)
        fo = int(float(c.get("fadeOut", 0.0)) * SR)
        if fi > 1:
            seg[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
        if fo > 1 and fo <= len(seg):
            seg[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]

        gain = float(c.get("gain", 1.0)) * float(t.get("gain", 1.0))
        seg = seg * np.float32(gain)

        pan = max(-1.0, min(1.0, float(t.get("pan", 0.0))))
        theta = (pan + 1.0) * np.pi / 4.0
        seg[:, 0] *= np.float32(np.cos(theta))
        seg[:, 1] *= np.float32(np.sin(theta))

        p0 = int(round(start * SR))
        p1 = min(n, p0 + len(seg))
        mix[p0:p1] += seg[: p1 - p0]
        progress(f"placed clip {i + 1}/{len(plan)}")

    master = float((proj.get("master") or {}).get("gain", 1.0))
    mix *= np.float32(master)
    peak = float(np.abs(mix).max()) if len(mix) else 0.0
    if peak > 1.0:
        mix /= np.float32(peak)
        progress(f"peak {peak:.2f} exceeds 0 dBFS — whole mix scaled to fit")

    out_dir = out_dir or paths.generated_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _safe_name(proj.get("name") or "arrange").lower()
    stamp = time.strftime("%y%m%d-%H%M%S")
    fname = f"arrange-{slug}-{stamp}.wav"
    sf.write(str(out_dir / fname), mix, SR, subtype="FLOAT")

    result = {
        "kind": "arrange",
        "project": proj.get("name"),
        "file_name": fname,
        "wav_url": f"/files/{fname}",
        "prompt": f"Arrange mixdown — {proj.get('name') or 'untitled'}",
        "adapter": None,
        "seed": None,
        "duration_s": round(n / SR, 2),
        "sample_rate": SR,
        "tracks": len(tracks),
        "clips": len(plan),
        "missing_sources": missing,
        "peak_before_fit": round(peak, 3),
        "created_at": time.time(),
    }
    sidecar = out_dir / f"{Path(fname).stem}.json"
    sidecar.write_text(json.dumps(result, indent=2), encoding="utf-8")
    progress(f"done — {fname}")
    return result