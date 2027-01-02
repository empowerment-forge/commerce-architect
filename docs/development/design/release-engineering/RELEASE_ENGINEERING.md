# Release Engineering

## Purpose

Deliver application releases, dependency maintenance and emergency corrections independently. Production maintenance must be able to ship from the current production baseline even when `develop` has unreleased work or a synchronization conflict.

## Design principles

- Keep production source admission, approval and deployment tied to the exact reviewed candidate. Protect the release controls independently of candidate code.
- Retain the `develop`-to-`main` feature path and its development acceptance evidence. Give production maintenance its own evidence and optional isolated acceptance path.
- Build once per eligible candidate and promote the validated digest pair. Reuse evidence when its inputs and policy still match.
- Track verified production deployment and synchronization separately. A development conflict keeps synchronization open and blocks feature promotion. A later maintenance release can proceed from a verified production tip, with every unsynchronized correction tracked through reconciliation.
- Keep release tags optional. Record the source, approvals, merge and deployed artifacts independently of tags.

## Requirements

- [REL-01 — Independent production maintenance and emergency delivery](REL-01.md)

The [Build and Deployment Contract](../../../BUILD_DEPLOY.md) governs current operations. REL-01 is a proposed change. Activate it through the existing protected release process after verifying the new controls and publishing the corresponding contract update.
