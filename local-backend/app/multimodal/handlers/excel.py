"""Excel (.xlsx) via openpyxl: every string cell, formula text, comment, hyperlink, sheet
header/footer and workbook property; hidden sheets included.

Known limit (stated, not hidden): openpyxl drops charts, pivot tables and external links when it
saves. That removes their cached data too, so it never leaks, but the output is a cleaned copy
and `charts_images_pivots_dropped` is reported. Editing the OOXML directly would preserve them
and is the next improvement for this handler.

Pictures depend on the environment: openpyxl drops them only when Pillow is NOT installed. With
Pillow (part of the OCR extra) it loads and re-writes them, so they reach the output: before F3
they went out uninspected under the `images_not_inspected` warning (DLP_IMAGE_POLICY decides).
With DLP_OCR_ENABLED on, every picture openpyxl loads goes through the F3 raster path (OCR,
faces, signatures, codes) and is redacted before the workbook is saved.
Sheet NAMES can't be changed without breaking formulas: sensitive data in a name blocks the file.
"""
from __future__ import annotations

import zipfile

from openpyxl import load_workbook
from openpyxl.comments import Comment

from app.multimodal.ocr import ocr_enabled
from app.multimodal.ooxml import package_blockers
from dlp_core.segments import Segment, SegmentMaskResult

from .base import Extraction

_HF = ("oddHeader", "oddFooter", "evenHeader", "evenFooter", "firstHeader", "firstFooter")
_PROPS = ("creator", "lastModifiedBy", "title", "subject", "description", "keywords", "category")


def _package(path: str) -> tuple[list[str], list[str], bool]:
    blockers, warnings, media = [], [], False
    try:
        with zipfile.ZipFile(path) as z:
            names = [n.lower() for n in z.namelist()]
    except zipfile.BadZipFile as exc:
        raise ValueError("not_a_valid_xlsx") from exc
    if any(n.startswith("xl/embeddings/") or n.endswith("vbaproject.bin") for n in names):
        blockers.append("embedded_objects_or_macros")
    if any(n.startswith(("xl/media/",)) for n in names):
        media = True
        warnings.append("images_not_inspected")
    if any(n.startswith(("xl/charts/", "xl/drawings/", "xl/pivot", "xl/externallinks/")) for n in names):
        warnings.append("charts_images_pivots_dropped")
    return blockers, warnings, media


def _num_text(v) -> str | None:
    """Numeric cell -> the text a person would read (so a card/phone stored as a number is scanned)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e18 else repr(v)
    return str(v)


def _headers(ws) -> dict[int, str]:
    """column index -> header text, when the first non-empty row looks like a header row
    (two or more cells, all text). Used only as read-only scan context ("Phone: <value>")."""
    first = None
    for row in ws.iter_rows(min_row=ws.min_row, max_row=min(ws.max_row, ws.min_row + 20)):
        cells = [c for c in row if c.value not in (None, "")]
        if cells:
            first = cells
            break
    if not first or len(first) < 2 or not all(isinstance(c.value, str) for c in first):
        return {}
    hdr_row = first[0].row
    return {c.column: c.value.strip()[:80] for c in first if c.value.strip()} | {-1: hdr_row}


def _pictures(wb) -> list[tuple[str, bytes]]:
    """(pid, bytes) for every picture openpyxl loaded, in a stable order (sheet, index)."""
    items = []
    for si, ws in enumerate(wb.worksheets):
        for ii, img in enumerate(getattr(ws, "_images", []) or []):
            try:
                items.append((f"xl/{si}/{ii}", img._data()))
            except Exception:  # noqa: BLE001
                items.append((f"xl/{si}/{ii}", b""))
    return items


class ExcelHandler:
    file_type = "excel"

    def __init__(self) -> None:
        self._inspected: set[str] = set()      # pictures this file's masking pass inspected (F3)

    def extract(self, path: str) -> Extraction:
        ext = self._extract_text(path)
        if ext.uninspected and ocr_enabled():
            from app.multimodal.ooxml_images import scan_pictures
            wb = load_workbook(path, keep_links=False)
            try:
                items = _pictures(wb)
            finally:
                wb.close()
            if items:                    # nothing loaded (no Pillow): pictures are dropped on save
                media = scan_pictures(items, verify=False)
                self._inspected = set(media.raster)
                ext.segments.extend(media.segments)
                ext.warnings = [w for w in ext.warnings if w != "images_not_inspected"] + media.warnings
                ext.uninspected = not media.all_inspected
                ext.state = {"media": media}
        return ext

    def extract_for_verify(self, path: str) -> Extraction:
        ext = self._extract_text(path)
        if self._inspected and ocr_enabled():
            from app.multimodal.ooxml_images import scan_pictures
            wb = load_workbook(path, keep_links=False)
            try:
                items = _pictures(wb)
            finally:
                wb.close()
            media = scan_pictures(items, verify=True, only=self._inspected)
            ext.segments.extend(media.segments)
            ext.blockers = sorted(set(ext.blockers) | set(media.blockers))
            ext.state = {"ocr_scanned_pages": sorted(self._inspected), "ocr_verification": media.verification}
        return ext

    def _extract_text(self, path: str) -> Extraction:
        blockers, warnings, media = _package(path)
        more_b, more_w = package_blockers(path, "excel")
        blockers = sorted(set(blockers) | set(more_b))
        warnings = warnings + more_w
        try:
            wb = load_workbook(path, keep_links=False)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("cannot_open_xlsx") from exc
        segs: list[Segment] = []
        for si, ws in enumerate(wb.worksheets):
            segs.append(Segment(("title", si), ws.title))
            hdr = _headers(ws)
            hdr_row = hdr.pop(-1, None)
            for cell in list(ws._cells.values()):
                v = cell.value
                ctx = f"{hdr[cell.column]}: " if hdr.get(cell.column) and cell.row != hdr_row else ""
                if isinstance(v, str) and v:
                    segs.append(Segment(("c", si, cell.coordinate), v, ctx))
                else:
                    nt = _num_text(v)
                    if nt is not None:
                        segs.append(Segment(("c", si, cell.coordinate), nt, ctx))
                if cell.comment is not None and cell.comment.text:
                    segs.append(Segment(("cm", si, cell.coordinate), cell.comment.text))
                hl = cell.hyperlink
                if hl is not None:
                    for attr in ("target", "location", "tooltip", "display"):
                        val = getattr(hl, attr, None)
                        if isinstance(val, str) and val:
                            segs.append(Segment(("hl", si, cell.coordinate, attr), val))
            for name in _HF:
                hf = getattr(ws, name, None)
                for part in ("left", "center", "right"):
                    txt = getattr(getattr(hf, part, None), "text", None) if hf is not None else None
                    if txt:
                        segs.append(Segment(("hf", si, name, part), txt))
        wb.close()
        return Extraction(segs, blockers, warnings, uninspected=media)

    def write(self, src: str, extraction: Extraction, result: SegmentMaskResult, out: str) -> list[str]:
        wb = load_workbook(src, keep_links=False)
        post: list[str] = []
        edited = {k for k, e in result.edits.items() if e}
        for si, ws in enumerate(wb.worksheets):
            if ("title", si) in edited:
                post.append("sheet_name_contains_sensitive_data")
            for cell in list(ws._cells.values()):
                k = ("c", si, cell.coordinate)
                if k in edited:
                    cell.value = result.masked[k]
                k = ("cm", si, cell.coordinate)
                if k in edited:
                    cell.comment = Comment(result.masked[k], "user")
                elif cell.comment is not None and cell.comment.author:
                    cell.comment = Comment(cell.comment.text, "user")        # author names are PII too
                if cell.hyperlink is not None:
                    for attr in ("target", "location", "tooltip", "display"):
                        k = ("hl", si, cell.coordinate, attr)  # type: ignore[assignment]
                        if k in edited:
                            setattr(cell.hyperlink, attr, result.masked[k])
            for name in _HF:
                hf = getattr(ws, name, None)
                for part in ("left", "center", "right"):
                    k = ("hf", si, name, part)  # type: ignore[assignment]
                    if k in edited:
                        setattr(getattr(hf, part), "text", result.masked[k])
        media = (extraction.state or {}).get("media") if isinstance(extraction.state, dict) else None
        if media is not None and media.raster:
            from io import BytesIO

            from app.multimodal.ocr.raster import raster_boxes
            from app.multimodal.ocr.redact import UnmappableEdit
            from app.multimodal.raster_image import paint_image
            for si, ws in enumerate(wb.worksheets):
                for ii, img in enumerate(getattr(ws, "_images", []) or []):
                    pid = f"xl/{si}/{ii}"
                    page = media.raster.get(pid)
                    if page is None:
                        continue
                    try:
                        boxes = raster_boxes(page, result, pid)
                    except UnmappableEdit:
                        post.append("ocr_edit_unmappable")
                        continue
                    if boxes:
                        img.ref = BytesIO(paint_image(img._data(), page, boxes))
        for attr in _PROPS:
            try:
                setattr(wb.properties, attr, None)
            except Exception:  # noqa: BLE001
                pass
        if not post:
            wb.save(out)
        wb.close()
        return sorted(set(post))
