"""Unit tests for local BIA body composition calculations."""

import importlib.util
import pathlib
import sys
import types

PKG_DIR = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "xiaomi_scale_4pro"
)
if "xiaomi_scale_4pro" not in sys.modules:
    pkg = types.ModuleType("xiaomi_scale_4pro")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["xiaomi_scale_4pro"] = pkg


def _load(name: str):
    full = f"xiaomi_scale_4pro.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("const")
metrics_mod = _load("body_metrics")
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
