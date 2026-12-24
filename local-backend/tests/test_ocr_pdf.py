"""F3: OCR segment adapter, scanned-PDF masking and output verification.

Most tests use a deterministic fake engine that "reads" a word only where the page is still dark
under its box, so redaction and verification are exercised without an OCR runtime. The fail-
closed regressions from the PR #4 review are in tests/test_ocr_failclosed.py. The real-engine
tests at the end (English and Arabic) run Tesseract and are skipped where it is not installed.
"""
from __future__ import annotations

import io
import shutil

import pymupdf
import pytest

PIL = pytest.importorskip("PIL")
np = pytest.importorskip("numpy")
from PIL import Image, ImageDraw  # noqa: E402

from dlp_core.segments import Edit  # noqa: E402

from app.multimodal import ocr  # noqa: E402
from app.multimodal.handlers.pdf import PdfHandler  # noqa: E402
from app.multimodal.ocr import OcrUnavailable  # noqa: E402
from app.multimodal.ocr.adapter import OcrText, normalize_words  # noqa: E402
from app.multimodal.ocr.engines import create_engine  # noqa: E402
from app.multimodal.ocr.redact import (REDACTION_FILL, ConfidencePolicy, OcrPage, UnmappableEdit,  # noqa: E402
                                       guarded_digit_runs_in_text, numeric_runs)
from app.multimodal.pipeline import MultimodalPipeline  # noqa: E402
from app.multimodal.visual import OcrWord  # noqa: E402
from app.pipeline import engine as gw_engine  # noqa: E402

# A form, as (text, x0, y0, x1, y1) in FRACTIONS of the page, so it works at any render size.
FORM = [
    ("Card", .05, .10, .13, .16), ("number:", .14, .10, .27, .16),
    ("4111", .29, .10, .37, .16), ("1111", .38, .10, .46, .16), ("1111", .47, .10, .55, .16), ("1111", .56, .10, .64, .16),
    ("Email:", .05, .25, .15, .31), ("jane.doe@example.com", .16, .25, .50, .31),
    ("Please", .05, .40, .15, .46), ("review", .16, .40, .27, .46), ("the", .28, .40, .33, .46), ("form.", .34, .40, .43, .46),
]


def _word(text, box, w, h, conf=0.95):
    x0, y0, x1, y1 = box
    return OcrWord(text, (x0 * w, y0 * h, x1 * w, y1 * h), conf, 0, len(text))


class PixelEngine:
    """Reads a word only if its box is still dark: a redacted (light-grey) word is gone."""
    name = "pixel"
    available = True

    def __init__(self, words=FORM, conf=0.95):
        self.words, self.conf, self.calls = words, conf, 0

    def region_reader(self):
        return NoRegionReader()          # boxes are page fractions: a crop cannot be read

    def recognize(self, image):
        self.calls += 1
        arr = np.asarray(image)
        h, w = arr.shape[:2]
        out = []
        for text, *box in self.words:
            x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
            if arr[y0:y1, x0:x1].mean() < 128:
                out.append(_word(text, box, w, h, self.conf))
        return out


class NoRegionReader:
    name = "pixel-region"
    available = True

    def recognize(self, image):
        return []


class BlindEngine(PixelEngine):
    """Returns the original words whatever the image shows: a verifier that 'sees' leaks."""
    def recognize(self, image):
        arr = np.asarray(image)
        h, w = arr.shape[:2]
        return [_word(t, b, w, h, self.conf) for t, *b in self.words]


def _scan_png(words=FORM, size=(1200, 800)) -> bytes:
    img = Image.new("RGB", size, (250, 250, 250))
    d = ImageDraw.Draw(img)
    for _, x0, y0, x1, y1 in words:
        d.rectangle((x0 * size[0], y0 * size[1], x1 * size[0], y1 * size[1]), fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _scanned_pdf(path, pages=1, hidden_text: str | None = None):
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=600, height=400)
        page.insert_image(page.rect, stream=_scan_png())
        if hidden_text:   # what scanner software adds: an invisible OCR layer over the image
            page.insert_text((40, 60), hidden_text, render_mode=3)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def ocr_on(monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "OCR_DPI", 144)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    yield
    ocr.set_engine(None)


# ------------------------------------------------------------------ adapter
def test_line_breaks_between_ocr_lines_and_spaces_inside():
    words = [OcrWord("Jane", (0, 0, 10, 10), .9, 0, 4), OcrWord("Doe", (12, 1, 20, 10), .9, 0, 3),
             OcrWord("Email:", (0, 20, 10, 30), .9, 0, 6)]
    assert normalize_words(words)[0] == "Jane Doe\nEmail:"


def test_bidi_controls_are_stripped_from_ocr_words():
    words = [OcrWord("jane@example.com‏", (0, 0, 10, 10), .9, 0, 17), OcrWord("‎", (11, 0, 12, 10), .9, 0, 1)]
    text, norm = normalize_words(words)
    assert text == "jane@example.com" and len(norm) == 1


def test_span_maps_to_whole_words_one_padded_box_per_line():
    words = [OcrWord("Jane", (100, 100, 140, 120), .9, 0, 4), OcrWord("Doe", (150, 100, 180, 120), .9, 0, 3),
             OcrWord("Smith", (100, 140, 150, 160), .9, 0, 5)]
    page = OcrPage.from_words(("ocr", 0), words, 1000, 1000)
    assert page.text == "Jane Doe\nSmith"
    boxes = page.boxes_for_range(2, 11, pad=0.0)          # "ne Doe\nSm": partial words -> whole words
    assert boxes == [(100.0, 100.0, 180.0, 120.0), (100.0, 140.0, 150.0, 160.0)]
    padded = page.boxes_for_range(0, 4)
    assert padded[0][0] < 100 and padded[0][3] > 120      # padding on every side


def test_padding_is_clamped_to_the_image():
    page = OcrPage.from_words("k", [OcrWord("4111", (0, 0, 20, 10), .9, 0, 4)], 20, 10)
    assert page.boxes_for_range(0, 4) == [(0.0, 0.0, 20.0, 10.0)]


def test_edit_without_a_word_fails_closed():
    page = OcrPage.from_words("k", [OcrWord("a", (0, 0, 5, 5), .9, 0, 1), OcrWord("b", (0, 20, 5, 25), .9, 0, 1)], 50, 50)
    with pytest.raises(UnmappableEdit):
        page.boxes_for([Edit(1, 2, "x", "PERSON")])       # the newline between the words


def test_segment_repr_never_shows_text():
    page = OcrPage.from_words(("ocr", 3), [OcrWord("secret", (0, 0, 5, 5), .9, 0, 6)], 10, 10)
    assert page.segment().text == "secret" and "secret" not in repr(page)


def test_confidence_policy():
    good = [OcrWord(f"w{i}", (i * 10, 0, i * 10 + 8, 8), .95, 0, 2) for i in range(10)]
    page = OcrPage.from_words("k", good, 200, 20)
    assert page.confidence(ConfidencePolicy()).ok
    one_bad = good[:9] + [OcrWord("w9", (90, 0, 98, 8), .2, 0, 2)]
    rep = OcrPage.from_words("k", one_bad, 200, 20).confidence(ConfidencePolicy())
    assert rep.ok and rep.low_words == 1 and len(rep.low_boxes) == 1     # accepted, word still blacked out
    many_bad = [OcrWord(f"w{i}", (i * 10, 0, i * 10 + 8, 8), .2 if i < 3 else .95, 0, 2) for i in range(10)]
    assert OcrPage.from_words("k", many_bad, 200, 20).confidence(ConfidencePolicy()).reason == "ocr_low_confidence"
    assert OcrPage.from_words("k", [], 10, 10).confidence(ConfidencePolicy()).reason == "ocr_no_text_found"


def test_confidence_policy_reads_env(monkeypatch):
    monkeypatch.setenv("DLP_OCR_MIN_WORD_CONFIDENCE", "0.8")
    monkeypatch.setenv("DLP_OCR_MAX_LOW_CONFIDENCE_RATIO", "nonsense")
    p = ConfidencePolicy.from_env()
    assert p.min_word == 0.8 and p.max_low_ratio == 0.15


@pytest.mark.parametrize("line, guarded", [
    ("Card number: 4111111111111", True),                 # OCR merged the digit groups
    ("IBAN: £.6380019000500000000263 180002", True),      # OCR misread the country code
    ("رقم الهاتف: +20 109 161 4374", True),                # Arabic label: Tier 1 misses it
    ("الرقم القومي: ٢٩٠٠١٠١١٢٣٤٥٦٧", True),               # Arabic-Indic digits
    ("Date: 15/03/2024", False),                          # 8 digits: dates survive
    ("Email: jane16@example.com", False),
    ("Room 12 floor 3 building 7", False),                # digits split by words
])
def test_digit_guard(line, guarded):
    assert (guarded_digit_runs_in_text(line, 9) > 0) is guarded


def test_digit_guard_off_and_line_bound():
    assert numeric_runs([("4111111111111", 0)], 0) == []
    assert numeric_runs([("41111", 0), ("11111", 1)], 9) == []          # runs never cross lines


def test_unknown_or_missing_engine_is_unavailable(monkeypatch):
    with pytest.raises(OcrUnavailable):
        create_engine("nope")
    monkeypatch.setitem(__import__("sys").modules, "rapidocr_onnxruntime", None)
    with pytest.raises(OcrUnavailable, match="rapidocr_not_installed"):
        create_engine("rapidocr", allow_experimental=True)


def test_ocr_text_offsets_still_match_after_cleaning():
    t = OcrText.from_words([OcrWord("‏ab", (0, 0, 5, 5), .9, 0, 3), OcrWord("cd", (6, 0, 9, 5), .9, 0, 2)])
    assert [t.text[w.char_start:w.char_end] for w in t.words] == ["ab", "cd"]


# ------------------------------------------------------------------ scanned PDF, flag off
def test_flag_off_scanned_pdf_keeps_the_old_blocker(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", False)
    ocr.set_engine(PixelEngine())
    try:
        res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"))
    finally:
        ocr.set_engine(None)
    assert not res["success"] and "scanned_or_image_only_page" in res["blockers"]
    assert not (tmp_path / "o.pdf").exists()


# ------------------------------------------------------------------ scanned PDF, flag on
def test_scanned_page_is_masked_and_flattened(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    out = tmp_path / "o.pdf"
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(out), "c1")
    assert res["success"], res
    assert res["replacements_made"] >= 2                   # card + email
    assert "ocr_applied" in res["warnings"]
    with pymupdf.open(out) as doc:
        page = doc[0]
        assert page.get_text().strip() == ""               # no text layer
        assert len(page.get_images()) == 1                 # only the redacted render
        assert not page.get_links() and not list(page.annots() or [])
        pix = page.get_pixmap(dpi=144, colorspace=pymupdf.csRGB)
        arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    h, w = arr.shape[:2]

    def mean(x0, y0, x1, y1):
        return arr[int(y0 * h) + 3:int(y1 * h) - 3, int(x0 * w) + 3:int(x1 * w) - 3].mean()
    assert abs(mean(.29, .10, .64, .16) - REDACTION_FILL[0]) < 12    # card digits: filled
    assert abs(mean(.16, .25, .50, .31) - REDACTION_FILL[0]) < 12    # email: filled
    assert mean(.05, .40, .43, .46) < 60                              # ordinary text: untouched


def test_original_image_object_does_not_survive(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    src = _scanned_pdf(tmp_path / "s.pdf")
    with pymupdf.open(src) as doc:
        original = doc.xref_stream(doc[0].get_images()[0][0])
    out = tmp_path / "o.pdf"
    assert MultimodalPipeline().process(str(src), str(out), "c1")["success"]
    with pymupdf.open(out) as doc:
        streams = [doc.xref_stream(x) for x in range(1, doc.xref_length()) if doc.xref_is_stream(x)]
    assert original not in streams


def test_hidden_text_layer_over_a_scan_is_treated_as_scanned(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    src = _scanned_pdf(tmp_path / "s.pdf", hidden_text="Card number 4111 1111 1111 1111 jane.doe@example.com")
    out = tmp_path / "o.pdf"
    res = MultimodalPipeline().process(str(src), str(out), "c1")
    assert res["success"], res
    with pymupdf.open(out) as doc:
        assert doc[0].get_text().strip() == ""


def test_verification_blocks_what_is_still_readable(tmp_path, ocr_on):
    # Masking pass reads the page normally; the verifier 'still sees' every original word.
    ocr.set_engine(PixelEngine(), verify_engines=[BlindEngine()])
    out = tmp_path / "o.pdf"
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(out), "c1")
    assert not res["success"] and res["error"] == "residual_leak"
    types = {leak["type"] for leak in res["leaks"]}
    assert {"CREDIT_CARD", "OCR_RESIDUAL", "OCR_DIGIT_RUN"} <= types
    assert not out.exists()
    assert all("4111" not in str(leak) for leak in res["leaks"])   # findings never echo values


def test_verification_runs_every_view(tmp_path, ocr_on):
    first, second = PixelEngine(), PixelEngine()
    ocr.set_engine(first, verify_engines=[first, second])
    assert MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"), "c1")["success"]
    assert first.calls == 2 and second.calls == 1          # mask pass + verify; verify only


def test_low_confidence_page_is_rejected(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine(conf=0.3))
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"))
    assert not res["success"] and "ocr_low_confidence" in res["blockers"]


def test_page_without_readable_text_is_rejected(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine(words=[]))
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"))
    assert not res["success"] and "ocr_no_text_found" in res["blockers"]


def test_missing_engine_keeps_the_scanned_page_blocker(tmp_path, ocr_on):
    ocr.set_engine(None)
    import app.multimodal.ocr.engines as engines
    monkey = pytest.MonkeyPatch()
    monkey.setattr(engines, "create_engine", lambda *a, **k: (_ for _ in ()).throw(OcrUnavailable("x")))
    try:
        res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"))
    finally:
        monkey.undo()
    assert not res["success"]
    assert {"scanned_or_image_only_page", "ocr_unavailable"} <= set(res["blockers"])


def test_too_many_scanned_pages_are_blocked(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_MAX_PAGES", 1)
    engine = PixelEngine()
    ocr.set_engine(engine)
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf", pages=2)), str(tmp_path / "o.pdf"))
    assert not res["success"] and "ocr_too_many_pages" in res["blockers"] and engine.calls == 0


def test_block_image_policy_still_refuses_scans(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "block")
    ocr.set_engine(PixelEngine())
    res = MultimodalPipeline().process(str(_scanned_pdf(tmp_path / "s.pdf")), str(tmp_path / "o.pdf"))
    assert not res["success"] and "images_present" in res["blockers"]


def test_text_pages_next_to_a_scan_keep_character_level_masking(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    src = tmp_path / "mixed.pdf"
    doc = pymupdf.open()
    doc.new_page(width=600, height=400).insert_text((40, 60), "Contact: jane.doe@example.com today")
    doc.save(src)
    doc.close()
    _scanned_pdf(tmp_path / "scan.pdf")
    with pymupdf.open(src) as d, pymupdf.open(tmp_path / "scan.pdf") as s:
        d.insert_pdf(s)
        d.save(tmp_path / "both.pdf")
    out = tmp_path / "o.pdf"
    res = MultimodalPipeline().process(str(tmp_path / "both.pdf"), str(out), "c1")
    assert res["success"], res
    with pymupdf.open(out) as d:
        text = d[0].get_text()
        assert "Contact:" in text and "jane.doe@example.com" not in text and "today" in text
        assert d[1].get_text().strip() == ""


def test_page_changed_between_scan_and_write_fails_closed(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    src = _scanned_pdf(tmp_path / "s.pdf")
    handler = PdfHandler()
    extraction = handler.extract(str(src))
    other = _scanned_pdf(tmp_path / "other.pdf", hidden_text=None)
    with pymupdf.open(other) as d:            # same layout, different pixels
        d[0].draw_rect(pymupdf.Rect(10, 300, 100, 380), fill=(0, 0, 0))
        d.save(tmp_path / "changed.pdf")
    result = MultimodalPipeline()._segmenter.mask_segments(extraction.segments, "c1")
    with pytest.raises(RuntimeError, match="page_changed"):
        handler.write(str(tmp_path / "changed.pdf"), extraction, result, str(tmp_path / "o.pdf"))


# ------------------------------------------------------------------ real engine
@pytest.mark.ocr_native
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_real_tesseract_masks_a_rendered_scan(tmp_path, monkeypatch):
    from PIL import ImageFont
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    ocr.set_engine(None)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 40)
    except OSError:
        pytest.skip("DejaVuSans not available")
    img = Image.new("RGB", (2480, 1200), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(["CUSTOMER FORM", "Card number: 4111 1111 1111 1111",
                              "Phone: +20 101 940 9779", "Please review the attached statement."]):
        d.text((120, 120 + i * 90), line, font=font, fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    src = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=2480 * 72 / 300, height=1200 * 72 / 300)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(src)
    doc.close()
    out = tmp_path / "o.pdf"
    try:
        res = MultimodalPipeline().process(str(src), str(out), "c1")
        assert res["success"], res
        reread = PdfHandler().extract_for_verify(str(out))
    finally:
        ocr.set_engine(None)
    text = "\n".join(s.text for s in reread.segments)
    assert "4111" not in text and "9779" not in text and "statement" in text


ARABIC_FORM = [                                  # synthetic PII only
    "نموذج بيانات العميل",                       # customer data form
    "البريد الإلكتروني: ahmed.hassan@example.com",  # email
    "رقم البطاقة: 4111 1111 1111 1111",          # card (Luhn-valid test number)
    "رقم الهاتف: +20 109 161 4374",              # phone after an Arabic label (Tier 1 gap: digit guard)
    "الرقم القومي: 29001011234567",              # 14-digit national ID (Tier 1 gap: digit guard)
    "يرجى مراجعة الطلب المرفق",                  # please review the attached request (must survive)
]
ARABIC_PII = ["ahmed.hassan@example.com", "4111", "4374", "29001011234567"]


def _arabic_scan(path):
    from PIL import ImageFont, features
    if not features.check("raqm"):
        pytest.skip("Pillow without libraqm cannot shape Arabic")
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 46)
    except OSError:
        pytest.skip("DejaVuSans not available")
    w, h = 2480, 1400                             # 300 dpi
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(ARABIC_FORM):        # right-aligned RTL lines, Latin runs kept in order
        d.text((w - 150 - d.textlength(line, font=font, direction="rtl"), 120 + i * 110), line,
               font=font, fill="black", direction="rtl")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=w * 72 / 300, height=h * 72 / 300)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)
    doc.close()
    return path


def _tesseract_has(*langs):
    import subprocess
    exe = shutil.which("tesseract")
    if not exe:
        return False
    out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout.split()
    return all(lang in out for lang in langs)


@pytest.mark.ocr_native
@pytest.mark.skipif(not _tesseract_has("eng", "ara"), reason="tesseract with eng+ara not installed")
def test_real_tesseract_arabic_scan_end_to_end(tmp_path, monkeypatch):
    """Arabic scanned PDF through the whole chain with the real engine:
    OCR recognition -> PII detection -> pixel redaction -> output verification."""
    from app.pipeline.engine import detect_file
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    ocr.set_engine(None)
    src = _arabic_scan(tmp_path / "arabic_scan.pdf")
    out = tmp_path / "o.pdf"
    try:
        # 1. Recognition: the Arabic labels and every synthetic value are read.
        extraction = PdfHandler().extract(str(src))
        assert extraction.blockers == [], extraction.blockers
        page = extraction.state["raster"][0].ocr
        for needle in ARABIC_PII + ["مراجعة", "البطاقة"]:
            assert needle in page.text, needle
        # 2. Detection: detectors find the email and card; the digit guard covers the Tier 1 gaps.
        labels = {m.label for m in detect_file(page.text).merged}
        assert {"EMAIL", "CREDIT_CARD"} <= labels
        assert guarded_digit_runs_in_text(page.text) >= 3          # card, phone, national ID

        res = MultimodalPipeline().process(str(src), str(out), "c1")
        assert res["success"], res
        assert res["replacements_made"] >= 2

        # 3. Pixel redaction: every PII word box is filled, the non-PII Arabic line is untouched.
        with pymupdf.open(out) as doc:
            assert doc[0].get_text().strip() == ""
            pix = doc[0].get_pixmap(dpi=extraction.state["raster"][0].dpi, colorspace=pymupdf.csRGB)
            arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
        pii_words = [w for w in page.ocr.words if "@" in w.text or sum(c.isdigit() for c in w.text) >= 3]
        assert len(pii_words) >= 8
        for w in pii_words:
            x0, y0, x1, y1 = (int(v) for v in w.bbox)
            region = arr[y0:y1, x0:x1]
            assert region.min() > 160 and abs(region.mean() - REDACTION_FILL[0]) < 15, w.bbox
        keep = [w for w in page.ocr.words if w.text == "مراجعة"][0]
        x0, y0, x1, y1 = (int(v) for v in keep.bbox)
        assert arr[y0:y1, x0:x1].min() < 80                         # still ink: not redacted

        # 4. Verification: the output re-reads clean on every view and every page is accounted for.
        reread = PdfHandler().extract_for_verify(str(out))
        assert reread.blockers == []
        assert [p["status"] for p in reread.state["ocr_verification"]] == ["read"]
        assert reread.state["ocr_verification"][0]["unexplained_regions"] == 0
        text = "\n".join(s.text for s in reread.segments)
        assert not any(v in text for v in ARABIC_PII) and "مراجعة" in text
        # ... and the same verifier does catch the PII on the unredacted scan (negative control).
        leaks, _, _ = MultimodalPipeline()._verify(PdfHandler(), str(src), "pdf")
        assert {"CREDIT_CARD", "OCR_RESIDUAL", "OCR_DIGIT_RUN"} <= {leak["type"] for leak in leaks}
    finally:
        ocr.set_engine(None)
