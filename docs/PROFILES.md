# Profiles: one set of settings per use case

A **profile** is a use case, for example `kyc` or `insurance`. It has its own API keys and can
change some settings. It stores **only what differs** from the defaults, so a change to a default
reaches every profile that did not override it.

```
value used = built-in default  <-  the profile's override
```

The `default` profile is the defaults themselves (the Rules and Settings tabs). Existing callers and
checks belong to it, so nothing changes until you create a profile.

## What a profile can change

| Setting | Example |
|---|---|
| Confidence bar per engine (text/content, image forgery, photo) | KYC 90%, relaxed 70%, or no bar |
| Face matching limits (same person, clearly different, years-apart gap, ghost photo, face on another customer) | match at 0.40 instead of 0.35 |
| Rules: on/off, severity, and the value of a rule | minimum age 16 for KYC, 18 for insurance |
| Accepted document types | `citizenship_front`, `selfie` only |
| Text reader (second reader) on or off | on for KYC only |
| Callback secret | each client verifies its own signature |

Things that are not per profile: the DocShield server and key, the models and training (shared, so every
profile benefits from every review), and DocShield instructions.

## Keys: the key decides the profile

Create keys in **Profiles > (profile) > API keys**, or `POST /v1/profiles/{slug}/keys`. The key is shown
once; only its hash is stored. Send it as `X-API-Key`.

- A profile key can create checks, read **its own** checks and customers, and delete its own checks.
- It cannot choose another profile (a `profile` field is ignored), review checks, or touch rules,
  settings, training, data or other profiles (403).
- The main `API_KEY` (or no key on a closed local server) is the admin: it sees everything and can pass
  `profile=<slug>` to act as a profile (the Check tab has a Profile picker once there is more than one).

## Customers are per profile

A customer is a ref **within one profile**. The same ref under `kyc` and `insurance` is two customers;
documents, faces, duplicates and "same face on another customer" are never compared across profiles.
That keeps one client from learning anything about another's data. The cost: the same person is not linked
automatically across profiles.

## API

| | |
|---|---|
| `GET /v1/profiles`, `GET /v1/profiles/presets` | list, and the templates a new one can start from |
| `/v1/templates` | super admin: list, create, read, change, delete templates. `kyc`, `insurance` and `relaxed` come with a new installation, and return at the next start if every template is deleted |
| `POST /v1/profiles` | `{name, slug?, preset?, overrides?}` |
| `GET /v1/profiles/{slug}` | every setting with its default, value and whether it is overridden |
| `PUT /v1/profiles/{slug}` | `{name?, overrides}`: `overrides` replaces the old ones (`{}` = follow the defaults). Leaving out `callback_secret` keeps it; `""` removes it |
| `DELETE /v1/profiles/{slug}` | refused for the default and for a profile that still has checks |
| `GET/POST /v1/profiles/{slug}/keys`, `DELETE .../keys/{id}` | keys |

Overrides:

```json
{"confidence": {"docshield": 90, "docuguard": 90, "face": false},
 "face": {"match_threshold": 0.4},
 "rules": {"min_age_at_issue": {"pattern": "18", "severity": "warn", "enabled": true}},
 "doc_types": ["citizenship_front", "selfie"],
 "ocr_enabled": true,
 "callback_secret": "..."}
```

A rule's override is applied to a copy for that check; the stored rule never changes. A profile that
accepts only some document types refuses the others (and refuses a check with no `doc_type`).

## A strict bar needs a trained model

A 90% bar on the image forgery check sends most checks to review until that model is trained on the
documents you actually receive (see `docs/OVERVIEW.md`, training). Start with the preset, look at the
confidence numbers in the Review tab, then tighten.
