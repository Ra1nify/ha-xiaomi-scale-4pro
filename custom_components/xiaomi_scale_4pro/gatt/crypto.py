"""Mi Home BLE v2 session key derivation and AES-128-CCM helpers."""

from __future__ import annotations

from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.hmac import HMAC
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


@dataclass(frozen=True)
class SessionKeys:
    """Derived directional AES-CCM keys and IVs for a GATT session."""

    dev_key: bytes
    app_key: bytes
    dev_iv: bytes
    app_iv: bytes


def derive_login_keys(token: bytes, app_rand: bytes, dev_rand: bytes) -> SessionKeys:
    """Derive directional session keys via HKDF-SHA256."""
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=64,
        salt=app_rand + dev_rand,
        info=b"mible-login-info",
    ).derive(token)
    return SessionKeys(
        dev_key=derived[0:16],
        app_key=derived[16:32],
        dev_iv=derived[32:36],
        app_iv=derived[36:40],
    )


def hmac_sha256(key: bytes, data: bytes) -> bytes:
    """Compute HMAC-SHA256 digest."""
    h = HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def decrypt_cmtp(keys: SessionKeys, raw: bytes) -> bytes | None:
    """Decrypt a device-to-app CMTP payload ([iter_2B_LE][ciphertext+4B_tag])."""
    if len(raw) < 6:
        return None
    it = raw[:2]
    ct = raw[2:]
    nonce = keys.dev_iv + b"\x00\x00\x00\x00" + it + b"\x00\x00"
    try:
        return AESCCM(keys.dev_key, tag_length=4).decrypt(nonce, ct, None)
    except InvalidTag:
        return None


def encrypt_for_device(keys: SessionKeys, iter_counter: int, plaintext: bytes) -> bytes:
    """Encrypt an app-to-device payload ([iter_2B_LE][ciphertext+4B_tag])."""
    it_bytes = iter_counter.to_bytes(2, "little")
    nonce = keys.app_iv + b"\x00\x00\x00\x00" + it_bytes + b"\x00\x00"
    ct = AESCCM(keys.app_key, tag_length=4).encrypt(nonce, plaintext, None)
    return it_bytes + ct
