# Security Handling

Status: evolving architecture; December 26, 2026. Revisit and finalize early, before public distribution. This document concerns lifecycle vulnerability handling, not a replacement for application authentication, authorization or operational security designs.

## Objective

Make Commerce Architect easy to secure throughout an installation's lifetime, whether installed using the container Happy Path or from source. Preserve operational autonomy: an implementer must be able to patch independently, even if the official maintainer is unavailable. See [Distribution and Lifecycle](Distribution_And_Lifecycle.md).

## Current baseline

The platform already uses Dependabot and Trivy in its development and CI/CD process, and has experience remediating dependency vulnerabilities and validating replacement images. Existing coordinated image validation and promotion provide a foundation for security releases. No public GitHub Release or formal public security patch service has yet been established. The maintainer expects to be able to publish patches promptly, especially initially; this is an expectation, not a guaranteed response-time SLA.

## Happy Path: official security updates

Example: an installation runs v0.3.8 and a critical CVE is announced in a Python library packaged in the backend image.

1. Discover the vulnerability through Dependabot, Trivy, upstream advisories, SBOM scanning or responsible disclosure.
2. Determine affected releases and components, exploitability, severity, available fixes and interim mitigations.
3. Update the dependency and applicable lock files or base image in platform source. Keep security-only patches focused where practical.
4. Build, test, scan and validate replacement artifacts using existing CI/CD and promotion controls. Preserve a coordinated frontend/backend pair, reusing unchanged validated artifacts only if the release contract supports that.
5. Publish a new version (for example v0.3.9), immutable manifest, SBOMs and security advisory identifying affected and fixed versions, severity, mitigation and migration/compatibility implications.
6. Implementer obtains the new manifest, verifies compatibility and artifact identity, backs up data/media/configuration, deploys the coordinated pair, applies necessary migrations and verifies health and business state.

Do not recommend modifying a running container with pip install --upgrade or equivalent. Such changes are ephemeral and undermine reproducibility, validation and traceability. Do not silently move an existing version tag to patched content.

Proposed CLI experience (not implemented):

```text
ca check

Installed version: v0.3.8
Available version: v0.3.9
Update type: Security patch
Affected component: Backend
Database migrations: None required
```

```sh
ca upgrade v0.3.9
```

Example versions and migration status are illustrative. Actual upgrade planning must use verified release metadata. Provide manual equivalents and avoid requiring unattended updates. A rollback must not silently restore a known vulnerable release; weigh security exposure and migration compatibility, and prefer a forward fix where appropriate.

## Independent remediation and source distribution

Source distribution may be faster and easier for a particular dependency fix when an implementer can update and validate the affected package immediately, rather than waiting for an official image release. It also transfers more responsibility for dependency resolution, compatibility, testing and ongoing maintenance to the implementer.

A source implementer can obtain the exact installed source revision, create a local security patch branch, update the affected dependency and lock files, test and scan the result, build or deploy the patched application, and record its new identity. Preserve data, configuration and migration compatibility. Do not overwrite official version identities or claim a locally patched build is an official validated release.

A Happy Path implementer must have the same escape hatch: obtain the exact build-source commit from the manifest, patch independently, build replacement images, publish to a registry of their choosing (or use a documented local image deployment), and deploy a locally identified coordinated pair. The platform must not require Empowerment Forge approval or hosting for this operation. Preserve the ability to return to an official release after reconciling local changes and verifying compatibility.

Both paths should use the same underlying backup, migration, health verification and recovery principles. Emergency mitigations may be necessary when a fix is unavailable; document limitations and reassess them promptly.

## Local development container maintenance

Podman development images are maintained alongside repository dependencies and
hosted artifacts. Dependency remediation is complete locally after refreshing
affected base images, rebuilding without cached OS upgrade layers, running
application tests and scanning the exact rebuilt images. Verify that the
development runtime uses those validated images. Preserve database volumes
and unrelated resources during maintenance.

Rescan active development images at least weekly and when relevant
vulnerability intelligence changes. Keep image, base, scanner and database
identities with the validation timestamp. Refresh immediately if a rescan
fails the shared fixable HIGH and CRITICAL gate. Local validation is separate
from CI validation and hosted-image assessment, which must scan the original
deployed digest. Assess and approve host OS or Podman package upgrades
separately. See [Container Setup](../../DOCKER_SETUP.md#local-container-security-maintenance).

## Responsibility model

| Responsibility | Platform maintainer | Implementer |
| --- | --- | --- |
| Monitor official platform dependencies and base images | Primary | Monitor deployed inventory |
| Patch official application images and source | Primary | May patch independently |
| Publish security advisories and fixed releases | Primary | Monitor and act |
| Track installed version and actual dependencies | Provide metadata/tooling | Primary |
| Apply updates and verify installation | Provide guidance | Primary |
| Patch external database, host OS, runtime, networking and infrastructure | Document compatibility | Primary (or delegated provider) |
| Maintain backups and recovery readiness | Provide procedures | Primary |

A supported-version policy must define which release lines receive fixes. Do not promise indefinite support for every historical release.

## Dependency inventory and vulnerability monitoring

Use three complementary layers:

- Release manifest: release identity, exact application image digests, actual build-source commit, key technology versions (Python, Django, DRF, React, Node build toolchain, NGINX) and PostgreSQL compatibility.
- Software Bill of Materials (SBOM): complete discoverable direct/transitive application and OS dependency inventory from actual artifacts; proposed CycloneDX JSON, generated using Trivy or equivalent validated tooling. Include frontend build dependency inventory where runtime image scanning alone cannot recover bundled JavaScript dependencies.
- Source lock files: reproducible dependency resolution for source builds.

Track exact running PostgreSQL and external infrastructure versions separately in installation inventory. Publish SBOMs with releases so implementers can rescan against newly disclosed CVEs without relying on internal Dependabot access. A passing scan at publication is not a permanent security guarantee.

## Outstanding decisions (high priority)

- Supported release lines, support windows, end-of-life policy, backports and security-only release versioning.
- Vulnerability triage, severity thresholds, response targets, responsible disclosure channel and advisory publication (including GitHub security advisories).
- Monitoring cadence for published images after release, upstream dependency and base-image updates, and treatment of findings without fixes or false positives.
- CI gates for vulnerabilities, documented time-limited exceptions, emergency release approval and regression validation.
- SBOM completeness, format, signing/provenance, artifact verification and release metadata generation.
- ca check advisory discovery, installed identity and compatibility reporting, notification mechanisms and privacy; no mandatory telemetry.
- ca upgrade behavior, explicit approval, backups, migration safety, health verification, rollback/forward recovery and offline/manual alternatives.
- Independent patch workflow, custom artifact identity and registry overrides, and returning to an official release.
- Responsibility for external services and infrastructure, including managed PostgreSQL, and communication of minimum supported versions.
- Security acceptance tests for both distribution paths, including a simulated dependency CVE, official patch upgrade, independent patch, preservation of data/configuration and recovery.

Resolve the minimum public security maintenance contract before distributing a release to independent implementers. The full lifecycle CLI need not block OP-03 or early invoicing development.
