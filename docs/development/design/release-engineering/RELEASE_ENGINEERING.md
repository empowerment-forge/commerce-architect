# Release Engineering

## Purpose

Deliver application releases, dependency maintenance and emergency corrections independently, safely and efficiently. Production maintenance must not require promotion of unrelated development functionality.

## Design principles

- Preserve protected branches, explicit production authorization, immutable artifact identity and auditable deployment evidence.
- Distinguish feature promotion from production maintenance; route workflows according to authorized source and purpose.
- Build once and promote verified artifacts. Reuse applicable validation evidence rather than repeating equivalent work.
- Synchronize production changes into development without losing in-flight work.
- Formal release tags are optional.

## Requirements

- [REL-01 — Independent production maintenance and emergency delivery](REL-01.md)

The existing [Build and Deployment Contract](../../../BUILD_DEPLOY.md) remains the operational authority until the implementation of REL-01 updates it.
