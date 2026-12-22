"""One raster image through OCR + visual detection: shared by scanned PDF pages, standalone
images (PNG/JPEG/WebP) and pictures inside Word/Excel files.

This is the per-page step that used to live inside the PDF handler, moved here unchanged so
every raster path gets the same fail-closed rules (ADR 0002): confidence policy, ink coverage,
digit guard, targeted region re-reads, the page and document OCR budgets, and on the
verification pass a per-page status (`read`, `blank`, `unreadable`).

F3 adds visual PII to the same step:
  * faces (YuNet) and signatures (cue-anchored) are always painted over (`forced_boxes`)
  * QR codes and barcodes are decoded; each payload becomes a segment ``("code", pid, j)`` that
    goes through the detectors, and the code is painted over when its payload was masked. A
    code that cannot be decoded is always painted over
  * on the verification pass the same detectors run on the redacted output, and the page's
    verification entry carries `faces`, `signatures` and `unreadable_codes` counts: the
    pipeline treats any of them as a leak

`visual` decides what happens when the visual detectors are not installed (no OpenCV, no face
model): "required" adds the `visual_unavailable` blocker (standalone images: a photo of an ID
card must not go out with the face uninspected), "optional" adds the
`visual_pii_not_inspected` warning (scanned PDF pages: the pre-F3-visual behaviour).

`pid` identifies the raster within its file: the page number for a PDF, 0 for an image, the
part name for a picture in a package. Segment keys are ``("ocr", pid)`` for the first view,
``("ocr", pid, view)`` for further verification views and ``("ocr", pid, "regions")`` for
targeted re-reads, as before.
"""
from __future__ import annotations

import dataclasses
import inspect
import time
from dataclasses import dataclass, field
from typing import Hashable

from dlp_core.segments import Segment, SegmentMaskResult

from . import budget_remaining
from .base import OcrTimeout, OcrUnavailable
from .redact import DEFAULT_PAD, OcrPage, ink_coverage

#: At most this many unexplained regions per page get a targeted re-read; past it the page is
#: judged on what the full-page pass read (redacted or blocked by the coverage rule).
MAX_REGION_REREADS = 40

VISUAL_MODES = ("required", "optional", "off")


@dataclass(frozen=True)
class RasterPage:
    """What extract() learned about one raster; write() redraws from it."""
    dpi: int
    ocr: OcrPage
    forced_boxes: tuple        # unreadable words, digit-guard runs, unexplained ink, faces, signatures,
                               # undecodable codes: always painted over
    digest: str                # sha256 of the pixels (or file bytes): must not change before write
    codes: tuple = ()          # (j, bbox) of decoded codes: painted over when ("code", pid, j) was masked


@dataclass
class RasterOutcome:
    chars: int = 0
    page: RasterPage | None = None
    stop: bool = False          # a timeout/engine failure: the caller stops OCR for this file


def contiguous(a):
    import numpy as np
    return np.ascontiguousarray(a)


def recognize(engine, arr):
    """One OCR call under the page timeout and the document budget, whichever ends first.
    Engines that take `timeout` are stopped by it (Tesseract's process is killed); in-process
    engines that cannot be interrupted are checked afterwards. Either way an overrun raises
    OcrTimeout and the file is blocked."""
    from .engines import page_timeout
    remaining = budget_remaining()
    limit = page_timeout() if remaining is None else min(page_timeout(), remaining)
    if limit <= 0:
        raise OcrTimeout("ocr_timeout")
    try:
        params = inspect.signature(engine.recognize).parameters
        takes_timeout = "timeout" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        takes_timeout = False
    from app.multimodal.visual.metrics import observe_ocr

    t0 = time.monotonic()
    started = time.perf_counter()
    try:
        words = engine.recognize(arr, timeout=limit) if takes_timeout else engine.recognize(arr)
    except OcrTimeout:
        observe_ocr(started, "timeout")
        raise
    except Exception:
        observe_ocr(started, "failed")
        raise
    if time.monotonic() - t0 > limit:
        observe_ocr(started, "timeout")
        raise OcrTimeout("ocr_timeout")
    observe_ocr(started, "ok")
    return words


def reread_regions(engine, arr, dpi: int, known_boxes: list) -> list:
    """Targeted second look at text-like ink that no word box explains.

    Tesseract's full-page layout analysis sometimes drops a whole line (seen on mixed Arabic/
    English scans after redaction changed the page). Re-reading just that region as a block of
    text (`region_reader`, psm 6 for Tesseract) recovers it, so the words are detected and
    verified instead of left unexplained. Words come back in page coordinates. Anything still
    unexplained afterwards is handled by the caller (redacted, or blocks)."""
    regions = ink_coverage(arr, known_boxes, dpi).unexplained
    if not regions or len(regions) > MAX_REGION_REREADS:
        return []
    reader = engine.region_reader() if hasattr(engine, "region_reader") else engine
    h, w = arr.shape[:2]
    found = []
    for x0, y0, x1, y1 in regions:
        m = 0.5 * (y1 - y0)
        X0, Y0, X1, Y1 = max(0, int(x0 - m)), max(0, int(y0 - m)), min(w, int(x1 + m)), min(h, int(y1 + m))
        for wd in recognize(reader, contiguous(arr[Y0:Y1, X0:X1])):
            bx0, by0, bx1, by1 = wd.bbox
            found.append(dataclasses.replace(wd, bbox=(bx0 + X0, by0 + Y0, bx1 + X0, by1 + Y0)))
    return found


# ---------------------------------------------------------------------------- visual PII

@dataclass
class VisualFindings:
    regions: list = field(default_factory=list)     # VisualRegion: faces + signatures
    codes: list = field(default_factory=list)       # CodeRegion


_DETECTORS: tuple | None = None


def visual_detectors():
    """(faces, codes, signatures), built once per process. Raises ImportError without OpenCV.
    Tests replace this function."""
    global _DETECTORS
    if _DETECTORS is None:
        from app.multimodal.visual.codes import CodeDetector
        from app.multimodal.visual.faces import YuNetFaceDetector
        from app.multimodal.visual.signatures import CueSignatureDetector
        _DETECTORS = (YuNetFaceDetector(), CodeDetector(), CueSignatureDetector())
    return _DETECTORS


def detect_faces_and_codes(arr) -> VisualFindings:
    """Faces and codes on an RGB uint8 array (no OCR needed). Raises VisualUnavailable/ImportError."""
    from app.multimodal.visual.metrics import observe

    faces, codes, _ = visual_detectors()
    bgr = contiguous(arr[..., ::-1])                 # the OpenCV detectors are trained on BGR
    found = VisualFindings()
    t0 = time.perf_counter()
    found.regions += faces.detect_array(bgr)
    observe("faces", t0, found.regions)
    t0 = time.perf_counter()
    found.codes = codes.detect_array(bgr)
    observe("codes", t0, [c.region for c in found.codes])
    return found


def detect_signatures(arr, words) -> list:
    from app.multimodal.visual.metrics import observe

    _, _, signatures = visual_detectors()
    t0 = time.perf_counter()
    sigs = signatures.detect_array(contiguous(arr[..., ::-1]), words)
    observe("signatures", t0, sigs)
    return sigs


def _inside(word, boxes) -> bool:
    cx, cy = (word.bbox[0] + word.bbox[2]) / 2, (word.bbox[1] + word.bbox[3]) / 2
    return any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1 in boxes)


def _pad_box(box, w: int, h: int, pad: float):
    x0, y0, x1, y1 = box
    p = max(2.0, (y1 - y0) * pad)
    return (max(0.0, x0 - p), max(0.0, y0 - p), min(float(w), x1 + p), min(float(h), y1 + p))


# ---------------------------------------------------------------------------- the page step

def ocr_raster(arr, pid: Hashable, dpi: int, engines: list, segs: list, blockers: list, warnings: list,
               verification: list, *, verify: bool, digest: str = "", visual: str = "optional",
               unavailable_blockers: tuple = ("scanned_or_image_only_page", "ocr_unavailable"),
               allow_no_text: bool = False) -> RasterOutcome:
    """OCR (+ visual detection of) one RGB raster. Appends segments, blockers, warnings and, on
    the verification pass, one verification entry. See the module docstring for the rules.

    `allow_no_text`: a scanned PDF page with no readable word but some graphics is rejected
    (`ocr_no_text_found`): it is a page, and its text was probably not read. A photo or a picture
    that is only a QR code legitimately has no words; with this set it passes, provided no
    text-like ink is left unexplained (that still blocks)."""
    if visual not in VISUAL_MODES:
        raise ValueError("visual must be one of " + ", ".join(VISUAL_MODES))
    out = RasterOutcome()
    h, w = arr.shape[:2]

    # Faces and codes first: a code's modules are not text, so its region is excluded from OCR
    # words, region re-reads and the ink-coverage rule (otherwise its finder patterns read as
    # unexplained text and get painted, destroying a code that carries nothing sensitive).
    found: VisualFindings | None = None
    if visual != "off":
        try:
            found = detect_faces_and_codes(arr)
        except Exception:  # noqa: BLE001 - VisualUnavailable, ImportError, cv2 errors: never echo
            if visual == "required":
                blockers.append("visual_unavailable")
                out.stop = True
                return out
            warnings.append("visual_pii_not_inspected")
    code_boxes = [c.region.bbox for c in found.codes] if found else []

    seen_boxes: list = []
    first: OcrPage | None = None
    for view, engine in enumerate(engines):
        try:
            words = [wd for wd in recognize(engine, arr) if not _inside(wd, code_boxes)]
            if view == 0 and not verify:
                words += [wd for wd in reread_regions(engine, arr, dpi, [wd.bbox for wd in words] + code_boxes)
                          if not _inside(wd, code_boxes)]
        except OcrTimeout:
            blockers.append("ocr_timeout")
            out.stop = True
            return out
        except OcrUnavailable:
            blockers.extend(unavailable_blockers)
            out.stop = True
            return out
        except Exception:  # noqa: BLE001 - never echo the message (may contain page text)
            blockers.append("ocr_failed")
            out.stop = True
            return out
        key = ("ocr", pid) if view == 0 else ("ocr", pid, view)
        op = OcrPage.from_words(key, words, w, h)
        out.chars += len(op.text)
        segs.append(op.segment())
        seen_boxes += [wd.bbox for wd in op.ocr.words]
        if view == 0:
            first = op

    if found is not None:
        try:
            found.regions += detect_signatures(arr, first.ocr.words)
        except Exception:  # noqa: BLE001
            if visual == "required":
                blockers.append("visual_unavailable")
                out.stop = True
                return out
            warnings.append("visual_pii_not_inspected")

    if not verify:
        conf = first.confidence()
        cov = ink_coverage(arr, [wd.bbox for wd in first.ocr.words] + code_boxes, dpi)
        if not first.ocr.words and not cov.has_text_ink and not cov.graphics:
            warnings.append("ocr_blank_page")         # nothing on it: nothing to hide
        elif (allow_no_text and not first.ocr.words and conf.reason == "ocr_no_text_found"
              and not cov.unexplained):
            warnings.append("ocr_no_text")            # a photo or a code: only visual findings apply
        elif not conf.ok:
            blockers.append(conf.reason)
        if first.ocr.words and not cov.ok:
            blockers.append(cov.reason)
        if first.ocr.words and cov.unexplained:
            warnings.append("ocr_unrecognized_regions_redacted")
        forced = list(conf.low_boxes + cov.unexplained + tuple(first.digit_guard_boxes()))
        codes: list = []
        if found is not None:
            forced += [_pad_box(r.bbox, w, h, 0.1) for r in found.regions]
            for j, code in enumerate(found.codes):
                if code.payload:
                    segs.append(Segment(("code", pid, j), code.payload))
                    codes.append((j, _pad_box(code.region.bbox, w, h, 0.05)))
                else:
                    forced.append(_pad_box(code.region.bbox, w, h, 0.05))
            if found.regions:
                warnings.append("visual_pii_redacted")
            if any(c.payload is None for c in found.codes):
                warnings.append("undecodable_code_redacted")
        out.page = RasterPage(dpi, first, tuple(forced), digest, tuple(codes))
        return out

    # verification pass
    out.page = RasterPage(dpi, first, (), digest)
    try:     # what no view read gets one targeted re-read before it counts as unverified
        extra = [wd for wd in reread_regions(engines[0], arr, dpi, seen_boxes + code_boxes)
                 if not _inside(wd, code_boxes)]
    except OcrTimeout:
        blockers.append("ocr_timeout")
        out.stop = True
        return out
    except Exception:  # noqa: BLE001
        blockers.append("ocr_failed")
        out.stop = True
        return out
    if extra:
        op = OcrPage.from_words(("ocr", pid, "regions"), extra, w, h)
        out.chars += len(op.text)
        segs.append(op.segment())
        seen_boxes += [wd.bbox for wd in op.ocr.words]
    payloads = [c.payload for c in (found.codes if found else ()) if c.payload]
    if payloads:     # codes left readable are re-checked like OCR text (detection, not just residual)
        segs.append(Segment(("ocr", pid, "codes"), "\n".join(payloads)))
    cov = ink_coverage(arr, seen_boxes + code_boxes, dpi)
    read_any = bool(seen_boxes or code_boxes)          # a decoded code counts as read
    status = "read" if read_any else ("unreadable" if cov.has_text_ink else "blank")
    entry = {"page": pid, "status": status, "views": len(engines),
             "unexplained_regions": len(cov.unexplained) if read_any else 0,
             "coverage": round(cov.coverage, 3)}
    if found is not None:
        entry["faces"] = sum(1 for r in found.regions if r.label == "FACE")
        entry["signatures"] = sum(1 for r in found.regions if r.label == "SIGNATURE")
        entry["unreadable_codes"] = sum(1 for c in found.codes if c.payload is None)
    verification.append(entry)
    return out


def raster_boxes(rp: RasterPage, result: SegmentMaskResult, pid: Hashable) -> list:
    """Every box to paint on this raster: masked OCR spans (UnmappableEdit propagates), forced
    boxes, and decoded codes whose payload was masked."""
    boxes = rp.ocr.boxes_for(result.edits.get(("ocr", pid), ()), DEFAULT_PAD) + list(rp.forced_boxes)
    boxes += [box for j, box in rp.codes if result.edits.get(("code", pid, j))]
    return boxes


__all__ = ["MAX_REGION_REREADS", "RasterOutcome", "RasterPage", "VISUAL_MODES", "VisualFindings", "contiguous",
           "detect_faces_and_codes", "detect_signatures", "ocr_raster", "raster_boxes", "recognize", "reread_regions", "visual_detectors"]
