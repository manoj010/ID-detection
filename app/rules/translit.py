"""Devanagari to Latin, the way Nepali names are usually spelled in English.

Good enough to compare a name printed in Nepali on one document with the English spelling on
another (मनोज आले ~ Manoj Ale). It is not a full transliteration scheme: the inherent 'a' is
dropped at the end of a word, chandrabindu is dropped, anusvara becomes 'n'.
"""

from __future__ import annotations

import unicodedata

from app.rules.nepali_digits import NEPALI_DIGITS_TO_ENGLISH as _DIGITS

_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "w", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ड़": "r", "ढ़": "rh",
}
_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
}
_VIRAMA, _NUKTA = "्", "़"
_SIGNS = {"ं": "n", "ँ": "", "ः": ""}


def to_latin(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text or ""))
    out: list[str] = []
    pending_a = False  # a consonant waiting for its vowel (inherent 'a' unless a matra or virama follows)
    cluster = False    # that consonant ends a conjunct (कृष्ण, श्रेष्ठ): English keeps the final 'a' there
    after_virama = False

    def flush(word_end: bool):
        nonlocal pending_a
        if pending_a and (not word_end or cluster):
            out.append("a")
        pending_a = False

    chars = list(text)
    for ch in chars:
        if ch == _NUKTA:
            continue
        if ch in _CONSONANTS:
            flush(False)
            out.append(_CONSONANTS[ch])
            pending_a, cluster = True, after_virama
            after_virama = False
            continue
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
            pending_a = False
        elif ch == _VIRAMA:
            pending_a = False
            after_virama = True
            continue
        elif ch in _VOWELS:
            flush(False)
            out.append(_VOWELS[ch])
        elif ch in _SIGNS:
            flush(False)
            out.append(_SIGNS[ch])
        elif ch in _DIGITS:
            flush(True)
            out.append(_DIGITS[ch])
        else:
            # a space or punctuation ends the word: the inherent 'a' is dropped there
            flush(True)
            out.append(ch)
    flush(True)
    return "".join(out)
