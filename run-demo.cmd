@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv || goto failed
    .venv\Scripts\python.exe -m pip install -e . || goto failed
  ) else (
    uv sync --locked || goto failed
  )
)
if not exist "frontend\dist\index.html" (
  pushd frontend
  call npm.cmd ci --no-audit --no-fund || goto failed
  call npm.cmd run build || goto failed
  popd
)
.venv\Scripts\python.exe tools\run_demo.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Cannot start MityaGo. See README.md
pause
exit /b 1
