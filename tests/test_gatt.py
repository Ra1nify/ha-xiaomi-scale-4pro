"""Unit tests for V2 active BLE GATT protocol layer."""

import importlib.util
import pathlib
import struct
import sys
import types

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)
GATT_DIR = PKG_DIR / "gatt"

if "xiaomi_scale_4pro" not in sys.modules:
    pkg = types.ModuleType("xiaomi_scale_4pro")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["xiaomi_scale_4pro"] = pkg

if "xiaomi_scale_4pro.gatt" not in sys.modules:
    gpkg = types.ModuleType("xiaomi_scale_4pro.gatt")
    gpkg.__path__ = [str(GATT_DIR)]
    sys.modules["xiaomi_scale_4pro.gatt"] = gpkg


def _load_gatt(name: str):
    full = f"xiaomi_scale_4pro.gatt.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, GATT_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


protocol = _load_gatt("protocol")
crypto = _load_gatt("crypto")
auth = _load_gatt("auth")
miot = _load_gatt("miot")
offline = _load_gatt("offline")
session = _load_gatt("session")


def test_crypto_roundtrip_and_hmac():
    token = bytes.fromhex("0123456789abcdef01234567")
    app_rand = b"\x11" * 16
    dev_rand = b"\x22" * 16
    keys = crypto.derive_login_keys(token, app_rand, dev_rand)

    assert len(keys.dev_key) == 16
    assert len(keys.app_key) == 16
    assert len(keys.dev_iv) == 4
    assert len(keys.app_iv) == 4
    assert len(crypto.hmac_sha256(keys.app_key, app_rand + dev_rand)) == 32

    # Encrypt app->dev and decrypt using swapped keys to verify AESCCM symmetry
    plain = b"hello-scale-4pro"
    enc = crypto.encrypt_for_device(keys, 7, plain)
    swapped = crypto.SessionKeys(
        dev_key=keys.app_key,
        app_key=keys.dev_key,
        dev_iv=keys.app_iv,
        app_iv=keys.dev_iv,
    )
    assert crypto.decrypt_cmtp(swapped, enc) == plain
    assert crypto.decrypt_cmtp(keys, enc) is None


def test_miot_get_properties_and_reply():
    req = miot.build_get_properties(3, [(13, 10)])
    hdr, tid, op, cnt, siid, piid = struct.unpack("<HHBBBH", req)
    assert (hdr >> 12) == 0x2
    assert (hdr & 0x0FFF) == len(req)
    assert tid == 3
    assert op == miot.OP_GET_PROP
    assert cnt == 1
    assert (siid, piid) == (13, 10)

    # Build a synthetic OP_GET_PROP_REPLY for siid=13, piid=10, code=0, uint8=88
    tl = (miot.TYPE_UINT8 << 12) | 1
    body = bytes([miot.OP_GET_PROP_REPLY, 1]) + struct.pack("<BHhHB", 13, 10, 0, tl, 88)
    reply = struct.pack("<HH", (0x2 << 12) | (4 + len(body)), 3) + body

    ev = session.parse_cmtp_payload(reply)
    assert ev.type == "prop_reply"
    assert ev.battery_status == 88

    set_req = miot.build_set_properties(4, [(2, 1, miot.TYPE_UINT8, 3)])
    assert set_req[4] == miot.OP_SET_PROP == 0x00
    assert set_req[5] == 1

    # Synthetic OP_SET_PROP_REPLY (0x01) for siid=2, piid=1, code=0
    set_body = bytes([miot.OP_SET_PROP_REPLY, 1]) + struct.pack("<BHh", 2, 1, 0)
    set_reply = struct.pack("<HH", (0x2 << 12) | (4 + len(set_body)), 4) + set_body
    set_ev = session.parse_cmtp_payload(set_reply)
    assert set_ev.type == "set_prop_reply"
    assert set_ev.miot is not None
    assert set_ev.miot.code == 0

    # Synthetic OP_PROP_CHANGED (0x04) for siid=2, piid=1, uint8=3 (jin)
    chg_body = bytes([miot.OP_PROP_CHANGED, 1]) + struct.pack("<BHHB", 2, 1, tl, 3)
    chg_pkt = struct.pack("<HH", (0x2 << 12) | (4 + len(chg_body)), 5) + chg_body
    chg_ev = session.parse_cmtp_payload(chg_pkt)
    assert chg_ev.type == "prop_changed"
    assert chg_ev.unit_code == 3

    # OP_GET_PROP_REPLY with error code != 0 and no tl+value must not crash
    err_body = bytes([miot.OP_GET_PROP_REPLY, 1]) + struct.pack("<BHh", 13, 10, -4004)
    err_pkt = struct.pack("<HH", (0x2 << 12) | (4 + len(err_body)), 6) + err_body
    err_ev = session.parse_cmtp_payload(err_pkt)
    assert err_ev.type == "prop_reply"
    assert err_ev.battery_status is None
    assert err_ev.miot is not None and err_ev.miot.properties[0][2] == -4004


def test_miot_action_and_event_parsing():
    req = offline.build_offline_request(1)
    assert req[4] == miot.OP_ACTION
    assert req[5] == offline.SIID_OFFLINE

    # Battery event (siid=15, eiid=1001, piid=1, uint8=95)
    tl = (miot.TYPE_UINT8 << 12) | 1
    body = (
        bytes([miot.OP_EVENT, 15])
        + struct.pack("<HB", 1001, 1)
        + struct.pack("<HHB", 1, tl, 95)
    )
    pkt = struct.pack("<HH", (0x2 << 12) | (4 + len(body)), 5) + body
    ev = session.parse_cmtp_payload(pkt)
    assert ev.type == "battery"
    assert ev.battery_status == 95


def test_cmtp_assembler_and_live_final_payloads():
    asm = session.CmtpAssembler()
    ack1, full1 = asm.feed(bytes([0, 0, 0, 0x03, 2, 0]))
    assert ack1 == protocol.RCV_RDY
    assert full1 is None

    ack2, full2 = asm.feed(b"\x01\x00hello")
    assert ack2 is None and full2 is None

    ack3, full3 = asm.feed(b"\x02\x00world")
    assert ack3 == protocol.RCV_OK
    assert full3 == b"helloworld"

    live_ev = session.parse_cmtp_payload(b"\x00\x00\x00\x00\xa07050,0")
    assert live_ev.type == "live"
    assert live_ev.weight_kg == 70.5
    assert live_ev.stable is False

    final_fields = [0] * 32
    final_fields[0] = 100001
    final_fields[1] = 1
    final_fields[2] = 1
    final_fields[3] = 8580
    final_fields[4] = 102
    final_fields[6] = 1796652604
    final_fields[7] = 250
    final_fields[8] = 608
    final_fields[9] = 555
    final_fields[10] = 35
    final_fields[11] = 9
    final_fields[12] = 145
    final_fields[14] = 274
    final_fields[15] = 679
    final_fields[20] = 1759
    final_fields[21] = 4
    final_fields[22] = 20
    final_fields[23] = 80
    final_fields[27] = 643
    final_fields[30] = 4537
    final_fields[31] = 3985
    final_csv = ",".join(str(x) for x in final_fields).encode("ascii")

    final_ev = session.parse_cmtp_payload(b"\x00\x00\x00\x00\xa0" + final_csv)
    assert final_ev.type == "final"
    assert final_ev.profile_id == 1
    assert final_ev.weight_kg == 85.8
    assert final_ev.heart_rate == 102
    assert final_ev.stable is True
    assert final_ev.impedance_low_ohm == 453.7
    assert final_ev.impedance_high_ohm == 398.5
    assert final_ev.body["body_fat"] == 25.0
    assert final_ev.body["body_score"] == 80
    assert final_ev.body["body_type"] == "obese"


def test_offline_record_parsing():
    fields = [0] * 33
    fields[0] = 42  # index
    fields[2] = 1  # profile_id
    fields[4] = 8570  # weight_x100 = 85.70 kg
    fields[5] = 86  # heart_rate
    fields[7] = 1796648668  # timestamp
    fields[8] = 250  # body_fat_x10 = 25.0%
    fields[9] = 610  # muscle_x10 = 61.0 kg
    fields[10] = 545  # water_x10 = 54.5%
    fields[11] = 32  # bone_x10 = 3.2 kg
    fields[12] = 11  # visceral_fat
    fields[13] = 168  # protein_x10 = 16.8%
    fields[15] = 270  # bmi_x10 = 27.0
    fields[16] = 700  # ideal_weight_x10 = 70.0
    fields[21] = 1820  # bmr
    fields[22] = 2  # overweight
    fields[23] = 32  # metabolic_age
    fields[24] = 78  # body_score
    fields[28] = 643  # lean_body_mass_x10 = 64.3
    fields[31] = 4574  # impedance_low_x10 (50 kHz)
    fields[32] = 4001  # impedance_high_x10 (250 kHz)

    raw = ",".join(str(x) for x in fields)
    recs = offline.parse_records(raw)
    assert len(recs) == 1
    r = recs[0]
    assert r.index == 42
    assert r.profile_id == 1
    assert r.weight_kg == 85.7
    assert r.heart_rate == 86
    assert r.impedance_low_ohm == 457.4
    assert r.impedance_high_ohm == 400.1
    assert r.body["body_fat"] == 25.0
    assert r.body["body_score"] == 78
    assert r.body["body_type"] == "overweight"
