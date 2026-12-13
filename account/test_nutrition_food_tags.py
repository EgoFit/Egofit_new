from __future__ import annotations

import random
import types
from datetime import time
from decimal import Decimal
from io import StringIO

from django import forms
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from account.admin_forms import NutritionFoodItemForm
from account.domain.nutrition_food_tags import (
    CUISINE_TAG_CHOICES,
    DIETARY_PATTERN_TAG_CHOICES,
    DIETARY_PATTERN_TAG_KEYS,
    EXCLUSION_TAG_CHOICES,
    EXCLUSION_TAG_KEYS,
    GOAL_TAG_CHOICES,
    GOAL_TAG_KEYS,
    MEAL_SLOT_CHOICES,
    MEAL_SLOT_KEYS,
    SOMATOTYPE_TAG_CHOICES,
    SOMATOTYPE_TAG_KEYS,
    slots_for_meal,
)
from account.models import (
    NutritionFoodItem,
    NutritionPreferenceProfile,
    User,
)
from account.services.nutrition_autoplan_service import NutritionAutoPlanService
from account.services.nutrition_food_tag_service import NutritionFoodTagService
from account.services.nutrition_plan_service import NutritionPlanService
from account.services.nutrition_plan_service import NutritionPlanService


PASSWORD = "StrongPass123"
TAG_FIELDS = ("meal_slots", "dietary_patterns", "goal_tags", "exclusion_tags", "cuisine_tags", "somatotype_tags")


def make_food(name, **overrides):
    defaults = {
        "name": name,
        "category": NutritionFoodItem.Category.PROTEIN,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "cost_tier": NutritionFoodItem.CostTier.MEDIUM,
        "auto_plan_status": NutritionFoodItem.AutoPlanStatus.APPROVED,
        "nutrition_basis": NutritionFoodItem.NutritionBasis.PER_100_G,
        "serving_description": "۱۰۰ گرم",
        "serving_grams": Decimal("100"),
        "calories_kcal": Decimal("200"),
        "protein_g": Decimal("20"),
        "carbs_g": Decimal("5"),
        "fat_g": Decimal("8"),
        "fiber_g": Decimal("0"),
        "is_active": True,
        "is_reviewed": True,
    }
    defaults.update(overrides)
    return NutritionFoodItem.objects.create(**defaults)


class NutritionFoodTagVocabularyTests(TestCase):
    def test_choice_keys_are_unique_and_meal_slots_map_to_planner_meals(self):
        for choices, keys in (
            (MEAL_SLOT_CHOICES, MEAL_SLOT_KEYS),
            (DIETARY_PATTERN_TAG_CHOICES, DIETARY_PATTERN_TAG_KEYS),
            (GOAL_TAG_CHOICES, GOAL_TAG_KEYS),
            (EXCLUSION_TAG_CHOICES, EXCLUSION_TAG_KEYS),
            (CUISINE_TAG_CHOICES, tuple(value for value, _label in CUISINE_TAG_CHOICES)),
            (SOMATOTYPE_TAG_CHOICES, SOMATOTYPE_TAG_KEYS),
        ):
            self.assertEqual(list(keys), [value for value, _label in choices])
            self.assertEqual(len(keys), len(set(keys)))

        self.assertEqual(slots_for_meal("breakfast"), frozenset({"breakfast"}))
        self.assertEqual(slots_for_meal("lunch"), frozenset({"lunch"}))
        self.assertEqual(slots_for_meal("dinner"), frozenset({"dinner"}))
        self.assertEqual(slots_for_meal("snack_2"), frozenset({"snack"}))
        self.assertEqual(slots_for_meal("meal_4"), frozenset({"lunch", "dinner"}))
        self.assertEqual(slots_for_meal("unknown"), frozenset())
        self.assertEqual(slots_for_meal("pre_workout"), frozenset({"snack", "pre_workout"}))
        self.assertEqual(slots_for_meal("post_workout"), frozenset({"snack", "post_workout"}))

    def test_workout_food_tags_are_directional_but_generic_snacks_fit_both(self):
        pre_only = make_food("غذای قبل تمرین", meal_slots=["pre_workout"])
        generic_snack = make_food("میان‌وعدهٔ معمول", meal_slots=["snack"])
        pre_values = NutritionPlanService.meal_values_for_food(pre_only)
        generic_values = NutritionPlanService.meal_values_for_food(generic_snack)
        self.assertIn("pre_workout", pre_values)
        self.assertNotIn("post_workout", pre_values)
        self.assertIn("pre_workout", generic_values)
        self.assertIn("post_workout", generic_values)


class NutritionFoodTagServiceTests(TestCase):
    def test_persian_stew_receives_expected_tags(self):
        food = NutritionFoodItem(
            name="خورش قیمه",
            category=NutritionFoodItem.Category.MIXED,
            calories_kcal=Decimal("180"),
            protein_g=Decimal("18"),
            carbs_g=Decimal("8"),
            fat_g=Decimal("9"),
            fiber_g=Decimal("2"),
        )
        labels = NutritionFoodTagService.label(food)
        self.assertIn("red_meat", labels["exclusion_tags"])
        self.assertIn("persian", labels["cuisine_tags"])
        self.assertTrue({"lunch", "dinner"}.issubset(set(labels["meal_slots"])))
        self.assertIn("omnivore", labels["dietary_patterns"])
        self.assertNotIn("vegan", labels["dietary_patterns"])
        self.assertIn("muscle_gain", labels["goal_tags"])
        self.assertIn("mesomorphy", labels["somatotype_tags"])

    def test_english_legume_receives_plant_based_tags(self):
        food = NutritionFoodItem(
            name="Lentils, mature seeds, cooked, boiled",
            category=NutritionFoodItem.Category.LEGUME,
            calories_kcal=Decimal("116"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("20.1"),
            fat_g=Decimal("0.4"),
            fiber_g=Decimal("7.9"),
        )
        labels = NutritionFoodTagService.label(food)
        self.assertIn("legumes", labels["exclusion_tags"])
        self.assertIn("vegan", labels["dietary_patterns"])
        self.assertIn("vegetarian", labels["dietary_patterns"])
        self.assertNotIn("ketogenic", labels["dietary_patterns"])
        self.assertIn("lunch", labels["meal_slots"])
        self.assertIn("mediterranean", labels["cuisine_tags"])

    def test_non_meal_fields_have_fallback_values(self):
        cases = (
            ("آب معدنی", NutritionFoodItem.Category.BEVERAGE),
            ("نمونهٔ بدون نشانه", NutritionFoodItem.Category.OTHER),
            ("Rice", NutritionFoodItem.Category.CARBOHYDRATE),
        )
        for name, category in cases:
            food = NutritionFoodItem(
                name=name,
                category=category,
                calories_kcal=Decimal("50"),
                protein_g=Decimal("1"),
                carbs_g=Decimal("10"),
                fat_g=Decimal("0.5"),
            )
            labels = NutritionFoodTagService.label(food)
            for field in ("dietary_patterns", "goal_tags", "cuisine_tags", "somatotype_tags"):
                self.assertTrue(labels[field], f"{field} must not be empty for {name}")
            self.assertIsInstance(labels["exclusion_tags"], list)
            self.assertTrue(set(labels["exclusion_tags"]).issubset(set(EXCLUSION_TAG_KEYS)))
            self.assertTrue(set(labels["meal_slots"]).issubset(set(MEAL_SLOT_KEYS)))
            self.assertTrue(set(labels["goal_tags"]).issubset(set(GOAL_TAG_KEYS)))
        water = NutritionFoodItem(name="آب معدنی", category=NutritionFoodItem.Category.BEVERAGE)
        self.assertEqual(NutritionFoodTagService.label(water)["meal_slots"], [])

    def test_per_serving_macros_are_scaled_to_100_grams(self):
        food = NutritionFoodItem(
            name="Bar",
            category=NutritionFoodItem.Category.MIXED,
            nutrition_basis=NutritionFoodItem.NutritionBasis.PER_SERVING,
            serving_grams=Decimal("50"),
            calories_kcal=Decimal("200"),
            protein_g=Decimal("10"),
            carbs_g=Decimal("20"),
            fat_g=Decimal("8"),
            fiber_g=Decimal("2"),
        )
        per100 = NutritionFoodTagService._macros_per_100g(food)
        self.assertEqual(per100["calories_kcal"], 400.0)
        self.assertEqual(per100["protein_g"], 20.0)

    def test_quick_carb_and_dairy_foods_receive_workout_slots(self):
        banana = NutritionFoodItem(
            name="موز",
            category=NutritionFoodItem.Category.FRUIT,
            calories_kcal=Decimal("89"),
            protein_g=Decimal("1.1"),
            carbs_g=Decimal("22.8"),
            fat_g=Decimal("0.3"),
            fiber_g=Decimal("2.6"),
        )
        milk = NutritionFoodItem(
            name="شیر کم چرب",
            category=NutritionFoodItem.Category.DAIRY,
            calories_kcal=Decimal("42"),
            protein_g=Decimal("3.4"),
            carbs_g=Decimal("5"),
            fat_g=Decimal("1"),
            fiber_g=Decimal("0"),
        )
        banana_slots = NutritionFoodTagService.label(banana)["meal_slots"]
        milk_slots = NutritionFoodTagService.label(milk)["meal_slots"]
        self.assertIn("breakfast", banana_slots)
        self.assertIn("snack", banana_slots)
        self.assertIn("pre_workout", banana_slots)
        self.assertIn("post_workout", banana_slots)
        self.assertIn("breakfast", milk_slots)
        self.assertIn("post_workout", milk_slots)

    def test_main_dishes_receive_lunch_and_dinner_but_not_breakfast(self):
        stew = NutritionFoodItem(
            name="خورش قیمه",
            category=NutritionFoodItem.Category.MIXED,
            calories_kcal=Decimal("180"),
            protein_g=Decimal("18"),
            carbs_g=Decimal("8"),
            fat_g=Decimal("9"),
            fiber_g=Decimal("2"),
        )
        slots = NutritionFoodTagService.label(stew)["meal_slots"]
        self.assertIn("lunch", slots)
        self.assertIn("dinner", slots)
        self.assertNotIn("breakfast", slots)
        self.assertNotIn("snack", slots)

    def test_denylisted_and_raw_foods_do_not_get_workout_slots(self):
        cases = (
            ("ادویه، فلفل، سیاه", NutritionFoodItem.Category.BEVERAGE),
            ("نوشیدنی الکلی، شراب، آشپزی", NutritionFoodItem.Category.LEGUME),
            ("آب نبات، شکلات شیری", NutritionFoodItem.Category.DAIRY),
            ("پودر آب مرغ", NutritionFoodItem.Category.MIXED),
            ("غذای کودک، آب سیب و موز", NutritionFoodItem.Category.FRUIT),
            ("مرغ، سینه، خام", NutritionFoodItem.Category.PROTEIN),
        )
        for name, category in cases:
            food = NutritionFoodItem(
                name=name,
                category=category,
                calories_kcal=Decimal("200"),
                protein_g=Decimal("20"),
                carbs_g=Decimal("5"),
                fat_g=Decimal("5"),
                fiber_g=Decimal("1"),
            )
            slots = NutritionFoodTagService.label(food)["meal_slots"]
            if name == "مرغ، سینه، خام":
                self.assertIn("lunch", slots)
                self.assertNotIn("pre_workout", slots)
                self.assertNotIn("post_workout", slots)
            else:
                self.assertEqual(slots, [], name)

    def test_clear_category_misfires_are_corrected(self):
        cases = (
            ("برنج، سیاه، غنی نشده، خام", NutritionFoodItem.Category.BEVERAGE, "carbohydrate"),
            ("آلو، سیاه، با پوست، خام", NutritionFoodItem.Category.BEVERAGE, "fruit"),
            ("ادویه، فلفل، سیاه", NutritionFoodItem.Category.BEVERAGE, "other"),
            ("نوشیدنی الکلی، شراب، آشپزی", NutritionFoodItem.Category.LEGUME, "beverage"),
            ("آب نبات، شکلات شیری", NutritionFoodItem.Category.DAIRY, "other"),
            ("غذای کودک، آب سیب و موز", NutritionFoodItem.Category.FRUIT, "other"),
        )
        for name, category, expected in cases:
            food = NutritionFoodItem(name=name, category=category)
            self.assertEqual(NutritionFoodTagService.normalized_category(food), expected)

    def test_grains_and_added_sugar_are_tagged(self):
        rice = NutritionFoodItem(
            name="برنج سفید پخته",
            category=NutritionFoodItem.Category.CARBOHYDRATE,
            calories_kcal=Decimal("130"),
            protein_g=Decimal("2.7"),
            carbs_g=Decimal("28"),
            fat_g=Decimal("0.3"),
        )
        soda = NutritionFoodItem(
            name="نوشابه شیرین",
            category=NutritionFoodItem.Category.BEVERAGE,
            calories_kcal=Decimal("42"),
            protein_g=Decimal("0"),
            carbs_g=Decimal("10.6"),
            fat_g=Decimal("0"),
        )
        rice_tags = NutritionFoodTagService.label(rice)["exclusion_tags"]
        soda_tags = NutritionFoodTagService.label(soda)["exclusion_tags"]
        self.assertIn("grains", rice_tags)
        self.assertIn("added_sugar", soda_tags)
        self.assertNotIn("paleo", NutritionFoodTagService.label(rice)["dietary_patterns"])

    def test_paleo_tagging_excludes_dairy_grains_legumes_and_added_sugar(self):
        chicken = NutritionFoodItem(
            name="سینه مرغ پخته",
            category=NutritionFoodItem.Category.PROTEIN,
            calories_kcal=Decimal("165"),
            protein_g=Decimal("31"),
            carbs_g=Decimal("0"),
            fat_g=Decimal("3.6"),
            fiber_g=Decimal("0"),
        )
        yogurt = NutritionFoodItem(
            name="ماست یونانی",
            category=NutritionFoodItem.Category.DAIRY,
            calories_kcal=Decimal("97"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("3.6"),
            fat_g=Decimal("5"),
            fiber_g=Decimal("0"),
        )
        lentils = NutritionFoodItem(
            name="عدس پخته",
            category=NutritionFoodItem.Category.LEGUME,
            calories_kcal=Decimal("116"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("20"),
            fat_g=Decimal("0.4"),
            fiber_g=Decimal("7.9"),
        )
        self.assertIn("paleo", NutritionFoodTagService.label(chicken)["dietary_patterns"])
        self.assertNotIn("paleo", NutritionFoodTagService.label(yogurt)["dietary_patterns"])
        self.assertNotIn("paleo", NutritionFoodTagService.label(lentils)["dietary_patterns"])

    def test_high_protein_tagging_covers_dense_protein_and_legumes(self):
        chicken = NutritionFoodItem(
            name="سینه مرغ",
            category=NutritionFoodItem.Category.PROTEIN,
            calories_kcal=Decimal("165"),
            protein_g=Decimal("31"),
            carbs_g=Decimal("0"),
            fat_g=Decimal("3.6"),
            fiber_g=Decimal("0"),
        )
        lentils = NutritionFoodItem(
            name="عدس",
            category=NutritionFoodItem.Category.LEGUME,
            calories_kcal=Decimal("116"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("20"),
            fat_g=Decimal("0.4"),
            fiber_g=Decimal("7.9"),
        )
        self.assertIn("high_protein", NutritionFoodTagService.label(chicken)["dietary_patterns"])
        self.assertIn("high_protein", NutritionFoodTagService.label(lentils)["dietary_patterns"])

    def test_breakfast_slots_cover_legumes_and_plant_protein(self):
        tofu = NutritionFoodItem(
            name="توفو",
            category=NutritionFoodItem.Category.PROTEIN,
            calories_kcal=Decimal("144"),
            protein_g=Decimal("15"),
            carbs_g=Decimal("3"),
            fat_g=Decimal("8"),
            fiber_g=Decimal("2"),
        )
        lentils = NutritionFoodItem(
            name="عدس پخته",
            category=NutritionFoodItem.Category.LEGUME,
            calories_kcal=Decimal("116"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("20"),
            fat_g=Decimal("0.4"),
            fiber_g=Decimal("7.9"),
        )
        self.assertIn("breakfast", NutritionFoodTagService.label(tofu)["meal_slots"])
        self.assertIn("breakfast", NutritionFoodTagService.label(lentils)["meal_slots"])

    def test_merge_labels_removes_contradictory_vegan_tags(self):
        chicken = make_food(
            "سینه مرغ برچسب‌دار",
            dietary_patterns=["omnivore", "vegan", "vegetarian"],
            exclusion_tags=["poultry"],
        )
        NutritionFoodTagService.label_library(
            NutritionFoodItem.objects.filter(pk=chicken.pk),
            merge=True,
        )
        chicken.refresh_from_db()
        self.assertNotIn("vegan", chicken.dietary_patterns)
        self.assertNotIn("vegetarian", chicken.dietary_patterns)
        self.assertIn("omnivore", chicken.dietary_patterns)


class NutritionDenylistTests(TestCase):
    def test_alcohol_and_soda_are_denylisted(self):
        for name in ("شراب قرمز", "نوشابه کولا، دارای کافئین", "آبجو معمولی، همه انواع"):
            food = NutritionFoodItem(name=name)
            self.assertTrue(NutritionFoodTagService.is_denylisted(food), name)

    def test_salt_qualifier_food_is_not_denylisted_and_gets_meal_slots(self):
        food = NutritionFoodItem(
            name="عدس پخته شده، آب پز، بدون نمک",
            category=NutritionFoodItem.Category.LEGUME,
            calories_kcal=Decimal("116"),
            protein_g=Decimal("9"),
            carbs_g=Decimal("20"),
            fat_g=Decimal("0.4"),
            fiber_g=Decimal("7.9"),
        )
        self.assertFalse(NutritionFoodTagService.is_denylisted(food))
        slots = NutritionFoodTagService.label(food)["meal_slots"]
        self.assertTrue({"lunch", "dinner"}.issubset(set(slots)))

    def test_spice_food_is_denylisted_and_stays_slotless(self):
        food = NutritionFoodItem(
            name="ادویه، فلفل، سیاه",
            category=NutritionFoodItem.Category.BEVERAGE,
        )
        self.assertTrue(NutritionFoodTagService.is_denylisted(food))
        self.assertEqual(NutritionFoodTagService.label(food)["meal_slots"], [])


class NutritionFoodActivationMigrationTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.all().delete()

    @staticmethod
    def _run_migration():
        import importlib

        module = importlib.import_module(
            "account.migrations.0160_activate_inactive_nutrition_foods"
        )
        fake_schema_editor = types.SimpleNamespace(
            connection=types.SimpleNamespace(alias="default")
        )
        module.activate_inactive_foods(django_apps, fake_schema_editor)

    def test_eligible_import_is_activated_reviewed_and_approved(self):
        food = make_food(
            "سینه مرغ پخته آزمایشی",
            is_active=False,
            is_reviewed=False,
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.PENDING,
            goal_tags=[],
            cuisine_tags=[],
            somatotype_tags=[],
            note="",
            evidence_sources="ooma.org",
            meal_slots=[],
        )
        self._run_migration()
        food.refresh_from_db()
        self.assertTrue(food.is_active)
        self.assertTrue(food.is_reviewed)
        self.assertIsNotNone(food.reviewed_at)
        self.assertEqual(food.auto_plan_status, NutritionFoodItem.AutoPlanStatus.APPROVED)
        self.assertTrue(food.goal_tags)
        self.assertTrue(food.cuisine_tags)
        self.assertTrue(food.somatotype_tags)
        self.assertTrue(food.note)
        self.assertTrue(food.meal_slots)

    def test_import_without_meal_slots_is_activated_but_not_approved(self):
        water = make_food(
            "آب معدنی",
            category=NutritionFoodItem.Category.BEVERAGE,
            plan_role=NutritionFoodItem.PlanRole.BEVERAGE,
            is_active=False,
            is_reviewed=False,
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.PENDING,
            evidence_sources="ooma.org",
            meal_slots=[],
        )
        self._run_migration()
        water.refresh_from_db()
        self.assertTrue(water.is_active)
        self.assertTrue(water.is_reviewed)
        self.assertEqual(water.meal_slots, [])
        self.assertEqual(water.auto_plan_status, NutritionFoodItem.AutoPlanStatus.PENDING)

    def test_migration_is_idempotent(self):
        make_food(
            "غذای تکرار آزمایشی",
            is_active=False,
            is_reviewed=False,
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.PENDING,
            evidence_sources="ooma.org",
            meal_slots=[],
        )
        self._run_migration()
        active_after_first = NutritionFoodItem.objects.filter(is_active=True).count()
        self._run_migration()
        self.assertEqual(
            NutritionFoodItem.objects.filter(is_active=True).count(), active_after_first
        )


class NutritionFoodTagLibraryTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)

    def test_dry_run_reports_without_writing(self):
        food = make_food("غذای خشک آزمایشی", meal_slots=[], goal_tags=[], cuisine_tags=[])
        stats = NutritionFoodTagService.label_library(
            NutritionFoodItem.objects.filter(pk=food.pk), dry_run=True
        )
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["changed"], 1)
        food.refresh_from_db()
        self.assertEqual(food.goal_tags, [])
        self.assertEqual(food.cuisine_tags, [])
        self.assertTrue(stats["distribution"]["goal_tags"])

    def test_label_library_writes_tags(self):
        food = make_food("غذای نوشته‌شده آزمایشی", goal_tags=[], cuisine_tags=[])
        NutritionFoodTagService.label_library(NutritionFoodItem.objects.filter(pk=food.pk))
        food.refresh_from_db()
        self.assertTrue(food.goal_tags)
        self.assertTrue(food.meal_slots)
        self.assertTrue(food.somatotype_tags)

    def test_only_empty_keeps_existing_values_and_fills_blanks(self):
        food = make_food(
            "غذای با برچسب قبلی",
            meal_slots=["breakfast"],
            goal_tags=["habits"],
            cuisine_tags=[],
        )
        NutritionFoodTagService.label_library(
            NutritionFoodItem.objects.filter(pk=food.pk), only_empty=True
        )
        food.refresh_from_db()
        self.assertEqual(food.meal_slots, ["breakfast"])
        self.assertEqual(food.goal_tags, ["habits"])
        self.assertTrue(food.cuisine_tags)


class NutritionPlanSlotSemanticsTests(TestCase):
    def test_empty_slots_are_not_universal(self):
        food = NutritionFoodItem(name="غذای بدون وعده", meal_slots=[])
        self.assertEqual(NutritionPlanService.meal_values_for_food(food), [])
        self.assertEqual(NutritionPlanService.meal_groups_for_food(food), [])
        self.assertEqual(NutritionPlanService.default_meal_for_food(food), "")

    def test_exact_slots_are_respected(self):
        food = NutritionFoodItem(name="غذای ناهار", meal_slots=["lunch"])
        self.assertEqual(NutritionPlanService.meal_values_for_food(food), ["lunch"])
        self.assertEqual(NutritionPlanService.default_meal_for_food(food), "lunch")
        self.assertEqual(NutritionPlanService.meal_groups_for_food(food), ["lunch"])


class LabelNutritionFoodsCommandTests(TestCase):
    def test_management_command_dry_run_does_not_write(self):
        if "mysql" not in connection.settings_dict["ENGINE"]:
            self.skipTest("label_nutrition_foods is restricted to the MySQL database")
        food = make_food("غذای فرمان آزمایشی", goal_tags=[], cuisine_tags=[])
        out = StringIO()
        call_command("label_nutrition_foods", "--dry-run", "--limit", "1", stdout=out)
        food.refresh_from_db()
        self.assertEqual(food.goal_tags, [])
        self.assertIn("ready", out.getvalue())


class NutritionFoodItemFormChipTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.admin = User.objects.create_user(
            fullname="chip-admin",
            phone="09125550702",
            password=PASSWORD,
            is_admin=True,
            is_superuser=True,
        )
        self.client.force_login(self.admin)
        self.food = make_food(
            "غذای چیپ آزمایشی",
            meal_slots=["breakfast", "snack"],
            dietary_patterns=["omnivore"],
            goal_tags=["general", "performance"],
            exclusion_tags=["dairy"],
            cuisine_tags=["persian"],
            somatotype_tags=["mesomorphy"],
        )

    def test_tag_fields_render_as_chip_checkboxes(self):
        form = NutritionFoodItemForm(instance=self.food)
        for name in TAG_FIELDS:
            field = form[name]
            self.assertEqual(
                field.field.widget.template_name,
                "admin_portal/widgets/chip_select_multiple.html",
            )
            self.assertNotIsInstance(field.field.widget, forms.Textarea)
            self.assertIn('type="checkbox"', str(field))
        meal_html = str(form["meal_slots"])
        self.assertIn('value="breakfast"', meal_html)
        self.assertIn("صبحانه", meal_html)
        self.assertIn("checked", meal_html)

    def test_edit_page_renders_chip_grid_without_textareas(self):
        response = self.client.get(
            reverse("register:admin_nutrition_food_edit", args=[self.food.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "nutrition-chip-grid")
        self.assertContains(response, "صبحانه")
        self.assertContains(response, "یک یا چند مورد را انتخاب کنید.")
        self.assertNotContains(response, '<textarea name="meal_slots"')
        self.assertNotContains(response, '<textarea name="goal_tags"')

    def test_multi_selection_round_trip_is_saved(self):
        response = self.client.post(
            reverse("register:admin_nutrition_food_edit", args=[self.food.pk]),
            {
                "name": self.food.name,
                "category": "protein",
                "plan_role": "protein_main",
                "cost_tier": "medium",
                "nutrition_basis": "per_100_g",
                "serving_description": "۱۰۰ گرم",
                "serving_grams": "100",
                "calories_kcal": "200",
                "protein_g": "20",
                "carbs_g": "5",
                "fat_g": "8",
                "fiber_g": "0",
                "meal_slots": ["breakfast", "lunch"],
                "dietary_patterns": ["omnivore", "vegetarian"],
                "goal_tags": ["general"],
                "somatotype_tags": [],
                "exclusion_tags": [],
                "cuisine_tags": ["persian"],
                "micronutrients": "{}",
                "is_active": "on",
                "is_reviewed": "on",
                "evidence_sources": "منبع آزمون",
            },
        )
        self.assertEqual(
            response.status_code,
            302,
            response.context["form"].errors.as_json()
            if response.context and "form" in response.context
            else response.content.decode("utf-8"),
        )
        self.food.refresh_from_db()
        self.assertEqual(self.food.meal_slots, ["breakfast", "lunch"])
        self.assertEqual(self.food.dietary_patterns, ["omnivore", "vegetarian"])
        self.assertEqual(self.food.goal_tags, ["general"])
        self.assertEqual(self.food.exclusion_tags, [])
        self.assertEqual(self.food.cuisine_tags, ["persian"])
        self.assertEqual(self.food.somatotype_tags, [])

    def test_blank_posted_values_are_ignored(self):
        data = {
            "name": "غذای خالی آزمایشی",
            "category": "protein",
            "cost_tier": "medium",
            "nutrition_basis": "per_100_g",
            "calories_kcal": "200",
            "protein_g": "20",
            "carbs_g": "5",
            "fat_g": "8",
            "fiber_g": "0",
            "meal_slots": "",
            "dietary_patterns": "",
            "goal_tags": "",
            "somatotype_tags": "",
            "exclusion_tags": "",
            "cuisine_tags": "",
            "micronutrients": "{}",
        }
        form = NutritionFoodItemForm(data=data)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(form.cleaned_data["meal_slots"], [])

    def test_library_filters_by_meal_slot(self):
        pre_workout = make_food("غذای قبل تمرین آزمایشی", meal_slots=["pre_workout"])
        response = self.client.get(
            reverse("register:admin_nutrition_food_list"),
            {"meal": "pre_workout"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, pre_workout.name)
        self.assertNotContains(response, self.food.name)


class NutritionAutoPlanTaggingTests(TestCase):
    def setUp(self):
        NutritionFoodItem.objects.update(is_active=False)
        self.athlete = User.objects.create_user(
            fullname="tagging-athlete",
            phone="09125550703",
            password=PASSWORD,
        )
        self.preferences = NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.GENERAL,
            dietary_pattern=NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
        )

    @staticmethod
    def _settings(**overrides):
        settings = {
            "goal": "",
            "dietary_pattern": "none",
            "budget_level": "",
            "preferred_food_ids": [],
            "disliked_food_ids": [],
        }
        settings.update(overrides)
        return settings

    def _eligible(self, settings):
        return NutritionAutoPlanService._eligible_foods(
            pattern=NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
            preferences=self.preferences,
            settings=settings,
        )

    def test_goal_tag_filter_excludes_mismatched_foods(self):
        muscle = make_food("غذای عضله‌سازی آزمایشی", goal_tags=["muscle_gain"])
        general = make_food("غذای عمومی آزمایشی", goal_tags=["general"])
        selected = self._eligible(self._settings(goal="muscle_gain"))
        pks = {food.pk for food in selected}
        self.assertIn(muscle.pk, pks)
        self.assertNotIn(general.pk, pks)

    def test_goal_filter_keeps_untagged_foods(self):
        untagged = make_food("غذای بدون برچسب هدف", goal_tags=[])
        selected = self._eligible(self._settings(goal="muscle_gain"))
        self.assertIn(untagged.pk, {food.pk for food in selected})

    def test_general_goal_does_not_restrict(self):
        performance = make_food("غذای عملکردی آزمایشی", goal_tags=["performance"])
        selected = self._eligible(self._settings(goal="general"))
        self.assertIn(performance.pk, {food.pk for food in selected})

    def test_muscle_gain_goal_accepts_performance_and_body_composition(self):
        performance = make_food("غذای عملکرد و ترکیب", goal_tags=["body_composition"])
        selected = self._eligible(self._settings(goal="muscle_gain"))
        self.assertIn(performance.pk, {food.pk for food in selected})

    def test_cuisine_preferences_are_soft_and_never_exclude(self):
        persian = make_food("غذای ایرانی آزمایشی", cuisine_tags=["persian"])
        asian = make_food("غذای آسیایی آزمایشی", cuisine_tags=["asian"])
        self.preferences.cuisine_preferences = ["persian"]
        self.preferences.save(update_fields=["cuisine_preferences"])
        settings = self._settings()
        selected = self._eligible(settings)
        pks = {food.pk for food in selected}
        self.assertIn(persian.pk, pks)
        self.assertIn(asian.pk, pks)
        self.assertEqual(settings["_cuisine_preferences"], ["persian"])

    def test_choose_food_prefers_matching_cuisine(self):
        persian = make_food("غذای ترجیحی ایرانی", cuisine_tags=["persian"])
        asian = make_food("غذای ترجیحی آسیایی", cuisine_tags=["asian"])
        chosen = NutritionAutoPlanService._choose_food(
            [persian, asian], random.Random(0), cuisine_preferences={"persian"}
        )
        self.assertEqual(chosen.pk, persian.pk)
        fallback = NutritionAutoPlanService._choose_food(
            [persian, asian], random.Random(0), cuisine_preferences={"french"}
        )
        self.assertIn(fallback.pk, {persian.pk, asian.pk})

    def test_build_day_respects_meal_slots(self):
        morning = make_food(
            "پروتئین صبحانه آزمایشی",
            meal_slots=["breakfast"],
            protein_g=Decimal("15"),
        )
        midday = make_food(
            "پروتئین ناهار آزمایشی",
            meal_slots=["lunch"],
            protein_g=Decimal("25"),
        )
        carbohydrate = make_food(
            "کربوهیدرات ناهار آزمایشی",
            category=NutritionFoodItem.Category.CARBOHYDRATE,
            plan_role=NutritionFoodItem.PlanRole.CARBOHYDRATE,
            meal_slots=["lunch"],
            protein_g=Decimal("3"),
            carbs_g=Decimal("28"),
            fat_g=Decimal("0.3"),
        )
        vegetable = make_food(
            "سبزی ناهار آزمایشی",
            category=NutritionFoodItem.Category.VEGETABLE,
            plan_role=NutritionFoodItem.PlanRole.VEGETABLE,
            meal_slots=["lunch"],
            calories_kcal=Decimal("30"),
            protein_g=Decimal("2"),
            carbs_g=Decimal("4"),
            fat_g=Decimal("0.3"),
        )
        settings = self._settings()
        settings["_preferred_food_ids"] = []
        settings["_cuisine_preferences"] = []
        rows = NutritionAutoPlanService._build_day(
            foods=[morning, midday, carbohydrate, vegetable],
            settings=settings,
            targets={"calories_kcal": 2000, "protein_g": 50, "carbs_g": 250, "fat_g": 60, "weight_kg": 80},
            preferences=self.preferences,
            meal_names=[("lunch", time(12))],
            day_number=1,
            rng=random.Random(0),
            fasting_protocol="",
            start_time=None,
            training_time="none",
        )
        protein_rows = [
            row for row in rows if row["food"].plan_role == NutritionFoodItem.PlanRole.PROTEIN
        ]
        self.assertEqual(len(protein_rows), 1)
        self.assertEqual(protein_rows[0]["food"].pk, midday.pk)

    def test_build_day_keeps_untagged_legacy_food_usable(self):
        legacy_untagged = make_food("پروتئین قدیمی بدون برچسب وعده")
        carbohydrate = make_food(
            "کربوهیدرات ناهار بازگشتی",
            category=NutritionFoodItem.Category.CARBOHYDRATE,
            plan_role=NutritionFoodItem.PlanRole.CARBOHYDRATE,
            meal_slots=["lunch"],
        )
        vegetable = make_food(
            "سبزی ناهار بازگشتی",
            category=NutritionFoodItem.Category.VEGETABLE,
            plan_role=NutritionFoodItem.PlanRole.VEGETABLE,
            meal_slots=["lunch"],
            calories_kcal=Decimal("30"),
            protein_g=Decimal("2"),
            carbs_g=Decimal("4"),
            fat_g=Decimal("0.3"),
        )
        settings = self._settings()
        rows = NutritionAutoPlanService._build_day(
            foods=[legacy_untagged, carbohydrate, vegetable],
            settings=settings,
            targets={"calories_kcal": 2000, "protein_g": 50, "carbs_g": 250, "fat_g": 60, "weight_kg": 80},
            preferences=self.preferences,
            meal_names=[("lunch", time(12))],
            day_number=1,
            rng=random.Random(0),
            fasting_protocol="",
            start_time=None,
            training_time="none",
        )
        protein_rows = [row for row in rows if row["food"].plan_role == NutritionFoodItem.PlanRole.PROTEIN]
        self.assertEqual(len(protein_rows), 1)
        self.assertEqual(protein_rows[0]["food"].pk, legacy_untagged.pk)

    def test_build_day_rejects_food_tagged_for_another_meal(self):
        breakfast_only = make_food("پروتئین فقط صبحانه", meal_slots=["breakfast"])
        carbohydrate = make_food(
            "کربوهیدرات ناهار سازگار",
            category=NutritionFoodItem.Category.CARBOHYDRATE,
            plan_role=NutritionFoodItem.PlanRole.CARBOHYDRATE,
            meal_slots=["lunch"],
        )
        settings = self._settings()
        settings["_preferred_food_ids"] = []
        settings["_cuisine_preferences"] = []
        with self.assertRaises(ValidationError):
            NutritionAutoPlanService._build_day(
                foods=[breakfast_only, carbohydrate],
                settings=settings,
                targets={"calories_kcal": 2000, "protein_g": 50, "carbs_g": 250, "fat_g": 60, "weight_kg": 80},
                preferences=self.preferences,
                meal_names=[("lunch", time(12))],
                day_number=1,
                rng=random.Random(0),
                fasting_protocol="",
                start_time=None,
                training_time="none",
            )
