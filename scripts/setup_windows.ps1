# mscbox Windows setup script.
# Creates a virtual environment and installs the full ML stack with CUDA support.
#
# Usage (from the repository root):
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
#
# Requirements: Python 3.10-3.12 on PATH or via the "py" launcher, ffmpeg/ffprobe,
# and an NVIDIA driver for GPU acceleration (CPU fallback works but is slow).

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# --- 1. Find a suitable Python -------------------------------------------------
$pythonExe = $null
foreach ($candidate in @("py -3.11", "py -3.12", "py -3.10")) {
    try {
        $ver = & Invoke-Expression "$candidate --version" 2>$null
        if ($LASTEXITCODE -eq 0) { $pythonExe = $candidate; break }
    } catch { }
}
if (-not $pythonExe) {
    Write-Host "ERROR: No Python 3.10-3.12 found. Install one from https://python.org/downloads/" -ForegroundColor Red
    exit 1
}
Write-Host "Using $pythonExe"

# --- 2. Create virtual environment --------------------------------------------
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment (.venv)..."
    & Invoke-Expression "$pythonExe -m venv .venv"
}
$pip = ".venv\Scripts\pip.exe"
& $pip install --upgrade pip --cache-dir .pip-cache -q

# --- 3. Install torch with CUDA (PyPI serves CPU-only wheels on Windows) ------
Write-Host "Installing PyTorch (CUDA 12.8 build)..."
& $pip install --cache-dir .pip-cache `
    --index-url https://download.pytorch.org/whl/cu128 `
    torch torchaudio

# --- 4. Install the rest of the ML stack ---------------------------------------
Write-Host "Installing AudioCraft and dependencies (this builds some wheels)..."
& $pip install --cache-dir .pip-cache -r requirements.txt

# NOTE: xformers is pinned to 0.0.35 in requirements.txt on purpose: 0.0.36 moved
# memory_efficient_attention behind the "mslk" package, which audiocraft cannot import yet.

# --- 5. Install this package + verify ------------------------------------------
& $pip install --cache-dir .pip-cache -e . -q
& .venv\Scripts\python.exe -c "import torch; print('torch', torch.__version__, '| CUDA available:', torch.cuda.is_available())"

Write-Host ""
Write-Host "Setup complete. Activate with:  .venv\Scripts\Activate.ps1" -ForegroundColor Green
Write-Host "Then try:                       mscbox scan <your-music-folder>" -ForegroundColor Green