"""Vendored MOSS-Audio model code (Apache-2.0, OpenMOSS Team).

Upstream: https://github.com/OpenMOSS/MOSS-Audio — these three files are a
copy of the project's ``src/`` modelling module with one import adjusted for
package use. Kept vendored because MOSS-Audio is not on PyPI and the Hugging
Face repo ships only config/processor code (no model class).

- configuration_moss_audio.py — MossAudioConfig / encoder config
- modeling_moss_audio.py      — MossAudioModel (Qwen3 LM + Whisper-style audio encoder)
- processing_moss_audio.py    — MossAudioProcessor (mel features + chat template)
"""