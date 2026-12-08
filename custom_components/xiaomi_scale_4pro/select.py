"""Select platform for Xiaomi Scale 4 Pro hardware controls (unit & work mode)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    MANUFACTURER,
    MODEL_ID,
    MODEL_NAME,
    UNIT_TO_CODE,
    WORK_MODE_TO_CODE,
)
from .coordinator import Scale4ProCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Xiaomi Scale 4 Pro select entities."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            Scale4ProUnitSelect(coordinator),
            Scale4ProWorkModeSelect(coordinator),
        ]
    )


class _Scale4ProBaseSelect(SelectEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Scale4ProCoordinator, key: str) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_{key}"
        suffix = coordinator.mac[-5:].replace(":", "")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.mac)},
            connections={(CONNECTION_BLUETOOTH, coordinator.mac)},
            manufacturer=MANUFACTURER,
            model=MODEL_ID,
            name=f"{MODEL_NAME} {suffix}",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class Scale4ProUnitSelect(_Scale4ProBaseSelect):
    """Display unit selector (kg / jin / lb)."""

    _attr_translation_key = "scale_unit"
    _attr_icon = "mdi:scale"
    _attr_options = list(UNIT_TO_CODE.keys())

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "scale_unit")

    @property
    def current_option(self) -> str:
        return self._coordinator.device_state.unit

    async def async_select_option(self, option: str) -> None:
        await self._coordinator.async_set_unit(option)


class Scale4ProWorkModeSelect(_Scale4ProBaseSelect):
    """Work mode selector (regular / baby / balance / visitor / pet_hold)."""

    _attr_translation_key = "work_mode"
    _attr_icon = "mdi:tune-variant"
    _attr_options = [k for k in WORK_MODE_TO_CODE if k != "once"]

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "work_mode")

    @property
    def current_option(self) -> str:
        return self._coordinator.device_state.work_mode

    async def async_select_option(self, option: str) -> None:
        await self._coordinator.async_set_work_mode(option)
