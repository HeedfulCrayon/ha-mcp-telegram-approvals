# HA-MCP Telegram Approvals

![Integration icon](custom_components/ha_mcp_telegram_approvals/brand/icon.png)

Review pending HA-MCP tool requests from a dedicated, private Telegram bot. Approve once or deny from the original message. The integration starts in test mode and targets Home Assistant Core 2026.12.0 or newer.

**Keep your HA-MCP Tool Security Policies enabled.** This integration responds to requests that HA-MCP already holds. Adding a tool name here only filters notifications. It cannot require approval for a tool or an equivalent action through another tool.

## Security before live use

The approval PIN stays in the root `secrets.yaml` file until needed. There is no PIN field in the setup flow. The bot token also comes from that file. Neither credential is saved in the integration's config entry.

**The Home Assistant event bus can expose the PIN.** In live mode HA-MCP requires it in the `ha_mcp_approval_response` event. Event listeners, automation traces and debug logs can expose event data. An agent that can edit automations may be able to capture the PIN and approve its own requests. Protect configuration files and backups. Restrict event access, automation and script authoring, policy administration and developer tools. If those controls are insufficient, leave live mode off, disable event approvals in HA-MCP and decide in its authenticated pending view. See the [HA-MCP event approval limitations](https://github.com/homeassistant-ai/ha-mcp/blob/v9.5.0/docs/FAQ.md#approving-or-denying-from-a-notification-instead-of-the-settings-tab).

Telegram receives the tool name and request arguments even in test mode. A filter suppresses some sensitive, incomplete and oversized arguments. It cannot recognize every secret. Only select tools whose arguments you are comfortable sending to Telegram. Approve only requests you initiated and can verify. The integration trusts the Home Assistant event bus for request details.

## Install

1. Create a dedicated bot using [BotFather](https://t.me/BotFather), disable group joining and start a private chat. Use only one poller for that token. Do not also register it with another Telegram integration or webhook.
2. Put the credentials in Home Assistant's root `secrets.yaml`. Reuse existing keys without duplicating them. Quote the PIN to keep leading zeros. Test mode requires only the token.

   ```yaml
   fleet_approvals_bot_token: "REPLACE_WITH_YOUR_BOT_TOKEN"
   ha_mcp_approval_pin: "REPLACE_WITH_YOUR_EXISTING_HA_MCP_PIN"
   ```

3. Under **Settings → Marketplace → Add from link**, add `https://github.com/HeedfulCrayon/ha-mcp-telegram-approvals` as an integration. Install it and restart Home Assistant if prompted. See the [Marketplace instructions](https://www.home-assistant.io/integrations/marketplace/).
4. Open **Settings → Devices & services → Add integration → HA-MCP Telegram Approvals**. Enter the bot token's secret key name, your numeric Telegram user ID and the exact HA-MCP tool names to forward, one per line. For example, enter `ha_config_remove_automation` only if that tool is already protected. Never paste a credential into this form. Setup validates the local token format. Test delivery in Telegram.
5. Send `/status` and check the tool count. Run `/test` twice to try both buttons. The simulation expires after 60 seconds and never sends an approval event. A real held request in test mode still needs a decision in HA-MCP.

## Migrate from Fleet Approvals

Back up your configuration and finish pending requests. Remove the old `fleet_approvals:` configuration or move its package outside the included directory. Keep both secrets and the existing HA-MCP policies. Restart Home Assistant to stop the previous bot poller before adding the new config entry. The new integration uses a separate folder. The old files can remain inactive for rollback. To revert, disable the new entry before restoring the old package and restarting.

## Live decisions

Use the integration entry's **Reconfigure** menu to edit the recipient or tools and to enable live decisions. Only enable this after reviewing the security section. HA-MCP must have event approvals enabled and the same PIN configured. Validate denial on a disposable target, then check expiry and an approved change independently. Keep your existing fallback until verified.

Buttons work for the configured private user and original message only. The local deadline is the earlier of the event expiry and five minutes from creation. Missing deadlines or unsafe details require review in HA-MCP. Reloading or restarting invalidates old buttons. A sent decision does not confirm execution. The server can keep requests pending after the Telegram deadline or a client timeout. Check pending requests before retrying. If Telegram is offline, use HA-MCP directly.

## Development

Run `python -m unittest -v test_approvals` in an isolated environment with Home Assistant Core 2026.12.2 installed. Tests use temporary configuration and simulated Telegram traffic. Keep private data out of issues and logs.
