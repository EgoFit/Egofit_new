from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from account.models import NutritionFoodItem, NutritionPreferenceProfile
from account.services.nutrition_autoplan_service import NutritionAutoPlanService


AUDITED_PATTERNS = (
    NutritionPreferenceProfile.Pattern.KETOGENIC,
    NutritionPreferenceProfile.Pattern.VEGETARIAN,
    NutritionPreferenceProfile.Pattern.VEGAN,
    NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
    NutritionPreferenceProfile.Pattern.HIGH_PROTEIN,
    NutritionPreferenceProfile.Pattern.PALEO,
)

MEALS = ("breakfast", "lunch", "dinner")


class Command(BaseCommand):
    help = (
        "Report which dietary patterns have enough approved library foods to "
        "cover breakfast, lunch and dinner roles in the automatic planner."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--pattern",
            action="append",
            choices=AUDITED_PATTERNS,
            help="Limit the audit to one or more patterns.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            help="Print the report as JSON instead of human-readable text.",
        )

    def handle(self, *args, **options):
        patterns = options.get("pattern") or AUDITED_PATTERNS
        foods = list(
            NutritionFoodItem.objects.filter(
                is_active=True,
                is_reviewed=True,
                auto_plan_status=NutritionFoodItem.AutoPlanStatus.APPROVED,
            ).exclude(plan_role__in=("", NutritionFoodItem.PlanRole.EXCLUDED)).order_by("pk")
        )
        report = {}
        for pattern in patterns:
            compatible = [
                food
                for food in foods
                if NutritionAutoPlanService.food_is_pattern_compatible(food, pattern)
            ]
            roles = {
                role: [food for food in compatible if food.plan_role == role]
                for role in NutritionFoodItem.PlanRole.values
            }
            meals = {}
            for meal in MEALS:
                required = NutritionAutoPlanService._meal_role_plan(
                    pattern=pattern, meal=meal
                )
                coverage = {}
                for role in required:
                    if role in {
                        NutritionFoodItem.PlanRole.VEGETABLE,
                        NutritionFoodItem.PlanRole.FRUIT,
                    }:
                        continue
                    coverage[role] = len(
                        NutritionAutoPlanService._meal_candidates(roles, role, meal)
                    )
                meals[meal] = {
                    "required_roles": required,
                    "candidates": coverage,
                    "missing": [role for role, count in coverage.items() if count == 0],
                }
            report[pattern] = {
                "compatible_foods": len(compatible),
                "meals": meals,
                "ready": all(not meal["missing"] for meal in meals.values()),
            }

        if options.get("json"):
            self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
            return

        for pattern, data in report.items():
            label = str(dict(NutritionPreferenceProfile.Pattern.choices).get(pattern, pattern))
            status = self.style.SUCCESS("آماده") if data["ready"] else self.style.ERROR("ناقص")
            self.stdout.write(
                f"{label} ({pattern}): {data['compatible_foods']} food(s) — {status}"
            )
            for meal, meal_data in data["meals"].items():
                coverage = "، ".join(
                    f"{str(dict(NutritionFoodItem.PlanRole.choices).get(role, role))}: {count}"
                    for role, count in meal_data["candidates"].items()
                )
                missing = "، ".join(
                    str(dict(NutritionFoodItem.PlanRole.choices).get(role, role))
                    for role in meal_data["missing"]
                )
                suffix = f" | missing: {missing}" if missing else ""
                self.stdout.write(f"  {meal}: {coverage or '—'}{suffix}")
