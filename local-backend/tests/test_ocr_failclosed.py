"""F3 fail-closed regressions (PR #4 review, items 1-6 and 8).

The rule under test: output that has not been FULLY verified is never released as a success.
Each section names the review item it covers. Fake engines are used wherever a failure has to be
forced; the temp-file and timeout tests also drive the real TesseractEngine code path against a
fake `tesseract` binary (a shell script), and against the real binary where it is installed.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time

import pymupdf
import pytest

PIL = pytest.importorskip("PIL")
np = pytest.importorskip("numpy")
from PIL import Image  # noqa: E402

from dlp_core.segments import Segment  # noqa: E402

from app.multimodal import ocr  # noqa: E402
from app.multimodal.handlers.base import Extraction  # noqa: E402
from app.multimodal.handlers.pdf import PdfHandler  # noqa: E402
from app.multimodal.ocr import OcrFailed, OcrTimeout, OcrUnavailable  # noqa: E402
from app.multimodal.ocr import engines as engines_mod  # noqa: E402
from app.multimodal.ocr.engines import TesseractEngine, create_engine, parse_tsv  # noqa: E402
from app.multimodal.ocr.redact import REDACTION_FILL, CoveragePolicy, ink_coverage  # noqa: E402
from app.multimodal.pipeline import MultimodalPipeline  # noqa: E402
from app.pipeline import engine as gw_engine  # noqa: E402

from test_ocr_pdf import FORM, PixelEngine, _scanned_pdf  # noqa: E402


@pytest.fixture
def ocr_on(monkeypatch):
    monkeypatch.setattr(ocr, "OCR_ENABLED", True)
    monkeypatch.setattr(ocr, "OCR_DPI", 144)
    monkeypatch.setattr(gw_engine, "IMAGE_POLICY", "default")
    yield
    ocr.set_engine(None)


def _run(tmp_path, *, strict=False, pages=1, words=FORM, pipeline=None):
    src = _scanned_pdf(tmp_path / "s.pdf", pages=pages) if words is FORM else _scanned_words_pdf(tmp_path / "s.pdf", words)
    out = tmp_path / "o.pdf"
    res = (pipeline or MultimodalPipeline(strict=strict)).process(str(src), str(out), "c1")
    return res, out


def _scanned_words_pdf(path, words, size=(1200, 800)):
    from test_ocr_pdf import _scan_png
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    page.insert_image(page.rect, stream=_scan_png(words, size))
    doc.save(path)
    doc.close()
    return path


def _assert_failed_closed(res, out):
    assert res["success"] is False
    assert res["output_path"] is None
    assert not out.exists()


class TimeoutEngine(PixelEngine):
    """Accepts `timeout` and runs over it, as a killed Tesseract does."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.timeouts = []

    def recognize(self, image, timeout=None):
        self.calls += 1
        self.timeouts.append(timeout)
        raise OcrTimeout("ocr_timeout")


class SlowEngine(PixelEngine):
    """In-process engine with no timeout parameter: it can only be checked afterwards."""
    def __init__(self, delay, *a, **k):
        super().__init__(*a, **k)
        self.delay = delay

    def recognize(self, image):
        time.sleep(self.delay)
        return super().recognize(image)


class CrashEngine(PixelEngine):
    def recognize(self, image):
        raise RuntimeError("engine echoed: jane.doe@example.com")     # must never surface


class EmptyEngine(PixelEngine):
    """Returns nothing whatever the page shows: an engine that failed silently."""
    def recognize(self, image):
        self.calls += 1
        return []


class Degraded:
    """A DetectionResult whose non-critical tier did not complete (e.g. Tier 2 down)."""
    blocked = False
    degraded = True
    uncovered_labels = frozenset({"PERSON"})

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)


class Covered(Degraded):
    """The same result with full coverage: lets strict-mode masking run while Tier 2 is off."""
    degraded = False
    uncovered_labels = frozenset()


class Blocked(Degraded):
    blocked = True


def _strict_pipeline(verify_wrapper=None):
    from app.pipeline.engine import detect_file
    pipe = MultimodalPipeline(detect=lambda text: Covered(detect_file(text)), strict=True)
    if verify_wrapper is not None:              # only the verification call sees this result
        pipe._detect = lambda text: verify_wrapper(detect_file(text))
    return pipe


# ======================================================== 1. verification extraction blockers
def test_verify_blocker_timeout_during_verification_fails_closed(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine(), verify_engines=[TimeoutEngine()])
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert res["error"] == "residual_leak"
    assert {"type": "VERIFY_BLOCKED", "blocker": "ocr_timeout"} in [
        {k: leak[k] for k in ("type", "blocker")} for leak in res["leaks"] if leak["type"] == "VERIFY_BLOCKED"]


def test_verify_blocker_engine_unavailable_during_verification_fails_closed(tmp_path, ocr_on, monkeypatch):
    ocr.set_engine(PixelEngine())
    def unavailable():
        raise OcrUnavailable("tesseract_not_installed")
    monkeypatch.setattr(ocr, "get_verify_engines", unavailable)
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert {leak.get("blocker") for leak in res["leaks"]} >= {"ocr_unavailable", "scanned_or_image_only_page"}


def test_verify_blocker_engine_error_during_verification_fails_closed(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine(), verify_engines=[CrashEngine()])
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert any(leak.get("blocker") == "ocr_failed" for leak in res["leaks"])
    assert "jane.doe" not in str(res)                              # the engine's message never leaks


def test_verify_blocker_checked_before_residual_scan():
    """Handler-agnostic: a re-read with a blocker and clean-looking text is NOT a pass."""
    class Handler:
        def extract(self, path):
            raise AssertionError("verification must use extract_for_verify")

        def extract_for_verify(self, path):
            return Extraction([Segment(("page", 0), "nothing to see here")], ["ocr_timeout"], [], False)
    scanned = []
    pipe = MultimodalPipeline(residual=lambda text: scanned.append(text) or [])
    leaks, degraded, _ = pipe._verify(Handler(), "unused.pdf", "pdf")
    assert [leak["type"] for leak in leaks] == ["VERIFY_BLOCKED"] and leaks[0]["blocker"] == "ocr_timeout"
    assert scanned == []                                            # never reached the residual scan
    assert degraded is False


def test_verify_without_blockers_still_passes(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    res, out = _run(tmp_path)
    assert res["success"] and out.exists() and res["leaks"] == []


# ======================================================== 2. empty OCR verification
def test_verify_page_with_text_but_no_words_is_unverified(tmp_path, ocr_on):
    # The redacted page still shows ordinary text, but the verifier read nothing at all.
    ocr.set_engine(PixelEngine(), verify_engines=[EmptyEngine()])
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert any(leak["type"] == "OCR_UNVERIFIED_PAGE" for leak in res["leaks"])


def test_verify_fully_redacted_page_is_blank_and_passes(tmp_path, ocr_on):
    # Every word on the page is PII: after redaction nothing is left to read, and that is clean.
    pii_only = [w for w in FORM if w[0] in ("4111", "1111", "jane.doe@example.com")]
    ocr.set_engine(PixelEngine(words=pii_only))
    res, out = _run(tmp_path, words=pii_only)
    assert res["success"], res
    reread = PdfHandler().extract_for_verify(str(out))
    assert reread.state["ocr_verification"][0]["status"] == "blank"


def test_blank_scanned_page_passes_as_blank(tmp_path, ocr_on):
    ocr.set_engine(EmptyEngine())
    res, out = _run(tmp_path, words=[])
    assert res["success"], res
    assert "ocr_blank_page" in res["warnings"]


def test_page_with_ink_but_no_words_is_still_rejected_when_masking(tmp_path, ocr_on):
    ocr.set_engine(EmptyEngine())
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert "ocr_no_text_found" in res["blockers"]


def test_verify_ocr_segments_without_page_status_fail_closed():
    """A handler that re-reads OCR pages but reports no per-page status cannot prove anything."""
    masked = Extraction([Segment(("ocr", 0), "")], [], [], False, state={"raster": {}})
    leaks, _, _ = MultimodalPipeline()._verify_ocr(masked)
    assert [leak["type"] for leak in leaks] == ["OCR_VERIFICATION_INCOMPLETE"]


def test_verify_scanned_page_missing_from_report_fails_closed():
    masked = Extraction([Segment(("ocr", 0), "Please review")], [], [], False,
                        state={"ocr_scanned_pages": [0, 1],
                               "ocr_verification": [{"page": 0, "status": "read", "unexplained_regions": 0}]})
    leaks, _, _ = MultimodalPipeline()._verify_ocr(masked)
    assert {"type": "OCR_UNVERIFIED_PAGE", "count": 1} in [{k: v for k, v in leak.items() if k != "reason"} for leak in leaks]


# ======================================================== 3. strict-mode detector coverage
def test_strict_mode_masking_passes_with_full_coverage(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    res, out = _run(tmp_path, pipeline=_strict_pipeline())
    assert res["success"], res


def test_strict_mode_degraded_detection_during_verification_blocks(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    res, out = _run(tmp_path, pipeline=_strict_pipeline(verify_wrapper=Degraded))
    _assert_failed_closed(res, out)
    degraded = [leak for leak in res["leaks"] if leak["type"] == "VERIFY_DEGRADED"]
    assert degraded and degraded[0]["labels"] == ["PERSON"]


def test_non_strict_degraded_verification_is_reported_not_hidden(tmp_path, ocr_on):
    from app.pipeline.engine import detect_file
    ocr.set_engine(PixelEngine())
    pipe = MultimodalPipeline(detect=lambda text: Covered(detect_file(text)), strict=False)
    pipe._detect = lambda text: Degraded(detect_file(text))
    res, out = _run(tmp_path, pipeline=pipe)
    assert res["success"] and res["degraded"] is True
    assert "verification_degraded" in res["warnings"] and "PERSON" in res["uncovered_labels"]


def test_critical_detector_failure_during_verification_blocks(tmp_path, ocr_on):
    ocr.set_engine(PixelEngine())
    res, out = _run(tmp_path, pipeline=_strict_pipeline(verify_wrapper=Blocked))
    _assert_failed_closed(res, out)
    assert any(leak["type"] == "VERIFY_ERROR" for leak in res["leaks"])


# ======================================================== 4. text regions OCR missed entirely
def _canvas(rects, size=(600, 200)):
    img = np.full((size[1], size[0], 3), 250, np.uint8)
    for x0, y0, x1, y1 in rects:
        img[y0:y1, x0:x1] = 20
    return img


def test_ink_coverage_finds_text_like_region_with_no_word():
    # Two 24 pt "words" at 144 dpi (48 px); OCR returned only the first.
    img = _canvas([(20, 40, 200, 88), (260, 40, 440, 88)])
    rep = ink_coverage(img, [(20, 40, 200, 88)], dpi=144, policy=CoveragePolicy(min_text_coverage=0.85))
    assert len(rep.unexplained) == 1 and not rep.ok and rep.reason == "ocr_low_text_coverage"
    x0, y0, x1, y1 = rep.unexplained[0]
    assert x0 <= 260 and x1 >= 440 and y0 <= 40 and y1 >= 88         # the box covers the missed text
    assert ink_coverage(img, [(20, 40, 200, 88), (260, 40, 440, 88)], dpi=144).coverage == 1.0


def test_ink_coverage_ignores_rules_dust_and_counts_graphics_separately():
    img = _canvas([(20, 10, 580, 12),                 # table rule: too thin to be text
                   (300, 150, 302, 152),              # dust
                   (20, 40, 200, 88)])                # the one word
    img[100:200, 400:600] = 30                        # a photo-sized block (> 48 pt tall)
    rep = ink_coverage(img, [(20, 40, 200, 88)], dpi=144)
    assert rep.ok and rep.unexplained == () and rep.graphics == 1 and rep.coverage == 1.0


def test_ink_coverage_blank_and_redaction_fill_are_not_ink():
    img = np.full((200, 600, 3), 250, np.uint8)
    img[40:88, 20:200] = REDACTION_FILL               # a redaction box is background, not text
    rep = ink_coverage(img, [], dpi=144)
    assert rep.ok and not rep.has_text_ink and rep.graphics == 0


def test_region_labelling_matches_a_flood_fill():
    from collections import deque

    from app.multimodal.ocr.redact import _components

    def flood(c):
        seen, out = np.zeros_like(c), set()
        rows, cols = c.shape
        for r0, c0 in zip(*np.nonzero(c)):
            if seen[r0, c0]:
                continue
            q, ys, xs = deque([(r0, c0)]), [], []
            seen[r0, c0] = True
            while q:
                y, x = q.popleft()
                ys.append(y)
                xs.append(x)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < rows and 0 <= xx < cols and c[yy, xx] and not seen[yy, xx]:
                            seen[yy, xx] = True
                            q.append((yy, xx))
            out.add((min(ys), min(xs), max(ys), max(xs), len(ys)))
        return out
    rng = np.random.default_rng(1)
    for _ in range(200):
        cells = rng.random((int(rng.integers(1, 25)), int(rng.integers(1, 25)))) < rng.random()
        assert set(_components(cells)) == flood(cells)


def test_partly_recognised_page_with_a_large_miss_is_rejected(tmp_path, ocr_on):
    # The engine skips the email entirely (no word, so no confidence score): about a quarter of
    # the page's text. Confidence alone would accept this page and the email would be released.
    ocr.set_engine(PixelEngine(words=[w for w in FORM if w[0] != "jane.doe@example.com"]))
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert "ocr_low_text_coverage" in res["blockers"] and "ocr_low_confidence" not in res["blockers"]


def test_partly_recognised_page_with_a_small_miss_is_redacted(tmp_path, ocr_on):
    # A short word OCR skipped is under the coverage threshold: it is blacked out, not released.
    ocr.set_engine(PixelEngine(words=[w for w in FORM if w[0] != "the"]))
    res, out = _run(tmp_path)
    assert res["success"], res
    assert "ocr_unrecognized_regions_redacted" in res["warnings"]
    with pymupdf.open(out) as doc:
        pix = doc[0].get_pixmap(dpi=144, colorspace=pymupdf.csRGB)
        arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    h, w = arr.shape[:2]
    _, x0, y0, x1, y1 = [x for x in FORM if x[0] == "the"][0]
    region = arr[int(y0 * h) + 3:int(y1 * h) - 3, int(x0 * w) + 3:int(x1 * w) - 3]
    assert abs(region.mean() - REDACTION_FILL[0]) < 12


def test_verify_text_region_no_view_reads_blocks(tmp_path, ocr_on):
    # Masking read everything; the verifier skips an ordinary word that is still on the page.
    ocr.set_engine(PixelEngine(), verify_engines=[PixelEngine(words=[w for w in FORM if w[0] != "review"])])
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert any(leak["type"] == "OCR_UNVERIFIED_REGION" for leak in res["leaks"])


class RegionReader:
    """Reads a crop as one word whose box is the crop's ink: a targeted re-read that works."""
    name, available = "region", True

    def __init__(self, text):
        self.text, self.calls = text, 0

    def recognize(self, image):
        from app.multimodal.visual import OcrWord
        self.calls += 1
        arr = np.asarray(image)
        ys, xs = np.nonzero(arr.mean(axis=2) < 128)
        if not len(xs):
            return []
        box = (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))
        return [OcrWord(self.text, box, .9, 0, len(self.text))]


class SkipsThenRegion(PixelEngine):
    """Full-page pass drops one word (as Tesseract's layout analysis drops a line); a targeted
    re-read of that region reads it."""
    def __init__(self, missed, **k):
        super().__init__(words=[w for w in FORM if w[0] != missed], **k)
        self.reader = RegionReader(missed)

    def region_reader(self):
        return self.reader


def test_region_reread_recovers_text_the_page_pass_dropped_when_masking(tmp_path, ocr_on):
    # Without the re-read this page is blocked (a quarter of its text unexplained); with it the
    # email is read, detected and redacted like any other word.
    engine = SkipsThenRegion("jane.doe@example.com")
    ocr.set_engine(engine, verify_engines=[PixelEngine()])
    res, out = _run(tmp_path)
    assert res["success"], res
    assert engine.reader.calls == 1 and res["replacements_made"] >= 2
    assert "ocr_unrecognized_regions_redacted" not in res["warnings"]


def test_region_reread_recovers_text_no_verification_view_read(tmp_path, ocr_on):
    verifier = SkipsThenRegion("review")
    ocr.set_engine(PixelEngine(), verify_engines=[verifier])
    res, out = _run(tmp_path)
    assert res["success"], res
    assert verifier.reader.calls == 1
    reread = PdfHandler().extract_for_verify(str(out))
    assert ("ocr", 0, "regions") in {s.key for s in reread.segments}       # re-read text is verified too


def test_region_reread_text_goes_through_the_detectors(tmp_path, ocr_on):
    # The verifier's page pass misses a word, and the targeted re-read finds PII there: blocked.
    verifier = SkipsThenRegion("review")
    verifier.reader = RegionReader("leak@example.com")
    ocr.set_engine(PixelEngine(), verify_engines=[verifier])
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert any(leak.get("label") == "EMAIL" for leak in res["leaks"])


def test_verify_region_read_by_any_view_counts_as_verified(tmp_path, ocr_on):
    partial = PixelEngine(words=[w for w in FORM if w[0] != "review"])
    ocr.set_engine(PixelEngine(), verify_engines=[partial, PixelEngine()])
    res, out = _run(tmp_path)
    assert res["success"], res


# ======================================================== 5. OCR execution timeout
def test_page_timeout_is_passed_to_the_engine_and_blocks(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setenv("DLP_OCR_PAGE_TIMEOUT_S", "7")
    engine = TimeoutEngine()
    ocr.set_engine(engine)
    res, out = _run(tmp_path, pages=2)
    _assert_failed_closed(res, out)
    assert "ocr_timeout" in res["blockers"]
    assert engine.calls == 1 and 0 < engine.timeouts[0] <= 7      # stopped at the first page


def test_in_process_engine_overrunning_its_page_timeout_blocks(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setenv("DLP_OCR_PAGE_TIMEOUT_S", "0.1")
    ocr.set_engine(SlowEngine(0.3))
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert "ocr_timeout" in res["blockers"]


def test_document_budget_stops_a_long_document(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setattr(ocr, "OCR_DOC_TIMEOUT_S", 0.5)
    engine = SlowEngine(0.3)
    ocr.set_engine(engine)
    res, out = _run(tmp_path, pages=4)
    _assert_failed_closed(res, out)
    assert "ocr_timeout" in res["blockers"]


def test_document_budget_is_shared_by_masking_and_verification(tmp_path, ocr_on, monkeypatch):
    # Each pass alone fits the budget; together they do not. Verification must not get a fresh one.
    monkeypatch.setattr(ocr, "OCR_DOC_TIMEOUT_S", 0.5)
    ocr.set_engine(SlowEngine(0.3))
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert any(leak.get("blocker") == "ocr_timeout" for leak in res["leaks"])


def test_nested_budget_never_extends_the_outer_one():
    with ocr.ocr_budget(1.0):
        with ocr.ocr_budget(100.0):
            assert ocr.budget_remaining() <= 1.0
    assert ocr.budget_remaining() is None


# ======================================================== 5+6. real engine code path, fake binary
FAKE_TESSERACT = r"""#!/bin/sh
case "$1" in
  --version) echo "tesseract 5.3.4"; exit 0 ;;
  --list-langs) printf 'List of available languages (2):\neng\nara\n'; exit 0 ;;
esac
ls -ld "$TMPDIR" > "$FAKE_LOG"
echo "$TMPDIR" >> "$FAKE_LOG"
echo "fake page bytes" > "$TMPDIR/page_copy.png"    # what a careless engine does with the page
[ "$FAKE_MODE" = "hang" ] && exec sleep 30            # never reads stdin
cat > /dev/null
case "$FAKE_MODE" in
  sleep) exec sleep 30 ;;
  fail) exit 3 ;;
esac
printf 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
printf '5\t1\t1\t1\t1\t1\t10\t10\t50\t20\t96.5\tHello\n'
printf '1\t1\t0\t0\t0\t0\t0\t0\t100\t40\t-1\t\n'
"""


@pytest.fixture
def fake_tesseract(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("POSIX shell script")
    exe = tmp_path / "bin" / "tesseract"
    exe.parent.mkdir()
    exe.write_text(FAKE_TESSERACT)
    exe.chmod(0o755)
    log = tmp_path / "fake.log"
    monkeypatch.setenv("DLP_OCR_TESSERACT_CMD", str(exe))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.delenv("FAKE_MODE", raising=False)
    return log


def _page():
    return np.full((40, 100, 3), 255, np.uint8)


def _private_dir(log):
    lines = log.read_text().splitlines()
    return lines[0], lines[1]                    # `ls -ld` line of the engine's TMPDIR, its path


def test_tesseract_temp_dir_is_private_and_removed_on_success(fake_tesseract):
    words = TesseractEngine(langs="eng+ara").recognize(_page())
    assert [w.text for w in words] == ["Hello"]
    ls_line, path = _private_dir(fake_tesseract)
    assert ls_line.startswith("drwx------")                       # owner only
    assert not os.path.exists(path)                               # gone, with the page copy in it
    assert os.path.dirname(path) == tempfile.gettempdir()


def test_tesseract_temp_dir_removed_on_engine_error(fake_tesseract, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "fail")
    with pytest.raises(OcrFailed, match="ocr_engine_error"):
        TesseractEngine(langs="eng").recognize(_page())
    assert not os.path.exists(_private_dir(fake_tesseract)[1])


def test_tesseract_timeout_kills_the_process_and_removes_the_temp_dir(fake_tesseract, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "sleep")
    t0 = time.monotonic()
    with pytest.raises(OcrTimeout):
        TesseractEngine(langs="eng").recognize(_page(), timeout=0.5)
    assert time.monotonic() - t0 < 10                             # killed, not waited out (sleep 30)
    assert not os.path.exists(_private_dir(fake_tesseract)[1])


def test_tesseract_page_timeout_comes_from_config(fake_tesseract, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "sleep")
    monkeypatch.setenv("DLP_OCR_PAGE_TIMEOUT_S", "0.3")
    with pytest.raises(OcrTimeout):
        TesseractEngine(langs="eng").recognize(_page())


def test_tesseract_temp_dir_removed_when_the_call_is_interrupted(fake_tesseract, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    engine = TesseractEngine(langs="eng")
    real = engines_mod.subprocess.Popen.communicate
    calls = {"n": 0}

    def interrupted(self, *a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            time.sleep(0.3)                                       # let the script create its file
            raise KeyboardInterrupt
        return real(self, *a, **k)
    monkeypatch.setattr(engines_mod.subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        engine.recognize(_page())
    assert not os.path.exists(_private_dir(fake_tesseract)[1])


def test_tesseract_timeout_in_the_pipeline_releases_nothing(tmp_path, ocr_on, fake_tesseract, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "sleep")
    monkeypatch.setenv("DLP_OCR_PAGE_TIMEOUT_S", "0.5")
    ocr.set_engine(TesseractEngine(langs="eng"))
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert "ocr_timeout" in res["blockers"]
    assert not os.path.exists(_private_dir(fake_tesseract)[1])


def test_tesseract_output_must_parse():
    with pytest.raises(OcrFailed):
        parse_tsv("not tsv at all")
    assert parse_tsv("level\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t2\t3\t4\t-1\t\n") == []


@pytest.mark.ocr_native
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_real_tesseract_writes_nothing_to_the_temp_dir(monkeypatch, tmp_path):
    # Point every temp location at an empty directory we can watch: nothing may be left in it,
    # and no pytesseract-style tess_* file may appear in the system temp dir either.
    watch = tmp_path / "tmp"
    watch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(watch))
    before = set(os.listdir(watch))
    engine = TesseractEngine(langs="eng")
    from PIL import ImageDraw, ImageFont
    img = Image.new("RGB", (800, 200), "white")
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 40)
        ImageDraw.Draw(img).text((20, 50), "Card 4111 1111 1111 1111", font=font, fill="black")
    except OSError:
        pytest.skip("DejaVuSans not available")
    words = engine.recognize(np.asarray(img))
    assert any("4111" in w.text for w in words)
    assert set(os.listdir(watch)) == before


@pytest.mark.ocr_native
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_real_tesseract_timeout_raises(monkeypatch):
    engine = TesseractEngine(langs="eng")
    big = np.full((3000, 3000, 3), 255, np.uint8)
    big[::40, :] = 0                                               # enough layout to keep it busy
    with pytest.raises(OcrTimeout):
        engine.recognize(big, timeout=0.01)


# ======================================================== 8. production vs experimental engines
class FakeExperimental:
    name = "rapidocr"
    available = True
    experimental = True
    built = 0

    def __init__(self, **kwargs):
        FakeExperimental.built += 1


def test_experimental_engine_is_refused_by_default(monkeypatch):
    monkeypatch.delenv("DLP_OCR_ALLOW_EXPERIMENTAL", raising=False)
    monkeypatch.setitem(engines_mod.ENGINES, "rapidocr", FakeExperimental)
    FakeExperimental.built = 0
    for name in sorted(engines_mod.EXPERIMENTAL_ENGINES):
        with pytest.raises(OcrUnavailable, match="ocr_engine_not_validated"):
            create_engine(name)
    assert FakeExperimental.built == 0                             # refused before it is even built
    assert engines_mod.PRODUCTION_ENGINES == {"tesseract"}


def test_experimental_engine_needs_an_explicit_opt_in(monkeypatch):
    monkeypatch.setitem(engines_mod.ENGINES, "rapidocr", FakeExperimental)
    monkeypatch.setenv("DLP_OCR_ALLOW_EXPERIMENTAL", "true")
    assert isinstance(create_engine("rapidocr"), FakeExperimental)
    monkeypatch.setenv("DLP_OCR_ALLOW_EXPERIMENTAL", "false")
    assert isinstance(create_engine("rapidocr", allow_experimental=True), FakeExperimental)   # the benchmark


def test_unvalidated_engine_configured_for_the_pipeline_blocks(tmp_path, ocr_on, monkeypatch):
    monkeypatch.setenv("DLP_OCR_ENGINE", "doctr")
    monkeypatch.delenv("DLP_OCR_ALLOW_EXPERIMENTAL", raising=False)
    ocr.set_engine(None)
    res, out = _run(tmp_path)
    _assert_failed_closed(res, out)
    assert "ocr_engine_not_validated" in res["blockers"]


def test_strict_mode_refuses_an_opted_in_experimental_engine(tmp_path, ocr_on):
    engine = PixelEngine()
    engine.experimental = True
    ocr.set_engine(engine)
    res, out = _run(tmp_path, pipeline=_strict_pipeline())
    _assert_failed_closed(res, out)
    assert "ocr_engine_experimental" in res["blockers"]


def test_non_strict_mode_warns_about_an_experimental_engine(tmp_path, ocr_on):
    engine = PixelEngine()
    engine.experimental = True
    ocr.set_engine(engine)
    res, out = _run(tmp_path)
    assert res["success"] and "ocr_engine_experimental" in res["warnings"]
