"""ACE-Step 1.5 engine integration.

mscbox can manage a local ACE-Step install so its generation engine becomes a
plug-in alternative to MusicGen:

* clone ``msc-network/ACE-Step-1.5`` (mscbox's fork of
  ``ACE-Music/ACE-Step-1.5``, kept in sync with upstream and carrying the
  mscbox adapter-switch fixes) into the engine folder (default
  ``<mscbox home>/acestep``, overridable via the ``acestep_dir`` setting)
* create a dedicated venv with ``uv sync`` — ACE-Step pins an older
  transformers/diffusers than mscbox itself, so a separate environment is
  the only clean way to run both side by side
* download the default checkpoints (turbo DiT + 5 Hz LM) with
  ``acestep-download``
* run the bundled API server as a hidden background process on localhost —
  the HTTP layer is invisible plumbing that keeps the two environments apart

Everything here degrades gracefully: callers check ``status()`` first and
surface human-readable messages from the returned strings.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable

# mscbox's fork of ACE-Music/ACE-Step-1.5 — carries our engine-side fixes
# (PEFT-aware adapter switching). Synced from upstream via the fork's
# "Sync fork" / `git fetch upstream` when ACE-Music releases updates.
REPO_URL = "https://github.com/msc-network/ACE-Step-1.5.git"
API_PORT = 8001
IS_WIN = sys.platform == "win32"


class AceStepError(RuntimeError):
    """User-presentable engine problem (not installed, server failed, …)."""


# ---- paths -------------------------------------------------------------------

def engine_dir(settings: dict | None = None) -> Path:
    """Repo root of the ACE-Step install (settings ``acestep_dir`` or default)."""
    d = (settings or {}).get("acestep_dir")
    if d:
        return Path(str(d)).expanduser()
    from . import paths
    return paths.home(create=False) / "acestep"


def _venv_bin(name: str) -> str:
    return f"{name}.exe" if IS_WIN else name


def venv_exe(root: Path, name: str) -> Path:
    """Path to an executable inside the engine venv (acestep-api, acestep-download…)."""
    scripts = root / ".venv" / ("Scripts" if IS_WIN else "bin")
    return scripts / _venv_bin(name)


def checkpoints_dir(root: Path) -> Path:
    return root / "checkpoints"


def _has_model(root: Path, name: str) -> bool:
    """True if a checkpoint folder exists and is non-empty. `name` may be a
    plain folder name or a glob prefix (e.g. ``acestep-5Hz-lm-*`` covers the
    0.6B/1.7B/4B language-model variants)."""
    base = checkpoints_dir(root)
    if not base.is_dir():
        return False
    if "*" in name:
        return any(d.is_dir() and any(d.iterdir())
                   for d in base.glob(name))
    d = base / name
    return d.is_dir() and any(d.iterdir())


# ---- status ------------------------------------------------------------------

def status(settings: dict | None = None, proc: subprocess.Popen | None = None,
           port: int | None = None) -> dict:
    port = port or API_PORT
    root = engine_dir(settings)
    installed = venv_exe(root, "acestep-api").exists() and (root / "acestep").is_dir()
    models = (_has_model(root, "acestep-v15-turbo")
              and _has_model(root, "acestep-5Hz-lm-*"))
    running = proc is not None and proc.poll() is None
    if not running and installed:
        running = health(port) is not None  # server may outlive this process
    return {
        "dir": str(root),
        "installed": installed,
        "models_downloaded": models,
        "server_running": bool(running),
        "port": port,
    }


def _free_port(preferred: int, tries: int = 50) -> int:
    """First bindable localhost port at/after ``preferred``.

    8001 is a crowded development port (uvicorn's own default, Docker
    containers, …); when something else holds it, step forward until a port
    actually binds instead of dying with 'address already in use'.
    """
    import socket
    for p in range(preferred, preferred + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise AceStepError(
        f"no free port found in {preferred}–{preferred + tries - 1} "
        "for the ACE-Step server")


# ---- install -------------------------------------------------------------------

def _uv() -> str:
    uv = shutil.which("uv")
    if uv:
        return uv
    # common user-level install locations (desktop bootstrap puts it on PATH,
    # but a plain contributor shell may not have reloaded it)
    for cand in (Path.home() / ".local" / "bin" / ("uv.exe" if IS_WIN else "uv"),
                 Path.home() / ".cargo" / "bin" / ("uv.exe" if IS_WIN else "uv")):
        if cand.exists():
            return str(cand)
    raise AceStepError(
        "uv is required to set up the ACE-Step engine — install it from "
        "https://docs.astral.sh/uv/ and restart mscbox")


def _run(cmd: list[str], cwd: Path, log: Callable[[str], None],
         tail_only: bool = False) -> int:
    """Run a command, streaming output lines into ``log`` (throttled to the
    last line for chatty installers). Returns the exit code."""
    creationflags = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        creationflags=creationflags)
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            log(line if not tail_only else line[-200:])
    return proc.wait()


def install(root: Path, log: Callable[[str], None]) -> None:
    """Clone (if needed), sync dependencies and download default checkpoints."""
    if not shutil.which("git"):
        raise AceStepError("git is required — install it and restart mscbox")
    root.mkdir(parents=True, exist_ok=True)
    if not (root / "acestep").is_dir():
        log(f"cloning ACE-Step 1.5 into {root} …")
        rc = _run(["git", "clone", "--depth", "1", REPO_URL, str(root)],
                  root.parent, log)
        if rc != 0:
            raise AceStepError(f"git clone failed (exit {rc})")
    log("installing ACE-Step dependencies (this downloads PyTorch — several GB)…")
    rc = _run([_uv(), "sync"], root, log, tail_only=True)
    if rc != 0:
        raise AceStepError(f"uv sync failed (exit {rc})")
    if not _has_model(root, "acestep-v15-turbo"):
        log("downloading ACE-Step checkpoints (~9 GB: turbo model + language model)…")
        rc = _run([str(venv_exe(root, "acestep-download")), "--dir",
                   str(checkpoints_dir(root))], root, log, tail_only=True)
        if rc != 0:
            raise AceStepError(f"checkpoint download failed (exit {rc})")
    log("ACE-Step engine ready ✓")


# ---- server --------------------------------------------------------------------

def health(port: int = API_PORT, timeout: float = 2.0) -> dict | None:
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _ready_server(port: int, span: int = 12) -> int | None:
    """Find an existing ACE-Step server, scanning ``port``..``port + span``.
    Servers spawned by an earlier mscbox session (or a hard-killed one) keep
    running on fallback ports; reusing them avoids stacking new 17 GB loads
    on the GPU. Model initialisation state does not matter here — callers
    that need the model loaded use :func:`ensure_model_ready`."""
    for p in range(port, port + span):
        try:
            h = health(p)
        except Exception:
            continue
        data = (h or {}).get("data") or {}
        if data.get("service") == "ACE-Step API":
            return p
    return None


def ensure_model_ready(port: int, log: Callable[[str], None] = lambda _: None,
                       timeout: float = 900.0) -> None:
    """Make sure the server's model is actually loaded before use.

    The ACE-Step server initialises its model lazily — but only for
    *generate* jobs. The training routes require it up front and answer
    "Model not initialized" otherwise, so training must trigger the explicit
    ``/v1/init`` endpoint first. First load takes a few minutes.
    """
    h = health(port)
    if h is not None and ((h.get("data") or {}).get("models_initialized")):
        return
    log("loading ACE-Step model into memory (first load can take a few minutes)…")
    _post(port, "/v1/init", {}, timeout=timeout)
    h = health(port)
    if not ((h or {}).get("data") or {}).get("models_initialized"):
        raise AceStepError(
            "ACE-Step model failed to initialise — free some GPU memory "
            "(close other apps and loaded models) and try again")


def start_server(root: Path, port: int = API_PORT,
                 log: Callable[[str], None] = lambda _: None
                 ) -> tuple[subprocess.Popen | None, int]:
    """Launch the ACE-Step API server hidden; wait until /health answers.

    Returns ``(proc, port)`` — ``proc`` is None when an existing server was
    reused. If the preferred port is taken by something else (a very common
    story on 8001), the next free port is used and reported back.
    """
    reuse = _ready_server(port)
    if reuse is not None:
        return None, reuse  # already running with the model loaded
    port = _free_port(port)
    exe = venv_exe(root, "acestep-api")
    if not exe.exists():
        raise AceStepError("ACE-Step engine is not installed — see Settings → Engines")
    env = dict(os.environ)
    env["ACESTEP_API_PORT"] = str(port)
    env.setdefault("ACESTEP_API_HOST", "127.0.0.1")
    creationflags = 0x08000000 if IS_WIN else 0
    proc = subprocess.Popen(
        [str(exe)], cwd=str(root), env=env, creationflags=creationflags,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log(f"starting ACE-Step server on port {port} (first load can take a minute)…")
    deadline = time.time() + 300
    while time.time() < deadline:
        if proc.poll() is not None:
            raise AceStepError(
                f"ACE-Step server exited early (code {proc.returncode}) — "
                "check that a GPU is free, then try again")
        if health(port) is not None:
            return proc, port
        time.sleep(2.0)
    proc.terminate()
    raise AceStepError("ACE-Step server did not become healthy within 5 minutes")


def stop_server(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def kill_port(port: int) -> bool:
    """Kill whatever process is listening on ``port`` (best effort).

    Needed when a server was reused or orphaned by an earlier mscbox session:
    we hold no process handle, yet a wedged engine state (e.g. an adapter
    that fails to unload) can only be cleared by a full restart.
    """
    killed = False
    try:
        if IS_WIN:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=20).stdout
            pids = set()
            for ln in out.splitlines():
                parts = ln.split()
                if (len(parts) >= 5 and parts[0] == "TCP"
                        and parts[3] == "LISTENING"
                        and parts[1].rsplit(":", 1)[-1] == str(port)):
                    pids.add(parts[4])
            for pid in pids:
                subprocess.run(["taskkill", "/PID", pid, "/F"],
                               capture_output=True, timeout=20)
                killed = True
        else:
            try:
                out = subprocess.run(
                    ["lsof", "-t", f"-iTCP:{port}"],
                    capture_output=True, text=True, timeout=20).stdout
            except FileNotFoundError:
                out = ""
            for pid in out.split():
                if pid.isdigit():
                    subprocess.run(["kill", "-9", pid],
                                   capture_output=True, timeout=20)
                    killed = True
    except Exception:
        pass
    return killed


# ---- generation API ------------------------------------------------------------

def release_task(port: int, payload: dict) -> str:
    data = _post(port, "/release_task", payload, timeout=30.0)
    task_id = data.get("task_id")
    if not task_id:
        raise AceStepError("ACE-Step did not return a task id")
    return str(task_id)


def query_result(port: int, task_id: str) -> dict | None:
    data = _post(port, "/query_result", {"task_id_list": [task_id]}, timeout=30.0)
    items = data if isinstance(data, list) else [data]
    return items[0] if items else None


def download_audio(port: int, url_path: str, dest: Path) -> None:
    """Fetch a generated file through /v1/audio and save it under ``dest``.

    ACE-Step returns ``file`` already as a ``/v1/audio?path=…`` URL; a bare
    filesystem path is quoted into that endpoint as a fallback."""
    if url_path.startswith("http"):
        full = url_path
    elif url_path.startswith("/"):
        full = f"http://127.0.0.1:{port}{url_path}"
    else:
        from urllib.parse import quote
        full = f"http://127.0.0.1:{port}/v1/audio?path={quote(url_path, safe='')}"
    with urllib.request.urlopen(full, timeout=120) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


# ---- training API (dataset staging, LoRA/LoKr training) -----------------------

def _get_json(port: int, path: str, timeout: float = 60.0) -> dict:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}",
                                    timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8")).get("detail")
        except Exception:
            detail = None
        raise AceStepError(str(detail or f"ACE-Step {path} → HTTP {e.code}"))
    if body.get("code") != 200:
        raise AceStepError(str(body.get("error") or f"ACE-Step {path} → {body.get('code')}"))
    return body.get("data") or {}


def _post(port: int, path: str, payload: dict, timeout: float = 120.0) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8")).get("detail")
        except Exception:
            detail = None
        raise AceStepError(str(detail or f"ACE-Step {path} → HTTP {e.code}"))
    if body.get("code") != 200:
        raise AceStepError(str(body.get("error") or f"ACE-Step {path} → {body.get('code')}"))
    return body.get("data") or {}


def dataset_scan(port: int, audio_dir: str, name: str) -> dict:
    """Scan a staged audio directory into an ACE-Step dataset (server-side)."""
    return _post(port, "/v1/dataset/scan", {
        "audio_dir": audio_dir, "dataset_name": name,
        "custom_tag": "", "tag_position": "replace", "all_instrumental": True,
    })


def preprocess_start(port: int, output_dir: str) -> str:
    """Kick off async tensor preprocessing; returns a task id to poll."""
    data = _post(port, "/v1/dataset/preprocess_async", {"output_dir": output_dir})
    task_id = data.get("task_id")
    if not task_id:
        raise AceStepError("ACE-Step did not return a preprocess task id")
    return str(task_id)


def preprocess_status(port: int, task_id: str) -> dict:
    return _get_json(port, f"/v1/dataset/preprocess_status/{task_id}")


def training_start_lora(port: int, payload: dict) -> dict:
    return _post(port, "/v1/training/start", payload)


def training_start_lokr(port: int, payload: dict) -> dict:
    return _post(port, "/v1/training/start_lokr", payload)


def training_status(port: int) -> dict:
    return _get_json(port, "/v1/training/status")


def training_stop(port: int) -> None:
    _post(port, "/v1/training/stop", {})


# ---- adapter lifecycle at generation time --------------------------------------

def lora_status(port: int) -> dict:
    return _get_json(port, "/v1/lora/status")


def lora_load(port: int, path: str) -> None:
    _post(port, "/v1/lora/load", {"lora_path": str(path)})


def lora_unload(port: int) -> None:
    _post(port, "/v1/lora/unload", {})


def lora_scale(port: int, scale: float) -> None:
    _post(port, "/v1/lora/scale", {"scale": float(scale)})