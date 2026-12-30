# Retraining Guide — captions, settings, and what to watch

Everything you need for a productive fine-tune run on your own library.

## The workflow

```
caption your tracks  →  Prepare & tokenize  →  train adapter  →  A/B against old adapters
   (Library tab)         (Train tab button)       (Train tab)        (Generate tab)
```

### ⚠️ Caption changes need a re-prepare

Training does **not** read captions live from the library manifest. At prepare time, each
training segment gets a *snapshot* of its caption (`caption_source` in `data/clips/clips.json`).
If you edit captions after preparing, the edits won't reach training until you run
**"Prepare & tokenize library"** again.

Good news: that's cheap. The audio token cache is keyed per clip content, so re-preparing
mainly re-slices and refreshes the index — a few minutes for ~100 tracks, not a full re-encode.

**Rule of thumb: tag → prepare → train. Any time captions change in between, prepare again.**

### What "Clear captions" does — and what it keeps

**Clearing captions removes only the caption text; tags are deliberately kept.** This is
intentional: captions and tags have different jobs.

- **Captions** are the training signal — they are snapshotted at prepare time and drive
  what the adapter learns. Clearing them means the next prepare trains those clips as
  unconditional data (or you re-caption first).
- **Tags** are your prompt-writing toolbox — they feed the Generate tab's prompt-helper
  chips and caption exports, but never reach training. They're also cheap to rebuild by
  re-running auto-caption, and expensive to recreate by hand, so a caption clear doesn't
  throw them away.

Tags also **stay in sync with manual edits**: whenever you save a caption (by hand or via
auto-caption), its tags are automatically re-mined from the text using the same extraction
that powers MOSS captioning — tempo, key, vocal status, and genre/mood/instrument/
production keywords. So you can write a MOSS-style description by hand and still get the
structured hints out of it. Emptying a caption leaves the existing tags alone (see above).

If you want a true reset, use **Clear library** (wipes the manifest, captions and tags
alike) — or re-caption after clearing, which overwrites tags with freshly mined ones.
Remember the rule above: after any caption change, run **Prepare & tokenize** again
before training, or the changes won't reach the next adapter.

### What "prepare" actually does

1. Normalises every included track (EBU R128, −16 LUFS) and resamples to 32 kHz
2. Slices into ~30 s training segments (`data/clips/`)
3. Caches EnCodec tokens per segment (`data/tokens/`) — skipped when already cached
4. Prepares every **stem marked for training** on the Stems tab into a *separate* stems
   dataset (see below), then prunes clip folders and token caches that no longer match the
   current library/selection

All MusicGen sizes (small/medium) share the same 32 kHz tokenizer, so a token cache built on
one base model works for the other without re-preparing.

### Training on stems

Mark stems on the **Stems tab** — click any stem chip to mark/unmark it as training
material (or use *Select all visible* with a stem-type filter). Marked stems form their
**own separate dataset**: on the next **Prepare & tokenize** each is normalised, sliced
and tokenised exactly like a library track into `data/stem_clips/`, with the caption
`"<stem> stem"` plus the source track's caption when the split came from a library track
(e.g. `"drums stem, dark techno music, warm nostalgic feeling"`).

On the Train tab, set **Dataset: Marked stems** to train a dedicated stem adapter from
that material only — your mainline library adapters are untouched, and stem-trained
adapters are marked 🎛 in the adapter list. Works with **both engines**:

- **MusicGen** trains from the prepared stem clips — run Prepare & tokenize first.
  Changing a training selection flips the stems dataset to *stale* and the Train tab
  tells you to re-prepare. Unmarking a stem prunes its prepared clips (and token
  cache) on the next prepare.
- **ACE-Step** stages the original stem wavs directly (full length, hard-linked) —
  **no prepare needed**. Same `"<stem> stem"` + source-caption captions, with BPM/key
  mined from the caption text as usual. Focused stem sets (e.g. only drums) are exactly
  the kind of small, consistent dataset ACE-Step adapters show best.

Why train on stems? A drums-only adapter nudges the model's *rhythm/texture* preferences;
a vocals adapter biases vocal timbre. It's a finer-grained influence lever than whole tracks —
best used when your library and target output share the same element (e.g. you want the
model's drums to sound like yours).

## Recommended settings for a serious run

Assuming ~90+ tracks / several hundred segments and one RTX 4090:

| Setting | Value | Why |
|---|---|---|
| Steps | **~2000** | ~11 full passes over the dataset. 500 steps ≈ under 3 passes — usually not enough to move loss meaningfully |
| Rank | **16** | Doubles style capacity vs 8; still small. Go 32 only if 16 proves too limited (overfits faster) |
| LR | **0.0002–0.0003** | No big change needed for longer runs |
| Batch | **4** on musicgen-small | Safe VRAM-wise; use **2** if you switch the base model to medium |
| Name | new version, e.g. `my-style-v2` | Keeps old adapters selectable so you can A/B in Generate |

### Base model: small vs medium

- **small** — fast to train and generate; ~30 s context; long clips can start losing focus
  after ~15–20 s.
- **medium** — noticeably better long-form coherence; slower everywhere, first use downloads
  ~2.5 GB from Hugging Face.

Adapters remember which base model they trained on and always load on it. The Train tab's
base-model dropdown defaults to your Settings-page preference.

### Time expectations

Rough scale on a 4090: 500 steps is tens of minutes; **2000 steps ≈ 1–2 hours**. Long runs
are fine to leave going — the UI reattaches to running jobs after a refresh, and Stop cancels
cleanly (nothing half-written lands in your output folder).

## Watching the run

The live log prints step + loss every few steps. What's healthy:

- **Healthy:** loss drifts below ~2.9 and trends downward over hundreds of steps.
- **Too fast (< ~2.5, sinking early):** memorising — consider fewer steps or lower rank next time.
- **Flat again after a big run:** the signal may be weak — check uncaptioned clips (they train
  as unconditional data), inconsistent captions, or whether your material is too diverse for
  one adapter to characterise.

Every finished adapter records its settings and loss curve (`adapters/<name>/metadata.json`):
base model, rank/alpha, lr, steps, batch, clip count, first/last-10 losses — useful for
comparison tables later (and for the eventual docs webpage).

## Evaluating a new adapter

1. In Generate, pick the same prompt with **Base model** and with the new adapter, low CFG —
   the difference is the adapter's contribution ([see Your Influence](your-influence.md)).
2. Compare v1 vs v2 on identical prompts/seeds (reuse button or seed field) to judge whether
   better captions / more steps actually helped.
3. Judge long-form behaviour around the 10–20 s mark — that's where small-model drift shows;
   if it's still bad at 30 s+, medium is worth a run.

## ACE-Step training — findings & caveats

ACE-Step 1.5 is a second training target in mscbox: instead of clip-based LoRA on MusicGen's
tokenized clips, it trains LoRA/LoKr adapters directly on your **full tracks**, using their
captions (no prepare/tokenize step). It works end to end — but set your expectations accordingly.

**Findings from early testing (4090, 90-track library, 10 epochs):**

- **It's slow.** One ACE-Step epoch is a full pass over every track in the library, and
  preprocessing the whole library to tensors can take over an hour on its own. Expect runs
  measured in hours, not the tens of minutes a MusicGen clip-LoRA run takes.
- **Big mixed libraries barely move the needle.** Training on 90 stylistically-diverse tracks
  for 10 epochs produced changes that were hard to hear. The adapter can't characterise a
  whole discography at once — it averages it.
- **Smaller, consistent subsets work far better.** A stylistically coherent 10–30 tracks show
  a recognisable adapter much more clearly. Use the Library's per-track exclude (✕) to curate
  the subset — that's the explicit subset selector.
- **LoKr isn't "fast" in wall-clock terms.** It converges in fewer epochs than LoRA, but each
  epoch is expensive; total runtime is still substantial.

**Practical guidance if you want ACE-Step adapters:**

1. Curate a subset of 10–30 tracks that share a sound (exclude the outliers).
2. Prefer LoRA for small experiments (lower LR default, ~10 epochs); LoKr for deeper style
   changes when you can leave it running overnight.
3. A/B against the base model on identical prompts (the ↻ reuse button keeps seed/prompt fixed)
   before judging an adapter — the difference is subtle at low adapter strength.
4. Checkpoints save every few epochs, so stopping early never loses progress.

**Disclaimer:** the ACE-Step integration in mscbox is relatively new, and ACE-Step itself is a
young model — results vary a lot with your material, library consistency, and settings. It also
requires its own engine install (~13 GB) and significant GPU memory. **MusicGen remains the
default engine in mscbox because it yields quicker, more immediately audible results** — start
there, and treat ACE-Step as the experiment it currently is.

## Troubleshooting quick list

| Symptom | Likely cause | Fix |
|---|---|---|
| Loss flat on first run | Too few steps / samples seen | Longer run (see settings above) |
| Caption edits "ignored" | Prepared before editing | Re-run Prepare & tokenize, then train |
| Output ignores prompt wording | CFG too low with strong style bias | Raise prompt adherence (CFG) |
| Clips lose focus ~10–15 s in | small-model context limits | Train/use medium; or keep clips ≤ 30 s and chain with ⤳ Extend |
| Extended clip sounds nothing like source | Seed changed between runs | Keep the seed when extending for prefix-stable results |