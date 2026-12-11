"""Unit tests for offline ``>=160`` tiered cleanup and optional Xiaomi Cloud sync."""

import asyncio
from datetime import date

import pytest

from conftest import load_module

identifier = load_module("identifier")
cloud = load_module("cloud")
offline = load_module("gatt.offline")

select_offline_cleanup_idxs = offline.select_offline_cleanup_idxs


def _record(index: int, profile_id: int, timestamp: int | None = None):
    return offline.StoredRecord(
        index=index,
        profile_id=profile_id,
        weight_kg=70.0,
        timestamp=timestamp if timestamp is not None else 2000 + index,
        impedance_low_ohm=None,
        impedance_high_ohm=None,
    )


def test_offline_cleanup_below_160_does_nothing():
    records = [_record(i, profile_id=0) for i in range(159)]
    assert select_offline_cleanup_idxs(records) == []


def test_offline_cleanup_prefers_8_oldest_guests():
    # 150 registered records then 10 guest records: only guests may be pruned.
    records = [_record(i, profile_id=1 if i < 150 else 0) for i in range(160)]
    assert select_offline_cleanup_idxs(records) == list(range(150, 158))


def test_offline_cleanup_falls_back_to_8_oldest_registered():
    records = [_record(i, profile_id=1) for i in range(160)]
    assert select_offline_cleanup_idxs(records) == list(range(8))


def test_offline_cleanup_never_prunes_when_only_guests_are_recent():
    # Guests exist but are the newest records; cleanup still targets the oldest
    # guests (the scale keeps registered history longer than guest history).
    records = [_record(i, profile_id=0 if i < 3 else 1) for i in range(160)]
    assert select_offline_cleanup_idxs(records) == [0, 1, 2]


def test_cloud_slot_capacity_checks():
    # Bound + within limits -> ok
    cloud.check_sync_slot_capacity(
        ha_count=4, mi_count=4, unbound_ha_count=2, unbound_mi_count=2, direction="both"
    )
    # Mi Home > 6 -> error
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.check_sync_slot_capacity(
            ha_count=5,
            mi_count=5,
            unbound_ha_count=2,
            unbound_mi_count=0,
            direction="ha_to_mi",
        )
    # HAOS > 16 -> error
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.check_sync_slot_capacity(
            ha_count=15,
            mi_count=3,
            unbound_ha_count=0,
            unbound_mi_count=2,
            direction="mi_to_ha",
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
        identifier.MemberProfile("ha1", "Alice", 165, "female", profile_id=1, birthdate=date(1998, 1, 1)),
        identifier.MemberProfile("ha2", "Bob", 178, "male", profile_id=2, birthdate=date(1996, 1, 1)),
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
        identifier.MemberProfile(f"hx{i}", f"User{i}", 170, "male", birthdate=date(1996, 1, 1))
        for i in range(5)
    ]
    all_ha = ha_members + extra_ha
    pairs2 = cloud.build_sync_pairs(all_ha, mi_users, {"ha1": "acc1"})
    new_ha_pairs = [p for p in pairs2 if p.ha_member_id and p.mi_account_id is None]
    with pytest.raises(cloud.CloudSlotLimitError):
        cloud.validate_sync_plan(
            "ha_to_mi", new_ha_pairs, all_ha, mi_users, {"ha1": "acc1"}
        )


def _cloud_client(fetch_page):
    """Build a client whose single record page is replaced by ``fetch_page``."""
    client = cloud.XiaomiScaleCloudClient(
        None,  # type: ignore[arg-type]  # only used by request(), not here
        cloud.CloudCredentials(user_id="u", service_token="t", ssecurity="s"),
    )
    client._request_record_page = fetch_page  # type: ignore[method-assign]
    return client


def test_get_user_records_pages_through_full_history():
    """History larger than one page (100) must be fully collected."""
    begin = 1700000000000
    records = [
        {"createTime": begin + i * 60_000, "data": "{}"} for i in range(250)
    ]
    calls: list[tuple[int, int]] = []

    async def fake_page(_account_id, begin_ms, end_ms):
        calls.append((begin_ms, end_ms))
        window = [r for r in records if begin_ms <= r["createTime"] <= end_ms]
        return window[-cloud.CLOUD_RECORD_PAGE_SIZE :]

    client = _cloud_client(fake_page)
    fetched = asyncio.run(client.get_user_records("acc", begin_ms=begin))

    assert len(fetched) == 250
    assert [r["createTime"] for r in fetched] == sorted(r["createTime"] for r in records)
    assert len(calls) >= 3


def test_get_user_records_stops_when_server_repeats_the_same_page():
    """A server that ignores the window must not loop forever."""
    begin = 1699000000000
    same_page = [
        {"createTime": 1700000000000 + i * 60_000, "data": "{}"} for i in range(100)
    ]
    calls: list[tuple[int, int]] = []

    async def fake_page(_account_id, begin_ms, end_ms):
        calls.append((begin_ms, end_ms))
        return same_page

    client = _cloud_client(fake_page)
    fetched = asyncio.run(client.get_user_records("acc", begin_ms=begin))

    assert len(fetched) == 100
    assert len(calls) == 2  # second page adds nothing -> stop


def test_fetch_scale_credentials_from_cloud():
    mac = "24:64:77:AA:BB:CC"
    client = _cloud_client(None)

    async def fake_request(uri, payload):
        if uri.endswith("device_list_page"):
            return {
                "list": [
                    {"mac": "00:00:00:00:00:00", "did": "blt.other", "token": "0" * 24},
                    {"mac": mac, "did": "blt.3.abc", "token": "A" * 24},
                ]
            }
        if uri.endswith("blt_get_beaconkey"):
            assert payload == {"did": "blt.3.abc", "pdid": 1}
            return {"beaconkey": "B" * 32}
        raise AssertionError(uri)

    client.request = fake_request
    result = asyncio.run(client.fetch_scale_credentials(mac))
    assert result == {
        "did": "blt.3.abc",
        "token": "a" * 24,
        "beaconkey": "b" * 32,
    }


def test_fetch_scale_credentials_tolerates_missing_token_and_beaconkey_failure():
    mac = "24:64:77:AA:BB:CC"
    client = _cloud_client(None)

    async def fake_request(uri, payload):
        if uri.endswith("device_list_page"):
            return {"list": [{"mac": mac, "did": "blt.3.abc"}]}  # no token field
        raise RuntimeError("beaconkey endpoint down")

    client.request = fake_request
    assert asyncio.run(client.fetch_scale_credentials(mac)) == {"did": "blt.3.abc"}

    async def auth_fail_request(uri, payload):
        raise cloud.CloudAuthError("expired")

    client.request = auth_fail_request
    try:
        asyncio.run(client.fetch_scale_credentials(mac))
        raise AssertionError("expected CloudAuthError")
    except cloud.CloudAuthError:
        pass


def test_birthdate_exact_ms_roundtrip():
    from datetime import date, datetime, timezone

    birthdate = date(1990, 6, 15)
    ms = cloud.birth_ms_from_birthdate(birthdate)
    expected = int(datetime(1990, 6, 15, tzinfo=timezone.utc).timestamp() * 1000)
    assert ms == expected
    assert cloud.birthdate_from_ms(ms) == birthdate
