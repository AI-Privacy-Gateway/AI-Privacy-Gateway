"""POST /demask — restore real values in LLM response.

Uses dlp_core.Demasker: single regex pass, longest fake first, word-boundary guards.

Every demask call is the most security-sensitive operation in the system: it returns
real PII. So every call:
  - emits a metadata-only DemaskAuditRecord (no text, no value, no surrogate)
  - is rate-limited per conversation (default 100 calls / 10 minutes) to prevent
    a runaway or compromised client from bulk-unmasking an entire vault
  - validates conversation_id format to prevent vault cross-contamination
"""
from __future__ import annotations

from collections import defaultdict, deque

from app import cloud_sync
from fastapi import APIRouter, Request, Header
from pydantic import BaseModel, field_validator

from app.pipeline.engine import _demasker
from app.api.ratelimit import per_conversation_limit
from app.security.deps import require_local_token
from dlp_core.audit import build_demask_audit_record, emit_demask_audit
from dlp_core.vault import CONVERSATION_ID_ERROR, is_valid_conversation_id

router = APIRouter()

# Per-conversation rate limit: N calls per window. A conversation is the natural
# unit because the vault is per-conversation — an attacker who can call /demask
# freely on one conversation could walk every fake back to its real value.
_DEMASK_MAX_CALLS = 100
_DEMASK_WINDOW_S = 600   # 10 minutes
_DEMASK_CALLS: dict[str, deque[float]] = defaultdict(deque)

class DemaskRequest(BaseModel):
    text: str
    conversation_id: str = "default"

    @field_validator("conversation_id")
    @classmethod
    def _validate_conv_id(cls, v: str) -> str:
        if not is_valid_conversation_id(v):
            raise ValueError(CONVERSATION_ID_ERROR)
        return v


class DemaskResponse(BaseModel):
    restored_text: str
    replacements_made: int


def _check_rate_limit(conversation_id: str) -> None:
    """Per-conversation sliding window (shared with /mapping). Raises 429 if exceeded."""
    per_conversation_limit(
        _DEMASK_CALLS, conversation_id, max_calls=_DEMASK_MAX_CALLS, window_s=_DEMASK_WINDOW_S,
        detail=f"Demask rate limit exceeded for conversation '{conversation_id}': "
               f"max {_DEMASK_MAX_CALLS} calls per {_DEMASK_WINDOW_S}s",
    )


@router.post("/demask", response_model=DemaskResponse)
def demask_pii(
    request: Request,
    body: DemaskRequest,
    authorization: str | None = Header(None),
):
    require_local_token(request, authorization)

    _check_rate_limit(body.conversation_id)

    restored_text, count = _demasker.restore(body.text, body.conversation_id)

    # Audit every demask call. The record contains metadata only: conversation_id,
    # replacement count, and input text length. NEVER the text, the restored
    # values, or any substring of either.
    emit_demask_audit(build_demask_audit_record(
        conversation_id=body.conversation_id,
        replacements_made=count,
        text_length=len(body.text),
    ))

    cloud_sync.record_event("demask", entity_count=count, conversation_id=body.conversation_id)

    return DemaskResponse(
        restored_text=restored_text,
        replacements_made=count,
    )
