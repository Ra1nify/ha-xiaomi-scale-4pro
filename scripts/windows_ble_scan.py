"""Windows BLE scanner/decoder for Xiaomi Body Composition Scale 4 Pro.

Scans for MiBeacon (FE95) advertisements from the scale, decrypts the
encrypted 0x6E16 measurement objects with the bindkey, and prints each
packet plus the assembled weigh-in (weight / heart rate / 50+250 kHz
impedance).  Run this on a Windows PC with Bluetooth near the scale as a
diagnostic alternative to the Home Assistant Bluetooth stack.

Usage:
    set SCALE_BINDKEY=<32 hex bindkey>
    python scripts/windows_ble_scan.py [--mac 24:64:77:58:7A:07] [--duration 90]

The bindkey is read from the SCALE_BINDKEY environment variable or the
--bindkey argument; it is never hard-coded in this file.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import struct
import time

from bleak import BleakScanner
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

FE95_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"
PRODUCT_ID = 0x8C98
OBJ_SCALE = 0x6E16


def decrypt_mibeacon(raw: bytes, mac_le: bytes, cipher: AESCCM) -> bytes | None:
    """Decrypt one MiBeacon v5 service-data payload; None when not decryptable."""
    if len(raw) < 5:
        return None
    frame_ctrl, product_id, frame_cnt = struct.unpack_from("<HHB", raw, 0)
    if product_id != PRODUCT_ID:
        return None
    pos = 5
    mac_in_frame = mac_le
    if frame_ctrl & 0x0010:  # has_mac
        if len(raw) < pos + 6:
            return None
        mac_in_frame = raw[pos : pos + 6]
        pos += 6
    if frame_ctrl & 0x0020:  # has_capability
        if len(raw) < pos + 1:
            return None
        cap = raw[pos]
        pos += 1
        if cap & 0x20:
            pos += 2
    if not (frame_ctrl & 0x0040):  # no object payload (idle frame)
        return b""
    payload = raw[pos:]
    if frame_ctrl & 0x0008:  # encrypted
        if len(payload) < 7:
            return None
        ciphertext = payload[:-7]
        ext_cnt = payload[-7:-4]
        mic = payload[-4:]
        nonce = mac_in_frame + struct.pack("<HB", product_id, frame_cnt) + ext_cnt
        try:
            return cipher.decrypt(nonce, ciphertext + mic, b"\x11")
        except InvalidTag:
            return None
    return payload


def decode_objects(plain: bytes) -> list[dict]:
    """Decode MiBeacon objects; returns scale measurement dicts for 0x6E16."""
    out: list[dict] = []
    pos = 0
    while pos + 3 <= len(plain):
        obj_id, obj_len = struct.unpack_from("<HB", plain, pos)
        pos += 3
        if pos + obj_len > len(plain):
            break
        body = plain[pos : pos + obj_len]
        pos += obj_len
        if obj_id == OBJ_SCALE and obj_len == 9:
            profile_id, packed, ts = struct.unpack("<BII", body)
            mass = packed & 0x7FF
            hr_raw = (packed >> 11) & 0x7F
            imp = packed >> 18
            out.append(
                {
                    "profile_id": profile_id,
                    "timestamp": ts,
                    "weight_kg": round(mass / 10.0, 2) if mass else None,
                    "heart_rate": hr_raw + 50 if 0 < hr_raw < 127 else None,
                    "impedance": round(imp / 10.0, 1) if imp else None,
                    "is_second_packet": mass == 0 and hr_raw == 0,
                }
            )
    return out


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", default="24:64:77:58:7A:07", help="Scale MAC (empty = any FE95 device)")
    parser.add_argument("--bindkey", default=os.environ.get("SCALE_BINDKEY", ""), help="32-hex MiBeacon bindkey (or env SCALE_BINDKEY)")
    parser.add_argument("--duration", type=int, default=120, help="Scan duration seconds (0 = until Ctrl+C)")
    args = parser.parse_args()

    if len(args.bindkey) != 32:
        raise SystemExit("bindkey required: pass --bindkey <32 hex> or set SCALE_BINDKEY")
    cipher = AESCCM(bytes.fromhex(args.bindkey), tag_length=4)
    target_mac = (args.mac or "").upper()
    pending: dict = {}
    last_seen = 0.0

    def flush_pending(reason: str) -> None:
        if pending.get("weight_kg") is not None:
            print(f"WEIGH-IN ({reason}): {pending}", flush=True)
        pending.clear()

    def callback(device, adv) -> None:
        nonlocal last_seen
        raw = adv.service_data.get(FE95_UUID)
        if not raw or len(raw) < 4:
            return
        if struct.unpack_from("<H", raw, 2)[0] != PRODUCT_ID:
            return
        if target_mac and device.address.upper() != target_mac:
            return
        now = time.time()
        if pending and now - last_seen > 6:
            flush_pending("settle")
        last_seen = now
        mac_le = bytes.fromhex(target_mac.replace(":", ""))[::-1] if target_mac else bytes(6)
        plain = decrypt_mibeacon(raw, mac_le, cipher)
        stamp = time.strftime("%H:%M:%S")
        if plain is None:
            print(f"{stamp} adv addr={device.address} rssi={adv.rssi} len={len(raw)} DECRYPT-FAIL raw={raw[:16].hex()}", flush=True)
            return
        if plain == b"":
            print(f"{stamp} adv addr={device.address} rssi={adv.rssi} len={len(raw)} idle/wakeup raw={raw.hex()}", flush=True)
            return
        for meas in decode_objects(plain):
            print(f"{stamp} adv addr={device.address} rssi={adv.rssi} MEASURE {meas}", flush=True)
            if meas["is_second_packet"]:
                pending["impedance_high"] = meas["impedance"]
                flush_pending("packet2")
            else:
                pending.update(
                    weight_kg=meas["weight_kg"],
                    heart_rate=meas["heart_rate"],
                    impedance_low=meas["impedance"],
                    profile_id=meas["profile_id"],
                    timestamp=meas["timestamp"],
                )

    scanner = BleakScanner(detection_callback=callback)
    await scanner.start()
    print(f"scanning (mac={args.mac or 'any'}, duration={args.duration or 'forever'}) ...", flush=True)
    try:
        if args.duration > 0:
            await asyncio.sleep(args.duration)
        else:
            while True:
                await asyncio.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        if pending:
            flush_pending("stop")
        await scanner.stop()
    print("SCAN DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
