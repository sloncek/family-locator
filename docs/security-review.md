# Security Review and Evidence History

## Historical review record

This section is an English translation of the earlier Slovenian review. Its review date
was 13 December 2026; its reviewed baseline was `1f6c509391c7d58e194dc84af8554bfa444abf7d`
(version 0.6.0), and it described a proposed fork version 0.7.0. All findings, remediation
claims, test counts, and scanner results below are historical statements from that report.
They have not been independently revalidated against the current branch and must not be
read as current test results or certification.

The original review was source-code analysis and automated testing, not certification or a
penetration test of a live installation.

### Historical decision

Version 0.6.0 needed fixes before use with sensitive family-location data. The earlier report
said its changes addressed the listed software defects and introduced stricter defaults. It
considered that version suitable for testing on a separate Home Assistant installation;
real OwnTracks/Apple sign-in and operation on phones still required acceptance testing. The
system assumes a trusted administrator and a secure, up-to-date Home Assistant installation.

### Historical architecture and data flow

- `__init__.py`: integration lifecycle, static files, and administrative services.
- `config_flow.py`: initial setup, HTTPS, and retention/privacy settings.
- `hub.py`: members, invitations, OwnTracks webhooks, latest locations, live tracking, and
  directions home.
- `crypto.py`: OwnTracks SecretBox (XSalsa20-Poly1305) and random keys.
- `access.py`, `websocket_api.py`: permissions for signed-in users and the UI API.
- `db.py`: SQLite history database indexed by `(member, tst)` with time-based cleanup.
- `findmy.py`, `findmy_service.py`: Apple sign-in, 2FA, temporary and persistent sessions,
  and periodic location polling.
- `safety.py`, `driving.py`: crash heuristics, alert responses, and driving analysis.
- `frontend/family-locator.js`: map, route history, member management, and additional
  requests.
- `device_tracker.py`, `sensor.py`, `binary_sensor.py`: data exposed to Home Assistant.
- `.github/workflows`: tests, HACS validation, and hassfest; executable code from external
  sources runs in CI.

Historical data flow: OwnTracks phone → HTTPS webhook → encryption and payload validation
→ SQLite / Home Assistant entities. Home Assistant returns encrypted commands and the latest
locations of other members allowed by the integration. Find My uses Apple's service; other
trackers use their respective integrations and are not covered by OwnTracks encryption. The
UI uses an existing Home Assistant session and its WebSocket API.

Protected assets include precise locations, home and family routines, children's routes,
member identities, secret webhook URLs, encryption keys, Apple sessions, and access to the
rest of Home Assistant. The threat model considered an unauthenticated visitor, someone
holding a disclosed part of an invitation, a user with limited permissions, a compromised
phone, and someone holding a copy of Home Assistant files.

### Historical findings and reported remediation

These are translated claims about the earlier 0.6.0 baseline and the then-proposed 0.7.0
changes; they are not assertions about the present branch.

| ID | Historical severity | Evidence in the historical baseline | Remediation reported at that time |
|---|---|---|---|
| FL-01 | High; secret URL required | `hub.py:_handle_location_hook` also accepted an empty/unencrypted request before the first encrypted request, consumed an invitation, and returned family locations. The invitation page disclosed the phone URL without the key fragment. | Every request must prove knowledge of the key; validate the complete packet before side effects. Invalid requests do not activate the phone, consume invitations, or clear commands. |
| FL-02 | High for expected privacy | `_reply()` sent all members' locations regardless of `access.py` restrictions; this had been described as a feature. | A phone must map uniquely to an active Home Assistant user and receives only locations allowed to that user. Without a mapping, or with an ambiguous mapping, it receives no other locations. |
| FL-03 | Medium | Accounts without a phone received all history and live access by default; an old migration automatically granted full access. | New and unconfigured logins see only themselves and their own history, without live access. Automatic full-access assignment is removed. Explicitly stored existing permissions remain for an administrator to review. `user=None` does not mean administrator. |
| FL-04 | Medium | Reissuing an invitation did not change the phone URL if it was not yet linked. Revocation removed the invitation but not previously disclosed credentials. Expiration did not prevent a later first connection using a copied URL and key. | Reissue always rotates the URL and key; revoking an open invitation rotates credentials. First connection requires an unexpired invitation. Pages use no-store, no-referrer, nosniff, frame denial, and a restricted CSP. A button without the key fragment has no configuration URL. |
| FL-05 | Medium | Inputs could contain invalid coordinates, NaN/Infinity, far-future times, and arbitrary types for some fields. | Shared validation of all sources before database writes or side effects: finite numbers, coordinate/telemetry bounds, time within retention, and at most five minutes in the future. Cleanup also removes invalid old coordinates and far-future times before restoring latest locations. |
| FL-06 | Medium | Public routing received home/current locations, and the frontend also sent route points with timestamps; there was no opt-out. | A new `external_location_services` option, defaulting to false, prevents integration requests for public maps, addresses, and routes. When disabled, the map shows locations on a blank background. Enabling it is an explicit administrator decision. |
| FL-07 | Medium | `localStorage` permanently retained calculated routes and geographic addresses without expiration. | Caches stay in the current page's memory. Old `fl.snap.*` and `fl.geo.*` keys are deleted on load. Changing user or permissions resets the card's relevant memory. |
| FL-08 | Medium | Temporary Apple sessions remained on disk after failure, expiry, or cancellation; not all steps checked the deadline. Concurrent requests could interleave. | Remove temporary directories after failure, expiry, cancellation, and member removal; clear orphaned `pending_*` directories at startup. Continuation steps check a 15-minute deadline. Allow one concurrent request per invitation and limit sign-in attempts and 2FA code sending. |
| FL-09 | Medium; HA event access required | `safety.py` used predictable actions such as `FAMILY_LOCATOR_OK_<member>`; acknowledgement was not bound to a specific incident. | Give each alert phase a random token and compare in constant time. Reject stale/forged actions; unknown acknowledgements do not clear notifications. |
| FL-10 | Medium; load-dependent | The integration had no own packet-size, request-rate, or captured-encrypted-request replay limits. | Limit requests to 256 KiB, including chunked requests; 1,000 messages; 120 requests/minute/member. Find My is limited to 16 KiB. A bounded cache of 2,048 encrypted requests/member rejects repeats before consuming commands. |
| FL-11 | Hardening | SQLite access was parameterized, but file permissions followed the default umask. Dependency lower bounds were old and CI used moving references. | Database directory mode 0700 and database mode 0600. The earlier lower bounds `pynacl>=1.6.2` and `pyicloud>=2.6.4` conflicted with some claimed Home Assistant versions. The current minimum is Home Assistant 2026.10.4, tested with its PyNaCl 1.6.2 and pyicloud 2.7.0 pins. Reviewed GitHub Actions wrappers were pinned to commit SHAs, while their internal Docker images remained provider dependencies. |
| FL-12 | Lifecycle defect | On startup, `fm_links` were not restored from storage. | Restore open Find My invitations after restart; test unload/setup. |

### Historical items reported as already correct

The earlier report said secrets were generated through `secrets`, SecretBox authenticated
encrypted content, and WebSocket administrative commands and services checked permissions
server-side. It also reported server-side history permissions, parameterized SQLite queries,
and locally bundled MapLibre rather than a CDN library. For Find My, it said the integration
did not write the password to its data model, removed known password fields from the library
object, and used private directories. It explicitly did not claim that every password copy
was erased from Python memory or that all external library versions behaved identically.

### Historical limitations and accepted boundaries

1. **Home Assistant users are not isolated from each other by the integration.** Integration
   permissions protect its APIs; Home Assistant entities, recorder, other dashboards,
   events, and other integrations have their own permission model. Do not grant untrusted
   people access to Home Assistant itself.
2. **The integration runs in the Home Assistant process.** A compromise of the integration
   or its dependencies can affect all of Home Assistant, not only locations. An external
   HACS repository is not a security sandbox.
3. **Data at rest is not application-encrypted.** SQLite, Home Assistant storage, and
   backups contain locations, keys, or sessions. Protect the disk and backups. SQL deletion
   does not guarantee forensic erasure of old pages, WAL files, or backups.
4. **An Apple session is a sensitive credential.** Selecting one device in the app does not
   limit the Apple session's authorization. A session holder may have more access than the
   app displays. A malicious Home Assistant administrator could also intercept a password
   during sign-in.
5. **Encryption does not prevent false coordinates from a compromised phone.** A location is
   not a hardware-attested GPS measurement, and crash detection is not a certified emergency
   service.
6. **The replay cache is bounded and lost on restart.** Identical location timestamps are
   still deduplicated in SQLite, but there is no durable cryptographic message sequence.
7. **Previously disclosed data cannot be recalled.** Changing permissions prevents future
   responses; it cannot erase locations already stored by a phone, user, or provider.
8. **The default opt-out of external services applies to this integration.** Apple/Google
   sources and other Home Assistant integrations still communicate with their providers.
   When public services are enabled, those services see coordinates, areas, IP addresses,
   and, for route matching, timestamps.
9. **A URL fragment is not a complete key-distribution mechanism.** The browser does not
   send it with the page request, but the administrator's API response contains the full
   invitation and key. A proxy terminating TLS for that administrator access can also see
   the response. Create and share invitations through a trusted private channel; Home
   Assistant controls all keys.
10. **Safety notifications have their own recipient policy.** The historical report said
    alerts went to adult members and Home Assistant persistent notifications and could
    contain a location URL. Map-view restrictions were not a general restriction on those
    notifications. Review recipients before use; do not treat this integration as isolation
    from other Home Assistant members.
11. **Live infrastructure was not reviewed.** TLS, reverse proxy, logs, Home Assistant
    version, host settings, actual sessions, and backups were not available to that review.

### Historical dependency, scanner, and test evidence

The earlier report recorded that `pip-audit` found no known vulnerabilities in direct
PyNaCl 1.6.2 and pyicloud 2.6.4, and that a separate fresh resolution of 27 direct/transitive
dependencies on Python 3.13 also returned none; a snapshot was said to be in
`security-dependency-audit.json`. It cautioned that this did not prove packages were
bug-free or that Home Assistant would resolve the same transitive versions.

The earlier report recorded 207 warnings in 11 packages in a Python 3.13 / Home Assistant
2026.2.3 test environment, including Home Assistant, aiohttp, cryptography, Pillow, and
PyJWT. It recorded 45 warnings in two packages (orjson 3.11.9 and Pillow 12.3.0) in a
Python 3.14 / Home Assistant 2026.10.4 environment. It stated that neither environment was
the user's installation, that upgrading the integration would not update Home Assistant's
packages, and that Home Assistant's pinned dependencies should not be overridden manually.
These warning counts have not been independently verified here.

The earlier report said Bandit raised three medium B608 findings for SELECT construction;
manual review attributed them to a constant column list `FIELDS`, with user parameters still
bound using `?`, and did not classify them as confirmed SQL injection. It also reported
three low findings: two intentional `except: pass` cases for optional cloud access and
clearing the password field after sign-in. A detect-secrets scan of the working copy was
reported to find no credentials, excluding generated cache files and minified code. That
was not a scan of all historical Git objects. These scanner claims have not been rerun for
the current branch.

The earlier report recorded:

- Python 3.13 / Home Assistant 2026.2.3: 91 tests passed.
- Python 3.14 / Home Assistant 2026.10.4: 91 tests passed.
- Node test VM over the card code: 5 tests passed; no real WebGL browser.
- `node --check`, Python module parsing, and `git diff --check`: passed.
- Historical baseline: 50 tests passed and one failed because test setup did not create an
  encryption key. The report said the fix retained encrypted-response checking and updated
  tests for intentionally changed permissions.
- Live OwnTracks on phones, Apple 2FA, and WebGL rendering remained manual acceptance tests.

None of these results should be treated as validation of the current branch.

### Historical implementation and acceptance plan

The earlier report listed the following plan and acceptance criteria; this is preserved as
historical context, not as evidence that the present branch has completed or passed it.

| Step | Historical work | Historical acceptance criteria |
|---|---|---|
| 1. Confirm baseline | Review Python modules, frontend, documentation, workflows, and tests. | Separate confirmed defects, privacy-impacting features, and infrastructure limitations. |
| 2. Protect data first | FL-01 through FL-05, FL-09, and FL-10. | Invalid requests have no side effects; expiry/revocation work; APIs and phones respect permissions. |
| 3. Privacy and lifecycle | FL-06 through FL-08, FL-11, and FL-12. | No public coordinate requests by default; no persistent browser cache; temporary sessions are removed. |
| 4. Automated regression | Existing tests plus `test_security.py` and `frontend-security.test.cjs`. | Python and Node tests, syntax checks, and `git diff --check` pass. |
| 5. Reviewable publication | Commit on `security/location-privacy-hardening`, push to `sloncek/family-locator`, and open a PR against that fork's main branch. | Changes, documentation, migration, and validation results are on GitHub; do not publish to upstream. |
| 6. Separate Home Assistant acceptance | New OwnTracks connections on iOS/Android, background operation, offline packet, restricted member, permission revocation, real Find My 2FA, and restart. | Location updates work; denials do not clear commands; sessions restore/delete correctly. This review does not replace physical-device testing. |
| 7. Home installation | Back up, inspect migration, update Home Assistant, then install and monitor. | No unintended disclosure in proxy logs/backups; family confirms intended location sharing. |

The original report linked to [security-upgrade.md](security-upgrade.md) for upgrade and
rollback instructions.

## Current branch review

This section describes the current fork changes relative to the fork's `main` baseline.
It is a source review of this patch, not an audit of a live Home Assistant deployment.

### Confirmed findings addressed in this patch

| ID | Severity | Finding and evidence | Change in this patch |
|---|---|---|---|
| FL-13 | Medium | Crash denial details (member name, speed, time, and reason) were emitted through global Home Assistant persistent notifications and an event even when per-login delivery was denied. | Global events, persistent notifications, and crash logs now use generic text. Detailed crash content is sent only to currently active, uniquely associated recipients with the required permission. |
| FL-14 | Medium | Several member and Find My lifecycle operations could interleave, and cancellation of an HTTP task could leave executor-backed state changes running without a serialized owner. An in-flight public setup-page lookup could also finish after its invitation was revoked. | Per-member operations are serialized; long transactions are shielded from caller cancellation and recheck current object identity and permissions. Expiry cleanup uses the member lock, and setup pages revalidate invitation, member, and Find My link identity after URL lookups. |
| FL-15 | Medium | Find My invitation/request handling relied on state checked before reading the request body; a link could expire or be consumed before the operation acquired its member lock. | The locked handler rechecks link identity, use state, expiration, and member existence before accepting a step. |
| FL-16 | Medium | Crash acknowledgements needed an active, unambiguous member/login association and protection against concurrent acknowledgements replacing the first result. | Acknowledgements recheck current case identity and stage after asynchronous user resolution; only an active uniquely linked login with current permission can acknowledge. |
| FL-17 | Medium | Replay detection could treat different Base64 encodings of identical ciphertext bytes as distinct, and accepted timestamps needed strict integer validation. | Replay fingerprints use raw ciphertext bytes; timestamps must be integers. |
| FL-18 | Medium | Frontend external-service and request state was shared across cards and could outlive login or permission changes. | External-service state and caches are card-local; permission/login changes abort in-flight requests and discard stale responses. |
| FL-19 | Low | Fork instructions and security claims did not consistently distinguish OwnTracks end-to-end encryption from Find My/Home Assistant data paths. | Fork-facing install/documentation URLs and explanations of encryption, key delivery, and password-memory limitations are corrected. |
| FL-20 | High | The public OwnTracks setup page could expose configured zone waypoints to anyone holding its one-time invite link, before proof of the phone's encryption key. | Public setup payloads contain no waypoints; zones are included only in the authenticated encrypted reply. |
| FL-21 | Medium | Crash-action handling needed to reject empty tokens and actions used in the wrong incident stage. | Actions require a nonempty matching token and the stage appropriate to the action. |

### Current verification

- Python 3.13.18 / Home Assistant 2026.2.3: 101 tests passed.
- Python 3.14.11 / Home Assistant 2026.10.4: 101 tests passed.
- Node 24.24.0: frontend syntax checks passed and all 7 frontend security tests passed.
- Playwright 1.57.0 / Chromium: the local MapLibre 6.4.1 ESM bundle rendered two maps without external requests.
- Python `compileall` for both interpreters and `git diff --check` passed.
- The MapLibre 6.4.1 files and BSD-3-Clause license match the official npm tarball hashes recorded in [maplibre-provenance.json](maplibre-provenance.json). The fork's MIT `LICENSE` matches the upstream notice.

Hosted GitHub CI must pass before merge. Physical OwnTracks testing on iOS/Android, real Apple 2FA, and production Home Assistant behavior were not tested; this patch is not a production deployment certification.

The changes do not certify crash detection, physical-device behavior, Apple 2FA, Home
Assistant's broader entity/recorder permissions, backups, or the user's live infrastructure.
The historical and current tables intentionally remain separate so earlier results are not
mistaken for validation of this patch.
