"""Authenticated GATT session for Xiaomi Scale 4 Pro (MJTZC05YM)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from typing import Any

from .auth import NotifyHub, login
from .crypto import SessionKeys, decrypt_cmtp, encrypt_for_device
from .miot import (
    OP_ACTION_REPLY,
    OP_EVENT,
    OP_GET_PROP_REPLY,
    OP_PROP_CHANGED,
    OP_SET_PROP_REPLY,
    TYPE_BOOL,
    TYPE_STRING,
    TYPE_UINT8,
    MiotMessage,
    build_action,
    build_get_properties,
    build_set_properties,
    parse_message,
)
from .offline import (
    EIID_COUNT,
    EIID_RECORDS,
    FINAL_EVENT_FIELDS,
    SIID_OFFLINE,
    StoredRecord,
    build_offline_request,
    decode_body_fields,
    parse_records,
)
from .protocol import AVCTP, AVDTP, CMTP, RCV_OK, RCV_RDY, UPNP, VEND1A, VEND1C

_LOGGER = logging.getLogger(__name__)

NOTIFY_UUIDS = (UPNP, AVDTP, AVCTP, VEND1A, CMTP, VEND1C)
_DISCONNECTED = b""

# MIoT Spec SIIDs / PIIDs / EIIDs from official s401 plugin (mod_10967.js)
SIID_DEVICE_INFO = 1
PIID_FIRMWARE_VERSION = 4
PIID_SERIAL_NUMBER = 5

SIID_SCALE_SETTINGS = 2
PIID_UNIT = 1
PIID_HEART_RATE_SW = 2

SIID_SPECIAL_MODE = 10
PIID_WORK_MODE = 1
PIID_LONG_CONNECTION = 5
AIID_WAKEUP = 1
EIID_BABY_MEASURE = 1
EIID_BALANCE_MEASURE = 2
EIID_PET_HOLD_MEASURE = 3

SIID_DEVICE_CONTROL = 13
EIID_UNIT_STATUS = 1

# Official MIOT spec (xiaomi.scales.s401): service 15 "battery" carries the
# readable battery-level property 1107 (0=Fully, 1=Low, 2=Exhausted) and the
# low-battery event 1001.  NB: service 13 property 10 is also named
# "battery" but has no read access (sync-info snapshot only) and the device
# silently ignores get-prop requests containing it.
SIID_BATTERY = 15
PIID_BATTERY_LEVEL = 1107
EIID_BATTERY_STATUS = 1001


@dataclass
class ScaleGattEvent:
    """Decoded frame received over CMTP (0x001B)."""

    type: str
    weight_kg: float | None = None
    stable: bool = False
    measure_status: int | None = None
    data_status: int = 0
    heart_rate: int | None = None
    impedance_low_ohm: float | None = None
    impedance_high_ohm: float | None = None
    profile_id: int | None = None
    timestamp: int | None = None
    battery_status: int | None = None
    unit_code: int | None = None
    work_mode_code: int | None = None
    sw_version: str | None = None
    serial_number: str | None = None
    duration_s: float | None = None
    body: dict[str, Any] = field(default_factory=dict)
    fields: list[str] = field(default_factory=list)
    plaintext: bytes = b""
    miot: MiotMessage | None = None


def _int(value: str) -> int | None:
    value = value.strip()
    return int(value) if value.lstrip("-").isdigit() else None


def _safe_int(value: object) -> int | None:
    """Best-effort int conversion for MIoT property values."""
    try:
        return int(float(value)) if isinstance(value, str) else int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _div10(value: int | None) -> float | None:
    return round(value / 10.0, 1) if value is not None else None


def _div100(value: int | None) -> float | None:
    return round(value / 100.0, 2) if value is not None else None


def parse_cmtp_payload(plaintext: bytes) -> ScaleGattEvent:
    """Parse decrypted CMTP plaintext into a structured ScaleGattEvent."""
    msg = parse_message(plaintext)
    if msg is not None:
        if msg.op == OP_ACTION_REPLY:
            return ScaleGattEvent(type="action_reply", plaintext=plaintext, miot=msg)
        if msg.op == OP_SET_PROP_REPLY:
            return ScaleGattEvent(type="set_prop_reply", plaintext=plaintext, miot=msg)
        if msg.op in (OP_GET_PROP_REPLY, OP_PROP_CHANGED):
            batt = None
            unit = None
            work_mode = None
            sw_ver = None
            sn = None
            for siid, piid, code, val in msg.properties:
                if code != 0:
                    continue
                if siid == SIID_DEVICE_INFO and piid == PIID_FIRMWARE_VERSION:
                    sw_ver = str(val)
                elif siid == SIID_DEVICE_INFO and piid == PIID_SERIAL_NUMBER:
                    sn = str(val)
                elif siid == SIID_BATTERY and piid == PIID_BATTERY_LEVEL:
                    batt = _safe_int(val)
                elif siid == SIID_DEVICE_CONTROL and piid == 10:
                    # Sync-info battery snapshot (no direct read access);
                    # accept it if it ever arrives via a sync reply.
                    batt = _safe_int(val)
                elif siid == SIID_SCALE_SETTINGS and piid == PIID_UNIT:
                    unit = _safe_int(val)
                elif siid == SIID_SPECIAL_MODE and piid == PIID_WORK_MODE:
                    work_mode = _safe_int(val)
            return ScaleGattEvent(
                type="prop_reply" if msg.op == OP_GET_PROP_REPLY else "prop_changed",
                battery_status=batt,
                unit_code=unit,
                work_mode_code=work_mode,
                sw_version=sw_ver,
                serial_number=sn,
                plaintext=plaintext,
                miot=msg,
            )
        if msg.op == OP_EVENT:
            if msg.siid == SIID_OFFLINE:
                kind = {
                    EIID_RECORDS: "offline_records",
                    EIID_COUNT: "offline_count",
                }.get(msg.iid, "raw")
                return ScaleGattEvent(type=kind, plaintext=plaintext, miot=msg)
            if msg.siid == SIID_BATTERY and msg.iid == EIID_BATTERY_STATUS:
                batt_val = next(iter(msg.values.values()), None)
                return ScaleGattEvent(
                    type="battery",
                    battery_status=int(batt_val) if isinstance(batt_val, int) else None,
                    plaintext=plaintext,
                    miot=msg,
                )
            if msg.siid == SIID_DEVICE_CONTROL and msg.iid == EIID_UNIT_STATUS:
                unit_val = next(iter(msg.values.values()), None)
                return ScaleGattEvent(
                    type="unit_status",
                    unit_code=int(unit_val) if isinstance(unit_val, int) else None,
                    plaintext=plaintext,
                    miot=msg,
                )
            if msg.siid == SIID_SPECIAL_MODE and msg.iid in (
                EIID_BABY_MEASURE,
                EIID_BALANCE_MEASURE,
                EIID_PET_HOLD_MEASURE,
            ):
                return _parse_special_mode_event(msg, plaintext)

    idx = plaintext.find(b"\xa0")
    if idx < 0:
        return ScaleGattEvent(type="raw", plaintext=plaintext, miot=msg)

    text = plaintext[idx + 1 :].decode("ascii", errors="replace").rstrip("\x00").strip()
    parts = text.split(",")

    if len(parts) == 2:
        # event.8.1 MeasureRealtime: "<weight_x100>,<MeasureStatus>"
        # MeasureStatus: 0=measuring, 1=locked, 2=heart_rate, 3=overweight, 4=timeout, 5=small_object
        status_code = _int(parts[1])
        return ScaleGattEvent(
            type="live",
            weight_kg=_div100(_int(parts[0])),
            stable=status_code in (1, 2, 5),
            measure_status=status_code,
            fields=parts,
            plaintext=plaintext,
            miot=msg,
        )
    if len(parts) >= FINAL_EVENT_FIELDS:
        try:
            nums = [int(p.strip()) for p in parts]
        except ValueError:
            return ScaleGattEvent(
                type="raw", fields=parts, plaintext=plaintext, miot=msg
            )
        hr = nums[4] if 30 <= nums[4] <= 230 else None
        imp_low = _div10(nums[30]) if nums[30] else None
        imp_high = _div10(nums[31]) if nums[31] else None
        return ScaleGattEvent(
            type="final",
            profile_id=nums[1] or None,
            weight_kg=_div100(nums[3]),
            stable=True,
            measure_status=1,
            data_status=nums[5],
            heart_rate=hr,
            timestamp=nums[6],
            impedance_low_ohm=imp_low,
            impedance_high_ohm=imp_high,
            body=decode_body_fields(nums, offset=0),
            fields=parts,
            plaintext=plaintext,
            miot=msg,
        )
    return ScaleGattEvent(type="raw", fields=parts, plaintext=plaintext, miot=msg)


def _parse_special_mode_event(msg: MiotMessage, plaintext: bytes) -> ScaleGattEvent:
    kind = {
        EIID_BABY_MEASURE: "baby_measure",
        EIID_BALANCE_MEASURE: "balance_measure",
        EIID_PET_HOLD_MEASURE: "pet_measure",
    }[msg.iid]
    raw_str = next((v for v in msg.values.values() if isinstance(v, str)), "")
    parts = [p.strip() for p in raw_str.split(",") if p.strip()] if raw_str else []
    weight_kg = None
    duration_s = None
    status = None
    if parts:
        first = _int(parts[0])
        second = _int(parts[1]) if len(parts) > 1 else None
        if kind == "balance_measure":
            duration_s = float(first) if first is not None else None
            status = second
        else:
            weight_kg = _div100(first)
            status = second
    return ScaleGattEvent(
        type=kind,
        weight_kg=weight_kg,
        duration_s=duration_s,
        measure_status=status,
        fields=parts,
        plaintext=plaintext,
        miot=msg,
    )


class CmtpAssembler:
    """Reassembles multi-frame CMTP messages."""

    def __init__(self) -> None:
        self.expected = 0
        self.buf = b""
        self.parcel_type: int | None = None

    def feed(self, data: bytes) -> tuple[bytes | None, bytes | None]:
        """Feed one notification packet; return (ack_bytes, complete_ciphertext)."""
        if len(data) >= 6 and data[:3] == b"\x00\x00\x00" and data[5] == 0:
            self.expected = data[4]
            self.parcel_type = data[3]
            self.buf = b""
            return RCV_RDY, None
        if len(data) >= 2 and data[1] == 0 and self.expected > 0:
            self.buf += data[2:]
            if data[0] >= self.expected:
                full = self.buf
                self.expected = 0
                self.buf = b""
                return RCV_OK, full
        return None, None


class Scale4ProSession:
    """Authenticated BLE GATT session over a connected BleakClient."""

    def __init__(self, client: Any, token: bytes) -> None:
        self.client = client
        self.token = token
        self.hub = NotifyHub()
        self.keys: SessionKeys | None = None
        self._assembler = CmtpAssembler()
        self._pending: list[ScaleGattEvent] = []
        self.disconnected = False
        self._tx_counter = 1
        self._tid = 1

    def _next_tid(self) -> int:
        tid = self._tid
        self._tid = (self._tid % 0xFFFF) + 1
        return tid

    async def login(self) -> None:
        """Subscribe to GATT notifications and perform Mi Home v2 LOGIN."""
        for uuid in NOTIFY_UUIDS:
            try:
                await self.client.start_notify(uuid, self.hub.make_callback(uuid))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Notify subscribe %s skipped: %s", uuid[4:8], err)
        await asyncio.sleep(0.25)
        self.keys = await login(self.client, self.token, self.hub)

    def mark_disconnected(self) -> None:
        """Signal session disconnect to unblock any pending reader."""
        self.disconnected = True
        self.hub.queue(CMTP).put_nowait(_DISCONNECTED)

    async def next_event(self, timeout: float) -> ScaleGattEvent | None:
        """Return the next decoded CMTP event, or None on timeout/disconnect."""
        if self._pending:
            return self._pending.pop(0)
        return await self._read_event(asyncio.get_running_loop().time() + timeout)

    async def _read_event(self, deadline: float) -> ScaleGattEvent | None:
        assert self.keys is not None
        q = self.hub.queue(CMTP)
        loop = asyncio.get_running_loop()
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0 or self.disconnected:
                return None
            try:
                data = await asyncio.wait_for(q.get(), timeout=remaining)
            except TimeoutError:
                return None
            if data == _DISCONNECTED and self.disconnected:
                return None
            ack, full = self._assembler.feed(data)
            if ack is not None:
                await self.client.write_gatt_char(CMTP, ack, response=False)
            if full is None:
                continue
            plaintext = decrypt_cmtp(self.keys, full)
            if plaintext is None:
                _LOGGER.warning("Failed to decrypt CMTP payload")
                continue
            _LOGGER.debug("CMTP plaintext: %s", plaintext.hex(" "))
            return parse_cmtp_payload(plaintext)

    async def send(self, plaintext: bytes, timeout: float = 5.0) -> None:
        """Encrypt and transmit a MIoT Spec message on VEND1A (0x001A)."""
        assert self.keys is not None
        payload = encrypt_for_device(self.keys, self._tx_counter, plaintext)
        self._tx_counter += 1
        frames = [payload[i : i + 18] for i in range(0, len(payload), 18)]
        ptype = (
            self._assembler.parcel_type
            if self._assembler.parcel_type is not None
            else 0x00
        )
        q = self.hub.queue(VEND1A)
        while not q.empty():
            q.get_nowait()

        await self.client.write_gatt_char(
            VEND1A, bytes([0, 0, 0, ptype, len(frames), 0]), response=False
        )
        if (rdy := await asyncio.wait_for(q.get(), timeout)) != RCV_RDY:
            raise TimeoutError(f"Expected RCV_RDY on 0x1A, got {rdy.hex()}")
        for n, chunk in enumerate(frames, 1):
            await self.client.write_gatt_char(
                VEND1A, n.to_bytes(2, "little") + chunk, response=False
            )
            await asyncio.sleep(0.02)
        if (ok := await asyncio.wait_for(q.get(), timeout)) != RCV_OK:
            raise TimeoutError(f"Expected RCV_OK on 0x1A, got {ok.hex()}")

    async def _get_properties(
        self, props: list[tuple[int, int]], timeout: float = 4.0
    ) -> ScaleGattEvent | None:
        """Send OP_GET_PROP for (siid, piid) pairs and await the prop_reply."""
        tid = self._next_tid()
        await self.send(build_get_properties(tid, props), timeout=timeout)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            event = await self._read_event(deadline)
            if event is None:
                return None
            if event.type == "prop_reply":
                return event
            self._pending.append(event)

    async def read_device_info(
        self, timeout: float = 4.0
    ) -> tuple[str | None, str | None]:
        """Read firmware version (siid=1, piid=4) and serial number (siid=1, piid=5)."""
        event = await self._get_properties(
            [
                (SIID_DEVICE_INFO, PIID_FIRMWARE_VERSION),
                (SIID_DEVICE_INFO, PIID_SERIAL_NUMBER),
            ],
            timeout=timeout,
        )
        if event is None:
            return None, None
        return event.sw_version, event.serial_number

    async def _set_property(
        self, siid: int, piid: int, type_: int, value: Any, timeout: float = 4.0
    ) -> int | None:
        """Send OP_SET_PROP (0x00) and await OP_SET_PROP_REPLY (0x01) result code."""
        tid = self._next_tid()
        await self.send(
            build_set_properties(tid, [(siid, piid, type_, value)]),
            timeout=timeout,
        )
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            event = await self._read_event(deadline)
            if event is None:
                _LOGGER.warning(
                    "GATT SetProperty siid=%d piid=%d val=%r: no reply before timeout",
                    siid,
                    piid,
                    value,
                )
                return None
            if event.type == "set_prop_reply" and event.miot and event.miot.tid == tid:
                code = event.miot.code
                if code == 0:
                    _LOGGER.info(
                        "GATT SetProperty siid=%d piid=%d val=%r succeeded (code=0)",
                        siid,
                        piid,
                        value,
                    )
                else:
                    _LOGGER.warning(
                        "GATT SetProperty siid=%d piid=%d val=%r rejected (code=%s)",
                        siid,
                        piid,
                        value,
                        code,
                    )
                return code
            self._pending.append(event)

    async def set_long_connection(
        self, enabled: bool, timeout: float = 4.0
    ) -> int | None:
        """Toggle fast reconnection / always-active BLE mode (siid=10, piid=5)."""
        return await self._set_property(
            SIID_SPECIAL_MODE, PIID_LONG_CONNECTION, TYPE_BOOL, enabled, timeout=timeout
        )

    async def read_battery(self, timeout: float = 4.0) -> int | None:
        """Read battery level enum (0=Fully, 1=Low, 2=Exhausted; siid=15, piid=1107)."""
        event = await self._get_properties(
            [(SIID_BATTERY, PIID_BATTERY_LEVEL)], timeout=timeout
        )
        if event is None:
            return None
        if event.battery_status is None and event.miot:
            _LOGGER.debug(
                "read_battery returned no value (props=%s)",
                event.miot.properties,
            )
        return event.battery_status

    async def read_unit(self, timeout: float = 4.0) -> int | None:
        """Read current display unit (1=kg, 2=lb, 3=jin; siid=2, piid=1)."""
        event = await self._get_properties(
            [(SIID_SCALE_SETTINGS, PIID_UNIT)], timeout=timeout
        )
        return event.unit_code if event is not None else None

    async def read_work_mode(self, timeout: float = 4.0) -> int | None:
        """Read current work mode (0=regular, 1=baby, ...; siid=10, piid=1)."""
        event = await self._get_properties(
            [(SIID_SPECIAL_MODE, PIID_WORK_MODE)], timeout=timeout
        )
        return event.work_mode_code if event is not None else None

    async def reply_offline_idxs(self, idxs: list[int], timeout: float = 5.0) -> None:
        """Acknowledge/delete specific offline record indices (siid=9, aiid=2, piid=2)."""
        if not idxs:
            return
        tid = self._next_tid()
        payload = ",".join(str(i) for i in idxs)
        await self.send(
            build_action(tid, SIID_OFFLINE, 2, [(2, TYPE_STRING, payload)]),
            timeout=timeout,
        )
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            event = await self._read_event(deadline)
            if event is None or event.type == "action_reply":
                return
            self._pending.append(event)

    async def set_unit(self, unit_code: int, timeout: float = 4.0) -> int | None:
        """Set scale display unit (1=kg, 2=lb, 3=jin; siid=2, piid=1)."""
        return await self._set_property(
            SIID_SCALE_SETTINGS, PIID_UNIT, TYPE_UINT8, unit_code, timeout=timeout
        )

    async def set_heart_rate_switch(
        self, enabled: bool, timeout: float = 4.0
    ) -> int | None:
        """Toggle heart rate measurement on the scale (siid=2, piid=2)."""
        return await self._set_property(
            SIID_SCALE_SETTINGS,
            PIID_HEART_RATE_SW,
            TYPE_BOOL,
            enabled,
            timeout=timeout,
        )

    async def set_work_mode(self, mode_code: int, timeout: float = 4.0) -> int | None:
        """Set scale work mode (0=regular, 1=baby, 2=balance, 3=visitor, 5=pet_hold)."""
        return await self._set_property(
            SIID_SPECIAL_MODE, PIID_WORK_MODE, TYPE_UINT8, mode_code, timeout=timeout
        )

    async def wakeup(self, timeout: float = 4.0) -> None:
        """Send keepalive/wakeup action (siid=10, aiid=1)."""
        tid = self._next_tid()
        await self.send(
            build_action(tid, SIID_SPECIAL_MODE, AIID_WAKEUP, []), timeout=timeout
        )

    async def request_offline_data(self, timeout: float = 10.0) -> list[StoredRecord]:
        """Fetch stored weigh-ins from the scale without deleting them."""
        tid = self._next_tid()
        await self.send(build_offline_request(tid), timeout=timeout)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        expected: int | None = None
        text_parts: list[str] = []
        records: list[StoredRecord] = []

        while True:
            event = await self._read_event(deadline)
            if event is None:
                break
            if event.type == "action_reply":
                if event.miot and event.miot.code:
                    raise RuntimeError(
                        f"request-offline-data failed: code={event.miot.code}"
                    )
            elif event.type == "offline_count":
                expected = event.miot.values.get(3) if event.miot else None
                if expected == 0:
                    break
            elif event.type == "offline_records":
                text_parts.append(
                    str(event.miot.values.get(1, "")) if event.miot else ""
                )
                records = parse_records("_".join(text_parts))
                if expected is None or len(records) >= expected:
                    deadline = min(
                        deadline, loop.time() + (1.5 if expected is None else 0.0)
                    )
            else:
                self._pending.append(event)
        return records
