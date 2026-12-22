# v0.2 Roadmap — research & plan (draft)

> Working document on branch `bionic/v0.2`. Theme: **from generation tool to
> production workbench** — split, stitch, arrange, and put voice into your music.
> Everything here has been researched against our target hardware (RTX 4090 24 GB,
> 64 GB RAM, Windows-first) and the mscbox architecture (local FastAPI service +
> managed model downloads).

Inspiration: [Aurora Audio Studio](https://swy2018.github.io/Aurora-Audio-Studio/)
— a local-first studio app whose model catalog maps closely onto features we want.
Their catalog is the basis for the "other models worth watching" section below.

---

## Phase 1 — Stem splitting (source separation)

**Goal:** split any generated clip (or library track) into stems — vocals /
drums / bass / other — saved next to the original, ready for the editor and the
combine workflow.

**Recommended approach: `demucs` (Meta, MIT licence).**

- `pip install demucs` — pure-Python integration, no separate engine/venv needed.
- `htdemucs` → 4 stems (drums, bass, other, vocals); `htdemucs_6s` → 6 stems
  (+ guitar, piano). Weights are a few hundred MB, download on demand like our
  other models.
- On a 4090 a 3-minute track separates in well under a minute. VRAM is a non-issue.
- MIT licence — clean for our MIT-licensed repo (weights included).

**Higher quality option (later, optional): BS-RoFormer** — what Aurora recommends
for multi-stem work (~4–7 GB). Available via the `audio-separator` package (MIT)
which also bundles UVR/MDX models. Decision for later: ship demucs first, add a
"quality" selector only if users ask.

**Design notes:**

- Action lives on Recent generations rows and Library tracks ("Split stems"), runs
  as a background job with progress (same job pattern as prepare/caption/train).
- Output: `data/stems/<basename>/{vocals,drums,bass,other}.wav` + a sidecar JSON.
- Stems become first-class in the combine workflow (Phase 2) and editor (Phase 3).
- Bonus use: stem-similarity — compare a stem against library tracks to find
  "my drum sounds" material (ties into the MERT idea in FEATURE_IDEAS).

**Open questions:** none blocking. Demucs is a known quantity.

## Phase 2 — Combine / stitch workflow

**Goal:** select several WAVs (generated clips, extends, stems), order them, and
stitch into one file — with crossfades — without leaving mscbox.

**Approach:**

- Selection UI on Recent generations (checkboxes or click-to-add into a "combine
  tray"), plus any library track.
- Stitch = concatenate with configurable crossfade (default ~50–100 ms, or
  equal-power). Implementation is small: soundfile + numpy, no new dependencies.
- Result saves as a normal generation with a sidecar recording `sources: [...]`
  (file names + hashes) so the chain is rebuildable — same philosophy as
  save/load generation metadata.
- Works naturally with Extend chains: extend A → extend again → stitch the best
  takes together.

**Open questions (need user input):**

- Does "A+B" (already on the wishlist) mean *blend* (mix two clips together) or
  *stitch* (sequencing)? Proposal: the combine tray handles sequencing; blending
  is a separate per-pair operation (simple mix with gain per side). Confirm.

## Phase 3 — Editor tab (DAW-lite)

**Goal:** waveform-level editing that the combine workflow feeds into.

**Approach (staged):**

1. **Waveform view + trim/crossfade/fade** on a clip — `wavesurfer.js` in the
   existing web UI, operating on server-side rendered regions (no full NLE).
2. **Multi-track view** — stack stems of one clip, mute/solo, render mixdown.
3. **Timeline arrangement** — place clips/stems on a timeline, reorder, render.
   This is the "full DAW" endpoint; keep it deliberately simple (linear timeline,
   no effects rack initially — effects can ride on top of demucs/other models
   later if wanted).

**Open questions:** how much editing should be destructive vs non-destructive
(proposal: always non-destructive — edits are render operations producing new
files, originals untouched, consistent with "your files stay where they are").

## Phase 4 — Voice & lyrics

**Goal:** get vocals/lyrics into generated songs; eventually *your* voice.

**Step 0 — free win, no new models:** the ACE-Step backend **already accepts a
`lyrics` parameter** (`service.py` GenerateRequest.lyrics → engine payload) and
the UI has no field for it. Exposing a lyrics textarea (shown when engine =
ACE-Step) unlocks lyric-conditioned song generation immediately. Ship this early
in v0.2 — it's hours, not days.

**Step 1 — voice cloning / singing conversion (research stage):**

| Option | What it does | Licence | Size | Notes |
|---|---|---|---|---|
| Seed-VC | Zero-shot voice conversion (timbre transfer) | review upstream | ~8–10 GB | Aurora's recommended "singing" model |
| SoulX-Singer | Zero-shot singing voice conversion | Apache-2.0 | ~2.8 GB | Clean licence, small — strong candidate |
| F5-TTS | Voice-cloned TTS (spoken) | MIT code / **CC-BY-NC weights** | ~4–7 GB | Non-commercial weights — flag it |
| Qwen3-TTS 1.7B | TTS with cloning + voice design | Apache-2.0 | ~4 GB | Spoken voice, not singing |

Proposal: record/import a short reference vocal (user's own voice), then convert
a generated vocal stem (from Phase 1!) into that timbre. Stems → SVC → mix is
exactly the pipeline Aurora's feature set implies, and Phase 1 makes it possible.
**Decision needed before building:** which model, and whether "your voice" means
cloning the user's voice onto generated vocals (SVC) or generating sung lyrics
from scratch (harder; ACE-Step lyrics + SVC on a generated vocal is the pragmatic path).

## Other models worth watching (from the Aurora catalog)

- **ACE-Music V1 Flash** (~14 GB, Apache-2.0) — "next-gen" ACE engine; candidate
  future engine alongside ACE-Step.
- **MiniMax-Music3** (~27 GB, community licence, CUDA-required) — powerful but
  heavy; already surfaced in our HF Discover search.
- **HeartMuLa 3B** (~15.8 GB, Apache-2.0) — download-only for now in Aurora.
- **Basic Pitch / YourMT3+** — MIDI transcription of generated clips (guitar/piano
  tabs from anything). Fun, low priority; Basic Pitch is lightweight.
- **Faster-Whisper** — subtitles; only relevant once we have vocals (Phase 4).

## Suggested v0.2 sequencing

1. **Lyrics field for ACE-Step** (hours — backend already done)
2. **Stem splitting via demucs** (job + stems storage + UI actions)
3. **Combine tray + stitch with crossfades** (uses stems + clips)
4. **Editor tab stage 1** (waveform trim/crossfade/fade)
5. **SVC research spike** (SoulX-Singer vs Seed-VC on our machine) → decide

Each step is independently shippable; 1–3 alone would make v0.2 a meaningful
"production workbench" release.