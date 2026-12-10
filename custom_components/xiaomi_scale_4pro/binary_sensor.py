"""Binary sensor platform for Xiaomi Body Composition Scale 4 Pro."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Scale4ProCoordinator
from .entity_helpers import main_device_info

STABILIZED_DESCRIPTION = BinarySensorEntityDescription(
    key="stabilized",
    translation_key="stabilized",
    icon="mdi:check-circle-outline",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Xiaomi Scale 4 Pro binary sensors."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([Scale4ProStabilizedSensor(coordinator)])


class Scale4ProStabilizedSensor(BinarySensorEntity):
    """Indicates whether the scale has completed a stabilized measurement."""

    entity_description = STABILIZED_DESCRIPTION
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_stabilized"
        self._attr_is_on = coordinator.device_state.stabilized
        self._attr_device_info = main_device_info(
            coordinator.mac, coordinator.language
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to coordinator updates."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_is_on = self._coordinator.device_state.stabilized
        self.async_write_ha_state()
