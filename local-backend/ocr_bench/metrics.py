"""Scores for the OCR bake-off.

cer            character error rate against the ground truth (whitespace collapsed, NFKC,
               Arabic tatweel and diacritics removed). Order-sensitive.
pii_read       fraction of PII values whose every token appears in the OCR text. This is
               "did the engine read it" and ignores token order (bidi can reorder digit groups).
pii_exact      fraction of PII values found as one contiguous string in logical order, the
               way a regex detector needs them. pii_read - pii_exact is the ordering loss.

pii_read is the number that matters most for a DLP gateway: a value the engine cannot read can
never be detected, so it is a guaranteed leak.
"""
from __future__ import annotations

import re
import unicodedata

_AR_MARKS = re.compile(r"[ـً-ٰٟ]")   # tatweel + harakat
_SPACE = re.compile(r"\s+")
_SEP = re.compile(r"[\s\-.()+/]")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _AR_MARKS.sub("", text)
    text = text.replace("‏", "").replace("‎", "")
    return _SPACE.sub(" ", text).strip().casefold()


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(truth: str, hyp: str) -> float:
    t, h = normalize(truth), normalize(hyp)
    return levenshtein(t, h) / max(1, len(t))


def _compact(s: str) -> str:
    return _SEP.sub("", normalize(s))


def pii_exact(value: str, hyp: str) -> bool:
    return _compact(value) in _compact(hyp)


def pii_read(value: str, hyp: str) -> bool:
    compact_hyp = _compact(hyp)
    tokens = [_compact(t) for t in _SPACE.split(normalize(value)) if _compact(t)]
    return bool(tokens) and all(t in compact_hyp for t in tokens)


def score_sample(truth: str, pii: list[dict], hyp: str) -> dict:
    return {
        "cer": cer(truth, hyp),
        "pii_total": len(pii),
        "pii_read": sum(pii_read(p["value"], hyp) for p in pii),
        "pii_exact": sum(pii_exact(p["value"], hyp) for p in pii),
        "pii_by_type": {p["type"]: [pii_read(p["value"], hyp), pii_exact(p["value"], hyp)] for p in pii},
    }
