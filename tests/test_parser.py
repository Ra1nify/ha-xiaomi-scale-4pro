"""Unit tests for MiBeacon V5 AES-CCM parser (MJTZC05YM)."""

import importlib.util
import pathlib
import struct
import sys
import types

from cryptography.hazmat.primitives.ciphers.aead import AESCCM

# Load const and parser without triggering Home Assistant imports in __init__.py
PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)
pkg = types.ModuleType("xiaomi_scale_4pro")
pkg.__path__ = [str(PKG_DIR)]
sys.modules["xiaomi_scale_4pro"] = pkg


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"xiaomi_scale_4pro.{name}", PKG_DIR / f"{name}.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"xiaomi_scale_4pro.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
parser_mod = _load("parser")
Scale4ProParser = parser_mod.Scale4ProParser
is_scale_4pro_packet = parser_mod.is_scale_4pro_packet


MAC = "24:64:77:AA:BB:CC"
MAC_LE = bytes.fromhex(MAC.replace(":", ""))[::-1]
BINDKEY_HEX = "00112233445566778899aabbccddeeff"
BINDKEY = bytes.fromhex(BINDKEY_HEX)


def _build_encrypted_6e16(
    cnt: int, profile_id: int, mass_10: int, hr_bpm: int, imp_10: int, ts: int = 1796648668
) -> bytes:
    hr_raw = (hr_bpm - 50) if hr_bpm else 0
    packed = (mass_10 & 0x7FF) | ((hr_raw & 0x7F) << 11) | ((imp_10 & 0x3FFF) << 18)
    plain = struct.pack("<HBBII", 0x6E16, 9, profile_id, packed, ts)
    ext_cnt = b"\x00\x00\x00"
    nonce = MAC_LE + struct.pack("<HB", const.PRODUCT_ID_S401, cnt) + ext_cnt
    ct_and_mic = AESCCM(BINDKEY, tag_length=4).encrypt(nonce, plain, b"\x11")
    return struct.pack("<HHB", 0x5948, const.PRODUCT_ID_S401, cnt) + ct_and_mic[:-4] + ext_cnt + ct_and_mic[-4:]


def test_is_scale_4pro_packet():
    idle = struct.pack("<HHB", 0x5910, const.PRODUCT_ID_S401, 9) + MAC_LE
    other = struct.pack("<HHB", 0x5910, 0x3BD5, 9) + MAC_LE
    assert is_scale_4pro_packet(idle) is True
    assert is_scale_4pro_packet(other) is False
    assert is_scale_4pro_packet(b"\x10\x59") is False


def test_full_weigh_in_state_machine():
    parser = Scale4ProParser(MAC, BINDKEY_HEX)

    # 1. Idle / wake-up frame
    idle_before = struct.pack("<HHB", 0x5910, const.PRODUCT_ID_S401, 9) + MAC_LE
    st0 = parser.parse(idle_before, rssi=-59)
    assert st0 is not None
    assert st0.stabilized is False
    assert st0.rssi == -59

    # 2. Packet 1: weight + HR + 50 kHz impedance
    pkt1 = _build_encrypted_6e16(10, 1, 705, 78, 5123)
    st1 = parser.parse(pkt1, rssi=-60)
    assert st1 is not None
    assert st1.profile_id == 1
    assert st1.weight == 70.5
    assert st1.heart_rate == 78
    assert st1.impedance_low == 512.3
    assert st1.impedance_high is None
    assert st1.stabilized is False

    # Duplicate packet should be ignored
    assert parser.parse(pkt1, rssi=-60) is None

    # 3. Packet 2: 250 kHz impedance -> stabilized
    pkt2 = _build_encrypted_6e16(11, 1, 0, 0, 4502)
    st2 = parser.parse(pkt2, rssi=-58)
    assert st2 is not None
    assert st2.weight == 70.5
    assert st2.impedance_low == 512.3
    assert st2.impedance_high == 450.2
    assert st2.stabilized is True

    # 4. Idle frame after stepping off -> resets stabilized
    idle_after = struct.pack("<HHB", 0x5910, const.PRODUCT_ID_S401, 11) + MAC_LE
    st3 = parser.parse(idle_after, rssi=-62)
    assert st3 is not None
    assert st3.stabilized is False
    assert st3.weight == 70.5


def test_wrong_bindkey_rejected():
    parser = Scale4ProParser(MAC, "ff" * 16)
    pkt1 = _build_encrypted_6e16(10, 1, 705, 78, 5123)
    assert parser.parse(pkt1) is None


def test_weight_only_with_socks():
    parser = Scale4ProParser(MAC, BINDKEY_HEX)
    pkt = _build_encrypted_6e16(12, 1, 705, 0, 0)
    st = parser.parse(pkt)
    assert st is not None
    assert st.weight == 70.5
    assert st.impedance_low is None
    assert st.stabilized is True
