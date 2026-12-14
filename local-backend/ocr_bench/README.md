# OCR engine bake-off (F3)

Compares OCR engines on what the gateway actually needs: **can the engine read the PII on a
scanned page or screenshot**, including Arabic, how fast on CPU, and how much it adds to the
installers. Every run is tracked in MLflow.

The engines are run through the production wrappers (`app/multimodal/ocr/engines.py`) and the
production adapter (`app/multimodal/ocr/adapter.py`), so the numbers describe the shipped path.

## Run

```bash
cd local-backend
python3 -m venv .venv-ocrbench
.venv-ocrbench/bin/pip install -r ocr_bench/requirements.txt
# optional, for the full comparison (needs Hugging Face / GitHub release downloads):
.venv-ocrbench/bin/pip install paddleocr paddlepaddle "onnxtr[cpu]"

.venv-ocrbench/bin/python -m ocr_bench.run                         # all engines
.venv-ocrbench/bin/python -m ocr_bench.run --engines tesseract,paddleocr --per-category 10 --rebuild-corpus
```

Then browse the runs:

```bash
.venv-ocrbench/bin/mlflow ui --backend-store-uri sqlite:///ocr_bench/mlflow.db   # http://127.0.0.1:5000
```

To log to a shared server instead: `MLFLOW_TRACKING_URI=http://<server>:5000 python -m ocr_bench.run`.
MLflow's usage telemetry is switched off by the runner.

## What is logged

| Level | Content |
|---|---|
| Parent run `bakeoff-<time>` | params: engines, corpus seed/size, dpi, threads, CPU, git SHA; artifacts: `comparison.md`, `comparison.csv`, corpus manifest; tag `choice` |
| Child run per engine | params: engine, version, kwargs; tags: `status` (ok / skipped / error) and `reason`; metrics below; artifacts: `per_sample.csv`, `ocr_outputs.jsonl` |

Metrics (overall, and `_<category>` / `_type_<PII type>` breakdowns):

* `pii_read_rate`: share of PII values whose every token appears in the OCR text. The key
  number: a value the engine cannot read can never be detected.
* `pii_exact_rate`: the value appears as one string in logical order (what a regex needs).
  The gap to `pii_read_rate` is reading-order loss (bidi reordering, line splits).
* `pii_read_arabic`: `pii_read_rate` on Arabic and mixed pages (hard requirement: >= 90%).
* `cer_mean`: character error rate, order-sensitive.
* `latency_median_s`, `latency_p95_s` per page, `load_s` (construct + first page).
* `peak_rss_mb` (engine process + children), `install_mb` (what the engine adds on top of
  the backend venv, including native binaries, traineddata and downloaded models).

## Corpus

`corpus.py` renders 6 categories × N pages with invented data (public test card numbers,
example IBANs): clean and fax-quality English scans, Arabic scans, mixed Arabic/English scans,
English and Arabic chat screenshots. Scans are saved as image-only PDFs and rasterised again at
300 dpi, exactly like the production PDF handler. The generated corpus, MLflow store and reports
are gitignored.

Synthetic pages are a floor, not the truth: before raising the flag for customers, add real
(consented, scrubbed) scans and phone photos to the corpus and re-run.
