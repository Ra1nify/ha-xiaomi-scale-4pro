"""Offline stored weigh-in record parser (MIoT service 9) and shared 32-field body decoder."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..const import OFFLINE_CLEANUP_BATCH, OFFLINE_CLEANUP_THRESHOLD
from .miot import TYPE_UINT8, build_action

SIID_OFFLINE = 9
AIID_REQUEST = 1
EIID_RECORDS = 1
EIID_COUNT = 2
PIID_ONLY_UPLOAD_COUNT = 4

RECORD_FIELDS = 33
FINAL_EVENT_FIELDS = 32

SCALE_BODY_TYPES: dict[int, str] = {
    -5: "lean",
    -4: "underweight",
    -3: "invisibly_obese",
    -2: "slim_muscular",
    -1: "slim",
    0: "fit",
    1: "muscular",
    2: "overweight",
    3: "athletic",
    4: "obese",
}


def build_offline_request(tid: int) -> bytes:
    """Build request-offline-data action without acknowledging/deleting records."""
    return build_action(
        tid, SIID_OFFLINE, AIID_REQUEST, [(PIID_ONLY_UPLOAD_COUNT, TYPE_UINT8, 0)]
    )


@dataclass
class StoredRecord:
    """One weigh-in record stored and evaluated by the scale firmware."""

    index: int
    profile_id: int
    weight_kg: float
    timestamp: int
    impedance_low_ohm: float | None
    impedance_high_ohm: float | None
    heart_rate: int | None = None
    data_status: int = 0
    body: dict[str, Any] = field(default_factory=dict)
    raw: list[int] = field(default_factory=list)


def _div10(v: int) -> float:
    return round(v / 10.0, 1)


def _div100(v: int) -> float:
    return round(v / 100.0, 2)


def decode_body_fields(f: list[int], offset: int = 0) -> dict[str, Any]:
    """Decode scale-computed body composition from 32-field (offset=0) or 33-field (offset=1) array.

    32-field layout (event.8.2 MeasureComplete):
      [0]=miid, [1]=profile_id, [2]=user_type, [3]=weight_x100, [4]=heart_rate,
      [5]=data_status, [6]=timestamp, [7]=body_fat_x10, [8]=muscle_x10, [9]=water_x10,
      [10]=bone_x10, [11]=visceral_fat, [12]=protein_x10, [14]=bmi_x10,
      [15]=ideal_weight_x10, [16]=fat_control_x10, [17]=weight_control_x10,
      [18]=muscle_control_x10, [20]=bmr, [21]=body_type, [22]=metabolic_age,
      [23]=body_score, [27]=lean_body_mass_x10, [30]=imp_50k_x10, [31]=imp_250k_x10.
    33-field layout (event.9.1 OfflineUpload) prepends [0]=index (offset=1).
    """
    profile_id = f[1 + offset]
    imp_low = f[30 + offset]
    imp_high = f[31 + offset]
    bmi_raw = f[14 + offset]

    if not profile_id:
        return {}
    if not imp_low and not imp_high:
        return {"bmi": _div10(bmi_raw)} if bmi_raw else {}

    body: dict[str, Any] = {
        "body_fat": _div10(f[7 + offset]),
        "muscle_mass": _div10(f[8 + offset]),
        "water": _div10(f[9 + offset]),
        "bone_mass": _div10(f[10 + offset]),
        "visceral_fat": float(f[11 + offset]),
        "protein": _div10(f[12 + offset]),
        "bmi": _div10(bmi_raw),
        "ideal_weight": _div10(f[15 + offset]),
        "fat_control": _div10(f[16 + offset]),
        "weight_control": _div10(f[17 + offset]),
        "muscle_control": _div10(f[18 + offset]),
        "bmr": float(f[20 + offset]),
        "metabolic_age": f[22 + offset],
        "body_score": f[23 + offset],
        "lean_body_mass": _div10(f[27 + offset]),
    }
    body_type_code = f[21 + offset]
    if body_type_code in SCALE_BODY_TYPES:
        body["body_type"] = SCALE_BODY_TYPES[body_type_code]
    return body


def parse_record(text: str) -> StoredRecord | None:
    """Parse one 33-field comma-separated offline record (MJTZC05YM weight is x100)."""
    try:
        f = [int(x) for x in text.strip().split(",")]
    except ValueError:
        return None
    if len(f) < RECORD_FIELDS or f[4] <= 0:
        return None

    return StoredRecord(
        index=f[0],
        profile_id=f[2],
        weight_kg=_div100(f[4]),
        timestamp=f[7],
        impedance_low_ohm=_div10(f[31]) if f[31] else None,
        impedance_high_ohm=_div10(f[32]) if f[32] else None,
        heart_rate=f[5] if 30 <= f[5] <= 230 else None,
        data_status=f[6],
        body=decode_body_fields(f, offset=1),
        raw=f,
    )


def parse_records(text: str) -> list[StoredRecord]:
    """Parse underscore-delimited offline records string."""
    return [
        r
        for part in text.split("_")
        if part.strip() and (r := parse_record(part)) is not None
    ]


def select_offline_cleanup_idxs(
    records: list[StoredRecord],
    threshold: int = OFFLINE_CLEANUP_THRESHOLD,
    batch_size: int = OFFLINE_CLEANUP_BATCH,
) -> list[int]:
    """Pick record indices to prune once the scale hits its 160-record limit.

    Guests are pruned first (oldest 8), then registered profiles, so household
    history survives as long as possible.
    """
    if len(records) < threshold:
        return []
    guests = sorted(
        (r for r in records if not r.profile_id),
        key=lambda r: (r.timestamp, r.index),
    )
    if guests:
        return [r.index for r in guests[:batch_size]]
    registered = sorted(
        (r for r in records if r.profile_id),
        key=lambda r: (r.timestamp, r.index),
    )
    return [r.index for r in registered[:batch_size]]
