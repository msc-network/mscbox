# Adapters

Saved LoRA style fine-tunes (`mscbox train --name <your-style>` writes folders here).

The two included adapters — `antikue-v1` and `antikue-v2` — are **examples trained on
Cromon's own recordings** (~6 hours, 92 tracks from a personal catalog; v2 uses rank 16 /
2000 steps). They ship as a working reference so you can load one in Generate and hear
how an adapter changes the output. No audio is included — only weights and training
metadata.

Train your own on your library for results that sound like *you*; see
[docs/retraining-guide.md](../docs/retraining-guide.md).