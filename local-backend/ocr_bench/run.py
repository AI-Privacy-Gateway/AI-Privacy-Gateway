"""OCR engine bake-off with MLflow tracking.

    python -m ocr_bench.run                                   # all engines, default corpus
    python -m ocr_bench.run --engines tesseract,rapidocr --per-category 4
    MLFLOW_TRACKING_URI=http://mlflow.internal:5000 python -m ocr_bench.run

One parent MLflow run per bake-off, one nested child run per engine:
  params   engine, version, engine kwargs, dpi, threads, corpus seed/size, git sha, cpu
  metrics  pii_read_rate, pii_exact_rate, cer_mean (overall and per category / PII type),
           latency_median_s, latency_p95_s, load_s, peak_rss_mb, install_mb
  tags     status (ok | skipped | error) and the reason when not ok
  artifacts per_sample.csv, ocr_outputs.jsonl (child); comparison.md/.csv, manifest (parent)

The corpus is synthetic (invented names, public test card numbers, example IBANs), so OCR
output can be logged as artifacts without exposing anyone's data.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import shutil
import statistics as st
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from importlib import metadata
from pathlib import Path

# A privacy product's tooling should not phone home: MLflow 3 sends usage telemetry by default.
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("DO_NOT_TRACK", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent

#: Python distributions each engine adds, and model/data files it needs outside site-packages.
ENGINE_DISTS = {
    "tesseract": ["pytesseract", "numpy"],   # numpy: the engine wrapper's array handling
    "rapidocr": ["rapidocr_onnxruntime"],
    "paddleocr": ["paddleocr", "paddlepaddle"],
    "doctr": ["onnxtr", "python-doctr"],
}
ENGINE_MODEL_DIRS = {
    "paddleocr": ["~/.paddlex", "~/.paddleocr"],
    "doctr": ["~/.cache/doctr", "~/.cache/onnxtr"],
}
#: Hard requirement for the choice: Arabic must actually be read.
MIN_ARABIC_PII_READ = 0.90


# ---------------------------------------------------------------- install size
def _dist_size(name: str, seen: set[str]) -> int:
    """Bytes of a distribution and its dependency closure, skipping anything in `seen`."""
    key = name.lower().replace("_", "-")
    if key in seen:
        return 0
    seen.add(key)
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return 0
    total = 0
    for f in dist.files or []:
        try:
            total += Path(dist.locate_file(f)).stat().st_size
        except OSError:
            pass
    for req in dist.requires or []:
        if "extra ==" in req:
            continue
        dep = req.split(";")[0].split("[")[0]
        for sep in "<>=!~ (":
            dep = dep.split(sep)[0]
        total += _dist_size(dep.strip(), seen)
    return total


def _backend_dists() -> set[str]:
    """Distributions the backend already installs: an engine only pays for what it adds."""
    py = BACKEND / ".venv" / "bin" / "python"
    if not py.exists():
        return set()
    out = subprocess.run([str(py), "-m", "pip", "list", "--format=json"], capture_output=True, text=True)
    try:
        return {d["name"].lower().replace("_", "-") for d in json.loads(out.stdout)}
    except json.JSONDecodeError:
        return set()


def _tesseract_system_bytes(langs=("eng", "ara")) -> int:
    """Binary + libtesseract + leptonica + the traineddata the engine loads. `osd` is left out:
    page segmentation mode 3 does no orientation detection."""
    candidates = [shutil.which("tesseract"), "/usr/bin/tesseract", "/opt/homebrew/bin/tesseract"]
    total = 0
    for exe in [c for c in candidates if c and Path(c).exists()]:
        try:
            ldd = subprocess.run(["ldd", exe], capture_output=True, text=True).stdout
        except OSError:
            ldd = ""
        libs = [line.split("=>")[1].split()[0] for line in ldd.splitlines()
                if "=>" in line and ("libtesseract" in line or "lept" in line)]
        if libs:     # the real binary, not a wrapper
            total = Path(exe).resolve().stat().st_size + sum(Path(l).resolve().stat().st_size for l in libs)
            break
    for base in ("/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
                 "/usr/local/share/tessdata", "/opt/homebrew/share/tessdata"):
        if Path(base).exists():
            total += sum((Path(base) / f"{lang}.traineddata").stat().st_size for lang in langs
                         if (Path(base) / f"{lang}.traineddata").exists())
            break
    return total


def install_mb(engine: str, base: set[str]) -> float:
    seen = set(base)
    total = sum(_dist_size(d, seen) for d in ENGINE_DISTS.get(engine, []))
    for d in ENGINE_MODEL_DIRS.get(engine, []):
        p = Path(os.path.expanduser(d))
        if p.exists():
            total += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    if engine == "tesseract":
        total += _tesseract_system_bytes()
    return total / 1e6


# ---------------------------------------------------------------- aggregation
def _p95(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]


def aggregate(res: dict) -> dict:
    s = res["samples"]
    m: dict[str, float] = {}
    tot = sum(x["pii_total"] for x in s) or 1
    m["pii_read_rate"] = sum(x["pii_read"] for x in s) / tot
    m["pii_exact_rate"] = sum(x["pii_exact"] for x in s) / tot
    m["cer_mean"] = st.mean(x["cer"] for x in s)
    m["latency_median_s"] = st.median(x["seconds"] for x in s)
    m["latency_p95_s"] = _p95([x["seconds"] for x in s])
    by_cat, by_lang, by_type = defaultdict(list), defaultdict(list), defaultdict(list)
    for x in s:
        by_cat[x["category"]].append(x)
        by_lang[x["language"]].append(x)
        for t, (read, exact) in x["pii_by_type"].items():
            by_type[t].append((read, exact))
    for c, xs in by_cat.items():
        n = sum(x["pii_total"] for x in xs) or 1
        m[f"cer_{c}"] = st.mean(x["cer"] for x in xs)
        m[f"pii_read_{c}"] = sum(x["pii_read"] for x in xs) / n
        m[f"pii_exact_{c}"] = sum(x["pii_exact"] for x in xs) / n
        m[f"latency_median_s_{c}"] = st.median(x["seconds"] for x in xs)
    arabic = [x for x in s if x["language"] in ("ar", "mixed")]
    n = sum(x["pii_total"] for x in arabic) or 1
    m["pii_read_arabic"] = sum(x["pii_read"] for x in arabic) / n
    for t, v in by_type.items():
        m[f"pii_read_type_{t}"] = sum(r for r, _ in v) / len(v)
        m[f"pii_exact_type_{t}"] = sum(e for _, e in v) / len(v)
    return m


# ---------------------------------------------------------------- report
def comparison(rows: list[dict], categories: list[str]) -> tuple[str, str | None]:
    ok = [r for r in rows if r["status"] == "ok"]
    eligible = [r for r in ok if r["m"]["pii_read_arabic"] >= MIN_ARABIC_PII_READ]
    eligible.sort(key=lambda r: (-r["m"]["pii_read_rate"], r["m"]["latency_median_s"], r["install_mb"]))
    choice = eligible[0]["engine"] if eligible else None

    head = ["engine", "version", "PII read", "PII exact", "Arabic PII read", "CER", "median s/page",
            "p95 s/page", "load s", "peak RSS MB", "install MB"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        if r["status"] != "ok":
            lines.append(f"| {r['engine']} | – | {r['status']}: {r.get('reason', '')} |" + " |" * (len(head) - 3))
            continue
        m = r["m"]
        lines.append(f"| {r['engine']} | {r['version']} | {m['pii_read_rate']:.1%} | {m['pii_exact_rate']:.1%} | "
                     f"{m['pii_read_arabic']:.1%} | {m['cer_mean']:.3f} | {m['latency_median_s']:.2f} | "
                     f"{m['latency_p95_s']:.2f} | {r['load_s']:.1f} | {r['peak_rss_mb']:.0f} | {r['install_mb']:.0f} |")
    cat_head = ["engine"] + [f"{c} (read / CER)" for c in categories]
    cat = ["| " + " | ".join(cat_head) + " |", "|" + "---|" * len(cat_head)]
    for r in ok:
        cat.append("| " + r["engine"] + " | " + " | ".join(
            f"{r['m'].get(f'pii_read_{c}', 0):.0%} / {r['m'].get(f'cer_{c}', 0):.3f}" for c in categories) + " |")
    rule = (f"Rule: an engine must read at least {MIN_ARABIC_PII_READ:.0%} of Arabic/mixed PII; among those, "
            "highest overall PII read rate wins, then lower median latency, then smaller install.")
    md = "\n".join(["## Overall", *lines, "", "## By category", *cat, "", rule, "",
                    f"**Choice: {choice}**" if choice else "**No engine met the Arabic requirement.**"])
    return md, choice


# ---------------------------------------------------------------- main
def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=BACKEND, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engines", default="tesseract,rapidocr,paddleocr,doctr")
    ap.add_argument("--corpus", default=str(HERE / "data" / "corpus"))
    ap.add_argument("--rebuild-corpus", action="store_true")
    ap.add_argument("--per-category", type=int, default=6)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--experiment", default="f3-ocr-engine-selection")
    ap.add_argument("--tracking-uri", default=os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:///{HERE / 'mlflow.db'}"))
    ap.add_argument("--report", default=str(HERE / "results"))
    args = ap.parse_args()

    import mlflow
    from ocr_bench import corpus

    cdir = Path(args.corpus)
    if args.rebuild_corpus or not (cdir / "manifest.json").exists():
        print(f"building corpus in {cdir} ...", flush=True)
        corpus.build(cdir, per_category=args.per_category, seed=args.seed)
    samples = corpus.load(cdir)
    categories = sorted({s.category for s in samples}, key=[s.category for s in samples].index)

    mlflow.set_tracking_uri(args.tracking_uri)
    if mlflow.get_experiment_by_name(args.experiment) is None and args.tracking_uri.startswith("sqlite:"):
        # keep artifacts next to the local DB instead of ./mlruns in whatever the cwd is
        mlflow.create_experiment(args.experiment, artifact_location=(HERE / "mlartifacts").as_uri())
    mlflow.set_experiment(args.experiment)
    env = dict(os.environ, OMP_NUM_THREADS=str(args.threads), OMP_THREAD_LIMIT=str(args.threads),
               PYTHONPATH=os.pathsep.join([str(BACKEND), str(BACKEND.parent / "packages")]))
    base = _backend_dists()
    report_dir = Path(args.report)
    report_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    with mlflow.start_run(run_name=f"bakeoff-{time.strftime('%Y%m%d-%H%M')}") as parent:
        mlflow.set_tags({"feature": "F3", "task": "ocr-engine-selection", "git_branch": _git("rev-parse", "--abbrev-ref", "HEAD")})
        mlflow.log_params({"engines": args.engines, "n_samples": len(samples), "categories": ",".join(categories),
                           "corpus_seed": args.seed, "per_category": args.per_category, "dpi": args.dpi,
                           "threads": args.threads, "cpu": _cpu()[:250], "cores": os.cpu_count(),
                           "git_sha": _git("rev-parse", "HEAD"), "python": platform.python_version()})
        for engine in [e.strip() for e in args.engines.split(",") if e.strip()]:
            print(f"[{engine}] running ...", flush=True)
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "r.json"
                proc = subprocess.run([sys.executable, "-m", "ocr_bench.worker", "--engine", engine,
                                       "--corpus", str(cdir), "--out", str(out), "--dpi", str(args.dpi)],
                                      cwd=BACKEND, env=env, capture_output=True, text=True)
                res = json.loads(out.read_text(encoding="utf-8")) if out.exists() else \
                    {"engine": engine, "status": "error", "reason": f"worker exit {proc.returncode}", "samples": []}
            row = {"engine": engine, "status": res["status"], "reason": res.get("reason", ""),
                   "version": res.get("version", ""), "load_s": res.get("load_s", 0.0),
                   "peak_rss_mb": res.get("peak_rss_mb", 0.0), "install_mb": install_mb(engine, base)}
            with mlflow.start_run(run_name=engine, nested=True):
                mlflow.set_tags({"engine": engine, "status": row["status"], "reason": row["reason"][:500]})
                mlflow.log_params({"engine": engine, "version": row["version"], "dpi": args.dpi,
                                   "threads": args.threads, **{f"kw_{k}": v for k, v in res.get("params", {}).items()}})
                mlflow.log_metric("install_mb", row["install_mb"])
                if row["status"] == "ok":
                    row["m"] = aggregate(res)
                    mlflow.log_metrics({**row["m"], "load_s": row["load_s"], "peak_rss_mb": row["peak_rss_mb"]})
                    with tempfile.TemporaryDirectory() as td:
                        p = Path(td) / "per_sample.csv"
                        with p.open("w", newline="", encoding="utf-8") as f:
                            w = csv.writer(f)
                            w.writerow(["id", "category", "language", "seconds", "cer", "pii_total", "pii_read", "pii_exact"])
                            for x in res["samples"]:
                                w.writerow([x["id"], x["category"], x["language"], f"{x['seconds']:.3f}",
                                            f"{x['cer']:.4f}", x["pii_total"], x["pii_read"], x["pii_exact"]])
                        q = Path(td) / "ocr_outputs.jsonl"
                        q.write_text("\n".join(json.dumps({"id": x["id"], "text": x["ocr_text"]}, ensure_ascii=False)
                                               for x in res["samples"]), encoding="utf-8")
                        mlflow.log_artifacts(td)
                else:
                    print(f"[{engine}] {row['status']}: {row['reason']}", flush=True)
            rows.append(row)

        md, choice = comparison(rows, categories)
        header = (f"# OCR engine bake-off\n\n{len(samples)} synthetic pages ({', '.join(categories)}), "
                  f"{args.dpi} dpi, {args.threads} threads, CPU: {_cpu()}. MLflow run `{parent.info.run_id}`.\n\n")
        (report_dir / "comparison.md").write_text(header + md + "\n", encoding="utf-8")
        with (report_dir / "comparison.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            keys = sorted({k for r in rows if r["status"] == "ok" for k in r["m"]})
            w.writerow(["engine", "status", "reason", "version", "load_s", "peak_rss_mb", "install_mb", *keys])
            for r in rows:
                w.writerow([r["engine"], r["status"], r["reason"], r["version"], f"{r['load_s']:.2f}",
                            f"{r['peak_rss_mb']:.0f}", f"{r['install_mb']:.1f}", *[f"{r.get('m', {}).get(k, ''):.4f}"
                            if k in r.get("m", {}) else "" for k in keys]])
        mlflow.log_artifact(str(report_dir / "comparison.md"))
        mlflow.log_artifact(str(report_dir / "comparison.csv"))
        mlflow.log_artifact(str(cdir / "manifest.json"), artifact_path="corpus")
        mlflow.set_tag("choice", choice or "none")
        print("\n" + md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
