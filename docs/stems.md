# Stems & Combine

mscbox can split any generation or library track into stems (vocals / drums / bass / other),
manage every split from a dedicated **Stems** tab, mark stems as training material, and stitch
clips back together with the combine tray. Everything runs locally.

Separation uses **demucs** or **Stem Fission** (both Meta, MIT licence). demucs ships with
the `[ml]` extra; the `stem-fission` package installs itself on first use (one-time, ~1 min
— PyPI doesn't host it, so mscbox fetches a pinned GitHub tarball when you first pick a
Stem Fission model). Weights download on first use; a 90 s clip separates in seconds on an
RTX 4090 (Stem Fission Small ~10 s, Large ~40 s for 30 s of audio).

> The website version of this guide (mscbox.com/stems.html) is the polished reference.

## Splitting

- Every **Recent generation** row and every **Library** row has a ✂ button. Clicking it opens
  the **split dialog** — pre-filled with your global separation defaults (Settings → Stem
  separation), tweakable per split. Confirm and it runs as a background job with live progress.
- If stems already exist, ✂ becomes 🎚 and opens the stems player; re-splitting from the
  player (↻) also goes through the split dialog.
- Results land in `data/stems/<name>/` — one wav per stem plus a `meta.json` sidecar
  (source, model, settings, training selection).
- Library tracks split in full (not just a slice).
- **Deleting a generation keeps its stems on disk** — delete stems explicitly when you want
  the space back.

## Separation settings

**Global defaults** live in Settings → *Stem separation* (persisted server-side):

- **Model** — `htdemucs` (default, 4 stems), `htdemucs_6s` (adds guitar + piano),
  `htdemucs_ft` (fine-tuned 4-stem variant), `mdx_extra_q` (2-stem vocal/no-vocal),
  `fission-large` / `fission-small` / `fission-dereverb` (Stem Fission, see below).
- **Quality** (Stem Fission models) — medium / high / highest: refinement passes and overlap
  coverage. Higher is cleaner at seams, slower.
- **Segment overlap** (0–0.9, demucs models) — chunk crossfade; higher is smoother at seams,
  slower.

The split dialog opens with these defaults; changing anything there affects that one split only.
The dialog shows whichever extra control fits the chosen model (Quality for Fission, overlap
for demucs).

Scriptable: `POST /api/stems` (any wav path + `model` + `overlap`/`quality`), `GET /api/stems`,
`DELETE /api/stems/<name>`, `GET /stems/<name>/<stem>.wav`, `POST /api/reveal`,
`POST /api/stems/<name>/training` (`{"stem": "...", "include": true|false}`),
`GET/POST /api/settings` (`sep_model`, `sep_quality`, `sep_overlap`).

## Stems tab

The **Stems** tab is the library browser for every split on disk (Spectrasonics-style):

- **Stem type filter** — All / vocals / drums / bass / other / reverb; shows only splits
  containing that stem.
- **Training selection** — click any stem chip to mark/unmark that stem as training
  material (stored in the split's `meta.json`).
  *Select all visible* marks the filtered stem on every split shown; *Clear selection* unmarks
  everything. Marked stems train as dedicated stem adapters with either engine — MusicGen
  (prepared into a separate stems dataset on the next **Prepare & tokenize**) or ACE-Step
  (original wavs staged directly, no prepare needed); see the retraining guide's
  *Training on stems* section.
- Per-split actions: 🎚 open the stems player, ↻ re-split (opens the split dialog),
  📂 open the folder, 🗑 delete the stems (the source audio stays).

## Stems player

The 🎚 modal is a proper stems manager around a vendored wavesurfer.js waveform viewer:
scrub/play/pause with a time readout, click a row to load & play it (active row highlighted),
download any single stem, a **log-frequency spectrogram** of the selected stem (visual check
of what landed where), **↻ Re-split** via the split dialog, **🗑 Delete** from disk,
**📂 Open folder** (machine running mscbox) and **📋 Copy path** (for remote/web setups).

## Stem Fission

[Stem Fission](https://huggingface.co/facebook/stem-fission) (Meta, MIT) is a state-of-the-art
separation model — human-rated quality on par with ground-truth stems:

| Model | Stems | VRAM (bf16) | Notes |
|---|---|---|---|
| v1-Large | vocals, drums, bass, other | ~7 GB | SOTA, multi-pass refinement |
| v1-Small | vocals, drums, bass, other | ~4 GB | ~40× faster than Large |
| dereverb-v1-Large | vocals, reverb | ~7 GB | cleans an isolated vocal |

Weights download automatically into mscbox's models folder on first use. Quality
(medium/high/highest) replaces the overlap slider for Fission models.

## Combine tray

- **🧩** on a generation adds/removes it in the tray (accented while in the tray).
- Tray chips: reorder ◀ ▶, remove ✕. Persists across refreshes (localStorage), auto-prunes
  clips deleted from disk.
- **Crossfade** 0–1000 ms (default 80) — equal-power at every seam; 0 = hard cut.
- **🧵 Combine** stitches the tray into `combine-<timestamp>.wav` via `POST /api/combine`,
  resampling to the first clip's rate when needed. The result is a normal generation with
  sidecar metadata (`combined`, `sources`, `crossfade_ms`) — it plays, deletes, re-splits
  and lists like any other clip. You can combine a combine.