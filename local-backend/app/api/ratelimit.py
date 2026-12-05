"""Per-conversation sliding-window rate limits, shared by the vault-reading routes.

`/demask` and `/mapping` both take a conversation_id and both read the vault, so both need the
same rule: one conversation must not be able to hammer the process. The algorithm existed twice
(with different windows), which is how the two copies started to disagree.

State stays in the importing module (`_CALLS` / `_DEMASK_CALLS`) so each route keeps its own
budget and its own tests can reset it; only the loop lives here.
"""
from __future__ import annotations

import time
from collections import deque

from fastapi import HTTPException


def per_conversation_limit(calls: dict[str, deque[float]], key: str, *, max_calls: int,
                           window_s: int, detail: str) -> None:
    """Record one call for `key`; raise 429 if it exceeded `max_calls` in the last `window_s`."""
    now = time.monotonic()
    window = calls[key]
    # Drop entries that fell out of the window.
    while window and window[0] < now - window_s:
        window.popleft()
    if len(window) >= max_calls:
        raise HTTPException(status_code=429, detail=detail)
    window.append(now)
