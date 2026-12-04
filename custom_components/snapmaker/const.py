"""Constants for the Snapmaker 2.0 integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "snapmaker"
LOGGER = logging.getLogger(__package__)

DEFAULT_PORT: Final = 8080
DEFAULT_NAME: Final = "Snapmaker 2.0"
MANUFACTURER: Final = "Snapmaker"

CONF_KEEP_ALIVE: Final = "keep_alive"
# Whether the user wants Home Assistant connected; set by the connection switch.
CONF_CONNECTION: Final = "connection"

DEFAULT_SCAN_INTERVAL: Final = 10  # seconds
MIN_SCAN_INTERVAL: Final = 2
MAX_SCAN_INTERVAL: Final = 300
DEFAULT_KEEP_ALIVE: Final = True

# The printer drops a session after ~5 s without requests, so the keep-alive
# loop pings it more often than that (Luban uses 2 s as well).
KEEP_ALIVE_INTERVAL: Final = timedelta(seconds=2)
# How long the keep-alive loop waits before retrying an unreachable printer.
KEEP_ALIVE_RETRY: Final = timedelta(seconds=30)

# How long a value set by a command wins over the printer still reporting the
# old one; the enclosure reports a change only a few seconds later.
OPTIMISTIC_HOLD: Final = timedelta(seconds=10)

# How long the config flow waits for the user to accept on the touchscreen.
AUTHORIZATION_TIMEOUT: Final = 120  # seconds
AUTHORIZATION_POLL: Final = 2  # seconds

# Job states reported in `status`, lowercased.
STATE_IDLE: Final = "idle"
STATE_RUNNING: Final = "running"
STATE_PAUSING: Final = "pausing"
STATE_PAUSED: Final = "paused"
STATE_UNKNOWN: Final = "unknown"

JOB_STATES: Final = [
    "idle",
    "starting",
    "running",
    "pausing",
    "paused",
    "stopping",
    "stopped",
    "finishing",
    "completed",
    STATE_UNKNOWN,
]
ACTIVE_JOB_STATES: Final = {"starting", STATE_RUNNING, STATE_PAUSING, STATE_PAUSED}

TOOLHEAD_EXTRUDER: Final = "extruder"
TOOLHEAD_DUAL_EXTRUDER: Final = "dual_extruder"
TOOLHEAD_LASER: Final = "laser"
TOOLHEAD_CNC: Final = "cnc"
TOOLHEAD_UNKNOWN: Final = "unknown"
TOOLHEADS: Final = [
    TOOLHEAD_EXTRUDER,
    TOOLHEAD_DUAL_EXTRUDER,
    TOOLHEAD_LASER,
    TOOLHEAD_CNC,
    TOOLHEAD_UNKNOWN,
]

# Step used by the Z offset buttons, in mm (Luban offers 0.05, 0.1 and 0.2).
Z_OFFSET_STEP: Final = 0.05
