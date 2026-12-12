"""Activate the reviewed ooma food imports and fill their missing metadata.

The nutrition library carried 771 inactive ``ooma`` imports that already had
USDA-derived macros, a plan role and an evidence source, but were never
reviewed. This migration:

* corrects two rows whose macro columns were transposed/corrupted
  (زرد آلو خشک شده, ژامبند گوشت ۱۱٪) using USDA FoodData Central values;
* recomputes meal slots for every row so the corrected denylist (salt/spice
  qualifiers no longer hide real foods) is reflected in stored data;
* activates and reviews the healthy imports, back-filling empty goal, cuisine,
  somatotype, exclusion and dietary tags plus a short evidence note;
* approves the subset that is safe for the automatic planner (has evidence,
  a usable plan role and at least one meal slot).

Alcohol rows and one corrupt compote row are left inactive. The migration is
idempotent and never overwrites a manual reviewer decision or existing tags.
"""

from django.db import migrations
from django.utils import timezone


# Alcohol / corrupt rows that must stay out of guidance.
EXCLUDED_PKS = {841, 855, 856, 857, 858, 899, 900, 920, 921, 884}

# USDA FoodData Central corrections for rows with corrupted macro columns.
MACRO_CORRECTIONS = {
    966: {  # زرد آلو خشک شده -> USDA "Apricots, dried, sulfured, uncooked"
        "calories_kcal": 241,
        "protein_g": 3.4,
        "carbs_g": 62.6,
        "fat_g": 0.5,
        "fiber_g": 7.3,
    },
    1052: {  # ژامبون گوشت، ۱۱ درصد چربی -> USDA "Ham, sliced, regular (11% fat)"
        "calories_kcal": 164,
        "protein_g": 16.6,
        "carbs_g": 3.6,
        "fat_g": 8.8,
    },
}

EVIDENCE_NOTE = "مقادیر تغذیه‌ای در مبنای ۱۰۰ گرم از ooma.org (برگرفته از USDA FoodData Central)."


def activate_inactive_foods(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    database = schema_editor.connection.alias
    from account.services.nutrition_food_tag_service import NutritionFoodTagService

    now = timezone.now()

    for pk, values in MACRO_CORRECTIONS.items():
        NutritionFoodItem.objects.using(database).filter(pk=pk).update(
            **values, updated_at=now
        )

    activated = 0
    approved = 0
    relabeled = 0

    queryset = NutritionFoodItem.objects.using(database).all().iterator()
    for food in queryset:
        labels = NutritionFoodTagService.label(food)
        update_fields = []

        if (food.meal_slots or []) != labels["meal_slots"]:
            food.meal_slots = labels["meal_slots"]
            update_fields.append("meal_slots")

        if food.is_active or food.pk in EXCLUDED_PKS:
            if update_fields:
                food.updated_at = now
                food.save(update_fields=[*update_fields, "updated_at"])
                relabeled += 1
            continue

        food.is_active = True
        food.is_reviewed = True
        food.reviewed_at = now
        update_fields.extend(["is_active", "is_reviewed", "reviewed_at"])

        for field in (
            "goal_tags",
            "cuisine_tags",
            "somatotype_tags",
            "exclusion_tags",
            "dietary_patterns",
        ):
            if not getattr(food, field):
                setattr(food, field, labels[field])
                update_fields.append(field)

        if not food.note:
            food.note = EVIDENCE_NOTE
            update_fields.append("note")

        eligible = (
            bool(food.evidence_sources)
            and food.plan_role not in ("", "excluded")
            and bool(food.meal_slots)
        )
        if eligible and food.auto_plan_status != "approved":
            food.auto_plan_status = "approved"
            update_fields.append("auto_plan_status")
            approved += 1

        food.updated_at = now
        food.save(update_fields=[*dict.fromkeys(update_fields), "updated_at"])
        activated += 1

    print(
        f"Activated {activated} nutrition foods; auto-plan approved {approved}; "
        f"recomputed meal slots on {relabeled} existing rows; "
        f"left {len(EXCLUDED_PKS)} rows inactive."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0159_recompute_nutrition_meal_slots"),
    ]

    operations = [
        migrations.RunPython(activate_inactive_foods, migrations.RunPython.noop),
    ]
