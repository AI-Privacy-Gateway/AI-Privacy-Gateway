"""A tiny Prometheus-compatible metrics registry and the authenticated `/metrics` route.

The registry is pure Python so the base install needs no `prometheus_client` dependency. It
supports the three metric types the feature tracks need (counter, gauge, histogram), a closed
label vocabulary per metric, and Prometheus text exposition. Names must start with `doppel_`;
label values are escaped.

The `/metrics` route exists only when `DLP_OTEL_ENABLED` is on. It requires a loopback peer and
the install token, so a web page that reaches the port still cannot read it. The route is
mounted by `app.main.create_app()`, not by importing this module.
"""
from __future__ import annotations

import re
import threading
from collections import defaultdict
from typing import Iterable, Sequence

from fastapi import APIRouter, Header, HTTPException, Request, Response

from app.security.deps import require_local_token

from .otel import otel_enabled

_NAME_RE = re.compile(r"^doppel_[a-z][a-z0-9_]*$")
_LABEL_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _fmt(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return repr(number)


def _escape(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _label_text(labels: Sequence[tuple[str, str]], extra: Sequence[tuple[str, str]] = ()) -> str:
    items = list(labels) + list(extra)
    if not items:
        return ""
    return "{" + ",".join(f'{key}="{_escape(value)}"' for key, value in items) + "}"


class _Family:
    type_name = "untyped"

    def __init__(self, name: str, help_text: str, labelnames: Sequence[str] = ()) -> None:
        if not _NAME_RE.match(name):
            raise ValueError("metric names must match ^doppel_[a-z][a-z0-9_]*$")
        if not help_text.strip():
            raise ValueError("metric help text must be non-empty")
        self.name = name
        self.help = help_text.strip()
        self.labelnames = tuple(labelnames)
        for label in self.labelnames:
            if not _LABEL_RE.match(label):
                raise ValueError(f"invalid label name: {label}")
        if len(set(self.labelnames)) != len(self.labelnames):
            raise ValueError("duplicate label name")
        self._lock = threading.Lock()

    def _key(self, labels: dict[str, object]) -> tuple[tuple[str, str], ...]:
        if set(labels) != set(self.labelnames):
            raise ValueError(
                f"{self.name}: expected labels {self.labelnames}, got {sorted(labels)}"
            )
        return tuple((key, str(labels[key])) for key in self.labelnames)

    def _header(self) -> list[str]:
        return [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} {self.type_name}"]

    def render(self) -> list[str]:
        raise NotImplementedError


class Counter(_Family):
    type_name = "counter"

    def __init__(self, name: str, help_text: str, labelnames: Sequence[str] = ()) -> None:
        super().__init__(name, help_text, labelnames)
        self._values: dict[tuple[tuple[str, str], ...], float] = defaultdict(float)

    def inc(self, amount: float = 1, **labels: object) -> None:
        if amount < 0:
            raise ValueError("counters cannot decrease")
        key = self._key(labels)
        with self._lock:
            self._values[key] += amount

    def value(self, **labels: object) -> float:
        return self._values.get(self._key(labels), 0.0)

    def render(self) -> list[str]:
        with self._lock:
            samples = sorted(self._values.items())
        return self._header() + [
            f"{self.name}{_label_text(key)} {_fmt(value)}" for key, value in samples
        ]


class Gauge(_Family):
    type_name = "gauge"

    def __init__(self, name: str, help_text: str, labelnames: Sequence[str] = ()) -> None:
        super().__init__(name, help_text, labelnames)
        self._values: dict[tuple[tuple[str, str], ...], float] = defaultdict(float)

    def set(self, value: float, **labels: object) -> None:
        key = self._key(labels)
        with self._lock:
            self._values[key] = float(value)

    def value(self, **labels: object) -> float:
        return self._values.get(self._key(labels), 0.0)

    def render(self) -> list[str]:
        with self._lock:
            samples = sorted(self._values.items())
        return self._header() + [
            f"{self.name}{_label_text(key)} {_fmt(value)}" for key, value in samples
        ]


class Histogram(_Family):
    type_name = "histogram"

    def __init__(self, name: str, help_text: str, labelnames: Sequence[str] = (),
                 buckets: Sequence[float] = _DEFAULT_BUCKETS) -> None:
        super().__init__(name, help_text, labelnames)
        self.buckets = tuple(float(bucket) for bucket in buckets)
        if not self.buckets or any(bucket <= 0 for bucket in self.buckets):
            raise ValueError("histogram buckets must be positive")
        if list(self.buckets) != sorted(self.buckets) or len(set(self.buckets)) != len(self.buckets):
            raise ValueError("histogram buckets must be unique and increasing")
        self._counts: dict[tuple[tuple[str, str], ...], list[int]] = {}
        self._sums: dict[tuple[tuple[str, str], ...], float] = defaultdict(float)
        self._totals: dict[tuple[tuple[str, str], ...], int] = defaultdict(int)

    def observe(self, value: float, **labels: object) -> None:
        key = self._key(labels)
        observation = float(value)
        with self._lock:
            counts = self._counts.setdefault(key, [0] * len(self.buckets))
            for index, bucket in enumerate(self.buckets):
                if observation <= bucket:
                    counts[index] += 1
            self._sums[key] += observation
            self._totals[key] += 1

    def render(self) -> list[str]:
        with self._lock:
            keys = sorted(set(self._counts) | set(self._sums))
            snapshot = {
                key: (list(self._counts.get(key, [])), self._sums[key], self._totals[key])
                for key in keys
            }
        lines = self._header()
        for key, (counts, total_sum, total_count) in snapshot.items():
            for index, bucket in enumerate(self.buckets):
                lines.append(
                    f"{self.name}_bucket{_label_text(key, [('le', _fmt(bucket))])} {counts[index]}"
                )
            lines.append(
                f"{self.name}_bucket{_label_text(key, [('le', '+Inf')])} {total_count}"
            )
            lines.append(f"{self.name}_sum{_label_text(key)} {_fmt(total_sum)}")
            lines.append(f"{self.name}_count{_label_text(key)} {total_count}")
        return lines


class Registry:
    """A process-local metric registry. Registration is idempotent by name."""

    def __init__(self) -> None:
        self._families: dict[str, _Family] = {}
        self._lock = threading.Lock()

    def _add(self, family: _Family) -> _Family:
        with self._lock:
            if family.name in self._families:
                raise ValueError(f"metric already registered: {family.name}")
            self._families[family.name] = family
        return family

    def counter(self, name: str, help_text: str, labelnames: Sequence[str] = ()) -> Counter:
        return self._add(Counter(name, help_text, labelnames))

    def gauge(self, name: str, help_text: str, labelnames: Sequence[str] = ()) -> Gauge:
        return self._add(Gauge(name, help_text, labelnames))

    def histogram(self, name: str, help_text: str, labelnames: Sequence[str] = (),
                  buckets: Sequence[float] = _DEFAULT_BUCKETS) -> Histogram:
        return self._add(Histogram(name, help_text, labelnames, buckets))

    def render(self) -> str:
        with self._lock:
            families = sorted(self._families.values(), key=lambda family: family.name)
        lines: list[str] = []
        for family in families:
            lines.extend(family.render())
        return "\n".join(lines) + "\n"

    def clear(self) -> None:
        """Test helper: forget every family (the module-level SCRAPES counter is re-registered)."""
        with self._lock:
            self._families.clear()


REGISTRY = Registry()
SCRAPES = REGISTRY.counter(
    "doppel_metrics_scrapes_total",
    "Number of authenticated /metrics scrapes.",
)

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
def metrics_endpoint(request: Request, authorization: str | None = Header(None)):
    """Prometheus exposition. Loopback + install token only; absent unless the flag is on."""
    if not otel_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    require_local_token(request, authorization)
    SCRAPES.inc()
    return Response(REGISTRY.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


__all__ = [
    "Counter",
    "Gauge",
    "Histogram",
    "REGISTRY",
    "Registry",
    "SCRAPES",
    "metrics_endpoint",
    "router",
]
