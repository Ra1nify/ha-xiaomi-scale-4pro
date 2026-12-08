"""Standalone Windows BLE GATT test script for Xiaomi Scale 4 Pro (MJTZC05YM)."""

import asyncio
import importlib.util
import json
import pathlib
import sys
import types

from bleak import BleakClient, BleakScanner

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS_PATH = str(ROOT / "captures" / "scale_keys.json")
PKG_DIR = ROOT / "custom_components" / "xiaomi_scale_4pro"
GATT_DIR = PKG_DIR / "gatt"

# Load gatt submodules directly without importing Home Assistant
pkg = types.ModuleType("xiaomi_scale_4pro")
pkg.__path__ = [str(PKG_DIR)]
sys.modules["xiaomi_scale_4pro"] = pkg
gpkg = types.ModuleType("xiaomi_scale_4pro.gatt")
gpkg.__path__ = [str(GATT_DIR)]
sys.modules["xiaomi_scale_4pro.gatt"] = gpkg

for name in ("protocol", "crypto", "auth", "miot", "offline", "session"):
    spec = importlib.util.spec_from_file_location(
        f"xiaomi_scale_4pro.gatt.{name}", GATT_DIR / f"{name}.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"xiaomi_scale_4pro.gatt.{name}"] = mod
    spec.loader.exec_module(mod)

from xiaomi_scale_4pro.gatt.session import Scale4ProSession  # noqa: E402


async def main() -> None:
    keys = json.load(open(KEYS_PATH, encoding="utf-8"))[0]
    mac = keys["mac"].upper()
    token = bytes.fromhex(keys["token"])
    print(f"Scanning for {mac}... Please step on or wake up the scale!", flush=True)

    device = await BleakScanner.find_device_by_address(mac, timeout=45.0)
    if device is None:
        print("Scale not found within timeout.", flush=True)
        return

    print(f"Found {device.address} ({device.name}), connecting...", flush=True)
    session = None

    def on_disc(_client):
        print("Disconnected from scale.", flush=True)
        if session is not None:
            session.mark_disconnected()

    async with BleakClient(device, disconnected_callback=on_disc) as client:
        session = Scale4ProSession(client, token)
        print("Running Mi Home v2 LOGIN handshake...", flush=True)
        await session.login()
        print("LOGIN OK!", flush=True)

        batt = await session.read_battery(timeout=4.0)
        print(f"Battery (siid=13, piid=10): {batt}", flush=True)

        records = await session.request_offline_data(timeout=8.0)
        print(f"Offline records fetched (non-destructive): {len(records)}", flush=True)
        for r in records[-3:]:
            print(
                f"  idx={r.index} user={r.profile_id} weight={r.weight_kg}kg "
                f"hr={r.heart_rate} imp_low={r.impedance_low_ohm} imp_high={r.impedance_high_ohm} "
                f"body={r.body}",
                flush=True,
            )

        print("Listening for live events (20s)...", flush=True)
        while not session.disconnected:
            ev = await session.next_event(timeout=20.0)
            if ev is None:
                break
            print(f"EVENT: {ev}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
