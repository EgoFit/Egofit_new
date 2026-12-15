from __future__ import annotations

from copy import copy, deepcopy
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Prefetch, QuerySet
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

from account.domain.exercise_goals import goal_lookup_aliases
from account.domain.automatic_program_rules import validate_fixed_method_prescription
from account.utils import normalize_digits
from account.services.notification_service import NotificationService
from account.services.exercise_goal_service import ExerciseGoalService
from account.services.automatic_program_service import AutomaticProgramService
from account.services.exercise_pressure_service import ExercisePressureService
from account.models import (
    CardioExercise,
    CorrectiveExercise,
    Exercise,
    ExerciseGoal,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseSetType,
    ExerciseTrainingMethod,
    WorkoutProgram,
    WorkoutProgramCorrective,
    WorkoutProgramDay,
    WorkoutProgramExercise,
    WorkoutProgramMovementPrescription,
    WorkoutProgramSupplement,
)
from account.services.supplement_service import SupplementRecommendationService


class GymProgramService:
    """Validate, persist, and serialize database-backed workout programs.

    The payload shape and validation rules are intentionally explicit because
    this service is the boundary for admin-authored training prescriptions.
    Keep changes here behavioural and covered by the gym-program test module.
    """

    MAX_DAYS = 14
    MAX_ITEMS_PER_DAY = 50
    MAX_CORRECTIVES = 50

    @transaction.atomic
    def copy_program(self, *, program: WorkoutProgram, target_user: Any, prescribed_by: Any) -> WorkoutProgram:
        """Duplicate a saved program and its editable prescription verbatim."""
        if not program or program.user_id != getattr(target_user, "pk", None):
            raise ValidationError(_("برنامه برای ورزشکار انتخاب‌شده معتبر نیست."))

        source = self.get_program_queryset().get(pk=program.pk, user=target_user)
        cloned = WorkoutProgram()
        for field in WorkoutProgram._meta.concrete_fields:
            if field.primary_key or field.name in {"created_at", "updated_at"}:
                continue
            setattr(cloned, field.attname, getattr(source, field.attname))
        cloned.title = f"{source.title} (کپی)"[:150]
        cloned.revision = 1
        cloned.prescribed_by = prescribed_by
        metadata = deepcopy(source.generation_metadata or {})
        metadata["copied_from_program_id"] = source.pk
        metadata["copied_from_seed"] = source.generation_seed
        metadata["copied_at"] = timezone.now().isoformat()
        cloned.generation_metadata = metadata
        cloned.save()

        for source_day in source.days.all():
            cloned_day = copy(source_day)
            cloned_day.pk = None
            cloned_day.id = None
            cloned_day.program = cloned
            cloned_day.save()
            for source_item in source_day.items.all():
                cloned_item = copy(source_item)
                cloned_item.pk = None
                cloned_item.id = None
                cloned_item.day = cloned_day
                cloned_item.save()
                for source_prescription in source_item.movement_prescriptions.all():
                    cloned_prescription = copy(source_prescription)
                    cloned_prescription.pk = None
                    cloned_prescription.id = None
                    cloned_prescription.program_exercise = cloned_item
                    cloned_prescription.save()

        for source_item in source.corrective_items.all():
            cloned_item = copy(source_item)
            cloned_item.pk = None
            cloned_item.id = None
            cloned_item.program = cloned
            cloned_item.save()
        for source_supplement in source.supplement_items.all():
            cloned_supplement = copy(source_supplement)
            cloned_supplement.pk = None
            cloned_supplement.id = None
            cloned_supplement.program = cloned
            cloned_supplement.save()
        return cloned

    @staticmethod
    def parse_set_count(value: str | None) -> int:
        """Return the first positive set count from Persian or Latin text."""
        normalized = normalize_digits(value)
        match = re.search(r"\d+", normalized)
        if not match:
            return 1
        try:
            return max(1, int(match.group()))
        except ValueError:
            return 1

    def get_program_queryset(self) -> QuerySet[WorkoutProgram]:
        """Return programs with their nested days, exercises, and correctives prefetched."""
        return (
            WorkoutProgram.objects.select_related("user", "prescribed_by")
            .prefetch_related(
                Prefetch(
                    "days",
                    queryset=WorkoutProgramDay.objects.select_related("progress").prefetch_related(
                        Prefetch(
                            "items",
                            queryset=WorkoutProgramExercise.objects.select_related(
                                "exercise__pressure_type",
                                "cardio_exercise",
                                "superset_exercise__pressure_type",
                                "third_exercise__pressure_type",
                            ).prefetch_related("movement_prescriptions"),
                        )
                    ),
                ),
                Prefetch(
                    "corrective_items",
                    queryset=WorkoutProgramCorrective.objects.select_related("corrective_exercise"),
                ),
                Prefetch(
                    "supplement_items",
                    queryset=WorkoutProgramSupplement.objects.select_related(
                        "supplement", "rule", "added_by", "brand_product__brand"
                    ),
                ),
            )
        )

    def serialize_program(self, program: WorkoutProgram | None) -> dict[str, Any]:
        """Convert a prefetched program into the JSON-compatible editor payload."""
        if program is None:
            return {"days": [], "correctives": []}

        days = []
        for day in program.days.all():
            days.append(
                {
                "id": day.pk,
                    "name": day.name,
                    "notes": day.notes,
                    "scheduled_weekday": day.scheduled_weekday,
                    "estimated_duration_minutes": day.estimated_duration_minutes,
                    "items": [
                        {
                            "exercise": (
                                item.cardio_exercise_id
                                if item.cardio_exercise_id
                                else item.exercise_id
                            ),
                            "exercise_type": "cardio" if item.cardio_exercise_id else "strength",
                            "body_part_filter": "cardio" if item.cardio_exercise_id else "",
                            "exercise_name": item.movement.name,
                            "superset_exercise": item.superset_exercise_id,
                            "superset_exercise_name": (
                                item.superset_exercise.name if item.superset_exercise_id else ""
                            ),
                            "third_exercise": item.third_exercise_id,
                            "third_exercise_name": (
                                item.third_exercise.name if item.third_exercise_id else ""
                            ),
                            "goal": item.goal,
                            "training_method": item.training_method or ExerciseTrainingMethod.NORMAL,
                            "group_method": item.group_method or "",
                            "group_method_instruction": item.group_method_instruction or "",
                            "sets": item.sets,
                            "reps": item.reps,
                            "rest": item.rest,
                            "superset_sets": item.superset_sets,
                            "superset_reps": item.superset_reps,
                            "superset_rest": item.superset_rest,
                            "third_sets": item.third_sets,
                            "third_reps": item.third_reps,
                            "third_rest": item.third_rest,
                            "note": item.note,
                            "selection_reason": item.selection_reason,
                            "selection_score": item.selection_score,
                            "warmup_sets": item.warmup_sets or [],
                            "previous_performance": item.previous_performance_snapshot or {},
                            "weekly_set_targets": item.weekly_set_targets or {},
                            "prescription": {
                                "sets_min": item.sets_min,
                                "sets_max": item.sets_max,
                                "reps_min": item.reps_min,
                                "reps_max": item.reps_max,
                                "load_kg": str(item.target_load_kg) if item.target_load_kg is not None else None,
                                "load_percent_1rm": str(item.target_load_percent_1rm) if item.target_load_percent_1rm is not None else None,
                                "rpe": item.target_rpe,
                                "rir": item.target_rir,
                                "rest_seconds_min": item.rest_seconds_min,
                                "rest_seconds_max": item.rest_seconds_max,
                                "duration_seconds": item.cardio_duration_seconds,
                                "interval_count": item.cardio_interval_count,
                                "work_seconds": item.cardio_work_seconds,
                                "recovery_seconds": item.cardio_recovery_seconds,
                                "heart_rate_min": item.target_heart_rate_min,
                                "heart_rate_max": item.target_heart_rate_max,
                            },
                            "movement_prescriptions": self._serialize_movement_prescriptions(item),
                        }
                        for item in day.items.all()
                    ],
                }
            )

        correctives = [
            {
                "corrective_exercise": item.corrective_exercise_id,
                "corrective_exercise_name": item.corrective_exercise.name,
                "phase": item.phase,
                "sets": item.sets,
                "reps": item.reps,
                "note": item.note,
            }
            for item in program.corrective_items.all()
        ]
        return {
            "days": days,
            "correctives": correctives,
            "supplements": SupplementRecommendationService.serialize_program_items(program),
            "revision": program.revision,
            "algorithm_version": program.algorithm_version,
            "generation_seed": program.generation_seed,
            "generation_metadata": program.generation_metadata,
        }

    @staticmethod
    def _serialize_movement_prescriptions(item: WorkoutProgramExercise) -> dict[str, dict[str, Any]]:
        saved = {entry.slot: entry for entry in item.movement_prescriptions.all()}
        result = {}
        for slot in WorkoutProgramMovementPrescription.Slot.values:
            entry = saved.get(slot)
            if entry is None and slot == WorkoutProgramMovementPrescription.Slot.MAIN:
                method = item.training_method or ExerciseTrainingMethod.NORMAL
                target_values = {
                    "target_load_kg": item.target_load_kg,
                    "target_load_percent_1rm": item.target_load_percent_1rm,
                    "target_rpe": item.target_rpe,
                    "target_rir": item.target_rir,
                }
                instruction = AutomaticProgramService.METHOD_NOTES.get(method, "")
            elif entry is not None:
                method = entry.training_method
                instruction = entry.instruction_snapshot
                target_values = {
                    "target_load_kg": entry.target_load_kg,
                    "target_load_percent_1rm": entry.target_load_percent_1rm,
                    "target_rpe": entry.target_rpe,
                    "target_rir": entry.target_rir,
                }
            else:
                method = ExerciseTrainingMethod.NORMAL
                instruction = ""
                target_values = {
                    "target_load_kg": None,
                    "target_load_percent_1rm": None,
                    "target_rpe": None,
                    "target_rir": None,
                }
            result[slot] = {
                "training_method": method,
                "instruction": instruction,
                "target_load_kg": str(target_values["target_load_kg"]) if target_values["target_load_kg"] is not None else None,
                "target_load_percent_1rm": str(target_values["target_load_percent_1rm"]) if target_values["target_load_percent_1rm"] is not None else None,
                "target_rpe": target_values["target_rpe"],
                "target_rir": target_values["target_rir"],
            }
        return result

    @staticmethod
    def _apply_automatic_movement_rules(days_payload, exercises, *, athlete=None, generation_metadata=None):
        """Reapply movement guidance after an editor manually changes selections."""
        repetition_cache = {}

        def contains_lumbar_movement(item):
            for exercise_key in ("exercise", "superset_exercise", "third_exercise"):
                if exercise_key == "exercise" and str(item.get("exercise_type") or "strength").lower() == "cardio":
                    continue
                try:
                    exercise = exercises.get(int(item.get(exercise_key) or 0))
                except (TypeError, ValueError):
                    exercise = None
                if exercise is not None and AutomaticProgramService._is_lumbar_body_part(exercise.body_part):
                    return True
            return False

        for day in days_payload:
            day_items = day.get("items", [])
            for item in day_items:
                AutomaticProgramService._annotate_movement_rules(item, exercises)
                goal = GymProgramService._normalize_goal(item.get("goal"))
                method = str(item.get("training_method") or ExerciseTrainingMethod.NORMAL)
                for exercise_key, reps_key in (
                    ("exercise", "reps"),
                    ("superset_exercise", "superset_reps"),
                    ("third_exercise", "third_reps"),
                ):
                    if exercise_key == "exercise" and str(item.get("exercise_type") or "strength").lower() == "cardio":
                        continue
                    try:
                        exercise = exercises.get(int(item.get(exercise_key) or 0))
                    except (TypeError, ValueError):
                        exercise = None
                    if exercise is None or not ExercisePressureService.includes_time(exercise):
                        continue
                    if "ثانیه" in str(item.get(reps_key) or item.get("reps") or ""):
                        continue
                    cache_key = (goal, method)
                    if cache_key not in repetition_cache:
                        aliases = goal_lookup_aliases(goal)
                        values = list(
                            ExerciseRepetitionType.objects.filter(
                                goal__in=aliases,
                                method=method,
                                reps__icontains="ثانیه",
                            ).order_by("pk").values_list("reps", flat=True)
                        )
                        if not values and method != ExerciseTrainingMethod.NORMAL:
                            values = list(
                                ExerciseRepetitionType.objects.filter(
                                    goal__in=aliases,
                                    method=ExerciseTrainingMethod.NORMAL,
                                    reps__icontains="ثانیه",
                                ).order_by("pk").values_list("reps", flat=True)
                            )
                        repetition_cache[cache_key] = values
                    values = repetition_cache[cache_key]
                    if not values:
                        raise ValidationError(
                            _("برای حرکت زمان‌دار، نسخهٔ تکرار برحسب ثانیه در کتابخانهٔ هدف انتخاب‌شده ثبت نشده است.")
                        )
                    item[reps_key] = values[0]
            lumbar_items = [item for item in day_items if contains_lumbar_movement(item)]
            if lumbar_items:
                lumbar_item_ids = {id(item) for item in lumbar_items}
                day["items"] = [item for item in day_items if id(item) not in lumbar_item_ids] + lumbar_items

        def prescription_snapshot():
            return [
                tuple(
                    item.get(field)
                    for field in (
                        "training_method", "sets", "reps", "rest",
                        "superset_sets", "superset_reps", "superset_rest",
                        "third_sets", "third_reps", "third_rest", "target_rpe", "target_rir",
                    )
                )
                for day in days_payload
                for item in day.get("items", [])
            ]

        somatotype_metadata = (
            generation_metadata.get("somatotype")
            if isinstance(generation_metadata, dict)
            else None
        )
        somatotype_rule_enabled = bool(
            athlete is not None
            and isinstance(somatotype_metadata, dict)
            and somatotype_metadata.get("applied")
            and generation_metadata.get("algorithm_version") == AutomaticProgramService.ALGORITHM_VERSION
            and generation_metadata.get("program_goal") != "cardio"
        )
        if somatotype_rule_enabled:
            somatotype_context = AutomaticProgramService.apply_somatotype_rules_to_days(
                deepcopy(days_payload),
                exercises,
                athlete=athlete,
                goal=generation_metadata.get("program_goal") or "general",
                experience_band=(
                    generation_metadata.get("age_rule_experience_band")
                    or generation_metadata.get("experience_band")
                    or "unspecified"
                ),
            )
            applied_rules = sorted(
                (rule.pk, rule.rule_version)
                for rule in somatotype_context["rules_used"].values()
            )
            metadata_rules = sorted(
                (rule.get("id"), rule.get("version"))
                for rule in somatotype_metadata.get("applied_rules", [])
            )
            if applied_rules != metadata_rules:
                raise ValidationError(
                    _("قاعدهٔ تیپ بدنی پس از تولید پیش‌نمایش تغییر کرده است؛ برنامه را دوباره تولید کنید.")
                )
            generation_metadata["review_warnings"] = list(dict.fromkeys(
                str(warning)
                for warning in (
                    list(generation_metadata.get("review_warnings") or [])
                    + list(somatotype_context.get("warnings") or [])
                )
            ))

        age_rule_enabled = bool(
            isinstance(generation_metadata, dict)
            and generation_metadata.get("age_group") is not None
            and generation_metadata.get("algorithm_version") == AutomaticProgramService.ALGORITHM_VERSION
            and generation_metadata.get("program_goal") != "cardio"
        )
        if age_rule_enabled:
            original_prescriptions = prescription_snapshot()
            age_context = AutomaticProgramService._apply_age_training_rules(
                days_payload,
                exercises,
                athlete=athlete,
                experience_band=(
                    generation_metadata.get("age_rule_experience_band")
                    or generation_metadata.get("experience_band")
                    or "unspecified"
                ),
                readiness=generation_metadata.get("readiness") or {},
            )
            if prescription_snapshot() != original_prescriptions:
                raise ValidationError(
                    _("نسخهٔ سنی با تنظیمات پیش‌نمایش سازگار نیست؛ پیش‌نمایش را دوباره تولید و بررسی کنید.")
                )
            if (
                age_context["age_group"] != generation_metadata.get("age_group")
                or age_context["applied_rules"] != generation_metadata.get("age_rules_applied", [])
                or age_context["rule_versions"] != generation_metadata.get("age_rule_versions", [])
            ):
                raise ValidationError(
                    _("قاعدهٔ سنی پس از تولید پیش‌نمایش تغییر کرده است؛ برنامه را دوباره تولید کنید.")
                )
            generation_metadata["review_warnings"] = list(dict.fromkeys(
                str(warning)
                for warning in (
                    list(generation_metadata.get("review_warnings") or [])
                    + list(age_context.get("review_warnings") or [])
                )
            ))

        cap_warnings, adjusted, removed = AutomaticProgramService._apply_one_sided_repetition_cap(
            days_payload,
            exercises,
        )
        if adjusted or removed:
            raise ValidationError(
                _("تکرارهای حرکت یک‌طرفه باید حداکثر ۱۵ باشند و نسخهٔ چندبخشی ناسازگار انتخاب نشود؛ پیش‌نمایش را اصلاح و دوباره ذخیره کنید. %(warnings)s")
                % {"warnings": " ".join(cap_warnings)}
            )

    @transaction.atomic
    def save_program(
        self,
        *,
        program_form: Any,
        target_user: Any,
        prescribed_by: Any,
        days_payload: list[dict[str, Any]],
        correctives_payload: list[dict[str, Any]] | None = None,
        supplements_payload: list[dict[str, Any]] | None = None,
        generation_metadata: dict[str, Any] | None = None,
    ) -> WorkoutProgram:
        """Validate and atomically save an admin-authored workout program."""
        days_payload = days_payload or []
        correctives_payload = correctives_payload or []
        self._validate_payload_shape(days_payload, correctives_payload)

        exercise_ids: set[int] = set()
        cardio_exercise_ids: set[int] = set()
        corrective_ids: set[int] = set()
        for day in days_payload:
            for item in day.get("items", []):
                exercise_type = str(item.get("exercise_type") or "strength").strip().lower()
                if exercise_type == "cardio":
                    if item.get("superset_exercise") not in (None, "", 0, "0") or item.get("third_exercise") not in (None, "", 0, "0"):
                        raise ValidationError(_("حرکت هوازی را نمی‌توان در سوپرست یا حرکت سوم قرار داد."))
                    cardio_exercise_ids.add(
                        self._parse_id(item.get("exercise"), _("حرکت هوازی"))
                    )
                elif exercise_type == "strength":
                    exercise_ids.add(self._parse_id(item.get("exercise"), _("حرکت اصلی")))
                else:
                    raise ValidationError(_("نوع حرکت برنامه معتبر نیست."))
                if item.get("superset_exercise") not in (None, "", 0, "0"):
                    exercise_ids.add(self._parse_id(item.get("superset_exercise"), _("حرکت دوم سوپرست")))
                if item.get("third_exercise") not in (None, "", 0, "0"):
                    exercise_ids.add(self._parse_id(item.get("third_exercise"), _("حرکت سوم")))
        for item in correctives_payload:
            corrective_ids.add(
                self._parse_id(item.get("corrective_exercise"), _("حرکت اصلاحی"))
            )

        exercises = {
            exercise.pk: exercise
            for exercise in Exercise.objects.filter(pk__in=exercise_ids).select_related("pressure_type", "body_part")
        }
        cardio_exercises = {
            exercise.pk: exercise
            for exercise in CardioExercise.objects.filter(pk__in=cardio_exercise_ids)
        }
        correctives = {
            corrective.pk: corrective
            for corrective in CorrectiveExercise.objects.filter(pk__in=corrective_ids)
        }

        missing_exercises = exercise_ids - exercises.keys()
        if missing_exercises:
            raise ValidationError(_("یکی از حرکت‌های انتخاب‌شده در کتابخانه وجود ندارد."))
        if cardio_exercise_ids - cardio_exercises.keys():
            raise ValidationError(_("یکی از حرکت‌های هوازی انتخاب‌شده در کتابخانه وجود ندارد."))
        missing_correctives = corrective_ids - correctives.keys()
        if missing_correctives:
            raise ValidationError(_("یکی از حرکت‌های اصلاحی انتخاب‌شده در کتابخانه وجود ندارد."))

        if generation_metadata is not None and not isinstance(generation_metadata, dict):
            raise ValidationError(_("اطلاعات مبنای تولید برنامه معتبر نیست."))
        if generation_metadata is not None:
            self._apply_automatic_movement_rules(
                days_payload,
                exercises,
                athlete=target_user,
                generation_metadata=generation_metadata,
            )

        program = program_form.save(commit=False)
        is_new = program.pk is None
        was_published = False
        if not is_new:
            was_published = bool(
                WorkoutProgram.objects.filter(pk=program.pk).values_list("is_published", flat=True).first()
            )
        program.revision = 1 if is_new else (program.revision or 1) + 1
        if generation_metadata is not None:
            if not isinstance(generation_metadata, dict):
                raise ValidationError(_("اطلاعات مبنای تولید برنامه معتبر نیست."))
            program.generation_metadata = generation_metadata
            program.algorithm_version = str(generation_metadata.get("algorithm_version") or "")[:32]
            program.generation_seed = str(generation_metadata.get("seed") or "")[:64]
        program.user = target_user
        program.prescribed_by = prescribed_by
        program.full_clean()
        program.save()

        SupplementRecommendationService.save_program_supplements(
            program=program,
            payload=supplements_payload,
            athlete=target_user,
            actor=prescribed_by,
        )

        program.corrective_items.all().delete()
        method_catalog_cache = {}

        existing_days = list(program.days.all().order_by("order", "pk"))
        existing_days_by_id = {day.pk: day for day in existing_days}
        has_day_ids = any(day_data.get("id") not in (None, "") for day_data in days_payload)
        if not has_day_ids:
            # Older editor clients did not send identities. Preserve their days by
            # position while new clients use the explicit stable primary key.
            for day_data, day in zip(days_payload, existing_days):
                day_data["id"] = day.pk

        selected_day_ids = []
        for day_data in days_payload:
            raw_day_id = day_data.get("id")
            if raw_day_id in (None, ""):
                selected_day_ids.append(None)
                continue
            day_id = self._parse_id(raw_day_id, _("روز برنامه"))
            if day_id not in existing_days_by_id:
                raise ValidationError(_("روز انتخاب‌شده متعلق به این برنامه نیست."))
            selected_day_ids.append(day_id)
        if len([day_id for day_id in selected_day_ids if day_id is not None]) != len(
            {day_id for day_id in selected_day_ids if day_id is not None}
        ):
            raise ValidationError(_("یک روز برنامه بیش از یک بار انتخاب شده است."))

        # Move existing unique order values out of the way before reordering.
        order_offset = max((day.order for day in existing_days), default=0) + len(days_payload) + 1
        if existing_days:
            WorkoutProgramDay.objects.filter(program=program).update(order=F("order") + order_offset)

        retained_day_ids = set()
        for day_order, (day_data, day_id) in enumerate(zip(days_payload, selected_day_ids), start=1):
            day = existing_days_by_id.get(day_id) if day_id is not None else None
            if day is None:
                day = WorkoutProgramDay(program=program)
            day.name = self._text(day_data.get("name"), _("عنوان روز"), required=True, max_length=80)
            day.notes = self._text(day_data.get("notes"), _("توضیحات روز"), max_length=5000)
            day.scheduled_weekday = self._weekday(
                day_data.get("scheduled_weekday", day.scheduled_weekday)
            )
            day.estimated_duration_minutes = self._optional_bound(
                day_data.get("estimated_duration_minutes", day.estimated_duration_minutes),
                "estimated_duration_minutes",
                1,
                600,
            )
            day.order = day_order
            day.save()
            if day_id is not None:
                retained_day_ids.add(day_id)
            day.items.all().delete()
            for item_order, item_data in enumerate(day_data.get("items", []), start=1):
                exercise_type = str(item_data.get("exercise_type") or "strength").strip().lower()
                exercise_id = None
                cardio_exercise_id = None
                if exercise_type == "cardio":
                    cardio_exercise_id = self._parse_id(item_data.get("exercise"), _("حرکت هوازی"))
                else:
                    exercise_id = self._parse_id(item_data.get("exercise"), _("حرکت اصلی"))
                superset_id = item_data.get("superset_exercise")
                superset_id = (
                    self._parse_id(superset_id, _("حرکت دوم سوپرست"))
                    if superset_id not in (None, "", 0, "0")
                    else None
                )
                third_id = item_data.get("third_exercise")
                third_id = (
                    self._parse_id(third_id, _("حرکت سوم"))
                    if third_id not in (None, "", 0, "0")
                    else None
                )
                if superset_id and superset_id == exercise_id:
                    raise ValidationError(_("حرکت دوم سوپرست باید با حرکت اصلی متفاوت باشد."))
                if third_id and third_id == exercise_id:
                    raise ValidationError(_("حرکت سوم باید با حرکت اصلی متفاوت باشد."))
                if third_id and third_id == superset_id:
                    raise ValidationError(_("حرکت سوم باید با حرکت دوم متفاوت باشد."))
                goal = self._normalize_goal(item_data.get("goal"))
                legacy_method = str(item_data.get("training_method") or ExerciseTrainingMethod.NORMAL).strip()
                if legacy_method not in ExerciseTrainingMethod.values:
                    raise ValidationError(_("روش تمرین انتخاب‌شده معتبر نیست."))
                group_method = str(item_data.get("group_method") or "").strip()
                if legacy_method in {ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                    group_method = group_method or legacy_method
                if group_method not in {"", ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                    raise ValidationError(_("روش گروهی انتخاب‌شده معتبر نیست."))
                if legacy_method in {ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                    legacy_method = ExerciseTrainingMethod.NORMAL
                if group_method in {ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                    required_companions = 2 if group_method == ExerciseTrainingMethod.TRISET else 1
                    if not superset_id or (required_companions == 2 and not third_id):
                        raise ValidationError(_("برای روش سوپرست/تری‌ست، حرکت دوم و در تری‌ست حرکت سوم را انتخاب کنید."))
                    main_exercise = exercises.get(exercise_id)
                    companion_exercises = [exercises.get(superset_id)] + ([exercises.get(third_id)] if third_id else [])
                    main_root = (main_exercise.body_part.parent_id or main_exercise.body_part_id) if main_exercise else None
                    if any(
                        companion is None
                        or (companion.body_part.parent_id or companion.body_part_id) != main_root
                        for companion in companion_exercises[:required_companions]
                    ):
                        raise ValidationError(_("حرکت‌های سوپرست و تری‌ست باید از همان گروه بدنی حرکت اصلی باشند."))
                incoming_slots = item_data.get("movement_prescriptions") or {}
                if not isinstance(incoming_slots, dict):
                    raise ValidationError(_("تنظیمات روش و شدت حرکت‌ها معتبر نیست."))
                legacy_prescription = item_data.get("prescription") or {}
                if not isinstance(legacy_prescription, dict):
                    legacy_prescription = {}
                slot_fields = {
                    "main": ("", exercise_id or cardio_exercise_id, "sets", "reps", "rest"),
                    "superset": ("superset_", superset_id, "superset_sets", "superset_reps", "superset_rest"),
                    "third": ("third_", third_id, "third_sets", "third_reps", "third_rest"),
                }
                slot_prescriptions = {}
                for slot, (prefix, movement_id, sets_key, reps_key, rest_key) in slot_fields.items():
                    if movement_id is None:
                        continue
                    slot_input = incoming_slots.get(slot, {})
                    if not isinstance(slot_input, dict):
                        raise ValidationError(_("تنظیمات یکی از حرکت‌ها معتبر نیست."))
                    fallback_method = legacy_method if slot == "main" else ExerciseTrainingMethod.NORMAL
                    method = str(
                        slot_input.get("training_method")
                        or item_data.get(f"{prefix}training_method")
                        or fallback_method
                    ).strip()
                    if method not in ExerciseTrainingMethod.values or method in {
                        ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET
                    }:
                        raise ValidationError(_("روش تمرین هر حرکت را جداگانه و معتبر انتخاب کنید."))
                    if slot == "main":
                        raw_sets = item_data.get("sets")
                        raw_reps = item_data.get("reps")
                        raw_rest = item_data.get("rest")
                    else:
                        raw_sets = item_data.get(sets_key) or item_data.get("sets")
                        raw_reps = item_data.get(reps_key) or item_data.get("reps")
                        raw_rest = item_data.get(rest_key) or item_data.get("rest")
                    timed_movement = slot == "main" and exercise_type == "cardio"
                    if not timed_movement:
                        movement = exercises.get(movement_id)
                        timed_movement = bool(movement and ExercisePressureService.includes_time(movement))
                    slot_data = {
                        "sets": raw_sets,
                        "reps": raw_reps,
                        "rest": raw_rest,
                        "target_load_percent_1rm": (
                            slot_input.get("target_load_percent_1rm")
                            or (item_data.get("target_load_percent_1rm") if slot == "main" else None)
                            or (legacy_prescription.get("load_percent_1rm") if slot == "main" else None)
                        ),
                    }
                    fixed_method = method in {
                        ExerciseTrainingMethod.GVT,
                        ExerciseTrainingMethod.FST_7,
                        ExerciseTrainingMethod.EXPRESS_CIRCUITS,
                        ExerciseTrainingMethod.REST_PAUSE,
                    }
                    if fixed_method:
                        method_error = validate_fixed_method_prescription(
                            method, goal, slot_data, allow_timed_reps=timed_movement
                        )
                        if method_error == "gvt_goal":
                            raise ValidationError(_("GVT فقط برای هدف حجم یا قدرت نسخهٔ ثابت دارد."))
                        if method_error:
                            raise ValidationError(_("ست، تکرار یا استراحت با قواعد روش انتخاب‌شده برای این حرکت سازگار نیست."))
                    catalog_key = (goal, method)
                    if catalog_key not in method_catalog_cache:
                        if fixed_method:
                            method_catalog_cache[catalog_key] = False
                        else:
                            try:
                                AutomaticProgramService._prescription_catalogs(goal, method)
                                method_catalog_cache[catalog_key] = True
                            except ValidationError:
                                method_catalog_cache[catalog_key] = False
                    catalog_complete = method_catalog_cache[catalog_key]
                    if method in {
                        ExerciseTrainingMethod.PYRAMID,
                        ExerciseTrainingMethod.REVERSE_PYRAMID,
                        ExerciseTrainingMethod.TWENTY_ONE_REPS,
                        ExerciseTrainingMethod.DROP_SET,
                        ExerciseTrainingMethod.LOW_TO_HIGH,
                        ExerciseTrainingMethod.HIGH_TO_LOW,
                    } and not catalog_complete and not timed_movement:
                        method_label = dict(ExerciseTrainingMethod.choices).get(method, method)
                        raise ValidationError(
                            _("برای روش «%(method)s» نسخهٔ سازگار در کتابخانه کامل نیست؛ روش را اصلاح کنید یا داده‌های کتابخانه را تکمیل کنید.")
                            % {"method": method_label}
                        )
                    if catalog_complete:
                        if method in AutomaticProgramService.SET_MATCHED_REPETITION_METHODS and not timed_movement:
                            compatible_repetitions = AutomaticProgramService._repetitions_compatible_with_sets(
                                [str(raw_reps or "")], str(raw_sets or ""), method
                            )
                            if not compatible_repetitions:
                                raise ValidationError(_("تعداد تکرارهای این حرکت با روش انتخاب‌شده سازگار نیست."))
                    if not fixed_method:
                        self._validate_lookup_value(ExerciseSetType, "set_count", raw_sets, goal, method, catalog_complete)
                        if not timed_movement:
                            self._validate_lookup_value(ExerciseRepetitionType, "reps", raw_reps, goal, method, catalog_complete)
                        self._validate_lookup_value(ExerciseRestType, "rest_time", raw_rest, goal, method, catalog_complete)

                    def target_value(key, legacy_key=None):
                        value = slot_input.get(key)
                        if value in (None, "") and slot == "main":
                            value = item_data.get(legacy_key or key)
                            if value in (None, ""):
                                nested_key = {
                                    "target_load_kg": "load_kg",
                                    "target_load_percent_1rm": "load_percent_1rm",
                                    "target_rpe": "rpe",
                                    "target_rir": "rir",
                                }.get(key)
                                value = legacy_prescription.get(nested_key) if nested_key else None
                        return value

                    slot_prescriptions[slot] = {
                        "training_method": method,
                        "instruction_snapshot": AutomaticProgramService.METHOD_NOTES.get(method, ""),
                        "target_load_kg": self._optional_decimal(target_value("target_load_kg"), "target_load_kg", Decimal("0.01"), Decimal("999999.99")),
                        "target_load_percent_1rm": self._optional_decimal(target_value("target_load_percent_1rm"), "target_load_percent_1rm", Decimal("0.01"), Decimal("150")),
                        "target_rpe": self._optional_bound(target_value("target_rpe"), "target_rpe", 0, 10),
                        "target_rir": self._optional_bound(target_value("target_rir"), "target_rir", 0, 10),
                    }
                training_method = slot_prescriptions.get("main", {}).get("training_method", ExerciseTrainingMethod.NORMAL)
                note_value = self._text(item_data.get("note"), _("نکته"), max_length=5000)
                for method_instruction in set(AutomaticProgramService.METHOD_NOTES.values()):
                    suffix = f" — {method_instruction}"
                    if note_value == method_instruction:
                        note_value = ""
                    elif note_value.endswith(suffix):
                        note_value = note_value[:-len(suffix)].rstrip()
                warmup_payload = item_data.get("warmup_sets") or []
                if not isinstance(warmup_payload, list) or len(warmup_payload) > 3:
                    raise ValidationError(_("حداکثر سه ست گرم‌کردن برای هر حرکت قابل ثبت است."))
                warmup_sets = []
                for warmup in warmup_payload:
                    if not isinstance(warmup, dict) or warmup.get("percent") not in (50, 70, 85):
                        raise ValidationError(_("ساختار ست گرم‌کردن معتبر نیست."))
                    warmup_sets.append({
                        "percent": warmup["percent"],
                        "load_kg": str(self._optional_decimal(warmup.get("load_kg"), "warmup_load_kg", Decimal("0.01"), Decimal("999999.99")) or ""),
                        "reps": self._optional_bound(warmup.get("reps", 5), "warmup_reps", 1, 50) or 5,
                    })
                previous_payload = item_data.get("previous_performance") or {}
                if not isinstance(previous_payload, dict):
                    raise ValidationError(_("خلاصه عملکرد قبلی معتبر نیست."))
                previous_performance = {
                    key: previous_payload.get(key)
                    for key in ("date", "load_kg", "reps", "rpe", "rir")
                    if previous_payload.get(key) not in (None, "")
                }
                weekly_payload = item_data.get("weekly_set_targets") or {}
                if not isinstance(weekly_payload, dict) or len(weekly_payload) > 18:
                    raise ValidationError(_("تعداد ست هفتگی معتبر نیست."))
                weekly_set_targets = {}
                for week, count in weekly_payload.items():
                    week_number = self._optional_bound(week, "weekly_set_targets.week", 1, 18)
                    low, high = self._range_from_text(str(count))
                    if week_number is None or low is None or low < 1 or high > 99:
                        raise ValidationError(_("بازه ست هفتگی معتبر نیست."))
                    weekly_set_targets[str(week_number)] = str(count)
                program_item = WorkoutProgramExercise(
                    day=day,
                    exercise=exercises.get(exercise_id) if exercise_id else None,
                    cardio_exercise=(
                        cardio_exercises.get(cardio_exercise_id)
                        if cardio_exercise_id
                        else None
                    ),
                    superset_exercise=exercises.get(superset_id) if superset_id else None,
                    third_exercise=exercises.get(third_id) if third_id else None,
                    goal=goal,
                    training_method=training_method,
                    group_method=group_method,
                    group_method_instruction=AutomaticProgramService.METHOD_NOTES.get(group_method, ""),
                    sets=self._text(item_data.get("sets"), _("تعداد ست"), required=True, max_length=40),
                    reps=self._text(
                        item_data.get("reps"),
                        _("تعداد تکرار"),
                        required=not bool(cardio_exercise_id),
                        max_length=60,
                    ),
                    rest=self._text(item_data.get("rest"), _("استراحت"), max_length=40),
                    superset_sets=(
                        self._optional_movement_text(
                            item_data,
                            "superset_sets",
                            "sets",
                            _("تعداد ست حرکت دوم"),
                            40,
                        )
                        if superset_id
                        else None
                    ),
                    superset_reps=(
                        self._optional_movement_text(
                            item_data,
                            "superset_reps",
                            "reps",
                            _("تعداد تکرار حرکت دوم"),
                            60,
                        )
                        if superset_id
                        else None
                    ),
                    superset_rest=(
                        self._optional_movement_text(
                            item_data,
                            "superset_rest",
                            "rest",
                            _("استراحت حرکت دوم"),
                            40,
                        )
                        if superset_id
                        else None
                    ),
                    third_sets=(
                        self._optional_movement_text(
                            item_data,
                            "third_sets",
                            "sets",
                            _("تعداد ست حرکت سوم"),
                            40,
                        )
                        if third_id
                        else None
                    ),
                    third_reps=(
                        self._optional_movement_text(
                            item_data,
                            "third_reps",
                            "reps",
                            _("تعداد تکرار حرکت سوم"),
                            60,
                        )
                        if third_id
                        else None
                    ),
                    third_rest=(
                        self._optional_movement_text(
                            item_data,
                            "third_rest",
                            "rest",
                            _("استراحت حرکت سوم"),
                            40,
                        )
                        if third_id
                        else None
                    ),
                    note=note_value,
                    sets_min=self._optional_bound(item_data.get("sets_min"), "sets_min", 1, 99)
                    if item_data.get("sets_min") not in (None, "") else self._range_from_text(item_data.get("sets"))[0],
                    sets_max=self._optional_bound(item_data.get("sets_max"), "sets_max", 1, 99)
                    if item_data.get("sets_max") not in (None, "") else self._range_from_text(item_data.get("sets"))[1],
                    reps_min=self._optional_bound(item_data.get("reps_min"), "reps_min", 1, 1000)
                    if item_data.get("reps_min") not in (None, "") else self._range_from_text(item_data.get("reps"))[0],
                    reps_max=self._optional_bound(item_data.get("reps_max"), "reps_max", 1, 1000)
                    if item_data.get("reps_max") not in (None, "") else self._range_from_text(item_data.get("reps"))[1],
                    target_load_kg=slot_prescriptions.get("main", {}).get("target_load_kg"),
                    target_load_percent_1rm=slot_prescriptions.get("main", {}).get("target_load_percent_1rm"),
                    target_rpe=slot_prescriptions.get("main", {}).get("target_rpe"),
                    target_rir=slot_prescriptions.get("main", {}).get("target_rir"),
                    warmup_sets=warmup_sets,
                    previous_performance_snapshot=previous_performance,
                    weekly_set_targets=weekly_set_targets,
                    rest_seconds_min=self._optional_bound(item_data.get("rest_seconds_min"), "rest_seconds_min", 0, 604800)
                    if item_data.get("rest_seconds_min") not in (None, "") else self._range_from_text(item_data.get("rest"))[0],
                    rest_seconds_max=self._optional_bound(item_data.get("rest_seconds_max"), "rest_seconds_max", 0, 604800)
                    if item_data.get("rest_seconds_max") not in (None, "") else self._range_from_text(item_data.get("rest"))[1],
                    cardio_duration_seconds=self._optional_bound(item_data.get("cardio_duration_seconds"), "cardio_duration_seconds", 1, 604800),
                    cardio_interval_count=self._optional_bound(item_data.get("cardio_interval_count"), "cardio_interval_count", 1, 1000),
                    cardio_work_seconds=self._optional_bound(item_data.get("cardio_work_seconds"), "cardio_work_seconds", 1, 604800),
                    cardio_recovery_seconds=self._optional_bound(item_data.get("cardio_recovery_seconds"), "cardio_recovery_seconds", 0, 604800),
                    target_heart_rate_min=self._optional_bound(item_data.get("target_heart_rate_min"), "target_heart_rate_min", 30, 240),
                    target_heart_rate_max=self._optional_bound(item_data.get("target_heart_rate_max"), "target_heart_rate_max", 30, 240),
                    selection_reason=self._text(item_data.get("selection_reason"), _("دلیل انتخاب حرکت"), max_length=2000),
                    selection_score=self._optional_bound(item_data.get("selection_score"), "selection_score", 0, 100),
                    order=item_order,
                )
                program_item.full_clean()
                program_item.save()
                for slot, values in slot_prescriptions.items():
                    WorkoutProgramMovementPrescription.objects.create(
                        program_exercise=program_item,
                        slot=slot,
                        **values,
                    )

        removed_day_ids = set(existing_days_by_id) - retained_day_ids
        if removed_day_ids:
            WorkoutProgramDay.objects.filter(program=program, pk__in=removed_day_ids).delete()

        for item_order, item_data in enumerate(correctives_payload, start=1):
            phase = self._text(item_data.get("phase"), _("مرحله اجرا"), required=True, max_length=20)
            if phase not in WorkoutProgramCorrective.Phase.values:
                raise ValidationError(_("مرحله حرکت اصلاحی معتبر نیست."))
            corrective_id = self._parse_id(item_data.get("corrective_exercise"), _("حرکت اصلاحی"))
            WorkoutProgramCorrective.objects.create(
                program=program,
                corrective_exercise=correctives[corrective_id],
                phase=phase,
                sets=self._text(item_data.get("sets"), _("تعداد ست"), max_length=40),
                reps=self._text(item_data.get("reps"), _("تکرار/مدت"), max_length=60),
                note=self._text(item_data.get("note"), _("نکته"), max_length=5000),
                order=item_order,
            )

        if program.is_published and (is_new or not was_published):
            NotificationService.schedule_program_registered(program)
        return program

    def _validate_payload_shape(
        self,
        days_payload: list[dict[str, Any]],
        correctives_payload: list[dict[str, Any]],
    ) -> None:
        """Validate collection sizes and nested shapes before touching the database."""
        if not days_payload:
            raise ValidationError(_("حداقل یک روز برای برنامه اضافه کنید."))
        if len(days_payload) > self.MAX_DAYS:
            raise ValidationError(_("تعداد روزهای برنامه بیش از حد مجاز است."))

        total_items = 0
        for day in days_payload:
            if not isinstance(day, dict):
                raise ValidationError(_("ساختار یکی از روزهای برنامه معتبر نیست."))
            items = day.get("items")
            if not isinstance(items, list) or not items:
                raise ValidationError(_("هر روز برنامه باید حداقل یک حرکت داشته باشد."))
            if len(items) > self.MAX_ITEMS_PER_DAY:
                raise ValidationError(_("تعداد حرکت‌های یک روز بیش از حد مجاز است."))
            total_items += len(items)
            if not all(isinstance(item, dict) for item in items):
                raise ValidationError(_("ساختار حرکت‌های برنامه معتبر نیست."))
        if total_items == 0:
            raise ValidationError(_("حداقل یک حرکت برای برنامه اضافه کنید."))
        if len(correctives_payload) > self.MAX_CORRECTIVES:
            raise ValidationError(_("تعداد حرکت‌های اصلاحی بیش از حد مجاز است."))
        if not all(isinstance(item, dict) for item in correctives_payload):
            raise ValidationError(_("ساختار حرکت‌های اصلاحی معتبر نیست."))

    @staticmethod
    def _parse_id(value: Any, label: Any) -> int:
        """Parse a positive catalog primary key or raise a localized validation error."""
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise ValidationError(_("%(label)s انتخاب‌شده معتبر نیست.") % {"label": label})
        if parsed <= 0:
            raise ValidationError(_("%(label)s انتخاب‌شده معتبر نیست.") % {"label": label})
        return parsed

    @staticmethod
    def _weekday(value: Any) -> str:
        value = str(value or "").strip()
        if value not in WorkoutProgramDay.Weekday.values:
            if value:
                raise ValidationError(_("روز پیشنهادی هفته معتبر نیست."))
            return ""
        return value

    @staticmethod
    def _optional_bound(value: Any, field: str, minimum: int, maximum: int) -> int | None:
        if value in (None, ""):
            return None
        try:
            parsed = int(normalize_digits(value))
        except (TypeError, ValueError) as exc:
            raise ValidationError({field: _("مقدار باید عدد صحیح باشد.")}) from exc
        if not minimum <= parsed <= maximum:
            raise ValidationError({field: _("مقدار خارج از بازه مجاز است.")})
        return parsed

    @staticmethod
    def _optional_decimal(value: Any, field: str, minimum: Decimal, maximum: Decimal) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            parsed = Decimal(str(normalize_digits(value)).replace(",", ".").replace("٫", "."))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError({field: _("مقدار باید عددی باشد.")}) from exc
        if not parsed.is_finite() or not minimum <= parsed <= maximum:
            raise ValidationError({field: _("مقدار خارج از بازه مجاز است.")})
        return parsed

    @staticmethod
    def _range_from_text(value: Any) -> tuple[int | None, int | None]:
        """Extract only explicit exact/ranged numeric prescriptions from legacy text."""
        normalized = str(normalize_digits(value or "")).strip()
        match = re.fullmatch(r"\s*(\d{1,6})\s*(?:[-–—]|تا|to)\s*(\d{1,6})(?:\s*[^\d]*)?", normalized, re.IGNORECASE)
        if match:
            low, high = int(match.group(1)), int(match.group(2))
            if high >= low:
                return low, high
            return None, None
        match = re.fullmatch(r"\s*(\d{1,6})(?:\s*[^\d]*)?", normalized)
        if match:
            value = int(match.group(1))
            return value, value
        return None, None

    @staticmethod
    def _text(
        value: Any,
        label: Any,
        *,
        required: bool = False,
        max_length: int | None = None,
    ) -> str:
        """Normalize and validate a bounded text field from an editor payload."""
        value = str(value or "").strip()
        if required and not value:
            raise ValidationError(_("%(label)s را وارد کنید.") % {"label": label})
        if max_length and len(value) > max_length:
            raise ValidationError(
                _("%(label)s نباید بیشتر از %(length)s کاراکتر باشد.")
                % {"label": label, "length": max_length}
            )
        return value

    @classmethod
    def _optional_movement_text(
        cls,
        item_data: dict[str, Any],
        key: str,
        fallback_key: str,
        label: Any,
        max_length: int,
    ) -> str:
        """Read an optional superset/triset field, falling back to the main value."""
        value = item_data.get(key)
        if value is None:
            value = item_data.get(fallback_key)
        return cls._text(value, label, max_length=max_length)

    @staticmethod
    def _normalize_goal(value: Any) -> str:
        """Store the stable database key while accepting legacy Persian values."""
        value = str(value or "").strip()
        if not value:
            return ""
        return ExerciseGoalService.canonical_key(value)[:80]

    @classmethod
    def _validate_lookup_value(
        cls,
        model,
        field: str,
        value: Any,
        goal: str,
        method: str = ExerciseTrainingMethod.NORMAL,
        method_catalog_complete: bool = False,
    ) -> None:
        if not goal or not str(value or "").strip():
            return
        goal_key = ExerciseGoalService.canonical_key(goal)
        goal_obj = ExerciseGoal.objects.filter(name_en__iexact=goal_key).order_by("pk").first()
        if goal_obj is None:
            return
        aliases = cls._goal_aliases(goal_obj)
        lookup = model.objects.filter(**{f"{field}__iexact": str(value).strip()})
        goal_rows = [item for item in lookup if (item.goal or "").strip().lower() in {alias.lower() for alias in aliases}]
        if not goal_rows:
            raise ValidationError(_("مقدار %(field)s با هدف انتخاب‌شده سازگار نیست.") % {"field": field})
        method_rows = model.objects.filter(method=method, goal__in=aliases)
        if method_catalog_complete and method_rows.exists() and not any(item.method == method for item in goal_rows):
            raise ValidationError(_("مقدار %(field)s با روش تمرین انتخاب‌شده سازگار نیست.") % {"field": field})

    @staticmethod
    def _goal_aliases(goal_obj) -> set[str]:
        key = ExerciseGoalService.canonical_key(goal_obj.name_en)
        return set(goal_lookup_aliases(key)) | {
            goal_obj.name_en,
            goal_obj.name,
        }
