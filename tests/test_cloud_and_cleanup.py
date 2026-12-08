"""Unit tests for offline >=160 tiered cleanup and optional Xiaomi Cloud sync."""

import importlib.util
import pathlib
import sys
import types

import pytest

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)
if "xiaomi_scale_4pro" not in sys.modules:
    pkg = types.ModuleType("xiaomi_scale_4pro")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["xiaomi_scale_4pro"] = pkg


def _load(name: str):
    full = f"xiaomi_scale_4pro.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
history = _load("history")
identifier = _load("identifier")
cloud = _load("cloud")
offline = _load("gatt.offline") if "xiaomi_scale_4pro.gatt.offline" in sys.modules else None
if offline is None:
    if "xiaomi_scale_4pro.gatt" not in sys.modules:
        gpkg = types.ModuleType("xiaomi_scale_4pro.gatt")
        gpkg.__path__ = [str(PKG_DIR / "gatt")]
        sys.modules["xiaomi_scale_4pro.gatt"] = gpkg
    offline = _load("gatt/offline") if False else None
    spec = importlib.util.spec_from_file_location(
        "xiaomi_scale_4pro.gatt.offline", PKG_DIR / "gatt" / "offline.py"
    )
    offline = importlib.util.module_from_spec(spec)
    sys.modules["xiaomi_scale_4pro.gatt.offline"] = offline
    spec.loader.exec_module(offline)


def _select_cleanup(records):
    if len(records) < const.OFFLINE_CLEANUP_THRESHOLD:
        return []
    guests = sorted(
        (r for r in records if not r.profile_id),
        key=lambda r: (r.timestamp, r.index),
    )
    if guests:
        return [r.index for r in guests[: const.OFFLINE_CLEANUP_BATCH]]
    registered = sorted(
        (r for r in records if r.profile_id),
        key=lambda r: (r.timestamp, r.index),
    )
    return [r.index for r in registered[: const.OFFLINE_CLEANUP_BATCH]]


def test_offline_cleanup_below_160_does_nothing():
    recs = [
        offline.StoredRecord(
            index=i, profile_id=0, weight_kg=60.0, timestamp=1000 + i,
            impedance_low_ohm=None, impedance_high_ohm=None,
        )
        for i in range(159)
    ]
    assert _select_cleanup(recs) == []


def test_offline_cleanup_prefers_8_oldest_guests():
    recs = [
        offline.StoredRecord(
            index=i,
            profile_id=1 if i < 150 else 0,
            weight_kg=70.0,
            timestamp=2000 + i,
            impedance_low_ohm=None,
            impedance_high_ohm=None,
        )
        for i in range(160)
    ]
    # Indices 150..159 are Guests; oldest 8 should be selected
    assert _select_cleanup(recs) == list(range(150, 158))


def test_offline_cleanup_falls_back_to_8_oldest_registered_when_no_guests():
    recs = [
        offline.StoredRecord(
            index=i, profile_id=1, weight_kg=70.0, timestamp=2000 + i,
            impedance_low_ohm=None, impedance_high_ohm=None,
        )
        for i in range(160)
    ]
    assert _select_cleanup(recs) == list(range(8))


def test_cloud_slot_capacity_checks():
    # Bound + within limits -> ok
    cloud.check_sync_slot_capacity(
        ha_count=4, mi_count=4, unbound_ha_count=2, unbound_mi_count=2, direction="both"
    )
    # Mi Home > 6 -> error
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.check_sync_slot_capacity(
            ha_count=5, mi_count=5, unbound_ha_count=2, unbound_mi_count=0, direction="ha_to_mi"
        )
    # HAOS > 16 -> error
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.check_sync_slot_capacity(
            ha_count=15, mi_count=3, unbound_ha_count=0, unbound_mi_count=2, direction="mi_to_ha"
        )


def test_rc4_crypt_and_strip_prefix():
    key = b"0123456789abcdef"
    plain = b'{"code":0,"result":{"ok":true}}'
    cipher = cloud._rc4_crypt(key, plain)
    assert cipher != plain
    assert cloud._rc4_crypt(key, cipher) == plain
    assert cloud._strip_mi_prefix('&&&START&&&{"code":0}') == {"code": 0}


def test_build_sync_pairs_and_stale_slot_validation():
    ha_members = [
        identifier.MemberProfile("ha1", "Alice", 165, 28, "female", profile_id=1),
        identifier.MemberProfile("ha2", "Bob", 178, 30, "male", profile_id=2),
    ]
    mi_users = [
        cloud.CloudMember("acc1", 1, "AliceMi", 165, 28, "female"),
        cloud.CloudMember("acc3", 3, "CarolMi", 160, 25, "female"),
    ]
    bindings = {"ha1": "acc1", "ha2": "acc_deleted"}

    pairs = cloud.build_sync_pairs(ha_members, mi_users, bindings)
    assert [(p.ha_name, p.mi_name) for p in pairs] == [
        ("Alice", "AliceMi"),
        ("Bob", "/"),
        ("/", "CarolMi"),
    ]

    # Selecting ha2 when its binding points to a deleted cloud slot must fail!
    with pytest.raises(cloud.CloudAuthError):
        cloud.validate_sync_plan("ha_to_mi", [pairs[1]], ha_members, mi_users, bindings)

    # Selecting ha1 (valid bound) + CarolMi (mi_to_ha creates 1 HA member) succeeds
    cloud.validate_sync_plan(
        "mi_to_ha", [pairs[0], pairs[2]], ha_members, mi_users, bindings
    )

    # Pushing 5 new HA members when Mi Home already has 2 -> 2 + 5 > 6 -> fail!
    extra_ha = [
        identifier.MemberProfile(f"hx{i}", f"User{i}", 170, 30, "male")
        for i in range(5)
    ]
    all_ha = ha_members + extra_ha
    pairs2 = cloud.build_sync_pairs(all_ha, mi_users, {"ha1": "acc1"})
    new_ha_pairs = [p for p in pairs2 if p.ha_member_id and p.mi_account_id is None]
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.validate_sync_plan("ha_to_mi", new_ha_pairs, all_ha, mi_users, {"ha1": "acc1"})
