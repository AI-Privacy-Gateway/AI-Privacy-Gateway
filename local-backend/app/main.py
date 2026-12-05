"""FastAPI application — PII Gateway local backend.

Wires all routers together:
  - /api/detect     — detect PII in text
  - /api/mask       — mask PII in text (detect + mask + scan)
  - /api/demask     — restore real values in LLM response
  - /api/mapping    — fake→real entries of one conversation (extension demasks the page locally)
  - /api/process_file — process a file upload (multimodal)
  - /v1/chat/completions — OpenAI-compatible gateway (501 until F6; flag default off)
  - /metrics        — Prometheus exposition (only when DLP_OTEL_ENABLED is on)
  - /health         — health check
  - /token          — get the install token (for extension setup)
"""
from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.detect import router as detect_router
from app.api.mask import router as mask_router
from app.security import origin_check
from app.api.demask import router as demask_router
from app.api.mapping import router as mapping_router
from app.api.process_file import router as file_router
from app.api.policies import router as policies_router
from app.api.proxy import router as proxy_router
from app.pipeline.engine import tier_status, warm_tier2
from app.security.auth import get_install_token
from app.security.origin_check import check_origin
from app import cloud_sync


@asynccontextmanager
async def lifespan(_: FastAPI):
    # JSON logging and tracing are no-ops unless DLP_OTEL_ENABLED is on. Setup never raises
    # because of a missing optional SDK: telemetry must not stop masking.
    from app.observability import setup_observability, shutdown_observability
    setup_observability()

    # Load the semantic model in the background: the server answers immediately and Tier 2 is
    # reported as "warming_up" (degraded coverage) until it is ready, instead of the first
    # user request waiting for the model load.
    threading.Thread(target=warm_tier2, name="tier2-warmup", daemon=True).start()
    # Start cloud sync (enrollment, heartbeat, audit push, policy pull).
    # No-op if CLOUD_URL or CLOUD_ENROLL_KEY is unset — runs standalone.
    cloud_sync.start()
    try:
        yield
    finally:
        cloud_sync.stop()
        shutdown_observability()


def create_app() -> FastAPI:
    """Build the app. A factory keeps flag-off tests from inheriting another app's routes."""
    app = FastAPI(
        lifespan=lifespan,
        title="PII Gateway Local Backend",
        description="Local PII detection, masking, and restoration service.",
        version="1.0.0",
    )

    # CORS — ONLY our browser extension (pinned ID). Web pages (chatgpt.com, any site) must never be able to read
    # responses from this backend: that would let page script fetch /token and then call /api/demask
    # to turn surrogate names back into real ones. The extension's service worker has host
    # permission for this origin and is exempt from CORS anyway; the regex just also covers
    # extension pages. `check_origin` independently rejects any non-extension Origin.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(origin_check.allowed_extension_origins()),   # pinned extension ID(s) only
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # Wire routers
    app.include_router(detect_router, prefix="/api", tags=["detection"])
    app.include_router(mask_router, prefix="/api", tags=["masking"])
    app.include_router(demask_router, prefix="/api", tags=["restoration"])
    app.include_router(mapping_router, prefix="/api", tags=["restoration"])
    app.include_router(file_router, prefix="/api", tags=["multimodal"])
    app.include_router(policies_router, prefix="/api", tags=["policies"])

    # The gateway route always exists and returns 501 while its flag is off. Mounting it
    # unconditionally is deliberate: clients get a clear "disabled" answer, not a 404 that
    # looks like a wrong URL.
    app.include_router(proxy_router)

    # Metrics are part of observability, so the route is absent entirely when the flag is off.
    from app.observability.otel import otel_enabled
    if otel_enabled():
        from app.observability.metrics import router as metrics_router
        app.include_router(metrics_router)

    @app.get("/health")
    async def health():
        """Health check — no auth required. Reports tier readiness as short codes (no user data)."""
        return {
            "status": "ok",
            "service": "pii-gateway-backend",
            "version": "1.0.0",
            "tiers": tier_status(),
            "cloud_sync": cloud_sync.status(),
        }

    @app.get("/token")
    async def get_token(request: Request):
        """Get the install token for extension setup.

        No token is needed to ask for it (the extension has none yet), so access is limited instead:
        check_origin allows only a loopback peer, a loopback Host header, and either no Origin
        (curl, the extension's service worker) or the pinned extension's origin.
        """
        check_origin(request)
        return {"token": get_install_token()}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765)
