"""The one guard every protected local-backend route shares.

Two checks, always together and always in this order:

  1. Origin + Host — the request must arrive on loopback from an allowed extension Origin.
     A web page that merely reached the port fails here (403).
  2. Install token — `Authorization: Bearer <token>` must match this install's token (401).

These routes either change what gets masked or reveal what was masked, so they must never be
callable by a web page or by anything that merely reached the port.

This used to be copy-pasted into six routers as three near-identical lines each; keeping it
in one place is what stops the checks from drifting apart.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, Request

from app.security.auth import verify_token
from app.security.origin_check import check_origin


def require_local_token(request: Request, authorization: Optional[str]) -> None:
    """403 on a disallowed Origin/Host, 401 unless the install token matches.

    Returns nothing — reaching the next statement means the request is trusted.
    """
    check_origin(request)
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not verify_token(token):
        raise HTTPException(status_code=401, detail="Invalid or missing token")
