"""Validate uploaded images and keep them on local disk. MySQL stores the relative path."""

import hashlib
import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings

_FORMATS = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "WEBP": ("webp", "image/webp")}

Image.MAX_IMAGE_PIXELS = 60_000_000  # refuse decompression bombs


class InvalidImage(ValueError):
    pass


@dataclass
class StoredImage:
    rel_path: str
    sha256: str
    mime: str
    width: int
    height: int


def read_image(content: bytes) -> tuple[Image.Image, str, str]:
    """Decode bytes into an upright RGB image. Returns (image, extension, mime)."""
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    if not content:
        raise InvalidImage("The file is empty.")
    if len(content) > max_bytes:
        raise InvalidImage(f"The file is larger than {get_settings().max_upload_mb} MB.")
    try:
        img = Image.open(io.BytesIO(content))
        fmt = img.format
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("The file is not a readable image.") from exc
    if fmt not in _FORMATS:
        raise InvalidImage("Only JPEG, PNG and WebP images are accepted.")
    ext, mime = _FORMATS[fmt]
    return ImageOps.exif_transpose(img).convert("RGB"), ext, mime


def save(content: bytes, folder: str) -> tuple[StoredImage, Image.Image]:
    """Save the original bytes under storage/<folder>/<yyyy>/<mm>/<sha>.<ext>."""
    img, ext, mime = read_image(content)
    sha = hashlib.sha256(content).hexdigest()
    rel = Path(folder) / datetime.now().strftime("%Y/%m") / f"{sha[:32]}.{ext}"
    dest = get_settings().storage_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(content)
    return StoredImage(rel.as_posix(), sha, mime, img.width, img.height), img


def absolute(rel_path: str) -> Path:
    root = get_settings().storage_dir.resolve()
    path = (root / rel_path).resolve()
    if root not in path.parents:
        raise InvalidImage("Bad storage path.")
    return path


def copy_to(rel_path: str, folder: str) -> str:
    """Copy a stored file into another folder (e.g. a check image into samples)."""
    src = absolute(rel_path)
    rel = Path(folder) / Path(rel_path).relative_to(Path(rel_path).parts[0])
    dest = get_settings().storage_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(src.read_bytes())
    return rel.as_posix()


def open_image(rel_path: str) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(absolute(rel_path))).convert("RGB")
