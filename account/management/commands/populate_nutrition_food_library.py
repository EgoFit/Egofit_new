from __future__ import annotations

from collections import Counter
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from account.models import NutritionFoodItem
from account.services.nutrition_food_classifier_service import NutritionFoodClassifierService
from account.services.nutrition_food_import_service import (
    API_NINJAS_URL,
    USDA_SEARCH_URL,
    NutritionFoodImportService,
    NutritionProviderError,
)


NINJA_TERMS = (
    ("chicken breast", "protein"),
    ("salmon", "protein"),
    ("brown rice", "carbohydrate"),
    ("banana", "fruit"),
    ("broccoli", "vegetable"),
    ("oats", "carbohydrate"),
    ("greek yogurt", "dairy"),
    ("lentils", "legume"),
    ("apple", "fruit"),
    ("almonds", "fat"),
    ("black beans", "legume"),
    ("potato", "carbohydrate"),
    ("spinach", "vegetable"),
    ("tuna", "protein"),
    ("cottage cheese", "dairy"),
    ("avocado", "fat"),
    ("quinoa", "carbohydrate"),
    ("orange", "fruit"),
    ("whole wheat bread", "carbohydrate"),
    ("egg", "protein"),
)

USDA_SEARCH_TERMS = {
    "protein": (
        "chicken breast", "chicken thigh", "turkey breast", "ground turkey",
        "beef sirloin", "ground beef", "pork tenderloin", "lamb chop",
        "salmon", "tuna", "cod", "tilapia", "shrimp", "trout", "sardine",
        "egg white", "egg", "tofu", "tempeh", "crab", "duck", "bison",
        "halibut", "mackerel", "scallop", "lean beef",
    ),
    "carbohydrate": (
        "white rice cooked", "brown rice cooked", "quinoa cooked", "oatmeal",
        "whole wheat bread", "whole wheat pasta", "spaghetti cooked",
        "sweet potato", "baked potato", "corn cooked", "barley cooked",
        "bulgur cooked", "couscous cooked", "buckwheat cooked", "rye bread",
        "tortilla corn", "pita bread", "millet cooked", "rice noodle",
        "plantain cooked",
    ),
    "fat": (
        "olive oil", "canola oil", "avocado", "almonds", "walnuts",
        "cashews", "pistachios", "peanut butter", "sunflower seeds",
        "chia seeds", "flaxseed", "sesame seeds", "tahini", "butter",
        "pumpkin seeds", "pecans",
    ),
    "vegetable": (
        "broccoli", "spinach", "carrot", "tomato", "cucumber", "bell pepper",
        "romaine lettuce", "cabbage", "kale", "zucchini", "eggplant",
        "mushroom", "onion", "garlic", "green beans", "asparagus", "celery",
        "beet", "pumpkin", "okra", "radish", "cauliflower", "brussels sprouts",
        "artichoke",
    ),
    "fruit": (
        "apple", "banana", "orange", "grapes", "strawberry", "blueberry",
        "raspberry", "mango", "pineapple", "pear", "peach", "plum",
        "watermelon", "cantaloupe", "kiwi", "pomegranate", "cherry", "fig",
        "dates", "blackberry", "papaya", "lemon",
    ),
    "dairy": (
        "milk", "plain yogurt", "greek yogurt", "cottage cheese", "kefir",
        "buttermilk", "cheddar cheese", "mozzarella cheese", "ricotta cheese",
        "parmesan cheese", "goat cheese", "plain skyr",
    ),
    "legume": (
        "lentils cooked", "chickpeas cooked", "black beans cooked",
        "kidney beans cooked", "pinto beans cooked", "navy beans cooked",
        "green peas cooked", "edamame", "soybeans cooked", "split peas cooked",
        "fava beans cooked", "white beans cooked",
    ),
    "beverage": (
        "black coffee", "green tea", "orange juice", "soy milk unsweetened",
        "coconut water", "tomato juice", "whole milk", "whey protein shake",
    ),
    "mixed": (
        "chicken soup", "vegetable soup", "lentil soup", "beef stew",
        "vegetable stew", "chicken curry", "chicken salad", "tuna salad",
        "pasta salad", "vegetable omelet", "beef chili", "chicken casserole",
        "lasagna", "bean burrito", "vegetable curry", "chicken sandwich",
        "rice and beans", "lentil stew", "tomato soup", "minestrone soup",
    ),
}

CATEGORY_WEIGHTS = {
    "protein": 0.17,
    "carbohydrate": 0.15,
    "fat": 0.09,
    "vegetable": 0.145,
    "fruit": 0.14,
    "dairy": 0.09,
    "legume": 0.105,
    "beverage": 0.04,
    "mixed": 0.07,
}


class Command(BaseCommand):
    help = "Populate the nutrition food library from USDA FoodData Central and API Ninjas."

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.incomplete_provider_rows = 0

    def add_arguments(self, parser):
        parser.add_argument(
            "--target",
            type=int,
            default=300,
            help="Desired total number of foods in MySQL (existing foods are preserved).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and prepare records without writing them to MySQL.",
        )

    def handle(self, *args, **options):
        target = options["target"]
        if target < 1:
            raise CommandError("--target must be at least 1.")
        if not settings.USDA_FDC_API_KEY:
            raise CommandError("USDA_FDC_API_KEY must be configured.")
        if "mysql" not in settings.DATABASES["default"]["ENGINE"]:
            raise CommandError("This population command is intended for the configured MySQL database.")

        initial_count = NutritionFoodItem.objects.count()
        if initial_count >= target:
            self.stdout.write(self.style.SUCCESS(f"Library already contains {initial_count} foods."))
            return

        needed = target - initial_count
        self.stdout.write(f"MySQL currently has {initial_count} foods; preparing {needed} more.")

        rows = self._ninja_rows(limit=min(20, needed))
        rows = self._deduplicate_rows(rows)
        if len(rows) > needed:
            rows = rows[:needed]
        remaining = needed - len(rows)
        if remaining:
            rows.extend(self._usda_rows(remaining, rows))

        rows = self._deduplicate_rows(rows)
        if len(rows) < needed:
            self.stderr.write(
                self.style.WARNING(
                    f"Providers supplied only {len(rows)} complete, distinct rows; target is {needed}."
                )
            )
        if not rows:
            raise CommandError("No complete, distinct nutrition records were returned by the providers.")

        translated = self._translate_names(rows)
        existing_names = {
            value.casefold()
            for value in NutritionFoodItem.objects.values_list("name", flat=True)
            if value
        }
        objects = []
        duplicate_names_skipped = 0
        imported_at = timezone.now()
        for row, translated_name in zip(rows, translated):
            name_en = str(row.get("name_en") or "").strip()[:120]
            name = (translated_name or name_en).strip()[:120]
            if not name:
                duplicate_names_skipped += 1
                continue
            if name.casefold() in existing_names:
                duplicate_names_skipped += 1
                continue
            existing_names.add(name.casefold())
            note = (
                "نام/ورودی از API Ninjas؛ مقادیر کامل تغذیه‌ای از USDA FoodData Central."
                if row.get("external_source") == "api_ninjas"
                else "مقادیر تغذیه‌ای در مبنای ۱۰۰ گرم از USDA FoodData Central."
            )
            if not translated_name:
                note += " ترجمه خودکار در دسترس نبود؛ نام انگلیسی حفظ شد."
            food = NutritionFoodItem(
                    name=name,
                    name_en=name_en,
                    category=row["category"],
                    serving_description="100 g",
                    serving_grams=Decimal("100"),
                    note=note[:240],
                    calories_kcal=Decimal(row["calories_kcal"]),
                    protein_g=Decimal(row["protein_g"]),
                    carbs_g=Decimal(row["carbs_g"]),
                    fat_g=Decimal(row["fat_g"]),
                    fiber_g=Decimal(row["fiber_g"]),
                    micronutrients=row.get("micronutrients") or {},
                    evidence_sources=(
                        f"USDA FoodData Central · FDC {row['external_record_id']}"
                        if row.get("external_source") == "usda"
                        else f"API Ninjas + USDA FoodData Central · {row['external_record_id']}"
                    ),
                    source=NutritionFoodItem.Source.IMPORT,
                    external_source=row["external_source"],
                    external_record_id=row["external_record_id"],
                    external_data_type=row.get("external_data_type", "")[:40],
                    source_imported_at=imported_at,
                    is_active=False,
                    is_reviewed=False,
                )
            for field, value in NutritionFoodClassifierService.classify(food).items():
                setattr(food, field, value)
            objects.append(food)

        if not objects:
            raise CommandError("All prepared rows conflict with existing food names.")
        if options["dry_run"]:
            self.stdout.write(
                f"Dry run: {len(objects)} rows ready; "
                f"USDA={sum(x.external_source == 'usda' for x in objects)}, "
                f"API Ninjas+USDA={sum(x.external_source == 'api_ninjas' for x in objects)}, "
                f"skipped duplicates/blank names={duplicate_names_skipped}, "
                f"incomplete provider rows skipped={self.incomplete_provider_rows}, "
                f"requiring review={len(objects)}."
            )
            return

        with transaction.atomic():
            NutritionFoodItem.objects.bulk_create(objects, batch_size=100, ignore_conflicts=True)
        final_count = NutritionFoodItem.objects.count()
        self.stdout.write(
            self.style.SUCCESS(
                f"MySQL food library now contains {final_count} records "
                f"({max(final_count - initial_count, 0)} added)."
            )
        )
        self.stdout.write(f"Imported rows remain inactive and unreviewed: {len(objects)} require review.")
        self.stdout.write(f"Incomplete provider rows skipped: {self.incomplete_provider_rows}.")
        if final_count < target:
            self.stderr.write(
                self.style.WARNING(
                    "The provider returned fewer unique complete records than requested; rerun to top up."
                )
            )

    def _ninja_rows(self, *, limit):
        if not settings.API_NINJAS_IMPORT_ENABLED or not settings.API_NINJAS_KEY or limit <= 0:
            self.stdout.write("API Ninjas is unavailable or disabled; using USDA for all new rows.")
            return []
        query = ", ".join(f"100g {term}" for term, _category in NINJA_TERMS)
        try:
            payload = NutritionFoodImportService._get_json(
                API_NINJAS_URL.rsplit("/", 1)[0] + "/nutrition",
                params={"query": query},
                headers={"X-Api-Key": settings.API_NINJAS_KEY},
            )
        except NutritionProviderError as exc:
            self.stderr.write(self.style.WARNING(f"API Ninjas batch unavailable: {exc}"))
            return []

        records = payload if isinstance(payload, list) else []
        rows = []
        for index, record in enumerate(records[:limit]):
            if not isinstance(record, dict):
                self.incomplete_provider_rows += 1
                continue
            try:
                normalized = NutritionFoodImportService._normalize_ninja_with_usda(record)
            except NutritionProviderError:
                self.incomplete_provider_rows += 1
                continue
            if index < len(NINJA_TERMS):
                normalized["category"] = NINJA_TERMS[index][1]
            else:
                normalized["category"] = self._infer_category(normalized.get("name_en", ""))
            rows.append(normalized)
        self.stdout.write(f"API Ninjas yielded {len(rows)} records with complete USDA nutrition values.")
        return rows

    def _usda_rows(self, limit, already_selected):
        weights = CATEGORY_WEIGHTS
        raw_quotas = {category: limit * weight for category, weight in weights.items()}
        quotas = {category: int(value) for category, value in raw_quotas.items()}
        for category in sorted(weights, key=lambda key: raw_quotas[key] - quotas[key], reverse=True):
            if sum(quotas.values()) >= limit:
                break
            quotas[category] += 1

        selected = []
        category_counts = Counter()
        seen_ids = {
            str(value)
            for value in NutritionFoodItem.objects.exclude(external_record_id__isnull=True)
            .values_list("external_record_id", flat=True)
        }
        seen_ids.update(str(row.get("external_record_id")) for row in already_selected)
        seen_ids.update(
            str(row.get("external_record_id", "")).removeprefix("usda-fallback:")
            for row in already_selected
            if row.get("external_source") == "api_ninjas"
        )
        seen_names = {
            str(value).casefold()
            for value in NutritionFoodItem.objects.exclude(name_en="")
            .values_list("name_en", flat=True)
        }
        seen_names.update(str(row.get("name_en") or "").casefold() for row in already_selected)
        attempted_ids = set()
        search_cache = {}

        def search(category, term):
            key = (category, term)
            if key not in search_cache:
                try:
                    search_cache[key] = self._search_usda(term)
                except NutritionProviderError as exc:
                    raise CommandError(f"USDA search failed: {exc}") from None
            return search_cache[key]

        def try_candidate(category, food):
            fdc_id = str(food.get("fdcId") or "").strip()
            description = str(food.get("description") or "").strip()[:120]
            if not fdc_id.isdigit() or fdc_id in seen_ids or fdc_id in attempted_ids or not description:
                return
            attempted_ids.add(fdc_id)
            data = self._from_search_summary(food, fdc_id)
            if data is None:
                try:
                    data = NutritionFoodImportService._get_usda_food(fdc_id)
                except NutritionProviderError as exc:
                    if exc.status_code == 422:
                        self.incomplete_provider_rows += 1
                    return
            name_key = str(data.get("name_en") or description).casefold()
            if name_key in seen_names:
                return
            seen_ids.add(fdc_id)
            seen_names.add(name_key)
            selected.append(
                {
                    **data,
                    "category": category,
                }
            )
            category_counts[category] += 1
            if len(attempted_ids) % 50 == 0:
                self.stdout.write(
                    f"Checked {len(attempted_ids)} USDA candidates; "
                    f"accepted {len(selected)} of {limit}."
                )

        for category, terms in USDA_SEARCH_TERMS.items():
            for term in terms:
                if category_counts[category] >= quotas[category] or len(selected) >= limit:
                    break
                for food in search(category, term):
                    if category_counts[category] >= quotas[category] or len(selected) >= limit:
                        break
                    try_candidate(category, food)

        if len(selected) < limit:
            for category, terms in USDA_SEARCH_TERMS.items():
                for term in terms:
                    if len(selected) >= limit:
                        break
                    for food in search(category, term):
                        if len(selected) >= limit:
                            break
                        try_candidate(category, food)

        self.stdout.write(
            f"USDA supplied {len(selected)} complete records across "
            f"{len(category_counts)} categories (requested {limit})."
        )
        return selected

    @staticmethod
    def _search_usda(query):
        data = NutritionFoodImportService._get_json(
            USDA_SEARCH_URL,
            params={
                "api_key": settings.USDA_FDC_API_KEY,
                "query": query,
                "pageSize": 40,
                "pageNumber": 1,
                "dataType": ["Foundation", "SR Legacy", "Survey"],
            },
        )
        foods = data.get("foods", []) if isinstance(data, dict) else []
        return [food for food in foods if isinstance(food, dict)]

    @staticmethod
    def _from_search_summary(food, fdc_id):
        nutrients = food.get("foodNutrients") or []
        values = NutritionFoodImportService._normalize_usda_nutrients(nutrients)
        if any(
            key not in values
            for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")
        ):
            return None
        return {
            "external_source": "usda",
            "external_record_id": str(fdc_id),
            "external_data_type": str(food.get("dataType") or "")[:40],
            "name_en": str(food.get("description") or "").strip()[:120],
            "serving_description": "100 g",
            **values,
        }

    @staticmethod
    def _infer_category(name):
        value = str(name or "").casefold()
        for category, terms in USDA_SEARCH_TERMS.items():
            if any(term.split()[0] in value for term in terms):
                return category
        return "other"

    def _translate_names(self, rows):
        names = [str(row.get("name_en") or "").strip()[:120] for row in rows]
        translations = [""] * len(names)
        start = 0
        while start < len(names):
            end = start
            length = 0
            while end < len(names) and length + len(names[end]) + 1 <= 280:
                length += len(names[end]) + 1
                end += 1
            if end == start:
                end += 1
            try:
                translated = NutritionFoodImportService.translate_to_persian(
                    "\n".join(names[start:end])
                )
            except NutritionProviderError as exc:
                self.stderr.write(
                    self.style.WARNING(
                        f"Google Translate is rate-limited or unavailable ({exc.status_code}); "
                        "untranslated names will remain in English."
                    )
                )
                return translations
            parts = [part.strip() for part in translated.splitlines() if part.strip()]
            if len(parts) != end - start:
                self.stderr.write(
                    self.style.WARNING("Google Translate did not preserve batch rows; using English names.")
                )
                return [""] * len(names)
            translations[start:end] = parts
            start = end
        return translations

    @staticmethod
    def _deduplicate_rows(rows):
        seen = set()
        result = []
        for row in rows:
            key = (row.get("external_source"), row.get("external_record_id"))
            if not key[0] or not key[1] or key in seen:
                continue
            seen.add(key)
            result.append(row)
        return result
