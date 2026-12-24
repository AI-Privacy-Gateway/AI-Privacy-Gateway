#!/usr/bin/env python3
"""Download the PINNED models declared in scripts/models.json.

The manifest is the single source of pins. Every entry must name a full 40-character commit
SHA; a branch name or short hash is refused, so a model cannot change underneath a deployment.
Each download writes `MODEL_REVISION` next to the weights and prints the environment variable
that points at it.

Two sources are supported:

* ``"source": "huggingface"`` (the default): a Hugging Face repo snapshot at ``revision``.
* ``"source": "url"``: individual files from a git host, each with a ``url`` that must contain
  the pinned ``revision`` and a ``sha256``. The file is verified before it is moved into place;
  a hash mismatch leaves nothing behind. Used for the F3 ONNX models (YuNet), which are not on
  the Hugging Face mirror the project uses.

    python scripts/fetch_model.py --list
    python scripts/fetch_model.py --all
    python scripts/fetch_model.py --name tier2

The legacy ad-hoc form is still supported:

    python scripts/fetch_model.py --revision <40-char sha> [--repo <hf repo>] [--dest <dir>]

`--list` does not import huggingface_hub; only an actual download does.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = Path(__file__).with_name("models.json")
#: Kept as a named constant so the testing-gate workflow can detect that a manifest exists.
PINNED_MANIFEST = DEFAULT_MANIFEST

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_REQUIRED = frozenset({"name", "repo", "revision", "dest"})
_ALLOWED = _REQUIRED | {"license", "used_by", "source", "files", "size_bytes"}
_SOURCES = ("huggingface", "url")
_FILE_FIELDS = frozenset({"name", "url", "sha256", "size_bytes"})
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ManifestError(ValueError):
    """The model manifest is malformed. Messages never include file contents."""


@dataclass(frozen=True, slots=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class ModelEntry:
    name: str
    repo: str
    revision: str
    dest: str
    license: str | None = None
    used_by: str | None = None
    source: str = "huggingface"
    files: tuple[ModelFile, ...] = ()
    size_bytes: int | None = None


def _load_files(where: str, revision: str, raw: object) -> tuple[ModelFile, ...]:
    if not isinstance(raw, list) or not raw:
        raise ManifestError(f"{where}.files must be a non-empty list for source=url")
    files: list[ModelFile] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        at = f"{where}.files[{i}]"
        if not isinstance(item, dict):
            raise ManifestError(f"{at} must be an object")
        unknown = set(item) - _FILE_FIELDS
        if unknown:
            raise ManifestError(f"{at} unknown field(s): {', '.join(sorted(unknown))}")
        name, url, digest = item.get("name"), item.get("url"), item.get("sha256")
        if not isinstance(name, str) or not _FILENAME.match(name):
            raise ManifestError(f"{at}.name must be a plain file name")
        if name in seen:
            raise ManifestError(f"{at}.name is duplicated: {name}")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ManifestError(f"{at}.url must be an https URL")
        if revision not in url:
            raise ManifestError(f"{at}.url must contain the pinned revision")
        if not isinstance(digest, str) or not _HEX64.match(digest):
            raise ManifestError(f"{at}.sha256 must be 64 lowercase hex characters")
        size = item.get("size_bytes")
        if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size <= 0):
            raise ManifestError(f"{at}.size_bytes must be a positive integer")
        seen.add(name)
        files.append(ModelFile(name=name, url=url, sha256=digest, size_bytes=size))
    return tuple(files)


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

        source = item.get("source", "huggingface")
        if source not in _SOURCES:
            raise ManifestError(f"{where}.source must be one of {', '.join(_SOURCES)}")
        if source == "url":
            files = _load_files(where, revision, item.get("files"))
        elif "files" in item:
            raise ManifestError(f"{where}.files is only allowed for source=url")
        else:
            files = ()
        size = item.get("size_bytes")
        if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size <= 0):
            raise ManifestError(f"{where}.size_bytes must be a positive integer")

        names.add(name)
        dests.add(dest)
        entries.append(ModelEntry(
            name=name,
            repo=repo.strip(),
            revision=revision,
            dest=dest,
            license=item.get("license"),
            used_by=item.get("used_by"),
            source=source,
            files=files,
            size_bytes=size,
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_files(entry: ModelEntry, dest: Path, opener=urllib.request.urlopen) -> int:
    """Fetch each pinned file, verify its sha256, then move it into place. All or nothing."""
    dest.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, Path]] = []
    try:
        for f in entry.files:
            target = dest / f.name
            if target.is_file() and _sha256(target) == f.sha256:
                continue
            fd, tmp_name = tempfile.mkstemp(dir=dest, prefix=f".{f.name}.")
            tmp = Path(tmp_name)
            with os.fdopen(fd, "wb") as out, opener(f.url, timeout=120) as resp:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
            actual = _sha256(tmp)
            if actual != f.sha256:
                tmp.unlink(missing_ok=True)
                print(f"error: sha256 mismatch for {entry.name}/{f.name}", file=sys.stderr)
                return 3
            staged.append((tmp, target))
        for tmp, target in staged:
            os.replace(tmp, target)
        staged.clear()
    finally:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
    (dest / "MODEL_REVISION").write_text(f"{entry.repo}@{entry.revision}\n", encoding="utf-8")
    print(f"ok: {entry.repo}@{entry.revision} -> {dest}")
    return 0


def verify_entry(entry: ModelEntry, dest: Path) -> list[str]:
    """Return problems with an installed url-source model (empty list = verified)."""
    problems = []
    for f in entry.files:
        target = dest / f.name
        if not target.is_file():
            problems.append(f"{f.name}: missing")
        elif _sha256(target) != f.sha256:
            problems.append(f"{f.name}: sha256 mismatch")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="download every pinned manifest entry")
    ap.add_argument("--name", help="download one manifest entry by name")
    ap.add_argument("--list", action="store_true", dest="list_models",
                    help="validate the manifest and print the pins without downloading")
    ap.add_argument("--verify", action="store_true",
                    help="check installed url-source models against their pinned sha256")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST),
                    help="manifest path (default: scripts/models.json)")
    ap.add_argument("--revision", help="legacy ad-hoc download: full 40-character commit sha")
    ap.add_argument("--repo", default="Hager290/gliner2_FT",
                    help="legacy ad-hoc download: Hugging Face repository")
    ap.add_argument("--dest", default="local-backend/models/gliner2-pii",
                    help="legacy ad-hoc download: destination directory")
    args = ap.parse_args()

    if args.revision:
        if args.all or args.name or args.list_models or args.verify:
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
            if entry.size_bytes:
                suffix += f" size={entry.size_bytes}"
            print(f"{entry.name}: {entry.repo}@{entry.revision} -> {entry.dest}{suffix}")
        return 0

    if args.verify:
        bad = 0
        for entry in entries:
            if entry.source != "url":
                continue
            problems = verify_entry(entry, _destination(entry))
            for problem in problems:
                print(f"{entry.name}: {problem}", file=sys.stderr)
            bad += bool(problems)
            if not problems:
                print(f"{entry.name}: verified")
        return 1 if bad else 0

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
        if entry.source == "url":
            rc = _download_files(entry, destination)
        else:
            rc = _download(entry.repo, entry.revision, destination)
        if rc:
            return rc
        if entry.used_by:
            print(f"set {entry.used_by}={entry.dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
