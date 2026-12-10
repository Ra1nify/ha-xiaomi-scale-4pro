"""Active GATT runtime: session lifecycle, commands, event application.

Extracted from coordinator.py as a mixin; the coordinator class composes
it together with the record/cloud mixins and owns shared state.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import logging
import time
from typing import Any

from bleak import BleakClient
from bleak_retry_connector import establish_connection

from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr

from .const import (
    BATTERY_STATUS_MAP,
    CODE_TO_UNIT,
    CODE_TO_WORK_MODE,
    DOMAIN,
    EVENT_BABY_WEIGHT,
    EVENT_BALANCE_RESULT,
    EVENT_PET_WEIGHT,
    MEASURE_STATUS_MAP,
    UNIT_TO_CODE,
    WORK_MODE_TO_CODE,
)
from .gatt.auth import AuthError, BadTokenError
from .gatt.offline import StoredRecord, select_offline_cleanup_idxs
from .gatt.session import Scale4ProSession
from .weigh_in import MEASURE_STATUS_SMALL_OBJECT, advance_measure_stage

_LOGGER = logging.getLogger(__name__)

GATT_COOLDOWN_SECONDS = 15.0
GATT_FAILURE_BACKOFF_SECONDS = 60.0
GATT_IDLE_TIMEOUT_SECONDS = 15.0


class GattRuntimeMixin:
    """Owns the short-lived authenticated GATT session lifecycle."""

    async def async_set_unit(self, unit: str) -> None:
        """Set scale display unit (applied immediately if connected, else queued)."""
        if unit not in UNIT_TO_CODE:
            return
        self.device_state = replace(self.device_state, unit=unit)
        self._notify_listeners()
        self._schedule_save()
        code_val = UNIT_TO_CODE[unit]
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_unit(code_val)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_unit(%s) failed, queuing: %s", unit, err)
        self._pending_commands["unit"] = code_val
        _LOGGER.info("Queued GATT unit=%s (code=%d), attempting connect", unit, code_val)
        self._trigger_gatt_for_command()
    async def async_set_work_mode(self, mode: str) -> None:
        """Set scale work mode (applied immediately if connected, else queued)."""
        if mode not in WORK_MODE_TO_CODE:
            return
        self.device_state = replace(self.device_state, work_mode=mode)
        self._notify_listeners()
        self._schedule_save()
        code_val = WORK_MODE_TO_CODE[mode]
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_work_mode(code_val)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_work_mode(%s) failed, queuing: %s", mode, err)
        self._pending_commands["work_mode"] = code_val
        self._trigger_gatt_for_command()
    async def async_set_heart_rate_enabled(self, enabled: bool) -> None:
        """Toggle heart rate measurement (applied immediately if connected, else queued)."""
        self.device_state = replace(self.device_state, heart_rate_enabled=enabled)
        self._notify_listeners()
        self._schedule_save()
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_heart_rate_switch(enabled)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_heart_rate_switch failed, queuing: %s", err)
        self._pending_commands["heart_rate_sw"] = enabled
        self._trigger_gatt_for_command()
    async def async_set_fast_reconnection(self, enabled: bool) -> None:
        """Toggle scale fast reconnection / always-active BLE (siid=10, piid=5)."""
        self.device_state = replace(self.device_state, fast_reconnection=enabled)
        self._notify_listeners()
        self._schedule_save()
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_long_connection(enabled)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_long_connection failed, queuing: %s", err)
        self._pending_commands["fast_reconnection"] = enabled
        self._trigger_gatt_for_command()
    @callback
    def _trigger_gatt_for_command(self) -> None:
        """Start a GATT session immediately if reachable to deliver pending commands."""
        if not self._enable_gatt or not self._ble_token or self._stopped:
            return
        if self._gatt_task is not None and not self._gatt_task.done():
            return
        now = time.monotonic()
        if now < self._gatt_paused_until:
            return
        device = async_ble_device_from_address(self.hass, self.mac, connectable=True)
        if device is None:
            return
        self._last_gatt_attempt = now
        self._gatt_task = self.hass.async_create_task(
            self._async_run_gatt_session(device),
            name=f"xiaomi_scale_4pro_gatt_cmd_{self.mac}",
        )
    async def async_set_active_gatt(self, enabled: bool) -> None:
        """Enable or disable active GATT connections (disabling immediately releases BLE)."""
        self._enable_gatt = bool(enabled and self._ble_token)
        self.device_state = replace(
            self.device_state,
            active_gatt_enabled=self._enable_gatt,
            measure_status="passive_only" if not self._enable_gatt else self.device_state.measure_status,
        )
        if not self._enable_gatt:
            await self._async_disconnect_gatt()
        self._notify_listeners()
        self._schedule_save()
    async def async_release_bluetooth(self, duration_seconds: float = 300.0) -> None:
        """Immediately disconnect GATT and pause active connections for Mi Home App."""
        self._gatt_paused_until = time.monotonic() + duration_seconds
        await self._async_disconnect_gatt()
        self.device_state = replace(
            self.device_state, measure_status="released_for_mi_home"
        )
        self._notify_listeners()
    async def _async_disconnect_gatt(self) -> None:
        if self._gatt_task is not None and not self._gatt_task.done():
            self._gatt_task.cancel()
            try:
                await self._gatt_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._gatt_task = None
    async def _async_flush_pending_commands(self, session: Scale4ProSession) -> None:
        if not self._pending_commands:
            return
        pending = dict(self._pending_commands)
        for key, val in pending.items():
            try:
                if key == "unit":
                    await session.set_unit(int(val))
                elif key == "work_mode":
                    await session.set_work_mode(int(val))
                elif key == "heart_rate_sw":
                    await session.set_heart_rate_switch(bool(val))
                elif key == "fast_reconnection":
                    await session.set_long_connection(bool(val))
                if self._pending_commands.get(key) == val:
                    self._pending_commands.pop(key, None)
                _LOGGER.info("Applied queued GATT command %s=%s", key, val)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Queued GATT command %s=%s failed: %s", key, val, err)
    @callback
    def _maybe_start_gatt_session(self, ble_device: Any) -> None:
        if self._gatt_task is not None and not self._gatt_task.done():
            return
        now = time.monotonic()
        if now < self._gatt_paused_until:
            return
        if now - self._last_gatt_attempt < GATT_COOLDOWN_SECONDS:
            return
        self._last_gatt_attempt = now
        self._gatt_task = self.hass.async_create_task(
            self._async_run_gatt_session(ble_device),
            name=f"xiaomi_scale_4pro_gatt_{self.mac}",
        )
    async def _async_run_gatt_session(self, ble_device: Any) -> None:
        assert self._ble_token is not None
        device = (
            async_ble_device_from_address(self.hass, self.mac, connectable=True)
            or ble_device
        )
        if device is None:
            return

        session: Scale4ProSession | None = None

        def _on_disconnect(_client: BleakClient) -> None:
            if session is not None:
                session.mark_disconnected()

        client: BleakClient | None = None
        try:
            client = await establish_connection(
                BleakClient,
                device,
                self.mac,
                disconnected_callback=_on_disconnect,
                max_attempts=2,
            )
            session = Scale4ProSession(client, self._ble_token)
            await session.login()
            self._active_session = session
            _LOGGER.debug("GATT login succeeded for %s", self.mac)

            await self._async_flush_pending_commands(session)

            if not self._device_info_fetched:
                try:
                    sw_ver, sn = await session.read_device_info(timeout=3.0)
                    if sw_ver or sn:
                        self._device_info_fetched = True
                        self.device_state = replace(
                            self.device_state,
                            sw_version=sw_ver or self.device_state.sw_version,
                            serial_number=sn or self.device_state.serial_number,
                        )
                        dev_reg = dr.async_get(self.hass)
                        if dev_entry := dev_reg.async_get_device(
                            identifiers={(DOMAIN, self.mac)}
                        ):
                            dev_reg.async_update_device(
                                dev_entry.id,
                                sw_version=sw_ver,
                                serial_number=sn,
                            )
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_device_info skipped: %s", err)

            try:
                batt = await session.read_battery(timeout=3.0)
                if batt is not None and batt in BATTERY_STATUS_MAP:
                    self.device_state = replace(
                        self.device_state,
                        battery_status=BATTERY_STATUS_MAP[batt],
                    )
                    self._notify_listeners()
                    await self._async_save_history()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GATT read_battery skipped: %s", err)

            if "unit" not in self._pending_commands:
                try:
                    unit_code = await session.read_unit(timeout=2.5)
                    if unit_code is not None and (unit := CODE_TO_UNIT.get(unit_code)):
                        self.device_state = replace(self.device_state, unit=unit)
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_unit skipped: %s", err)

            if "work_mode" not in self._pending_commands:
                try:
                    mode_code = await session.read_work_mode(timeout=2.5)
                    if mode_code is not None and (
                        mode := CODE_TO_WORK_MODE.get(mode_code)
                    ):
                        self.device_state = replace(self.device_state, work_mode=mode)
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_work_mode skipped: %s", err)

            try:
                records = await session.request_offline_data(timeout=8.0)
                self._apply_offline_records(records)
                if cleanup_idxs := select_offline_cleanup_idxs(records):
                    try:
                        await session.reply_offline_idxs(cleanup_idxs, timeout=4.0)
                        self.device_state = replace(
                            self.device_state,
                            offline_records_count=max(0, len(records) - len(cleanup_idxs)),
                        )
                        self._notify_listeners()
                        await self._async_save_history()
                        _LOGGER.info(
                            "Offline storage reached %d records; pruned %d oldest entries: %s",
                            len(records),
                            len(cleanup_idxs),
                            cleanup_idxs,
                        )
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning("Offline cleanup reply_offline_idxs failed: %s", err)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GATT request_offline_data skipped: %s", err)

            while not self._stopped and not session.disconnected:
                event = await session.next_event(timeout=GATT_IDLE_TIMEOUT_SECONDS)
                if event is None:
                    break
                self._apply_gatt_event(event)
                # Short-lived session: release BLE promptly once weigh-in completes
                if event.type == "final":
                    await asyncio.sleep(0.5)
                    break
        except BadTokenError as err:
            _LOGGER.error("GATT login failed for %s: %s", self.mac, err)
            self._gatt_paused_until = time.monotonic() + GATT_FAILURE_BACKOFF_SECONDS
        except asyncio.CancelledError:
            # Cancellation is expected on reload/unload: clean up in `finally`
            # but never swallow it, or the surrounding task stays "alive".
            _LOGGER.debug("GATT session cancelled for %s", self.mac)
            raise
        except (AuthError, TimeoutError) as err:
            _LOGGER.debug("GATT session ended for %s: %s", self.mac, err)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GATT connection error for %s: %s", self.mac, err)
            # Polite backoff so we don't fight Mi Home App if it holds the scale
            self._gatt_paused_until = time.monotonic() + GATT_FAILURE_BACKOFF_SECONDS
        finally:
            self._active_session = None
            if client is not None and client.is_connected:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
    @callback
    def _apply_gatt_event(self, event: Any) -> None:
        if event.type == "live":
            status_code = event.measure_status
            status_str = (
                MEASURE_STATUS_MAP.get(status_code, self.device_state.measure_status)
                if status_code is not None
                else self.device_state.measure_status
            )
            # Monotonic stage progression: idle -> stage1_weight (0) ->
            # stage2_body_fat (1) -> stage3_heart_rate (2) -> completed.  An
            # out-of-order frame keeps the current stage but still updates the
            # live weight, otherwise a late GATT attach would freeze the sensor.
            cur_stage = self.device_state.measure_stage
            next_stage = advance_measure_stage(cur_stage, status_code)
            if status_code is not None and next_stage == cur_stage:
                _LOGGER.debug(
                    "MeasureStatus %s arrived out of order in stage %s; "
                    "live weight updated, stage unchanged",
                    status_code,
                    cur_stage,
                )
            self.device_state = replace(
                self.device_state,
                live_weight=(
                    event.weight_kg
                    if event.weight_kg is not None
                    else self.device_state.live_weight
                ),
                measure_status=status_str,
                measure_stage=next_stage,
            )
            if status_code == MEASURE_STATUS_SMALL_OBJECT and event.weight_kg is not None:
                self._route_measurement(
                    weight_kg=event.weight_kg,
                    timestamp=int(time.time()),
                    measure_status=MEASURE_STATUS_SMALL_OBJECT,
                    emit_event=True,
                )
            else:
                self._notify_listeners()
        elif event.type == "prop_changed":
            changed = False
            if (
                event.battery_status is not None
                and event.battery_status in BATTERY_STATUS_MAP
            ):
                self.device_state = replace(
                    self.device_state,
                    battery_status=BATTERY_STATUS_MAP[event.battery_status],
                )
                changed = True
            if event.unit_code is not None:
                unit = CODE_TO_UNIT.get(event.unit_code)
                if unit:
                    self.device_state = replace(self.device_state, unit=unit)
                    changed = True
            if event.work_mode_code is not None:
                mode = CODE_TO_WORK_MODE.get(event.work_mode_code)
                if mode:
                    self.device_state = replace(self.device_state, work_mode=mode)
                    changed = True
            if changed:
                self._notify_listeners()
        elif (
            event.type == "battery"
            and event.battery_status is not None
            and event.battery_status in BATTERY_STATUS_MAP
        ):
            self.device_state = replace(
                self.device_state,
                battery_status=BATTERY_STATUS_MAP[event.battery_status],
            )
            self._notify_listeners()
        elif event.type == "unit_status" and event.unit_code is not None:
            unit = CODE_TO_UNIT.get(event.unit_code)
            if unit:
                self.device_state = replace(self.device_state, unit=unit)
                self._notify_listeners()
        elif event.type == "pet_measure" and event.weight_kg is not None:
            self.device_state = replace(self.device_state, pet_weight=event.weight_kg)
            self.hass.bus.async_fire(
                EVENT_PET_WEIGHT, {"mac": self.mac, "weight": event.weight_kg}
            )
            self._notify_listeners()
        elif event.type == "baby_measure" and event.weight_kg is not None:
            self.device_state = replace(self.device_state, baby_weight=event.weight_kg)
            self.hass.bus.async_fire(
                EVENT_BABY_WEIGHT, {"mac": self.mac, "weight": event.weight_kg}
            )
            self._notify_listeners()
        elif event.type == "balance_measure" and event.duration_s is not None:
            self.device_state = replace(
                self.device_state, balance_duration=event.duration_s
            )
            self.hass.bus.async_fire(
                EVENT_BALANCE_RESULT,
                {"mac": self.mac, "duration_s": event.duration_s},
            )
            self._notify_listeners()
        elif event.type == "final" and event.weight_kg is not None:
            self.device_state = replace(
                self.device_state,
                live_weight=event.weight_kg,
                measure_status="locked",
                measure_stage="completed",
                stabilized=True,
            )
            self._route_measurement(
                weight_kg=event.weight_kg,
                timestamp=event.timestamp or int(time.time()),
                profile_id=event.profile_id,
                heart_rate=event.heart_rate,
                impedance_low=event.impedance_low_ohm,
                impedance_high=event.impedance_high_ohm,
                measure_status=1,
                data_status=event.data_status,
                scale_body=event.body,
                emit_event=True,
            )
    @callback
    def _apply_offline_records(self, records: list[StoredRecord]) -> None:
        self.device_state = replace(
            self.device_state, offline_records_count=len(records)
        )
        if not records:
            self._notify_listeners()
            return

        # Replay oldest-to-newest so history & trends stay chronologically accurate
        ordered = sorted(records, key=lambda r: (r.timestamp, r.index))
        for idx, rec in enumerate(ordered):
            is_last = idx == len(ordered) - 1
            self._route_measurement(
                weight_kg=rec.weight_kg,
                timestamp=rec.timestamp,
                profile_id=rec.profile_id,
                heart_rate=rec.heart_rate,
                impedance_low=rec.impedance_low_ohm,
                impedance_high=rec.impedance_high_ohm,
                data_status=rec.data_status,
                scale_body=rec.body,
                emit_event=is_last,
            )
