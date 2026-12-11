"""Windows GATT probe for Xiaomi Body Composition Scale 4 Pro.

Connects to the scale over BLE (Windows adapter), performs the Mi Home v2
LOGIN handshake with the cloud token (SCALE_TOKEN env var or --token), then
listens for live/final measurement events.  Diagnostic counterpart of the
Home Assistant coordinator's active GATT path, minus HA itself.

Usage:
    set SCALE_TOKEN=<24 hex cloud token>
    python scripts/windows_gatt_probe.py [--mac 24:64:77:58:7A:07] [--listen 60]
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
    """Load gatt.session without executing the integration __init__."""
    root_pkg = types.ModuleType("xiaomi_scale_4pro")
    root_pkg.__path__ = [PKG_DIR]  # type: ignore[attr-defined]
    sys.modules.setdefault("xiaomi_scale_4pro", root_pkg)
    gatt_pkg = types.ModuleType("xiaomi_scale_4pro.gatt")
    gatt_pkg.__path__ = [os.path.join(PKG_DIR, "gatt")]  # type: ignore[attr-defined]
    sys.modules.setdefault("xiaomi_scale_4pro.gatt", gatt_pkg)
    module = importlib.import_module("xiaomi_scale_4pro.gatt.session")
    return module.Scale4ProSession


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", default="24:64:77:58:7A:07")
    parser.add_argument("--token", default=os.environ.get("SCALE_TOKEN", ""), help="24-hex BLE token (or env SCALE_TOKEN)")
    parser.add_argument("--listen", type=int, default=60, help="Seconds to listen for events after login")
    args = parser.parse_args()
    if len(args.token) != 24:
        raise SystemExit("token required: pass --token <24 hex> or set SCALE_TOKEN")

    from bleak import BleakClient, BleakScanner

    print(f"scanning for {args.mac} ...", flush=True)
    found = {}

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
        print("PROBE RESULT: scale never seen during scan window", flush=True)
        return
    print("scale seen, connecting...", flush=True)

    Scale4ProSession = _load_session_class()
    client = BleakClient(found["device"], timeout=20)
    await client.connect()
    print("connected:", client.is_connected, flush=True)
    try:
        for svc in client.services:
            for char in svc.characteristics:
                print("char", char.uuid, char.properties, flush=True)
    except Exception as err:  # noqa: BLE001
        print("service list failed:", type(err).__name__, err, flush=True)

    session = Scale4ProSession(client, bytes.fromhex(args.token))
    try:
        await asyncio.wait_for(session.login(), timeout=20)
        print("LOGIN OK", flush=True)
    except Exception as err:  # noqa: BLE001
        print("LOGIN FAIL:", type(err).__name__, err, flush=True)
        await client.disconnect()
        return

    # Deliberately skip slow pre-loop reads (device_info/battery/unit/
    # work_mode/offline) so the listen loop is active immediately; this
    # mirrors the suspected HA coordinator timing flaw under test.
    print("skipping device_info read; entering listen loop directly", flush=True)

    print(f"listening {args.listen}s for live/final events (stand on the scale now)...", flush=True)
    deadline = asyncio.get_running_loop().time() + args.listen
    while asyncio.get_running_loop().time() < deadline:
        try:
            event = await session.next_event(timeout=5)
        except Exception as err:  # noqa: BLE001
            print("next_event error:", type(err).__name__, err, flush=True)
            break
        if event is None:
            if session.disconnected:
                print("session disconnected by device", flush=True)
                break
            continue
        print(
            "EVENT type=%s weight=%s status=%s hr=%s imp_low=%s imp_high=%s body_keys=%s"
            % (
                event.type,
                event.weight_kg,
                event.measure_status,
                event.heart_rate,
                event.impedance_low_ohm,
                event.impedance_high_ohm,
                sorted(event.body.keys()),
            ),
            flush=True,
        )
    await client.disconnect()
    print("PROBE DONE", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
