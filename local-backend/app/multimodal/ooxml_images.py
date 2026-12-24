"""Pictures inside .docx packages through the F3 raster path (ocr/raster.py via raster_image).

Each PNG/JPEG/WebP picture part is scanned like a standalone image. Its OCR text and decoded
code payloads become segments keyed by the part name (``("ocr", name)``, ``("code", name, j)``);
after the document is saved, the parts that need it are replaced by their redacted versions.

A picture that cannot be inspected (vector formats such as EMF/WMF/SVG, GIF/TIFF, no OCR engine,
no visual detector, low OCR confidence or coverage, a timeout) is left exactly as before F3: the
document keeps `images_not_inspected` and DLP_IMAGE_POLICY decides whether it may be sent.

Verification re-reads only the pictures this file actually inspected and redacted (the handler
passes their names): an uninspected picture stays under the policy, as before.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field

from dlp_core.segments import Segment, SegmentMaskResult

from app.multimodal.ocr.raster import RasterPage, raster_boxes
from app.multimodal.raster_image import paint_image, scan_image
from app.multimodal.visual.imageio import sniff_format

MAX_MEDIA_BYTES = 50_000_000


@dataclass
class MediaState:
    raster: dict[str, RasterPage] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)          # verification pass only
    verification: list[dict] = field(default_factory=list)

    @property
    def all_inspected(self) -> bool:
        return not self.skipped

    def __repr__(self) -> str:  # never expose text
        return f"MediaState(inspected={len(self.raster)}, skipped={len(self.skipped)})"


def media_names(z: zipfile.ZipFile, folder: str) -> list[str]:
    return sorted(n for n in z.namelist() if n.lower().startswith(folder) and not n.endswith("/"))


def scan_pictures(items, *, verify: bool, only=None) -> MediaState:
    """`items`: (pid, bytes) pairs. Masking pass: a picture with any blocker is skipped
    (uninspected). Verification pass (`only` = the pids masking inspected): blockers count."""
    state = MediaState()
    for pid, data in items:
        if verify and only is not None and pid not in only:
            continue
        if len(data) > MAX_MEDIA_BYTES or sniff_format(data) is None:
            state.skipped.append(pid)
            continue
        try:
            scan = scan_image(data, pid, verify=verify)
        except (ValueError, ImportError):
            state.skipped.append(pid)                            # unreadable/oversized, or no OpenCV
            continue
        if scan.blockers and not verify:
            state.skipped.append(pid)
            continue
        state.blockers += scan.blockers
        state.segments += scan.segs
        state.verification += scan.verification
        state.warnings += [w for w in scan.warnings if w != "ocr_blank_page"]
        if scan.page is not None:
            state.raster[pid] = scan.page
    if state.skipped and not verify:
        state.warnings.append("images_not_inspected")
    if state.raster and not verify:
        state.warnings.append("ocr_applied")
    state.warnings = list(dict.fromkeys(state.warnings))
    return state


def inspect_media(path: str, folder: str, *, verify: bool = False, only=None) -> MediaState:
    with zipfile.ZipFile(path) as z:
        items = [(name, z.read(name)) for name in media_names(z, folder)
                 if z.getinfo(name).file_size <= MAX_MEDIA_BYTES]
    return scan_pictures(items, verify=verify, only=only)


def rewrite_media(src: str, out: str, state: MediaState, result: SegmentMaskResult) -> list[str]:
    """Replace picture parts in the saved package `out` with redacted versions from `src`.
    Returns post-write blockers (an unmappable span)."""
    from app.multimodal.ocr.redact import UnmappableEdit

    replacements: dict[str, bytes] = {}
    with zipfile.ZipFile(src) as z:
        for name, page in state.raster.items():
            try:
                boxes = raster_boxes(page, result, name)
            except UnmappableEdit:
                return ["ocr_edit_unmappable"]
            if boxes:
                replacements[name] = paint_image(z.read(name), page, boxes)
    if not replacements:
        return []
    with zipfile.ZipFile(out) as zin:
        if set(replacements) - set(zin.namelist()):
            # The writer renamed or dropped a picture we must redact: never ship the original.
            raise RuntimeError("media_part_missing_after_save")
        fd, tmp = tempfile.mkstemp(suffix=".zip", dir=os.path.dirname(os.path.abspath(out)))
        os.close(fd)
        try:
            with zipfile.ZipFile(tmp, "w") as zout:
                for info in zin.infolist():
                    data = replacements.get(info.filename)
                    zout.writestr(info, data if data is not None else zin.read(info.filename))
        except Exception:
            os.unlink(tmp)
            raise
    shutil.move(tmp, out)
    return []


__all__ = ["MediaState", "inspect_media", "media_names", "rewrite_media", "scan_pictures"]
