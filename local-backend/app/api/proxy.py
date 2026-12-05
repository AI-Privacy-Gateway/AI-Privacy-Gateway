"""OpenAI-compatible gateway route (F6 scaffold).

`POST /v1/chat/completions` always exists so a client gets a clear, machine-readable failure
instead of a 404. While `DLP_GATEWAY_ENABLED` is off (the default) it returns 501 before reading
credentials: no prompt is inspected, forwarded or logged.

When the flag is on, the route requires the install token and then calls the F6 seam. The seam
is still unimplemented in this scaffold, so it returns 501 without contacting an upstream. The
request body is accepted with extra fields (OpenAI clients send many) but is never echoed in the
response or written to a log.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.gateway import GatewayUnavailable, stream_chat_completion
from app.security.deps import require_local_token
from dlp_core.features import env_flag

router = APIRouter(tags=["gateway"])

#: Read once at process start, like the other feature flags.
GATEWAY_ENABLED = env_flag("DLP_GATEWAY_ENABLED")


class ChatCompletionRequest(BaseModel):
    """The subset the gateway needs; other OpenAI fields are accepted and ignored."""

    model_config = ConfigDict(extra="allow")

    model: str = "doppel-local"
    messages: list[dict[str, Any]] = Field(default_factory=list)
    stream: bool = False


@router.post("/v1/chat/completions")
def chat_completions(body: ChatCompletionRequest, request: Request,
                     authorization: Optional[str] = Header(None)):
    """Fail closed until F6 implements masking + upstream forwarding."""
    if not GATEWAY_ENABLED:
        raise HTTPException(status_code=501, detail="gateway disabled")
    require_local_token(request, authorization)
    try:
        return stream_chat_completion(body.model_dump())
    except GatewayUnavailable as exc:
        # `exc.args[0]` is a fixed reason code, never prompt text.
        raise HTTPException(status_code=501,
                            detail=f"gateway unavailable: {exc.args[0]}") from None


__all__ = ["ChatCompletionRequest", "GATEWAY_ENABLED", "router"]
