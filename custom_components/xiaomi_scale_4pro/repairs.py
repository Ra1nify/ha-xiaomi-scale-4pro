"""Repairs flow for repeated GATT login failures.

After the user refreshes the BLE credentials under Configure, submitting
this flow clears the failure streak/backoff and the repairs issue.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.data_entry_flow import FlowResult

from .const import DOMAIN


async def async_create_fix_flow(
    hass: Any, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Create the fix flow for a GATT-login-failed issue."""
    return Scale4ProRepairsFlow(data or {})


class Scale4ProRepairsFlow(RepairsFlow):
    """Guide the user through refreshing credentials, then clear the issue."""

    def __init__(self, data: dict[str, Any]) -> None:
        self._fix_data = data

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show the fix form; on submit, reset the failure streak."""
        if user_input is not None:
            coordinator = self.hass.data.get(DOMAIN, {}).get(
                self._fix_data.get("entry_id")
            )
            if coordinator is not None:
                coordinator._delete_login_issue()
                coordinator._set_gatt_status("ok")
                coordinator._gatt_paused_until = 0.0
                coordinator._schedule_save()
            return self.async_create_entry(title="", data={})
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Optional("retry_now", default=True): bool}),
        )
