"""The Xiaomi Body Composition Scale 4 Pro integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_MEMBER_NAME, CONF_MEMBERS, DOMAIN, SUBENTRY_TYPE_MEMBER
from .coordinator import Scale4ProCoordinator
from .panel_api import async_register_panel_api, schedule_panel_registration
from .services import (
    SERVICE_ASSIGN_RECORD,
    SERVICE_CLEAR_HISTORY,
    SERVICE_CLOUD_SYNC,
    SERVICE_DELETE_RECORD,
    SERVICE_GET_HISTORY,
    SERVICE_GET_LOGCAT,
    SERVICE_MERGE_MEMBERS,
    register_services,
)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
]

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

    register_services(hass)
    async_register_panel_api(hass)
    schedule_panel_registration(hass, entry)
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
            for svc in (
                SERVICE_ASSIGN_RECORD,
                SERVICE_GET_HISTORY,
                SERVICE_GET_LOGCAT,
                SERVICE_DELETE_RECORD,
                SERVICE_CLEAR_HISTORY,
                SERVICE_MERGE_MEMBERS,
                SERVICE_CLOUD_SYNC,
            ):
                if hass.services.has_service(DOMAIN, svc):
                    hass.services.async_remove(DOMAIN, svc)
    return unload_ok
