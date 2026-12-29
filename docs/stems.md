# Stems & Combine

mscbox can split any generation or library track into stems (vocals / drums / bass / other)
and stitch clips back together with the combine tray. Everything runs locally.

Separation uses **demucs** (Meta, MIT licence), part of the `[ml]` extra. Weights download on
first use; a 90 s clip separates in seconds on an RTX 4090.

> The website version of this guide (mscbox.com/stems.html) is the polished reference.

## Splitting

- Every **Recent generation** row and every **Library** row has a ✂ button. Clicking it runs
  a background job with live progress (same job flow as training/generation).
- Results land in `data/stems/<name>/` — one wav per stem plus a `meta.json` sidecar
  (source, model, settings).
- Once stems exist, ✂ becomes 🎚; clicking it opens the stems player instead of re-splitting.
- Library tracks split in full (not just a slice).
- **Deleting a generation keeps its stems on disk** — delete stems explicitly when you want
  the space back.

## Stems player

The 🎚 modal is a proper stems manager around a vendored wavesurfer.js waveform viewer:
scrub/play/pause with a time readout, click a row to load & play it (active row highlighted),
download any single stem, **↻ Re-split** with current settings, **🗑 Delete** from disk,
**📂 Open folder** (machine running mscbox) and **📋 Copy path** (for remote/web setups).

## Separation settings

In the stems modal's *Separation settings* disclosure (persisted between sessions):

- **Model** — `htdemucs` (default, 4 stems), `htdemucs_6s` (adds guitar + piano),
  `htdemucs_ft` (fine-tuned 4-stem variant), `mdx_extra_q` (2-stem vocal/no-vocal).
- **Segment overlap** (0–0.9) — chunk crossfade; higher is smoother at seams, slower.

Scriptable: `POST /api/stems` (any wav path + `model` + `overlap`), `GET /api/stems`,
`DELETE /api/stems/<name>`, `GET /stems/<name>/<stem>.wav`, `POST /api/reveal`.

## Combine tray

- **🧩** on a generation adds/removes it in the tray (accented while in the tray).
- Tray chips: reorder ◀ ▶, remove ✕. Persists across refreshes (localStorage), auto-prunes
  clips deleted from disk.
- **Crossfade** 0–1000 ms (default 80) — equal-power at every seam; 0 = hard cut.
- **🧵 Combine** stitches the tray into `combine-<timestamp>.wav` via `POST /api/combine`,
  resampling to the first clip's rate when needed. The result is a normal generation with
  sidecar metadata (`combined`, `sources`, `crossfade_ms`) — it plays, deletes, re-splits
  and lists like any other clip. You can combine a combine.

## Stem Fission (next)

[Stem Fission](https://huggingface.co/facebook/stem-fission) (Meta, MIT) is a new SOTA
separation model — human-rated quality on par with ground-truth stems. Planned as a
separation-model choice alongside demucs:

| Model | Stems | VRAM (bf16) | Notes |
|---|---|---|---|
| v1-Large | vocals, drums, bass, other | ~7 GB | SOTA, multi-pass refinement |
| v1-Small | vocals, drums, bass, other | ~4 GB | ~40× faster than Large |
| dereverb-v1-Large | vocals, reverb | ~7 GB | cleans an isolated vocal |

Quality presets (`medium` / `high` / `highest`) trade passes & overlap for speed.