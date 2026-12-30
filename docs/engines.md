# Generation Engines — MusicGen vs ACE-Step 1.5

mscbox supports two generation engines over the same library and adapter system.
Everything runs locally — your library, captions, adapters and generations never
leave your machine (unless you explicitly enable remote network access).

## Two engines, one library

|                  | MusicGen (default) | ACE-Step 1.5 (new) |
|------------------|--------------------|--------------------|
| What it is       | Meta's text-to-music model, fine-tuned with clip-based LoRA adapters | A separate open text-to-music model with its own LoRA/LoKr training |
| Install size     | ~0.6–13 GB per base model (downloaded on demand) | ~13 GB engine + model checkpoints (Settings → Engines) |
| Training         | Clip LoRA on tokenized ~30 s segments — tens of minutes per run | LoRA/LoKr on full tracks — hours per run |
| Strengths        | Fast, predictable, immediately audible style adapters; extend/chaining; the full prompt-helper workflow | Fully local alternative engine; BPM/key hints; different musical character |
| Status in mscbox | Battle-tested — the default | Young integration — experimental, results vary |

## MusicGen (default)

MusicGen is mscbox's primary engine and where new users should start. Caption your
library, run **Prepare & tokenize**, and train clip-based LoRA adapters — the whole
workflow is in the [Retraining Guide](retraining-guide.md).

**Base models:**

- **musicgen-small** (~0.6 GB) — fast generation & training; the default. Good for iterating on prompts and captions.
- **musicgen-medium** (~3.2 GB) — better long-form coherence; worth it when clips drift around the 10–20 s mark.
- **musicgen-large** (~6.8 GB) and **musicgen-stereo-large** (~6.6 GB) — bigger, higher-quality generations; stereo-large produces true two-channel audio. All share the same tokenized clip cache.

All sizes are selectable on the Train page and as the default in Settings, and appear
in the model manager with size/installed status.

## ACE-Step 1.5 (new)

ACE-Step 1.5 is a second, fully-local generation engine. It runs in its own managed
Python environment (so the two stacks never clash) as a hidden local API server that
starts automatically on first use and stops with the app.

**Installing it:** Settings → Engines handles everything — one-click install of the
engine and default model checkpoints (~13 GB, with live download log), server
start/stop, and choosing the engine folder (default: mscbox home / acestep).

The engine is installed from [mscbox's fork of ACE-Step 1.5](https://github.com/msc-network/ACE-Step-1.5) —
a mirror of [ACE-Music/ACE-Step-1.5](https://github.com/ACE-Music/ACE-Step-1.5) kept in sync with
upstream and carrying mscbox's engine-side fixes (robust LoRA ↔ LoKr adapter
switching after training runs). Fresh installs get the patched engine
automatically; existing installs keep working via mscbox's automatic
engine-restart fallback if an adapter switch ever fails.

**Generating:**

- Pick **ACE-Step 1.5** in the Generate page's Engine selector.
- **Inference steps** control quality/speed — 8 is the Turbo-model sweet spot.
- Optional **BPM** and **key** hints steer the result.
- Your ACE-Step adapters appear in the adapter dropdown with a **LoRA strength** control to blend an adapter with the base model.
- Clips are labelled "ACE-Step" in Recent generations; adapter-based gens show which adapter they used.

**Training:** the Train page's *Train engine* selector switches to ACE-Step: LoRA or
LoKr adapters trained directly on your **full tracks** using their captions — no
prepare/tokenize step. Every engine tuning knob is exposed (advanced parameters;
blank = engine default), and the Library's per-track exclude (✕) selects the
training subset.

**Honest expectations (from early testing):** ACE-Step training is much slower than
MusicGen clip-LoRA; large mixed libraries (90+ tracks) yield only subtle results,
while small stylistically-consistent subsets (~10–30 tracks) show adapters far more
clearly. Full findings and practical guidance are in the
[Retraining Guide's ACE-Step section](retraining-guide.md#ace-step-training--findings--caveats).

**Disclaimer:** the ACE-Step integration in mscbox is new, and ACE-Step itself is a
young model — results vary a lot with your material, library consistency and
settings. It requires its own engine install (~13 GB) and significant GPU memory.

## Which engine should I use?

- **Starting out, or wanting quick results:** MusicGen. Train a clip-LoRA adapter on your library and you'll hear the difference within an afternoon.
- **Curious / want a different musical character:** install ACE-Step and generate with the base model first — judge its raw output before investing in training runs.
- **Want an ACE-Step adapter:** curate a tight, stylistically consistent subset (10–30 tracks) via the Library's exclude, prefer LoRA for experiments, and A/B against the base model on identical prompts before judging.

Both engines share your library, captions and adapter system — nothing locks you in.

## Models & caption engines

Related settings that apply across engines, all under **Settings**:

- **Model manager** — every downloaded model with real on-disk size, installed status and one-click delete; plus a *Move models…* button to relocate them to another drive.
- **Discover models** — search any text-to-audio model on Hugging Face and download it into your model folder.
- **Caption engine** — the fast CLAP phrase-scorer (default) or MOSS-Audio 4B/8B, which writes free-form descriptive captions; MOSS output is mined into reusable tags (BPM, key, genre, mood, instruments) automatically.