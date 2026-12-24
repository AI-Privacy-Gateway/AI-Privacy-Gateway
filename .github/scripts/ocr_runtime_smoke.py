"""CI-owned English and Arabic synthetic OCR runtime smoke checks.

These checks render deterministic, synthetic, non-sensitive text with the required
DejaVu test font and recognize it through the production Tesseract engine. They
verify that direct Tesseract execution, font rendering and both language models
function against the selected native runtime. They do not establish end-to-end
Arabic PII detection or redaction behavior; that remains the OCR feature owner's
tests.

Diagnostics contain counts and statuses only, never raw OCR output or document
content.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable

from ocr_runtime_preflight import (
    LOCAL_BACKEND,
    PACKAGES,
    REQUIRED_FONT,
    RuntimePreflightError,
    load_required_font,
)

ENGLISH_TEXT = "Doppel OCR runtime smoke check"
ARABIC_TEXT = "مرحبا بالعالم"

INVISIBLE_CHARACTERS = {
    "\u200b",
    "\u200c",
    "\u200d",
    "\u200e",
    "\u200f",
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
    "\ufeff",
}
ARABIC_DIACRITICS = {chr(codepoint) for codepoint in range(0x064B, 0x0660)} | {"\u0670"}
ARABIC_NORMALIZATION = {
    "\u0622": "\u0627",
    "\u0623": "\u0627",
    "\u0625": "\u0627",
    "\u0649": "\u064a",
}


class RuntimeSmokeError(ValueError):
    """A synthetic runtime smoke check did not pass."""


def normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(" " if character in "\r\n\t" else character for character in normalized)
    cleaned = []
    for character in normalized:
        if character in INVISIBLE_CHARACTERS:
            continue
        if character in ARABIC_DIACRITICS or character == "\u0640":
            continue
        cleaned.append(ARABIC_NORMALIZATION.get(character, character))
    return " ".join("".join(cleaned).casefold().split())


def text_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+|[\u0621-\u064a]+", normalize_text(text))


def default_font_path_provider(font_name: str = REQUIRED_FONT) -> str:
    try:
        return load_required_font(font_name)
    except RuntimePreflightError as exc:
        raise RuntimeSmokeError(str(exc)) from exc


def default_render_text(text: str, font_name: str = REQUIRED_FONT, size: int = 56):
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # noqa: BLE001 - optional runtime dependency
        raise RuntimeSmokeError(f"OCR Python runtime is unavailable for smoke rendering: {exc}") from exc
    try:
        font = ImageFont.truetype(font_name, size)
        image = Image.new("RGB", (1600, 280), "white")
        draw = ImageDraw.Draw(image)
        is_arabic = any("\u0600" <= character <= "\u06ff" for character in text)
        if is_arabic:
            draw.text((80, 80), text, font=font, fill="black", direction="rtl", language="ar")
        else:
            draw.text((80, 80), text, font=font, fill="black", direction="ltr", language="en")
        return np.asarray(image)
    except OSError as exc:
        raise RuntimeSmokeError(f"required OCR font is unavailable during rendering: {font_name}") from exc
    except Exception as exc:  # noqa: BLE001 - rendering failures must fail closed
        raise RuntimeSmokeError(
            f"synthetic OCR text rendering failed: {type(exc).__name__}"
        ) from exc


def default_engine_factory(langs: str):
    for path in (LOCAL_BACKEND, PACKAGES):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    try:
        from app.multimodal.ocr.engines import create_engine

        return create_engine("tesseract", langs=langs)
    except Exception as exc:  # noqa: BLE001 - import or engine construction failure
        raise RuntimeSmokeError(
            f"production Tesseract engine initialization failed for {langs}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc


def _word_text(word: Any) -> str:
    if isinstance(word, dict):
        return str(word.get("text", ""))
    return str(getattr(word, "text", word))


def _base_summary(font_name: str) -> dict[str, Any]:
    return {
        "status": "failure",
        "verification_result": "failure",
        "font": {"name": font_name, "path": None, "available": False},
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
        },
        "checks": {
            "required_font_available": False,
            "english_rendered": False,
            "english_recognized": False,
            "arabic_rendered": False,
            "arabic_recognized": False,
            "production_engine_invoked": False,
        },
        "results": {
            "english": {
                "language": "eng",
                "expected_token_count": len(text_tokens(ENGLISH_TEXT)),
                "matched_token_count": 0,
                "recognized_word_count": 0,
                "recognized_character_count": 0,
                "engine_name": None,
                "engine_version": None,
                "engine_langs": None,
                "passed": False,
            },
            "arabic": {
                "language": "ara",
                "expected_token_count": len(text_tokens(ARABIC_TEXT)),
                "matched_token_count": 0,
                "recognized_word_count": 0,
                "recognized_character_count": 0,
                "engine_name": None,
                "engine_version": None,
                "engine_langs": None,
                "passed": False,
            },
        },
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
    lines = [
        "## Native OCR runtime smoke checks",
        "",
        f"- Verification contract: **{summary['verification_result']}**",
        f"- Required font: `{summary['font']['path']}`",
        f"- English synthetic smoke: **{'passed' if summary['checks']['english_recognized'] else 'failed'}** "
        f"({summary['results']['english']['matched_token_count']}/"
        f"{summary['results']['english']['expected_token_count']} expected tokens)",
        f"- Arabic synthetic smoke: **{'passed' if summary['checks']['arabic_recognized'] else 'failed'}** "
        f"({summary['results']['arabic']['matched_token_count']}/"
        f"{summary['results']['arabic']['expected_token_count']} expected tokens)",
    ]
    if summary.get("error"):
        lines.append(f"- Error: `{summary['error']}`")
    lines.append("")
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def run_smoke(
    *,
    summary_path: str | None = None,
    font_name: str = REQUIRED_FONT,
    font_path_provider: Callable[[str], str] | None = None,
    renderer: Callable[[str, str], Any] | None = None,
    engine_factory: Callable[[str], Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    if font_path_provider is None:
        font_path_provider = default_font_path_provider
    if renderer is None:
        renderer = default_render_text
    if engine_factory is None:
        engine_factory = default_engine_factory

    summary = _base_summary(font_name)
    checks = summary["checks"]

    def fail(message: str) -> tuple[int, dict[str, Any]]:
        summary["status"] = "failure"
        summary["verification_result"] = "failure"
        summary["error"] = message
        write_summary(summary_path, summary)
        append_step_summary(summary)
        print(f"native OCR runtime smoke check failed: {message}", file=sys.stderr)
        return 1, summary

    try:
        try:
            font_path = font_path_provider(font_name)
        except RuntimeSmokeError as exc:
            raise RuntimeSmokeError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - fail closed on font resolution errors
            raise RuntimeSmokeError(f"required OCR font is unavailable: {font_name}: {exc}") from exc
        if not font_path:
            raise RuntimeSmokeError(f"required OCR font path is unavailable: {font_name}")
        summary["font"].update({"name": font_name, "path": str(font_path), "available": True})
        checks["required_font_available"] = True

        fixtures = (
            ("english", "eng", ENGLISH_TEXT, "English"),
            ("arabic", "ara", ARABIC_TEXT, "Arabic"),
        )
        for key, language, text, label in fixtures:
            try:
                image = renderer(text, font_name)
            except RuntimeSmokeError as exc:
                raise RuntimeSmokeError(f"{label} synthetic OCR text rendering failed: {exc}") from exc
            except Exception as exc:  # noqa: BLE001 - rendering failures must fail closed
                raise RuntimeSmokeError(
                    f"{label} synthetic OCR text rendering failed: {type(exc).__name__}"
                ) from exc
            checks[f"{key}_rendered"] = True

            try:
                engine = engine_factory(language)
            except RuntimeSmokeError:
                raise
            except Exception as exc:  # noqa: BLE001 - engine construction failure
                raise RuntimeSmokeError(
                    f"production Tesseract engine initialization failed for {language}: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
            if engine is None:
                raise RuntimeSmokeError(
                    f"production Tesseract engine initialization returned no engine for {language}"
                )
            engine_name = getattr(engine, "name", None)
            engine_version = getattr(engine, "version", None)
            engine_langs = getattr(engine, "langs", None)
            if (
                engine_name != "tesseract"
                or getattr(engine, "available", True) is not True
                or engine_langs != language
            ):
                raise RuntimeSmokeError(
                    f"production Tesseract engine did not initialize for {language} "
                    f"with the requested language"
                )

            try:
                words = list(engine.recognize(image))
            except Exception as exc:  # noqa: BLE001 - direct runtime invocation failure
                raise RuntimeSmokeError(
                    f"{label} OCR invocation through the production Tesseract engine failed: "
                    f"{type(exc).__name__}"
                ) from exc
            checks["production_engine_invoked"] = True

            recognized_text = " ".join(_word_text(word) for word in words)
            expected_tokens = text_tokens(text)
            observed_tokens = set(text_tokens(recognized_text))
            matched_tokens = [token for token in expected_tokens if token in observed_tokens]
            result = summary["results"][key]
            result.update(
                {
                    "language": language,
                    "expected_token_count": len(expected_tokens),
                    "matched_token_count": len(matched_tokens),
                    "recognized_word_count": len(words),
                    "recognized_character_count": len(recognized_text.strip()),
                    "engine_name": engine_name,
                    "engine_version": str(engine_version) if engine_version is not None else None,
                    "engine_langs": engine_langs,
                    "passed": bool(expected_tokens) and len(matched_tokens) == len(expected_tokens),
                }
            )
            if not result["passed"]:
                raise RuntimeSmokeError(
                    f"{label} synthetic OCR smoke text was not recognized as expected "
                    f"({len(matched_tokens)}/{len(expected_tokens)} expected tokens)"
                )
            checks[f"{key}_recognized"] = True
    except RuntimeSmokeError as exc:
        return fail(str(exc))
    except Exception as exc:  # noqa: BLE001 - fail closed on unexpected smoke failures
        return fail(f"unexpected native OCR runtime smoke failure: {type(exc).__name__}: {exc}")

    summary["status"] = "success"
    summary["verification_result"] = "success"
    summary["error"] = None
    write_summary(summary_path, summary)
    append_step_summary(summary)
    print(json.dumps(summary, sort_keys=True))
    return 0, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-name", default=REQUIRED_FONT, help="Required test font name")
    parser.add_argument("--summary", help="Optional JSON smoke summary artifact path")
    args = parser.parse_args(argv)
    code, _ = run_smoke(
        summary_path=args.summary,
        font_name=args.font_name,
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
