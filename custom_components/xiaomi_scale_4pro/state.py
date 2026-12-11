"""Shared coordinator state dataclasses.

Extracted from coordinator.py so routing logic can import the state
types without a circular import.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .body_metrics import BodyMetrics
from .history import TrendMetrics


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
    last_ambiguous: bool = False
    last_record_time: int | None = None
    last_record_path: str | None = None  # passive | gatt | offline
    last_gatt_status: str | None = None  # ok | login_failed | auth_failed | timeout | connection_error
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
