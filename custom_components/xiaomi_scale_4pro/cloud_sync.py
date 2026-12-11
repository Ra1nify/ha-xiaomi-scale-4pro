"""Xiaomi Cloud sync orchestration (mixin for the coordinator)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
import json
import re
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .cloud import (
    CloudCredentials,
    CloudMember,
    XiaomiScaleCloudClient,
    birthdate_from_ms,
    build_sync_pairs,
    validate_sync_plan,
)
from .const import (
    CLOUD_SYNC_MERGE,
    CLOUD_SYNC_OVERWRITE,
    CONF_BINDKEY,
    CONF_BIRTHDATE,
    CONF_BLE_TOKEN,
    CONF_CLOUD_BINDINGS,
    CONF_CLOUD_DID,
    CONF_CLOUD_ENABLED,
    CONF_CLOUD_REGION,
    CONF_CLOUD_SERVICE_TOKEN,
    CONF_CLOUD_SSECURITY,
    CONF_CLOUD_USER_ID,
    CONF_HEIGHT,
    CONF_MEMBER_NAME,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    SUBENTRY_TYPE_MEMBER,
)
from .history import WeighInSnapshot
from .state import MemberState
from .texts import service_error


class CloudSyncMixin:
    """Cloud credential, slot fetch, and bi-directional sync operations."""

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
            raise ValueError(service_error(self.language, "cloud_not_enabled"))
        session = async_get_clientsession(self.hass)
        client = XiaomiScaleCloudClient(session, creds)
        if not creds.did:
            found_did = await client.find_scale_did(self.mac)
            if not found_did:
                raise ValueError(
                    service_error(
                        self.language, "cloud_scale_not_found", mac=self.mac
                    )
                )
            creds.did = found_did
        return client

    async def async_fetch_scale_credentials(self) -> dict[str, Any]:
        """Fetch and format-validate BLE credentials for this scale from cloud.

        Returns a dict with whichever of ``token`` (24 hex) and
        ``beaconkey`` (32 hex) the cloud returned, lowercased; malformed
        values are dropped rather than applied.
        """
        client = await self._get_cloud_client()
        raw = await client.fetch_scale_credentials(self.mac)
        validated: dict[str, Any] = {}
        token = str(raw.get("token") or "")
        if re.fullmatch(r"[0-9a-fA-F]{24}", token):
            validated["token"] = token.lower()
        beaconkey = str(raw.get("beaconkey") or "")
        if re.fullmatch(r"[0-9a-fA-F]{32}", beaconkey):
            validated["beaconkey"] = beaconkey.lower()
        if raw.get("did"):
            validated["did"] = raw["did"]
        return validated

    async def async_apply_scale_credentials(
        self, token: str | None = None, beaconkey: str | None = None
    ) -> dict[str, Any]:
        """Persist fetched BLE credentials into the entry options.

        Only format-valid values are written; the config-entry update
        listener reloads the entry so the new credentials take effect.
        """
        updates: dict[str, Any] = {}
        if token:
            if not re.fullmatch(r"[0-9a-fA-F]{24}", token):
                raise ValueError("invalid_credentials")
            updates[CONF_BLE_TOKEN] = token.lower()
        if beaconkey:
            if not re.fullmatch(r"[0-9a-fA-F]{32}", beaconkey):
                raise ValueError("invalid_credentials")
            updates[CONF_BINDKEY] = beaconkey.lower()
        if not updates:
            raise ValueError("invalid_credentials")
        new_opts = dict(self.entry.options)
        new_opts.update(updates)
        self.hass.config_entries.async_update_entry(self.entry, options=new_opts)
        return {"applied": sorted(updates)}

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
                    member_data: dict[str, Any] = {
                        CONF_MEMBER_NAME: mi_u.name,
                        CONF_HEIGHT: int(mi_u.height),
                        CONF_SEX: mi_u.sex,
                        CONF_PROFILE_ID: mi_u.account_code,
                        CONF_REF_WEIGHT: mi_u.weight_target,
                        CONF_REF_IMPEDANCE: None,
                    }
                    if mi_u.birth_ms:
                        member_data[CONF_BIRTHDATE] = birthdate_from_ms(
                            mi_u.birth_ms
                        ).isoformat()
                    else:
                        # Cloud profile carries only an age: store the
                        # corresponding Jan 1 birthdate, never an age field.
                        cloud_age = int(mi_u.age or 0) or 30
                        member_data[CONF_BIRTHDATE] = date(
                            max(1900, date.today().year - cloud_age), 1, 1
                        ).isoformat()
                    sub = ConfigSubentry(
                        data=member_data,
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
                        age=ha_m.current_age,
                        sex=ha_m.sex,
                        weight_target=latest_wt,
                        birthdate=ha_m.birthdate,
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
                        age=ha_m.current_age,
                        sex=ha_m.sex,
                        weight_target=latest_wt,
                        birthdate=ha_m.birthdate,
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
