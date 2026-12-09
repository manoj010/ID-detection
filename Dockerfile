# syntax=docker/dockerfile:1
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# CPU build of PyTorch by default; pass --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128 for NVIDIA GPUs
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
# OpenCV (pulled in by InsightFace) needs these system libraries
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
ARG PIP_INDEX_URL=https://pypi.org/simple
# Install uv from PyPI (rather than ghcr.io) so PIP_INDEX_URL applies here too; uv fetches in
# parallel and retries broken downloads, and the cache keeps whatever already arrived
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --index-url "${PIP_INDEX_URL}" --default-timeout=120 uv
COPY requirements.txt .
ENV UV_HTTP_TIMEOUT=120 UV_LINK_MODE=copy
# Pre-install shared PyTorch deps from PIP_INDEX_URL so TORCH_INDEX doesn't route them to files.pythonhosted.org
RUN --mount=type=cache,target=/root/.cache/uv \
    for i in 1 2 3 4 5; do \
      uv pip install --system --index-url "${PIP_INDEX_URL}" pillow numpy sympy networkx && \
      uv pip install --system -r requirements.txt \
        --index-url "${PIP_INDEX_URL}" --extra-index-url "${TORCH_INDEX}" \
        --index-strategy unsafe-best-match && exit 0; \
      echo "install attempt $i failed, retrying"; sleep 10; \
    done; exit 1
COPY app ./app
COPY ui ./ui
EXPOSE 8100
CMD ["python", "-m", "app"]
