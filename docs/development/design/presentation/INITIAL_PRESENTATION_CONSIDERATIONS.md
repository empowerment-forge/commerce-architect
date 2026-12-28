# Initial presentation considerations

**Status:** Exploratory design notes, 2026-12-27. Not an approved implementation contract or an expansion of OP-03 bootstrap scope.

## Motivation

The current clean, text-based presentation is useful for proving platform functionality. Real business installations will need branding, images, content and flexible customer journeys without sacrificing operational autonomy or safe platform upgrades.

## Separation of concerns

Capabilities provide functionality; an installation controls how that functionality is presented. Keep domain services, APIs, authorization and persistence independent of branding, content, layout and navigation.

Distinguish four concerns:
- Capability enablement: whether functionality is operationally available.
- Public visibility: whether customers may access it, subject to backend authorization and eligibility.
- Composition: where and in what context eligible functionality appears.
- Presentation: visual treatment and interaction options.

The existing Enabled and Shown controls are a foundation, not a page layout system. Presentation configuration must never bypass backend eligibility or authorization.

## Composable experiences

A product list should be reusable rather than permanently attached to the homepage. Explore configuration for placement, selected products or categories, sorting, item count, layout and contextual relevance. The same commerce functionality should support a standalone shop, a curated homepage collection or contextual offers during a service booking.

- Choice Cleaning: a customer schedules cleaning and may optionally order air fresheners or trash can liners at an appropriate point in the journey.
- Salon: a stylist offers hairspray, gel or brushes on a homepage, in a shop or alongside appointment booking.
- Service-only installation: a useful business experience without product tiles or commerce navigation.

These examples are not requirements to couple scheduling and commerce. Each capability must remain independently usable; composition should use explicit supported integration contracts.

## Branding, content and rendering

Explore installation-owned logos, images, typography, colors, copy, navigation and page composition. Hero sections and traditional marketing layouts may be common but must not be mandatory or obstruct primary tasks. Prefer sensible defaults and convention over configuration rather than prematurely building a general-purpose website editor.

Public marketing pages may benefit from static generation or server rendering for discoverability, initial rendering and performance, while interactive booking, commerce and Management can retain React. Evaluate hybrid approaches before selecting an architecture. Preserve meaningful public URLs, metadata, accessible semantic markup, responsive layouts and image performance. Sandbox and nonproduction indexing policies need separate consideration.

## Upgrade integrity

Extend the intent of Mandatory Platform Requirement 01 to presentation: supported platform upgrades should preserve installation-specific branding, content, media, navigation, composition, product selections, public URLs and SEO settings alongside business data and capability configuration. Avoid client forks and edits to replaceable platform source wherever possible.

Explore stable, versioned component and configuration contracts, compatible migrations, media portability and backup/restore. Define safe behavior when a configured component is unavailable or a capability is disabled. Upgrade acceptance should include representative visual and functional regression checks across distinct installations; intentional design changes must be distinguished from accidental regressions.

## Open design questions

- Where should installation-owned presentation configuration, content and media reside?
- What is the minimum useful composition and theme contract, and how should it evolve compatibly?
- How should contextual product selection and cross-capability composition be expressed without coupling domain lifecycles?
- Which public routes benefit from static or server rendering, and how do they coexist with the current SPA?
- How should preview, publishing, accessibility, visual regression and upgrade validation work?

Resolve these in a future presentation design packet informed by real installations. Do not change the current bootstrap implementation or public storefront contract as part of these notes.
