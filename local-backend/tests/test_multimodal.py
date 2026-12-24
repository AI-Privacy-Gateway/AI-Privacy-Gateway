"""File-path tests: offset-based masking in text, Word, Excel and PDF, plus fail-closed cases.

Detection here is Tier 1 plus a tiny word-bounded name detector (John/Jane), so the tests
don't need a model and still exercise the FAKER path (names) next to the REDACT path.
"""
import itertools
import re
import struct
import zipfile
import zlib

import docx
import openpyxl
import pymupdf
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl.comments import Comment

from app.multimodal.pipeline import MultimodalPipeline
from dlp_core import DetectionPipeline, DetectorSpec, FernetSealer, InMemoryVault, OffsetMasker, Span
from dlp_core.residual_scanner import scan as residual
from dlp_core.tier1 import Tier1Engine


class Names:
    name, labels = "names", frozenset({"PERSON"})

    def scan(self, text):
        return [Span(m.start(), m.end(), "PERSON", 0.9, "names") for m in re.finditer(r"\b(?:John|Jane)\b", text)]


def make_pipeline(**kw):
    pipe = DetectionPipeline([DetectorSpec(Tier1Engine(), critical=True), DetectorSpec(Names())])
    c = itertools.count(1)
    masker = OffsetMasker(InMemoryVault(FernetSealer()), lambda l, r: f"Zed{next(c)}x")
    return MultimodalPipeline(lambda t: pipe.run(t), masker, residual, **kw)


def run(tmp_path, name, writer, **kw):
    src, out = tmp_path / name, tmp_path / ("m_" + name)
    writer(src)
    return make_pipeline(**kw).process(str(src), str(out), "c"), out


def png_bytes():
    raw = b"\x00\xff\xff\xff"
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# ------------------------------------------------------------------ text
def test_text_short_values_and_substrings_untouched(tmp_path):
    body = "John met Johnson. cvv 123, order 12345, ticket 1234, build 1.2.3.\n"
    res, out = run(tmp_path, "a.txt", lambda p: p.write_text(body))
    assert res["success"], res
    assert out.read_text() == "Zed1x met Johnson. cvv [REDACTED:CVV], order 12345, ticket 1234, build 1.2.3.\n"


@pytest.mark.parametrize("enc,bom", [("utf-8-sig", True), ("utf-16", True), ("cp1252", False)])
def test_text_encoding_and_line_endings_preserved(tmp_path, enc, bom):
    body = "Café mail a@b.com\r\nsecond line é\r\n"
    res, out = run(tmp_path, "b.txt", lambda p: p.write_bytes(body.encode(enc)))
    assert res["success"], res
    raw = out.read_bytes()
    assert raw.decode(enc) == "Café mail [REDACTED:EMAIL]\r\nsecond line é\r\n".replace("[REDACTED:EMAIL]", raw.decode(enc).split("mail ")[1].split("\r")[0])
    assert b"a@b.com" not in raw and b"\r\n" in raw or enc == "utf-16"


def test_clean_text_unchanged(tmp_path):
    res, out = run(tmp_path, "c.txt", lambda p: p.write_bytes(b"Just a normal sentence."))
    assert res["success"] and res["replacements_made"] == 0 and out.read_bytes() == b"Just a normal sentence."


# ------------------------------------------------------------------ word
def _word(path):
    d = docx.Document()
    d.core_properties.author = "Jane Roe"
    p = d.add_paragraph()
    r1 = p.add_run("Contact: Jo"); r1.bold = True
    p.add_run("hn at john.")
    r3 = p.add_run("doe@example.com now"); r3.italic = True
    d.add_paragraph("Johnson and cvv 123, order 12345.")
    t = d.add_table(rows=1, cols=1)
    t.cell(0, 0).text = "card 4242 4242 4242 4242"
    d.sections[0].header.paragraphs[0].text = "Header for Jane"
    para = d.add_paragraph("Link: ")
    rid = d.part.relate_to("mailto:john@example.com", RT.HYPERLINK, is_external=True)
    h = OxmlElement("w:hyperlink"); h.set(qn("r:id"), rid)
    r = OxmlElement("w:r"); tx = OxmlElement("w:t"); tx.text = "john@example.com"; r.append(tx); h.append(r)
    para._p.append(h)
    d.save(path)


def test_word_masks_across_runs_keeps_formatting_and_untouched_text(tmp_path):
    res, out = run(tmp_path, "a.docx", _word)
    assert res["success"], res
    d = docx.Document(str(out))
    p0 = d.paragraphs[0]
    assert p0.text == "Contact: Zed1x at Zed2x now" or "Contact: Zed1x at" in p0.text
    assert "john.doe@example.com" not in p0.text and "example.com" not in p0.text
    assert p0.runs[0].bold is True and p0.runs[-1].italic is True            # formatting survives
    assert d.paragraphs[1].text == "Johnson and cvv [REDACTED:CVV], order 12345."
    assert "4242" not in d.tables[0].cell(0, 0).text
    assert "Jane" not in d.sections[0].header.paragraphs[0].text
    assert d.core_properties.author == ""


def test_word_hyperlink_target_and_text_masked(tmp_path):
    res, out = run(tmp_path, "a.docx", _word)
    with zipfile.ZipFile(out) as z:
        blob = b"".join(z.read(n) for n in z.namelist() if n.endswith((".xml", ".rels")))
    assert b"john@example.com" not in blob and b"mailto:john" not in blob


def test_word_tracked_deletion_and_comments_block(tmp_path):
    def w(path):
        d = docx.Document(); d.add_paragraph("clean text"); d.save(path)
        with zipfile.ZipFile(path) as z:
            items = {n: z.read(n) for n in z.namelist()}
        items["word/document.xml"] = items["word/document.xml"].replace(
            b"</w:body>", b'<w:p><w:del w:id="1" w:author="a" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>secret 4242 4242 4242 4242</w:delText></w:r></w:del></w:p></w:body>')
        with zipfile.ZipFile(path, "w") as z:
            for n, b in items.items():
                z.writestr(n, b)
    res, out = run(tmp_path, "t.docx", w)
    assert not res["success"] and "tracked_deletions_present" in res["blockers"] and not out.exists()


def test_word_image_only_blocks_but_image_plus_text_warns(tmp_path):
    def img_only(path):
        d = docx.Document(); png = path.with_suffix(".png"); png.write_bytes(png_bytes()); d.add_picture(str(png)); d.save(path)
    res, out = run(tmp_path, "i.docx", img_only)
    assert not res["success"] and "no_extractable_text" in res["blockers"]

    def mixed(path):
        d = docx.Document(); d.add_paragraph("hello there"); png = path.with_suffix(".png"); png.write_bytes(png_bytes())
        d.add_picture(str(png)); d.save(path)
    res, _ = run(tmp_path, "m.docx", mixed)
    assert res["success"] and "images_not_inspected" in res["warnings"]


def test_corrupt_docx_fails_closed(tmp_path):
    res, out = run(tmp_path, "bad.docx", lambda p: p.write_bytes(b"not a docx"))
    assert not res["success"] and not out.exists()


# ------------------------------------------------------------------ excel
def _xlsx(path):
    wb = openpyxl.Workbook(); ws = wb.active
    ws["A1"] = "mail john@example.com"; ws["A2"] = 42; ws["A3"] = "=A2*2"; ws["A4"] = '="a@b.com"'
    ws["B1"] = "John and Johnson"; ws["C1"] = "cvv 123 / 12345"; ws["D1"] = 123
    ws["E1"] = "note"; ws["E1"].comment = Comment("ping Jane at x@y.org", "Jane Roe")
    wb.properties.creator = "Jane Roe"
    wb.create_sheet("hidden").sheet_state = "hidden"; wb["hidden"]["A1"] = "4242 4242 4242 4242"
    wb.save(path)


def test_excel_masks_strings_formulas_comments_hidden_sheets_keeps_numbers(tmp_path):
    res, out = run(tmp_path, "a.xlsx", _xlsx)
    assert res["success"], res
    ws = openpyxl.load_workbook(out)["Sheet"]
    assert "john@example.com" not in ws["A1"].value
    assert ws["A2"].value == 42 and ws["A3"].value == "=A2*2" and ws["D1"].value == 123
    assert "a@b.com" not in ws["A4"].value and ws["A4"].value.startswith('="') and ws["A4"].value.endswith('"')
    assert ws["B1"].value.endswith("and Johnson") and ws["C1"].value == "cvv [REDACTED:CVV] / 12345"
    assert "Jane" not in ws["E1"].comment.text and ws["E1"].comment.author == "user"
    wb = openpyxl.load_workbook(out)
    assert "4242" not in wb["hidden"]["A1"].value and wb.properties.creator != "Jane Roe"


def test_excel_sheet_name_with_sensitive_data_blocks(tmp_path):
    def w(path):
        wb = openpyxl.Workbook(); wb.active.title = "mail a@b.com"; wb.active["A1"] = "x"; wb.save(path)
    res, out = run(tmp_path, "n.xlsx", w)
    assert not res["success"] and "sheet_name_contains_sensitive_data" in res["blockers"] and not out.exists()


# ------------------------------------------------------------------ pdf
def _pdf(path):
    doc = pymupdf.open(); page = doc.new_page()
    page.insert_text((72, 100), "Contact Jane at jane@corp.com. John said Johnson is not PII.", fontsize=11)
    page.insert_text((72, 130), "Order 12345 cvv 123 done.", fontsize=11)
    doc.set_metadata({"author": "Jane Roe", "title": "Report for John"})
    doc.save(path)


def test_pdf_masks_only_detected_characters_and_removes_original_text(tmp_path):
    res, out = run(tmp_path, "a.pdf", _pdf)
    assert res["success"], res
    text = pymupdf.open(out)[0].get_text()
    assert "jane@corp.com" not in text and "Jane" not in text
    assert "Johnson is not PII" in text and "12345" in text
    assert "John said" not in text                                          # standalone John masked
    md = pymupdf.open(out).metadata
    assert not (md.get("author") or md.get("title"))


def test_pdf_scanned_and_empty_block(tmp_path):
    def scan(path):
        doc = pymupdf.open(); pg = doc.new_page(); png = path.with_suffix(".png"); png.write_bytes(png_bytes())
        pg.insert_image(pymupdf.Rect(72, 72, 272, 172), filename=str(png)); doc.save(path)
    res, out = run(tmp_path, "s.pdf", scan)
    assert not res["success"] and "no_extractable_text" in res["blockers"] and not out.exists()

    def blank(path):
        doc = pymupdf.open(); doc.new_page(); doc.save(path)
    res, _ = run(tmp_path, "b.pdf", blank)
    assert not res["success"] and "no_extractable_text" in res["blockers"]


def test_pdf_link_target_with_sensitive_data_is_removed(tmp_path):
    def w(path):
        doc = pymupdf.open(); pg = doc.new_page(); pg.insert_text((72, 100), "click here", fontsize=11)
        pg.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 90, 140, 105), "uri": "mailto:a@b.com"})
        doc.save(path)
    res, out = run(tmp_path, "l.pdf", w)
    assert res["success"] and not any(l.get("uri") for l in pymupdf.open(out)[0].get_links())


# ------------------------------------------------------------------ pipeline-level
def test_strict_mode_blocks_degraded_coverage(tmp_path):
    from dlp_core import UnavailableDetector
    pipe = DetectionPipeline([DetectorSpec(Tier1Engine(), critical=True), DetectorSpec(UnavailableDetector("tier2", ["PERSON"]))])
    masker = OffsetMasker(InMemoryVault(FernetSealer()))
    p = tmp_path / "a.txt"; p.write_text("mail a@b.com")
    ok = MultimodalPipeline(lambda t: pipe.run(t), masker, residual).process(str(p), str(tmp_path / "o1.txt"), "c")
    assert ok["success"] and ok["degraded"] and ok["uncovered_labels"] == ["PERSON"]
    strict = MultimodalPipeline(lambda t: pipe.run(t), masker, residual, strict=True).process(str(p), str(tmp_path / "o2.txt"), "c")
    assert not strict["success"] and strict["error"] == "degraded_coverage_strict_mode" and not (tmp_path / "o2.txt").exists()


def test_critical_detector_failure_blocks_and_leaves_no_output(tmp_path):
    class Boom:
        name, labels = "t1", frozenset({"EMAIL"})
        def scan(self, t): raise RuntimeError
    pipe = DetectionPipeline([DetectorSpec(Boom(), critical=True)])
    p = tmp_path / "a.txt"; p.write_text("mail a@b.com")
    res = MultimodalPipeline(lambda t: pipe.run(t), OffsetMasker(InMemoryVault(FernetSealer())), residual).process(str(p), str(tmp_path / "o.txt"), "c")
    assert not res["success"] and "detection_blocked" in res["error"] and not (tmp_path / "o.txt").exists()


def test_unknown_and_missing_inputs(tmp_path):
    p = tmp_path / "x.bin"; p.write_bytes(b"\x00\x01\x02\x03")
    assert not make_pipeline().process(str(p), str(tmp_path / "o"), "c")["success"]
    assert make_pipeline().process(str(tmp_path / "nope.txt"), None, "c")["error"] == "input_not_found"


def test_same_person_same_fake_across_files_in_one_conversation(tmp_path):
    pl = make_pipeline()
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("John here"); b.write_text("call John")
    pl.process(str(a), str(tmp_path / "ma.txt"), "chat1"); pl.process(str(b), str(tmp_path / "mb.txt"), "chat1")
    assert (tmp_path / "ma.txt").read_text().split()[0] == (tmp_path / "mb.txt").read_text().split()[1]


# ── F3: images (PNG / JPEG / WebP) and visual PII ──────────────────────────────
# Images go through the same raster step as scanned PDF pages (app/multimodal/ocr/raster.py),
# so these tests reuse the PDF tests' PixelEngine: it reads a word only while its box is still
# dark, so painting and verification are exercised for real. Faces come from a pixel-aware fake;
# QR/barcode and signature detection are real OpenCV. Everything here needs the OCR extra
# (Pillow, NumPy, OpenCV) and skips cleanly without it.

try:
    import cv2
    import numpy as np
    from PIL import Image as _PILImage  # noqa: F401
except ImportError:
    cv2 = np = None

needs_ocr_extra = pytest.mark.skipif(cv2 is None, reason="OCR extra not installed: pip install -r requirements-ocr.txt")

if cv2 is not None:
    from app.multimodal import ocr as ocr_mod
    from app.multimodal.handlers.image import ImageHandler
    from app.multimodal.ocr import raster as raster_mod
    from app.multimodal.ocr.redact import REDACTION_FILL
    from app.multimodal.visual import OcrWord, VisualRegion
    from app.multimodal.visual.codes import CodeDetector, CodeRegion
    from app.multimodal.visual.signatures import CueSignatureDetector
    from app.pipeline import engine as gw_engine
    from test_ocr_pdf import FORM, PixelEngine, _scan_png, _scanned_pdf

    class FakeFaces:
        """Reports a face in each box unless it has been painted over."""
        def __init__(self, boxes=()):
            self.boxes = list(boxes)

        def detect_array(self, image, page=0):
            found = []
            for b in self.boxes:
                x0, y0, x1, y1 = (int(v) for v in b)
                if not (np.abs(image[y0:y1, x0:x1].astype(int) - REDACTION_FILL[0]) <= 1).all():
                    found.append(VisualRegion(page, b, "FACE", 0.9, "fake"))
            return found

    class FakeCodes:
        def __init__(self, codes):
            self.codes = codes

        def detect_array(self, image, page=0):
            return list(self.codes)

CARD = (.29, .10, .64, .16)          # the card number's span in FORM, as page fractions
SIZE = (1200, 800)


@pytest.fixture
def image_env(monkeypatch):
    """OCR on with the pixel engine; fake faces (none by default), real codes and signatures."""
    monkeypatch.setattr(ocr_mod, "OCR_ENABLED", True)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    state = {"faces": FakeFaces(), "codes": CodeDetector()}
    monkeypatch.setattr(raster_mod, "visual_detectors", lambda: (state["faces"], state["codes"], CueSignatureDetector()))
    ocr_mod.set_engine(PixelEngine())

    def configure(engine=None, faces=None, codes=None):
        if engine is not None:
            ocr_mod.set_engine(engine)
        if faces is not None:
            state["faces"] = faces
        if codes is not None:
            state["codes"] = codes
    yield configure
    ocr_mod.set_engine(None)


def _png(tmp_path, name="scan.png", data=None):
    p = tmp_path / name
    p.write_bytes(data if data is not None else _scan_png())
    return p


def _px(box, size=SIZE):
    x0, y0, x1, y1 = box
    return int(x0 * size[0]) + 3, int(y0 * size[1]) + 3, int(x1 * size[0]) - 3, int(y1 * size[1]) - 3


def _painted(arr, box):
    x0, y0, x1, y1 = _px(box)
    return (np.abs(arr[y0:y1, x0:x1].astype(int) - REDACTION_FILL[0]) <= 1).all()


def _rgb(path):
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


@needs_ocr_extra
def test_image_card_and_email_are_painted_and_the_output_is_verified(tmp_path, image_env):
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert "ocr_applied" in r["warnings"]
    out = _rgb(tmp_path / "o.png")
    assert _painted(out, CARD) and _painted(out, (.16, .25, .50, .31))            # card, email
    assert not _painted(out, (.05, .40, .15, .46))                                  # "Please" kept


@needs_ocr_extra
def test_image_with_a_blind_verifier_is_not_released(tmp_path, image_env):
    from test_ocr_pdf import BlindEngine
    image_env(engine=PixelEngine())
    ocr_mod.set_engine(PixelEngine(), verify_engines=[BlindEngine()])
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and r["error"] == "residual_leak"
    assert not (tmp_path / "o.png").exists()


@needs_ocr_extra
def test_low_confidence_image_is_rejected_not_masked(tmp_path, image_env):
    image_env(engine=PixelEngine(conf=0.3))
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and "ocr_low_confidence" in r["blockers"]
    assert not (tmp_path / "o.png").exists()


@needs_ocr_extra
def test_no_ocr_engine_blocks_the_image(tmp_path, image_env, monkeypatch):
    def unavailable():
        raise ocr_mod.OcrUnavailable("tesseract_not_installed")
    monkeypatch.setattr(ocr_mod, "get_engine", unavailable)
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and r["blockers"] == ["ocr_unavailable"]


@needs_ocr_extra
def test_missing_visual_detectors_block_a_standalone_image(tmp_path, image_env, monkeypatch):
    def missing():
        raise ImportError("no opencv")
    monkeypatch.setattr(raster_mod, "visual_detectors", missing)
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and "visual_unavailable" in r["blockers"]


@needs_ocr_extra
def test_faces_are_painted_over(tmp_path, image_env):
    face = (900, 500, 1050, 680)
    image_env(faces=FakeFaces([face]))
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert "visual_pii_redacted" in r["warnings"]
    out = _rgb(tmp_path / "o.png")
    assert (np.abs(out[505:675, 905:1045].astype(int) - REDACTION_FILL[0]) <= 1).all()


@needs_ocr_extra
def test_a_face_still_visible_in_the_output_blocks_the_file(tmp_path, image_env, monkeypatch):
    from app.multimodal.handlers import image as image_handler
    image_env(faces=FakeFaces([(900, 500, 1050, 680)]))
    real = image_handler.raster_boxes
    monkeypatch.setattr(image_handler, "raster_boxes",
                        lambda page, result, pid: [b for b in real(page, result, pid) if b[0] < 880])  # forgets the face
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and r["error"] == "residual_leak"
    assert any(leak["type"] == "FACE" for leak in r["leaks"])


def _qr_png(payload):
    img = np.full((SIZE[1], SIZE[0], 3), 250, np.uint8)
    for _, x0, y0, x1, y1 in FORM:
        img[int(y0 * SIZE[1]):int(y1 * SIZE[1]), int(x0 * SIZE[0]):int(x1 * SIZE[0])] = 20
    code = cv2.QRCodeEncoder.create().encode(payload)
    code = cv2.resize(code, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
    code = cv2.copyMakeBorder(code, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=250)
    img[480:480 + code.shape[0], 820:820 + code.shape[1]] = code[..., None]
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


@needs_ocr_extra
def test_qr_payload_with_pii_is_masked_and_the_code_painted(tmp_path, image_env):
    src = _png(tmp_path, data=_qr_png("contact jane.doe@example.com"))
    ext = ImageHandler().extract(str(src))
    assert any(s.key[0] == "code" and "jane.doe" in s.text for s in ext.segments)
    r = make_pipeline().process(str(src), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert CodeDetector().detect_array(cv2.imread(str(tmp_path / "o.png"))) == []


@needs_ocr_extra
def test_qr_without_pii_is_left_readable(tmp_path, image_env):
    r = make_pipeline().process(str(_png(tmp_path, data=_qr_png("https://example.org/menu"))), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert [c.payload for c in CodeDetector().detect_array(cv2.imread(str(tmp_path / "o.png")))] == ["https://example.org/menu"]


@needs_ocr_extra
def test_undecodable_codes_are_always_painted(tmp_path, image_env):
    image_env(codes=FakeCodes([CodeRegion(VisualRegion(0, (850, 500, 1000, 650), "QR_CODE", 1.0, "t"), None)]))
    ext = ImageHandler().extract(str(_png(tmp_path)))
    assert "undecodable_code_redacted" in ext.warnings
    assert any(b[0] <= 850 and b[2] >= 1000 for b in ext.state["raster"][0].forced_boxes)


@needs_ocr_extra
def test_unmappable_span_blocks_the_write(tmp_path, image_env):
    from dlp_core.segments import Edit, SegmentMaskResult
    src = _png(tmp_path)
    h = ImageHandler()
    ext = h.extract(str(src))
    text = ext.segments[0].text
    gap = text.index(" ")                                            # the space between two words
    bad = SegmentMaskResult(edits={("ocr", 0): (Edit(gap, gap + 1, "x", "T"),)})
    assert h.write(str(src), ext, bad, str(tmp_path / "o.png")) == ["ocr_edit_unmappable"]


@needs_ocr_extra
def test_image_changed_between_scan_and_write_fails_closed(tmp_path, image_env):
    from dlp_core.segments import SegmentMaskResult
    src = _png(tmp_path)
    h = ImageHandler()
    ext = h.extract(str(src))
    src.write_bytes(_scan_png(size=(1210, 800)))
    with pytest.raises(RuntimeError, match="image_changed"):
        h.write(str(src), ext, SegmentMaskResult(), str(tmp_path / "o.png"))


@needs_ocr_extra
def test_jpeg_output_drops_exif(tmp_path, image_env):
    ok, buf = cv2.imencode(".jpg", cv2.imdecode(np.frombuffer(_scan_png(), np.uint8), cv2.IMREAD_COLOR), [cv2.IMWRITE_JPEG_QUALITY, 98])
    jpeg = buf.tobytes()
    exif = b"Exif\x00\x00" + b"MM\x00*\x00\x00\x00\x08" + b"GPS-SECRET-LOCATION" * 4
    src = tmp_path / "photo.jpg"
    src.write_bytes(jpeg[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + jpeg[2:])
    r = make_pipeline().process(str(src), str(tmp_path / "o.jpg"), "c")
    assert r["success"], r
    out = (tmp_path / "o.jpg").read_bytes()
    assert out.startswith(b"\xff\xd8\xff") and b"GPS-SECRET-LOCATION" not in out


@needs_ocr_extra
def test_webp_is_detected_by_content_and_round_trips(tmp_path, image_env):
    from app.multimodal.file_type_detector import detect_file_type
    ok, buf = cv2.imencode(".webp", cv2.imdecode(np.frombuffer(_scan_png(), np.uint8), cv2.IMREAD_COLOR),
                           [cv2.IMWRITE_WEBP_QUALITY, 101])                      # lossless
    src = _png(tmp_path, "upload.bin", buf.tobytes())
    assert detect_file_type(str(src)) == "image"
    r = make_pipeline().process(str(src), str(tmp_path / "o.webp"), "c")
    assert r["success"], r
    assert (tmp_path / "o.webp").read_bytes()[8:12] == b"WEBP"


@needs_ocr_extra
def test_oversized_image_is_refused_from_the_header(tmp_path, image_env, monkeypatch):
    monkeypatch.setenv("DLP_IMAGE_MAX_PIXELS", "1000")
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and r["error"] == "parse_failed:image_too_large"


@needs_ocr_extra
def test_other_raster_formats_fail_closed(tmp_path, image_env):
    gif = _png(tmp_path, "a.gif", b"GIF89a" + b"\x01\x00\x01\x00\x00\x00\x00;")
    r = make_pipeline().process(str(gif), str(tmp_path / "o.gif"), "c")
    assert not r["success"] and r["error"] == "parse_failed:unsupported_image_format"


@needs_ocr_extra
def test_block_policy_still_refuses_images_with_ocr_on(tmp_path, image_env, monkeypatch):
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "block")
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and "images_present" in r["blockers"]


@needs_ocr_extra
def test_scanned_pdf_pages_now_get_visual_detection(tmp_path, image_env, monkeypatch):
    monkeypatch.setattr(ocr_mod, "OCR_DPI", 144)
    page_px = (int(600 * 2), int(400 * 2))                      # 600x400 pt page at 144 dpi
    image_env(faces=FakeFaces([(950, 500, 1100, 700)]))
    src = _scanned_pdf(tmp_path / "s.pdf")
    r = make_pipeline().process(str(src), str(tmp_path / "o.pdf"), "c")
    assert r["success"], r
    assert "visual_pii_redacted" in r["warnings"] and "visual_pii_not_inspected" not in r["warnings"]
    import pymupdf as fitz
    pix = fitz.open(tmp_path / "o.pdf")[0].get_pixmap(dpi=144)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[..., :3]
    assert arr.shape[1] == page_px[0]
    assert (np.abs(arr[520:680, 970:1080].astype(int) - REDACTION_FILL[0]) <= 3).all()


@needs_ocr_extra
def test_scanned_pdf_without_visual_detectors_keeps_the_warning(tmp_path, image_env, monkeypatch):
    monkeypatch.setattr(ocr_mod, "OCR_DPI", 144)
    monkeypatch.setattr(raster_mod, "visual_detectors", lambda: (_ for _ in ()).throw(ImportError("no opencv")))
    r = make_pipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"), "c")
    assert r["success"], r
    assert "visual_pii_not_inspected" in r["warnings"]


@needs_ocr_extra
def test_signature_next_to_a_cue_is_found_and_a_bare_rule_is_not():
    img = np.full((200, 700, 3), 255, np.uint8)
    cue = OcrWord("Signature:", (20, 100, 180, 130), 0.95, 0, 10)
    cv2.line(img, (200, 135), (650, 135), (0, 0, 0), 1)
    det = CueSignatureDetector()
    assert det.detect_array(img, [cue]) == []
    pts = np.array([[220, 125], [250, 90], [280, 130], [310, 80], [340, 128], [380, 95], [420, 120]], np.int32)
    cv2.polylines(img, [pts], False, (20, 20, 20), 3, cv2.LINE_AA)
    found = det.detect_array(img, [cue])
    assert len(found) == 1 and found[0].label == "SIGNATURE"
    x0, y0, x1, y1 = found[0].bbox
    assert x0 <= 220 and x1 >= 420 and y0 <= 80 and y1 >= 128
    assert det.detect_array(img, [OcrWord("Total:", cue.bbox, 0.95, 0, 6)]) == []


@needs_ocr_extra
def test_arabic_signature_cue_is_recognised():
    img = np.full((200, 700, 3), 255, np.uint8)
    pts = np.array([[220, 125], [250, 90], [280, 130], [310, 80], [340, 128]], np.int32)
    cv2.polylines(img, [pts], False, (20, 20, 20), 3, cv2.LINE_AA)
    assert CueSignatureDetector().detect_array(img, [OcrWord("التوقيع:", (20, 100, 180, 130), 0.9, 0, 8)])


@needs_ocr_extra
def test_f3_metrics_are_recorded_without_content(tmp_path, image_env):
    from app.observability.metrics import REGISTRY
    image_env(faces=FakeFaces([(900, 500, 1050, 680)]))
    ImageHandler().extract(str(_png(tmp_path)))
    text = REGISTRY.render()
    assert 'doppel_ocr_duration_seconds_count{status="ok"}' in text
    assert 'doppel_visual_duration_seconds_count{stage="faces"}' in text
    assert 'doppel_visual_regions_total{label="FACE",source="fake"}' in text
    assert "4111" not in text and "jane" not in text


def _real_engines_available():
    if cv2 is None:
        return False
    import shutil
    from app.multimodal.visual.faces import YuNetFaceDetector
    return shutil.which("tesseract") is not None and YuNetFaceDetector().available


@pytest.mark.ocr_native
@needs_ocr_extra
@pytest.mark.skipif(not _real_engines_available(), reason="needs tesseract and the pinned YuNet model")
def test_real_tesseract_and_yunet_mask_a_rendered_card(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_mod, "OCR_ENABLED", True)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    ocr_mod.set_engine(None)
    img = np.full((300, 1000, 3), 255, np.uint8)
    cv2.putText(img, "Card 4111 1111 1111 1111", (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    cv2.putText(img, "Thank you for your order", (30, 220), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    src = tmp_path / "a.png"
    src.write_bytes(cv2.imencode(".png", img)[1].tobytes())
    try:
        r = make_pipeline().process(str(src), str(tmp_path / "o.png"), "c")
    finally:
        ocr_mod.set_engine(None)
    assert r["success"], r
    out = cv2.imread(str(tmp_path / "o.png"))
    assert (np.abs(out[95:125, 150:600].astype(int) - REDACTION_FILL[0]) <= 1).mean() > 0.8   # card painted


@needs_ocr_extra
def test_a_lone_qr_code_on_a_large_page_is_found():
    # OpenCV's classic multi-QR detector misses this one; CodeDetector merges three passes.
    data = _qr_png("contact jane.doe@example.com")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert [c.payload for c in CodeDetector().detect_array(img)] == ["contact jane.doe@example.com"]


@needs_ocr_extra
def test_an_image_that_is_only_a_harmless_qr_code_passes(tmp_path, image_env):
    img = np.full((600, 600, 3), 250, np.uint8)
    code = cv2.resize(cv2.QRCodeEncoder.create().encode("https://example.org/menu"), None, fx=8, fy=8,
                      interpolation=cv2.INTER_NEAREST)
    img[100:100 + code.shape[0], 100:100 + code.shape[1]] = code[..., None]
    src = _png(tmp_path, "menu.png", cv2.imencode(".png", img)[1].tobytes())
    r = make_pipeline().process(str(src), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert [c.payload for c in CodeDetector().detect_array(cv2.imread(str(tmp_path / "o.png")))] == ["https://example.org/menu"]


@needs_ocr_extra
def test_a_photo_with_no_text_passes_with_only_the_face_painted(tmp_path, image_env):
    yy, xx = np.mgrid[0:600, 0:800]
    photo = np.stack([(xx * 0.3) % 255, (yy * 0.3) % 255, np.full_like(xx, 180)], axis=-1).astype(np.uint8)
    src = _png(tmp_path, "photo.png", cv2.imencode(".png", photo)[1].tobytes())
    image_env(faces=FakeFaces([(300, 200, 450, 380)]))
    r = make_pipeline().process(str(src), str(tmp_path / "o.png"), "c")
    assert r["success"], r
    assert "visual_pii_redacted" in r["warnings"]


@needs_ocr_extra
def test_text_the_engine_cannot_read_at_all_still_blocks_an_image(tmp_path, image_env):
    from test_ocr_failclosed import EmptyEngine
    image_env(engine=EmptyEngine())
    r = make_pipeline().process(str(_png(tmp_path)), str(tmp_path / "o.png"), "c")
    assert not r["success"] and "ocr_no_text_found" in r["blockers"]
