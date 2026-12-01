import re
import unicodedata
from difflib import SequenceMatcher

_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'}
_DASHES = {"\u2013": "-", "\u2014": "-", "\u2212": "-"}
_TABLE = str.maketrans({**_QUOTES, **_DASHES})

# Word/number tokenization: normalizes Unicode compatibility forms and smart
# quotes/dashes while preserving original casing; strips standalone punctuation
# while keeping internal apostrophes/hyphens and currency/decimal/percent tokens.
_TOKEN_RE = re.compile(r"[$€£¥]?\d+(?:[.,]\d+)*%?|[^\W_]+(?:['-][^\W_]+)*")


def _clean_for_tokens(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_TABLE)


def tokenize_with_spans(text: str) -> tuple[str, list[tuple[str, int, int]]]:
    """Return normalized-punctuation text and (token, start, end) spans."""
    cleaned = _clean_for_tokens(text)
    spans = [(m.group(0), m.start(), m.end()) for m in _TOKEN_RE.finditer(cleaned)]
    return cleaned, spans


def tokenize(text: str) -> list[str]:
    """Split text into deterministic word/number tokens, stripping standalone punctuation."""
    _, spans = tokenize_with_spans(text)
    return [tok for tok, _, _ in spans]


def _merge_opcodes(opcodes: list[tuple[str, int, int, int, int]]) -> list[tuple[str, int, int, int, int]]:
    """Merge non-equal opcodes separated by 1 or 2 unchanged tokens into one phrase edit."""
    merged: list[tuple[str, int, int, int, int]] = []
    pending: list | None = None
    pending_eq: tuple[int, int, int, int] | None = None

    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            if pending is not None and pending_eq is None and 1 <= (i2 - i1) <= 2:
                pending_eq = (i1, i2, j1, j2)
            else:
                if pending is not None:
                    merged.append(tuple(pending))
                    pending = None
                pending_eq = None
            continue

        if pending is not None and pending_eq is not None:
            pending = ["replace", pending[1], i2, pending[3], j2]
            pending_eq = None
        elif pending is not None:
            new_tag = "replace" if (i2 > pending[1] and j2 > pending[3]) else tag
            pending = [new_tag, pending[1], i2, pending[3], j2]
        else:
            pending = [tag, i1, i2, j1, j2]
            pending_eq = None

    if pending is not None:
        merged.append(tuple(pending))

    return merged


def word_diff(old_text: str, new_text: str) -> dict:
    """Compute merged word-level diff ops and summary counts between two paragraphs."""
    old_tokens = tokenize(old_text)
    new_tokens = tokenize(new_text)

    opcodes = SequenceMatcher(None, old_tokens, new_tokens, autojunk=False).get_opcodes()
    words_added = sum(j2 - j1 for tag, _, _, j1, j2 in opcodes if tag in ("insert", "replace"))
    words_removed = sum(i2 - i1 for tag, i1, i2, _, _ in opcodes if tag in ("delete", "replace"))

    ops = []
    for tag, i1, i2, j1, j2 in _merge_opcodes(opcodes):
        ops.append(
            {
                "op": tag,
                "old": " ".join(old_tokens[i1:i2]) if i2 > i1 else None,
                "new": " ".join(new_tokens[j1:j2]) if j2 > j1 else None,
                "old_pos": i1,
                "new_pos": j1,
            }
        )

    return {
        "ops": ops,
        "words_added": words_added,
        "words_removed": words_removed,
        "n_ops": len(ops),
    }


def apply_ops(tokens: list[str], ops: list[dict], *, reverse: bool = False) -> list[str]:
    """Apply word_diff ops to a token list (forward: old->new, reverse: new->old)."""
    out: list[str] = []
    cursor = 0
    for op in ops:
        src_pos = op["new_pos"] if reverse else op["old_pos"]
        src_text = op["new"] if reverse else op["old"]
        dst_text = op["old"] if reverse else op["new"]
        src_len = len(src_text.split()) if src_text else 0
        dst_tokens = dst_text.split() if dst_text else []

        out.extend(tokens[cursor:src_pos])
        out.extend(dst_tokens)
        cursor = src_pos + src_len

    out.extend(tokens[cursor:])
    return out


def assert_round_trip(old_text: str, new_text: str, diff: dict) -> None:
    """Verify forward and reverse word_diff op application reproduces exact token lists."""
    old_tokens = tokenize(old_text)
    new_tokens = tokenize(new_text)
    ops = diff["ops"]
    assert apply_ops(old_tokens, ops) == new_tokens, "forward word_diff round-trip failed"
    assert apply_ops(new_tokens, ops, reverse=True) == old_tokens, "reverse word_diff round-trip failed"
