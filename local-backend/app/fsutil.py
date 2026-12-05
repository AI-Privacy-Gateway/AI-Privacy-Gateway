"""Filesystem helpers shared by the API and the multimodal pipeline.

Both layers create temporary files they must not leak if a step fails half-way, and both must
treat "already gone" as success — so the ignore-OSError unlink lived in two places and drifted
into two names (`_cleanup`, `_remove`). It lives here now.
"""
from __future__ import annotations

import os


def unlink_quiet(*paths: str | os.PathLike[str]) -> None:
    """Delete each path, ignoring missing files and permission errors.

    Used on the cleanup path, where raising would mask the original failure (or turn a
    successful response into a 500 because a temp file was already removed).
    """
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass
