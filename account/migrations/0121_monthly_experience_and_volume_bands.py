from django.core.validators import MaxValueValidator
from django.db import migrations, models


def migrate_experience_and_landmarks(apps, schema_editor):
    TrainingProfile = apps.get_model("account", "AthleteTrainingProfile")
    Landmark = apps.get_model("account", "MuscleVolumeLandmark")
    database = schema_editor.connection.alias

    for profile in TrainingProfile.objects.using(database).exclude(experience_years__isnull=True):
        profile.experience_months = profile.experience_years * 12
        profile.save(update_fields=["experience_months"], using=database)

    for legacy_band, new_band in (("intermediate", "novice"), ("experienced", "very_advanced")):
        legacy_rows = list(Landmark.objects.using(database).filter(experience_band=legacy_band))
        for row in legacy_rows:
            Landmark.objects.using(database).get_or_create(
                body_part_id=row.body_part_id,
                training_goal=row.training_goal,
                experience_band=new_band,
                defaults={
                    "mev": row.mev,
                    "mav": row.mav,
                    "mrv": row.mrv,
                    "legacy_sources": row.legacy_sources,
                },
            )


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0120_alter_musclevolumelandmark_experience_band"),
    ]

    operations = [
        migrations.AddField(
            model_name="athletetrainingprofile",
            name="experience_months",
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                validators=[MaxValueValidator(1200)],
                verbose_name="سابقه تمرین، ماه",
            ),
        ),
        migrations.AlterField(
            model_name="musclevolumelandmark",
            name="experience_band",
            field=models.CharField(
                choices=[
                    ("beginner", "مبتدی (۰ تا کمتر از ۵ ماه)"),
                    ("novice", "مقدماتی (۵ ماه تا کمتر از ۲ سال)"),
                    ("intermediate", "متوسط (۲ تا کمتر از ۴ سال)"),
                    ("experienced", "پیشرفته (۴ تا کمتر از ۶ سال)"),
                    ("very_advanced", "بسیار پیشرفته (۶ سال به بالا)"),
                    ("unspecified", "نامشخص"),
                ],
                max_length=16,
            ),
        ),
        migrations.RunPython(migrate_experience_and_landmarks, migrations.RunPython.noop),
    ]
