from __future__ import annotations

import re
from collections import Counter

from django.db import transaction

from account.domain.nutrition_food_tags import (
    CUISINE_TAG_KEYS,
    CUISINE_TAG_CHOICES,
    DIETARY_PATTERN_TAG_KEYS,
    DIETARY_PATTERN_TAG_CHOICES,
    EXCLUSION_TAG_KEYS,
    EXCLUSION_TAG_CHOICES,
    GOAL_TAG_KEYS,
    GOAL_TAG_CHOICES,
    MEAL_SLOT_KEYS,
    MEAL_SLOT_CHOICES,
    SOMATOTYPE_TAG_KEYS,
    SOMATOTYPE_TAG_CHOICES,
)


EXCLUSION_KEYWORDS = (
    ("dairy", (
        "milk", "cheese", "yogurt", "yoghurt", "butter", "buttermilk", "cream", "curd",
        "kefir", "whey", "ghee", "custard", "mozzarella", "cheddar", "parmesan", "ricotta",
        "skyr", "feta", "ice cream", "milk chocolate",
        "شیر", "ماست", "پنیر", "خامه", "کشک", "دوغ", "بستنی", "کره", "سرشیر", "خامه ترش",
    )),
    ("gluten", (
        "wheat", "bread", "pasta", "spaghetti", "macaroni", "noodle", "barley", "rye",
        "couscous", "bulgur", "cracker", "cookie", "cake", "biscuit", "cereal", "flour",
        "croissant", "bagel", "pizza", "lasagna", "pastry", "muffin", "pancake", "waffle",
        "tortilla", "breaded",
        "نان", "ماکارونی", "رشته", "اسپاگتی", "لازانیا", "آرد", "ویفر", "کیک", "بیسکویت",
        "پاستا", "سمولینا", "جو", "گندم", "چاودار", "بلغور", "خمیر", "پیتزا", "کروسان",
    )),
    ("grains", (
        "rice", "corn", "quinoa", "oat", "oatmeal", "millet", "buckwheat", "teff",
        "sorghum", "polenta", "grits", "wheat", "barley", "rye", "couscous", "bulgur",
        "bread", "pasta", "noodle", "tortilla", "cereal", "flour",
        "برنج", "ذرت", "کینوا", "جو دوسر", "جو", "ارزن", "گندم سیاه", "بلغور",
        "نان", "ماکارونی", "رشته", "آرد", "غله",
    )),
    ("nuts", (
        "almond", "walnut", "pistachio", "hazelnut", "cashew", "pecan", "peanut", "nut",
        "sesame", "tahini", "pine nut", "macadamia", "chestnut", "seed", "sunflower",
        "flaxseed", "chia", "آجیل",
        "گردو", "بادام", "پسته", "فندق", "کنجد", "بادام زمینی", "هسته", "بادام هندی",
        "تخم کدو", "تخم آفتابگردان", "سیاه دانه",
    )),
    ("eggs", (
        "egg", "omelet", "omelette", "mayonnaise", "mayo", "meringue",
        "تخم مرغ", "نیمرو", "املت", "مایونز", "مایونیز",
    )),
    ("poultry", (
        "chicken", "turkey", "duck", "hen", "drumstick",
        "مرغ", "جوجه", "بوقلمون", "مرغابی",
    )),
    ("red_meat", (
        "beef", "lamb", "mutton", "veal", "steak", "meat", "meatball", "bison", "goat",
        "sausage",
        "گوشت", "گوسفند", "گوساله", "کباب", "استیک", "چرخ کرده", "فیله", "ماهیچه", "کوفته",
        "قورمه", "قیمه",
    )),
    ("fish", (
        "fish", "salmon", "tuna", "cod", "tilapia", "trout", "sardine", "mackerel",
        "halibut", "anchovy", "herring", "caviar",
        "ماهی", "سالمون", "قزل", "ساردین", "کیلکا", "تن ماهی", "هالیبوت",
    )),
    ("shellfish", (
        "shrimp", "prawn", "crab", "lobster", "clam", "oyster", "mussel", "scallop",
        "squid", "octopus", "shellfish",
        "میگو", "صدف", "خرچنگ", "لوبستر", "ماهی مرکب", "اسکالوپ",
    )),
    ("soy", (
        "soy", "soya", "tofu", "edamame", "tempeh", "soybean", "miso",
        "سویا", "توفو", "ادامامه", "میسو",
    )),
    ("pork", (
        "pork", "bacon", "ham", "prosciutto", "lard",
        "خوک", "ژامبون", "بیکن",
    )),
    ("legumes", (
        "lentil", "bean", "chickpea", "pea", "fava", "mung", "split pea",
        "عدس", "لوبیا", "نخود", "باقلا", "ماش", "لپه", "نخودچی",
    )),
    ("added_sugar", (
        "sugar", "syrup", "honey", "jam", "jelly", "candy", "chocolate", "cake",
        "cookie", "biscuit", "dessert", "pastry", "soda", "soft drink", "cola",
        "lemonade", "sweetened", "شکر", "شربت", "عسل", "مربا", "آب نبات", "شکلات",
        "کیک", "بیسکویت", "دسر", "نوشابه", "لیموناد", "شیرین",
    )),
)

BREAKFAST_KEYWORDS = (
    "oat", "oatmeal", "cereal", "granola", "muesli", "porridge", "toast", "bread",
    "pancake", "waffle", "yogurt", "yoghurt", "milk", "egg", "omelet", "omelette",
    "honey", "jam", "butter", "cheese", "جو دوسر", "برشتوک", "غله", "نان", "تخم مرغ",
    "نیمرو", "املت", "پنیر", "ماست", "شیر", "عسل", "مربا", "کره", "حلوا",
)
SNACK_KEYWORDS = (
    "nut", "almond", "walnut", "pistachio", "cashew", "peanut", "seed", "fruit",
    "apple", "banana", "orange", "berry", "date", "raisin", "fig", "chocolate",
    "cookie", "cake", "dessert", "ice cream", "smoothie", "juice", "yogurt",
    "آجیل", "میوه", "سیب", "موز", "خرما", "کشمش", "انجیر", "شکلات", "کیک", "شیرینی",
    "بستنی", "دسر", "آبمیوه", "میان وعده", "ماست",
)
MAIN_DISH_KEYWORDS = (
    "rice", "pasta", "stew", "soup", "kebab", "curry", "casserole", "lasagna", "pizza",
    "burger", "sandwich", "salad", "roast", "grilled", "chicken", "beef", "fish",
    "لوبیا پلو", "پلو", "خورشت", "خورش", "آش", "کباب", "کوکو", "دیزی", "ته چین", "قیمه",
    "قورمه", "کوفته", "دلمه", "ماکارونی", "سوپ", "سالاد", "نان و پنیر",
)

MAIN_CARB_KEYWORDS = (
    "rice", "pasta", "spaghetti", "macaroni", "noodle", "potato", "bread", "tortilla",
    "quinoa", "bulgur", "couscous", "برنج", "ماکارونی", "رشته", "سیب زمینی", "نان",
    "جو", "بلغور", "کینوا",
)

BREAKFAST_FAT_KEYWORDS = (
    "avocado", "butter", "ghee", "nut butter", "almond butter", "peanut butter",
    "chia", "flax", "coconut", "cream cheese", "آووکادو", "کره", "گی", "خامه",
    "پنیر خامه‌ای", "نارگیل", "تخم کتان", "چیا", "کره بادام زمینی",
)

BREAKFAST_VEGETABLE_KEYWORDS = (
    "spinach", "tomato", "cucumber", "mushroom", "pepper", "lettuce", "kale",
    "اسفناج", "گوجه", "خیار", "قارچ", "فلفل", "کاهو", "کلم",
)

PLANT_BREAKFAST_PROTEIN_KEYWORDS = (
    "tofu", "tempeh", "soy yogurt", "seitan", "edamame",
    "توفو", "تمپه", "ماست سویا", "سویا", "ادامامه",
)

PRE_WORKOUT_KEYWORDS = (
    "banana", "date", "raisin", "toast", "bread", "sports drink",
    "isotonic", "electrolyte", "coffee", "caffeine", "موز", "خرما", "کشمش", "نان",
    "تست", "نوشیدنی ورزشی", "ایزوتونیک", "الکترولیت", "قهوه", "کافئین",
)

POST_WORKOUT_KEYWORDS = (
    "protein powder", "whey", "recovery drink", "sports drink", "isotonic", "milk",
    "yogurt", "rice", "potato", "bread", "banana", "date", "juice",
    "مکمل پروتئین", "پروتئین وی", "نوشیدنی بازیابی", "شیر", "ماست", "برنج",
    "سیب زمینی", "نان", "موز", "خرما", "آبمیوه",
)

DENYLIST_KEYWORDS = (
    "الکل", "شراب", "ویسکی", "آبجو", "عرق", "لیکور", "wine", "beer", "whiskey",
    "vodka", "rum", "liquor", "alcohol",
    "ادویه", "فلفل سیاه", "سس", "رب", "سرکه", "آبلیمو", "خردل", "کچاپ",
    "mayonnaise", "mayo", "spice", "seasoning", "sauce", "vinegar", "ketchup", "mustard",
    "پودر آب مرغ", "پودر سوپ", "بویون", "مکعب آب مرغ", "bouillon", "broth powder",
    "stock powder", "soup mix",
    "آب نبات", "شکلات", "شیرینی", "کیک", "بیسکویت", "دسر", "بستنی", "candy",
    "chocolate", "cake", "cookie", "dessert", "ice cream", "pastry", "sweet",
    "غذای کودک", "baby food", "جایگزین وعده", "meal replacement", "formula",
    "نوشابه", "کولا", "لیموناد", "شربت", "soda", "soft drink", "cola", "lemonade", "syrup",
)

PLAIN_WATER_KEYWORDS = ("آب معدنی", "آب آشامیدنی", "mineral water", "drinking water", "water")
RAW_INGREDIENT_KEYWORDS = ("خام", "raw", "uncooked")

CATEGORY_NAME_OVERRIDES = {
    "ادویه، فلفل، سیاه": "other",
    "برنج، سیاه، غنی نشده، خام": "carbohydrate",
    "آلو، سیاه، با پوست، خام": "fruit",
    "نوشیدنی الکلی، شراب، آشپزی": "beverage",
    "آب نبات، شکلات شیری": "other",
    "آب نبات، شکلات شیری، با بادام": "other",
    "پودر آب مرغ": "other",
    "پودر سوپ رشته فرنگی": "other",
    "پودر سوپ رشته فرنگی و گوشت گاو": "other",
}

CATEGORY_PREFIX_RULES = (
    ("غذای کودک", None, "other"),
    ("برنج", "beverage", "carbohydrate"),
    ("آلو", "beverage", "fruit"),
    ("ادویه", "beverage", "other"),
    ("فلفل", "beverage", "other"),
    ("آب نبات", "dairy", "other"),
    ("پودر سوپ", "mixed", "other"),
    ("پودر آب مرغ", "mixed", "other"),
)

PRE_WORKOUT_MAX_FAT_G = 5.0
PRE_WORKOUT_MAX_FIBER_G = 4.0
PRE_WORKOUT_MIN_CARBS_G = 10.0
POST_WORKOUT_MIN_PROTEIN_G = 10.0
POST_WORKOUT_MAX_FAT_G = 10.0

PERSIAN_CUISINE_KEYWORDS = (
    "پلو", "خورشت", "خورش", "آش", "کباب", "کوکو", "دیزی", "ته چین", "نیمرو", "حلیم",
    "شله", "دمپختک", "زرشک", "فسنجان", "قورمه", "قیمه", "کوفته", "دلمه", "کله پاچه",
    "میرزا قاسمی", "سالاد شیرازی", "ماست و خیار", "بورانی", "کشک بادمجان", "آبگوشت",
    "حلوا", "فرنی", "شله زرد", "رنگینک", "باقالی", "لوبیا پلو", "سبزی پلو", "عدس پلو",
)
MEDITERRANEAN_CUISINE_KEYWORDS = (
    "olive", "olive oil", "feta", "hummus", "falafel", "whole wheat", "salmon",
    "lentil", "chickpea", "tomato", "cucumber", "yogurt", "زیتون", "روغن زیتون", "عدس",
    "نخود", "گوجه", "خیار", "ماست",
)
ASIAN_CUISINE_KEYWORDS = (
    "rice", "soy", "tofu", "noodle", "sushi", "ginger", "sesame", "teriyaki", "miso",
    "برنج", "سویا", "توفو", "رشته", "زنجبیل", "کنجد",
)
WESTERN_CUISINE_KEYWORDS = (
    "bread", "burger", "pizza", "cereal", "pasta", "sandwich", "cake", "cookie",
    "cheese", "fries", "نان", "برگر", "پیتزا", "ماکارونی", "کیک", "بیسکویت",
)


class NutritionFoodTagService:
    """Suggest compatibility tags for a nutrition food item from its name and macros."""

    @classmethod
    def label(cls, food) -> dict:
        text = cls._combined_text(food)
        tokens = cls._tokenize(text)
        per100 = cls._macros_per_100g(food)
        exclusions = cls._exclusion_tags(text, tokens, food)
        category = cls.normalized_category(food)
        return {
            "meal_slots": cls._meal_slots(text, tokens, food),
            "dietary_patterns": cls._dietary_patterns(
                exclusions,
                per100,
                category=category,
                plan_role=str(getattr(food, "plan_role", "") or ""),
            ),
            "goal_tags": cls._goal_tags(per100, food),
            "exclusion_tags": exclusions,
            "cuisine_tags": cls._cuisine_tags(text, tokens),
            "somatotype_tags": cls._somatotype_tags(per100),
        }

    @classmethod
    def label_library(
        cls,
        queryset=None,
        *,
        dry_run: bool = False,
        only_empty: bool = False,
        merge: bool = False,
    ) -> dict:
        from account.models import NutritionFoodItem

        queryset = queryset if queryset is not None else NutritionFoodItem.objects.all()
        fields = ("meal_slots", "dietary_patterns", "goal_tags", "exclusion_tags", "cuisine_tags", "somatotype_tags")
        choices_by_field = {
            "meal_slots": MEAL_SLOT_CHOICES,
            "dietary_patterns": DIETARY_PATTERN_TAG_CHOICES,
            "goal_tags": GOAL_TAG_CHOICES,
            "exclusion_tags": EXCLUSION_TAG_CHOICES,
            "cuisine_tags": CUISINE_TAG_CHOICES,
            "somatotype_tags": SOMATOTYPE_TAG_CHOICES,
        }
        stats = {
            "total": 0,
            "changed": 0,
            "distribution": {name: Counter() for name in fields},
        }
        changed = 0
        with transaction.atomic():
            for food in queryset.select_for_update().iterator():
                labels = cls.label(food)
                if only_empty:
                    for name in fields:
                        if getattr(food, name):
                            labels[name] = list(getattr(food, name))
                elif merge:
                    labels = cls._merge_labels(food, labels, fields, choices_by_field)
                stats["total"] += 1
                if any(getattr(food, name) != labels[name] for name in fields):
                    changed += 1
                for name in fields:
                    setattr(food, name, labels[name])
                    for value in labels[name]:
                        stats["distribution"][name][value] += 1
                if not dry_run:
                    food.save(update_fields=[*fields, "updated_at"])
        stats["changed"] = changed
        return stats

    @classmethod
    def _merge_labels(cls, food, labels, fields, choices_by_field):
        """Union new labels with existing ones without discarding manual tags."""
        exclusions = set(labels["exclusion_tags"]) | set(getattr(food, "exclusion_tags", []) or [])
        merged = dict(labels)
        for name in fields:
            existing = list(getattr(food, name) or [])
            if name == "dietary_patterns":
                values = list(dict.fromkeys([*existing, *labels[name]]))
                if {"red_meat", "poultry", "pork", "fish", "shellfish"} & exclusions:
                    values = [value for value in values if value not in {"vegan", "vegetarian"}]
                if {"dairy", "eggs"} & exclusions:
                    values = [value for value in values if value != "vegan"]
                merged[name] = cls._ordered_values(values, choices_by_field[name])
            elif name == "exclusion_tags":
                merged[name] = cls._ordered_values(exclusions, choices_by_field[name])
            else:
                merged[name] = cls._ordered_values(
                    [*existing, *labels[name]], choices_by_field[name]
                )
        return merged

    @staticmethod
    def _ordered_values(values, choices):
        keys = [value for value, _label in choices]
        present = set(values)
        return [key for key in keys if key in present]

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _combined_text(food) -> str:
        parts = [str(getattr(food, "name", "") or ""), str(getattr(food, "name_en", "") or "")]
        return " ".join(parts).casefold().replace("\u200c", " ")

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        return {token for token in re.findall(r"\w+", text) if token}

    @staticmethod
    def _matches(keyword: str, text: str, tokens: set[str]) -> bool:
        keyword = " ".join(keyword.replace("\u200c", " ").split()).casefold()
        if not keyword:
            return False
        if " " in keyword:
            return keyword in text
        return keyword in tokens or f"{keyword}s" in tokens or f"{keyword}es" in tokens

    @classmethod
    def _matched_tags(cls, keywords_table, text, tokens) -> set[str]:
        found = set()
        for tag, keywords in keywords_table:
            if any(cls._matches(keyword, text, tokens) for keyword in keywords):
                found.add(tag)
        return found

    @classmethod
    def _matches_any(cls, keywords, text, tokens) -> bool:
        return any(cls._matches(keyword, text, tokens) for keyword in keywords)

    @staticmethod
    def normalized_category(food) -> str:
        """Return the category after the small set of reviewed corrections."""
        name = " ".join(str(getattr(food, "name", "") or "").split())
        category = str(getattr(food, "category", "") or "")
        if name in CATEGORY_NAME_OVERRIDES:
            return CATEGORY_NAME_OVERRIDES[name]
        for prefix, required_category, target in CATEGORY_PREFIX_RULES:
            if name.startswith(prefix) and (required_category is None or category == required_category):
                return target
        return category

    @classmethod
    def is_denylisted(cls, food) -> bool:
        text = cls._combined_text(food)
        tokens = cls._tokenize(text)
        return cls._matches_any(DENYLIST_KEYWORDS, text, tokens)

    @classmethod
    def _exclusion_tags(cls, text, tokens, food) -> list[str]:
        tags = cls._matched_tags(EXCLUSION_KEYWORDS, text, tokens)
        category = str(getattr(food, "category", "") or "")
        if category == "dairy":
            tags.add("dairy")
        elif category == "legume":
            tags.add("legumes")
        return [tag for tag in EXCLUSION_TAG_KEYS if tag in tags]

    @classmethod
    def _meal_slots(cls, text, tokens, food) -> list[str]:
        if cls._matches_any(DENYLIST_KEYWORDS, text, tokens):
            return []
        if cls._matches_any(PLAIN_WATER_KEYWORDS, text, tokens):
            return []

        category = cls.normalized_category(food)
        per100 = cls._macros_per_100g(food)
        slots = set()

        if cls._matches_any(BREAKFAST_KEYWORDS, text, tokens):
            slots.add("breakfast")
        if cls._matches_any(BREAKFAST_FAT_KEYWORDS, text, tokens):
            slots.add("breakfast")
        if cls._matches_any(BREAKFAST_VEGETABLE_KEYWORDS, text, tokens):
            slots.add("breakfast")
        if cls._matches_any(PLANT_BREAKFAST_PROTEIN_KEYWORDS, text, tokens):
            slots.add("breakfast")
        if cls._matches_any(SNACK_KEYWORDS, text, tokens):
            slots.add("snack")
        if cls._matches_any(MAIN_DISH_KEYWORDS, text, tokens):
            slots.update({"lunch", "dinner"})

        if category == "legume":
            slots.update({"breakfast", "lunch", "dinner", "snack"})
        elif category == "vegetable":
            slots.update({"lunch", "dinner"})
        elif category == "fruit":
            slots.update({"breakfast", "snack"})
        elif category == "dairy":
            slots.update({"breakfast", "snack", "post_workout"})
        elif category == "beverage":
            slots.add("snack")
        elif category == "carbohydrate":
            if cls._matches_any(BREAKFAST_KEYWORDS, text, tokens):
                slots.add("breakfast")
            if cls._matches_any(MAIN_CARB_KEYWORDS, text, tokens):
                slots.update({"lunch", "dinner"})
        elif category == "protein":
            slots.update({"lunch", "dinner"})
        elif category == "fat":
            slots.update({"lunch", "dinner", "snack"})
        elif category == "mixed":
            slots.update({"lunch", "dinner"})

        raw_ingredient = cls._matches_any(RAW_INGREDIENT_KEYWORDS, text, tokens)
        if not raw_ingredient or category == "fruit":
            if cls._is_pre_workout_candidate(text, tokens, category, per100):
                slots.add("pre_workout")
            if cls._is_post_workout_candidate(text, tokens, category, per100):
                slots.add("post_workout")
        return [slot for slot in MEAL_SLOT_KEYS if slot in slots]

    @classmethod
    def _is_pre_workout_candidate(cls, text, tokens, category, per100) -> bool:
        if per100["fat_g"] > PRE_WORKOUT_MAX_FAT_G:
            return False
        if cls._matches_any(PRE_WORKOUT_KEYWORDS, text, tokens):
            return True
        if per100["fiber_g"] > PRE_WORKOUT_MAX_FIBER_G:
            return False
        if category == "dairy" and per100["carbs_g"] >= 4:
            return True
        return (
            category in {"carbohydrate", "fruit", "dairy"}
            and per100["carbs_g"] >= PRE_WORKOUT_MIN_CARBS_G
        )

    @classmethod
    def _is_post_workout_candidate(cls, text, tokens, category, per100) -> bool:
        if per100["fat_g"] > POST_WORKOUT_MAX_FAT_G:
            return False
        if cls._matches_any(POST_WORKOUT_KEYWORDS, text, tokens):
            return True
        if per100["protein_g"] >= POST_WORKOUT_MIN_PROTEIN_G:
            return True
        return (
            category in {"carbohydrate", "fruit", "dairy"}
            and per100["carbs_g"] >= PRE_WORKOUT_MIN_CARBS_G
        )

    @staticmethod
    def _dietary_patterns(exclusions: list[str], per100, *, category="", plan_role="") -> list[str]:
        tags = set(exclusions)
        red_meat = bool({"red_meat", "pork"} & tags)
        poultry = "poultry" in tags
        fish = bool({"fish", "shellfish"} & tags)
        animal_but_veg = bool({"dairy", "eggs"} & tags)
        if red_meat or poultry:
            patterns = {"omnivore"}
        elif fish:
            patterns = {"omnivore", "pescatarian", "mediterranean"}
        elif animal_but_veg:
            patterns = {"omnivore", "vegetarian", "pescatarian", "mediterranean"}
        else:
            patterns = {"omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"}
        if poultry and not red_meat:
            patterns.add("mediterranean")
        if per100["carbs_g"] - per100["fiber_g"] <= 8:
            patterns.add("ketogenic")
        protein_share = per100["protein_g"] * 4 / max(per100["calories_kcal"], 1)
        if (
            (per100["protein_g"] >= 10 and protein_share >= 0.25)
            or (category in {"protein", "legume"} and per100["protein_g"] >= 8)
            or (category == "dairy" and per100["protein_g"] >= 8)
        ):
            patterns.add("high_protein")
        paleo_blockers = {"dairy", "grains", "legumes", "soy", "added_sugar"}
        if (
            not (paleo_blockers & tags)
            and category not in {"dairy", "legume"}
            and (
                category in {"protein", "vegetable", "fruit", "fat", "mixed"}
                or plan_role in {"protein_main", "vegetable", "fruit", "fat"}
            )
        ):
            patterns.add("paleo")
        return [tag for tag in DIETARY_PATTERN_TAG_KEYS if tag in patterns]

    @staticmethod
    def _goal_tags(per100, food) -> list[str]:
        protein_dense = per100["protein_g"] >= 12
        fiber_rich = per100["fiber_g"] >= 4
        light = 0 < per100["calories_kcal"] <= 150
        calorie_dense = per100["calories_kcal"] >= 400
        category = str(getattr(food, "category", "") or "")
        tags = {"general"}
        if protein_dense:
            tags.update({"performance", "muscle_gain", "body_composition"})
        if fiber_rich or category in {"vegetable", "fruit", "legume"}:
            tags.add("habits")
        if light or (not calorie_dense and per100["protein_g"] >= 5):
            tags.add("body_composition")
        if category in {"protein", "legume"}:
            tags.add("performance")
        if len(tags) == 1:
            tags.add("habits")
        return [tag for tag in GOAL_TAG_KEYS if tag in tags]

    @classmethod
    def _cuisine_tags(cls, text, tokens) -> list[str]:
        tags = set()
        if any(cls._matches(keyword, text, tokens) for keyword in PERSIAN_CUISINE_KEYWORDS):
            tags.add("persian")
        if any(cls._matches(keyword, text, tokens) for keyword in MEDITERRANEAN_CUISINE_KEYWORDS):
            tags.add("mediterranean")
        if any(cls._matches(keyword, text, tokens) for keyword in ASIAN_CUISINE_KEYWORDS):
            tags.add("asian")
        if any(cls._matches(keyword, text, tokens) for keyword in WESTERN_CUISINE_KEYWORDS):
            tags.add("western")
        if not tags:
            tags.add("international")
        return [tag for tag in CUISINE_TAG_KEYS if tag in tags]

    @staticmethod
    def _somatotype_tags(per100) -> list[str]:
        tags = set()
        if per100["calories_kcal"] >= 400 or per100["fat_g"] >= 17:
            tags.add("endomorphy")
        if per100["protein_g"] >= 12:
            tags.add("mesomorphy")
        if per100["calories_kcal"] <= 120 and per100["fat_g"] <= 5:
            tags.add("ectomorphy")
        if not tags:
            tags.add("mesomorphy")
        return [tag for tag in SOMATOTYPE_TAG_KEYS if tag in tags]

    @staticmethod
    def _macros_per_100g(food) -> dict:
        values = {
            "calories_kcal": float(food.calories_kcal or 0),
            "protein_g": float(food.protein_g or 0),
            "carbs_g": float(food.carbs_g or 0),
            "fat_g": float(food.fat_g or 0),
            "fiber_g": float(food.fiber_g or 0),
        }
        if str(getattr(food, "nutrition_basis", "")) == "per_serving":
            serving = float(food.serving_grams or 0)
            if serving > 0:
                scale = 100 / serving
                values = {key: value * scale for key, value in values.items()}
        return values
