"""Weigh-in routing: identification result -> state, history, and events.

Extracted from coordinator.py.  ``route_measurement`` operates on the
coordinator object (duck-typed) so coordinator.py only wires BLE/GATT
entry points and delegates measured weigh-ins here.
"""

from __future__ import annotations

from dataclasses import replace
import logging
import time
from typing import Any

_LOGGER = logging.getLogger(__name__)

from .body_metrics import resolve_metrics
from .const import (
    EVENT_SMALL_OBJECT,
    EVENT_WEIGH_IN,
)
from .history import WeighInSnapshot
from .identifier import IdentificationResult, identify_weigh_in
from .state import MemberState
from .texts import (
    build_guest_summary,
    build_member_summary,
    format_local_time as _fmt_local_time,
    person_label,
)


def _health_alerts(
    heart_rate: int | None, weight_change: float | None, hr_7d_avg: float | None
) -> list[str]:
    """Build human-readable health alert strings for a weigh-in event."""
    alerts: list[str] = []
    if (
        heart_rate is not None
        and hr_7d_avg is not None
        and (heart_rate - hr_7d_avg) >= 15.0
    ):
        alerts.append(
            f"elevated_heart_rate (+{round(heart_rate - hr_7d_avg, 1)} bpm vs 7d avg)"
        )
    if weight_change is not None and abs(weight_change) >= 2.0:
        alerts.append(f"sudden_weight_shift ({weight_change:+.2f} kg)")
    return alerts


def route_measurement(
    coord,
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
    record_path: str | None = None,
) -> IdentificationResult:
    """Identify who weighed in, update state + history + trends, and fire HA event."""
    if emit_event and not coord._weigh_in_deduper.should_emit_event(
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
        members=coord.members,
        profile_id=profile_id,
        impedance_low=impedance_low,
        impedance_high=impedance_high,
        measure_status=measure_status,
        data_status=data_status,
        dynamic_baselines=coord.history.get_dynamic_baselines(),
    )

    if result.kind == "small_object":
        small_label = person_label(coord.language, "small_object")
        coord.history.append_logcat(
            timestamp=timestamp,
            weight=weight_kg,
            assigned_to="small_object",
            assigned_name=small_label,
            method=result.method,
            profile_id=profile_id,
        )
        coord._schedule_save()
        coord.device_state = replace(
            coord.device_state,
            small_object_weight=weight_kg,
            last_person=small_label,
            last_match_method=result.method,
            last_ambiguous=result.ambiguous,
            last_record_time=timestamp,
            last_record_path=record_path or coord.device_state.last_record_path,
        )
        if emit_event:
            coord.hass.bus.async_fire(
                EVENT_SMALL_OBJECT,
                {"mac": coord.mac, "weight": weight_kg, "timestamp": timestamp},
            )
        coord._notify_listeners()
        return result

    if result.kind == "guest" or result.member is None:
        guest_label = person_label(coord.language, "guest")
        coord.history.append_logcat(
            timestamp=timestamp,
            weight=weight_kg,
            assigned_to="guest",
            assigned_name=guest_label,
            method=result.method,
            ambiguous=result.ambiguous,
            heart_rate=heart_rate,
            impedance_low=impedance_low,
            impedance_high=impedance_high,
            profile_id=profile_id,
            body=scale_body
            if scale_body and "body_fat" in scale_body
            else None,
        )
        coord._schedule_save()
        coord.guest_state = replace(
            coord.guest_state,
            weight=weight_kg,
            heart_rate=heart_rate or coord.guest_state.heart_rate,
            impedance_low=impedance_low
            if impedance_low is not None
            else coord.guest_state.impedance_low,
            impedance_high=impedance_high
            if impedance_high is not None
            else coord.guest_state.impedance_high,
            profile_id=profile_id,
            timestamp=timestamp,
        )
        coord.device_state = replace(
            coord.device_state,
            last_person=guest_label,
            last_match_method=result.method,
            last_ambiguous=result.ambiguous,
            last_record_time=timestamp,
            last_record_path=record_path or coord.device_state.last_record_path,
        )
        if emit_event:
            time_str = _fmt_local_time(timestamp)
            coord.hass.bus.async_fire(
                EVENT_WEIGH_IN,
                {
                    "mac": coord.mac,
                    "person": guest_label,
                    "member_id": None,
                    "weight": weight_kg,
                    "weigh_in_time": time_str,
                    "summary_text": build_guest_summary(
                        weight_kg, timestamp, coord.language
                    ),
                    "method": result.method,
                    "ambiguous": result.ambiguous,
                    "timestamp": timestamp,
                },
            )
        coord._notify_listeners()
        return result

    member = result.member
    prev_state = coord.member_states.get(member.member_id, MemberState())
    eff_imp_low = (
        impedance_low if impedance_low is not None else prev_state.impedance_low
    )
    eff_imp_high = (
        impedance_high if impedance_high is not None else prev_state.impedance_high
    )
    eff_hr = heart_rate if heart_rate is not None else prev_state.heart_rate

    body = scale_body or {}
    metrics, source = resolve_metrics(
        weight_kg,
        member.height,
        member.current_age,
        member.sex,
        impedance=eff_imp_low,
        scale_body=scale_body,
    )

    snap = WeighInSnapshot(
        timestamp=timestamp,
        weight=weight_kg,
        body_fat=metrics.body_fat if metrics else None,
        muscle_mass=metrics.muscle_mass if metrics else None,
        impedance_low=eff_imp_low,
        impedance_high=eff_imp_high,
        heart_rate=eff_hr,
        body=scale_body
        if scale_body and "body_fat" in scale_body
        else None,
    )
    trends, _is_new = coord.history.record(member.member_id, snap)
    coord.history.append_logcat(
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
        body=snap.body,
    )
    coord._schedule_save()

    time_str, trend_summary, summary_text = build_member_summary(
        member.name,
        weight_kg,
        timestamp,
        metrics.body_fat if metrics else None,
        trends,
        coord.language,
    )

    coord.member_states[member.member_id] = MemberState(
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
    coord.device_state = replace(
        coord.device_state,
        last_person=member.name,
        last_match_method=result.method,
        last_ambiguous=result.ambiguous,
        last_record_time=timestamp,
        last_record_path=record_path or coord.device_state.last_record_path,
    )

    if emit_event:
        health_alerts = _health_alerts(
            eff_hr, trends.weight_change, trends.hr_7d_avg
        )

        coord.hass.bus.async_fire(
            EVENT_WEIGH_IN,
            {
                "mac": coord.mac,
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
    coord._notify_listeners()
    return result
