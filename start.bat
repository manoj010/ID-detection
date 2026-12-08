@echo off
title ID Verify API
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtualenv and installing dependencies...
  uv venv --python 3.11 .venv
  uv pip install --python .venv\Scripts\python.exe -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
)
if not exist .env copy .env.example .env
start "" http://127.0.0.1:8100/ui/
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8100
pause
