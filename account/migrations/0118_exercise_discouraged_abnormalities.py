from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0117_reclassify_arm_and_deltoid_exercises"),
    ]

    operations = [
        migrations.AddField(
            model_name="exercise",
            name="discouraged_abnormalities",
            field=models.ManyToManyField(
                blank=True,
                related_name="discouraged_exercises",
                to="account.exerciseabnormalitytype",
                verbose_name="نامطلوب برای ناهنجاری‌ها",
                help_text="حرکت در صورت نبود گزینهٔ بهتر قابل استفاده است؛ ضریب اهمیت آن هنگام تولید کاهش می‌یابد.",
            ),
        ),
    ]
