import hashlib
import re
import unicodedata

from rapidfuzz import fuzz 

_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'}
_DASHES = {"\u2013": "-", "\u2014": "-", "\u2212": "-"}
_TABLE = str.maketrans({**_QUOTES, **_DASHES})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)    # fixes odd unicode forms, nbsp
    text = text.translate(_TABLE)                  # smart quotes and dashes
    text = text.lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def similarity(a: str, b: str) -> float:
    """0.0 to 1.0, on normalized text."""
    return fuzz.ratio(normalize(a), normalize(b)) / 100
    