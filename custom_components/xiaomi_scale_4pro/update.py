"""Firmware update entity for the Xiaomi Body Composition Scale 4 Pro.

HA cannot query Xiaomi for a newer firmware build, so the latest version
mirrors the installed one (read over GATT); the entity exists so the
firmware is visible and changes surface in the Updates UI.
"""

from __future__ import annotations

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import Scale4ProCoordinator
from .entity_helpers import main_device_info
from .texts import firmware_label, firmware_update_suffix


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the firmware update entity."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([Scale4ProFirmwareUpdateEntity(coordinator)])


class Scale4ProFirmwareUpdateEntity(UpdateEntity):
    """Surface the scale firmware version as an update entity."""

    _attr_has_entity_name = True
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_firmware"
        self._attr_device_info = main_device_info(
            coordinator.mac, coordinator.language
        )
        self._attr_installed_version = coordinator.device_state.sw_version
        self._attr_latest_version = coordinator.device_state.sw_version
        self._attr_name = self._display_name()

    def _display_name(self) -> str:
        """Entity name carrying the version, e.g. 'Firmware 2.1.1_0052.0042'."""
        label = firmware_label(self._coordinator.language)
        version = self._attr_installed_version
        if not version:
            return label
        suffix = ""
        latest = self._attr_latest_version
        if latest and latest != version:
            suffix = firmware_update_suffix(self._coordinator.language)
        return f"{label} {version}{suffix}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        version = self._coordinator.device_state.sw_version
        if version != self._attr_installed_version:
            self._attr_installed_version = version
            self._attr_latest_version = version
            self._attr_name = self._display_name()
        self.async_write_ha_state()
