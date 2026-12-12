from django.db import migrations
from django.utils import timezone


def recompute_meal_slots(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    from account.services.nutrition_food_tag_service import NutritionFoodTagService

    now = timezone.now()
    changed = 0
    category_changed = 0
    for food in NutritionFoodItem.objects.all().iterator():
        old_category = food.category
        new_category = NutritionFoodTagService.normalized_category(food)
        category_was_changed = new_category != old_category
        if category_was_changed:
            food.category = new_category

        labels = NutritionFoodTagService.label(food)
        new_slots = labels["meal_slots"]
        new_exclusion_tags = labels["exclusion_tags"] if category_was_changed else food.exclusion_tags

        if (
            category_was_changed
            or new_slots != (food.meal_slots or [])
            or new_exclusion_tags != (food.exclusion_tags or [])
        ):
            food.meal_slots = new_slots
            food.exclusion_tags = new_exclusion_tags
            food.updated_at = now
            food.save(update_fields=["category", "meal_slots", "exclusion_tags", "updated_at"])
            changed += 1
            if category_was_changed:
                category_changed += 1

    print(
        f"Recomputed meal slots for {NutritionFoodItem.objects.count()} foods; "
        f"updated {changed} rows ({category_changed} category corrections)."
    )


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0158_nutrition_planner_settings"),
    ]

    operations = [
        migrations.RunPython(recompute_meal_slots, migrations.RunPython.noop),
    ]
