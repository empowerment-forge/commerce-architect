# Commerce Architect Roadmap

## Current ✅

```text
Browser
  │
  ├── Product / Catalog ✅
  │     product listing ↔ products API ↔ PostgreSQL
  │
  └── Authentication / Account ✅
        │
        ├── USER EXPERIENCE
        │     Registration / verification  register • verify • resend
        │     Session                      login • logout
        │     Account                      profile • change/reverify email
        │     Recovery                     forgot password • reset password
        │
        └── SUPPORTING PLATFORM
              /me identity API
              silent access-token refresh/retry
              refresh rotation/blacklisting
              account-wide session revocation
              verified-email enforcement
```

- The catalog is an end-to-end browser-to-database vertical slice.
- Authentication/account journeys, responsive UI, real-email delivery, and
  deployed acceptance are complete.
- Production-style container images, same-origin routing, HTTPS support, health
  checks, migrations, image scanning, and CI validation are in place.

## Now

1. Verify reproducible clean-environment provisioning.
2. Improve logging, health visibility, monitoring, and alerting.
3. Establish repeatable OWASP-oriented application security testing.

Business-domain modeling and use-case exploration can continue alongside this
operational hardening.

## Operations Path

```text
Provisioning → Observability → Security → Rollback → Backup / restore
```

Rollback and tested recovery remain required before revenue or customer data
depends on the platform.

## Next: Commerce

- Orders
- Checkout
- Payments
- Guest checkout
- Customer/order association
- Additional catalog capabilities as needed

The guest-to-account journey belongs with checkout and orders design. See
[issue #9](https://github.com/empowerment-forge/commerce-architect/issues/9).

## Later Platform Work

- Broader account/password policy hardening
- MFA and stronger account-security capabilities
- Production adoption, rollback, and tested database recovery
- Developer command shortcuts where they add value

### Deferred installation work

These two platform workstreams are scoped separately from the OP-03
bootstrap and onboarding revision.

- **Observability.** Define structured application and infrastructure logging,
  frontend-to-backend request correlation, and diagnostics for authentication,
  mail delivery, installation and bootstrap. Support configurable verbosity
  with sensitive-data protection. Use hosting-provider-independent logging
  conventions and keep operational logs separate from persistent business
  audit events.
- **Installation automation.** Provision the database, backend and frontend.
  Establish private networking, configuration, credentials and migrations.
  Establish public DNS and HTTPS and verify end-to-end infrastructure health
  before initialization sends the first Owner invitation. Support repeatable
  sandbox resets that reuse infrastructure, DNS records and external
  credentials when appropriate. Aim for a five-minute installation experience.
  Use Railway as the reference implementation within the platform's
  [distribution, portability and lifecycle design](development/design/Distribution_And_Lifecycle.md).

## Details

- [Architecture](ARCHITECTURE.md)
- [Build and deployment](BUILD_DEPLOY.md)
- [Developer onboarding](DEVELOPER_ONBOARDING.md)
- [Authentication architecture](USERAUTH_ARCHITECTURE.md)
- [Testing strategy](TESTING_STRATEGY.md)
- [Validation standards](VALIDATION_STANDARDS.md)
- [Password-recovery UAT](uat-testing/UAT_PASSWORD_RECOVERY.md)

GitHub issues hold detailed scope and acceptance criteria. Update this roadmap
only when a major capability or priority changes.
