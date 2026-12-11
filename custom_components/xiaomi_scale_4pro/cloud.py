"""Optional Xiaomi Cloud client (QR auth + EcoRequest bi-directional sync)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import time
from typing import Any

import aiohttp

from .const import MAX_MEMBERS, MAX_MIHOME_MEMBERS, MIOT_MODEL, SEX_FEMALE, SEX_MALE
from .history import WeighInSnapshot
from .identifier import MemberProfile

_LOGGER = logging.getLogger(__name__)

_UA = "Android-7.1.1-1.0.0-ONEPLUS A3010-136-XiaomiHome/9.0.0"
_REGION_HOSTS: dict[str, str] = {
    "cn": "https://api.io.mi.com/app",
    "de": "https://de.api.io.mi.com/app",
    "us": "https://us.api.io.mi.com/app",
    "sg": "https://sg.api.io.mi.com/app",
    "ru": "https://ru.api.io.mi.com/app",
    "i2": "https://i2.api.io.mi.com/app",
}

# Cloud record paging: getUserDataByPage has no page number, only a time window.
CLOUD_RECORD_BEGIN_MS = 1640966400000  # 2022-01-01T00:00:00Z
CLOUD_RECORD_PAGE_SIZE = 100
CLOUD_RECORD_MAX = 1000
CLOUD_RECORD_MAX_PAGES = 20


class CloudAuthError(Exception):
    """Raised when Xiaomi Cloud authentication is missing, expired, or rejected."""


class CloudSlotLimitError(Exception):
    """Raised when Mi Home (6) or HAOS (16) member slot capacity is exceeded."""


@dataclass
class CloudCredentials:
    """Persisted Xiaomi Cloud session credentials."""

    user_id: str
    service_token: str
    ssecurity: str
    did: str = ""
    region: str = "cn"


@dataclass
class CloudMember:
    """Normalized member profile returned by Mi Home EcoRequest."""

    account_id: str
    account_code: int
    name: str
    height: float
    age: int
    sex: str
    weight_target: float | None = None
    birth_ms: int = 0
    user_type: int = 1


def _strip_mi_prefix(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("&&&START&&&"):
        cleaned = cleaned[len("&&&START&&&") :]
    return json.loads(cleaned)


def _rc4_crypt(key: bytes, data: bytes) -> bytes:
    """Standard RC4 stream cipher used by Xiaomi api.io.mi.com ENCRYPT-RC4."""
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    # Xiaomi MiService drops the first 1024 keystream bytes (RC4-drop1024)
    i = j = 0
    for _ in range(1024):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    for k, b in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[k] = b ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def _sign_rc4(method: str, uri: str, params: dict[str, str], snonce: str) -> str:
    parts = [method.upper(), uri]
    for k in sorted(params):
        parts.append(f"{k}={params[k]}")
    parts.append(snonce)
    raw = "&".join(parts).encode("utf-8")
    return base64.b64encode(hashlib.sha1(raw).digest()).decode("ascii")


def _make_nonce() -> str:
    raw = os.urandom(8) + int(time.time() / 60).to_bytes(4, "big")
    return base64.b64encode(raw).decode("ascii")


def _signed_nonce(ssecurity: str, nonce: str) -> str:
    digest = hashlib.sha256(
        base64.b64decode(ssecurity) + base64.b64decode(nonce)
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def _age_from_birth_ms(birth_ms: int) -> int:
    if not birth_ms or birth_ms <= 0:
        return 30
    born = datetime.fromtimestamp(birth_ms / 1000.0, tz=timezone.utc)
    now = datetime.now(tz=timezone.utc)
    age = now.year - born.year - ((now.month, now.day) < (born.month, born.day))
    return max(5, min(120, age))


def _birth_ms_from_age(age: int) -> int:
    year = max(1900, datetime.now(tz=timezone.utc).year - int(age))
    return int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def birth_ms_from_birthdate(birthdate: Any) -> int:
    """Return the exact birth timestamp (ms) for a date/datetime birthdate."""
    born = datetime(
        birthdate.year, birthdate.month, birthdate.day, tzinfo=timezone.utc
    )
    return int(born.timestamp() * 1000)


def birthdate_from_ms(birth_ms: int) -> Any:
    """Return the UTC calendar date encoded by a Mi Home birth timestamp."""
    return datetime.fromtimestamp(birth_ms / 1000.0, tz=timezone.utc).date()


@dataclass(frozen=True)
class CloudSyncPair:
    """One paired row between an HAOS member and a Mi Home cloud user."""

    pair_key: str
    ha_member_id: str | None
    ha_name: str
    mi_account_id: str | None
    mi_name: str
    mi_account_code: int | None = None

    @property
    def label(self) -> str:
        mi_disp = (
            f"{self.mi_name} (#{self.mi_account_code})"
            if self.mi_account_id and self.mi_account_code
            else self.mi_name
        )
        return f"{self.ha_name}  |  {mi_disp}"


def build_sync_pairs(
    ha_members: list[MemberProfile],
    mi_users: list[CloudMember],
    bindings: dict[str, str],
) -> list[CloudSyncPair]:
    """Build paired sync rows using explicit ha_member_id -> mi_account_id bindings."""
    mi_by_id = {u.account_id: u for u in mi_users}
    matched_mi_ids: set[str] = set()
    pairs: list[CloudSyncPair] = []

    for m in ha_members:
        bound_mi_id = bindings.get(m.member_id)
        if bound_mi_id and bound_mi_id in mi_by_id:
            mi_u = mi_by_id[bound_mi_id]
            matched_mi_ids.add(mi_u.account_id)
            pairs.append(
                CloudSyncPair(
                    pair_key=f"ha:{m.member_id}",
                    ha_member_id=m.member_id,
                    ha_name=m.name,
                    mi_account_id=mi_u.account_id,
                    mi_name=mi_u.name,
                    mi_account_code=mi_u.account_code,
                )
            )
        else:
            pairs.append(
                CloudSyncPair(
                    pair_key=f"ha:{m.member_id}",
                    ha_member_id=m.member_id,
                    ha_name=m.name,
                    mi_account_id=None,
                    mi_name="/",
                    mi_account_code=None,
                )
            )

    for mi_u in mi_users:
        if mi_u.account_id in matched_mi_ids:
            continue
        pairs.append(
            CloudSyncPair(
                pair_key=f"mi:{mi_u.account_id}",
                ha_member_id=None,
                ha_name="/",
                mi_account_id=mi_u.account_id,
                mi_name=mi_u.name,
                mi_account_code=mi_u.account_code,
            )
        )
    return pairs


def validate_sync_plan(
    direction: str,
    selected_pairs: list[CloudSyncPair],
    ha_members: list[MemberProfile],
    mi_users: list[CloudMember],
    bindings: dict[str, str],
) -> None:
    """Verify live cloud slots exist (no stale bindings) and slot quotas fit."""
    if not selected_pairs:
        raise ValueError("No sync rows selected.")

    ha_by_id = {m.member_id: m for m in ha_members}
    mi_by_id = {u.account_id: u for u in mi_users}

    need_ha = 0
    need_mi = 0
    for p in selected_pairs:
        if p.ha_member_id is not None:
            if p.ha_member_id not in ha_by_id:
                raise ValueError(f"HA member {p.ha_name} no longer exists.")
            bound_mi = bindings.get(p.ha_member_id)
            if bound_mi and bound_mi not in mi_by_id:
                raise CloudAuthError(
                    f"Bound Mi Home slot for {p.ha_name} ({bound_mi}) "
                    "no longer exists on cloud; please re-bind."
                )
        if p.mi_account_id is not None and p.mi_account_id not in mi_by_id:
            raise CloudAuthError(
                f"Mi Home slot {p.mi_name} ({p.mi_account_id}) no longer exists on cloud."
            )
        if direction == "mi_to_ha" and p.ha_member_id is None:
            need_ha += 1
        if direction == "ha_to_mi" and p.mi_account_id is None:
            need_mi += 1

    if direction in ("mi_to_ha", "both") and len(ha_members) + need_ha > MAX_MEMBERS:
        raise CloudSlotLimitError(
            f"HAOS slots exceeded: {len(ha_members)} + {need_ha} > {MAX_MEMBERS}"
        )
    if direction in ("ha_to_mi", "both") and len(mi_users) + need_mi > MAX_MIHOME_MEMBERS:
        raise CloudSlotLimitError(
            f"Mi Home slots exceeded: {len(mi_users)} + {need_mi} > {MAX_MIHOME_MEMBERS}"
        )


def check_sync_slot_capacity(
    ha_count: int,
    mi_count: int,
    unbound_ha_count: int,
    unbound_mi_count: int,
    direction: str,
) -> None:
    """Validate slot budgets before syncing (HAOS <= 16, Mi Home <= 6)."""
    if direction in ("mi_to_ha", "both") and ha_count + unbound_mi_count > MAX_MEMBERS:
        raise CloudSlotLimitError(
            f"HAOS slots exceeded: {ha_count} + {unbound_mi_count} > {MAX_MEMBERS}"
        )
    if (
        direction in ("ha_to_mi", "both")
        and mi_count + unbound_ha_count > MAX_MIHOME_MEMBERS
    ):
        raise CloudSlotLimitError(
            f"Mi Home slots exceeded: {mi_count} + {unbound_ha_count} > {MAX_MIHOME_MEMBERS}"
        )


async def start_qr_login(session: aiohttp.ClientSession) -> dict[str, str]:
    """Request a Xiaomi Account QR login session; returns {qr, lp, login_url}."""
    url = (
        "https://account.xiaomi.com/longPolling/loginUrl"
        "?_group=DEFAULT&_qrsize=240&qs=%3Fsid%3Dxiaomiio"
        f"&biz=&_hasLogo=false&_locale=zh_CN&sid=xiaomiio&_dc={int(time.time() * 1000)}"
    )
    async with session.get(
        url, headers={"User-Agent": _UA}, timeout=aiohttp.ClientTimeout(total=15)
    ) as resp:
        data = _strip_mi_prefix(await resp.text())
    if data.get("code") != 0:
        raise CloudAuthError(f"QR init failed: {data}")
    return {
        "qr": str(data.get("qr", "")),
        "lp": str(data.get("lp", "")),
        "login_url": str(data.get("loginUrl", "")),
    }


async def poll_qr_login(
    session: aiohttp.ClientSession, lp_url: str, timeout: float = 12.0
) -> CloudCredentials | None:
    """Poll long-poll URL once; returns CloudCredentials when scanned, else None."""
    try:
        async with session.get(
            lp_url,
            headers={"User-Agent": _UA},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status == 408:
                return None
            data = _strip_mi_prefix(await resp.text())
    except (TimeoutError, ValueError):
        # ValueError covers malformed/empty long-poll bodies (JSON errors);
        # treat them like a timeout and let the caller poll again.
        return None
    except aiohttp.ClientError:
        return None

    if data.get("code") != 0:
        return None
    user_id = str(data.get("userId", ""))
    ssecurity = str(data.get("ssecurity", ""))
    location = str(data.get("location", ""))
    if not (user_id and ssecurity and location):
        return None

    async with session.get(
        location,
        headers={"User-Agent": _UA},
        allow_redirects=True,
        timeout=aiohttp.ClientTimeout(total=15),
    ) as loc_resp:
        cookies = loc_resp.cookies
        service_token = (
            cookies["serviceToken"].value if "serviceToken" in cookies else ""
        )
        if not service_token:
            for hist in loc_resp.history:
                if "serviceToken" in hist.cookies:
                    service_token = hist.cookies["serviceToken"].value
                    break
    if not service_token:
        raise CloudAuthError("QR login succeeded but serviceToken cookie was missing")
    return CloudCredentials(
        user_id=user_id, service_token=service_token, ssecurity=ssecurity
    )


class XiaomiScaleCloudClient:
    """Async Xiaomi Cloud client for xiaomi.scales.s401 EcoRequest APIs."""

    def __init__(
        self, session: aiohttp.ClientSession, creds: CloudCredentials
    ) -> None:
        self._session = session
        self._creds = creds
        self._base = _REGION_HOSTS.get(creds.region, _REGION_HOSTS["cn"])

    async def request(self, uri: str, payload: dict[str, Any]) -> Any:
        """Send an RC4-signed POST request to api.io.mi.com/app."""
        if not (
            self._creds.user_id
            and self._creds.service_token
            and self._creds.ssecurity
        ):
            raise CloudAuthError("Missing Xiaomi Cloud credentials")

        nonce = _make_nonce()
        snonce = _signed_nonce(self._creds.ssecurity, nonce)
        key = base64.b64decode(snonce)

        params = {"data": json.dumps(payload, separators=(",", ":"))}
        params["rc4_hash__"] = _sign_rc4("POST", uri, params, snonce)
        enc_params = {
            k: base64.b64encode(_rc4_crypt(key, v.encode("utf-8"))).decode("ascii")
            for k, v in params.items()
        }
        enc_params["signature"] = _sign_rc4("POST", uri, enc_params, snonce)
        enc_params["_nonce"] = nonce

        headers = {
            "User-Agent": _UA,
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
            "Cookie": (
                f"userId={self._creds.user_id};"
                f"serviceToken={self._creds.service_token};"
                f"locale=zh_CN"
            ),
        }
        async with self._session.post(
            f"{self._base}{uri}",
            data=enc_params,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 401:
                raise CloudAuthError("Xiaomi Cloud session expired (HTTP 401)")
            raw_b64 = (await resp.text()).strip()

        decrypted = _rc4_crypt(key, base64.b64decode(raw_b64)).decode("utf-8")
        res = json.loads(decrypted)
        if res.get("code", 0) != 0:
            raise CloudAuthError(f"API {uri} error {res.get('code')}: {res.get('message')}")
        return res.get("result")

    async def find_scale_device(self, mac: str) -> tuple[str, dict[str, Any]] | None:
        """Return (did, raw device entry) for the scale MAC, or None."""
        norm_mac = mac.strip().upper()
        result = await self.request(
            "/v2/home/device_list_page", {"getVirtualModel": False, "getHuamiDevices": 0}
        )
        for dev in (result or {}).get("list", []):
            if str(dev.get("mac", "")).upper() == norm_mac:
                return str(dev.get("did", "")), dev
        return None

    async def find_scale_did(self, mac: str) -> str | None:
        """Discover the cloud device ID (did) matching the scale MAC."""
        found = await self.find_scale_device(mac)
        return found[0] if found else None

    async def fetch_scale_credentials(self, mac: str) -> dict[str, Any]:
        """Fetch BLE credentials for the scale from Xiaomi Cloud.

        Combines the device-list ``token`` field (GATT auth token, when the
        cloud returns it for this device) with the dedicated
        ``blt_get_beaconkey`` endpoint keyed by did (the same mechanism HA
        core's xiaomi_ble cloud auth uses).  Returns whichever of
        ``did``/``token``/``beaconkey`` could be obtained; an empty dict
        means the device was not found in this account/region.
        """
        found = await self.find_scale_device(mac)
        if not found:
            return {}
        did, entry = found
        credentials: dict[str, Any] = {"did": did}
        token = str(entry.get("token") or "").strip().lower()
        if token:
            credentials["token"] = token
        if did:
            try:
                key_result = await self.request(
                    "/v2/device/blt_get_beaconkey", {"did": did, "pdid": 1}
                )
            except CloudAuthError:
                raise
            except Exception:  # noqa: BLE001
                # Beaconkey is best-effort: a token may still be usable.
                key_result = None
            beaconkey = str((key_result or {}).get("beaconkey") or "").strip().lower()
            if beaconkey:
                credentials["beaconkey"] = beaconkey
        return credentials

    async def get_user_list(self) -> list[CloudMember]:
        """Fetch Mi Home scale user list (/eco/scale/account/list)."""
        result = await self.request(
            "/eco/scale/account/list",
            {"uid": self._creds.user_id, "deviceId": self._creds.did, "source": 2},
        )
        items = result if isinstance(result, list) else (result or {}).get("list", [])
        members: list[CloudMember] = []
        for item in items or []:
            sex_code = str(item.get("sex", "1"))
            sex = SEX_FEMALE if sex_code in ("2", "0", "female") else SEX_MALE
            wt_raw = item.get("weightTarget")
            wt = float(wt_raw) if wt_raw not in (None, "", 0, "0") else None
            members.append(
                CloudMember(
                    account_id=str(item.get("accountId", "")),
                    account_code=int(item.get("accountCode", 0) or 0),
                    name=str(item.get("name") or f"MiUser {item.get('accountCode', '')}"),
                    height=float(item.get("height", 170) or 170),
                    age=_age_from_birth_ms(int(item.get("birth", 0) or 0)),
                    sex=sex,
                    weight_target=wt,
                    birth_ms=int(item.get("birth", 0) or 0),
                    user_type=int(item.get("type", 1) or 1),
                )
            )
        return members

    async def create_member(
        self,
        name: str,
        height: float,
        age: int,
        sex: str,
        weight_target: float | None = None,
        birthdate: Any = None,
    ) -> CloudMember:
        """Create a new Mi Home sub-user and allocate its scale accountCode."""
        birth_ms = (
            birth_ms_from_birthdate(birthdate)
            if birthdate is not None
            else _birth_ms_from_age(age)
        )
        sex_code = 2 if sex == SEX_FEMALE else 1
        payload = {
            "uid": self._creds.user_id,
            "deviceId": self._creds.did,
            "name": name,
            "height": str(int(height)),
            "birth": str(birth_ms),
            "sex": str(sex_code),
            "weightTarget": str(round(weight_target, 1)) if weight_target else "60",
            "type": 1,
            "icon": "1",
        }
        add_res = await self.request("/eco/scale/account/add", payload)
        account_id = str((add_res or {}).get("accountId", ""))
        code_res = await self.request(
            "/eco/scale/account/addAccountCode",
            {
                "accountId": account_id,
                "userId": self._creds.user_id,
                "deviceId": self._creds.did,
            },
        )
        if (code_res or {}).get("code") == 100120002:
            raise CloudSlotLimitError("Mi Home 6-user slot limit reached")
        account_code = int((code_res or {}).get("accountCode", 0) or 0)
        return CloudMember(
            account_id=account_id,
            account_code=account_code,
            name=name,
            height=height,
            age=age,
            sex=sex,
            weight_target=weight_target,
            birth_ms=birth_ms,
        )

    async def update_member(
        self,
        account_id: str,
        name: str,
        height: float,
        age: int,
        sex: str,
        weight_target: float | None = None,
        birthdate: Any = None,
    ) -> None:
        """Update an existing Mi Home user profile."""
        birth_ms = (
            birth_ms_from_birthdate(birthdate)
            if birthdate is not None
            else _birth_ms_from_age(age)
        )
        await self.request(
            "/eco/scale/account/update",
            {
                "uid": self._creds.user_id,
                "accountId": account_id,
                "deviceId": self._creds.did,
                "name": name,
                "height": str(int(height)),
                "birth": str(birth_ms),
                "sex": "2" if sex == SEX_FEMALE else "1",
                "weightTarget": str(round(weight_target, 1)) if weight_target else "60",
            },
        )

    async def _request_record_page(
        self, account_id: str, begin_ms: int, end_ms: int
    ) -> list[dict[str, Any]]:
        """Fetch a single time-windowed page of cloud weigh-in records."""
        res = await self.request(
            "/eco/common/scale/getUserDataByPage",
            {
                "model": MIOT_MODEL,
                "uid": self._creds.user_id,
                "did": self._creds.did,
                "accountId": account_id,
                "beginTime": begin_ms,
                "endTime": end_ms,
                "pageSize": CLOUD_RECORD_PAGE_SIZE,
            },
        )
        if isinstance(res, list):
            return res
        return list((res or {}).get("list", []) or [])

    async def get_user_records(
        self,
        account_id: str,
        begin_ms: int = CLOUD_RECORD_BEGIN_MS,
        end_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch *all* cloud weigh-in records for a specific Mi Home accountId.

        The endpoint takes no page number, only a begin/end window, so the whole
        history is collected by repeatedly moving the end of the window to just
        before the oldest record already received.
        """
        end = end_ms if end_ms is not None else int(time.time() * 1000)
        collected: dict[int, dict[str, Any]] = {}

        for _ in range(CLOUD_RECORD_MAX_PAGES):
            batch = await self._request_record_page(account_id, begin_ms, end)
            if not batch:
                break

            fresh = 0
            for record in batch:
                key = int(record.get("createTime", 0) or 0)
                if key not in collected:
                    collected[key] = record
                    fresh += 1

            oldest = min(
                (int(r.get("createTime", 0) or 0) for r in batch), default=0
            )
            if (
                fresh == 0
                or len(batch) < CLOUD_RECORD_PAGE_SIZE
                or oldest <= begin_ms
                or len(collected) >= CLOUD_RECORD_MAX
            ):
                break

            next_end = oldest - 1
            if next_end >= end:
                break
            end = next_end

        return [collected[key] for key in sorted(collected)]

    async def batch_add_records(
        self, member: CloudMember, snapshots: list[WeighInSnapshot]
    ) -> int:
        """Upload HAOS snapshots to Mi Home Cloud in batches of 20."""
        if not snapshots:
            return 0
        payloads: list[dict[str, Any]] = []
        for s in snapshots:
            inner = {
                "miid": self._creds.user_id,
                "duid": member.account_code,
                "userType": member.user_type,
                "weight": s.weight,
                "heartRate": s.heart_rate or 0,
                "time": s.timestamp,
                "bfp": s.body_fat or 0.0,
                "slm": s.muscle_mass or 0.0,
                "bodyRes": s.impedance_low or 0.0,
                "bodyRes2": s.impedance_high or 0.0,
                "reportFrom": "haos",
                "user": {
                    "uid": self._creds.user_id,
                    "accountId": member.account_id,
                    "accountCode": member.account_code,
                    "name": member.name,
                },
            }
            payloads.append(
                {
                    "dataVersion": 1,
                    "uid": self._creds.user_id,
                    "accountId": member.account_id,
                    "data": json.dumps(inner, separators=(",", ":")),
                    "createTime": s.timestamp * 1000,
                    "model": MIOT_MODEL,
                    "sn": "",
                    "did": self._creds.did,
                    "fromSource": 2,
                }
            )
        uploaded = 0
        for i in range(0, len(payloads), 20):
            batch = payloads[i : i + 20]
            await self.request("/eco/common/scale/batchAdd", batch)
            uploaded += len(batch)
        return uploaded

    async def batch_delete_records(self, raw_records: list[dict[str, Any]]) -> int:
        """Delete existing cloud records (used in overwrite mode)."""
        if not raw_records:
            return 0
        items = [
            {
                "model": r.get("model", MIOT_MODEL),
                "accountId": r.get("accountId"),
                "uid": r.get("uid", self._creds.user_id),
                "did": r.get("did", self._creds.did),
                "createTime": r.get("createTime"),
                "fromSource": 2,
            }
            for r in raw_records
            if r.get("createTime")
        ]
        if not items:
            return 0
        await self.request("/eco/scale/batchDelete", {"scale": items})
        return len(items)
