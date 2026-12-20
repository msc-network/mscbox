@echo off
rem Launch the mscbox desktop shell against the local dev checkout.
rem Uses the repo's .venv as the backend; build the exe first with:
rem   cd desktop\src-tauri ^&^& cargo build
setlocal
cd /d "%~dp0"
if not exist "desktop\src-tauri\target\debug\mscbox-desktop.exe" (
  echo Building desktop shell (first run only)...
  pushd desktop\src-tauri
  call cargo build || exit /b 1
  popd
)
set "MSCBOX_BACKEND=%CD%\.venv\Scripts\python.exe -m mscbox"
start "" "desktop\src-tauri\target\debug\mscbox-desktop.exe"