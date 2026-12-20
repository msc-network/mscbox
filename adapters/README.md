# Adapters

Saved LoRA style fine-tunes live here — `mscbox train --name <your-style>` (or the Train
tab in the app) writes an `adapters/<name>/` folder per run. Each adapter is portable:
`lora.pt` (weights) + `metadata.json` (base model, hyperparameters, dataset counts, loss).
No audio ever enters version control this way — adapters are trained **on your machine,
from your library**, and none ship with the repo.

See [docs/retraining-guide.md](../docs/retraining-guide.md).