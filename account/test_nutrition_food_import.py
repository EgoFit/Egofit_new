from decimal import Decimal
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings
from django.urls import reverse

from account.models import NutritionFoodItem, User
from account.admin_forms import NutritionFoodItemForm
from account.services.nutrition_food_import_service import (
    NutritionFoodImportService,
    NutritionProviderError,
)


def response_with(data, status=200):
    response = Mock()
    response.status_code = status
    response.json.return_value = data
    response.raise_for_status.return_value = None
    return response


def usda_food_detail():
    values = [
        ("208", "Energy", "kcal", 116),
        ("203", "Protein", "g", 9.0),
        ("205", "Carbohydrate, by difference", "g", 20.1),
        ("204", "Total lipid (fat)", "g", 0.4),
        ("291", "Fiber, total dietary", "g", 7.9),
        ("301", "Calcium, Ca", "mg", 19),
        ("303", "Iron, Fe", "mg", 3.3),
        ("418", "Vitamin B-12", "µg", 0),
        ("328", "Vitamin D (D2 + D3)", "µg", 0),
    ]
    return {
        "fdcId": 12345,
        "description": "Lentils, mature seeds, cooked, boiled",
        "dataType": "SR Legacy",
        "foodNutrients": [
            {
                "nutrient": {"number": number, "name": name, "unitName": unit},
                "amount": amount,
            }
            for number, name, unit, amount in values
        ],
    }


class NutritionFoodImportServiceTests(TestCase):
    def test_usda_food_is_normalized_to_canonical_nutrients(self):
        result = NutritionFoodImportService._normalize_usda_nutrients(
            usda_food_detail()["foodNutrients"]
        )
        self.assertEqual(result, {
            "calories_kcal": "116.0",
            "protein_g": "9.0",
            "carbs_g": "20.1",
            "fat_g": "0.4",
            "fiber_g": "7.9",
        })
        self.assertNotIn("sugar_alcohols_g", result)

    def test_unreported_sugar_alcohols_remain_unknown_on_food_model(self):
        item = NutritionFoodItem.objects.create(
            name="غذای بدون اطلاعات پلی‌ال",
            calories_kcal=Decimal("100"),
            protein_g=Decimal("2"),
            carbs_g=Decimal("12"),
            fat_g=Decimal("1"),
            fiber_g=Decimal("3"),
        )
        self.assertIsNone(item.sugar_alcohols_g)
        self.assertIsNone(item.net_carbs_g)

    def test_branded_usda_values_are_scaled_from_serving_to_100_grams(self):
        rows = [{
            "nutrient": {"number": "208", "name": "Energy", "unitName": "kcal"},
            "amount": 58,
        }]
        result = NutritionFoodImportService._normalize_usda_nutrients(
            rows, serving_grams=Decimal("50")
        )
        self.assertEqual(result["calories_kcal"], "116.0")

    def test_optional_usda_micronutrients_are_normalized_and_scaled(self):
        nutrients = usda_food_detail()["foodNutrients"]
        result = NutritionFoodImportService._normalize_usda_micronutrients(
            nutrients, serving_grams=Decimal("50")
        )
        self.assertEqual(result["calcium_mg"], "38.0")
        self.assertEqual(result["iron_mg"], "6.6")
        self.assertEqual(result["vitamin_b12_mcg"], "0.0")

    def test_api_ninjas_stays_disabled_without_explicit_enablement(self):
        with override_settings(API_NINJAS_IMPORT_ENABLED=False, API_NINJAS_KEY="test-key"):
            with patch("account.services.nutrition_food_import_service.requests.get") as get:
                with self.assertRaises(NutritionProviderError) as raised:
                    NutritionFoodImportService.search("api_ninjas", "lentils")
        self.assertEqual(raised.exception.status_code, 403)
        get.assert_not_called()

    def test_api_ninjas_records_are_scaled_to_100_grams(self):
        normalized = NutritionFoodImportService._normalize_ninja({
            "name": "Lentils",
            "serving_size_g": 50,
            "calories": 58,
            "protein_g": 4.5,
            "carbohydrates_total_g": 10,
            "fat_total_g": 0.2,
            "fiber_g": 4,
        })
        self.assertEqual(normalized["calories_kcal"], "116.0")
        self.assertEqual(normalized["protein_g"], "9.0")
        self.assertTrue(normalized["external_record_id"].startswith("sha256:"))

    @override_settings(API_NINJAS_IMPORT_ENABLED=True, API_NINJAS_KEY="test-key")
    @patch("account.services.nutrition_food_import_service.requests.get")
    def test_api_ninjas_search_returns_a_signed_single_food_candidate(self, get):
        get.return_value = response_with([{
            "name": "Lentils",
            "serving_size_g": 100,
            "calories": 116,
            "protein_g": 9,
            "carbohydrates_total_g": 20.1,
            "fat_total_g": 0.4,
            "fiber_g": 7.9,
        }])
        results = NutritionFoodImportService.search("api_ninjas", "lentils")
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["already_imported"])
        self.assertEqual(get.call_args.kwargs["params"]["quantity"], "100g")
        preview = NutritionFoodImportService.preview(results[0]["token"])
        self.assertEqual(preview["external_source"], "api_ninjas")
        self.assertEqual(preview["fiber_g"], "7.9")
        self.assertEqual(preview["micronutrients"], {})
        self.assertTrue(preview["import_token"])

    @patch.object(NutritionFoodImportService, "_get_translation_json")
    def test_translation_response_is_combined_for_manual_review(self, get):
        get.return_value = [[["عدس پخته", "Cooked lentils", None, None, 1]], None, "en"]
        translated = NutritionFoodImportService.translate_to_persian("Cooked lentils")
        self.assertEqual(translated, "عدس پخته")

    @override_settings(USDA_FDC_API_KEY="test-usda-key")
    @patch("account.services.nutrition_food_import_service.requests.get")
    def test_already_imported_usda_record_is_marked_and_rejected(self, get):
        NutritionFoodItem.objects.create(
            name="غذای تکراری وارداتی",
            calories_kcal=100,
            protein_g=10,
            source=NutritionFoodItem.Source.IMPORT,
            external_source="usda",
            external_record_id="12345",
        )
        get.return_value = response_with({"foods": [{
            "fdcId": 12345,
            "description": "Duplicate food record",
            "dataType": "SR Legacy",
        }]})
        candidate = NutritionFoodImportService.search("usda", "duplicate food")[0]
        self.assertTrue(candidate["already_imported"])
        with self.assertRaises(NutritionProviderError) as raised:
            NutritionFoodImportService.preview(candidate["token"])
        self.assertEqual(raised.exception.status_code, 409)


class NutritionFoodImportFlowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            fullname="food-library-admin",
            phone="09125550101",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.client.force_login(self.admin)

    def test_add_form_renders_provider_and_translation_controls(self):
        response = self.client.get(reverse("register:admin_nutrition_food_add"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-nutrition-import")
        self.assertContains(response, "data-translate-button")
        self.assertContains(response, "ریز‌مغذی‌های موجود در منبع")
        self.assertContains(response, "mediterranean")
        self.assertContains(response, "admin-nutrition-food-import.js")

    def test_library_supports_category_source_filters_and_pagination(self):
        for index in range(26):
            NutritionFoodItem.objects.create(
                name=f"کتابخانه صفحه‌بندی {index}",
                category=NutritionFoodItem.Category.PROTEIN,
                calories_kcal=100,
                protein_g=10,
                source=NutritionFoodItem.Source.IMPORT,
                external_source="usda",
                external_record_id=str(70000 + index),
            )
        response = self.client.get(reverse("register:admin_nutrition_food_list"), {
            "source": "usda",
            "category": "protein",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "صفحه 1 از 2")
        self.assertEqual(len(response.context["items"]), 24)
        self.assertEqual(response.context["selected_source"], "usda")

    def test_library_can_filter_legacy_items_missing_a_source(self):
        missing = NutritionFoodItem.objects.create(
            name="nutrition-source-missing-test-75Q",
            calories_kcal=100,
            protein_g=10,
            is_reviewed=True,
        )
        NutritionFoodItem.objects.create(
            name="غذای دارای مرجع",
            calories_kcal=100,
            protein_g=10,
            evidence_sources="USDA FoodData Central",
            is_reviewed=True,
        )
        response = self.client.get(reverse("register:admin_nutrition_food_list"), {
            "source_status": "missing",
            "q": "nutrition-source-missing-test-75Q",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item.pk for item in response.context["items"]], [missing.pk])

    def test_library_filters_by_dietary_pattern_separately_from_cuisine(self):
        mediterranean = NutritionFoodItem.objects.create(
            name="nutrition-med-pattern-filter-test-1",
            calories_kcal=100,
            protein_g=10,
            dietary_patterns=["mediterranean"],
        )
        NutritionFoodItem.objects.create(
            name="nutrition-med-pattern-filter-test-2",
            calories_kcal=100,
            protein_g=10,
            dietary_patterns=["omnivore"],
            cuisine_tags=["mediterranean"],
        )
        response = self.client.get(reverse("register:admin_nutrition_food_list"), {
            "pattern": "mediterranean",
            "q": "nutrition-med-pattern-filter-test",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item.pk for item in response.context["items"]], [mediterranean.pk])
        self.assertEqual(response.context["selected_pattern"], "mediterranean")
        self.assertContains(response, "nutrition-med-pattern-filter-test-1")
        self.assertNotContains(response, "nutrition-med-pattern-filter-test-2")

    @override_settings(USDA_FDC_API_KEY="test-usda-key")
    @patch("account.services.nutrition_food_import_service.requests.get")
    def test_selected_usda_food_is_saved_as_inactive_and_unreviewed(self, get):
        get.side_effect = [
            response_with({"foods": [{
                "fdcId": 12345,
                "description": "Lentils, mature seeds, cooked, boiled",
                "dataType": "SR Legacy",
            }]}),
            response_with(usda_food_detail()),
        ]

        search = self.client.post(reverse("register:admin_nutrition_food_provider_lookup"), {
            "provider": "usda",
            "query": "cooked lentils",
        })
        self.assertEqual(search.status_code, 200)
        candidate = search.json()["results"][0]
        preview = self.client.post(reverse("register:admin_nutrition_food_provider_preview"), {
            "token": candidate["token"],
        })
        self.assertEqual(preview.status_code, 200)
        food = preview.json()["food"]

        saved = self.client.post(reverse("register:admin_nutrition_food_add"), {
            "import_token": food["import_token"],
            "name": "عدس وارداتی آزمون",
            "name_en": food["name_en"],
            "category": "legume",
            "cost_tier": "low",
            "nutrition_basis": "per_100_g",
            "serving_description": food["serving_description"],
            "serving_grams": "100",
            "note": "",
            "calories_kcal": food["calories_kcal"],
            "protein_g": food["protein_g"],
            "carbs_g": food["carbs_g"],
            "fat_g": food["fat_g"],
            "fiber_g": food["fiber_g"],
            "meal_slots": "",
            "dietary_patterns": "",
            "goal_tags": "",
            "somatotype_tags": "",
            "exclusion_tags": "",
            "cuisine_tags": "",
            "endomorphy_multiplier": "",
            "mesomorphy_multiplier": "",
            "ectomorphy_multiplier": "",
            "is_active": "on",
            "is_reviewed": "on",
        })
        self.assertEqual(
            saved.status_code,
            302,
            saved.context["form"].errors.as_json() if saved.context and "form" in saved.context else saved.content.decode("utf-8"),
        )
        item = NutritionFoodItem.objects.get(name="عدس وارداتی آزمون")
        self.assertEqual(item.source, NutritionFoodItem.Source.IMPORT)
        self.assertEqual(item.external_source, "usda")
        self.assertEqual(item.external_record_id, "12345")
        self.assertEqual(item.serving_grams, Decimal("100.0"))
        self.assertEqual(item.micronutrients["calcium_mg"], "19.0")
        self.assertIn("FDC 12345", item.evidence_sources)
        self.assertFalse(item.is_active)
        self.assertFalse(item.is_reviewed)

    def test_reviewed_food_requires_source_and_accepts_canonical_micronutrients(self):
        data = {
            "name": "غذای بازبینی‌شده",
            "category": "legume",
            "cost_tier": "medium",
            "nutrition_basis": "per_100_g",
            "calories_kcal": "100",
            "protein_g": "5",
            "carbs_g": "0",
            "fat_g": "0",
            "fiber_g": "0",
            "is_active": "on",
            "is_reviewed": "on",
            "micronutrients": "{}",
            "calcium_mg": "20.5",
            "iron_mg": "2.1",
            "phosphorus_mg": "140.25",
            "vitamin_e_mg": "2.35",
        }
        form = NutritionFoodItemForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("evidence_sources", form.errors)

        data["evidence_sources"] = "USDA FoodData Central"
        form = NutritionFoodItemForm(data=data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            form.cleaned_data["micronutrients"],
            {
                "calcium_mg": "20.5",
                "iron_mg": "2.1",
                "phosphorus_mg": "140.25",
                "vitamin_e_mg": "2.35",
            },
        )

    @override_settings(API_NINJAS_IMPORT_ENABLED=False)
    def test_api_ninjas_endpoint_cannot_be_used_without_permission_switch(self):
        response = self.client.post(reverse("register:admin_nutrition_food_provider_lookup"), {
            "provider": "api_ninjas",
            "query": "lentils",
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.json()["ok"])
