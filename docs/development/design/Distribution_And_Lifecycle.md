# Distribution and Lifecycle

**Five fundamental platform requirements: Easy to obtain. Easy to install. Easy to upgrade. Easy to secure. Easy to leave.**

Status: evolving architecture; decisions recorded December 26, 2026. Proposed mechanisms below are not claims of implemented functionality.

## Purpose and principles

Commerce Architect should offer a developer experience inspired by the Ruby on Rails demonstration of building a working application in five minutes. That is an aspiration, not a measured installation-time guarantee. Operational autonomy, owner control, convention over configuration and freedom to leave are foundational. The platform must not require Empowerment Forge hosting, a proprietary registry, or a continuing commercial relationship to operate.

Every installation should be able to adopt a supported platform release without modifying shared platform code, losing business data or installation configuration, or unexpectedly enabling capabilities. Separate shared code from installation-specific configuration, branding, content, secrets and infrastructure. Preserve compatibility and provide controlled migrations, backups and recovery. Avoid requiring client forks for normal customization.

## Distribution decisions

Container-first distribution is the strongly recommended **Happy Path**. Source distribution remains a legitimate, supported architectural path. Communicate both in the repository and future distribution channels.

| Concern | Source distribution | Container distribution (Happy Path) |
| --- | --- | --- |
| Obtain | Clone or download a tagged stable or unstable source version | Pull approved published images |
| Build | Implementer builds or runs source | Already built |
| Dependencies | Implementer manages runtime and dependencies | Application dependencies packaged |
| Customization | Source changes possible | Configuration-driven |
| Upgrades | Potential source conflicts | Replace coordinated versioned images |
| Reproducibility | More environment variables | Stronger artifact consistency |

Source installations may run on any compatible server, subject to documented runtime and infrastructure requirements. Source access and independent builds must remain available even to implementers who originally chose the Happy Path.

## Current baseline

- The owner confirms all three GHCR packages are public: commerce-architect-backend, commerce-architect-frontend and commerce-architect-promotion-records, under ghcr.io/empowerment-forge/.
- Public packages allow anonymous pulls; publishing and package administration remain restricted to authorized maintainers and automation. Verify anonymous access and permissions before the first public release.
- Existing CI/CD builds and validates coordinated frontend/backend images, scans them, deploys exact digests to development and records the validated pair for production promotion. Promotion records are internal deployment evidence, not the proposed public installation manifest.
- Git tags exist, but no GitHub Releases have been published as of this design discussion (owner-confirmed Releases page). A Git tag is not itself a GitHub Release.
- PostgreSQL is external to the application images; PostgreSQL 16 is the existing platform baseline.
- Existing deployment infrastructure is not a universal installer. The public release manifest, installation bundle and lifecycle CLI described below are proposed, not implemented.

## Release identity and publication

Container tags are human-readable references; digests identify exact content. Proposed convention:

| Tag | Meaning |
| --- | --- |
| v0.3.8 | Example approved release; never reassign |
| v0.3.9-rc.1 | Example prerelease; never reassign |
| Git commit SHA | Build traceability; never reassign |
| stable | Optional moving alias for latest approved stable release |

Version examples are illustrative, not published release claims. A release must identify the coordinated image pair, not independently resolve moving tags. Install by digest after resolving a selected release. Tags can technically be moved; enforce the no-reassignment policy through release controls.

Generate a public release manifest from validated build/promotion evidence. Publish it as an asset of the corresponding GitHub Release, rather than committing generated manifests back into main after building. Once published, treat the release and its assets as immutable; corrections require a new release. The manifest identifies the actual build-source Git commit, which may differ from the production merge commit. Record the release tag and its relationship to the build source explicitly; source archives must allow recovery of the exact build source.

Proposed publication flow: validate source and build images; scan and test the exact artifacts; record the coordinated pair; approve release; attach version tags to those same artifacts without rebuilding; generate and verify manifest and supporting assets; publish GitHub Release. Integrate with existing promotion controls rather than replacing them or silently publishing every development build.

Proposed release assets: release-manifest.json, installation-bundle.tar.gz, backend-sbom.json, frontend-sbom.json, release notes and source archives or exact source links. Include integrity checks and consider signed provenance. Do not publish secrets, private deployment configuration or internal credentials.

## Release manifest (proposed schema)

Illustrative JSON; placeholders must be replaced by verified build metadata.

```json
{
  "schema_version": 1,
  "platform": "commerce-architect",
  "version": "0.3.8",
  "channel": "stable",
  "source": {
    "repository": "https://github.com/empowerment-forge/commerce-architect",
    "commit": "<actual-build-source-commit>",
    "tag": "v0.3.8"
  },
  "images": {
    "backend": {
      "repository": "ghcr.io/empowerment-forge/commerce-architect-backend",
      "tag": "v0.3.8",
      "digest": "sha256:<backend-digest>"
    },
    "frontend": {
      "repository": "ghcr.io/empowerment-forge/commerce-architect-frontend",
      "tag": "v0.3.8",
      "digest": "sha256:<frontend-digest>"
    }
  },
  "technology": {
    "python": "<exact-version>",
    "django": "<exact-version>",
    "django_rest_framework": "<exact-version>",
    "react": "<exact-version>",
    "node_build": "<exact-version>",
    "nginx": "<exact-version>"
  },
  "compatibility": {
    "postgresql": {"supported_major_versions": [16]}
  },
  "sbom": {
    "format": "cyclonedx-json",
    "backend": "backend-sbom.json",
    "frontend": "frontend-sbom.json"
  }
}
```

Derive exact technology versions from actual builds, not manually maintained guesses. PostgreSQL compatibility is distinct from the exact running database version, which belongs in installation inventory. The manifest provides identity and compatibility; SBOMs provide comprehensive dependency inventory (including transitive and OS packages); source lock files provide reproducible dependency resolution. See [Security Handling](Security_Handling.md).

## Installation and lifecycle tooling

The CLI command is **ca** (decided). Proposed commands, not existing interfaces:

- ca install <version>: resolve manifest, validate prerequisites, obtain exact images and initialize a new installation.
- ca check: report installed identity, available compatible releases and security advisories.
- ca upgrade <version>: plan and perform a controlled update of the coordinated pair, preserving installation data and configuration.

Command semantics, distribution of the CLI itself, and recovery/export commands remain to be designed. Provide documented manual equivalents so the CLI is optional. Support Podman and/or Docker through a documented compatibility contract; avoid provider-specific requirements in the core.

Happy Path installation: select release; obtain manifest and installation bundle; provision compatible database, persistent media, networking/TLS and secrets; pull exact images; apply migrations; initialize technical administration securely; verify health; establish first Organization and Owner through the authorized bootstrap process. Start with no enabled capabilities. Do not ship default passwords or shared secrets. Re-running initialization must not overwrite an existing business or silently change capabilities.

Source installation: obtain exact tagged source/build commit, install compatible toolchain and locked dependencies, build frontend/backend, provision equivalent infrastructure, migrate, initialize and verify using the same business bootstrap contract.

Upgrade: inspect compatibility and migration requirements; back up database, media and configuration; deploy coordinated artifacts; verify application health and business state; retain prior release identity. Avoid unnecessary interruption; document any unavoidable maintenance window. Image rollback alone is not sufficient when database migrations are incompatible; recovery may require tested restoration or a forward fix.

Exit and portability: preserve access to source, data, media, configuration and documented export/restore procedures. Allow relocation to independent infrastructure and registries. Existing catalog portability is not a claim of full-platform portability; future business capabilities must extend the portability contract.

## Boundaries and outstanding decisions

OP-03 concerns secure initial business ownership on an initialized installation. Distribution and infrastructure provisioning are separate concerns; OP-03 must not depend on a completed universal installer. Validate clean bootstrap in an isolated sandbox, not by resetting shared development or production.

Resolve before public distribution:

- Release approval trigger, stable/prerelease definitions, versioning and mapping of release tags to build commits; whether/how existing production promotion gates public publication.
- CI release workflow, GitHub Release creation, immutable assets/tags, signing, checksums, provenance and promotion-record linkage.
- Public package anonymous-pull verification, least-privilege publishing permissions, retention and availability of historical artifacts.
- Final manifest schema, compatibility ranges, architecture/platform support, migration metadata and SBOM generation.
- Minimal installation bundle, CLI packaging/discovery and command-name collision handling, supported runtimes and provider adapters.
- Secure root initialization, idempotent bootstrap, first-owner handoff and sandbox acceptance boundaries.
- Upgrade compatibility guarantees, supported versions, backup/restore, rollback and availability expectations.
- Security advisory and patch release process, support windows and independent patching (see sibling document).
- Installation inventory, update discovery, opt-in notifications and privacy; no mandatory telemetry or remote control.
- Full-platform export/import, media and secret migration, and documented exit procedure.

These are design decisions to resolve incrementally, not prerequisites to implement all of OP-03 or invoicing. The first installable release should have an explicit minimum acceptance contract before it is advertised.
