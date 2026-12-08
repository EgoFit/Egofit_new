from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
import jdatetime

from account.models import (
    BodyCircumferenceMeasurement,
    CaliperMeasurement,
    NutritionPreferenceProfile,
    SomatotypeAssessment,
    User,
)
from account.services.somatotype_service import (
    FORMULA_VERSION,
    calculate_heath_carter,
    convert_measurements_to_metric,
)


VALID_MEASUREMENTS = {
    "height_cm": 175,
    "weight_kg": 75,
    "triceps_skinfold_mm": 12,
    "subscapular_skinfold_mm": 15,
    "supraspinale_skinfold_mm": 14,
    "medial_calf_skinfold_mm": 10,
    "humerus_breadth_cm": 6.5,
    "femur_breadth_cm": 9.5,
    "flexed_arm_girth_cm": 34,
    "calf_girth_cm": 37,
}

VALID_METHODS = {
    "stature_method": "stadiometer",
    "weight_method": "scale",
    "tape_method": "tape",
    "skinfold_method": "skinfold_caliper",
    "breadth_method": "breadth_caliper",
}


class HeathCarterCalculationTests(TestCase):
    def calculate(self, **overrides):
        values = {**VALID_MEASUREMENTS, **overrides}
        return calculate_heath_carter(
            values,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            measurement_source="coach",
            recorded_by_id=10,
            methods=VALID_METHODS,
        )

    def test_verified_metric_measurements_produce_three_rounded_scores(self):
        result = self.calculate()
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["endomorphy"], Decimal("4.1"))
        self.assertEqual(result["mesomorphy"], Decimal("4.8"))
        self.assertEqual(result["ectomorphy"], Decimal("1.8"))

    def test_vanta_advanced_example_matches_all_three_components(self):
        result = self.calculate(
            height_cm=175,
            weight_kg=70,
            triceps_skinfold_mm=10,
            subscapular_skinfold_mm=12,
            supraspinale_skinfold_mm=8,
            medial_calf_skinfold_mm=9,
            humerus_breadth_cm=6.8,
            femur_breadth_cm=9.6,
            flexed_arm_girth_cm=32,
            calf_girth_cm=37,
        )
        self.assertEqual(result["endomorphy"], Decimal("3.0"))
        self.assertEqual(result["mesomorphy"], Decimal("4.8"))
        self.assertEqual(result["ectomorphy"], Decimal("2.5"))

    def test_ectomorphy_uses_each_height_weight_ratio_branch(self):
        lower = self.calculate(height_cm=153, weight_kg=64)
        middle = self.calculate(height_cm=159, weight_kg=64)
        upper = self.calculate(height_cm=163, weight_kg=64)
        self.assertEqual(lower["ectomorphy"], Decimal("0.1"))
        self.assertEqual(middle["ectomorphy"], Decimal("0.8"))
        self.assertEqual(upper["ectomorphy"], Decimal("1.2"))

    def test_missing_or_unverified_protocol_never_returns_scores(self):
        missing = self.calculate(supraspinale_skinfold_mm=None)
        self.assertEqual(missing["status"], "incomplete")
        self.assertIn("supraspinale_skinfold_mm", missing["missing_measurements"])
        self.assertIsNone(missing["endomorphy"])
        self.assertIsNone(missing["mesomorphy"])
        self.assertIsNone(missing["ectomorphy"])

        unverified = calculate_heath_carter(
            VALID_MEASUREMENTS,
            protocol_confirmed=False,
            protocol_version=FORMULA_VERSION,
            measurement_source="legacy",
            recorded_by_id=None,
            methods=VALID_METHODS,
        )
        self.assertEqual(unverified["status"], "unverified")
        self.assertTrue(unverified["warnings"])
        self.assertIsNone(unverified["endomorphy"])

    def test_incompatible_site_or_instrument_prevents_calculation(self):
        methods = {**VALID_METHODS, "skinfold_method": "other"}
        result = calculate_heath_carter(
            VALID_MEASUREMENTS,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            measurement_source="coach",
            recorded_by_id=10,
            methods=methods,
        )
        self.assertEqual(result["status"], "unverified")
        self.assertIsNone(result["endomorphy"])
        self.assertIn("method_mismatch", {item["code"] for item in result["warnings"]})

    def test_supported_imperial_units_convert_to_same_metric_scores(self):
        imperial_units = {name: "in" for name in VALID_MEASUREMENTS if name not in {"weight_kg"}}
        imperial_units["weight_kg"] = "lb"
        factors = {
            "height_cm": 2.54,
            "weight_kg": 0.45359237,
            "triceps_skinfold_mm": 25.4,
            "subscapular_skinfold_mm": 25.4,
            "supraspinale_skinfold_mm": 25.4,
            "medial_calf_skinfold_mm": 25.4,
            "humerus_breadth_cm": 2.54,
            "femur_breadth_cm": 2.54,
            "flexed_arm_girth_cm": 2.54,
            "calf_girth_cm": 2.54,
        }
        imperial_values = {name: value / factors[name] for name, value in VALID_MEASUREMENTS.items()}
        normalized, captured_units = convert_measurements_to_metric(imperial_values, imperial_units)
        self.assertEqual(captured_units["weight_kg"], "lb")
        self.assertAlmostEqual(float(normalized["height_cm"]), 175, places=7)
        result = calculate_heath_carter(
            normalized,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            measurement_source="coach",
            recorded_by_id=10,
            methods=VALID_METHODS,
        )
        self.assertEqual(result["endomorphy"], Decimal("4.1"))
        self.assertEqual(result["mesomorphy"], Decimal("4.8"))
        self.assertEqual(result["ectomorphy"], Decimal("1.8"))

    def test_legacy_suprailiac_field_is_not_accepted_as_supraspinale(self):
        values = {key: value for key, value in VALID_MEASUREMENTS.items() if key != "supraspinale_skinfold_mm"}
        values["suprailiac_mm"] = 14
        result = calculate_heath_carter(
            values,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            measurement_source="coach",
            recorded_by_id=10,
            methods=VALID_METHODS,
        )
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("supraspinale_skinfold_mm", result["missing_measurements"])
        self.assertIsNone(result["endomorphy"])

    def test_sex_aware_metrics_differ_by_gender_but_components_do_not(self):
        def with_gender(gender):
            return calculate_heath_carter(
                VALID_MEASUREMENTS,
                protocol_confirmed=True,
                protocol_version=FORMULA_VERSION,
                measurement_source="coach",
                recorded_by_id=10,
                methods=VALID_METHODS,
                gender=gender,
                age=30,
            )

        male = with_gender("male")
        female = with_gender("female")

        # Heath–Carter components are intentionally sex-neutral.
        self.assertEqual(male["endomorphy"], female["endomorphy"])
        self.assertEqual(male["mesomorphy"], female["mesomorphy"])
        self.assertEqual(male["ectomorphy"], female["ectomorphy"])

        # The derived layer is sex-specific.
        male_metrics = male["derived_metrics"]
        female_metrics = female["derived_metrics"]
        self.assertEqual(male_metrics["gender"], "male")
        self.assertEqual(female_metrics["gender"], "female")
        self.assertIsNotNone(male_metrics["body_fat_percent"])
        self.assertNotEqual(
            male_metrics["body_fat_percent"], female_metrics["body_fat_percent"]
        )
        self.assertNotEqual(male_metrics["bmr_kcal"], female_metrics["bmr_kcal"])
        self.assertEqual(
            male_metrics["body_fat_method"], "Deurenberg (sex/age BMI)"
        )
        self.assertEqual(
            male_metrics["healthy_body_fat_range"], {"min": 8.0, "max": 20.0}
        )
        self.assertEqual(
            female_metrics["healthy_body_fat_range"], {"min": 16.0, "max": 28.0}
        )

    def test_sex_aware_metrics_are_skipped_without_gender(self):
        result = self.calculate()
        metrics = result["derived_metrics"]
        self.assertIsNone(metrics["gender"])
        self.assertIsNone(metrics["body_fat_percent"])
        self.assertIsNone(metrics["bmr_kcal"])
        self.assertTrue(metrics["notes"])


class SomatotypePageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            fullname="somatotype_admin", phone="09128880001", password="StrongPass1",
            is_admin=True, is_superuser=True,
        )
        self.athlete = User.objects.create_user(
            fullname="somatotype_athlete", phone="09128880002", password="StrongPass1",
        )

    def create_same_day_sources(self):
        measurement_date = "1405/04/03"
        circumference = BodyCircumferenceMeasurement.objects.create(
            user=self.athlete,
            measured_at=timezone.now(),
            measured_at_jalali=measurement_date,
            height_cm=175,
            weight_kg=75,
            elbow_width_cm=6.5,
            knee_width_cm=9.5,
            arm_flexed_cm=34,
            calf_cm=37,
        )
        caliper = CaliperMeasurement.objects.create(
            user=self.athlete,
            measured_at=timezone.now(),
            measured_at_jalali=measurement_date,
            triceps_mm=12,
            subscapular_mm=15,
            suprailiac_mm=14,
            calf_mm=10,
        )
        return circumference, caliper, jdatetime.date(1405, 4, 3).togregorian()

    def test_assessment_date_lists_existing_sources_and_maps_measurement_fields(self):
        circumference, caliper, measured_on = self.create_same_day_sources()
        self.client.force_login(self.admin)

        response = self.client.get(reverse("register:admin_somatotype", args=[self.athlete.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1405/04/03")
        source = response.context["measurement_prefill_data"][measured_on.isoformat()]
        self.assertEqual(source["circumference_id"], circumference.pk)
        self.assertEqual(source["caliper_id"], caliper.pk)
        self.assertEqual(source["values"], {
            "height_cm": "175.0",
            "weight_kg": "75.0",
            "humerus_breadth_cm": "6.50",
            "femur_breadth_cm": "9.50",
            "flexed_arm_girth_cm": "34.00",
            "calf_girth_cm": "37.00",
            "triceps_skinfold_mm": "12.00",
            "subscapular_skinfold_mm": "15.00",
            "supraspinale_skinfold_mm": "14.00",
            "medial_calf_skinfold_mm": "10.00",
        })

    def test_selected_measurement_date_prefills_missing_post_values_and_keeps_source_links(self):
        circumference, caliper, measured_on = self.create_same_day_sources()
        self.client.force_login(self.admin)
        url = reverse("register:admin_somatotype", args=[self.athlete.pk])

        response = self.client.post(url, {
            "source_measurement_date": measured_on.isoformat(),
            "measurement_source": "admin",
            "protocol_version": FORMULA_VERSION,
            "protocol_confirmed": "on",
            **VALID_METHODS,
        })

        self.assertRedirects(response, url)
        assessment = SomatotypeAssessment.objects.get(user=self.athlete)
        self.assertEqual(assessment.measured_on, measured_on)
        self.assertEqual(assessment.source_circumference_measurement, circumference)
        self.assertEqual(assessment.source_caliper_measurement, caliper)
        self.assertEqual(assessment.humerus_breadth_cm, Decimal("6.50"))
        self.assertEqual(assessment.supraspinale_skinfold_mm, Decimal("14.0"))
        self.assertEqual(assessment.status, SomatotypeAssessment.Status.COMPLETE)

    def test_staff_can_save_verified_assessment_and_analysis_shows_scores(self):
        self.client.force_login(self.admin)
        url = reverse("register:admin_somatotype", args=[self.athlete.pk])
        response = self.client.post(url, {
            "measured_on": date(2026, 12, 1).isoformat(),
            "measurement_source": "admin",
            "protocol_version": FORMULA_VERSION,
            "protocol_confirmed": "on",
            **VALID_METHODS,
            **VALID_MEASUREMENTS,
        })
        self.assertRedirects(response, url)
        assessment = SomatotypeAssessment.objects.get(user=self.athlete)
        self.assertEqual(assessment.status, SomatotypeAssessment.Status.COMPLETE)
        self.assertEqual(assessment.recorded_by, self.admin)

        analysis = self.client.get(reverse("register:admin_user_analysis", args=[self.athlete.pk]))
        self.assertEqual(analysis.status_code, 200)
        self.assertContains(analysis, "Heath–Carter")
        self.assertContains(analysis, str(assessment.endomorphy))

    def test_assessment_persists_gender_aware_derived_metrics(self):
        self.athlete.gender = User.GenderChoices.MALE
        self.athlete.age = 30
        self.athlete.save(update_fields=["gender", "age"])

        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2026, 12, 1),
            measurement_source="admin",
            recorded_by=self.admin,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            **VALID_METHODS,
            **VALID_MEASUREMENTS,
        )

        self.assertEqual(assessment.status, SomatotypeAssessment.Status.COMPLETE)
        metrics = assessment.derived_metrics
        self.assertEqual(metrics["gender"], "male")
        self.assertIsNotNone(metrics["body_fat_percent"])
        self.assertIsNotNone(metrics["bmr_kcal"])
        self.assertIsNotNone(metrics["lean_mass_kg"])
        self.assertEqual(
            metrics["healthy_body_fat_range"], {"min": 8.0, "max": 20.0}
        )

    def test_athlete_can_edit_food_preferences_without_somatotype_based_prescription(self):
        self.client.force_login(self.athlete)
        url = reverse("register:profile_nutrition_preferences")
        response = self.client.post(url, {
            "goal": NutritionPreferenceProfile.Goal.PERFORMANCE,
            "dietary_pattern": NutritionPreferenceProfile.Pattern.VEGETARIAN,
            "food_preferences": "غذاهای ساده و قابل آماده‌سازی",
            "dietary_exclusions": "گوشت قرمز",
        })
        self.assertRedirects(response, url)
        profile = NutritionPreferenceProfile.objects.get(user=self.athlete)
        self.assertEqual(profile.goal, NutritionPreferenceProfile.Goal.PERFORMANCE)
        page = self.client.get(reverse("register:profile_analysis"))
        self.assertContains(page, "ترجیحات غذایی")
        self.assertContains(page, "نسخه نیست")

    def test_profile_analysis_shows_gender_aware_metrics(self):
        self.athlete.gender = User.GenderChoices.FEMALE
        self.athlete.age = 28
        self.athlete.save(update_fields=["gender", "age"])
        SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2026, 12, 1),
            measurement_source="admin",
            recorded_by=self.admin,
            protocol_confirmed=True,
            protocol_version=FORMULA_VERSION,
            **VALID_METHODS,
            **VALID_MEASUREMENTS,
        )

        self.client.force_login(self.athlete)
        page = self.client.get(reverse("register:profile_analysis"))

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "شاخص‌های وابسته به جنسیت")
        self.assertContains(page, "چربی بدن")
