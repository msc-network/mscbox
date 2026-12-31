# Changelog

All notable changes to mscbox are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Arrange tab — timeline DAW (Phase A MVP)** — a new "Arrange" tab turns mscbox into a workspace, not just a generator. Drag clips from your library, generated tracks and stems onto a multi-track timeline and compose them:
  - **Timeline editing** — drag & drop from the asset pool (with stem tree), move clips across tracks, trim edges with source-offset compensation, fade in/out handles, per-track rename / mute / solo / gain, clip inspector with numeric start / length / source offset / gain / fade controls plus duplicate & delete
  - **Transport** — bars:beats ruler, beat/bar grid, snap (off / beat / bar), loop A–B with count-in, metronome with downbeat accent, Web Audio playback with lookahead scheduling, and server-computed waveform envelopes drawn on every clip
  - **Projects** — save / open / delete `.boxp` project files (stored in `data/projects`), with the last project auto-restored on launch
  - **Mixdown render** — render the arrangement server-side to a WAV (solo/mute, trims, fades, pan, master gain, peak-safe auto-scale) that lands in Recent generations like any other output
  - **Keyboard** — space = play/stop, Del = delete clip, Ctrl+S = save, Esc = close menu / clear region / deselect

- **Tempo match (Arrange)** — enter a clip's original BPM in the inspector and it's tape-stretched to the project tempo (pitch follows, like vinyl); the rate is honoured by both Web Audio playback and the server-side mixdown render. Blank = original speed
- **Fine editing (Arrange)** — hold Shift or Alt while moving/trimming to bypass snap for frame-accurate edits; clip edge grab zones widened for easier trimming
- **Arrange handling — right-click menus, draggable loop markers, region select** — the timeline now behaves like a DAW's:
  - **Right-click menus** — right-click a clip for *Slice at cursor* (splits it in two — the right piece carries the rate-corrected source offset and keeps the fade-out, the left piece keeps the fade-in), *Duplicate*, *Delete clip*, *Tempo match… (src BPM)* and *Loop from clip*; right-click the ruler or a lane for *Set loop A/B here*, *Clear loop* and *Add track*
  - **Region select** — Shift-drag on the ruler to define a temporary selection region; its right-click menu offers *Loop this region*, *Slice clips at region edges* (the quick way to isolate what's inside or outside a selection) and *Clear region*. Region edges are individually draggable; a Shift-click on the ruler clears the region
  - **Draggable loop A/B markers** — the loop brace now has grab handles: drag A or B directly in the ruler, snap-aware with Shift/Alt for fine moves
  - **Trim feedback** — the grip under the cursor lights up and widens before you grab it, so you can see exactly which edge you'll trim

### Changed
- **Arrange playback cleanup** — four crackle/distortion sources fixed: fade ramps restarting at every lookahead-segment boundary (each 250 ms scheduling window dipped the gain toward silence — the envelope is now a continuous function of clip time, so mid-clip segments play at full level), overlapping duplicate segments when scheduling fell behind (segments now shorten instead of doubling up), hard clipping when summed clips exceeded 0 dBFS (a soft limiter now sits on the master chain, and the mixdown render keeps its peak auto-scale), and blocky waveforms at high zoom (envelope resolution raised from ~40 to 200 buckets/second with per-pixel interpolated drawing; existing peaks caches rebuild automatically)
- **Arrange cursor feedback** — the timeline cursor now shows the operation under the pointer: grab/grabbing over clips, ew-resize over trim edges and loop/region handles, crosshair on the ruler for seeking
- **Arrange UI polish** — roomier asset pool (wider sidebar, taller items, smaller section labels), and the snap select, BPM input, pool filter and all clip-inspector inputs now use the app's standard input styling instead of bare browser defaults

## [0.3.0] - 2026-12-30

### Added
- **Stem Fission separation** — Meta's state-of-the-art source separation model (MIT, released Dec 2026) is now a separation-model choice alongside demucs: **Stem Fission Large** (vocals/drums/bass/other — human-rated quality on par with ground-truth stems, ~7 GB VRAM at bf16), **Stem Fission Small** (~40× faster, ~4 GB VRAM) and **Stem Fission Dereverb** (splits an isolated vocal into dry vocal + reverb). Stem Fission models expose a **Quality** setting (medium / high / highest — refinement passes and overlap coverage) that replaces the demucs overlap slider; the UI shows whichever control fits the selected model. Weights download automatically into mscbox's models folder on first use (Large ~4.1 GB, Small ~1.8 GB). The `stem-fission` package (pinned commit) installs itself on first use; a 30 s clip separates in ~10 s (Small) / ~40 s (Large, high) on an RTX 4090
- **Stem splitting is now a first-class feature**: a new **Stems tab** lists every split on disk with a stem-type filter (vocals / drums / bass / other / reverb), per-split actions (open player, re-split, open folder, delete) and a **training selection** — pick a stem type and tick splits (individually or *Select all visible*) to mark stems as training material for the upcoming train-on-stems workflow; selections persist in each split's `meta.json` (`POST /api/stems/<name>/training`)
- **Split settings dialog** — every ✂ (and every re-split) now opens a dialog pre-filled with your global separation defaults, so you can accept or tweak model/quality/overlap per split instead of running once and re-running to change settings
- **Global separation defaults in Settings → Stem separation** — separation model (incl. all three Stem Fission models), Stem Fission quality and demucs overlap now persist server-side (`sep_model` / `sep_quality` / `sep_overlap` in settings) and drive what the split dialog opens with
- **Spectrogram in the stems player** — selecting a stem renders a log-frequency spectrogram (40 Hz–16 kHz) of it, so you can see what landed in each stem before using it
- **Train on stems** — stems marked for training on the Stems tab train as dedicated stem adapters via a new **Dataset** selector on the Train tab (Library tracks / Marked stems, choice persisted); mainline library adapters are untouched and stem-trained adapters are marked 🎛 in the adapter list. **MusicGen**: marked stems prepare into their own separate dataset (`data/stem_clips/`), captioned `"<stem> stem"` plus the source track's caption when available; changing a selection flips the stems dataset to stale and unmarked stems get their prepared clips and token caches pruned on the next prepare. **ACE-Step**: stages the original stem wavs directly (full length, unique staged names, same captions with BPM/key mining) — no prepare needed; focused stem sets like drums-only are exactly what ACE-Step adapters show best
- Docs and website updated: `docs/stems.md` and mscbox.com/stems.html rewritten for the Stems tab, split dialog, global settings, training selection and spectrogram; Stem Fission moved from "next" to shipped; retraining guide gains a *Training on stems* section

### Changed
- **Stem Fission now installs on first use, not as a wheel dependency** — PyPI rejects direct-URL (`git+https`) dependencies in package metadata, which made the v0.3.0 PyPI publish fail with “Can't have direct dependency”. The pinned commit is now installed on demand the first time a Stem Fission split runs (via uv when present, otherwise a bootstrapped pip; GitHub tarball, so no git needed) and its progress streams into the split's job feed. Contributors can pre-install it with `uv pip install "stem-fission @ git+https://github.com/facebookresearch/stem-fission@68b464ecb92f6d6b60747e52a46279b77e401db5"`
- **ACE-Step engine now installs from mscbox's fork** — [msc-network/ACE-Step-1.5](https://github.com/msc-network/ACE-Step-1.5), a mirror of ACE-Music/ACE-Step-1.5 kept in sync with upstream and carrying mscbox's engine-side fixes (PEFT-aware adapter switching, base-decoder backup and recovery). Fresh installs get the patched engine automatically; existing installs are unaffected and remain fully supported via the automatic engine-restart fallback above

### Fixed
- **ACE-Step adapter switching (LoRA ↔ LoKr) no longer wedges** — after an ACE-Step training run the engine could be left with its decoder PEFT-wrapped, so the next adapter swap failed with “LoKr cannot be added as a second adapter…” followed by “Base decoder backup not found”, blocking LoRA↔LoKr switching until a manual engine restart. mscbox now recovers automatically: if an unload or load fails while switching adapters, it restarts the ACE-Step server (killing even an orphaned listener by port) and retries once, logging each step to the job feed. The engine checkout is patched too (PEFT-aware unwrapping after training, base-decoder backup when a decoder arrives already wrapped, best-effort unload recovery), so switching normally works without any restart
- `#/stems` links now actually navigate to the Stems tab (the hash router didn't know the tab existed)
- A caption landing via single-track auto-captioning now re-arms that row's clear-caption button — previously it stayed disabled until a refresh (e.g. after replacing a low-confidence CLAP suggestion with MOSS); clearing a caption also re-disables the button immediately
- Stem chips on the Stems tab toggle training selection on click directly — no more filter-then-tick dance (🎚 still opens the player); selected chips show a ✓
- Long-job status (captioning progress etc.) now also appears in a floating, accent-bordered box pinned to the corner of the viewport, so it stays visible when scrolled away from the toolbar; errors render in red

## [0.2.0] - 2026-12-29

### Added
- **Stems & Combine guide** — a new docs page (website + `docs/stems.md`) covering stem splitting, the waveform stems player, separation settings and the combine tray, linked from the docs hub and every guide's sidebar; README features/roadmap updated to match
- **Lyrics field for ACE-Step generation** — the Generate page gains a lyrics textarea (shown only when ACE-Step is selected). Use structure tags like `[verse]` / `[chorus]` / `[bridge]`; the lyrics are sent to the engine for lyric-conditioned generation, recorded in the clip's sidecar metadata, and saved/restored with generation settings and the clip reuse button. Leave empty for instrumentals
- **Stem splitting via demucs** — a new ✂ button on Recent generations splits a clip into vocals / drums / bass / other stems (htdemucs, Meta, MIT). Runs as a background job with live progress; stems land in `data/stems/<name>/` with a `meta.json` sidecar recording the source, model and stems. The `demucs` package joins the `[ml]` extra (separation weights download on first use, a few hundred MB); a 90 s clip separates in seconds on a 4090. The `/api/stems` endpoint also accepts any wav path, so library tracks can be split too — stems are the input for the upcoming combine/timeline work
- **Stems viewer modal** — ✂ now opens a stems player: every stem is playable in-place, individually downloadable, and a **📂 Open folder** button reveals the stems directory in your file manager (new `/api/reveal` endpoint; opens on the machine running mscbox). Already-split clips open the viewer instantly without re-splitting. New `GET /api/stems` lists every split on disk and `GET /stems/<name>/<stem>.wav` serves the audio
- **Waveform stems player** — the stems modal is rebuilt around a vendored wavesurfer.js (BSD-3, bundled for offline desktop use): a scrubbable waveform with a proper play/pause transport and time readout, click a stem row to load & play it (active row highlighted), no more fragile per-row play buttons. New per-split management: **↻ Re-split** re-runs the separation with your chosen settings, **🗑 Delete** removes the stems from disk (new `DELETE /api/stems/<name>`), and **📋 Copy path** copies the stems folder path — useful when Open folder can't reach your machine (remote/web setups), where the error now also says so inline. History rows show 🎚 once a clip's stems exist (✂ otherwise), so split state is visible at a glance
- **Separation settings** — a *Separation settings* disclosure in the stems modal exposes the demucs model (htdemucs, htdemucs_6s ±guitar/piano, htdemucs_ft, or mdx_extra_q 2-stem vocal separation) and the segment overlap crossfade (0–0.9, higher is smoother at segment seams but slower); both persist between sessions and apply to the next split / re-split. `split_stems()` and `POST /api/stems` accept the `overlap` parameter
- **Library-track stem splitting** — every library row now has a ✂ button that splits the full track (not just generated clips) into stems with the same job/progress flow and opens the stems player when done; the ✂/🎚 icon state now covers library rows too. The manifest API exposes each track's absolute path so the separation can run on any library file
- **Combine tray (stitch clips)** — a new 🧩 button on Recent generations adds/removes a clip in a persistent combine tray above the list (reorder ◀▶, remove ✕, survives refreshes, auto-prunes deleted clips). **🧵 Combine** runs a new `POST /api/combine` job that stitches the tray clips into one wav with an equal-power crossfade at each seam (configurable 0–1000 ms, default 80), resampling to the first clip's rate when needed. The result is saved as a normal generation (`combine-<timestamp>.wav`) with sidecar metadata recording the sources and crossfade, so it plays, deletes and lists like any other clip

### Fixed
- **Library actions column too narrow** — with five buttons per row (auto-caption · clear · play · stems · remove) the fixed-width actions cell squeezed the ✕ onto a second line under the track title; the library actions column is wider now so every row keeps its buttons on one line and the title/info sit further right
- **Combine tray ◀ ▶ buttons hard to hit / silent no-ops** — the tray chip buttons are the same size as the app's other icon buttons again (they had been shrunk to 19×17 px), and ◀ on the first clip / ▶ on the last clip are now visibly disabled with an explanatory tooltip instead of silently doing nothing

## [0.1.5] - 2026-12-22

### Added
- **ACE-Step training pipeline** — the Train page now has a *Train engine* selector: besides MusicGen clip-LoRA you can train **ACE-Step LoRA or LoKr adapters directly on the full tracks** in your library, using their captions (no prepare/tokenize needed). mscbox stages the dataset automatically (hard-linked audio + caption/annotation files, with BPM/key mined from your captions), then drives the ACE-Step server's training API end to end: dataset scan → tensor preprocessing with `n/m` progress → training with live epoch/loss updates → the finished checkpoint is saved into the shared adapter library with full metadata. Stop training works mid-run (checkpoints save every few epochs, so progress is never lost). Epoch defaults are method-aware (LoKr ~50, LoRA ~10) because one epoch is a full pass over your whole library — the ACE-Step docs' 500-epoch default assumes a small demo set, and per-epoch cost scales with library size
- **ACE-Step adapters in the adapter library & Generate page** — trained ACE-Step adapters list alongside MusicGen ones (with an Engine column showing method, epochs and track count, and delete support); the Generate page's Adapter dropdown now shows the selected engine's adapters, loads/unloads them on the ACE-Step server automatically per generation, and offers a **LoRA strength** control to blend an adapter with the base model. Last-used adapter is remembered per engine
- **musicgen-large & musicgen-stereo-large base models** — both are now selectable on the Train page and as the default in Settings, and appear in the model manager with size/installed status. Stereo-large generates true two-channel audio; training on it re-encodes clips once with 8-codebook stereo tokens (cached separately from the mono token cache, mono clips duplicated to both channels, encoded on demand during training). Download progress for the new multi-GB models streams into the job log like the others
- **All audiocraft/HF downloads stay in the mscbox models folder** — EnCodec (loaded via transformers since audiocraft 1.2) previously ignored the configured models folder and re-downloaded into `~/.cache/huggingface`; both `AUDIOCRAFT_CACHE_DIR` and `HF_HUB_CACHE` now point at the Settings model folder
- `mscbox train --base-model <small|medium|large|stereo-large|<hf id>>` and `mscbox tokenize --base-model …` CLI options
- **ACE-Step 1.5 as an alternative generation engine** — the Generate page now has an Engine selector: generate with MusicGen (+ your adapters) or with ACE-Step 1.5. ACE-Step runs in its own managed environment (a separate Python install keeps the two stacks from clashing) as a hidden local API server that starts automatically on the first ACE-Step generation and stops with the app. A new **Engines** section in Settings handles one-click install (engine + default model checkpoints, ~13 GB with live log), server start/stop, and choosing the engine folder (default: mscbox home / acestep). ACE-Step generation exposes inference-steps (Turbo sweet spot: 8), optional BPM and key hints, and its clips appear in Recent generations labelled "ACE-Step" (extend chaining remains MusicGen-only). Saved generation settings now include engine, steps, BPM and key
- **Dedicated default models folder & "Move models…"** — mscbox now keeps its downloads in its own `models/hub` folder instead of the shared Hugging Face cache, so unrelated tools' models no longer appear in the model manager. A new **Move models…** button in Settings moves every downloaded model to another folder in one click (per-model progress in the status line; the job survives a UI refresh) — handy when a drive is full or you keep models on a second disk
- **Discover models — Hugging Face search & download in Settings** — search any text-to-audio model on Hugging Face (sorted by downloads), see size / download / like counts and a gated badge, and download straight into your model folder with per-file progress. Downloads are resumable (cancel and re-download to continue) and cancellable mid-flight. Downloaded models appear in the model manager as extras and delete like any other model
- **Optional Hugging Face token** — a token field in Discover (stored server-side in your local settings only, never bundled or committed) for gated models; blank means anonymous
- **Settings tab redesigned into a two-column layout** — a sticky side panel with section navigation (Model settings / Downloaded models / Discover models / Terms & License) beside the options, collapsing to a single column on narrow viewports
- **Model manager** — Settings now lists every model mscbox knows about (both base models, CLAP, MOSS 4B/8B) with its real on-disk size and an Installed badge, plus a **Delete** button per model to reclaim disk space (guarded while a job is running; re-downloads on next use). The caption-engine "installed" probe is now a real disk check instead of a hardcoded value
- **Models-folder override** — a *Models folder* setting (with native folder picker) lets you point mscbox at an existing Hugging Face hub cache so it reuses already-downloaded models instead of fetching them again; leave it empty for the default cache
- **Pluggable caption engines** — Settings now has a *Caption engine* selector: the fast CLAP phrase-scorer (default, no download) or either **MOSS-Audio** variant — **4B** (~10 GB) or the larger **8B** (~16 GB, needs ~17 GB VRAM) — which write free-form descriptive captions (genre, mood, instrumentation, tempo feel, production) instead of picking from a fixed vocabulary. MOSS weights download on first use with progress shown in the auto-caption log; per-track captioning explains itself if the model isn't installed yet. Model code vendored under `mscbox/moss/` (Apache-2.0)
- Caption export/import in the Library toolbar: **Export captions** downloads every caption and tag as a portable JSON file (keyed by content hash, with filename for humans); **Import captions** re-applies it to matching tracks after a library reset or on another machine — hashes are authoritative, filenames are the fallback, and you choose overwrite-vs-fill-blanks at import time
- `docs/FEATURE_IDEAS.md` — running wishlist so good ideas stop getting lost between sessions
- **ACE-Step training findings & caveats documented** — a new section in the Retraining Guide (docs + website) covering early-test results: ACE-Step runs are much slower than MusicGen clip-LoRA, large mixed libraries (90+ tracks) yield only subtle adapters, and small stylistically-consistent subsets (~10–30 tracks) work far better. The Train page now shows the same expectations note when ACE-Step is selected, with a clear disclaimer that MusicGen remains the default engine for quicker, more immediately audible results

### Changed
- **ACE-Step method labels corrected** — LoKr is no longer labelled "(fast)": it converges in fewer epochs than LoRA but each epoch is expensive, so wall-clock runtimes are substantial either way
- **ACE-Step training: full parameter exposure & visible subsets** — the Train page gains an *Advanced parameters* disclosure exposing every ACE-Step tuning knob: adapter dim/alpha (LoRA rank / LoKr linear dim), LoRA dropout + FP8, LoKr Kronecker factor / Tucker / scalar / DoRA options, gradient accumulation, seed, gradient checkpointing and the checkpoint interval — anything left blank keeps the engine's own default (no gatekeeping). The Train page also now shows **how many included tracks will be trained on**, and the Library's per-track exclude (✕) is the explicit subset selector — a stylistically consistent subset trains a more recognisable adapter than a mixed discography. The LR tooltip documents the engine's built-in warmup→cosine schedule (a schedule picker isn't exposed by ACE-Step yet)
- Auto-captioning now **persists its suggested phrases as keyword tags** on each track (previously computed and discarded). Tags feed the prompt-helper chips and appear in caption exports. "Auto-caption all" targets any included track missing a caption *or* tags, so existing libraries can be backfilled with one click
- **MOSS captions become usable tags**: free-form MOSS prose is mined into reusable prompt hints — tempo (`"120 BPM"`), key (`"key of C minor"`), vocal status, plus genre/mood/instrument/production keywords — using deterministic text extraction (no extra model downloads). Tags land in the existing manifest `tags` list
- **Caption progress is now visible and live**: single-track captioning keeps a persistent status message until it finishes; batch captioning reports `n/m` progress and **fills each track's row as soon as its caption lands** instead of only refreshing at job end (works for all engines)
- **Single-track auto-captioning runs as a job with live progress**: the one-time CLAP/MOSS model download now streams per-file progress (`downloading laion/clap-htsat-fused — file 2/6 …`) in the status bar instead of the request silently stalling for minutes; the job also survives UI waits and reports real errors instead of HTTP timeouts
- **Tags sync with manual caption edits**: saving any caption (typed by hand or auto-captioned) automatically re-mines that track's tags with the same NLP used for MOSS output — write MOSS-style prose by hand and still get structured hints (`72 BPM`, `key of F# minor`, …). The chip row under the caption updates immediately; emptying a caption still leaves tags alone
- **Tags are now visible in the Library**: each track's mined tags render as small chips under its caption input (click a chip to copy it), and update live as captioning fills rows in
- **Library toolbar reorganised into two grouped rows**: library actions (Load folder, Clear library, filter, view toggles) on top; caption actions (Auto-caption, Clear/Export/Import captions) on a second labelled row. The status message area is now a reserved-width slot, so captioning progress no longer shoves the buttons around when it appears or disappears; on narrow viewports it wraps onto its own line
- **Caption/tag clear semantics documented**: the retraining guide now explains that "Clear captions" intentionally keeps tags (captions are the training signal; tags are the prompt-writing toolbox that never reaches training)

### Fixed
- **The Prepare & tokenize log now renders console-style** like the training and engine-install feeds (it was falling back to plain unstyled browser `<pre>` rendering)
- **Recent generations now show which ACE-Step adapter was used** — adapter-based and base-model ACE-Step clips looked identical in the list; rows generated with a LoRA/LoKr adapter now display an `adapter: <name>` sub-line (the metadata was always recorded — this was purely a display gap)
- **Collected ACE-Step adapters couldn't be loaded for generation** — the engine saves PEFT weights inside an `adapter/` subfolder of each checkpoint, so collected adapter directories kept the weights one level deeper than the server's loader expects (`adapter_config.json` at the top level). The collector now flattens the directory, and adapters collected before the fix self-heal on first use
- **ACE-Step server start no longer dies on a busy port** — port 8001 is a popular development port (uvicorn's default, Docker containers, …); when something else holds it, the server now steps forward to the next free port and reports it, instead of exiting with "address already in use" and a generic error
- **No more stacking ACE-Step servers on the GPU** — before launching a new ACE-Step server, mscbox now reuses an existing healthy one found on any nearby port, instead of piling another ~17 GB load on top after every restart
- **ACE-Step training kept nothing if stopped early** — the first checkpoint only landed at epoch 50 (25% of the default run), so stopping before that saved no adapter at all; checkpoints now save every 5 epochs (10 for long runs), matching the ACE-Step docs' own default
- **ACE-Step training no longer dies at "preprocessing"** — the ACE-Step server only loads its model lazily for *generate* jobs; the training routes answer "Model not initialized" until then, so runs failed silently right after the dataset scan. Training now explicitly triggers the server's `/v1/init` endpoint and waits (with a progress message) before preprocessing begins, and reports a clear GPU-memory hint if initialisation fails
- **Only models you actually downloaded show as extras**: the model manager now lists just the models mscbox itself fetched (tracked in settings), so dependency models (encodec, CLIP encoders, tokenizers) shared in a Hugging Face cache no longer clutter the list; deleting a tracked extra also untracks it, and no longer crashes when its folder is already gone
- **MOSS captions no longer cut off mid-sentence**: generation budget raised 160 → 256 tokens; if a caption still hits the limit it now ends with an explicit `…` so truncation is obvious
- **CLAP caption engine works under transformers v5 again**: model loads with `use_kernels=False` — switching back to CLAP after using MOSS no longer fails with "Kernels are not available"
- **Caption-job logs no longer vanish**: the batch auto-caption log was kept locally but never written into the job state, so the UI showed captioning text for a moment and then went blank. It now mirrors into job state live, alongside the `n/m` progress
- **Settings model list no longer goes stale after captioning downloads a model**: sizes and Installed badges previously only updated on a hard refresh; the model list and caption-engine states now refresh automatically whenever a captioning job finishes
- Only one caption can run at a time: starting a second caption while one is in flight returns a clear "another caption is already running" message instead of queueing silently or racing
- MOSS caption engine works end-to-end under **transformers v5**: vendored model code patched for the v5 Whisper-encoder return-type change and for v5's generation loop (each decode step passes the growing full sequence, so the audio-token mask is now extended to match inside `forward`). Model also loads with `use_kernels=False`, avoiding HF-API publisher-trust checks that fail outright under rate limits
- MOSS captioning is **much faster**: the vendored model now returns and reuses a proper KV cache under transformers v5 (`prepare_inputs_for_generation` delegates to the generic v5 implementation and strips audio tensors on decode steps). Previously every generated token re-ran the full ~1200-token sequence *including the audio encoder*; caption generation drops from ~30–70 s/track to ~15 s (plus one-time model load)
- External links open in the system browser again inside the desktop app: Tauri 2 gates commands from remote origins behind explicit ACL permissions, and `open_external` had none — added an app-level permission (`allow-open-external`) wired into the default capability

## [0.1.4] - 2026-12-20

### Fixed
- The desktop shell now **replaces stale backends** holding port 8765 instead of blindly attaching to whatever answers: an old-version or leftover server can no longer serve a mismatched UI (the "regressed header" / missing-captioning symptom), and the app attaches cleanly when the running server already matches its own version
- Managed-environment refresh actually **upgrades** mscbox now (`uv pip install -P mscbox`): previously an older installed release satisfied the unpinned spec and was kept forever — how a stale 0.1.0 survived several app versions
- The system-python health probe runs from a neutral working directory, so a stray source tree can no longer fake a healthy install
- Manifest saves use unique temp file names — fixes `WinError 32` collisions when two server processes wrote at the same time

### Changed
- Release-notes template clarified: first-run download is one-time; later app updates refresh the environment automatically
- Shipped example text no longer references a personal artist name (filename-parser docs use generic examples)

## [0.1.3] - 2026-12-20 — yanked on PyPI

> **Yanked** from PyPI (a bum release): the managed-env "refresh" never actually upgraded an older installed package, so installs could keep serving a stale UI indefinitely. Superseded by [0.1.4].

### Fixed
- External links (changelog, terms, GitHub) now open in the system browser from inside the desktop app — previously `target="_blank"` did nothing in the Tauri webview; a native `open_external` command plus a Tauri capability for the served UI handles this, with graceful fallback in plain-browser mode
- The managed Python environment now refreshes itself when a new desktop version ships (the ready-marker records the app version); previously an installed app kept running its original PyPI package forever until the env was deleted manually

### Added
- `mscbox` is published to PyPI again with each release — the desktop app installs and upgrades from there, so in-app versions match the repo instead of showing a stale 0.1.0

## [0.1.2] - 2026-12-20

### Fixed
- Windows desktop shell no longer pops a console terminal for every spawned helper process (`nvidia-smi` probe, `uv` runs, Python backend candidates) — all children now start with `CREATE_NO_WINDOW`

## [0.1.1] - 2026-12-20

### Changed
- Terms & License **v1.2** (third legal-review round): indemnity (§7) narrowed to claims from unlawful conduct, third-party-rights infringement and material breach of expressly accepted terms, with an express exclusion for claims attributable to the authors' own acts/negligence; §11 rewritten so acceptance is explicit first-run consent rather than continued use; §1 cross-references corrected (sections 7 and 9); "audio never leaves your machine" qualified for remote-access setups (`--host`, published Docker ports)
- Immutable versioned terms snapshots: each release's text is preserved at `mscbox.com/terms/v<X.Y>.html` (first: `/terms/v1.2.html`); the app's first-run gate links the version-specific copy
- Licence notices corrected in `THIRD_PARTY_NOTICES.md`: libsndfile is LGPL-2.1 (the Python `soundfile` bindings are listed separately as BSD-style); FFmpeg added (Docker image only — licence depends on build: LGPL-2.1+ or GPL-2+)

### Added
- `licenses/` directory at repo root with the actual MIT and Apache-2.0 licence texts for the bundled `uv` binary (previously a URL reference only)
- Terms & License **v1.1** (`docs/TERMS.md` + `website/terms.html`): strengthened after legal review — explicit CDPA-style "does not authorise infringement" wording, no-copyright-clearance clause, statutory liability exceptions, expanded risk list, masters/compositions/performers'-rights coverage, MusicGen CC-BY-NC 4.0 commercial-use warning table, governing law (England & Wales), severability, per-release versioning of terms, company/contact section; first-run acknowledgement dialog in the app (records accepted version locally); full text also condensed under Settings
- `THIRD_PARTY_NOTICES.md` at repo root: model licences (MusicGen small/medium CC-BY-NC 4.0, CLAP Apache-2.0), bundled `uv` attribution, dependency licences; linked from README and terms
- `SECURITY.md`: private vulnerability reporting process + local-only/no-auth scope notes
- Docker docs: examples now publish to `127.0.0.1` by default with a network-exposure warning (API has no auth)
- Marketing/product website (`website/`): landing page, full REST API reference at `api.html`, deployed to GitHub Pages and served live at https://mscbox.com (custom domain verified); mscbox.net acts as a backup alias that redirects to the .com domain
- Docker support: `Dockerfile` + docs/docker.md (GPU passthrough via `--gpus all`, state volume at `/data`)
- GitHub Actions release pipeline: pushing a `v*` tag builds Windows/Linux/macOS installers and attaches them to the GitHub release automatically
- `mscbox serve --host` flag (needed for containerised deployments; defaults to 127.0.0.1 as before)

### Security
- Local API CORS hardened: wildcard `Access-Control-Allow-Origin: *` replaced with an echo of allowlisted origins (`tauri://`, `http://tauri.localhost`, `null` for sandboxed webviews, loopback http) plus `Vary: Origin`, so arbitrary remote pages can no longer call the unauthenticated API from a browser

## [0.1.0] - 2026-12-20

mscbox — local music generation and fine-tuning trained on your own recordings.

### Added
- **Library**: scan any folder for audio, curate tracks (include/remove), caption tracks manually or with auto-captioning; Clear library button resets everything without touching files on disk; persistent scan progress in the toolbar
- **Training**: LoRA fine-tuning of MusicGen (small/medium) on your prepared clip set; graceful Stop training that saves a partial adapter with all progress so far; adapter library with metadata; base-model download surfaced in the UI log
- **Generation**: text-prompted generation with prompt helpers, temperature / CFG / seed controls, durations up to 10 minutes, audio continuation ("extend"), stop/interrupt mid-generation (reliably re-armable)
- **Outputs**: filename includes prompt slug + adapter + seed; sidecar JSON metadata for every clip; Recent generations list reads from disk and survives restarts; save/load generation settings as JSON; delete button removes a clip and its metadata from disk
- **Desktop app**: Tauri shell with one-time dependency install (bundled `uv`, no Python prerequisite), NSIS installer for Windows
- Dark / Light / System theme picker, teal brand accent
- CLI (`mscbox serve`, etc.), FastAPI service, web UI served locally; app version exposed via `/api/status` and shown in Settings

[Unreleased]: https://github.com/msc-network/mscbox/compare/v0.1.0...HEAD
[0.1.4]: https://github.com/msc-network/mscbox/releases/tag/v0.1.4
[0.1.3]: https://github.com/msc-network/mscbox/releases/tag/v0.1.3
[0.1.0]: https://github.com/msc-network/mscbox/releases/tag/v0.1.0