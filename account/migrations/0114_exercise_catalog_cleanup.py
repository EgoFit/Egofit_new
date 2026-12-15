from collections import Counter, defaultdict

from django.db import migrations, models
import django.core.validators
import django.db.models.deletion


LEVELS = (
    ("مبتدی", "beginner", ("beginner", "novice", "مبتدی")),
    ("مقدماتی", "elementary", ("elementary", "basic", "مقدماتی", "ابتدایی", "آسان")),
    ("متوسط", "intermediate", ("intermediate", "medium", "moderate", "متوسط", "میانی")),
    ("پیشرفته", "advanced", ("advanced", "difficult", "پیشرفته", "دشوار")),
    ("بسیار پیشرفته", "highly_advanced", ("highly advanced", "highly_advanced", "very advanced", "very_advanced", "expert", "hard", "بسیار پیشرفته", "خیلی پیشرفته", "سخت")),
)


def _normal(value):
    return " ".join(str(value or "").casefold().replace("ي", "ی").replace("ك", "ک").split())


def migrate_catalog_data(apps, schema_editor):
    db = schema_editor.connection.alias
    Difficulty = apps.get_model("account", "ExerciseDifficultyLevel")
    Exercise = apps.get_model("account", "Exercise")
    Template = apps.get_model("account", "ProgramTemplate")
    levels = list(Difficulty.objects.using(db).order_by("pk"))
    canonical_ids = {}
    aliases = {}
    for order, (name, name_en, labels) in enumerate(LEVELS):
        normalized_aliases = {_normal(label) for label in labels}
        candidates = [
            item for item in levels
            if _normal(item.name) in normalized_aliases or _normal(item.name_en) in normalized_aliases
        ]
        exact = next((item for item in candidates if item.name == name), None)
        chosen = exact or (candidates[0] if candidates else None)
        if chosen is None:
            chosen = Difficulty.objects.using(db).create(name=name, name_en=name_en, sort_order=order)
            levels.append(chosen)
        else:
            Difficulty.objects.using(db).filter(pk=chosen.pk).update(
                name=name, name_en=name_en, sort_order=order
            )
        canonical_ids[order] = chosen.pk
        for label in labels:
            aliases[_normal(label)] = order
        aliases[_normal(name)] = order
        aliases[_normal(name_en)] = order

    for exercise in Exercise.objects.using(db).all().only("pk", "difficulty_level_id"):
        level = next((item for item in levels if item.pk == exercise.difficulty_level_id), None)
        order = aliases.get(_normal(level.name), aliases.get(_normal(level.name_en))) if level else None
        Exercise.objects.using(db).filter(pk=exercise.pk).update(
            difficulty_level_id=canonical_ids[order] if order is not None else None
        )
    for template in Template.objects.using(db).all().only("pk", "difficulty_id"):
        level = next((item for item in levels if item.pk == template.difficulty_id), None)
        order = aliases.get(_normal(level.name), aliases.get(_normal(level.name_en))) if level else None
        Template.objects.using(db).filter(pk=template.pk).update(
            difficulty_id=canonical_ids[order if order is not None else 2]
        )

    # Translate legacy secondary-movement targets into the most commonly
    # associated primary muscle before dropping the legacy exercise FK/model.
    votes = defaultdict(Counter)
    for secondary_id, muscle_id in Exercise.objects.using(db).exclude(
        secondary_movement_type_id__isnull=True
    ).values_list("secondary_movement_type_id", "primary_muscle_id"):
        votes[secondary_id][muscle_id] += 1
    muscle_map = {
        secondary_id: min(counts, key=lambda muscle_id: (-counts[muscle_id], muscle_id))
        for secondary_id, counts in votes.items() if counts
    }
    for template in Template.objects.using(db).all().only("pk", "payload"):
        payload = template.payload if isinstance(template.payload, dict) else {}
        payload = dict(payload)
        old_ids = payload.pop("target_secondary_movement_type_ids", []) or []
        old_counts = payload.pop("secondary_movement_counts", {}) or {}
        old_sessions = payload.pop("session_movement_targets", []) or []
        mapped_ids = []
        mapped_counts = {}
        if isinstance(old_ids, (list, tuple)):
            for raw_id in old_ids:
                try:
                    muscle_id = muscle_map.get(int(raw_id))
                except (TypeError, ValueError):
                    muscle_id = None
                if muscle_id is not None and str(muscle_id) not in mapped_ids:
                    mapped_ids.append(str(muscle_id))
        if isinstance(old_counts, dict):
            for raw_id, raw_count in old_counts.items():
                try:
                    muscle_id = muscle_map.get(int(raw_id))
                    count = int(raw_count)
                except (TypeError, ValueError):
                    continue
                if muscle_id is not None:
                    key = str(muscle_id)
                    mapped_counts[key] = max(mapped_counts.get(key, 0), count)
                    if key not in mapped_ids:
                        mapped_ids.append(key)
        sessions = []
        if isinstance(old_sessions, list):
            for session in old_sessions:
                if not isinstance(session, dict):
                    continue
                session = dict(session)
                targets = session.get("targets")
                if not isinstance(targets, list):
                    targets = []
                    old_target_ids = session.get("movement_types", session.get("secondary_movement_types", []))
                    old_session_counts = session.get("counts", {}) or {}
                    if isinstance(old_target_ids, list):
                        for old_id in old_target_ids:
                            targets.append({"movement_type": old_id, "count": old_session_counts.get(str(old_id), old_session_counts.get(old_id, 1))})
                merged = {}
                for target in targets:
                    if not isinstance(target, dict):
                        continue
                    raw_id = target.get("movement_type", target.get("movement_type_id", target.get("secondary_movement_type")))
                    try:
                        muscle_id = muscle_map.get(int(raw_id))
                        count = max(0, int(target.get("count", target.get("movement_count", 0))))
                    except (TypeError, ValueError):
                        continue
                    if muscle_id is not None:
                        key = str(muscle_id)
                        merged[key] = merged.get(key, 0) + count
                        if key not in mapped_ids:
                            mapped_ids.append(key)
                session.pop("movement_types", None)
                session.pop("secondary_movement_types", None)
                session["targets"] = [{"muscle": key, "count": count} for key, count in merged.items()]
                session["muscles"] = list(merged)
                session["counts"] = merged
                sessions.append(session)
        payload["target_muscle_ids"] = mapped_ids
        payload["muscle_counts"] = mapped_counts
        payload["session_muscle_targets"] = sessions
        Template.objects.using(db).filter(pk=template.pk).update(payload=payload)

    Difficulty.objects.using(db).exclude(pk__in=canonical_ids.values()).delete()


class Migration(migrations.Migration):
    dependencies = [("account", "0113_remove_aianalysisdecision_actor_and_more")]

    operations = [
        migrations.AddField(
            model_name="exercisedifficultylevel",
            name="sort_order",
            field=models.PositiveSmallIntegerField(default=0, verbose_name="ترتیب نمایش"),
        ),
        migrations.AddField(
            model_name="exercise",
            name="sport_type",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="exercises", to="account.exercisesporttype", verbose_name="نوع ورزش"),
        ),
        migrations.AddField(
            model_name="exercise",
            name="importance_factor",
            field=models.PositiveSmallIntegerField(default=3, validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)], verbose_name="ضریب اهمیت (۱ تا ۵)"),
        ),
        migrations.AddField(
            model_name="exercise",
            name="suitable_abnormalities",
            field=models.ManyToManyField(blank=True, related_name="suitable_exercises", to="account.exerciseabnormalitytype", verbose_name="مناسب برای ناهنجاری‌ها"),
        ),
        migrations.AlterField(
            model_name="exercise",
            name="difficulty_level",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="exercises", to="account.exercisedifficultylevel", verbose_name="سطح دشواری"),
        ),
        migrations.RunPython(migrate_catalog_data, migrations.RunPython.noop),
        migrations.RemoveField(model_name="exercise", name="secondary_movement_type"),
        migrations.DeleteModel(name="ExerciseSecondaryMovementType"),
        migrations.AddConstraint(
            model_name="exercise",
            constraint=models.CheckConstraint(condition=models.Q(("importance_factor__gte", 1), ("importance_factor__lte", 5)), name="exercise_importance_factor_1_5"),
        ),
        migrations.AlterModelOptions(
            name="exercisedifficultylevel",
            options={"ordering": ["sort_order", "pk"], "verbose_name": "سطح دشواری", "verbose_name_plural": "سطوح دشواری"},
        ),
    ]
