"""Pure weigh-in flow decisions.

Kept free of Home Assistant / BLE imports so the tricky parts of the active
(stage machine) and passive (settle fallback) paths can be unit-tested.
"""

from __future__ import annotations

STAGE_IDLE = "idle"
STAGE_WEIGHT = "stage1_weight"
STAGE_BODY_FAT = "stage2_body_fat"
STAGE_HEART_RATE = "stage3_heart_rate"
STAGE_COMPLETED = "completed"

MEASURE_STATUS_MEASURING = 0
MEASURE_STATUS_LOCKED = 1
MEASURE_STATUS_HEART_RATE = 2
MEASURE_STATUS_OVERWEIGHT = 3
MEASURE_STATUS_TIMEOUT = 4
MEASURE_STATUS_SMALL_OBJECT = 5

# status -> (allowed previous stages, next stage)
_STAGE_TRANSITIONS: dict[int, tuple[tuple[str, ...], str]] = {
    MEASURE_STATUS_LOCKED: ((STAGE_WEIGHT, STAGE_BODY_FAT), STAGE_BODY_FAT),
    MEASURE_STATUS_HEART_RATE: ((STAGE_BODY_FAT, STAGE_HEART_RATE), STAGE_HEART_RATE),
}


def advance_measure_stage(current: str, measure_status: int | None) -> str:
    """Return the next weigh-in stage for an ``event.8.1`` MeasureStatus code.

    Out-of-order status frames (e.g. Home Assistant connects after the scale has
    already locked the weight, so the first frame is ``locked`` without a
    preceding ``measuring``) never rewind or skip a stage: the stage is kept and
    only the live weight/status of the frame is applied.  These frames used to be
    dropped entirely, which left ``live_weight`` stuck until the next weigh-in.
    """
    if measure_status == MEASURE_STATUS_MEASURING:
        return STAGE_WEIGHT
    if measure_status in _STAGE_TRANSITIONS:
        allowed, next_stage = _STAGE_TRANSITIONS[measure_status]
        return next_stage if current in allowed else current
    if measure_status in (MEASURE_STATUS_OVERWEIGHT, MEASURE_STATUS_TIMEOUT):
        return STAGE_IDLE
    if measure_status == MEASURE_STATUS_SMALL_OBJECT:
        return STAGE_COMPLETED
    return current


WEIGH_IN_TS_TOLERANCE_SECONDS = 3.0
WEIGH_IN_WEIGHT_TOLERANCE_KG = 0.5


class WeighInEventDeduper:
    """Decide whether a weigh-in should emit a fresh ``weigh_in`` event.

    One physical weigh-in can reach the coordinator up to three times: the
    passive MiBeacon packets, the active GATT ``event.8.2`` frame, and the
    offline replay.  All of them describe the same scale timestamp, but passive
    weight has 0.1 kg resolution while GATT has 0.01 kg, so matching needs both a
    timestamp and a weight tolerance.  History still merges and refines the
    record - only the Home Assistant event is suppressed.
    """

    def __init__(
        self,
        window_seconds: float,
        timestamp_tolerance: float = WEIGH_IN_TS_TOLERANCE_SECONDS,
        weight_tolerance: float = WEIGH_IN_WEIGHT_TOLERANCE_KG,
    ) -> None:
        self.window_seconds = window_seconds
        self.timestamp_tolerance = timestamp_tolerance
        self.weight_tolerance = weight_tolerance
        self._last: tuple[float, int | None, float] | None = None

    def should_emit_event(
        self, now: float, timestamp: int | None, weight_kg: float
    ) -> bool:
        """Record the weigh-in and report whether an event should be emitted."""
        if self._last is not None and now - self._last[0] <= self.window_seconds:
            _last_now, last_ts, last_weight = self._last
            if last_ts is None or timestamp is None:
                same_timestamp = last_ts == timestamp
            else:
                same_timestamp = (
                    abs(last_ts - timestamp) <= self.timestamp_tolerance
                )
            if same_timestamp and abs(last_weight - weight_kg) <= self.weight_tolerance:
                # Keep the newest observation so a later, richer frame can still
                # extend the window without emitting a second event.
                self._last = (now, timestamp, weight_kg)
                return False
        self._last = (now, timestamp, weight_kg)
        return True

    def reset(self) -> None:
        """Forget the last weigh-in (used when the coordinator stops)."""
        self._last = None
