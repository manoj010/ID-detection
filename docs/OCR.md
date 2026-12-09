# Text reader (second reader / OCR)

DocShield reads the card as part of judging it, and it sometimes misreads Devanagari digits or invents a
value. The **text reader** is a second vision model whose only job is to transcribe the card. Both read the
same image at the same time, and their answers are compared field by field.

```
image ──► DocShield (judges + reads fields) ─┐
   └────► text reader (reads fields only) ───┴─► compare ─► merged fields ─► date / age / field rules
```

## Set it up

1. Load a **vision** model in LM Studio next to DocShield (for example a Qwen VL / Qwen3.5 model). A text-only
   model cannot see the card.
2. Settings tab → **Text reader**: turn it on, enter the model name as LM Studio shows it
   (e.g. `qwen3.5-9b`), and press **Test the connection** (save first). Leave the URL and key empty to use the
   DocShield server, or give another server's.
3. Run a check. The result shows **Two readers compared**.

Also settable by environment: `OCR_ENABLED`, `OCR_BASE_URL`, `OCR_API_KEY`, `OCR_MODEL` (Docker passes them through).

## How the two are compared

| Field kind | Treated as the same when |
|---|---|
| Dates (A.D. and B.S.) | the same day; `२०५८-१०-०४` = `2058/10/04`; a B.S. date is checked against the calendar |
| Numbers (document, citizenship, foreign passport) | the same without spaces and dashes; Devanagari = Latin digits |
| Names, place, authority | the same ignoring case and word order |
| Gender | `M` = `Male` = `पुरुष` |

A **difference in a date or number** is a warning: the check is `inconclusive` and goes to staff review
(`ocr_mismatch`). A difference in a name or place is only a note. If the text reader does not answer, the check
is flagged (`ocr_unavailable`) and DocShield's fields are used alone.

## Which value is used

The rules (date match, minimum age, placeholders, identity matching, QR) run on the **merged** fields:

- one reader empty → the other's value;
- a value that is not a real date loses to one that is; of two real B.S. dates, the one equal to the A.D. date wins;
- otherwise the reader chosen in Settings (**When they disagree, use the value from**, default the text reader).

The text reader can also supply the fields alone when DocShield is down.

## Cost

It runs in parallel with DocShield, so a check takes about as long as the slower of the two. If LM Studio has to
swap two large models in and out of memory, it is slower: keep both loaded, or use a small reader.

## Limits

This is a second model reading the card, not a classic OCR engine. Both can be wrong in the same way, and when
they agree it only means they agree. A classic engine (PaddleOCR, Tesseract) could be added as another reader.

## Family names

Father's, mother's and grandfather's names are the fields a small model invents when the line on the card is blank or zero-filled. A name with no letters is read as empty, and when the text reader is on these three are used only if both readers agree (otherwise they are left empty with a note).
