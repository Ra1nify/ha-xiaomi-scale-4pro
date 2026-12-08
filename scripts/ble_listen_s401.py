import asyncio
import json
import os
import struct
import time
from datetime import datetime
from Crypto.Cipher import AES
from bleak import BleakScanner

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS_PATH = str(ROOT / "captures" / "scale_keys.json")
LOG_PATH = str(ROOT / "captures" / "ble_packets.jsonl")
FE95_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"
TARGET_PID = 0x8C98  # 35992 (xiaomi.scales.s401)


def load_config():
    with open(KEYS_PATH, "r", encoding="utf-8") as f:
        items = json.load(f)
    for item in items:
        if item.get("model") == "xiaomi.scales.s401":
            mac = item["mac"].upper()
            bindkey = bytes.fromhex(item["beaconkey"])
            return mac, bindkey
    raise RuntimeError("xiaomi.scales.s401 not found in scale_keys.json")


def decode_s400_object(obj_id: int, payload: bytes):
    """Reference decoder based on Xiaomi S400 (MJTZC01YM) MiBeacon format."""
    info = {}
    if obj_id == 0x6E16 and len(payload) == 9:
        # S400 0x6E16 layout: profile_id (1B), packed_data (4B LE), timestamp? or similar
        profile_id = payload[0]
        data_int = int.from_bytes(payload[1:5], "little")
        # S400 bitfields in data_int (from xiaomi-ble):
        # mass = (data_int & 0x7FF) -> / 10.0 kg
        # heart_rate = ((data_int >> 11) & 0x7F) + 50
        # impedance = (data_int >> 18) -> / 10.0 ohm (if mass != 0 -> high freq, else low freq)
        mass_raw = data_int & 0x7FF
        hr_raw = (data_int >> 11) & 0x7F
        imp_raw = data_int >> 18
        info["s400_guess"] = {
            "profile_id": profile_id,
            "mass_raw": mass_raw,
            "mass_kg": round(mass_raw / 10.0, 2) if mass_raw else 0.0,
            "heart_rate_bpm": (hr_raw + 50) if 0 < hr_raw < 127 else None,
            "impedance_raw": imp_raw,
            "impedance_ohm": round(imp_raw / 10.0, 1) if imp_raw else None,
            "extra_tail_hex": payload[5:].hex(),
        }
    elif obj_id == 0x4818 and len(payload) >= 2:
        info["note"] = "Object 0x4818"
    return info


def parse_mibeacon(raw: bytes, device_mac: str, bindkey: bytes):
    if len(raw) < 5:
        return {"error": f"too short ({len(raw)}B)", "raw_hex": raw.hex()}

    frame_ctrl, product_id, frame_cnt = struct.unpack_from("<HHB", raw, 0)
    is_encrypted = bool(frame_ctrl & 0x0008)
    has_mac = bool(frame_ctrl & 0x0010)
    has_cap = bool(frame_ctrl & 0x0020)
    has_obj = bool(frame_ctrl & 0x0040)
    version = (frame_ctrl >> 12) & 0x0F

    pos = 5
    mac_bytes_le = bytes.fromhex(device_mac.replace(":", ""))[::-1]
    if has_mac:
        if len(raw) < pos + 6:
            return {"error": "truncated mac", "raw_hex": raw.hex()}
        mac_bytes_le = raw[pos : pos + 6]
        pos += 6

    cap = None
    if has_cap:
        if len(raw) < pos + 1:
            return {"error": "truncated cap", "raw_hex": raw.hex()}
        cap = raw[pos]
        pos += 1
        if cap & 0x20:
            pos += 2  # IO capability

    res = {
        "frame_ctrl": f"0x{frame_ctrl:04x}",
        "version": version,
        "product_id": product_id,
        "product_id_hex": f"0x{product_id:04x}",
        "frame_cnt": frame_cnt,
        "is_encrypted": is_encrypted,
        "has_mac": has_mac,
        "has_cap": has_cap,
        "has_obj": has_obj,
        "raw_hex": raw.hex(),
    }

    if not has_obj:
        return res

    payload = raw[pos:]
    if is_encrypted:
        if version >= 4:
            if len(payload) < 7:
                res["error"] = f"encrypted payload too short ({len(payload)}B)"
                return res
            ciphertext = payload[:-7]
            ext_cnt = payload[-7:-4]
            mic = payload[-4:]
            nonce = mac_bytes_le + struct.pack("<HB", product_id, frame_cnt) + ext_cnt
            try:
                cipher = AES.new(bindkey, AES.MODE_CCM, nonce=nonce, mac_len=4)
                cipher.update(b"\x11")
                decrypted = cipher.decrypt_and_verify(ciphertext, mic)
                res["decrypted_hex"] = decrypted.hex()
                res["decrypt_ok"] = True
                obj_data = decrypted
            except Exception as e:
                res["decrypt_ok"] = False
                res["decrypt_error"] = str(e)
                return res
        else:
            res["decrypt_error"] = f"unsupported MiBeacon version {version}"
            return res
    else:
        obj_data = payload

    # Parse MiBeacon object(s): [obj_id: 2B LE][obj_len: 1B][obj_payload: obj_len B]
    objs = []
    opos = 0
    while opos + 3 <= len(obj_data):
        oid, olen = struct.unpack_from("<HB", obj_data, opos)
        opos += 3
        opay = obj_data[opos : opos + olen]
        opos += olen
        oentry = {
            "obj_id": f"0x{oid:04x}",
            "len": olen,
            "payload_hex": opay.hex(),
        }
        oentry.update(decode_s400_object(oid, opay))
        objs.append(oentry)
    res["objects"] = objs
    return res


async def main(duration: int = 120):
    target_mac, bindkey = load_config()
    print(f"Target MAC: {target_mac} | Expected PID: 0x{TARGET_PID:04X} ({TARGET_PID})", flush=True)
    print(f"Listening for {duration}s... Please step on the scale now!", flush=True)

    seen_packets = set()
    count = 0

    def callback(device, adv_data):
        nonlocal count
        mac = (device.address or "").upper()
        sd = adv_data.service_data or {}
        fe95 = sd.get(FE95_UUID)
        if mac != target_mac and not (fe95 and len(fe95) >= 4 and struct.unpack_from("<H", fe95, 2)[0] == TARGET_PID):
            return

        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        if not fe95:
            print(f"[{now}] MAC={mac} RSSI={adv_data.rssi} (no 0xFE95 service_data, name={device.name})", flush=True)
            return

        pkt_key = fe95.hex()
        if pkt_key in seen_packets:
            return
        seen_packets.add(pkt_key)
        count += 1

        parsed = parse_mibeacon(fe95, mac, bindkey)
        parsed["ts"] = now
        parsed["mac"] = mac
        parsed["rssi"] = adv_data.rssi

        with open(LOG_PATH, "a", encoding="utf-8") as lf:
            lf.write(json.dumps(parsed, ensure_ascii=False) + "\n")

        print(f"\n[{now}] #{count} RSSI={adv_data.rssi} PID={parsed.get('product_id_hex')} cnt={parsed.get('frame_cnt')} enc={parsed.get('is_encrypted')} ok={parsed.get('decrypt_ok')}", flush=True)
        print(f"  RAW: {parsed.get('raw_hex')}", flush=True)
        if "decrypted_hex" in parsed:
            print(f"  DEC: {parsed['decrypted_hex']}", flush=True)
        if "objects" in parsed:
            for o in parsed["objects"]:
                print(f"  OBJ {o['obj_id']} ({o['len']}B): {o['payload_hex']}", flush=True)
                if "s400_guess" in o:
                    print(f"      S400_GUESS: {o['s400_guess']}", flush=True)
        if "decrypt_error" in parsed:
            print(f"  ERR: {parsed['decrypt_error']}", flush=True)

    scanner = BleakScanner(detection_callback=callback)
    await scanner.start()
    try:
        await asyncio.sleep(duration)
    finally:
        await scanner.stop()
    print(f"\nDone. Captured {count} unique FE95 packets -> {LOG_PATH}", flush=True)


if __name__ == "__main__":
    import sys
    dur = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    asyncio.run(main(dur))
