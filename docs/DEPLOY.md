# Moving ID Verify to another computer and opening a port

## 1. What to bring

| Item | How |
|---|---|
| Code | `git clone git@github.com:manoj010/ID-detection.git` |
| Model files (8 × `.pth`, ~560 MB) | Not in git. Copy the `models/` folder by hand (USB, network share, private drive) and check the hashes in [models/README.md](../models/README.md) |
| `.env` | Not in git. Copy `.env.example` to `.env` and fill it in (section 3) |
| Old data | Not needed: this machine only has test data. To move real data later, dump MySQL (`mysqldump id_verify`) and copy `storage/` |

## 2. Install and start

Choose one.

**A. Docker (any OS, includes MySQL)**

```
cp .env.example .env        # set API_KEY, MYSQL_PASSWORD, MYSQL_ROOT_PASSWORD, DOCSHIELD_*
docker compose up -d --build
```

For an NVIDIA GPU: `docker compose build --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128`
and add GPU access to the `api` service (`gpus: all`, Docker with the NVIDIA Container Toolkit).

**B. Without Docker (needs `uv` and a MySQL 8 server)**

```
Windows:  start.bat
Linux:    ./start.sh
```

The first run creates `.env` and stops so you can edit it; run it again to
start. For an NVIDIA GPU, set `TORCH_INDEX` to the CUDA build that matches the
driver (see pytorch.org, e.g. `https://download.pytorch.org/whl/cu128`) before
the first run. If `.venv` already exists, delete it to reinstall.

## 3. Settings for an open port

```
HOST=0.0.0.0
PORT=8100
API_KEY=<long random string>   # python -c "import secrets; print(secrets.token_hex(24))"
```

- The server **refuses to start** with `HOST` other than 127.0.0.1 and no
  `API_KEY`, because anyone could then read customers' documents.
  `ALLOW_OPEN_ACCESS=true` overrides this; use it only on a private network.
- Every `/v1` call then needs the header `X-API-Key: <API_KEY>`. The UI asks for
  the key once and keeps it in the browser.
- `/health` and the UI page itself stay open; they show no customer data.

## 4. Check it works

```
curl http://<machine>:8100/health
```

Expect `"database": true`, `"builtin_models": 8`, and `"device": "cuda"` on a
GPU machine. `"reachable": true` under `docshield` once LM Studio is running.

```
curl -H "X-API-Key: <API_KEY>" -F image=@id.jpg -F doc_type=citizenship_front http://<machine>:8100/v1/checks
```

## 5. Before real customer documents

The key keeps strangers out, but the connection is still plain HTTP:

- **HTTPS.** Put the port behind a reverse proxy with a certificate (Caddy,
  nginx) or a tunnel that provides HTTPS (Cloudflare Tunnel, ngrok). Otherwise
  the key and the ID images travel unencrypted.
- **Firewall.** Open only the API port. MySQL in Docker is bound to 127.0.0.1;
  keep a native MySQL closed to the network too.
- **Backups** of MySQL and `storage/`, and a retention rule for customer images.
- **DocShield** on the same machine: run LM Studio there and set
  `DOCSHIELD_BASE_URL=http://127.0.0.1:1234`, so documents never leave the machine.
