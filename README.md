# ID Verify

An API that checks identity documents (citizenship, national ID, passport,
driving licence…) with two engines in turn:

1. **DocShield**: the `docshield-7b` vision LLM on an OpenAI-compatible server (LM Studio).
2. **DocuGuard**: a ViT pipeline (document type → real/fake → fraud type), copied from DocuGuard.

Rule checks follow (duplicates, passport machine-readable lines, dates). A
document that looks fake, or that could not be fully checked, is **flagged for
staff review**. Nothing is blocked automatically. Staff decisions and admin
uploads become training data, and an admin starts training from the UI.

| Doc | What's in it |
|---|---|
| [docs/OVERVIEW.md](docs/OVERVIEW.md) | How it works: technology, engines, flow, training |
| [docs/DEPLOY.md](docs/DEPLOY.md) | Moving to another computer and opening a port |
| [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md) | Design decisions and the full API |
| [docs/CUSTOMERS.md](docs/CUSTOMERS.md) | How staff use the Customers view |
| [docs/OCR.md](docs/OCR.md) | The text reader: a second model that reads the card, compared with DocShield |
| [docs/SETTINGS.md](docs/SETTINGS.md) | Changing the DocShield URL and other options from the Settings tab |
| [docs/RULES.md](docs/RULES.md) | Setting your own instructions and field tests (Rules tab and API) |
| [docs/PROFILES.md](docs/PROFILES.md) | One set of settings per use case (KYC, insurance...): own API keys, confidence bars, minimum age, document types |
| [model-pack/README.md](model-pack/README.md) | The model files (DocuGuard, InsightFace, DocShield): where to get them and where they go |
| [models/README.md](models/README.md) | The DocuGuard files, with checksums |

## Folder layout

```
app/        API code (engines, rules, services, routes)
ui/         admin UI served at /ui
tests/      pytest suite
docs/       documentation
model-pack/ the downloadable model files + install script (files not in git)
models/     DocuGuard model files, filled by model-pack/install (not in git)
storage/    uploads, training images, trained models (created on start, not in git)
```

## Run

**One step:** unzip the model pack into the project folder, then run `.\setup.ps1` (Windows) or `./setup.sh` (Linux/macOS). It does everything below and prints the address and API key.

**Docker (recommended).** Get the model files first: unzip the [model pack](model-pack/README.md)
into `model-pack/` and run `model-pack/install.ps1` (Windows) or `model-pack/install.sh`. Then:

```
docker compose up -d --build
docker compose logs api | grep "generated key"    # the API key, made on first start
```

No `.env` needed: MySQL, the database, settings and an API key are all set up
inside Docker. The API listens on port 8100 (UI at `/ui/`, API docs at `/docs`).
DocShield defaults to LM Studio on the same machine. Details and overrides:
[docs/DEPLOY.md](docs/DEPLOY.md).

**Without Docker.** Needs Python 3.11 (`uv` installs it) and a MySQL 8 server.

```
Windows:  start.bat
Linux:    ./start.sh
```

The first run creates `.env` from `.env.example`; set `DOCSHIELD_*`, then run
again. It listens on 127.0.0.1 with no key; with `HOST=0.0.0.0` a key is
required (generated if `API_KEY` is empty).

## Use the API

```
curl -F image=@citizenship-front.jpg -F doc_type=citizenship_front -F external_ref=kyc-812 \
     http://127.0.0.1:8100/v1/checks
```

Add `-H "X-API-Key: <API_KEY>"` when the server has a key. The response has
`verdict` (`likely_real` / `suspected_fake` / `inconclusive`), `flagged`,
`flag_reasons`, the rule results and the full output of both engines.

## Tests

```
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q
```

The tests use SQLite in memory and fake engines. One smoke test runs the real
DocuGuard models when they are found in `models/` (or `REAL_MODELS_DIR`).
