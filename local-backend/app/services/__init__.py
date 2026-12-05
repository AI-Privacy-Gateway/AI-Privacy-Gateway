"""Service layer: reusable sequences that must not depend on FastAPI request objects."""
from .masking import MaskOutcome, mask_text

__all__ = ["MaskOutcome", "mask_text"]
