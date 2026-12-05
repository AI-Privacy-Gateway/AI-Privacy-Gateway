"""POST /mapping — the fake→real entries of ONE conversation, for local display-time demasking.

Why this exists: the extension restores real values in the ChatGPT/Gemini page as the reply
streams in. Doing that per streamed chunk through /demask would blow its rate limit and add a
round trip per token, so the extension asks for the (small) mapping once per change and replaces
text locally.

It exposes exactly what /demask already can (real values for known fakes), so it carries the
same protections: token + loopback/Origin checks, conversation_id validation, a per-conversation
rate limit, and an audit record (metadata only) whenever entries are actually delivered.

The client sends the vault `version` it already holds; when nothing changed the answer is just
`{changed: false}` — no entries cross the wire and nothing is audited.
"""
from __future__ import annotations

import logging
from collections import defaultdict, deque
from typing import Optional

from app import cloud_sync
from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, field_validator

from app.pipeline.engine import _vault
from app.api.ratelimit import per_conversation_limit
from app.security.deps import require_local_token
from dlp_core.audit import build_demask_audit_record, emit_demask_audit
from dlp_core.vault import CONVERSATION_ID_ERROR, is_valid_conversation_id

router = APIRouter()

_MAX_CALLS = 600          # version checks are cheap; this only stops a runaway client
_WINDOW_S = 600
_CALLS: dict[str, deque[float]] = defaultdict(deque)


class MappingRequest(BaseModel):
    conversation_id: str
    since_version: Optional[int] = None

    @field_validator("conversation_id")
    @classmethod
    def _valid(cls, v: str) -> str:
        if not is_valid_conversation_id(v):
            raise ValueError(CONVERSATION_ID_ERROR)
        return v


class MappingEntry(BaseModel):
    fake: str
    real: str


class MappingResponse(BaseModel):
    version: int
    changed: bool
    entries: list[MappingEntry] = []


def _rate_limit(conv: str) -> None:
    """Per-conversation sliding window (shared with /demask). Raises 429 if exceeded."""
    per_conversation_limit(_CALLS, conv, max_calls=_MAX_CALLS, window_s=_WINDOW_S,
                           detail="Mapping rate limit exceeded for this conversation")


@router.post("/mapping", response_model=MappingResponse)
def get_mapping(request: Request, body: MappingRequest, authorization: str | None = Header(None)):
    require_local_token(request, authorization)
    _rate_limit(body.conversation_id)

    version = _vault.version(body.conversation_id)
    logger = logging.getLogger("privacy_gateway.mapping")
    if body.since_version is not None and body.since_version == version:
        logger.info("MAPPING since=%s version=%s entries=0 unchanged=true",
                    body.since_version, version)
        return MappingResponse(version=version, changed=False)

    entries = [MappingEntry(fake=f, real=r) for f, r in _vault.items(body.conversation_id)]
    # Counts only: never the conversation ID, a surrogate value or a real value. The response
    # itself carries the mapping (the extension needs it); logs must not.
    logger.info("MAPPING since=%s version=%s entries=%d",
                body.since_version, version, len(entries))
    if entries:   # delivering real values is a demask-class event: audit it (counts only)
        emit_demask_audit(build_demask_audit_record(
            conversation_id=body.conversation_id, replacements_made=len(entries), text_length=0))
        cloud_sync.record_event("demask", entity_count=len(entries), conversation_id=body.conversation_id)
    return MappingResponse(version=version, changed=True, entries=entries)
