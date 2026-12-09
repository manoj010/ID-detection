# Model pack

Everything ID Verify needs that is too big for git, in one folder. Pulling the repo gives you
the code, this README and the install scripts; the model files come from the shared download.

**Download:** https://drive.google.com/file/d/1JlpxzEXRL6mcCbrPBiHj2YMuqhCssXDu/view?usp=sharing  (about 900 MB)

| In this folder | What it is | Size | Ends up in |
|---|---|---|---|
| `docuguard/` | 8 DocuGuard `.pth` files: document type, real/fake and fraud type (ViT / ResNet) | 560 MB | `models/` |
| `insightface/models/buffalo_l/` | InsightFace face models (detector + ArcFace) | 326 MB | `storage/insightface/models/buffalo_l/` |
| `docshield/` | `docshield-7b` for LM Studio ([download](https://huggingface.co/vankey/DocShield-7B)), only for the machine that runs DocShield | – | LM Studio's model folder |
| `CHECKSUMS.sha256` | SHA-256 of every file above | | used by the install script |

## Set up on a new machine

1. `git clone` the repo.
2. Download the pack from the link above and unzip it **into the repo's `model-pack/` folder**,
   so you have `model-pack/docuguard/…pth` and `model-pack/insightface/models/buffalo_l/…onnx`
   (the zip's top folder is `model-pack`; extract it over this one).
3. Run the installer from the repo folder. It copies each file to where the app reads it and
   checks every checksum:

   ```
   Windows (PowerShell):   .\model-pack\install.ps1
   Linux / macOS:          ./model-pack/install.sh
   ```
4. Start it: `docker compose up -d --build` (or `start.bat` / `./start.sh` without Docker).
5. Open `http://localhost:8100/health`. Expect `"docuguard": {"builtin_models": 8}` and,
   after the first check, `"face": {"loaded": true}`.

To copy by hand instead: `docuguard/*.pth` → `models/`, and the `buffalo_l` folder → `storage/insightface/models/buffalo_l/`.

## DocShield

Download the model from https://huggingface.co/vankey/DocShield-7B and see [docshield/README.md](docshield/README.md). It needs LM Studio and the `docshield-7b`
model on one machine; the rest of the setup only needs that machine's URL.

## Making the pack (for whoever shares it)

Zip this `model-pack` folder with its files and upload it. The model files are ignored by git
(see `.gitignore`); only this README, the scripts and `CHECKSUMS.sha256` are committed. After
adding or replacing a file, regenerate the checksums from inside `model-pack`:

```
sha256sum docuguard/*.pth insightface/models/buffalo_l/*.onnx docshield/*.gguf > CHECKSUMS.sha256
```
