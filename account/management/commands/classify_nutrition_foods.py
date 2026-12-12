from django.core.management.base import BaseCommand

from account.models import NutritionFoodItem
from account.services.nutrition_food_classifier_service import NutritionFoodClassifierService


class Command(BaseCommand):
    help = "Classify pending nutrition foods for staff review before automatic plans use them."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Reclassify all foods and reset approval to pending.")

    def handle(self, *args, **options):
        foods = NutritionFoodItem.objects.all() if options["all"] else NutritionFoodItem.objects.filter(
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.PENDING
        )
        count = NutritionFoodClassifierService.classify_pending(foods)
        self.stdout.write(self.style.SUCCESS(f"Classified {count} nutrition foods for review."))
