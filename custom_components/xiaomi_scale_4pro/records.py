"""Record operations: query/assign/delete/clear/merge/export (coordinator mixin)."""

from __future__ import annotations

from dataclasses import asdict, replace
import csv
from datetime import date
import io
from typing import Any

from homeassistant.config_entries import ConfigSubentry

from .body_metrics import BodyMetrics, resolve_metrics
from .const import (
    CONF_BIRTHDATE,
    CONF_CLOUD_BINDINGS,
    CONF_HEIGHT,
    CONF_MEMBER_NAME,
    CONF_PROFILE_ID,
    CONF_REF_IMPEDANCE,
    CONF_REF_WEIGHT,
    CONF_SEX,
    DEFAULT_SEX,
    MAX_MEMBERS,
    MAX_SCALE_SLOTS,
    SEX_FEMALE,
    SEX_MALE,
    SUBENTRY_TYPE_MEMBER,
)
from .history import WeighInSnapshot
from .identifier import MemberProfile, parse_birthdate
from .members import slot_owner
from .state import MemberState
from .texts import (
    build_member_summary,
    build_trend_summary,
    format_local_time as _fmt_local_time,
    person_label,
)


class RecordOperationsMixin:
    """Unified member-history record reads and mutations."""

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
                "trend_summary": build_trend_summary(state.trends, self.language),
                "total_records": state.trends.total_records,
            },
            "records": records,
        }
    def _rebuild_member_state(self, member_id: str) -> None:
        """Rebuild one member's cached state from its remaining snapshots."""
        trends = self.history.get_trends(member_id)
        snaps = self.history.get_snapshots(member_id)
        if not snaps:
            self.member_states[member_id] = MemberState(trends=trends)
            return
        latest = snaps[-1]
        prof = self._members_by_id.get(member_id)
        metrics: BodyMetrics | None = None
        metrics_source = "local"
        summary_text: str | None = None
        if prof is not None:
            metrics, metrics_source = resolve_metrics(
                latest.weight,
                prof.height,
                prof.current_age,
                prof.sex,
                impedance=latest.impedance_low,
                scale_body=latest.body,
                log_body_fat=latest.body_fat,
                log_muscle=latest.muscle_mass,
                log_source="scale" if latest.body_fat is not None else None,
            )
            _, _, summary_text = build_member_summary(
                prof.name,
                latest.weight,
                latest.timestamp,
                latest.body_fat,
                trends,
                self.language,
            )
        self.member_states[member_id] = MemberState(
            weight=latest.weight,
            heart_rate=latest.heart_rate,
            impedance_low=latest.impedance_low,
            impedance_high=latest.impedance_high,
            timestamp=latest.timestamp,
            metrics=metrics,
            metrics_source=metrics_source,
            trends=trends,
            summary_text=summary_text,
        )
    def query_logcat(
        self,
        member: str | None = None,
        ambiguous_only: bool = False,
        start_time: int | None = None,
        end_time: int | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Query the unified weigh-in logcat (all buckets) with filters."""
        member_id: str | None = None
        if member is not None:
            cleaned = member.strip()
            if cleaned.lower() in ("guest", "small_object"):
                member_id = cleaned.lower()
            else:
                prof = self.resolve_member(cleaned)
                if prof is None:
                    raise ValueError(f"Unknown member: {member}")
                member_id = prof.member_id
        entries, total = self.history.query_logcat(
            member_id=member_id,
            ambiguous_only=ambiguous_only,
            start_time=start_time,
            end_time=end_time,
            offset=offset,
            limit=limit,
        )
        return {
            "entries": [asdict(e) for e in entries],
            "total": total,
            "member_id": member_id,
            "members": [
                {
                    "id": m.member_id,
                    "name": m.name,
                    "profile_id": m.profile_id,
                }
                for m in self.members
            ],
        }
    async def async_delete_record(
        self,
        log_id: int | None = None,
        member: str | None = None,
        timestamp: int | None = None,
    ) -> dict[str, Any] | None:
        """Delete one weigh-in (logcat entry + member snapshot) from storage.

        Address the record by ``log_id``, or by ``member`` + ``timestamp``
        (nearest log entry for that member inside the 15 s merge window).
        Returns the deletion summary, or None when nothing matches.
        """
        entry = None
        if log_id is not None:
            entry = self.history.get_log_entry(log_id)
        elif member is not None and timestamp is not None:
            prof = self.resolve_member(member)
            if prof is None:
                raise ValueError(f"Unknown member: {member}")
            best: Any = None
            best_delta = 16
            for candidate in self.history.logcat:
                if candidate.assigned_to != prof.member_id:
                    continue
                delta = abs(candidate.timestamp - timestamp)
                if delta < best_delta:
                    best, best_delta = candidate, delta
            entry = best
        else:
            raise ValueError("Provide log_id, or member together with timestamp.")

        if entry is None:
            return None

        old_owner = entry.assigned_to
        self.history.remove_log_entry(entry.log_id)
        if old_owner in self.member_states:
            self.history.remove_snapshot(old_owner, entry.timestamp)
            self._rebuild_member_state(old_owner)
        elif old_owner == "guest" and self.guest_state.timestamp == entry.timestamp:
            self.guest_state = MemberState()
        self._schedule_save()
        self._notify_listeners()
        return {
            "log_id": entry.log_id,
            "member_id": old_owner,
            "timestamp": entry.timestamp,
            "weight": entry.weight,
            "deleted": True,
        }
    async def async_clear_history(self, member: str) -> dict[str, Any]:
        """Clear all stored weigh-ins for one member (or the guest bucket)."""
        if member.strip().lower() == "guest":
            removed_logs = self.history.clear_guest_log()
            self.guest_state = MemberState()
            self._schedule_save()
            self._notify_listeners()
            return {
                "member_id": "guest",
                "removed_records": 0,
                "removed_log_entries": removed_logs,
            }
        prof = self.resolve_member(member)
        if prof is None:
            raise ValueError(f"Unknown member: {member}")
        logs_before = len(self.history.logcat)
        removed = self.history.clear_member(prof.member_id)
        self.member_states[prof.member_id] = MemberState()
        self._schedule_save()
        self._notify_listeners()
        return {
            "member_id": prof.member_id,
            "removed_records": removed,
            "removed_log_entries": logs_before - len(self.history.logcat),
        }
    def export_member_history(
        self,
        member: str,
        fmt: str = "json",
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        """Export one member's records as structured data or CSV text."""
        prof = self.resolve_member(member)
        if prof is None:
            raise ValueError(f"Unknown member: {member}")
        records = self.history.query_history(
            prof.member_id,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
        )
        csv_text: str | None = None
        if fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(
                [
                    "timestamp",
                    "time_iso",
                    "weight",
                    "body_fat",
                    "muscle_mass",
                    "heart_rate",
                    "impedance_low",
                    "impedance_high",
                ]
            )
            for record in records:
                writer.writerow(
                    [
                        record["timestamp"],
                        record["time_iso"],
                        record["weight"],
                        record["body_fat"],
                        record["muscle_mass"],
                        record["heart_rate"],
                        record["impedance_low"],
                        record["impedance_high"],
                    ]
                )
            csv_text = buffer.getvalue()
        return {
            "member_id": prof.member_id,
            "name": prof.name,
            "format": fmt,
            "count": len(records),
            "records": [] if fmt == "csv" else records,
            "csv": csv_text,
        }
    async def async_merge_members(
        self,
        source_ids: list[str],
        new_profile: dict[str, Any],
        delete_sources: bool = True,
    ) -> dict[str, Any]:
        """Merge two or more members into a brand-new member (local data only).

        The new profile is fully specified by the caller (manual entry);
        its display name may duplicate an existing member because identity
        is the internal member_id.  Source members are deleted by default
        (their scale slots become reusable, including by the new member);
        cloud bindings of sources are always dropped so the merged member
        starts unbound.  The config-entry reload triggered by subentry
        changes is deferred until the merge has fully finished.
        """
        self._defer_reload = True
        try:
            return await self._async_merge_members(
                source_ids, new_profile, delete_sources
            )
        finally:
            self._defer_reload = False
            self._flush_deferred_reload()
    async def _async_merge_members(
        self,
        source_ids: list[str],
        new_profile: dict[str, Any],
        delete_sources: bool,
    ) -> dict[str, Any]:
        """Validate and execute a member merge (see async_merge_members)."""
        sources: list[MemberProfile] = []
        seen: set[str] = set()
        for raw in source_ids or []:
            prof = self.resolve_member(str(raw))
            if prof is None:
                raise ValueError(f"Unknown member: {raw}")
            if prof.member_id not in seen:
                seen.add(prof.member_id)
                sources.append(prof)
        if len(sources) < 2:
            raise ValueError("merge_sources_required")
        source_id_set = {m.member_id for m in sources}

        name = str(new_profile.get(CONF_MEMBER_NAME, "") or "").strip()
        try:
            height = float(new_profile.get(CONF_HEIGHT, 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("merge_profile_invalid") from None
        sex = str(new_profile.get(CONF_SEX, DEFAULT_SEX) or DEFAULT_SEX)
        birthdate = parse_birthdate(new_profile.get(CONF_BIRTHDATE))
        try:
            profile_id = int(new_profile.get(CONF_PROFILE_ID, 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("merge_profile_invalid") from None
        if (
            not name
            or not (50 <= height <= 300)
            or sex not in (SEX_MALE, SEX_FEMALE)
            or birthdate is None
            or birthdate > date.today()
            or not (0 <= profile_id <= MAX_SCALE_SLOTS)
        ):
            raise ValueError("merge_profile_invalid")
        if profile_id and slot_owner(
            self.members, profile_id, frozenset(source_id_set)
        ):
            raise ValueError("profile_id_taken")
        if not delete_sources and len(self.members) + 1 > MAX_MEMBERS:
            raise ValueError("max_members_reached")

        member_data = {
            CONF_MEMBER_NAME: name,
            CONF_HEIGHT: int(height),
            CONF_BIRTHDATE: birthdate.isoformat(),
            CONF_SEX: sex,
            CONF_PROFILE_ID: profile_id,
            CONF_REF_WEIGHT: None,
            CONF_REF_IMPEDANCE: None,
        }
        sub = ConfigSubentry(
            data=member_data,
            subentry_type=SUBENTRY_TYPE_MEMBER,
            title=name,
            unique_id=None,
        )
        self.hass.config_entries.async_add_subentry(self.entry, sub)
        target_id = sub.subentry_id

        added = 0
        for src in sources:
            for snap in self.history.get_snapshots(src.member_id):
                _, is_new = self.history.record(target_id, snap)
                added += int(is_new)
        rewritten = 0
        if delete_sources:
            rewritten = self.history.reassign_entries(
                source_id_set, target_id, name, method="merged"
            )

        bindings = self.get_cloud_bindings()
        kept_bindings = {
            key: value
            for key, value in bindings.items()
            if key not in source_id_set
        }
        if kept_bindings != bindings:
            new_opts = dict(self.entry.options)
            new_opts[CONF_CLOUD_BINDINGS] = kept_bindings
            self.hass.config_entries.async_update_entry(
                self.entry, options=new_opts
            )

        if delete_sources:
            for src in sources:
                self.hass.config_entries.async_remove_subentry(
                    self.entry, src.member_id
                )
                self.history.clear_member(src.member_id)
                self.member_states.pop(src.member_id, None)

        self._reload_member_profiles()
        self._rebuild_member_state(target_id)
        self._schedule_save()
        self._notify_listeners()
        return {
            "new_member_id": target_id,
            "name": name,
            "sources": sorted(source_id_set),
            "merged_records": added,
            "rewritten_log_entries": rewritten,
            "deleted_sources": delete_sources,
        }
    def _validate_member_profile(
        self, raw: dict[str, Any], exclude_ids: frozenset[str] = frozenset()
    ) -> dict[str, Any]:
        """Validate a panel-supplied member profile; return storage dict."""
        name = str(raw.get(CONF_MEMBER_NAME, "") or "").strip()
        try:
            height = float(raw.get(CONF_HEIGHT, 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("member_profile_invalid") from None
        sex = str(raw.get(CONF_SEX, DEFAULT_SEX) or DEFAULT_SEX)
        birthdate = parse_birthdate(raw.get(CONF_BIRTHDATE))
        try:
            profile_id = int(raw.get(CONF_PROFILE_ID, 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("member_profile_invalid") from None
        if (
            not name
            or not (50 <= height <= 300)
            or sex not in (SEX_MALE, SEX_FEMALE)
            or birthdate is None
            or birthdate > date.today()
            or not (0 <= profile_id <= MAX_SCALE_SLOTS)
        ):
            raise ValueError("member_profile_invalid")
        if profile_id and slot_owner(self.members, profile_id, exclude_ids):
            raise ValueError("profile_id_taken")
        return {
            CONF_MEMBER_NAME: name,
            CONF_HEIGHT: int(height),
            CONF_BIRTHDATE: birthdate.isoformat(),
            CONF_SEX: sex,
            CONF_PROFILE_ID: profile_id,
            CONF_REF_WEIGHT: None,
            CONF_REF_IMPEDANCE: None,
        }

    def _member_subentry(self, member_id: str) -> Any:
        subentry = getattr(self.entry, "subentries", {}).get(member_id)
        if subentry is None or subentry.subentry_type != SUBENTRY_TYPE_MEMBER:
            raise ValueError(f"Unknown member: {member_id}")
        return subentry

    async def async_create_member(self, profile: dict[str, Any]) -> dict[str, Any]:
        """Create a household member subentry (panel-owned entry point)."""
        self._defer_reload = True
        try:
            if len(self.members) >= MAX_MEMBERS:
                raise ValueError("max_members_reached")
            member_data = self._validate_member_profile(profile)
            sub = ConfigSubentry(
                data=member_data,
                subentry_type=SUBENTRY_TYPE_MEMBER,
                title=member_data[CONF_MEMBER_NAME],
                unique_id=None,
            )
            self.hass.config_entries.async_add_subentry(self.entry, sub)
            self._reload_member_profiles()
            self._notify_listeners()
            return {
                "member_id": sub.subentry_id,
                "name": member_data[CONF_MEMBER_NAME],
            }
        finally:
            self._defer_reload = False
            self._flush_deferred_reload()

    async def async_update_member(
        self, member_id: str, profile: dict[str, Any]
    ) -> dict[str, Any]:
        """Update an existing member subentry in place (panel entry point)."""
        self._defer_reload = True
        try:
            subentry = self._member_subentry(member_id)
            member_data = self._validate_member_profile(
                profile, frozenset({member_id})
            )
            for ref_key in (CONF_REF_WEIGHT, CONF_REF_IMPEDANCE):
                if subentry.data.get(ref_key) is not None:
                    member_data[ref_key] = subentry.data.get(ref_key)
            self.hass.config_entries.async_update_subentry(
                self.entry,
                subentry,
                data=member_data,
                title=member_data[CONF_MEMBER_NAME],
            )
            self._reload_member_profiles()
            self._rebuild_member_state(member_id)
            self._schedule_save()
            self._notify_listeners()
            return {"member_id": member_id, "name": member_data[CONF_MEMBER_NAME]}
        finally:
            self._defer_reload = False
            self._flush_deferred_reload()

    async def async_delete_member(self, member_id: str) -> dict[str, Any]:
        """Delete a member profile; recorded weigh-ins stay in the logcat."""
        self._defer_reload = True
        try:
            self._member_subentry(member_id)
            bindings = self.get_cloud_bindings()
            binding_removed = member_id in bindings
            if binding_removed:
                kept = {k: v for k, v in bindings.items() if k != member_id}
                new_opts = dict(self.entry.options)
                new_opts[CONF_CLOUD_BINDINGS] = kept
                self.hass.config_entries.async_update_entry(
                    self.entry, options=new_opts
                )
            self.hass.config_entries.async_remove_subentry(self.entry, member_id)
            self.member_states.pop(member_id, None)
            self._reload_member_profiles()
            self._schedule_save()
            self._notify_listeners()
            return {
                "member_id": member_id,
                "deleted": True,
                "binding_removed": binding_removed,
            }
        finally:
            self._defer_reload = False
            self._flush_deferred_reload()

    async def async_assign_record(
        self, target: str, log_id: int | None = None
    ) -> dict[str, Any] | None:
        """Manually archive/reassign a logcat weigh-in.

        ``target`` is a member (id or name), ``guest``, or ``small_object``.
        Scale-computed body fat/muscle stored on the log entry are preserved;
        local BIA only fills fields the scale did not provide.
        """
        entry = self.history.get_log_entry(log_id)
        if entry is None:
            return None

        target_clean = target.strip()
        lowered = target_clean.lower()
        target_bucket: str | None = None
        target_member: MemberProfile | None = None
        if lowered in ("guest", "small_object"):
            target_bucket = lowered
        else:
            # Prefer an exact member_id match so duplicate display names
            # (allowed after merges) stay unambiguous for callers.
            target_member = next(
                (m for m in self.members if m.member_id.lower() == lowered), None
            ) or next(
                (m for m in self.members if m.name.lower() == lowered), None
            )
            if target_member is None:
                raise ValueError(f"Unknown member target: {target}")

        # Remove from old member history if previously assigned to a member
        old_owner = entry.assigned_to
        if old_owner in self.member_states:
            self.history.remove_snapshot(old_owner, entry.timestamp)
            self._rebuild_member_state(old_owner)

        updated = None
        if target_bucket == "guest":
            guest_label = person_label(self.language, "guest")
            updated = self.history.update_log_assignment(
                entry.log_id, "guest", guest_label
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
                last_person=guest_label,
                last_match_method="manual_assign",
                last_ambiguous=False,
            )
        elif target_bucket == "small_object":
            small_label = person_label(self.language, "small_object")
            updated = self.history.update_log_assignment(
                entry.log_id, "small_object", small_label
            )
            self.device_state = replace(
                self.device_state,
                small_object_weight=entry.weight,
                last_person=small_label,
                last_match_method="manual_assign",
                last_ambiguous=False,
            )
        else:
            assert target_member is not None
            metrics, source = resolve_metrics(
                entry.weight,
                target_member.height,
                target_member.current_age,
                target_member.sex,
                impedance=entry.impedance_low,
                scale_body=entry.body,
                log_body_fat=entry.body_fat,
                log_muscle=entry.muscle_mass,
                log_source=entry.source,
            )
            snap = WeighInSnapshot(
                timestamp=entry.timestamp,
                weight=entry.weight,
                body_fat=entry.body_fat
                if entry.body_fat is not None
                else (metrics.body_fat if metrics else None),
                muscle_mass=entry.muscle_mass
                if entry.muscle_mass is not None
                else (metrics.muscle_mass if metrics else None),
                impedance_low=entry.impedance_low,
                impedance_high=entry.impedance_high,
                heart_rate=entry.heart_rate,
                body=entry.body,
            )
            self.history.record(target_member.member_id, snap)
            updated = self.history.update_log_assignment(
                entry.log_id,
                target_member.member_id,
                target_member.name,
                body_fat=snap.body_fat,
                muscle_mass=snap.muscle_mass,
            )
            # Rebuild from snapshots so assigning an older record never
            # regresses the member's current state to that older weigh-in.
            self._rebuild_member_state(target_member.member_id)
            self.device_state = replace(
                self.device_state,
                last_person=target_member.name,
                last_match_method="manual_assign",
                last_ambiguous=False,
            )

        self._schedule_save()
        self._notify_listeners()
        if updated is not None:
            return {
                "log_id": updated.log_id,
                "assigned_to": updated.assigned_to,
                "assigned_name": updated.assigned_name,
                "weight": updated.weight,
            }
        return None
    async def async_assign_records(
        self, target: str, log_ids: list[int]
    ) -> list[dict[str, Any]]:
        """Batch version of async_assign_record for panel bulk actions."""
        results: list[dict[str, Any]] = []
        for log_id in log_ids:
            result = await self.async_assign_record(target, log_id=log_id)
            if result is not None:
                results.append(result)
        return results
