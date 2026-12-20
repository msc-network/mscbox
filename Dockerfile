# mscbox — local music generation + fine-tuning server in a container.
# The image installs everything from PyPI; no repo files are needed inside.
#
# GPU (recommended, and the reason to prefer Docker here): install the
# nvidia-container-toolkit, then run with --gpus all so torch uses CUDA.
# CPU-only works too, just slower for training/generation.

FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "mscbox[app,ml]"

# all app state (library manifest, clips cache, adapters, outputs) lives here —
# mount a volume to keep it between runs
ENV MSCBOX_HOME=/data
VOLUME ["/data"]

EXPOSE 8765

CMD ["mscbox", "serve", "--host", "0.0.0.0", "--port", "8765"]