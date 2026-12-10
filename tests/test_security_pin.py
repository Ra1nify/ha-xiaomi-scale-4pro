"""Unit tests for PIN helpers and coordinator panel-token gating."""

import time

import ha_stubs
from conftest import load_module

security = load_module("security")


def test_pin_record_roundtrip():
    record = security.new_pin_record("1234")
    assert record["pin_salt"] and record["pin_hash"]
    assert "1234" not in record["pin_hash"]
    assert security.verify_pin_record("1234", record["pin_salt"], record["pin_hash"])
    assert not security.verify_pin_record(
        "0000", record["pin_salt"], record["pin_hash"]
    )
    assert not security.verify_pin_record("", record["pin_salt"], record["pin_hash"])
    assert not security.verify_pin_record(None, record["pin_salt"], record["pin_hash"])
    assert not security.verify_pin_record("1234", "zz", record["pin_hash"])
    assert security.is_valid_pin_format("1234")
    assert not security.is_valid_pin_format("12")
    assert not security.is_valid_pin_format(1234)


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


def _coordinator_with_pin(pin_enabled: bool):
    ha_stubs.install()
    coordinator_mod = load_module("coordinator")
    hass = ha_stubs.FakeHass()
    coordinator = coordinator_mod.Scale4ProCoordinator(hass, _Entry())
    if pin_enabled:
        record = security.new_pin_record("1234")
        coordinator._pin_enabled = True
        coordinator._pin_salt = record["pin_salt"]
        coordinator._pin_hash = record["pin_hash"]
    return coordinator


def test_coordinator_pin_gating_and_tokens():
    coordinator = _coordinator_with_pin(pin_enabled=True)
    assert coordinator.pin_enabled is True
    assert coordinator.check_pin("1234") is True
    assert coordinator.check_pin("0000") is False
    assert coordinator.check_pin(None) is False
    assert coordinator.issue_panel_token("0000") is None

    token = coordinator.issue_panel_token("1234")
    assert token
    assert coordinator.validate_panel_token(token) is True
    coordinator._panel_tokens[token] = time.monotonic() - 1
    assert coordinator.validate_panel_token(token) is False
    assert coordinator.validate_panel_token("bogus") is False
    assert coordinator.validate_panel_token(None) is False


def test_mutation_error_key_matrix():
    key = security.mutation_error_key
    # PIN disabled: only the admin gate for destructive ops applies.
    assert key(pin_enabled=False, has_pin=False, pin_valid=False, is_admin=True, destructive=True) is None
    assert key(pin_enabled=False, has_pin=False, pin_valid=False, is_admin=False, destructive=True) == "admin_required"
    assert key(pin_enabled=False, has_pin=False, pin_valid=False, is_admin=False, destructive=False) is None
    # PIN enabled.
    assert key(pin_enabled=True, has_pin=False, pin_valid=False, is_admin=True, destructive=False) == "pin_required"
    assert key(pin_enabled=True, has_pin=True, pin_valid=False, is_admin=True, destructive=False) == "pin_incorrect"
    assert key(pin_enabled=True, has_pin=True, pin_valid=True, is_admin=True, destructive=False) is None
    # Automation/system context (is_admin=None) skips the admin gate.
    assert key(pin_enabled=True, has_pin=True, pin_valid=True, is_admin=None, destructive=True) is None
    assert key(pin_enabled=True, has_pin=True, pin_valid=True, is_admin=False, destructive=True) == "admin_required"


def test_merge_error_key_mapping():
    texts = load_module("texts")
    assert texts.merge_error_key(ValueError("profile_id_taken")) == ("slot_taken", {})
    assert texts.merge_error_key(ValueError("merge_profile_invalid")) == ("merge_invalid", {})
    assert texts.merge_error_key(ValueError("Unknown member: Bob")) == (
        "unknown_member",
        {"member": "Bob"},
    )
    assert texts.merge_error_key(ValueError("boom")) == ("merge_invalid", {})


def test_coordinator_pin_disabled_passthrough():
    coordinator = _coordinator_with_pin(pin_enabled=False)
    assert coordinator.pin_enabled is False
    assert coordinator.check_pin(None) is True
    assert coordinator.issue_panel_token("1234") is None
    assert coordinator.validate_panel_token(None) is True
