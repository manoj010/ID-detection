# Using the Customers view

The Customers view shows every document one customer has sent, side by side.
For each document it shows the photo, the details read from it, and how
closely the faces match. Use it to answer one question: **are all these
documents the same person?**

A "customer" is whatever you type as the **External ref**. Documents with the
same ref are treated as one person; documents with different refs, as
different people. LianInbox will later fill the ref with the contact's id
automatically.

## 1. Send the customer's documents with the same ref

1. Open the **Check** tab.
2. Choose the image.
3. Pick the **Document type**. Choose the right side, for example
   `citizenship_front` or `national_id_back`. The side decides which details
   are read, and which other document the image is paired with.
4. Type the **External ref**, for example `contact-1042`. Use exactly the
   same ref, letter for letter, for every document of this customer.
5. Click **Run check**. A check takes about a minute while DocShield reads
   the document.
6. Repeat for each document: citizenship front and back, National ID front
   and back, passport, licence.

Tips for good results:

- **Send both sides of a card.** The two sides are linked and compared
  (citizenship number, or the front's number in the back's QR code).
- **Use sharp, close photos.** For the back of a National ID, a close-up of
  the QR code lets it be read.
- **Order doesn't matter.** Each new document is compared with all the
  earlier ones.

## 2. Open the customer

1. Open the **Customers** tab.
2. Type part of the ref in **Find customer** and click **Search**, or just
   click **Search** to see the latest customers. Each row shows how many
   documents the customer has and how many are flagged.
3. Click the customer.

## 3. Read the page

**Top row: one column per document, oldest first.** Each column shows:

- the photo cut from the document ("no face" for sides without a photo);
- the document type and its verdict;
- the date it was sent and the holder's approximate age in that photo.

**Details table.** Below the photos, one row per detail (name, date of
birth, father's and mother's names, citizenship number, issue date…) and one
column per document. Read across a row: the values should agree.

**Face similarity.** Each document's photo compared with every other one:

| Colour | Similarity | Meaning |
|---|---|---|
| green | 0.35 or more | same person |
| amber | 0.12 – 0.35 | unsure, look yourself |
| red | under 0.12 | looks like a different person |

Photos taken years apart score lower; that is normal. A citizenship photo
from age 16 and an NID photo from age 30 can be amber for the same person.
When the details agree, the system treats that as a note, not a problem.

**Issues.** At the bottom, the problems found on each document, for example:
- a date of birth that differs (marks the document **suspected fake**);
- a different citizenship number (**suspected fake**);
- a face that doesn't match a recent photo (**suspected fake**);
- a name spelled differently (**note**).

## 4. Decide

1. Go to the **Review** tab and open the flagged document.
2. The **5 · Same person?** panel shows the comparison with each earlier
   document:
   - details side by side;
   - face similarity and how many years apart the photos are;
   - the other side of the card, if it was sent.

   Names in Nepali compared with English are marked *(transliterated)*.
3. Save as **Real** or **Fake**.

A document saved as **Fake** is left out of all later comparisons, so it
can't make the customer's genuine documents look wrong.

## What gets flagged across customers

These are flagged even when the refs differ, and they show in the document's
**5 · Same person?** panel:

- the same citizenship number sent under another ref;
- the same face on another ref's document.

Both usually mean one person is using two identities, or one document is
being used for two people.

## Limits to know

- Details come from DocShield's reading, which still makes mistakes:
  misread digits, labels taken as values. Check the image when a single
  detail disagrees.
- The QR code on the National ID back can only be read from a close, sharp
  photo. Its contents are shown as read; their format is not documented yet.
- A National ID front has no citizenship number. Its link to the back comes
  only from the QR code.

## Sending several images at once (document + selfie)

In the **Check** tab, choose more than one image (hold Ctrl or Shift in the file
picker) and set each one's type: for example `citizenship_front` and `selfie`.
Leave the **External ref** empty and one is made up (`person-1a2b3c4d`), or type
your own. The images are checked one after another, documents first and plain
photos last, then a **Same person?** panel shows each face and, for every pair,
a match percentage and the raw InsightFace similarity.

- `selfie` and `passport_photo` are plain photos: only the face is checked (no
  forgery or text checks). They are "likely real" only when their face matches
  another image of the same ref; sent alone they stay "needs review".
- The percentage is a reading aid, not a probability. The bands follow the
  settings: 80% and above = similarity 0.35 or more (same person), 35% and below =
  under 0.12 (clearly different). Photos taken years apart score lower.
- API: `POST /v1/checks/batch` with repeated `images` and `doc_types` fields
  (1-10 images). It answers 202 with the ref and the check ids; read the result
  from `GET /v1/customers/{ref}` (`face_pairs` has `similarity`, `percent`, `status`).
