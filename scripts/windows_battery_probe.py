"""Windows GATT battery probe for Xiaomi Body Composition Scale 4 Pro.

Connects during an idle/charging window, logs in, and reads the battery
property (plus device-info/unit for contrast), printing every raw MIoT
property value seen.  Use while the scale is plugged in and idle to
determine whether the battery property replies at all and in what format.

Usage:
    set SCALE_TOKEN=<24 hex cloud token>
    python scripts/windows_battery_probe.py [--mac 24:64:77:58:7A:07]
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import logging
import os
import sys
import types

logging.basicConfig(level=logging.WARNING)
logging.getLogger("xiaomi_scale_4pro.gatt").setLevel(logging.DEBUG)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_DIR = os.path.join(ROOT, "custom_components", "xiaomi_scale_4pro")


def _load_session_class():
    root_pkg = types.ModuleType("xiaomi_scale_4pro")
    root_pkg.__path__ = [PKG_DIR]  # type: ignore[attr-defined]
    sys.modules.setdefault("xiaomi_scale_4pro", root_pkg)
    gatt_pkg = types.ModuleType("xiaomi_scale_4pro.gatt")
    gatt_pkg.__path__ = [os.path.join(PKG_DIR, "gatt")]  # type: ignore[attr-defined]
    sys.modules.setdefault("xiaomi_scale_4pro.gatt", gatt_pkg)
    module = importlib.import_module("xiaomi_scale_4pro.gatt.session")
    return module


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", default="24:64:77:58:7A:07")
    parser.add_argument(
        "--token",
        default=os.environ.get("SCALE_TOKEN", ""),
        help="24-hex BLE token (or env SCALE_TOKEN)",
    )
    args = parser.parse_args()
    if len(args.token) != 24:
        raise SystemExit("token required: pass --token <24 hex> or set SCALE_TOKEN")

    from bleak import BleakClient, BleakScanner

    print(f"scanning for {args.mac} ...", flush=True)
    found: dict = {}

    def detect(device, adv) -> None:
        if device.address.upper() == args.mac.upper():
            found.setdefault("device", device)

    scanner = BleakScanner(detection_callback=detect)
    await scanner.start()
    for _ in range(120):
        if "device" in found:
            break
        await asyncio.sleep(0.5)
    await scanner.stop()
    if "device" not in found:
        print("BATTERY PROBE RESULT: scale never seen during scan window", flush=True)
        return
    print("scale seen, connecting...", flush=True)

    session_mod = _load_session_class()
    client = BleakClient(found["device"], timeout=20)
    await client.connect()
    print("connected:", client.is_connected, flush=True)

    session = session_mod.Scale4ProSession(client, bytes.fromhex(args.token))
    try:
        await asyncio.wait_for(session.login(), timeout=20)
        print("LOGIN OK", flush=True)
    except Exception as err:  # noqa: BLE001
        print("LOGIN FAIL:", type(err).__name__, err, flush=True)
        await client.disconnect()
        return

    try:
        info = await session.read_device_info(timeout=10)
        print("device_info:", info, flush=True)
    except Exception as err:  # noqa: BLE001
        print("device_info failed:", type(err).__name__, err, flush=True)

    # Combined read for contrast: battery + firmware + unit in one request.
    try:
        event = await session._get_properties(
            [
                (session_mod.SIID_BATTERY, session_mod.PIID_BATTERY_LEVEL),
                (session_mod.SIID_DEVICE_INFO, session_mod.PIID_FIRMWARE_VERSION),
                (session_mod.SIID_SCALE_SETTINGS, session_mod.PIID_UNIT),
            ],
            timeout=10,
        )
        print("combined props event:", event.type if event else None, flush=True)
        if event is not None and event.miot is not None:
            print("combined raw properties:", event.miot.properties, flush=True)
        if event is not None:
            print(
                "combined parsed: battery=%s unit=%s fw=%s"
                % (event.battery_status, event.unit_code, event.sw_version),
                flush=True,
            )
    except Exception as err:  # noqa: BLE001
        print("combined read failed:", type(err).__name__, err, flush=True)

    try:
        batt = await session.read_battery(timeout=10)
        print("read_battery(10s):", batt, flush=True)
    except Exception as err:  # noqa: BLE001
        print("read_battery failed:", type(err).__name__, err, flush=True)

    await client.disconnect()
    print("BATTERY PROBE DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
