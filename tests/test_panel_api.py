"""Unit tests for panel websocket authorization decisions."""

from types import SimpleNamespace

import ha_stubs
from conftest import load_module

ha_stubs.install()
panel_api = load_module("panel_api")
security = load_module("security")


def _coordinator(pin_enabled: bool):
    coordinator_mod = load_module("coordinator")
    hass = ha_stubs.FakeHass()

    class _Entry:
        entry_id = "test_entry_id"
        unique_id = "24:64:77:AA:BB:CC"

        def __init__(self) -> None:
            self.data = {
                "mac": "24:64:77:AA:BB:CC",
                "bindkey": "00112233445566778899aabbccddeeff",
                "ble_token": "",
            }
            self.options: dict = {}
            self.subentries: dict = {}

    coordinator = coordinator_mod.Scale4ProCoordinator(hass, _Entry())
    coordinator._hass_for_test = hass
    if pin_enabled:
        record = security.new_pin_record("1234")
        coordinator._pin_enabled = True
        coordinator._pin_salt = record["pin_salt"]
        coordinator._pin_hash = record["pin_hash"]
    return coordinator


def _connection(is_admin: bool):
    return SimpleNamespace(user=SimpleNamespace(is_admin=is_admin))


def test_authorize_normal_and_destructive():
    coordinator = _coordinator(pin_enabled=True)
    admin = _connection(is_admin=True)
    member = _connection(is_admin=False)

    # Normal operation: PIN (or token) suffices, admin not required.
    assert panel_api._authorize(member, {"pin": "1234"}, coordinator) is None
    assert panel_api._authorize(member, {}, coordinator) is not None
    token = coordinator.issue_panel_token("1234")
    assert panel_api._authorize(member, {"pin_token": token}, coordinator) is None

    # Destructive operation: admin + PIN/token both required.
    assert (
        panel_api._authorize(member, {"pin": "1234"}, coordinator, destructive=True)
        is not None
    )
    assert panel_api._authorize(admin, {"pin": "1234"}, coordinator, destructive=True) is None
    assert (
        panel_api._authorize(admin, {"pin_token": token}, coordinator, destructive=True)
        is None
    )
    assert (
        panel_api._authorize(admin, {"pin": "0000"}, coordinator, destructive=True)
        is not None
    )


def test_authorize_pin_disabled_passthrough_but_admin_still_gates_destructive():
    coordinator = _coordinator(pin_enabled=False)
    member = _connection(is_admin=False)
    admin = _connection(is_admin=True)
    assert panel_api._authorize(member, {}, coordinator) is None
    assert panel_api._authorize(member, {}, coordinator, destructive=True) is not None
    assert panel_api._authorize(admin, {}, coordinator, destructive=True) is None
