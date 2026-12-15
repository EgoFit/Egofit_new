from __future__ import annotations

import json
import re
from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from account.admin import (
    NutritionCuisinePreferenceFilter,
    NutritionPreferenceProfileAdmin,
    NutritionStructuredExclusionFilter,
)
from account.admin_portal.views import AdminNutritionPlanView
from account.models import (
    NutritionFoodItem,
    NutritionPreferenceProfile,
    NutritionRecommendationPlan,
    CoachSubscription,
    CoachSubscriptionPlan,
    SomatotypeAssessment,
    User,
)
from account.services.nutrition_guidance_service import NutritionGuidanceService
from account.services.nutrition_plan_service import NutritionPlanService
from account.services.somatotype_service import FORMULA_VERSION


def make_food(name, **overrides):
    defaults = {
        "name": name,
        "category": NutritionFoodItem.Category.PROTEIN,
        "serving_description": "۱۰۰ گرم",
        "calories_kcal": Decimal("100"),
        "protein_g": Decimal("10"),
        "carbs_g": Decimal("5"),
        "fat_g": Decimal("3"),
        "meal_slots": ["lunch"],
        "dietary_patterns": ["omnivore"],
        "goal_tags": ["general", "performance"],
        "is_active": True,
        "is_reviewed": True,
    }
    defaults.update(overrides)
    return NutritionFoodItem.objects.create(**defaults)


def make_complete_assessment(user, admin, *, endo, meso, ecto):
    assessment = SomatotypeAssessment.objects.create(
        user=user,
        measured_on=date(2025, 4, 18),
        measurement_source="coach",
        recorded_by=admin,
        protocol_confirmed=True,
        height_cm=175,
        weight_kg=75,
        triceps_skinfold_mm=12,
        subscapular_skinfold_mm=15,
        supraspinale_skinfold_mm=14,
        medial_calf_skinfold_mm=10,
        humerus_breadth_cm=6.5,
        femur_breadth_cm=9.5,
        flexed_arm_girth_cm=34,
        calf_girth_cm=37,
        formula_version=FORMULA_VERSION,
    )
    SomatotypeAssessment.objects.filter(pk=assessment.pk).update(
        endomorphy=Decimal(str(endo)),
        mesomorphy=Decimal(str(meso)),
        ectomorphy=Decimal(str(ecto)),
    )
    assessment.refresh_from_db()
    return assessment


BODY = {
    "tdee": 2000,
    "calories_for_loss": 1600,
    "calories_for_gain": 2400,
    "protein_min_g": 120,
    "protein_max_g": 150,
}


class MediterraneanStarterDataMigrationTests(TestCase):
    def test_reviewed_seed_catalog_has_mediterranean_compatible_foods(self):
        items = NutritionFoodItem.objects.filter(
            name__in=(
                "ماست یونانی کم‌چرب",
                "ماهی سالمون یا قزل‌آلا",
                "عدس پخته",
                "نخود پخته",
                "سبزیجات برگ‌دار و سالاد",
                "بادام",
                "روغن زیتون",
            ),
            is_active=True,
            is_reviewed=True,
        )
        self.assertEqual(items.count(), 7)
        self.assertTrue(all("mediterranean" in (item.dietary_patterns or []) for item in items))


class NutritionGuidanceFilteringTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.athlete = User.objects.create_user(
            fullname="guidance-athlete",
            phone="09125550001",
            password="StrongPass123",
            weight_kg=Decimal("75"),
        )
        self.admin = User.objects.create_user(
            fullname="guidance-admin",
            phone="09125550002",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.preferences = NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
        )

    def test_pattern_and_goal_filtering(self):
        make_food("غذای همه‌چیزخوار", dietary_patterns=["omnivore"], goal_tags=["performance"])
        make_food("غذای وگان", dietary_patterns=["vegan"], goal_tags=["performance"])
        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]
        self.assertIn("غذای همه‌چیزخوار", names)
        self.assertNotIn("غذای وگان", names)

    def test_mediterranean_pattern_is_independent_from_cuisine_and_uses_personal_targets(self):
        compatible = make_food(
            "عدس مدیترانه‌ای",
            dietary_patterns=["mediterranean", "vegan"],
            cuisine_tags=["persian"],
            goal_tags=["performance"],
        )
        make_food(
            "غذای با سلیقه مدیترانه‌ای",
            dietary_patterns=["omnivore"],
            cuisine_tags=["mediterranean"],
            goal_tags=["performance"],
        )
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.MEDITERRANEAN
        self.preferences.goal = NutritionPreferenceProfile.Goal.MUSCLE_GAIN
        self.preferences.energy_goal = NutritionPreferenceProfile.EnergyGoal.GAIN
        self.preferences.cuisine_preferences = ["mediterranean"]
        self.preferences.save()

        guidance = NutritionGuidanceService.build(self.athlete, body_composition=BODY)

        self.assertEqual([food["food_id"] for food in guidance["foods"]], [compatible.pk])
        self.assertEqual(guidance["goal"], "muscle_gain")
        self.assertEqual(guidance["goal_label"], NutritionGuidanceService.GOAL_LABELS["muscle_gain"])
        self.assertEqual(guidance["targets"]["calories_kcal"], BODY["calories_for_gain"])
        self.assertEqual(guidance["targets"]["protein_min_g"], 120)
        self.assertTrue(guidance["pattern_guidance"]["available"])
        self.assertIn("بازبینی", str(guidance["pattern_guidance"]["label"]))

    def test_structured_exclusion_filters_food(self):
        make_food("ماست آزمایشی", exclusion_tags=["dairy"])
        make_food("غذای امن")
        self.preferences.structured_exclusions = ["dairy"]
        self.preferences.save(update_fields=["structured_exclusions"])
        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]
        self.assertNotIn("ماست آزمایشی", names)
        self.assertIn("غذای امن", names)

    def test_cuisine_preferences_prioritize_matches_and_keep_fallback_foods(self):
        make_food("غذای آسیایی", cuisine_tags=["asian"])
        make_food("غذای بدون تگ آشپزی")
        make_food("غذای ایرانی", cuisine_tags=["persian"])
        self.preferences.cuisine_preferences = ["persian"]
        self.preferences.save(update_fields=["cuisine_preferences"])

        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]

        self.assertEqual(names[0], "غذای ایرانی")
        self.assertCountEqual(names, ["غذای آسیایی", "غذای بدون تگ آشپزی", "غذای ایرانی"])

    def test_cuisine_preference_match_is_prioritized_before_food_limit(self):
        for index in range(8):
            make_food(f"غذای غیرهم‌سلیقه {index}", cuisine_tags=["asian"])
        make_food("غذای هم‌سلیقه", cuisine_tags=["persian"])
        self.preferences.cuisine_preferences = ["persian"]
        self.preferences.save(update_fields=["cuisine_preferences"])

        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]

        self.assertEqual(len(names), NutritionGuidanceService.MAX_FOODS_BASE)
        self.assertEqual(names[0], "غذای هم‌سلیقه")


    def test_json_preference_filters_match_selected_values(self):
        dairy_user = User.objects.create_user(
            fullname="dairy-pref-user", phone="09125550901", password="StrongPass123"
        )
        cuisine_user = User.objects.create_user(
            fullname="cuisine-pref-user", phone="09125550902", password="StrongPass123"
        )
        dairy_profile = NutritionPreferenceProfile.objects.create(
            user=dairy_user,
            structured_exclusions=["dairy"],
        )
        cuisine_profile = NutritionPreferenceProfile.objects.create(
            user=cuisine_user,
            cuisine_preferences=["persian"],
        )
        model_admin = NutritionPreferenceProfileAdmin(NutritionPreferenceProfile, admin.site)
        queryset = NutritionPreferenceProfile.objects.all()

        exclusion_request = RequestFactory().get("/admin/", {"structured_exclusion": "dairy"})
        exclusion_filter = NutritionStructuredExclusionFilter(
            exclusion_request,
            exclusion_request.GET.copy(),
            NutritionPreferenceProfile,
            model_admin,
        )
        exclusion_results = exclusion_filter.queryset(exclusion_request, queryset)

        cuisine_request = RequestFactory().get("/admin/", {"cuisine_preference": "persian"})
        cuisine_filter = NutritionCuisinePreferenceFilter(
            cuisine_request,
            cuisine_request.GET.copy(),
            NutritionPreferenceProfile,
            model_admin,
        )
        cuisine_results = cuisine_filter.queryset(cuisine_request, queryset)

        self.assertEqual(list(exclusion_results.values_list("pk", flat=True)), [dairy_profile.pk])
        self.assertEqual(list(cuisine_results.values_list("pk", flat=True)), [cuisine_profile.pk])

    def test_free_text_exclusion_is_warning_only(self):
        make_food("ماست آزمایشی", exclusion_tags=["dairy"])
        self.preferences.dietary_exclusions = "بدون شیر و لبنیات"
        self.preferences.save(update_fields=["dietary_exclusions"])
        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]
        self.assertIn("ماست آزمایشی", names)
        self.assertTrue(any("تفسیر نشده" in warning for warning in guidance["warnings"]))

    def test_incomplete_somatotype_keeps_eight_food_limit(self):
        for index in range(15):
            make_food(f"غذای شماره {index}")
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2025, 5, 1),
            measurement_source="coach",
            protocol_confirmed=False,
        )
        guidance = NutritionGuidanceService.build(self.athlete, somatotype=assessment)
        self.assertEqual(len(guidance["foods"]), 8)
        self.assertFalse(guidance["somatotype"]["complete"])
        self.assertIsNone(guidance["somatotype"]["dominant"])

    def test_complete_somatotype_extends_food_count_but_does_not_adjust_energy_target(self):
        for index in range(15):
            make_food(f"غذای شماره {index}")
        assessment = make_complete_assessment(self.athlete, self.admin, endo=6.0, meso=3.0, ecto=2.0)
        self.preferences.energy_goal = NutritionPreferenceProfile.EnergyGoal.LOSS
        self.preferences.save(update_fields=["energy_goal"])
        guidance = NutritionGuidanceService.build(
            self.athlete, body_composition=BODY, somatotype=assessment
        )
        self.assertEqual(len(guidance["foods"]), 12)
        self.assertEqual(guidance["somatotype"]["dominant"], "endomorphy")
        self.assertEqual(guidance["targets"]["calories_kcal"], 1600)

    def test_somatotype_does_not_increase_calories(self):
        make_food("غذای پایه")
        assessment = make_complete_assessment(self.athlete, self.admin, endo=2.0, meso=3.0, ecto=6.0)
        self.preferences.energy_goal = NutritionPreferenceProfile.EnergyGoal.MAINTAIN
        self.preferences.save(update_fields=["energy_goal"])
        guidance = NutritionGuidanceService.build(
            self.athlete, body_composition=BODY, somatotype=assessment
        )
        self.assertEqual(guidance["somatotype"]["dominant"], "ectomorphy")
        self.assertEqual(guidance["targets"]["calories_kcal"], 2000)

    def test_somatotype_tags_do_not_change_food_amounts(self):
        make_food(
            "غذای اندومورف",
            somatotype_tags=["endomorphy"],
            endomorphy_multiplier=Decimal("0.90"),
            calories_kcal=Decimal("100"),
            protein_g=Decimal("10"),
        )
        make_food("غذای بدون تگ", calories_kcal=Decimal("100"), protein_g=Decimal("10"))
        assessment = make_complete_assessment(self.athlete, self.admin, endo=6.0, meso=3.0, ecto=2.0)
        guidance = NutritionGuidanceService.build(self.athlete, somatotype=assessment)
        by_name = {food["name"]: food for food in guidance["foods"]}
        self.assertEqual(by_name["غذای اندومورف"]["calories_kcal"], 100.0)
        self.assertEqual(by_name["غذای بدون تگ"]["calories_kcal"], 100.0)

    def test_calorie_target_is_not_guessed_without_explicit_energy_goal(self):
        guidance = NutritionGuidanceService.build(self.athlete, body_composition=BODY)
        self.assertIsNone(guidance["targets"]["calories_kcal"])
        self.assertEqual(guidance["targets"]["calories_status"], "not_set")

    def test_vegan_guidance_excludes_unmatched_and_untagged_foods(self):
        make_food("وگان سازگار", dietary_patterns=["vegan"])
        make_food("غذای نامشخص", dietary_patterns=[])
        make_food("غذای حیوانی", dietary_patterns=["omnivore"])
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.VEGAN
        self.preferences.save(update_fields=["dietary_pattern"])

        guidance = NutritionGuidanceService.build(self.athlete)
        self.assertEqual([food["name"] for food in guidance["foods"]], ["وگان سازگار"])

    def test_ketogenic_guidance_requires_explicit_compatibility_and_marks_unknown_net_carbs(self):
        make_food("کتو با داده معلوم", dietary_patterns=["ketogenic"], fiber_g=Decimal("1.0"), sugar_alcohols_g=Decimal("0"), carbs_g=Decimal("5"))
        make_food("کتو با داده ناقص", dietary_patterns=["ketogenic"], fiber_g=Decimal("1.0"), sugar_alcohols_g=None, carbs_g=Decimal("5"))
        make_food("بدون برچسب کتو", dietary_patterns=["omnivore"], fiber_g=Decimal("1.0"), sugar_alcohols_g=Decimal("0"), carbs_g=Decimal("5"))
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.KETOGENIC
        self.preferences.save(update_fields=["dietary_pattern"])

        guidance = NutritionGuidanceService.build(self.athlete)

        # Only explicitly tagged keto foods are eligible; a missing sugar-alcohol
        # value keeps the food visible but leaves its net carbs unknown.
        self.assertEqual(
            [food["name"] for food in guidance["foods"]],
            ["کتو با داده معلوم", "کتو با داده ناقص"],
        )
        by_name = {food["name"]: food for food in guidance["foods"]}
        self.assertEqual(by_name["کتو با داده معلوم"]["net_carbs_g"], 4.0)
        self.assertIsNone(by_name["کتو با داده ناقص"]["sugar_alcohols_g"])
        self.assertIsNone(by_name["کتو با داده ناقص"]["net_carbs_g"])
        # Protein stays a weight/goal-based planning estimate for keto.
        self.assertEqual(guidance["targets"]["protein_min_g"], 105)
        self.assertEqual(guidance["targets"]["protein_max_g"], 150)
        self.assertTrue(any("پروتکل" in warning for warning in guidance["warnings"]))

    def test_ketogenic_guidance_remains_visible_when_coach_plan_is_needed(self):
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.KETOGENIC
        self.preferences.save(update_fields=["dietary_pattern"])

        guidance = NutritionGuidanceService.build(self.athlete)

        self.assertTrue(guidance["available"])

    def test_fasting_preference_is_pending_until_coach_publishes_a_schedule(self):
        preferences = self.preferences
        preferences.fasting_protocol = NutritionPreferenceProfile.FastingProtocol.SIXTEEN_EIGHT
        preferences.save(update_fields=["fasting_protocol"])
        guidance = NutritionGuidanceService.build(self.athlete)

        self.assertTrue(guidance["available"])
        self.assertFalse(guidance["fasting"]["coach_approved"])
        self.assertEqual(guidance["fasting"]["preference_protocol"], preferences.fasting_protocol)
        self.assertTrue(any("هنوز در برنامهٔ مربی" in str(warning) for warning in guidance["warnings"]))
        self.assertEqual(guidance["foods"], [])
        self.assertTrue(any("مربی" in warning for warning in guidance["warnings"]))

    def test_calories_require_explicit_energy_goal_and_matching_analysis_value(self):
        self.preferences.energy_goal = NutritionPreferenceProfile.EnergyGoal.LOSS
        self.preferences.save(update_fields=["energy_goal"])
        guidance = NutritionGuidanceService.build(self.athlete, body_composition={"tdee": 2000})
        self.assertIsNone(guidance["targets"]["calories_kcal"])
        guidance = NutritionGuidanceService.build(self.athlete, body_composition=BODY)
        self.assertEqual(guidance["targets"]["calories_kcal"], BODY["calories_for_loss"])

    def test_manual_plan_foods_are_removed_from_automatic_list(self):
        make_food("تخم‌مرغ ویژه")
        make_food("غذای دیگر")
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "برنامه مربی",
                "items": [
                    {"name": "تخم‌مرغ ویژه", "meal": "breakfast", "calories_kcal": 100, "protein_g": 10},
                ],
            },
            actor=self.admin,
        )
        NutritionPlanService.publish(plan=plan, actor=self.admin)
        guidance = NutritionGuidanceService.build(self.athlete)
        names = [food["name"] for food in guidance["foods"]]
        self.assertNotIn("تخم‌مرغ ویژه", names)
        self.assertIn("غذای دیگر", names)


class NutritionPlanServiceTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.athlete = User.objects.create_user(
            fullname="plan-athlete",
            phone="09125550101",
            password="StrongPass123",
        )
        self.admin = User.objects.create_user(
            fullname="plan-admin",
            phone="09125550102",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )

    def _items(self):
        return [
            {"name": "سینه مرغ", "meal": "lunch", "calories_kcal": 250, "protein_g": 46, "carbs_g": 0, "fat_g": 5},
            {"name": "برنج", "meal": "lunch", "calories_kcal": 215, "protein_g": 5, "carbs_g": 45, "fat_g": 2},
        ]

    def test_auto_macros_scale_per_100_grams_and_manual_values_stay_untouched(self):
        food = make_food(
            "مبنای صد گرم",
            calories_kcal=Decimal("200"),
            protein_g=Decimal("20"),
            carbs_g=Decimal("40"),
            fat_g=Decimal("10"),
            fiber_g=Decimal("4"),
            sugar_alcohols_g=Decimal("2"),
        )
        automatic = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "خودکار", "items": [{
                "food_id": food.pk, "name": food.name, "meal": "lunch", "grams": 50,
                "macros_source": "auto", "calories_kcal": 999, "protein_g": 999,
                "carbs_g": 999, "fat_g": 999, "fiber_g": 999, "sugar_alcohols_g": 999,
            }]},
            actor=self.admin,
        )
        row = automatic.items.get()
        self.assertEqual(row.calories_kcal, Decimal("100.0"))
        self.assertEqual(row.protein_g, Decimal("10.0"))
        self.assertEqual(row.carbs_g, Decimal("20.0"))
        self.assertEqual(row.fiber_g, Decimal("2.0"))
        self.assertEqual(row.sugar_alcohols_g, Decimal("1.00"))

        manual = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "دستی", "items": [{
                "food_id": food.pk, "name": food.name, "meal": "lunch", "grams": 50,
                "macros_source": "manual", "calories_kcal": 77, "protein_g": 8,
                "carbs_g": 6, "fat_g": 5, "fiber_g": 1, "sugar_alcohols_g": 0,
            }]},
            actor=self.admin,
        )
        self.assertEqual(manual.items.get().calories_kcal, Decimal("77.0"))
        self.assertEqual(manual.items.get().protein_g, Decimal("8.0"))

    def test_auto_macros_scale_per_serving_and_skip_unknown_serving_weight(self):
        food = make_food(
            "مبنای واحد مصرف",
            nutrition_basis=NutritionFoodItem.NutritionBasis.PER_SERVING,
            serving_grams=Decimal("30"),
            calories_kcal=Decimal("150"),
            protein_g=Decimal("12"),
            carbs_g=Decimal("15"),
            fat_g=Decimal("6"),
        )
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "واحد مصرف", "items": [{
                "food_id": food.pk, "name": food.name, "meal": "lunch", "grams": 60,
                "macros_source": "auto", "calories_kcal": 9, "protein_g": 2,
                "carbs_g": 3, "fat_g": 1,
            }]},
            actor=self.admin,
        )
        row = plan.items.get()
        self.assertEqual(row.calories_kcal, Decimal("300.0"))
        self.assertEqual(row.protein_g, Decimal("24.0"))

        food.serving_grams = None
        food.save(update_fields=["serving_grams", "updated_at"])
        skipped = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "وزن واحد نامشخص", "items": [{
                "food_id": food.pk, "name": food.name, "meal": "lunch", "grams": 60,
                "macros_source": "auto", "calories_kcal": 81, "protein_g": 7,
                "carbs_g": 4, "fat_g": 2,
            }]},
            actor=self.admin,
        )
        self.assertEqual(skipped.items.get().calories_kcal, Decimal("81.0"))

    def test_auto_macros_reject_negative_grams(self):
        food = make_food("غذای وزن منفی")
        with self.assertRaises(ValidationError):
            NutritionPlanService.save_plan(
                user=self.athlete,
                data={"title": "نامعتبر", "items": [{
                    "food_id": food.pk, "name": food.name, "meal": "lunch", "grams": -1,
                    "macros_source": "auto",
                }]},
                actor=self.admin,
            )

    def test_malformed_item_types_return_validation_errors(self):
        invalid_items = [
            {"name": 7, "meal": "lunch"},
            {"name": "غذا", "meal": "lunch", "food_id": "شناسه"},
            {"name": "غذا", "meal": "lunch", "macros_source": []},
        ]
        for item in invalid_items:
            with self.subTest(item=item), self.assertRaises(ValidationError):
                NutritionPlanService.save_plan(
                    user=self.athlete,
                    data={"title": "ورودی نامعتبر", "items": [item]},
                    actor=self.admin,
                )

    def test_publish_calculates_totals_and_archives_previous(self):
        first = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "اول", "items": self._items()},
            actor=self.admin,
        )
        NutritionPlanService.publish(plan=first, actor=self.admin)
        first.refresh_from_db()
        self.assertEqual(first.total_calories_kcal, Decimal("465.0"))
        self.assertEqual(first.total_protein_g, Decimal("51.0"))

        second = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "دوم", "items": [{"name": "تخم‌مرغ", "meal": "breakfast", "calories_kcal": 155, "protein_g": 12}]},
            actor=self.admin,
        )
        NutritionPlanService.publish(plan=second, actor=self.admin)
        first.refresh_from_db()
        self.assertEqual(first.status, NutritionRecommendationPlan.Status.ARCHIVED)
        self.assertEqual(
            NutritionPlanService.latest_published(self.athlete).pk, second.pk
        )

    def test_internal_note_never_reaches_athlete_guidance(self):
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "برنامه", "internal_note": "محرمانه", "items": self._items()},
            actor=self.admin,
        )
        NutritionPlanService.publish(plan=plan, actor=self.admin)
        guidance = NutritionGuidanceService.build(self.athlete)
        self.assertNotIn("internal_note", guidance["manual_plan"])
        self.assertNotIn("محرمانه", str(guidance["manual_plan"]))

    def test_snapshot_survives_library_edit_and_deactivation(self):
        food = make_food("غذای کتابخانه", calories_kcal=Decimal("120"), protein_g=Decimal("8"))
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "برنامه",
                "items": [{"food_id": food.pk, "name": food.name, "meal": "lunch", "calories_kcal": 120, "protein_g": 8}],
            },
            actor=self.admin,
        )
        NutritionPlanService.publish(plan=plan, actor=self.admin)
        food.name = "نام تغییر کرده"
        food.is_active = False
        food.save(update_fields=["name", "is_active", "updated_at"])
        guidance = NutritionGuidanceService.build(self.athlete)
        self.assertEqual(guidance["manual_plan"]["items"][0]["name"], "غذای کتابخانه")

    def test_plan_requires_at_least_one_valid_item(self):
        with self.assertRaises(ValidationError):
            NutritionPlanService.save_plan(
                user=self.athlete,
                data={"title": "خالی", "items": []},
                actor=self.admin,
            )
        with self.assertRaises(ValidationError):
            NutritionPlanService.save_plan(
                user=self.athlete,
                data={"title": "بدون نام", "items": [{"name": "", "meal": "lunch"}]},
                actor=self.admin,
            )

    def test_keto_protocol_and_net_carbohydrates_are_saved_and_unknown_stays_unknown(self):
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "برنامه کتو",
                "ketogenic_protocol": NutritionRecommendationPlan.KetogenicProtocol.TKD,
                "items": [
                    {"name": "غذای معلوم", "meal": "lunch", "carbs_g": 8, "fiber_g": 2, "sugar_alcohols_g": 1},
                    {"name": "غذای نامعلوم", "meal": "dinner", "carbs_g": 4, "fiber_g": 1},
                ],
            },
            actor=self.admin,
        )
        self.assertEqual(plan.ketogenic_protocol, NutritionRecommendationPlan.KetogenicProtocol.TKD)
        self.assertIsNone(plan.total_net_carbs_g)
        self.assertIsNone(plan.items.order_by("sort_order")[1].sugar_alcohols_g)

        complete = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "برنامه کتو کامل",
                "ketogenic_protocol": NutritionRecommendationPlan.KetogenicProtocol.SKD,
                "items": [
                    {"name": "غذا", "meal": "dinner", "carbs_g": 8, "fiber_g": 2, "sugar_alcohols_g": 1},
                ],
            },
            actor=self.admin,
        )
        self.assertEqual(complete.total_fiber_g, Decimal("2.0"))
        self.assertEqual(complete.total_net_carbs_g, Decimal("5.0"))

    def test_plan_rejects_item_fields_outside_the_supported_contract(self):
        with self.assertRaises(ValidationError):
            NutritionPlanService.save_plan(
                user=self.athlete,
                data={"title": "برنامه", "items": [{"name": "غذا", "meal": "lunch", "dose": 5}]},
                actor=self.admin,
            )

    def test_fasting_plan_requires_coach_window_and_timed_meals_before_publish(self):
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "فست ۱۶:۸",
                "fasting_protocol": NutritionRecommendationPlan.FastingProtocol.SIXTEEN_EIGHT,
                "eating_window_start": "10:00",
                "eating_window_end": "18:00",
                "items": [{"name": "وعده", "meal": "lunch", "meal_time": "09:30"}],
            },
            actor=self.admin,
        )
        with self.assertRaises(ValidationError):
            NutritionPlanService.publish(plan=plan, actor=self.admin)
        plan.refresh_from_db()
        self.assertEqual(plan.status, NutritionRecommendationPlan.Status.DRAFT)

    def test_fasting_schedule_accepts_midnight_wrap_and_publishes_ordered_meals(self):
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "فست ۱۴:۱۰",
                "fasting_protocol": NutritionRecommendationPlan.FastingProtocol.FOURTEEN_TEN,
                "eating_window_start": "20:00",
                "eating_window_end": "06:00",
                "workout_time": "21:00",
                "items": [
                    {"name": "وعده شب", "meal": "dinner", "meal_time": "21:00"},
                    {"name": "وعده صبح", "meal": "breakfast", "meal_time": "05:30"},
                ],
            },
            actor=self.admin,
        )
        plan = NutritionPlanService.publish(plan=plan, actor=self.admin)

        self.assertEqual(plan.status, NutritionRecommendationPlan.Status.PUBLISHED)
        guidance = NutritionGuidanceService.build(self.athlete)
        self.assertTrue(guidance["fasting"]["coach_approved"])
        self.assertEqual(guidance["manual_plan"]["eating_window_start"], "20:00")
        self.assertEqual(guidance["manual_plan"]["items"][1]["meal_time"], "05:30")

    def test_fasting_plan_rejects_wrong_window_duration_and_unordered_meals(self):
        with self.assertRaises(ValidationError):
            NutritionPlanService.save_plan(
                user=self.athlete,
                data={
                    "title": "پنجره نامعتبر",
                    "fasting_protocol": "16:8",
                    "eating_window_start": "10:00",
                    "eating_window_end": "19:00",
                    "items": self._items(),
                },
                actor=self.admin,
            )

        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "ترتیب نامعتبر",
                "fasting_protocol": "16:8",
                "eating_window_start": "10:00",
                "eating_window_end": "18:00",
                "items": [
                    {"name": "دیرتر", "meal": "lunch", "meal_time": "15:00"},
                    {"name": "زودتر", "meal": "breakfast", "meal_time": "11:00"},
                ],
            },
            actor=self.admin,
        )
        with self.assertRaises(ValidationError):
            NutritionPlanService.publish(plan=plan, actor=self.admin)


class NutritionPlanWebTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.admin = User.objects.create_user(
            fullname="web-nutrition-admin",
            phone="09125550201",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.coach = User.objects.create_user(
            fullname="web-nutrition-coach",
            phone="09125550202",
            password="StrongPass123",
            is_coach=True,
        )
        plan = CoachSubscriptionPlan.objects.create(
            name="Nutrition web test plan",
            description="Test access",
            price_toman=10_000,
            duration_months=12,
            includes_auto_nutrition=True,
        )
        now = timezone.now()
        CoachSubscription.objects.create(
            user=self.coach,
            plan=plan,
            source=CoachSubscription.Source.LEGACY_GRACE,
            duration_months=12,
            features_snapshot=plan.feature_snapshot(),
            starts_at=now,
            expires_at=now + timedelta(days=370),
        )
        self.athlete = User.objects.create_user(
            fullname="web-nutrition-athlete",
            phone="09125550203",
            password="StrongPass123",
            coach=self.coach,
        )
        self.other_athlete = User.objects.create_user(
            fullname="web-nutrition-other",
            phone="09125550204",
            password="StrongPass123",
        )

    def test_athlete_preferences_page_renders_new_sections(self):
        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_nutrition_preferences"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "هدف انرژی")
        self.assertContains(response, "پرهیزهای ساختاریافته")
        self.assertContains(response, "پروتکل اجرایی")
        self.assertContains(response, "fasting_protocol")
        self.assertContains(response, "preferred_eating_window_start")
        self.assertContains(response, "مدیترانه‌ای")
        self.assertContains(response, "عضله‌سازی")

    def test_admin_plan_editor_renders(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تنظیمات تولید برنامه")
        self.assertContains(response, "انتشار برای ورزشکار")
        self.assertContains(response, "پروتکل کتوژنیک")
        self.assertContains(response, "item_sugar_alcohols")
        self.assertContains(response, "eating_window_start")
        self.assertContains(response, "item_meal_time")
        self.assertContains(response, "data-food-dialog")
        self.assertContains(response, "data-recalculate-macros")
        self.assertContains(response, "data-items-json")

    def test_profile_page_maps_plant_based_variant_to_stored_value(self):
        self.client.force_login(self.athlete)
        url = reverse("register:profile_nutrition_preferences")
        response = self.client.post(url, {
            "goal": NutritionPreferenceProfile.Goal.PERFORMANCE,
            "dietary_pattern": "plant_based",
            "plant_based_variant": "vegan",
            "meals_per_day": "3",
            "snacks_per_day": "1",
        })
        self.assertRedirects(response, url)
        profile = NutritionPreferenceProfile.objects.get(user=self.athlete)
        self.assertEqual(profile.dietary_pattern, NutritionPreferenceProfile.Pattern.VEGAN)

    def test_profile_page_requires_a_variant_for_plant_based(self):
        self.client.force_login(self.athlete)
        url = reverse("register:profile_nutrition_preferences")
        response = self.client.post(url, {
            "goal": NutritionPreferenceProfile.Goal.GENERAL,
            "dietary_pattern": "plant_based",
        })
        self.assertEqual(response.status_code, 200)
        profile = NutritionPreferenceProfile.objects.get(user=self.athlete)
        self.assertNotEqual(profile.dietary_pattern, NutritionPreferenceProfile.Pattern.VEGAN)

    def test_plan_rows_group_main_meals_and_keep_workouts_between_blocks(self):
        NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "ترتیب وعده‌ها",
                "items": [
                    {"name": "صبحانه یک", "meal": "breakfast"},
                    {"name": "ناهار یک", "meal": "lunch"},
                    {"name": "قبل تمرین", "meal": "pre_workout"},
                    {"name": "ناهار دو", "meal": "lunch"},
                    {"name": "شام یک", "meal": "dinner"},
                    {"name": "بعد تمرین", "meal": "post_workout"},
                    {"name": "شام دو", "meal": "dinner"},
                ],
            },
            actor=self.admin,
        )
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk])
        )
        self.assertEqual(response.status_code, 200)
        meals = [
            value
            for value in re.findall(r'data-meal-key="([^"]*)"', response.content.decode("utf-8"))
            if value
        ]
        self.assertEqual(
            meals,
            ["breakfast", "pre_workout", "lunch", "lunch", "post_workout", "dinner", "dinner"],
        )

    def test_items_json_parser_and_parallel_list_fallback(self):
        encoded = json.dumps([{"name": "جوی دوسر", "meal": "breakfast", "grams": "50"}])
        request = RequestFactory().post("/", {"items_json": encoded})
        self.assertEqual(AdminNutritionPlanView._parse_items(request)[0]["name"], "جوی دوسر")

        request = RequestFactory().post("/", {
            "items_json": "{broken",
            "item_name": ["غذای قدیمی"],
            "item_amount": ["۱۰۰ گرم"],
            "item_meal": ["lunch"],
            "item_calories": ["100"],
        })
        parsed = AdminNutritionPlanView._parse_items(request)
        self.assertEqual(parsed[0]["name"], "غذای قدیمی")
        self.assertEqual(parsed[0]["calories_kcal"], "100")

        request = RequestFactory().post("/", {"items_json": json.dumps([{}] * 2001)})
        with self.assertRaises(ValidationError):
            AdminNutritionPlanView._parse_items(request)

    def test_form_error_keeps_submitted_food_rows_and_safety_acknowledgement(self):
        self.client.force_login(self.admin)
        url = reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk])
        rows = [{
            "name": "ردیف ویرایش‌شده",
            "amount": "۲۵۰ گرم",
            "grams": "250",
            "meal": "lunch",
            "calories_kcal": "412",
            "protein_g": "37",
            "carbs_g": "18",
            "fat_g": "11",
            "fiber_g": "4",
            "sugar_alcohols_g": "0",
            "day_number": 1,
            "macros_source": "manual",
        }]
        response = self.client.post(url, {
            "action": "save", "title": "", "day_number": "1",
            "safety_acknowledged": "on", "items_json": json.dumps(rows, ensure_ascii=False),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["items"][0]["name_snapshot"], "ردیف ویرایش‌شده")
        self.assertTrue(response.context["safety_acknowledged"])
        self.assertContains(response, "ردیف ویرایش‌شده")
        self.assertContains(response, "412")

    def test_service_error_keeps_submitted_rows(self):
        self.client.force_login(self.admin)
        url = reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk])
        rows = [{"name": "ردیف با روز نامعتبر", "meal": "lunch", "day_number": 2, "calories_kcal": "100"}]
        response = self.client.post(url, {
            "action": "save", "title": "برنامه معتبر", "day_number": "1",
            "items_json": json.dumps(rows, ensure_ascii=False),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["items"][0]["name_snapshot"], "ردیف با روز نامعتبر")
        self.assertContains(response, "ردیف با روز نامعتبر")

    def test_successful_save_redirects_to_the_active_day(self):
        self.client.force_login(self.admin)
        url = reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk])
        NutritionPlanService.save_plan(
            user=self.athlete,
            data={"title": "برنامه هفت‌روزه", "source": NutritionRecommendationPlan.Source.AUTOMATIC,
                  "days_count": 7, "items": [{"name": "غذا", "meal": "lunch", "day_number": 3}]},
            actor=self.admin,
        )
        response = self.client.post(url, {
            "action": "save", "title": "برنامه هفت‌روزه", "day_number": "3",
            "item_name": ["غذای جدید"], "item_meal": ["lunch"], "item_day_number": ["3"],
        })
        self.assertRedirects(response, url + f"?user={self.athlete.pk}&day=3")

    def test_legacy_admin_nutrition_plan_route_redirects_to_planner(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_nutrition_plan", args=[self.athlete.pk]))
        self.assertRedirects(
            response,
            reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk]) + f"?user={self.athlete.pk}",
        )

    def test_admin_can_copy_reviewed_vegan_foods_as_draft_starters(self):
        make_food("توفوی وگان", dietary_patterns=["vegan"])
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            dietary_pattern=NutritionPreferenceProfile.Pattern.VEGAN,
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مواد نمونهٔ وگان برای مربی")
        self.assertContains(response, "data-add-vegan-foods")

    def test_mediterranean_plan_editor_uses_reviewed_pattern_foods(self):
        compatible = make_food("غذای مدیترانه‌ای", dietary_patterns=["mediterranean"])
        make_food("غذای فقط با تگ cuisine", dietary_patterns=["omnivore"], cuisine_tags=["mediterranean"])
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            dietary_pattern=NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["mediterranean_example_foods"], [compatible])
        self.assertContains(response, "مواد نمونهٔ مدیترانه‌ای برای مربی")
        self.assertContains(response, "data-add-mediterranean-foods")

    def test_analysis_labels_mediterranean_source_content_as_unreviewed(self):
        make_food("عدس مدیترانه‌ای", dietary_patterns=["mediterranean"])
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            dietary_pattern=NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
        )
        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_analysis"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "محتوای ارائه‌شده از سوی کاربر؛ بازبینی علمی‌نشده")
        self.assertContains(response, "data-mediterranean-guidance")

    def test_selected_energy_goal_is_used_for_smart_goal(self):
        self.athlete.weight_kg = Decimal("75")
        self.athlete.save(update_fields=["weight_kg"])
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            energy_goal=NutritionPreferenceProfile.EnergyGoal.LOSS,
        )
        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_analysis"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["analysis_smart_goal"]["goal_type"], "loss")
        self.assertIn("انتخاب‌شده", response.context["analysis_smart_goal"]["goal_basis_label"])

    def test_keto_analysis_shows_coach_protocol_and_known_net_carbs_without_macro_targets(self):
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            dietary_pattern=NutritionPreferenceProfile.Pattern.KETOGENIC,
        )
        food = make_food(
            "غذای کتو",
            dietary_patterns=["ketogenic"],
            carbs_g=Decimal("5"),
            fiber_g=Decimal("1"),
            sugar_alcohols_g=Decimal("0"),
        )
        plan = NutritionPlanService.save_plan(
            user=self.athlete,
            data={
                "title": "برنامه تمرینی کتو",
                "ketogenic_protocol": NutritionRecommendationPlan.KetogenicProtocol.TKD,
                "items": [{
                    "food_id": food.pk,
                    "name": food.name,
                    "amount": "۱۰۰ گرم",
                    "meal": "lunch",
                    "carbs_g": 5,
                    "fiber_g": 1,
                    "sugar_alcohols_g": 0,
                }],
            },
            actor=self.coach,
        )
        NutritionPlanService.publish(plan=plan, actor=self.coach)

        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_analysis"))

        self.assertEqual(response.status_code, 200)
        guidance = response.context["nutrition_guidance"]
        self.assertEqual(guidance["pattern"], NutritionPreferenceProfile.Pattern.KETOGENIC)
        self.assertTrue(guidance["available"])
        self.assertIsNone(guidance["targets"]["protein_min_g"])
        self.assertEqual(guidance["manual_plan"]["ketogenic_protocol"], "tkd")
        self.assertEqual(guidance["manual_plan"]["totals"]["net_carbs_g"], 4.0)
        self.assertContains(response, "پروتکل این برنامه")
        self.assertContains(response, "کربوهیدرات خالص روزانهٔ برنامه")

    def test_plan_picker_shows_only_reviewed_foods_compatible_with_vegan_profile(self):
        vegan = make_food("توفوی وگان", dietary_patterns=["vegan"])
        make_food("غذای بدون تگ", dietary_patterns=[])
        make_food("غذای غیرفعال", is_active=False, dietary_patterns=["vegan"])
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            dietary_pattern=NutritionPreferenceProfile.Pattern.VEGAN,
        )
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([food.pk for food in response.context["library_foods"]], [vegan.pk])

    def test_coach_plan_editor_is_scoped(self):
        self.client.force_login(self.coach)
        response = self.client.get(reverse("register:coach_nutrition_planner_user", args=[self.athlete.pk]))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("register:coach_nutrition_planner_user", args=[self.other_athlete.pk]))
        self.assertEqual(response.status_code, 404)

    def test_admin_saves_and_publishes_plan_from_editor(self):
        self.client.force_login(self.admin)
        url = reverse("register:admin_nutrition_planner_user", args=[self.athlete.pk])
        payload = {
            "action": "save",
            "title": "برنامه وب",
            "ketogenic_protocol": "tkd",
            "athlete_note": "یادداشت ورزشکار",
            "internal_note": "یادداشت داخلی",
            "valid_from": "",
            "valid_to": "",
            "item_name": ["مرغ", "برنج"],
            "item_amount": ["۱۵۰ گرم", "۱ لیوان"],
            "item_meal": ["lunch", "lunch"],
            "item_calories": ["250", "215"],
            "item_protein": ["46", "5"],
            "item_carbs": ["0", "45"],
            "item_fiber": ["0", "1"],
            "item_sugar_alcohols": ["0", "0"],
            "item_fat": ["5", "2"],
            "item_note": ["", ""],
            "item_food_id": ["", ""],
        }
        response = self.client.post(url, payload)
        self.assertRedirects(response, url + f"?user={self.athlete.pk}&day=1")
        plan = NutritionRecommendationPlan.objects.get(
            user=self.athlete, status=NutritionRecommendationPlan.Status.DRAFT
        )
        self.assertEqual(plan.total_calories_kcal, Decimal("465.0"))
        self.assertEqual(plan.ketogenic_protocol, NutritionRecommendationPlan.KetogenicProtocol.TKD)
        self.assertEqual(plan.total_net_carbs_g, Decimal("44.0"))

        payload["action"] = "publish"
        response = self.client.post(url, payload)
        self.assertRedirects(response, url + f"?user={self.athlete.pk}&day=1")
        plan.refresh_from_db()
        self.assertEqual(plan.status, NutritionRecommendationPlan.Status.PUBLISHED)
        self.assertEqual(plan.total_net_carbs_g, Decimal("44.0"))

        response = self.client.post(url, {"action": "archive"})
        self.assertRedirects(response, url + f"?user={self.athlete.pk}")
        plan.refresh_from_db()
        self.assertEqual(plan.status, NutritionRecommendationPlan.Status.ARCHIVED)
