import os

# albumentations looks up its latest version online on import and waits for the timeout
os.environ.setdefault("NO_ALBUMENTATIONS_UPDATE", "1")
