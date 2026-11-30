from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0118_exercise_discouraged_abnormalities"),
    ]

    operations = [
        migrations.AlterField(
            model_name="workoutprogramexercise",
            name="exercise",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="program_items",
                to="account.exercise",
                verbose_name="حرکت اصلی",
            ),
        ),
        migrations.AlterField(
            model_name="workoutprogramexercise",
            name="cardio_exercise",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="program_items",
                to="account.cardioexercise",
                verbose_name="حرکت هوازی",
            ),
        ),
        migrations.AlterField(
            model_name="workoutprogramexercise",
            name="superset_exercise",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="superset_program_items",
                to="account.exercise",
                verbose_name="حرکت دوم سوپرست",
            ),
        ),
        migrations.AlterField(
            model_name="workoutprogramexercise",
            name="third_exercise",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="third_program_items",
                to="account.exercise",
                verbose_name="حرکت سوم",
            ),
        ),
    ]
