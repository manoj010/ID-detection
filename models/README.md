# Built-in DocuGuard models

The model files are too big for git. They come in the [model pack](https://drive.google.com/file/d/1Z6p2gwAnVR37N1Asbj_B9JnXEWRFQ7Kx/view?usp=sharing);
`model-pack/install.ps1` (or `.sh`) copies them here. Copying by hand works too.
ID Verify reads them from here (`BUILTIN_MODELS_DIR=./models`).

| File | Stage | SHA-256 |
|---|---|---|
| `vit_document_classifier_9k.pth` | 1 · document type (ViT-Tiny) | `5a8fc69600d179e8da172566eec5c5886f6d7c36cc53f9caf4cbe4dadc0d608b` |
| `resnet18_document_classifier_9k.pth` | 1 · document type (ResNet18, alternative) | `80652b1c1bebe35fd67750e004c0ea025a21403a6139914b607f7c520480e7ec` |
| `vit_id_card_binary_20k.pth` | 2 · ID card real/fake | `c38d6f8058a96c1d9beb80aef0ee27dcaf332c5b0da1a1446649689fb28e6d8d` |
| `vit_passport_binary_20k.pth` | 2 · passport real/fake | `b110a785158aed18c2a31cc3612830e52649d48d727b0aa640dce23813386499` |
| `vit_drivers_license_binary_15k.pth` | 2 · driver licence real/fake | `6e9621e3df5ec3a582e252281b32cef4c8a82171fc2e044ac17609d4e3acb58d` |
| `vit_id_card_fraud_type_20k.pth` | 3 · ID card fraud type | `42b25aaa17d380759a32996be4ef720cb68d7939e635886178af7c5341f8f4ea` |
| `vit_passport_fraud_type_20k.pth` | 3 · passport fraud type | `c23488d25a97dfc27de88a8ae72ea0fcc6ff82b3f35449cf22ee8b362888c225` |
| `vit_drivers_license_fraud_type_15k.pth` | 3 · driver licence fraud type | `71b1e4e141d3e849b20443b50c873636532b355f344cabd53ffd3ce786c8afeb` |

About 560 MB in total. They come from DocuGuard (`final-project/models/final_models` in [https://github.com/royboker/-final-project](https://github.com/royboker/-final-project)).
Optional DiT-Base versions (`dit_*.pth`) are used too if placed here.

Check a copy:

```
# Windows PowerShell
Get-FileHash models\*.pth -Algorithm SHA256
# Linux / macOS
sha256sum models/*.pth
```

`GET /health` shows how many were found (`docuguard.builtin_models` should be 8).
Models trained by ID Verify itself are saved in `storage/models/`, not here.
