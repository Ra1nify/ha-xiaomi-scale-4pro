"""Diagnostics support: redacted state bundle for troubleshooting downloads."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .const import (
    CONF_BINDKEY,
    CONF_BLE_TOKEN,
    CONF_CLOUD_ENABLED,
    CONF_PIN_ENABLED,
    DOMAIN,
)


def _mask(value: Any) -> str | None:
    text = str(value or "")
    if len(text) <= 8:
        return None
    return f"{text[:4]}…{text[-4:]}"


async def async_get_config_entry_diagnostics(hass: Any, entry: Any) -> dict[str, Any]:
    """Return a redacted diagnostics bundle for this config entry."""
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return {"error": "not_loaded"}

    cfg = {**entry.data, **entry.options}
    device_state = asdict(coordinator.device_state)
    serial = device_state.pop("serial_number", None)
    device_state["serial_number_hint"] = _mask(serial)

    members: list[dict[str, Any]] = []
    for member in coordinator.members:
        try:
            records = len(coordinator.history.get_snapshots(member.member_id))
        except Exception:  # noqa: BLE001 - diagnostics must never fail
            records = None
        members.append(
            {
                "profile_id": member.profile_id,
                "height_cm": member.height,
                "sex": member.sex,
                "age": member.current_age,
                "records": records,
            }
        )

    logcat = coordinator.history.logcat
    return {
        "entry": {
            "mac_suffix": coordinator.mac[-5:] if coordinator.mac else None,
            "bindkey_hint": _mask(cfg.get(CONF_BINDKEY)),
            "ble_token_hint": _mask(cfg.get(CONF_BLE_TOKEN)),
            "pin_enabled": bool(cfg.get(CONF_PIN_ENABLED)),
            "cloud_enabled": bool(cfg.get(CONF_CLOUD_ENABLED)),
        },
        "device_state": device_state,
        "member_count": len(members),
        "members": members,
        "logcat_total": len(logcat),
        "guest_records": sum(1 for e in logcat if e.assigned_to == "guest"),
        "small_object_records": sum(
            1 for e in logcat if e.assigned_to == "small_object"
        ),
    }
