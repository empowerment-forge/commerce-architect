# PRD-05 — Shopping Cart and Session Management

## Status
Initial requirements; technical design pending.

## Purpose
Provide a shopping cart for customer-initiated commerce regardless of CIAM enablement.

## Direction
- Support adding items and quantities from product details, viewing the cart, updating quantities and removing items.
- Associate anonymous carts with the current session whether CIAM is disabled or enabled.
- Prefer a backend-managed authoritative cart rather than browser local storage as the source of truth.
- Define organization isolation, secure session identifiers, expiration, pricing and availability revalidation, quantity constraints and concurrency behavior.
- Ensure authenticated customer integration is compatible with [persistent carts and saved lists](PRD-06.md).

## Open design decisions
Define session lifecycle, cart ownership, API contracts, price changes, stock handling and transitions on sign-in/sign-out. A cart is not an order or a stock reservation unless a later design explicitly establishes that behavior.

## Scope boundary
No checkout, order creation, payment or fulfillment.
