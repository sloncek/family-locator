"""Constants for Family Locator."""

DOMAIN = "family_locator"
STORAGE_KEY = "family_locator.members"
STORAGE_VERSION = 1
DB_DIR = "family_locator"
DB_FILE = "points.db"

SIGNAL_MEMBER_UPDATED = "family_locator_member_updated_{}"
SIGNAL_MEMBER_ADDED = "family_locator_member_added"

CONF_EXTERNAL_SERVICES = "external_location_services"

CONF_RETENTION_DAYS = "retention_days"
CONF_MOVE_SPEED_MPH = "move_speed_mph"
CONF_CRASH_CHECK = "crash_check"
CONF_SPEEDING_MPH = "speeding_mph"
CONF_PUBLIC_URL = "public_url"
DEFAULT_RETENTION_DAYS = 90
DEFAULT_MOVE_SPEED_MPH = 15
DEFAULT_CRASH_CHECK = True
DEFAULT_SPEEDING_MPH = 80

# Driving reports (driving.py). Fired once per speeding episode / hard brake / rapid launch.
EVENT_DRIVING = "family_locator_driving_event"
DRIVING_MPH = 15            # moving this fast in the last few minutes = driving
STATS_EVERY_SECONDS = 600   # recompute this week's driving totals at most this often

INVITE_HOURS = 24
STOP_MINUTES = 4            # below walking speed this long -> back to battery-saver
STALE_MINUTES = 35          # no report this long while moving -> "no signal"
BACKFILL_SECONDS = 300      # point delivered this late -> backfilled
WATCH_DEFAULT_MINUTES = 15
RECHECK_SECONDS = 30 * 60   # parked and quiet this long -> wake the phone's Home Assistant app
ANSWER_SECONDS = 5 * 60     # no answer within this -> "No signal" (or "Phone dead" if battery <= 5%)

MODE_SIGNIFICANT = 1
MODE_MOVE = 2

STATUS_LIVE = "live"
STATUS_ONLINE = "online"
STATUS_STATIONARY = "stationary"
STATUS_NO_SIGNAL = "no_signal"
STATUS_PHONE_DEAD = "phone_dead"
STATUS_LOCATION_OFF = "location_off"
STATUS_WAITING = "waiting_for_phone"

SOURCE_OWNTRACKS = "owntracks"  # otherwise a source is a device_tracker entity id
SOURCE_FINDMY = "findmy"  # Apple Find My, signed in by the person themselves
SILENT_SECONDS = 12 * 3600  # trackers we can't wake (Google Maps): this long without news -> "No signal"
