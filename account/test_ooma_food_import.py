from __future__ import annotations

from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from account.models import NutritionFoodItem
from account.services.ooma_food_import_service import (
    GROUPS,
    OomaFoodImportError,
    OomaFoodImportService,
)


GROUP_HTML = """
<article class="post rtl">
    <div><span class="font14">فهرست مواد غذایی</span></div>
    <div class="tagcloud rounded rtl">
        <a title="کالری سالاد الویه" href="/Foodstuffs/Details/سالاد-الویه">سالاد الویه</a>
        <a title="کالری سالاد شیرازی" href="/Foodstuffs/Details/سالاد-شیرازی">سالاد شیرازی</a>
        <a title="تکرار" href="/Foodstuffs/Details/سالاد-شیرازی">سالاد شیرازی</a>
    </div>
</article>
"""

DETAIL_HTML = """
<article class="post rtl">
    <div class="PurpleBox"><h2>کالری سالاد الویه</h2><hr>
        <div>کالری سالاد الویه در حالت (غذای پخته شده مرکب از چند ماده) 162 کیلو کالری در 100 گرم می باشد.</div>
    </div>
    <div>
        <table><tbody>
            <tr><td class="span3">انرژی (کالری)</td><td class="span3">162 کیلوکالری</td></tr>
            <tr><td class="span3">کربوهیدرات</td><td class="span3">14.17 گرم</td></tr>
            <tr><td class="span3">پروتئین</td><td class="span3">5.46 گرم</td></tr>
            <tr><td class="span3">چربی</td><td class="span3">9.57 گرم</td></tr>
            <tr><td class="span3">آب</td><td class="span3">82.55 گرم</td></tr>
            <tr><td class="span3">فیبر</td><td class="span3">1.53 گرم</td></tr>
            <tr><td class="span3">قند</td><td class="span3">2.50 گرم</td></tr>
            <tr><td class="span3">کلسترول</td><td class="span3">51.98 میلی گرم</td></tr>
        </tbody></table>
        <table><tbody>
            <tr><td class="span3">ویتامین A</td><td class="span3">102.20 میکروگرم</td></tr>
            <tr><td class="span3">ویتامین D</td><td class="span3">0.26 میکروگرم</td></tr>
            <tr><td class="span3">ویتامین C</td><td class="span3">7.67 میلی گرم</td></tr>
            <tr><td class="span3">کولین (B4)</td><td class="span3">45.31میلی گرم</td></tr>
            <tr><td class="span3">ویتامین B12</td><td class="span3">0.17 میلی گرم</td></tr>
        </tbody></table>
        <table><tbody>
            <tr><td class="span3">کلسیم</td><td class="span3">19.05 میلی گرم</td></tr>
            <tr><td class="span3">آهن</td><td class="span3">0.55 میلی گرم</td></tr>
            <tr><td class="span3">منیزیم</td><td class="span3">15.51 میلی گرم</td></tr>
            <tr><td class="span3">فسفر</td><td class="span3">66.95 میلی گرم</td></tr>
            <tr><td class="span3">پتاسیم</td><td class="span3">222.78 میلی گرم</td></tr>
            <tr><td class="span3">سدیم</td><td class="span3">657.53 میلی گرم</td></tr>
            <tr><td class="span3">روی</td><td class="span3">0.44 میلی گرم</td></tr>
            <tr><td class="span3">سلنیم</td><td class="span3">5.74 میکروگرم</td></tr>
        </tbody></table>
    </div>
</article>
"""

INCOMPLETE_HTML = """
<div class="PurpleBox"><div>کالری نامعلوم</div></div>
<table><tbody>
    <tr><td class="span3">انرژی (کالری)</td><td class="span3">10 کیلوکالری</td></tr>
</tbody></table>
"""


def _group_by_key(key):
    return next(group for group in GROUPS if group["key"] == key)


class OomaGroupParsingTests(SimpleTestCase):
    def test_group_page_returns_unique_food_links(self):
        foods = OomaFoodImportService.parse_group(GROUP_HTML)
        self.assertEqual(
            foods,
            [
                {"slug": "سالاد-الویه", "name": "سالاد الویه"},
                {"slug": "سالاد-شیرازی", "name": "سالاد شیرازی"},
            ],
        )


class OomaDetailParsingTests(SimpleTestCase):
    def setUp(self):
        self.parsed = OomaFoodImportService.parse_detail(DETAIL_HTML)

    def test_macronutrients_are_parsed_per_100g(self):
        macros = self.parsed["macros"]
        self.assertEqual(macros["calories_kcal"], Decimal("162"))
        self.assertEqual(macros["protein_g"], Decimal("5.46"))
        self.assertEqual(macros["carbs_g"], Decimal("14.17"))
        self.assertEqual(macros["fat_g"], Decimal("9.57"))
        self.assertEqual(macros["fiber_g"], Decimal("1.53"))

    def test_all_ooma_micronutrients_are_kept_in_canonical_units(self):
        self.assertEqual(
            self.parsed["micronutrients"],
            {
                "vitamin_a_mcg": Decimal("102.20"),
                "vitamin_d_mcg": Decimal("0.26"),
                "vitamin_c_mg": Decimal("7.67"),
                "choline_b4_mg": Decimal("45.31"),
                "vitamin_b12_mcg": Decimal("0.17"),
                "calcium_mg": Decimal("19.05"),
                "iron_mg": Decimal("0.55"),
                "magnesium_mg": Decimal("15.51"),
                "phosphorus_mg": Decimal("66.95"),
                "potassium_mg": Decimal("222.78"),
                "sodium_mg": Decimal("657.53"),
                "zinc_mg": Decimal("0.44"),
                "selenium_mcg": Decimal("5.74"),
            },
        )

    def test_note_captures_preparation_state(self):
        self.assertEqual(self.parsed["note"], "غذای پخته شده مرکب از چند ماده")

    def test_incomplete_tables_raise(self):
        with self.assertRaises(OomaFoodImportError):
            OomaFoodImportService.parse_detail(INCOMPLETE_HTML)

    def test_all_page_vitamins_and_minerals_are_canonicalized(self):
        content = """
        <table><tbody>
          <tr><td>انرژی (کالری)</td><td>100 کیلوکالری</td></tr>
          <tr><td>کربوهیدرات</td><td>10 گرم</td></tr>
          <tr><td>پروتئین</td><td>5 گرم</td></tr>
          <tr><td>چربی</td><td>2 گرم</td></tr>
          <tr><td>ویتامین A</td><td>10 میکروگرم</td></tr>
          <tr><td>ویتامین D</td><td>2 میکروگرم</td></tr>
          <tr><td>ویتامین E</td><td>3 میلی گرم</td></tr>
          <tr><td>ویتامین K</td><td>4 میکروگرم</td></tr>
          <tr><td>ویتامین C</td><td>5 میلی گرم</td></tr>
          <tr><td>تیامین (B1)</td><td>6 میلی گرم</td></tr>
          <tr><td>ریبوفلاوین (B2)</td><td>7 میلی گرم</td></tr>
          <tr><td>نیاسین (B3)</td><td>8 میلی گرم</td></tr>
          <tr><td>کولین (B4)</td><td>9 میلی گرم</td></tr>
          <tr><td>پانتوتنیک اسید (B5)</td><td>10 میلی گرم</td></tr>
          <tr><td>ویتامین B6</td><td>11 میلی گرم</td></tr>
          <tr><td>فولات (B9)</td><td>12 میکروگرم</td></tr>
          <tr><td>ویتامین B12</td><td>0.13 میلی گرم</td></tr>
          <tr><td>کلسیم</td><td>14 میلی گرم</td></tr>
          <tr><td>آهن</td><td>15 میلی گرم</td></tr>
          <tr><td>منیزیم</td><td>16 میلی گرم</td></tr>
          <tr><td>فسفر</td><td>17 میلی گرم</td></tr>
          <tr><td>پتاسیم</td><td>18 میلی گرم</td></tr>
          <tr><td>سدیم</td><td>19 میلی گرم</td></tr>
          <tr><td>روی</td><td>20 میلی گرم</td></tr>
          <tr><td>مس</td><td>21 میلی گرم</td></tr>
          <tr><td>منگنز</td><td>22 میلی گرم</td></tr>
          <tr><td>سلنیم</td><td>23 میکروگرم</td></tr>
        </tbody></table>
        """
        parsed = OomaFoodImportService.parse_detail(content)
        self.assertEqual(len(parsed["micronutrients"]), len(NutritionFoodItem.MICRONUTRIENT_FIELDS))
        self.assertEqual(parsed["micronutrients"]["vitamin_e_mg"], Decimal("3"))
        self.assertEqual(parsed["micronutrients"]["folate_b9_mcg"], Decimal("12"))
        self.assertEqual(parsed["micronutrients"]["vitamin_b12_mcg"], Decimal("0.13"))
        self.assertEqual(parsed["micronutrients"]["phosphorus_mg"], Decimal("17"))

    def test_build_food_maps_group_and_tags(self):
        group = _group_by_key("salad")
        with patch.object(OomaFoodImportService, "_fetch", return_value=DETAIL_HTML):
            payload = OomaFoodImportService.build_food(
                name="سالاد الویه", slug="سالاد-الویه", group=group, delay=0
            )
        self.assertEqual(payload["category"], NutritionFoodItem.Category.VEGETABLE)
        self.assertEqual(payload["plan_role"], NutritionFoodItem.PlanRole.VEGETABLE)
        self.assertEqual(payload["meal_slots"], ["lunch", "dinner"])
        self.assertEqual(payload["external_source"], "ooma")
        self.assertEqual(payload["external_record_id"], "سالاد-الویه")
        self.assertFalse(payload["is_active"])
        self.assertFalse(payload["is_reviewed"])
        self.assertEqual(payload["auto_plan_status"], NutritionFoodItem.AutoPlanStatus.PENDING)
        self.assertEqual(payload["micronutrients"]["calcium_mg"], "19.05")
        self.assertEqual(payload["micronutrients"]["vitamin_b12_mcg"], "0.17")
        self.assertEqual(payload["micronutrients"]["phosphorus_mg"], "66.95")

    def test_alcoholic_beverages_are_excluded_from_automatic_plans(self):
        group = _group_by_key("beverages")
        with patch.object(OomaFoodImportService, "_fetch", return_value=DETAIL_HTML):
            alcoholic = OomaFoodImportService.build_food(
                name="نوشیدنی الکلی، جین با خلوص الکل 90",
                slug="نوشیدنی-الکلی",
                group=group,
                delay=0,
            )
            non_alcoholic = OomaFoodImportService.build_food(
                name="شراب بدون الکل",
                slug="شراب-بدون-الکل",
                group=group,
                delay=0,
            )
        self.assertEqual(alcoholic["plan_role"], NutritionFoodItem.PlanRole.EXCLUDED)
        self.assertEqual(non_alcoholic["plan_role"], NutritionFoodItem.PlanRole.BEVERAGE)


class OomaAutoTaggingTests(SimpleTestCase):
    def _tags(self, name, group_key):
        return OomaFoodImportService._exclusions(name, _group_by_key(group_key))

    def test_name_tokens_do_not_leak_across_words(self):
        # "شیرازی" must not be read as "شیر" (milk).
        self.assertEqual(self._tags("سالاد شیرازی", "salad"), [])

    def test_egg_and_dairy_are_detected(self):
        tags = self._tags("نیمرو با پنیر", "nimroo")
        self.assertIn("eggs", tags)
        self.assertIn("dairy", tags)

    def test_kebab_group_defaults_to_red_meat(self):
        tags = self._tags("کباب کوبیده", "kabab")
        self.assertIn("red_meat", tags)
        self.assertEqual(OomaFoodImportService._dietary_patterns(tags), ["omnivore"])

    def test_vegetarian_dish_keeps_vegetarian_pattern(self):
        tags = self._tags("خورشت کدو", "khoresht")
        self.assertNotIn("red_meat", tags)
        self.assertIn("vegetarian", OomaFoodImportService._dietary_patterns(tags))

    def test_fish_uses_pescatarian_pattern(self):
        tags = self._tags("ماهی قزل آلا", "kabab")
        self.assertIn("fish", tags)
        self.assertEqual(
            OomaFoodImportService._dietary_patterns(tags),
            ["omnivore", "pescatarian", "mediterranean"],
        )

    def test_meats_are_not_tagged_as_vegetarian_and_fish_overrides_duck_token(self):
        duck_tags = self._tags("اردک", "meats")
        self.assertIn("poultry", duck_tags)
        self.assertEqual(OomaFoodImportService._dietary_patterns(duck_tags), ["omnivore"])
        fish_tags = self._tags("اردک ماهی", "meats")
        self.assertIn("fish", fish_tags)
        self.assertNotIn("poultry", fish_tags)

    def test_duplicate_names_normalize_persian_arabic_letters_and_punctuation(self):
        normalize = OomaFoodImportService.normalize_identity
        self.assertEqual(normalize("آجیل،‌ مخلوط"), normalize("آجیل مخلوط"))
        self.assertEqual(normalize("لوبياى سويا"), normalize("لوبیای سویا"))


class OomaVariantParsingTests(SimpleTestCase):
    def test_separate_preparation_tables_are_returned_as_separate_variants(self):
        content = """
        <article>
          <div class="span6">
            <table><caption>جدول ارزش غذایی ارزن خام</caption><tbody>
              <tr><td>انرژی (کالری)</td><td>378 کیلوکالری</td></tr>
              <tr><td>کربوهیدرات</td><td>72.85 گرم</td></tr>
              <tr><td>پروتئین</td><td>11.02 گرم</td></tr>
              <tr><td>چربی</td><td>4.22 گرم</td></tr>
              <tr><td>فسفر</td><td>285.00 میلی گرم</td></tr>
            </tbody></table>
          </div>
          <div class="span6">
            <table><caption>جدول ارزش غذایی ارزن پخته شده</caption><tbody>
              <tr><td>انرژی (کالری)</td><td>119 کیلوکالری</td></tr>
              <tr><td>کربوهیدرات</td><td>23.67 گرم</td></tr>
              <tr><td>پروتئین</td><td>3.51 گرم</td></tr>
              <tr><td>چربی</td><td>1.00 گرم</td></tr>
              <tr><td>فسفر</td><td>100.00 میلی گرم</td></tr>
            </tbody></table>
          </div>
        </article>
        """
        variants = OomaFoodImportService.parse_detail_variants(content)
        self.assertEqual(len(variants), 2)
        self.assertEqual(variants[0]["variant_title"], "ارزن خام")
        self.assertEqual(variants[0]["macros"]["calories_kcal"], Decimal("378"))
        self.assertEqual(variants[0]["micronutrients"]["phosphorus_mg"], Decimal("285.00"))
        self.assertEqual(variants[1]["variant_title"], "ارزن پخته شده")
        self.assertEqual(variants[1]["macros"]["calories_kcal"], Decimal("119"))
        self.assertEqual(variants[1]["micronutrients"]["phosphorus_mg"], Decimal("100.00"))


class OomaImportCommandTests(TestCase):
    def _fake_fetch(self, url, *, delay=0.0):
        if "/Foodstuffs/Details/" in url:
            return DETAIL_HTML
        return GROUP_HTML

    def test_command_imports_and_skips_existing(self):
        with patch.object(OomaFoodImportService, "_fetch", side_effect=self._fake_fetch):
            call_command(
                "import_ooma_food_library",
                "--groups", "salad",
                "--delay", "0",
                stdout=StringIO(),
            )
        imported = NutritionFoodItem.objects.get(external_source="ooma", name="سالاد الویه")
        self.assertEqual(imported.name, "سالاد الویه")
        self.assertFalse(imported.is_active)
        self.assertFalse(imported.is_reviewed)
        self.assertIsNone(imported.reviewed_at)
        self.assertEqual(imported.auto_plan_status, NutritionFoodItem.AutoPlanStatus.PENDING)
        self.assertEqual(imported.plan_role, NutritionFoodItem.PlanRole.VEGETABLE)
        self.assertEqual(imported.external_record_id, "سالاد-الویه")
        self.assertEqual(imported.protein_g, Decimal("5.5"))
        self.assertEqual(imported.micronutrients["sodium_mg"], "657.53")
        self.assertEqual(NutritionFoodItem.objects.filter(external_source="ooma").count(), 2)

        with patch.object(OomaFoodImportService, "_fetch", side_effect=self._fake_fetch):
            call_command(
                "import_ooma_food_library",
                "--groups", "salad",
                "--delay", "0",
                stdout=StringIO(),
            )
        self.assertEqual(NutritionFoodItem.objects.filter(external_source="ooma").count(), 2)

    def test_dry_run_does_not_write(self):
        with patch.object(OomaFoodImportService, "_fetch", side_effect=self._fake_fetch):
            call_command(
                "import_ooma_food_library",
                "--groups", "salad",
                "--delay", "0",
                "--dry-run",
                stdout=StringIO(),
            )
        self.assertFalse(NutritionFoodItem.objects.filter(external_source="ooma").exists())

    def test_unknown_group_key_is_rejected(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("import_ooma_food_library", "--groups", "nope", stdout=StringIO())
