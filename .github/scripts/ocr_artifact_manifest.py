"""Record presence and metadata for OCR Integration CI diagnostic artifacts.

The manifest runs under ``if: always()`` before artifact upload so partial or
missing reports caused by an earlier failure are reported explicitly without
weakening the artifact upload policy. Only path, existence, size and hash
metadata are recorded; report contents are never copied into the manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

EXPECTED_ARTIFACTS = (
    "ocr-runtime-summary.json",
    "ocr-smoke-summary.json",
    "ocr-dependency-audit.txt",
    "ocr-dependency-findings.json",
    "ocr-dependency-classification.json",
    "ocr-python-baseline.txt",
    "ocr-python-resolved.txt",
    "ocr-python-final.txt",
    "local-backend/ocr-native-results.xml",
    "local-backend/ocr-native-summary.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(root: str | Path = ".", paths: Iterable[str] = EXPECTED_ARTIFACTS) -> dict[str, Any]:
    base = Path(root)
    entries: list[dict[str, Any]] = []
    for relative in paths:
        path = base / relative
        exists = path.is_file()
        entries.append(
            {
                "path": relative,
                "exists": exists,
                "size_bytes": path.stat().st_size if exists else None,
                "sha256": sha256_file(path) if exists else None,
            }
        )
    missing = [entry["path"] for entry in entries if not entry["exists"]]
    return {
        "metadata_only": True,
        "artifacts": entries,
        "present_count": len(entries) - len(missing),
        "missing_count": len(missing),
        "missing": missing,
    }


def render_step_summary(manifest: dict[str, Any]) -> str:
    lines = [
        "## OCR integration artifact availability",
        "",
        f"- Present: {manifest['present_count']}",
        f"- Missing: {manifest['missing_count']}",
    ]
    if manifest["missing"]:
        lines.append("- Missing paths: " + ", ".join(f"`{path}`" for path in manifest["missing"]))
    lines.append("")
    return "\n".join(lines) + "\n"


def write_manifest(
    manifest: dict[str, Any],
    *,
    output_path: str | Path | None = None,
    append_text_path: str | Path | None = None,
) -> None:
    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if append_text_path:
        target = Path(append_text_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(render_step_summary(manifest))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="Directory containing OCR integration artifacts")
    parser.add_argument(
        "--output",
        default="ocr-artifact-manifest.json",
        help="Path for the metadata-only manifest JSON",
    )
    args = parser.parse_args(argv)
    manifest = build_manifest(args.root)
    try:
        write_manifest(manifest, output_path=args.output)
        step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if step_summary:
            write_manifest(manifest, append_text_path=step_summary)
    except OSError as exc:
        print(f"could not write OCR artifact manifest: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
