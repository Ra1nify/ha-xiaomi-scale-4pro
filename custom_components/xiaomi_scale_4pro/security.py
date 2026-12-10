"""PIN credential helpers for mutation gating (panel and services).

The PIN is an accident-prevention layer on top of Home Assistant accounts:
it is stored as a PBKDF2-HMAC-SHA256 digest with a per-install salt in the
integration options.  It is not a replacement for HA authentication.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

PBKDF2_ITERATIONS = 120_000
PIN_MIN_LENGTH = 4
PIN_MAX_LENGTH = 32


def is_valid_pin_format(pin: object) -> bool:
    """Return True when the PIN text satisfies length bounds."""
    return isinstance(pin, str) and PIN_MIN_LENGTH <= len(pin) <= PIN_MAX_LENGTH


def new_pin_record(pin: str) -> dict[str, str]:
    """Create a salted PBKDF2 record for a new PIN (never stores the PIN)."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return {"pin_salt": salt.hex(), "pin_hash": digest.hex()}


def mutation_error_key(
    *,
    pin_enabled: bool,
    has_pin: bool,
    pin_valid: bool,
    is_admin: bool | None,
    destructive: bool,
) -> str | None:
    """Decide whether a mutation may proceed; return a texts error key or None.

    Shared by the service layer and the panel websocket API so the rules
    live in exactly one place:

    - destructive operations require an administrator whenever a user
      context exists (``is_admin is False``); system/automation calls pass
      ``None`` and rely on the PIN check;
    - when PIN protection is enabled, every mutation requires a valid PIN
      (directly or via a panel unlock token, already resolved by the caller
      into ``pin_valid``).
    """
    if destructive and is_admin is False:
        return "admin_required"
    if not pin_enabled:
        return None
    if not has_pin:
        return "pin_required"
    if not pin_valid:
        return "pin_incorrect"
    return None


def verify_pin_record(pin: object, salt_hex: str, hash_hex: str) -> bool:
    """Return True when the candidate PIN matches the stored digest."""
    if not isinstance(pin, str) or not pin or not salt_hex or not hash_hex:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return hmac.compare_digest(candidate, expected)
