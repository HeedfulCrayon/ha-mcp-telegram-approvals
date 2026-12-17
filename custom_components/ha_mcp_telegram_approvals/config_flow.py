"""Configure the private recipient, secret reference and notification filter."""

import re

import probatio as vol
from homeassistant.config_entries import ConfigFlow
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig

from .const import DOMAIN, NAME
from .credentials import ready


def parse_tools(raw):
    names = sorted(set(re.split(r"[,\s]+", raw.strip(" ,\r\n\t"))))
    if not all(re.fullmatch(r"ha_[a-z0-9_]{1,120}", name) for name in names):
        return []
    return names


class ApprovalFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        return await self._form(None, user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self._form(self._get_reconfigure_entry(), user_input)

    async def _form(self, entry, values):
        errors = {}
        defaults = {
            "token_key": "fleet_approvals_bot_token",
            "owner_id": "",
            "tools": "",
            "live": False,
        }
        if entry:
            defaults.update(
                token_key=entry.data["token_key"],
                owner_id=str(entry.data["owner_id"]),
                tools="\n".join(entry.options["tools"]),
                live=entry.options["live"],
            )
        if values is not None:
            owner = values["owner_id"].strip()
            key = values["token_key"].strip()
            tools = parse_tools(values["tools"])
            live = entry is not None and values.get("live") is True
            if not re.fullmatch("[1-9][0-9]{0,15}", owner):
                errors["owner_id"] = "invalid_owner"
            if not tools:
                errors["tools"] = "invalid_tools"
            if (
                not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,100}", key)
                or key == "ha_mcp_approval_pin"
            ):
                errors["token_key"] = "invalid_key"
            if not errors and not await self.hass.async_add_executor_job(
                ready, self.hass.config.config_dir, key, live
            ):
                errors["base"] = "missing_secret"
            if not errors:
                data = {"token_key": key, "owner_id": int(owner)}
                options = {"tools": tools, "live": live}
                if entry:
                    return self.async_update_reload_and_abort(
                        entry, data=data, options=options
                    )
                return self.async_create_entry(title=NAME, data=data, options=options)
            for field in ("owner_id", "tools", "token_key"):
                if field not in errors:
                    defaults[field] = values[field]
            defaults["live"] = False
        fields = {
            vol.Required("token_key", default=defaults["token_key"]): str,
            vol.Required("owner_id", default=defaults["owner_id"]): str,
            vol.Required("tools", default=defaults["tools"]): TextSelector(
                TextSelectorConfig(multiline=True)
            ),
        }
        if entry:
            fields[vol.Required("live", default=defaults["live"])] = bool
        return self.async_show_form(
            step_id="reconfigure" if entry else "user",
            data_schema=vol.Schema(fields),
            errors=errors,
        )
