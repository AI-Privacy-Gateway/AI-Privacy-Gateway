"""Multimodal pipeline: extract segments -> detect -> mask by offset -> write edits in place -> verify.

Replaces the old pair-based flow. No (original, replacement) strings are ever built, so
nothing is applied by searching for text.

Fail-closed rules (success=False, no output file left behind):
  * the handler reports a blocker (scans, tracked deletions, comments, encryption, ...)
  * a critical detector failed
  * a handler cannot apply an edit, or the file changed between scan and write
  * the re-read output still contains hard-evidence PII (residual scan, plus a raw scan of
    every OOXML part for docx/xlsx)
  * OCR (F3): the redacted raster pages, OCR'd again with every verification view, still
    contain hard-evidence PII or anything the detectors would mask
  * `strict=True` and any detector tier was degraded (coverage incomplete)

Verification itself fails closed. Success means "verified clean", never "nothing found":
  * the verification re-read reports ANY blocker (OCR timeout, engine error, engine missing,
    too many pages, ...): the output was not fully read, so it is not released
  * a redacted raster page that the verifier could not read (text-like ink, no words) or read
    only in part (text-like regions no view explains) is unverified, not clean. A page with no
    text-like ink at all (blank, or fully redacted) is the only empty result that passes
  * detection over the re-read OCR text follows the masking policy: a critical detector failure
    blocks; a degraded tier blocks in strict mode and marks the result degraded otherwise
  * strict mode also refuses files OCR'd with an experimental (unvalidated) engine
"""
from __future__ import annotations

import logging
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

from dlp_core.detection import DetectionResult
from dlp_core.masker import OffsetMasker
from dlp_core.policy import Action
from dlp_core.segments import DetectionBlocked, SegmentMasker

from app.fsutil import unlink_quiet
from app.multimodal import ooxml
from app.multimodal.file_type_detector import detect_file_type
from app.multimodal.handlers import get_handler, zip_raw_scan
from app.multimodal.ocr import ocr_budget, ocr_enabled
from app.multimodal.ocr.redact import guarded_digit_runs_in_text

# ── Timing diagnostics (metadata only, never document contents or PII) ──
_LOG = logging.getLogger("doppel.timing")


def _log_timing(stage: str, started: float, **metadata: object) -> None:
    """Log timing metadata only; never log document contents or PII."""
    elapsed_ms = (time.perf_counter() - started) * 1000
    details = " ".join(f"{k}={v}" for k, v in metadata.items())
    _LOG.info("[Doppel Timing] stage=%s elapsed_ms=%.1f %s", stage, elapsed_ms, details)


def _image_policy() -> str:
    from app.pipeline import engine
    return engine.IMAGE_POLICY


_EXT = {"word": ".docx", "excel": ".xlsx", "pdf": ".pdf"}


class MultimodalPipeline:
    def __init__(self, detect: Optional[Callable[[str], DetectionResult]] = None,
                 masker: Optional[OffsetMasker] = None,
                 residual: Optional[Callable[[str], list]] = None, *,
                 strict: bool = False, max_batch_chars: int = 100_000) -> None:
        if detect is None or masker is None or residual is None:
            from app.pipeline.engine import _masker, detect_file as _detect, residual_scan
            detect, masker, residual = detect or _detect, masker or _masker, residual or residual_scan
        self._detect = detect
        self._segmenter = SegmentMasker(detect, masker, max_batch_chars=max_batch_chars)
        self._residual = residual
        self._strict = strict

    def process(self, input_path: str, output_path: Optional[str] = None,
                conversation_id: str = "default") -> dict:
        # One OCR time budget for the whole file: masking and verification passes share it.
        with ocr_budget():
            return self._process(input_path, output_path, conversation_id)

    def _process(self, input_path: str, output_path: Optional[str] = None,
                 conversation_id: str = "default") -> dict:
        src = Path(input_path)
        if not src.exists():
            return self._fail("error", "input_not_found")
        out = Path(output_path) if output_path else src.with_name(f"{src.stem}_masked{src.suffix}")

        _t0 = time.perf_counter()
        ftype = detect_file_type(str(src))
        _log_timing("file.detect_type", _t0, file_type=ftype, input_size=src.stat().st_size)

        if ftype == "unknown":
            return self._fail(ftype, "unknown_file_type")
        policy = _image_policy()
        if ftype == "image" and not ocr_enabled():
            # DLP_OCR_ENABLED is off (the default): keep the pre-F3 behaviour exactly. The image
            # is never sent unless the org explicitly chose `warn`, and even then it is marked
            # `image_not_inspected`.
            if policy == "warn":
                shutil.copyfile(src, out)
                return {"success": True, "input_type": ftype, "output_path": str(out), "replacements_made": 0,
                        "leaks": [], "blockers": [], "warnings": ["image_not_inspected"], "degraded": False,
                        "uncovered_labels": [], "error": None}
            return self._fail(ftype, "image_files_need_ocr_not_supported", blockers=["image_file"])
        # With OCR enabled the image falls through to the registered handler (F3). Anything that
        # stops it from being inspected is a blocker or a parse error: never a copy.

        # The type comes from the content, but the libraries insist on the right extension: if the
        # name lies (an xlsx called report.docx), work on a correctly named copy.
        want = _EXT.get(ftype)
        if want and src.suffix.lower() != want:
            with tempfile.TemporaryDirectory() as td:
                res = self.process(str(shutil.copyfile(src, Path(td) / f"in{want}")),
                                   str(Path(td) / f"out{want}"), conversation_id)
                if res["success"]:
                    shutil.move(res["output_path"], out)
                    res["output_path"] = str(out)
                return res

        handler = get_handler(ftype)
        try:
            _t0 = time.perf_counter()
            extraction = handler.extract(str(src))
            _log_timing("file.extract", _t0, file_type=ftype, segments=len(extraction.segments), blockers=len(extraction.blockers))
        except Exception as exc:  # noqa: BLE001 - never echo the message (may contain text)
            code = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]{3,40}", str(exc)) else type(exc).__name__
            return self._fail(ftype, f"parse_failed:{code}")

        blockers = list(extraction.blockers)
        if self._strict and "ocr_engine_experimental" in extraction.warnings:
            blockers.append("ocr_engine_experimental")        # unvalidated engine: never in strict mode
        if policy == "block" and ("images_not_inspected" in extraction.warnings
                                  or "ocr_applied" in extraction.warnings):   # `block` refuses any document with images
            blockers.append("images_present")
        # picture names / alt text are metadata, not body text: an image-only document has no text
        has_text = any(s.text.strip() for s in extraction.segments
                       if not (isinstance(s.key, tuple) and s.key and s.key[0] == "alt"))
        if not has_text and extraction.uninspected and "no_extractable_text" not in blockers:
            blockers.append("no_extractable_text")
        if blockers:
            return self._fail(ftype, "blocked", blockers=sorted(set(blockers)), warnings=extraction.warnings)

        try:
            _t0 = time.perf_counter()
            result = self._segmenter.mask_segments(extraction.segments, conversation_id)
            _log_timing("file.mask_segments", _t0, file_type=ftype, segments=len(extraction.segments), degraded=result.degraded, replacements=result.spans_masked)
        except DetectionBlocked:
            return self._fail(ftype, "detection_blocked_critical_detector_failed", warnings=extraction.warnings)
        except Exception as exc:  # noqa: BLE001
            return self._fail(ftype, f"masking_failed:{type(exc).__name__}", warnings=extraction.warnings)

        if self._strict and result.degraded:
            return self._fail(ftype, "degraded_coverage_strict_mode", warnings=extraction.warnings,
                              degraded=True, uncovered=result.uncovered_labels)

        try:
            _t0 = time.perf_counter()
            post = handler.write(str(src), extraction, result, str(out))
            _log_timing("file.write", _t0, file_type=ftype)
        except Exception as exc:  # noqa: BLE001
            unlink_quiet(out)
            return self._fail(ftype, f"write_failed:{type(exc).__name__}", warnings=extraction.warnings)
        if post:
            unlink_quiet(out)
            return self._fail(ftype, "blocked", blockers=post, warnings=extraction.warnings)
        if ftype in ("word", "excel"):
            try:
                _t0 = time.perf_counter()
                scrubbed = ooxml.scrub(str(out))
                _log_timing("file.ooxml_scrub", _t0, file_type=ftype, scrubbed=scrubbed)
            except Exception as exc:  # noqa: BLE001 - an unscrubbed package must not be sent
                unlink_quiet(out)
                return self._fail(ftype, f"scrub_failed:{type(exc).__name__}", warnings=extraction.warnings)
            if scrubbed:
                extraction.warnings.append("metadata_scrubbed")

        _t0 = time.perf_counter()
        leaks, v_degraded, v_uncovered = self._verify(handler, str(out), ftype)
        _log_timing("file.verify", _t0, file_type=ftype, leak_count=len(leaks))
        if leaks:
            unlink_quiet(out)
        warnings = list(extraction.warnings)
        if v_degraded:
            warnings.append("verification_degraded")
        return {
            "success": not leaks, "input_type": ftype, "output_path": str(out) if not leaks else None,
            "replacements_made": result.spans_masked, "leaks": leaks, "blockers": [],
            "warnings": warnings, "degraded": result.degraded or v_degraded,
            "uncovered_labels": sorted(set(result.uncovered_labels) | v_uncovered),
            "error": None if not leaks else "residual_leak",
        }

    def _verify(self, handler, out: str, ftype: str) -> tuple[list[dict], bool, set]:
        """Re-read the output and return (leaks, degraded, uncovered_labels). Any leak blocks.

        Blockers on the re-read come FIRST: a re-read that stopped early (OCR timeout, engine
        error, ...) has not seen the whole output, so finding nothing in it proves nothing."""
        try:
            extract = getattr(handler, "extract_for_verify", handler.extract)
            masked = extract(out)
            if masked.blockers:
                return [{"type": "VERIFY_BLOCKED", "blocker": b,
                         "reason": f"output could not be fully re-read for verification ({b})"}
                        for b in sorted(set(masked.blockers))], False, set()
            text = "\n".join(s.text for s in masked.segments)
            leaks = list(self._residual(text))
            if ftype in ("word", "excel"):
                leaks += zip_raw_scan(out)
            ocr_leaks, degraded, uncovered = self._verify_ocr(masked)
            return leaks + ocr_leaks, degraded, uncovered
        except Exception as exc:  # noqa: BLE001
            return [{"type": "VERIFY_ERROR", "reason": f"could not re-read masked file ({type(exc).__name__})"}], False, set()

    def _verify_ocr(self, masked) -> tuple[list[dict], bool, set]:
        """Verify the redacted raster pages. Returns (leaks, degraded, uncovered_labels).

        1. Every scanned page must have been re-read, and each must be `read` with no
           unexplained text-like region, or `blank` (no text-like ink at all: empty or fully
           redacted). `unreadable` and partly read pages are unverified: they block. An empty
           OCR result alone never counts as clean.
        2. The re-read text goes through the detectors under the SAME coverage policy as
           masking: a critical failure blocks; a degraded tier blocks in strict mode and is
           reported as degraded otherwise. The residual scanner only knows checksum-backed
           types, so a name or phone number that survived on the image would pass it; raster
           pages carry no surrogates, so anything the detectors would mask is a miss.
        Findings carry labels and counts only, never the text."""
        state = masked.state if isinstance(masked.state, dict) else {}
        ocr_segs = [s for s in masked.segments if isinstance(s.key, tuple) and s.key and s.key[0] == "ocr"]
        report = state.get("ocr_verification")
        scanned = set(state.get("ocr_scanned_pages") or ())
        leaks: list[dict] = []
        if report is None:
            if ocr_segs or scanned:     # OCR text but no per-page verdict: cannot tell blank from unread
                leaks.append({"type": "OCR_VERIFICATION_INCOMPLETE",
                              "reason": "OCR pages were re-read without a per-page verification status"})
            report = []
        missing = scanned - {p["page"] for p in report}
        if missing:
            leaks.append({"type": "OCR_UNVERIFIED_PAGE", "count": len(missing),
                          "reason": "redacted page was not re-read"})
        unreadable = sum(1 for p in report if p["status"] == "unreadable")
        if unreadable:
            leaks.append({"type": "OCR_UNVERIFIED_PAGE", "count": unreadable,
                          "reason": "redacted page shows text that verification could not read"})
        partial = sum(p.get("unexplained_regions", 0) for p in report if p["status"] == "read")
        if partial:
            leaks.append({"type": "OCR_UNVERIFIED_REGION", "count": partial,
                          "reason": "text-like region on a redacted page was not read by any verification view"})
        # F3 visual PII: the verification pass ran the same detectors on the redacted output.
        for field, kind, reason in (("faces", "FACE", "face still detectable in the redacted output"),
                                    ("signatures", "SIGNATURE", "signature still detectable in the redacted output"),
                                    ("unreadable_codes", "UNREADABLE_CODE",
                                     "a QR code or barcode that could not be decoded survived")):
            found = sum(int(p.get(field, 0)) for p in report)
            if found:
                leaks.append({"type": kind, "count": found, "reason": reason})

        ocr_text = "\n".join(s.text for s in ocr_segs if s.text.strip())
        if not ocr_text:
            return leaks, False, set()      # every page accounted for above: blank or blocked
        _t0 = time.perf_counter()
        result = self._detect(ocr_text)
        if result.blocked:
            failed = {"type": "VERIFY_ERROR", "reason": "critical detector failed while verifying OCR pages"}
            return leaks + [failed], False, set()
        uncovered = set(result.uncovered_labels)
        if result.degraded and self._strict:
            leaks.append({"type": "VERIFY_DEGRADED", "labels": sorted(uncovered),
                          "reason": "detector coverage incomplete while verifying OCR pages (strict mode)"})
        leaks += [{"type": "OCR_RESIDUAL", "label": m.label, "reason": f"{m.label} still readable on a redacted page"}
                  for m in result.merged if m.action != Action.KEEP]
        runs = guarded_digit_runs_in_text(ocr_text)
        if runs:
            leaks.append({"type": "OCR_DIGIT_RUN", "count": runs,
                          "reason": "long digit run still readable on a redacted page"})
        _log_timing("file.verify_ocr", _t0, chars=len(ocr_text), leak_count=len(leaks), degraded=result.degraded)
        return leaks, bool(result.degraded), uncovered

    @staticmethod
    def _fail(ftype: str, error: str, *, blockers=None, warnings=None, degraded=False, uncovered=()) -> dict:
        return {"success": False, "input_type": ftype, "output_path": None, "replacements_made": 0,
                "leaks": [], "blockers": blockers or [], "warnings": warnings or [], "degraded": degraded,
                "uncovered_labels": sorted(uncovered), "error": error}
