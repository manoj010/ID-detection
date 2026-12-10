"""Devanagari (Nepali) digit Unicode mapping (U+0966..U+096F) to ASCII 0-9."""

from __future__ import annotations

NEPALI_DIGITS_TO_ENGLISH: dict[str, str] = {
    "\u0966": "0",  # ० DEVANAGARI DIGIT ZERO
    "\u0967": "1",  # १ DEVANAGARI DIGIT ONE
    "\u0968": "2",  # २ DEVANAGARI DIGIT TWO
    "\u0969": "3",  # ३ DEVANAGARI DIGIT THREE
    "\u096a": "4",  # ४ DEVANAGARI DIGIT FOUR
    "\u096b": "5",  # ५ DEVANAGARI DIGIT FIVE
    "\u096c": "6",  # ६ DEVANAGARI DIGIT SIX
    "\u096d": "7",  # ७ DEVANAGARI DIGIT SEVEN
    "\u096e": "8",  # ८ DEVANAGARI DIGIT EIGHT
    "\u096f": "9",  # ९ DEVANAGARI DIGIT NINE
}

_TRANS = str.maketrans(NEPALI_DIGITS_TO_ENGLISH)

PROMPT_DIGIT_GUIDE = (
    "Nepali (Devanagari) digits map to English digits as: "
    "० (U+0966)=0, १ (U+0967)=1, २ (U+0968)=2, ३ (U+0969)=3, ४ (U+096A)=4, "
    "५ (U+096B)=5, ६ (U+096C)=6, ७ (U+096D)=7, ८ (U+096E)=8, ९ (U+096F)=9. "
    "In Nepal ID card print: ८ (8) has a flat top bar with a curved/open hook underneath "
    "(do not misread ८ as ५/5 or द/d); १ (1) has a small loop with a short downward tail "
    "(do not misread १ as ३/3 or ९/9); ५ (5) has a vertical right stem meeting a curved bowl."
)


def to_english_digits(text: str | None) -> str:
    """Replace Devanagari Unicode digits (०-९) with ASCII 0-9, keeping everything else."""
    return str(text or "").translate(_TRANS)
