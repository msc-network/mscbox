# Feature ideas (wishlist)

A running list so good ideas don't get lost between sessions. Add anything —
note *why* you want it, not just what it is. Items marked **[needs detail]**
were mentioned in conversation but never fully specified.

## Planned / in discussion

- **Audio editor tab** — waveform-level trim/crossfade/fade on generated clips
  and library tracks; the long-term goal is a full (simple) DAW inside mscbox.
- **A+B generation [needs detail]** — combine/blend two generations or sources,
  ideally with a config option so users choose how it behaves. Define exactly
  what A+B means (sequential? blended? prompt mashup?) before building.
- **Stable Audio support** — evaluate Stable Audio (Stability AI) as an
  alternative generation backend alongside MusicGen; some models are more
  permissively licensed and/or better for certain styles. Investigation task:
  licence, VRAM fit on a 4090, quality vs MusicGen+LoRA for our use case.
- **Full fine-tune option** — full fine-tuning of musicgen-small is feasible on
  a 4090 and absorbs style much more strongly than a rank-8/16 LoRA. Trade-off:
  one model per fine-tune instead of swappable adapters. Decide packaging + UI.
- **Pluggable caption engines (Settings selector)** — ✅ implemented in
  [Unreleased]: CLAP default + MOSS-Audio-4B and MOSS-Audio-8B options,
  vendored model code, on-demand downloads (~10 GB / ~16 GB). Remaining:
  consider exposing the caption prompt as a user-editable setting, and
  evaluating the MOSS-Thinking variants (longer reasoning traces — may need
  a bigger max_new_tokens budget and a "reasoning" toggle in Settings).
- **More analysis metadata from captions** — tempo/key/BPM are already
  inferred inside MOSS descriptions; a dedicated analysis pass (librosa or
  essentia) could store structured fields (bpm, key, loudness) in the track
  manifest for prompt helpers and filtering.
- **MERT style-similarity tools** — `m-a-p/MERT-v1-95M` is a self-supervised
  music encoder: no zero-shot text tagging, but great for "tracks in my library
  that sound like this one", smarter near-duplicate detection than content hash,
  vibe matching against unfinished bits. CC-BY-NC weights — flag licence if the
  backend is ever used commercially.

## Recently shipped (for reference — remove when released)

- Caption export/import keyed by content hash (v0.1.5 candidate).

## Ideas backlog

- **Stem splitting (source separation)** — split generated clips/library tracks into vocals/drums/bass/other stems. Research done: demucs (MIT) recommended as default, BS-RoFormer via `audio-separator` as optional quality tier. See [V02_ROADMAP](V02_ROADMAP.md) Phase 1.
- **Combine/stitch workflow** — select several WAVs (clips, extends, stems), order, crossfade-stitch into one file with rebuildable source metadata. Feeds the editor tab. See [V02_ROADMAP](V02_ROADMAP.md) Phase 2.
- **Lyrics field for ACE-Step** — backend already accepts `lyrics` (service.py); UI has no field. Free win for lyric-conditioned song generation. See [V02_ROADMAP](V02_ROADMAP.md) Phase 5 step 0.
- **Voice cloning / singing voice conversion** — clone the user's voice onto generated vocal stems (SVC: SoulX-Singer Apache-2.0 vs Seed-VC — research spike needed). Depends on stem splitting. See [V02_ROADMAP](V02_ROADMAP.md) Phase 5.
- **Timeline DAW** — multi-track timeline with drag-and-drop clips, A/B loop markers, export; stems layer on separate tracks; per-track EQ/compression later. Research: Tone.js (MIT) + wavesurfer.js (BSD-3) + custom canvas timeline. See [V02_ROADMAP](V02_ROADMAP.md) Phase 3.
- **Ableton-style clip launcher** — drag library clips into launch slots, trigger via MIDI controller (native `midir` bridge in the Tauri shell for cross-platform MIDI). See [V02_ROADMAP](V02_ROADMAP.md) Phase 4.
- **MIDI transcription of clips** — Basic Pitch (lightweight) or YourMT3+ for extracting MIDI from generated works. Low priority.
- **More engine candidates** — ACE-Music V1 Flash (Apache-2.0, ~14 GB), MiniMax-Music3 (heavy, CUDA), HeartMuLa 3B — from the Aurora Audio Studio catalog; revisit when a real need appears.