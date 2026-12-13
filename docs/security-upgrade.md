# Upgrade to the hardened fork (0.7.0)

This version intentionally changes privacy defaults. Test it on a separate Home Assistant
instance before replacing an installation that the family relies on.

1. Back up the HA configuration, `family_locator/points.db` and its WAL files while HA is
   stopped, and `.storage`. Protect the backup: it includes location history and credentials.
2. Update Home Assistant itself to a supported patched version. Updating this custom
   integration does not patch HA's own dependencies. Never override Core's dependency pins
   to satisfy a scanner.
3. Install this fork's reviewed branch/version. Restart HA and reload the dashboard so the
   new JavaScript runs. Existing browser location-cache keys are deleted when this card loads;
   browsers that never load it again must have their HA site data cleared separately.
4. An already encrypted OwnTracks phone with a stored key can continue. For plaintext phones,
   missing keys, or failed setup, use **New phone**, send the new private link including `#k=…`,
   and reimport it in OwnTracks. Old/open links are invalidated on reissue or revocation.
5. Review **Permissions** for every non-admin HA login. Unconfigured accounts (including wall
   tablets) now see only themselves, their own history and no live tracking. Existing explicitly
   stored grants, including old automatically stored grants, remain: review them manually.
6. To show other family members in a phone's OwnTracks map, link that member to exactly one
   active HA login and grant that login visibility to those people. Unlinked phones receive
   no other members' positions. Previously received positions may remain on the handset.
7. Public map tiles, public address searches, trip matching and road times home are disabled
   by default. The map shows points/trails on a plain background. Enable **Allow public maps,
   address lookups and routing** in integration options only after accepting the disclosure of
   map areas, coordinates and trip timestamps to those public providers. Other HA integrations
   and Apple/Google location sources have separate external traffic.
8. Pending Find My sign-ins must be restarted after HA restarts. Completed sessions remain.
   Failed/expired/cancelled pending sessions are deleted. Reissue older broken Find My links.
9. Old crash-notification buttons stop working: new alerts use per-case random action tokens.
   Run a clearly marked crash test after upgrading. This is a GPS heuristic, not an emergency
   response service.
10. Verify a fresh location, a delayed offline batch, permitted and denied phone sharing,
    denied history/live access, link expiration, restart, and Apple 2FA/session removal.

Create/share setup links over a trusted private administrator connection. URL fragments stay
out of page requests, but the admin API response contains the full link and key. A TLS-terminating
proxy on that administrator connection can see the response. Treat setup links, phone URLs,
HA storage and Apple sessions as credentials.

## Rollback

Reinstall the previous integration code and restart HA. There is no destructive database schema
migration. The patch can prune invalid or expired rows and delete abandoned Apple sessions;
restoring those requires the protected backup, and reintroduces sensitive/invalid data.
Do not restore old phone secrets just to make an old link work: issue fresh links instead.
Returning to 0.6.0 reintroduces the documented security/privacy weaknesses.
