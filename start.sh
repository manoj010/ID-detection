#!/usr/bin/env sh
# Linux / macOS start script. Needs uv (https://docs.astral.sh/uv/).
# PyTorch build: CPU by default; for an NVIDIA GPU run e.g.
#   TORCH_INDEX=https://download.pytorch.org/whl/cu128 ./start.sh
set -e
cd "$(dirname "$0")"
TORCH_INDEX="${TORCH_INDEX:-https://download.pytorch.org/whl/cpu}"
if [ ! -d .venv ]; then
  uv venv --python 3.11 .venv
  uv pip install --python .venv/bin/python -r requirements.txt --extra-index-url "$TORCH_INDEX" --index-strategy unsafe-best-match
fi
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Edit it, then run ./start.sh again."
  exit 1
fi
exec .venv/bin/python -m app
