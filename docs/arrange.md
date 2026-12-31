# Arrange — DAW research & feature spec (v0.4 candidate)

> Research document for the **Arrange** tab: a timeline DAW inside mscbox where
> the Library, generations and stems act as the media pool. Researched against
> the conventions of Ableton Live, Reaper and Cubase, and against what mscbox
> already ships (library manifest, stems, combine tray, jobs infra, sidecar
> metadata). Extends and supersedes the Phase 3 sketch in `V02_ROADMAP.md`.
>
> Status: **signed off — §8 decisions locked (2026-12-30); Phase A ready to build.**

---

## 1. Goal & non-goals

**Goal:** a new top-level **Arrange** tab where every piece of audio mscbox can
produce or hold (library tracks, generations, individual stems) can be dragged
onto a multi-track timeline, trimmed, looped, stretched, mixed and exported —
plus a metronome and project save/load. Later phases add MIDI, sampling and
real plugin hosting.

**Non-goals (for now):** full recording-DAW parity (mic recording, comping),
video, an Ableton-style session/launch view (stays future work — it reuses the
same engine), VST hosting in the MVP.

**Framing:** mscbox is already a *pool → render* system — the combine tray
stitches clips linearly into one file. Arrange generalises that from 1-D
concatenation to 2-D placement (tracks × time) with non-destructive edits.

---

## 2. What standard DAWs share (research)

Ableton Live, Reaper and Cubase differ in philosophy (performance-vs-linear,
maximal customisation, media-pool/arranger respectively) but converge on a
stable "standard DAW contract". Anything we build should feel familiar against
this contract:

| # | Convention | Ableton | Reaper | Cubase | mscbox equivalent today |
|---|---|---|---|---|---|
| 1 | **Transport** — play/stop/loop, position in bars:beats, BPM tempo | ✓ | ✓ | ✓ | none (per-clip playback only) |
| 2 | **Typed tracks** — audio/MIDI/instrument/return, each with gain/pan/mute/solo + FX slot | ✓ devices | ✓ | ✓ | none → build |
| 3 | **Timeline** — time horizontal, tracks vertical, clips placed at positions | ✓ | ✓ | ✓ | none → build |
| 4 | **Non-destructive clips** — reference media + start offset + length + gain/fades + stretch mode | ✓ clips | ✓ items | ✓ | combine tray is destructive (bakes a new wav) |
| 5 | **Regions/segments** — named ranges for rearranging blocks | arrangement markers | ✓ regions | ✓ arranger track/variables | none |
| 6 | **Markers/locators** — A/B loop, punch in/out, cues | ✓ locators | ✓ markers | ✓ | none → build (A/B loop first) |
| 7 | **Pool/browser** — all media reachable, drag onto timeline; metadata/tags | browser | media explorer | **Pool** | Library + Recent gens + Stems tabs (separate; no unified drag source) → unify |
| 8 | **Snap/grid/quantise** — align to beats/bars, snap modes | ✓ | ✓ | ✓ | none |
| 9 | **Mixer** — faders, sends, buses, master, metering | ✓ | ✓ | ✓ | none → per-track gain/pan first, sends later |
| 10 | **Export/render** — mixdown to file, stem bounce, render-in-place | ✓ | ✓ | ✓ | combine (1-D mixdown) → generalise |
| 11 | **Project file** — session doc referencing media by path/hash; all edits non-destructive | .als | .RPP (text!) | .cpr + Pool | sidecar metadata pattern → JSON project |
| 12 | **Undo/redo** across every edit | ✓ | ✓ | ✓ | none → build |

Notable specifics worth stealing:

- **Cubase's Pool** is exactly the user's idea: one explicit media collection
  the project draws from. Our Library manifest + stems tree *is* the pool; it
  just needs to be draggable.
- **Reaper's items** are the cleanest clip model: source file + offset +
  length + takes. Adopt verbatim as our clip schema (minus takes for now).
- **Ableton's warp modes** (beats / tones / productive…) are the reference for
  time-stretch UX: a per-clip "stretch mode" (tape vs preserved-pitch vs
  rhythmic) rather than one global setting.
- **Reaper's .RPP is plain text** — validation that a JSON project file is
  perfectly conventional (and ours can stay human-editable, matching the
  existing save/load-metadata pattern).

---

## 3. Mapping onto mscbox assets

| Arrange concept | Source in mscbox |
|---|---|
| Pool: music | Library manifest (`data/manifest.json`, 90+ tracks, captions) |
| Pool: generations | `data/generated/` + sidecar metadata (prompt/seed/settings) |
| Pool: stems | `data/stems/<split>/` + `meta.json` (source, model, training marks) — tree: track → split → stems |
| Clip identity | path + sha256 (same pattern as caption export / gen metadata) |
| Playback serving | `/files/{name}`, `/stems/{folder}/{file}` already exist |
| Background work | jobs infra (`/api/jobs/{id}`, cancel, log streaming) — mixdowns & stretching run as jobs |
| Quick stitch | combine tray stays as the 1-D shortcut; Arrange is the 2-D generalisation |

---

## 4. Information architecture

**New top-level tab `Arrange` (`#/arrange`)**, alongside Library / Stems /
Generate / Train / Settings. Layout (desktop-first, responsive like the rest
of the app):

```
┌────────────────────────────────────────────────────────────────────┐
│ transport: ▶ ■ ⟲ | pos 1.1 | 120 BPM | ♩ metronome | snap | zoom |
│            project ▾ (new/open/save/export)                        │
├──────────────┬─────────────────────────────────────────────────────┤
│ POOL         │  ruler: |1|2|3|4|  (bars:beats)                    │
│ ▸ Library    │  ┌─Track 1 ────────────────────────────────────┐   │
│   92 tracks  │  │ [clip aaaa][clip bbbb]      A———————B loop │   │
│ ▸ Generations│  ├─Track 2 ────────────────────────────────────┤   │
│ ▸ Stems      │  │      [drums stem]                          │   │
│   ▾ ABST001  │  │        [bass stem]                         │   │
│     🥁drums  │  └─────────────────────────────────────────────┘   │
│     🎸bass   │  inspector (selected clip): start/end, gain,       │
│     🎤vocals │  fades, stretch mode, source info                  │
└──────────────┴─────────────────────────────────────────────────────┘
```

- **Pool sidebar** lists Library / Generations / **Stems as a tree**: each
  split expands to its stems (🥁 drums, 🎤 vocals, …) — drag either the whole
  track or an individual stem. "Enable" = the split exists on disk (already
  true); the tree just surfaces it. Search/filter reuses library patterns.
- **Timeline**: canvas-rendered (matches the existing dark UI and the
  spectrogram work; avoids a heavy dependency). Ruler in bars:beats at the
  project BPM; track headers (name, mute/solo, gain); clip lanes with
  waveforms; A/B loop brace; drag-and-drop from pool via pointer events.
- **Inspector**: numeric trim (start/end), gain, fade-in/out, stretch mode,
  source path/hash, "open in stems player".
- **Project model** (JSON, `data/projects/<name>.boxp`):

```json
{
  "version": 1, "name": "song-sketch-1", "bpm": 120,
  "loopAB": {"a": 0.0, "b": 16.0},
  "tracks": [
    {"id": "t1", "name": "Beat", "gain": 0.9, "pan": 0.0, "mute": false,
     "clips": [
       {"id": "c1", "src": "generated/x.wav", "sha256": "…",
        "start": 0.0, "length": 8.0, "srcOffset": 0.0,
        "gain": 1.0, "fadeIn": 0.05, "fadeOut": 0.2,
        "stretch": {"mode": "off", "rate": 1.0, "pitch": true}}
     ]}
  ],
  "master": {"gain": 1.0}
}
```

  Media referenced by path + hash (irrefutable, same as caption export). The
  project never modifies source files — all edits live in the JSON.

---

## 5. Phased feature spec

### Phase A — Arrange MVP  *(the "decent DAW interface" milestone)*

Acceptance criteria:

- [ ] New **Arrange** tab; project create / open / auto-restore last session
- [ ] Pool sidebar: Library, Generations, Stems **tree** (track → split → stems); drag any item onto the timeline
- [ ] Add / remove / rename tracks; mute + solo per track
- [ ] Clips: drag to move, drag edges (and numeric inspector) to **trim start/end**, per-clip gain, default small fades
- [ ] **A/B loop markers** + looped playback; position readout in bars:beats
- [ ] **Metronome**: click at project BPM with downbeat accent, count-in option, "click only in loop" option
- [ ] Multi-track synchronised playback (Web Audio, see §6); waveform display per clip
- [ ] Basic zoom / horizontal scroll
- [ ] **Mixdown export** to WAV via server-side render job → lands in Recent generations with sidecar
- [ ] **Project save/load** as JSON (`.boxp`); project list in the tab

### Phase B — make it pleasant

- [ ] **Time stretch** per clip: rate + pitch-preserve (offline server-side render; see §6 options) and a "tape mode" (instant `playbackRate`, pitch shifts) as the cheap knob
- [ ] Snap to grid (beat/bar), quantise moves; track height & clip colour/labels
- [ ] **Undo/redo** (command stack over project state)
- [ ] Project browser: list / rename / duplicate / delete projects
- [ ] Stem bounce (export each track separately) + pan in mixdown
- [ ] Crossfade handling for overlapping clips on one track

### Phase C — MIDI & sampling

- [ ] **MIDI tracks**: piano-roll editor (canvas), draw/move/quantise notes, `.mid` import (`mido`, MIT)
- [ ] **Instrument rendering**: FluidSynth + a SoundFont rendered server-side to WAV clips (preview via the same renderer; latency acceptable for arrangement work). **Soundfont plan (Q5)**: (a) Settings option to point at any user-owned `.sf2`/`.sf3`; (b) offer **GeneralUser GS** (261 presets + 13 drum kits, ~30 MB, Licence v2.0 — unrestricted use incl. commercial, fine to bundle/download) as the built-in default, downloaded on first use like models. Licence text to be added to THIRD_PARTY_NOTICES when bundled
- [ ] **Sampler**: pool audio → pitched playback per MIDI note (slice-to-keys later)
- [ ] **Voice**: SVC onto vocal stems (SoulX-Singer candidate from the v0.2 roadmap) + ACE-Step lyrics flow feeding Arrange clips

### Phase D — the proper stuff

- [ ] **Built-in FX**: EQ / compressor / reverb / delay / limiter per track + master (Web Audio for preview; render parity via Python DSP or OfflineAudioContext — decide when we get there)
- [ ] Sends / aux (return) tracks, buses
- [ ] **VST3/CLAP hosting** via a native sidecar (Rust `vst3`/CLAP or JUCE host): CLAP first — simpler ABI, and our tooling already validates CLAP/VST3 plugins
- [ ] Automation (clip/track parameters over time)
- [ ] **Session/launch view** (Ableton-style performance mode) reusing the same engine + a Tauri MIDI bridge (`midir`) for controllers
- [ ] Audio input recording + comping/takes

---

## 6. Technical design

**Playback engine — Web Audio API** (works identically in browser mode and the
Tauri webview):

- Each clip = one `AudioBufferSourceNode` scheduled on the shared `AudioContext`
  clock; trim = start-offset + duration on the node (non-destructive, free).
- Transport uses the standard lookahead-scheduler pattern (timer ~25 ms,
  schedule ~100 ms ahead) so loops, metronome and clips stay sample-locked.
- Clips are fetched from the existing `/files/…` and `/stems/…` endpoints and
  decoded lazily on first play (a 10-min stereo WAV ≈ 115 MB as AudioBuffer —
  fine; very long projects get lazy decode + eviction).

**Waveforms** — peaks precomputed server-side (min/max per pixel bucket,
cached under `data/peaks/` keyed by file hash), drawn on canvas. Keeps the UI
consistent with the spectrogram work and avoids wavesurfer.js per-clip DOM
weight at high clip counts.

**Metronome** — oscillator clicks scheduled on the transport clock; accent on
the downbeat; optional count-in.

**Time stretch options** (decision in §8):

| Option | Quality | Cost | Licence | Notes |
|---|---|---|---|---|
| `playbackRate` (tape) | pitch shifts | free | — | instant knob, rough ideas |
| ffmpeg `atempo` (+chain >2×) | decent, pitch-preserved | fast | LGPL/GPL per build | likely already available; artifacts at extremes |
| librosa phase-vocoder | decent | slow (pure Python) | ISC | no native deps |
| **Bungee CLI** | very good (phase-vocoder; published A/B comparisons) | subprocess | MPL-2.0 | **chosen high-quality option** — see below |
| Rubberband CLI | best (industry std) | subprocess | GPL-3 (fine as separate process, like ffmpeg) | kept as fallback if Bungee's CLI proves insufficient |

**Decision (Q1): tape + ffmpeg `atempo` as the zero-friction defaults; Bungee as
the optional high-quality engine, downloaded on first use.** Why Bungee over
Rubberband: MPL-2.0 (more permissive than GPL-3), actively developed
(v2.4.43, Dec 2026), and Ableton maintains their own fork
([Ableton/bungee](https://github.com/Ableton/bungee)) — a strong industry
signal. Bungee is C++-only (no Python bindings) and ships source tarballs,
so distribution follows the models pattern: build its small CLI
(`cmd/main.cpp`, streaming mode) as part of mscbox's existing 4-target
release CI and fetch the per-platform binary on first use. Also worth a
spike: [JeffreyCA/bungee-web](https://github.com/JeffreyCA/bungee-web) —
Bungee packaged as a WASM AudioWorklet (MIT) — for pitch-preserved
*real-time preview* stretching; young project (0★), experimental only.

**Mixdown export — server-side render (numpy + soundfile)** as the source of
truth: positions, trims, gains, fades, pan applied deterministically → WAV.
With no FX in Phase A/B this is *exactly* what the preview plays, so
WYSIWYG holds trivially, and it scales to long projects and runs through the
existing jobs infra with progress. Revisit in Phase D when FX/automation
arrive (port FX to Python DSP, or switch preview to `OfflineAudioContext`
renders for parity).

**Project format** — JSON `.boxp` (§4; extension chosen per Q3 — zero
collisions found in GitHub code search or file-extension databases; `.boxproj`
noted as fallback), human-editable like Reaper's .RPP,
versioned for migrations, media by path+sha256. Save/load endpoints follow the
existing metadata save/load pattern.

---

## 7. Spikes to validate before building

1. **Multi-track sync & trim precision** in the Tauri webview on Windows
   (WebView2), macOS (WKWebView) and Linux (WebKitGTK) — drift, start
   latency, suspend/resume behaviour.
2. **Decode performance** for long WAVs and many simultaneous clips (memory +
   first-play latency); decide lazy-decode eviction thresholds.
3. **Peaks precompute cost** over a 100-track library + stems (one-off job,
   incremental on new files).
4. **FluidSynth + SoundFont licensing** (GeneralUser GS terms; FluidR3) and
   render fidelity for the MIDI phase.
5. **Bungee CLI distribution** — build `cmd/main.cpp` in the release CI matrix
   (Windows/Linux/macOS) and download on first use (pattern already exists for
   models); verify the CLI can do file→file `atempo`-style renders. Fallback:
   Rubberband CLI. Optional second spike: **bungee-web** (WASM AudioWorklet)
   for real-time pitch-preserved preview.

---

## 8. Decisions (resolved 2026-12-30)

1. **Time stretch default** — ✅ tape (`playbackRate`) + ffmpeg `atempo` as
   zero-friction defaults; **Bungee** (user suggestion) chosen as the optional
   high-quality engine — MPL-2.0, active, Ableton fork; CLI built in our release
   CI, downloaded on first use. Rubberband kept as fallback. See §6.

2. **Server-side mixdown** as the export source of truth — ✅ approved
   ("bouncing audio is a normal operation for a DAW").

3. **Project extension** — ✅ **`.boxp`** (user's first choice; collision check:
   0 GitHub code-search hits, not listed in file-extension databases; `.boxproj`
   remains the documented fallback).

4. **Combine tray** — ✅ kept alongside Arrange as the quick 1-D shortcut; no
   work on it for now ("not worry about that for the time being").

5. **MIDI soundfont** — decided as a two-track plan (see Phase C): users can
   point at any owned `.sf2`/`.sf3`, **and** GeneralUser GS is offered as a
   built-in default download. *Use case explained:* in Phase C, MIDI tracks in
   Arrange hold piano-roll notes; FluidSynth renders those notes through a
   SoundFont (an instrument sample bank — GeneralUser GS has 261 presets + 13
   drum kits) to real audio clips on the timeline. That's what lets you sketch
   and arrange with actual instrument sounds — piano, drums, strings — without
   any VSTs. Without a soundfont the MIDI track is silent. GeneralUser GS
   Licence v2.0 permits unrestricted use incl. commercial and bundling.

6. **Phase A scope** — ✅ stays as specced. Terms glossary (Cubase equivalents,
   per the user's note): *ripple editing* = moving/trimming one clip
   automatically shifts everything after it (Cubase has this too — deliberately
   later); *region blocks* = named ranges for rearranging chunks (Cubase
   *Regions*, Ableton arrangement markers — later); *recording* = mic input +
   comping/takes (later).

7. **Tab name** — ✅ **"Arrange"**.

---

## 9. Phase A user guide (shipped)

The Arrange tab (nav: **Arrange**, hash `#/arrange`) is live. How it works:

**Asset pool** (left sidebar) — collapsible, filterable sections listing
Library tracks, Generations (incl. previous mixdowns) and a Stems tree
(every split on disk, expandable to its vocals/drums/bass/other stems).
Drag any item onto the timeline to create a clip; dropping below the last
track creates a new track there. Dropped clips get 20 ms fades and a length
from the source's real duration (peaks API).

**Timeline** — bars:beats ruler, beat/bar grid, snap off/beat/bar (select in
transport bar). Drag clips to move (incl. cross-track); drag clip edges to
trim — trimming the start shifts the source offset so you reveal later parts
of long recordings. Hold **Shift/Alt** while moving or trimming to bypass
snap for fine edits; edge grab zones are 14 px and use magnetic snapping
(catches only near grid points). Fade handles at clip corners.
Zoom: +/− buttons or Ctrl+wheel anchored at cursor; *Fit* shows the whole
project. Click the ruler to seek / drag to scrub. Clips with missing source
files render red and are skipped at render time. Waveforms are drawn from
server peaks at 200 buckets/second with per-pixel interpolation.

**Handling** — right-click a clip for a context menu: *Slice mode…*
(arms a scissors cursor — click a clip to cut it there; cuts snap to the
grid, Shift/Alt for an exact cut, and the tool stays armed for repeated
cuts until Esc or right-click; the right piece carries the rate-corrected
source offset, both seam sides get 6 ms micro-fades so cuts don't click),
Duplicate, Delete clip, *Tempo match… (src BPM)* and *Loop from clip*.
Right-click the ruler or a lane for *Set loop A/B here*, *Clear loop* and
*Add track*. **Hold space** (~200 ms) to scrub — drag anywhere on the
timeline to scan the playhead; release to exit, quick tap = play/stop.
**Shift-drag on the ruler** defines a temporary selection region (warm amber
tint, distinct from the loop); right-click it for *Loop this region*, *Slice
clips at region edges* and *Clear region* — the quick way to isolate what
sits inside or outside a selection. Region edges are individually draggable,
and a Shift-click on the ruler clears the region. Loop A/B markers are
draggable grab handles in the ruler (snap-aware; Shift/Alt = fine). Trims
use magnetic snapping (catches only near grid points), 14 px edge zones,
and the grip under the cursor lights up before you grab it; the inspector's
start/length/offset fields update live while trimming.

**Track headers** — rename (click the name), M / S (mute/solo), gain, ✕ delete.

**Clip inspector** (right panel, on clip select) — numeric start, length,
source offset, gain, fade in/out, tempo match (src BPM); duplicate and
delete buttons. Playback runs through a soft master limiter (−1.5 dBFS,
12:1) so stacked clips can't clip and crackle.

**Tempo match** — enter a clip's original BPM and it is tape-stretched to
the project tempo (rate = projBpm / srcBpm, pitch follows like vinyl,
clamped ×0.25–×4). Honoured by both Web Audio playback (`playbackRate`) and
the server-side mixdown render (consume rate× source, linear-resample back
to timeline length). Blank = original speed. Proper elastic
(pitch-preserving) stretch arrives with Bungee in Phase B.

**Transport** — play/stop (space) via Web Audio with a lookahead scheduler;
each clip is prefetched and decoded, routed through per-clip fades → track
pan → master. Loop A–B (set with ⟦ A / B ⟧), metronome (♩, downbeat accent)
with project BPM, count-in (one bar pre-roll). Playhead readout shows
bars:beats · time.

**Projects** — `.boxp` JSON files in `data/projects/`. Save (Ctrl+S),
Open… (lists saved projects), ✕ delete. Last project auto-restores via
localStorage. Unsaved changes marked • beside the project name.

**Render mixdown** — POSTs a server-side job (`mscbox.arrange.render_project`):
solo/mute, trims, linear fades, clip×track gain, equal-power pan, master
gain, peak>1.0 auto-scale (logged), resampled to 44.1 kHz float WAV.
Output lands in `generated/arrange-<slug>-<stamp>.wav` with a sidecar
(`prompt: "Arrange mixdown — <name>"`) so it appears in Recent generations.

**API** — `GET/PUT/DELETE /api/arrange/projects/{name}`,
`GET /api/arrange/projects`, `GET /api/arrange/peaks?src=` (cached envelope
in `data/peaks`), `GET /api/arrange/file?src=` (streams any locator),
`POST /api/arrange/render` → job. Locators: `generated/<f>`,
`stems/<split>/<f>`, `lib/<relpath>`.

**Keyboard** — space tap play/stop, space hold scrub, Del delete clip,
Ctrl+S save, Esc exit scissors / close context menu / clear region /
deselect clip.

Website mirror: `website/arrange.html`.

---

*See also: `V02_ROADMAP.md` (Phases 3–5), `stems.md` (splitting today),
`your-influence.md` (adapters feeding the pool).*