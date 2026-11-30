from importlib import import_module

from django.db import migrations


TARGET_MUSCLE_NAMES = (
    "Deltoid",
    "Biceps Brachii",
    "Triceps Brachii",
    "Brachioradialis",
    "Flexor Carpi Radialis",
    "Flexor Carpi Ulnaris",
)


def reclassify_arm_and_deltoid_exercises(apps, schema_editor):
    db = schema_editor.connection.alias
    Exercise = apps.get_model("account", "Exercise")
    BodyPart = apps.get_model("account", "ExerciseBodyPart")
    classify = import_module(
        "account.migrations.0115_hierarchical_body_parts_and_main_volume"
    )._target_for

    roots = {
        part.name_en: part
        for part in BodyPart.objects.using(db).filter(parent__isnull=True)
    }
    leaves = {
        part.name: part
        for part in BodyPart.objects.using(db).filter(parent__isnull=False)
    }
    parent_names = {
        "shoulders": "Shoulders",
        "arms": "Arms",
        "upper_back": "Upper Back",
        "lower_back": "Lower Back",
        "chest": "Chest",
        "legs": "Legs",
        "glutes": "Glutes",
        "calves": "Calves",
        "abdomen": "Abdomen",
        "review": "Needs Review",
    }

    exercises = (
        Exercise.objects.using(db)
        .filter(primary_muscle__name_en__in=TARGET_MUSCLE_NAMES)
        .select_related("primary_muscle", "body_part")
        .iterator()
    )
    for exercise in exercises:
        old_part_name = exercise.body_part.name if exercise.body_part_id else ""
        key, leaf_name, needs_review = classify(exercise, old_part_name)
        target = leaves.get(leaf_name) if leaf_name else None
        if target is None:
            root_name = parent_names.get(key, "Needs Review")
            target = roots.get(root_name, roots.get("Needs Review"))
            needs_review = True
        if target:
            Exercise.objects.using(db).filter(pk=exercise.pk).update(
                body_part_id=target.pk,
                body_part_needs_review=needs_review,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0116_muscle_volume_requires_main_body_part"),
    ]

    operations = [
        migrations.RunPython(
            reclassify_arm_and_deltoid_exercises,
            migrations.RunPython.noop,
        ),
    ]
