from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext_lazy as _
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View
from django.views.generic import TemplateView
from django.views.decorators.http import require_GET

from account.models import (
    CorrectiveExercise,
    Exercise,
    ExerciseTrainingMethod,
    TrainingAdjustmentRecommendation,
    WorkoutDayReadinessDecision,
    WorkoutPerformanceRecord,
    WorkoutBestRecord,
    WorkoutProgram,
    WorkoutProgramDay,
    WorkoutProgramDayProgress,
    WorkoutProgramExercise,
    WorkoutProgramFeedback,
    WorkoutProgramPayment,
    WorkoutSession,
    WorkoutSetResult,
)
from account.portal_mixins import UserPortalRequiredMixin
from account.services.exercise_pressure_service import ExercisePressureService
from account.services.gym_program_pdf import build_program_pdf
from account.services.gym_program_service import GymProgramService
from account.services.training_data_service import TrainingDataService
from account.services.training_periodization_service import TrainingPeriodizationService
from account.services.training_recommendation_review_service import TrainingRecommendationReviewService
from account.services.workout_readiness_service import WorkoutReadinessService
from account.domain.exercise_goals import canonical_goal_key
from account.utils import normalize_digits
from account.view_mixins import AccountPageMixin


gym_program_service = GymProgramService()


def _wants_json_response(request) -> bool:
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
    )


def _has_workout_program_access(user, program) -> bool:
    return bool(
        program
        and (
            not program.requires_payment
            or WorkoutProgramPayment.objects.filter(
                program=program,
                user=user,
                status=WorkoutProgramPayment.Status.PAID,
            ).exists()
        )
    )


@require_GET
def workout_offline_service_worker(request):
    worker_path = Path(settings.BASE_DIR) / "assets" / "js" / "workout-programs-sw.js"
    response = HttpResponse(worker_path.read_bytes(), content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/accounts/profile/workout-programs/"
    response["Cache-Control"] = "no-cache"
    return response

class ProfileWorkoutProgramsView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-workout-programs.html"
    active_section = "workout"
    account_title = _("برنامه بدنسازی")
    account_description = _("برنامه تمرینی تجویز‌شده، حرکت‌ها و نکات مربی را آنلاین دنبال کنید.")

    GOAL_LABELS = {
        "general": _("آمادگی عمومی"),
        "strength": _("قدرت"),
        "hypertrophy": _("حجم عضلانی"),
        "fat_burning": _("چربی‌سوزی"),
        "endurance": _("استقامت"),
        "power": _("توان"),
        "cardio": _("هوازی"),
    }

    @classmethod
    def _goal_label(cls, value):
        return cls.GOAL_LABELS.get(canonical_goal_key(value))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        programs = list(gym_program_service.get_program_queryset().filter(
            user=self.request.user,
            is_published=True,
        ))
        feedbacks = list(
            WorkoutProgramFeedback.objects.filter(
                program_id__in=[program.pk for program in programs]
            ).select_related("day")
        )
        feedback_by_day = {
            feedback.day_id: feedback
            for feedback in feedbacks
            if feedback.day_id is not None
        }
        latest_sessions_by_day = {}
        day_ids = [day.pk for program in programs for day in program.days.all()]
        today = timezone.localdate()
        decisions_by_day = {
            decision.day_id: decision
            for decision in WorkoutDayReadinessDecision.objects.filter(
                day_id__in=day_ids,
                decision_date=today,
            )
        }
        mood_eligible = WorkoutReadinessService.is_mood_eligible(
            self.request.user,
            on_date=today,
        )
        for session in WorkoutSession.objects.filter(
            user=self.request.user,
            program_day_id__in=day_ids,
        ).order_by("-started_at", "-pk"):
            latest_sessions_by_day.setdefault(session.program_day_id, session)
        legacy_feedback_by_program = {}
        latest_feedback_by_program = {}
        for feedback in sorted(
            feedbacks,
            key=lambda item: item.submitted_at,
            reverse=True,
        ):
            latest_feedback_by_program.setdefault(feedback.program_id, feedback)
            if feedback.day_id is None:
                legacy_feedback_by_program.setdefault(feedback.program_id, feedback)

        for program in programs:
            program.can_access = _has_workout_program_access(self.request.user, program)
            program.training_cycle = TrainingPeriodizationService.current_week(program)
            program.periodization_plan = (program.generation_metadata or {}).get("periodization") or {}
            corrective_items = list(program.corrective_items.all())
            program.warmup_correctives = [
                item for item in corrective_items if item.phase == "warmup"
            ]
            program.cooldown_correctives = [
                item for item in corrective_items if item.phase == "cooldown"
            ]
            program.user_feedback = latest_feedback_by_program.get(program.pk)
            metadata = program.generation_metadata if isinstance(program.generation_metadata, dict) else {}
            program.workout_goal_label = self._goal_label(metadata.get("program_goal"))
            for day_index, day in enumerate(program.days.all()):
                day.user_feedback = feedback_by_day.get(day.pk)
                day.latest_session = latest_sessions_by_day.get(day.pk)
                day.readiness_decision = decisions_by_day.get(day.pk)
                day.readiness_prompt_available = mood_eligible and day.readiness_decision is None
                day.completion_weeks = program.duration_weeks
                day.completed_count = min(
                    getattr(getattr(day, "progress", None), "completed_count", 0),
                    program.duration_weeks,
                )
                day.completion_checks = range(1, program.duration_weeks + 1)
                goal_labels = []
                program_goal_label = program.workout_goal_label
                if program_goal_label:
                    goal_labels.append(str(program_goal_label))
                else:
                    for item in day.items.all():
                        item_goal_label = self._goal_label(item.goal)
                        if item_goal_label:
                            label = str(item_goal_label)
                            if label not in goal_labels:
                                goal_labels.append(label)
                goal_text = "، ".join(goal_labels) if goal_labels else str(_("هدف ثبت نشده"))
                summary_parts = [str(_("هدف: %(goal)s") % {"goal": goal_text})]
                if day.estimated_duration_minutes:
                    summary_parts.append(
                        str(_("مدت: %(minutes)s دقیقه") % {"minutes": day.estimated_duration_minutes})
                    )
                day.workout_summary = " · ".join(summary_parts)
                if day.user_feedback is None and day_index == 0:
                    day.user_feedback = legacy_feedback_by_program.get(program.pk)
            self._attach_performance_context(program, decisions_by_day=decisions_by_day, at=today)
            self._attach_best_record_context(program, decisions_by_day=decisions_by_day, at=today)
        context["programs"] = programs
        context["workout_offline_user_id"] = self.request.user.pk
        context["workout_readiness_date"] = today.isoformat()
        context["workout_readiness_timezone"] = timezone.get_current_timezone_name()
        try:
            requested_program_id = int(self.request.GET.get("open_program", ""))
        except (TypeError, ValueError):
            requested_program_id = None
        context["selected_program_id"] = next(
            (
                program.pk
                for program in programs
                if program.pk == requested_program_id and program.can_access
            ),
            None,
        )
        return context
    @staticmethod
    def _attach_performance_context(program, *, decisions_by_day=None, at=None):
        days = list(program.days.all())
        decisions_by_day = decisions_by_day or {}
        groups_by_day = {
            day.pk: ProfileWorkoutProgramsView._build_performance_groups(
                list(day.items.all()),
                program=program,
                decisions_by_day={day.pk: decisions_by_day.get(day.pk)},
                at=at,
            )
            for day in days
        }
        exercise_ids = {
            group["exercise"].pk
            for groups in groups_by_day.values()
            for group in groups
        }
        records = list(
            WorkoutPerformanceRecord.objects.filter(
                user=program.user,
                exercise_id__in=exercise_ids,
            )
        )
        records_by_movement = defaultdict(list)
        for record in records:
            records_by_movement[
                (
                    record.exercise_id,
                    ProfileWorkoutProgramsView._normalize_repetition_key(
                        record.repetitions
                    ),
                )
            ].append(record)

        mode_units = {
            WorkoutPerformanceRecord.Mode.WEIGHT: _("کیلوگرم"),
            WorkoutPerformanceRecord.Mode.BODY_WEIGHT: _("کیلوگرم"),
            WorkoutPerformanceRecord.Mode.TIME: _("ثانیه"),
        }
        mode_choices = WorkoutPerformanceRecord.Mode.choices
        mode_values = {mode_value for mode_value, _mode_label in mode_choices}
        for day in days:
            for item in day.items.all():
                item.performance_movements = []

        for day in days:
            day.performance_movements = []
            for group in groups_by_day[day.pk]:
                exercise = group["exercise"]
                repetitions = group["repetitions"]
                movement_records = records_by_movement.get(
                    (
                        exercise.pk,
                        ProfileWorkoutProgramsView._normalize_repetition_key(
                            repetitions
                        ),
                    ),
                    [],
                )
                latest_record = max(
                    movement_records,
                    key=lambda record: record.updated_at,
                    default=None,
                )
                previous_record = max(
                    (
                        record
                        for record in movement_records
                        if record.program_id != program.pk
                    ),
                    key=lambda record: record.updated_at,
                    default=None,
                )
                modes = []
                for mode_value, mode_label in mode_choices:
                    mode_records = [
                        record
                        for record in movement_records
                        if record.mode == mode_value
                    ]
                    values_by_set = {
                        record.set_number: record.value
                        for record in mode_records
                    }
                    best_value = max(
                        (record.value for record in mode_records),
                        default=None,
                    )

                    modes.append(
                        {
                            "value": mode_value,
                            "label": mode_label,
                            "unit": mode_units[mode_value],
                            "step": "1" if mode_value == WorkoutPerformanceRecord.Mode.TIME else "0.01",
                            "best": best_value,
                            "sets": [
                                {
                                    "number": set_number,
                                    "value": values_by_set.get(set_number),
                                }
                                for set_number in range(1, group["set_count"] + 1)
                            ],
                        }
                )
                saved_mode = next(
                    (
                        source["item"].performance_modes.get(source["slot"])
                        for source in group["sources"]
                        if isinstance(source["item"].performance_modes, dict)
                        and source["item"].performance_modes.get(source["slot"]) in mode_values
                    ),
                    None,
                )
                movement_context = {
                    "exercise": exercise,
                    "slot": group["sources"][0]["slot"],
                    "input_prefix": group["input_prefix"],
                    "selected_mode": (
                        saved_mode
                        or (
                            latest_record.mode
                            if latest_record
                            else WorkoutPerformanceRecord.Mode.WEIGHT
                        )
                    ),
                    "modes": modes,
                    "repetitions": repetitions,
                    "source_count": len(group["sources"]),
                    "previous_record": previous_record,
                }
                day.performance_movements.append(movement_context)
                for source in group["sources"]:
                    source_saved_modes = source["item"].performance_modes
                    source_selected_mode = (
                        source_saved_modes.get(source["slot"])
                        if isinstance(source_saved_modes, dict)
                        and source_saved_modes.get(source["slot"]) in mode_values
                        else movement_context["selected_mode"]
                    )
                    _source_set_min, source_set_count = gym_program_service._range_from_text(source["sets"])
                    source_set_count = source_set_count or gym_program_service.parse_set_count(source["sets"])
                    source_modes = [
                        {
                            **mode,
                            "sets": mode["sets"][:source_set_count],
                        }
                        for mode in movement_context["modes"]
                    ]
                    source["item"].performance_movements.append(
                        {
                            **movement_context,
                            "slot": source["slot"],
                            "input_prefix": (
                                f"performance_{source['item'].pk}_{source['slot']}"
                            ),
                            "selected_mode": source_selected_mode,
                            "modes": source_modes,
                        }
                    )

    @staticmethod
    def _attach_best_record_context(program, *, decisions_by_day=None, at=None):
        days = list(program.days.all())
        decisions_by_day = decisions_by_day or {}
        exercise_ids = {
            exercise.pk
            for day in days
            for item in day.items.all()
            for exercise in (item.exercise, item.superset_exercise, item.third_exercise)
            if exercise is not None
        }
        records = {
            record.exercise_id: record
            for record in WorkoutBestRecord.objects.filter(
                user=program.user,
                exercise_id__in=exercise_ids,
            )
        }
        approved_loads = {}
        for recommendation in TrainingAdjustmentRecommendation.objects.filter(
            user=program.user,
            exercise_id__in=exercise_ids,
            status__in=TrainingRecommendationReviewService.APPROVED_STATUSES,
            reviewed_load_kg__isnull=False,
        ).exclude(reviewed_load_kg__lte=0).order_by("-reviewed_at", "-pk"):
            approved_loads.setdefault(
                (recommendation.exercise_id, recommendation.slot),
                recommendation.reviewed_load_kg,
            )
        last_records = {}
        last_set_records = {}
        for result in WorkoutSetResult.objects.filter(
            session__user=program.user,
            exercise_id__in=exercise_ids,
            completed=True,
        ).select_related("session").order_by("-session__started_at", "-session__pk", "pk"):
            last_set_records.setdefault(
                (result.exercise_id, result.slot, result.set_number),
                result,
            )
            entry = last_records.setdefault(
                (result.exercise_id, result.slot),
                {"load": None, "duration": None, "body_weight": None, "at": result.session.started_at},
            )
            if entry["load"] is None and result.actual_load_kg is not None:
                entry["load"] = result.actual_load_kg
            if entry["duration"] is None and result.duration_seconds is not None:
                entry["duration"] = result.duration_seconds
            if entry["body_weight"] is None and result.body_weight_kg is not None:
                entry["body_weight"] = result.body_weight_kg
        for day in days:
            rows = []
            for item in day.items.all():
                saved_prescriptions = {entry.slot: entry for entry in item.movement_prescriptions.all()}
                movement_slots = (
                    (
                        "main", item.movement,
                        WorkoutReadinessService.effective_sets(
                            program,
                            item,
                            "main",
                            decision=decisions_by_day.get(day.pk),
                            at=at,
                        ),
                        item.reps, item.rest, "",
                    ),
                    (
                        "superset",
                        item.superset_exercise,
                        WorkoutReadinessService.effective_sets(
                            program,
                            item,
                            "superset",
                            decision=decisions_by_day.get(day.pk),
                            at=at,
                        ),
                        item.superset_reps if item.superset_reps is not None else item.reps,
                        item.superset_rest if item.superset_rest is not None else item.rest,
                        _("سوپرست با حرکت بالا"),
                    ),
                    (
                        "third",
                        item.third_exercise,
                        WorkoutReadinessService.effective_sets(
                            program,
                            item,
                            "third",
                            decision=decisions_by_day.get(day.pk),
                            at=at,
                        ),
                        item.third_reps if item.third_reps is not None else item.reps,
                        item.third_rest if item.third_rest is not None else item.rest,
                        _("حرکت سوم برای دو حرکت بالا"),
                    ),
                )
                for slot, exercise, sets, reps, rest, label in movement_slots:
                    if exercise is None:
                        continue
                    slot_prescription = saved_prescriptions.get(slot)
                    training_method = (
                        slot_prescription.training_method
                        if slot_prescription
                        else item.training_method if slot == "main" else ExerciseTrainingMethod.NORMAL
                    )
                    method_instruction = (
                        slot_prescription.instruction_snapshot
                        if slot_prescription
                        else ""
                    )
                    target_load_kg = slot_prescription.target_load_kg if slot_prescription else (
                        item.target_load_kg if slot == "main" else None
                    )
                    target_load_percent_1rm = slot_prescription.target_load_percent_1rm if slot_prescription else (
                        item.target_load_percent_1rm if slot == "main" else None
                    )
                    target_rpe = slot_prescription.target_rpe if slot_prescription else (
                        item.target_rpe if slot == "main" else None
                    )
                    target_rir = slot_prescription.target_rir if slot_prescription else (
                        item.target_rir if slot == "main" else None
                    )
                    record_context = ProfileWorkoutProgramsView._movement_record_context(
                        program.user,
                        exercise,
                        slot,
                        approved_loads=approved_loads,
                        last_records=last_records,
                    )
                    tracks_each_set = training_method in {
                        ExerciseTrainingMethod.HIGH_TO_LOW,
                        ExerciseTrainingMethod.LOW_TO_HIGH,
                        ExerciseTrainingMethod.PYRAMID,
                        ExerciseTrainingMethod.REVERSE_PYRAMID,
                    }
                    set_count = gym_program_service.parse_set_count(sets)
                    set_reps = ProfileWorkoutProgramsView._set_repetition_targets(
                        reps,
                        set_count,
                        training_method,
                    )
                    entry_count = set_count if tracks_each_set else 1
                    set_entries = []
                    for number in range(1, entry_count + 1):
                        previous_set = last_set_records.get((exercise.pk, slot, number))
                        entry_record_context = record_context
                        if previous_set is not None:
                            entry_record_context = ProfileWorkoutProgramsView._movement_record_context(
                                program.user,
                                exercise,
                                slot,
                                approved_loads=approved_loads,
                                last_records={},
                                last_entry_override={
                                    "load": previous_set.actual_load_kg,
                                    "duration": previous_set.duration_seconds,
                                    "body_weight": previous_set.body_weight_kg,
                                    "at": previous_set.session.started_at,
                                },
                            )
                        set_entries.append({
                            "number": number,
                            "reps": set_reps[number - 1],
                            "record_default": entry_record_context["record_default"],
                            "last_record": entry_record_context["last_record"],
                            "last_duration": entry_record_context["last_duration"],
                            "last_record_at": entry_record_context["last_record_at"],
                        })
                    rows.append(
                        {
                            "item": item,
                            "slot": slot,
                            "exercise": exercise,
                            "is_cardio": slot == "main" and bool(item.cardio_exercise_id),
                            "sets": sets,
                            "reps": reps,
                            "rest": rest,
                            "training_method": training_method,
                            "training_method_label": (
                                slot_prescription.get_training_method_display()
                                if slot_prescription
                                else dict(ExerciseTrainingMethod.choices).get(training_method, str(training_method))
                            ),
                            "method_instruction": method_instruction,
                            "group_method": item.group_method if slot == "main" else "",
                            "group_method_label": item.get_group_method_display() if slot == "main" else "",
                            "group_method_instruction": item.group_method_instruction if slot == "main" else "",
                            "target_load_kg": target_load_kg,
                            "target_load_percent_1rm": target_load_percent_1rm,
                            "target_rpe": target_rpe,
                            "target_rir": target_rir,
                            "label": label,
                            "record": records.get(exercise.pk) if not (slot == "main" and item.cardio_exercise_id) else None,
                            "input_name": f"best_record_{exercise.pk}" if not (slot == "main" and item.cardio_exercise_id) else "",
                            "set_count": gym_program_service.parse_set_count(sets),
                            "tracks_each_set": tracks_each_set,
                            "set_reps": set_reps,
                            "set_entries": set_entries,
                            "session_prefix": f"session_{item.pk}_{slot}",
                            **record_context,
                        }
                    )
            day.workout_rows = rows

    @staticmethod
    def _set_repetition_targets(repetitions, set_count, training_method):
        set_tracked_methods = {
            ExerciseTrainingMethod.HIGH_TO_LOW,
            ExerciseTrainingMethod.LOW_TO_HIGH,
            ExerciseTrainingMethod.PYRAMID,
            ExerciseTrainingMethod.REVERSE_PYRAMID,
        }
        if training_method not in set_tracked_methods:
            return [str(repetitions or "")]
        targets = re.findall(r"\d+", normalize_digits(repetitions or ""))
        return [targets[index] if index < len(targets) else "—" for index in range(set_count)]

    @staticmethod
    def _movement_record_context(
        user,
        exercise,
        slot,
        *,
        approved_loads,
        last_records,
        last_entry_override=None,
    ):
        """Pressure-aware inputs and the history shown beside them."""
        kind = ExercisePressureService.kind(exercise)
        time_based = ExercisePressureService.includes_time(exercise)
        has_body_weight = ExercisePressureService.uses_body_weight(kind)
        has_external_load = (
            ExercisePressureService.includes_external_load(exercise)
            or kind == ExercisePressureService.LOAD
        )
        last_entry = last_entry_override or last_records.get((exercise.pk, slot)) or {}
        has_load_record = has_external_load or has_body_weight
        coach_record = approved_loads.get((exercise.pk, slot)) if has_load_record else None
        last_record = last_entry.get("load")
        last_duration = last_entry.get("duration") if time_based else None
        record_label = _("رکورد (کیلوگرم)")
        record_hint = ""
        effective_default = coach_record if coach_record is not None else last_record
        record_default = effective_default
        current_body_weight = user.weight_kg
        default_body_weight = (
            current_body_weight
            if coach_record is not None
            else last_entry.get("body_weight") or current_body_weight
        )
        if kind == ExercisePressureService.BODYWEIGHT_PLUS_LOAD and effective_default is not None:
            record_default = max(effective_default - (default_body_weight or 0), 0)
        elif kind == ExercisePressureService.ASSISTED and effective_default is not None:
            record_default = max((default_body_weight or 0) - effective_default, 0)
        if time_based and not has_external_load and not has_body_weight:
            record_label = _("رکورد (ثانیه)")
            record_hint = _("رکورد این حرکت بر حسب ثانیه ثبت می‌شود.")
            record_default = last_duration
        elif kind == ExercisePressureService.BODYWEIGHT:
            record_label = _("رکورد (کیلوگرم)")
            record_hint = _("وزن بدن شما به‌عنوان رکورد این حرکت ثبت می‌شود.")
            record_default = current_body_weight
        elif kind == ExercisePressureService.BODYWEIGHT_PLUS_LOAD:
            record_label = _("وزنه اضافه (کیلوگرم)")
            record_hint = _("وزنه واردشده به وزن بدن شما اضافه و به‌عنوان رکورد ثبت می‌شود.")
        elif kind == ExercisePressureService.ASSISTED:
            record_label = _("وزنه کمکی (کیلوگرم)")
            record_hint = _("وزنه کمکی از وزن بدن شما کم می‌شود و به‌عنوان رکورد ثبت می‌گردد.")
        if time_based and (has_external_load or has_body_weight):
            record_hint = " ".join(
                str(value)
                for value in (
                    record_hint,
                    _("مدت اجرا نیز جداگانه بر حسب ثانیه ثبت می‌شود."),
                )
                if value
            )
        return {
            "record_kind": kind,
            "record_label": record_label,
            "record_hint": record_hint,
            "record_unit": _("کیلوگرم"),
            "record_input": "actual_load_kg",
            "record_default": record_default,
            "coach_record": coach_record,
            "last_record": last_record,
            "last_duration": last_duration,
            "duration_default": last_duration,
            "has_body_weight": has_body_weight,
            "has_external_load": has_external_load,
            "uses_seconds": time_based,
            "current_body_weight": current_body_weight,
            "last_record_at": last_entry.get("at"),
        }

    @staticmethod
    def _normalize_repetition_key(repetitions):
        normalized = normalize_digits(repetitions or "").strip()
        parts = re.findall(r"\d+", normalized)
        if not parts:
            return normalized
        return "-".join(parts)

    @staticmethod
    def _build_performance_groups(items, *, program=None, decisions_by_day=None, at=None):
        groups = {}
        decisions_by_day = decisions_by_day or {}
        for item in items:
            movement_slots = (
                ("main", item.exercise, item.sets, item.reps, item.rest),
                (
                    "superset",
                    item.superset_exercise,
                    item.superset_sets or item.sets,
                    item.superset_reps if item.superset_reps is not None else item.reps,
                    item.superset_rest if item.superset_rest is not None else item.rest,
                ),
                (
                    "third",
                    item.third_exercise,
                    item.third_sets or item.sets,
                    item.third_reps if item.third_reps is not None else item.reps,
                    item.third_rest if item.third_rest is not None else item.rest,
                ),
            )
            for slot, exercise, sets, reps, rest in movement_slots:
                if program:
                    sets = WorkoutReadinessService.effective_sets(
                        program,
                        item,
                        slot,
                        decision=decisions_by_day.get(item.day_id),
                        at=at,
                    )
                if exercise is None:
                    continue
                repetitions = str(reps or "").strip()
                key = (
                    exercise.pk,
                    ProfileWorkoutProgramsView._normalize_repetition_key(
                        repetitions
                    ),
                )
                group = groups.setdefault(
                    key,
                    {
                        "exercise": exercise,
                        "repetitions": repetitions,
                        "set_count": 1,
                        "sources": [],
                        "input_prefix": f"performance_{item.pk}_{slot}",
                    },
                )
                _set_min, set_count = gym_program_service._range_from_text(sets)
                group["set_count"] = max(group["set_count"], set_count or gym_program_service.parse_set_count(sets))
                group["sources"].append(
                    {
                        "item": item,
                        "slot": slot,
                        "sets": sets,
                        "reps": repetitions,
                        "rest": rest,
                    }
                )
        return list(groups.values())


class ProfileWorkoutProgramReadinessDecisionView(UserPortalRequiredMixin, View):
    """Record the athlete's same-day decision about a workout set reduction."""

    def post(self, request, pk, day_id):
        program = get_object_or_404(
            gym_program_service.get_program_queryset(),
            pk=pk,
            user=request.user,
            is_published=True,
        )
        if not _has_workout_program_access(request.user, program):
            return JsonResponse({"ok": False, "message": str(_("دسترسی به این برنامه فعال نیست."))}, status=403)
        day = get_object_or_404(WorkoutProgramDay, pk=day_id, program=program)
        expected_date = parse_date((request.POST.get("readiness_adjustment_date") or "").strip())
        today = timezone.localdate()
        if expected_date != today:
            return JsonResponse(
                {"ok": False, "message": str(_("این پیشنهاد فقط برای امروز معتبر است؛ صفحه را تازه کنید."))},
                status=400,
            )
        try:
            saved = WorkoutReadinessService.record_decision(
                user=request.user,
                day=day,
                decision=(request.POST.get("decision") or "").strip(),
                on_date=today,
            )
        except ValidationError as exc:
            return JsonResponse(
                {
                    "ok": False,
                    "message": str(exc.messages[0]) if exc.messages else str(_("انتخاب ثبت نشد.")),
                },
                status=400,
            )
        return JsonResponse(
            {
                "ok": True,
                "decision": saved.decision,
                "decision_date": saved.decision_date.isoformat(),
                "message": str(_("انتخاب شما برای همین جلسه و امروز ثبت شد.")),
            }
        )


class ProfileWorkoutProgramPerformanceView(UserPortalRequiredMixin, View):
    """Save workout set values and optional difficulty feedback for the owner."""

    def post(self, request, pk):
        program = get_object_or_404(
            gym_program_service.get_program_queryset(),
            pk=pk,
            user=request.user,
            is_published=True,
        )
        if not _has_workout_program_access(request.user, program):
            messages.info(request, _("برای مشاهده این برنامه ابتدا هزینه آن را پرداخت کنید."))
            return redirect("register:profile_workout_programs")
        day_id = (request.POST.get("day_id") or "").strip()
        selected_day = None
        if day_id:
            selected_day = get_object_or_404(
                WorkoutProgramDay,
                pk=day_id,
                program=program,
            )
            item_queryset = selected_day.items
        else:
            item_queryset = WorkoutProgramExercise.objects.filter(day__program=program)
        readiness_decision_date = parse_date(
            (request.POST.get("readiness_adjustment_date") or "").strip()
        )
        effective_date = readiness_decision_date or timezone.localdate()
        readiness_decision = None
        if selected_day is not None and readiness_decision_date is not None:
            readiness_decision = WorkoutDayReadinessDecision.objects.filter(
                day=selected_day,
                decision_date=readiness_decision_date,
                decision=WorkoutDayReadinessDecision.Decision.ACCEPTED,
            ).first()
        decisions_by_day = (
            {selected_day.pk: readiness_decision}
            if selected_day is not None
            else {}
        )
        items = list(
            item_queryset.select_related(
                "exercise",
                "superset_exercise",
                "third_exercise",
            ).prefetch_related("movement_prescriptions")
        )
        best_record_fields = {
            key: request.POST.getlist(key)
            for key in request.POST
            if key.startswith("best_record_")
        }
        if best_record_fields:
            return self._save_best_records(request, program, selected_day, items, best_record_fields)
        valid_modes = set(WorkoutPerformanceRecord.Mode.values)
        performance_values = []
        session_sets = []
        original_modes = {
            item.pk: item.performance_modes
            if isinstance(item.performance_modes, dict)
            else {}
            for item in items
        }
        selected_modes_by_item = {
            item_id: dict(saved_modes)
            for item_id, saved_modes in original_modes.items()
        }
        errors: list[tuple[str | None, str]] = []

        movement_slots = (
            ("main", "exercise", "cardio_exercise", "reps", "sets"),
            ("superset", "superset_exercise", None, "superset_reps", "superset_sets"),
            ("third", "third_exercise", None, "third_reps", "third_sets"),
        )
        for item in items:
            saved_prescriptions = {entry.slot: entry for entry in item.movement_prescriptions.all()}
            for slot, exercise_field, cardio_field, reps_field, sets_field in movement_slots:
                movement = getattr(item, exercise_field) if exercise_field else None
                cardio = getattr(item, cardio_field) if cardio_field else None
                if slot == "main" and cardio is not None:
                    movement = None
                if movement is None and cardio is None:
                    continue
                slot_prescription = saved_prescriptions.get(slot)
                training_method = (
                    slot_prescription.training_method
                    if slot_prescription
                    else item.training_method if slot == "main" else ExerciseTrainingMethod.NORMAL
                )
                tracks_each_set = training_method in {
                    ExerciseTrainingMethod.HIGH_TO_LOW,
                    ExerciseTrainingMethod.LOW_TO_HIGH,
                    ExerciseTrainingMethod.PYRAMID,
                    ExerciseTrainingMethod.REVERSE_PYRAMID,
                }
                planned_reps = getattr(item, reps_field, None) or item.reps
                planned_sets = getattr(item, sets_field, None) or item.sets
                planned_sets = WorkoutReadinessService.effective_sets(
                    program,
                    item,
                    slot,
                    decision=readiness_decision,
                    at=effective_date,
                )
                prefix = f"session_{item.pk}_{slot}"
                result_count = gym_program_service.parse_set_count(planned_sets) if tracks_each_set else 1
                for set_number in range(1, result_count + 1):
                    field_prefix = f"{prefix}_{set_number}"
                    raw_fields = {
                        "actual_reps": request.POST.get(f"{field_prefix}_actual_reps"),
                        "actual_load_kg": request.POST.get(f"{field_prefix}_actual_load_kg"),
                        "duration_seconds": request.POST.get(f"{field_prefix}_duration_seconds"),
                        "distance_m": request.POST.get(f"{field_prefix}_distance_m"),
                        "average_heart_rate_bpm": request.POST.get(f"{field_prefix}_average_heart_rate_bpm"),
                        "peak_heart_rate_bpm": request.POST.get(f"{field_prefix}_peak_heart_rate_bpm"),
                        "rpe": request.POST.get(f"{field_prefix}_rpe"),
                        "rir": request.POST.get(f"{field_prefix}_rir"),
                    }
                    has_outcome = any((value or "").strip() for value in raw_fields.values())
                    attempted = request.POST.get(f"{field_prefix}_attempted") == "1"
                    completed = request.POST.get(f"{field_prefix}_completed") == "1"
                    if not has_outcome and not (attempted and not completed):
                        continue
                    session_sets.append({
                        "program_exercise_id": item.pk,
                        "slot": slot,
                        "set_number": set_number,
                        **raw_fields,
                        "completed": completed,
                    })

        for group in ProfileWorkoutProgramsView._build_performance_groups(
            items,
            program=program,
            decisions_by_day=decisions_by_day,
            at=effective_date,
        ):
            posted_sources = [
                (
                    source,
                    f"performance_{source['item'].pk}_{source['slot']}",
                )
                for source in group["sources"]
                if request.POST.get(
                    f"performance_{source['item'].pk}_{source['slot']}_mode"
                )
            ]
            if len(posted_sources) > 1:
                entries = [
                    (
                        source,
                        prefix,
                        gym_program_service.parse_set_count(source["sets"]),
                    )
                    for source, prefix in posted_sources
                ]
            else:
                entries = [
                    (
                        group["sources"][0],
                        group["input_prefix"],
                        group["set_count"],
                    )
                ]

            for source, prefix, set_count in entries:
                mode = (request.POST.get(f"{prefix}_mode") or "").strip()
                if not mode:
                    continue
                if mode not in valid_modes:
                    errors.append((None, _("نحوه ثبت عملکرد یکی از حرکت‌ها معتبر نیست.")))
                    continue

                for selected_source in (
                    group["sources"] if len(posted_sources) <= 1 else [source]
                ):
                    selected_modes_by_item[selected_source["item"].pk][
                        selected_source["slot"]
                    ] = mode

                for set_number in range(1, set_count + 1):
                    raw_value = request.POST.get(
                        f"{prefix}_{mode}_set_{set_number}"
                    )
                    if not (raw_value or "").strip():
                        continue
                    try:
                        value = self._parse_performance_value(raw_value)
                    except ValueError as exc:
                        errors.append(
                            (
                                f"{prefix}_{mode}_set_{set_number}",
                                _("%(exercise)s، ست %(set)s: %(error)s")
                                % {
                                    "exercise": group["exercise"].name,
                                    "set": set_number,
                                    "error": str(exc),
                                },
                            )
                        )
                        continue
                    performance_values.append(
                        {
                            "user": request.user,
                            "exercise": group["exercise"],
                            "program": program,
                            "program_exercise": source["item"],
                            "repetitions": normalize_digits(group["repetitions"]).strip(),
                            "mode": mode,
                            "set_number": set_number,
                            "value": value,
                        }
                    )

        mode_selections = {
            item_id: selected_modes
            for item_id, selected_modes in selected_modes_by_item.items()
            if selected_modes != original_modes[item_id]
        }

        difficulty_raw = (request.POST.get("difficulty") or "").strip()
        difficulty = None
        if difficulty_raw:
            try:
                difficulty = int(normalize_digits(difficulty_raw))
            except (TypeError, ValueError):
                errors.append(("difficulty", _("سطح دشواری باید عددی بین صفر تا ۱۰ باشد.")))
            else:
                if difficulty < 0 or difficulty > 10:
                    errors.append(("difficulty", _("سطح دشواری باید عددی بین صفر تا ۱۰ باشد.")))

        session_duration = None
        session_duration_raw = (request.POST.get("session_duration_seconds") or "").strip()
        duration_field = "session_duration_seconds"
        duration_multiplier = 1
        if not session_duration_raw:
            session_duration_raw = (request.POST.get("session_duration_minutes") or "").strip()
            duration_field = "session_duration_minutes"
            duration_multiplier = 60
        if session_duration_raw:
            try:
                session_duration = int(normalize_digits(session_duration_raw)) * duration_multiplier
            except (TypeError, ValueError):
                errors.append((duration_field, _("مدت جلسه باید عددی مثبت باشد.")))
            else:
                if not 0 <= session_duration <= 604800:
                    errors.append((duration_field, _("مدت جلسه باید بین صفر تا ۷ روز باشد.")))

        if not errors and not performance_values and not session_sets and difficulty is None:
            errors.append(
                (
                    None,
                    _("هیچ رکوردی وارد نشده است. مقدار حداقل یک ست را به‌صورت عدد وارد کنید."),
                )
            )

        if errors:
            if _wants_json_response(request):
                return JsonResponse(
                    {
                        "ok": False,
                        "errors": [
                            {"field": field, "message": str(message)}
                            for field, message in errors
                        ],
                    },
                    status=400,
                )
            for _field, error in errors:
                messages.error(request, str(error))
            return redirect("register:profile_workout_programs")

        session_validation_errors = []
        session_was_replay = False
        with transaction.atomic():
            saved_count = 0
            if mode_selections:
                items_by_id = {item.pk: item for item in items}
                for item_id, selected_modes in mode_selections.items():
                    item = items_by_id[item_id]
                    item.performance_modes = selected_modes
                    item.save(update_fields=["performance_modes"])

            for payload in performance_values:
                lookup = {
                    "user": payload["user"],
                    "exercise": payload["exercise"],
                    "repetitions": payload["repetitions"],
                    "mode": payload["mode"],
                    "set_number": payload["set_number"],
                    "recorded_on": timezone.localdate(),
                }
                record, created = (
                    WorkoutPerformanceRecord.objects.select_for_update().get_or_create(
                        **lookup,
                        defaults={
                            "program": payload["program"],
                            "program_exercise": payload["program_exercise"],
                            "value": payload["value"],
                        },
                    )
                )
                if not created and payload["value"] > record.value:
                    record.value = payload["value"]
                    record.program = payload["program"]
                    record.program_exercise = payload["program_exercise"]
                    record.save(
                        update_fields=[
                            "value",
                            "program",
                            "program_exercise",
                            "updated_at",
                        ]
                    )
                saved_count += 1

            if difficulty is not None:
                WorkoutProgramFeedback.objects.update_or_create(
                    program=program,
                    day=selected_day,
                    defaults={"difficulty": difficulty},
                )
            if session_sets:
                try:
                    saved_session = TrainingDataService.create_session(
                        user=request.user,
                        program=program,
                        day=selected_day,
                        payload={
                            "sets": session_sets,
                            "started_at": request.POST.get("session_started_at") or None,
                            "completed_at": request.POST.get("session_completed_at") or None,
                            "difficulty": difficulty,
                            "duration_seconds": session_duration,
                            "notes": request.POST.get("session_notes", ""),
                        },
                        idempotency_key=request.POST.get("workout_session_idempotency_key") or None,
                        readiness_adjustment_date=readiness_decision_date,
                    )
                    session_was_replay = bool(getattr(saved_session, "_idempotent_replay", False))
                except ValidationError as exc:
                    transaction.set_rollback(True)
                    message_dict = getattr(exc, "message_dict", None)
                    if message_dict:
                        for source_field, field_messages in message_dict.items():
                            for message in field_messages:
                                input_field = source_field
                                match = re.fullmatch(
                                    r"sets\.(\d+)\.(rir|rpe)",
                                    str(source_field or ""),
                                )
                                if match:
                                    set_index = int(match.group(1))
                                    if set_index < len(session_sets):
                                        row = session_sets[set_index]
                                        input_field = (
                                            f"session_{row['program_exercise_id']}_{row['slot']}_"
                                            f"{row['set_number']}_{match.group(2)}"
                                        )
                                session_validation_errors.append(
                                    {"field": input_field, "message": str(message)}
                                )
                    else:
                        session_validation_errors.extend(
                            {"field": None, "message": str(message)}
                            for message in exc.messages
                        )
            if not session_validation_errors and not session_was_replay and (session_sets or performance_values):
                self._mark_day_completed(selected_day, program)

        if session_validation_errors:
            if _wants_json_response(request):
                return JsonResponse(
                    {"ok": False, "errors": session_validation_errors},
                    status=400,
                )
            for error in session_validation_errors:
                messages.error(request, error["message"])
            return redirect("register:profile_workout_programs")

        if saved_count:
            messages.success(
                request,
                _("%(count)s مقدار عملکرد با موفقیت ثبت شد.")
                % {"count": saved_count},
            )
        if difficulty is not None:
            messages.success(request, _("بازخورد سطح دشواری برنامه ثبت شد."))
        if not saved_count and difficulty is None:
            messages.info(request, _("مقداری برای ثبت انتخاب نشده است."))
        if _wants_json_response(request):
            return JsonResponse(
                {
                    "ok": True,
                    "saved_count": saved_count,
                    "difficulty_saved": difficulty is not None,
                    "session_saved": bool(session_sets),
                    "message": _("رکوردهای شما با موفقیت ثبت شد.")
                    if saved_count
                    else _("بازخورد سطح دشواری ثبت شد."),
                }
            )
        return redirect("register:profile_workout_programs")

    def _save_best_records(self, request, program, selected_day, items, fields):
        allowed_sources = {}
        for item in items:
            for exercise, reps in (
                (item.exercise, item.reps),
                (item.superset_exercise, item.superset_reps or item.reps),
                (item.third_exercise, item.third_reps or item.reps),
            ):
                if exercise is not None:
                    allowed_sources.setdefault(exercise.pk, (exercise, item, reps))

        values = {}
        errors: list[tuple[str | None, str]] = []
        for key, raw_values in fields.items():
            try:
                exercise_id = int(key.removeprefix("best_record_"))
            except (TypeError, ValueError):
                errors.append((None, _("حرکت انتخاب‌شده معتبر نیست.")))
                continue
            if exercise_id not in allowed_sources:
                errors.append((None, _("حرکت انتخاب‌شده متعلق به این برنامه نیست.")))
                continue
            for raw_value in raw_values:
                if not (raw_value or "").strip():
                    continue
                try:
                    value = self._parse_performance_value(raw_value)
                except ValueError as exc:
                    exercise, _program_exercise, _reps = allowed_sources[exercise_id]
                    errors.append(
                        (
                            key,
                            _("%(exercise)s: %(error)s")
                            % {"exercise": exercise.name, "error": str(exc)},
                        )
                    )
                    continue
                values[exercise_id] = max(values.get(exercise_id, Decimal("0")), value)

        if not errors and not values:
            errors.append(
                (
                    None,
                    _("هیچ رکوردی وارد نشده است. مقدار حداقل یک حرکت را به‌صورت عدد وارد کنید."),
                )
            )

        if errors:
            if _wants_json_response(request):
                return JsonResponse(
                    {
                        "ok": False,
                        "errors": [
                            {"field": field, "message": str(message)}
                            for field, message in errors
                        ],
                    },
                    status=400,
                )
            for _field, error in errors:
                messages.error(request, str(error))
            return redirect("register:profile_workout_programs")

        saved_count = 0
        with transaction.atomic():
            for exercise_id, value in values.items():
                exercise, program_exercise, reps = allowed_sources[exercise_id]
                record, created = WorkoutBestRecord.objects.select_for_update().get_or_create(
                    user=request.user,
                    exercise=exercise,
                    defaults={
                        "program": program,
                        "program_exercise": program_exercise,
                        "value": value,
                    },
                )
                if created:
                    saved_count += 1
                elif value > record.value:
                    record.value = value
                    record.program = program
                    record.program_exercise = program_exercise
                    record.save(update_fields=["value", "program", "program_exercise", "recorded_at"])
                    saved_count += 1

                # Mirror the best lift into the performance history so the
                # analysis page can chart weight changes over time.
                repetitions = normalize_digits(reps or "").strip()
                performance, performance_created = (
                    WorkoutPerformanceRecord.objects.select_for_update().get_or_create(
                        user=request.user,
                        exercise=exercise,
                        repetitions=repetitions,
                        mode=WorkoutPerformanceRecord.Mode.WEIGHT,
                        set_number=1,
                        recorded_on=timezone.localdate(),
                        defaults={
                            "program": program,
                            "program_exercise": program_exercise,
                            "value": value,
                        },
                    )
                )
                performance_updated = False
                if not performance_created and value > performance.value:
                    performance.value = value
                    performance.program = program
                    performance.program_exercise = program_exercise
                    performance.save(
                        update_fields=[
                            "value",
                            "program",
                            "program_exercise",
                            "updated_at",
                        ]
                    )
                    performance_updated = True
                if performance_created or performance_updated:
                    saved_count = max(saved_count, 1)

            difficulty_raw = (request.POST.get("difficulty") or "").strip()
            difficulty = None
            if difficulty_raw:
                try:
                    difficulty = int(normalize_digits(difficulty_raw))
                except (TypeError, ValueError):
                    messages.error(request, _("سطح دشواری باید عددی بین صفر تا ۱۰ باشد."))
                else:
                    if 0 <= difficulty <= 10:
                        WorkoutProgramFeedback.objects.update_or_create(
                            program=program,
                            day=selected_day,
                            defaults={"difficulty": difficulty},
                        )
                    else:
                        messages.error(request, _("سطح دشواری باید عددی بین صفر تا ۱۰ باشد."))
            self._mark_day_completed(selected_day, program)

        if saved_count:
            messages.success(request, _("رکوردهای جدید با موفقیت ثبت شد."))
        elif not fields:
            messages.info(request, _("مقداری برای ثبت انتخاب نشده است."))
        if _wants_json_response(request):
            return JsonResponse(
                {
                    "ok": True,
                    "saved_count": saved_count,
                    "message": _("رکوردهای شما با موفقیت ثبت شد."),
                }
            )
        return redirect("register:profile_workout_programs")

    @staticmethod
    def _mark_day_completed(day, program):
        if day is None:
            return
        progress, _ = WorkoutProgramDayProgress.objects.select_for_update().get_or_create(day=day)
        if progress.completed_count < program.duration_weeks:
            progress.completed_count += 1
            progress.save(update_fields=["completed_count", "updated_at"])

    @staticmethod
    def _parse_performance_value(raw_value):
        normalized = normalize_digits(raw_value).strip()
        normalized = normalized.replace(",", ".").replace("٫", ".")
        if not re.fullmatch(r"\d+(?:\.\d{1,2})?", normalized):
            raise ValueError(_("مقدار باید یک عدد مثبت باشد."))
        try:
            value = Decimal(normalized)
        except InvalidOperation:
            raise ValueError(_("مقدار باید یک عدد مثبت باشد."))
        if value <= 0:
            raise ValueError(_("مقدار باید بیشتر از صفر باشد."))
        if value > Decimal("999999.99"):
            raise ValueError(_("مقدار واردشده بیش از حد مجاز است."))
        return value


class ProfileWorkoutProgramPdfView(UserPortalRequiredMixin, View):
    def get(self, request, pk):
        program = get_object_or_404(
            gym_program_service.get_program_queryset(),
            pk=pk,
            user=request.user,
            is_published=True,
        )
        if not _has_workout_program_access(request.user, program):
            messages.info(request, _("برای دریافت این برنامه ابتدا هزینه آن را پرداخت کنید."))
            return redirect("register:profile_workout_programs")
        response = HttpResponse(
            build_program_pdf(program, request=request),
            content_type="application/pdf",
        )
        response["Content-Disposition"] = f'attachment; filename="workout-program-{program.pk}.pdf"'
        return response


class ProfileWorkoutMovementView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/workout-movement-detail.html"
    active_section = "workout"
    account_title = _("نمایش حرکت")
    account_description = _("ویدیوی حرکت انتخاب‌شده از کتابخانه ایگوفیت.")

    def dispatch(self, request, *args, **kwargs):
        self.movement_kind = kwargs.get("kind")
        self.movement_id = kwargs.get("movement_id")
        self.return_program = None
        requested_program_id = request.GET.get("program")
        try:
            requested_program_id = int(requested_program_id)
        except (TypeError, ValueError):
            requested_program_id = None

        if self.movement_kind == "exercise":
            movement_queryset = Exercise.objects.select_related(
                "primary_muscle",
                "secondary_muscle",
                "body_part",
            )
            if requested_program_id:
                requested_program = WorkoutProgram.objects.filter(
                    pk=requested_program_id,
                    user=request.user,
                    is_published=True,
                ).first()
                if requested_program and _has_workout_program_access(request.user, requested_program):
                    movement_queryset = movement_queryset.filter(
                        Q(program_items__day__program=requested_program)
                        | Q(superset_program_items__day__program=requested_program)
                        | Q(third_program_items__day__program=requested_program)
                    ).distinct()
                    self.return_program = requested_program

            self.movement = get_object_or_404(
                movement_queryset.filter(
                    (
                        Q(
                            program_items__day__program__user=request.user,
                            program_items__day__program__is_published=True,
                            program_items__day__program__requires_payment=False,
                        )
                        | Q(
                            program_items__day__program__user=request.user,
                            program_items__day__program__is_published=True,
                            program_items__day__program__payments__user=request.user,
                            program_items__day__program__payments__status=WorkoutProgramPayment.Status.PAID,
                        )
                        | Q(
                            superset_program_items__day__program__user=request.user,
                            superset_program_items__day__program__is_published=True,
                            superset_program_items__day__program__requires_payment=False,
                        )
                        | Q(
                            superset_program_items__day__program__user=request.user,
                            superset_program_items__day__program__is_published=True,
                            superset_program_items__day__program__payments__user=request.user,
                            superset_program_items__day__program__payments__status=WorkoutProgramPayment.Status.PAID,
                        )
                        | Q(
                            third_program_items__day__program__user=request.user,
                            third_program_items__day__program__is_published=True,
                            third_program_items__day__program__requires_payment=False,
                        )
                        | Q(
                            third_program_items__day__program__user=request.user,
                            third_program_items__day__program__is_published=True,
                            third_program_items__day__program__payments__user=request.user,
                            third_program_items__day__program__payments__status=WorkoutProgramPayment.Status.PAID,
                        )
                    ),
                ).distinct(),
                pk=self.movement_id,
            )
            if self.return_program is None:
                self.return_program = (
                    WorkoutProgram.objects.filter(
                        user=request.user,
                        is_published=True,
                    ).filter(
                        Q(requires_payment=False)
                        | Q(payments__user=request.user, payments__status=WorkoutProgramPayment.Status.PAID)
                    )
                    .filter(
                        Q(days__items__exercise_id=self.movement.pk)
                        | Q(days__items__superset_exercise_id=self.movement.pk)
                        | Q(days__items__third_exercise_id=self.movement.pk)
                    )
                    .order_by("pk")
                    .first()
                )
        elif self.movement_kind == "corrective":
            movement_queryset = CorrectiveExercise.objects.select_related(
                "equipment",
                "abnormality_type",
            )
            if requested_program_id:
                requested_program = WorkoutProgram.objects.filter(
                    pk=requested_program_id,
                    user=request.user,
                    is_published=True,
                ).first()
                if requested_program and _has_workout_program_access(request.user, requested_program):
                    movement_queryset = movement_queryset.filter(
                        program_items__program=requested_program
                    ).distinct()
                    self.return_program = requested_program

            self.movement = get_object_or_404(
                movement_queryset.filter(
                    Q(
                        program_items__program__user=request.user,
                        program_items__program__is_published=True,
                        program_items__program__requires_payment=False,
                    )
                    | Q(
                        program_items__program__user=request.user,
                        program_items__program__is_published=True,
                        program_items__program__payments__user=request.user,
                        program_items__program__payments__status=WorkoutProgramPayment.Status.PAID,
                    ),
                ).distinct(),
                pk=self.movement_id,
            )
            if self.return_program is None:
                self.return_program = (
                    WorkoutProgram.objects.filter(
                        user=request.user,
                        is_published=True,
                        corrective_items__corrective_exercise_id=self.movement.pk,
                    ).filter(
                        Q(requires_payment=False)
                        | Q(payments__user=request.user, payments__status=WorkoutProgramPayment.Status.PAID)
                    )
                    .order_by("pk")
                    .first()
                )
        else:
            return redirect("register:profile_workout_programs")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["movement"] = self.movement
        context["movement_kind"] = self.movement_kind
        context["return_program"] = self.return_program
        return context
