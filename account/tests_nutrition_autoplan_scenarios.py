from __future__ import annotations

from datetime import time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from account.domain.nutrition_meal_schedule import meal_names_for_counts, training_snack_index
from account.models import (
    NutritionFoodItem,
    NutritionPreferenceProfile,
    NutritionRecommendationPlan,
    User,
    UserHealthRecord,
)
from account.services.nutrition_autoplan_service import NutritionAutoPlanService
from account.services.nutrition_guidance_service import NutritionGuidanceService
from account.services.nutrition_plan_service import NutritionPlanService


class NutritionAutoPlanScenarioTests(TestCase):
    """Exercise fifty user-facing combinations through the real plan builder."""

    PASSWORD = "StrongPass123"
    PATTERNS = ["omnivore", "vegetarian", "vegan", "pescatarian", "fasting", "ketogenic", "mediterranean"]

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            fullname="autoplan-scenario-admin",
            phone="09125558881",
            password=cls.PASSWORD,
            is_admin=True,
            is_superuser=True,
        )
        cls.athlete = User.objects.create_user(
            fullname="autoplan-scenario-athlete",
            phone="09125558882",
            password=cls.PASSWORD,
            age=30,
            gender=User.GenderChoices.FEMALE,
            weight_kg=Decimal("70"),
            height_cm=Decimal("165"),
            activity_level=User.ActivityLevelChoices.MODERATE_ACTIVE,
        )

    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.profile = NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.GENERAL,
            dietary_pattern=NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
        )
        self.foods = self._make_foods()

    def _make_foods(self):
        patterns = ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean"]
        specs = [
            ("protein", "توفو برنامه‌ریز", "protein_main", 145, 17, 3, 8, 100, patterns, ["soy"]),
            ("protein", "عدس برنامه‌ریز", "protein_main", 116, 9, 20, 0.4, 100, ["omnivore", "vegetarian", "vegan", "mediterranean", "high_protein"], ["legumes"]),
            ("protein", "مرغ برنامه‌ریز", "protein_main", 165, 31, 0, 3.6, 100, ["omnivore", "ketogenic", "mediterranean", "high_protein"], []),
            ("protein", "ماهی برنامه‌ریز", "protein_main", 208, 20, 0, 13, 100, ["omnivore", "pescatarian", "ketogenic", "mediterranean", "high_protein"], []),
            ("protein", "تخم‌مرغ برنامه‌ریز", "protein_main", 155, 13, 1.1, 11, 100, ["omnivore", "vegetarian", "ketogenic", "mediterranean", "high_protein"], []),
            ("carbohydrate", "برنج برنامه‌ریز", "carb_main", 130, 2.7, 28, 0.3, 100, patterns, []),
            ("carbohydrate", "جو برنامه‌ریز", "carb_main", 150, 5, 27, 2.5, 100, ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"], ["gluten"]),
            ("vegetable", "سبزی برنامه‌ریز", "vegetable", 25, 2, 4.5, 0.2, 100, patterns, []),
            ("vegetable", "سالاد برنامه‌ریز", "vegetable", 30, 2, 5, 0.3, 100, patterns, []),
            ("fat", "روغن برنامه‌ریز", "fat", 884, 0, 0, 100, 10, patterns, []),
            ("fat", "آووکادو برنامه‌ریز", "fat", 160, 2, 9, 15, 50, patterns, []),
            ("snack", "توت برنامه‌ریز", "snack", 57, 0.7, 14, 0.3, 100, patterns, []),
            ("dairy", "ماست برنامه‌ریز", "dairy", 59, 10, 3.6, 0.4, 100, ["omnivore", "vegetarian", "pescatarian", "ketogenic", "mediterranean"], ["dairy"]),
            ("fruit", "موز برنامه‌ریز", "fruit", 89, 1.1, 23, 0.3, 100, patterns, []),
        ]
        foods = {}
        for category, name, role, kcal, protein, carbs, fat, serving, compatible, exclusions in specs:
            foods[name] = NutritionFoodItem.objects.create(
                name=name,
                category=category,
                plan_role=role,
                cost_tier=NutritionFoodItem.CostTier.LOW,
                auto_plan_status=NutritionFoodItem.AutoPlanStatus.APPROVED,
                nutrition_basis=NutritionFoodItem.NutritionBasis.PER_100_G,
                serving_description="واحد آزمایشی",
                serving_grams=Decimal(str(serving)),
                calories_kcal=Decimal(str(kcal)),
                protein_g=Decimal(str(protein)),
                carbs_g=Decimal(str(carbs)),
                fat_g=Decimal(str(fat)),
                fiber_g=Decimal("2") if role == "vegetable" else Decimal("0"),
                sugar_alcohols_g=None,
                dietary_patterns=compatible,
                exclusion_tags=exclusions,
                is_active=True,
                is_reviewed=True,
                evidence_sources="synthetic test fixture",
            )
        return foods

    def _reset_athlete_and_preferences(self):
        User.objects.filter(pk=self.athlete.pk).update(
            age=30,
            gender=User.GenderChoices.FEMALE,
            weight_kg=Decimal("70"),
            height_cm=Decimal("165"),
            activity_level=User.ActivityLevelChoices.MODERATE_ACTIVE,
        )
        self.athlete.refresh_from_db()
        if self.profile is None or not NutritionPreferenceProfile.objects.filter(user=self.athlete).exists():
            self.profile = NutritionPreferenceProfile.objects.create(user=self.athlete)
        else:
            self.profile = NutritionPreferenceProfile.objects.get(user=self.athlete)
        self.profile.goal = NutritionPreferenceProfile.Goal.GENERAL
        self.profile.dietary_pattern = NutritionPreferenceProfile.Pattern.NO_PREFERENCE
        self.profile.energy_goal = ""
        self.profile.meals_per_day = 3
        self.profile.snacks_per_day = 1
        self.profile.training_time = ""
        self.profile.fasting_protocol = ""
        self.profile.ketogenic_protocol = ""
        self.profile.budget_level = ""
        self.profile.dietary_exclusions = ""
        self.profile.structured_exclusions = []
        self.profile.save()
        self.profile.preferred_foods.clear()
        self.profile.disliked_food_items.clear()

    def _assert_generated_plan(self, plan, settings, *, disliked_ids=()):
        self.assertEqual(plan.days_count, int(settings["days_count"]))
        self.assertEqual(
            set(plan.items.values_list("day_number", flat=True).distinct()),
            set(range(1, plan.days_count + 1)),
        )
        self.assertFalse(plan.items.filter(grams__isnull=True).exists())
        self.assertFalse(plan.items.filter(grams__lte=0).exists())
        if disliked_ids:
            self.assertFalse(plan.items.filter(food_id__in=disliked_ids).exists())
        targets = plan.targets_snapshot
        self.assertEqual(targets["allocation_policy"]["version"], 3)
        self.assertLessEqual(targets["calories_kcal"], targets["tdee_kcal"])
        self.assertLessEqual(targets["protein_g"], targets["weight_kg"] * 3.3)
        expected_events = len(meal_names_for_counts(
            int(settings.get("meals_per_day", 3)),
            int(settings.get("snacks_per_day", 1)),
            settings.get("training_time", "none"),
        ))
        for day in range(1, plan.days_count + 1):
            day_items = list(plan.items.filter(day_number=day).select_related("food"))
            self.assertEqual(len({item.meal for item in day_items}), expected_events)
            calories = sum(float(item.calories_kcal) for item in day_items)
            protein = sum(float(item.protein_g) for item in day_items)
            self.assertLessEqual(calories, targets["calories_kcal"] + 0.1)
            self.assertGreaterEqual(calories, targets["calories_kcal"] * 0.95)
            self.assertGreaterEqual(protein + 0.1, targets["protein_g"])
            self.assertLessEqual(protein, targets["weight_kg"] * 3.3 + 0.1)
            main_events = {}
            snack_events = {}
            for item in day_items:
                collection = snack_events if NutritionAutoPlanService._is_snack_meal(item.meal) else main_events
                collection[item.meal] = collection.get(item.meal, 0) + float(item.calories_kcal)
            if snack_events:
                main_average = sum(main_events.values()) / len(main_events)
                for snack_calories in snack_events.values():
                    ratio = snack_calories / main_average
                    self.assertGreaterEqual(ratio, 0.15 - 0.001)
                    self.assertLessEqual(ratio, 0.30 + 0.001)

    def _generate(self, settings):
        return NutritionAutoPlanService.generate(user=self.athlete, settings=settings, actor=self.admin)

    def test_140_meal_count_and_training_period_combinations(self):
        periods = ("morning", "noon", "afternoon", "evening", "night", "variable", "none")
        checked = 0
        for main_count in range(2, 7):
            for snack_count in range(4):
                for training_time in periods:
                    names = meal_names_for_counts(main_count, snack_count, training_time)
                    self.assertEqual(len(names), len(set(names)))
                    self.assertEqual(names[:main_count], ["breakfast", "lunch", "dinner", "meal_4", "meal_5", "meal_6"][:main_count])
                    split_index = training_snack_index(training_time)
                    has_pair = split_index is not None and snack_count >= split_index
                    self.assertEqual("pre_workout" in names, has_pair)
                    self.assertEqual("post_workout" in names, has_pair)
                    effective_snacks = sum(NutritionAutoPlanService._is_snack_meal(name) for name in names)
                    self.assertEqual(effective_snacks, snack_count + int(has_pair))
                    checked += 1
        self.assertEqual(checked, 140)

    def test_training_period_places_pre_post_and_downstream_meal(self):
        anchors = {
            "morning": (9, "lunch"),
            "noon": (12, "lunch"),
            "afternoon": (16, "dinner"),
            "evening": (19, "dinner"),
            "night": (21, "dinner"),
        }
        for training_time, (anchor_hour, downstream_meal) in anchors.items():
            with self.subTest(training_time=training_time):
                self._reset_athlete_and_preferences()
                plan = self._generate({
                    "days_count": 7,
                    "dietary_pattern": "none",
                    "energy_goal": "maintain",
                    "calorie_adjustment": "none",
                    "meals_per_day": 3,
                    "snacks_per_day": 3,
                    "training_time": training_time,
                    "workout_time": "03:00",  # Exact time is ignored by automatic generation.
                })
                names = set(plan.items.values_list("meal", flat=True))
                self.assertTrue({"pre_workout", "post_workout", downstream_meal}.issubset(names))
                self.assertIsNone(plan.workout_time)
                day_items = list(plan.items.filter(day_number=1))
                first_times = {}
                for item in day_items:
                    first_times.setdefault(item.meal, item.meal_time)
                self.assertEqual(first_times["pre_workout"].hour * 60 + first_times["pre_workout"].minute, anchor_hour * 60 - 90)
                self.assertEqual(first_times["post_workout"].hour * 60 + first_times["post_workout"].minute, anchor_hour * 60 + 90)
                self.assertGreaterEqual(
                    first_times[downstream_meal].hour * 60 + first_times[downstream_meal].minute,
                    first_times["post_workout"].hour * 60 + first_times["post_workout"].minute + 30,
                )

    def test_training_split_warns_when_selected_snack_is_missing_and_skips_variable_time(self):
        for training_time, snacks, expected_warning in (
            ("morning", 0, "میان‌وعدهٔ شمارهٔ ۱"),
            ("afternoon", 1, "میان‌وعدهٔ شمارهٔ ۲"),
            ("night", 2, "میان‌وعدهٔ شمارهٔ ۳"),
            ("variable", 3, "زمان تمرین متغیر"),
        ):
            with self.subTest(training_time=training_time, snacks=snacks):
                self._reset_athlete_and_preferences()
                plan = self._generate({
                    "days_count": 7,
                    "dietary_pattern": "none",
                    "energy_goal": "maintain",
                    "calorie_adjustment": "none",
                    "meals_per_day": 3,
                    "snacks_per_day": snacks,
                    "training_time": training_time,
                })
                self.assertNotIn("pre_workout", plan.items.values_list("meal", flat=True))
                self.assertNotIn("post_workout", plan.items.values_list("meal", flat=True))
                warning_text = " ".join(plan.generation_warnings)
                expected_text = "زمان تمرین متغیر" if training_time == "variable" else "میان‌وعدهٔ شمارهٔ"
                self.assertIn(expected_text, warning_text)

    def test_fasting_training_split_counts_both_events_and_keeps_them_in_window(self):
        settings = {
            "days_count": 7,
            "dietary_pattern": "fasting",
            "fasting_base_pattern": "omnivore",
            "fasting_protocol": "16:8",
            "eating_window_start": "08:00",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 2,
            "snacks_per_day": 1,
            "training_time": "morning",
        }
        plan = self._generate(settings)
        policy = plan.targets_snapshot["allocation_policy"]
        self.assertEqual(policy["effective_eating_events_per_day"], 4)
        for day in range(1, 8):
            day_items = list(plan.items.filter(day_number=day))
            by_meal = {item.meal: item.meal_time for item in day_items}
            self.assertIn("pre_workout", by_meal)
            self.assertIn("post_workout", by_meal)
            self.assertLess(by_meal["pre_workout"], by_meal["post_workout"])
            self.assertTrue(all(time(8) <= item.meal_time <= time(16) for item in day_items))

        with self.assertRaises(ValidationError):
            self._generate({**settings, "fasting_protocol": "18:6", "snacks_per_day": 2})

    def test_version_two_automatic_allocation_still_validates(self):
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "none",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 3,
            "snacks_per_day": 1,
            "training_time": "none",
        })
        targets = dict(plan.targets_snapshot)
        policy = dict(targets["allocation_policy"])
        policy["version"] = 2
        for key in (
            "effective_snack_events_per_day",
            "effective_eating_events_per_day",
            "training_time",
            "expected_meals",
        ):
            policy.pop(key, None)
        targets["allocation_policy"] = policy
        plan.targets_snapshot = targets
        plan.save(update_fields=["targets_snapshot"])
        NutritionPlanService._validate_automatic_allocation(plan)

    def test_fifty_generation_and_failure_scenarios(self):
        scenarios = []

        # 14 dietary-pattern and energy-direction combinations.
        for pattern in self.PATTERNS:
            for direction, adjustment in (("loss", "minus_500"), ("gain", "plus_500")):
                settings = {"dietary_pattern": pattern, "energy_goal": direction, "calorie_adjustment": adjustment}
                if pattern == "fasting":
                    settings.update({"fasting_protocol": "16:8", "fasting_base_pattern": "omnivore", "meals_per_day": 2, "snacks_per_day": 1})
                elif pattern == "ketogenic":
                    settings["ketogenic_protocol"] = "skd"
                scenarios.append((f"pattern_{pattern}_{direction}", settings, "generate"))

        # 5 protocol and ketogenic inventory combinations.
        scenarios.extend([
            ("keto_skd", {"dietary_pattern": "ketogenic", "ketogenic_protocol": "skd"}, "generate"),
            ("keto_tkd_workout", {"dietary_pattern": "ketogenic", "ketogenic_protocol": "tkd", "workout_time": "16:30"}, "generate"),
            ("keto_tkd_without_workout", {"dietary_pattern": "ketogenic", "ketogenic_protocol": "tkd"}, "generate"),
            ("keto_ckd_fourteen_days", {"dietary_pattern": "ketogenic", "ketogenic_protocol": "ckd", "days_count": 14}, "generate"),
            ("keto_missing_protein_inventory", {"dietary_pattern": "ketogenic", "ketogenic_protocol": "skd", "disliked_food_ids": [food.pk for food in self.foods.values() if food.plan_role == NutritionFoodItem.PlanRole.PROTEIN]}, "invalid"),
        ])

        # 6 fasting windows and training edge cases.
        scenarios.extend([
            ("fasting_14_10", {"dietary_pattern": "fasting", "fasting_protocol": "14:10", "fasting_base_pattern": "omnivore", "meals_per_day": 3, "snacks_per_day": 1, "eating_window_start": "08:00"}, "generate"),
            ("fasting_16_8", {"dietary_pattern": "fasting", "fasting_protocol": "16:8", "fasting_base_pattern": "omnivore", "meals_per_day": 2, "snacks_per_day": 1, "eating_window_start": "08:00"}, "generate"),
            ("fasting_18_6", {"dietary_pattern": "fasting", "fasting_protocol": "18:6", "fasting_base_pattern": "omnivore", "meals_per_day": 2, "snacks_per_day": 1, "eating_window_start": "08:00"}, "generate"),
            ("fasting_overnight_window", {"dietary_pattern": "fasting", "fasting_protocol": "16:8", "fasting_base_pattern": "omnivore", "meals_per_day": 2, "snacks_per_day": 1, "eating_window_start": "20:00"}, "generate"),
            ("fasting_workout_outside_window", {"dietary_pattern": "fasting", "fasting_protocol": "16:8", "fasting_base_pattern": "omnivore", "meals_per_day": 2, "snacks_per_day": 1, "training_time": "morning", "eating_window_start": "08:00"}, "generate"),
            ("fasting_too_many_events", {"dietary_pattern": "fasting", "fasting_protocol": "18:6", "fasting_base_pattern": "omnivore", "meals_per_day": 6, "snacks_per_day": 0}, "invalid"),
        ])

        # All seven calorie-adjustment choices, including explicit safety acknowledgement.
        for adjustment in ("none", "minus_500", "minus_1000", "minus_20", "plus_500", "plus_1000", "plus_20"):
            goal = "loss" if adjustment.startswith("minus") else "gain" if adjustment.startswith("plus") else "maintain"
            scenarios.append((f"calorie_{adjustment}", {"calorie_adjustment": adjustment, "energy_goal": goal}, "generate"))

        # 6 incomplete-profile and preference-fallback cases.
        scenarios.extend([
            ("missing_weight", {"_missing_field": "weight_kg"}, "missing_profile"),
            ("missing_height", {"_missing_field": "height_cm"}, "missing_profile"),
            ("missing_age", {"_missing_field": "age"}, "missing_profile"),
            ("missing_gender", {"_missing_field": "gender"}, "missing_profile"),
            ("no_preference_profile", {"_remove_preferences": True}, "generate"),
            ("body_fat_not_recorded", {"_no_body_fat": True}, "generate"),
        ])

        # 5 preferences, exclusions and budget cases.
        scenarios.extend([
            ("all_proteins_disliked", {"disliked_food_ids": [food.pk for food in self.foods.values() if food.plan_role == NutritionFoodItem.PlanRole.PROTEIN]}, "invalid"),
            ("dairy_and_gluten_excluded", {"dietary_pattern": "omnivore", "structured_exclusions": ["dairy", "gluten"]}, "generate"),
            ("preferred_protein_used", {"dietary_pattern": "omnivore", "preferred_food_ids": [self.foods["مرغ برنامه‌ریز"].pk]}, "preferred"),
            ("vegan_with_soy_exclusion", {"dietary_pattern": "vegan", "structured_exclusions": ["soy"]}, "generate"),
            ("low_budget", {"dietary_pattern": "omnivore", "budget_level": "low"}, "generate"),
        ])

        # 4 meal-structure and workout scheduling cases.
        scenarios.extend([
            ("two_meals_no_snacks", {"meals_per_day": 2, "snacks_per_day": 0}, "generate"),
            ("six_meals_three_snacks", {"meals_per_day": 6, "snacks_per_day": 3}, "generate"),
            ("no_training_day", {"training_time": "none"}, "generate"),
            ("variable_training_time", {"training_time": "variable"}, "generate"),
        ])

        # 3 plan-length and food-variety cases.
        scenarios.extend([
            ("seven_day_variety", {"days_count": 7}, "generate"),
            ("fourteen_day_variety", {"days_count": 14}, "generate"),
            ("twenty_one_day_variety", {"days_count": 21}, "generate"),
        ])

        self.assertEqual(len(scenarios), 50)
        for name, overrides, expectation in scenarios:
            with self.subTest(scenario=name):
                self._reset_athlete_and_preferences()
                settings = {
                    "days_count": 7,
                    "dietary_pattern": "none",
                    "energy_goal": "maintain",
                    "calorie_adjustment": "none",
                    "meals_per_day": 3,
                    "snacks_per_day": 1,
                    **overrides,
                }
                missing_field = settings.pop("_missing_field", None)
                if missing_field:
                    setattr(self.athlete, missing_field, None)
                    self.athlete.save(update_fields=[missing_field])
                    with self.assertRaises(ValidationError):
                        NutritionAutoPlanService.resolve_targets(self.athlete, settings)
                    continue
                if settings.pop("_no_body_fat", False):
                    self.assertIsNone(NutritionAutoPlanService.resolve_targets(self.athlete, settings)["body_fat_percent"])
                if settings.pop("_remove_preferences", False):
                    self.profile.delete()
                    self.profile = None
                elif self.profile is not None:
                    self.profile.structured_exclusions = settings.pop("structured_exclusions", [])
                    self.profile.budget_level = settings.get("budget_level", "")
                    self.profile.save()
                preferred_ids = settings.pop("preferred_food_ids", [])
                if preferred_ids:
                    settings["preferred_food_ids"] = preferred_ids
                disliked_ids = settings.get("disliked_food_ids", [])
                if expectation == "invalid":
                    with self.assertRaises(ValidationError):
                        self._generate(settings)
                    continue

                plan = self._generate(settings)
                self._assert_generated_plan(plan, settings, disliked_ids=disliked_ids)
                if expectation == "preferred":
                    self.assertTrue(plan.items.filter(food_id__in=preferred_ids).exists())
                if name == "dairy_and_gluten_excluded":
                    forbidden = {"dairy", "gluten"}
                    self.assertFalse(any(forbidden.intersection(item.food.exclusion_tags or []) for item in plan.items.select_related("food")))
                if name == "vegan_with_soy_exclusion":
                    self.assertFalse(any("soy" in (item.food.exclusion_tags or []) for item in plan.items.select_related("food")))
                if name == "fasting_workout_outside_window":
                    self.assertTrue(any("تمرین" in warning and "فستینگ" in warning for warning in plan.generation_warnings))
                if name == "calorie_minus_1000":
                    self.assertTrue(plan.targets_snapshot["calorie_acknowledgement_required"])
                    with self.assertRaises(ValidationError):
                        NutritionPlanService.publish(plan=plan, actor=self.admin)
                    plan.safety_acknowledged_by = self.admin
                    plan.safety_acknowledged_at = timezone.now()
                    plan.save(update_fields=["safety_acknowledged_by", "safety_acknowledged_at"])
                    NutritionPlanService.publish(plan=plan, actor=self.admin)

    def test_high_protein_pattern_uses_high_protein_target_and_roles(self):
        self._reset_athlete_and_preferences()
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "high_protein",
            "energy_goal": "loss",
            "calorie_adjustment": "minus_500",
            "meals_per_day": 3,
            "snacks_per_day": 1,
        })
        self._assert_generated_plan(plan, {
            "days_count": 7, "meals_per_day": 3, "snacks_per_day": 1, "training_time": "none",
        })
        targets = plan.targets_snapshot
        self.assertEqual(targets["protein_basis"], "high_protein_pattern")
        self.assertGreaterEqual(targets["protein_rate_g_per_kg"], 2.2)
        self.assertTrue(any("کلیوی" in warning for warning in plan.generation_warnings))
        for day in range(1, 8):
            meals = set(plan.items.filter(day_number=day).values_list("meal", flat=True))
            self.assertTrue({"breakfast", "lunch", "dinner"}.issubset(meals))

    def test_paleo_pattern_excludes_dairy_legumes_and_grains(self):
        self._reset_athlete_and_preferences()
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "paleo",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 3,
            "snacks_per_day": 1,
        })
        self._assert_generated_plan(plan, {
            "days_count": 7, "meals_per_day": 3, "snacks_per_day": 1, "training_time": "none",
        })
        forbidden = {"dairy", "grains", "legumes", "soy", "added_sugar"}
        for item in plan.items.select_related("food"):
            self.assertFalse(forbidden.intersection(item.food.exclusion_tags or []))
            self.assertNotIn(item.food.category, {
                NutritionFoodItem.Category.DAIRY,
                NutritionFoodItem.Category.LEGUME,
            })
        self.assertTrue(any("پالئو" in warning for warning in plan.generation_warnings))

    def test_plant_based_pattern_requires_a_variant_and_accepts_vegan(self):
        self._reset_athlete_and_preferences()
        with self.assertRaises(ValidationError):
            self._generate({
                "days_count": 7,
                "dietary_pattern": "plant_based",
                "energy_goal": "maintain",
                "calorie_adjustment": "none",
                "meals_per_day": 3,
                "snacks_per_day": 1,
            })
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "plant_based",
            "plant_based_variant": "vegan",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 3,
            "snacks_per_day": 1,
        })
        self._assert_generated_plan(plan, {
            "days_count": 7, "meals_per_day": 3, "snacks_per_day": 1, "training_time": "none",
        })
        self.assertEqual(plan.targets_snapshot["dietary_pattern"], "vegan")
        for item in plan.items.select_related("food"):
            self.assertIn("vegan", item.food.dietary_patterns or [])

    def test_fasting_filter_drops_high_carb_low_fiber_snacks(self):
        self._reset_athlete_and_preferences()
        sugary_snack = NutritionFoodItem.objects.create(
            name="نوشابه شیرین فستینگ",
            category=NutritionFoodItem.Category.BEVERAGE,
            plan_role=NutritionFoodItem.PlanRole.SNACK,
            cost_tier=NutritionFoodItem.CostTier.LOW,
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.APPROVED,
            nutrition_basis=NutritionFoodItem.NutritionBasis.PER_100_G,
            serving_description="قوطی",
            serving_grams=Decimal("100"),
            calories_kcal=Decimal("150"),
            protein_g=Decimal("0"),
            carbs_g=Decimal("40"),
            fat_g=Decimal("0"),
            fiber_g=Decimal("0"),
            dietary_patterns=["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"],
            exclusion_tags=["added_sugar"],
            is_active=True,
            is_reviewed=True,
            evidence_sources="synthetic test fixture",
        )
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "fasting",
            "fasting_protocol": "16:8",
            "fasting_base_pattern": "omnivore",
            "eating_window_start": "08:00",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 2,
            "snacks_per_day": 1,
        })
        self.assertFalse(plan.items.filter(food_id=sugary_snack.pk).exists())
        self.assertTrue(any("فستینگ" in warning for warning in plan.generation_warnings))

    def test_preflight_reports_missing_roles_for_a_pattern(self):
        self._reset_athlete_and_preferences()
        with self.assertRaises(ValidationError) as error:
            self._generate({
                "days_count": 7,
                "dietary_pattern": "high_protein",
                "energy_goal": "maintain",
                "calorie_adjustment": "none",
                "meals_per_day": 3,
                "snacks_per_day": 1,
                "disliked_food_ids": [
                    food.pk for food in self.foods.values()
                    if food.plan_role == NutritionFoodItem.PlanRole.FAT
                ],
            })
        self.assertIn("کتابخانه", " ".join(error.exception.messages))

    def test_publication_rechecks_automatic_plan_after_manual_calorie_edit(self):
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "omnivore",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 3,
            "snacks_per_day": 1,
        })
        row = plan.items.filter(day_number=1, meal="lunch").first()
        row.calories_kcal = Decimal(str(plan.targets_snapshot["calories_kcal"] + 1))
        row.save(update_fields=["calories_kcal"])
        with self.assertRaises(ValidationError):
            NutritionPlanService.publish(plan=plan, actor=self.admin)

    def test_each_snack_is_validated_individually_not_only_by_average(self):
        rows = []
        meal_calories = {"breakfast": 600, "lunch": 600, "dinner": 900, "snack": 100, "snack_2": 300}
        for meal, calories in meal_calories.items():
            rows.append({
                "meal": meal,
                "calories_kcal": Decimal(str(calories)),
                "protein_g": Decimal("25"),
                "carbs_g": Decimal("20"),
                "fat_g": Decimal("10"),
                "fiber_g": Decimal("2"),
            })
        targets = {"calories_kcal": 2600, "protein_g": 100, "weight_kg": 70}
        with self.assertRaises(ValidationError) as error:
            NutritionAutoPlanService._validate_generated_day(
                rows,
                targets=targets,
                allocations={meal: 1 for meal in meal_calories},
                day_number=1,
            )
        self.assertIn("نسبت هر میان‌وعده", " ".join(error.exception.messages))

    def test_publish_rechecks_each_snack_even_when_the_snack_average_passes(self):
        plan = self._generate({
            "days_count": 7,
            "dietary_pattern": "omnivore",
            "energy_goal": "maintain",
            "calorie_adjustment": "none",
            "meals_per_day": 3,
            "snacks_per_day": 2,
        })
        main_events = ("breakfast", "lunch", "dinner")
        main_totals = {
            meal: sum(float(value) for value in plan.items.filter(day_number=1, meal=meal).values_list("calories_kcal", flat=True))
            for meal in main_events
        }
        main_average = sum(main_totals.values()) / len(main_totals)
        for meal, ratio in (("snack", 0.14), ("snack_2", 0.31)):
            meal_rows = list(plan.items.filter(day_number=1, meal=meal).order_by("pk"))
            self.assertTrue(meal_rows)
            for row in meal_rows[1:]:
                row.calories_kcal = Decimal("0")
                row.save(update_fields=["calories_kcal"])
            meal_rows[0].calories_kcal = Decimal(str(round(main_average * ratio, 1)))
            meal_rows[0].save(update_fields=["calories_kcal"])
        daily_calories = sum(float(value) for value in plan.items.filter(day_number=1).values_list("calories_kcal", flat=True))
        self.assertLessEqual(daily_calories, plan.targets_snapshot["calories_kcal"])
        self.assertGreaterEqual(daily_calories, plan.targets_snapshot["calories_kcal"] * 0.95)
        with self.assertRaises(ValidationError):
            NutritionPlanService.publish(plan=plan, actor=self.admin)


class NutritionAutoPlanEdgeTests(TestCase):
    def test_targets_apply_goal_specific_protein_and_cap_surplus_at_tdee(self):
        athlete = User.objects.create_user(
            fullname="autoplan-target-rates",
            phone="09125558888",
            password="StrongPass123",
            age=30,
            gender=User.GenderChoices.FEMALE,
            weight_kg=Decimal("70"),
            height_cm=Decimal("165"),
            activity_level=User.ActivityLevelChoices.MODERATE_ACTIVE,
        )
        profile = NutritionPreferenceProfile.objects.create(
            user=athlete,
            goal=NutritionPreferenceProfile.Goal.GENERAL,
            dietary_pattern=NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
        )
        general = NutritionAutoPlanService.resolve_targets(athlete, {"energy_goal": "maintain"})
        self.assertEqual(general["protein_g"], 98)
        loss = NutritionAutoPlanService.resolve_targets(athlete, {"energy_goal": "loss"})
        self.assertEqual(loss["protein_g"], 112)

        profile.goal = NutritionPreferenceProfile.Goal.PERFORMANCE
        profile.save(update_fields=["goal"])
        performance_loss = NutritionAutoPlanService.resolve_targets(athlete, {"energy_goal": "loss"})
        self.assertGreaterEqual(performance_loss["protein_g"], 140)
        self.assertLessEqual(performance_loss["protein_g"], 70 * 3.3)

        surplus = NutritionAutoPlanService.resolve_targets(
            athlete,
            {"energy_goal": "gain", "calorie_adjustment": "plus_500"},
        )
        self.assertEqual(surplus["requested_calories_kcal"], surplus["tdee_kcal"] + 500)
        self.assertEqual(surplus["calories_kcal"], surplus["tdee_kcal"])

        athlete.activity_level = User.ActivityLevelChoices.SEDENTARY
        athlete.save(update_fields=["activity_level"])
        profile.goal = NutritionPreferenceProfile.Goal.GENERAL
        profile.dietary_pattern = NutritionPreferenceProfile.Pattern.KETOGENIC
        profile.save(update_fields=["goal", "dietary_pattern"])
        sedentary_keto = NutritionAutoPlanService.resolve_targets(
            athlete,
            {"energy_goal": "maintain", "dietary_pattern": "ketogenic"},
        )
        sedentary_plain = NutritionAutoPlanService.resolve_targets(
            athlete,
            {"energy_goal": "maintain", "dietary_pattern": "none"},
        )
        sedentary_fasting = NutritionAutoPlanService.resolve_targets(
            athlete,
            {
                "energy_goal": "maintain",
                "dietary_pattern": "fasting",
                "fasting_base_pattern": "none",
            },
        )
        self.assertEqual(sedentary_keto["protein_g"], 84)
        self.assertEqual(sedentary_keto["protein_rate_g_per_kg"], 1.2)
        self.assertEqual(sedentary_keto["protein_g"], sedentary_plain["protein_g"])
        self.assertEqual(sedentary_fasting["protein_g"], sedentary_plain["protein_g"])
        lean_loss_target = NutritionAutoPlanService._protein_target(
            weight_kg=70,
            energy_goal="loss",
            nutrition_goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            active=True,
            reliable_lean_mass=True,
        )
        self.assertEqual(lean_loss_target[:2], (154.0, 2.2))

    def test_one_hundred_target_scenarios_respect_protein_limits_and_pattern_rules(self):
        athlete = User.objects.create_user(
            fullname="autoplan-100-scenarios",
            phone="09125558889",
            password="StrongPass123",
            age=30,
            gender=User.GenderChoices.FEMALE,
            weight_kg=Decimal("70"),
            height_cm=Decimal("165"),
            activity_level=User.ActivityLevelChoices.MODERATE_ACTIVE,
        )
        NutritionPreferenceProfile.objects.create(
            user=athlete,
            goal=NutritionPreferenceProfile.Goal.GENERAL,
            dietary_pattern=NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
        )
        patterns = ("none", "omnivore", "vegetarian", "ketogenic", "fasting")
        goals = tuple(NutritionPreferenceProfile.Goal.values)
        profile_cases = (
            (Decimal("50"), User.ActivityLevelChoices.SEDENTARY, "maintain"),
            (Decimal("70"), User.ActivityLevelChoices.MODERATE_ACTIVE, "loss"),
            (Decimal("90"), User.ActivityLevelChoices.ACTIVE, "gain"),
            (Decimal("110"), User.ActivityLevelChoices.SEDENTARY, "loss"),
        )
        checked = 0
        for pattern in patterns:
            for goal in goals:
                for weight, activity, energy_goal in profile_cases:
                    with self.subTest(pattern=pattern, goal=goal, weight=weight, energy_goal=energy_goal):
                        athlete.weight_kg = weight
                        athlete.activity_level = activity
                        settings = {
                            "goal": goal,
                            "energy_goal": energy_goal,
                            "dietary_pattern": pattern,
                        }
                        if pattern == "fasting":
                            settings["fasting_base_pattern"] = "omnivore"
                        targets = NutritionAutoPlanService.resolve_targets(athlete, settings)
                        self.assertGreaterEqual(targets["protein_g"] + 0.001, float(weight))
                        self.assertLessEqual(targets["protein_g"], float(weight) * 3.3 + 0.001)
                        self.assertLessEqual(targets["calories_kcal"], targets["tdee_kcal"])
                        self.assertEqual(targets["protein_policy_version"], 1)
                        checked += 1
        self.assertEqual(checked, 100)


class NutritionAutoPlanMedicalReviewTests(TestCase):
    def test_active_health_records_lock_publish_until_explicit_review(self):
        admin = User.objects.create_user(
            fullname="autoplan-medical-review-admin",
            phone="09125558890",
            password="StrongPass123",
            is_admin=True,
        )
        athlete = User.objects.create_user(
            fullname="autoplan-medical-review-athlete",
            phone="09125558891",
            password="StrongPass123",
            age=30,
            gender=User.GenderChoices.FEMALE,
            weight_kg=Decimal("70"),
            height_cm=Decimal("165"),
            activity_level=User.ActivityLevelChoices.MODERATE_ACTIVE,
        )
        plan = NutritionRecommendationPlan.objects.create(
            user=athlete,
            title="برنامهٔ بررسی سلامت",
            source=NutritionRecommendationPlan.Source.MANUAL,
            days_count=1,
        )
        from account.models import NutritionRecommendationItem

        NutritionRecommendationItem.objects.create(
            plan=plan,
            day_number=1,
            name_snapshot="غذای آزمایشی",
            amount_text="۱۰۰ گرم",
            grams=Decimal("100"),
            meal="lunch",
            calories_kcal=Decimal("500"),
            protein_g=Decimal("30"),
            carbs_g=Decimal("50"),
            fat_g=Decimal("10"),
            sort_order=0,
        )
        record = UserHealthRecord.objects.create(
            user=athlete,
            category=UserHealthRecord.CategoryChoices.DISEASE,
            title="سابقهٔ نمونه برای بازبینی",
            status=UserHealthRecord.Status.ACTIVE,
        )
        with self.assertRaisesMessage(ValidationError, "سابقهٔ سلامت فعال"):
            NutritionPlanService.publish(plan=plan, actor=admin)
        from account.services.nutrition_autoplan_service import NutritionAutoPlanService

        fingerprint = NutritionAutoPlanService.current_medical_review_fingerprint(athlete)
        with self.assertRaises(ValidationError) as stale_review:
            NutritionPlanService.publish(
                plan=plan,
                actor=admin,
                medical_review_acknowledged=True,
                medical_review_fingerprint="stale-review-token",
            )
        self.assertIn("تغییر کرده", " ".join(stale_review.exception.messages))
        published = NutritionPlanService.publish(
            plan=plan,
            actor=admin,
            medical_review_acknowledged=True,
            medical_review_fingerprint=fingerprint,
        )
        self.assertEqual(published.medical_review_acknowledged_by, admin)
        self.assertIsNotNone(published.medical_review_acknowledged_at)

        record.details = "شرح به‌روزشده برای بی‌اعتبارشدن تأیید قبلی"
        record.save(update_fields=["details", "updated_at"])
        self.assertFalse(NutritionAutoPlanService.medical_review_status(athlete, published)["acknowledged"])

    def test_missing_required_profile_fields_are_reported_together(self):
        user = User.objects.create_user(
            fullname="autoplan-missing-profile",
            phone="09125558883",
            password="StrongPass123",
            age=30,
            gender=User.GenderChoices.FEMALE,
        )
        with self.assertRaises(ValidationError) as error:
            NutritionAutoPlanService.resolve_targets(user, {})
        message = " ".join(error.exception.messages)
        self.assertIn("وزن", message)
        self.assertIn("قد", message)


class NutritionAutoPlanPublicationTests(TestCase):
    def test_legacy_automatic_plan_requires_regeneration_before_publish(self):
        athlete = User.objects.create_user(
            fullname="autoplan-legacy-athlete",
            phone="09125558886",
            password="StrongPass123",
        )
        coach = User.objects.create_user(
            fullname="autoplan-legacy-coach",
            phone="09125558887",
            password="StrongPass123",
            is_coach=True,
        )
        plan = NutritionPlanService.save_plan(
            user=athlete,
            data={
                "title": "پیش‌نویس خودکار قدیمی",
                "source": NutritionRecommendationPlan.Source.AUTOMATIC,
                "items": [{"name": "غذا", "meal": "lunch", "calories_kcal": 500, "protein_g": 30}],
            },
            actor=coach,
        )
        with self.assertRaisesMessage(ValidationError, "دوباره تولید"):
            NutritionPlanService.publish(plan=plan, actor=coach)

    def test_published_multiday_plan_is_returned_as_daily_athlete_guidance(self):
        athlete = User.objects.create_user(
            fullname="autoplan-published-athlete",
            phone="09125558884",
            password="StrongPass123",
        )
        coach = User.objects.create_user(
            fullname="autoplan-published-coach",
            phone="09125558885",
            password="StrongPass123",
            is_coach=True,
        )
        items = [
            {
                "day_number": day,
                "name": f"غذای روز {day}",
                "meal": "lunch",
                "grams": 100,
                "calories_kcal": 500 + day,
                "protein_g": 30,
                "carbs_g": 50,
                "fat_g": 10,
                "fiber_g": 5,
                "sugar_alcohols_g": 0,
            }
            for day in range(1, 8)
        ]
        plan = NutritionPlanService.save_plan(
            user=athlete,
            data={
                "title": "راهنمای هفت‌روزه",
                "source": NutritionRecommendationPlan.Source.MANUAL,
                "days_count": 7,
                "targets_snapshot": {"calories_kcal": 2000},
                "items": items,
            },
            actor=coach,
        )
        NutritionPlanService.publish(plan=plan, actor=coach)

        guidance = NutritionGuidanceService.build(athlete)["manual_plan"]
        self.assertEqual(guidance["days_count"], 7)
        self.assertEqual([day["day_number"] for day in guidance["days"]], list(range(1, 8)))
        self.assertEqual([item["day_number"] for item in guidance["items"]], list(range(1, 8)))

