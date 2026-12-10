"""Coordinator tests for the passive settle fallback and the weigh-in stage machine.

The coordinator normally only exists inside Home Assistant.  These tests run the
real coordinator code against the minimal stubs in ``ha_stubs`` - no mocks of the
units under test.
"""

from __future__ import annotations

import asyncio
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESCCM

import ha_stubs
from conftest import load_module

MAC = "24:64:77:AA:BB:CC"
MAC_LE = bytes.fromhex(MAC.replace(":", ""))[::-1]
BINDKEY_HEX = "00112233445566778899aabbccddeeff"
BINDKEY = bytes.fromhex(BINDKEY_HEX)
FE95 = "0000fe95-0000-1000-8000-00805f9b34fb"
TS = 1796648668


class _Entry:
    entry_id = "test_entry_id"
    unique_id = MAC

    def __init__(self) -> None:
        self.data = {"mac": MAC, "bindkey": BINDKEY_HEX, "ble_token": ""}
        self.options: dict = {}
        self.subentries: dict = {}


def _coordinator():
    ha_stubs.install()
    coordinator_mod = load_module("coordinator")
    entry = _Entry()
    hass = ha_stubs.FakeHass()
    return coordinator_mod.Scale4ProCoordinator(hass, entry), hass, coordinator_mod


# --------------------------------------------------------------------------- #
# Passive BLE helpers
# --------------------------------------------------------------------------- #
def _encrypted_6e16(
    cnt: int, profile_id: int, mass_10: int, hr_bpm: int, imp_10: int, ts: int
) -> bytes:
    hr_raw = (hr_bpm - 50) if hr_bpm else 0
    packed = (mass_10 & 0x7FF) | ((hr_raw & 0x7F) << 11) | ((imp_10 & 0x3FFF) << 18)
    plain = struct.pack("<HBBII", 0x6E16, 9, profile_id, packed, ts)
    ext_cnt = b"\x00\x00\x00"
    nonce = MAC_LE + struct.pack("<HB", 0x8C98, cnt) + ext_cnt
    sealed = AESCCM(BINDKEY, tag_length=4).encrypt(nonce, plain, b"\x11")
    return (
        struct.pack("<HHB", 0x5948, 0x8C98, cnt) + sealed[:-4] + ext_cnt + sealed[-4:]
    )


class _ServiceInfo:
    def __init__(self, raw: bytes, rssi: int = -60) -> None:
        self.service_data = {FE95: raw}
        self.rssi = rssi
        self.device = None


async def _settle_now(coordinator) -> None:
    """Run the settle watch as if the 6 s quiet window had already elapsed."""
    coordinator._passive_settle_deadline = 0.0
    coordinator._cancel_passive_settle()
    await coordinator._async_passive_settle_watch()


# --------------------------------------------------------------------------- #
# Passive path
# --------------------------------------------------------------------------- #
def test_passive_weigh_in_routes_once_across_both_packets():
    async def scenario():
        coordinator, hass, mod = _coordinator()

        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(10, 0, 705, 78, 5123, TS)), None
        )
        # Measuring: nothing routed yet, but the settle fallback is armed.
        assert coordinator.history.get_log_entry() is None
        assert coordinator._passive_settle_task is not None
        assert coordinator.device_state.stabilized is False

        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(11, 0, 0, 0, 4502, TS)), None
        )
        entry = coordinator.history.get_log_entry()
        assert entry is not None
        assert entry.weight == 70.5
        assert entry.impedance_low == 512.3
        assert entry.impedance_high == 450.2
        assert coordinator.device_state.stabilized is True
        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN]
        await hass.async_drain()

    asyncio.run(scenario())


def test_passive_settle_fallback_routes_without_the_250khz_packet():
    async def scenario():
        coordinator, hass, mod = _coordinator()
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(20, 0, 705, 78, 5123, TS)), None
        )
        await _settle_now(coordinator)
        await asyncio.sleep(0)

        entry = coordinator.history.get_log_entry()
        assert entry is not None
        assert entry.weight == 70.5
        assert entry.impedance_low == 512.3
        assert entry.impedance_high is None
        assert coordinator.device_state.stabilized is True
        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN]
        await hass.async_drain()

    asyncio.run(scenario())


def test_late_250khz_packet_after_fallback_is_not_reported_twice():
    async def scenario():
        coordinator, hass, mod = _coordinator()
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(30, 0, 705, 78, 5123, TS)), None
        )
        await _settle_now(coordinator)
        # The real trailing packet now shows up late.
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(31, 0, 0, 0, 4502, TS)), None
        )
        await asyncio.sleep(0)

        assert len(coordinator.history.logcat) == 1
        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN]
        # The late packet still refines the stored record.
        assert coordinator.history.get_log_entry().impedance_high == 450.2
        await hass.async_drain()

    asyncio.run(scenario())


def test_gatt_and_passive_report_the_same_weigh_in_once():
    """One physical weigh-in = exactly one event, whatever path reports it first."""

    async def scenario():
        coordinator, hass, mod = _coordinator()
        session_mod = load_module("gatt.session")

        # GATT finishes first, with 0.01 kg precision.
        coordinator._apply_gatt_event(
            session_mod.ScaleGattEvent(
                type="final",
                weight_kg=70.54,
                profile_id=0,
                timestamp=TS,
                heart_rate=78,
                impedance_low_ohm=512.3,
                impedance_high_ohm=450.2,
                data_status=0,
                body={},
            )
        )
        # The passive packets of the very same weigh-in arrive right after.
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(50, 0, 705, 78, 5123, TS)), None
        )
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(51, 0, 0, 0, 4502, TS)), None
        )
        await asyncio.sleep(0)

        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN]
        assert len(coordinator.history.logcat) == 1
        assert coordinator.history.logcat[0].weight == 70.5
        await hass.async_drain()

    asyncio.run(scenario())


def test_two_people_within_fifteen_seconds_keep_separate_events_and_records():
    async def scenario():
        coordinator, hass, mod = _coordinator()

        for cnt, (weight_10, ts) in enumerate(((705, TS), (552, TS + 8)), start=60):
            coordinator._handle_ble_advertisement(
                _ServiceInfo(_encrypted_6e16(cnt, 0, weight_10, 78, 5123, ts)), None
            )
            coordinator._handle_ble_advertisement(
                _ServiceInfo(_encrypted_6e16(cnt + 1, 0, 0, 0, 4502, ts)), None
            )
        await asyncio.sleep(0)

        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN, mod.EVENT_WEIGH_IN]
        assert [e.weight for e in coordinator.history.logcat] == [70.5, 55.2]
        await hass.async_drain()

    asyncio.run(scenario())


def test_settle_timer_is_not_armed_for_a_stabilized_weight_only_measurement():
    async def scenario():
        coordinator, hass, mod = _coordinator()
        # Socks: weight but no impedance -> parser reports a stabilized measurement.
        coordinator._handle_ble_advertisement(
            _ServiceInfo(_encrypted_6e16(40, 0, 705, 0, 0, TS)), None
        )
        await asyncio.sleep(0)

        assert coordinator._passive_settle_task is None
        entry = coordinator.history.get_log_entry()
        assert entry is not None
        assert entry.impedance_low is None
        assert hass.bus.event_names == [mod.EVENT_WEIGH_IN]
        await hass.async_drain()

    asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# Active GATT stage machine
# --------------------------------------------------------------------------- #
def test_live_frames_never_freeze_the_stage_machine():
    async def scenario():
        coordinator, hass, _ = _coordinator()
        session_mod = load_module("gatt.session")

        def live(status: int, weight_kg: float = 70.5) -> None:
            coordinator._apply_gatt_event(
                session_mod.ScaleGattEvent(
                    type="live", weight_kg=weight_kg, measure_status=status, stable=True
                )
            )

        # HA attaches after the scale already locked the weight: no stage 1 frame.
        live(1)
        assert coordinator.device_state.live_weight == 70.5
        assert coordinator.device_state.measure_status == "locked"

        live(0)
        assert coordinator.device_state.measure_stage == "stage1_weight"
        live(1)
        assert coordinator.device_state.measure_stage == "stage2_body_fat"
        live(2)
        assert coordinator.device_state.measure_stage == "stage3_heart_rate"

        # Overweight abort returns to idle but keeps reporting the weight.
        live(3, weight_kg=180.0)
        assert coordinator.device_state.measure_stage == "idle"
        assert coordinator.device_state.live_weight == 180.0
        await hass.async_drain()

    asyncio.run(scenario())


def test_small_object_live_frame_is_routed_once():
    async def scenario():
        coordinator, hass, mod = _coordinator()
        session_mod = load_module("gatt.session")

        coordinator._apply_gatt_event(
            session_mod.ScaleGattEvent(
                type="live", weight_kg=1.2, measure_status=5, stable=True
            )
        )
        await asyncio.sleep(0)

        assert coordinator.device_state.measure_stage == "completed"
        assert coordinator.device_state.small_object_weight == 1.2
        assert hass.bus.event_names == [mod.EVENT_SMALL_OBJECT]
        assert coordinator.history.logcat[0].assigned_to == "small_object"
        await hass.async_drain()

    asyncio.run(scenario())


# --------------------------------------------------------------------------- #
# Reload deferral
# --------------------------------------------------------------------------- #
def test_deferred_reload_is_applied_after_a_cloud_sync():
    async def scenario():
        coordinator, hass, _ = _coordinator()

        async def fake_sync(direction, selected_keys, overwrite_keys):
            # Simulate a subentry/binding update while the sync is running.
            assert coordinator.defer_reload is True
            coordinator.mark_reload_pending()
            return {"direction": direction, "created_ha_members": 1}

        coordinator._async_cloud_sync_pairs = fake_sync
        result = await coordinator.async_cloud_sync_pairs("mi_to_ha", ["ha:1"])

        assert result["created_ha_members"] == 1
        assert coordinator.defer_reload is False
        assert hass.config_entries.scheduled_reloads == [coordinator.entry.entry_id]
        await hass.async_drain()

    asyncio.run(scenario())
