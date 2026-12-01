import re
from difflib import SequenceMatcher

from diffing.similarity import normalize
from diffing.worddiff import tokenize_with_spans

PROTECTED_WORDS = frozenset({
    "not",
    "no",
    "never",
    "none",
    "may",
    "might",
    "could",
    "can",
    "will",
    "would",
    "must",
    "material",
    "materially",
    "significant",
    "significantly",
    "substantial",
    "substantially",
    "unable",
    "inability",
    "adverse",
    "adversely",
    "increase",
    "decrease",
    "delay",
    "failure",
    "fail",
    "loss",
    "risk",
    "litigation",
    "investigation",
    "restatement",
    "default",
    "breach",
})

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_YEAR_RE = re.compile(r"\b(?:199\d|20\d{2})\b")
_NUMBER_RE = re.compile(r"[$€£¥]?\d+(?:[.,]\d+)*%?")
_SENTENCE_END_RE = re.compile(r"[.!?]\s+$")


def _format_key(text: str) -> str:
    stripped = _PUNCT_RE.sub("", normalize(text))
    return re.sub(r"\s+", " ", stripped).strip()


def _year_key(text: str) -> str:
    return _YEAR_RE.sub("<YEAR>", normalize(text))


def _number_key(text: str) -> str:
    return _NUMBER_RE.sub("<NUM>", normalize(text))


def _is_sentence_start(cleaned: str, spans: list[tuple[str, int, int]], idx: int) -> bool:
    if idx == 0:
        return True
    prev_end = spans[idx - 1][2]
    curr_start = spans[idx][1]
    gap = cleaned[prev_end:curr_start]
    return bool(_SENTENCE_END_RE.search(gap))


def _is_protected_token(tok: str, cleaned: str, spans: list[tuple[str, int, int]], idx: int) -> bool:
    low = tok.lower()
    if low in PROTECTED_WORDS:
        return True
    # Conservative proxy for proper nouns (country, market, product, company names):
    # any capitalized token not starting a sentence.
    if any(ch.isalpha() for ch in tok) and tok[0].isupper() and not _is_sentence_start(cleaned, spans, idx):
        return True
    return False


def _touches_protected_word(old_text: str, new_text: str, word_diff: dict) -> bool:
    old_cleaned, old_spans = tokenize_with_spans(old_text)
    new_cleaned, new_spans = tokenize_with_spans(new_text)

    for op in word_diff["ops"]:
        old_sub = op["old"].split() if op["old"] else []
        new_sub = op["new"].split() if op["new"] else []
        old_pos = op["old_pos"]
        new_pos = op["new_pos"]

        for tag, i1, i2, j1, j2 in SequenceMatcher(None, old_sub, new_sub, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            if tag in ("delete", "replace"):
                for k in range(i1, i2):
                    idx = old_pos + k
                    if _is_protected_token(old_spans[idx][0], old_cleaned, old_spans, idx):
                        return True
            if tag in ("insert", "replace"):
                for k in range(j1, j2):
                    idx = new_pos + k
                    if _is_protected_token(new_spans[idx][0], new_cleaned, new_spans, idx):
                        return True
    return False


def classify_noise(old_text: str, new_text: str, word_diff: dict) -> str | None:
    """Return a noise reason string for a modified paragraph, or None if substantive."""
    if _format_key(old_text) == _format_key(new_text):
        return "format_only"
    if _year_key(old_text) == _year_key(new_text):
        return "year_roll"
    if _number_key(old_text) == _number_key(new_text):
        return "numbers_only"
    if (
        word_diff["words_added"] <= 2
        and word_diff["words_removed"] <= 2
        and not _touches_protected_word(old_text, new_text, word_diff)
    ):
        return "minor_edit"
    return None
