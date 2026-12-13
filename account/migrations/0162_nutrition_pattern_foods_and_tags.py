"""Retag the nutrition library and seed key foods for the new diet patterns.

The automatic planner now supports high-protein and paleo patterns and treats
fasting as a timing layer over a base pattern. This migration:

* merges the rule-engine tags into every existing library row without dropping
  manual reviewer tags (and removes vegan/vegetarian tags from rows that carry
  animal-protein exclusions);
* adds a small, evidence-backed starter set for keto, plant-based
  (vegetarian/vegan), Mediterranean, fasting, high-protein and paleo so each
  pattern has breakfast/lunch/dinner coverage.

The migration is idempotent and never overwrites an existing food row.
"""

from decimal import Decimal

from django.db import migrations
from django.utils import timezone


USDA = "USDA FoodData Central"

EVIDENCE = {
    "keto": f"{USDA}; perfectketo.com/keto-food-list; dietdoctor.com/low-carb/keto/foods",
    "plant": f"{USDA}; nhs.uk/live-well/eat-well/how-to-eat-a-balanced-diet/the-vegetarian-diet; totalwellbeingdiet.com/au/blog/the-best-vegetarian-protein-foods",
    "mediterranean": f"{USDA}; my.clevelandclinic.org/health/articles/16037-mediterranean-diet",
    "fasting": f"{USDA}; health.usnews.com/wellness/food/articles/intermittent-fasting-foods-to-eat-and-avoid; goodrx.com/well-being/diet-nutrition/best-foods-to-eat-after-fasting",
    "high_protein": f"{USDA}; cuh.nhs.uk/patient-information/high-protein-diet; pmc.ncbi.nlm.nih.gov/articles/PMC7539343; hopkinsmedicine.org/-/media/bariatrics/nutrition_protein_content_common_foods.pdf",
    "paleo": f"{USDA}; eatingwell.com/article/290612/the-complete-paleo-diet-food-list-what-to-eat-and-what-to-avoid; thepaleodiet.com/what-can-you-eat-on-the-paleo-diet",
}

ALL_PLANT = ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"]
PALEO_PLANT = ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean", "paleo"]
KETO_PLANT = ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean"]


def _food(
    name,
    name_en,
    category,
    plan_role,
    serving_description,
    serving_grams,
    calories,
    protein,
    carbs,
    fat,
    fiber,
    meal_slots,
    dietary_patterns,
    exclusion_tags,
    cuisine_tags,
    evidence_key,
    note,
):
    return {
        "name": name,
        "name_en": name_en,
        "category": category,
        "plan_role": plan_role,
        "cost_tier": "medium",
        "auto_plan_status": "approved",
        "serving_description": serving_description,
        "serving_grams": Decimal(str(serving_grams)),
        "nutrition_basis": "per_100_g",
        "note": note,
        "calories_kcal": Decimal(str(calories)),
        "protein_g": Decimal(str(protein)),
        "carbs_g": Decimal(str(carbs)),
        "fat_g": Decimal(str(fat)),
        "fiber_g": Decimal(str(fiber)),
        "sugar_alcohols_g": None,
        "micronutrients": {},
        "evidence_sources": EVIDENCE[evidence_key],
        "meal_slots": meal_slots,
        "dietary_patterns": dietary_patterns,
        "goal_tags": ["general", "performance", "body_composition", "habits"],
        "somatotype_tags": [],
        "exclusion_tags": exclusion_tags,
        "cuisine_tags": cuisine_tags,
        "source": "seed",
        "is_active": True,
        "is_reviewed": True,
    }


PATTERN_FOODS = [
    _food(
        "آووکادو تازه", "Fresh avocado", "fat", "fat",
        "نصف عدد (۱۰۰ گرم)", 100, 160, 2, 8.5, 14.7, 6.7,
        ["breakfast", "lunch", "dinner", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        [], ["international"], "keto", "چربی سالم و فیبر بالا",
    ),
    _food(
        "تخم‌مرغ کامل", "Whole egg", "protein", "protein_main",
        "۲ عدد (۱۰۰ گرم)", 100, 143, 12.6, 0.7, 9.5, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["eggs"], ["international"], "high_protein", "پروتئین کامل با کولین",
    ),
    _food(
        "ماهی سالمون", "Salmon", "protein", "protein_main",
        "۱۲۰ گرم", 120, 250, 24, 0, 15, 0,
        ["lunch", "dinner"],
        ["omnivore", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["fish"], ["mediterranean"], "mediterranean", "پروتئین همراه با امگا-۳",
    ),
    _food(
        "اسفناج تازه", "Fresh spinach", "vegetable", "vegetable",
        "۱۰۰ گرم", 100, 23, 2.9, 3.6, 0.4, 2.2,
        ["breakfast", "lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        [], ["international"], "keto", "سبزی برگ‌دار کم‌کالری",
    ),
    _food(
        "ماکادمیا", "Macadamia nuts", "fat", "fat",
        "۳۰ گرم", 30, 215, 2.4, 4.2, 22.8, 2.6,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        ["nuts"], ["international"], "keto", "چربی تک‌غیراشباع و کربوهیدرات خالص کم",
    ),
    _food(
        "پنیر چدار", "Cheddar cheese", "dairy", "dairy",
        "۳۰ گرم", 30, 121, 7.5, 0.4, 9.9, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "ketogenic", "mediterranean", "high_protein"],
        ["dairy"], ["western"], "keto", "پروتئین و چربی اشباع",
    ),
    _food(
        "گل کلم", "Cauliflower", "vegetable", "vegetable",
        "۱۰۰ گرم", 100, 25, 1.9, 5, 0.3, 2,
        ["breakfast", "lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        [], ["international"], "keto", "سبزی کم‌کربوهیدرات",
    ),
    _food(
        "روغن نارگیل", "Coconut oil", "fat", "fat",
        "۱ قاشق (۱۴ گرم)", 14, 125, 0, 0, 13.9, 0,
        ["lunch", "dinner", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "paleo"],
        [], ["international"], "keto", "چربی پایدار برای پخت‌وپز",
    ),
    _food(
        "ماست یونانی پرچرب", "Full-fat Greek yogurt", "dairy", "dairy",
        "۲۰۰ گرم", 200, 194, 18, 7.2, 10, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "ketogenic", "mediterranean", "high_protein"],
        ["dairy"], ["mediterranean"], "high_protein", "پروتئین بالا و پروبیوتیک",
    ),
    _food(
        "پنیر کاتیج", "Cottage cheese", "dairy", "dairy",
        "۲۰۰ گرم", 200, 196, 22, 6.8, 8.6, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "mediterranean", "high_protein"],
        ["dairy"], ["western"], "high_protein", "پروتئین آهسته‌رهش",
    ),
    _food(
        "کینوا پخته", "Cooked quinoa", "carbohydrate", "carb_main",
        "۱ لیوان (۱۸۵ گرم)", 185, 222, 8.1, 39.4, 3.6, 5.2,
        ["breakfast", "lunch", "dinner"],
        ALL_PLANT + ["high_protein"],
        ["grains"], ["international"], "plant", "کربوهیدرات کامل با پروتئین گیاهی",
    ),
    _food(
        "تخم کدو", "Pumpkin seeds", "fat", "fat",
        "۳۰ گرم", 30, 168, 9, 3.3, 14.7, 1.8,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["nuts"], ["international"], "plant", "پروتئین گیاهی، منیزیم و روی",
    ),
    _food(
        "ساردین", "Sardines", "protein", "protein_main",
        "۱۰۰ گرم", 100, 208, 24.6, 0, 11.5, 0,
        ["lunch", "dinner"],
        ["omnivore", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["fish"], ["mediterranean"], "mediterranean", "امگا-۳، کلسیم و ویتامین D",
    ),
    _food(
        "گوجه‌فرنگی", "Tomato", "vegetable", "vegetable",
        "۱۰۰ گرم", 100, 18, 0.9, 3.9, 0.2, 1.2,
        ["breakfast", "lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        [], ["mediterranean"], "mediterranean", "لیکوپن و فیبر",
    ),
    _food(
        "خیار", "Cucumber", "vegetable", "vegetable",
        "۱۰۰ گرم", 100, 15, 0.7, 3.6, 0.1, 0.5,
        ["breakfast", "lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        [], ["mediterranean"], "mediterranean", "سبزی آبدار و کم‌کالری",
    ),
    _food(
        "پنیر فتا", "Feta cheese", "dairy", "dairy",
        "۳۰ گرم", 30, 79, 4.3, 1.2, 6.4, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "ketogenic", "mediterranean"],
        ["dairy"], ["mediterranean"], "mediterranean", "پنیر سنتی مدیترانه‌ای",
    ),
    _food(
        "گردو", "Walnuts", "fat", "fat",
        "۳۰ گرم", 30, 196, 4.6, 4.1, 19.6, 2,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        ["nuts"], ["international"], "mediterranean", "امگا-۳ گیاهی",
    ),
    _food(
        "نان سبوس‌دار", "Whole wheat bread", "carbohydrate", "carb_main",
        "۲ برش (۶۰ گرم)", 60, 148, 7.2, 25.2, 2.1, 3.6,
        ["breakfast", "lunch"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"],
        ["gluten", "grains"], ["western"], "mediterranean", "غله کامل و فیبر",
    ),
    _food(
        "سینه بوقلمون", "Turkey breast", "protein", "protein_main",
        "۱۲۰ گرم", 120, 135, 28.8, 0, 1.8, 0,
        ["lunch", "dinner"],
        ["omnivore", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["poultry"], ["western"], "high_protein", "پروتئین کم‌چرب",
    ),
    _food(
        "ماهی تن", "Tuna", "protein", "protein_main",
        "۱۰۰ گرم", 100, 132, 28, 0, 1.3, 0,
        ["lunch", "dinner"],
        ["omnivore", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        ["fish"], ["mediterranean"], "high_protein", "پروتئین فشرده و کم‌چرب",
    ),
    _food(
        "گوشت گاو کم‌چرب", "Lean beef", "protein", "protein_main",
        "۱۲۰ گرم", 120, 186, 31.2, 0, 6, 0,
        ["lunch", "dinner"],
        ["omnivore", "ketogenic", "high_protein", "paleo"],
        ["red_meat"], ["western"], "high_protein", "آهن هِم و پروتئین کامل",
    ),
    _food(
        "پودر پروتئین وی", "Whey protein powder", "protein", "protein_main",
        "۳۰ گرم", 30, 120, 24, 3, 1.5, 0,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "pescatarian", "high_protein"],
        ["dairy"], ["western"], "high_protein", "پروتئین سریع‌جذب برای تکمیل هدف",
    ),
    _food(
        "ادامامه", "Edamame", "protein", "protein_main",
        "۱۵۰ گرم", 150, 188, 18.5, 13.8, 8.1, 7.8,
        ["lunch", "dinner", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean", "high_protein"],
        ["soy", "legumes"], ["asian"], "plant", "پروتئین گیاهی کامل",
    ),
    _food(
        "بروکلی", "Broccoli", "vegetable", "vegetable",
        "۱۰۰ گرم", 100, 34, 2.8, 6.6, 0.4, 2.6,
        ["lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "paleo"],
        [], ["international"], "paleo", "فیبر، ویتامین C و سولفورافان",
    ),
    _food(
        "سیب‌زمینی شیرین", "Sweet potato", "carbohydrate", "carb_main",
        "۱۵۰ گرم", 150, 135, 2.4, 31.5, 0.2, 4.5,
        ["lunch", "dinner"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean", "paleo"],
        [], ["international"], "paleo", "کربوهیدرات طبیعی و بتاکاروتن",
    ),
    _food(
        "تمشک", "Raspberries", "fruit", "fruit",
        "۱۵۰ گرم", 150, 78, 1.8, 17.9, 1.1, 9.8,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "ketogenic", "mediterranean", "high_protein", "paleo"],
        [], ["international"], "fasting", "میوه کم‌قند و فیبر بالا",
    ),
    _food(
        "سیب", "Apple", "fruit", "fruit",
        "۱ عدد متوسط (۱۸۰ گرم)", 180, 94, 0.5, 25, 0.3, 4.3,
        ["breakfast", "snack"],
        ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean", "high_protein", "paleo"],
        [], ["international"], "fasting", "میوه تازه همراه با فیبر",
    ),
]


def _merge_tags(apps, schema_editor):
    from account.services.nutrition_food_tag_service import NutritionFoodTagService

    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    database = schema_editor.connection.alias
    NutritionFoodTagService.label_library(
        NutritionFoodItem.objects.using(database).all(),
        merge=True,
    )


def seed_pattern_foods(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    database = schema_editor.connection.alias
    now = timezone.now()
    created = 0
    for payload in PATTERN_FOODS:
        if NutritionFoodItem.objects.using(database).filter(name=payload["name"]).exists():
            continue
        NutritionFoodItem.objects.using(database).create(
            **payload,
            reviewed_at=now,
            created_at=now,
            updated_at=now,
        )
        created += 1
    print(f"Seeded {created} pattern-specific nutrition foods.")


def unseed_pattern_foods(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    database = schema_editor.connection.alias
    NutritionFoodItem.objects.using(database).filter(
        source="seed",
        name__in=[food["name"] for food in PATTERN_FOODS],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0161_alter_nutritionpreferenceprofile_dietary_pattern"),
    ]

    operations = [
        migrations.RunPython(_merge_tags, migrations.RunPython.noop),
        migrations.RunPython(seed_pattern_foods, unseed_pattern_foods),
    ]
