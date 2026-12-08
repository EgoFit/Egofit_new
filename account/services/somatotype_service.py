from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP

from django.utils.translation import gettext_lazy as _

from account.domain.body_composition.calculator import (
    CaliperSkinfolds,
    activity_factor_for_level,
    calculate_bmi,
    calculate_bmr_mifflin_st_jeor,
    calculate_body_fat_from_caliper,
    calculate_fat_mass,
    calculate_lean_mass,
    calculate_tdee,
)

FORMULA_VERSION = "heath-carter-2002-v1"
SEX_AWARE_FORMULA_VERSION = "sex-aware-derived-v1"

# Broad, evidence-informed healthy body-fat reference bands by sex (%). These
# are interpretation guides for athletes/adults, not medical thresholds.
HEALTHY_BODY_FAT_RANGES = {
    "male": (8.0, 20.0),
    "female": (16.0, 28.0),
}

MEASUREMENTS = (
    ("height_cm", _("قد")),
    ("weight_kg", _("وزن")),
    ("triceps_skinfold_mm", _("چین پوستی پشت بازو")),
    ("subscapular_skinfold_mm", _("چین پوستی زیرکتف")),
    ("supraspinale_skinfold_mm", _("چین پوستی سوپرااسپاینال")),
    ("medial_calf_skinfold_mm", _("چین پوستی پشت ساق میانی")),
    ("humerus_breadth_cm", _("پهنای اپی‌کندیلی بازو")),
    ("femur_breadth_cm", _("پهنای اپی‌کندیلی ران")),
    ("flexed_arm_girth_cm", _("دور بازوی منقبض")),
    ("calf_girth_cm", _("دور ساق")),
)

EXPECTED_METHODS = {
    "stature_method": "stadiometer",
    "weight_method": {"scale", "bioimpedance"},
    "tape_method": "tape",
    "skinfold_method": "skinfold_caliper",
    "breadth_method": "breadth_caliper",
}

VALID_RANGES = {
    "height_cm": (100, 250),
    "weight_kg": (25, 300),
    "triceps_skinfold_mm": (1, 100),
    "subscapular_skinfold_mm": (1, 100),
    "supraspinale_skinfold_mm": (1, 100),
    "medial_calf_skinfold_mm": (1, 100),
    "humerus_breadth_cm": (3, 15),
    "femur_breadth_cm": (5, 20),
    "flexed_arm_girth_cm": (10, 80),
    "calf_girth_cm": (15, 80),
}

METRIC_UNITS = {
    "height_cm": "cm",
    "weight_kg": "kg",
    "triceps_skinfold_mm": "mm",
    "subscapular_skinfold_mm": "mm",
    "supraspinale_skinfold_mm": "mm",
    "medial_calf_skinfold_mm": "mm",
    "humerus_breadth_cm": "cm",
    "femur_breadth_cm": "cm",
    "flexed_arm_girth_cm": "cm",
    "calf_girth_cm": "cm",
}

UNIT_FACTORS = {
    "height_cm": {"cm": 1, "m": 100, "in": 2.54, "inch": 2.54, "inches": 2.54},
    "weight_kg": {"kg": 1, "lb": 0.45359237, "lbs": 0.45359237},
    "triceps_skinfold_mm": {"mm": 1, "cm": 10, "in": 25.4, "inch": 25.4, "inches": 25.4},
    "subscapular_skinfold_mm": {"mm": 1, "cm": 10, "in": 25.4, "inch": 25.4, "inches": 25.4},
    "supraspinale_skinfold_mm": {"mm": 1, "cm": 10, "in": 25.4, "inch": 25.4, "inches": 25.4},
    "medial_calf_skinfold_mm": {"mm": 1, "cm": 10, "in": 25.4, "in": 25.4, "inch": 25.4, "inches": 25.4},
    "humerus_breadth_cm": {"cm": 1, "mm": 0.1, "in": 2.54, "inch": 2.54, "inches": 2.54},
    "femur_breadth_cm": {"cm": 1, "mm": 0.1, "in": 2.54, "inch": 2.54, "inches": 2.54},
    "flexed_arm_girth_cm": {"cm": 1, "m": 100, "in": 2.54, "inch": 2.54, "inches": 2.54},
    "calf_girth_cm": {"cm": 1, "m": 100, "in": 2.54, "inch": 2.54, "inches": 2.54},
}


def convert_measurements_to_metric(measurements, units=None):
    """Normalize supported API units to the metric units used by Heath–Carter."""
    units = units or {}
    if not isinstance(units, dict):
        raise ValueError("units must be an object keyed by measurement field.")
    unsupported_fields = set(units) - set(METRIC_UNITS)
    if unsupported_fields:
        raise ValueError("Unsupported unit fields: " + ", ".join(sorted(unsupported_fields)))
    normalized = dict(measurements)
    stored_units = {}
    for field, metric_unit in METRIC_UNITS.items():
        unit = str(units.get(field, metric_unit)).strip().lower()
        factor = UNIT_FACTORS[field].get(unit)
        if factor is None:
            raise ValueError(f"Unsupported unit '{unit}' for {field}.")
        value = measurements.get(field)
        if value not in (None, ""):
            try:
                normalized[field] = Decimal(str(value)) * Decimal(str(factor))
            except Exception as exc:
                raise ValueError(f"Invalid numeric value for {field}.") from exc
        stored_units[field] = unit
    return normalized, stored_units


def _decimal(value):
    return Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _float_or_none(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _deurenberg_body_fat(bmi, *, gender, age):
    """Deurenberg sex- and age-specific BMI body-fat estimate.

    Uses the published child/adolescent branch (<18 y) and adult branch
    (>=18 y). Sex enters the equation explicitly (male = 1, female = 0), so
    the estimate differs between men and women for identical BMI and age.
    """
    if bmi is None or gender not in ("male", "female"):
        return None
    try:
        age_years = int(age)
    except (TypeError, ValueError):
        return None
    if age_years <= 0:
        return None
    sex = 1 if gender == "male" else 0
    if age_years < 18:
        estimate = (1.51 * bmi) - (0.70 * age_years) - (3.6 * sex) + 1.4
    else:
        estimate = (1.20 * bmi) + (0.23 * age_years) - (10.8 * sex) - 5.4
    if not math.isfinite(estimate) or not 0.0 <= estimate <= 100.0:
        return None
    return round(estimate, 1)


def calculate_sex_aware_metrics(measurements, *, gender, age, activity_level=None):
    """Return sex-specific derived metrics that complement Heath–Carter.

    The Heath–Carter anthropometric components themselves are intentionally
    sex-neutral (they rely on a unisex phantom), so they are not rescaled by
    gender. This layer instead adds the metrics that genuinely differ between
    men and women: body-fat percent, fat/lean mass, resting energy expenditure
    (Mifflin–St Jeor), estimated TDEE and a healthy body-fat band.
    """
    weight = _float_or_none(measurements.get("weight_kg"))
    height = _float_or_none(measurements.get("height_cm"))
    bmi = calculate_bmi(weight, height)
    normalized_gender = gender if gender in ("male", "female") else None

    metrics = {
        "formula_version": SEX_AWARE_FORMULA_VERSION,
        "gender": normalized_gender,
        "age": int(age) if isinstance(age, (int, float)) and age else age,
        "bmi": bmi,
        "body_fat_percent": None,
        "body_fat_method": None,
        "body_density": None,
        "fat_mass_kg": None,
        "lean_mass_kg": None,
        "bmr_kcal": None,
        "tdee_kcal": None,
        "healthy_body_fat_range": None,
        "notes": [],
    }

    if normalized_gender is None:
        metrics["notes"].append(
            str(_("جنسیت ثبت نشده است؛ شاخص‌های وابسته به جنسیت محاسبه نشد."))
        )
        return metrics

    body_fat = _deurenberg_body_fat(bmi, gender=normalized_gender, age=age)
    if body_fat is not None:
        metrics["body_fat_percent"] = body_fat
        metrics["body_fat_method"] = "Deurenberg (sex/age BMI)"

    metrics["fat_mass_kg"] = calculate_fat_mass(weight, body_fat)
    metrics["lean_mass_kg"] = calculate_lean_mass(weight, body_fat)

    bmr = calculate_bmr_mifflin_st_jeor(
        weight_kg=weight, height_cm=height, age=age, gender=normalized_gender
    )
    metrics["bmr_kcal"] = bmr
    metrics["tdee_kcal"] = calculate_tdee(
        bmr, activity_factor_for_level(activity_level)
    )

    band = HEALTHY_BODY_FAT_RANGES.get(normalized_gender)
    if band is not None:
        metrics["healthy_body_fat_range"] = {"min": band[0], "max": band[1]}

    metrics["notes"].append(
        str(_("اجزای هاث–کارتر خنثی از جنسیت‌اند؛ این شاخص‌ها با فرمول‌های زن/مرد محاسبه شده‌اند."))
    )
    return metrics


def _apply_caliper_body_fat_override(result, assessment, user):
    """Prefer a Jackson–Pollock caliper estimate when the linked measurement
    carries the required sites; otherwise keep the BMI-based estimate."""
    derived = result.get("derived_metrics")
    if not derived:
        return
    gender = getattr(user, "gender", None) if user is not None else None
    age = getattr(user, "age", None) if user is not None else None
    caliper = getattr(assessment, "source_caliper_measurement", None)
    if caliper is None or gender not in ("male", "female") or age is None:
        return
    skinfolds = CaliperSkinfolds.from_model(caliper)
    body_fat = calculate_body_fat_from_caliper(skinfolds, age=age, gender=gender)
    if body_fat is None:
        return
    weight = _float_or_none(getattr(assessment, "weight_kg", None))
    derived.update(
        body_fat_percent=body_fat.body_fat_percent,
        body_fat_method=body_fat.formula_name,
        body_density=body_fat.body_density,
        fat_mass_kg=calculate_fat_mass(weight, body_fat.body_fat_percent),
        lean_mass_kg=calculate_lean_mass(weight, body_fat.body_fat_percent),
    )
    derived["notes"].append(
        str(_("درصد چربی از اندازه‌گیری کالیپر (Jackson–Pollock) محاسبه شد."))
    )
    result["derived_metrics"] = derived


def calculate_heath_carter(measurements, *, protocol_confirmed=False, protocol_version="", measurement_source="", recorded_by_id=None, methods=None, gender=None, age=None, activity_level=None):
    """Return protocol-checked Heath–Carter scores or a clear incomplete result.

    Inputs use centimetres, kilograms and millimetres. Historical circumference
    and skinfold rows are intentionally not accepted here: a caller must submit
    a single assessment with verified anatomical sites and instrument methods.
    """
    methods = methods or {}
    missing = [name for name, _label in MEASUREMENTS if measurements.get(name) in (None, "")]
    warnings = []
    invalid_values = []
    numeric = {}

    for name, _label in MEASUREMENTS:
        value = measurements.get(name)
        if value in (None, ""):
            continue
        try:
            numeric[name] = float(value)
        except (TypeError, ValueError, OverflowError):
            invalid_values.append(name)
            continue
        low, high = VALID_RANGES[name]
        if not low <= numeric[name] <= high:
            invalid_values.append(name)

    if invalid_values:
        warnings.append({
            "code": "invalid_measurement_range",
            "measurements": invalid_values,
            "message": str(_("برخی اندازه‌ها خارج از بازهٔ قابل قبول‌اند و باید بررسی شوند.")),
        })

    if not protocol_confirmed or protocol_version != FORMULA_VERSION:
        warnings.append({
            "code": "protocol_unverified",
            "message": str(_("محل‌های آناتومیک و نسخهٔ پروتکل Heath–Carter تأیید نشده‌اند.")),
        })

    mismatched_methods = []
    for field, expected in EXPECTED_METHODS.items():
        actual = methods.get(field)
        valid = actual in expected if isinstance(expected, set) else actual == expected
        if not valid:
            mismatched_methods.append(field)
    if mismatched_methods:
        warnings.append({
            "code": "method_mismatch",
            "methods": mismatched_methods,
            "message": str(_("ابزار اندازه‌گیری با روش لازم در پروتکل یکسان نیست.")),
        })

    if measurement_source not in {"admin", "coach"} or not recorded_by_id:
        warnings.append({
            "code": "qualified_source_required",
            "message": str(_("ثبت اندازه‌ها باید توسط مربی یا ادمین و با منبع مشخص انجام شود.")),
        })

    derived_metrics = calculate_sex_aware_metrics(
        numeric, gender=gender, age=age, activity_level=activity_level
    )

    result = {
        "status": "incomplete" if missing else "unverified",
        "missing_measurements": missing,
        "warnings": warnings,
        "endomorphy": None,
        "mesomorphy": None,
        "ectomorphy": None,
        "formula_version": FORMULA_VERSION,
        "derived_metrics": derived_metrics,
    }
    if missing or warnings or invalid_values:
        return result

    height = numeric["height_cm"]
    weight = numeric["weight_kg"]
    scaled_skinfold_sum = sum(
        numeric[name]
        for name in ("triceps_skinfold_mm", "subscapular_skinfold_mm", "supraspinale_skinfold_mm")
    ) * 170.18 / height
    endomorphy = (
        -0.7182
        + 0.1451 * scaled_skinfold_sum
        - 0.00068 * scaled_skinfold_sum**2
        + 0.0000014 * scaled_skinfold_sum**3
    )

    corrected_arm_girth = numeric["flexed_arm_girth_cm"] - numeric["triceps_skinfold_mm"] / 10
    corrected_calf_girth = numeric["calf_girth_cm"] - numeric["medial_calf_skinfold_mm"] / 10
    mesomorphy = (
        0.858 * numeric["humerus_breadth_cm"]
        + 0.601 * numeric["femur_breadth_cm"]
        + 0.188 * corrected_arm_girth
        + 0.161 * corrected_calf_girth
        - 0.131 * height
        + 4.5
    )

    height_weight_ratio = height / (weight ** (1 / 3))
    if height_weight_ratio >= 40.75:
        ectomorphy = 0.732 * height_weight_ratio - 28.58
    elif height_weight_ratio > 38.25:
        ectomorphy = 0.463 * height_weight_ratio - 17.63
    else:
        ectomorphy = 0.1

    endomorphy = max(0.1, endomorphy)
    mesomorphy = max(0.1, mesomorphy)
    ectomorphy = max(0.1, ectomorphy)

    result.update({
        "status": "complete",
        "endomorphy": _decimal(endomorphy),
        "mesomorphy": _decimal(mesomorphy),
        "ectomorphy": _decimal(ectomorphy),
    })
    return result


def apply_heath_carter_result(assessment):
    user = getattr(assessment, "user", None)
    result = calculate_heath_carter(
        {name: getattr(assessment, name) for name, _label in MEASUREMENTS},
        protocol_confirmed=assessment.protocol_confirmed,
        protocol_version=assessment.protocol_version,
        measurement_source=assessment.measurement_source,
        recorded_by_id=assessment.recorded_by_id,
        methods={field: getattr(assessment, field) for field in EXPECTED_METHODS},
        gender=getattr(user, "gender", None) if user is not None else None,
        age=getattr(user, "age", None) if user is not None else None,
        activity_level=getattr(user, "activity_level", None) if user is not None else None,
    )
    _apply_caliper_body_fat_override(result, assessment, user)
    for field in ("status", "missing_measurements", "warnings", "endomorphy", "mesomorphy", "ectomorphy", "formula_version", "derived_metrics"):
        setattr(assessment, field, result[field])
    return result


def serialize_assessment(assessment):
    return {
        "id": assessment.pk,
        "measured_on": assessment.measured_on.isoformat(),
        "measurement_source": assessment.measurement_source,
        "measurement_source_label": assessment.get_measurement_source_display(),
        "recorded_by_id": assessment.recorded_by_id,
        "source_measurements": {
            "circumference_id": assessment.source_circumference_measurement_id,
            "caliper_id": assessment.source_caliper_measurement_id,
        },
        "protocol_version": assessment.protocol_version,
        "formula_version": assessment.formula_version,
        "status": assessment.status,
        "status_label": assessment.get_status_display(),
        "missing_measurements": assessment.missing_measurements,
        "missing_measurement_labels": assessment.missing_measurement_labels,
        "warnings": assessment.warnings,
        "derived_metrics": assessment.derived_metrics,
        "scores": {
            "endomorphy": str(assessment.endomorphy) if assessment.endomorphy is not None else None,
            "mesomorphy": str(assessment.mesomorphy) if assessment.mesomorphy is not None else None,
            "ectomorphy": str(assessment.ectomorphy) if assessment.ectomorphy is not None else None,
        },
        "measurements": {name: str(getattr(assessment, name)) if getattr(assessment, name) is not None else None for name, _label in MEASUREMENTS},
        "methods": {field: getattr(assessment, field) for field in EXPECTED_METHODS},
        "method_labels": {
            "stature": assessment.get_stature_method_display(),
            "weight": assessment.get_weight_method_display(),
            "tape": assessment.get_tape_method_display(),
            "skinfold": assessment.get_skinfold_method_display(),
            "breadth": assessment.get_breadth_method_display(),
        },
        "input_units": assessment.input_units,
    }


def program_somatotype_metadata(athlete):
    """Return the latest assessment for display and audit, never as a rule input."""
    assessment = latest_somatotype_assessment(athlete)
    detection = dominant_somatotype(assessment)
    if assessment is None:
        return {
            "assessment_id": None,
            "measured_on": None,
            "scores": None,
            "status": None,
            "complete": False,
            "dominant": None,
            "dominant_label": detection["dominant_label"],
            "derived_metrics": None,
            "display_only": True,
            "used_for_prescription": False,
        }
    return {
        "assessment_id": assessment.pk,
        "measured_on": assessment.measured_on.isoformat(),
        "scores": {
            "endomorphy": str(assessment.endomorphy) if assessment.endomorphy is not None else None,
            "mesomorphy": str(assessment.mesomorphy) if assessment.mesomorphy is not None else None,
            "ectomorphy": str(assessment.ectomorphy) if assessment.ectomorphy is not None else None,
        },
        "status": assessment.status,
        "formula_version": assessment.formula_version,
        "complete": detection["complete"],
        "dominant": detection["dominant"],
        "dominant_label": detection["dominant_label"],
        "derived_metrics": assessment.derived_metrics,
        "display_only": True,
        "used_for_prescription": False,
    }


SOMATOTYPE_LABELS = {
    "endomorphy": _("اندومورف"),
    "mesomorphy": _("مزومورف"),
    "ectomorphy": _("اکتومورف"),
    "balanced": _("متعادل"),
}

BALANCED_THRESHOLD = 0.5


def latest_somatotype_assessment(athlete):
    """Return the most recent assessment for an athlete, if any."""
    if athlete is None or not getattr(athlete, "pk", None):
        return None
    return athlete.somatotype_assessments.first()


def dominant_somatotype(assessment):
    """Return the dominant Heath–Carter component for a completed assessment.

    Only a completed assessment with all three scores is eligible. A near tie
    (max − min below ``BALANCED_THRESHOLD``) or a shared maximum resolves to
    ``balanced`` so no somatotype-specific prescription is applied.
    """
    if assessment is None:
        return {
            "assessment_id": None,
            "measured_on": None,
            "complete": False,
            "dominant": None,
            "dominant_label": str(SOMATOTYPE_LABELS.get(None, _("نامشخص"))),
            "scores": None,
        }
    scores = {
        "endomorphy": assessment.endomorphy,
        "mesomorphy": assessment.mesomorphy,
        "ectomorphy": assessment.ectomorphy,
    }
    complete = (
        getattr(assessment, "status", None) == "complete"
        and all(value is not None for value in scores.values())
    )
    dominant = None
    if complete:
        numeric = {key: float(value) for key, value in scores.items()}
        max_value = max(numeric.values())
        min_value = min(numeric.values())
        if max_value - min_value < BALANCED_THRESHOLD:
            dominant = "balanced"
        else:
            leaders = [key for key, value in numeric.items() if value == max_value]
            dominant = leaders[0] if len(leaders) == 1 else "balanced"
    return {
        "assessment_id": assessment.pk,
        "measured_on": assessment.measured_on.isoformat(),
        "complete": complete,
        "dominant": dominant,
        "dominant_label": str(SOMATOTYPE_LABELS.get(dominant, _("نامشخص"))),
        "scores": {
            key: str(value) if value is not None else None
            for key, value in scores.items()
        },
    }
