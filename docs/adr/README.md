# Architecture Decision Records

This directory records the decisions that shape the AI Privacy Gateway. An ADR is written when a
decision is expensive to reverse, affects more than one component, or changes a safety, privacy or
deployment contract.

## When to write one

- A new cross-component contract (API field, event, database table, file format).
- A change to a fail-closed path, a flag default, or a privacy boundary.
- A dependency or runtime choice that every deployment must carry.
- A deliberate exception to an existing rule.

Small refactors, bug fixes and local implementation details do not need an ADR.

## Naming

```
NNNN-short-kebab-case-title.md
```

Numbers are sequential and never reused. The title describes the decision, not the problem.

## Template

Copy the block below into a new file and fill in every section. Keep it short: one page is usually
enough. Link to code, issues and related ADRs rather than repeating them.

```markdown
# NNNN — Title

- **Status:** proposed | accepted | superseded by ADR-NNNN | rejected
- **Date:** YYYY-MM-DD
- **Owners:** GitHub handles or roles
- **Related:** issues, PRs, ADRs

## Context

What problem are we solving? What constraints apply (privacy, fail-closed behaviour, supported
platforms, latency, operational cost)? Include the facts a new engineer needs to judge the decision.
Do not include prompt text, real PII, vault values or secrets.

## Decision

What we will do, stated in the active voice. Name the components, flags, contracts and defaults that
change. If a capability is introduced behind a flag, say which flag and confirm it defaults to off.

## Consequences

What becomes easier, what becomes harder, and what we accept. Cover:

- Safety and privacy: does any path become fail-open? What is logged, traced or sent to the cloud?
- Operations: migrations, rollbacks, flag rollout, model or dependency pinning.
- Testing: new contract tests, characterisation tests, or gaps that remain.
- Follow-up work and the owner.

## Alternatives considered

The options we rejected and why. One short paragraph each is enough.
```

## Index

| ADR | Title | Status |
| --- | --- | --- |
| [0001](0001-refiner-contract.md) | Tier 3 is a post-merge, suppression-only refiner | accepted |
| [0002](0002-ocr-engine-and-scanned-pdf-redaction.md) | Tesseract for F3 OCR; scanned PDF pages are redacted on the raster and flattened | proposed |
