#!/usr/bin/env python3
"""Download the PINNED models declared in scripts/models.json.

The manifest is the single source of pins. Every entry must name a full 40-character commit
SHA; a branch name or short hash is refused, so a model cannot change underneath a deployment.
Each download writes `MODEL_REVISION` next to the weights and prints the environment variable
that points at it.

    python scripts/fetch_model.py --list
    python scripts/fetch_model.py --all
    python scripts/fetch_model.py --name tier2

The legacy ad-hoc form is still supported:

    python scripts/fetch_model.py --revision <40-char sha> [--repo <hf repo>] [--dest <dir>]

`--list` does not import huggingface_hub; only an actual download does.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = Path(__file__).with_name("models.json")
#: Kept as a named constant so the testing-gate workflow can detect that a manifest exists.
PINNED_MANIFEST = DEFAULT_MANIFEST

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_REQUIRED = frozenset({"name", "repo", "revision", "dest"})
_ALLOWED = _REQUIRED | {"license", "used_by"}


class ManifestError(ValueError):
    """The model manifest is malformed. Messages never include file contents."""


@dataclass(frozen=True, slots=True)
class ModelEntry:
    name: str
    repo: str
    revision: str
    dest: str
    license: str | None = None
    used_by: str | None = None


def load_manifest(path: str | Path = DEFAULT_MANIFEST) -> tuple[ModelEntry, ...]:
    """Load and validate the manifest. Raises ManifestError with a field-level message."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError(f"cannot read manifest: {exc}") from None
    except json.JSONDecodeError as exc:
        raise ManifestError(f"invalid JSON: {exc.msg}") from None

    if not isinstance(raw, dict):
        raise ManifestError("manifest must be a JSON object")
    if raw.get("schema_version") != 1:
        raise ManifestError("schema_version must be 1")
    models = raw.get("models")
    if not isinstance(models, list) or not models:
        raise ManifestError("models must be a non-empty list")

    entries: list[ModelEntry] = []
    names: set[str] = set()
    dests: set[str] = set()
    for index, item in enumerate(models):
        where = f"models[{index}]"
        if not isinstance(item, dict):
            raise ManifestError(f"{where} must be an object")
        unknown = set(item) - _ALLOWED
        if unknown:
            raise ManifestError(f"{where} unknown field(s): {', '.join(sorted(unknown))}")
        missing = _REQUIRED - set(item)
        if missing:
            raise ManifestError(f"{where} missing field(s): {', '.join(sorted(missing))}")

        name, repo = item["name"], item["repo"]
        revision, dest = item["revision"], item["dest"]
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise ManifestError(f"{where}.name must match ^[a-z][a-z0-9_-]{{0,63}}$")
        if name in names:
            raise ManifestError(f"{where}.name is duplicated: {name}")
        if not isinstance(repo, str) or not repo.strip():
            raise ManifestError(f"{where}.repo must be a non-empty string")
        if not isinstance(revision, str) or not _SHA_RE.match(revision):
            raise ManifestError(
                f"{where}.revision must be a full 40-character commit sha, not a branch or tag"
            )
        if not isinstance(dest, str) or not dest.strip():
            raise ManifestError(f"{where}.dest must be a non-empty string")
        destination = Path(dest)
        if destination.is_absolute() or ".." in destination.parts:
            raise ManifestError(f"{where}.dest must be a relative path inside the repository")
        if dest in dests:
            raise ManifestError(f"{where}.dest is duplicated: {dest}")

        names.add(name)
        dests.add(dest)
        entries.append(ModelEntry(
            name=name,
            repo=repo.strip(),
            revision=revision,
            dest=dest,
            license=item.get("license"),
            used_by=item.get("used_by"),
        ))
    return tuple(entries)


def _destination(entry: ModelEntry) -> Path:
    path = (REPO_ROOT / entry.dest).resolve()
    if REPO_ROOT not in path.parents:
        raise ManifestError(f"models[{entry.name}].dest escapes the repository")
    return path


def _download(repo: str, revision: str, dest: Path) -> int:
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("error: pip install huggingface_hub", file=sys.stderr)
        return 2
    dest.mkdir(parents=True, exist_ok=True)
    path = Path(snapshot_download(repo_id=repo, revision=revision, local_dir=str(dest)))
    (path / "MODEL_REVISION").write_text(f"{repo}@{revision}\n", encoding="utf-8")
    print(f"ok: {repo}@{revision} -> {path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="download every pinned manifest entry")
    ap.add_argument("--name", help="download one manifest entry by name")
    ap.add_argument("--list", action="store_true", dest="list_models",
                    help="validate the manifest and print the pins without downloading")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST),
                    help="manifest path (default: scripts/models.json)")
    ap.add_argument("--revision", help="legacy ad-hoc download: full 40-character commit sha")
    ap.add_argument("--repo", default="Hager290/gliner2_FT",
                    help="legacy ad-hoc download: Hugging Face repository")
    ap.add_argument("--dest", default="local-backend/models/gliner2-pii",
                    help="legacy ad-hoc download: destination directory")
    args = ap.parse_args()

    if args.revision:
        if args.all or args.name or args.list_models:
            print("error: --revision cannot be combined with --all/--name/--list", file=sys.stderr)
            return 2
        if not _SHA_RE.match(args.revision):
            print("error: --revision must be a full 40-character commit sha, not a branch or tag",
                  file=sys.stderr)
            return 2
        dest = Path(args.dest)
        if dest.is_absolute() or ".." in dest.parts:
            print("error: --dest must be a relative path inside the repository", file=sys.stderr)
            return 2
        return _download(args.repo, args.revision, REPO_ROOT / dest)

    try:
        entries = load_manifest(args.manifest)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.list_models:
        for entry in entries:
            suffix = f" license={entry.license}" if entry.license else ""
            print(f"{entry.name}: {entry.repo}@{entry.revision} -> {entry.dest}{suffix}")
        return 0

    if args.name:
        selected = [entry for entry in entries if entry.name == args.name]
        if not selected:
            print(f"error: no manifest entry named {args.name!r}", file=sys.stderr)
            return 2
    elif args.all:
        selected = list(entries)
    else:
        ap.print_help()
        return 2

    for entry in selected:
        try:
            destination = _destination(entry)
        except ManifestError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rc = _download(entry.repo, entry.revision, destination)
        if rc:
            return rc
        if entry.used_by:
            print(f"set {entry.used_by}={entry.dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
