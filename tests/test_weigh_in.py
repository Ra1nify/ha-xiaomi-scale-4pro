"""Unit tests for the pure weigh-in flow helpers (stage machine + event dedupe)."""

from conftest import load_module

weigh_in = load_module("weigh_in")

advance_measure_stage = weigh_in.advance_measure_stage
WeighInEventDeduper = weigh_in.WeighInEventDeduper


def test_stage_progression_in_order():
    stage = weigh_in.STAGE_IDLE
    stage = advance_measure_stage(stage, 0)
    assert stage == weigh_in.STAGE_WEIGHT
    stage = advance_measure_stage(stage, 1)
    assert stage == weigh_in.STAGE_BODY_FAT
    stage = advance_measure_stage(stage, 2)
    assert stage == weigh_in.STAGE_HEART_RATE
    stage = advance_measure_stage(stage, 5)
    assert stage == weigh_in.STAGE_COMPLETED


def test_stage_aborts_are_idle():
    assert advance_measure_stage(weigh_in.STAGE_WEIGHT, 3) == weigh_in.STAGE_IDLE
    assert advance_measure_stage(weigh_in.STAGE_WEIGHT, 4) == weigh_in.STAGE_IDLE


def test_out_of_order_stages_are_kept_not_skipped():
    # HA attaches after the scale already locked the weight: no preceding stage 1.
    assert advance_measure_stage(weigh_in.STAGE_IDLE, 1) == weigh_in.STAGE_IDLE
    # Heart-rate frame without a preceding body-fat frame must not jump ahead.
    assert advance_measure_stage(weigh_in.STAGE_WEIGHT, 2) == weigh_in.STAGE_WEIGHT
    # A late locked frame after completion must not rewind.
    assert (
        advance_measure_stage(weigh_in.STAGE_COMPLETED, 1) == weigh_in.STAGE_COMPLETED
    )


def test_unknown_or_missing_status_keeps_stage():
    assert advance_measure_stage(weigh_in.STAGE_WEIGHT, None) == weigh_in.STAGE_WEIGHT
    assert advance_measure_stage(weigh_in.STAGE_WEIGHT, 9) == weigh_in.STAGE_WEIGHT


def test_measure_status_repeat_is_idempotent():
    # The scale repeats "locked" while the person stands still.
    assert advance_measure_stage(weigh_in.STAGE_BODY_FAT, 1) == weigh_in.STAGE_BODY_FAT


def test_deduper_collapses_the_same_weigh_in_across_paths():
    deduper = WeighInEventDeduper(window_seconds=20.0)
    assert deduper.should_emit_event(100.0, 1796648668, 70.5) is True
    # GATT reports 0.01 kg resolution, passive only 0.1 kg: same weigh-in.
    assert deduper.should_emit_event(102.0, 1796648668, 70.54) is False
    # Offline replay can lag behind by a couple of seconds on the same scale ts.
    assert deduper.should_emit_event(104.0, 1796648670, 70.5) is False


def test_deduper_keeps_consecutive_weigh_ins_apart():
    deduper = WeighInEventDeduper(window_seconds=20.0)
    assert deduper.should_emit_event(100.0, 1796648668, 70.5) is True
    # Two people two seconds apart: different weight and a later timestamp.
    assert deduper.should_emit_event(102.0, 1796648670, 55.2) is True
    # Same person, but clearly later than the timestamp tolerance.
    assert deduper.should_emit_event(110.0, 1796648690, 70.5) is True
    # Same timestamp, but a different weight (scale corrected the reading).
    assert deduper.should_emit_event(111.0, 1796648690, 71.2) is True


def test_deduper_window_expiry_and_reset():
    deduper = WeighInEventDeduper(window_seconds=5.0)
    assert deduper.should_emit_event(100.0, 42, 60.0) is True
    assert deduper.should_emit_event(110.0, 42, 60.0) is True  # wall-clock expired
    deduper.reset()
    assert deduper.should_emit_event(111.0, 42, 60.0) is True


def test_deduper_handles_missing_timestamps():
    deduper = WeighInEventDeduper(window_seconds=20.0)
    assert deduper.should_emit_event(100.0, None, 2.0) is True
    assert deduper.should_emit_event(101.0, None, 2.0) is False
    # A real timestamp after a missing one is a different report.
    assert deduper.should_emit_event(102.0, 1796648668, 2.0) is True
