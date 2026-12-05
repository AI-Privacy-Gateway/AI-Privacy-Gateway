"""Tier 3 contextual judge package (F1 scaffold).

Importing this package must stay light: the model runtime is an optional extra and is imported
lazily by the future engine. The scaffold itself only defines the configuration and the refiner
seam, so the base install and cloud imports never pull in torch or an LLM runtime.
"""
from .config import DEFAULT_CUES, Tier3Config
from .engine import Tier3Judge, build_spec

__all__ = ["DEFAULT_CUES", "Tier3Config", "Tier3Judge", "build_spec"]
