"""Safe-rewrite generator scaffold (F2).

F2 replaces `suggest_rewrite` with the pinned local-model call. Until then it raises
`RewriteUnavailable`, which `/api/mask` treats as "no suggestion": the response field stays
`None`, the masked text is unchanged and the request is not blocked.

The contract is intentionally small: the generator receives the already-masked text and the
labels that were masked, and returns a candidate string. The caller MUST run the candidate back
through the masking pipeline before showing it to a user, because a model can reintroduce a
value, invent new PII, or return the original text.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

#: F2 flips this when the generator is implemented. The route also checks DLP_REWRITE_ENABLED.
REWRITE_AVAILABLE = False


class RewriteUnavailable(Exception):
    """The rewrite generator is not installed, not loaded, or failed. Never blocks a request."""


@dataclass(frozen=True, slots=True)
class RewriteSuggestion:
    """A candidate rewrite. It is untrusted until the caller re-masks it."""

    text: str


def suggest_rewrite(masked_text: str,
                    masked_labels: Sequence[str] = ()) -> RewriteSuggestion:
    """Return a generalized version of `masked_text`.

    The scaffold never looks at the text and never logs it. F2 may use `masked_labels` to decide
    which generalizations are safe, but must not return a vault value or the original text.
    """
    raise RewriteUnavailable("rewrite")


__all__ = ["REWRITE_AVAILABLE", "RewriteSuggestion", "RewriteUnavailable", "suggest_rewrite"]
