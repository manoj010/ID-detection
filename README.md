# ID Verify

An API that checks identity documents (citizenship, national ID, passport,
driving licence…) with two engines in turn:

1. **DocShield**: the `docshield-7b` vision LLM on an OpenAI-compatible server (LM Studio).
2. **DocuGuard**: a ViT pipeline (document type → real/fake → fraud type), copied from `final-project`.

A document either engine finds fake, or one an engine could not check, is
**flagged for staff review**. Nothing is blocked automatically. Staff decisions
and admin uploads become training data, and an admin starts training from the UI.

How it works (engines, flow, training): [docs/OVERVIEW.md](docs/OVERVIEW.md). Design decisions and the full API: [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md).

## Run locally (Windows)

Needs Python 3.11 (`uv` installs it), a MySQL server (Laragon on 3306 works) and
the DocuGuard model files in `models/`.

### Model files

The 8 built-in DocuGuard files (~560 MB) are not in git. Put them in `models/`:

```
resnet18_document_classifier_9k.pth   vit_document_classifier_9k.pth
vit_id_card_binary_20k.pth            vit_id_card_fraud_type_20k.pth
vit_passport_binary_20k.pth           vit_passport_fraud_type_20k.pth
vit_drivers_license_binary_15k.pth    vit_drivers_license_fraud_type_15k.pth
```

They come from DocuGuard's `models/final_models`. Optional DiT-Base versions
(`dit_*.pth`) are used too if placed there.

### Start

```
copy .env.example .env      # then set DOCSHIELD_*
start.bat                   # creates .venv, installs, serves http://127.0.0.1:8100/ui/
```

or by hand:

```
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8100
```

The `id_verify` database and its tables are created on first start.

## Run with Docker

```
docker compose up --build   # MySQL on host port 3309, API on 8100
```

The container reads the model files from `./models` and keeps uploads in `./storage`.

## Use the API

```
curl -F image=@citizenship-front.jpg -F doc_type=citizenship_front -F external_ref=kyc-812 \
     http://127.0.0.1:8100/v1/checks
```

The response has `verdict` (`likely_real` / `suspected_fake` / `inconclusive`),
`flagged`, `flag_reasons`, and the full output of both engines. Interactive API
docs: http://127.0.0.1:8100/docs.

## Tests

```
.venv\Scripts\python.exe -m pytest -q
```

The tests use SQLite in memory and fake engines. One smoke test runs the real
DocuGuard models when they are found in `models/` (or `REAL_MODELS_DIR`).
