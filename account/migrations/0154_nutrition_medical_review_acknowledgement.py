from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0153_seed_darukade_supplements"),
    ]

    operations = [
        migrations.AddField(
            model_name="nutritionrecommendationplan",
            name="medical_review_fingerprint",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="nutritionrecommendationplan",
            name="medical_review_acknowledged_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="acknowledged_nutrition_plan_medical_reviews",
                to=settings.AUTH_USER_MODEL,
                verbose_name="تأییدکننده بازبینی سلامت برنامه",
            ),
        ),
        migrations.AddField(
            model_name="nutritionrecommendationplan",
            name="medical_review_acknowledged_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
