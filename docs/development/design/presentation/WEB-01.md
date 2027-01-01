# WEB-01 — Editable Public Website Header

## 1. Purpose

Allow a business to personalize the public website's existing title and descriptive text without editing source code or redeploying the application. This is the first small implementation of the installation-owned presentation approach described in [Initial presentation considerations](INITIAL_PRESENTATION_CONSIDERATIONS.md).

## 2. Requirements

- Add a **Website settings** section to the existing Management **Organization** tab. Provide editable **Website title** and **Website description** fields corresponding to the current public header's bold heading and smaller descriptive text.
- The website title is independent of the Organization's internal name and invoice letterhead. Require a nonblank title when saved; the description is optional. A blank description intentionally hides that text.
- Use the configured **Website title** followed by “ Management” as the heading on the Management sign-in screen and authenticated workspace. The default heading is **Commerce Architect Management**. The heading is independent of CIAM and Product Commerce configuration.
- Persist these values in the database for the installation's primary Organization. Use the existing installation-to-primary-Organization association; another Organization must not change the public installation's header. Preserve settings across application upgrades and redeployments.
- Owners and Administrators authorized for the primary Organization may read and edit these settings, subject to the existing live operator policy. Other roles and public users cannot modify them. Audit successful changes using existing conventions.
- Initialize existing and fresh installations with the current public header title (Commerce Architect) and current description text (Authentication and catalog development surface), preserving the existing setup-pending/uninitialized behavior. Allow the operator to replace both. No source-code customization is required.
- Save changes atomically using the existing shared success/error feedback and field validation. Display current saved values on reopening the settings. The public header displays the saved values upon the next visit or refresh, including with optional capabilities or CIAM disabled.
- Use plain text only. Trim input, bound the title to 120 characters and description to 300 characters, escape output and never interpret HTML. Keep the existing header layout, typography and responsive behavior; long text wraps without obscuring navigation or sign-in controls.

## 3. API and boundaries

Expose a narrowly scoped, authenticated read/update settings contract under the existing operator Organization API. Extend the existing public installation description response (`/api/installation/description/`) additively with only the public header text for the resolved primary Organization. Reuse that response to read the saved Website title when opening or refreshing Management. Do not expose internal configuration or change public capability/CIAM eligibility, bootstrap responses, or existing API field meanings. Reuse current public identity and authorization behavior.

No logo or media upload, themes, color/typography controls, page builder, navigation editor, SEO project or new capability toggle in this iteration. No changes to invoicing or customer data.

## 4. Acceptance

- Save a custom business title and description. Verify that the public site displays both values and that Management displays the custom title followed by “ Management” on the sign-in screen and authenticated workspace after opening or refreshing those screens. A default installation displays **Commerce Architect Management**.
- Clear the description and verify it is hidden; invalid titles show field feedback. Special characters render literally.
- Verify the header on desktop and narrow mobile widths, with CIAM and Product Commerce independently enabled/disabled. Existing navigation and setup behavior remain intact.
- Verify unauthorized and cross-Organization writes fail, settings survive migrations/restarts, and the Organization name and invoice letterhead remain unchanged.
- Run existing backend and frontend tests, migration/system checks, lint and production build; add regression tests for persistence, authorization, public response compatibility and header rendering.
