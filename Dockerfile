FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# CPU build of PyTorch by default; pass --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128 for NVIDIA GPUs
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url ${TORCH_INDEX}
COPY app ./app
COPY ui ./ui
EXPOSE 8100
CMD ["python", "-m", "app"]
