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

const = load_module("const")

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
        assert hass.bus.event_names == [const.EVENT_WEIGH_IN]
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
        assert hass.bus.event_names == [const.EVENT_WEIGH_IN]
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
        assert hass.bus.event_names == [const.EVENT_WEIGH_IN]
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

        assert hass.bus.event_names == [const.EVENT_WEIGH_IN]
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

        assert hass.bus.event_names == [const.EVENT_WEIGH_IN, const.EVENT_WEIGH_IN]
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
        assert hass.bus.event_names == [const.EVENT_WEIGH_IN]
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
        assert hass.bus.event_names == [const.EVENT_SMALL_OBJECT]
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


# --------------------------------------------------------------------------- #
# Birthdate members, localized summaries, data management
# --------------------------------------------------------------------------- #
class _MemberEntry(_Entry):
    def __init__(self) -> None:
        super().__init__()
        from types import SimpleNamespace

        self.subentries = {
            "m1": SimpleNamespace(
                subentry_type="member",
                subentry_id="m1",
                title="Alice",
                data={
                    "name": "Alice",
                    "height": 165,
                    "birthdate": "1990-06-15",
                    "sex": "female",
                    "profile_id": 1,
                },
            )
        }


def _member_coordinator(language: str = "en"):
    ha_stubs.install()
    coordinator_mod = load_module("coordinator")
    hass = ha_stubs.FakeHass()
    hass.config.language = language
    entry = _MemberEntry()
    coordinator = coordinator_mod.Scale4ProCoordinator(hass, entry)
    return coordinator, hass, coordinator_mod


def _route_passive(coordinator, cnt: int, profile_id: int, mass_10: int, ts: int):
    coordinator._handle_ble_advertisement(
        _ServiceInfo(_encrypted_6e16(cnt, profile_id, mass_10, 78, 5123, ts)), None
    )
    coordinator._handle_ble_advertisement(
        _ServiceInfo(_encrypted_6e16(cnt + 1, profile_id, 0, 0, 4502, ts)), None
    )


def test_member_birthdate_and_english_summary_and_export():
    async def scenario():
        from datetime import date

        coordinator, hass, _mod = _member_coordinator()
        ident = load_module("identifier")
        member = coordinator.members[0]
        assert member.birthdate == date(1990, 6, 15)
        assert member.current_age == ident.age_from_birthdate(date(1990, 6, 15))

        _route_passive(coordinator, 100, 1, 705, TS)
        await asyncio.sleep(0)

        state = coordinator.member_states["m1"]
        assert state.weight == 70.5
        assert "Alice weighed 70.50 kg" in state.summary_text
        assert coordinator.history.get_log_entry().assigned_name == "Alice"

        exported = coordinator.export_member_history("Alice", fmt="csv")
        assert exported["count"] == 1
        assert "timestamp,time_iso,weight" in exported["csv"]
        assert "70.5" in exported["csv"]
        await hass.async_drain()

    asyncio.run(scenario())


def test_guest_summary_localized_chinese():
    async def scenario():
        coordinator, hass, mod = _member_coordinator(language="zh-Hans")
        # No reference baseline for Alice yet and profile 0: routes to Guest.
        _route_passive(coordinator, 200, 0, 705, TS)
        await asyncio.sleep(0)

        events = [data for name, data in hass.bus.events if name == const.EVENT_WEIGH_IN]
        assert events[0]["person"] == "访客"
        assert events[0]["summary_text"].startswith("访客 于 ")
        assert coordinator.device_state.last_person == "访客"
        assert coordinator.history.get_log_entry().assigned_name == "访客"
        await hass.async_drain()

    asyncio.run(scenario())


def test_delete_and_clear_records():
    async def scenario():
        coordinator, hass, _mod = _member_coordinator()
        _route_passive(coordinator, 120, 1, 705, TS)
        await asyncio.sleep(0)

        entry = coordinator.history.get_log_entry()
        result = await coordinator.async_delete_record(log_id=entry.log_id)
        assert result["deleted"] is True
        assert result["member_id"] == "m1"
        assert coordinator.history.logcat == []
        assert coordinator.history.get_snapshots("m1") == []
        assert coordinator.member_states["m1"].weight is None
        assert await coordinator.async_delete_record(log_id=entry.log_id) is None

        _route_passive(coordinator, 140, 0, 900, TS + 3600)
        await asyncio.sleep(0)
        cleared = await coordinator.async_clear_history("guest")
        assert cleared["removed_log_entries"] == 1
        assert coordinator.history.logcat == []
        await hass.async_drain()

    asyncio.run(scenario())


def test_assign_preserves_scale_body_composition_and_supports_batch():
    async def scenario():
        coordinator, hass, _mod = _member_coordinator()
        e1 = coordinator.history.append_logcat(
            timestamp=TS, weight=70.5, assigned_to="guest",
            assigned_name="Guest", method="guest_unmatched",
            source="scale", body_fat=22.4, muscle_mass=50.1,
            heart_rate=72, impedance_low=512.3,
        )
        e2 = coordinator.history.append_logcat(
            timestamp=TS + 3600, weight=69.9, assigned_to="guest",
            assigned_name="Guest", method="guest_unmatched",
            source="scale", body_fat=22.0, muscle_mass=49.8,
            heart_rate=70, impedance_low=515.0,
        )
        results = await coordinator.async_assign_records("m1", [e1.log_id, e2.log_id])
        assert [r["log_id"] for r in results] == [e1.log_id, e2.log_id]
        snaps = coordinator.history.get_snapshots("m1")
        assert [s.body_fat for s in snaps] == [22.4, 22.0]
        assert coordinator.member_states["m1"].metrics_source == "scale"
        assert coordinator.member_states["m1"].metrics.body_fat == 22.0

        # Reassign the latest record to small_object: snapshot is removed.
        await coordinator.async_assign_record("small_object", log_id=e2.log_id)
        assert [s.timestamp for s in coordinator.history.get_snapshots("m1")] == [TS]
        assert coordinator.history.get_log_entry(e2.log_id).assigned_to == "small_object"
        assert coordinator.device_state.small_object_weight == 69.9

        queried = coordinator.query_logcat(member="guest")
        assert queried["total"] == 0
        queried_all = coordinator.query_logcat(limit=10)
        assert queried_all["total"] == 2
        assert queried_all["entries"][0]["log_id"] == e2.log_id
        await hass.async_drain()

    asyncio.run(scenario())


def test_assign_restores_full_scale_body_from_log_entry():
    async def scenario():
        coordinator, hass, _mod = _member_coordinator()
        entry = coordinator.history.append_logcat(
            timestamp=TS, weight=70.5, assigned_to="guest",
            assigned_name="Guest", method="guest_unmatched",
            source="scale", body_fat=22.4, muscle_mass=50.1,
            heart_rate=72, impedance_low=512.3,
            body={"body_fat": 22.4, "water": 55.1, "muscle_mass": 50.1, "bmi": 24.0},
        )
        await coordinator.async_assign_record("m1", log_id=entry.log_id)
        state = coordinator.member_states["m1"]
        assert state.metrics_source == "scale"
        assert state.metrics.body_fat == 22.4
        assert state.metrics.water == 55.1
        snap = coordinator.history.get_snapshots("m1")[0]
        assert snap.body["water"] == 55.1

        # Rebuild after deleting a newer record restores the scale metrics
        # instead of recomputing locally.
        coordinator.history.record(
            "m1",
            type(snap)(TS + 86400, 71.0, body_fat=23.0, impedance_low=500.0),
        )
        newer = coordinator.history.append_logcat(
            timestamp=TS + 86400, weight=71.0, assigned_to="m1",
            assigned_name="Alice", method="profile_id", source="local",
            body_fat=23.0, impedance_low=500.0,
        )
        coordinator._rebuild_member_state("m1")
        assert coordinator.member_states["m1"].weight == 71.0
        await coordinator.async_delete_record(log_id=newer.log_id)
        rebuilt = coordinator.member_states["m1"]
        assert rebuilt.weight == 70.5
        assert rebuilt.metrics.body_fat == 22.4
        assert rebuilt.metrics.water == 55.1
        assert rebuilt.metrics_source == "scale"
        await hass.async_drain()

    asyncio.run(scenario())


def test_assign_older_record_does_not_regress_member_state():
    async def scenario():
        coordinator, hass, _mod = _member_coordinator()
        _route_passive(coordinator, 100, 1, 705, TS)
        await asyncio.sleep(0)
        assert coordinator.member_states["m1"].weight == 70.5

        older = coordinator.history.append_logcat(
            timestamp=TS - 86400, weight=60.0, assigned_to="guest",
            assigned_name="Guest", method="guest_unmatched",
            source="scale", body_fat=20.0, impedance_low=520.0,
        )
        await coordinator.async_assign_record("m1", log_id=older.log_id)
        state = coordinator.member_states["m1"]
        # Current state still reflects the newest snapshot, not the old one.
        assert state.weight == 70.5
        assert state.timestamp == TS
        assert len(coordinator.history.get_snapshots("m1")) == 2
        await hass.async_drain()

    asyncio.run(scenario())


def test_drain_pending_events_applies_queued_final():
    async def scenario():
        coordinator, hass, _mod = _coordinator()
        session_mod = load_module("gatt.session")

        class _FakeSession:
            def __init__(self) -> None:
                self._pending = [
                    session_mod.ScaleGattEvent(
                        type="live", weight_kg=70.5, measure_status=1
                    ),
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
                    ),
                ]

        fake = _FakeSession()
        received_final = coordinator._drain_pending_events(fake)
        assert received_final is True
        assert fake._pending == []
        entry = coordinator.history.get_log_entry()
        assert entry is not None and entry.weight == 70.54
        await hass.async_drain()

    asyncio.run(scenario())


def test_fetch_and_apply_scale_credentials():
    async def scenario():
        coordinator, hass, _mod = _coordinator()

        class _FakeCloudClient:
            async def fetch_scale_credentials(self, mac):
                return {
                    "did": "blt.3.abc",
                    "token": "A" * 24,
                    "beaconkey": "not-hex-at-all",
                }

        async def fake_get_client():
            return _FakeCloudClient()

        coordinator._get_cloud_client = fake_get_client
        fetched = await coordinator.async_fetch_scale_credentials()
        # Valid token normalized to lowercase; malformed beaconkey dropped.
        assert fetched == {"token": "a" * 24, "did": "blt.3.abc"}

        applied = await coordinator.async_apply_scale_credentials(token="A" * 24)
        assert applied == {"applied": ["ble_token"]}
        assert coordinator.entry.options["ble_token"] == "a" * 24

        try:
            await coordinator.async_apply_scale_credentials(beaconkey="short")
            raise AssertionError("expected ValueError")
        except ValueError as err:
            assert str(err) == "invalid_credentials"
        await hass.async_drain()

    asyncio.run(scenario())


def test_batch_assign_coalesces_storage_writes():
    async def scenario():
        coordinator, hass, _mod = _member_coordinator()
        saves: list[dict] = []

        class _CountingStore:
            async def async_load(self):
                return None

            async def async_save(self, data):
                saves.append(data)

        coordinator._store = _CountingStore()
        ids = []
        for i in range(3):
            entry = coordinator.history.append_logcat(
                timestamp=TS + i * 3600, weight=60.0 + i,
                assigned_to="guest", assigned_name="Guest",
                method="guest_unmatched", impedance_low=500.0,
            )
            ids.append(entry.log_id)
        await coordinator.async_assign_records("m1", ids)
        # The stub harness cancels pending tasks on drain(); await the
        # coalesced save explicitly (real HA lets it run to completion).
        assert coordinator._save_task is not None
        await coordinator._save_task
        assert len(saves) == 1
        assert len(coordinator.history.get_snapshots("m1")) == 3

    asyncio.run(scenario())


class _MergeEntry(_Entry):
    def __init__(self) -> None:
        super().__init__()
        from types import SimpleNamespace

        def member(mid, name, slot):
            return SimpleNamespace(
                subentry_type="member",
                subentry_id=mid,
                title=name,
                data={
                    "name": name,
                    "height": 170,
                    "birthdate": "1990-06-15",
                    "sex": "male",
                    "profile_id": slot,
                },
            )

        self.subentries = {
            "m1": member("m1", "Alice", 1),
            "m2": member("m2", "Bob", 2),
            "m3": member("m3", "Carol", 3),
        }
        self.options = {
            "cloud_bindings": {"m1": "acc1", "m2": "acc2", "m3": "acc3"}
        }


def _merge_coordinator():
    ha_stubs.install()
    coordinator_mod = load_module("coordinator")
    hass = ha_stubs.FakeHass()
    entry = _MergeEntry()
    coordinator = coordinator_mod.Scale4ProCoordinator(hass, entry)
    return coordinator, hass, entry


def test_merge_members_creates_new_user_and_deletes_sources():
    async def scenario():
        coordinator, hass, entry = _merge_coordinator()
        hist = load_module("history")
        snap = hist.WeighInSnapshot
        coordinator.history.record("m1", snap(TS, 70.5, impedance_low=512.3))
        coordinator.history.record("m1", snap(TS + 86400, 70.1, impedance_low=510.0))
        coordinator.history.record("m2", snap(TS + 3600, 71.0, impedance_low=505.0))
        coordinator.history.append_logcat(
            timestamp=TS, weight=70.5, assigned_to="m1",
            assigned_name="Alice", method="profile_id",
        )
        coordinator.history.append_logcat(
            timestamp=TS + 3600, weight=71.0, assigned_to="m2",
            assigned_name="Bob", method="profile_id",
        )

        result = await coordinator.async_merge_members(
            ["m1", "m2"],
            {
                "name": "Alice",  # duplicate display name is allowed
                "height": 172,
                "sex": "male",
                "birthdate": "1995-01-02",
                "profile_id": 2,  # Bob's slot: exempt because Bob is merged away
            },
            delete_sources=True,
        )

        new_id = result["new_member_id"]
        assert result["merged_records"] == 3
        assert result["rewritten_log_entries"] == 2
        assert set(entry.subentries) == {"m3", new_id}
        merged = [m for m in coordinator.members if m.member_id == new_id][0]
        assert merged.name == "Alice"
        assert merged.profile_id == 2
        assert merged.birthdate.isoformat() == "1995-01-02"
        assert len(coordinator.history.get_snapshots(new_id)) == 3
        assert {e.assigned_to for e in coordinator.history.logcat} == {new_id}
        assert coordinator.history.get_snapshots("m1") == []
        assert "m1" not in coordinator.member_states
        assert entry.options["cloud_bindings"] == {"m3": "acc3"}
        await hass.async_drain()

    asyncio.run(scenario())


def test_merge_members_rejects_occupied_slot_and_single_source():
    async def scenario():
        coordinator, hass, entry = _merge_coordinator()

        try:
            await coordinator.async_merge_members(
                ["m1", "m2"],
                {
                    "name": "New",
                    "height": 170,
                    "sex": "male",
                    "birthdate": "1995-01-02",
                    "profile_id": 3,  # Carol keeps this slot
                },
            )
            raise AssertionError("expected profile_id_taken")
        except ValueError as err:
            assert str(err) == "profile_id_taken"
        assert set(entry.subentries) == {"m1", "m2", "m3"}

        try:
            await coordinator.async_merge_members(
                ["m1"],
                {
                    "name": "New",
                    "height": 170,
                    "sex": "male",
                    "birthdate": "1995-01-02",
                    "profile_id": 0,
                },
            )
            raise AssertionError("expected merge_sources_required")
        except ValueError as err:
            assert str(err) == "merge_sources_required"
        await hass.async_drain()

    asyncio.run(scenario())


def test_member_crud_create_update_delete():
    async def scenario():
        coordinator, hass, _mod = _coordinator()

        created = await coordinator.async_create_member(
            {
                "name": "Alice",
                "height": 170,
                "sex": "female",
                "birthdate": "1990-06-15",
                "profile_id": 1,
            }
        )
        alice_id = created["member_id"]
        assert [m.name for m in coordinator.members] == ["Alice"]
        assert coordinator.members[0].profile_id == 1

        # Occupied slot is rejected.
        try:
            await coordinator.async_create_member(
                {
                    "name": "Bob",
                    "height": 180,
                    "sex": "male",
                    "birthdate": "1988-01-01",
                    "profile_id": 1,
                }
            )
            raise AssertionError("expected profile_id_taken")
        except ValueError as err:
            assert str(err) == "profile_id_taken"

        # Invalid profile is rejected.
        try:
            await coordinator.async_create_member(
                {
                    "name": "Bob",
                    "height": 10,
                    "sex": "male",
                    "birthdate": "1988-01-01",
                    "profile_id": 0,
                }
            )
            raise AssertionError("expected member_profile_invalid")
        except ValueError as err:
            assert str(err) == "member_profile_invalid"

        bob = await coordinator.async_create_member(
            {
                "name": "Bob",
                "height": 180,
                "sex": "male",
                "birthdate": "1988-01-01",
                "profile_id": 2,
            }
        )

        # Update may keep its own slot but not steal Bob's.
        updated = await coordinator.async_update_member(
            alice_id,
            {
                "name": "Alice",
                "height": 180,
                "sex": "female",
                "birthdate": "1990-06-15",
                "profile_id": 1,
            },
        )
        assert updated["member_id"] == alice_id
        alice = coordinator.resolve_member(alice_id)
        assert alice is not None and alice.height == 180

        try:
            await coordinator.async_update_member(
                alice_id,
                {
                    "name": "Alice",
                    "height": 180,
                    "sex": "female",
                    "birthdate": "1990-06-15",
                    "profile_id": 2,
                },
            )
            raise AssertionError("expected profile_id_taken")
        except ValueError as err:
            assert str(err) == "profile_id_taken"

        deleted = await coordinator.async_delete_member(bob["member_id"])
        assert deleted["deleted"] is True
        assert [m.name for m in coordinator.members] == ["Alice"]

        try:
            await coordinator.async_delete_member(bob["member_id"])
            raise AssertionError("expected Unknown member")
        except ValueError as err:
            assert str(err).startswith("Unknown member:")
        await hass.async_drain()

    asyncio.run(scenario())


def test_route_records_diagnostic_path_and_gatt_status():
    async def scenario():
        coordinator, hass, _mod = _coordinator()
        coordinator._route_measurement(
            weight_kg=70.5,
            timestamp=TS,
            record_path="passive",
        )
        assert coordinator.device_state.last_record_time == TS
        assert coordinator.device_state.last_record_path == "passive"

        coordinator._set_gatt_status("login_failed")
        assert coordinator.device_state.last_gatt_status == "login_failed"
        await hass.async_drain()

    asyncio.run(scenario())


def test_diagnostics_bundle_redacts_secrets():
    diag = load_module("diagnostics")

    async def scenario():
        coordinator, hass, _mod = _coordinator()
        hass.data[const.DOMAIN] = {coordinator.entry.entry_id: coordinator}
        coordinator._set_gatt_status("ok")

        bundle = await diag.async_get_config_entry_diagnostics(
            hass, coordinator.entry
        )
        assert bundle["entry"]["bindkey_hint"] == "0011…eeff"
        assert bundle["entry"]["ble_token_hint"] is None
        assert bundle["device_state"]["last_gatt_status"] == "ok"
        assert "serial_number_hint" in bundle["device_state"]
        assert bundle["member_count"] == 0
        assert bundle["logcat_total"] == 0
        await hass.async_drain()

    asyncio.run(scenario())


def test_gatt_failure_streak_creates_and_clears_issue():
    async def scenario():
        coordinator, hass, _mod = _coordinator()

        coordinator._set_gatt_status("login_failed")
        coordinator._set_gatt_status("login_failed")
        assert hass.issues_created == []

        coordinator._set_gatt_status("login_failed")
        assert len(hass.issues_created) == 1
        issue = hass.issues_created[0]
        assert issue["domain"] == const.DOMAIN
        assert issue["issue_id"] == f"gatt_login_failed_{coordinator.entry.entry_id}"
        assert issue["translation_key"] == "gatt_login_failed"
        assert issue["is_fixable"] is True
        assert issue["data"] == {"entry_id": coordinator.entry.entry_id}

        coordinator._set_gatt_status("ok")
        assert coordinator._gatt_failure_streak == 0
        assert hass.issues_deleted[-1]["issue_id"] == issue["issue_id"]
        await hass.async_drain()

    asyncio.run(scenario())


def test_repairs_flow_clears_streak_and_backoff():
    repairs = load_module("repairs")

    async def scenario():
        coordinator, hass, _mod = _coordinator()
        hass.data[const.DOMAIN] = {coordinator.entry.entry_id: coordinator}
        for _ in range(3):
            coordinator._set_gatt_status("auth_failed")
        coordinator._gatt_paused_until = 123.0
        assert len(hass.issues_created) == 1

        flow = await repairs.async_create_fix_flow(
            hass,
            f"gatt_login_failed_{coordinator.entry.entry_id}",
            {"entry_id": coordinator.entry.entry_id},
        )
        flow.hass = hass

        form = await flow.async_step_init()
        assert form["type"] == "form"
        assert form["step_id"] == "init"

        done = await flow.async_step_init({"retry_now": True})
        assert done["type"] == "create_entry"
        assert coordinator._gatt_failure_streak == 0
        assert coordinator._gatt_paused_until == 0.0
        assert hass.issues_deleted
        await hass.async_drain()

    asyncio.run(scenario())


def test_firmware_update_entity_tracks_device_state():
    ha_stubs.install()
    update_mod = load_module("update")
    from types import SimpleNamespace

    coordinator, _hass, _mod = _coordinator()
    coordinator.device_state = coordinator.device_state.__class__(
        sw_version="2.1.1_0052.0042"
    )
    entity = update_mod.Scale4ProFirmwareUpdateEntity(coordinator)
    assert entity.installed_version == "2.1.1_0052.0042"
    assert entity.latest_version == "2.1.1_0052.0042"
    assert entity.unique_id == f"{MAC}_firmware"

    coordinator.device_state = SimpleNamespace(
        sw_version="2.1.2_0001.0001"
    )
    entity._handle_coordinator_update()
    assert entity.installed_version == "2.1.2_0001.0001"
    assert entity.latest_version == "2.1.2_0001.0001"


def test_nonconnectable_adv_still_triggers_gatt_session():
    async def scenario():
        coordinator, hass, _mod = _coordinator()
        coordinator._ble_token = bytes.fromhex("00" * 12)
        coordinator._enable_gatt = True

        info = _ServiceInfo(b"")
        info.service_data = {}
        info.device = object()
        info.connectable = False
        coordinator._handle_ble_advertisement(info, None)
        assert coordinator._gatt_task is not None
        await hass.async_drain()

    asyncio.run(scenario())


def test_gatt_watch_tick_starts_session_from_discovered(monkeypatch):
    from types import SimpleNamespace

    gr_mod = load_module("gatt_runtime")
    fake_device = object()
    monkeypatch.setattr(
        gr_mod,
        "async_discovered_service_info",
        lambda hass, connectable=False: [
            SimpleNamespace(address=MAC, device=fake_device)
        ],
    )

    async def scenario():
        coordinator, hass, _mod = _coordinator()
        coordinator._ble_token = bytes.fromhex("00" * 12)
        coordinator._enable_gatt = True
        coordinator._last_gatt_attempt = 0.0

        await coordinator._async_gatt_watch_tick()
        assert coordinator._gatt_task is not None
        await hass.async_drain()

    asyncio.run(scenario())
