"""OCR engine bake-off for F3 (scanned PDFs, screenshots, Arabic).

Generates a synthetic, labelled corpus (no real PII), runs each candidate engine in its own
process, scores it and tracks every run in MLflow.

    python -m ocr_bench.run --engines tesseract,rapidocr,paddleocr,doctr

See ocr_bench/README.md.
"""
