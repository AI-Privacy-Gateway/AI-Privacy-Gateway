"""OCR segment adapter: OCR words -> SegmentMasker segments -> pixel boxes to paint.

The flow for one image (a scanned PDF page, later a PNG/JPG):

    page = OcrPage.from_words(key, words, width, height)   # text + word geometry
    page.segment()                                          # -> Segment for SegmentMasker
    ... SegmentMasker returns edits (char offsets into page.text) ...
    page.boxes_for(edits)                                   # -> padded pixel boxes, one per line
    page.confidence(...)                                    # -> ok / reject + words to black out

Offsets are character offsets into the joined OCR text (see adapter.normalize_words). A detected
span is mapped to the WHOLE words it touches: cutting a box partway through a word could leave
readable glyphs, and OCR character positions inside a word are not reliable. A span that wraps
onto a second line becomes one box per line, so the text between them is not swept up.

Fail-closed rules:
  * an edit that touches no OCR word raises `UnmappableEdit`: the page must not be sent
  * digit guard: on an OCR page every run of >= DLP_OCR_DIGIT_GUARD digits (default 9) is
    blacked out whether or not a detector fired. OCR misreads break the checksums and formats
    the detectors rely on ("4111 1111 1111 1111" read as "4111111111111", an IBAN read as
    "£.63800190..."), so neither the detectors nor the residual scanner would see them. Dates
    (8 digits) survive; long amounts and reference numbers are over-redacted by design
  * a page whose share of unreadable words (or mean confidence) is past the threshold is
    rejected by the caller; on an accepted page every unreadable word is blacked out anyway,
    because the detectors could not have judged it
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Hashable, Iterable, Sequence

from dlp_core.segments import Edit, Segment

from app.multimodal.visual.types import BBox, OcrWord

from .adapter import OcrText

#: Box padding as a fraction of the line height, on every side. Covers anti-aliasing,
#: ascenders/descenders the engine cropped, and the approximate word boxes of line-level engines.
DEFAULT_PAD = 0.15


def digit_guard_min() -> int:
    """Minimum digits in a run for the guard; 0 turns the guard off (not recommended)."""
    try:
        return max(0, int(os.environ.get("DLP_OCR_DIGIT_GUARD", "9")))
    except ValueError:
        return 9


def _numericish(token: str) -> int:
    """Digit count of a token that is at least half digits ("+20", "£.6380019..."), else 0."""
    digits = sum(ch.isdigit() for ch in token)       # also Arabic-Indic digits
    return digits if digits and digits * 2 >= len(token) else 0


def numeric_runs(tokens: Sequence[tuple[str, int]], min_digits: int) -> list[tuple[int, int]]:
    """(first, last) token indexes of runs of consecutive numeric-ish tokens on one line whose
    digits add up to at least `min_digits`. `tokens` are (text, line) in reading order."""
    if min_digits <= 0:
        return []
    runs: list[tuple[int, int]] = []
    start, digits = -1, 0
    for i, (tok, line) in enumerate([*tokens, ("", -1)]):
        n = _numericish(tok)
        if n and start >= 0 and tokens[i - 1][1] == line:
            digits += n
            continue
        if start >= 0 and digits >= min_digits:
            runs.append((start, i - 1))
        start, digits = (i, n) if n else (-1, 0)
    return runs


def guarded_digit_runs_in_text(text: str, min_digits: int | None = None) -> int:
    """How many guard-sized digit runs a plain text holds (verification of redacted pages)."""
    tokens = [(tok, ln) for ln, line in enumerate(text.splitlines()) for tok in line.split()]
    return len(numeric_runs(tokens, digit_guard_min() if min_digits is None else min_digits))


class UnmappableEdit(RuntimeError):
    """A detected span has no OCR word under it, so there is no pixel region to redact."""


_MIN_WORD, _MAX_LOW_RATIO, _MIN_MEAN = 0.5, 0.15, 0.6


@dataclass(frozen=True, slots=True)
class ConfidencePolicy:
    min_word: float = _MIN_WORD             # below this a word is "unreadable"
    max_low_ratio: float = _MAX_LOW_RATIO   # reject the page when more words than this are unreadable
    min_mean: float = _MIN_MEAN             # ... or when the page's mean word confidence is below this

    @classmethod
    def from_env(cls) -> "ConfidencePolicy":
        def num(name: str, default: float) -> float:
            try:
                value = float(os.environ.get(name, default))
            except ValueError:
                return default
            return min(1.0, max(0.0, value))
        return cls(num("DLP_OCR_MIN_WORD_CONFIDENCE", _MIN_WORD),
                   num("DLP_OCR_MAX_LOW_CONFIDENCE_RATIO", _MAX_LOW_RATIO),
                   num("DLP_OCR_MIN_MEAN_CONFIDENCE", _MIN_MEAN))


@dataclass(frozen=True, slots=True)
class ConfidenceReport:
    ok: bool
    reason: str | None              # machine code when not ok
    words: int
    low_words: int
    mean: float
    low_boxes: tuple[BBox, ...]     # unreadable words to black out on an accepted page


@dataclass(frozen=True, slots=True)
class OcrPage:
    key: Hashable
    ocr: OcrText
    width: int                      # pixel size of the image the boxes refer to
    height: int
    line_of: tuple[int, ...]        # line index of each word in ocr.words

    @classmethod
    def from_words(cls, key: Hashable, words: Sequence[OcrWord], width: int, height: int) -> "OcrPage":
        ocr = OcrText.from_words(words)
        lines, line = [], 0
        for i, w in enumerate(ocr.words):
            if i and "\n" in ocr.text[ocr.words[i - 1].char_end:w.char_start]:
                line += 1
            lines.append(line)
        return cls(key, ocr, int(width), int(height), tuple(lines))

    @property
    def text(self) -> str:
        return self.ocr.text

    def segment(self) -> Segment:
        return Segment(self.key, self.ocr.text)

    def __repr__(self) -> str:      # never expose OCR text
        return f"OcrPage(key={self.key!r}, words={len(self.ocr.words)}, size={self.width}x{self.height})"

    # ---------------------------------------------------------------- geometry
    def _pad(self, box: BBox, pad: float) -> BBox:
        x0, y0, x1, y1 = box
        p = (y1 - y0) * pad
        return (max(0.0, x0 - p), max(0.0, y0 - p), min(float(self.width), x1 + p), min(float(self.height), y1 + p))

    def boxes_for_range(self, start: int, end: int, pad: float = DEFAULT_PAD) -> list[BBox]:
        """Padded boxes covering every word that overlaps [start, end), one per line."""
        if start < 0 or end <= start:
            raise ValueError("char range must satisfy 0 <= start < end")
        by_line: dict[int, list[BBox]] = {}
        for w, line in zip(self.ocr.words, self.line_of):
            if w.char_start < end and w.char_end > start:
                by_line.setdefault(line, []).append(w.bbox)
        if not by_line:
            raise UnmappableEdit("edit_without_ocr_word")
        return [self._pad((min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)), pad)
                for _, bs in sorted(by_line.items())]

    def boxes_for(self, edits: Iterable[Edit], pad: float = DEFAULT_PAD) -> list[BBox]:
        boxes: list[BBox] = []
        for e in edits:
            boxes += self.boxes_for_range(e.start, e.end, pad)
        return boxes

    def digit_guard_boxes(self, min_digits: int | None = None, pad: float = DEFAULT_PAD) -> list[BBox]:
        tokens = [(w.text, ln) for w, ln in zip(self.ocr.words, self.line_of)]
        boxes: list[BBox] = []
        for a, b in numeric_runs(tokens, digit_guard_min() if min_digits is None else min_digits):
            boxes += self.boxes_for_range(self.ocr.words[a].char_start, self.ocr.words[b].char_end, pad)
        return boxes

    # ---------------------------------------------------------------- confidence
    def confidence(self, policy: ConfidencePolicy | None = None, pad: float = DEFAULT_PAD) -> ConfidenceReport:
        policy = policy or ConfidencePolicy.from_env()
        words = self.ocr.words
        if not words:
            return ConfidenceReport(False, "ocr_no_text_found", 0, 0, 0.0, ())
        low = [w for w in words if w.confidence < policy.min_word]
        mean = sum(w.confidence for w in words) / len(words)
        reason = None
        if len(low) / len(words) > policy.max_low_ratio:
            reason = "ocr_low_confidence"
        elif mean < policy.min_mean:
            reason = "ocr_low_confidence"
        return ConfidenceReport(reason is None, reason, len(words), len(low), mean,
                                tuple(self._pad(w.bbox, pad) for w in low))


#: Flat light grey. Solid black boxes are read back by OCR as runs of "1"/"I" (their vertical
#: edges), which made verification block clean pages; a light fill binarises to background for
#: Tesseract and for the vision models that later read the page, and is still plainly visible.
#: Every pixel under the box is overwritten, so the colour has no bearing on what leaks.
REDACTION_FILL = (225, 225, 225)


def paint_boxes(image, boxes: Iterable[BBox], fill=REDACTION_FILL):
    """Paint solid boxes on a PIL image in place (no label text: verification re-OCRs the
    result, and a drawn label such as "PERSON" must not be mistaken for content)."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((int(x0), int(y0), int(x1 + 0.999), int(y1 + 0.999)), fill=fill)
    return image


__all__ = ["ConfidencePolicy", "ConfidenceReport", "DEFAULT_PAD", "OcrPage", "UnmappableEdit", "digit_guard_min",
           "guarded_digit_runs_in_text", "numeric_runs", "paint_boxes"]
