"""MIoT-Spec-over-BLE message encoding and decoding for 0x1A / 0x1B."""

from __future__ import annotations

from dataclasses import dataclass, field
import struct
from typing import Any

OP_SET_PROP = 0x00
OP_SET_PROP_REPLY = 0x01
OP_GET_PROP = 0x02
OP_GET_PROP_REPLY = 0x03
OP_PROP_CHANGED = 0x04
OP_ACTION = 0x05
OP_ACTION_REPLY = 0x06
OP_EVENT = 0x07

TYPE_BOOL = 0x0
TYPE_UINT8 = 0x1
TYPE_UINT16 = 0x3
TYPE_UINT32 = 0x5
TYPE_STRING = 0xA


@dataclass
class MiotMessage:
    """Decoded MIoT-Spec-over-BLE frame."""

    op: int
    tid: int
    siid: int | None = None
    iid: int | None = None
    code: int | None = None
    values: dict[int, Any] = field(default_factory=dict)
    properties: list[tuple[int, int, int, Any]] = field(default_factory=list)


def _encode_value(type_: int, value: Any) -> bytes:
    if type_ in (TYPE_BOOL, TYPE_UINT8):
        raw = bytes([int(value)])
    elif type_ == TYPE_UINT16:
        raw = struct.pack("<H", int(value))
    elif type_ == TYPE_UINT32:
        raw = struct.pack("<I", int(value))
    elif type_ == TYPE_STRING:
        raw = str(value).encode("utf-8")
    else:
        raw = bytes(value)
    return struct.pack("<H", (type_ << 12) | len(raw)) + raw


def _decode_value(type_: int, raw: bytes) -> Any:
    if type_ == TYPE_STRING:
        return raw.decode("utf-8", errors="replace").rstrip("\x00")
    if type_ == TYPE_BOOL:
        return bool(raw[0]) if raw else False
    if type_ in (TYPE_UINT8, TYPE_UINT16, TYPE_UINT32) or len(raw) in (1, 2, 4):
        return int.from_bytes(raw, "little")
    return raw


def build_get_properties(tid: int, props: list[tuple[int, int]]) -> bytes:
    """Build OP_GET_PROP (0x02) request for [(siid, piid), ...]."""
    body = bytes([OP_GET_PROP, len(props)])
    for siid, piid in props:
        body += struct.pack("<BH", siid, piid)
    total = 4 + len(body)
    return struct.pack("<HH", (0x2 << 12) | total, tid) + body


def build_set_properties(
    tid: int, props: list[tuple[int, int, int, Any]]
) -> bytes:
    """Build OP_SET_PROP (0x00) request for [(siid, piid, type_, value), ...]."""
    body = bytes([OP_SET_PROP, len(props)])
    for siid, piid, type_, value in props:
        body += struct.pack("<BH", siid, piid) + _encode_value(type_, value)
    total = 4 + len(body)
    return struct.pack("<HH", (0x2 << 12) | total, tid) + body


def build_action(
    tid: int, siid: int, aiid: int, args: list[tuple[int, int, Any]]
) -> bytes:
    """Build OP_ACTION (0x05) request; args are (piid, type, value)."""
    body = bytes([OP_ACTION, siid]) + struct.pack("<HB", aiid, len(args))
    for piid, type_, value in args:
        body += struct.pack("<H", piid) + _encode_value(type_, value)
    total = 4 + len(body)
    return struct.pack("<HH", (0x2 << 12) | total, tid) + body


def parse_message(data: bytes) -> MiotMessage | None:
    """Decode a MIoT-Spec-over-BLE message, or None if not a MIoT frame."""
    if len(data) < 5 or (data[1] >> 4) != 0x2:
        return None
    _, tid, op = struct.unpack_from("<HHB", data)
    msg = MiotMessage(op=op, tid=tid)
    try:
        if op == OP_ACTION_REPLY:
            (msg.code,) = struct.unpack_from("<h", data, 5)
        elif op == OP_SET_PROP_REPLY:
            count = data[5]
            pos = 6
            for _ in range(count):
                siid, piid, code = struct.unpack_from("<BHh", data, pos)
                pos += 5
                msg.properties.append((siid, piid, code, None))
            if msg.properties:
                msg.code = msg.properties[0][2]
        elif op == OP_GET_PROP_REPLY:
            count = data[5]
            pos = 6
            for _ in range(count):
                siid, piid, code = struct.unpack_from("<BHh", data, pos)
                pos += 5
                if code != 0:
                    msg.properties.append((siid, piid, code, None))
                    # Some firmware omits tl+value on error; skip remaining if <2 bytes
                    if pos + 2 <= len(data):
                        (tl,) = struct.unpack_from("<H", data, pos)
                        length = tl & 0x0FFF
                        if pos + 2 + length <= len(data):
                            pos += 2 + length
                    continue
                (tl,) = struct.unpack_from("<H", data, pos)
                pos += 2
                length = tl & 0x0FFF
                val = _decode_value(tl >> 12, data[pos : pos + length])
                pos += length
                msg.properties.append((siid, piid, code, val))
        elif op == OP_PROP_CHANGED:
            count = data[5]
            pos = 6
            for _ in range(count):
                siid, piid, tl = struct.unpack_from("<BHH", data, pos)
                pos += 5
                length = tl & 0x0FFF
                val = _decode_value(tl >> 12, data[pos : pos + length])
                pos += length
                msg.properties.append((siid, piid, 0, val))
        elif op == OP_EVENT:
            msg.siid, msg.iid, argc = struct.unpack_from("<BHB", data, 5)
            pos = 9
            for _ in range(argc):
                piid, tl = struct.unpack_from("<HH", data, pos)
                pos += 4
                length = tl & 0x0FFF
                msg.values[piid] = _decode_value(tl >> 12, data[pos : pos + length])
                pos += length
    except struct.error:
        return None
    return msg
