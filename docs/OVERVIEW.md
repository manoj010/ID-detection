# ID Verify — how it works

What the service uses, the engines that judge a document, how a check flows
through the system, and how the models learn. For the original design
decisions and the full API table, see [IMPLEMENTATION.md](IMPLEMENTATION.md).

## 1. What it does

A customer sends a photo of an identity document: citizenship certificate,
National ID card, passport, driving licence. ID Verify runs it through two AI
engines and a set of rule checks, then gives one verdict:

| Verdict | Meaning | Flagged for staff |
|---|---|---|
| `likely_real` | Both engines say real and no rule raised anything | no |
| `suspected_fake` | An engine says fake, or a rule found evidence of tampering | yes |
| `inconclusive` | Nothing fake, but an engine could not run or a rule needs a person | yes |

Nothing is blocked automatically and the customer is never told. Staff look at
flagged documents, decide real or fake, and that decision becomes training data.

## 2. Technology

| Layer | What is used |
|---|---|
| Language / runtime | Python 3.11 |
| Web API | FastAPI, served by Uvicorn (`python -m app`, host and port from `.env`) |
| Database | MySQL 8.4 through SQLAlchemy 2 and PyMySQL. Local: Laragon on 3306. Docker: its own MySQL on 3309 |
| Settings | pydantic-settings, read from `.env` |
| Image handling | Pillow (decode, EXIF rotation, resize, perceptual hash) |
| Deep learning | PyTorch (CPU build), timm (Vision Transformers), torchvision (ResNet18), albumentations (transforms), scikit-learn (train/validation split) |
| HTTP client | httpx, for calls to the DocShield server |
| Admin UI | Plain HTML, CSS and JavaScript served by the API at `/ui` (no build step) |
| Tests | pytest with SQLite in memory and fake engines |
| Packaging | `requirements.txt` (+ `requirements-dev.txt` for tests), `Dockerfile`, `docker-compose.yml`, `start.bat`, `start.sh` |

## 3. The engines

### Engine 1 · DocShield (vision language model)

| | |
|---|---|
| Model | `docshield-7b` (Q8_0 quantised), a 7-billion-parameter vision LLM |
| Where it runs | LM Studio on a separate machine, reached over an ngrok URL with an OpenAI-compatible API (`/v1/chat/completions`) |
| Input | The image (scaled to at most 1280 px on the long side) and a prompt about Nepali documents, adjusted to the document type and side |
| Output | Strict JSON: `verdict` real/fake, `confidence` 0–100, `summary`, reasons it looks real, reasons it looks fake, boxes around suspicious areas, and the **fields printed on the document** (names in English and Nepali, number, A.D. and B.S. dates, issuing authority, gender, nationality, machine-readable lines) |
| Speed | About 20–25 seconds per document |
| Strengths | Explains its reasoning, points at regions, reads text in both scripts, works on any document type without training |
| Weaknesses | Can be confidently wrong, and can invent text (it once made up passport lines for a card that has none) |
| Origin | The prompt, schema and parsing were ported from `docshield-checker/src/api.js` |

### Engine 2 · DocuGuard (trained image classifiers)

A three-stage pipeline of Vision Transformers, from `final-project` ([https://github.com/royboker/-final-project](https://github.com/royboker/-final-project)):

| Stage | Question | Built-in model | Classes |
|---|---|---|---|
| 1 | What kind of document? | ViT-Tiny `vit_document_classifier_9k.pth` (ResNet18 as an alternative) | ID card, Passport, Driver licence |
| 2 | Real or fake? | ViT-Small, one per type: `vit_passport_binary_20k`, `vit_id_card_binary_20k`, `vit_drivers_license_binary_15k` | Real, Fake |
| 3 | What kind of fake? (only if stage 2 says fake) | ViT-Small, one per type: `vit_*_fraud_type_*` | face morphing, face replacement |

- Stages 2 and 3 average four views of the image (test-time augmentation) for steadier answers.
- The built-in models were trained on **IDNet** (about 290,000 images from 9 European and US jurisdictions). They have never seen a Nepali document.
- Which model judges a document: the trained model for that document type if one is active, otherwise the closest built-in one (passport → passport, driving licence → driver licence, everything else → ID card). Using a built-in model for a Nepali type adds the note `docuguard_not_trained_for:<type>`.
- DiT-Base versions of stages 2 and 3 are supported if their files are present (they are not, currently).
- Speed: about 2–3 seconds per document on CPU.

### Engine 3 · Rule checks (no AI, no training)

| Check | How | Result |
|---|---|---|
| Duplicate image | 64-bit difference hash of every image; an earlier image within distance 6 is a match | Same image sent for another customer → `duplicate_image` (warn) |
| Machine-readable zone | Passport (TD3) and ID-card (TD1) lines are checked against their ICAO 9303 check digits in code | Wrong digits → `mrz_checksum_failed` (fail) |
| MRZ vs printed | Document number and birth date in the MRZ compared with the printed ones | Differ → `mrz_mismatch` (fail) |
| Dates | Expiry passed; birth date in the future or over 120 years ago; issued before birth; citizenship issued before 16 | warn, or fail for issued before birth |

The rule checks that read text depend on DocShield's field extraction. The
check digits are computed in code, so a model that misreads or invents lines
cannot make a tampered document pass.

## 4. Flow of one check

```mermaid
flowchart TD
    A[Customer document<br/>POST /v1/checks] --> B[Validate image<br/>JPEG/PNG/WebP, max 10 MB]
    B --> C[Save to storage/uploads<br/>sha256 + perceptual hash]
    C --> D[DocShield<br/>verdict, reasons, regions, fields]
    D --> E[DocuGuard<br/>doc type → real/fake → fraud type]
    E --> F[Rule checks<br/>duplicates, MRZ, dates]
    F --> G{Combine}
    G -->|fake or tampering| H[suspected_fake · flagged]
    G -->|engine down or warning| I[inconclusive · flagged]
    G -->|all clear| J[likely_real]
    H --> K[(MySQL: checks)]
    I --> K
    J --> K
    K --> L[Staff review in the UI<br/>real or fake + doc type]
    L --> M[(training_samples)]
```

- An engine that fails (server down, model missing) never fails the request.
  Its error is stored, the rest still runs, and the check is `inconclusive`.
- Every reason is listed in `flag_reasons`; things that do not flag on their
  own are in `notes`.

## 5. Flow of learning

```mermaid
flowchart LR
    R[Staff review decision] --> S[(training_samples)]
    U[Admin uploads labelled images] --> S
    S --> T[Admin starts a training run]
    T --> V[Background thread trains on CPU<br/>progress saved to training_runs]
    V --> W[(trained_models<br/>new version)]
    W --> X{Better than active?<br/>≥ 20 samples, ≥ 80 %}
    X -->|yes| Y[Active: used for the next checks]
    X -->|no| Z[Kept inactive<br/>admin can activate by hand]
```

- **Two sources of labels:** a staff decision on a check (reviewing again
  updates the same sample), or labelled images uploaded by an admin. The models
  never learn from their own verdicts.
- **What gets trained:** for each document type with enough data, a real/fake
  model (at least 2 real and 2 fake), a fraud-type model (at least 2 kinds of
  fake with 2 images each), and a document-type model across types (at least 2
  types with 2 images each).
- **How:** fine-tuning starts from the active trained model or the closest
  built-in one, 80/20 train/validation split, AdamW, focal loss for the real/fake and fraud-type models,
  light augmentation that keeps tampering artefacts, best epoch kept.
- **Going live:** only with at least `MIN_ACTIVATE_SAMPLES` (20) samples,
  validation accuracy of at least `MIN_ACTIVATE_VAL_ACC` (80 %), and a higher
  score than the active version. The reason is saved and shown in the UI.
- One run at a time. A run cut off by a restart is marked failed on start-up.

## 6. Where data lives

| What | Where |
|---|---|
| Checks, reviews, samples, runs, model versions | MySQL database `id_verify`: tables `checks`, `training_samples`, `training_runs`, `trained_models` |
| Uploaded documents | `storage/uploads/<year>/<month>/<sha>.<ext>` |
| Training images | `storage/samples/…` (review samples are copies of the upload) |
| Trained model files | `storage/models/<stage>_<type>_<id>.pth` |
| Built-in model files | `models/` in the project folder (about 560 MB, not in git) |

Tables and new columns are created automatically on start-up.

## 7. Document types

`citizenship_front`, `citizenship_back`, `national_id_front`,
`national_id_back`, `passport`, `drivers_license_front`,
`drivers_license_back`, `other`. Each side is its own type because the two
sides look nothing alike and need separate models. New types can be sent
without code changes.

## 8. API at a glance

| Call | Purpose |
|---|---|
| `POST /v1/checks` | Check a document (`image`, optional `doc_type`, `external_ref`) |
| `GET /v1/checks`, `GET /v1/checks/{id}`, `/image` | List and read checks |
| `POST /v1/checks/{id}/review` | Staff decision → training sample |
| `GET/POST/DELETE /v1/training/samples` | Training set |
| `POST /v1/training/runs`, `GET /v1/training/runs` | Start and follow training |
| `GET /v1/models`, `POST /v1/models/{id}/activate` / `deactivate` | Model versions |
| `GET /health` | Database, DocShield and model status |

Interactive docs at `/docs`. With `API_KEY` set, every `/v1` call needs the
`X-API-Key` header; `/health` and the UI page stay open. Without a key the
server generates one when it listens beyond 127.0.0.1 (see [DEPLOY.md](DEPLOY.md)).

## 9. Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `HOST`, `PORT` | `127.0.0.1`, 8100 | Where the server listens |
| `API_KEY` | empty | Key for every `/v1` route; generated and saved in `STORAGE_DIR/api_key.txt` if empty while `HOST` is not 127.0.0.1 |
| `ALLOW_OPEN_ACCESS` | false | Allow a network `HOST` without a key (private networks only) |
| `DATABASE_URL` | `mysql+pymysql://root:@127.0.0.1:3306/id_verify` | MySQL connection; the database is created if missing |
| `MYSQL_PASSWORD` | built-in default | Docker Compose's own MySQL (not reachable from outside Docker) |
| `STORAGE_DIR` | `./storage` | Uploads, samples, trained models |
| `BUILTIN_MODELS_DIR` | `./models` | DocuGuard built-in `.pth` files |
| `MAX_UPLOAD_MB` | 10 | Largest accepted image |
| `DOCSHIELD_ENABLED`, `DOCSHIELD_BASE_URL`, `DOCSHIELD_API_KEY`, `DOCSHIELD_MODEL`, `DOCSHIELD_TIMEOUT` | on, –, –, `docshield-7b`, 120 | DocShield server |
| `DOCUGUARD_ENABLED` | on | Turn DocuGuard off |
| `MIN_ACTIVATE_VAL_ACC`, `MIN_ACTIVATE_SAMPLES` | 0.8, 20 | When a trained model goes live on its own |
| `DUPLICATE_MAX_DISTANCE` | 6 | How close two images must be to count as the same |

## 10. Code map

```
app/__main__.py                start the server (python -m app); generates a key for an open port
app/main.py                    app, routes, /ui, /health, start-up
app/auth.py                    optional API key
app/config.py, db.py, models.py  settings, database, tables
app/storage.py                 image validation and files on disk
app/engines/docshield.py       DocShield client and Nepali prompt
app/engines/docuguard/         model classes (model_loader.py) and the 3-stage pipeline
app/rules/mrz.py, fields.py    MRZ check digits and field consistency
app/services/checks.py         one check end to end, verdict, review → sample
app/services/duplicates.py     perceptual hash and duplicate search
app/services/training.py       dataset rules, trainer, activation rule
app/services/registry.py       active model per document type
app/routes/                    HTTP endpoints
ui/                            admin UI
tests/                         pytest suite
```

## 11. Known limits

- DocuGuard is untrained on Nepali documents, so its answers on them are weak
  until Nepali samples are collected and trained.
- Machine-readable lines are read by DocShield, not a dedicated OCR engine.
- Bikram Sambat dates are read but not converted, so date checks use A.D.
  dates only.
- Duplicate detection catches re-sent files, not a fresh photo of the same card.
- Training runs on CPU: fine for hundreds of images, slow for tens of thousands.
- Plain HTTP and images unencrypted on disk. Put HTTPS in front and encrypt
  storage before real customer documents (see [DEPLOY.md](DEPLOY.md)).

## 12. Planned

- Faces (InsightFace, IMPLEMENTATION.md section 11): built: photo on the document, ghost-photo check, the same customer across documents and years (data + age-aware face match), same face or citizenship number on another customer, Customers tab. Next: selfie + liveness, then tuning thresholds on reviewed documents.
- Generating fake training samples from real ones (photo swap, text edits, re-photographed screens).
- Bikram Sambat to A.D. conversion.
- Comparing document fields with what the customer typed in LianInbox KYC.
- LianInbox integration: call `POST /v1/checks` from the KYC flow and send staff decisions to `/review`.

## Choosing the document type automatically

When the sender does not say what the document is ("Detect automatically"), the type is settled in two steps:

1. **Before the checks.** DocShield is asked one short question (about 6 seconds): which document and which side, with a confidence and the words it used. An answer of 70% or more is used for everything that follows: the guidance given to DocShield, the forgery models, the field rules and the front/back pairing. A photo answer (`selfie`, `passport_photo`) switches on the photo-only check.
2. **After the checks.** The text read from the card is compared with the type that was used: two machine-readable passport lines on a "citizenship" card, or a card that says "National ID, back" sent as a front, is a conflict.

A shaky answer (under 70%) is not used: the type stays unknown and the check is flagged `doc_type_uncertain` so staff choose it. A conflict between the text and the type is flagged `doc_type_uncertain` (detected) or `doc_type_mismatch` (chosen by the sender). Nothing is blocked. The result shows the type, how it was decided and how sure DocShield was; the type chosen at review is still saved as the training label. If DocShield is off or unreachable, the check carries on without a type as before.
