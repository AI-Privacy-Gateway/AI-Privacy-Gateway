"""Visual detector protocol: faces, signatures, QR codes and barcodes.

The protocol is dependency-free. F3's ONNX/OpenCV implementations are optional extras and are
imported lazily; a missing detector raises `VisualUnavailable` and the file must fail closed
rather than pass an uninspected image through.
"""
from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from .types import VisualRegion


class VisualUnavailable(RuntimeError):
    """No visual detector is installed/loaded. The image must not be sent uninspected."""


@runtime_checkable
class VisualDetector(Protocol):
    name: str
    available: bool

    def detect(self, image_path: str) -> Sequence[VisualRegion]:
        ...


class StubVisualDetector:
    """The scaffold detector: explicit, unavailable, and never opens the image."""

    name = "stub"
    available = False
    unavailable_reason = "VisualNotImplemented"

    def detect(self, image_path: str) -> Sequence[VisualRegion]:
        raise VisualUnavailable("visual")


__all__ = ["StubVisualDetector", "VisualDetector", "VisualUnavailable"]
