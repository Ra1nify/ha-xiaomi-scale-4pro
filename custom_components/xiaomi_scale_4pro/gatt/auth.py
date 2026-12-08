"""Mi Home v2 BLE Standard Auth (authType 4) LOGIN handshake."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import secrets
from typing import Any

from .crypto import SessionKeys, derive_login_keys, hmac_sha256
from .protocol import (
    AVDTP,
    CFM_LOGIN_OK,
    CMD_LOGIN,
    CMD_SEND_INFO,
    CMD_SEND_KEY,
    RCV_OK,
    RCV_RDY,
    UPNP,
)

_LOGGER = logging.getLogger(__name__)


class AuthError(Exception):
    """BLE login handshake failed."""


class BadTokenError(AuthError):
    """HMAC verification failed due to invalid or rotated BLE token."""


class NotifyHub:
    """Routes GATT notifications into per-characteristic asyncio queues."""

    def __init__(self) -> None:
        self.queues: dict[str, asyncio.Queue[bytes]] = {}

    def queue(self, uuid: str) -> asyncio.Queue[bytes]:
        if uuid not in self.queues:
            self.queues[uuid] = asyncio.Queue()
        return self.queues[uuid]

    def make_callback(self, uuid: str) -> Callable[[Any, bytearray], None]:
        q = self.queue(uuid)

        def _cb(_sender: Any, data: bytearray) -> None:
            _LOGGER.debug("<- %s %s", uuid[4:8], bytes(data).hex(" "))
            q.put_nowait(bytes(data))

        return _cb


async def _wait(q: asyncio.Queue[bytes], timeout: float) -> bytes:
    return await asyncio.wait_for(q.get(), timeout=timeout)


async def _write(client: Any, uuid: str, data: bytes) -> None:
    _LOGGER.debug("-> %s %s", uuid[4:8], data.hex(" "))
    await client.write_gatt_char(uuid, data, response=False)


async def _write_parcel(
    client: Any,
    uuid: str,
    data: bytes,
    chunk_size: int = 18,
    frame_delay: float = 0.04,
) -> None:
    for i in range(0, len(data), chunk_size):
        chunk = data[i : i + chunk_size]
        n = i // chunk_size + 1
        await _write(client, uuid, bytes([n & 0xFF, (n >> 8) & 0xFF]) + chunk)
        await asyncio.sleep(frame_delay)


async def _recv_multiframe(
    client: Any, q: asyncio.Queue[bytes], timeout: float
) -> bytes:
    first = await _wait(q, timeout)
    if len(first) < 6 or first[:3] != b"\x00\x00\x00":
        raise AuthError(f"Unexpected first frame: {first.hex()}")
    expected = first[4] | (first[5] << 8)
    await _write(client, AVDTP, RCV_RDY)
    buf = b""
    for _ in range(expected):
        frame = await _wait(q, timeout)
        buf += frame[2:]
    await _write(client, AVDTP, RCV_OK)
    return buf


async def login(
    client: Any, token: bytes, hub: NotifyHub, timeout: float = 8.0
) -> SessionKeys:
    """Perform Mi Home v2 LOGIN handshake over UPNP and AVDTP."""
    if len(token) != 12:
        raise AuthError(f"BLE token must be 12 bytes (24 hex chars), got {len(token)}")

    avdtp_q = hub.queue(AVDTP)
    upnp_q = hub.queue(UPNP)
    app_rand = secrets.token_bytes(16)

    await _write(client, UPNP, CMD_LOGIN)
    await _write(client, AVDTP, CMD_SEND_KEY)
    if (rdy := await _wait(avdtp_q, timeout)) != RCV_RDY:
        raise AuthError(f"Expected RCV_RDY after CMD_SEND_KEY, got {rdy.hex()}")
    await _write_parcel(client, AVDTP, app_rand)
    if (ok := await _wait(avdtp_q, timeout)) != RCV_OK:
        raise AuthError(f"Expected RCV_OK after app_rand, got {ok.hex()}")

    dev_rand = await _recv_multiframe(client, avdtp_q, timeout)
    if len(dev_rand) != 16:
        raise AuthError(f"Unexpected device random length: {len(dev_rand)}")
    remote_info = await _recv_multiframe(client, avdtp_q, timeout)

    keys = derive_login_keys(token, app_rand, dev_rand)
    if remote_info != hmac_sha256(keys.dev_key, dev_rand + app_rand):
        raise BadTokenError("HMAC mismatch: BLE token is invalid or rotated")

    our_info = hmac_sha256(keys.app_key, app_rand + dev_rand)
    await _write(client, AVDTP, CMD_SEND_INFO)
    if (rdy := await _wait(avdtp_q, timeout)) != RCV_RDY:
        raise AuthError(f"Expected RCV_RDY for SEND_INFO, got {rdy.hex()}")
    await _write_parcel(client, AVDTP, our_info)
    if (ok := await _wait(avdtp_q, timeout)) != RCV_OK:
        raise AuthError(f"Expected RCV_OK for SEND_INFO, got {ok.hex()}")

    if (result := await _wait(upnp_q, timeout)) != CFM_LOGIN_OK:
        raise AuthError(f"Login rejected: {result.hex()}")
    return keys
