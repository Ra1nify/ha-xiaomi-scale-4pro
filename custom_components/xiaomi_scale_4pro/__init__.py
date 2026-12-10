"""The Xiaomi Body Composition Scale 4 Pro integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    CLOUD_SYNC_MERGE,
    CLOUD_SYNC_OVERWRITE,
    CONF_MEMBER_NAME,
    CONF_MEMBERS,
    DOMAIN,
    SUBENTRY_TYPE_MEMBER,
)
from .coordinator import Scale4ProCoordinator

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
]

SERVICE_ASSIGN_RECORD = "assign_record"
SERVICE_ASSIGN_SCHEMA = vol.Schema(
    {
        vol.Required("target"): str,
        vol.Optional("log_id"): vol.Coerce(int),
        vol.Optional("mac"): str,
    }
)

SERVICE_GET_HISTORY = "get_history"
SERVICE_GET_HISTORY_SCHEMA = vol.Schema(
    {
        vol.Required("member"): str,
        vol.Optional("start_time"): vol.Coerce(int),
        vol.Optional("end_time"): vol.Coerce(int),
        vol.Optional("index"): vol.Coerce(int),
        vol.Optional("limit", default=20): vol.Coerce(int),
        vol.Optional("mac"): str,
    }
)

SERVICE_CLOUD_SYNC = "cloud_sync"
SERVICE_CLOUD_SYNC_SCHEMA = vol.Schema(
    {
        vol.Optional("direction", default="both"): vol.In(["mi_to_ha", "ha_to_mi", "both"]),
        vol.Optional("write_mode", default=CLOUD_SYNC_MERGE): vol.In(
            [CLOUD_SYNC_MERGE, CLOUD_SYNC_OVERWRITE]
        ),
        vol.Optional("member"): str,
        vol.Optional("mac"): str,
    }
)


def _pick_coordinator(hass: HomeAssistant, mac: str | None) -> Scale4ProCoordinator:
    coordinators: dict[str, Scale4ProCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        raise HomeAssistantError("No Xiaomi Scale 4 Pro devices configured.")
    if mac:
        norm = mac.strip().upper().replace("-", ":")
        for coord in coordinators.values():
            if coord.mac == norm:
                return coord
        raise HomeAssistantError(f"Scale with MAC {mac} not found.")
    return next(iter(coordinators.values()))


def _register_services(hass: HomeAssistant) -> None:
    if not hass.services.has_service(DOMAIN, SERVICE_ASSIGN_RECORD):

        async def _handle_assign_record(call: ServiceCall) -> None:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            log_id: int | None = call.data.get("log_id")
            try:
                result = await chosen.async_assign_record(
                    target=call.data["target"], log_id=log_id
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            if result is None:
                raise HomeAssistantError(
                    f"Weigh-in log entry {log_id or '(latest)'} not found."
                )

        hass.services.async_register(
            DOMAIN,
            SERVICE_ASSIGN_RECORD,
            _handle_assign_record,
            schema=SERVICE_ASSIGN_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_HISTORY):

        async def _handle_get_history(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            try:
                return chosen.query_member_history(
                    member=call.data["member"],
                    start_time=call.data.get("start_time"),
                    end_time=call.data.get("end_time"),
                    index=call.data.get("index"),
                    limit=call.data.get("limit", 20),
                )
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_HISTORY,
            _handle_get_history,
            schema=SERVICE_GET_HISTORY_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CLOUD_SYNC):

        async def _handle_cloud_sync(call: ServiceCall) -> dict[str, Any]:
            chosen = _pick_coordinator(hass, call.data.get("mac"))
            try:
                return await chosen.async_cloud_sync(
                    direction=call.data.get("direction", "both"),
                    write_mode=call.data.get("write_mode", CLOUD_SYNC_MERGE),
                    member_target=call.data.get("member"),
                )
            except Exception as err:
                raise HomeAssistantError(str(err)) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_CLOUD_SYNC,
            _handle_cloud_sync,
            schema=SERVICE_CLOUD_SYNC_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )


async def _async_migrate_legacy_members_to_subentries(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """One-time migration of legacy options/data CONF_MEMBERS list to ConfigSubentries."""
    legacy_members = entry.options.get(CONF_MEMBERS) or entry.data.get(CONF_MEMBERS)
    if not isinstance(legacy_members, list) or not legacy_members:
        return
    if any(s.subentry_type == SUBENTRY_TYPE_MEMBER for s in entry.subentries.values()):
        return

    for idx, item in enumerate(legacy_members):
        if not isinstance(item, dict):
            continue
        name = str(item.get(CONF_MEMBER_NAME) or f"Member {idx + 1}")
        subentry = ConfigSubentry(
            data=dict(item),
            subentry_type=SUBENTRY_TYPE_MEMBER,
            title=name,
            unique_id=None,
        )
        hass.config_entries.async_add_subentry(entry, subentry)

    new_opts = dict(entry.options)
    new_opts.pop(CONF_MEMBERS, None)
    new_data = dict(entry.data)
    new_data.pop(CONF_MEMBERS, None)
    hass.config_entries.async_update_entry(entry, data=new_data, options=new_opts)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Xiaomi Body Composition Scale 4 Pro from a config entry."""
    await _async_migrate_legacy_members_to_subentries(hass, entry)

    coordinator = Scale4ProCoordinator(hass, entry)
    await coordinator.async_load_history()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # Keep main scale device + active member subentry devices; remove stale devices
    valid_device_ids = {(DOMAIN, coordinator.mac)} | {
        (DOMAIN, f"{coordinator.mac}_{m.member_id}") for m in coordinator.members
    }
    dev_reg = dr.async_get(hass)
    for dev in list(dr.async_entries_for_config_entry(dev_reg, entry.entry_id)):
        if not (dev.identifiers & valid_device_ids):
            dev_reg.async_remove_device(dev.id)

    # Clean up orphan entities belonging to removed household members
    valid_member_prefixes = {
        f"{coordinator.mac}_{m.member_id}_" for m in coordinator.members
    }
    static_unique_ids = {
        f"{coordinator.mac}_{k}"
        for k in (
            "live_weight",
            "measure_status",
            "last_person",
            "weigh_in_log",
            "guest_weight",
            "small_object_weight",
            "pet_weight",
            "baby_weight",
            "balance_duration",
            "battery_status",
            "offline_records_count",
            "signal_strength",
            "stabilized",
            "scale_unit",
            "work_mode",
            "heart_rate_switch",
            "fast_reconnection",
            "active_gatt",
            "release_bluetooth",
            "cloud_sync",
        )
    }
    ent_reg = er.async_get(hass)
    for ent in list(er.async_entries_for_config_entry(ent_reg, entry.entry_id)):
        uid = ent.unique_id
        if uid in static_unique_ids:
            continue
        if not any(uid.startswith(p) for p in valid_member_prefixes):
            ent_reg.async_remove(ent.entity_id)

    _register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options or members are updated."""
    coordinator: Scale4ProCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    if coordinator is not None and coordinator.defer_reload:
        # A long-running operation (e.g. cloud sync) owns the entry right now;
        # it reloads once it is done instead of being torn down halfway.
        coordinator.mark_reload_pending()
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: Scale4ProCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )
    if coordinator is not None:
        coordinator.async_stop()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            for svc in (SERVICE_ASSIGN_RECORD, SERVICE_GET_HISTORY, SERVICE_CLOUD_SYNC):
                if hass.services.has_service(DOMAIN, svc):
                    hass.services.async_remove(DOMAIN, svc)
    return unload_ok
