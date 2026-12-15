# Changelog

## 0.8.3 (hardened fork)

- Update to upstream 0.8.3, retaining encrypted OwnTracks, permission checks, private map defaults and lifecycle protections.
- Renew trusted Apple sessions by token when possible. Apple passwords are never intentionally stored.
- Limit saved place addresses and tag metadata to administrator responses.

## 0.7.0 (hardened fork)

- Require Home Assistant 2026.10.4 or newer and align tested shared dependencies with that release.
- Ignore queued tracker events after a source change or member replacement.
- Prevent simultaneous assignment of one tracker to multiple members.
- Resolve setup URLs before creating a member or replacing existing invitations.
- Recheck source eligibility under the member lock and handle absent Nabu Casa cloudhooks.
- Preserve existing member state on failed adds and retry failed cloudhook cleanup after restart.
- Retain cleanup requests for known cloudhooks if Home Assistant Cloud becomes unavailable.
- Clean up cloudhooks created during revoked setup requests and defer unavailable-cloud cleanup without interrupting setup.
- Test pyicloud 2.7.0 and 2026.11.1 offline and avoid redundant cached-device refreshes.
- Require encrypted OwnTracks requests from first connection; reject malformed and replayed requests before side effects.
- Enforce phone reply visibility using the linked HA login; use restrictive defaults for unconfigured logins.
- Rotate credentials for all reissued/revoked open invitations and enforce expiration on first connection.
- Validate coordinates/telemetry/timestamps, bound requests, protect setup pages and database file permissions.
- Make public maps, geocoding and routing opt-in; remove persistent browser location caches.
- Clean up abandoned Apple sessions, serialize sign-in steps and restore pending links after restart.
- Bind crash-notification actions to random per-case tokens. Raise dependency minimums and pin CI action wrappers.
- Read [the security review](docs/security-review.md) and [upgrade guide](docs/security-upgrade.md) before upgrading.

## 0.6.0
- **iPhones with Find My.** An iPhone can be located through Apple's Find My, either as a **backup for OwnTracks**
  (recommended) or as the person's **only** source. Find My keeps working even if someone closes all their apps.
  - **They sign in themselves.** Each person signs in to their own Apple Account on their setup link, enters Apple's
    code and picks their iPhone. The integration does not intentionally persist or log the password, but it passes
    through Home Assistant and any HTTPS-terminating proxy; both must be trusted. Home Assistant stores an
    account-scoped Apple session. Only the person being located needs an iPhone.
  - **Adding someone:** tick **Also use Find My as a backup (iPhone)**, or choose **iPhone Find My** under
    "How to find them". **Already on the map:** Phones → the person → **Add Find My backup** or **Change source**.
  - **Backup:** when OwnTracks goes quiet for 15 minutes, Find My fills in (every minute while they move, 5 minutes
    away, 15 at home), and OwnTracks takes over again as soon as it reports.
  - **"Open OwnTracks" reminder:** if OwnTracks is quiet but Find My shows they've gone somewhere, they get a
    reminder through the Home Assistant app that opens OwnTracks, or the parents do. At most every 3 hours, never at
    night.
  - **Apple sign-in expired:** the person's row says so and the parents are told; **Reconnect Find My** sends them a
    new link. **Stop Find My** deletes the session.
  - Guide: [docs/find-my.md](docs/find-my.md).

## 0.5.2
- **Fixed: map squeezed beside the lists on computers.** The map card only put the map on top (with people, alerts,
  places and phones underneath) on phone-sized windows, so in a narrow dashboard column on a big screen it squeezed
  everything side by side. It now follows the card's own width: narrower than 700 px, the map goes on top; wider,
  side by side, as before. New card option `layout: stacked` or `layout: side` forces one. (Thanks Mike Cole, and
  @richsimpson in #9)

## 0.5.1
- **"Got it" on crash alerts.** When a crash alert goes out, whoever taps **Got it** clears it from every phone,
  and the rest of the family is told who has it, so nobody else calls around. The first tap wins. (Thanks @Jster42, #12)
- **Crash check can be turned off.** Settings → Devices & services → Family Locator → Configure → untick
  **Crash check**. It stays on by default, and the test action still works. (Thanks @rickyrickuk, #14)
- **Fixed: people showing up twice** on the map and in the People list. If someone already had a Home Assistant
  person (for example with the Home Assistant app), adding their phone to Family Locator could list the person and
  the phone separately. Family Locator now treats the phone as part of that person: it uses the profile chosen when
  they were added, or a person with the same first name if exactly one matches, and attaches the phone to that
  person in Home Assistant when an admin opens the map. If you hid one of the doubles, show them again from
  "Hidden from the map" at the bottom of the People list. (Thanks @Vidania80, #13)
- Family Locator now finds each phone's tracker even when Home Assistant gave it a different name (like `_2`).

## 0.5.0
- **People in the same spot no longer pile up on the map.** Their pins fan out around the spot, each with a
  line pointing back to exactly where they are (like Life360). Zoom in or out and they regroup on their own.
  (Thanks @HQOFIQ, #7)
- **13 languages.** The map card, the phone setup page, crash alerts, the status sensor and the setup screens now
  come in English, German, Spanish, French, Italian, Dutch, Portuguese, Polish, Swedish, Danish, Norwegian, Finnish
  and Czech. The card follows each user's Home Assistant language (or set `language:` on the card); the setup page
  follows the phone's language. (Thanks @HQOFIQ, #7)
- **Fixed: impossible top speeds** like "top 99 mph" on a short city trip. Speeds from trackers other than
  OwnTracks and the Home Assistant app (Traccar, car integrations…) come in their own units, so Family Locator now
  works their speed out from how far they moved. Single bad GPS fixes that jump out and back are ignored, and top
  speed is checked against how far the trip actually went. (Thanks @HQOFIQ, #7)
- Trips now show **average and top speed** side by side, in the list and in the trip details.

## 0.4.0
- **Choose how each person is located.** Besides OwnTracks, someone can be located by a tracker Home Assistant
  already has: **Google Maps location sharing**, the **Home Assistant app**, or another GPS tracker on their person.
  Pick it when adding them ("How to find them"), or later with **Phones → the person → Change source**. Trips are
  kept when switching. People located this way need no setup link. (Idea and approach from **Family Map** by
  @woody4165. Thank you! Also helps #1 and #8.)
- **A warning before leaving OwnTracks.** Switching someone to Google Maps, the Home Assistant app or another tracker
  first shows what they lose: no encryption on the phone, less accurate trips and alerts, no crash check, and for
  Google Maps that it can stop when Google signs Home Assistant out.
- The Phones list shows each person's source, and whether it's encrypted.
- New guide: [docs/google-maps.md](docs/google-maps.md), to set up Google Maps location sharing.
- **Address search follows your Home Assistant's country** instead of always searching the US. (From Family Map by @woody4165.)
- Crash check and live mode stay OwnTracks-only; other trackers report too seldom for them.

## 0.3.0
The permission defaults described in this historical release were superseded in 0.7.0; see the
[upgrade guide](docs/security-upgrade.md) for current behavior and retained grants.

- **Permissions per login.** Admins can choose who each Home Assistant login sees on the map, whether it sees trip
  history (everyone's, only its own, or none) and whether it can follow someone live. Family Locator checks this
  inside Home Assistant for every request. Logins that existed before this update keep full access; new logins start
  with "only their own trips, no live". (Thanks @iacsha, #3)
- **Tap a person to follow them live.** Tapping someone zooms to where they are and follows them. Trips stay in the
  list until you tap one; closing a trip goes back to following. Add `on_person_tap: trail` to keep the old view.
  (Thanks @rainman149, #6)
- **Status above every pin** on the map, like "Driving · 45 mph" or "School · 20 min". (Thanks @HQOFIQ, #7)
- **km/h and km** when Home Assistant uses the metric system, including crash alerts (or set `units:` on the card). (Thanks @HQOFIQ and @whistleon, #7, #8)
- **Map-only mode** (`map_only: true`) for a full-screen map on phones. (#7)
- **Status sensor** per person (`sensor.family_locator_<name>_status`: "At School since 3:15 PM", "Driving", "No signal") for phone home-screen widgets. (#7)
- **Fixed:** with more than one person on the map, every pin after the first was drawn too low.
- Tapping someone with no phone no longer shows "Loading trips…" forever.
- **People without a phone are left off the map and People list automatically** (wall displays, MQTT logins).
- **Wall displays see everything by default:** a login without a phone sees everyone, all trips and live follow,
  like an admin, but can't change anything. An admin can still limit it.
- **Hide people from the map**, such as logins made for MQTT or other apps (admins: tap them → Hide from map), or with
  the card's new `exclude:` option.
- **The map library now ships with the integration** instead of loading from unpkg.com, so the map works without
  that CDN and no outside code runs inside Home Assistant. (Thanks @iacsha, #4)
- The `family_locator.watch` and `family_locator.test_crash_alert` actions are admin-only when a person runs them.
  Automations and scripts are unaffected.
- **Other trackers on the map:** new card option `trackers:` shows trackers that aren't a person, such as Traccar or a car tracker. (Thanks @whistleon, #8)
- **iPhone setup fixed:** the setup page now shows the iPhone step to turn on **Allow external configuration** in OwnTracks (Settings → Remote Control). Newer OwnTracks for iPhone has it off by default, which caused "URI or file configuration not allowed". (Thanks @richsimpson, #9)
- **Tidier Phones list:** it folds into one line ("3 phones · all connected"). Tap it to open, then tap a phone for New phone or Remove.
- First automated tests.

## 0.2.1
- Family Locator icon on the Integrations page and in HACS (Home Assistant 2026.3 and newer).
- The setup message now mentions Tailscale and links to the remote-access guide properly.
- Automatic checks (HACS and Home Assistant hassfest) run on every change.

## 0.2.0 (first public release)
- End-to-end encryption for every phone set up with a link (new key per link, no downgrade).
- Off-road aware trip lines: stretches away from roads are drawn exactly as recorded.
- Crash check with alarm, spoken warning, 30 s reminder and 60 s family alert; safe test action.
- "No signal" vs "Phone dead" using the Home Assistant app to check on quiet phones; near-live battery.
- Drive time and distance home by road.
- Driving / Walking status, saved place names, trips with filled-in no-signal gaps.
- Smart alerts (arrives, leaves, not there by a time, chosen days).
- One-time 24-hour setup links for iPhone and Android, kid accounts.
- The map card loads automatically with the integration.
