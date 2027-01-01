# PRD-06 — Customer Saved Lists and Persistent Carts

## Status
Initial requirements; technical design pending.

## Purpose
Extend [session-based shopping carts](PRD-05.md) with optional authenticated customer continuity when CIAM is enabled.

## Direction
- Associate the last known active cart with an authenticated customer account and support restoration across sessions and devices.
- Define reconciliation of an anonymous session cart with an existing account cart at sign-in.
- Support saved product lists independently of the active cart, including wish lists, recurring supply lists and future purchases.
- Preserve anonymous browsing and shopping when CIAM is disabled or the customer is not signed in.
- Define organization and account isolation, authorization, list management, unavailable items and CIAM state transitions.

## Open design decisions
Determine merge rules, sign-out behavior, retention, list naming and ownership, and handling of account disablement and capability changes.

## Scope boundary
No checkout, payments, order creation or fulfillment.
