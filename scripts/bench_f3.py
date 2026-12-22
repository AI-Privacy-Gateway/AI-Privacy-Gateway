#!/usr/bin/env python3
"""Latency and memory benchmark for the F3 image path (OCR + faces + codes + signatures).

Renders synthetic documents (no real people or real data) at the sizes the gateway sees, runs
the masking scan (`scan_image`: OCR with the ADR 0002 rules, region re-reads, faces, codes,
signatures) and the painter on each, then one full pipeline run (masking, write, and the
verification pass with every verification view). Reports per-stage latency and peak memory.
Each case runs in a fresh subprocess so peak RSS is per case; Tesseract's own peak is measured
separately (it runs as a child process).

    DLP_OCR_ENABLED=1 python scripts/bench_f3.py --repeat 3 > bench.json

Needs the F3 extra (requirements-multimodal.txt), Tesseract and the pinned YuNet model.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CASES = {
    "receipt_800x1200": (800, 1200, 28),
    "screenshot_1170x2532": (1170, 2532, 40),
    "a4_150dpi_1240x1754": (1240, 1754, 45),
    "a4_300dpi_2480x3508": (2480, 3508, 45),
}
LINES = [
    "Customer: Jane Example", "Email: jane@example.com", "Card: 4111 1111 1111 1111",
    "Invoice 2026-0042  Amount 1,250.00 EGP", "Phone +20 100 000 0000", "Thank you for your order",
]


def render(width: int, height: int, lines: int):
    import cv2
    import numpy as np

    img = np.full((height, width, 3), 255, np.uint8)
    scale = width / 1400
    step = max(30, int(height / (lines + 4)))
    for i in range(lines):
        cv2.putText(img, LINES[i % len(LINES)], (int(40 * scale) + 10, step * (i + 1)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0 * scale + 0.3, (0, 0, 0), max(1, int(2 * scale)))
    qr = cv2.QRCodeEncoder.create().encode("ref:INV-2026-0042")
    qr = cv2.resize(qr, None, fx=max(3, int(5 * scale)), fy=max(3, int(5 * scale)), interpolation=cv2.INTER_NEAREST)
    y = height - qr.shape[0] - 40
    img[y:y + qr.shape[0], width - qr.shape[1] - 40:width - 40] = cv2.cvtColor(qr, cv2.COLOR_GRAY2BGR)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


def one_case(name: str, repeat: int) -> dict:
    sys.path[:0] = [str(REPO / "local-backend"), str(REPO / "packages")]
    os.environ.setdefault("DLP_OCR_ENABLED", "1")
    t = time.perf_counter()
    import cv2  # noqa: F401
    import_ms = (time.perf_counter() - t) * 1000

    from app.multimodal import ocr
    from app.multimodal.ocr import raster
    from app.multimodal.raster_image import paint_image, scan_image
    from app.multimodal.visual import metrics

    stages: dict[str, list[float]] = {}

    def observe(stage, started, regions=()):
        stages.setdefault(stage, []).append((time.perf_counter() - started) * 1000)

    def observe_ocr(started, status):
        stages.setdefault("ocr", []).append((time.perf_counter() - started) * 1000)

    metrics.observe, metrics.observe_ocr = observe, observe_ocr
    ocr.OCR_ENABLED = True
    width, height, lines = CASES[name]
    data = render(width, height, lines)
    totals = []
    words = 0
    for _ in range(repeat):
        t = time.perf_counter()
        scan = scan_image(data, 0, verify=False)
        if scan.blockers:
            raise SystemExit(f"benchmark image blocked: {scan.blockers}")
        t2 = time.perf_counter()
        paint_image(data, scan.page, raster.raster_boxes(scan.page, _NoEdits(), 0))
        stages.setdefault("paint", []).append((time.perf_counter() - t2) * 1000)
        totals.append((time.perf_counter() - t) * 1000)
        words = len(scan.page.ocr.ocr.words)
    return {
        "case": name, "pixels": width * height, "png_bytes": len(data), "ocr_words": words,
        "cv2_import_ms": round(import_ms, 1),
        "total_ms_median": round(statistics.median(totals), 1),
        "stages_ms_median": {k: round(statistics.median(v), 1) for k, v in stages.items()},
        "ocr_calls_per_scan": round(len(stages.get("ocr", [])) / max(1, repeat), 1),
        "end_to_end_ms": end_to_end(data),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        "tesseract_peak_rss_mb": tesseract_peak(data),
    }


class _NoEdits:
    edits: dict = {}


def end_to_end(data: bytes) -> float:
    """The whole pipeline (Tier 1 detection, write, output re-OCR + residual + face check)."""
    import tempfile

    from app.multimodal.pipeline import MultimodalPipeline
    from dlp_core import DetectionPipeline, DetectorSpec, FernetSealer, InMemoryVault, OffsetMasker
    from dlp_core.residual_scanner import scan
    from dlp_core.tier1 import Tier1Engine

    tier1 = DetectionPipeline([DetectorSpec(Tier1Engine(), critical=True)])
    pipe = MultimodalPipeline(lambda t: tier1.run(t), OffsetMasker(InMemoryVault(FernetSealer())), scan)
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.png"
        src.write_bytes(data)
        t = time.perf_counter()
        result = pipe.process(str(src), str(Path(td) / "out.png"))
        elapsed = (time.perf_counter() - t) * 1000
    if not result["success"]:
        raise SystemExit(f"benchmark document did not pass: {result['error']}")
    return round(elapsed, 1)


def tesseract_peak(data: bytes) -> float:
    """Tesseract's own peak RSS. It is measured from a minimal helper process: a child forked
    from this (large) process would report the parent's pre-exec memory as its own peak."""
    import tempfile

    helper = ("import resource,subprocess,sys;"
              "subprocess.run(['tesseract',sys.argv[1],'stdout','-l',sys.argv[2],'tsv'],capture_output=True);"
              "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)")
    with tempfile.NamedTemporaryFile(suffix=".png") as handle:
        handle.write(data)
        handle.flush()
        out = subprocess.run([sys.executable, "-I", "-c", helper, handle.name,
                              os.environ.get("DLP_OCR_LANGS", "eng+ara")],
                             capture_output=True, text=True, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return round(int(out.stdout.strip()) / 1024, 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--case", choices=sorted(CASES))
    args = ap.parse_args()
    if args.case:
        print(json.dumps(one_case(args.case, args.repeat)))
        return 0
    results = []
    for name in CASES:
        proc = subprocess.run([sys.executable, __file__, "--case", name, "--repeat", str(args.repeat)],
                              capture_output=True, text=True, check=True)
        results.append(json.loads(proc.stdout.strip().splitlines()[-1]))
    print(json.dumps({"cpu_count": os.cpu_count(), "langs": os.environ.get("DLP_OCR_LANGS", "eng+ara"),
                      "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
