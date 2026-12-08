@echo off
title ID Verify API
cd /d "%~dp0"
rem PyTorch build: CPU by default. For an NVIDIA GPU set TORCH_INDEX first, e.g.
rem   set TORCH_INDEX=https://download.pytorch.org/whl/cu128
if "%TORCH_INDEX%"=="" set TORCH_INDEX=https://download.pytorch.org/whl/cpu
if not exist .venv (
  echo Creating virtualenv and installing dependencies...
  uv venv --python 3.11 .venv || goto :error
  uv pip install --python .venv\Scripts\python.exe -r requirements.txt --extra-index-url %TORCH_INDEX% --index-strategy unsafe-best-match || goto :error
)
if not exist .env (
  copy .env.example .env
  echo Created .env from .env.example. Edit it, then run start.bat again.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m app
pause
exit /b 0
:error
echo Setup failed.
pause
exit /b 1
