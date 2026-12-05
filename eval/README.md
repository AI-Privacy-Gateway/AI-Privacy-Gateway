# Evaluation material

Three places hold evaluation work. Only the first is the live harness.

| Place | What it is |
|-------|-----------|
| `local-backend/dlp_core/eval/` | **The harness.** Metrics (`metrics.py`), the runner (`run.py`, `run_baseline.py`), the Tier 2 bake-off (`bakeoff.py`), the generators for the dev and frozen hold-out sets (`make_*.py`), and `report.json`. The hold-out file is regenerated with `python -m dlp_core.eval.make_holdout` and checked against `holdout_v1.sha256` by `test_holdout_frozen.py`; `test_eval.py` covers the harness itself. |
| `detection_ft/` | **Fine-tuning kit for Tier 2.** The synthetic train/test generator, the fine-tuning script (plus a Colab notebook for a free GPU), the before/after comparison tooling, and `make_real_test.py` for hand-marked real prompts. The trained model is fetched from Hugging Face, not committed. |
| `eval/` (this folder) | **Week 1 research archive.** `eval_set_v1.json` (50 hand-built prompts, with CSV exports), the zero-shot experiments in `experiments/`, and the notebooks in `detection_model_experiments/`. Kept as the historical record of why we stayed zero-shot before fine-tuning. |

Everything the harness writes (reports, miss dumps, bake-off output) lands in `eval/reports/` or
`local-backend/eval/`, both of which are gitignored — generated data is never committed.

`experiments/*.py` are standalone scripts run directly (`python experiments/zero_shot.py`), not
pytest tests — two of them download a model at import time, so they deliberately carry names
pytest will not collect. Nothing here runs in CI.

The bake-off command is in the root README (Evaluation section).
