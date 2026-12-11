# Moving ID Verify to another computer and opening a port

## 0. The quick way

On the new computer: install Docker, unzip the [model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing) into the project folder, then run

```
.\setup.ps1        # Windows (PowerShell)
./setup.sh         # Linux / macOS
```

It checks Docker, installs and verifies the models, creates `.env`, asks for the DocShield address, builds, starts, waits until the server answers and prints the page address and API key. Safe to run again. Options: `-NoStart` / `--no-start`, `-OpenAccess` / `--open-access`, `-DocShieldUrl` / `--docshield-url`. The sections below are what it does, step by step.

## 1. What to bring

| Item | How |
|---|---|
| Code | `git clone git@github.com:manoj010/ID-detection.git` |
| Model files (8 × `.pth`, ~560 MB) | Not in git. Get the [model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing) (one download), unzip it into `model-pack/` and run `model-pack/install.ps1` (or `.sh`): it copies them into `models/` and checks the hashes |
| Face model (InsightFace `buffalo_l`, ~280 MB) | Included in the model pack (installed to `storage/insightface/`, which Docker mounts). Without it, it downloads on the first check and stays there |
| Settings | Nothing to do for Docker: every setting has a default in `docker-compose.yml`. Overrides go in an optional `.env` (section 3) |
| Nepali real/fake model and its training set | Optional. They hold real people's ID images, so they are only in the private full pack, shared with named people. The install script copies them to `storage/`. The model is not activated |
| Old data | Not needed: this machine only has test data. Accounts, APIs and reviews stay in the old database |

## 2. Start with Docker (recommended)

Needs Docker (Docker Desktop on Windows/macOS, Docker Engine on Linux).

```
docker compose up -d --build
```

That's all. It builds the API image, starts MySQL (not reachable from outside
Docker), creates the database and tables, and serves on port **8100**.

**Get the API key.** With no `API_KEY` set, the server generates one on first
start, keeps it in the storage volume (same key after restarts) and prints it:

```
docker compose logs api | grep "generated key"
```

API calls send it as the `X-API-Key` header.

**Sign in to the UI** (`http://<machine>:8100`). A new database has one account,
`superadmin@example.com` / `password`. The server asks for a new password at the first
sign-in; do that before anyone else can reach the machine. Other accounts,
plans and APIs are in [ACCOUNTS.md](ACCOUNTS.md).

## HTTPS

Without it, passwords and identity documents cross the network unencrypted. Caddy runs in front of the API:

```
DOMAIN=verify.example.com docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
```

(PowerShell: `$env:DOMAIN="verify.example.com"` first. Or put `DOMAIN=` in `.env`.) A real domain pointing at the
machine, with ports 80 and 443 open, gets a free certificate by itself. `DOMAIN=localhost` or an IP address
gets one from Caddy's own authority, which browsers warn about. Port 8100 then answers only on the machine
itself. Needs Docker Compose 2.24 or newer. Keep using both `-f` files for later commands.

## Backups

```
docker compose --profile backup up -d
```

copies the database and the stored images into `./backups/<date-time>/` at once and then every 24 hours,
keeping 7 days (`BACKUP_EVERY_HOURS`, `BACKUP_KEEP_DAYS`). The copies contain identity documents and are not
encrypted: protect that folder, and copy it to another machine, or one disk failure takes both.

To go back to a copy (everything made after it is lost):

```
docker compose stop api
docker compose run --rm restore 20261211-020000
docker compose start api
```

The `.env` file and the model files are not in the backup.

**Useful commands**

```
docker compose ps                 # both services should be running / healthy
docker compose logs -f api        # follow the API log
docker compose down               # stop (data is kept in volumes)
docker compose up -d --build      # update after git pull
docker compose down -v            # stop AND delete all data (database, uploads, trained models)
```

Updating keeps your data. On start-up the API upgrades the database schema by
itself (Alembic migrations). A database from before migrations existed gets
the new columns and is marked current. `docker compose logs api | grep -i alembic`
shows what ran.

**NVIDIA GPU.** Put `TORCH_INDEX=https://download.pytorch.org/whl/cu128` in
`.env` (match your driver, see pytorch.org), install the NVIDIA Container
Toolkit, and add under the `api` service in `docker-compose.yml`:

```yaml
    gpus: all
```

## 3. Optional settings (`.env` next to `docker-compose.yml`)

Only for values you want to change; anything left out uses the default.

| Variable | Default | Change it to… |
|---|---|---|
| `PORT` | 8100 | publish the API on another host port |
| `API_KEY` | generated | choose your own key (`python -c "import secrets; print(secrets.token_hex(24))"`) |
| `DOCSHIELD_BASE_URL` | `http://host.docker.internal:1234` (LM Studio on this machine) | point at another DocShield server, e.g. an ngrok URL |
| `DOCSHIELD_MODEL` | `docshield-7b` | the exact model id LM Studio shows (e.g. `docshield-7b@q8_0`) |
| `DOCSHIELD_API_KEY` | empty | the DocShield server's key, if it needs one |
| `MYSQL_PASSWORD` | built-in default | your own database password (set it before the first start; MySQL is not reachable from outside Docker either way) |
| `TORCH_INDEX` | CPU build | the CUDA build for a GPU |
| `LOGIN_REQUIRED` | true | `false` to run without sign-in when `API_KEY` is empty (without Docker, on `127.0.0.1` only) |
| `ALLOW_OPEN_ACCESS` | false | `true` to run without any key (private networks only) |

After changing `.env`: `docker compose up -d` (add `--build` for `TORCH_INDEX`).

## 4. Check it works

```
curl http://<machine>:8100/health
```

Expect `"database": true`, `"builtin_models": 8`, `"auth_required": true`, and
`"device": "cuda"` on a GPU machine. Under `docshield`, `"reachable": true`
once LM Studio is running with its server on.

```
curl -H "X-API-Key: <key>" -F image=@id.jpg -F doc_type=citizenship_front http://<machine>:8100/v1/checks
```

## 5. Without Docker (alternative)

Needs `uv` and a MySQL 8 server. Run `start.bat` (Windows) or `./start.sh`
(Linux). The first run creates `.env` from `.env.example` and stops so you can
edit it. Set `HOST=0.0.0.0` to open the port; a key is generated the same way
if `API_KEY` is empty (kept in `storage/api_key.txt`).

## 6. Before real customer documents

The key keeps strangers out, but the connection is still plain HTTP:

- **HTTPS.** Put the port behind a reverse proxy with a certificate (Caddy,
  nginx) or a tunnel that provides HTTPS (Cloudflare Tunnel, ngrok). Otherwise
  the key and the ID images travel unencrypted.
- **Firewall.** Open only the API port.
- **Backups** of the `mysql-data` and `storage-data` volumes, and a retention
  rule for customer images.
- **DocShield** on the same machine (the default), so documents never leave it.
