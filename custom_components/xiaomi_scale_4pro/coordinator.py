"""Multi-member hybrid Passive BLE + Active GATT coordinator for Xiaomi Scale 4 Pro."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any

from bleak import BleakClient
from bleak_retry_connector import establish_connection

from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_register_callback,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .body_metrics import BodyMetrics, calculate_body_metrics
from .cloud import (
    CloudCredentials,
    CloudMember,
    XiaomiScaleCloudClient,
    build_sync_pairs,
    validate_sync_plan,
)
from .const import (
    BATTERY_STATUS_MAP,
    CLOUD_SYNC_MERGE,
    CLOUD_SYNC_OVERWRITE,
    CODE_TO_UNIT,
    CODE_TO_WORK_MODE,
    CONF_AGE,
    CONF_BINDKEY,
    CONF_BLE_TOKEN,
    CONF_CLOUD_BINDINGS,
    CONF_CLOUD_DID,
    CONF_CLOUD_ENABLED,
    CONF_CLOUD_REGION,
    CONF_CLOUD_SERVICE_TOKEN,
    CONF_CLOUD_SSECURITY,
    CONF_CLOUD_USER_ID,
    CONF_ENABLE_GATT,
    CONF_HEIGHT,
    CONF_MAC,
    CONF_MEMBER_ID,
    CONF_MEMBER_NAME,
    CONF_MEMBERS,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    DEFAULT_AGE,
    DEFAULT_ENABLE_GATT,
    DEFAULT_HEIGHT,
    DEFAULT_MEMBER_NAME,
    DEFAULT_PROFILE_ID,
    DEFAULT_SEX,
    DOMAIN,
    EVENT_BABY_WEIGHT,
    EVENT_BALANCE_RESULT,
    EVENT_PET_WEIGHT,
    EVENT_SMALL_OBJECT,
    EVENT_WEIGH_IN,
    FE95_SERVICE_UUID,
    MEASURE_STATUS_MAP,
    SUBENTRY_TYPE_MEMBER,
    UNIT_TO_CODE,
    WORK_MODE_TO_CODE,
)
from .gatt.auth import AuthError, BadTokenError
from .gatt.offline import StoredRecord, select_offline_cleanup_idxs
from .gatt.session import Scale4ProSession
from .history import MemberHistoryManager, TrendMetrics, WeighInSnapshot
from .identifier import IdentificationResult, MemberProfile, identify_weigh_in
from .parser import Scale4ProParser
from .weigh_in import (
    MEASURE_STATUS_SMALL_OBJECT,
    WeighInEventDeduper,
    advance_measure_stage,
)

_LOGGER = logging.getLogger(__name__)

GATT_COOLDOWN_SECONDS = 15.0
GATT_FAILURE_BACKOFF_SECONDS = 60.0
GATT_IDLE_TIMEOUT_SECONDS = 15.0
# Passive fallback: if the trailing 250 kHz packet never arrives, still record the
# weigh-in after this much quiet time so a lost advertisement cannot swallow it.
PASSIVE_SETTLE_TIMEOUT_SECONDS = 6.0
# One physical weigh-in can arrive via passive BLE, GATT and offline replay; only
# the first route within this window may fire the Home Assistant event.
WEIGH_IN_EVENT_DEDUP_SECONDS = 20.0
STORAGE_VERSION = 1


@dataclass
class ScaleDeviceState:
    """Hardware-level telemetry and control state for the main scale device."""

    live_weight: float | None = None
    measure_status: str | None = None
    measure_stage: str = "idle"  # idle | stage1_weight | stage2_body_fat | stage3_heart_rate | completed
    stabilized: bool = False
    rssi: int | None = None
    battery_status: str | None = None
    unit: str = "kg"
    work_mode: str = "regular"
    heart_rate_enabled: bool = True
    fast_reconnection: bool = False
    active_gatt_enabled: bool = True
    sw_version: str | None = None
    serial_number: str | None = None
    last_person: str | None = None
    last_match_method: str | None = None
    small_object_weight: float | None = None
    pet_weight: float | None = None
    baby_weight: float | None = None
    balance_duration: float | None = None
    offline_records_count: int | None = None


@dataclass
class MemberState:
    """Per-member (or guest) telemetry, body composition, and trend state."""

    weight: float | None = None
    heart_rate: int | None = None
    impedance_low: float | None = None
    impedance_high: float | None = None
    profile_id: int | None = None
    timestamp: int | None = None
    metrics: BodyMetrics | None = None
    body_score: int | None = None
    body_type: str | None = None
    weight_control: float | None = None
    fat_control: float | None = None
    muscle_control: float | None = None
    metrics_source: str = "local"
    trends: TrendMetrics = field(default_factory=TrendMetrics)
    summary_text: str | None = None


def _fmt_local_time(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _build_trend_summary(trends: TrendMetrics) -> str:
    parts: list[str] = []
    if trends.weight_7d_avg is not None:
        parts.append(f"7天均值 {trends.weight_7d_avg:.2f} kg")
    if trends.weight_30d_change is not None:
        if trends.weight_30d_change > 0:
            parts.append(f"30天上升 {trends.weight_30d_change:.2f} kg")
        elif trends.weight_30d_change < 0:
            parts.append(f"30天降低 {abs(trends.weight_30d_change):.2f} kg")
        else:
            parts.append("30天持平")
    dir_map = {"up": "上升", "down": "下降", "stable": "平稳"}
    parts.append(f"近期趋势{dir_map.get(trends.trend_direction, trends.trend_direction)}")
    return "，".join(parts)


def _build_member_summary(
    name: str,
    weight_kg: float,
    timestamp: int,
    body_fat: float | None,
    trends: TrendMetrics,
) -> tuple[str, str, str]:
    """Return (weigh_in_time_str, trend_summary, full_summary_text)."""
    time_str = _fmt_local_time(timestamp)
    delta_txt = ""
    if trends.weight_change is not None:
        if trends.weight_change > 0:
            delta_txt = f"，较上次增加 {trends.weight_change:.2f} kg"
        elif trends.weight_change < 0:
            delta_txt = f"，较上次减少 {abs(trends.weight_change):.2f} kg"
        else:
            delta_txt = "，与上次持平"
    fat_txt = f"，体脂 {body_fat:.1f}%" if body_fat is not None else ""
    trend_summary = _build_trend_summary(trends)
    summary_text = f"{name} 于 {time_str} 称重 {weight_kg:.2f} kg{delta_txt}{fat_txt}（{trend_summary}）"
    return time_str, trend_summary, summary_text


def build_members_from_config(cfg: dict[str, Any]) -> list[MemberProfile]:
    """Build MemberProfile list from config entry (0 members = pure Guest mode)."""
    if CONF_MEMBERS in cfg and isinstance(cfg[CONF_MEMBERS], list):
        profiles: list[MemberProfile] = []
        for idx, item in enumerate(cfg[CONF_MEMBERS]):
            mid = str(item.get(CONF_MEMBER_ID) or f"member_{idx + 1}")
            profiles.append(
                MemberProfile(
                    member_id=mid,
                    name=str(item.get(CONF_MEMBER_NAME) or f"Member {idx + 1}"),
                    height=float(item.get(CONF_HEIGHT, DEFAULT_HEIGHT)),
                    age=int(item.get(CONF_AGE, DEFAULT_AGE)),
                    sex=str(item.get(CONF_SEX, DEFAULT_SEX)),
                    profile_id=int(item.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
                    reference_weight=(
                        float(item[CONF_REF_WEIGHT])
                        if item.get(CONF_REF_WEIGHT) not in (None, "", 0)
                        else None
                    ),
                    reference_impedance=(
                        float(item[CONF_REF_IMPEDANCE])
                        if item.get(CONF_REF_IMPEDANCE) not in (None, "", 0)
                        else None
                    ),
                )
            )
        return profiles

    # Legacy V1/V2 config migration only if old single-user height key exists
    if CONF_HEIGHT in cfg:
        return [
            MemberProfile(
                member_id="primary",
                name=DEFAULT_MEMBER_NAME,
                height=float(cfg.get(CONF_HEIGHT, DEFAULT_HEIGHT)),
                age=int(cfg.get(CONF_AGE, DEFAULT_AGE)),
                sex=str(cfg.get(CONF_SEX, DEFAULT_SEX)),
                profile_id=int(cfg.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
            )
        ]
    return []


def build_members_from_entry(entry: ConfigEntry) -> list[MemberProfile]:
    """Build MemberProfile list from ConfigSubentries (or legacy options fallback)."""
    subentries = getattr(entry, "subentries", None)
    if subentries:
        profiles: list[MemberProfile] = []
        for idx, subentry in enumerate(subentries.values()):
            if subentry.subentry_type != SUBENTRY_TYPE_MEMBER:
                continue
            item = subentry.data
            profiles.append(
                MemberProfile(
                    member_id=subentry.subentry_id,
                    name=str(
                        item.get(CONF_MEMBER_NAME) or subentry.title or f"Member {idx + 1}"
                    ),
                    height=float(item.get(CONF_HEIGHT, DEFAULT_HEIGHT)),
                    age=int(item.get(CONF_AGE, DEFAULT_AGE)),
                    sex=str(item.get(CONF_SEX, DEFAULT_SEX)),
                    profile_id=int(item.get(CONF_PROFILE_ID, DEFAULT_PROFILE_ID)),
                    reference_weight=(
                        float(item[CONF_REF_WEIGHT])
                        if item.get(CONF_REF_WEIGHT) not in (None, "", 0)
                        else None
                    ),
                    reference_impedance=(
                        float(item[CONF_REF_IMPEDANCE])
                        if item.get(CONF_REF_IMPEDANCE) not in (None, "", 0)
                        else None
                    ),
                )
            )
        if profiles:
            return profiles
    return build_members_from_config({**entry.data, **entry.options})


class Scale4ProCoordinator:
    """Manage passive BLE, active GATT, multi-member routing, history, and controls."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.mac: str = cfg[CONF_MAC].upper()
        self.members: list[MemberProfile] = build_members_from_entry(entry)
        self._members_by_id: dict[str, MemberProfile] = {
            m.member_id: m for m in self.members
        }

        ble_token_hex = str(cfg.get(CONF_BLE_TOKEN, "") or "").strip()
        self._ble_token: bytes | None = (
            bytes.fromhex(ble_token_hex) if len(ble_token_hex) == 24 else None
        )
        self._enable_gatt: bool = bool(
            cfg.get(CONF_ENABLE_GATT, DEFAULT_ENABLE_GATT) and self._ble_token
        )

        self._parser = Scale4ProParser(self.mac, cfg[CONF_BINDKEY])
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}_{self.mac.replace(':', '_').lower()}"
        )
        self.history = MemberHistoryManager()

        self.device_state = ScaleDeviceState(active_gatt_enabled=self._enable_gatt)
        self.member_states: dict[str, MemberState] = {
            m.member_id: MemberState() for m in self.members
        }
        self.guest_state = MemberState()

        self._listeners: list[Callable[[], None]] = []
        self._cancel_ble: Callable[[], None] | None = None
        self._gatt_task: asyncio.Task[None] | None = None
        self._active_session: Scale4ProSession | None = None
        self._pending_commands: dict[str, Any] = {}
        self._last_gatt_attempt: float = 0.0
        self._gatt_paused_until: float = 0.0
        self._device_info_fetched: bool = False
        self._cached_cloud_members: list[CloudMember] = []
        self._stopped = False
        self._weigh_in_deduper = WeighInEventDeduper(WEIGH_IN_EVENT_DEDUP_SECONDS)
        self._passive_settle_task: asyncio.Task[None] | None = None
        self._passive_settle_deadline: float = 0.0
        self._defer_reload = False
        self._reload_pending = False

    async def async_load_history(self) -> None:
        """Load persisted member histories, logcat, and device settings from HA storage."""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self.history = MemberHistoryManager(
                initial_data=stored.get("history"),
                initial_logcat=stored.get("logcat"),
            )
            for mid, st in self.member_states.items():
                st.trends = self.history.get_trends(mid)

            dev_cfg = stored.get("device_settings")
            if isinstance(dev_cfg, dict):
                active_gatt = bool(
                    dev_cfg.get("active_gatt_enabled", self._enable_gatt)
                    and self._ble_token
                )
                self._enable_gatt = active_gatt
                self.device_state = replace(
                    self.device_state,
                    unit=str(dev_cfg.get("unit", self.device_state.unit)),
                    work_mode=str(dev_cfg.get("work_mode", self.device_state.work_mode)),
                    heart_rate_enabled=bool(
                        dev_cfg.get(
                            "heart_rate_enabled", self.device_state.heart_rate_enabled
                        )
                    ),
                    fast_reconnection=bool(
                        dev_cfg.get(
                            "fast_reconnection", self.device_state.fast_reconnection
                        )
                    ),
                    active_gatt_enabled=active_gatt,
                    battery_status=dev_cfg.get(
                        "battery_status", self.device_state.battery_status
                    ),
                    sw_version=dev_cfg.get("sw_version", self.device_state.sw_version),
                    serial_number=dev_cfg.get(
                        "serial_number", self.device_state.serial_number
                    ),
                )

    async def _async_save_history(self) -> None:
        try:
            await self._store.async_save(
                {
                    "history": self.history.to_dict(),
                    "logcat": self.history.logcat_to_list(),
                    "device_settings": {
                        "unit": self.device_state.unit,
                        "work_mode": self.device_state.work_mode,
                        "heart_rate_enabled": self.device_state.heart_rate_enabled,
                        "fast_reconnection": self.device_state.fast_reconnection,
                        "active_gatt_enabled": self.device_state.active_gatt_enabled,
                        "battery_status": self.device_state.battery_status,
                        "sw_version": self.device_state.sw_version,
                        "serial_number": self.device_state.serial_number,
                    },
                }
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Failed to persist scale history: %s", err)

    def resolve_member(self, target: str) -> MemberProfile | None:
        """Find a configured member by member_id or case-insensitive name."""
        clean = target.strip().lower()
        for m in self.members:
            if m.member_id.lower() == clean or m.name.lower() == clean:
                return m
        return None

    def query_member_history(
        self,
        member: str,
        start_time: int | None = None,
        end_time: int | None = None,
        index: int | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Return structured current trends and historical records for automation reuse."""
        prof = self.resolve_member(member)
        if prof is None:
            raise ValueError(f"Unknown member: {member}")
        state = self.member_states.get(prof.member_id, MemberState())
        records = self.history.query_history(
            prof.member_id,
            start_time=start_time,
            end_time=end_time,
            index=index,
            limit=limit,
        )
        return {
            "member_id": prof.member_id,
            "name": prof.name,
            "current": {
                "weight": state.weight,
                "body_fat": state.metrics.body_fat if state.metrics else None,
                "muscle_mass": state.metrics.muscle_mass if state.metrics else None,
                "heart_rate": state.heart_rate,
                "timestamp": state.timestamp,
                "weigh_in_time": _fmt_local_time(state.timestamp)
                if state.timestamp
                else None,
                "summary_text": state.summary_text,
            },
            "trends": {
                "weight_change": state.trends.weight_change,
                "body_fat_change": state.trends.body_fat_change,
                "weight_7d_avg": state.trends.weight_7d_avg,
                "weight_30d_change": state.trends.weight_30d_change,
                "hr_7d_avg": state.trends.hr_7d_avg,
                "trend_direction": state.trends.trend_direction,
                "trend_summary": _build_trend_summary(state.trends),
                "total_records": state.trends.total_records,
            },
            "records": records,
        }

    def get_cloud_credentials(self) -> CloudCredentials | None:
        """Return configured Xiaomi Cloud credentials if cloud sync is enabled."""
        cfg = {**self.entry.data, **self.entry.options}
        if not cfg.get(CONF_CLOUD_ENABLED):
            return None
        uid = str(cfg.get(CONF_CLOUD_USER_ID, "") or "")
        st = str(cfg.get(CONF_CLOUD_SERVICE_TOKEN, "") or "")
        ssec = str(cfg.get(CONF_CLOUD_SSECURITY, "") or "")
        if not (uid and st and ssec):
            return None
        return CloudCredentials(
            user_id=uid,
            service_token=st,
            ssecurity=ssec,
            did=str(cfg.get(CONF_CLOUD_DID, "") or ""),
            region=str(cfg.get(CONF_CLOUD_REGION, "cn") or "cn"),
        )

    def get_cloud_bindings(self) -> dict[str, str]:
        """Return explicit {ha_member_id: mi_account_id} bindings."""
        cfg = {**self.entry.data, **self.entry.options}
        raw = cfg.get(CONF_CLOUD_BINDINGS)
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if k and v}
        return {}

    async def _get_cloud_client(self) -> XiaomiScaleCloudClient:
        creds = self.get_cloud_credentials()
        if creds is None:
            raise ValueError("Xiaomi Cloud sync is not enabled or not authorized.")
        session = async_get_clientsession(self.hass)
        client = XiaomiScaleCloudClient(session, creds)
        if not creds.did:
            found_did = await client.find_scale_did(self.mac)
            if not found_did:
                raise ValueError(f"Scale {self.mac} not found in Xiaomi Cloud account.")
            creds.did = found_did
        return client

    async def async_fetch_cloud_slots(self) -> list[CloudMember]:
        """Fetch live Mi Home cloud user slots and cache them for UI binding."""
        client = await self._get_cloud_client()
        members = await client.get_user_list()
        self._cached_cloud_members = members
        return members

    async def async_cloud_sync_pairs(
        self,
        direction: str,
        selected_keys: list[str],
        overwrite_keys: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run a cloud sync without letting the resulting reload kill it mid-flight.

        Adding member subentries and persisting new bindings both notify the
        config entry update listener, which reloads the entry and would tear down
        the coordinator while records are still being pushed.  The reload is
        therefore deferred until the sync has fully finished.
        """
        self._defer_reload = True
        try:
            return await self._async_cloud_sync_pairs(
                direction, selected_keys, overwrite_keys
            )
        finally:
            self._defer_reload = False
            self._flush_deferred_reload()

    async def _async_cloud_sync_pairs(
        self,
        direction: str,
        selected_keys: list[str],
        overwrite_keys: list[str] | None = None,
    ) -> dict[str, Any]:
        """Validate live cloud slots & quotas, then sync selected pairs."""
        client = await self._get_cloud_client()
        mi_users = await client.get_user_list()
        self._cached_cloud_members = mi_users
        mi_by_id = {u.account_id: u for u in mi_users}

        bindings = self.get_cloud_bindings()
        all_pairs = build_sync_pairs(self.members, mi_users, bindings)
        pair_map = {p.pair_key: p for p in all_pairs}
        selected_pairs = [pair_map[k] for k in selected_keys if k in pair_map]
        overwrite_set = set(overwrite_keys or [])

        # Live verification: ensure every bound cloud slot still exists + slot quotas fit
        validate_sync_plan(
            direction=direction,
            selected_pairs=selected_pairs,
            ha_members=self.members,
            mi_users=mi_users,
            bindings=bindings,
        )

        new_bindings = dict(bindings)
        created_ha = 0
        created_mi = 0
        pulled_records = 0
        pushed_records = 0

        if direction in ("mi_to_ha", "both"):
            for pair in selected_pairs:
                if pair.mi_account_id is None:
                    continue
                mi_u = mi_by_id[pair.mi_account_id]
                overwrite = pair.pair_key in overwrite_set
                if pair.ha_member_id is None:
                    sub = ConfigSubentry(
                        data={
                            CONF_MEMBER_NAME: mi_u.name,
                            CONF_HEIGHT: int(mi_u.height),
                            CONF_AGE: int(mi_u.age),
                            CONF_SEX: mi_u.sex,
                            CONF_PROFILE_ID: mi_u.account_code,
                            CONF_REF_WEIGHT: mi_u.weight_target,
                            CONF_REF_IMPEDANCE: None,
                        },
                        subentry_type=SUBENTRY_TYPE_MEMBER,
                        title=mi_u.name,
                        unique_id=None,
                    )
                    self.hass.config_entries.async_add_subentry(self.entry, sub)
                    created_ha += 1
                    target_id = sub.subentry_id
                    new_bindings[target_id] = mi_u.account_id
                else:
                    target_id = pair.ha_member_id

                raw_recs = await client.get_user_records(mi_u.account_id)
                snaps: list[WeighInSnapshot] = []
                for r in raw_recs:
                    try:
                        inner = json.loads(r.get("data", "{}"))
                        ts = int((r.get("createTime", 0) or 0) / 1000) or int(
                            inner.get("time", 0) or 0
                        )
                        wt = float(inner.get("weight", 0) or 0)
                        if ts <= 0 or wt <= 0:
                            continue
                        snaps.append(
                            WeighInSnapshot(
                                timestamp=ts,
                                weight=round(wt, 2),
                                body_fat=float(inner["bfp"])
                                if inner.get("bfp")
                                else None,
                                muscle_mass=float(inner["slm"])
                                if inner.get("slm")
                                else None,
                                impedance_low=float(inner["bodyRes"])
                                if inner.get("bodyRes")
                                else None,
                                impedance_high=float(inner["bodyRes2"])
                                if inner.get("bodyRes2")
                                else None,
                                heart_rate=int(inner["heartRate"])
                                if inner.get("heartRate")
                                else None,
                            )
                        )
                    except Exception:  # noqa: BLE001
                        continue
                trends, added = self.history.merge_snapshots(
                    target_id, snaps, overwrite=overwrite
                )
                pulled_records += added
                self.member_states[target_id] = replace(
                    self.member_states.get(target_id, MemberState()), trends=trends
                )

        # Subentries created above only exist on the config entry; refresh the
        # in-memory profiles so this same run can also push them to Mi Home.
        self._reload_member_profiles()
        ha_by_id = {m.member_id: m for m in self.members}

        if direction in ("ha_to_mi", "both"):
            for pair in selected_pairs:
                if pair.ha_member_id is None:
                    continue
                ha_m = ha_by_id[pair.ha_member_id]
                overwrite = pair.pair_key in overwrite_set
                ha_snaps = self.history.get_snapshots(ha_m.member_id)
                latest_wt = ha_snaps[-1].weight if ha_snaps else ha_m.reference_weight

                if pair.mi_account_id is None:
                    mi_u = await client.create_member(
                        name=ha_m.name,
                        height=ha_m.height,
                        age=ha_m.age,
                        sex=ha_m.sex,
                        weight_target=latest_wt,
                    )
                    created_mi += 1
                    mi_by_id[mi_u.account_id] = mi_u
                    new_bindings[ha_m.member_id] = mi_u.account_id
                else:
                    mi_u = mi_by_id[pair.mi_account_id]
                    await client.update_member(
                        account_id=mi_u.account_id,
                        name=ha_m.name,
                        height=ha_m.height,
                        age=ha_m.age,
                        sex=ha_m.sex,
                        weight_target=latest_wt,
                    )

                existing_cloud = await client.get_user_records(mi_u.account_id)
                if overwrite and existing_cloud:
                    await client.batch_delete_records(existing_cloud)
                    to_upload = ha_snaps
                else:
                    existing_ts = [
                        int((r.get("createTime", 0) or 0) / 1000)
                        for r in existing_cloud
                    ]
                    to_upload = [
                        s
                        for s in ha_snaps
                        if not any(abs(s.timestamp - cts) <= 15 for cts in existing_ts)
                    ]
                pushed_records += await client.batch_add_records(mi_u, to_upload)

        if new_bindings != bindings:
            new_opts = dict(self.entry.options)
            new_opts[CONF_CLOUD_BINDINGS] = new_bindings
            self.hass.config_entries.async_update_entry(self.entry, options=new_opts)

        await self._async_save_history()
        self._notify_listeners()
        return {
            "direction": direction,
            "created_ha_members": created_ha,
            "created_mi_members": created_mi,
            "pulled_records": pulled_records,
            "pushed_records": pushed_records,
        }

    async def async_cloud_sync(
        self,
        direction: str = "both",
        write_mode: str = CLOUD_SYNC_MERGE,
        member_target: str | None = None,
    ) -> dict[str, Any]:
        """Convenience wrapper for button/service sync using live-validated pairs."""
        mi_users = await self.async_fetch_cloud_slots()
        pairs = build_sync_pairs(self.members, mi_users, self.get_cloud_bindings())
        if member_target:
            prof = self.resolve_member(member_target)
            if prof is None:
                raise ValueError(f"Unknown HA member: {member_target}")
            selected = [p.pair_key for p in pairs if p.ha_member_id == prof.member_id]
        else:
            selected = [p.pair_key for p in pairs]
        overwrite = selected if write_mode == CLOUD_SYNC_OVERWRITE else []
        return await self.async_cloud_sync_pairs(
            direction=direction, selected_keys=selected, overwrite_keys=overwrite
        )

    async def async_assign_record(
        self, target: str, log_id: int | None = None
    ) -> dict[str, Any] | None:
        """Manually archive/reassign a logcat weigh-in to a member or 'guest'."""
        entry = self.history.get_log_entry(log_id)
        if entry is None:
            return None

        target_clean = target.strip()
        target_member: MemberProfile | None = None
        if target_clean.lower() != "guest":
            for m in self.members:
                if (
                    m.member_id.lower() == target_clean.lower()
                    or m.name.lower() == target_clean.lower()
                ):
                    target_member = m
                    break
            if target_member is None:
                raise ValueError(f"Unknown member target: {target}")

        # Remove from old member history if previously assigned to a member
        old_owner = entry.assigned_to
        if old_owner in self.member_states:
            self.history.remove_snapshot(old_owner, entry.timestamp)
            self.member_states[old_owner] = replace(
                self.member_states[old_owner],
                trends=self.history.get_trends(old_owner),
            )

        if target_member is None:
            # Reassign to Guest
            updated = self.history.update_log_assignment(
                entry.log_id, "guest", "Guest"
            )
            self.guest_state = replace(
                self.guest_state,
                weight=entry.weight,
                heart_rate=entry.heart_rate or self.guest_state.heart_rate,
                impedance_low=entry.impedance_low
                if entry.impedance_low is not None
                else self.guest_state.impedance_low,
                impedance_high=entry.impedance_high
                if entry.impedance_high is not None
                else self.guest_state.impedance_high,
                timestamp=entry.timestamp,
            )
            self.device_state = replace(
                self.device_state,
                last_person="Guest",
                last_match_method="manual_assign",
            )
        else:
            metrics = calculate_body_metrics(
                weight=entry.weight,
                height=target_member.height,
                age=target_member.age,
                sex=target_member.sex,
                impedance=entry.impedance_low,
            )
            snap = WeighInSnapshot(
                timestamp=entry.timestamp,
                weight=entry.weight,
                body_fat=metrics.body_fat if metrics else entry.body_fat,
                muscle_mass=metrics.muscle_mass if metrics else entry.muscle_mass,
                impedance_low=entry.impedance_low,
                impedance_high=entry.impedance_high,
                heart_rate=entry.heart_rate,
            )
            trends, _ = self.history.record(target_member.member_id, snap)
            updated = self.history.update_log_assignment(
                entry.log_id,
                target_member.member_id,
                target_member.name,
                body_fat=snap.body_fat,
                muscle_mass=snap.muscle_mass,
            )
            prev = self.member_states[target_member.member_id]
            _, _, summary_text = _build_member_summary(
                target_member.name,
                entry.weight,
                entry.timestamp,
                snap.body_fat,
                trends,
            )
            self.member_states[target_member.member_id] = replace(
                prev,
                weight=entry.weight,
                heart_rate=entry.heart_rate or prev.heart_rate,
                impedance_low=entry.impedance_low
                if entry.impedance_low is not None
                else prev.impedance_low,
                impedance_high=entry.impedance_high
                if entry.impedance_high is not None
                else prev.impedance_high,
                timestamp=entry.timestamp,
                metrics=metrics or prev.metrics,
                metrics_source="local",
                trends=trends,
                summary_text=summary_text,
            )
            self.device_state = replace(
                self.device_state,
                last_person=target_member.name,
                last_match_method="manual_assign",
            )

        await self._async_save_history()
        self._notify_listeners()
        if updated is not None:
            return {
                "log_id": updated.log_id,
                "assigned_to": updated.assigned_to,
                "assigned_name": updated.assigned_name,
                "weight": updated.weight,
            }
        return None

    @callback
    def async_start(self) -> None:
        """Start listening for BLE advertisements."""
        self._stopped = False
        self._cancel_ble = async_register_callback(
            self.hass,
            self._handle_ble_advertisement,
            BluetoothCallbackMatcher(address=self.mac),
            BluetoothScanningMode.ACTIVE,
        )
        _LOGGER.debug(
            "Registered BLE callback for %s (members=%d, active_gatt=%s)",
            self.mac,
            len(self.members),
            self._enable_gatt,
        )

    @callback
    def async_stop(self) -> None:
        """Stop BLE callbacks and cancel any active GATT session."""
        self._stopped = True
        self._weigh_in_deduper.reset()
        self._cancel_passive_settle()
        if self._cancel_ble is not None:
            self._cancel_ble()
            self._cancel_ble = None
        if self._gatt_task is not None and not self._gatt_task.done():
            self._gatt_task.cancel()
            self._gatt_task = None

    @property
    def defer_reload(self) -> bool:
        """Whether a config entry reload must wait for the current operation."""
        return self._defer_reload

    @callback
    def mark_reload_pending(self) -> None:
        """Remember that a reload was requested while it was deferred."""
        self._reload_pending = True

    @callback
    def _flush_deferred_reload(self) -> None:
        """Reload once the long-running operation that blocked it has finished."""
        if not self._reload_pending:
            return
        self._reload_pending = False
        _LOGGER.debug("Applying deferred config entry reload for %s", self.mac)
        self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    @callback
    def _reload_member_profiles(self) -> None:
        """Re-read member subentries after they were added/updated at runtime."""
        self.members = build_members_from_entry(self.entry)
        self._members_by_id = {m.member_id: m for m in self.members}
        for member in self.members:
            self.member_states.setdefault(member.member_id, MemberState())

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Register an entity update callback."""
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _remove

    @callback
    def _notify_listeners(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_set_unit(self, unit: str) -> None:
        """Set scale display unit (applied immediately if connected, else queued)."""
        if unit not in UNIT_TO_CODE:
            return
        self.device_state = replace(self.device_state, unit=unit)
        self._notify_listeners()
        self.hass.async_create_task(self._async_save_history())
        code_val = UNIT_TO_CODE[unit]
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_unit(code_val)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_unit(%s) failed, queuing: %s", unit, err)
        self._pending_commands["unit"] = code_val
        _LOGGER.info("Queued GATT unit=%s (code=%d), attempting connect", unit, code_val)
        self._trigger_gatt_for_command()

    async def async_set_work_mode(self, mode: str) -> None:
        """Set scale work mode (applied immediately if connected, else queued)."""
        if mode not in WORK_MODE_TO_CODE:
            return
        self.device_state = replace(self.device_state, work_mode=mode)
        self._notify_listeners()
        self.hass.async_create_task(self._async_save_history())
        code_val = WORK_MODE_TO_CODE[mode]
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_work_mode(code_val)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_work_mode(%s) failed, queuing: %s", mode, err)
        self._pending_commands["work_mode"] = code_val
        self._trigger_gatt_for_command()

    async def async_set_heart_rate_enabled(self, enabled: bool) -> None:
        """Toggle heart rate measurement (applied immediately if connected, else queued)."""
        self.device_state = replace(self.device_state, heart_rate_enabled=enabled)
        self._notify_listeners()
        self.hass.async_create_task(self._async_save_history())
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_heart_rate_switch(enabled)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_heart_rate_switch failed, queuing: %s", err)
        self._pending_commands["heart_rate_sw"] = enabled
        self._trigger_gatt_for_command()

    async def async_set_fast_reconnection(self, enabled: bool) -> None:
        """Toggle scale fast reconnection / always-active BLE (siid=10, piid=5)."""
        self.device_state = replace(self.device_state, fast_reconnection=enabled)
        self._notify_listeners()
        self.hass.async_create_task(self._async_save_history())
        if self._active_session is not None and not self._active_session.disconnected:
            try:
                await self._active_session.set_long_connection(enabled)
                return
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Immediate set_long_connection failed, queuing: %s", err)
        self._pending_commands["fast_reconnection"] = enabled
        self._trigger_gatt_for_command()

    @callback
    def _trigger_gatt_for_command(self) -> None:
        """Start a GATT session immediately if reachable to deliver pending commands."""
        if not self._enable_gatt or not self._ble_token or self._stopped:
            return
        if self._gatt_task is not None and not self._gatt_task.done():
            return
        now = time.monotonic()
        if now < self._gatt_paused_until:
            return
        device = async_ble_device_from_address(self.hass, self.mac, connectable=True)
        if device is None:
            return
        self._last_gatt_attempt = now
        self._gatt_task = self.hass.async_create_task(
            self._async_run_gatt_session(device),
            name=f"xiaomi_scale_4pro_gatt_cmd_{self.mac}",
        )

    async def async_set_active_gatt(self, enabled: bool) -> None:
        """Enable or disable active GATT connections (disabling immediately releases BLE)."""
        self._enable_gatt = bool(enabled and self._ble_token)
        self.device_state = replace(
            self.device_state,
            active_gatt_enabled=self._enable_gatt,
            measure_status="passive_only" if not self._enable_gatt else self.device_state.measure_status,
        )
        if not self._enable_gatt:
            await self._async_disconnect_gatt()
        self._notify_listeners()
        self.hass.async_create_task(self._async_save_history())

    async def async_release_bluetooth(self, duration_seconds: float = 300.0) -> None:
        """Immediately disconnect GATT and pause active connections for Mi Home App."""
        self._gatt_paused_until = time.monotonic() + duration_seconds
        await self._async_disconnect_gatt()
        self.device_state = replace(
            self.device_state, measure_status="released_for_mi_home"
        )
        self._notify_listeners()

    async def _async_disconnect_gatt(self) -> None:
        if self._gatt_task is not None and not self._gatt_task.done():
            self._gatt_task.cancel()
            try:
                await self._gatt_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._gatt_task = None

    async def _async_flush_pending_commands(self, session: Scale4ProSession) -> None:
        if not self._pending_commands:
            return
        pending = dict(self._pending_commands)
        for key, val in pending.items():
            try:
                if key == "unit":
                    await session.set_unit(int(val))
                elif key == "work_mode":
                    await session.set_work_mode(int(val))
                elif key == "heart_rate_sw":
                    await session.set_heart_rate_switch(bool(val))
                elif key == "fast_reconnection":
                    await session.set_long_connection(bool(val))
                if self._pending_commands.get(key) == val:
                    self._pending_commands.pop(key, None)
                _LOGGER.info("Applied queued GATT command %s=%s", key, val)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Queued GATT command %s=%s failed: %s", key, val, err)

    @callback
    def _route_measurement(
        self,
        weight_kg: float,
        timestamp: int,
        profile_id: int | None = None,
        heart_rate: int | None = None,
        impedance_low: float | None = None,
        impedance_high: float | None = None,
        measure_status: int | None = None,
        data_status: int = 0,
        scale_body: dict[str, Any] | None = None,
        emit_event: bool = True,
    ) -> IdentificationResult:
        """Identify who weighed in, update state + history + trends, and fire HA event."""
        if emit_event and not self._weigh_in_deduper.should_emit_event(
            time.monotonic(), timestamp, weight_kg
        ):
            # Same weigh-in already announced by another path (passive BLE,
            # GATT or offline replay): keep merging state/history, stay quiet.
            _LOGGER.debug(
                "Weigh-in %.2f kg at %s already reported; updating state only",
                weight_kg,
                timestamp,
            )
            emit_event = False

        result = identify_weigh_in(
            weight_kg=weight_kg,
            members=self.members,
            profile_id=profile_id,
            impedance_low=impedance_low,
            measure_status=measure_status,
            data_status=data_status,
            dynamic_baselines=self.history.get_dynamic_baselines(),
        )

        if result.kind == "small_object":
            self.history.append_logcat(
                timestamp=timestamp,
                weight=weight_kg,
                assigned_to="small_object",
                assigned_name="Small Object",
                method=result.method,
                profile_id=profile_id,
            )
            self.hass.async_create_task(self._async_save_history())
            self.device_state = replace(
                self.device_state,
                small_object_weight=weight_kg,
                last_person="Small Object",
                last_match_method=result.method,
            )
            if emit_event:
                self.hass.bus.async_fire(
                    EVENT_SMALL_OBJECT,
                    {"mac": self.mac, "weight": weight_kg, "timestamp": timestamp},
                )
            self._notify_listeners()
            return result

        if result.kind == "guest" or result.member is None:
            self.history.append_logcat(
                timestamp=timestamp,
                weight=weight_kg,
                assigned_to="guest",
                assigned_name="Guest",
                method=result.method,
                ambiguous=result.ambiguous,
                heart_rate=heart_rate,
                impedance_low=impedance_low,
                impedance_high=impedance_high,
                profile_id=profile_id,
            )
            self.hass.async_create_task(self._async_save_history())
            self.guest_state = replace(
                self.guest_state,
                weight=weight_kg,
                heart_rate=heart_rate or self.guest_state.heart_rate,
                impedance_low=impedance_low
                if impedance_low is not None
                else self.guest_state.impedance_low,
                impedance_high=impedance_high
                if impedance_high is not None
                else self.guest_state.impedance_high,
                profile_id=profile_id,
                timestamp=timestamp,
            )
            self.device_state = replace(
                self.device_state,
                last_person="Guest",
                last_match_method=result.method,
            )
            if emit_event:
                time_str = _fmt_local_time(timestamp)
                self.hass.bus.async_fire(
                    EVENT_WEIGH_IN,
                    {
                        "mac": self.mac,
                        "person": "Guest",
                        "member_id": None,
                        "weight": weight_kg,
                        "weigh_in_time": time_str,
                        "summary_text": f"访客 于 {time_str} 称重 {weight_kg:.2f} kg",
                        "method": result.method,
                        "ambiguous": result.ambiguous,
                        "timestamp": timestamp,
                    },
                )
            self._notify_listeners()
            return result

        member = result.member
        prev_state = self.member_states.get(member.member_id, MemberState())
        eff_imp_low = (
            impedance_low if impedance_low is not None else prev_state.impedance_low
        )
        eff_imp_high = (
            impedance_high if impedance_high is not None else prev_state.impedance_high
        )
        eff_hr = heart_rate if heart_rate is not None else prev_state.heart_rate

        body = scale_body or {}
        if "body_fat" in body:
            metrics = BodyMetrics(
                bmi=body.get("bmi", 0.0),
                ideal_weight=body.get("ideal_weight", 0.0),
                body_fat=body.get("body_fat"),
                muscle_mass=body.get("muscle_mass"),
                water=body.get("water"),
                bone_mass=body.get("bone_mass"),
                bmr=body.get("bmr"),
                visceral_fat=body.get("visceral_fat"),
                protein=body.get("protein"),
                lean_body_mass=body.get("lean_body_mass"),
                metabolic_age=body.get("metabolic_age"),
            )
            source = "scale"
        else:
            metrics = calculate_body_metrics(
                weight=weight_kg,
                height=member.height,
                age=member.age,
                sex=member.sex,
                impedance=eff_imp_low,
            )
            source = "local"

        snap = WeighInSnapshot(
            timestamp=timestamp,
            weight=weight_kg,
            body_fat=metrics.body_fat if metrics else None,
            muscle_mass=metrics.muscle_mass if metrics else None,
            impedance_low=eff_imp_low,
            impedance_high=eff_imp_high,
            heart_rate=eff_hr,
        )
        trends, _is_new = self.history.record(member.member_id, snap)
        self.history.append_logcat(
            timestamp=timestamp,
            weight=weight_kg,
            assigned_to=member.member_id,
            assigned_name=member.name,
            method=result.method,
            ambiguous=result.ambiguous,
            source=source,
            body_fat=snap.body_fat,
            muscle_mass=snap.muscle_mass,
            heart_rate=eff_hr,
            impedance_low=eff_imp_low,
            impedance_high=eff_imp_high,
            profile_id=profile_id,
        )
        self.hass.async_create_task(self._async_save_history())

        time_str, trend_summary, summary_text = _build_member_summary(
            member.name,
            weight_kg,
            timestamp,
            metrics.body_fat if metrics else None,
            trends,
        )

        self.member_states[member.member_id] = MemberState(
            weight=weight_kg,
            heart_rate=eff_hr,
            impedance_low=eff_imp_low,
            impedance_high=eff_imp_high,
            profile_id=profile_id if profile_id is not None else prev_state.profile_id,
            timestamp=timestamp,
            metrics=metrics,
            body_score=body.get("body_score", prev_state.body_score),
            body_type=body.get("body_type", prev_state.body_type),
            weight_control=body.get("weight_control", prev_state.weight_control),
            fat_control=body.get("fat_control", prev_state.fat_control),
            muscle_control=body.get("muscle_control", prev_state.muscle_control),
            metrics_source=source,
            trends=trends,
            summary_text=summary_text,
        )
        self.device_state = replace(
            self.device_state,
            last_person=member.name,
            last_match_method=result.method,
        )

        if emit_event:
            health_alerts: list[str] = []
            if (
                eff_hr is not None
                and trends.hr_7d_avg is not None
                and (eff_hr - trends.hr_7d_avg) >= 15.0
            ):
                health_alerts.append(
                    f"elevated_heart_rate (+{round(eff_hr - trends.hr_7d_avg, 1)} bpm vs 7d avg)"
                )
            if trends.weight_change is not None and abs(trends.weight_change) >= 2.0:
                health_alerts.append(f"sudden_weight_shift ({trends.weight_change:+.2f} kg)")

            self.hass.bus.async_fire(
                EVENT_WEIGH_IN,
                {
                    "mac": self.mac,
                    "person": member.name,
                    "member_id": member.member_id,
                    "weight": weight_kg,
                    "body_fat": metrics.body_fat if metrics else None,
                    "heart_rate": eff_hr,
                    "weigh_in_time": time_str,
                    "weight_change": trends.weight_change,
                    "body_fat_change": trends.body_fat_change,
                    "weight_7d_avg": trends.weight_7d_avg,
                    "weight_30d_change": trends.weight_30d_change,
                    "trend_direction": trends.trend_direction,
                    "trend_summary": trend_summary,
                    "health_alert": "; ".join(health_alerts) if health_alerts else None,
                    "summary_text": summary_text,
                    "method": result.method,
                    "ambiguous": result.ambiguous,
                    "source": source,
                    "timestamp": timestamp,
                },
            )
        self._notify_listeners()
        return result

    @callback
    def _handle_ble_advertisement(
        self,
        service_info: BluetoothServiceInfoBleak,
        change: BluetoothChange,
    ) -> None:
        if service_info.rssi is not None and service_info.rssi != self.device_state.rssi:
            self.device_state = replace(self.device_state, rssi=service_info.rssi)

        raw = service_info.service_data.get(FE95_SERVICE_UUID)
        if raw:
            measurement = self._parser.parse(raw, rssi=service_info.rssi)
            if measurement is not None:
                self.device_state = replace(
                    self.device_state,
                    rssi=measurement.rssi,
                    stabilized=measurement.stabilized,
                )
                if measurement.weight is not None:
                    if measurement.stabilized:
                        self._cancel_passive_settle()
                        self._route_passive_measurement(
                            weight_kg=measurement.weight,
                            timestamp=measurement.timestamp,
                            profile_id=measurement.profile_id,
                            heart_rate=measurement.heart_rate,
                            impedance_low=measurement.impedance_low,
                            impedance_high=measurement.impedance_high,
                        )
                    else:
                        self._schedule_passive_settle()
                self._notify_listeners()
            elif service_info.rssi is not None:
                self._notify_listeners()
        elif service_info.rssi is not None:
            self._notify_listeners()

        if self._enable_gatt and not self._stopped:
            self._maybe_start_gatt_session(service_info.device)

    @callback
    def _route_passive_measurement(
        self,
        *,
        weight_kg: float | None,
        timestamp: int | None,
        profile_id: int | None,
        heart_rate: int | None,
        impedance_low: float | None,
        impedance_high: float | None,
    ) -> None:
        """Route a passive-BLE weigh-in (event de-duplication happens centrally)."""
        if weight_kg is None:
            return
        self._route_measurement(
            weight_kg=weight_kg,
            timestamp=timestamp or int(time.time()),
            profile_id=profile_id,
            heart_rate=heart_rate,
            impedance_low=impedance_low,
            impedance_high=impedance_high,
            emit_event=True,
        )

    @callback
    def _schedule_passive_settle(self) -> None:
        """Arm or renew the fallback timer for a missing trailing 250 kHz packet."""
        self._passive_settle_deadline = (
            time.monotonic() + PASSIVE_SETTLE_TIMEOUT_SECONDS
        )
        if self._passive_settle_task is None or self._passive_settle_task.done():
            self._passive_settle_task = self.hass.async_create_task(
                self._async_passive_settle_watch(),
                name=f"xiaomi_scale_4pro_passive_settle_{self.mac}",
            )

    @callback
    def _cancel_passive_settle(self) -> None:
        if self._passive_settle_task is not None and not self._passive_settle_task.done():
            self._passive_settle_task.cancel()
        self._passive_settle_task = None

    async def _async_passive_settle_watch(self) -> None:
        """Record the weigh-in with 50 kHz only when the 250 kHz packet never came."""
        loop = asyncio.get_running_loop()
        while not self._stopped:
            remaining = self._passive_settle_deadline - loop.time()
            if remaining > 0:
                await asyncio.sleep(remaining)
                continue
            state = self._parser.state
            if state.weight is None:
                return
            _LOGGER.info(
                "Passive weigh-in %.2f kg got no 250 kHz packet within %.0fs; "
                "routing with 50 kHz impedance only",
                state.weight,
                PASSIVE_SETTLE_TIMEOUT_SECONDS,
            )
            self.device_state = replace(self.device_state, stabilized=True)
            self._route_passive_measurement(
                weight_kg=state.weight,
                timestamp=state.timestamp,
                profile_id=state.profile_id,
                heart_rate=state.heart_rate,
                impedance_low=state.impedance_low,
                impedance_high=state.impedance_high,
            )
            self._notify_listeners()
            return

    @callback
    def _maybe_start_gatt_session(self, ble_device: Any) -> None:
        if self._gatt_task is not None and not self._gatt_task.done():
            return
        now = time.monotonic()
        if now < self._gatt_paused_until:
            return
        if now - self._last_gatt_attempt < GATT_COOLDOWN_SECONDS:
            return
        self._last_gatt_attempt = now
        self._gatt_task = self.hass.async_create_task(
            self._async_run_gatt_session(ble_device),
            name=f"xiaomi_scale_4pro_gatt_{self.mac}",
        )

    async def _async_run_gatt_session(self, ble_device: Any) -> None:
        assert self._ble_token is not None
        device = (
            async_ble_device_from_address(self.hass, self.mac, connectable=True)
            or ble_device
        )
        if device is None:
            return

        session: Scale4ProSession | None = None

        def _on_disconnect(_client: BleakClient) -> None:
            if session is not None:
                session.mark_disconnected()

        client: BleakClient | None = None
        try:
            client = await establish_connection(
                BleakClient,
                device,
                self.mac,
                disconnected_callback=_on_disconnect,
                max_attempts=2,
            )
            session = Scale4ProSession(client, self._ble_token)
            await session.login()
            self._active_session = session
            _LOGGER.debug("GATT login succeeded for %s", self.mac)

            await self._async_flush_pending_commands(session)

            if not self._device_info_fetched:
                try:
                    sw_ver, sn = await session.read_device_info(timeout=3.0)
                    if sw_ver or sn:
                        self._device_info_fetched = True
                        self.device_state = replace(
                            self.device_state,
                            sw_version=sw_ver or self.device_state.sw_version,
                            serial_number=sn or self.device_state.serial_number,
                        )
                        dev_reg = dr.async_get(self.hass)
                        if dev_entry := dev_reg.async_get_device(
                            identifiers={(DOMAIN, self.mac)}
                        ):
                            dev_reg.async_update_device(
                                dev_entry.id,
                                sw_version=sw_ver,
                                serial_number=sn,
                            )
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_device_info skipped: %s", err)

            try:
                batt = await session.read_battery(timeout=3.0)
                if batt is not None:
                    self.device_state = replace(
                        self.device_state,
                        battery_status=BATTERY_STATUS_MAP.get(batt, str(batt)),
                    )
                    self._notify_listeners()
                    await self._async_save_history()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GATT read_battery skipped: %s", err)

            if "unit" not in self._pending_commands:
                try:
                    unit_code = await session.read_unit(timeout=2.5)
                    if unit_code is not None and (unit := CODE_TO_UNIT.get(unit_code)):
                        self.device_state = replace(self.device_state, unit=unit)
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_unit skipped: %s", err)

            if "work_mode" not in self._pending_commands:
                try:
                    mode_code = await session.read_work_mode(timeout=2.5)
                    if mode_code is not None and (
                        mode := CODE_TO_WORK_MODE.get(mode_code)
                    ):
                        self.device_state = replace(self.device_state, work_mode=mode)
                        self._notify_listeners()
                        await self._async_save_history()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("GATT read_work_mode skipped: %s", err)

            try:
                records = await session.request_offline_data(timeout=8.0)
                self._apply_offline_records(records)
                if cleanup_idxs := select_offline_cleanup_idxs(records):
                    try:
                        await session.reply_offline_idxs(cleanup_idxs, timeout=4.0)
                        self.device_state = replace(
                            self.device_state,
                            offline_records_count=max(0, len(records) - len(cleanup_idxs)),
                        )
                        self._notify_listeners()
                        await self._async_save_history()
                        _LOGGER.info(
                            "Offline storage reached %d records; pruned %d oldest entries: %s",
                            len(records),
                            len(cleanup_idxs),
                            cleanup_idxs,
                        )
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning("Offline cleanup reply_offline_idxs failed: %s", err)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("GATT request_offline_data skipped: %s", err)

            while not self._stopped and not session.disconnected:
                event = await session.next_event(timeout=GATT_IDLE_TIMEOUT_SECONDS)
                if event is None:
                    break
                self._apply_gatt_event(event)
                # Short-lived session: release BLE promptly once weigh-in completes
                if event.type == "final":
                    await asyncio.sleep(0.5)
                    break
        except BadTokenError as err:
            _LOGGER.error("GATT login failed for %s: %s", self.mac, err)
            self._gatt_paused_until = time.monotonic() + GATT_FAILURE_BACKOFF_SECONDS
        except asyncio.CancelledError:
            # Cancellation is expected on reload/unload: clean up in `finally`
            # but never swallow it, or the surrounding task stays "alive".
            _LOGGER.debug("GATT session cancelled for %s", self.mac)
            raise
        except (AuthError, TimeoutError) as err:
            _LOGGER.debug("GATT session ended for %s: %s", self.mac, err)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("GATT connection error for %s: %s", self.mac, err)
            # Polite backoff so we don't fight Mi Home App if it holds the scale
            self._gatt_paused_until = time.monotonic() + GATT_FAILURE_BACKOFF_SECONDS
        finally:
            self._active_session = None
            if client is not None and client.is_connected:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass

    @callback
    def _apply_gatt_event(self, event: Any) -> None:
        if event.type == "live":
            status_code = event.measure_status
            status_str = (
                MEASURE_STATUS_MAP.get(status_code, str(status_code))
                if status_code is not None
                else self.device_state.measure_status
            )
            # Monotonic stage progression: idle -> stage1_weight (0) ->
            # stage2_body_fat (1) -> stage3_heart_rate (2) -> completed.  An
            # out-of-order frame keeps the current stage but still updates the
            # live weight, otherwise a late GATT attach would freeze the sensor.
            cur_stage = self.device_state.measure_stage
            next_stage = advance_measure_stage(cur_stage, status_code)
            if status_code is not None and next_stage == cur_stage:
                _LOGGER.debug(
                    "MeasureStatus %s arrived out of order in stage %s; "
                    "live weight updated, stage unchanged",
                    status_code,
                    cur_stage,
                )
            self.device_state = replace(
                self.device_state,
                live_weight=(
                    event.weight_kg
                    if event.weight_kg is not None
                    else self.device_state.live_weight
                ),
                measure_status=status_str,
                measure_stage=next_stage,
            )
            if status_code == MEASURE_STATUS_SMALL_OBJECT and event.weight_kg is not None:
                self._route_measurement(
                    weight_kg=event.weight_kg,
                    timestamp=int(time.time()),
                    measure_status=MEASURE_STATUS_SMALL_OBJECT,
                    emit_event=True,
                )
            else:
                self._notify_listeners()
        elif event.type == "prop_changed":
            changed = False
            if event.battery_status is not None:
                self.device_state = replace(
                    self.device_state,
                    battery_status=BATTERY_STATUS_MAP.get(
                        event.battery_status, str(event.battery_status)
                    ),
                )
                changed = True
            if event.unit_code is not None:
                unit = CODE_TO_UNIT.get(event.unit_code)
                if unit:
                    self.device_state = replace(self.device_state, unit=unit)
                    changed = True
            if event.work_mode_code is not None:
                mode = CODE_TO_WORK_MODE.get(event.work_mode_code)
                if mode:
                    self.device_state = replace(self.device_state, work_mode=mode)
                    changed = True
            if changed:
                self._notify_listeners()
        elif event.type == "battery" and event.battery_status is not None:
            self.device_state = replace(
                self.device_state,
                battery_status=BATTERY_STATUS_MAP.get(
                    event.battery_status, str(event.battery_status)
                ),
            )
            self._notify_listeners()
        elif event.type == "unit_status" and event.unit_code is not None:
            unit = CODE_TO_UNIT.get(event.unit_code)
            if unit:
                self.device_state = replace(self.device_state, unit=unit)
                self._notify_listeners()
        elif event.type == "pet_measure" and event.weight_kg is not None:
            self.device_state = replace(self.device_state, pet_weight=event.weight_kg)
            self.hass.bus.async_fire(
                EVENT_PET_WEIGHT, {"mac": self.mac, "weight": event.weight_kg}
            )
            self._notify_listeners()
        elif event.type == "baby_measure" and event.weight_kg is not None:
            self.device_state = replace(self.device_state, baby_weight=event.weight_kg)
            self.hass.bus.async_fire(
                EVENT_BABY_WEIGHT, {"mac": self.mac, "weight": event.weight_kg}
            )
            self._notify_listeners()
        elif event.type == "balance_measure" and event.duration_s is not None:
            self.device_state = replace(
                self.device_state, balance_duration=event.duration_s
            )
            self.hass.bus.async_fire(
                EVENT_BALANCE_RESULT,
                {"mac": self.mac, "duration_s": event.duration_s},
            )
            self._notify_listeners()
        elif event.type == "final" and event.weight_kg is not None:
            self.device_state = replace(
                self.device_state,
                live_weight=event.weight_kg,
                measure_status="locked",
                measure_stage="completed",
                stabilized=True,
            )
            self._route_measurement(
                weight_kg=event.weight_kg,
                timestamp=event.timestamp or int(time.time()),
                profile_id=event.profile_id,
                heart_rate=event.heart_rate,
                impedance_low=event.impedance_low_ohm,
                impedance_high=event.impedance_high_ohm,
                measure_status=1,
                data_status=event.data_status,
                scale_body=event.body,
                emit_event=True,
            )

    @callback
    def _apply_offline_records(self, records: list[StoredRecord]) -> None:
        self.device_state = replace(
            self.device_state, offline_records_count=len(records)
        )
        if not records:
            self._notify_listeners()
            return

        # Replay oldest-to-newest so history & trends stay chronologically accurate
        ordered = sorted(records, key=lambda r: (r.timestamp, r.index))
        for idx, rec in enumerate(ordered):
            is_last = idx == len(ordered) - 1
            self._route_measurement(
                weight_kg=rec.weight_kg,
                timestamp=rec.timestamp,
                profile_id=rec.profile_id,
                heart_rate=rec.heart_rate,
                impedance_low=rec.impedance_low_ohm,
                impedance_high=rec.impedance_high_ohm,
                data_status=rec.data_status,
                scale_body=rec.body,
                emit_event=is_last,
            )
