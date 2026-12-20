# Your Influence — how much is your music, and how much is MusicGen?

*An honest answer before you touch more code.*

## Short version

The vast majority of musical knowledge is still MusicGen's. Your adapter **biases** it;
it doesn't replace it. Expect "music influenced by your style", not clones of your tracks —
especially at first.

## The mechanics

- **The base model learned from a huge licensed corpus (~20k hours).** It contains all the
  general DNA: rhythm, harmony, typical synth timbres, song-structure priors, sound-design
  conventions. That knowledge is present whether or not you ever train an adapter.
- **Your LoRA adapter tweaks only a tiny slice of weights** — at rank 8, three projection
  layers in the transformer get small low-rank additions (rank 16 doubles that capacity;
  it's still minuscule compared to a full fine-tune). An adapter can't teach new sounds or
  whole new genres. It nudges the model's *preferences* toward yours: tonal balance,
  characteristic textures, the shared "vibe" across your recordings.
- **Captions are the steering wheel.** The adapter learns caption↔sound pairings from your
  clips. Descriptive, consistent captions make that signal strong; missing or vague ones
  dilute it (and uncaptioned clips effectively train as unconditional data).

## Reading your training loss

If your loss stayed flat across a run — e.g. `2.97 → 3.02` over 500 steps in our first
test — the model wasn't really moving toward your data. Two possible reasons:

1. It already fit your material well (unlikely on a short run), or
2. **Learning rate / steps were too conservative for meaningful change.** With batch size 4,
   500 steps is only ~2,000 samples — under three passes over a few hundred clips. The run
   never got far enough into the data to learn much. Flat loss this early usually means
   "not enough training", not "nothing to learn".

See the [retraining guide](retraining-guide.md) for settings that actually move the needle.

## If you want more of *you* in the output, these are the levers

| Lever | Effect | Notes |
|---|---|---|
| **Rank 16–32** (instead of 8) | Bigger capacity to encode style | Still tiny vs full fine-tune; rank 32 overfits faster on a single-artist set |
| **2000+ steps at lr ~0.0003** | Actually moves toward your data | Watch for it drifting into mush if overdone |
| **Consistent, descriptive captions** | Strengthens the caption↔sound pairing the adapter learns | Your unfinished-caption tracks dilute that signal — worth a tagging pass |
| **Full fine-tuning of musicgen-small** | Much stronger style absorption | Feasible on one 4090, but a bigger change: one model per fine-tune instead of swappable adapters. A possible future backend option |

## Quick empirical test (2 minutes)

Generate the same prompt twice — once with **Base model**, once with your adapter selected
— at low CFG (~1–2). The audible difference between the two renders is exactly your
adapter's contribution. That gap will grow as you train with better captions and more steps,
but it starts small by design: the adapter is a bias, not a replacement.

## Why this is good news

Because the base model brings all the general musical competence, a modest adapter on top of
it can still produce convincing music from day one — your style shows up as *flavour*, not as
the entire meal. As your adapter grows (rank, steps, captions), that flavour becomes more
distinctive, while the underlying musicianship stays strong. The failure mode to avoid is
undertrained adapters with sloppy captions: those produce output indistinguishable from the
base model, which can feel like "it ignored me". Train properly and compare — see above.