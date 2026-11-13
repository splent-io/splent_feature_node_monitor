"""
node_monitor feature configuration.

NODE_MONITOR_TOKEN
    The secret the agent on each machine sends (``Authorization: Bearer``)
    with its readings. Empty (the default) turns the telemetry endpoint off:
    it answers 503 and nothing is recorded.
NODE_MONITOR_STALE_SECONDS
    A machine whose last reading is older than this shows as offline.
    Default 30.
NODE_MONITOR_HISTORY_MINUTES
    How far back the readings are kept and drawn. Default 60.
NODE_MONITOR_POLL_SECONDS
    How often the open pages ask for fresh readings. Default 5.
"""

import os


def _int(name, default, lo, hi):
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default
    return min(max(value, lo), hi)


def inject_config(app):
    app.config.update(
        {
            "NODE_MONITOR_TOKEN": os.getenv("NODE_MONITOR_TOKEN", "").strip(),
            "NODE_MONITOR_STALE_SECONDS": _int(
                "NODE_MONITOR_STALE_SECONDS", 30, 5, 3600
            ),
            "NODE_MONITOR_HISTORY_MINUTES": _int(
                "NODE_MONITOR_HISTORY_MINUTES", 60, 5, 1440
            ),
            "NODE_MONITOR_POLL_SECONDS": _int("NODE_MONITOR_POLL_SECONDS", 5, 2, 300),
        }
    )
