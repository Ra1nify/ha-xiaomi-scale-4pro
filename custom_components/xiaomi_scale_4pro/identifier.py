"""3-tier hybrid person identification engine for Xiaomi Scale 4 Pro."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import math

from .const import WEIGHT_DATA_STATUS_MATCH_MORE

SMALL_OBJECT_MEASURE_STATUS = 5
SMALL_OBJECT_MAX_WEIGHT_KG = 15.0
WEIGHT_SIGMA_KG = 3.0
IMPEDANCE_SIGMA_OHM = 45.0
IMPEDANCE_HIGH_SIGMA_OHM = 40.0
MAX_3D_DISTANCE = 3.0
MAX_2D_DISTANCE = 2.5
MAX_1D_WEIGHT_DISTANCE = 2.0
AMBIGUITY_MARGIN = 0.35


def parse_birthdate(value: object) -> date | None:
    """Parse a birthdate given as date/datetime or ISO ``YYYY-MM-DD`` text."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def age_from_birthdate(birthdate: date, today: date | None = None) -> int:
    """Return completed years between ``birthdate`` and ``today`` (local date)."""
    ref = today or date.today()
    years = ref.year - birthdate.year
    if (ref.month, ref.day) < (birthdate.month, birthdate.day):
        years -= 1
    return max(0, years)


def birthdate_from_age(age: int, today: date | None = None) -> date:
    """Best-effort birthdate (Jan 1) for legacy age-only member records."""
    ref = today or date.today()
    return date(max(1900, ref.year - int(age)), 1, 1)


@dataclass(frozen=True)
class MemberProfile:
    """Configured household member profile.

    ``age`` is kept as the legacy fallback for records stored before the
    birthdate field existed; ``birthdate`` (when set) is the source of truth
    and ``current_age`` derives the age used by BIA/cloud calculations.
    """

    member_id: str
    name: str
    height: float
    age: int
    sex: str
    profile_id: int = 0
    reference_weight: float | None = None
    reference_impedance: float | None = None
    reference_impedance_high: float | None = None
    birthdate: date | None = None

    @property
    def current_age(self) -> int:
        """Age derived from the birthdate when available, else the legacy age."""
        if self.birthdate is not None:
            return age_from_birthdate(self.birthdate)
        return self.age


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
    impedance_high: float | None = None,
    measure_status: int | None = None,
    data_status: int = 0,
    dynamic_baselines: dict[str, tuple[float | None, ...]] | None = None,
) -> IdentificationResult:
    """Identify who (or what) stepped on the scale using 3-tier matching.

    L3 (guard): Small object flag (MeasureStatus == 5) or light object (<15kg, no impedance).
    L1 (hardware): Exact firmware profile_id match when no multi-user collision occurred.
    L2 (biometric): Normalized distance over whichever of (weight, 50 kHz, 250 kHz)
    have both a measurement and a baseline, with a guest threshold that grows
    with dimensionality.  Dynamic baselines are (weight, imp_low, imp_high)
    triples; legacy 2-tuples are accepted.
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

    # L2: normalized nearest-neighbor distance over available dimensions
    # (weight, 50 kHz impedance, 250 kHz impedance).
    baselines = dynamic_baselines or {}
    scored: list[tuple[float, MemberProfile, int]] = []
    for member in members:
        dyn = baselines.get(member.member_id, (None, None, None))
        dyn_w = dyn[0] if len(dyn) > 0 else None
        dyn_imp = dyn[1] if len(dyn) > 1 else None
        dyn_imp_high = dyn[2] if len(dyn) > 2 else None
        ref_w = dyn_w if dyn_w is not None else member.reference_weight
        ref_imp = dyn_imp if dyn_imp is not None else member.reference_impedance
        ref_imp_high = (
            dyn_imp_high
            if dyn_imp_high is not None
            else member.reference_impedance_high
        )
        if ref_w is None or ref_w <= 0:
            continue

        terms = [(weight_kg - ref_w) / WEIGHT_SIGMA_KG]
        if impedance_low is not None and ref_imp is not None and ref_imp > 0:
            terms.append((impedance_low - ref_imp) / IMPEDANCE_SIGMA_OHM)
        if impedance_high is not None and ref_imp_high is not None and ref_imp_high > 0:
            terms.append(
                (impedance_high - ref_imp_high) / IMPEDANCE_HIGH_SIGMA_OHM
            )
        dist = math.sqrt(sum(t * t for t in terms))
        scored.append((dist, member, len(terms)))

    if not scored:
        return IdentificationResult(kind="guest", method="no_reference_baselines")

    scored.sort(key=lambda item: item[0])
    best_dist, best_member, dims = scored[0]
    if dims >= 3:
        threshold = MAX_3D_DISTANCE
        method = "biometric_3d"
    elif dims == 2:
        threshold = MAX_2D_DISTANCE
        method = "biometric_2d"
    else:
        threshold = MAX_1D_WEIGHT_DISTANCE
        method = "weight_1d"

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
        method=method,
        distance=round(best_dist, 3),
        ambiguous=ambiguous,
    )
