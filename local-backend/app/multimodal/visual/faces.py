"""Face detection with YuNet (ONNX, run by OpenCV's FaceDetectorYN).

The model is pinned in scripts/models.json (`face-yunet`) and fetched with
`python scripts/fetch_model.py --name face-yunet`. The path comes from DLP_FACE_MODEL; a
missing model raises `VisualUnavailable`, so an image is never sent with faces uninspected.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from .base import VisualUnavailable
from .types import VisualRegion

DEFAULT_MODEL = Path(__file__).resolve().parents[3] / "models" / "face-yunet" / "face_detection_yunet_2023mar.onnx"
DEFAULT_SCORE = 0.6
#: YuNet is trained on ~640 px inputs. Larger images are scaled down for detection and the boxes
#: scaled back; a face that becomes smaller than ~10 px at this size can be missed.
DETECT_MAX_SIDE = 1280


def model_path() -> Path:
    """DLP_FACE_MODEL may name the .onnx file or the folder fetch_model.py downloaded it to."""
    path = Path(os.environ.get("DLP_FACE_MODEL") or DEFAULT_MODEL)
    if path.is_dir():
        path = path / DEFAULT_MODEL.name
    return path


class YuNetFaceDetector:
    name = "yunet"
    label = "FACE"

    def __init__(self, path: str | Path | None = None, score: float | None = None) -> None:
        self.path = Path(path) if path else model_path()
        self.score = float(score if score is not None else os.environ.get("DLP_FACE_SCORE", DEFAULT_SCORE))
        self._net = None
        self._lock = threading.Lock()          # FaceDetectorYN keeps per-call state (input size)

    @property
    def available(self) -> bool:
        return self.path.is_file()

    def _load(self):
        if self._net is None:
            if not self.available:
                raise VisualUnavailable("face_model_missing")
            import cv2

            try:
                cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
            except AttributeError:
                pass
            try:
                self._net = cv2.FaceDetectorYN.create(str(self.path), "", (320, 320), self.score, 0.3, 5000)
            except cv2.error as exc:
                raise VisualUnavailable("face_model_invalid") from exc
        return self._net

    def detect(self, image_path: str) -> list[VisualRegion]:
        from .imageio import decode

        with open(image_path, "rb") as handle:
            image, _ = decode(handle.read())
        return self.detect_array(image)

    def detect_array(self, image, page: int = 0) -> list[VisualRegion]:
        import cv2

        h, w = image.shape[:2]
        scale = min(1.0, DETECT_MAX_SIDE / max(h, w))
        work = image if scale == 1.0 else cv2.resize(image, (max(1, int(w * scale)), max(1, int(h * scale))),
                                                     interpolation=cv2.INTER_AREA)
        with self._lock:
            net = self._load()
            net.setInputSize((work.shape[1], work.shape[0]))
            _, faces = net.detect(work)
        regions: list[VisualRegion] = []
        for row in faces if faces is not None else ():
            x, y, fw, fh, score = (float(v) for v in (row[0], row[1], row[2], row[3], row[-1]))
            x0, y0 = max(0.0, x / scale), max(0.0, y / scale)
            x1, y1 = min(float(w), (x + fw) / scale), min(float(h), (y + fh) / scale)
            if x1 > x0 and y1 > y0:
                regions.append(VisualRegion(page, (x0, y0, x1, y1), self.label, min(max(score, 0.0), 1.0), self.name))
        return regions


__all__ = ["DEFAULT_MODEL", "YuNetFaceDetector", "model_path"]
