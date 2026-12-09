# Settings tab

The **Settings** tab replaces editing `.env` for the options that can change while the server runs.

| Group | What you can change |
|---|---|
| Text and content check (DocShield) | on/off, server URL, API key, model name, auth header and scheme, temperature, timeout, structured output, how often the status bar tests it. **Test the connection** sends a tiny real request with the saved values. |
| Text reader (second reader / OCR) | on/off, its own server URL, key and model name (see [OCR.md](OCR.md)), which reader wins a disagreement, timeout, structured output |
| Image forgery check (DocuGuard) | on/off |
| Photo check (faces) | on/off, the "same person" and "different person" similarity bars |
| Other | duplicate-image distance, largest upload, bars for a trained model to go live |

**How it works.** A value you save is stored in the database and overrides the same line in `.env`
(or the Docker environment). It applies to the next check, with no restart. A row that was changed here
shows **set here**; **Use .env value** removes it so `.env` applies again. Values equal to `.env` are not
stored. The API key is never sent back to the page: the field shows whether one is saved, and leaving it
blank keeps the saved one.

**What stays in `.env`.** The database URL, host and port, API key of this server, storage and model
folders and the face model name are read at start-up, so they still come from `.env` / Docker.

**Security.** Whoever can open this page can point the checks at another server (ID images are sent
there), so set `API_KEY` on any server that is reachable from a network. The DocShield key is stored in
the database in plain text, like it was in `.env`.

API: `GET /v1/settings`, `PUT /v1/settings` with `{"values": {"docshield_base_url": "https://..."}}`,
`DELETE /v1/settings/{name}` (back to `.env`), `POST /v1/settings/test-docshield`, `POST /v1/settings/test-ocr`.
