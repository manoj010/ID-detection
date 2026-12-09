# DocShield model (optional here)

DocShield is the `docshield-7b` vision model. It runs in **LM Studio** (an OpenAI-compatible
server), usually on one machine that the others reach over a URL. Only the machine that runs
LM Studio needs the model file.

**Download:** https://huggingface.co/vankey/DocShield-7B

The `.gguf` file is not in the shared pack (it is large and has its own download above).
Download it, then put it in this folder (e.g. `docshield-7b-q8_0.gguf`, plus its `mmproj` file if it has
one) before zipping the pack; `install.ps1` / `install.sh` then copy it into LM Studio's folder.

Set it up in LM Studio:

1. My Models → load `docshield-7b` (quantisation `q8_0` is what the project was tested with).
2. Developer → Start Server. Turn on "Serve on local network" if another machine will call it.
3. Put the server's URL in ID Verify (`.env` or compose env): `DOCSHIELD_BASE_URL`,
   `DOCSHIELD_MODEL` (the model name LM Studio shows, e.g. `docshield-7b@q8_0`) and, if the
   server needs a token, `DOCSHIELD_API_KEY`.

Without DocShield the other engines still work; checks come back `inconclusive` and are flagged
for staff review. Set `DOCSHIELD_ENABLED=false` to skip it.
