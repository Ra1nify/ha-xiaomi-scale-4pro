"""Button platform for Xiaomi Scale 4 Pro (temporary Bluetooth release for Mi Home)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CLOUD_SYNC_MERGE, DOMAIN, MANUFACTURER, MODEL_ID, MODEL_NAME
from .coordinator import Scale4ProCoordinator


def _main_device_info(mac: str) -> DeviceInfo:
    suffix = mac[-5:].replace(":", "")
    return DeviceInfo(
        identifiers={(DOMAIN, mac)},
        connections={(CONNECTION_BLUETOOTH, mac)},
        manufacturer=MANUFACTURER,
        model=MODEL_ID,
        name=f"{MODEL_NAME} {suffix}",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Xiaomi Scale 4 Pro button entities."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    buttons: list[ButtonEntity] = [Scale4ProReleaseBluetoothButton(coordinator)]
    if coordinator.get_cloud_credentials() is not None:
        buttons.append(Scale4ProCloudSyncButton(coordinator))
    async_add_entities(buttons)


class Scale4ProReleaseBluetoothButton(ButtonEntity):
    """Release GATT hold and pause active BLE connections for 5 minutes."""

    _attr_has_entity_name = True
    _attr_translation_key = "release_bluetooth"
    _attr_icon = "mdi:bluetooth-off"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_release_bluetooth"
        self._attr_device_info = _main_device_info(coordinator.mac)

    async def async_press(self) -> None:
        """Immediately disconnect GATT and yield BLE to Mi Home App for 5 minutes."""
        await self._coordinator.async_release_bluetooth(duration_seconds=300.0)


class Scale4ProCloudSyncButton(ButtonEntity):
    """Trigger immediate bi-directional Xiaomi Cloud sync (merge mode)."""

    _attr_has_entity_name = True
    _attr_translation_key = "cloud_sync"
    _attr_icon = "mdi:cloud-sync"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_cloud_sync"
        self._attr_device_info = _main_device_info(coordinator.mac)

    async def async_press(self) -> None:
        """Execute bi-directional cloud sync in merge mode."""
        try:
            await self._coordinator.async_cloud_sync(
                direction="both", write_mode=CLOUD_SYNC_MERGE
            )
        except Exception as err:
            raise HomeAssistantError(str(err)) from err
