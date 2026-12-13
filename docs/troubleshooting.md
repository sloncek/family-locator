# Troubleshooting

### "Family Locator needs your Home Assistant to be reachable from outside your home"
Set up Home Assistant Cloud or a Cloudflare Tunnel first. See [remote-access.md](remote-access.md).

### Android: "External configuration loading is disabled"
In OwnTracks open ☰ → Preferences → Remote Control and turn on **Allow external configuration**, then tap **Connect my phone** again.

### iPhone: "URI or file configuration not allowed"
OwnTracks for iPhone (version 26.2.3 and newer) blocks setup links until you allow them. In OwnTracks tap the **ⓘ** button on the map, then **Settings → Remote Control**, turn on **Allow external configuration** and tap **Continue**. Then go back to the setup page and tap **Connect my phone** again. You can turn the switch back off once the phone is connected.

### iPhone: "You need to setup your own OwnTracks server"
OwnTracks shows this the first time it opens, before it has been set up. Tap **Continue**. Your Home Assistant is the server, and **Connect my phone** fills in the settings.

### OwnTracks shows "Error" for a moment
That's normal while Home Assistant restarts. The phone keeps its points and resends them.

### The setup link says "This link has expired"
Links work once and last 24 hours. Tap **New phone** next to the person to make a new one.

### A phone set up with an encrypted link stopped reporting
The link was probably opened but **Import** was never tapped, so the phone still has an old key. Tap **New phone** and set it up again. Check that "🔒 Your location will be encrypted" shows on the page, and that the import completes.

### Someone jumps between two places on the map
They have a second location source, usually the Home Assistant app sharing its own location. On their phone, open the Home Assistant app → Settings → Companion app → Manage sensors, and turn off **Background location**, **Location zone** and **Single accurate location**. Or remove that tracker from their person under Settings → People.

### Someone shows "No signal" but their phone is fine
- **Parked:** Family Locator asks their Home Assistant app whether the phone is on. Without that app on their phone, it waits 12 hours before saying "No signal".
- **Android:** set OwnTracks battery use to **Unrestricted**.
- **iPhone:** don't swipe OwnTracks closed, keep Background App Refresh on, and avoid Low Power Mode.

### Updates are slow while driving
- **iPhone:** Location must be **Always** with **Precise** on.
- **Both:** tapping a person on the map puts their phone in live mode for 15 minutes.

### Trip lines look wrong
Trip lines follow roads using the free OSRM service. If it's busy, lines are drawn as recorded and fixed on the next load. Off-road stretches are always drawn as recorded.

### I don't get alerts or the crash check
The phone that should be notified needs the **Home Assistant app** signed in, and the alert must have that phone ticked under **Send to**. iPhone also needs **Critical Alerts** allowed for the crash check.

### Still stuck?
Open an [issue](https://github.com/sloncek/family-locator/issues) and include your Home Assistant version, the phone type, and any lines from **Settings → System → Logs** that mention `family_locator`. Please remove locations and links before posting.
