"""Multi-member hybrid Passive BLE + Active GATT coordinator for Xiaomi Scale 4 Pro."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
import logging
import secrets
import time
from typing import TYPE_CHECKING, Any

from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_register_callback,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .cloud_sync import CloudSyncMixin
from .const import (
    CONF_BINDKEY,
    CONF_BLE_TOKEN,
    CONF_ENABLE_GATT,
    CONF_MAC,
    CONF_PIN_ENABLED,
    CONF_PIN_HASH,
    CONF_PIN_SALT,
    DEFAULT_ENABLE_GATT,
    DOMAIN,
    FE95_SERVICE_UUID,
    PIN_TOKEN_TTL_SECONDS,
)
from .gatt.session import Scale4ProSession
from .gatt_runtime import GattRuntimeMixin
from .history import MemberHistoryManager
from .identifier import IdentificationResult, MemberProfile
from .members import build_members_from_entry
from .parser import Scale4ProParser
from .records import RecordOperationsMixin
from .routing import route_measurement
from .security import verify_pin_record
from .state import MemberState, ScaleDeviceState
from .texts import language_of
from .weigh_in import WeighInEventDeduper

if TYPE_CHECKING:
    from .cloud import CloudMember

_LOGGER = logging.getLogger(__name__)

# Passive fallback: if the trailing 250 kHz packet never arrives, still record the
# weigh-in after this much quiet time so a lost advertisement cannot swallow it.
PASSIVE_SETTLE_TIMEOUT_SECONDS = 6.0
# One physical weigh-in can arrive via passive BLE, GATT and offline replay; only
# the first route within this window may fire the Home Assistant event.
WEIGH_IN_EVENT_DEDUP_SECONDS = 20.0
STORAGE_VERSION = 1


def pick_coordinator(hass: Any, mac: str | None) -> Scale4ProCoordinator | None:
    """Return the coordinator for a MAC, or the first one when omitted.

    Shared by the service layer and the panel API; returns None when no
    coordinator matches (callers turn that into a localized error).
    """
    coordinators: dict[str, Scale4ProCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        return None
    if mac:
        norm = mac.strip().upper().replace("-", ":")
        for coord in coordinators.values():
            if coord.mac == norm:
                return coord
        return None
    return next(iter(coordinators.values()))


class Scale4ProCoordinator(RecordOperationsMixin, CloudSyncMixin, GattRuntimeMixin):
    """Manage passive BLE, active GATT, multi-member routing, history, and controls."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.mac: str = cfg[CONF_MAC].upper()
        self.members: list[MemberProfile] = build_members_from_entry(entry)
        self._members_by_id: dict[str, MemberProfile] = {
            m.member_id: m for m in self.members
        }

        ble_token_hex = str(cfg.get(CONF_BLE_TOKEN, "") or "").strip()
        self._ble_token: bytes | None = (
            bytes.fromhex(ble_token_hex) if len(ble_token_hex) == 24 else None
        )
        self._enable_gatt: bool = bool(
            cfg.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT) and self._ble_token
        )
        self._pin_enabled: bool = bool(cfg.get(CONF_PIN_ENABLED))
        self._pin_salt: str = str(cfg.get(CONF_PIN_SALT, "") or "")
        self._pin_hash: str = str(cfg.get(CONF_PIN_HASH, "") or "")
        self._panel_tokens: dict[str, float] = {}
        self._save_dirty: bool = False
        self._save_task: asyncio.Task[None] | None = None

        self._parser = Scale4ProParser(self.mac, cfg[CONF_BINDKEY])
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}_{self.mac.replace(':', '_').lower()}"
        )
        self.history = MemberHistoryManager()

        self.device_state = ScaleDeviceState(active_gatt_enabled=self._enable_gatt)
        self.member_states: dict[str, MemberState] = {
            m.member_id: MemberState() for m in self.members
        }
        self.guest_state = MemberState()

        self._listeners: list[Callable[[], None]] = []
        self._cancel_ble: Callable[[], None] | None = None
        self._gatt_task: asyncio.Task[None] | None = None
        self._active_session: Scale4ProSession | None = None
        self._pending_commands: dict[str, Any] = {}
        self._last_gatt_attempt: float = 0.0
        self._gatt_paused_until: float = 0.0
        self._gatt_failure_streak: int = 0
        self._gatt_watch_task: asyncio.Task[None] | None = None
        self._last_adv_seen: float = 0.0
        self._device_info_fetched: bool = False
        self._cached_cloud_members: list[CloudMember] = []
        self._stopped = False
        self._weigh_in_deduper = WeighInEventDeduper(WEIGH_IN_EVENT_DEDUP_SECONDS)
        self._passive_settle_task: asyncio.Task[None] | None = None
        self._passive_settle_deadline: float = 0.0
        self._defer_reload = False
        self._reload_pending = False

    async def async_load_history(self) -> None:
        """Load persisted member histories, logcat, and device settings from HA storage."""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self.history = MemberHistoryManager(
                initial_data=stored.get("history"),
                initial_logcat=stored.get("logcat"),
            )
            for mid, st in self.member_states.items():
                st.trends = self.history.get_trends(mid)

            dev_cfg = stored.get("device_settings")
            if isinstance(dev_cfg, dict):
                active_gatt = bool(
                    dev_cfg.get("active_gatt_enabled", self._enable_gatt)
                    and self._ble_token
                )
                self._enable_gatt = active_gatt
                self.device_state = replace(
                    self.device_state,
                    unit=str(dev_cfg.get("unit", self.device_state.unit)),
                    work_mode=str(dev_cfg.get("work_mode", self.device_state.work_mode)),
                    heart_rate_enabled=bool(
                        dev_cfg.get(
                            "heart_rate_enabled", self.device_state.heart_rate_enabled
                        )
                    ),
                    fast_reconnection=bool(
                        dev_cfg.get(
                            "fast_reconnection", self.device_state.fast_reconnection
                        )
                    ),
                    active_gatt_enabled=active_gatt,
                    battery_status=dev_cfg.get(
                        "battery_status", self.device_state.battery_status
                    ),
                    sw_version=dev_cfg.get("sw_version", self.device_state.sw_version),
                    serial_number=dev_cfg.get(
                        "serial_number", self.device_state.serial_number
                    ),
                    last_record_time=dev_cfg.get(
                        "last_record_time", self.device_state.last_record_time
                    ),
                    last_record_path=dev_cfg.get(
                        "last_record_path", self.device_state.last_record_path
                    ),
                    last_gatt_status=dev_cfg.get(
                        "last_gatt_status", self.device_state.last_gatt_status
                    ),
                )

    def _schedule_save(self) -> None:
        """Mark history dirty and coalesce writes into a single task.

        Mutations (routing, assignment batches, deletions) call this
        instead of saving directly, so a burst of changes results in one
        storage write of the final state instead of many racing writes.
        """
        self._save_dirty = True
        if self._save_task is None or self._save_task.done():
            self._save_task = self.hass.async_create_task(
                self._async_coalesced_save(),
                name=f"xiaomi_scale_4pro_save_{self.mac}",
            )

    async def _async_coalesced_save(self) -> None:
        """Write pending history once per dirty cycle."""
        while self._save_dirty and not self._stopped:
            self._save_dirty = False
            await self._async_save_history()

    async def _async_save_history(self) -> None:
        try:
            await self._store.async_save(
                {
                    "history": self.history.to_dict(),
                    "logcat": self.history.logcat_to_list(),
                    "device_settings": {
                        "unit": self.device_state.unit,
                        "work_mode": self.device_state.work_mode,
                        "heart_rate_enabled": self.device_state.heart_rate_enabled,
                        "fast_reconnection": self.device_state.fast_reconnection,
                        "active_gatt_enabled": self.device_state.active_gatt_enabled,
                        "battery_status": self.device_state.battery_status,
                        "sw_version": self.device_state.sw_version,
                        "serial_number": self.device_state.serial_number,
                        "last_record_time": self.device_state.last_record_time,
                        "last_record_path": self.device_state.last_record_path,
                        "last_gatt_status": self.device_state.last_gatt_status,
                    },
                }
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to persist scale history: %s", err)

    @property
    def language(self) -> str:
        """Normalized instance language for backend-generated user-visible texts."""
        return language_of(self.hass)

    @property
    def pin_enabled(self) -> bool:
        """Whether PIN gating for mutations is enabled in the entry options."""
        return self._pin_enabled and bool(self._pin_hash)

    def check_pin(self, pin: str | None) -> bool:
        """Return True when mutations may proceed for this PIN candidate."""
        if not self.pin_enabled:
            return True
        return verify_pin_record(pin, self._pin_salt, self._pin_hash)

    def issue_panel_token(self, pin: str | None) -> str | None:
        """Verify a PIN and issue a short-lived panel unlock token."""
        if not self.check_pin(pin):
            return None
        if not self.pin_enabled:
            return None
        now = time.monotonic()
        self._panel_tokens = {
            tok: exp for tok, exp in self._panel_tokens.items() if exp > now
        }
        token = secrets.token_hex(16)
        self._panel_tokens[token] = now + PIN_TOKEN_TTL_SECONDS
        return token

    def validate_panel_token(self, token: str | None) -> bool:
        """Return True when a panel unlock token is present and unexpired."""
        if not self.pin_enabled:
            return True
        if not token:
            return False
        expiry = self._panel_tokens.get(token)
        return expiry is not None and expiry > time.monotonic()

    def resolve_member(self, target: str) -> MemberProfile | None:
        """Find a configured member by member_id or case-insensitive name."""
        clean = target.strip().lower()
        for m in self.members:
            if m.member_id.lower() == clean or m.name.lower() == clean:
                return m
        return None

    @callback
    def async_start(self) -> None:
        """Start listening for BLE advertisements."""
        self._stopped = False
        self._cancel_ble = async_register_callback(
            self.hass,
            self._handle_ble_advertisement,
            BluetoothCallbackMatcher(address=self.mac, connectable=False),
            BluetoothScanningMode.ACTIVE,
        )
        _LOGGER.debug(
            "Registered BLE callback for %s (members=%d, active_gatt=%s)",
            self.mac,
            len(self.members),
            self._enable_gatt,
        )
        if self._gatt_watch_task is None or self._gatt_watch_task.done():
            self._gatt_watch_task = self.hass.async_create_task(
                self._async_gatt_watch(),
                name=f"xiaomi_scale_4pro_gatt_watch_{self.mac}",
            )

    @callback
    def async_stop(self) -> None:
        """Stop BLE callbacks and cancel any active GATT session."""
        self._stopped = True
        if self._save_task is not None and not self._save_task.done():
            self._save_task.cancel()
        self._weigh_in_deduper.reset()
        self._cancel_passive_settle()
        if self._cancel_ble is not None:
            self._cancel_ble()
            self._cancel_ble = None
        if self._gatt_task is not None and not self._gatt_task.done():
            self._gatt_task.cancel()
            self._gatt_task = None
        if self._gatt_watch_task is not None and not self._gatt_watch_task.done():
            self._gatt_watch_task.cancel()
            self._gatt_watch_task = None

    @property
    def defer_reload(self) -> bool:
        """Whether a config entry reload must wait for the current operation."""
        return self._defer_reload

    @callback
    def mark_reload_pending(self) -> None:
        """Remember that a reload was requested while it was deferred."""
        self._reload_pending = True

    @callback
    def _flush_deferred_reload(self) -> None:
        """Reload once the long-running operation that blocked it has finished."""
        if not self._reload_pending:
            return
        self._reload_pending = False
        _LOGGER.debug("Applying deferred config entry reload for %s", self.mac)
        self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    @callback
    def _reload_member_profiles(self) -> None:
        """Re-read member subentries after they were added/updated at runtime."""
        self.members = build_members_from_entry(self.entry)
        self._members_by_id = {m.member_id: m for m in self.members}
        for member in self.members:
            self.member_states.setdefault(member.member_id, MemberState())

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register an entity update callback."""
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _remove

    @callback
    def _notify_listeners(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _route_measurement(
        self,
        weight_kg: float,
        timestamp: int,
        profile_id: int | None = None,
        heart_rate: int | None = None,
        impedance_low: float | None = None,
        impedance_high: float | None = None,
        measure_status: int | None = None,
        data_status: int = 0,
        scale_body: dict[str, Any] | None = None,
        emit_event: bool = True,
        record_path: str | None = None,
    ) -> IdentificationResult:
        """Delegate to routing.route_measurement."""
        return route_measurement(self, weight_kg=weight_kg, timestamp=timestamp, profile_id=profile_id, heart_rate=heart_rate, impedance_low=impedance_low, impedance_high=impedance_high, measure_status=measure_status, data_status=data_status, scale_body=scale_body, emit_event=emit_event, record_path=record_path)

    @callback
    def _handle_ble_advertisement(
        self,
        service_info: BluetoothServiceInfoBleak,
        change: BluetoothChange,
    ) -> None:
        self._last_adv_seen = time.monotonic()
        if service_info.rssi is not None and service_info.rssi != self.device_state.rssi:
            self.device_state = replace(self.device_state, rssi=service_info.rssi)

        raw = service_info.service_data.get(FE95_SERVICE_UUID)
        if raw:
            measurement = self._parser.parse(raw, rssi=service_info.rssi)
            if measurement is not None:
                self.device_state = replace(
                    self.device_state,
                    rssi=measurement.rssi,
                    stabilized=measurement.stabilized,
                )
                if measurement.weight is not None:
                    if measurement.stabilized:
                        self._cancel_passive_settle()
                        self._route_passive_measurement(
                            weight_kg=measurement.weight,
                            timestamp=measurement.timestamp,
                            profile_id=measurement.profile_id,
                            heart_rate=measurement.heart_rate,
                            impedance_low=measurement.impedance_low,
                            impedance_high=measurement.impedance_high,
                        )
                    else:
                        self._schedule_passive_settle()
                self._notify_listeners()
            elif service_info.rssi is not None:
                self._notify_listeners()
        elif service_info.rssi is not None:
            self._notify_listeners()

        if self._enable_gatt and not self._stopped:
            self._maybe_start_gatt_session(service_info.device)

    @callback
    def _route_passive_measurement(
        self,
        *,
        weight_kg: float | None,
        timestamp: int | None,
        profile_id: int | None,
        heart_rate: int | None,
        impedance_low: float | None,
        impedance_high: float | None,
    ) -> None:
        """Route a passive-BLE weigh-in (event de-duplication happens centrally)."""
        if weight_kg is None:
            return
        self._route_measurement(
            weight_kg=weight_kg,
            timestamp=timestamp or int(time.time()),
            profile_id=profile_id,
            heart_rate=heart_rate,
            impedance_low=impedance_low,
            impedance_high=impedance_high,
            emit_event=True,
            record_path="passive",
        )

    @callback
    def _schedule_passive_settle(self) -> None:
        """Arm or renew the fallback timer for a missing trailing 250 kHz packet."""
        self._passive_settle_deadline = (
            time.monotonic() + PASSIVE_SETTLE_TIMEOUT_SECONDS
        )
        if self._passive_settle_task is None or self._passive_settle_task.done():
            self._passive_settle_task = self.hass.async_create_task(
                self._async_passive_settle_watch(),
                name=f"xiaomi_scale_4pro_passive_settle_{self.mac}",
            )

    @callback
    def _cancel_passive_settle(self) -> None:
        if self._passive_settle_task is not None and not self._passive_settle_task.done():
            self._passive_settle_task.cancel()
        self._passive_settle_task = None

    async def _async_passive_settle_watch(self) -> None:
        """Record the weigh-in with 50 kHz only when the 250 kHz packet never came."""
        loop = asyncio.get_running_loop()
        while not self._stopped:
            remaining = self._passive_settle_deadline - loop.time()
            if remaining > 0:
                await asyncio.sleep(remaining)
                continue
            state = self._parser.state
            if state.weight is None:
                return
            _LOGGER.info(
                "Passive weigh-in %.2f kg got no 250 kHz packet within %.0fs; "
                "routing with 50 kHz impedance only",
                state.weight,
                PASSIVE_SETTLE_TIMEOUT_SECONDS,
            )
            self.device_state = replace(self.device_state, stabilized=True)
            self._route_passive_measurement(
                weight_kg=state.weight,
                timestamp=state.timestamp,
                profile_id=state.profile_id,
                heart_rate=state.heart_rate,
                impedance_low=state.impedance_low,
                impedance_high=state.impedance_high,
            )
            self._notify_listeners()
            return

