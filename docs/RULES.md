# Rules: your own instructions for the checks

The AI reader that checks a document's text and content can call a doctored card "real" if left
alone. Rules tell the checks what a genuine document must look like. Set them in the **Rules** tab or with the API
(`/v1/rules`, docs at `/docs`).

| Kind | What it does | How reliable |
|---|---|---|
| **Text-based instruction** (`prompt`) | Plain words given to the AI reader: "names must be names", "the seal must be round". If the card breaks one, DocShield is told to answer *fake* and name the rule. | Guides a 7B model; it can still miss. |
| **Field test** (`field`) | Runs in code on the values read off the card (name, numbers, dates, …). | Reliable: same input, same answer. |

A failed field test adds an issue: **fail** → verdict `suspected_fake`, **warn** → `inconclusive`
(a person looks), **note** → shown only. Every flagged check goes to staff review as before.

## Default rules

Switch off or edit them in the Rules tab; they cannot be deleted (they would return on restart).

- Instructions, all documents: names are names · values sit under their own label · no template
  placeholders (0000000000, 123456789, SAMPLE) · B.S. and A.D. dates agree · the photo belongs
  to the card (same print quality).
- Instruction, citizenship: the layout of a (non-resident) citizenship certificate, including
  ancestral numbers that must not be zeros.
- Field tests: no digits in name fields (warn) · no placeholder values in any field (fail) ·
  citizenship shows the holder's name (warn).

## Field tests

`field` is one or more field names (comma-separated) or `*` for every field. Names:
`full_name_en`, `full_name_np`, `father_name`, `mother_name`, `grandfather_name`,
`date_of_birth_ad/bs`, `issue_date_ad/bs`, `document_number`, `citizenship_number`,
`foreign_passport_number`, `birth_place`, `nationality`, `gender`, … and `other_numbers`
(every other number printed, e.g. the ancestors' ID numbers).

| `op` | Fails when |
|---|---|
| `required` | the field is empty (with several fields: all of them are) |
| `no_digits` | the value has a digit |
| `no_placeholder` | all zeros / one repeated digit / counting run / SAMPLE, TEST, XXXX |
| `matches` | the value does not match the regular expression in `pattern` |
| `not_matches` | the value matches the regular expression |
| `min_length` | the value is shorter than `pattern` characters |

`doc_type` limits a rule to one type; `citizenship` covers `citizenship_front` and `_back`; empty = all.

## API

```
GET    /v1/rules[?doc_type=…]       list (with the choices the UI offers)
POST   /v1/rules                    create
PATCH  /v1/rules/{id}               change, or {"enabled": false} to switch off
DELETE /v1/rules/{id}               delete (defaults: 409)
POST   /v1/rules/try                {"doc_type", "fields": {…}} → which field tests fail; saves nothing
GET    /v1/rules/prompt-preview     the exact question the AI reader gets for a document type
```

```
curl -X POST http://127.0.0.1:8100/v1/rules -H "Content-Type: application/json" -d '{
  "name": "Passport number shape", "kind": "field", "field": "foreign_passport_number",
  "op": "matches", "pattern": "^[A-Z]{0,2}[0-9]{8,9}$", "severity": "warn",
  "text": "Passport number has the wrong shape."}'
```

A check's result lists the instructions it used in `rules.instructions`, and each failed test in
`rules.fields.issues` (with its `rule` name). Rules are read at the start of each check, so a
change applies to the next one.

## Confidence bars

Each check has a minimum confidence, 80% by default:

| Check (API name) | What it is |
|---|---|
| Text and content check (`docshield`) | the AI reader that reads the document and judges it |
| Image forgery check (`docuguard`) | the image models that look for editing and tampering |
| Photo check (`face`) | the detector that finds the holder's photo |

If the first two say *real* with less confidence than their bar, or the photo check is less sure than its bar that it found the photo, the check is **inconclusive** (flagged for review) instead of likely
real. A *fake* answer is always flagged, whatever its confidence. Set the bars in the Rules tab
(top card) or with the API; switch a module's bar off to ignore it.

```
GET /v1/rules/confidence
PUT /v1/rules/confidence/docshield     {"min_confidence": 85, "enabled": true}   # docshield | docuguard | face
```

The issue shows as `low_confidence_<module>` in `rules.confidence.issues`.

## Limits

- Regular expressions run on the first 300 characters of a value; only admins can set them.
- The AI reader can misread a card (it may put a number in a name field). That is why the name test
  is a *warn*: a person looks, instead of the card being called fake outright.
