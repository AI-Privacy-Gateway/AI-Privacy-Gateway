"""OCR engine protocol and the one error every adapter raises when OCR is unavailable.

F3 plugs a real engine (PaddleOCR, docTR or Tesseract) into this protocol. The base install
must not import any of them: the engine is an optional extra and is constructed lazily, only
when DLP_OCR_ENABLED is on and a scanned page actually needs it.
"""
from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from app.multimodal.visual.types import OcrWord


class OcrUnavailable(RuntimeError):
    """No OCR engine is installed/loaded. The file must fail closed, never pass through."""


class OcrTimeout(RuntimeError):
    """OCR of a page ran past its page or document budget. The file must fail closed: nothing
    that was only partly processed is released."""


class OcrFailed(RuntimeError):
    """The engine ran but did not produce a usable result (non-zero exit, unparsable output).
    The message is a machine code, never engine output (which may echo page text)."""


@runtime_checkable
class OcrEngine(Protocol):
    name: str
    available: bool

    def recognize(self, image_path: str) -> Sequence[OcrWord]:
        """Return words with pixel boxes and offsets into the concatenated text.

        Engines may also accept a keyword `timeout` (seconds) and raise `OcrTimeout`; the PDF
        handler passes it when the signature has it, and checks the elapsed time either way."""
        ...


__all__ = ["OcrEngine", "OcrFailed", "OcrTimeout", "OcrUnavailable"]
