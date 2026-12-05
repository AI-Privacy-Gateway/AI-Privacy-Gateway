"""POST /mask — mask PII in text.

Request validation, authentication, one call to the shared masking service, and response
mapping. The detect -> block check -> mask -> residual scan -> audit sequence lives in
`app.services.masking` so the Gateway and the rewrite path can reuse it without FastAPI.

`safe_to_send` means: no residual leak, no blocked detector, AND (coverage is complete OR strict
mode is off). Coverage is always reported (`coverage_complete`, `uncovered_labels`,
`degraded_reasons`) so a client never has to guess what was NOT checked. Strict mode comes from
the request's `strict` field, else the DLP_STRICT environment variable.

The endpoint is a plain `def`: FastAPI runs it in its thread pool, so slow model inference
can't freeze the event loop (and /health) for everyone else.
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, field_validator

from app.pipeline import engine
from app.security.deps import require_local_token
from app.services.masking import mask_text
from dlp_core.masker import MaskingError, RequestBlockedError
from dlp_core.vault import CONVERSATION_ID_ERROR, VaultCapacityError, is_valid_conversation_id

router = APIRouter()

# Conversation IDs are used as vault keys. Match the same pattern as /demask
# to prevent vault cross-contamination and keep audit logs parseable.


class MaskRequest(BaseModel):
    text: str
    conversation_id: str = "default"
    entity_schema: list[str] | None = None      # accepted for compatibility, ignored
    strict: bool | None = None

    @field_validator("conversation_id")
    @classmethod
    def _validate_conv_id(cls, v: str) -> str:
        if not is_valid_conversation_id(v):
            raise ValueError(CONVERSATION_ID_ERROR)
        return v


class MaskResponse(BaseModel):
    masked_text: str
    suggested_rewrite: str | None = None   # populated only when DLP_REWRITE_ENABLED is on
    entities_found: int
    entity_types: list[str]
    leaks: list[dict]
    safe_to_send: bool
    degraded: bool = False
    blocked: bool = False
    coverage_complete: bool = True
    uncovered_labels: list[str] = []
    degraded_reasons: list[str] = []
    strict: bool = False


@router.post("/mask", response_model=MaskResponse)
def mask_pii(request: Request, body: MaskRequest, authorization: str | None = Header(None)):
    require_local_token(request, authorization)
    if len(body.text) > engine.MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail=f"Text longer than {engine.MAX_TEXT_CHARS} characters")

    try:
        outcome = mask_text(body.text, body.conversation_id, body.strict)
    except RequestBlockedError as exc:
        # Policy decided this request must not be sent. Return 422 so the extension
        # can distinguish "blocked by policy" from "masking failed" (503) and from
        # "request was malformed" (422). The detail carries the entity type and rule
        # so the user understands which entity triggered the block.
        raise HTTPException(
            status_code=422,
            detail={"reason": "blocked_by_policy", "entity_type": exc.entity_type, "rule": exc.rule},
        )
    except (MaskingError, VaultCapacityError):
        raise HTTPException(status_code=503, detail="Masking failed")   # nothing is returned for sending

    if outcome.blocked:
        raise HTTPException(status_code=503, detail="Detection blocked: critical detector failed")

    return MaskResponse(
        masked_text=outcome.masked_text,
        suggested_rewrite=outcome.suggested_rewrite,
        entities_found=len(outcome.spans),
        entity_types=sorted({s.label for s in outcome.spans}),
        leaks=list(outcome.leaks),
        safe_to_send=outcome.safe_to_send,
        degraded=outcome.degraded,
        blocked=outcome.blocked,
        coverage_complete=outcome.coverage_complete,
        uncovered_labels=list(outcome.uncovered_labels),
        degraded_reasons=list(outcome.degraded_reasons),
        strict=outcome.strict,
    )
