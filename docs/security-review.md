# Security review and hardening plan

Date: 13 December 2026. This document records a source review and automated regression review,
not a penetration test or certification of a live installation.

## Scope

The review covers the Family Locator Python integration, setup webhooks, Find My sign-in and
session lifecycle, notification and permission handling, the frontend, MapLibre provenance,
HACS installation links, and the GitHub Actions workflows.

## Decisions

This fork is suitable for staging after the blocking findings below are fixed and passing tests
confirm the behavior. It is not an unconditional production certification: real Apple 2FA,
OwnTracks on physical iOS and Android devices, HA entities/recording, the HA administrator trust
boundary, broad Apple Account access, and protected backups remain outside this automated review.

## Trust boundaries

- A HA administrator is trusted to operate and maintain the whole HA installation.
- A non-admin login is not automatically trusted with every member's location.
- OwnTracks setup credentials and Apple sessions are bearer credentials.
- HA storage, SQLite history, backups and proxy logs are not application-encrypted.
- Public map, address and routing services receive coordinates only when the administrator
  explicitly enables that option.
- Apple, Google and other external location integrations communicate independently of this fork.

## Confirmed hardening

1. Setup and location traffic validate encrypted payloads, timestamps and replay fingerprints.
2. Member replies apply server-side Home Assistant login permissions.
3. Public setup pages do not include HA zone names or coordinates.
4. Crash actions use member-specific, random, expiring tokens and require the matching phase.
5. Crash and Find My notifications are denied unless the recipient login can see the subject.
6. Global crash events and persistent notifications do not include exact coordinates.
7. Find My sessions are serialized with member lifecycle locks and protected against stop/revoke races.
8. HTTP cancellation waits for the accepted executor transaction to finish before returning.
9. Apple pending sessions are removed on failure, expiry, cancellation and member removal.
10. MapLibre is served locally and pinned to the reviewed 6.4.1 package.
11. The MIT license notice and original author attribution remain in the repository.

## Remaining limitations

- Encrypted location state remains readable through HA administrator access and HA backups.
- A compromised phone or HA process can submit or read data within its trust boundary.
- Apple session revocation and 2FA behavior depend on Apple's service.
- Public providers can retain data they receive.
- Browser cache, proxy and hosting configuration remain administrator responsibilities.
- Physical-device testing is required for the final operational assessment.

## Independent review roles

The security architect, security officer and QA engineer reviews are separate source and test
reviews. The final decision is based on the merged diff, passing test evidence and reviewer
confirmation; this document does not replace independent operational acceptance.
