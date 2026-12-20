#!/usr/bin/env bash
# mscbox setup script for Linux / macOS.
# Creates a virtual environment and installs the full ML stack.
#
# Usage (from the repository root):
#   bash scripts/setup_unix.sh
#
# On Linux, PyPI torch wheels include CUDA support automatically when an
# NVIDIA driver is present. On macOS, Apple Silicon runs via MPS (slower);
# CPU-only also works but generation is slow.

set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "ERROR: python3 not found. Install Python 3.10-3.12 first." >&2
    exit 1
fi
"$PY" --version

if [ ! -d .venv ]; then
    echo "Creating virtual environment (.venv)..."
    "$PY" -m venv .venv
fi
PIP=".venv/bin/pip"
"$PIP" install --upgrade pip --cache-dir .pip-cache -q

echo "Installing ML stack (torch, AudioCraft, ...)..."
# xformers is pinned to 0.0.35: 0.0.36 moved memory_efficient_attention behind
# the "mslk" package, which audiocraft cannot import yet.
"$PIP" install --cache-dir .pip-cache -r requirements.txt

echo "Installing mscbox..."
"$PIP" install --cache-dir .pip-cache -e . -q

.venv/bin/python - <<'EOF'
import torch
cuda = torch.cuda.is_available()
mps = getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
print(f"torch {torch.__version__} | CUDA: {cuda} | MPS: {bool(mps)}")
EOF

echo ""
echo "Setup complete. Activate with:  source .venv/bin/activate"
echo "Then try:                       mscbox scan <your-music-folder>"