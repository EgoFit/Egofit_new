from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from account.domain.nutrition_food_tags import (
    CUISINE_TAG_CHOICES,
    DIETARY_PATTERN_TAG_CHOICES,
    EXCLUSION_TAG_CHOICES,
    GOAL_TAG_CHOICES,
    MEAL_SLOT_CHOICES,
    SOMATOTYPE_TAG_CHOICES,
)
from account.models import NutritionFoodItem
from account.services.nutrition_food_tag_service import NutritionFoodTagService


FIELD_LABELS = (
    ("meal_slots", "وعده‌های مناسب", MEAL_SLOT_CHOICES),
    ("dietary_patterns", "الگوهای غذایی", DIETARY_PATTERN_TAG_CHOICES),
    ("goal_tags", "اهداف سازگار", GOAL_TAG_CHOICES),
    ("exclusion_tags", "تگ‌های پرهیز", EXCLUSION_TAG_CHOICES),
    ("cuisine_tags", "سلیقه‌های آشپزی", CUISINE_TAG_CHOICES),
    ("somatotype_tags", "تگ‌های سوماتوتیپ", SOMATOTYPE_TAG_CHOICES),
)


class Command(BaseCommand):
    help = (
        "Auto-label the nutrition food library for meal slots, dietary patterns, "
        "goals, exclusions, cuisine and somatotype tags."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report labels without writing to MySQL.")
        parser.add_argument("--limit", type=int, default=0, help="Only process the first N foods (0 means all).")
        parser.add_argument(
            "--only-empty",
            action="store_true",
            help="Keep existing tag values and only fill empty fields (default overwrites every field).",
        )

    def handle(self, *args, **options):
        if "mysql" not in connection.settings_dict["ENGINE"]:
            raise CommandError("This labeling command is intended for the configured MySQL database.")

        queryset = NutritionFoodItem.objects.order_by("pk")
        if options["limit"]:
            queryset = queryset[: options["limit"]]

        stats = NutritionFoodTagService.label_library(
            queryset,
            dry_run=options["dry_run"],
            only_empty=options["only_empty"],
        )
        action = "ready" if options["dry_run"] else "written"
        self.stdout.write(
            f"Tag labeling {action}: {stats['total']} foods processed, "
            f"{stats['changed']} changed."
        )
        for field, label, choices in FIELD_LABELS:
            distribution = stats["distribution"][field]
            rendered = "، ".join(
                f"{dict(choices).get(value, value)}: {count}"
                for value, count in distribution.most_common()
            )
            self.stdout.write(f"  {label}: {rendered or '—'}")
