# 0002 — Tesseract for F3 OCR; scanned PDF pages are redacted on the raster and flattened

- **Status:** proposed (all four engines measured; revised after the PR #4 review)
- **Date:** 2026-12-14, revised 2026-12-20 (fail-closed verification, ink coverage, timeouts,
  temporary files, engine allow-list, protection guarantees)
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
   give line boxes that have to be split approximately). Tesseract is the only **production**
   engine (`PRODUCTION_ENGINES` in `ocr/engines.py`). `rapidocr`, `paddleocr` and `doctr` failed
   the Arabic requirement and are **experimental / benchmark-only**: `DLP_OCR_ENGINE` set to one of
   them is refused (`ocr_engine_not_validated`, the file is blocked) unless the operator also sets
   `DLP_OCR_ALLOW_EXPERIMENTAL=true`; even then the result carries `ocr_engine_experimental` and a
   strict-mode pipeline (`DLP_FILE_STRICT`, the default) refuses the file. The benchmark builds
   them with `allow_experimental=True`.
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
   mean below `DLP_OCR_MIN_MEAN_CONFIDENCE` (0.6), or ink but no readable text is rejected
   (`ocr_low_confidence`, `ocr_no_text_found`). On the corpus, clean pages had 0% words under 0.5,
   noisy and Arabic pages up to 13%. A page with no ink at all is blank and passes (`ocr_blank_page`).
5b. **Ink coverage: text OCR missed entirely.** Confidence only scores the words the engine
   returned; a line the engine skipped has no word and lowers no score. `ink_coverage`
   (`ocr/redact.py`) binarises the page (grey < `DLP_OCR_INK_THRESHOLD`, 160; the redaction fill is
   225, so it is background), removes the ink under the padded word boxes, and groups what is left
   into connected regions on a ≈1.4 pt grid. A region 4–48 pt tall and at least 2 pt wide is
   *text-like*; thinner ink (rules, dust, punctuation) is ignored and taller ink (photos, logos,
   large signatures) is counted as a graphic. Unexplained text-like regions first get a **targeted
   re-read** (the crop alone, Tesseract `--psm 6`): full-page layout analysis sometimes drops a
   whole line, which a block-mode read of the crop recovers, so those words are detected like any
   other. What is still unexplained is **blacked out** (`ocr_unrecognized_regions_redacted`), and a
   page where word boxes explain less than `DLP_OCR_MIN_TEXT_COVERAGE` (85%) of the text-like ink
   is **rejected** (`ocr_low_text_coverage`).
6. **Digit guard.** On OCR pages every run of ≥ `DLP_OCR_DIGIT_GUARD` (9) digits is blacked out
   whether or not a detector fired. Without it a fax-quality page leaked `4111 1111 1111 1111`,
   read as `4111111111111`, which neither the detectors nor the residual scanner recognise. It also
   covers two Tier 1 gaps found on the way (below). Cost: long amounts and reference numbers on
   scans are over-redacted; dates (8 digits) survive.
7. **Verification fails closed: success means "verified clean", never "nothing found".** The
   output is OCR'd again with two views, the engine as configured and an always-denoised Tesseract
   (`DLP_OCR_VERIFY_VIEWS`), so the masking pass's blind spot is less likely to be the verifier's.
   In order:
   1. **Re-read blockers first.** If the verification extraction reports any blocker (OCR timeout,
      engine error or missing, too many pages, page too large, ...), the output was not fully
      read: `VERIFY_BLOCKED`, the file is not released. This is checked before any scanning.
   2. **Every scanned page needs a verdict.** Each page is `read` (some view read words),
      `blank` (no text-like ink at all: an empty page, or one whose text was all redacted) or
      `unreadable` (text-like ink, but no view read a word). `unreadable` pages, pages missing from
      the report, and text-like regions on a `read` page that no view and no targeted re-read
      explains (`OCR_UNVERIFIED_PAGE`, `OCR_UNVERIFIED_REGION`) block the file. An empty OCR result
      is never treated as clean by itself; only `blank` is. A handler that returns OCR text without
      per-page verdicts blocks (`OCR_VERIFICATION_INCOMPLETE`).
   3. **Detection under the masking policy.** The re-read text goes through the
      `ResidualScanner`, then the full detection pipeline (anything with a non-KEEP action is a
      leak, since raster pages carry no surrogates), then the digit guard. A critical detector
      failure blocks (`VERIFY_ERROR`); a degraded tier blocks in strict mode (`VERIFY_DEGRADED`,
      with the uncovered labels) exactly as it does during masking, and otherwise marks the result
      `degraded` with `verification_degraded`.
8. **Fill colour: flat light grey (225), no label text.** Solid black boxes were read back as
   `11111111111` by the denoised view and blocked clean pages; a label like "PERSON" could be
   detected as content. Every pixel under a box is overwritten, so the colour affects nothing that leaks.
9. **Limits.** More than `DLP_OCR_MAX_PAGES` (50) scanned pages: `ocr_too_many_pages` (≈6 s per
   page end to end including verification). Engine missing: the old `scanned_or_image_only_page`
   blocker plus `ocr_unavailable`. `DLP_IMAGE_POLICY=block` still refuses scans (`images_present`):
   the documented meaning of `block` is "refuse documents that contain images".

10. **Time limits.** Each OCR call is bounded by `DLP_OCR_PAGE_TIMEOUT_S` (60 s): Tesseract runs in
    its own process group and the group is killed when it runs over. Engines that run in-process
    and cannot be interrupted are checked afterwards. All OCR of one file (masking pass, targeted
    re-reads and both verification views) shares one budget, `DLP_OCR_DOC_TIMEOUT_S` (600 s), opened
    by `MultimodalPipeline.process`; verification never gets a fresh one. Any overrun is
    `ocr_timeout` (masking: blocker; verification: `VERIFY_BLOCKED`), processing stops at that
    page, and no output file is left behind. Page count and resolution limits still apply first.
11. **Temporary files.** pytesseract (used before this revision) saved every page as
    `/tmp/tess_*_input.PNG` with umask permissions, typically world-readable, and only removed it
    on a normal return. The engine now calls the `tesseract` binary directly: the page goes in on
    stdin as an in-memory PNG and the TSV comes back on stdout, so the gateway writes no file
    (checked with strace: Tesseract 5.3 opens only its models and configs). As a backstop, each call
    gets a fresh `mkdtemp` directory (mode 0700, owner only) as TMPDIR/TMP/TEMP and cwd, removed in
    `finally` on success, engine error, timeout (after the process group is killed) and interrupt.
    stderr is discarded unread because engines can echo recognised text in error messages.
    pytesseract is no longer a dependency.

Flag off (`DLP_OCR_ENABLED` unset), behaviour is unchanged; the existing suite passes untouched.

## Protection guarantees for scanned pages

When a file with scanned pages is returned as a success, the gateway guarantees, per page:

- **Nothing from the original page object survives**: no text layer, original image, link,
  annotation, form field or thumbnail. The page is a new image-only page.
- **Every text-like region was either read and checked, or blacked out.** Words OCR read went
  through the detectors and the digit guard; words it read with low confidence, long digit runs,
  and text-like ink it could not read at all were painted over. A page where too much text was
  unreadable or unexplained was refused rather than released.
- **The released raster was itself re-read and checked**, completely: by two views (plus a
  targeted re-read of anything neither view explained), with every page accounted for, within the
  time budget, under the same detector-coverage policy as masking. Nothing that was only partly
  processed or partly verified is released.

What is **not** covered, and how it is surfaced:

| Not covered | What happens |
|---|---|
| **Photos, faces, ID-card portraits, logos**, other ink taller than 48 pt | Faces are detected (YuNet) and painted over; QR codes and barcodes are decoded, their payloads masked like text, and undecodable codes painted over (see docs/f3-multimodal.md). Logos and other graphics are counted, not judged. Without the visual detectors (no OpenCV or face model) the result carries `visual_pii_not_inspected`. `DLP_IMAGE_POLICY=block` refuses documents with images altogether. |
| **Signatures, handwriting, stamps** | Not *recognised* (Tesseract does not read handwriting). A signature next to a cue word ("Signature", "التوقيع", ...) is detected and painted over (docs/f3-multimodal.md). If they are text-sized they are text-like ink no word explains: blacked out, or the page is refused when they are a large share. A large signature or stamp (> 48 pt tall) is a graphic: not inspected, as above. |
| **QR codes, barcodes** | Not decoded. A dense code is usually a graphic (not inspected); a small one may be blacked out as unexplained ink. |
| **Low-contrast text** (lighter than grey 160: pencil, faded fax, coloured text on coloured backgrounds) | Not ink to the coverage check. If OCR reads it, it is detected as usual; if OCR also misses it, it is not caught. |
| **Text touching a large graphic** (inside table borders that join into one shape, over a photo) | Merged into the graphic and not judged by the coverage check; only what OCR reads there is checked. |
| **PII OCR reads wrongly** (misread characters that defeat a format) | Long digit runs are covered by the digit guard; a misread name or email that the detectors no longer recognise passes. Measured PII read rates are in the tables above (Arabic screenshots and fax-quality English are the weak spots). |
| **PII the detectors do not cover** | Same as for text documents: names need Tier 2 (with Tier 2 down the result is `degraded`; strict mode refuses it); the Tier 1 gaps below are covered on scans only by the digit guard. |

Measured effect of the new rules on the benchmark corpus is in "Revision results" below.

## Revision results (2026-12-20)

The benchmark corpus (`ocr_bench.corpus.build(per_category=15, seed=7)`), scanned-PDF categories
only (60 files; the screenshot categories are images, not PDFs), run through
`MultimodalPipeline` with Tesseract 5.3.4 on 2 CPU cores, before and after this revision:

| | Released | Refused |
|---|---|---|
| Original PR | 56 | 4: 3 at verification (PII still on the page: `OCR_RESIDUAL`, 2× `OCR_DIGIT_RUN`), 1 `ocr_low_confidence` |
| This revision | 58 | 2: 1 `ocr_low_confidence` (the same page), 1 `OCR_UNVERIFIED_PAGE` |

- **`scan_noisy_en_12`, released by the original as verified:** both verification views read zero
  words from a redacted page that still clearly shows text (including a name, since Tier 2 is off
  in this run). The old `_verify_ocr` treated "no OCR text" as clean. Now it is `unreadable`.
- **The 3 pages the original failed at verification now pass, correctly:** the full-page pass
  had skipped a national ID or an email fragment, which stayed on the page. The masking pass's
  targeted re-read (5b) now reads that text, so it is detected and redacted before verification.
- **Mixed Arabic/English pages:** before the targeted re-read was added, 3 of 6 pages in a
  smaller run failed verification with `OCR_UNVERIFIED_REGION`. Both verification views had
  dropped the line `الاسم الكامل: يوسف إبراهيم` (a name) that the masking pass had read; the old
  verifier passed those pages. The re-read recovers the line; all 15 mixed pages pass.
- Clean English and Arabic: 15/15 each, before and after.

## Consequences

- OCR is an optional extra (`local-backend/requirements-ocr.txt` + the native binary). Installer
  owners ship `tesseract` + `libtesseract` + `leptonica` + `eng.traineddata` (4.1 MB) +
  `ara.traineddata` (1.4 MB), ≈ 11.5 MB on Linux, plus Pillow. `osd.traineddata` is not needed.
- End-to-end latency is ≈ 6 s per scanned page on 2 cores (render, OCR, mask, write, two
  verification passes). The verifier's second view is a third of that; it can be turned off.
- Unredacted rasters stay in memory and reach Tesseract over a pipe (decision 11). Remaining
  privacy limits: the rendered page is in process memory and may be swapped to disk by the OS
  (no mlock); a crash dump of the gateway or of Tesseract would contain it; the redacted output is
  written where the caller asks. Outside F3: `/process_file` spools the uploaded original to a
  `NamedTemporaryFile` (mode 0600) and deletes it, and the output, when the request ends.
- Faces, signatures (cue-anchored), QR codes and barcodes on scanned pages are handled by the
  visual detectors added with the image path (docs/f3-multimodal.md); without OpenCV or the face
  model results still carry `visual_pii_not_inspected`.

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
