"""Single-device sensor platform for Xiaomi Body Composition Scale 4 Pro."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfMass,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import BATTERY_STATUS_MAP, DOMAIN, MEASURE_STATUS_MAP
from .coordinator import MemberState, Scale4ProCoordinator, ScaleDeviceState
from .gatt.offline import SCALE_BODY_TYPES
from .identifier import MemberProfile
from .entity_helpers import main_device_info, member_device_info
from .texts import weigh_in_log_value

INT_KEYS = {
    "heart_rate",
    "metabolic_age",
    "signal_strength",
    "body_score",
    "offline_records_count",
}
STR_KEYS = {
    "body_type",
    "measure_status",
    "last_person",
    "battery_status",
    "weigh_in_log",
    "trend_direction",
    "summary",
    "last_gatt_status",
    "last_record_path",
}

BATTERY_OPTIONS = tuple(BATTERY_STATUS_MAP.values())
RECORD_PATH_OPTIONS = ("passive", "gatt", "offline")
GATT_STATUS_OPTIONS = (
    "ok",
    "login_failed",
    "auth_failed",
    "timeout",
    "connection_error",
)

# Secondary metrics stay available but are disabled by default (diagnostic
# category) so a fresh install does not flood the recorder/logbook with
# dozens of rarely viewed entities.  Core entities stay enabled.
MEMBER_DEFAULT_DISABLED_KEYS = {
    "impedance_low",
    "impedance_high",
    "muscle_mass",
    "water",
    "bone_mass",
    "bmr",
    "visceral_fat",
    "protein",
    "lean_body_mass",
    "ideal_weight",
    "metabolic_age",
    "body_score",
    "body_type",
    "weight_change",
    "body_fat_change",
    "weight_7d_avg",
    "weight_30d_change",
    "trend_direction",
    "weight_control",
    "fat_control",
    "muscle_control",
}
DEVICE_DEFAULT_DISABLED_KEYS = {
    "small_object_weight",
    "pet_weight",
    "baby_weight",
    "balance_duration",
}
# The coordinator also drives measure_status to these non-measurement states
# (active GATT disabled / Bluetooth released for Mi Home).
MEASURE_OPTIONS = (
    *MEASURE_STATUS_MAP.values(),
    "passive_only",
    "released_for_mi_home",
)


@dataclass(frozen=True, kw_only=True)
class DeviceSensorDescription(SensorEntityDescription):
    """Describe a main-scale hardware sensor."""

    value_fn: Callable[[ScaleDeviceState], float | int | str | None]


@dataclass(frozen=True, kw_only=True)
class MemberSensorDescription(SensorEntityDescription):
    """Describe a per-member sensor attached to the member's ConfigSubentry device."""

    value_fn: Callable[[MemberState], float | int | str | datetime | None]


DEVICE_SENSORS: tuple[DeviceSensorDescription, ...] = (
    DeviceSensorDescription(
        key="live_weight",
        translation_key="live_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.live_weight,
    ),
    DeviceSensorDescription(
        key="measure_status",
        translation_key="measure_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(MEASURE_OPTIONS),
        icon="mdi:scale-bathroom",
        value_fn=lambda s: (
            s.measure_status if s.measure_status in MEASURE_OPTIONS else None
        ),
    ),
    DeviceSensorDescription(
        key="last_person",
        translation_key="last_person",
        icon="mdi:account-clock",
        value_fn=lambda s: s.last_person,
    ),
    DeviceSensorDescription(
        key="small_object_weight",
        translation_key="small_object_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        icon="mdi:package-variant-closed",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.small_object_weight,
    ),
    DeviceSensorDescription(
        key="pet_weight",
        translation_key="pet_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        icon="mdi:paw",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.pet_weight,
    ),
    DeviceSensorDescription(
        key="baby_weight",
        translation_key="baby_weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        icon="mdi:baby-face-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.baby_weight,
    ),
    DeviceSensorDescription(
        key="balance_duration",
        translation_key="balance_duration",
        icon="mdi:timer-outline",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.balance_duration,
    ),
    DeviceSensorDescription(
        key="battery_status",
        translation_key="battery_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(BATTERY_OPTIONS),
        icon="mdi:battery",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: (
            s.battery_status if s.battery_status in BATTERY_OPTIONS else None
        ),
    ),
    DeviceSensorDescription(
        key="offline_records_count",
        translation_key="offline_records_count",
        icon="mdi:database-clock",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.offline_records_count,
    ),
    DeviceSensorDescription(
        key="signal_strength",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.rssi,
    ),
    DeviceSensorDescription(
        key="last_record_time",
        translation_key="last_record_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: (
            datetime.fromtimestamp(s.last_record_time, tz=timezone.utc)
            if s.last_record_time
            else None
        ),
    ),
    DeviceSensorDescription(
        key="last_record_path",
        translation_key="last_record_path",
        device_class=SensorDeviceClass.ENUM,
        options=list(RECORD_PATH_OPTIONS),
        icon="mdi:bluetooth-connect",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: (
            s.last_record_path if s.last_record_path in RECORD_PATH_OPTIONS else None
        ),
    ),
    DeviceSensorDescription(
        key="last_gatt_status",
        translation_key="last_gatt_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(GATT_STATUS_OPTIONS),
        icon="mdi:bluetooth-sync",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: (
            s.last_gatt_status if s.last_gatt_status in GATT_STATUS_OPTIONS else None
        ),
    ),
)

MEMBER_SENSORS: tuple[MemberSensorDescription, ...] = (
    MemberSensorDescription(
        key="weight",
        translation_key="weight",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.weight,
    ),
    MemberSensorDescription(
        key="heart_rate",
        translation_key="heart_rate",
        icon="mdi:heart-pulse",
        native_unit_of_measurement="bpm",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.heart_rate,
    ),
    MemberSensorDescription(
        key="impedance_low",
        translation_key="impedance_low",
        icon="mdi:omega",
        native_unit_of_measurement="Ω",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.impedance_low,
    ),
    MemberSensorDescription(
        key="impedance_high",
        translation_key="impedance_high",
        icon="mdi:omega",
        native_unit_of_measurement="Ω",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.impedance_high,
    ),
    MemberSensorDescription(
        key="bmi",
        translation_key="bmi",
        icon="mdi:human-male-height",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.bmi if s.metrics else None,
    ),
    MemberSensorDescription(
        key="body_fat",
        translation_key="body_fat",
        icon="mdi:percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.body_fat if s.metrics else None,
    ),
    MemberSensorDescription(
        key="muscle_mass",
        translation_key="muscle_mass",
        icon="mdi:arm-flex",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.muscle_mass if s.metrics else None,
    ),
    MemberSensorDescription(
        key="water",
        translation_key="water",
        icon="mdi:water-percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.water if s.metrics else None,
    ),
    MemberSensorDescription(
        key="bone_mass",
        translation_key="bone_mass",
        icon="mdi:bone",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.bone_mass if s.metrics else None,
    ),
    MemberSensorDescription(
        key="bmr",
        translation_key="bmr",
        icon="mdi:fire",
        native_unit_of_measurement="kcal",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.bmr if s.metrics else None,
    ),
    MemberSensorDescription(
        key="visceral_fat",
        translation_key="visceral_fat",
        icon="mdi:stomach",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.visceral_fat if s.metrics else None,
    ),
    MemberSensorDescription(
        key="protein",
        translation_key="protein",
        icon="mdi:food-steak",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.protein if s.metrics else None,
    ),
    MemberSensorDescription(
        key="lean_body_mass",
        translation_key="lean_body_mass",
        icon="mdi:human",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.lean_body_mass if s.metrics else None,
    ),
    MemberSensorDescription(
        key="ideal_weight",
        translation_key="ideal_weight",
        icon="mdi:scale-balance",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.ideal_weight if s.metrics else None,
    ),
    MemberSensorDescription(
        key="metabolic_age",
        translation_key="metabolic_age",
        icon="mdi:calendar-account",
        native_unit_of_measurement="years",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.metrics.metabolic_age if s.metrics else None,
    ),
    MemberSensorDescription(
        key="body_score",
        translation_key="body_score",
        icon="mdi:star-circle",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.body_score,
    ),
    MemberSensorDescription(
        key="body_type",
        translation_key="body_type",
        device_class=SensorDeviceClass.ENUM,
        options=list(SCALE_BODY_TYPES.values()),
        icon="mdi:account-check",
        value_fn=lambda s: s.body_type,
    ),
    MemberSensorDescription(
        key="weight_change",
        translation_key="weight_change",
        icon="mdi:trending-up",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.trends.weight_change,
    ),
    MemberSensorDescription(
        key="body_fat_change",
        translation_key="body_fat_change",
        icon="mdi:chart-line-variant",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.trends.body_fat_change,
    ),
    MemberSensorDescription(
        key="weight_7d_avg",
        translation_key="weight_7d_avg",
        icon="mdi:chart-bell-curve",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.trends.weight_7d_avg,
    ),
    MemberSensorDescription(
        key="weight_30d_change",
        translation_key="weight_30d_change",
        icon="mdi:calendar-range",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.trends.weight_30d_change,
    ),
    MemberSensorDescription(
        key="trend_direction",
        translation_key="trend_direction",
        device_class=SensorDeviceClass.ENUM,
        options=["up", "down", "stable"],
        icon="mdi:compass-outline",
        value_fn=lambda s: s.trends.trend_direction,
    ),
    MemberSensorDescription(
        key="weight_control",
        translation_key="weight_control",
        icon="mdi:target",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.weight_control,
    ),
    MemberSensorDescription(
        key="fat_control",
        translation_key="fat_control",
        icon="mdi:target",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.fat_control,
    ),
    MemberSensorDescription(
        key="muscle_control",
        translation_key="muscle_control",
        icon="mdi:target",
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.muscle_control,
    ),
    MemberSensorDescription(
        key="last_weigh_in",
        translation_key="last_weigh_in",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-check-outline",
        value_fn=lambda s: (
            datetime.fromtimestamp(s.timestamp, tz=timezone.utc)
            if s.timestamp
            else None
        ),
    ),
    MemberSensorDescription(
        key="summary",
        translation_key="summary",
        icon="mdi:text-box-outline",
        value_fn=lambda s: s.summary_text,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up scale hardware sensors and per-member ConfigSubentry sensors."""
    coordinator: Scale4ProCoordinator = hass.data[DOMAIN][entry.entry_id]
    device_entities: list[SensorEntity] = [
        Scale4ProDeviceSensor(coordinator, desc) for desc in DEVICE_SENSORS
    ]
    device_entities.append(Scale4ProLogcatSensor(coordinator))
    device_entities.append(Scale4ProGuestWeightSensor(coordinator))
    async_add_entities(device_entities)

    for member in coordinator.members:
        member_entities = [
            Scale4ProMemberSensor(coordinator, member, desc)
            for desc in MEMBER_SENSORS
        ]
        async_add_entities(member_entities, config_subentry_id=member.member_id)


class _RestoreScaleSensor(RestoreEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator: Scale4ProCoordinator, key: str) -> None:
        self._coordinator = coordinator
        self._key = key
        self._attr_native_value: float | int | str | None = None
        self._attr_device_info = main_device_info(
            coordinator.mac, coordinator.language
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state and last_state.state not in ("unknown", "unavailable", ""):
            if self._key in ("last_weigh_in", "last_record_time"):
                try:
                    self._attr_native_value = datetime.fromisoformat(last_state.state)
                except ValueError:
                    pass
            elif self._key in STR_KEYS:
                self._attr_native_value = last_state.state
            else:
                try:
                    val = float(last_state.state)
                    self._attr_native_value = (
                        int(val) if val.is_integer() and self._key in INT_KEYS else val
                    )
                except ValueError:
                    pass

        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        raise NotImplementedError


class Scale4ProDeviceSensor(_RestoreScaleSensor):
    """Hardware-level sensor on the scale device."""

    entity_description: DeviceSensorDescription

    def __init__(
        self, coordinator: Scale4ProCoordinator, description: DeviceSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.mac}_{description.key}"
        if description.key in DEVICE_DEFAULT_DISABLED_KEYS:
            self._attr_enabled_default = False
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "last_person":
            return {
                "method": self._coordinator.device_state.last_match_method,
                "ambiguous": self._coordinator.device_state.last_ambiguous,
            }
        if self.entity_description.key == "measure_status":
            return {"stage": self._coordinator.device_state.measure_stage}
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        new_val = self.entity_description.value_fn(self._coordinator.device_state)
        if new_val is not None:
            self._attr_native_value = new_val
            self.async_write_ha_state()


class Scale4ProLogcatSensor(SensorEntity):
    """Global weigh-in logcat sensor exposing recent weigh-ins for manual assignment."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "weigh_in_log"
    _attr_icon = "mdi:clipboard-text-clock"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.mac}_weigh_in_log"
        self._attr_device_info = main_device_info(
            coordinator.mac, coordinator.language
        )

    @property
    def native_value(self) -> str:
        latest = self._coordinator.history.get_log_entry()
        return weigh_in_log_value(self._coordinator.language, latest)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._coordinator.history.get_log_entry()
        return {
            "total_logged": len(self._coordinator.history.logcat),
            "members": [
                {"id": m.member_id, "name": m.name, "profile_id": m.profile_id}
                for m in self._coordinator.members
            ],
            "latest": asdict(latest) if latest is not None else None,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class Scale4ProGuestWeightSensor(_RestoreScaleSensor):
    """Compact diagnostic sensor on the main device holding latest Guest weigh-in."""

    _attr_translation_key = "guest_weight"
    _attr_device_class = SensorDeviceClass.WEIGHT
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:account-question"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: Scale4ProCoordinator) -> None:
        super().__init__(coordinator, "guest_weight")
        self._attr_unique_id = f"{coordinator.mac}_guest_weight"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        gs = self._coordinator.guest_state
        if gs.weight is None:
            return None
        return {
            "heart_rate": gs.heart_rate,
            "impedance_low": gs.impedance_low,
            "impedance_high": gs.impedance_high,
            "timestamp": gs.timestamp,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._coordinator.guest_state.weight is not None:
            self._attr_native_value = self._coordinator.guest_state.weight
            self.async_write_ha_state()


class Scale4ProMemberSensor(_RestoreScaleSensor):
    """Per-member sensor attached to the member's ConfigSubentry device."""

    entity_description: MemberSensorDescription

    def __init__(
        self,
        coordinator: Scale4ProCoordinator,
        member: MemberProfile,
        description: MemberSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self._member = member
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.mac}_{member.member_id}_{description.key}"
        if description.key in MEMBER_DEFAULT_DISABLED_KEYS:
            self._attr_enabled_default = False
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = member_device_info(
            coordinator.mac, member, coordinator.language
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        state = self._coordinator.member_states.get(self._member.member_id)
        if state is None:
            return None
        if self.entity_description.key == "body_fat":
            return {"source": state.metrics_source, "member": self._member.name}
        if self.entity_description.key == "weight":
            return {
                "member": self._member.name,
                "total_records": state.trends.total_records,
            }
        if self.entity_description.key == "summary":
            return {
                "member": self._member.name,
                "weight": state.weight,
                "body_fat": state.metrics.body_fat if state.metrics else None,
                "heart_rate": state.heart_rate,
                "weight_change": state.trends.weight_change,
                "weight_7d_avg": state.trends.weight_7d_avg,
                "weight_30d_change": state.trends.weight_30d_change,
                "trend_direction": state.trends.trend_direction,
                "timestamp": state.timestamp,
            }
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        state = self._coordinator.member_states.get(self._member.member_id)
        if state is None:
            return
        new_val = self.entity_description.value_fn(state)
        if new_val is not None:
            self._attr_native_value = new_val
            self.async_write_ha_state()
