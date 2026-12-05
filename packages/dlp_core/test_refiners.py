"""The refiner contract: post-merge, suppression-only, fail-closed on every bad answer.

A refiner exists to remove model false positives. It must never be able to widen coverage,
touch hard evidence, or turn a failure into a blocked/degraded request.
"""
import threading
import time

import pytest

from dlp_core import (
    DetectionPipeline,
    DetectorSpec,
    MergedSpan,
    RefinerResult,
    RefinerSpec,
    Span,
    Status,
    UnavailableRefiner,
)

TEXT = "Ann paid 4242 4242 4242 4242"


class Fake:
    def __init__(self, name, labels, fn):
        self.name, self.labels, self._fn = name, frozenset(labels), fn

    def scan(self, text):
        return self._fn(text)


def _spans(text):
    # PERSON is model-only FAKER evidence; CREDIT_CARD is validated REDACT evidence.
    return [
        Span(0, 3, "PERSON", score=0.9, source="tier2"),
        Span(9, 28, "CREDIT_CARD", score=0.99, source="tier1", validated=True),
    ]


def pipe(*, refiners=(), **kw):
    return DetectionPipeline(
        [DetectorSpec(Fake("d", {"PERSON", "CREDIT_CARD"}, _spans))],
        refiners=list(refiners),
        **kw,
    )


def labels(result):
    return [m.label for m in result.merged]


def test_without_refiners_behaviour_is_unchanged():
    r = pipe().run(TEXT)
    assert labels(r) == ["PERSON", "CREDIT_CARD"]
    assert r.refiner_reports == () and r.suppressed_spans == 0


def test_refiner_suppresses_a_model_faker_span_only():
    class DropPerson:
        name = "tier3"

        def refine(self, text, spans):
            return RefinerResult(tuple(s for s in spans if s.label == "PERSON"))

    r = pipe(refiners=[RefinerSpec(DropPerson())]).run(TEXT)
    assert labels(r) == ["CREDIT_CARD"]
    assert [s.label for s in r.spans] == ["PERSON", "CREDIT_CARD"]   # raw detector output kept
    rep = r.refiner_reports[0]
    assert rep.status is Status.OK and rep.suppressed == 1 and rep.error is None
    assert r.suppressed_spans == 1
    assert not r.degraded and not r.blocked


def test_refiner_cannot_suppress_hard_evidence_or_a_critical_action():
    class Drop:
        def __init__(self, label):
            self.name = "tier3"
            self._label = label

        def refine(self, text, spans):
            return RefinerResult(tuple(s for s in spans if s.label == self._label))

    # Validated evidence, routed to REDACT.
    r = pipe(refiners=[RefinerSpec(Drop("CREDIT_CARD"))]).run(TEXT)
    assert labels(r) == ["PERSON", "CREDIT_CARD"]
    assert r.refiner_reports[0].status is Status.INVALID_OUTPUT
    assert r.refiner_reports[0].error == "NotModelEvidence"

    # Model evidence, but the label is routed to REDACT: still untouchable.
    class RedactModel:
        name, labels = "d", frozenset({"DATE"})

        def scan(self, text):
            return [Span(0, 3, "DATE", score=0.9, source="tier2")]

    p = DetectionPipeline([DetectorSpec(RedactModel())], refiners=[RefinerSpec(Drop("DATE"))])
    r = p.run("Ann")
    assert labels(r) == ["DATE"]
    assert r.refiner_reports[0].status is Status.INVALID_OUTPUT
    assert r.refiner_reports[0].error == "CriticalSpan"


def test_refiner_exception_keeps_spans_and_hides_the_message():
    class Boom:
        name = "tier3"

        def refine(self, text, spans):
            raise RuntimeError("secret text: " + text)

    r = pipe(refiners=[RefinerSpec(Boom())]).run(TEXT)
    assert labels(r) == ["PERSON", "CREDIT_CARD"]
    rep = r.refiner_reports[0]
    assert rep.status is Status.FAILED and rep.error == "RuntimeError"
    assert "secret" not in repr(rep) and TEXT not in repr(r)
    assert not r.degraded and not r.blocked


def test_refiner_timeout_falls_back_and_is_not_resubmitted():
    release = threading.Event()
    calls = []

    class Slow:
        name = "tier3"

        def refine(self, text, spans):
            calls.append(1)
            release.wait(5)
            return RefinerResult(())

    p = pipe(refiners=[RefinerSpec(Slow(), timeout_s=0.05)])
    r1 = p.run(TEXT)
    assert r1.refiner_reports[0].status is Status.TIMEOUT
    assert r1.refiner_reports[0].error == "Timeout"
    assert labels(r1) == ["PERSON", "CREDIT_CARD"]

    r2 = p.run(TEXT)
    assert r2.refiner_reports[0].status is Status.TIMEOUT
    assert r2.refiner_reports[0].error == "StillBusy"
    assert len(calls) == 1                       # no thread pile-up

    release.set()
    time.sleep(0.1)
    r3 = p.run(TEXT)
    assert r3.refiner_reports[0].status is Status.OK and len(calls) == 2


@pytest.mark.parametrize("bad,why", [
    (lambda spans: [], "NotARefinerResult"),
    (lambda spans: RefinerResult(("nope",)), "NotAMergedSpan"),
    (lambda spans: RefinerResult((spans[0], spans[0])), "DuplicateSuppression"),
    (lambda spans: RefinerResult((MergedSpan(0, 3, "PERSON", spans[0].action, 0.9,
                                              spans[0].evidence, ("x",), ("PERSON",)),)),
     "UnknownSpan"),
])
def test_invalid_refiner_output_keeps_every_span(bad, why):
    class Bad:
        name = "tier3"

        def refine(self, text, spans):
            return bad(spans)

    r = pipe(refiners=[RefinerSpec(Bad())]).run(TEXT)
    assert labels(r) == ["PERSON", "CREDIT_CARD"]
    assert r.refiner_reports[0].status is Status.INVALID_OUTPUT
    assert r.refiner_reports[0].error == why


def test_refiners_run_in_order_and_see_the_previous_output():
    class First:
        name = "first"

        def refine(self, text, spans):
            return RefinerResult(tuple(s for s in spans if s.label == "PERSON"))

    class Second:
        name = "second"

        def __init__(self):
            self.seen = None

        def refine(self, text, spans):
            self.seen = tuple(s.label for s in spans)
            return RefinerResult(())

    second = Second()
    r = pipe(refiners=[RefinerSpec(First()), RefinerSpec(second)]).run(TEXT)
    assert second.seen == ("CREDIT_CARD",)
    assert [rep.name for rep in r.refiner_reports] == ["first", "second"]
    assert [rep.suppressed for rep in r.refiner_reports] == [1, 0]


def test_unavailable_refiner_is_reported_and_keeps_spans():
    r = pipe(refiners=[RefinerSpec(UnavailableRefiner("tier3"))]).run(TEXT)
    assert labels(r) == ["PERSON", "CREDIT_CARD"]
    rep = r.refiner_reports[0]
    assert rep.status is Status.UNAVAILABLE and rep.suppressed == 0


def test_refiner_is_not_called_when_a_critical_detector_blocks():
    class Boom:
        name, labels = "t1", frozenset({"EMAIL"})

        def scan(self, text):
            raise RuntimeError("boom")

    class MustNotRun:
        name = "tier3"

        def refine(self, text, spans):
            raise AssertionError("refiner must not run on a blocked request")

    p = DetectionPipeline([DetectorSpec(Boom(), critical=True)],
                          refiners=[RefinerSpec(MustNotRun())])
    r = p.run("x")
    assert r.blocked and r.refiner_reports == ()


def test_duplicate_refiner_names_are_rejected():
    class R:
        def __init__(self, name):
            self.name = name

        def refine(self, text, spans):
            return RefinerResult(())

    with pytest.raises(ValueError):
        DetectionPipeline([DetectorSpec(Fake("d", {"PERSON"}, _spans))],
                          refiners=[RefinerSpec(R("x")), RefinerSpec(R("x"))])
