"""3-tier hybrid person identification engine for Xiaomi Scale 4 Pro."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .const import WEIGHT_DATA_STATUS_MATCH_MORE

SMALL_OBJECT_MEASURE_STATUS = 5
SMALL_OBJECT_MAX_WEIGHT_KG = 15.0
WEIGHT_SIGMA_KG = 3.0
IMPEDANCE_SIGMA_OHM = 45.0
MAX_2D_DISTANCE = 2.5
MAX_1D_WEIGHT_DISTANCE = 2.0
AMBIGUITY_MARGIN = 0.35


@dataclass(frozen=True)
class MemberProfile:
    """Configured household member profile."""

    member_id: str
    name: str
    height: float
    age: int
    sex: str
    profile_id: int = 0
    reference_weight: float | None = None
    reference_impedance: float | None = None


@dataclass(frozen=True)
class IdentificationResult:
    """Result of matching a weigh-in to a member, guest, or small object."""

    kind: str  # "member" | "guest" | "small_object"
    member: MemberProfile | None = None
    method: str = "guest_unmatched"
    distance: float | None = None
    ambiguous: bool = False


def identify_weigh_in(
    weight_kg: float,
    members: list[MemberProfile],
    profile_id: int | None = None,
    impedance_low: float | None = None,
    measure_status: int | None = None,
    data_status: int = 0,
    dynamic_baselines: dict[str, tuple[float | None, float | None]] | None = None,
) -> IdentificationResult:
    """Identify who (or what) stepped on the scale using 3-tier matching.

    L3 (guard): Small object flag (MeasureStatus == 5) or light object (<15kg, no impedance).
    L1 (hardware): Exact firmware profile_id match when no multi-user collision occurred.
    L2 (biometric): 2D normalized distance on (weight, 50 kHz impedance) with guest threshold.
    """
    # L3: Small object / pet guard
    if measure_status == SMALL_OBJECT_MEASURE_STATUS:
        return IdentificationResult(kind="small_object", method="small_object_flag")
    if weight_kg < SMALL_OBJECT_MAX_WEIGHT_KG and impedance_low is None:
        return IdentificationResult(kind="small_object", method="light_weight")

    if not members:
        return IdentificationResult(kind="guest", method="no_members")

    # L1: Hardware firmware profile_id match
    if (
        profile_id is not None
        and profile_id > 0
        and data_status != WEIGHT_DATA_STATUS_MATCH_MORE
    ):
        for member in members:
            if member.profile_id == profile_id:
                return IdentificationResult(
                    kind="member",
                    member=member,
                    method="profile_id",
                    distance=0.0,
                )

    # Single-member catch-all convenience (profile_id == 0 and no reference weight configured)
    if (
        len(members) == 1
        and members[0].profile_id == 0
        and members[0].reference_weight is None
    ):
        return IdentificationResult(
            kind="member",
            member=members[0],
            method="single_member_fallback",
        )

    # L2: 2D (weight + 50 kHz impedance) nearest-neighbor distance
    baselines = dynamic_baselines or {}
    scored: list[tuple[float, MemberProfile, bool]] = []
    for member in members:
        dyn_w, dyn_imp = baselines.get(member.member_id, (None, None))
        ref_w = dyn_w if dyn_w is not None else member.reference_weight
        ref_imp = dyn_imp if dyn_imp is not None else member.reference_impedance
        if ref_w is None or ref_w <= 0:
            continue

        dw = (weight_kg - ref_w) / WEIGHT_SIGMA_KG
        if impedance_low is not None and ref_imp is not None and ref_imp > 0:
            dz = (impedance_low - ref_imp) / IMPEDANCE_SIGMA_OHM
            dist = math.hypot(dw, dz)
            used_2d = True
        else:
            dist = abs(dw)
            used_2d = False
        scored.append((dist, member, used_2d))

    if not scored:
        return IdentificationResult(kind="guest", method="no_reference_baselines")

    scored.sort(key=lambda item: item[0])
    best_dist, best_member, used_2d = scored[0]
    threshold = MAX_2D_DISTANCE if used_2d else MAX_1D_WEIGHT_DISTANCE

    if best_dist > threshold:
        return IdentificationResult(
            kind="guest",
            method="guest_threshold_exceeded",
            distance=round(best_dist, 3),
        )

    ambiguous = (
        len(scored) >= 2 and (scored[1][0] - best_dist) < AMBIGUITY_MARGIN
    ) or data_status == WEIGHT_DATA_STATUS_MATCH_MORE

    return IdentificationResult(
        kind="member",
        member=best_member,
        method="biometric_2d" if used_2d else "weight_1d",
        distance=round(best_dist, 3),
        ambiguous=ambiguous,
    )
