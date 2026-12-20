"""Safe image decode/encode for the F3 image path (OpenCV, optional extra).

* Format comes from the bytes, never the name. Only PNG, JPEG and WebP are supported.
* A pixel ceiling (DLP_IMAGE_MAX_PIXELS, default 40 MP) is checked from the header before the
  pixels are decoded, so a decompression bomb is refused without allocating it.
* Output is re-encoded from pixels, which drops EXIF/XMP/ICC metadata (GPS position, camera
  serial, author) and any trailing data appended after the image.

`import cv2` happens here, lazily: importing `app.multimodal.visual` does not load OpenCV.
"""
from __future__ import annotations

import os
import struct

DEFAULT_MAX_PIXELS = 40_000_000
SUPPORTED_FORMATS = ("png", "jpeg", "webp")


class ImageFormatError(ValueError):
    """Short machine codes only: the pipeline turns these into `parse_failed:<code>`."""


def max_pixels() -> int:
    try:
        return max(1, int(os.environ.get("DLP_IMAGE_MAX_PIXELS", DEFAULT_MAX_PIXELS)))
    except ValueError:
        return DEFAULT_MAX_PIXELS


def sniff_format(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + length
    return None


def _webp_size(data: bytes) -> tuple[int, int] | None:
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    if chunk == b"VP8 " and len(data) >= 30:
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


def header_size(data: bytes, fmt: str) -> tuple[int, int] | None:
    """(width, height) read from the header, or None if the header is unreadable."""
    if fmt == "png" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if fmt == "jpeg":
        return _jpeg_size(data)
    if fmt == "webp":
        return _webp_size(data)
    return None


def decode(data: bytes):
    """Return (BGR uint8 array, format). Raises ImageFormatError with a machine code."""
    fmt = sniff_format(data)
    if fmt is None:
        raise ImageFormatError("unsupported_image_format")
    size = header_size(data, fmt)
    if size is None:
        raise ImageFormatError("unreadable_image_header")
    if size[0] <= 0 or size[1] <= 0 or size[0] * size[1] > max_pixels():
        raise ImageFormatError("image_too_large")
    import cv2
    import numpy as np

    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.ndim != 3 or image.shape[2] != 3:
        raise ImageFormatError("cannot_decode_image")
    if image.shape[0] * image.shape[1] > max_pixels():
        raise ImageFormatError("image_too_large")
    return image, fmt


def encode(image, fmt: str) -> bytes:
    import cv2

    if fmt == "png":
        ok, buf = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    elif fmt == "jpeg":
        ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    elif fmt == "webp":
        ok, buf = cv2.imencode(".webp", image, [cv2.IMWRITE_WEBP_QUALITY, 92])
    else:
        raise ImageFormatError("unsupported_image_format")
    if not ok:
        raise ImageFormatError("cannot_encode_image")
    return buf.tobytes()


__all__ = ["DEFAULT_MAX_PIXELS", "ImageFormatError", "SUPPORTED_FORMATS", "decode", "encode",
           "header_size", "max_pixels", "sniff_format"]
