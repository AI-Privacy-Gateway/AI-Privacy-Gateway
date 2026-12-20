# F3: images and visual PII

Owner: Engineer B (Multimodal AI). This builds on the OCR engine selection, the OCR segment
adapter and scanned-PDF redaction/verification from PR #4 (`feat/f3-ocr-engine-selection`, ADR
0002), and adds F3 tasks 5 to 8: the image handler, the visual detectors, model pinning and
tests, and the latency and memory report.

## What changed

* **One raster step for everything** (`ocr/raster.py`). The per-page OCR step that lived inside
  the PDF handler moved here unchanged. Its rules stay the same: confidence policy, ink coverage,
  digit guard, targeted region re-reads, OCR budgets, and on the verification pass a per-page
  status (`read`, `blank` or `unreadable`). Scanned PDF pages, standalone images and pictures
  inside Word/Excel files now all run through this one step.
* **Image handler** (`handlers/image.py`, `raster_image.py`). Handles PNG, JPEG and WebP; the
  format is detected from the content, not the name. The image is decoded in memory, with its
  pixel count checked from the header before decoding. Findings are painted with the ADR 0002
  fill, and the image is re-encoded, which drops EXIF/XMP (GPS position, camera serial) and any
  appended data. `extract_for_verify` re-reads the output with every verification view.
* **Visual detectors** (`visual/`). They run inside the raster step, so **scanned PDF pages get
  them too**:
  * Faces: YuNet ONNX through OpenCV's `FaceDetectorYN`. Always painted over.
  * Signatures: anchored on OCR cue words ("Signature", "Signed", "توقيع", "الإمضاء", …), looking
    for ink that no confident word explains and that isn't a straight rule line. Always painted over.
  * QR codes and barcodes: OpenCV. Each decoded payload becomes a segment `("code", pid, j)` and
    goes through the detectors; the code is painted over when its payload was masked. A code that
    can't be decoded is always painted over. A harmless code (a menu URL, say) stays readable.
  * On the verification pass the same detectors run on the output. A surviving face, signature
    or unreadable code is a leak (`FACE`, `SIGNATURE`, `UNREADABLE_CODE`).
* **Word and Excel pictures** (`ooxml_images.py`, `handlers/word.py`, `handlers/excel.py`).
  Pictures go through the same step and are redacted in place. Verification re-reads exactly the
  pictures this file redacted. A picture that can't be inspected keeps the pre-F3
  `DLP_IMAGE_POLICY` handling.
* **Model pinning.** `fetch_model.py` accepts `"source": "url"` entries: every file URL must
  contain the pinned 40-character revision and carry a SHA-256, downloads are verified before
  they are moved into place, and `--verify` re-checks installed files. YuNet is pinned to
  opencv_zoo `48b10fa5…` (SHA-256 `8f2383e4…`, 0.23 MB).
* **Dependencies.** `requirements-ocr.txt` gains `opencv-python-headless`.

## Fixes to existing behaviour found while integrating

1. **QR codes on scanned PDF pages were being damaged.** The ink-coverage rule saw a code's
   finder patterns as unexplained text-like ink and painted them, partly destroying any QR code
   (harmless ones included). Decoded code regions now count as explained ink. OCR "words" read
   inside a code are dropped as noise, and codes are excluded from region re-reads.
2. **OpenCV's classic multi-QR detector misses a lone code on a large page** (OpenCV 5.1). The
   detector uses `QRCodeDetectorAruco` and falls back to the classic one only on builds without
   it. There's a regression test.
3. **Excel pictures are not always dropped.** The Excel handler said openpyxl drops pictures on
   save. That's true only without Pillow, and Pillow is part of the OCR extra. With Pillow the
   pictures went out uninspected under `images_not_inspected`. With OCR on they are now inspected
   and redacted. With OCR off nothing changed, and the handler notes now say which case applies.
4. **No-text rasters.** A scanned PDF page with graphics but no readable word is still rejected
   (`ocr_no_text_found`, the ADR 0002 rule). A standalone image or a picture may legitimately
   have no words (a photo, or only a QR code), so `allow_no_text` lets those through, but only
   when no text-like ink is left unexplained.

## Configuration added

| Variable | Default | Meaning |
| --- | --- | --- |
| `DLP_FACE_MODEL` | `local-backend/models/face-yunet/face_detection_yunet_2023mar.onnx` | The YuNet file, or the folder `fetch_model.py` downloads it to |
| `DLP_FACE_SCORE` | `0.6` | YuNet score threshold |
| `DLP_IMAGE_MAX_PIXELS` | `40000000` | Read from the header before decoding, so a decompression bomb is refused unallocated |
| `DLP_IMAGE_OCR_DPI` | `150` | Images have no reliable physical size; ink coverage judges text sizes in points and needs one |

Everything else (engine, languages, confidence, coverage, budgets, verification views) is the
ADR 0002 configuration, unchanged.

## Fail-closed rules for images

| Situation | Standalone image | Picture in .docx/.xlsx | Scanned PDF page |
| --- | --- | --- | --- |
| `DLP_OCR_ENABLED` off | Pre-F3 rejection, or pass with `image_not_inspected` under `warn` | Pre-F3 `DLP_IMAGE_POLICY` | Pre-F3 |
| No OCR engine | `ocr_unavailable` | Uninspected: policy | ADR 0002 |
| No OpenCV or face model | `visual_unavailable` | Uninspected: policy | OCR'd and masked, warning `visual_pii_not_inspected` |
| GIF, TIFF, BMP, EMF/WMF/SVG | `parse_failed:unsupported_image_format` | Uninspected: policy | n/a |
| Over the pixel limit | `parse_failed:image_too_large` | Uninspected: policy | ADR 0002 (`ocr_page_too_large`) |
| Low confidence or coverage, timeout, engine error | ADR 0002 blockers | Uninspected: policy | ADR 0002 blockers |
| Words found nowhere but text-like ink present | `ocr_no_text_found` | Uninspected: policy | ADR 0002 |
| A masked span maps to no word | `ocr_edit_unmappable` | `ocr_edit_unmappable` | ADR 0002 |
| Source changed between scan and write | `write_failed` | `write_failed` | ADR 0002 |
| Undecodable code | Always painted | Always painted | Always painted |
| Face, signature or unreadable code survives in the output | `residual_leak` | `residual_leak` | `residual_leak` |
| `DLP_IMAGE_POLICY=block` | `images_present` | `images_present` | ADR 0002 |

A standalone image requires the visual detectors because a photo of an ID card must not go out
with the face uninspected. A scanned PDF page keeps the pre-existing behaviour when they are
missing (OCR'd and masked, with a warning) so this PR does not newly block PDFs that work today.

## Models and install sizes (for the installer owners)

| Component | How | Size |
| --- | --- | --- |
| YuNet face model | `python scripts/fetch_model.py --name face-yunet` | 0.23 MB |
| `opencv-python-headless` 5.1 | `requirements-ocr.txt` | 64 MB wheel, about 173 MB installed |
| Tesseract + `eng`/`ara` | ADR 0002 | Unchanged by this PR |

## Latency and memory report

Method: `scripts/bench_f3.py` renders synthetic documents (no real people, no real data) with
English text and one QR code. It runs the masking scan (`scan_image`) and the painter three times
per case in a fresh process and reports medians. It also times one full pipeline run: masking,
write, and verification with both verification views. Machine: 2 vCPU cloud workspace, no GPU,
`OMP_THREAD_LIMIT=1`, `DLP_OCR_LANGS=eng+ara`, OpenCV 5.1.0, Tesseract 5. Real-engine Tesseract
was used throughout.

| Case | MP | Words | OCR ms | OCR calls | Faces ms | Codes ms | Signatures ms | Paint ms | Scan + paint ms | Full pipeline ms | Python peak MB | Tesseract peak MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| receipt 800×1200 | 1.0 | 115 | 546 | 1 | 37 | 30 | 3 | 21 | 690 | 1628 | 219 | 51 |
| phone screenshot 1170×2532 | 3.0 | 165 | 844 | 1 | 33 | 88 | 10 | 56 | 1239 | 2780 | 267 | 70 |
| A4 at 150 dpi 1240×1754 | 2.2 | 185 | 967 | 1 | 45 | 64 | 7 | 45 | 1241 | 2796 | 279 | 65 |
| A4 at 300 dpi 2480×3508 | 8.7 | 177 | 1321 | 1 | 51 | 229 | 28 | 147 | 2203 | 5240 | 402 | 128 |

What it says:

* **The visual detectors add 70–310 ms per image** on top of OCR. Faces are a flat 30–55 ms
  because detection runs at most 1280 px on the long side. Codes scale with pixel count, and are
  the largest visual cost at 300 dpi.
* **OCR is still the bulk.** The full pipeline is about 2.3× the masking scan, because ADR 0002's
  verification reads every image twice (standard and denoised views) and then runs detection on
  the re-read text. That's the price of verifying rather than trusting the writer.
* **Memory:** the Python process peaks at 220–400 MB for the F3 path alone; the Tier 2 model,
  which the local backend loads separately, is not included. Tesseract is a separate process
  that peaks at 50–130 MB. A 40 MP image (the default ceiling) needs about 120 MB just for its
  decoded pixels, so lower `DLP_IMAGE_MAX_PIXELS` on small machines.
* For scanned PDFs, multiply the per-page numbers by the page count. The visual detectors add
  the same 70–310 ms per page that they add per image.

Reproduce: `python scripts/bench_f3.py --repeat 3` (needs the OCR extra, Tesseract and the face
model). Tesseract's peak is measured from a minimal helper process, because a child forked from
the large Python process would report the parent's pre-exec memory as its own.

## Observability

These follow `docs/observability.md` and record metadata only (tests check that no card number
or email from a fixture reaches the metrics output):

* `doppel_ocr_duration_seconds{status}`: `ok`, `failed` or `timeout`, per OCR call
* `doppel_visual_duration_seconds{stage}`: `faces`, `codes` or `signatures`
* `doppel_visual_regions_total{label,source}`: for example `FACE` with `yunet`, or `QR_CODE` with `opencv-qr`

## Known limits

* **Signatures** are found only next to a cue word. A signature with no cue is missed, and dense
  handwriting next to a cue can be over-redacted. A trained signature detector is the follow-up.
* **Faces** smaller than about 10 px after scaling to 1280 px can be missed (for example, a
  passport photo on a 300 dpi full-page scan).
* **Photos** pass with only the visual checks when they have no text-like ink. Texture that
  looks like text but isn't read as words blocks the image (`ocr_no_text_found`): over-blocking
  is the safe side, but watch for it on real photos.
* **The Excel picture path depends on Pillow** (it is in the OCR extra).
* **Alpha channels are flattened.** Content hidden under transparent pixels becomes visible, so
  it is inspected rather than smuggled.

## Red-team handoff (Engineer D)

No F3 image or visual red-team findings were recorded when this was written. Suggested first attacks:

1. A face at thumbnail size on a full-page scan, and a face partly covered by text.
2. A QR code that OpenCV cannot decode, which must come out painted, and two overlapping codes.
3. A signature with no cue word, and a cue word in a language the regex does not list.
4. A PNG with appended data, a JPEG with GPS EXIF, and a WebP named `.png` (all handled; confirm).
5. A .docx picture in EMF/WMF (uninspected, so the policy must apply) and one picture used twice.
6. A decompression bomb just under and over `DLP_IMAGE_MAX_PIXELS`.
7. A photo whose texture looks like text, which should be blocked and not leak.
