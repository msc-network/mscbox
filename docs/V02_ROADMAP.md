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

## Phase 1 — Stem splitting (source separation) ✅ (shipped on bionic/v0.2)

**Goal:** split any generated clip (or library track) into stems — vocals /
drums / bass / other — saved next to the original, ready for the editor and the
combine workflow.

> **Update (v0.2.0):** shipped with demucs — ✂ on generations *and* library
> tracks, waveform stems player (re-split / delete / copy path / open folder),
> and persisted separation settings. **Stem Fission** (Meta, MIT, Dec 2026) is
> now the leading candidate to replace or complement demucs: human-rated
> quality on par with ground-truth stems, v1-Large ~7 GB VRAM / v1-Small ~40×
> faster, plus a dereverb model. Planned as a separation-model choice next.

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

## Phase 2 — Combine / stitch workflow ✅ (shipped on bionic/v0.2)

**Goal:** select several WAVs (generated clips, extends, stems), order them, and
stitch into one file — with crossfades — without leaving mscbox.

**Built:** 🧩 button on Recent generations toggles clips into a persistent
combine tray (ordered chips, reorder/remove, survives refreshes, auto-prunes
deleted clips). 🧵 Combine runs `POST /api/combine`, which stitches with
equal-power crossfades (0–1000 ms, default 80) and linear resampling to the
first clip's rate; the result saves as a normal generation
(`combine-<timestamp>.wav`) with a sidecar recording `sources` and
crossfade_ms. Library-track ✂ stem splitting also shipped alongside it.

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

**Still open (need user input):**

- Does "A+B" (already on the wishlist) mean *blend* (mix two clips together) or
  *stitch* (sequencing)? The tray now covers stitching; blending would be a
  separate per-pair operation (simple mix with gain per side). Confirm before
  building.
- Adding stems or library tracks directly to the combine tray (backend already
  accepts any resolvable wav path — only UI wiring is missing).

## Phase 3 — Editor & Timeline DAW

> **Superseded by [`arrange.md`](arrange.md)** — full DAW-convention research
> (Ableton/Reaper/Cubase), the Arrange-tab information architecture, a phased
> feature spec (MVP → time stretch/MIDI/sampling → VST hosting) and the
> technical design. That document is the working spec; this section is kept as
> the original sketch.

**Goal (expanded vision):** a traditional timeline DAW inside mscbox — multiple
addable tracks, drag-and-drop clips from the Library (generated or not), A/B
loop markers, and export. Stems from Phase 1 layer onto separate tracks. Later:
per-track effects (EQ, compression) to widen the scope further.

**Technology research:**

- **Playback core:** the Web Audio API — works identically in browser mode and
  inside the Tauri shell, sample-accurate scheduling for launches/loops.
- **Tone.js** (MIT, ~15k★, active): a full Web Audio framework — transport,
  scheduling, and *built-in* EQ/compressor/limiter/gain nodes. Ideal substrate
  for the effects layer and for mixdown rendering.
- **wavesurfer.js** (BSD-3, active): waveform rendering with a regions plugin
  (drag/trim) — the right tool for the single-clip editor stage, not for
  multi-track.
- **Multi-track timeline:** custom canvas rendering is recommended (full
  control, no heavy dependency, matches our dark UI). Alternative: embed
  Station Playlist (MIT, a complete embeddable web DAW) for a quick start —
  faster, but integration limits and a foreign UI; keep as a fallback option.
- **Export/render:** in-browser `OfflineAudioContext` render → upload the WAV
  (what-you-hear-is-what-you-gets, exact match with preview). Server-side ffmpeg
  mixing only if we ever need renders bigger than memory.
- **Project format:** a JSON project file (clip placements, gains, effects,
  source file hashes) — save/load/rebuild, consistent with our sidecar-metadata
  philosophy.

**Staged approach:**

1. **Single-clip editor** — waveform view, trim/crossfade/fade (wavesurfer.js),
   non-destructive: edits render new files, originals untouched.
2. **Multi-track timeline** — add/remove tracks, drag clips from Library and
   Recent generations onto the timeline, move/trim, **A/B loop markers**, looped
   playback, mute/solo per track, mixdown export.
3. **Stem layering** — split a clip into stems (Phase 1) and drop each stem on
   its own track; balance/arrange them.
4. **Per-track effects** — Tone.js EQ/compression/gain per track, plus a master
   chain; baked at export.
5. **Project save/load** — JSON projects; re-open any arrangement later.

**Open questions:** none blocking — but stage 2 (timeline) is the biggest single
chunk of work in this roadmap; it may deserve its own release checkpoint
(v0.3?) if v0.2 should ship sooner.

## Phase 4 — Ableton-style clip launcher (performance mode)

**Goal:** drag clips from the Library (generated or not) into launch slots and
trigger them live with a MIDI controller — quantized starts, looping, scenes.

**Why it comes after the timeline:** it reuses the same playback engine (Web
Audio scheduling, Tone.js transport) and the same clip/project model — building
the timeline first makes the launcher dramatically cheaper.

**Technology research:**

- **MIDI input is the main cross-platform risk.** The Tauri webview differs per
  OS: Windows = WebView2 (Chromium) → Web MIDI API works; macOS = WKWebView →
  Web MIDI support is shaky; Linux = WebKitGTK → no Web MIDI at all.
  **Recommendation:** a native MIDI bridge in the Tauri shell (Rust `midir`
  crate) forwarding MIDI events to the UI via Tauri events — uniform across all
  three platforms, plus "MIDI learn" becomes straightforward. Web MIDI stays as
  the fallback for browser/server mode.
- **Launch mechanics:** Web Audio scheduled playback with quantize options
  (immediate / beat / bar), loop toggles, crossfaded clip switching, scene
  launch (a row of clips firing together).
- **MIDI learn:** assign any clip/slot to a MIDI note, pad or knob; store the
  mapping in the project/library metadata.

**Open questions:** how much of Ableton's behaviour to mirror (scenes, chains,
FX racks) vs a focused launch-grid; whether the launcher edits the same project
as the timeline or works standalone from library clips.

## Phase 5 — Voice & lyrics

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
- **Faster-Whisper** — subtitles; only relevant once we have vocals (Phase 5).

## Suggested sequencing

1. **Lyrics field for ACE-Step** (hours — backend already done)
2. **Stem splitting via demucs** (job + stems storage + UI actions)
3. **Combine tray + stitch with crossfades** (uses stems + clips)
4. **Editor stage 1** (waveform trim/crossfade/fade)
5. **Timeline DAW stages 2–3** (multi-track, A/B markers, stem layering) —
   the big chunk; candidate for its own release checkpoint
6. **Clip launcher** (Phase 5) once the playback engine exists
7. **SVC research spike** (SoulX-Singer vs Seed-VC on our machine) — can run in
   parallel whenever; decides the voice-cloning approach

Each step is independently shippable. A realistic split: **v0.2 = steps 1–4**
(a meaningful "production workbench" release), **v0.3 = the DAW timeline +
launcher** — or push straight through if the scope feels right.