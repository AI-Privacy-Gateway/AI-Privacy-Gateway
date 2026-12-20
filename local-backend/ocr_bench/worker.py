"""Run ONE engine over the corpus in its own process and write JSON results.

A separate process per engine gives a clean peak-memory number and stops one engine's crash
or thread pool from affecting another. Uses the production engine wrappers and the production
adapter (app.multimodal.ocr), so the bake-off measures the code that ships.

    python -m ocr_bench.worker --engine tesseract --corpus DIR --out FILE.json [--dpi 300]
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent / "packages")]

from ocr_bench import corpus, metrics  # noqa: E402

ENGINE_KWARGS = {
    "tesseract": {"langs": "eng+ara"},
    "paddleocr": {"lang": "ar"},      # PP-OCR Arabic rec model; it also reads Latin and digits
}


def _peak_rss_mb() -> float:
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss   # tesseract runs as a child
    return (own + kids) / 1024.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    args = ap.parse_args()

    from app.multimodal.ocr.adapter import OcrText
    from app.multimodal.ocr.base import OcrUnavailable
    from app.multimodal.ocr.engines import create_engine

    out: dict = {"engine": args.engine, "status": "ok", "samples": []}
    samples = corpus.load(args.corpus)
    try:
        t0 = time.perf_counter()
        engine = create_engine(args.engine, allow_experimental=True, **ENGINE_KWARGS.get(args.engine, {}))  # the benchmark compares them all
        engine.recognize(corpus.load_image(args.corpus, samples[0], args.dpi))            # warm-up: first call loads lazy state
        out["load_s"] = time.perf_counter() - t0
        out["version"] = str(getattr(engine, "version", "unknown"))
        out["params"] = {k: str(v) for k, v in ENGINE_KWARGS.get(args.engine, {}).items()}
        for s in samples:
            image = corpus.load_image(args.corpus, s, args.dpi)   # one page in memory at a time
            t = time.perf_counter()
            text = OcrText.from_words(engine.recognize(image)).text
            dt = time.perf_counter() - t
            out["samples"].append({"id": s.id, "category": s.category, "language": s.language,
                                   "seconds": dt, "ocr_text": text, **metrics.score_sample(s.text, s.pii, text)})
    except OcrUnavailable as exc:
        out.update(status="skipped", reason=str(exc))
    except Exception as exc:  # noqa: BLE001
        out.update(status="error", reason=f"{type(exc).__name__}: {exc}", trace=traceback.format_exc()[-2000:])
    out["peak_rss_mb"] = _peak_rss_mb()
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
