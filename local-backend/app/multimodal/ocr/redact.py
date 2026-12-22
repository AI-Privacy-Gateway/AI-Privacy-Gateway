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
  * confidence only scores words the engine returned. `ink_coverage` looks for text-like ink
    that no word box explains (text OCR skipped entirely): a page where too much of it is
    unexplained is rejected (`ocr_low_text_coverage`), the rest is blacked out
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
    """Scores the words OCR RETURNED. It cannot see text the engine skipped entirely; that is
    `ink_coverage`'s job, and the PDF handler requires both to pass."""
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


# ---------------------------------------------------------------------------- ink coverage
#
# ConfidencePolicy only scores words the engine returned. Text the engine skipped entirely (a
# faint line, a stamp-like block, a chat bubble Tesseract's layout analysis dropped) has no
# word, so it lowers no score and no detector ever sees it. The ink check closes that gap from
# the other side: it finds dark, text-sized regions on the page and asks which of them are
# explained by a recognised word box. Unexplained text-like ink is either blacked out (small
# share) or blocks the page (`ocr_low_text_coverage`). Verification runs the same check on the
# redacted output, where any unexplained text-like region is unverified and blocks the file.
#
# What it cannot see (documented in ADR 0002): text lighter than the ink threshold, text that
# touches a large graphic (a table border, a photo) and is merged into it, and text taller than
# a heading. Large non-text ink (photos, signatures, logos) is counted, not judged.

_INK, _MIN_COVERAGE = 160, 0.85


@dataclass(frozen=True, slots=True)
class CoveragePolicy:
    ink_threshold: int = _INK               # grey level below which a pixel is ink (fill 225 is not)
    min_text_coverage: float = _MIN_COVERAGE  # share of text-like ink a word box must explain

    @classmethod
    def from_env(cls) -> "CoveragePolicy":
        try:
            ink = int(os.environ.get("DLP_OCR_INK_THRESHOLD", _INK))
        except ValueError:
            ink = _INK
        try:
            cov = float(os.environ.get("DLP_OCR_MIN_TEXT_COVERAGE", _MIN_COVERAGE))
        except ValueError:
            cov = _MIN_COVERAGE
        return cls(min(254, max(1, ink)), min(1.0, max(0.0, cov)))


@dataclass(frozen=True, slots=True)
class CoverageReport:
    ok: bool
    reason: str | None                  # "ocr_low_text_coverage" when not ok
    coverage: float                     # explained / all text-like ink (1.0 when there is none)
    text_ink_px: int
    unexplained: tuple[BBox, ...]       # padded text-like regions no word box covers
    graphics: int                       # ink regions too large to be text (photos, logos, ...)

    @property
    def has_text_ink(self) -> bool:
        return self.text_ink_px > 0


def _components(cells) -> list[tuple[int, int, int, int, int]]:
    """8-connected components of a boolean cell grid: (r0, c0, r1, c1, n_cells), inclusive.

    Run-length labelling with union-find: work grows with the number of horizontal runs, not
    cells, so a page-sized photo (one run per row) costs about as much as a line of text."""
    import numpy as np
    parent: list[int] = []

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    runs: list[tuple[int, int, int]] = []          # (row, c0, c1) inclusive, index = label
    prev: list[int] = []
    padded = np.zeros((cells.shape[0], cells.shape[1] + 2), dtype=np.int8)
    padded[:, 1:-1] = cells
    edges = np.diff(padded, axis=1)
    for r in range(cells.shape[0]):
        starts = np.flatnonzero(edges[r] == 1)
        ends = np.flatnonzero(edges[r] == -1) - 1
        cur: list[int] = []
        j = 0
        for a, b in zip(starts.tolist(), ends.tolist()):
            label = len(runs)
            runs.append((r, a, b))
            parent.append(label)
            while j < len(prev) and runs[prev[j]][2] < a - 1:
                j += 1
            k = j
            while k < len(prev) and runs[prev[k]][1] <= b + 1:
                ra, rb = find(label), find(prev[k])
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
                k += 1
            cur.append(label)
        prev = cur
    boxes: dict[int, list[int]] = {}
    for label, (r, a, b) in enumerate(runs):
        root = find(label)
        bx = boxes.get(root)
        if bx is None:
            boxes[root] = [r, a, r, b, b - a + 1]
        else:
            bx[0], bx[1], bx[2], bx[3], bx[4] = min(bx[0], r), min(bx[1], a), max(bx[2], r), max(bx[3], b), bx[4] + b - a + 1
    return [tuple(v) for v in boxes.values()]


def ink_coverage(image, word_boxes: Iterable[BBox], dpi: float, policy: CoveragePolicy | None = None,
                 pad: float = DEFAULT_PAD) -> CoverageReport:
    """Compare the page's text-like ink with the recognised word boxes.

    `image` is an RGB/grey uint8 array, `word_boxes` raw word boxes in its pixels (padded here),
    `dpi` the render resolution (text sizes are judged in points). Pure numpy."""
    import numpy as np
    policy = policy or CoveragePolicy.from_env()
    arr = np.asarray(image)
    gray = arr if arr.ndim == 2 else arr[..., :3].mean(axis=2)
    ink = gray < policy.ink_threshold
    h, w = ink.shape
    covered = np.zeros_like(ink)
    for x0, y0, x1, y1 in word_boxes:
        p = (y1 - y0) * pad
        covered[max(0, int(y0 - p)):min(h, int(y1 + p + 1)), max(0, int(x0 - p)):min(w, int(x1 + p + 1))] = True
    explained = int(np.count_nonzero(ink & covered))
    rest = ink & ~covered

    pt = dpi / 72.0
    cell = max(2, int(round(dpi / 50)))                  # ≈ 1.4 pt
    gh, gw = h // cell, w // cell
    if gh == 0 or gw == 0:
        return CoverageReport(True, None, 1.0, explained, (), 0)
    counts = rest[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).sum(axis=(1, 3))
    cells = counts >= max(2, cell * cell // 10)          # isolated speckles are not ink
    min_h, max_h, min_w = 4 * pt, 48 * pt, 2 * pt        # 4 pt footnote .. 48 pt heading
    unexplained: list[BBox] = []
    unexplained_px, graphics = 0, 0
    for r0, c0, r1, c1, _ in _components(cells):
        ch, cw = (r1 - r0 + 1) * cell, (c1 - c0 + 1) * cell
        if ch > max_h:
            graphics += 1
            continue
        if ch < min_h or cw < min_w:
            continue                                     # punctuation, rules, dust
        y0, x0, y1, x1 = r0 * cell, c0 * cell, (r1 + 1) * cell, (c1 + 1) * cell
        unexplained_px += int(counts[r0:r1 + 1, c0:c1 + 1].sum())
        p = ch * pad
        unexplained.append((max(0.0, x0 - p), max(0.0, y0 - p), min(float(w), x1 + p), min(float(h), y1 + p)))
    total = explained + unexplained_px
    coverage = 1.0 if total == 0 else explained / total
    ok = coverage >= policy.min_text_coverage
    return CoverageReport(ok, None if ok else "ocr_low_text_coverage", coverage, total, tuple(unexplained), graphics)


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


__all__ = ["ConfidencePolicy", "ConfidenceReport", "CoveragePolicy", "CoverageReport", "DEFAULT_PAD", "OcrPage",
           "UnmappableEdit", "digit_guard_min", "guarded_digit_runs_in_text", "ink_coverage", "numeric_runs",
           "paint_boxes"]
