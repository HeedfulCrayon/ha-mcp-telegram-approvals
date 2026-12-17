"""Offline tests using real Home Assistant config entries and a simulated bot."""

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from homeassistant import config_entries, core, loader
from homeassistant.components.marketplace.repositories.integration import (
    _check_loadable_manifest,
)
from homeassistant.components.marketplace.utils.validate import (
    REPOSITORY_MANIFEST_VALUES,
)

from custom_components.ha_mcp_telegram_approvals.const import DEMO_TOOL, DOMAIN
from custom_components.ha_mcp_telegram_approvals.gate import Gate


def request():
    return {
        "token": "sample-request",
        "tool_name": DEMO_TOOL,
        "args": {"entity_id": "automation.example"},
        "created_at": time.time(),
        "expires_at": time.time() + 60,
    }


def callback(data):
    return {
        "id": "1",
        "from": {"id": 123, "is_bot": False},
        "message": {"message_id": 8, "chat": {"id": 123, "type": "private"}},
        "data": data,
    }


class Tests(unittest.TestCase):
    def test_marketplace(self):
        _check_loadable_manifest(Path("custom_components") / DOMAIN, DOMAIN)
        for k, v in json.loads(Path("hacs.json").read_text()).items():
            REPOSITORY_MANIFEST_VALUES[k](v)

    def test_buttons(self):
        for index, decision in enumerate(("approve", "deny")):
            gate = Gate(123, [DEMO_TOOL])
            key, payload = gate.prepare(request())
            self.assertNotIn("sample-request", str(payload))
            data = payload["reply_markup"]["inline_keyboard"][0][index]["callback_data"]
            gate.pending[key]["message"] = 8
            for field in ("from", "chat", "message"):
                q = callback(data)
                if field == "from":
                    q["from"]["id"] = 456
                if field == "chat":
                    q["message"]["chat"]["type"] = "group"
                if field == "message":
                    q["message"]["message_id"] = 9
                self.assertIsNone(gate.decide(q))
            self.assertEqual(gate.decide(callback(data))[1], decision)
            self.assertIsNone(gate.decide(callback(data)))

    def test_filter(self):
        self.assertIsNone(Gate(123, []).prepare(request()))
        for changes in (
            {"args": {"pin": "test"}},
            {"expires_at": 0},
            {"args": {"value": "omitted"}},
        ):
            self.assertIsNone(Gate(123, [DEMO_TOOL]).prepare(request() | changes)[0])
        gate = Gate(123, [DEMO_TOOL])
        key, _ = gate.prepare(request())
        gate.pending[key].update(message=8, until=0)
        self.assertIsNone(gate.decide(callback("a" + key)))


class FlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_config_and_reload(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        hass = core.HomeAssistant(tmp)
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await loader.async_get_custom_components(hass)
        await hass.config_entries.async_initialize()
        self.addAsyncCleanup(hass.async_stop)
        flow = hass.config_entries.flow
        step = await flow.async_init(DOMAIN, context={"source": "user"})
        values = {"token_key": "example_key", "tools": DEMO_TOOL, "owner_id": "123"}
        err = await flow.async_configure(step["flow_id"], values)
        self.assertEqual(err["errors"]["base"], "missing_secret")
        file = Path(tmp) / "secrets.yaml"
        bot = "12345:" + "x" * 40
        file.write_text(f"example_key: '{bot}'\n")
        session = self.enterContext(
            patch(f"custom_components.{DOMAIN}.async_get_clientsession")
        )

        calls = asyncio.Queue()
        updates = asyncio.Queue()

        class Response:
            status = 200

            def __init__(self, url, json, **kwargs):
                self.method = url.split("/")[-1]
                self.body = json

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def json(self):
                if self.method == "getUpdates":
                    return {"ok": True, "result": [await updates.get()]}
                calls.put_nowait((self.method, self.body))
                return {"ok": True, "result": {"message_id": 8}}

        session.return_value.post.side_effect = Response
        responses = []

        @core.callback
        def on_response(event):
            responses.append(dict(event.data))

        hass.bus.async_listen("ha_mcp_approval_response", on_response)

        async def simulate():
            hass.bus.async_fire("ha_mcp_approval_requested", request())
            method, body = await asyncio.wait_for(calls.get(), 2)
            self.assertEqual(method, "sendMessage")
            self.assertNotIn("012345", body["text"])
            button = body["reply_markup"]["inline_keyboard"][0][1]
            await updates.put(
                {"update_id": 1, "callback_query": callback(button["callback_data"])}
            )
            for method in ["answerCallbackQuery", "editMessageText"]:
                self.assertEqual((await asyncio.wait_for(calls.get(), 2))[0], method)

        result = await flow.async_configure(step["flow_id"], values)
        entry = result["result"]
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertFalse(entry.options["live"])
        await simulate()
        self.assertFalse(responses)
        step = await flow.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        err = await flow.async_configure(step["flow_id"], dict(**values, live=True))
        self.assertEqual(err["errors"]["base"], "missing_secret")
        file.write_text(f"example_key: '{bot}'\nha_mcp_approval_pin: '012345'\n")
        result = await flow.async_configure(step["flow_id"], dict(**values, live=True))
        await hass.async_block_till_done()
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(
            dict(entry.data), {"owner_id": 123, "token_key": "example_key"}
        )
        self.assertEqual(dict(entry.options), {"tools": [DEMO_TOOL], "live": True})
        await simulate()
        self.assertEqual(
            responses,
            [{"token": "sample-request", "decision": "deny", "pin": "012345"}],
        )
        await hass.config_entries.async_unload(entry.entry_id)
