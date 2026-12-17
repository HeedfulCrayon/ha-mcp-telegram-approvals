"""One-shot Telegram prompts for HA-MCP requests already held by the server."""

import json
import re
import secrets
from datetime import datetime
from time import monotonic, time


def timestamp(value):
    if isinstance(value, str) and "T" in value:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError
        return dt.timestamp()
    return float(value)


def unsafe(obj):
    if isinstance(obj, dict):
        return any(
            re.search(
                r"passw|secret|credential|token|api.?key|authorization|pin$|private.key|cookie|omitted",
                k,
                re.IGNORECASE,
            )
            or unsafe(v)
            for k, v in obj.items()
        )
    if isinstance(obj, list):
        return any(map(unsafe, obj))
    return isinstance(obj, str) and bool(
        re.search(
            r"omitted|truncated|https?://|bearer |!secret|-----BEGIN|[\u202a-\u202e\u2066-\u2069]",
            obj,
            re.IGNORECASE,
        )
    )


def code(value):
    return "`" + value.replace("\\", "\\\\").replace("`", "\\`") + "`"


def title(name):
    return (
        name.removeprefix("ha_")
        .removeprefix("config_")
        .replace("_", " ")
        .capitalize()
        .replace("Remove ", "Delete ")
        .replace("hacs", "HACS")
        .replace("todo", "to do")
        .replace("Delete area or floor", "Remove area or floor")
    )


def details(args, raw):
    if len(args) == 1 and next(iter(args)) in {
        "entity_id",
        "device_id",
        "area_id",
        "zone_id",
        "floor_id",
        "entry_id",
    }:
        field, value = next(iter(args.items()))
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]+", value):
            return "*" + field[:-3].capitalize() + "*  " + code(value)
    escaped = raw.replace("\\", "\\\\").replace("`", "\\`")
    return "*Arguments*\n```json\n" + escaped + "\n```"


class Gate:
    def __init__(self, owner, tools, timezone=None):
        self.timezone = timezone
        self.owner = owner
        self.tools = frozenset(tools)
        self.pending = {}
        self.seen = {}

    def prune(self):
        now = monotonic()
        self.seen = {k: v for k, v in self.seen.items() if v > now}
        expired = []
        for key, row in list(self.pending.items()):
            if row["until"] <= now or row["expires"] <= time():
                expired.append(self.pending.pop(key))
        return expired

    def prepare(self, event, *, demo=False):
        name = event.get("tool_name")
        token = event.get("token")
        if (
            (not demo and name not in self.tools)
            or not isinstance(token, str)
            or not token
            or token in self.seen
        ):
            return
        self.seen[token] = monotonic() + 86400
        args = event.get("args")
        try:
            created = timestamp(event.get("created_at"))
            expires = min(timestamp(event.get("expires_at")), created + 300)
            now = time()
            if not created - 5 <= now < expires or not expires > created:
                raise ValueError
            raw = json.dumps(args, ensure_ascii=True, allow_nan=False, indent=2)
            if (
                not isinstance(args, dict)
                or unsafe(args)
                or len(raw) > 2900
                or token in raw
            ):
                raise ValueError
        except (ValueError, TypeError, OverflowError):
            return None, {
                "parse_mode": "MarkdownV2",
                "text": (
                    "⚠️ *Review in Home Assistant*\n"
                    + code(name)
                    + "\n\nThe details or deadline could not be displayed safely\\."
                ),
            }
        key = secrets.token_hex(16)
        deadline = datetime.fromtimestamp(expires, self.timezone).astimezone(
            self.timezone
        )
        clock = deadline.strftime("%b %d • %I:%M:%S %p %Z")
        text = (
            f"*{title(name)}*\n\n{details(args, raw)}\n"
            f"*Tool*  {code(name)}\n*Expires*  {code(clock)}\n\n"
            "_Approve only if you requested this exact action\\._"
        )
        self.pending[key] = {
            "token": token,
            "expires": expires,
            "until": monotonic() + expires - now,
            "message": None,
            "name": name,
            "demo": demo,
        }
        buttons = [
            {"text": label, "callback_data": action + key}
            for label, action in [("✅ Approve once", "a"), ("❌ Deny", "d")]
        ]
        return key, {
            "parse_mode": "MarkdownV2",
            "text": text,
            "reply_markup": {"inline_keyboard": [buttons]},
        }

    def decide(self, query):
        data = query.get("data", "")
        sender = query.get("from", {})
        message = query.get("message", {})
        chat = message.get("chat", {})
        if (
            not isinstance(data, str)
            or not re.fullmatch("[ad][0-9a-f]{32}", data)
            or sender.get("id") != self.owner
            or sender.get("is_bot") is not False
            or chat.get("id") != self.owner
            or chat.get("type") != "private"
        ):
            return
        row = self.pending.get(data[1:])
        if (
            not row
            or not row["message"]
            or row["message"] != message.get("message_id")
            or row["until"] <= monotonic()
            or row["expires"] <= time()
        ):
            return
        del self.pending[data[1:]]
        return row, "approve" if data[0] == "a" else "deny"
