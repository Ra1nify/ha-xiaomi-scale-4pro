"""Unit tests for local BIA body composition calculations."""

from conftest import load_module

const = load_module("const")
metrics_mod = load_module("body_metrics")
calculate_body_metrics = metrics_mod.calculate_body_metrics


def test_full_metrics_male():
    m = calculate_body_metrics(
        weight=85.7, height=178, age=30, sex=const.SEX_MALE, impedance=457.4
    )
    assert m is not None
    assert m.bmi == 27.0
    assert 5.0 <= m.body_fat <= 50.0
    assert 35.0 <= m.water <= 75.0
    assert m.muscle_mass > 40.0
    assert m.bone_mass > 2.0
    assert m.bmr > 1500
    assert m.visceral_fat >= 1.0
    assert 5.0 <= m.protein <= 32.0
    assert m.lean_body_mass > 45.0
    assert 15 <= m.metabolic_age <= 80


def test_full_metrics_female():
    m = calculate_body_metrics(
        weight=55.0, height=165, age=28, sex=const.SEX_FEMALE, impedance=580.0
    )
    assert m is not None
    assert m.bmi == 20.2
    assert 10.0 <= m.body_fat <= 45.0
    assert m.water is not None
    assert m.muscle_mass is not None


def test_weight_only_without_impedance():
    m = calculate_body_metrics(
        weight=70.0, height=175, age=30, sex=const.SEX_MALE, impedance=None
    )
    assert m is not None
    assert m.bmi == 22.9
    assert m.ideal_weight == 66.5
    assert m.body_fat is None
    assert m.muscle_mass is None


def test_invalid_inputs():
    assert calculate_body_metrics(0, 175, 30, const.SEX_MALE, 500) is None
    assert calculate_body_metrics(70, 0, 30, const.SEX_MALE, 500) is None


def test_resolve_metrics_priority():
    resolve = metrics_mod.resolve_metrics
    scale_body = {"body_fat": 22.4, "water": 55.1, "muscle_mass": 50.1, "bmi": 24.0}

    # Full scale body wins over local calculation.
    metrics, source = resolve(
        70.5, 178, 30, const.SEX_MALE, impedance=457.4, scale_body=scale_body
    )
    assert source == "scale"
    assert metrics.body_fat == 22.4 and metrics.water == 55.1

    # Recorded scale fat/muscle override the local computation.
    metrics, source = resolve(
        70.5, 178, 30, const.SEX_MALE, impedance=457.4,
        log_body_fat=22.4, log_muscle=50.1, log_source="scale",
    )
    assert source == "scale"
    assert metrics.body_fat == 22.4 and metrics.muscle_mass == 50.1

    # Log values from a local source do not override.
    metrics, source = resolve(
        70.5, 178, 30, const.SEX_MALE, impedance=457.4,
        log_body_fat=22.4, log_source="local",
    )
    assert source == "local"
    assert metrics.body_fat != 22.4

    # Plain local fallback.
    metrics, source = resolve(70.5, 178, 30, const.SEX_MALE, impedance=457.4)
    assert source == "local" and metrics is not None
