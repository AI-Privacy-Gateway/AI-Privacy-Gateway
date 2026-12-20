"""Concrete OCR engines behind the `OcrEngine` protocol.

Every engine is an optional extra: nothing here imports an OCR library at module import time.
The library is imported when the engine is constructed, and a missing library raises
`OcrUnavailable` so the caller fails closed.

Engines return `OcrWord`s in reading order (right-to-left inside Arabic lines, as the engine
reports it). `char_start`/`char_end` are provisional; `OcrText.from_words` rewrites them to
match the joined text it hands to the detectors.

`recognize` accepts a path or an RGB uint8 array. The PDF handler passes arrays, and Tesseract
gets the page over a pipe, so an unredacted page image is never written to disk.

Selection: DLP_OCR_ENGINE (default `tesseract`), DLP_OCR_LANGS (default `eng+ara`). Only
PRODUCTION_ENGINES are accepted by default; the others are benchmark engines that failed the
Arabic requirement and need DLP_OCR_ALLOW_EXPERIMENTAL (refused in strict mode regardless).
Timeouts: DLP_OCR_PAGE_TIMEOUT_S per call (Tesseract is killed when it runs over).
The choice and its evidence are in docs/adr/0002-ocr-engine-and-scanned-pdf-redaction.md.
"""
from __future__ import annotations

import copy
import io
import logging
import os
import shutil
import signal
import stat
import subprocess
import tempfile
from typing import Any, Callable, Sequence, Union

from app.multimodal.visual.types import OcrWord

from .base import OcrFailed, OcrTimeout, OcrUnavailable

_LOG = logging.getLogger("doppel.ocr")

ImageInput = Union[str, Any]  # path or numpy.ndarray (H, W, 3) uint8 RGB

DEFAULT_ENGINE = "tesseract"
DEFAULT_LANGS = "eng+ara"


def _as_array(image: ImageInput):
    import numpy as np
    if isinstance(image, (str, os.PathLike)):
        from PIL import Image
        with Image.open(image) as im:
            return np.asarray(im.convert("RGB"))
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    if arr.ndim != 3 or arr.shape[2] != 3 or arr.dtype != np.uint8:
        raise ValueError("image must be an RGB uint8 array")
    return arr


def _word(text: str, x0: float, y0: float, x1: float, y1: float, conf: float) -> OcrWord | None:
    text = text.strip()
    if not text or x1 <= x0 or y1 <= y0:
        return None
    return OcrWord(text, (max(0.0, x0), max(0.0, y0), x1, y1), min(1.0, max(0.0, conf)), 0, len(text))


def _split_line(text: str, box: Sequence[float], conf: float) -> list[OcrWord]:
    """Engines that only give line boxes: split into whitespace tokens with boxes proportional
    to character count. Approximate by design; the redaction writer pads every box."""
    x0, y0, x1, y1 = box
    tokens = text.split()
    total = sum(len(t) for t in tokens) + max(0, len(tokens) - 1)
    if not tokens or total == 0:
        return []
    rtl = any("֐" <= ch <= "ࣿ" for ch in text)
    width, pos, out = x1 - x0, 0, []
    for t in tokens:
        a, b = pos / total, (pos + len(t)) / total
        bx0, bx1 = (x1 - b * width, x1 - a * width) if rtl else (x0 + a * width, x0 + b * width)
        w = _word(t, bx0, y0, bx1, y1, conf)
        if w:
            out.append(w)
        pos += len(t) + 1
    return out


def noise_sigma(gray) -> float:
    """Robust noise estimate: MAD of (image - 3x3 median), on a half-size copy for speed.
    Office scans sit near 1.5, fax-quality scans above 4, rendered screenshots at 0."""
    import numpy as np
    from PIL import ImageFilter
    if gray.width > 2000:
        gray = gray.resize((gray.width // 2, gray.height // 2))
    x = np.asarray(gray, np.int16)
    d = (x - np.asarray(gray.filter(ImageFilter.MedianFilter(3)), np.int16)).ravel()
    return float(1.4826 * np.median(np.abs(d - np.median(d))))


def denoise_if_noisy(arr, threshold: float):
    """3x3 median + autocontrast, only for noisy pages. On fax-quality scans it lifted
    Tesseract's PII read rate from 39% to 92% and cut the slowest page from 64 s to 2 s; on
    clean Arabic pages it costs accuracy, hence the noise gate (docs/adr/0002-ocr-engine-and-scanned-pdf-redaction.md)."""
    from PIL import Image, ImageFilter, ImageOps
    gray = Image.fromarray(arr).convert("L")
    if noise_sigma(gray) <= threshold:
        return Image.fromarray(arr)
    return ImageOps.autocontrast(gray.filter(ImageFilter.MedianFilter(3)))


def page_timeout() -> float:
    """Seconds one OCR call may run (DLP_OCR_PAGE_TIMEOUT_S, default 60)."""
    try:
        return max(0.1, float(os.environ.get("DLP_OCR_PAGE_TIMEOUT_S", "60")))
    except ValueError:
        return 60.0


def _tesseract_cmd() -> str | None:
    return os.environ.get("DLP_OCR_TESSERACT_CMD") or shutil.which("tesseract")


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the engine and anything it spawned (it runs in its own process group)."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass


def run_private(args: Sequence[str], stdin: bytes | None, timeout: float | None) -> tuple[int, bytes]:
    """Run an OCR binary with the page on stdin and the result on stdout.

    Privacy: the gateway writes no file. In case the engine or a library under it does create
    temporary files, TMPDIR/TMP/TEMP point at a fresh owner-only (0700) directory that is removed
    in `finally`, on success, error, timeout or interrupt alike, and the process's cwd is that
    directory too. On timeout the whole process group is killed before the directory goes.
    stderr is discarded unread: engines echo recognised text in some error messages."""
    tmp = tempfile.mkdtemp(prefix="doppel-ocr-")            # mkdtemp: mode 0700, unique name
    try:
        os.chmod(tmp, stat.S_IRWXU)
        env = {**os.environ, "TMPDIR": tmp, "TMP": tmp, "TEMP": tmp, "OMP_THREAD_LIMIT": os.environ.get("OMP_THREAD_LIMIT", "1")}
        popen_kw: dict[str, Any] = {"start_new_session": True} if os.name == "posix" else {}
        try:
            proc = subprocess.Popen(list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, cwd=tmp, env=env, **popen_kw)
        except OSError as exc:
            raise OcrUnavailable("tesseract_not_installed") from exc
        try:
            out, _ = proc.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            proc.communicate()
            raise OcrTimeout("ocr_timeout") from None
        except BaseException:
            _kill_group(proc)
            proc.communicate()
            raise
        return proc.returncode, out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def parse_tsv(tsv: str) -> list[OcrWord]:
    """Tesseract's TSV output -> words. Rows with conf < 0 are layout rows, not words."""
    rows = tsv.splitlines()
    if not rows or not rows[0].startswith("level"):
        raise OcrFailed("ocr_output_unparsable")
    head = rows[0].split("\t")
    try:
        ix = {k: head.index(k) for k in ("left", "top", "width", "height", "conf", "text")}
    except ValueError:
        raise OcrFailed("ocr_output_unparsable") from None
    words: list[OcrWord] = []
    for row in rows[1:]:
        cols = row.split("\t")
        if len(cols) <= ix["text"]:
            continue
        try:
            conf = float(cols[ix["conf"]])
            x, y, w, h = (float(cols[ix[k]]) for k in ("left", "top", "width", "height"))
        except ValueError:
            raise OcrFailed("ocr_output_unparsable") from None
        text = cols[ix["text"]]
        if conf < 0 or not text.strip():
            continue
        ow = _word(text, x, y, x + w, y + h, conf / 100.0)
        if ow:
            words.append(ow)
    return words


class TesseractEngine:
    """Tesseract 5 (LSTM), called as a subprocess: page in on stdin (PNG), TSV out on stdout.

    Not through pytesseract: pytesseract saves the image as /tmp/tess_*_input.PNG with umask
    permissions (usually world-readable) and leaves it behind if the gateway is killed. Here the
    unredacted page never touches disk (see `run_private`). Word boxes and confidences are native.
    `DLP_OCR_TESSERACT_CMD` overrides the binary (bundled installs)."""

    name = "tesseract"
    experimental = False

    def __init__(self, langs: str = DEFAULT_LANGS, psm: int = 3, denoise_sigma: float | None = None) -> None:
        self.denoise_sigma = float(os.environ.get("DLP_OCR_DENOISE_SIGMA", "3.0")) if denoise_sigma is None else denoise_sigma
        cmd = _tesseract_cmd()
        if not cmd:
            raise OcrUnavailable("tesseract_not_installed")
        try:
            rc, out = run_private([cmd, "--version"], None, 30)
            version = out.decode("utf-8", "replace").split("\n", 1)[0].replace("tesseract", "").strip()
            rc2, langs_out = run_private([cmd, "--list-langs"], None, 30)
        except (OcrTimeout, OcrUnavailable) as exc:
            raise OcrUnavailable("tesseract_not_installed") from exc
        if rc or rc2 or not version:
            raise OcrUnavailable("tesseract_not_installed")
        have = {ln.strip() for ln in langs_out.decode("utf-8", "replace").splitlines()[1:] if ln.strip()}
        if [lang for lang in langs.split("+") if lang not in have]:
            raise OcrUnavailable("tesseract_language_missing")
        self.cmd = cmd
        self.langs, self.psm, self.version = langs, psm, version
        self.available = True

    def region_reader(self) -> "TesseractEngine":
        """The same engine reading a crop as one block of text (psm 6): used for a targeted
        re-read of regions the full-page layout analysis skipped."""
        clone = copy.copy(self)
        clone.psm = 6
        return clone

    def recognize(self, image: ImageInput, timeout: float | None = None) -> Sequence[OcrWord]:
        arr = _as_array(image)
        buf = io.BytesIO()
        denoise_if_noisy(arr, self.denoise_sigma).save(buf, "PNG")     # in memory only
        rc, out = run_private([self.cmd, "stdin", "stdout", "-l", self.langs, "--psm", str(self.psm), "tsv"],
                              buf.getvalue(), page_timeout() if timeout is None else timeout)
        if rc != 0:
            raise OcrFailed("ocr_engine_error")
        return parse_tsv(out.decode("utf-8", "replace"))


class RapidOcrEngine:
    """PaddleOCR PP-OCR models on ONNX Runtime (rapidocr_onnxruntime). Line boxes only.
    EXPERIMENTAL: benchmark only, fails the Arabic requirement (ADR 0002)."""

    name = "rapidocr"
    experimental = True

    def __init__(self, **kwargs: Any) -> None:
        try:
            from importlib.metadata import version
            from rapidocr_onnxruntime import RapidOCR
        except Exception as exc:  # noqa: BLE001
            raise OcrUnavailable("rapidocr_not_installed") from exc
        self._ocr = RapidOCR(**kwargs)
        self.version = version("rapidocr_onnxruntime")
        self.available = True

    def recognize(self, image: ImageInput) -> Sequence[OcrWord]:
        arr = _as_array(image)
        result, _ = self._ocr(arr[:, :, ::-1].copy())   # BGR in
        words: list[OcrWord] = []
        for box, text, score in result or []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            words += _split_line(str(text), (min(xs), min(ys), max(xs), max(ys)), float(score))
        return words


class PaddleOcrEngine:
    """PaddleOCR 3.x on Paddle Inference. Needs the model hosts reachable on first run."""

    name = "paddleocr"
    experimental = True       # benchmark only: drops digits inside Arabic lines (ADR 0002)

    def __init__(self, lang: str = "ar") -> None:
        try:
            from paddleocr import PaddleOCR
            import paddleocr as mod
        except Exception as exc:  # noqa: BLE001
            raise OcrUnavailable("paddleocr_not_installed") from exc
        try:
            self._ocr = PaddleOCR(lang=lang, use_doc_orientation_classify=False,
                                  use_doc_unwarping=False, use_textline_orientation=False)
        except Exception as exc:  # noqa: BLE001 - usually the model download
            raise OcrUnavailable("paddleocr_model_unavailable") from exc
        self.version = getattr(mod, "__version__", "unknown")
        self.lang = lang
        self.available = True

    def recognize(self, image: ImageInput) -> Sequence[OcrWord]:
        arr = _as_array(image)
        words: list[OcrWord] = []
        for res in self._ocr.predict(arr[:, :, ::-1].copy()):
            r = res.json.get("res", res) if hasattr(res, "json") else res
            for text, score, poly in zip(r["rec_texts"], r["rec_scores"], r["rec_polys"]):
                xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
                words += _split_line(str(text), (min(xs), min(ys), max(xs), max(ys)), float(score))
        return words


class DoctrEngine:
    """docTR (PyTorch) or OnnxTR (same models on ONNX Runtime), whichever is installed."""

    name = "doctr"
    experimental = True       # benchmark only: no Arabic recognition model (ADR 0002)

    def __init__(self) -> None:
        predictor: Callable | None = None
        for module in ("onnxtr.models", "doctr.models"):
            try:
                mod = __import__(module, fromlist=["ocr_predictor"])
                predictor = mod.ocr_predictor(det_arch="fast_base", reco_arch="crnn_vgg16_bn")
                self.backend = module.split(".")[0]
                break
            except ImportError:
                continue
            except Exception as exc:  # noqa: BLE001 - model download
                raise OcrUnavailable("doctr_model_unavailable") from exc
        if predictor is None:
            raise OcrUnavailable("doctr_not_installed")
        self._predict = predictor
        self.version = self.backend
        self.available = True

    def recognize(self, image: ImageInput) -> Sequence[OcrWord]:
        arr = _as_array(image)
        h, w = arr.shape[:2]
        page = self._predict([arr]).export()["pages"][0]
        words: list[OcrWord] = []
        for block in page["blocks"]:
            for line in block["lines"]:
                for wd in line["words"]:
                    (x0, y0), (x1, y1) = wd["geometry"]
                    ow = _word(wd["value"], x0 * w, y0 * h, x1 * w, y1 * h, float(wd["confidence"]))
                    if ow:
                        words.append(ow)
        return words


ENGINES: dict[str, Callable[..., Any]] = {
    "tesseract": TesseractEngine,
    "rapidocr": RapidOcrEngine,
    "paddleocr": PaddleOcrEngine,
    "doctr": DoctrEngine,
}

#: Engines validated for production against ADR 0002's selection rule (>= 90% of the PII read on
#: Arabic and mixed pages). Everything else in ENGINES is benchmark/experimental only.
PRODUCTION_ENGINES = frozenset({"tesseract"})
EXPERIMENTAL_ENGINES = frozenset(ENGINES) - PRODUCTION_ENGINES

_TRUE = {"1", "true", "yes", "on"}


def experimental_allowed() -> bool:
    """DLP_OCR_ALLOW_EXPERIMENTAL: opt in to an engine that has not been validated. Default off.
    Even when on, a strict-mode pipeline refuses the file (`ocr_engine_experimental`)."""
    return os.environ.get("DLP_OCR_ALLOW_EXPERIMENTAL", "").strip().lower() in _TRUE


def create_engine(name: str | None = None, *, allow_experimental: bool | None = None, **kwargs: Any):
    """Build the configured engine. Raises OcrUnavailable (never ImportError) on any failure.

    An experimental engine is refused (`ocr_engine_not_validated`) unless the operator opted in
    with DLP_OCR_ALLOW_EXPERIMENTAL, or the caller is the benchmark (allow_experimental=True)."""
    name = (name or os.environ.get("DLP_OCR_ENGINE", DEFAULT_ENGINE)).strip().lower()
    factory = ENGINES.get(name)
    if factory is None:
        raise OcrUnavailable("unknown_ocr_engine")
    if name in EXPERIMENTAL_ENGINES:
        if not (experimental_allowed() if allow_experimental is None else allow_experimental):
            raise OcrUnavailable("ocr_engine_not_validated")
        _LOG.warning("OCR engine %s is experimental (benchmark only, not validated for Arabic); "
                     "strict mode refuses files OCR'd with it", name)
    if name == "tesseract" and "langs" not in kwargs:
        kwargs["langs"] = os.environ.get("DLP_OCR_LANGS", DEFAULT_LANGS)
    return factory(**kwargs)


__all__ = ["DoctrEngine", "ENGINES", "EXPERIMENTAL_ENGINES", "PRODUCTION_ENGINES", "PaddleOcrEngine",
           "RapidOcrEngine", "TesseractEngine", "create_engine", "experimental_allowed", "page_timeout",
           "parse_tsv", "run_private"]
