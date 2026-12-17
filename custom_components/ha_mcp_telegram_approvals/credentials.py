"""Resolve local secret references outside the event loop."""

import re
from pathlib import Path

from homeassistant.util.yaml import Secrets


def resolve(directory, key):
    try:
        root = Path(directory)
        value = Secrets(root).get(str(root / "configuration.yaml"), key)
        if isinstance(value, str) and value.strip():
            return str(value)
    except Exception:  # noqa: BLE001 - never expose parser input
        # YAML errors may contain lines of secrets. Never propagate them.
        return None
    return None


def bot_token(directory, key):
    value = resolve(directory, key)
    if value and re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{25,}", value):
        return value
    return None


def pin(directory):
    return resolve(directory, "ha_mcp_approval_pin")


def ready(directory, key, live):
    return bool(bot_token(directory, key) and (not live or pin(directory)))
