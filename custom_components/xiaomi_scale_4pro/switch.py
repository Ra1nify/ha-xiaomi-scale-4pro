"""Switch platform for Xiaomi Scale 4 Pro (heart rate, fast reconnection, active GATT)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MANUFACTURER, MODEL_ID, MODEL_NAME
from .coordinator import Scale4ProCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Xiaomi Scale 4 Pro switch entities."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            Scale4ProHeartRateSwitch(coordinator),
            Scale4ProFastReconnectionSwitch(coordinator),
            Scale4ProActiveGattSwitch(coordinator),
        ]
    )


class _Scale4ProBaseSwitch(SwitchEntity):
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


class Scale4ProHeartRateSwitch(_Scale4ProBaseSwitch):
    """Toggle Stage 3 heart rate measurement on the scale (siid=2, piid=2)."""

    _attr_translation_key = "heart_rate_switch"
    _attr_icon = "mdi:heart-pulse"

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "heart_rate_switch")

    @property
    def is_on(self) -> bool:
        return self._coordinator.device_state.heart_rate_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_heart_rate_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_heart_rate_enabled(False)


class Scale4ProFastReconnectionSwitch(_Scale4ProBaseSwitch):
    """Toggle scale fast reconnection / always-active BLE (siid=10, piid=5)."""

    _attr_translation_key = "fast_reconnection"
    _attr_icon = "mdi:bluetooth-connect"

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "fast_reconnection")

    @property
    def is_on(self) -> bool:
        return self._coordinator.device_state.fast_reconnection

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_fast_reconnection(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_fast_reconnection(False)


class Scale4ProActiveGattSwitch(_Scale4ProBaseSwitch):
    """Toggle active GATT hold in HA (turn off to yield BLE to Mi Home App)."""

    _attr_translation_key = "active_gatt"
    _attr_icon = "mdi:bluetooth-settings"

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "active_gatt")

    @property
    def is_on(self) -> bool:
        return self._coordinator.device_state.active_gatt_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_active_gatt(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._coordinator.async_set_active_gatt(False)
