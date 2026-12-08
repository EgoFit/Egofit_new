from __future__ import annotations

import json

from django.test import TestCase
from django.urls import reverse

from account.models import NutritionPreferenceProfile, SomatotypeAssessment, User
from account.services.somatotype_service import FORMULA_VERSION
from api.auth import issue_token_pair


MEASUREMENTS = {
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

METHODS = {
    "stature_method": "stadiometer",
    "weight_method": "scale",
    "tape_method": "tape",
    "skinfold_method": "skinfold_caliper",
    "breadth_method": "breadth_caliper",
}


class SomatotypeApiTests(TestCase):
    def setUp(self):
        self.athlete = User.objects.create_user(
            fullname="somatotype_api_athlete", phone="09128880011", password="StrongPass1",
        )
        self.coach = User.objects.create_user(
            fullname="somatotype_api_coach", phone="09128880012", password="StrongPass1",
            is_coach=True, is_superuser=True,
        )
        self.athlete.coach = self.coach
        self.athlete.save(update_fields=["coach"])
        athlete_tokens = issue_token_pair(user=self.athlete, name="somatotype-test")
        coach_tokens = issue_token_pair(user=self.coach, name="somatotype-test")
        self.athlete_headers = {"HTTP_AUTHORIZATION": f"Bearer {athlete_tokens['access_token']}"}
        self.coach_headers = {"HTTP_AUTHORIZATION": f"Bearer {coach_tokens['access_token']}"}

    def test_coach_can_write_verified_assessment_for_assigned_athlete(self):
        url = reverse("api:coach_athlete_measurements", kwargs={"athlete_id": self.athlete.pk, "kind": "somatotype"})
        payload = {
            "measured_on": "2026-12-01",
            "protocol_confirmed": True,
            **METHODS,
            **MEASUREMENTS,
        }
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json", **self.coach_headers)
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]["measurement"]
        self.assertEqual(data["status"], SomatotypeAssessment.Status.COMPLETE)
        self.assertEqual(data["formula_version"], FORMULA_VERSION)
        self.assertEqual(data["measurement_source"], "coach")
        self.assertEqual(data["scores"]["endomorphy"], "4.1")
        self.assertEqual(SomatotypeAssessment.objects.get(user=self.athlete).recorded_by, self.coach)

    def test_analysis_api_returns_assessment_method_provenance_and_version(self):
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            recorded_by=self.coach,
            measurement_source="coach",
            protocol_confirmed=True,
            **MEASUREMENTS,
        )
        response = self.client.get(reverse("api:analysis_me"), **self.athlete_headers)
        self.assertEqual(response.status_code, 200)
        item = response.json()["data"]["somatotype_assessments"][0]
        self.assertEqual(item["id"], assessment.pk)
        self.assertEqual(item["status"], "complete")
        self.assertEqual(item["formula_version"], FORMULA_VERSION)
        self.assertEqual(item["methods"]["breadth_method"], "breadth_caliper")
        self.assertEqual(item["scores"]["ectomorphy"], "1.8")

    def test_incomplete_coach_submission_is_returned_without_fabricated_scores(self):
        url = reverse("api:coach_athlete_measurements", kwargs={"athlete_id": self.athlete.pk, "kind": "somatotype"})
        incomplete = {key: value for key, value in MEASUREMENTS.items() if key != "supraspinale_skinfold_mm"}
        response = self.client.post(
            url,
            data=json.dumps({"protocol_confirmed": True, **METHODS, **incomplete}),
            content_type="application/json",
            **self.coach_headers,
        )
        self.assertEqual(response.status_code, 201, response.content)
        assessment = response.json()["data"]["measurement"]
        self.assertEqual(assessment["status"], "incomplete")
        self.assertIn("supraspinale_skinfold_mm", assessment["missing_measurements"])
        self.assertIsNone(assessment["scores"]["endomorphy"])

    def test_nutrition_preferences_api_is_owner_scoped_and_partial_patch(self):
        url = reverse("api:nutrition_preferences")
        response = self.client.patch(
            url,
            data=json.dumps({
                "goal": "performance",
                "dietary_pattern": "vegetarian",
                "structured_exclusions": ["dairy"],
                "cuisine_preferences": ["persian", "mediterranean"],
            }),
            content_type="application/json",
            **self.athlete_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(NutritionPreferenceProfile.objects.filter(user=self.athlete).exists())
        preferences = response.json()["data"]["preferences"]
        self.assertEqual(preferences["goal"], "performance")
        self.assertEqual(preferences["structured_exclusions"], ["dairy"])
        self.assertEqual(preferences["cuisine_preferences"], ["persian", "mediterranean"])

        keto_response = self.client.patch(
            url,
            data=json.dumps({"dietary_pattern": "ketogenic"}),
            content_type="application/json",
            **self.athlete_headers,
        )
        self.assertEqual(keto_response.status_code, 200, keto_response.content)
        self.assertEqual(keto_response.json()["data"]["preferences"]["dietary_pattern"], "ketogenic")

        read_response = self.client.get(url, **self.athlete_headers)
        self.assertEqual(read_response.status_code, 200, read_response.content)
        self.assertEqual(
            read_response.json()["data"]["preferences"]["cuisine_preferences"],
            ["persian", "mediterranean"],
        )

        mediterranean_response = self.client.patch(
            url,
            data=json.dumps({"goal": "muscle_gain", "dietary_pattern": "mediterranean"}),
            content_type="application/json",
            **self.athlete_headers,
        )
        self.assertEqual(mediterranean_response.status_code, 200, mediterranean_response.content)
        preferences = mediterranean_response.json()["data"]["preferences"]
        self.assertEqual(preferences["goal"], "muscle_gain")
        self.assertEqual(preferences["dietary_pattern"], "mediterranean")
        self.assertEqual(preferences["dietary_pattern_label"], "مدیترانه‌ای")

        invalid_choice = self.client.patch(
            url,
            data=json.dumps({"structured_exclusions": ["unknown-key"]}),
            content_type="application/json",
            **self.athlete_headers,
        )
        self.assertEqual(invalid_choice.status_code, 400, invalid_choice.content)

        rejected = self.client.patch(
            url,
            data=json.dumps({"allergies": "peanuts"}),
            content_type="application/json",
            **self.athlete_headers,
        )
        self.assertEqual(rejected.status_code, 400)

    def test_coach_cannot_write_an_assessment_for_an_unassigned_athlete(self):
        other = User.objects.create_user(
            fullname="somatotype_other_athlete", phone="09128880013", password="StrongPass1",
        )
        url = reverse("api:coach_athlete_measurements", kwargs={"athlete_id": other.pk, "kind": "somatotype"})
        payload = {"protocol_confirmed": True, **METHODS, **MEASUREMENTS}
        response = self.client.post(url, data=json.dumps(payload), content_type="application/json", **self.coach_headers)
        self.assertEqual(response.status_code, 404)
