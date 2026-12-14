"""PDF via PyMuPDF: CHARACTER-level masking.

Each page's text is rebuilt from per-character boxes, so detection offsets map exactly to
glyph rectangles. Only the characters inside a detected span are redacted (the underlying text
is removed, not just covered) and the replacement is drawn at that spot. A value like
"123" in "12345", or "John" in "Johnson", is never touched.

Fails closed on what can't be inspected: no extractable text at all, scanned/image-only pages,
encryption, embedded files, annotations or form fields that carry text. Images are not OCR'd:
warned. Metadata (Info + XMP), link targets and bookmarks are scanned/scrubbed.

Scanned pages with DLP_OCR_ENABLED on (F3)
-------------------------------------------
A page is "scanned" when it has images and either almost no text or images covering at least
half of it (scanner output often carries an invisible OCR text layer over the image). Such a
page is rendered at OCR_DPI, OCR'd, and masked through the same SegmentMasker as text pages
(segment key ("ocr", page)). On write the page is REPLACED by a new page holding only the
redacted raster: no text layer, no original image object, no links, no thumbnail survives.
Words the engine could not read confidently, and every long digit run (the digit guard, see
ocr/redact.py), are blacked out too; a page with too many unreadable words, or with no
readable text at all, is rejected. Flag off: the behaviour above is unchanged.
"""
from __future__ import annotations

import hashlib
import io
import math
import unicodedata
from dataclasses import dataclass

import pymupdf

from dlp_core.segments import Segment, SegmentMaskResult

from .. import ocr as ocr_cfg
from ..ocr import OcrUnavailable, ocr_enabled
from .base import Extraction

_MIN_PAGE_TEXT_WITH_IMAGES = 20
#: With OCR on, a page whose images cover at least this share of it is treated as scanned.
_SCANNED_IMAGE_COVERAGE = 0.5


@dataclass(frozen=True)
class RasterPage:
    """What extract() learned about one scanned page; write() redraws from it."""
    dpi: int
    ocr: "object"              # OcrPage
    forced_boxes: tuple        # unreadable words + digit-guard runs: always blacked out
    digest: str                # sha256 of the rendered pixels: the page must not change before write


def _image_coverage(page: "pymupdf.Page") -> float:
    area = abs(page.rect)
    if area <= 0:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        r = pymupdf.Rect(info.get("bbox", (0, 0, 0, 0))) & page.rect
        covered += abs(r) if not r.is_empty else 0.0
    return min(1.0, covered / area)


def _raster_dpi(page: "pymupdf.Page") -> int:
    """OCR_DPI, lowered for oversized pages so the render stays under OCR_MAX_PIXELS."""
    w_in, h_in = page.rect.width / 72.0, page.rect.height / 72.0
    if w_in <= 0 or h_in <= 0:
        return 0
    return int(min(ocr_cfg.OCR_DPI, math.sqrt(ocr_cfg.OCR_MAX_PIXELS / (w_in * h_in))))


def _render(page: "pymupdf.Page", dpi: int):
    """RGB uint8 array + digest. Kept in memory only: unredacted pixels never touch disk here."""
    import numpy as np
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=True)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    return arr, hashlib.sha256(pix.samples).hexdigest()


def _page_model(page: "pymupdf.Page"):
    """Returns (text, boxes) where boxes[i] describes text[i] or None for synthetic newlines."""
    raw = page.get_text("rawdict")
    text: list[str] = []
    boxes: list = []
    line_no = 0
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_no += 1
            for sp in line.get("spans", []):
                info = (sp.get("font", ""), float(sp.get("size", 11)), int(sp.get("color", 0)))
                for ch in sp.get("chars", []):
                    c = ch.get("c", "")
                    for _ in c:
                        text.append(_)
                        boxes.append((pymupdf.Rect(ch["bbox"]), info, tuple(ch.get("origin", (0, 0))), line_no))
            text.append("\n")
            boxes.append(None)
    return "".join(text), boxes


def _font_for(name: str) -> str:
    n = name.lower()
    bold = "bold" in n or "black" in n or "heavy" in n
    if "courier" in n or "mono" in n or "consol" in n:
        return "cobo" if bold else "cour"
    if "times" in n or "serif" in n or "georgia" in n or "garamond" in n:
        return "tibo" if bold else "tiro"
    return "hebo" if bold else "helv"


def _latin(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("latin-1", "ignore").decode("latin-1")


class PdfHandler:
    file_type = "pdf"

    def extract(self, path: str) -> Extraction:
        return self._extract(path, verify=False)

    def extract_for_verify(self, path: str) -> Extraction:
        """Re-read a MASKED output for the pipeline's verification step. Scanned pages are
        OCR'd again with every verification view (see ocr.get_verify_engines); confidence
        does not reject here, the point is only to find text that survived."""
        return self._extract(path, verify=True)

    def _extract(self, path: str, *, verify: bool) -> Extraction:
        try:
            doc = pymupdf.open(path)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("cannot_open_pdf") from exc
        use_ocr = ocr_enabled()
        blockers: list[str] = []
        warnings: list[str] = []
        segs: list[Segment] = []
        scanned: list[int] = []
        raster: dict[int, RasterPage] = {}
        uninspected = False
        try:
            if doc.needs_pass or doc.is_encrypted:
                return Extraction([], ["encrypted_pdf"], [], True)
            if doc.embfile_count() > 0:
                blockers.append("embedded_files_present")
            total = 0
            for i, page in enumerate(doc.pages()):
                text, _ = _page_model(page)
                has_images = bool(page.get_images(full=True))
                for annot in page.annots() or []:
                    info = annot.info or {}
                    if (info.get("content") or "").strip() or (info.get("title") or "").strip():
                        blockers.append("annotations_with_text")
                        break
                for w in page.widgets() or []:
                    if str(w.field_value or "").strip():
                        blockers.append("form_fields_with_values")
                        break
                if use_ocr and has_images and (len(text.strip()) < _MIN_PAGE_TEXT_WITH_IMAGES
                                               or _image_coverage(page) >= _SCANNED_IMAGE_COVERAGE):
                    scanned.append(i)       # OCR'd below; its text layer and links are not sent
                    continue
                total += len(text.strip())
                if has_images:
                    uninspected = True
                    if len(text.strip()) < _MIN_PAGE_TEXT_WITH_IMAGES:
                        blockers.append("scanned_or_image_only_page")
                segs.append(Segment(("page", i), text))
                for j, link in enumerate(page.get_links()):
                    uri = link.get("uri")
                    if uri:
                        segs.append(Segment(("link", i, j), uri))
            if scanned:
                total += self._ocr_pages(doc, scanned, segs, raster, blockers, verify=verify)
                if not verify:
                    warnings += ["ocr_applied", "visual_pii_not_inspected"]
            if total == 0 and not raster:
                blockers.append("no_extractable_text")
            if uninspected:
                warnings.append("images_not_inspected")
            for j, (_, title, _) in enumerate(doc.get_toc(simple=True)):
                segs.append(Segment(("toc", j), title))
        finally:
            doc.close()
        return Extraction(segs, sorted(set(blockers)), warnings, uninspected, state={"raster": raster})

    @staticmethod
    def _ocr_pages(doc, pages: list[int], segs: list, raster: dict, blockers: list, *, verify: bool) -> int:
        """OCR the scanned pages. Returns the number of characters read. Any failure adds a
        blocker: a scanned page is never passed through unread."""
        from app.multimodal.ocr.redact import OcrPage

        if len(pages) > ocr_cfg.OCR_MAX_PAGES:
            blockers.append("ocr_too_many_pages")
            return 0
        try:
            engines = ocr_cfg.get_verify_engines() if verify else [ocr_cfg.get_engine()]
        except OcrUnavailable:
            blockers += ["scanned_or_image_only_page", "ocr_unavailable"]
            return 0
        chars = 0
        for i in pages:
            page = doc[i]
            dpi = _raster_dpi(page)
            if dpi < ocr_cfg.OCR_MIN_DPI:
                blockers.append("ocr_page_too_large")
                continue
            arr, digest = _render(page, dpi)
            h, w = arr.shape[:2]
            for view, engine in enumerate(engines):
                key = ("ocr", i) if view == 0 else ("ocr", i, view)
                op = OcrPage.from_words(key, engine.recognize(arr), w, h)
                chars += len(op.text)
                segs.append(op.segment())
                if view == 0 and not verify:
                    conf = op.confidence()
                    if not conf.ok:
                        blockers.append(conf.reason)
                    raster[i] = RasterPage(dpi, op, conf.low_boxes + tuple(op.digit_guard_boxes()), digest)
                elif view == 0:
                    raster[i] = RasterPage(dpi, op, (), digest)
        return chars

    def write(self, src: str, extraction: Extraction, result: SegmentMaskResult, out: str) -> list[str]:
        from app.multimodal.ocr.redact import UnmappableEdit

        doc = pymupdf.open(src)
        original = {s.key: s.text for s in extraction.segments}
        raster: dict[int, RasterPage] = (extraction.state or {}).get("raster", {})
        try:
            for i, page in enumerate(doc.pages()):
                if i in raster:
                    continue                     # replaced wholesale below
                for j, link in enumerate(page.get_links()):
                    if result.edits.get(("link", i, j)):
                        page.delete_link(link)           # a link target that holds sensitive data is removed
                edits = result.edits.get(("page", i), ())
                if edits:
                    self._mask_page(page, original[("page", i)], edits)
            toc = doc.get_toc(simple=True)
            masked_toc = [[lvl, result.masked.get(("toc", j), title), pg] for j, (lvl, title, pg) in enumerate(toc)]
            try:
                for i, rp in sorted(raster.items()):
                    self._replace_with_raster(doc, i, rp, result.edits.get(("ocr", i), ()))
            except UnmappableEdit:
                return ["ocr_edit_unmappable"]
            if raster or any(result.edits.get(("toc", j)) for j in range(len(toc))):
                doc.set_toc(masked_toc)
            doc.set_metadata({})
            try:
                doc.del_xml_metadata()
            except Exception:  # noqa: BLE001
                pass
            doc.save(out, garbage=4, deflate=True, clean=True)
        finally:
            doc.close()
        return []

    @staticmethod
    def _replace_with_raster(doc, i: int, rp: RasterPage, edits) -> None:
        """Swap page i for a new page that holds only the redacted render of it."""
        from PIL import Image

        from app.multimodal.ocr.redact import paint_boxes

        page = doc[i]
        rect = page.rect
        arr, digest = _render(page, rp.dpi)
        if digest != rp.digest:
            raise RuntimeError("page_changed_between_scan_and_write")
        boxes = rp.ocr.boxes_for(edits) + list(rp.forced_boxes)   # UnmappableEdit propagates
        img = paint_boxes(Image.fromarray(arr), boxes)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        new = doc.new_page(i, width=rect.width, height=rect.height)   # inserted before the original
        new.insert_image(new.rect, stream=buf.getvalue())
        doc.delete_page(i + 1)                                         # the original, with all it carried

    @staticmethod
    def _mask_page(page: "pymupdf.Page", expected_text: str, edits) -> None:
        text, boxes = _page_model(page)
        if text != expected_text:
            raise RuntimeError("page_changed_between_scan_and_write")
        plan = []
        for e in edits:
            by_line: dict[int, list] = {}
            for idx in range(e.start, e.end):
                b = boxes[idx]
                if b is not None:
                    by_line.setdefault(b[3], []).append(b)
            if not by_line:
                continue
            first = by_line[min(by_line)]
            rects = [pymupdf.Rect(min(c[0].x0 for c in cs), min(c[0].y0 for c in cs),
                                  max(c[0].x1 for c in cs), max(c[0].y1 for c in cs)) for cs in by_line.values()]
            plan.append((rects, first[0], e.replacement))
        for rects, *_ in plan:
            for r in rects:        # inset: touching neighbours must not be swept into the redaction
                page.add_redact_annot(pymupdf.Rect(r.x0 + 0.2, r.y0 + 0.4, r.x1 - 0.2, r.y1 - 0.4), fill=(1, 1, 1))
        try:
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)  # type: ignore[attr-defined]
        except TypeError:
            page.apply_redactions()
        for rects, head, repl in plan:
            (font, size, color), origin = head[1], head[2]
            fontname = _font_for(font)
            rgb = (((color >> 16) & 255) / 255, ((color >> 8) & 255) / 255, (color & 255) / 255)
            s = _latin(repl)
            width = rects[0].width
            need = pymupdf.get_text_length(s, fontname=fontname, fontsize=size)
            if need > width > 0:
                size = max(5.0, size * width / need)
            page.insert_text((rects[0].x0, origin[1]), s, fontname=fontname, fontsize=size, color=rgb, overlay=True)
