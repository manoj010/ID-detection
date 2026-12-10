# ID Verify

A self-hosted service that checks identity documents (citizenship certificates,
National ID cards, passports, driving licences, plus selfies) and tells your
staff which ones look fake or need a person to look at them.

You send it a photo. It sends back a verdict, the reasons, the text it read off
the card, and whether the face matches the other photos of the same customer.
Nothing is ever blocked automatically: suspicious documents are **flagged for
staff review**, and each staff decision becomes training data.

## What it checks

| Check | How |
|---|---|
| Does the text on the card make sense? | **DocShield**, a vision LLM (`docshield-7b`) on an OpenAI-compatible server such as LM Studio, reads the fields and judges the layout |
| Does the image look tampered or fake? | **DocuGuard** (from [royboker/-final-project](https://github.com/royboker/-final-project)), three Vision Transformer models: document type, real/fake, fraud type |
| Is a second reader consistent? | Optional **text reader**: another vision model reads the card and is compared with DocShield (dates, numbers, names) |
| Are the fields valid? | **Rules**: age limits, date logic (B.S. and A.D.), expiry, ID-number patterns, passport MRZ lines, your own custom rules |
| Is it a copy of something seen before? | **Duplicates**: perceptual hash across all earlier checks |
| Is it the same person across documents? | **InsightFace** face matching, shown as a match percentage on the customer view |

Verdicts: `likely_real`, `suspected_fake`, `inconclusive`. Anything other than
`likely_real` is flagged for staff.

## Parts you work with

- **API** (`/v1/...`, docs at `/docs`): send one image (`/v1/checks`) or a document plus a selfie (`/v1/checks/batch`), read results, list customers.
- **Admin UI** (the home page, `http://localhost:8100`): run checks, review flagged ones, see customers, edit rules, change settings (DocShield address and so on) without touching files, manage profiles, start training. The header shows live online/offline lights for the database, DocShield and the models.
- **Profiles**: one set of settings per use case. A KYC profile can need age 16 and 90% confidence while an insurance profile needs more or less, each with its own API key. See [docs/PROFILES.md](docs/PROFILES.md).
- **Training**: staff decisions and admin uploads are kept as labelled images; an admin starts training from the UI, and a new model goes live only if it beats the active one.

## Requirements

- Docker (Desktop on Windows/macOS, Engine on Linux). This is all you need for the recommended setup.
- The model files (about 900 MB, not in git): [download the model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing).
- A DocShield server (LM Studio running `docshield-7b`, local or through a tunnel). Without it the image and rule checks still run, but the text check is off and results are `inconclusive`.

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
| [Model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing) | Download (about 900 MB): the DocuGuard and InsightFace files plus install scripts. Unzip into the project folder |
| [models/README.md](models/README.md) | The DocuGuard files, with checksums |

## Folder layout

```
app/        API code (engines, rules, services, routes)
ui/         admin UI served at /ui
tests/      pytest suite
docs/       documentation
model-pack/ appears when you unzip the downloaded model pack (not in git)
models/     DocuGuard model files, filled by model-pack/install (not in git)
storage/    uploads, training images, trained models (created on start, not in git)
```

## Run

**One step:** unzip the model pack into the project folder, then run `.\setup.ps1` (Windows) or `./setup.sh` (Linux/macOS). It does everything below and prints the address and API key.

**Docker (recommended).** Get the model files first: unzip the [model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing)
into `model-pack/` and run `model-pack/install.ps1` (Windows) or `model-pack/install.sh`. Then:

```
docker compose up -d --build
docker compose logs api | grep "generated key"    # the API key, made on first start
```

No `.env` needed: MySQL, the database, settings and an API key are all set up
inside Docker. The API listens on port 8100 (the page is at the root, API docs at `/docs`).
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

## Credits

The image-forgery models and the three-stage pipeline (DocuGuard) come from
[royboker/-final-project](https://github.com/royboker/-final-project). ID Verify copies the model loader, pipeline and
trainer from it and runs the trained model files.

## Sign in

The web UI needs an account. The first start creates `superadmin` with the password `superadmin`: change it under **My account** before anyone else can reach the server. A superadmin adds other users there (a *user* can check, review and look up customers). API callers send `X-API-Key` as before; without a key or a sign-in the API answers 401 (set `LOGIN_REQUIRED=false` to leave a local, key-less server open).
