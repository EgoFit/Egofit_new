from __future__ import annotations

from decimal import Decimal

from django.contrib.auth.models import Permission
from django.urls import reverse

from account.models import NutritionFoodItem, NutritionPreferenceProfile, User
from api.tests_shared import ApiTestCase


FOOD_PAYLOAD = {
    "name": "غذای API",
    "name_en": "API food",
    "category": "protein",
    "serving_description": "۱۰۰ گرم",
    "calories_kcal": 120,
    "protein_g": 20,
    "carbs_g": 2,
    "fat_g": 3,
    "fiber_g": 0,
    "micronutrients": {"calcium_mg": "33.5", "iron_mg": "1.2"},
    "evidence_sources": "USDA FoodData Central · FDC 555",
    "meal_slots": ["lunch"],
    "dietary_patterns": ["omnivore"],
    "goal_tags": ["performance"],
    "somatotype_tags": ["mesomorphy"],
    "exclusion_tags": [],
    "cuisine_tags": ["persian"],
    "is_active": True,
    "is_reviewed": True,
}


class NutritionApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            fullname="nutrition-api-admin",
            phone="09126660001",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.coach = User.objects.create_user(
            fullname="nutrition-api-coach",
            phone="09126660002",
            password="StrongPass123",
            is_coach=True,
        )
        self.coach.user_permissions.add(
            Permission.objects.get(codename="coach_view_health_records")
        )
        self.athlete = User.objects.create_user(
            fullname="nutrition-api-athlete",
            phone="09126660003",
            password="StrongPass123",
            coach=self.coach,
        )
        self.other_athlete = User.objects.create_user(
            fullname="nutrition-api-other",
            phone="09126660004",
            password="StrongPass123",
        )
        self.admin_headers = self._headers(self.admin)
        self.coach_headers = self._headers(self.coach)
        self.athlete_headers = self._headers(self.athlete)

    def _headers(self, user):
        from api.auth import issue_token_pair

        tokens = issue_token_pair(user=user, name="nutrition-tests")
        return {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}

    def test_admin_can_create_update_and_deactivate_food(self):
        response = self.post_json("api:admin_nutrition_foods", FOOD_PAYLOAD, **self.admin_headers)
        self.assertEqual(response.status_code, 201, response.content)
        food_id = response.json()["data"]["item"]["id"]
        self.assertTrue(
            NutritionFoodItem.objects.filter(pk=food_id, is_reviewed=True).exists()
        )
        item_payload = response.json()["data"]["item"]
        self.assertEqual(item_payload["micronutrients"], {"calcium_mg": "33.5", "iron_mg": "1.2"})
        self.assertEqual(item_payload["evidence_sources"], FOOD_PAYLOAD["evidence_sources"])
        self.assertIsNone(item_payload["sugar_alcohols_g"])
        self.assertIsNone(item_payload["net_carbs_g"])

        response = self.patch_json(
            "api:admin_nutrition_food_detail",
            {"calories_kcal": 99},
            {"food_id": food_id},
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Decimal(response.json()["data"]["item"]["calories_kcal"]), Decimal("99.0"))

        response = self.patch_json(
            "api:admin_nutrition_food_detail",
            {"sugar_alcohols_g": 0},
            {"food_id": food_id},
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Decimal(response.json()["data"]["item"]["net_carbs_g"]), Decimal("2.0"))

        response = self.client.delete(
            reverse("api:admin_nutrition_food_detail", kwargs={"food_id": food_id}),
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(NutritionFoodItem.objects.get(pk=food_id).is_active)

    def test_athlete_cannot_manage_food_library(self):
        response = self.post_json("api:admin_nutrition_foods", FOOD_PAYLOAD, **self.athlete_headers)
        self.assertEqual(response.status_code, 403)

    def test_coach_food_catalog_requires_capability(self):
        response = self.client.get(reverse("api:coach_nutrition_foods"), **self.coach_headers)
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.get(reverse("api:coach_nutrition_foods"), **self.athlete_headers)
        self.assertEqual(response.status_code, 403)

    def test_analysis_api_exposes_labeled_mediterranean_guidance(self):
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.MUSCLE_GAIN,
            dietary_pattern=NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
            energy_goal=NutritionPreferenceProfile.EnergyGoal.GAIN,
        )
        response = self.client.get(reverse("api:analysis_me"), **self.athlete_headers)
        self.assertEqual(response.status_code, 200, response.content)
        guidance = response.json()["data"]["nutrition_guidance"]
        self.assertEqual(guidance["pattern"], "mediterranean")
        self.assertEqual(guidance["goal"], "muscle_gain")
        self.assertIn("بازبینی", guidance["pattern_guidance"]["label"])

    def test_coach_plan_is_scoped_to_assigned_athlete(self):
        response = self.client.get(
            reverse("api:coach_athlete_nutrition_plan", kwargs={"athlete_id": self.athlete.pk}),
            **self.coach_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.get(
            reverse("api:coach_athlete_nutrition_plan", kwargs={"athlete_id": self.other_athlete.pk}),
            **self.coach_headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_plan_totals_are_calculated_server_side_and_published(self):
        payload = {
            "title": "برنامه API",
            "ketogenic_protocol": "tkd",
            "internal_note": "داخلی",
            "items": [
                {"name": "مرغ", "meal": "lunch", "calories_kcal": 100, "protein_g": 20, "carbs_g": 0, "fat_g": 2, "fiber_g": 0, "sugar_alcohols_g": 0},
                {"name": "برنج", "meal": "lunch", "calories_kcal": 200, "protein_g": 5, "carbs_g": 40, "fat_g": 1, "fiber_g": 1, "sugar_alcohols_g": 0},
            ],
        }
        response = self.patch_json(
            "api:admin_user_nutrition_plan",
            payload,
            {"user_id": self.athlete.pk},
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        draft = response.json()["data"]["draft"]
        self.assertEqual(Decimal(draft["totals"]["calories_kcal"]), Decimal("300.0"))
        self.assertEqual(Decimal(draft["totals"]["protein_g"]), Decimal("25.0"))
        self.assertEqual(draft["ketogenic_protocol"], "tkd")
        self.assertEqual(Decimal(draft["totals"]["net_carbs_g"]), Decimal("39.0"))

        response = self.client.post(
            reverse("api:admin_user_nutrition_plan_publish", kwargs={"user_id": self.athlete.pk}),
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["status"], "published")

        NutritionPreferenceProfile.objects.create(user=self.athlete, goal="performance")
        response = self.client.get(reverse("api:analysis_me"), **self.athlete_headers)
        self.assertEqual(response.status_code, 200, response.content)
        manual_plan = response.json()["data"]["nutrition_guidance"]["manual_plan"]
        self.assertEqual(manual_plan["title"], "برنامه API")
        self.assertEqual(manual_plan["ketogenic_protocol"], "tkd")
        self.assertEqual(manual_plan["totals"]["net_carbs_g"], 39.0)
        self.assertNotIn("internal_note", manual_plan)
