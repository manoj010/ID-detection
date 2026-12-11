# Selfie check

Built on 11 December 2026 (build steps 1 to 4). Thresholds are starting values: nothing is tuned on real attempts yet.

## Access

A selfie **inside ID check** (matched with the ID) is for anyone with access to the project.

The **Selfie section** (selfie checks on their own, their list and review) is a module: the superadmin turns it on
per user under **Access, Selfie** (superadmins always have it). Without it a user has no Selfie pages and cannot
read a standalone selfie's result, and the same applies to the project keys they made. Anti-spoofing settings are
under **System, Settings**.

Plans and limits are off for now (`LIMITS_ENABLED=false`).

## 1. What it does

| Mode | The user gives | The answer says |
|---|---|---|
| `selfie` | a live selfie | does it look like a live person in front of the camera |
| `verify` | a live selfie and an ID | the same, plus whether the two faces match, plus the usual document checks |

As everywhere in ID Verify, a bad result flags the check for staff review. It
never rejects anyone automatically.

**Limits.** This aims to catch printed photos and, less reliably, replays on a
screen. It is weak against masks and cannot be relied on against deepfakes or a
virtual camera feeding the browser. It is not a certified liveness product.

## 2. Flow

1. The calling system creates a session with its API key and gets a one-time link.
2. The user opens the link on a phone or computer.
3. Verify mode without an ID already on file: the page asks for the ID first.
4. The page opens the camera and takes frames: facing forward, then turned to
   one side (the server picks which).
5. The server checks the frames and creates ordinary checks.
6. The caller gets a callback, or reads the session.

## 3. API

### Create: `POST /v1/selfie/sessions` (API key or signed-in reviewer)

| Field | | |
|---|---|---|
| `mode` | required | `selfie` or `verify` |
| `external_ref` | optional | same person, same ref; made up when empty |
| `id_check_id` | optional | verify against this earlier check instead of asking for an ID |
| `id_doc_type` | optional | what the page should ask for |
| `callback_url` | optional | same rules as for checks |
| `return_url` | optional | where the page sends the user afterwards |
| `profile` | optional | project slug, as for checks |

Returns `session_id`, `capture_url` and `expires_at` (10 minutes).

### Read: `GET /v1/selfie/sessions/{id}` (API key)

```json
{
  "session_id": "…",
  "mode": "verify",
  "status": "done",
  "outcome": "review",
  "liveness": {"status": "suspect", "score": 0.31, "reasons": ["spoof_suspected"]},
  "match": {"status": "match", "similarity": 0.52},
  "selfie_check_id": "…",
  "id_check_id": "…"
}
```

- `status`: `pending`, `processing`, `done`, `expired`, `failed`.
- `outcome`: `passed` only if liveness is `live`, the faces match (verify mode)
  and no check is flagged. Otherwise `review`.
- `return_url` carries only the session id. The caller must read the result
  from the API, never trust the browser.

### Match later: `POST /v1/selfie/sessions/{id}/compare`

`{"id_check_id": "…"}` matches a finished `selfie` session with a document checked afterwards. The session becomes
`verify`; the selfie moves under the document's `external_ref`. `GET /v1/selfie/sessions?id_check_id=…` lists
the selfies matched with a document.

### Used by the capture page (the link token is the only credential)

| Call | |
|---|---|
| `GET /capture/{token}` | the page |
| `GET /v1/capture/{token}` | mode, whether an ID is needed, which way to turn, time left |
| `POST /v1/capture/{token}` | frames and, if needed, the ID image |
| `GET /v1/capture/{token}/status` | processing or finished; no scores |

The user never sees scores or reasons, which would help someone tune an attack.

## 4. Checks on the frames

| Step | Fails when | Code |
|---|---|---|
| One face | none, or a second large face | `face_not_found`, `several_faces` |
| Size | face under 120 px wide | page asks again; `face_too_small` |
| Action | forward frame not forward, or turn frame not turned the asked way | page asks again; `not_forward`, `not_turned` |
| Same person | the frames' faces differ | `frames_differ` |
| Anti-spoof | model score under the threshold | `spoof_suspected` |

The first three rows are retries (3 attempts, then the session fails). The last two are recorded on the check.

- **Head turn** is read from the five face points of InsightFace's detector: the nose's distance from the middle
  of the eyes. Forward: within 0.12 of the eye distance. Turned: at least 0.20 (about 20 degrees).
- **Anti-spoof** is `app/engines/liveness.py`: the two MiniFASNet models of minivision-ai's
  Silent-Face-Anti-Spoofing (Apache 2.0), run with PyTorch. Live at or above 0.7 (`LIVENESS_THRESHOLD`). On the
  project's three sample pictures the real face scored 1.0 and the detected spoof 0.16 (no face was found in the
  third). Its accuracy on your users, phones and lighting is not measured.
- If the anti-spoof model is missing or fails, liveness is `not_checked` and the
  outcome is `review`. It never counts as live.

## 5. How it fits the existing code

The forward frame becomes an ordinary check with type `selfie`, and the ID an
ordinary check under the same `external_ref`. The review queue, Customers tab,
usage, retention and deletion then work with little change.

- The ID check runs first, then the selfie (`worker.submit_many` keeps order).
- Liveness is stored in the selfie check's `rules.liveness`; `combine()` in
  `app/services/checks.py` must read its issues too.
- `match` compares the selfie with **this session's** ID, using the same
  thresholds and age-gap rule. The existing gallery match takes the best of all
  earlier documents, which could pass on an older one.
- Only the forward frame is kept. The other frames are deleted after scoring.
- The face and anti-spoof checks of the frames run as they arrive, not in the worker queue.

### Database (migration `0016`)

Table `selfie_sessions` (model `SelfieSession`). Deleting a project or its data deletes its sessions.

## 6. Security

- Token: random, stored as a hash, works for one successful submission,
  expires after 10 minutes, at most 3 attempts.
- Image size is limited as for checks, and the per-minute and monthly limits apply
  on submission. The capture routes have no rate limit by network address.
- Usage is charged on submission (1 for `selfie`, 2 for `verify` with a new ID),
  to the same owner as the key. The key owner's access is checked again then.
- `return_url` and `callback_url` follow the existing public-address rule for
  signed-up users.
- Cameras need HTTPS everywhere except `localhost`.
- Selfies are biometric data: the page shows a consent line before the camera
  opens, and the retention period applies.

## 7. Where it is

| Part | State |
|---|---|
| Sessions, capture page, selfie against ID, anti-spoof, head turn | built |
| Selfie menu section (selfie only) with its own review; optional selfie on the check form and on a checked ID; camera inside the app or a link | built |
| Tune thresholds on real attempts | needs genuine and attack samples |

Not yet tried: a real camera, a phone, HTTPS, printed photos and screen replays.

## 8. Open

1. Collect real attempts and attacks, then set `LIVENESS_THRESHOLD` and the face match limits.
2. InsightFace `buffalo_l` is non-commercial. Buy a licence or replace it before production.
3. If a customer needs certified liveness, use a commercial service and keep only the face match here.
