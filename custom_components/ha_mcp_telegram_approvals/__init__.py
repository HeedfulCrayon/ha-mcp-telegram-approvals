"""Dedicated Telegram transport for held HA-MCP approvals."""

import asyncio
import logging
import secrets
import time
from zoneinfo import ZoneInfo

from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DEMO_TOOL
from .credentials import bot_token, pin
from .gate import Gate, code

LOG = logging.getLogger(__name__)


async def async_setup_entry(hass, entry):
    cfg = entry.data
    tools = entry.options["tools"]
    live = entry.options.get("live", False)
    directory = hass.config.config_dir
    token = await hass.async_add_executor_job(bot_token, directory, cfg["token_key"])
    if not token or (live and not await hass.async_add_executor_job(pin, directory)):
        raise ConfigEntryNotReady("Check the local Telegram and approval secrets.")
    owner = cfg["owner_id"]
    gate = Gate(
        owner, tools, await hass.async_add_executor_job(ZoneInfo, hass.config.time_zone)
    )
    session = async_get_clientsession(hass)

    async def api(method, **params):
        url = "https://api.telegram.org/bot" + token + "/" + method
        async with session.post(
            url, json=params, allow_redirects=False, timeout=35
        ) as response:
            if response.status != 200:
                raise RuntimeError
            reply = await response.json()
            if not reply.get("ok"):
                raise RuntimeError
            return reply["result"]

    async def prompt(data, demo=False):
        try:
            item = gate.prepare(data, demo=demo)
            if not item:
                return
            key, payload = item
            if demo or not live:
                payload["text"] = (
                    "🧪 *TEST ONLY*  ·  No decision will be sent\n\n" + payload["text"]
                )
            result = await api(
                "sendMessage",
                chat_id=owner,
                protect_content=True,
                link_preview_options={"is_disabled": True},
                **payload,
            )
            if key in gate.pending:
                gate.pending[key].update(message=result["message_id"], demo=demo)
        except Exception:  # noqa: BLE001 - avoid exposing bot URLs in tracebacks
            LOG.warning(
                "Telegram prompt unavailable. Review pending requests in HA-MCP."
            )

    async def close(row, text):
        if row["message"]:
            try:
                await api(
                    "editMessageText",
                    chat_id=owner,
                    message_id=row["message"],
                    parse_mode="MarkdownV2",
                    text=f"*{text}*\n{code(row['name'])}",
                    reply_markup={"inline_keyboard": []},
                )
            except Exception:  # noqa: BLE001 - avoid exposing bot URLs in tracebacks
                LOG.warning("Could not refresh Telegram approval message.")

    async def handle(update):
        msg = update.get("message", {})
        if (
            msg.get("chat", {}).get("id") == owner
            and msg["chat"].get("type") == "private"
            and msg.get("from", {}).get("id") == owner
            and msg.get("from", {}).get("is_bot") is False
            and 0 <= time.time() - msg.get("date", 0) <= 60
        ):
            cmd = msg.get("text", "")
            if cmd in ("/start", "/status"):
                mode = "🟢 Live" if live else "🧪 TEST ONLY"
                await api(
                    "sendMessage",
                    chat_id=owner,
                    parse_mode="MarkdownV2",
                    text=f"*HA\\-MCP Telegram Approvals*\n{mode}  ·  {len(tools)} tools configured\n\n"
                    "Send /test to simulate a request\\.",
                )
            elif cmd == "/test":
                await prompt(
                    {
                        "token": secrets.token_hex(24),
                        "tool_name": DEMO_TOOL,
                        "args": {"entity_id": "automation.example_only"},
                        "created_at": time.time(),
                        "expires_at": time.time() + 60,
                    },
                    True,
                )
        q = update.get("callback_query")
        if not q:
            return
        result = gate.decide(q)
        notice = "Unavailable or expired. Check HA-MCP."
        if result:
            row, decision = result
            if live and not row["demo"]:
                secret = await hass.async_add_executor_job(pin, directory)
                if (
                    not secret
                    or row["expires"] <= time.time()
                    or row["until"] <= time.monotonic()
                ):
                    notice = "No decision sent · Check Home Assistant"
                else:
                    hass.bus.async_fire(
                        "ha_mcp_approval_response",
                        {"token": row["token"], "decision": decision, "pin": secret},
                    )
                    notice = (
                        "✅ Approval sent"
                        if decision == "approve"
                        else "❌ Denial sent"
                    )
                del secret
            else:
                notice = (
                    "✅ Test approved" if decision == "approve" else "❌ Test denied"
                ) + " · No decision sent"
        try:
            await api("answerCallbackQuery", callback_query_id=q["id"], text=notice)
        finally:
            if result:
                await close(row, notice)

    async def poll():
        offset = None
        while True:
            try:
                for row in gate.prune():
                    await close(row, "⏳ Telegram request expired")
                updates = await api(
                    "getUpdates",
                    offset=offset,
                    timeout=10,
                    allowed_updates=["message", "callback_query"],
                )
                for update in updates:
                    offset = update["update_id"] + 1
                    await handle(update)
            except Exception:  # noqa: BLE001 - avoid exposing bot URLs in tracebacks
                LOG.warning(
                    "Telegram unavailable. Check HA-MCP pending requests and bot configuration."
                )
                await asyncio.sleep(10)

    async def requested(event):
        await prompt(event.data)

    entry.async_on_unload(hass.bus.async_listen("ha_mcp_approval_requested", requested))
    entry.async_create_background_task(hass, poll(), "HA-MCP Telegram approvals")


async def async_unload_entry(hass, entry):
    return None
