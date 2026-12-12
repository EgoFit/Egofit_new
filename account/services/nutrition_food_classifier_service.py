from __future__ import annotations

import re

from django.db import transaction

from account.models import NutritionFoodItem


class NutritionFoodClassifierService:
    """Suggest conservative plan labels for imported food records."""

    EXCLUDED_TERMS = (
        "condensed", "concentrated", "dry mix", "dry powder", "dehydrated", "baby food", "meal replacement",
        "soup", "broth", "stock", "bouillon", "restaurant", "fast food",
        "candy", "syrup", "frosting", "sweetened beverage", "formula",
    )
    HIGH_COST_TERMS = ("salmon", "pistachio", "pine nut", "macadamia", "protein powder")
    LOW_COST_TERMS = ("lentil", "chickpea", "bean", "oat", "rice", "egg", "potato")

    @classmethod
    def classify(cls, food: NutritionFoodItem) -> dict:
        from account.services.nutrition_food_tag_service import NutritionFoodTagService

        name = re.sub(r"\s+", " ", (food.name_en or food.name or "").casefold())
        data_type = str(food.external_data_type or "").casefold()
        category = NutritionFoodTagService.normalized_category(food)
        role = NutritionFoodItem.PlanRole.EXCLUDED
        slots = []
        patterns = []
        exclusions = []
        if "branded" not in data_type and not any(term in name for term in cls.EXCLUDED_TERMS):
            if category == NutritionFoodItem.Category.PROTEIN or any(
                term in name for term in ("chicken", "turkey", "fish", "salmon", "tuna", "egg", "tofu", "beef", "pork")
            ):
                role = NutritionFoodItem.PlanRole.PROTEIN
                slots = ["lunch", "dinner"]
            elif category == NutritionFoodItem.Category.LEGUME or any(
                term in name for term in ("lentil", "chickpea", "bean", "pea")
            ):
                role = NutritionFoodItem.PlanRole.PROTEIN
                slots = ["lunch", "dinner", "snack"]
            elif category == NutritionFoodItem.Category.CARBOHYDRATE or any(
                term in name for term in ("rice", "oat", "bread", "pasta", "potato", "quinoa", "cereal")
            ):
                role = NutritionFoodItem.PlanRole.CARBOHYDRATE
                slots = ["breakfast", "lunch", "dinner"]
            elif category == NutritionFoodItem.Category.VEGETABLE:
                role = NutritionFoodItem.PlanRole.VEGETABLE
                slots = ["lunch", "dinner"]
            elif category == NutritionFoodItem.Category.FRUIT:
                role = NutritionFoodItem.PlanRole.FRUIT
                slots = ["breakfast", "snack"]
            elif category == NutritionFoodItem.Category.DAIRY or any(
                term in name for term in ("milk", "yogurt", "cheese", "curd")
            ):
                role = NutritionFoodItem.PlanRole.DAIRY
                slots = ["breakfast", "snack", "post_workout"]
            elif category == NutritionFoodItem.Category.FAT or any(
                term in name for term in ("oil", "almond", "walnut", "nut", "seed", "avocado")
            ):
                role = NutritionFoodItem.PlanRole.FAT
                slots = ["lunch", "dinner", "snack"]
            elif category == NutritionFoodItem.Category.BEVERAGE:
                role = NutritionFoodItem.PlanRole.BEVERAGE
                slots = ["snack", "post_workout"]
            elif category == NutritionFoodItem.Category.MIXED:
                role = NutritionFoodItem.PlanRole.SNACK
                slots = ["snack"]

        patterns = ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"]
        if any(term in name for term in ("beef", "pork", "chicken", "turkey", "lamb", "meat")):
            patterns = ["omnivore"]
        elif any(term in name for term in ("fish", "salmon", "tuna", "shrimp", "seafood")):
            patterns = ["omnivore", "pescatarian", "mediterranean"]
        elif any(term in name for term in ("milk", "yogurt", "cheese", "egg", "honey")):
            patterns = ["omnivore", "vegetarian", "pescatarian", "mediterranean"]
        elif role == NutritionFoodItem.PlanRole.EXCLUDED:
            patterns = []

        for term, tag in (
            ("dairy", "dairy"), ("milk", "dairy"), ("cheese", "dairy"), ("yogurt", "dairy"),
            ("peanut", "nuts"), ("almond", "nuts"), ("walnut", "nuts"), ("nut", "nuts"),
            ("soy", "soy"), ("tofu", "soy"), ("wheat", "gluten"), ("barley", "gluten"),
            ("rye", "gluten"), ("oat", "gluten"), ("egg", "eggs"), ("shellfish", "shellfish"),
            ("shrimp", "shellfish"), ("pork", "pork"), ("chicken", "poultry"), ("turkey", "poultry"),
            ("fish", "fish"), ("salmon", "fish"),
        ):
            if term in name and tag not in exclusions:
                exclusions.append(tag)

        cost = NutritionFoodItem.CostTier.MEDIUM
        if any(term in name for term in cls.HIGH_COST_TERMS):
            cost = NutritionFoodItem.CostTier.HIGH
        elif any(term in name for term in cls.LOW_COST_TERMS):
            cost = NutritionFoodItem.CostTier.LOW

        slots = NutritionFoodTagService.label(food)["meal_slots"]
        if not slots and role != NutritionFoodItem.PlanRole.EXCLUDED:
            role = NutritionFoodItem.PlanRole.EXCLUDED
            patterns = []
        return {
            "plan_role": role,
            "meal_slots": slots,
            "dietary_patterns": patterns,
            "exclusion_tags": exclusions,
            "cost_tier": cost,
            "auto_plan_status": NutritionFoodItem.AutoPlanStatus.PENDING,
        }

    @classmethod
    def classify_pending(cls, queryset=None) -> int:
        queryset = queryset if queryset is not None else NutritionFoodItem.objects.filter(
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.PENDING
        )
        count = 0
        with transaction.atomic():
            for food in queryset.select_for_update().iterator():
                values = cls.classify(food)
                for field, value in values.items():
                    setattr(food, field, value)
                food.save(update_fields=[*values.keys(), "updated_at"])
                count += 1
        return count
