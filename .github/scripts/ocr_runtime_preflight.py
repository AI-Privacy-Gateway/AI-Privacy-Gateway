"""Fail-closed native Tesseract runtime preflight for OCR Integration CI.

The OCR Integration CI job provisions Tesseract, English/Arabic language data and
the required DejaVu test font through Ubuntu apt packages. Package installation
success alone is not trusted: this utility verifies the executable, approved
version policy, language data and hashes, font availability, pytesseract wrapper
communication, production engine construction and a synthetic eng+ara OCR call
before native integration tests are allowed to run.

Diagnostics contain runtime metadata only. Raw OCR output and document content
are never written to the summary.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
LOCAL_BACKEND = ROOT / "local-backend"
PACKAGES = ROOT / "packages"

APPROVED_TESSERACT_VERSION = "5.3.4"
APPROVED_TESSERACT_VERSIONS = ("5.3.4", "5.5.0")
PYTHON_PACKAGE_NAMES = ("Pillow", "numpy", "PyMuPDF", "pytest", "pytesseract")
REQUIRED_FONT = "DejaVuSans.ttf"
REQUIRED_LANGUAGES = ("eng", "ara")
LANGUAGE_NAMES = {"eng": "English", "ara": "Arabic"}
DEFAULT_PACKAGE_SOURCE = "Ubuntu official archive via apt-get"
NATIVE_PACKAGE_NAMES = (
    "tesseract-ocr",
    "libtesseract5",
    "liblept5",
    "libleptonica6",
    "tesseract-ocr-eng",
    "tesseract-ocr-ara",
    "tesseract-ocr-osd",
    "fonts-dejavu-core",
)

CHECK_NAMES = (
    "tesseract_executable",
    "tesseract_version_policy",
    "english_language_data",
    "arabic_language_data",
    "pytesseract_communication",
    "required_font",
    "engine_initialization",
    "ocr_execution_both_languages",
)


class RuntimePreflightError(ValueError):
    """A mandatory native OCR runtime prerequisite did not verify."""


def _read_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        return values
    return values


def collect_platform_info(environ: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    os_release = _read_os_release()
    return {
        "os": os_release.get("PRETTY_NAME") or platform.platform(),
        "os_id": os_release.get("ID"),
        "os_version_id": os_release.get("VERSION_ID"),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "image_os": env.get("ImageOS"),
        "image_version": env.get("ImageVersion"),
    }


def run_command(command: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimePreflightError(f"command not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimePreflightError(f"command timed out after {timeout}s: {' '.join(command)}") from exc


def parse_tesseract_version_output(stdout: str) -> tuple[str, str]:
    version_match = re.search(r"^tesseract\s+v?([0-9][^\s]*)", stdout, re.MULTILINE)
    if version_match is None:
        raise RuntimePreflightError("could not determine Tesseract version from tesseract --version")
    leptonica_match = re.search(r"leptonica-([0-9][^\s]*)", stdout)
    if leptonica_match is None:
        raise RuntimePreflightError("could not determine Leptonica version from tesseract --version")
    return version_match.group(1), leptonica_match.group(1)


def parse_language_list_output(stdout: str) -> tuple[str | None, list[str]]:
    directory_match = re.search(r'in "([^"]+)"', stdout)
    tessdata_dir = directory_match.group(1) if directory_match else None
    languages: list[str] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("list of available languages"):
            continue
        languages.append(line)
    return tessdata_dir, languages


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_python_package_versions() -> dict[str, str | None]:
    from importlib import metadata

    versions: dict[str, str | None] = {}
    for name in PYTHON_PACKAGE_NAMES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
        except Exception:  # noqa: BLE001 - metadata is diagnostic only
            versions[name] = None
    return versions


def collect_package_versions(
    packages: tuple[str, ...] = NATIVE_PACKAGE_NAMES,
    *,
    timeout: int = 10,
) -> dict[str, str]:
    if shutil.which("dpkg-query") is None:
        return {}
    versions: dict[str, str] = {}
    for package in packages:
        try:
            result = subprocess.run(
                ["dpkg-query", "-W", "-f=${Package}\t${Version}\n", package],
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode != 0:
            continue
        lines = [line for line in result.stdout.strip().splitlines() if line.strip()]
        if not lines:
            continue
        name, separator, version = lines[-1].partition("\t")
        if separator and name and version:
            versions[name] = version
    return versions


def load_required_font(font_name: str = REQUIRED_FONT, size: int = 40) -> str:
    try:
        from PIL import ImageFont
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        raise RuntimePreflightError(f"Pillow is unavailable for font verification: {exc}") from exc
    try:
        font = ImageFont.truetype(font_name, size)
    except OSError as exc:
        raise RuntimePreflightError(f"required OCR font is unavailable: {font_name}") from exc
    path = getattr(font, "path", None)
    if not path or not Path(path).is_file():
        raise RuntimePreflightError(f"required OCR font path could not be resolved: {font_name}")
    return str(Path(path).resolve())


def import_pytesseract():
    try:
        import pytesseract
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        raise RuntimePreflightError(f"pytesseract wrapper is unavailable: {exc}") from exc
    return pytesseract


def default_engine_factory():
    for path in (LOCAL_BACKEND, PACKAGES):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    try:
        from app.multimodal.ocr.engines import create_engine

        return create_engine("tesseract")
    except Exception as exc:  # noqa: BLE001 - import or engine construction failure
        raise RuntimePreflightError(
            f"production Tesseract engine initialization failed: {type(exc).__name__}: {exc}"
        ) from exc


def execute_engine_ocr_check(engine: Any, font_name: str = REQUIRED_FONT) -> dict[str, Any]:
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        raise RuntimePreflightError(f"OCR Python runtime is unavailable for execution check: {exc}") from exc
    try:
        font = ImageFont.truetype(font_name, 48)
        image = Image.new("RGB", (1600, 380), "white")
        draw = ImageDraw.Draw(image)
        draw.text((60, 60), "RUNTIME", font=font, fill="black", direction="ltr")
        draw.text((60, 190), "مرحبا", font=font, fill="black", direction="rtl", language="ar")
        words = list(engine.recognize(np.asarray(image)))
    except Exception as exc:  # noqa: BLE001 - recognition failures must fail closed
        raise RuntimePreflightError(
            f"OCR execution with eng+ara failed: {type(exc).__name__}: {exc}"
        ) from exc
    texts = [str(getattr(word, "text", word)) for word in words]
    combined = " ".join(texts)
    latin = any("a" <= character.lower() <= "z" for character in combined)
    arabic = any("\u0600" <= character <= "\u06ff" for character in combined)
    if not words or not latin or not arabic:
        raise RuntimePreflightError(
            "OCR execution with eng+ara did not recognize both Latin and Arabic synthetic text"
        )
    return {
        "word_count": len(words),
        "latin_script": latin,
        "arabic_script": arabic,
    }


def _base_summary(expected_version: str, font_name: str, package_source: str) -> dict[str, Any]:
    return {
        "status": "failure",
        "verification_result": "failure",
        "expected_tesseract_version": expected_version,
        "native_package_source": package_source,
        "native_packages": {},
        "runner": {},
        "tesseract": {
            "executable": None,
            "version": None,
            "expected_version": expected_version,
            "leptonica_version": None,
        },
        "languages": {
            "available": [],
            "tessdata_dir": None,
            "english": {
                "language": "eng",
                "available": False,
                "traineddata_path": None,
                "size_bytes": None,
                "sha256": None,
            },
            "arabic": {
                "language": "ara",
                "available": False,
                "traineddata_path": None,
                "size_bytes": None,
                "sha256": None,
            },
        },
        "font": {
            "name": font_name,
            "path": None,
            "available": False,
        },
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
            "packages": {},
        },
        "wrapper": {
            "module": "pytesseract",
            "version": None,
            "tesseract_version": None,
            "languages": [],
            "communication_ok": False,
        },
        "engine": {
            "factory": "create_engine('tesseract')",
            "name": None,
            "version": None,
            "langs": None,
            "available": False,
            "initialization_ok": False,
        },
        "ocr_execution": {
            "succeeded": False,
            "word_count": 0,
            "latin_script": False,
            "arabic_script": False,
        },
        "checks": {name: False for name in CHECK_NAMES},
        "error": None,
    }


def write_summary(path: str | None, summary: dict[str, Any]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def append_step_summary(summary: dict[str, Any]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    languages = summary.get("languages", {})
    lines = [
        "## Native OCR runtime preflight",
        "",
        f"- Verification contract: **{summary['verification_result']}**",
        f"- Tesseract version: `{summary['tesseract']['version']}` "
        f"(expected `{summary['expected_tesseract_version']}`)",
        f"- Leptonica version: `{summary['tesseract']['leptonica_version']}`",
        f"- Languages: {', '.join(languages.get('available', [])) or 'none'}",
        f"- Required font: `{summary['font']['path']}`",
        f"- Pytesseract wrapper version: `{summary['wrapper']['version']}`",
        f"- Production engine: `{summary['engine']['name']}` "
        f"(langs=`{summary['engine']['langs']}`)",
    ]
    if summary.get("error"):
        lines.append(f"- Error: `{summary['error']}`")
    lines.append("")
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def run_preflight(
    expected_version: str = APPROVED_TESSERACT_VERSION,
    *,
    summary_path: str | None = None,
    font_name: str = REQUIRED_FONT,
    package_source: str = DEFAULT_PACKAGE_SOURCE,
    executable_lookup: Callable[[str], str | None] | None = None,
    command_runner: Callable[..., Any] | None = None,
    font_loader: Callable[[str], str] | None = None,
    wrapper_loader: Callable[[], Any] | None = None,
    engine_factory: Callable[[], Any] | None = None,
    engine_ocr_checker: Callable[[Any, str], dict[str, Any]] | None = None,
    platform_collector: Callable[[], dict[str, Any]] | None = None,
    package_collector: Callable[[], dict[str, str]] | None = None,
) -> tuple[int, dict[str, Any]]:
    if executable_lookup is None:
        executable_lookup = shutil.which
    if command_runner is None:
        command_runner = run_command
    if font_loader is None:
        font_loader = load_required_font
    if wrapper_loader is None:
        wrapper_loader = import_pytesseract
    if engine_factory is None:
        engine_factory = default_engine_factory
    if engine_ocr_checker is None:
        engine_ocr_checker = execute_engine_ocr_check
    if platform_collector is None:
        platform_collector = collect_platform_info
    if package_collector is None:
        package_collector = collect_package_versions

    summary = _base_summary(expected_version, font_name, package_source)
    checks: dict[str, bool] = summary["checks"]

    def fail(message: str) -> tuple[int, dict[str, Any]]:
        summary["status"] = "failure"
        summary["verification_result"] = "failure"
        summary["error"] = message
        write_summary(summary_path, summary)
        append_step_summary(summary)
        print(f"native OCR runtime preflight failed: {message}", file=sys.stderr)
        return 1, summary

    if expected_version not in APPROVED_TESSERACT_VERSIONS:
        return fail(
            f"unsupported expected Tesseract version policy: {expected_version}; "
            f"approved versions: {', '.join(APPROVED_TESSERACT_VERSIONS)}"
        )

    try:
        summary["runner"] = platform_collector()
        summary["native_packages"] = package_collector()
        summary["python"]["packages"] = collect_python_package_versions()

        executable = executable_lookup("tesseract")
        summary["tesseract"]["executable"] = executable
        if not executable:
            raise RuntimePreflightError("Tesseract executable was not found on PATH")
        checks["tesseract_executable"] = True

        try:
            version_result = command_runner([executable, "--version"])
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed on execution errors
            raise RuntimePreflightError(f"failed to execute tesseract --version: {exc}") from exc
        if version_result.returncode != 0:
            raise RuntimePreflightError(
                f"tesseract --version exited with status {version_result.returncode}"
            )
        version, leptonica_version = parse_tesseract_version_output(version_result.stdout)
        summary["tesseract"]["version"] = version
        summary["tesseract"]["leptonica_version"] = leptonica_version
        if version != expected_version:
            raise RuntimePreflightError(
                f"unsupported Tesseract runtime version: {version}; expected {expected_version}"
            )
        checks["tesseract_version_policy"] = True

        try:
            languages_result = command_runner([executable, "--list-langs"])
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed on execution errors
            raise RuntimePreflightError(f"failed to execute tesseract --list-langs: {exc}") from exc
        if languages_result.returncode != 0:
            raise RuntimePreflightError(
                f"tesseract --list-langs exited with status {languages_result.returncode}"
            )
        tessdata_dir, languages = parse_language_list_output(languages_result.stdout)
        summary["languages"]["available"] = sorted(languages)
        summary["languages"]["tessdata_dir"] = tessdata_dir
        for language in REQUIRED_LANGUAGES:
            key = "english" if language == "eng" else "arabic"
            summary["languages"][key]["available"] = language in languages
            checks[f"{key}_language_data"] = language in languages
        missing_languages = [language for language in REQUIRED_LANGUAGES if language not in languages]
        if missing_languages:
            raise RuntimePreflightError(
                "missing required Tesseract language data: " + ", ".join(missing_languages)
            )
        if not tessdata_dir or not Path(tessdata_dir).is_dir():
            raise RuntimePreflightError(
                f"could not determine Tesseract tessdata directory: {tessdata_dir}"
            )
        for language in REQUIRED_LANGUAGES:
            key = "english" if language == "eng" else "arabic"
            traineddata_path = Path(tessdata_dir) / f"{language}.traineddata"
            summary["languages"][key]["traineddata_path"] = str(traineddata_path)
            if not traineddata_path.is_file():
                checks[f"{key}_language_data"] = False
                raise RuntimePreflightError(
                    f"required {LANGUAGE_NAMES[language]} traineddata file is missing: {traineddata_path}"
                )
            summary["languages"][key]["size_bytes"] = traineddata_path.stat().st_size
            summary["languages"][key]["sha256"] = sha256_file(traineddata_path)
            checks[f"{key}_language_data"] = True

        try:
            font_path = font_loader(font_name)
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed on font resolution errors
            raise RuntimePreflightError(f"required OCR font is unavailable: {font_name}: {exc}") from exc
        if not font_path or not Path(font_path).is_file():
            raise RuntimePreflightError(f"required OCR font path is unavailable: {font_name}")
        summary["font"].update({"name": font_name, "path": str(font_path), "available": True})
        checks["required_font"] = True

        try:
            wrapper = wrapper_loader()
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed on wrapper import errors
            raise RuntimePreflightError(f"pytesseract wrapper is unavailable: {exc}") from exc
        wrapper_version = getattr(wrapper, "__version__", None)
        summary["wrapper"]["version"] = str(wrapper_version) if wrapper_version is not None else None
        try:
            reported_version = str(wrapper.get_tesseract_version())
        except Exception as exc:  # noqa: BLE001 - wrapper communication failure
            raise RuntimePreflightError("pytesseract could not communicate with Tesseract") from exc
        summary["wrapper"]["tesseract_version"] = reported_version
        if reported_version != expected_version:
            raise RuntimePreflightError(
                f"pytesseract reported Tesseract version {reported_version}; expected {expected_version}"
            )
        try:
            wrapper_languages = sorted(str(language) for language in wrapper.get_languages(config=""))
        except Exception as exc:  # noqa: BLE001 - wrapper language query failure
            raise RuntimePreflightError("pytesseract could not list Tesseract languages") from exc
        summary["wrapper"]["languages"] = wrapper_languages
        missing_wrapper_languages = [
            language for language in REQUIRED_LANGUAGES if language not in wrapper_languages
        ]
        if missing_wrapper_languages:
            raise RuntimePreflightError(
                "pytesseract did not report required language data: "
                + ", ".join(missing_wrapper_languages)
            )
        summary["wrapper"]["communication_ok"] = True
        checks["pytesseract_communication"] = True

        try:
            engine = engine_factory()
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - engine construction failure
            raise RuntimePreflightError(
                f"production Tesseract engine initialization failed: {type(exc).__name__}: {exc}"
            ) from exc
        if engine is None:
            raise RuntimePreflightError("production Tesseract engine initialization returned no engine")
        engine_name = getattr(engine, "name", None)
        engine_version = getattr(engine, "version", None)
        engine_langs = getattr(engine, "langs", None)
        engine_available = bool(getattr(engine, "available", False))
        summary["engine"].update(
            {
                "name": engine_name,
                "version": str(engine_version) if engine_version is not None else None,
                "langs": engine_langs,
                "available": engine_available,
            }
        )
        if engine_name != "tesseract" or not engine_available or engine_langs != "eng+ara":
            raise RuntimePreflightError(
                "production Tesseract engine did not initialize with tesseract and eng+ara"
            )
        summary["engine"]["initialization_ok"] = True
        checks["engine_initialization"] = True

        try:
            execution = engine_ocr_checker(engine, font_name)
        except RuntimePreflightError:
            raise
        except Exception as exc:  # noqa: BLE001 - OCR execution failure
            raise RuntimePreflightError(
                f"OCR execution with eng+ara failed: {type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(execution, dict) or int(execution.get("word_count", 0)) < 1:
            raise RuntimePreflightError("OCR execution with eng+ara returned no recognized words")
        if not execution.get("latin_script") or not execution.get("arabic_script"):
            raise RuntimePreflightError(
                "OCR execution with eng+ara did not recognize both Latin and Arabic synthetic text"
            )
        summary["ocr_execution"].update(
            {
                "succeeded": True,
                "word_count": int(execution["word_count"]),
                "latin_script": bool(execution["latin_script"]),
                "arabic_script": bool(execution["arabic_script"]),
            }
        )
        checks["ocr_execution_both_languages"] = True
    except RuntimePreflightError as exc:
        return fail(str(exc))
    except Exception as exc:  # noqa: BLE001 - fail closed on unexpected preflight errors
        return fail(f"unexpected native OCR runtime preflight failure: {type(exc).__name__}: {exc}")

    summary["status"] = "success"
    summary["verification_result"] = "success"
    summary["error"] = None
    write_summary(summary_path, summary)
    append_step_summary(summary)
    print(json.dumps(summary, sort_keys=True))
    return 0, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-tesseract-version",
        default=os.environ.get("TESSERACT_VERSION", APPROVED_TESSERACT_VERSION),
        help="Approved Tesseract runtime version",
    )
    parser.add_argument("--font-name", default=REQUIRED_FONT, help="Required test font name")
    parser.add_argument(
        "--package-source",
        default=DEFAULT_PACKAGE_SOURCE,
        help="Documented native package source recorded in the summary",
    )
    parser.add_argument("--summary", help="Optional JSON runtime summary artifact path")
    args = parser.parse_args(argv)
    code, _ = run_preflight(
        args.expected_tesseract_version,
        summary_path=args.summary,
        font_name=args.font_name,
        package_source=args.package_source,
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
