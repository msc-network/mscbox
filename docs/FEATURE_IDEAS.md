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

<!-- add new ideas below; delete the comment -->