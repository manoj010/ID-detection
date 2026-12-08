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
| [models/README.md](models/README.md) | The model files to copy in, with checksums |

## Folder layout

```
app/        API code (engines, rules, services, routes)
ui/         admin UI served at /ui
tests/      pytest suite
docs/       documentation
models/     built-in model files, copied in by hand (not in git)
storage/    uploads, training images, trained models (created on start, not in git)
```

## Run

Needs Python 3.11 (`uv` installs it), a MySQL 8 server and the model files in
`models/`.

```
Windows:  start.bat
Linux:    ./start.sh
Docker:   docker compose up -d --build     (includes MySQL)
```

The first run creates `.env` from `.env.example`; set `DOCSHIELD_*` (and for
Docker the MySQL passwords), then run again. The UI is at
http://127.0.0.1:8100/ui/ and the API docs at http://127.0.0.1:8100/docs.
The database and its tables are created on first start.

By default the server listens on 127.0.0.1 with no key. To open a port, set
`HOST=0.0.0.0` and `API_KEY`; see [docs/DEPLOY.md](docs/DEPLOY.md).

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
