from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0157_seed_supplement_recommendation_rules"),
    ]

    operations = [
        migrations.CreateModel(
            name="NutritionPlannerSettings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "settings",
                    models.JSONField(blank=True, default=dict, verbose_name="تنظیمات تولید برنامه"),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "athlete",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="nutrition_planner_settings",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="ورزشکار",
                    ),
                ),
                (
                    "responsible",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="managed_nutrition_planner_settings",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="مسئول برنامه‌ریزی",
                    ),
                ),
            ],
            options={
                "verbose_name": "تنظیمات برنامه‌ریز تغذیه",
                "verbose_name_plural": "تنظیمات برنامه‌ریز تغذیه",
                "ordering": ["-updated_at", "-pk"],
            },
        ),
        migrations.AddConstraint(
            model_name="nutritionplannersettings",
            constraint=models.UniqueConstraint(
                fields=("athlete", "responsible"),
                name="uniq_nutrition_planner_settings_pair",
            ),
        ),
    ]
