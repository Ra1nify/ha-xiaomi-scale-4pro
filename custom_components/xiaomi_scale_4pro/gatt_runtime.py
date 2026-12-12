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

from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_discovered_service_info,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)

from .const import (
    CODE_TO_UNIT,
    CODE_TO_WORK_MODE,
    battery_status_name,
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
    async def _async_gatt_watch(self) -> None:
        """Periodically retry GATT sessions from the discovered-device list.

        HA's bluetooth stack does not re-dispatch identical advertisements
        to callbacks, so a scale that keeps re-advertising the same wakeup
        frame may never re-trigger _maybe_start_gatt_session.  The watch
        loop polls the connectable discovered list instead and starts a
        session when the scale is currently visible, at most once a minute
        and never while a session or failure backoff is active.
        """
        while not self._stopped:
            try:
                await self._async_gatt_watch_tick()
            except Exception as err:  # noqa: BLE001 - watch must keep running
                _LOGGER.debug("GATT watch tick failed: %s", err)
            await asyncio.sleep(20)

    async def _async_gatt_watch_tick(self) -> None:
        """One watch pass: start a session if the scale is currently visible."""
        if self._stopped or not self._enable_gatt or not self._ble_token:
            return
        if self._gatt_task is not None and not self._gatt_task.done():
            return
        now = time.monotonic()
        if now < self._gatt_paused_until:
            return
        if now - self._last_gatt_attempt < 60:
            return
        infos = async_discovered_service_info(self.hass, connectable=True)
        match = next(
            (info for info in infos if info.address.upper() == self.mac), None
        )
        if match is None:
            return
        self._maybe_start_gatt_session(match.device)

    def _login_issue_id(self) -> str:
        return f"gatt_login_failed_{self.entry.entry_id}"

    def _create_login_issue(self) -> None:
        """Surface repeated credential failures as a repairs issue."""
        try:
            async_create_issue(
                self.hass,
                DOMAIN,
                self._login_issue_id(),
                breaks_in_ha_version="2027.8.0",
                config_entry_id=self.entry.entry_id,
                is_fixable=True,
                severity=IssueSeverity.WARNING,
                translation_key="gatt_login_failed",
                translation_placeholders={"mac": self.mac},
                data={"entry_id": self.entry.entry_id},
            )
        except Exception:  # noqa: BLE001 - issue registry must not break BLE
            _LOGGER.debug("Failed to create GATT login issue", exc_info=True)

    def _delete_login_issue(self) -> None:
        try:
            async_delete_issue(self.hass, DOMAIN, self._login_issue_id())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Failed to clear GATT login issue", exc_info=True)

    def _set_gatt_status(self, status: str) -> None:
        """Record the last GATT outcome; track credential-failure streaks."""
        if status in ("login_failed", "auth_failed"):
            self._gatt_failure_streak = (
                getattr(self, "_gatt_failure_streak", 0) + 1
            )
        elif status == "ok" and getattr(self, "_gatt_failure_streak", 0):
            self._gatt_failure_streak = 0
            self._delete_login_issue()
        if self.device_state.last_gatt_status != status:
            self.device_state = replace(self.device_state, last_gatt_status=status)
            self._notify_listeners()
            self._schedule_save()
        if (
            status in ("login_failed", "auth_failed")
            and getattr(self, "_gatt_failure_streak", 0) >= 3
        ):
            self._create_login_issue()

    def _drain_pending_events(self, session: Scale4ProSession) -> bool:
        """Apply events queued in the session while busy; True if a final arrived."""
        pending = list(session._pending)
        session._pending.clear()
        received_final = False
        for event in pending:
            self._apply_gatt_event(event)
            if event.type == "final":
                received_final = True
        return received_final

    async def _async_event_loop(
        self, session: Scale4ProSession, timeout: float
    ) -> bool:
        """Process live/final events until idle timeout; True if a final arrived."""
        received_final = False
        while not self._stopped and not session.disconnected:
            event = await session.next_event(timeout=timeout)
            if event is None:
                break
            self._apply_gatt_event(event)
            # Short-lived session: release BLE promptly once weigh-in completes
            if event.type == "final":
                received_final = True
                await asyncio.sleep(0.5)
                break
        return received_final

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
        login_ok = False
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
            self._set_gatt_status("ok")
            login_ok = True
            _LOGGER.debug("GATT login succeeded for %s", self.mac)

            await self._async_flush_pending_commands(session)

            # Listen first: a weigh-in that triggered this connection can
            # complete while we would otherwise be busy with slow state
            # reads below, and its final frame must not be discarded.
            received_final = self._drain_pending_events(session)
            if not received_final and not session.disconnected:
                received_final = await self._async_event_loop(
                    session, GATT_IDLE_TIMEOUT_SECONDS
                )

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
                mapped_batt = battery_status_name(batt)
                _LOGGER.debug("GATT battery raw=%s mapped=%s", batt, mapped_batt)
                if mapped_batt is not None:
                    self.device_state = replace(
                        self.device_state,
                        battery_status=mapped_batt,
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

            # Events that arrived during the slow reads above are queued in
            # the session pending list; apply them even if the scale has
            # already disconnected, then listen briefly for a final frame.
            received_final = self._drain_pending_events(session) or received_final
            if not received_final and not session.disconnected:
                await self._async_event_loop(session, GATT_IDLE_TIMEOUT_SECONDS)
        except BadTokenError as err:
            _LOGGER.error("GATT login failed for %s: %s", self.mac, err)
            self._set_gatt_status("login_failed")
            self._gatt_paused_until = time.monotonic() + GATT_FAILURE_BACKOFF_SECONDS
        except asyncio.CancelledError:
            # Cancellation is expected on reload/unload: clean up in `finally`
            # but never swallow it, or the surrounding task stays "alive".
            _LOGGER.debug("GATT session cancelled for %s", self.mac)
            raise
        except TimeoutError as err:
            _LOGGER.debug("GATT session ended for %s: %s", self.mac, err)
            # Pre-login timeouts usually mean the scale is asleep/unreachable,
            # not a broken session; do not overwrite the last good status.
            if login_ok:
                self._set_gatt_status("timeout")
        except AuthError as err:
            _LOGGER.debug("GATT session ended for %s: %s", self.mac, err)
            self._set_gatt_status("auth_failed")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GATT connection error for %s: %s", self.mac, err)
            if login_ok:
                self._set_gatt_status("connection_error")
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
                    record_path="gatt",
                )
            else:
                self._notify_listeners()
        elif event.type == "prop_changed":
            changed = False
            mapped_batt = battery_status_name(event.battery_status)
            if mapped_batt is not None:
                self.device_state = replace(
                    self.device_state,
                    battery_status=mapped_batt,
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
        elif event.type == "battery" and (
            mapped_batt := battery_status_name(event.battery_status)
        ) is not None:
            self.device_state = replace(
                self.device_state,
                battery_status=mapped_batt,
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
                record_path="gatt",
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
                record_path="offline",
            )
