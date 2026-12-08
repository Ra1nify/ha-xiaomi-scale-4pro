"""MiBeacon V5 parser and state machine for Xiaomi Scale 4 Pro (MJTZC05YM)."""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from .const import PRODUCT_ID_S401

MIBEACON_OBJ_SCALE_S400 = 0x6E16


@dataclass
class ScaleMeasurement:
    """Latest parsed telemetry from the scale."""

    weight: float | None = None
    heart_rate: int | None = None
    impedance_low: float | None = None
    impedance_high: float | None = None
    profile_id: int | None = None
    timestamp: int | None = None
    stabilized: bool = False
    rssi: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def extract_product_id(service_data: bytes) -> int | None:
    """Extract the 2-byte MiBeacon Product ID from raw 0xFE95 service data."""
    if len(service_data) < 4:
        return None
    return struct.unpack_from("<H", service_data, 2)[0]


def is_scale_4pro_packet(service_data: bytes) -> bool:
    """Return True if 0xFE95 service data belongs to Xiaomi Scale 4 Pro."""
    return extract_product_id(service_data) == PRODUCT_ID_S401


class Scale4ProParser:
    """Stateful MiBeacon V5 AES-128-CCM parser for MJTZC05YM (0x8C98)."""

    def __init__(self, mac: str, bindkey_hex: str) -> None:
        self.mac = mac.upper()
        self._mac_le = bytes.fromhex(self.mac.replace(":", ""))[::-1]
        self._aesccm = AESCCM(bytes.fromhex(bindkey_hex), tag_length=4)
        self._last_raw: bytes | None = None
        self.state = ScaleMeasurement()

    def parse(self, raw: bytes, rssi: int | None = None) -> ScaleMeasurement | None:
        """Parse a 0xFE95 MiBeacon payload and return updated state, or None if ignored."""
        if len(raw) < 5:
            return None

        frame_ctrl, product_id, frame_cnt = struct.unpack_from("<HHB", raw, 0)
        if product_id != PRODUCT_ID_S401:
            return None

        if raw == self._last_raw:
            return None
        self._last_raw = raw

        if rssi is not None:
            self.state.rssi = rssi

        is_encrypted = bool(frame_ctrl & 0x0008)
        has_mac = bool(frame_ctrl & 0x0010)
        has_cap = bool(frame_ctrl & 0x0020)
        has_obj = bool(frame_ctrl & 0x0040)
        version = (frame_ctrl >> 12) & 0x0F

        pos = 5
        mac_le = self._mac_le
        if has_mac:
            if len(raw) < pos + 6:
                return None
            mac_le = raw[pos : pos + 6]
            pos += 6

        if has_cap:
            if len(raw) < pos + 1:
                return None
            cap = raw[pos]
            pos += 1
            if cap & 0x20:
                pos += 2

        if not has_obj:
            # Idle / wake-up packet (0x5910) -> reset stabilized flag
            if self.state.stabilized:
                self.state.stabilized = False
                return self.state
            return self.state

        payload = raw[pos:]
        if is_encrypted:
            if version < 4 or len(payload) < 7:
                return None
            ciphertext = payload[:-7]
            ext_cnt = payload[-7:-4]
            mic = payload[-4:]
            nonce = mac_le + struct.pack("<HB", product_id, frame_cnt) + ext_cnt
            try:
                obj_data = self._aesccm.decrypt(nonce, ciphertext + mic, b"\x11")
            except InvalidTag:
                return None
        else:
            obj_data = payload

        updated = False
        opos = 0
        while opos + 3 <= len(obj_data):
            obj_id, obj_len = struct.unpack_from("<HB", obj_data, opos)
            opos += 3
            if opos + obj_len > len(obj_data):
                break
            obj_payload = obj_data[opos : opos + obj_len]
            opos += obj_len

            if obj_id == MIBEACON_OBJ_SCALE_S400 and obj_len == 9:
                self._parse_obj6e16(obj_payload)
                updated = True

        return self.state if updated else None

    def _parse_obj6e16(self, xobj: bytes) -> None:
        """Decode 9-byte 0x6E16 object (S400 / 4 Pro format)."""
        profile_id, data, ts = struct.unpack("<BII", xobj)
        mass = data & 0x7FF
        heart_rate = (data >> 11) & 0x7F
        impedance = data >> 18

        if mass == 0x7FF:
            mass = 0

        self.state.profile_id = profile_id
        self.state.timestamp = ts

        if mass == 0 and heart_rate == 0 and impedance == 0:
            self.state.stabilized = False
            return

        if mass != 0:
            self.state.weight = round(mass / 10.0, 2)
            # Starting a new weigh-in packet clears previous high-freq impedance
            self.state.impedance_high = None

        if 0 < heart_rate < 127:
            self.state.heart_rate = heart_rate + 50

        if mass == 0 and heart_rate == 0:
            # Packet 2: 250 kHz high-frequency impedance -> measurement stabilized
            self.state.impedance_high = round(impedance / 10.0, 1) if impedance else None
            self.state.stabilized = True
        elif impedance != 0:
            # Packet 1: 50 kHz low-frequency impedance
            self.state.impedance_low = round(impedance / 10.0, 1)
            self.state.stabilized = False
        else:
            # Weight-only measurement (e.g. wearing socks)
            self.state.impedance_low = None
            self.state.stabilized = True
