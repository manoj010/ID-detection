# ID Verify — implementation plan

A standalone API (plus a small admin UI) that checks identity documents a
customer sends: citizenship certificate, national ID, passport, driving licence
and similar. It is built to be called by LianInbox's KYC flow later; for now
it runs on its own and nothing in omichat changes.

## 1. Settled decisions

| Topic | Decision |
|---|---|
| Checks, in order | 1. **DocShield**: the `docshield-7b` vision LLM on an OpenAI-compatible (LM Studio) server. 2. **DocuGuard**: the ViT pipeline from `final-project` (document type → real/fake → fraud type). 3. **Faces** (InsightFace, stage 3 — see section 11): the photo on the document, and later the same person across documents. |
| What a "fake" result does | It **flags the check for staff review**. It never blocks, and the customer is never told. |
| Training labels | Come only from **people**: a staff review decision on a check, or an admin uploading labelled samples. The models never learn from their own verdicts. |
| When training runs | Only when an admin starts it. Each run produces new model versions. A version goes live on its own only if it clears a minimum score and sample count and beats the active one; otherwise an admin can activate it by hand or switch back to an older version. |
| Code reuse | DocuGuard's model loader, pipeline and trainer are **copied** into this repo (not imported from `final-project`), so this repo stands alone. |
| Storage | **MySQL** for all records. Image files and trained `.pth` files on local disk; MySQL keeps their paths. |
| Auth | Optional `API_KEY` (`X-API-Key` header) on every `/v1` route. Off on 127.0.0.1; on the network a key is generated if none is set. |
| Runtime | Python 3.11, FastAPI, runs on CPU. Local MySQL (Laragon, port 3306) for development; `docker-compose.yml` brings up its own MySQL on port 3309. |
| Out of scope now | omichat changes, Cloudinary, OAuth, user accounts, PDF input. |

## 2. Request flow

```
client ──POST /v1/checks (image, doc_type?, external_ref?)──► API
   1. validate image (jpg/png/webp, ≤ 10 MB), save to storage/uploads/<yyyy>/<mm>/<id>.<ext>
   2. DocShield   → verdict real|fake, confidence, reasons, suspicious regions, and the
                    fields printed on the document (prompt is Nepal- and doc-type-aware)
   3. DocuGuard   → stage 1 doc type, stage 2 real/fake (TTA), stage 3 fraud type if fake
   4. faces       → photo on the document, its embedding and crop, ghost-photo match
   5. rule checks → duplicates (perceptual hash), passport/ID MRZ check digits,
                    field consistency (needs DocShield's fields)
   6. combine     → overall verdict + flag + reasons
   7. store the row in `checks`, return it
```

An engine that fails (server down, model file missing) does not fail the
request: its error is recorded, the other engine still runs, and the check is
flagged as `inconclusive`.

### Combined verdict

| Condition | `verdict` | `flagged` |
|---|---|---|
| Any engine says fake, or a rule found tampering | `suspected_fake` | yes |
| Nothing fake, but an engine failed or a rule needs a person | `inconclusive` | yes |
| Both engines say real and no rule raised anything | `likely_real` | no |

`flag_reasons` lists every reason, e.g. `docshield_fake`, `docuguard_fake`,
`docshield_unavailable`, `docuguard_unavailable`, and the rule codes below.

`notes` lists things that do not flag on their own, e.g.
`docuguard_not_trained_for:citizenship` when DocuGuard falls back to its
generic ID-card model for a document type it has no trained model for.

### Rule checks (no training needed)

Stored in `checks.rules`. Each issue has a severity: **fail** (evidence of
tampering → `suspected_fake`), **warn** (needs a person → `inconclusive`),
**note** (shown, does not flag).

| Code | Severity | When |
|---|---|---|
| `mrz_checksum_failed` | fail | Passport (TD3) or ID-card (TD1) MRZ check digits do not match (ICAO 9303) |
| `mrz_mismatch` | fail | Printed document number or birth date differs from the MRZ |
| `issued_before_birth` | fail | Issue date is before the birth date |
| `duplicate_image` | warn | The same or a near-identical image was sent for another customer (different or missing `external_ref`) |
| `document_expired` | warn | Expiry date has passed |
| `implausible_birth_date` | warn | Birth date in the future or over 120 years ago |
| `issued_before_16` | warn | Citizenship issued before age 16 |
| `mrz_not_read`, `mrz_unreadable`, `foreign_document` | note | Passport MRZ not read, lines the wrong length, MRZ nationality not NPL |
| `ghost_photo_mismatch` | warn | NID / passport ghost photo does not match the main photo (section 11) |
| `face_not_found`, `face_too_small`, `face_unavailable` | note | No usable photo found, or the face engine did not run (section 11) |
| `dob_mismatch`, `citizenship_number_mismatch`, `face_mismatch`, `same_face_different_identity` | fail (`face_mismatch` only for recent photos) | Clash with the same customer's earlier document (section 11) |
| `gender_mismatch`, `name_mismatch`, `face_weak_match`, `citizenship_number_other_customer`, `face_on_other_customer` | warn | Needs a person (section 11) |
| `name_variant`, `face_weak_match_age_gap` | note | Spelling variant; weak face match across 10+ years |

The MRZ text comes from DocShield (no OCR engine is installed yet). The check
digits are computed in code, so a model that misreads or invents MRZ lines
cannot make a tampered document pass; it can only cause a false `fail` or a
`not_found`. A dedicated OCR engine can replace the reading step later.

Field checks only use A.D. dates printed on the document. B.S.-only dates are
kept as text and not converted yet.

Duplicates use a 64-bit difference hash (distance ≤ `DUPLICATE_MAX_DISTANCE`,
default 6). It catches the same file re-sent or re-saved, not a fresh photo of
the same card.

### Which DocuGuard model judges the document

1. Stage 1 always runs and is reported (the active custom doc-type model if
   one is trained, else the built-in 3-class ViT-Tiny).
2. The doc type used for stage 2 and 3 is the caller's `doc_type` hint if
   given, else the stage 1 prediction.
3. If an **active custom model** exists for that doc type, use it.
4. Otherwise fall back to a built-in model: `passport…` → passport,
   `drivers_license…` → driver licence, everything else (`citizenship_*`,
   `national_id_*`, `other`) → ID card, and add the
   `docuguard_not_trained_for:<type>` note.

Known limit: the built-in models were trained on IDNet documents from 9
European / US jurisdictions. Until Nepali samples are collected and trained,
treat DocuGuard results on Nepali documents as weak.

## 3. Training, two ways

```
 A. staff review                         B. admin upload
 POST /v1/checks/{id}/review             POST /v1/training/samples
 {label: real|fake, doc_type,            (files[], doc_type, label,
  fraud_type?, note?}                     fraud_type?)
        │                                        │
        └────────────► training_samples ◄────────┘
                      (source = review | admin)
                              │
             admin: POST /v1/training/runs  (stage, doc_type?, epochs …)
                              │
              background thread trains, writes progress to training_runs
                              │
              each finished model → trained_models (new version; active only if it is better)
```

- Reviewing a check again replaces its earlier sample, so one check gives at
  most one sample.
- Every check can be reviewed, not only flagged ones, so the training set gets
  real documents too. The review screen lists flagged checks first.
- Minimum data per task (same rules as DocuGuard): stage 1 needs ≥ 2 doc types
  with ≥ 2 images each; stage 2 needs ≥ 2 real and ≥ 2 fake for a doc type;
  stage 3 needs ≥ 2 fraud types with ≥ 2 images each.
- One training run at a time. A run interrupted by a restart is marked failed
  on the next start-up.
- Fine-tuning starts from the active trained weights or the matching built-in ones.
- A new version goes live on its own only when it has at least
  `MIN_ACTIVATE_SAMPLES` samples (default 20), validation accuracy of at least
  `MIN_ACTIVATE_VAL_ACC` (default 0.8), and a higher score than the active
  version. The reason is stored in `trained_models.activation_note` and shown
  in the UI.

## 4. Database (MySQL)

| Table | Purpose / key columns |
|---|---|
| `checks` | `id` (uuid), `external_ref` (e.g. KYC submission id), `source` (api/ui), `doc_type_hint`, `image_path`, `image_sha256`, `width`, `height`, `verdict`, `flagged`, `flag_reasons` (json), `notes` (json), `docshield` (json), `docshield_error`, `docuguard` (json), `docuguard_error`, `rules` (json), `phash`, `face_embedding` (blob, 512 float32), `face_crop_path`, `citizenship_no` (indexed), `duration_ms`, `review_status` (pending/reviewed), `review_label`, `review_doc_type`, `review_fraud_type`, `review_note`, `reviewed_by`, `reviewed_at`, `created_at` |
| `training_samples` | `id`, `doc_type`, `doc_slug`, `label` (real/fake), `fraud_type`, `image_path`, `image_sha256`, `width`, `height`, `source` (review/admin), `check_id` (unique, nullable), `created_by`, `created_at` |
| `training_runs` | `id`, `status` (running/completed/failed), `stage`, `doc_type`, `arch`, `epochs`, `batch_size`, `learning_rate`, `device`, `progress`, `current_task`, `history` (json), `error`, `started_at`, `finished_at` |
| `trained_models` | `id`, `stage` (doc_type/binary/fraud_type), `doc_slug` (null for doc_type), `arch`, `path`, `label_map` (json), `val_acc`, `num_samples`, `run_id`, `active`, `activation_note`, `created_at`. At most one active row per (stage, doc_slug). |

The schema is managed by Alembic migrations in `app/migrations/`, and the
server upgrades the database on start-up (section 12).

## 5. API

All routes under `/v1`, JSON responses, `X-API-Key` header when `API_KEY` is set.

| Method & path | Purpose |
|---|---|
| `GET /health` | database, engines, and whether DocShield actually answers (section 12) |
| `POST /v1/checks` | multipart: `image`, `doc_type?`, `external_ref?`, `mode?` (`sync` default / `async`), `callback_url?` → full result (sync) or `202` with `status: processing` (async) |
| `GET /v1/checks/{id}` | one check |
| `GET /v1/checks/{id}/image` | the stored image |
| `GET /v1/checks/{id}/face` | the photo cropped from the document (section 11) |
| `GET /v1/customers?q=` | customers (`external_ref`) with document and flag counts |
| `GET /v1/customers/{ref}` | one customer's documents side by side, with a face-similarity matrix |
| `GET /v1/checks` | list; filters `flagged`, `review_status`, `status`, `doc_type`, `external_ref`; paged |
| `POST /v1/checks/{id}/review` | staff decision → training sample |
| `GET /v1/training/samples` | list samples + per-doc-type summary and readiness |
| `POST /v1/training/samples` | upload labelled images |
| `DELETE /v1/training/samples/{id}` | remove a sample |
| `GET /v1/training/samples/{id}/image` | sample image |
| `POST /v1/training/runs` | start training |
| `GET /v1/training/runs` / `{id}` | progress and history |
| `GET /v1/models` | built-in and trained models, which is active |
| `POST /v1/models/{id}/activate` | switch to this version |
| `POST /v1/models/{id}/deactivate` | go back to the built-in model |

`doc_type` values: `citizenship_front`, `citizenship_back`,
`national_id_front`, `national_id_back`, `passport`, `drivers_license_front`,
`drivers_license_back`, `other`. Each side is its own type because the two
sides look nothing alike and need separate models. Unknown values are
slugified and kept, so new document types can be added without code changes.

### Example check response

```json
{
  "id": "3f1c…",
  "external_ref": "kyc-submission-812",
  "doc_type_hint": "citizenship",
  "verdict": "suspected_fake",
  "flagged": true,
  "flag_reasons": ["docshield_fake"],
  "notes": ["docuguard_not_trained_for:citizenship"],
  "docshield": {"verdict": "fake", "confidence": 82, "summary": "…",
                "real_indicators": [], "fake_indicators": ["…"],
                "regions": [{"label": "Photo", "reason": "…", "left": 10.2, "top": 22.0, "width": 18.5, "height": 30.1}]},
  "docuguard": {"doc_type": {"predicted": "ID Card", "confidence": 0.91},
                "judged_as": "id_card", "model": "builtin:vit",
                "binary": {"predicted": "Real", "confidence": 0.77},
                "fraud_type": null},
  "review_status": "pending",
  "created_at": "2026-12-08T10:15:02+05:45"
}
```

## 6. Admin UI (`/ui`)

Plain HTML + JS served by the API (no build step).

1. **Check**: upload an image, pick the doc type, see both engines' results,
   the suspicious regions drawn on the image, and the combined verdict.
2. **Review**: list of checks (flagged first); open one, decide real/fake,
   set doc type and fraud type, save. Shows if it is already a training sample.
3. **Training**: dataset summary per doc type with readiness, admin upload of
   labelled images, start a run, live progress, run history.
4. **Models**: trained versions per slot, activate / deactivate.
5. **Customers**: one customer's documents side by side: photos, key fields,
   face similarity between every pair, identity issues (section 11).

## 7. Repository layout

```
app/
  main.py            FastAPI app, routers, /ui static mount, start-up hooks
  config.py          settings from .env
  db.py              SQLAlchemy engine/session
  models.py          ORM tables
  storage.py         image validation + saving
  engines/
    docshield.py     DocShield client (server-side port of docshield-checker/src/api.js)
    docuguard/
      model_loader.py  copied from final-project
      pipeline.py      stage 1-3 with custom-model routing
    face.py          InsightFace detector + embeddings (lazy-loaded)
  services/
    faces.py         photo on the document, ghost-photo check, face crop
    identity.py      same customer across documents; other customers
    checks.py        run engines, combine verdict, review → sample
    training.py      dataset rules + background trainer (from final-project)
    registry.py      active model lookup in MySQL
  rules/             mrz.py, fields.py, identity.py (pure checks)
  routes/            health, checks, customers, training, models
ui/                  index.html, styles.css, app.js (loads js/), js/views/ one file per page
tests/               pytest (SQLite in memory, engines faked)
storage/             uploads/, samples/, models/, faces/, insightface/   (gitignored)
```

## 8. Configuration (`.env`)

```
DATABASE_URL=mysql+pymysql://root:@127.0.0.1:3306/id_verify
STORAGE_DIR=./storage
BUILTIN_MODELS_DIR=./models
DOCSHIELD_ENABLED=true
DOCSHIELD_BASE_URL=https://xxxx.ngrok-free.dev
DOCSHIELD_API_KEY=
DOCSHIELD_MODEL=docshield-7b
DOCSHIELD_TIMEOUT=120
DOCUGUARD_ENABLED=true
MIN_ACTIVATE_VAL_ACC=0.8
MIN_ACTIVATE_SAMPLES=20
DUPLICATE_MAX_DISTANCE=6
MAX_UPLOAD_MB=10
```

The built-in `.pth` files (~560 MB) live in the project's `models/` folder,
which git ignores. Relative paths in `.env` start at the project folder.

## 9. Build order

1. Repo, this doc, config, database tables.
2. DocShield client.
3. DocuGuard copy + pipeline with custom-model routing.
4. Checks API + combined verdict + review → training sample.
5. Training samples, background trainer, model versions.
6. Admin UI.
7. Tests, then a live run against Laragon MySQL with real images.

## 10. Later (not in this build)

- LianInbox: call `POST /v1/checks` from `KycService::saveFile`, show the flag
  in the KYC review screen, and send staff decisions to `/review`.
- PDF input, Alembic migrations, S3-style storage, retention / deletion rules.

## 11. Stage 3 — faces (InsightFace)

DocShield and DocuGuard ask "is this document fake?". The face stage asks
"is this the same person?". The question can span documents and customers,
so faces are a separate part of the same service: their own engine, rule
section, endpoints and UI tab. They are not part of either document engine.
Faces share the database, storage, API key, review queue and Docker image
with the rest of the service.

**Library:** InsightFace 2.x (`insightface` on PyPI). It uses ONNX Runtime,
so there is no PyTorch dependency and no C++ build. The model pack is
`buffalo_l`: SCRFD face detector + ArcFace 512-d embedding. It downloads
(~280 MB) on first use into `STORAGE_DIR/insightface`. The code is MIT; the
pretrained models are non-commercial. A commercial licence is needed before
production; testing is fine.

### Settled decisions

- The customer link is `external_ref`, the same field the duplicate check
  already uses. LianInbox will pass its contact id there. No new column.
- A weak face match on its own never marks a document fake when the photos
  are years apart. Data that does not age (name, date of birth, parents'
  names, citizenship number) carries the identity; the face confirms it.
- Every flag still goes to staff review only.

### Build steps

| Step | What | Status |
|---|---|---|
| 1 | Find the photo on each ID, store its embedding and a face crop, ghost-photo check | built |
| 2 | Cross-document data matching per `external_ref` (name, DOB, parents, citizenship no.) | built |
| 3 | Face comparison between a customer's documents, with an age-gap-aware threshold | built |
| 4 | Customer gallery: every earlier document not reviewed as fake is a reference; the best match decides | built |
| 5 | Selfie upload + InsightFace RGB liveness add-on | next |
| 6 | Same face / citizenship number on another customer's document | built |
| 7 | Threshold tuning from staff decisions | needs reviewed data |

### Step 1 — photo on the document

On each check the face engine detects every face and keeps the largest one as
the document photo. It stores:

- the photo's 512-d embedding in `checks.face_embedding` (2 KB, float32), so
  later steps compare without re-reading images;
- a crop in `storage/faces/…` (`checks.face_crop_path`), served at
  `GET /v1/checks/{id}/face`;
- `rules.face` in the check result.

Nepali National ID cards and passports also print a small **ghost photo**.
When a second face is found on those types, it is compared with the main
photo. A replaced main photo will not match its ghost. This is the
face_replacement fraud that DocuGuard's stage 3 also targets.

| Finding | Code | Severity |
|---|---|---|
| No face on a type that carries a photo (`citizenship_front`, `national_id_front`, `passport`, `drivers_license_front`) | `face_not_found` | note: becomes warn once detection is measured on real Nepali documents |
| Photo smaller than 40 px wide | `face_too_small` | note |
| Ghost photo does not match the main photo (similarity < `FACE_GHOST_MIN_SIMILARITY`) | `ghost_photo_mismatch` | warn |
| Face engine failed or models missing | `face_unavailable` | note (never blocks a check) |

Measured on the sample cards, at 1024 px detection: the official NID sample
scored 0.73 between main photo and ghost. A real, faded NID scored 0.17
between its photo and ghost. Two different people scored −0.06. Hence the low
ghost threshold (0.05). It is tuned as reviewed cards come in.

### Steps 2–4 — the same customer across documents and years

Code: `app/rules/identity.py` (pure comparisons) and
`app/services/identity.py` (database lookups). The result is in
`rules.identity`, which holds:

- one entry per earlier document, with a field-by-field and face comparison;
- `best_face`;
- `other_customers`;
- `issues`.

A new document is compared with up to 20 earlier checks of the same
`external_ref`. Checks staff reviewed as fake are left out. With no
`external_ref` there is nothing to compare with, but the other-customer
checks still run.

**Data (step 2).** DocShield now also reads `father_name`, `mother_name` and
`citizenship_number`. On a citizenship certificate the citizenship number is
its `document_number`.

| Field | How it is compared | Clash |
|---|---|---|
| Date of birth A.D. / B.S. | exact; B.S. normalised (Devanagari digits, separators), not converted | `dob_mismatch` fail |
| Citizenship number | letters and digits only | `citizenship_number_mismatch` fail |
| Gender | M / F | `gender_mismatch` warn |
| Name, Nepali name, father's, mother's name | same script only; lower-case, word order ignored, common romanisation variants folded (aa→a, ee→i, sh→s …); similarity ≥ 0.85 match, ≥ 0.6 variant | `name_mismatch` warn, `name_variant` note |

**Names across scripts.** A Nepali name compared with an English one is first
transliterated (`app/rules/translit.py`: मनोज आँले → manoj aale → manoj ale).
This applies to the holder's name when one document has it only in Nepali
and the other only in English, and to parents' names. Transliteration is
less certain, so the bars are lower:

- match from 0.8;
- `name_mismatch` (warn) only below 0.4;
- `name_variant` (note) in between.

Such rows are marked `cross_script` and shown as *(transliterated)*.

**Front and back of one card** (`rules.identity.card_pair`). A `_back` is
paired with the customer's most recent `_front` of the same type, and the
other way round. How they are linked depends on the card:

- **Citizenship certificate.** Both sides print the citizenship number. A
  difference raises `citizenship_number_mismatch` (fail).
- **National ID.** The front has no citizenship number. The link is the
  front's NIN appearing in the back's QR code. If the QR was read and the
  NIN is not in it, that raises `card_sides_mismatch` (warn).
- **Status:** `linked`, `numbers_differ`, or `no_shared_number` (nothing
  readable to compare).

**QR code on the National ID back** (`rules.qr`, zxing-cpp).
- Read on every `national_id_back`, and on any other document where a QR
  is found.
- The contents are stored as read (`text`, max 4,000 characters). Their
  format is not public, so they are only searched for the card's printed
  numbers. A printed number missing from the QR is `qr_number_not_found`
  (note).
- The dense NID QR could not be read from the phone photos tested so far,
  even with sharpening (`qr_not_read`, note). A close, sharp photo of the
  back is needed, and the format still has to be learned from one that
  decodes.

The first live run with DocShield showed where its reading goes wrong, so
fields are cleaned before any comparison:

- **Fields a side never prints are dropped.** The National ID back prints
  the address, citizenship type and CC number, but no name, birth date,
  parents or sex. DocShield had filled the name from the address.
  `NOT_ON_SIDE` in `app/rules/identity.py` lists these per side, and the
  prompt now tells DocShield what each NID side prints. It also says that a
  phone photo of the physical card is normal: before this change, your real
  NID was called fake at 95–97%, and after it real at 97%.
- **Captions copied as values are dropped** (e.g. father's name =
  "NATIONALITY").
- **B.S. dates must be plausible.** Year 1990–2100, month 1–12, day 1–32.
  Month names are understood (`२०७९ कार्तिक १५` → 2079-07-15). A misread
  such as `२०३४-९०-२३` is ignored rather than raising a false `dob_mismatch`.
- **Gender** accepts पुरुष / महिला / Male / Female; anything else (e.g. the
  citizenship type वंशज) is ignored.
- **One issue per code and field**, taken from the most recent document,
  instead of one per earlier document.

**Face (step 3).** The age in each photo is issue date minus date of birth.
If only B.S. dates are printed, the year is converted approximately (±1
year), which is enough for an age. The age gap is the difference between
the two documents' ages.

| Similarity | Age gap < 10 y | Age gap ≥ 10 y | Gap unknown |
|---|---|---|---|
| ≥ 0.35 (≥ 0.25 when ≥ 10 y apart) | match | match | match |
| between | `face_weak_match` warn | `face_weak_match_age_gap` note | `face_weak_match` warn |
| < 0.12 | `face_mismatch` fail | `face_mismatch` warn | `face_mismatch` warn |

A face match combined with a data clash raises
`same_face_different_identity`, a fail.

**Gallery (step 4).** All earlier documents are references, and the best
face match decides. So an old, faded citizenship photo raises nothing once a
recent NID matches. Data clashes are reported from every document.

**Other customers (step 6).**
- The same citizenship number on another customer's document raises
  `citizenship_number_other_customer` (warn). It uses the indexed
  `checks.citizenship_no` column.
- The same face (similarity ≥ 0.5) on another customer's document raises
  `face_on_other_customer` (warn). The identical file is skipped here because
  `duplicate_image` already reports it.
- Faces are compared by a linear scan of all stored embeddings. That is fine
  for tens of thousands of checks; a vector index can replace it later.

**Customer view.**
- `GET /v1/customers?q=` lists customers (`external_ref`) with document and
  flag counts.
- `GET /v1/customers/{ref}` returns their documents in date order, each with
  its photo crop, age in the photo and key fields, plus a face-similarity
  matrix.
- The UI's **Customers** tab shows the documents side by side.

Live check with the real model:
- the same card rescaled and recompressed scored 0.98;
- two different people scored −0.06 to −0.08.

The thresholds are starting values to be tuned on reviewed Nepali documents
(step 7).

### Configuration

| Variable | Default | |
|---|---|---|
| `FACE_ENABLED` | `true` | turn the face stage off |
| `FACE_MODEL` | `buffalo_l` | InsightFace model pack |
| `FACE_MODELS_DIR` | `STORAGE_DIR/insightface` | where packs download (must be writable) |
| `FACE_DET_SIZE` | `1024` | detector input size; 1024 finds faded ghost photos that 640 misses |
| `FACE_DET_THRESH` | `0.5` | detector confidence |
| `FACE_GHOST_MIN_SIMILARITY` | `0.05` | below this the ghost photo is a mismatch |
| `FACE_MATCH_THRESHOLD` | `0.35` | same person, photos under 10 years apart |
| `FACE_MATCH_THRESHOLD_AGED` | `0.25` | same person, photos 10+ years apart |
| `FACE_LARGE_AGE_GAP_YEARS` | `10` | what counts as years apart |
| `FACE_DIFFERENT_THRESHOLD` | `0.12` | below: clearly a different person |
| `FACE_OTHER_CUSTOMER_THRESHOLD` | `0.5` | same face reported on another customer's document |

GPU: install `onnxruntime-gpu` in place of `onnxruntime`; InsightFace picks
CUDA automatically.

## 12. Operations

### Background checks and callbacks

A check takes 50–90 s, mostly DocShield over the tunnel. LianInbox should not
wait for it:

```
POST /v1/checks  image=…  external_ref=contact-1042  mode=async  callback_url=https://lianinbox/…/id-verify
→ 202 {"id": "…", "status": "processing", "verdict": "processing", …}
… later, from ID Verify to callback_url:
POST {"event": "check.completed", "check": {…same body as GET /v1/checks/{id}…}}
     X-IDVerify-Event: check.completed
     X-IDVerify-Signature: sha256=<HMAC-SHA256 of the raw body with WEBHOOK_SECRET, or API_KEY if empty>
```

- **Workers.** `CHECK_WORKERS` threads (default 2) run checks.
- **Order per customer.** Checks of the same `external_ref` run one after
  another, so each sees the ones before it.
- **Comparisons.** A check still `processing` is not compared with or
  counted as a duplicate.
- **Callbacks.** Retried 3 times (after 2, 10 and 30 s). The outcome is
  stored in `checks.callback_status` and shown as `callback.status`. Without
  a callback, poll `GET /v1/checks/{id}` until `status` is `done`.
- **Sync mode.** `mode=sync` (the default, used by the UI) answers with the
  finished result. It still sends the callback if `callback_url` is given.
- **Restarts.** A check a restart left `processing` is queued again on
  start-up.
- **Crashes.** If processing itself crashes, the check gets `status: error`,
  is flagged, and has the reason `processing_failed`.
- **New columns.** `checks.status` (processing / done / error),
  `callback_url`, `callback_status`.

### Speed and stage timings

DocShield (the vision LLM on LM Studio) takes 25–40 s per image, almost all of it spent writing
its answer; the image size barely matters. DocuGuard (1–2 s), the face step (under 1 s, about 5 s
on first load) and the QR reader run while DocShield works, so a check takes about as long as
DocShield alone. Each check stores `timings` (milliseconds for `docshield`, `docuguard`, `face`
and `total`; migration 0002) and the UI shows them under the verdict. The Check tab sends
`mode=async` and polls, showing a seconds counter instead of a frozen spinner.

DocShield gets faster only on the LM Studio side: full GPU offload, flash attention, keeping the
model loaded (no idle unload or JIT reload) and a smaller context. A lighter quantisation (for
example `DOCSHIELD_MODEL=docshield-7b@q4_k_s`) is quicker but must be re-checked for accuracy.
Changing the prompt is not a lever: a shorter prompt made answers longer and flipped a real card
to fake.

### Health

`/health` used to report DocShield "online" when it could list models, even
while every check got a 404 (the model was not loaded). Now:

- **`working`** comes from a tiny real chat request, cached for
  `DOCSHIELD_PROBE_SECONDS` (300).
- **`probe`** holds that request's result, error and latency.
- **`last_ok_at`, `last_error`, `last_error_at`** record what happened on
  real checks.
- **The UI** shows "working", "reachable but not answering" or
  "unreachable". Hovering over the health line shows the error.

### Database migrations

The schema lives in Alembic migrations (`app/migrations/versions/`,
baseline `0001`). The server runs `upgrade head` on start-up.

- **Older databases.** A database created before migrations (tables, no
  `alembic_version`) gets the columns and indexes it lacks, then is marked
  as the latest version. Existing rows get `status = done`. Tested on SQLite
  and MySQL.
- **Changing the schema.** Edit `app/models.py`, then run
  `python -m app.migrate revision "what changed"`, review the generated
  file, and commit it.
- **The guard.** `tests/test_migrations.py` fails when the models and the
  migrations disagree.
- **Other commands:** `python -m app.migrate current | history | downgrade -1`.

| Variable | Default | |
|---|---|---|
| `CHECK_WORKERS` | `2` | background checks in parallel |
| `WEBHOOK_SECRET` | empty (= `API_KEY`) | signs callbacks |
| `DOCSHIELD_PROBE_SECONDS` | `300` | how often `/health` tests DocShield for real |
