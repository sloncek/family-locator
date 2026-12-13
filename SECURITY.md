# Security and privacy

Family Locator runs inside Home Assistant and handles highly sensitive family location data.
This fork's 0.7.0 hardening and its limits are described in the
[security review and remediation plan](docs/security-review.md) and
[upgrade guide](docs/security-upgrade.md).

## Authentication and authorization

Administration requires a Home Assistant administrator. History and live-tracking requests
are checked on the server. Unconfigured non-admin logins see only themselves, their own
history and no live tracking. Existing stored grants are retained and must be reviewed.
A phone receives other members' positions only if linked unambiguously to an active HA
login allowed to see them. Unlinked phones receive no other members' positions.

These rules protect this integration's endpoints. Home Assistant entities, recorder, other
cards, events and integrations have their own permissions. Do not grant HA logins to people
you do not trust with the data HA exposes.

## OwnTracks transport and setup

OwnTracks payloads and nonempty replies require SecretBox encryption (XSalsa20-Poly1305).
Plaintext, wrong keys and malformed batches are rejected before consuming invites or commands.
Phones without a stored key must be set up again. HTTPS is required when generating public links.

Phone URLs are random bearer credentials. Setup links expire (24 hours by default) and are
consumed on a valid first connection. Reissuing rotates both phone URL and encryption key,
even before connection; revoking an open invitation invalidates its phone credentials.
Setup pages are not cached or framed and do not send a referrer. Requests have size, batch
and rate limits. A bounded in-memory replay cache is reset at restart; it is not a permanent
message sequence protocol.

The phone's setup-page request does not send the `#k=…` fragment. However, the administrator's
API response contains the full setup link and key: a proxy terminating TLS for that connection
can read it. Use a trusted private administrator connection and a private channel for sharing
links. This design does not hide keys from the HA administrator or every provisioning intermediary.

## Storage

Location history is stored locally in `family_locator/points.db`, with 90 days' retention by
default. The directory is restricted to 0700 and database file to 0600. The database, HA member
storage (including keys) and Apple sessions are not application-encrypted at rest. Protect disks,
accounts and backups. Deletion of rows does not guarantee forensic erasure of pages, WAL or backups.
The integration records IDs of Nabu Casa cloudhooks it resolves. When deletion fails or cloud
sign-in is unavailable, the ID is retained for automatic retry during housekeeping after cloud
sign-in becomes available. Deferred cleanup does not undo a successful phone or Find My setup.
Failed cleanup is reported. A cloudhook created before this tracking was added and not subsequently
resolved cannot be distinguished from an external-only URL while cloud sign-in is unavailable.

The card caches calculated routes and addresses in memory only. On loading, it deletes persistent
`fl.snap.*` and `fl.geo.*` caches left by older versions. Other HA browser caches are independent.

## External services

Public map tiles, Nominatim lookups and OSRM routing/trip matching are disabled by default.
Enable them explicitly in integration options if desired. When enabled:

| Service | Data disclosed |
|---|---|
| Esri, OpenFreeMap | Viewed map area and browser/network metadata |
| OpenStreetMap Nominatim | Coordinates or address-search text |
| OSRM public services | Trip coordinates and matching timestamps, or current and home coordinates |
| HA mobile push services | Authorized crash-alert text; other configured alert text may include the relevant zone or member |

Push notifications, Apple Find My, Google Maps and other HA integrations have their own network
traffic independently of the public-map option. MapLibre code is served locally, not from a CDN.
Global Home Assistant crash events and persistent notifications contain no member, location, speed,
time or incident reason. Detailed crash text is sent only to currently authorized mobile recipients.

## Apple Find My

The Apple password is passed to pyicloud for sign-in and is not placed in the integration's
persistent member data. Known password fields are cleared after sign-in, which is not a guarantee
of forensic memory erasure. Apple sessions remain in `.storage/family_locator_findmy/<member>`.
A selected device in the UI is not a device-scoped Apple credential: possession of the session
may grant broader access. The administrator controls the code that receives the password.

Pending sign-ins expire after 15 minutes. Failed, expired or revoked pending sessions are deleted;
startup removes abandoned `pending_*` folders. Stop Find My deletes the member's saved session.
Wrong password/code attempts, repeated sign-ins and 2FA resends are limited. Completed session
removal cannot revoke copies already obtained by another party; use Apple's account controls if
credentials may have escaped.

## Safety features

Crash detection is a GPS heuristic. Notifications use random per-case action tokens to reject
forged/stale acknowledgments. It is not a certified crash detector or an emergency dispatch service.
Compromised phones can still submit false coordinates using their legitimate keys.

## Reporting

Do not put real coordinates, setup links, keys, passwords or sessions in public issues. Report a
new vulnerability through an enabled private GitHub security advisory channel. If this fork has
no private-reporting channel, use a maintainer-provided private contact rather than a public issue.
