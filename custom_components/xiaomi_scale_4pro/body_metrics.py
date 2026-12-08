"""Local body composition calculations from weight and 50 kHz BIA impedance."""

from __future__ import annotations

from dataclasses import dataclass

from .const import SEX_FEMALE


@dataclass(frozen=True)
class BodyMetrics:
    """Calculated body composition metrics."""

    bmi: float
    ideal_weight: float
    body_fat: float | None = None
    muscle_mass: float | None = None
    water: float | None = None
    bone_mass: float | None = None
    bmr: float | None = None
    visceral_fat: float | None = None
    protein: float | None = None
    lean_body_mass: float | None = None
    metabolic_age: int | None = None


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _lbm_coefficient(weight: float, height: float, age: int, impedance: float) -> float:
    lbm = (height * 9.058 / 100.0) * (height / 100.0)
    lbm += weight * 0.32 + 12.226
    lbm -= impedance * 0.0068
    lbm -= age * 0.0542
    return lbm


def calculate_body_metrics(
    weight: float,
    height: float,
    age: int,
    sex: str,
    impedance: float | None = None,
) -> BodyMetrics | None:
    """Compute standard BIA body composition metrics.

    Formulas follow the open-source Xiaomi Mi Scale / bodymiscale BIA model
    using 50 kHz impedance (`impedance_low`).
    """
    if weight <= 0 or height <= 0 or age <= 0:
        return None

    is_male = sex != SEX_FEMALE
    bmi = _clamp(weight / ((height / 100.0) ** 2), 10.0, 90.0)
    ideal_weight = (
        (height - 80.0) * 0.7 if is_male else (height - 70.0) * 0.6
    )

    if impedance is None or impedance <= 0 or impedance >= 3000:
        return BodyMetrics(
            bmi=round(bmi, 1),
            ideal_weight=round(max(ideal_weight, 5.0), 1),
        )

    lbm = _lbm_coefficient(weight, height, age, impedance)

    # Body fat percentage
    if not is_male and age <= 49:
        const_val = 9.25
    elif not is_male and age > 49:
        const_val = 7.25
    else:
        const_val = 0.8

    coeff = 1.0
    if is_male and weight < 61:
        coeff = 0.98
    elif not is_male and weight > 60:
        coeff = 0.96
        if height > 160:
            coeff *= 1.03
    elif not is_male and weight < 50:
        coeff = 1.02
        if height > 160:
            coeff *= 1.03

    body_fat = (1.0 - (((lbm - const_val) * coeff) / weight)) * 100.0
    if body_fat > 63.0:
        body_fat = 75.0
    body_fat = _clamp(body_fat, 5.0, 75.0)

    # Water percentage
    water = (100.0 - body_fat) * 0.7
    water *= 1.02 if water <= 50.0 else 0.98
    water = _clamp(water, 35.0, 75.0)

    # Bone mass (kg)
    base = 0.18016894 if is_male else 0.245691014
    bone_mass = (base - (lbm * 0.05158)) * -1.0
    bone_mass = bone_mass - 0.1 if bone_mass > 2.2 else bone_mass + 0.1
    bone_mass = _clamp(bone_mass, 0.5, 8.0)

    # Muscle mass (kg)
    muscle_mass = weight - (body_fat * 0.01 * weight) - bone_mass
    if not is_male and muscle_mass >= 84.0:
        muscle_mass = 120.0
    elif is_male and muscle_mass >= 93.5:
        muscle_mass = 120.0
    muscle_mass = _clamp(muscle_mass, 10.0, 120.0)

    # Basal Metabolic Rate (kcal)
    if is_male:
        bmr = 877.8 + weight * 14.916 - height * 0.726 - age * 8.976
        bmr = min(bmr, 2322.0)
    else:
        bmr = 864.6 + weight * 10.2036 - height * 0.39336 - age * 6.204
        bmr = min(bmr, 2996.0)
    bmr = _clamp(bmr, 500.0, 5000.0)

    # Visceral fat rating
    if is_male:
        if height < weight * 1.6:
            subcalc = ((height * 0.4) - (height * (height * 0.0826))) * -1.0
            visceral_fat = ((weight * 305.0) / (subcalc + 48.0)) - 2.9 + (age * 0.15)
        else:
            subcalc = 0.765 + height * -0.0015
            visceral_fat = (((height * 0.143) - (weight * subcalc)) * -1.0) + (
                age * 0.15
            ) - 5.0
    else:
        if weight > (13.0 - (height * 0.5)) * -1.0:
            subsubcalc = ((height * 1.45) + (height * 0.1158) * height) - 120.0
            subcalc = weight * 500.0 / subsubcalc
            visceral_fat = (subcalc - 6.0) + (age * 0.07)
        else:
            subcalc = 0.691 + (height * -0.0024) + (height * -0.0024)
            visceral_fat = (((height * 0.027) - (subcalc * weight)) * -1.0) + (
                age * 0.07
            ) - age
    visceral_fat = _clamp(visceral_fat, 1.0, 50.0)

    # Protein percentage
    protein = _clamp(100.0 - (body_fat + water + (bone_mass / weight) * 100.0), 5.0, 32.0)

    # Lean body mass (kg)
    lean_body_mass = max(weight - (weight * body_fat / 100.0), 1.0)

    # Metabolic age
    if is_male:
        metabolic_age = (
            (height * -0.7471)
            + (weight * 0.9161)
            + (age * 0.4184)
            + (impedance * 0.0517)
            + 54.2267
        )
    else:
        metabolic_age = (
            (height * -1.1165)
            + (weight * 1.5784)
            + (age * 0.4615)
            + (impedance * 0.0415)
            + 83.2548
        )
    metabolic_age_int = int(round(_clamp(metabolic_age, 15.0, 80.0)))

    return BodyMetrics(
        bmi=round(bmi, 1),
        ideal_weight=round(max(ideal_weight, 5.0), 1),
        body_fat=round(body_fat, 1),
        muscle_mass=round(muscle_mass, 2),
        water=round(water, 1),
        bone_mass=round(bone_mass, 2),
        bmr=round(bmr, 0),
        visceral_fat=round(visceral_fat, 1),
        protein=round(protein, 1),
        lean_body_mass=round(lean_body_mass, 2),
        metabolic_age=metabolic_age_int,
    )
