# 0002 — Tesseract for F3 OCR; scanned PDF pages are redacted on the raster and flattened

- **Status:** proposed (all four engines measured; awaiting team review)
- **Date:** 2026-12-14
- **Owners:** Engineer B (F3, multimodal)
- **Related:** `local-backend/app/multimodal/ocr/`, `local-backend/app/multimodal/handlers/pdf.py`,
  `local-backend/app/multimodal/pipeline.py`, `local-backend/ocr_bench/`, `local-backend/tests/test_ocr_pdf.py`

## Context

Scanned PDFs and screenshots are rejected today. F3 must mask them locally instead, on CPU, in
the Windows/macOS/Linux installers, and it must read Arabic. What matters for a DLP gateway is
not general OCR accuracy but whether the PII on the page is read at all: a value the engine
cannot read can never be detected, so it leaks.

## Engine comparison

`python -m ocr_bench.run --engines tesseract,paddleocr,doctr,rapidocr --per-category 15 --threads 4`
(MLflow experiment `f3-ocr-engine-selection`, 2026-12-14). 90 synthetic pages, 15 per category:
clean and fax-quality English scans, Arabic scans, mixed Arabic/English scans, English and Arabic
chat screenshots; 300 dpi; 4 CPU threads; Windows laptop under WSL2 (Ubuntu 24.04); no GPU.

| Engine | PII read | PII exact | Arabic PII read | CER | Median s/page | p95 s/page | Load s | Peak RSS | Install* |
|---|---|---|---|---|---|---|---|---|---|
| **Tesseract 5.3.4** (eng+ara, noise-gated denoise) | **91.4%** | **90.1%** | **91.1%** | **0.098** | 2.09 | 2.35 | 2.6 | 1.1 GB | **104 MB** |
| PaddleOCR 3.8 (PP-OCRv5 server det + Arabic mobile rec, Paddle 3.2.2) | 71.0% | 69.5% | 50.7% | 0.394 | 13.06 | 14.15 | 18.1 | 7.2 GB | 1202 MB |
| docTR via OnnxTR (fast_base + crnn_vgg16_bn) | 74.2% | 64.7% | 59.6% | 0.473 | **0.40** | **0.47** | 1.9 | 1.8 GB | 422 MB |
| RapidOCR 1.4.4 (bundled PP-OCR models, ONNX Runtime) | 78.5% | 68.4% | 56.9% | 0.373 | 1.62 | 2.26 | 2.9 | 1.1 GB | 505 MB |

\*Measured with no backend venv present, so every figure includes numpy and Pillow. Inside the
product, numpy already ships with PyMuPDF; Tesseract then adds ≈ 33–50 MB (11.5 MB native binary,
libraries and `eng`/`ara` traineddata, plus Pillow and pytesseract).

PII read rate / character error rate by category:

| Engine | Clean EN scan | Fax-quality EN scan | Arabic scan | Mixed scan | EN screenshot | AR screenshot |
|---|---|---|---|---|---|---|
| Tesseract | 100% / 0.000 | 81% / 0.027 | **88%** / 0.032 | **99%** / 0.012 | 95% / 0.125 | **78%** / 0.394 |
| PaddleOCR | 100% / 0.000 | 97% / 0.234 | 60% / 0.400 | 66% / 0.480 | 65% / 0.287 | 0% / 0.964 |
| docTR | 96% / 0.006 | 78% / 0.035 | 60% / 0.700 | 70% / 0.849 | 92% / 0.398 | 33% / 0.850 |
| RapidOCR | 100% / 0.068 | **98%** / 0.057 | 51% / 0.738 | 71% / 0.429 | **98%** / 0.071 | 33% / 0.875 |

Selection rule (fixed before the run): an engine must read at least 90% of the PII on Arabic and
mixed pages; among those, the highest overall PII read rate wins, then lower latency, then a
smaller install. Only Tesseract meets the Arabic requirement.

What the other engines showed:

- **PaddleOCR** reads Arabic words well but drops the Latin-digit runs inside Arabic lines: on the
  smoke-test page the phone number, national ID and IBAN were missing entirely, while the words
  around them were read correctly. For a DLP gateway that is the worst failure mode, because those
  numbers are the PII. It is also 6× slower than Tesseract on CPU, needs 7 GB of RAM and adds
  1.2 GB. It is the strongest reader of fax-quality English (97%). It was run with the single Arabic
  recognition model on every page, as one engine would be in production; pairing it with a Latin
  model would help the English pages and double the cost. PaddlePaddle 3.3.x fails on CPU with
  `ConvertPirAttribute2RuntimeAttribute not support` (oneDNN regression); 3.2.2 works.
- **docTR** is the fastest by 5× but has no Arabic recognition model.
- **RapidOCR** is the best reader of noisy English scans and English screenshots, and weak on Arabic.
- Fairness: Tesseract runs with the noise-gated median filter tuned on this corpus; the other
  engines run with their defaults.

Findings that shaped the code, not only the choice:

- **Plain Tesseract fails on fax-quality scans**: 39% PII read, 22 s p95, one page 64 s. A 3×3
  median filter fixes it (92%, 2 s) but costs accuracy on clean Arabic pages, so it is gated on a
  noise estimate (`DLP_OCR_DENOISE_SIGMA`, default 3.0: clean scans measure ≈1.5, fax-quality ≈4.4).
- **Tesseract appends invisible RLM marks (U+200F)** to Latin words on mixed pages
  (`jane@example.com‏`). The adapter strips bidi controls before detection.
- **Tesseract's weak spots are fax-quality English scans (81%) and Arabic screenshots** (78%): dot confusions on 14–16 px text (`عبد`→`عيد`)
  and whole chat bubbles skipped. 2× upscaling helped Arabic (+2/18) and hurt English (−1/24) on 6
  samples each; left off until real screenshots are in the corpus.
- **Bidi reading order**: Arabic lines show phone numbers as `6140 686 108 20+`. Tesseract
  returns logical order (`+20 108 686 6140`); the `pii_exact` metric tracks this per engine.

## Decision

1. **Engine: Tesseract 5 with `eng+ara`, page segmentation mode 3, noise-gated median filter.**
   It is the only engine that meets the Arabic requirement, it has the best overall PII read rate,
   it is the smallest install, and word boxes and confidences are native (PaddleOCR and RapidOCR
   give line boxes that have to be split approximately). `DLP_OCR_ENGINE` switches to `rapidocr`,
   `paddleocr` or `doctr` without code changes.
2. **Scanned page = images plus (almost no text, or images covering ≥ 50% of the page).** The
   second condition catches scanner output with an invisible OCR text layer, which the
   character-level path would mask while the visible image still showed the PII.
3. **Redact on the raster, then replace the page.** The page is rendered at 300 dpi
   (`DLP_OCR_DPI`, lowered for oversized pages, `DLP_OCR_MAX_PIXELS`), OCR'd, masked through the
   same `SegmentMasker` (segment key `("ocr", page)`), painted, and swapped for a new page holding
   only that image. No text layer, original image object, link, annotation or thumbnail survives
   (`garbage=4` drops the orphaned objects; a test checks the original image stream is gone).
4. **Spans map to whole words, one padded box per line.** Character positions inside an OCR word
   are not reliable; cutting a word can leave readable glyphs. An edit with no word under it fails
   the file (`ocr_edit_unmappable`).
5. **Confidence.** A word under `DLP_OCR_MIN_WORD_CONFIDENCE` (0.5) is "unreadable" and is always
   blacked out. A page with more than `DLP_OCR_MAX_LOW_CONFIDENCE_RATIO` (15%) unreadable words, a
   mean below `DLP_OCR_MIN_MEAN_CONFIDENCE` (0.6), or no readable text is rejected
   (`ocr_low_confidence`, `ocr_no_text_found`). On the corpus, clean pages had 0% words under 0.5,
   noisy and Arabic pages up to 13%.
6. **Digit guard.** On OCR pages every run of ≥ `DLP_OCR_DIGIT_GUARD` (9) digits is blacked out
   whether or not a detector fired. Without it a fax-quality page leaked `4111 1111 1111 1111`,
   read as `4111111111111`, which neither the detectors nor the residual scanner recognise. It also
   covers two Tier 1 gaps found on the way (below). Cost: long amounts and reference numbers on
   scans are over-redacted; dates (8 digits) survive.
7. **Verification.** The output is OCR'd again with two views, the engine as configured and an
   always-denoised Tesseract (`DLP_OCR_VERIFY_VIEWS`), so the masking pass's blind spot is less
   likely to be the verifier's. The re-read text goes through the `ResidualScanner`, then the full
   detection pipeline (anything with a non-KEEP action is a leak, since raster pages carry no
   surrogates), then the digit guard. Any hit blocks the file.
8. **Fill colour: flat light grey (225), no label text.** Solid black boxes were read back as
   `11111111111` by the denoised view and blocked clean pages; a label like "PERSON" could be
   detected as content. Every pixel under a box is overwritten, so the colour affects nothing that leaks.
9. **Limits.** More than `DLP_OCR_MAX_PAGES` (50) scanned pages: `ocr_too_many_pages` (≈6 s per
   page end to end including verification). Engine missing: the old `scanned_or_image_only_page`
   blocker plus `ocr_unavailable`. `DLP_IMAGE_POLICY=block` still refuses scans (`images_present`):
   the documented meaning of `block` is "refuse documents that contain images".

Flag off (`DLP_OCR_ENABLED` unset), behaviour is unchanged; the existing suite passes untouched.

## Consequences

- OCR is an optional extra (`local-backend/requirements-ocr.txt` + the native binary). Installer
  owners ship `tesseract` + `libtesseract` + `leptonica` + `eng.traineddata` (4.1 MB) +
  `ara.traineddata` (1.4 MB), ≈ 11.5 MB on Linux, plus Pillow. `osd.traineddata` is not needed.
- End-to-end latency is ≈ 6 s per scanned page on 2 cores (render, OCR, mask, write, two
  verification passes). The verifier's second view is a third of that; it can be turned off.
- pytesseract hands the image to the binary through a temporary file. The gateway itself keeps
  unredacted rasters in memory; switching to `tesserocr` (C API) would remove the temp file.
- Faces, signatures, QR codes and barcodes on scanned pages are not inspected yet; results carry
  `visual_pii_not_inspected` until the visual detectors land.

## Alternatives considered

- **RapidOCR / PP-OCR on ONNX Runtime.** Better than plain Tesseract on fax-quality scans (69% vs
  39%), but the wheel's bundled models do not read Arabic (57%), it is ~10× larger and ~2× slower,
  and it only gives line boxes. Kept as a selectable engine.
- **PaddleOCR with the Arabic model.** Measured: 50.7% Arabic PII read (drops digits inside Arabic
  lines), 13 s per page, 7.2 GB RAM, 1.2 GB install. Rejected.
- **docTR.** Fastest (0.4 s per page) but no Arabic recognition model; would need a second engine
  for Arabic pages.
- **Overlaying boxes on the original PDF page** instead of replacing it. Rejected: the original
  image object stays in the file, and an invisible text layer survives unless removed separately.
- **Redacting partial words by character width.** Rejected: OCR character positions inside a word
  are unreliable, and a partly covered word can stay readable.
- **Rejecting any page with a low-confidence word.** Rejected: every fax-quality and most Arabic
  pages have a few; blacking those words out keeps the page safe and usable.

## Tier 1 gaps found (for the detection owners)

Reproducible on plain text, independent of OCR:
- a phone number after an Arabic label is not detected: `رقم الهاتف: +20 109 161 4374`;
- Egyptian national IDs (14 digits) are not detected in English or Arabic context.
The digit guard covers both on scanned pages only.

## Open items

- Add real consented scans, phone photos and screenshots to the corpus (print the synthetic pages
  and rescan or photograph them) and re-confirm the choice and the thresholds.
- Fax-quality English (Tesseract 81%) is where a second engine would help most: RapidOCR reads
  98% there. A fallback pass on pages with low Tesseract confidence is worth measuring.
- Test `tessdata_best` models (larger, often more accurate on Arabic) against the `fast` ones measured here.
- Images inside Word/Excel and standalone PNG/JPG/WebP reuse `OcrPage` and the verifier (image handler task).
