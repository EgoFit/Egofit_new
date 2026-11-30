from django.db import migrations


# Second-based repetition labels for time-pressure movements. One row per
# existing goal keeps save-time lookup validation satisfied for every goal.
TIME_REPETITIONS = (
    "20-40 ثانیه",
    "30-45 ثانیه",
    "45-60 ثانیه",
)


def seed_time_repetitions(apps, schema_editor):
    ExerciseRepetitionType = apps.get_model("account", "ExerciseRepetitionType")
    ExerciseGoal = apps.get_model("account", "ExerciseGoal")
    goals = [
        goal.name_en
        for goal in ExerciseGoal.objects.exclude(name_en="").order_by("pk")
        if goal.name_en
    ]
    for goal in goals:
        for reps in TIME_REPETITIONS:
            if not ExerciseRepetitionType.objects.filter(reps=reps, goal=goal, method="normal").exists():
                ExerciseRepetitionType.objects.create(reps=reps, goal=goal, method="normal")


def remove_time_repetitions(apps, schema_editor):
    # "30-45" and "45-60 ثانیه" already existed for the cardio goal, so only
    # the rows seeded for other goals (and the new "20-40" label) are removed.
    ExerciseRepetitionType = apps.get_model("account", "ExerciseRepetitionType")
    ExerciseRepetitionType.objects.filter(
        reps__in=TIME_REPETITIONS,
        method="normal",
    ).exclude(goal="cardio").delete()
    ExerciseRepetitionType.objects.filter(reps="20-40 ثانیه", method="normal").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0122_workout_set_body_weight"),
    ]

    operations = [
        migrations.RunPython(seed_time_repetitions, remove_time_repetitions),
    ]
