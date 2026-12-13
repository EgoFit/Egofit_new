from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN
import hashlib
import json
import math
import random
import re
from typing import Any, Iterable, Mapping, Sequence

from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.domain.exercise_goals import (
    GOAL_LOOKUP_ALIASES,
    canonical_goal_key,
    goal_lookup_aliases,
    training_goal_for_program_goal,
)
from account.domain.automatic_program_rules import (
    AGONIST_ANTAGONIST_PAIRS,
    FULL_BODY_PART_ORDER,
    MAX_MOVEMENTS_PER_SESSION,
    MIN_MOVEMENTS_PER_SESSION,
    SPLIT_DAY_PARTS,
    agonist_antagonist_week_schedule,
    effective_importance,
    fixed_method_prescription,
    movement_count_from_weekly_volume,
    session_count_error,
)
from account.domain.workout_prescriptions import (
    is_valid_repetition_prescription,
    parse_set_prescription,
)
from account.models import (
    AgeTrainingRule,
    AthleteExercisePreference,
    CardioExercise,
    CorrectiveExercise,
    Exercise,
    ExerciseMovementFeature,
    ExerciseBodyPart,
    ExerciseDifficultyLevel,
    ExerciseStrengthEstimate,
    ExerciseMovementType,
    ExerciseSetType,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseTrainingMethod,
    AthleteTrainingProfile,
    DailyMoodEntry,
    TrainingAdjustmentRecommendation,
    MuscleVolumeLandmark,
    Muscle,
    ProgramTemplate,
    SomatotypeTrainingRule,
    WorkoutSession,
    WorkoutSetResult,
    WorkoutProgram,
    WorkoutProgramDay,
    TrainingGoal,
)
from account.utils import normalize_digits
from account.services.exercise_pressure_service import ExercisePressureService
from account.services.somatotype_service import dominant_somatotype, latest_somatotype_assessment
from account.services.training_adherence_service import TrainingAdherenceService


class AutomaticProgramService:
    """Build a conservative, editable workout payload from the exercise library.

    The generator only selects catalogued values and never invents exercise
    records. Its defaults and selection rules are part of the prescription
    contract, so changes should preserve the returned payload shape and be
    validated with ``account.tests_gym_programs``.
    """

    ALGORITHM_VERSION = "2026.12.04.1"
    SET_MATCHED_REPETITION_METHODS = frozenset({
        ExerciseTrainingMethod.PYRAMID,
        ExerciseTrainingMethod.REVERSE_PYRAMID,
        ExerciseTrainingMethod.LOW_TO_HIGH,
        ExerciseTrainingMethod.HIGH_TO_LOW,
    })

    DIFFICULTY_ALIASES: dict[int, tuple[str, ...]] = {
        0: (
            "beginner",
            "novice",
            "مبتدی",
        ),
        1: (
            "elementary",
            "basic",
            "مقدماتی",
            "ابتدایی",
            "آسان",
        ),
        2: (
            "intermediate",
            "medium",
            "moderate",
            "متوسط",
            "میانی",
        ),
        3: (
            "advanced",
            "difficult",
            "پیشرفته",
            "دشوار",
        ),
        4: (
            "highly advanced",
            "very advanced",
            "expert",
            "hard",
            "بسیار پیشرفته",
            "خیلی پیشرفته",
            "سخت",
        ),
    }

    GOAL_ALIASES: dict[str, tuple[str, ...]] = GOAL_LOOKUP_ALIASES
    POWER_TYPE_ALIASES = ("power", "توان", "توانی", "explosive")
    COMPOUND_JOINT_ALIASES = (
        "compound",
        "multi-joint",
        "multijoint",
        "چند مفصلی",
        "چندمفصلی",
    )
    SECTION_ALIASES = {
        "chest": ("chest", "سینه"),
        "shoulders": ("shoulders", "shoulder", "سرشانه", "شانه"),
        "triceps": ("triceps", "tricep", "پشت بازو"),
        "legs": ("legs", "leg", "پا"),
        "glutes": ("glutes", "glute", "سرینی", "باسن"),
        "calves": ("calves", "calf", "ساق"),
        "abs": ("abs", "abdomen", "abdominal", "شکم"),
        "lower_back": ("lower back", "بخش پایینی پشت"),
        "lumbar": ("lumbar", "فیله", "کمر", "راست‌کننده ستون فقرات"),
        "upper_back": ("upper back", "بخش بالایی پشت"),
        "biceps": ("biceps", "bicep", "جلو بازو"),
    }
    FULL_BODY_SECTION_ORDER = FULL_BODY_PART_ORDER
    BODY_PART_KEY_ALIASES = {
        "chest": ("Chest", "سینه"),
        "upper_back": ("Upper Back", "بخش بالایی پشت"),
        "lower_back": ("Lower Back", "بخش پایینی پشت"),
        "shoulders": ("Shoulders", "سرشانه"),
        "arms": ("Arms", "بازو"),
        "biceps": ("Biceps", "جلو بازو"),
        "triceps": ("Triceps", "پشت بازو"),
        "forearm": ("Wrist and Forearm", "مچ و ساعد"),
        "legs": ("Legs", "بخش پا"),
        "quadriceps": ("Quadriceps", "جلو ران"),
        "hamstrings": ("Hamstrings", "پشت ران"),
        "adductors": ("Inner Thigh", "داخل ران"),
        "abductors": ("Outer Thigh", "خارج ران"),
        "glutes": ("Glutes", "سرینی"),
        "calves": ("Calves", "ساق"),
        "tibialis_anterior": ("Tibialis Anterior", "جلو ساق"),
        "abs": ("Abdomen", "شکم"),
        "lumbar": ("Lumbar", "کمر"),
        "lats": ("Latissimus", "زیربغل"),
        "lower_traps": ("Lower Trapezius", "بخش پایینی ذوزنقه"),
    }
    PATTERN_ALIASES = {
        "push": ("push", "هل دادن", "هل‌دادن"),
        "pull": ("pull", "کشیدن"),
        "legs": ("legs", "leg", "پا"),
        "arms": ("arms", "arm", "بازو"),
        "core": ("core", "central", "مرکزی بدن"),
    }
    METHOD_NOTES = {
        ExerciseTrainingMethod.PYRAMID: "Pyramid: وزنه از سبک به سنگین و سپس دوباره از سنگین به سبک تغییر کند.",
        ExerciseTrainingMethod.REVERSE_PYRAMID: "Reverse Pyramid: وزنه از سنگین به سبک و سپس دوباره از سبک به سنگین تغییر کند.",
        ExerciseTrainingMethod.TWENTY_ONE_REPS: "21 Reps: ۷ تکرار دامنه کامل، ۷ تکرار نیمه پایین و ۷ تکرار نیمه بالا.",
        ExerciseTrainingMethod.DROP_SET: "تکرار تعیین‌شده را انجام دهید، وزنه را سبک کنید و تکرار تعیین‌شده را ادامه دهید.",
        ExerciseTrainingMethod.LOW_TO_HIGH: "Low To High: وزنه از سبک به سنگین افزایش یابد و تکرارها از زیاد به کم باشد.",
        ExerciseTrainingMethod.HIGH_TO_LOW: "High To Low: وزنه از سنگین به سبک کاهش یابد و تکرارها از کم به زیاد باشد.",
        ExerciseTrainingMethod.TRISET: "Triset: این حرکت را همراه دو حرکت بعدی، پشت سر هم و بدون وقفهٔ طولانی اجرا کنید.",
        ExerciseTrainingMethod.SUPER_SET: "Super-Set: این حرکت را همراه حرکت دوم، پشت سر هم اجرا کنید.",
        ExerciseTrainingMethod.GVT: "GVT: وزنه‌ای انتخاب کنید که تکرارهای تعیین‌شده را با فرم صحیح کامل کنید.",
        ExerciseTrainingMethod.FST_7: "FST-7: ۷ ست با ۳۰ ثانیه استراحت بین ست‌ها اجرا شود.",
        ExerciseTrainingMethod.EXPRESS_CIRCUITS: "Express Circuits: حرکت بعدی را با حداقل استراحت آغاز کنید.",
        ExerciseTrainingMethod.SUPER_SLOW: "حرکت را آهسته، ۵ تا ۱۰ ثانیه در فاز مثبت و ۵ تا ۱۰ ثانیه در فاز منفی اجرا کنید.",
        ExerciseTrainingMethod.NEGATIVE: "بخش مثبت حرکت با یار کمکی انجام شود و بخش منفی به‌صورت کنترل‌شده ۵ ثانیه طول بکشد.",
        ExerciseTrainingMethod.REST_PAUSE: "پس از ناتوانی، ۱۵ ثانیه استراحت کنید و دوباره تا ناتوانی اجرا کنید؛ این کار را سه بار تکرار کنید.",
    }

    @classmethod
    def build_session_targets(
        cls,
        *,
        program_type: str,
        sessions: int,
        current_targets: Sequence[dict[str, Any]] | None = None,
        selected_ids: Sequence[int] | None = None,
        seed: str | int | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        session_count = int(sessions)
        if message := session_count_error(program_type, session_count):
            raise ValidationError(_(message))
        if program_type == "normal":
            targets = list(current_targets or [])[:session_count]
            while len(targets) < session_count:
                targets.append({"name": f"روز {len(targets) + 1}", "targets": [], "patterns": []})
            return targets, sorted(
                {
                    str(entry.get("muscle"))
                    for session in targets
                    for entry in session.get("targets", [])
                    if entry.get("muscle")
                }
            )

        if program_type == "split":
            days = [
                cls._body_part_target_day(
                    f"Split {index + 1}",
                    body_part_keys,
                )
                for index, body_part_keys in enumerate(SPLIT_DAY_PARTS[session_count])
            ]
        elif program_type == "full_body":
            full_body_targets = cls._body_part_target_day(
                "تمام بدن",
                cls.FULL_BODY_SECTION_ORDER,
            )
            if not full_body_targets["body_parts"]:
                raise ValidationError(_("برای Full Body بخش‌های هدف دارای حرکت پیدا نشدند."))
            days = [
                {
                    **full_body_targets,
                    "name": f"تمام بدن — روز {index + 1}",
                    "body_parts": [dict(entry) for entry in full_body_targets["body_parts"]],
                }
                for index in range(session_count)
            ]
        elif program_type == "push_pull":
            days = []
            for index in range(session_count):
                is_push_day = index % 2 == 0
                pattern_key = "push" if is_push_day else "pull"
                days.append(
                    cls._pattern_target_day(
                        "Push" if is_push_day else "Pull",
                        {"legs": 2, pattern_key: 4, "arms": 1, "core": 1},
                    )
                )
        elif program_type == "push_pull_legs":
            if session_count == 3:
                days = [
                    cls._pattern_target_day("کشیدن، بازو و مرکز بدن", {"pull": 4, "arms": 2, "core": 1}),
                    cls._pattern_target_day("پا و مرکز بدن", {"legs": 5, "core": 1}),
                    cls._pattern_target_day("هل دادن، بازو و مرکز بدن", {"push": 4, "arms": 2, "core": 1}),
                ]
            else:
                days = [
                    cls._pattern_target_day("کشیدن", {"pull": 6}),
                    cls._pattern_target_day("پا و مرکز بدن", {"legs": 5, "core": 2}),
                    cls._pattern_target_day("هل دادن", {"push": 6}),
                    cls._pattern_target_day("بازو", {"arms": 6}),
                ]
        elif program_type == WorkoutProgram.ProgramType.PUSH_LEG_PULL_LEG:
            days = [
                cls._pattern_target_day("کشیدن و بازو", {"pull": 5, "arms": 2}),
                cls._pattern_target_day("پا و مرکز بدن", {"legs": 5, "core": 2}),
                cls._pattern_target_day("هل دادن و بازو", {"push": 5, "arms": 2}),
                cls._pattern_target_day("پا و مرکز بدن", {"legs": 5, "core": 2}),
            ]
        elif program_type == WorkoutProgram.ProgramType.AGONIST_ANTAGONIST:
            weekly_schedule, omitted_pair_indexes = agonist_antagonist_week_schedule(
                session_count,
                seed=seed,
            )
            days = [
                cls._agonist_antagonist_target_day(
                    f"Agonist/Antagonist {index + 1}",
                    pair_indexes,
                )
                for index, pair_indexes in enumerate(weekly_schedule)
            ]
            omitted_pairs = [
                cls._agonist_pair_id(index)
                for index in omitted_pair_indexes
            ]
            if days:
                days[0]["omitted_agonist_pairs"] = omitted_pairs
                days[0]["agonist_pair_rotation"] = cls._agonist_pair_rotation(seed)
        else:
            raise ValidationError(_("نوع برنامهٔ انتخاب‌شده پشتیبانی نمی‌شود."))

        selected_ids = sorted(
            {
                entry["muscle"]
                for day in days
                for entry in day.get("targets", [])
                if entry.get("muscle")
            },
            key=int,
        )
        return days, selected_ids

    @staticmethod
    def _agonist_pair_id(pair_index: int) -> str:
        first, second = AGONIST_ANTAGONIST_PAIRS[pair_index]
        return f"{first}:{second}"

    @classmethod
    def _agonist_pair_rotation(cls, seed: str | int | None) -> int:
        value = str(seed or "")
        if match := re.match(r"^aa([0-3])_", value):
            return int(match.group(1))
        if not value:
            return 0
        return int(hashlib.sha256(value.encode("utf-8")).hexdigest()[:8], 16) % 4

    @classmethod
    def _body_part_ids_for_key(cls, key: str) -> list[int]:
        if key == "lats_lower_traps":
            keys = ("lats", "lower_traps")
        elif key == "glutes_abductors":
            keys = ("glutes", "abductors")
        else:
            keys = (key,)
        body_part_ids = []
        body_parts = list(ExerciseBodyPart.objects.order_by("pk"))
        for part_key in keys:
            normalized_aliases = {
                cls._normalized_label(alias)
                for alias in cls.BODY_PART_KEY_ALIASES.get(part_key, ())
            }
            category = next(
                (
                    part for part in body_parts
                    if cls._normalized_label(part.name) in normalized_aliases
                    or cls._normalized_label(part.name_en) in normalized_aliases
                ),
                None,
            )
            if category and category.pk not in body_part_ids:
                body_part_ids.append(category.pk)
        return body_part_ids

    @classmethod
    def _agonist_antagonist_target_day(
        cls,
        name: str,
        pair_indexes: Sequence[int],
    ) -> dict[str, Any]:
        body_parts = []
        agonist_pairs = []
        catalog_shortages = []
        for pair_index in pair_indexes:
            first_key, second_key = AGONIST_ANTAGONIST_PAIRS[pair_index]
            first_ids = cls._body_part_ids_for_key(first_key)
            second_ids = cls._body_part_ids_for_key(second_key)
            pair_id = cls._agonist_pair_id(pair_index)
            agonist_pairs.append(
                {
                    "id": pair_id,
                    "first_body_parts": [str(value) for value in first_ids],
                    "second_body_parts": [str(value) for value in second_ids],
                    "first_key": first_key,
                    "second_key": second_key,
                    "catalog_missing_sides": [
                        *([first_key] if not first_ids else []),
                        *([second_key] if not second_ids else []),
                    ],
                }
            )
            for body_part_id in (*first_ids, *second_ids):
                body_parts.append(
                    {"body_part": str(body_part_id), "count": 1, "mode": "auto"}
                )
            missing_sides = []
            if not first_ids:
                missing_sides.append(first_key)
            if not second_ids:
                missing_sides.append(second_key)
            if missing_sides:
                catalog_shortages.append({"pair_id": pair_id, "missing_sides": missing_sides})
        return {
            "name": name,
            "body_parts": body_parts,
            "patterns": [],
            "agonist_pairs": agonist_pairs,
            "agonist_pair_indexes": list(pair_indexes),
            "agonist_catalog_shortages": catalog_shortages,
        }

    @classmethod
    def _body_part_target_day(
        cls,
        name: str,
        body_part_keys: Sequence[str],
    ) -> dict[str, Any]:
        body_part_ids = []
        for key in body_part_keys:
            if key == "lats_lower_traps":
                keys = ("lats", "lower_traps")
            elif key == "glutes_abductors":
                keys = ("glutes", "abductors")
            else:
                keys = (key,)
            resolved = []
            for part_key in keys:
                aliases = cls.BODY_PART_KEY_ALIASES.get(part_key, ())
                normalized_aliases = {cls._normalized_label(alias) for alias in aliases}
                category = next(
                    (
                        part for part in ExerciseBodyPart.objects.order_by("pk")
                        if cls._normalized_label(part.name) in normalized_aliases
                        or cls._normalized_label(part.name_en) in normalized_aliases
                    ),
                    None,
                )
                if category:
                    resolved.append(category.pk)
            for body_part_id in resolved:
                if body_part_id not in body_part_ids:
                    body_part_ids.append(body_part_id)

        if not body_part_ids:
            raise ValidationError(
                _("برای چیدمان «%(name)s» بخش بدن معتبر در کتابخانه پیدا نشد؛ ابتدا دسته‌بندی حرکات را تکمیل کنید.")
                % {"name": name}
            )
        return {
            "name": name,
            "body_parts": [
                {"body_part": str(body_part_id), "count": 1, "mode": "auto"}
                for body_part_id in body_part_ids
            ],
            "patterns": [],
        }

    @staticmethod
    def _priority_session_indexes(sessions: int, count: int) -> list[int]:
        sessions, count = int(sessions), int(count)
        if count <= 0 or sessions <= 0:
            return []
        if count == 2 and sessions == 4:
            return [0, 2]
        if count == 3 and sessions == 6:
            return [1, 3, 5]
        indexes = []
        for index in range(count):
            candidate = min(sessions - 1, int(((index + 0.5) * sessions / count)))
            if candidate not in indexes:
                indexes.append(candidate)
        for candidate in range(sessions):
            if len(indexes) >= min(count, sessions):
                break
            if candidate not in indexes:
                indexes.append(candidate)
        return sorted(indexes[:min(count, sessions)])

    @classmethod
    def _section_target_day(cls, name: str, counts: Mapping[str, int]) -> dict[str, Any]:
        targets = []
        for key, count in counts.items():
            section = cls._lookup_section(key)
            targets.append({"muscle": str(section.pk), "count": count})
        return {"name": name, "targets": targets, "patterns": []}

    @classmethod
    def _pattern_target_day(
        cls,
        name: str,
        pattern_counts: Mapping[str, int],
        *,
        section_counts: Mapping[str, int] | None = None,
    ) -> dict[str, Any]:
        targets = []
        for key, count in (section_counts or {}).items():
            section = cls._lookup_section(key)
            targets.append({"muscle": str(section.pk), "count": count})
        patterns = []
        for key, count in pattern_counts.items():
            pattern = cls._lookup_pattern(key)
            patterns.append(
                {
                    "movement_pattern": str(pattern.pk),
                    "count": count,
                    "mode": "auto",
                    "label": pattern.name,
                }
            )
        return {"name": name, "targets": targets, "patterns": patterns}

    @classmethod
    def _lookup_section(cls, key: str) -> Muscle:
        aliases = tuple(cls._normalized_label(value) for value in cls.SECTION_ALIASES[key])
        candidates = Muscle.objects.filter(
            primary_exercises__isnull=False
        ).distinct().order_by("pk")
        for section in candidates:
            labels = (
                cls._normalized_label(section.name),
                cls._normalized_label(section.name_en),
            )
            if any(
                alias and any(alias == label or (len(alias) > 4 and alias in label) for label in labels)
                for alias in aliases
            ):
                return section
        raise ValidationError(
            _("بخش «%(section)s» یا حرکت‌های ثبت‌شدهٔ آن در کتابخانه پیدا نشد.")
            % {"section": key}
        )

    @classmethod
    def _lookup_pattern(cls, key: str) -> ExerciseMovementType:
        aliases = tuple(cls._normalized_label(value) for value in cls.PATTERN_ALIASES[key])
        for pattern in ExerciseMovementType.objects.order_by("pk"):
            labels = (
                cls._normalized_label(pattern.name),
                cls._normalized_label(pattern.name_en),
            )
            if any(
                alias and any(alias == label or (len(alias) > 4 and alias in label) for label in labels)
                for alias in aliases
            ):
                return pattern
        raise ValidationError(
            _("الگوی حرکت «%(pattern)s» در کتابخانه پیدا نشد.") % {"pattern": key}
        )

    @staticmethod
    def _training_profile(athlete: Any) -> AthleteTrainingProfile | None:
        if isinstance(athlete, AthleteTrainingProfile):
            return athlete
        user_id = getattr(athlete, "pk", None)
        if not user_id:
            return None
        return AthleteTrainingProfile.objects.filter(user_id=user_id).prefetch_related("available_equipment").first()

    @classmethod
    def program_goal_for_training_goal(cls, training_goal: str | None) -> str | None:
        """Map the athlete-facing goal to the program prescription catalog key."""
        if not training_goal:
            return None
        return canonical_goal_key(training_goal)

    @staticmethod
    def _resolve_seed(seed: str | int | None, **context: Any) -> str:
        if seed not in (None, ""):
            value = str(seed).strip()
            if len(value) > 64:
                raise ValidationError({"seed": _("بذر تولید نباید بیش از ۶۴ نویسه باشد.")})
            return value
        stable_context = json.dumps(context, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(stable_context.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def _library_fingerprint(exercises: Sequence[Exercise]) -> str:
        rows = []
        for exercise in exercises:
            rows.append(
                (
                    exercise.pk,
                    exercise.name,
                    exercise.primary_muscle_id,
                    exercise.body_part_id,
                    exercise.body_part.parent_id if exercise.body_part_id and exercise.body_part.parent_id else None,
                    exercise.body_part_needs_review,
                    exercise.joint_type_id,
                    exercise.power_type_id,
                    exercise.difficulty_level_id,
                    exercise.movement_type_id,
                    exercise.sport_type_id,
                    exercise.importance_factor,
                    exercise.equipment_type_id,
                    str(exercise.equipment_type.load_increment_kg) if exercise.equipment_type_id else None,
                    tuple(sorted(item.pk for item in exercise.required_equipment_types.all())),
                    tuple(sorted(item.pk for item in exercise.excluded_abnormalities.all())),
                    tuple(sorted(item.pk for item in exercise.discouraged_abnormalities.all())),
                    tuple(sorted(item.pk for item in exercise.suitable_abnormalities.all())),
                )
            )
        payload = json.dumps(rows, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _selection_reason(
        *,
        exercise: Exercise,
        target_label: str,
        exact_difficulty: bool,
        equipment_known: bool,
        profile: AthleteTrainingProfile | None,
    ) -> str:
        reasons = [_('برای هدف «%(target)s» در این جلسه انتخاب شد.') % {"target": target_label}]
        reasons.append(
            _("سطح حرکت با سطح انتخاب‌شده برابر است.")
            if exact_difficulty
            else _("حرکت از سطح ساده‌تر کتابخانه استفاده می‌کند.")
        )
        if equipment_known:
            reasons.append(_("تجهیزات لازم در فهرست انتخاب‌شده برای این برنامه قرار دارد."))
        else:
            reasons.append(_("تجهیزات ورزشکار ثبت نشده و باید پیش از اجرا بررسی شود."))
        if profile and (profile.experience_months is not None or profile.experience_years is not None):
            months = profile.experience_months
            if months is None:
                months = profile.experience_years * 12
            reasons.append(_("سابقهٔ ثبت‌شده: %(months)s ماه.") % {"months": months})
        return " ".join(str(reason) for reason in reasons)

    @classmethod
    def _is_bodyweight_equipment(cls, equipment: Any) -> bool:
        if not equipment:
            return False
        label = cls._normalized_label(equipment)
        return any(
            token in label
            for token in ("bodyweight", "body weight", "بدونوسیله", "وزنبـدن", "وزنبدن")
        )

    @staticmethod
    def _readiness_snapshot(athlete_id: int | None) -> dict[str, Any]:
        if not athlete_id:
            return {"score": None, "samples": 0, "low": False}
        cutoff = timezone.localdate() - timedelta(days=6)
        entries = list(
            DailyMoodEntry.objects.filter(
                user_id=athlete_id,
                entry_date__gte=cutoff,
            ).filter(
                Q(training_readiness_score__isnull=False)
                | Q(fatigue_score__isnull=False)
                | Q(muscle_soreness_score__isnull=False)
            ).order_by("-entry_date", "-pk")[:3]
        )
        if len(entries) < 2:
            return {"score": None, "samples": len(entries), "low": False}
        metrics = (
            ("readiness", "training_readiness_score", 0.40, False),
            ("sleep", "sleep_quality_score", 0.25, False),
            ("fatigue", "fatigue_score", 0.175, True),
            ("soreness", "muscle_soreness_score", 0.175, True),
        )
        metric_averages = {}
        weighted_total = 0.0
        available_weight = 0.0
        for name, field, weight, inverse in metrics:
            values = [getattr(entry, field) for entry in entries if getattr(entry, field) is not None]
            if not values:
                continue
            average = sum(values) / len(values)
            metric_averages[name] = round(average, 1)
            weighted_total += (10 - average if inverse else average) * weight
            available_weight += weight
        score = round(weighted_total / available_weight * 1.0, 1) if available_weight else None
        return {
            "score": score,
            **{f"{name}_average": value for name, value in metric_averages.items()},
            "samples": len(entries),
            "entry_dates": [entry.entry_date.isoformat() for entry in entries],
            "low": score is not None and score <= 4.5,
        }

    @staticmethod
    def _approved_progression_loads(athlete_id: int | None) -> dict[int, TrainingAdjustmentRecommendation]:
        if not athlete_id:
            return {}
        cutoff = timezone.now() - timedelta(days=42)
        result = {}
        rows = TrainingAdjustmentRecommendation.objects.filter(
            user_id=athlete_id,
            recommendation_type__in=(
                TrainingAdjustmentRecommendation.RecommendationType.INCREASE_LOAD,
                TrainingAdjustmentRecommendation.RecommendationType.HOLD,
                TrainingAdjustmentRecommendation.RecommendationType.REVIEW,
            ),
            status__in=(
                TrainingAdjustmentRecommendation.Status.ACCEPTED,
                TrainingAdjustmentRecommendation.Status.EDITED,
            ),
            reviewed_load_kg__gt=0,
            reviewed_at__gte=cutoff,
            applied_to_program__isnull=True,
        ).select_related("exercise").order_by("-reviewed_at", "-pk")
        for row in rows:
            evidence = row.evidence if isinstance(row.evidence, dict) else {}
            if evidence.get("progression_strategy") == "add_reps_before_load":
                continue
            result.setdefault(row.exercise_id, row)
        return result

    @staticmethod
    def _approved_deload_recommendations(athlete_id: int | None) -> dict[int, TrainingAdjustmentRecommendation]:
        if not athlete_id:
            return {}
        rows = TrainingAdjustmentRecommendation.objects.filter(
            user_id=athlete_id,
            recommendation_type=TrainingAdjustmentRecommendation.RecommendationType.DELOAD,
            status__in=(TrainingAdjustmentRecommendation.Status.ACCEPTED, TrainingAdjustmentRecommendation.Status.EDITED),
            reviewed_at__gte=timezone.now() - timedelta(days=42),
            applied_to_program__isnull=True,
        ).select_related("exercise").order_by("-reviewed_at", "-pk")
        result = {}
        for row in rows:
            result.setdefault(row.exercise_id, row)
        return result

    @staticmethod
    def _approved_rep_progressions(athlete_id: int | None) -> dict[int, TrainingAdjustmentRecommendation]:
        if not athlete_id:
            return {}
        rows = TrainingAdjustmentRecommendation.objects.filter(
            user_id=athlete_id,
            recommendation_type=TrainingAdjustmentRecommendation.RecommendationType.HOLD,
            status__in=(TrainingAdjustmentRecommendation.Status.ACCEPTED, TrainingAdjustmentRecommendation.Status.EDITED),
            reviewed_at__gte=timezone.now() - timedelta(days=42),
            applied_to_program__isnull=True,
            evidence__progression_strategy="add_reps_before_load",
        ).select_related("exercise").order_by("-reviewed_at", "-pk")
        result = {}
        for row in rows:
            result.setdefault(row.exercise_id, row)
        return result

    @staticmethod
    def _exercise_preferences(athlete_id: int | None) -> dict[str, set[int]]:
        if not athlete_id:
            return {"favorite": set(), "avoid": set(), "pain": set()}
        result = {"favorite": set(), "avoid": set(), "pain": set()}
        for exercise_id, status in AthleteExercisePreference.objects.filter(user_id=athlete_id).values_list("exercise_id", "status"):
            result.setdefault(status, set()).add(exercise_id)
        return result

    @classmethod
    def _muscle_fatigue_snapshot(cls, athlete_id: int | None, experience_years=None) -> dict[int, dict[str, Any]]:
        if not athlete_id:
            return {}
        cutoff = timezone.now() - timedelta(days=14)
        totals = defaultdict(float)
        labels = {}
        now = timezone.now()
        rows = WorkoutSetResult.objects.filter(
            session__user_id=athlete_id,
            session__status=WorkoutSession.Status.COMPLETED,
            session__started_at__gte=cutoff,
            completed=True,
            exercise__isnull=False,
            is_warmup=False,
        ).select_related("session", "exercise__primary_muscle", "exercise__secondary_muscle")
        for result in rows:
            age_hours = max(0.0, (now - result.session.started_at).total_seconds() / 3600)
            decay = 0.5 ** (age_hours / 48.0)
            if result.rir is not None:
                effort = 10 - result.rir
            elif result.rpe is not None:
                effort = 7 + (result.rpe - 7) * (0.5 if experience_years is not None and experience_years < 1 else 1)
            else:
                effort = 7
            intensity = max(0.55, min(1.45, 1 + (effort - 7) * 0.10))
            stress = decay * intensity
            primary = result.exercise.primary_muscle
            if primary:
                totals[primary.pk] += stress
                labels[primary.pk] = primary.name
            secondary = result.exercise.secondary_muscle
            if secondary and (not primary or secondary.pk != primary.pk):
                totals[secondary.pk] += stress * 0.5
                labels[secondary.pk] = secondary.name
        return {
            muscle_id: {
                "name": labels[muscle_id],
                "fatigue": round(min(100, value * 18), 1),
                "recovery": round(max(0, 100 - min(100, value * 18)), 1),
            }
            for muscle_id, value in totals.items()
        }

    @staticmethod
    def _last_performance_snapshot(athlete_id: int | None) -> dict[int, dict[str, Any]]:
        if not athlete_id:
            return {}
        cutoff = timezone.now() - timedelta(days=90)
        rows = WorkoutSetResult.objects.filter(
            session__user_id=athlete_id,
            session__status=WorkoutSession.Status.COMPLETED,
            session__started_at__gte=cutoff,
            exercise__isnull=False,
            completed=True,
            is_warmup=False,
        ).filter(Q(actual_load_kg__isnull=False) | Q(actual_reps__isnull=False)).select_related("session").order_by(
            "exercise_id", "-session__started_at", "-pk"
        )
        result = {}
        for row in rows:
            result.setdefault(row.exercise_id, {
                "date": timezone.localtime(row.session.started_at).date().isoformat(),
                "load_kg": str(row.actual_load_kg) if row.actual_load_kg is not None else None,
                "reps": row.actual_reps,
                "rpe": row.rpe,
                "rir": row.rir,
            })
        return result

    @classmethod
    def _reduce_sets(cls, value: Any, *, factor: Decimal | None = None, decrement: int = 0) -> str:
        low, high = cls._set_count(value)
        if high <= 0:
            return str(value or "")
        if factor is not None:
            low = max(1, int((Decimal(low) * factor).quantize(Decimal("1"), rounding=ROUND_DOWN)))
            high = max(low, int((Decimal(high) * factor).quantize(Decimal("1"), rounding=ROUND_DOWN)))
        else:
            low = max(1, low - decrement)
            high = max(low, high - decrement)
        return cls._format_set_range(low, high)

    @classmethod
    def _estimated_session_minutes(cls, items: Sequence[dict[str, Any]]) -> int:
        seconds = 5 * 60 + len(items) * 30  # warm-up and transitions
        for item in items:
            low_sets, high_sets = cls._set_count(item.get("sets"))
            sets = max(1, (low_sets + high_sets) / 2)
            rep_values = [int(value) for value in re.findall(r"\d+", normalize_digits(item.get("reps") or ""))]
            reps = sum(rep_values[:2]) / min(2, len(rep_values)) if rep_values else 10
            rest_values = [int(value) for value in re.findall(r"\d+", normalize_digits(item.get("rest") or ""))]
            rest = sum(rest_values[:2]) / min(2, len(rest_values)) if rest_values else 90
            if "ثانیه" in str(item.get("reps") or ""):
                # Second-based prescriptions already measure the work time.
                seconds += sets * (reps + rest)
            else:
                seconds += sets * ((reps * 3) + rest)
        return max(1, int((seconds + 59) // 60))

    @classmethod
    def _fit_session_duration(
        cls,
        items: list[dict[str, Any]],
        *,
        maximum_minutes: int | None,
        exercises_by_id: Mapping[int, Exercise],
    ) -> tuple[list[dict[str, Any]], int, list[str]]:
        if not maximum_minutes:
            return items, cls._estimated_session_minutes(items), []
        warnings = []
        estimate = cls._estimated_session_minutes(items)
        while estimate > maximum_minutes:
            changed = False
            for item in reversed(items):
                low, high = cls._set_count(item.get("sets"))
                if low > 2:
                    base_sets = item.get("sets")
                    item["sets"] = cls._reduce_sets(base_sets, decrement=1)
                    item["superset_sets"] = cls._reduce_sets(item.get("superset_sets") or base_sets, decrement=1)
                    item["third_sets"] = cls._reduce_sets(item.get("third_sets") or base_sets, decrement=1)
                    item["selection_reason"] = " ".join(filter(None, (
                        item.get("selection_reason", ""),
                        str(_("تعداد ست برای نزدیک‌شدن به زمان در دسترس کاهش یافت.")),
                    )))
                    changed = True
            if changed:
                estimate = cls._estimated_session_minutes(items)
                continue
            removable = next(
                (
                    item for item in reversed(items)
                    if len(items) > 2
                    and (
                        exercises_by_id.get(int(item.get("exercise") or 0)) is None
                        or not cls._is_compound_exercise(exercises_by_id[int(item["exercise"])])
                    )
                ),
                None,
            )
            if removable is None:
                break
            items.remove(removable)
            estimate = cls._estimated_session_minutes(items)
            warnings.append(str(_("یک حرکت کمکی کم‌اولویت برای رعایت مدت جلسه حذف شد؛ پیش از انتشار ترکیب روز را بررسی کنید.")))
        if estimate > maximum_minutes:
            warnings.append(
                str(_("مدت برآوردی جلسه %(estimate)s دقیقه است و از زمان ثبت‌شده (%(limit)s دقیقه) بیشتر می‌شود؛ مربی آن را بازبینی کند."))
                % {"estimate": estimate, "limit": maximum_minutes}
            )
        return items, estimate, warnings

    @classmethod
    def _weekly_muscle_volume(
        cls,
        days: Sequence[dict[str, Any]],
        exercises_by_id: Mapping[int, Exercise],
        week: int | None = None,
    ) -> dict[str, dict[str, Any]]:
        totals = defaultdict(lambda: {"direct_min": 0.0, "direct_max": 0.0})
        labels = {}
        for day in days:
            for item in day.get("items", []):
                prescribed_exercises = (
                    (item.get("exercise"), "sets"),
                    (item.get("superset_exercise"), "superset_sets"),
                    (item.get("third_exercise"), "third_sets"),
                )
                for exercise_id, set_field in prescribed_exercises:
                    exercise = exercises_by_id.get(int(exercise_id or 0))
                    if not exercise:
                        continue
                    set_value = (
                        (item.get("weekly_set_targets") or {}).get(str(week), item.get(set_field))
                        if week is not None
                        else item.get(set_field)
                    )
                    low, high = cls._set_count(set_value)
                    body_part = exercise.body_part.parent if exercise.body_part_id and exercise.body_part.parent_id else exercise.body_part
                    if body_part:
                        part_id = body_part.pk
                        totals[part_id]["direct_min"] += low
                        totals[part_id]["direct_max"] += high
                        labels[part_id] = body_part.name
        return {
            labels[part_id]: {
                "direct_sets": [round(values["direct_min"], 1), round(values["direct_max"], 1)],
                "weighted_total_sets": [
                    round(values["direct_min"], 1),
                    round(values["direct_max"], 1),
                ],
            }
            for part_id, values in sorted(totals.items(), key=lambda row: labels.get(row[0], ""))
        }

    @staticmethod
    def _generated_movement_counts_by_body_part(
        items: Sequence[dict[str, Any]],
        exercises_by_id: Mapping[int, Exercise],
    ) -> dict[str, int]:
        counts = defaultdict(int)
        for item in items:
            for exercise_id in (item.get("exercise"), item.get("superset_exercise"), item.get("third_exercise")):
                exercise = exercises_by_id.get(int(exercise_id or 0))
                if not exercise or not exercise.body_part_id:
                    continue
                root = exercise.body_part.parent if exercise.body_part.parent_id else exercise.body_part
                counts[root.name] += 1
        return dict(counts)

    @classmethod
    def _weekly_volume_target(
        cls,
        goal: str,
        profile: AthleteTrainingProfile | None,
        muscle: Muscle | None = None,
        body_part: ExerciseBodyPart | None = None,
        training_goal: str | None = None,
        experience_band: str | None = None,
    ) -> dict[str, Any]:
        if cls._label_contains(goal, cls.GOAL_ALIASES["volume"]):
            goal_band = "hypertrophy"
            ranges = {
                "beginner": (6, 14),
                "novice": (7, 16),
                "intermediate": (8, 18),
                "experienced": (10, 20),
                "very_advanced": (10, 20),
                "unspecified": (8, 18),
            }
        elif cls._label_contains(goal, cls.GOAL_ALIASES["strength"]) or cls._label_contains(
            goal, cls.GOAL_ALIASES["power"]
        ):
            goal_band = "strength_power"
            ranges = {
                "beginner": (3, 8),
                "novice": (4, 9),
                "intermediate": (4, 10),
                "experienced": (5, 12),
                "very_advanced": (5, 12),
                "unspecified": (4, 10),
            }
        else:
            goal_band = "general"
            ranges = {
                "beginner": (4, 12),
                "novice": (5, 13),
                "intermediate": (6, 14),
                "experienced": (6, 16),
                "very_advanced": (6, 16),
                "unspecified": (6, 14),
            }
        experience_band = experience_band or cls._profile_experience_band(profile)
        minimum, maximum = ranges[experience_band]
        default_target = {
            "minimum": minimum,
            "optimum": int((minimum + maximum) / 2),
            "maximum": maximum,
            "goal_band": goal_band,
            "experience_band": experience_band,
            "source": "fallback",
        }
        if body_part is None and muscle:
            body_part = (
                ExerciseBodyPart.objects.filter(exercises__primary_muscle=muscle, parent__isnull=False)
                .values_list("parent", flat=True).order_by("parent").first()
            )
            body_part = ExerciseBodyPart.objects.filter(pk=body_part).first() if body_part else None
        if not body_part:
            return default_target
        if body_part.parent_id:
            body_part = body_part.parent
        resolved_training_goal = training_goal_for_program_goal(training_goal or goal)
        target = MuscleVolumeLandmark.objects.filter(
            body_part=body_part,
            training_goal=resolved_training_goal,
            experience_band=experience_band,
        ).first()
        if target:
            return {
                "minimum": target.mev,
                "optimum": target.mav,
                "maximum": target.mrv,
                "mev": target.mev,
                "mav": target.mav,
                "mrv": target.mrv,
                "goal_band": resolved_training_goal,
                "experience_band": experience_band,
                "source": "library",
            }
        return default_target

    @staticmethod
    def _select_weekly_volume_start(
        target: Mapping[str, Any],
        *,
        readiness: Mapping[str, Any],
        adherence: Mapping[str, Any],
        fatigue: Mapping[int, Mapping[str, Any]],
    ) -> dict[str, Any]:
        selected = dict(target)
        high_fatigue = any(float(item.get("fatigue", 0) or 0) >= 75 for item in fatigue.values())
        conservative = bool(readiness.get("low") or adherence.get("low") or high_fatigue)
        selected["starting"] = selected.get("minimum") if conservative else selected.get("optimum")
        selected["selected_landmark"] = "MEV" if conservative else "MAV"
        selected["selection_reason"] = (
            "low_readiness_or_adherence_or_high_fatigue" if conservative else "readiness_allows_normal_volume"
        )
        return selected

    @classmethod
    def _typical_sets_per_movement(cls, set_values: Sequence[str]) -> float:
        """Use the goal-specific set library to size an automatic movement count."""
        estimates = []
        for value in set_values:
            low, high = cls._set_count(value)
            if low > 0 and high >= low:
                estimates.append((low + high) / 2)
        if not estimates:
            return 0
        estimates.sort()
        middle = len(estimates) // 2
        return estimates[middle] if len(estimates) % 2 else (estimates[middle - 1] + estimates[middle]) / 2

    @classmethod
    def _automatic_body_part_movement_counts(
        cls,
        session_targets: Sequence[dict[str, Any]] | None,
        body_part_map: Mapping[int, ExerciseBodyPart],
        weekly_targets: Mapping[int, dict[str, Any]],
        *,
        sets_per_movement: float,
        priority_root_id: int | None = None,
        priority_session_indexes: Sequence[int] = (),
        priority_movements: int = 0,
        full_body_sessions: int = 0,
    ) -> tuple[dict[tuple[int, int], int], dict[int, int]]:
        """Spread the weekly set target over each body's scheduled sessions.

        The per-movement set size adapts to the weekly exposure count: a body
        trained on every session gets a smaller set count per movement so all
        scheduled sessions keep a movement while the weekly recovery ceiling
        (MRV) still holds. Returns the per-slot movement counts plus a map of
        root ids whose per-movement sets were capped.
        """
        entries_by_root = defaultdict(list)
        entries_by_root_and_session = defaultdict(list)
        for session_index, session in enumerate(session_targets or []):
            if not isinstance(session, dict):
                continue
            for body_part_id, count, mode in cls._session_body_part_target_entries(session):
                body_part = body_part_map.get(body_part_id)
                if not body_part:
                    continue
                root_id = body_part.parent_id or body_part.pk
                entries_by_root_and_session[(root_id, session_index)].append(
                    (session_index, body_part_id, count, mode)
                )

        manual_sets = defaultdict(float)
        priority_indexes = set(priority_session_indexes)
        for (root_id, session_index), entries in entries_by_root_and_session.items():
            manual_count = sum(count for _day, _part_id, count, mode in entries if mode == "manual")
            auto_entries = [
                (session_index, part_id)
                for _day, part_id, _count, mode in entries
                if mode == "auto"
            ]
            if root_id == priority_root_id and session_index in priority_indexes:
                covered_count = max(manual_count, priority_movements)
                manual_sets[root_id] += covered_count * sets_per_movement
                # Priority movements satisfy this body's auto row for that day.
                continue
            manual_sets[root_id] += manual_count * sets_per_movement
            entries_by_root[root_id].extend(auto_entries)

        # Priority-only exposures are still part of the body's weekly set budget.
        if priority_root_id and priority_movements:
            for session_index in priority_indexes:
                if (priority_root_id, session_index) not in entries_by_root_and_session:
                    manual_sets[priority_root_id] += priority_movements * sets_per_movement

        result = {}
        set_caps = {}
        for root_id, exposures in entries_by_root.items():
            if not exposures:
                continue
            target = weekly_targets.get(root_id) or {}
            weekly_minimum = float(target.get("starting", target.get("minimum", 0)) or 0)
            weekly_maximum = float(target.get("maximum", 0) or 0)
            remaining = max(0.0, weekly_minimum - manual_sets[root_id])
            by_day = defaultdict(list)
            for session_index, body_part_id in exposures:
                by_day[session_index].append(body_part_id)
            effective_sets = sets_per_movement
            if (
                sets_per_movement
                and weekly_maximum
                and len(by_day) * sets_per_movement > weekly_maximum
            ):
                # Many weekly exposures: shrink the per-movement set size so a
                # movement on every scheduled session still fits the weekly
                # recovery ceiling instead of starving later sessions.
                effective_sets = max(1.0, math.floor(weekly_maximum / len(by_day)))
                set_caps[root_id] = int(effective_sets)
            total_count = movement_count_from_weekly_volume(remaining, 1, effective_sets)
            if effective_sets and len(by_day) * effective_sets <= weekly_maximum:
                # The preset schedules this body on every session; a session
                # without any movement would hollow out the plan (e.g. the last
                # day of a full-body week), so keep at least one movement per
                # session while the weekly recovery ceiling can absorb the sets.
                total_count = max(total_count, len(by_day))
            total_count = min(total_count, len(exposures) * 20)
            ordered_days = sorted(by_day.items())
            day_counts, day_remainder = divmod(total_count, len(ordered_days))
            rotation = root_id % len(ordered_days)
            for day_index in range(len(ordered_days)):
                session_index, part_ids = ordered_days[(rotation + day_index) % len(ordered_days)]
                day_total = day_counts + (1 if day_index < day_remainder else 0)
                leaf_counts, leaf_remainder = divmod(day_total, len(part_ids))
                for leaf_index, body_part_id in enumerate(part_ids):
                    result[(session_index, body_part_id)] = leaf_counts + (1 if leaf_index < leaf_remainder else 0)

        for session_index in range(max(0, min(int(full_body_sessions), len(session_targets or [])))):
            manual_exposure = any(
                mode == "manual" and count > 0
                for (root_id, day_index), entries in entries_by_root_and_session.items()
                if day_index == session_index
                for _entry_day, _part_id, count, mode in entries
            )
            if manual_exposure or any(day == session_index and count > 0 for (day, _part_id), count in result.items()):
                continue
            for root_id, exposures in entries_by_root.items():
                candidate = next(
                    (part_id for day, part_id in exposures if day == session_index),
                    None,
                )
                target = weekly_targets.get(root_id) or {}
                current = sum(
                    count
                    for (day, part_id), count in result.items()
                    if (body_part := body_part_map.get(part_id))
                    and (body_part.parent_id or body_part.pk) == root_id
                )
                if (
                    candidate is not None
                    and (current + 1) * float(set_caps.get(root_id, sets_per_movement)) + manual_sets[root_id]
                    <= float(target.get("maximum", 0) or 0)
                ):
                    result[(session_index, candidate)] = result.get((session_index, candidate), 0) + 1
                    break
        return result, set_caps

    @classmethod
    def _fit_session_slots(
        cls,
        slots: Sequence[tuple[str, int, int, bool]],
        movements: int,
        session_number: int,
    ) -> tuple[list[tuple[str, int, int, bool]], list[str]]:
        """Enforce the session cap while preserving manual counts and target groups."""
        normalized = [(kind, target_id, max(0, int(count)), bool(auto)) for kind, target_id, count, auto in slots if count]
        requested = sum(count for _kind, _target_id, count, _auto in normalized)
        if requested <= movements:
            return normalized, []

        fixed_total = sum(count for _kind, _target_id, count, auto in normalized if not auto)
        automatic_minimum = sum(1 for _kind, _target_id, count, auto in normalized if auto and count > 0)
        if fixed_total > movements or fixed_total + automatic_minimum > movements:
            if not fixed_total:
                rotation = (session_number - 1) % len(normalized)
                rotated_indexes = [(rotation + offset) % len(normalized) for offset in range(len(normalized))]
                fitted_counts = [0] * len(normalized)
                remaining = movements
                for index in rotated_indexes:
                    if remaining <= 0:
                        break
                    fitted_counts[index] = 1
                    remaining -= 1
                while remaining > 0:
                    progressed = False
                    for index in rotated_indexes:
                        if fitted_counts[index] >= normalized[index][2]:
                            continue
                        fitted_counts[index] += 1
                        remaining -= 1
                        progressed = True
                        if remaining <= 0:
                            break
                    if not progressed:
                        break
                fitted = [
                    (*slot[:2], fitted_counts[index], slot[3])
                    for index, slot in enumerate(normalized)
                    if fitted_counts[index]
                ]
                warning = str(_(
                    "تعداد خودکار حرکت‌های روز %(day)s از %(requested)s به %(actual)s کاهش یافت تا سقف %(limit)s رعایت شود؛ بخش‌ها میان جلسه‌ها چرخانده می‌شوند."
                ) % {"day": session_number, "requested": requested, "actual": sum(fitted_counts), "limit": movements})
                return fitted, [warning]
            raise ValidationError({
                "movements_per_session": _(
                    "روز %(day)s به %(required)s حرکت نیاز دارد تا تعدادهای دستی و همهٔ بخش‌های برنامه حفظ شوند؛ سقف جلسه را افزایش دهید."
                ) % {"day": session_number, "required": fixed_total + automatic_minimum}
            })

        overflow = requested - movements
        fitted = list(normalized)
        for index in range(len(fitted) - 1, -1, -1):
            kind, target_id, count, auto = fitted[index]
            if not auto or count <= 1:
                continue
            reduction = min(overflow, count - 1)
            fitted[index] = (kind, target_id, count - reduction, auto)
            overflow -= reduction
            if overflow <= 0:
                break
        if overflow > 0:
            raise ValidationError({
                "movements_per_session": _("تعداد حرکت‌های این جلسه از سقف تعیین‌شده بیشتر است.")
            })
        warning = str(_(
            "تعداد خودکار حرکت‌های روز %(day)s از %(requested)s به %(actual)s تنظیم شد تا سقف %(limit)s حرکت رعایت شود."
        ) % {"day": session_number, "requested": requested, "actual": movements, "limit": movements})
        return fitted, [warning]

    @classmethod
    def _apply_weekly_volume_progression(
        cls,
        days: Sequence[dict[str, Any]],
        exercises_by_id: Mapping[int, Exercise],
        current_volume: Mapping[str, dict[str, Any]],
        targets: Mapping[str, dict[str, Any]],
        cycle_weeks: int = 4,
        allow_ramp: bool = True,
    ) -> None:
        """Move primary-muscle set counts from current volume toward MAV, then deload."""
        for body_part_name, target in targets.items():
            volume = current_volume.get(body_part_name)
            if not volume:
                continue
            lower, upper = volume["weighted_total_sets"]
            minimum_add = min(
                max(0, math.ceil(float(target.get("minimum", lower)) - lower)),
                max(0, int(target["maximum"] - upper)),
            ) if allow_ramp else 0
            ramp_headroom = max(
                0,
                min(
                    math.ceil(float(target["optimum"] - lower - minimum_add)),
                    int(target["maximum"] - upper - minimum_add),
                ),
            ) if allow_ramp else 0
            items = [
                item
                for day in days
                for item in day.get("items", [])
                if (exercise := exercises_by_id.get(int(item.get("exercise") or 0)))
                and exercise.body_part
                and (exercise.body_part.parent.name if exercise.body_part.parent_id else exercise.body_part.name) == body_part_name
            ]
            if not items:
                continue

            def allocations(count):
                each, remainder = divmod(max(0, count), len(items))
                return [each + (1 if index < remainder else 0) for index in range(len(items))]

            build_weeks = max(1, cycle_weeks - 1)
            for index, item in enumerate(items):
                base_low, base_high = cls._set_count(item.get("sets"))
                if base_low <= 0:
                    continue
                item_targets = {}
                for week in range(1, cycle_weeks + 1):
                    if week == cycle_weeks and cycle_weeks > 1:
                        added = allocations(minimum_add + ramp_headroom)[index]
                        counts = (
                            max(1, int((base_low + added) * 0.5)),
                            max(1, int((base_high + added) * 0.5)),
                        )
                    else:
                        ramp_add = int(ramp_headroom * max(0, week - 1) / max(1, build_weeks - 1))
                        added_total = minimum_add + ramp_add
                        added = allocations(added_total)[index]
                        counts = (base_low + added, base_high + added)
                    item_targets[str(week)] = cls._format_set_range(*counts)
                item["weekly_set_targets"] = item_targets

    def generate(
        self,
        *,
        difficulty: ExerciseDifficultyLevel | int,
        gender: str | None,
        abnormalities: Iterable[Any],
        sessions: int,
        movements: int,
        goal: str,
        training_methods: Sequence[str] | None = None,
        muscle_counts: Mapping[Any, Any] | Sequence[Any] | None = None,
        session_muscle_targets: Sequence[dict[str, Any]] | None = None,
        priority_body_part: ExerciseBodyPart | int | None = None,
        priority_sessions: int | None = None,
        priority_movements: int | None = None,
        program_type: str = WorkoutProgram.ProgramType.NORMAL,
        athlete: Any = None,
        training_goal: str | None = None,
        training_goal_source: str | None = None,
        seed: str | int | None = None,
        template: ProgramTemplate | None = None,
        equipment_ids: Iterable[int] | None = None,
        ignore_low_adherence: bool = False,
    ) -> dict[str, Any]:
        """Generate editable daily exercise and corrective-item payloads.

        ``difficulty`` accepts either the model instance used by admin forms or
        its primary key. ``muscle_counts`` and
        ``session_muscle_targets`` retain both legacy and row-based input
        shapes for compatibility with saved editor payloads.
        """
        try:
            movements = int(movements)
        except (TypeError, ValueError):
            raise ValidationError({"movements_per_session": _("سقف حرکت هر جلسه معتبر نیست.")})
        if not MIN_MOVEMENTS_PER_SESSION <= movements <= MAX_MOVEMENTS_PER_SESSION:
            raise ValidationError({
                "movements_per_session": _(
                    "تعداد هدف حرکت هر جلسه باید بین %(minimum)s تا %(maximum)s باشد؛ تعداد واقعی در صورت کمبود با هشدار مشخص می‌شود."
                ) % {"minimum": MIN_MOVEMENTS_PER_SESSION, "maximum": MAX_MOVEMENTS_PER_SESSION}
            })
        profile = self._training_profile(athlete)
        template_payload = template.payload if template and isinstance(template.payload, dict) else {}
        goal = canonical_goal_key(goal) or "general"
        if template:
            sessions = template.days_per_week
            difficulty = template.difficulty
            if template.training_goal:
                training_goal = template.training_goal
                training_goal_source = "template"
            if template_payload.get("session_muscle_targets"):
                session_muscle_targets = template_payload["session_muscle_targets"]
            if not muscle_counts:
                muscle_counts = template_payload.get("muscle_counts") or None
        elif not training_goal and profile and profile.primary_goal:
            training_goal = profile.primary_goal
            training_goal_source = "athlete_profile"
        if message := session_count_error(program_type, sessions):
            raise ValidationError({"sessions": _(message)})
        template_has_layout = bool(template_payload.get("session_muscle_targets"))
        if program_type != WorkoutProgram.ProgramType.NORMAL and not template_has_layout:
            session_muscle_targets, _preset_ids = self.build_session_targets(
                program_type=program_type,
                sessions=sessions,
                seed=seed,
            )
        if priority_body_part is not None:
            priority_body_part = (
                priority_body_part
                if isinstance(priority_body_part, ExerciseBodyPart)
                else ExerciseBodyPart.objects.filter(pk=priority_body_part).first()
            )
            if not priority_body_part or priority_body_part.parent_id:
                raise ValidationError({"priority_body_part": _("بخش اولویت باید یک دستهٔ اصلی معتبر باشد.")})
            priority_sessions = int(priority_sessions or 0)
            priority_movements = int(priority_movements or 0)
            if not 1 <= priority_sessions <= min(3, sessions):
                raise ValidationError({"priority_sessions": _("جلسات اولویت‌دار باید بین ۱ تا ۳ و حداکثر برابر جلسه‌های برنامه باشد.")})
            if not 1 <= priority_movements <= min(5, movements):
                raise ValidationError({"priority_movements": _("تعداد حرکت اولویت‌دار باید بین ۱ تا ۵ و از کل حرکت‌های جلسه بیشتر نباشد.")})
        else:
            priority_sessions = priority_movements = 0
        selected_training_goal = training_goal
        mapped_training_goal = self.program_goal_for_training_goal(selected_training_goal)
        if mapped_training_goal and not self._is_cardio_goal(goal):
            goal = mapped_training_goal
        athlete_id = profile.user_id if profile else getattr(athlete, "pk", None)
        profile_equipment_ids = set(
            profile.available_equipment.values_list("pk", flat=True)
        ) if profile else set()
        selected_equipment_ids = (
            profile_equipment_ids
            if equipment_ids is None
            else {int(item) for item in equipment_ids}
        )
        # An empty equipment selection means bodyweight/no-equipment only. It
        # must never silently widen the candidate pool to the full library.
        filter_by_equipment = True
        abnormalities = list(abnormalities or [])
        readiness = self._readiness_snapshot(athlete_id)
        adherence = TrainingAdherenceService.snapshot(athlete) if athlete_id else {"available": False, "percent": None, "low": False}
        requested_sessions = sessions
        adherence_override_confirmed = bool(ignore_low_adherence and adherence.get("low"))
        generation_adherence = {
            **adherence,
            "low": False,
        } if adherence_override_confirmed else adherence
        sessions = (
            sessions
            if adherence_override_confirmed
            else TrainingAdherenceService.effective_sessions(sessions, adherence)
        )
        priority_warnings = []
        if priority_body_part and priority_sessions > sessions:
            priority_warnings.append(_("به‌دلیل کاهش تعداد جلسات اجرایی، تعداد جلسه‌های Priority System نیز کاهش یافت."))
            priority_sessions = sessions
        approved_loads = self._approved_progression_loads(athlete_id)
        approved_deloads = self._approved_deload_recommendations(athlete_id)
        approved_rep_progressions = self._approved_rep_progressions(athlete_id)
        preferences = self._exercise_preferences(athlete_id)
        fatigue = self._muscle_fatigue_snapshot(
            athlete_id,
            profile.experience_years if profile else None,
        )
        fatigue_scores = {muscle_id: value["fatigue"] for muscle_id, value in fatigue.items()}
        last_performance = self._last_performance_snapshot(athlete_id)
        somatotype_detection = dominant_somatotype(latest_somatotype_assessment(athlete))
        seed_value = self._resolve_seed(
            seed,
            algorithm_version=self.ALGORITHM_VERSION,
            athlete_id=athlete_id,
            goal=goal,
            sessions=sessions,
            movements=movements,
            difficulty=getattr(difficulty, "pk", difficulty),
            targets=session_muscle_targets,
            program_type=program_type,
            priority_body_part_id=priority_body_part.pk if priority_body_part else None,
            priority_sessions=priority_sessions,
            priority_movements=priority_movements,
            equipment=sorted(selected_equipment_ids),
            session_duration_minutes=profile.session_duration_minutes if profile else None,
            readiness=readiness,
            adherence=adherence,
            muscle_fatigue=fatigue,
            exercise_preferences={key: sorted(value) for key, value in preferences.items()},
            approved_loads=sorted((exercise_id, str(item.reviewed_load_kg)) for exercise_id, item in approved_loads.items()),
            approved_deloads=sorted((exercise_id, item.pk) for exercise_id, item in approved_deloads.items()),
            approved_rep_progressions=sorted((exercise_id, item.pk) for exercise_id, item in approved_rep_progressions.items()),
            template_id=template.pk if template else None,
            template_updated_at=template.updated_at.isoformat() if template else None,
            somatotype_dominant=somatotype_detection.get("dominant"),
        )
        if program_type == WorkoutProgram.ProgramType.AGONIST_ANTAGONIST and seed in (None, ""):
            # Persist the default pair rotation in the visible seed so entering
            # that seed later reproduces the same weekly pair coverage.
            seed_value = f"aa{self._agonist_pair_rotation(seed)}_{seed_value}"
        rng = random.Random(seed_value)
        seed_offset = int(hashlib.sha256(seed_value.encode("utf-8")).hexdigest()[:8], 16)
        if self._is_cardio_goal(goal):
            return self._generate_cardio(
                sessions=sessions,
                goal="cardio",
                profile=profile,
                equipment_ids=selected_equipment_ids,
                filter_by_equipment=filter_by_equipment,
                rng=rng,
                seed_value=seed_value,
                readiness=readiness,
                adherence={
                    **adherence,
                    "requested_sessions": requested_sessions,
                    "effective_sessions": sessions,
                    "override_confirmed": adherence_override_confirmed,
                },
                training_goal=selected_training_goal,
                training_goal_source=training_goal_source,
                age=getattr(athlete, "age", None),
                experience_band=self._profile_experience_band(profile),
            )

        priority_leaf_ids = list(
            ExerciseBodyPart.objects.filter(parent=priority_body_part).values_list("pk", flat=True)
        ) if priority_body_part else []
        priority_muscle_ids = list(
            Exercise.objects.filter(
                body_part_id__in=priority_leaf_ids,
                body_part_needs_review=False,
            ).values_list("primary_muscle_id", flat=True).distinct().order_by("primary_muscle_id")
        ) if priority_body_part else []
        if priority_body_part and not priority_muscle_ids:
            raise ValidationError({"priority_body_part": _("برای این دستهٔ اصلی حرکتِ آمادهٔ برنامه‌سازی ثبت نشده است.")})
        body_part_target_ids = self._selected_body_part_ids(session_muscle_targets)
        body_part_targets = {
            item.pk: item
            for item in ExerciseBodyPart.objects.filter(pk__in=body_part_target_ids)
            .exclude(name_en__in=("Needs Review", "Unclassified"))
            .exclude(parent__name_en="Needs Review")
            .select_related("parent")
        }
        body_part_target_ids = [item_id for item_id in body_part_target_ids if item_id in body_part_targets]
        body_part_exercise_ids = set(body_part_target_ids)
        selected_root_ids = {
            item.pk for item in body_part_targets.values() if not item.parent_id
        }
        if selected_root_ids:
            body_part_exercise_ids.update(
                ExerciseBodyPart.objects.filter(parent_id__in=selected_root_ids)
                .exclude(name_en__in=("Needs Review", "Unclassified"))
                .values_list("pk", flat=True)
            )
        body_part_muscle_ids = Exercise.objects.filter(
            body_part_id__in=body_part_exercise_ids,
            body_part_needs_review=False,
        ).values_list("primary_muscle_id", flat=True).distinct()
        selected_ids = self._selected_muscle_ids(
            muscle_counts,
            session_muscle_targets,
        )
        selected_ids = sorted(set(selected_ids) | set(priority_muscle_ids) | set(body_part_muscle_ids))
        selected_pattern_ids = self._selected_pattern_ids(session_muscle_targets)
        muscle_map = {
            item.pk: item for item in self._primary_muscles(selected_ids)
        }
        pattern_type_map = {
            item.pk: item
            for item in ExerciseMovementType.objects.filter(pk__in=selected_pattern_ids)
        }
        selected_ids = [pk for pk in selected_ids if pk in muscle_map]
        selected_pattern_ids = [pk for pk in selected_pattern_ids if pk in pattern_type_map]
        if not selected_ids and not selected_pattern_ids and not body_part_target_ids:
            raise ValidationError(_("برای جلسه‌ها بخش بدن، عضله یا الگوی حرکت انتخاب نشده است."))

        prescription_catalogs = self._prescription_catalogs(
            goal,
            ExerciseTrainingMethod.NORMAL,
        )
        requested_methods = list(
            dict.fromkeys(
                method
                for method in (training_methods or [])
                if method in dict(ExerciseTrainingMethod.choices)
                and method != ExerciseTrainingMethod.NORMAL
                and method in self.METHOD_NOTES
            )
        )
        method_catalogs = {}
        catalog_methods = {
            ExerciseTrainingMethod.PYRAMID,
            ExerciseTrainingMethod.REVERSE_PYRAMID,
            ExerciseTrainingMethod.TWENTY_ONE_REPS,
            ExerciseTrainingMethod.DROP_SET,
            ExerciseTrainingMethod.LOW_TO_HIGH,
            ExerciseTrainingMethod.HIGH_TO_LOW,
        }
        use_normal_catalog_methods = {
            ExerciseTrainingMethod.TRISET,
            ExerciseTrainingMethod.SUPER_SET,
            ExerciseTrainingMethod.SUPER_SLOW,
            ExerciseTrainingMethod.NEGATIVE,
        }
        for method in requested_methods:
            if method in use_normal_catalog_methods:
                method_catalogs[method] = prescription_catalogs
                continue
            if method not in catalog_methods:
                continue
            try:
                method_catalogs[method] = self._prescription_catalogs(goal, method)
            except ValidationError:
                continue
        strength_estimates = {}
        if athlete_id and ExerciseTrainingMethod.GVT in requested_methods:
            estimate_cutoff = timezone.now() - timedelta(days=180)
            for row in ExerciseStrengthEstimate.objects.filter(
                user_id=athlete_id,
                measured_on__gte=estimate_cutoff,
                e1rm_kg__gt=0,
            ).order_by("exercise_id", "-measured_on", "-pk").values("exercise_id", "e1rm_kg"):
                strength_estimates.setdefault(row["exercise_id"], row["e1rm_kg"])
        difficulty_id = getattr(difficulty, "pk", difficulty)
        allowed_difficulty_ids = self._allowed_difficulty_level_ids(difficulty)
        difficulty_level = (
            difficulty
            if isinstance(difficulty, ExerciseDifficultyLevel)
            else ExerciseDifficultyLevel.objects.filter(pk=difficulty_id).first()
        )
        difficulty_rank = self._difficulty_rank(difficulty_level)
        difficulty_band = self._experience_band_for_rank(difficulty_rank)
        profile_band = self._profile_experience_band(profile)
        has_profile_experience = bool(
            profile and (profile.experience_months is not None or profile.experience_years is not None)
        )
        effective_experience_band = difficulty_band or profile_band
        age_rule_experience_band = profile_band if has_profile_experience else effective_experience_band
        auto_excluded_body_part_ids = self._auto_excluded_body_part_ids()
        exercise_filter = Q()
        if selected_ids:
            exercise_filter |= Q(primary_muscle_id__in=selected_ids)
        if selected_pattern_ids:
            exercise_filter |= Q(movement_type_id__in=selected_pattern_ids)
        if body_part_exercise_ids:
            exercise_filter |= Q(body_part_id__in=body_part_exercise_ids)
        if priority_leaf_ids:
            exercise_filter |= Q(body_part_id__in=priority_leaf_ids)
        queryset = Exercise.objects.select_related(
            "primary_muscle",
            "secondary_muscle",
            "equipment_type",
            "body_part",
            "body_part__parent",
            "joint_type",
            "power_type",
            "difficulty_level",
            "movement_type",
            "sport_type",
            "pressure_type",
        ).prefetch_related(
            "required_equipment_types",
            "movement_features",
            "excluded_abnormalities",
            "discouraged_abnormalities",
            "suitable_abnormalities",
        ).filter(
            exercise_filter,
            difficulty_level_id__in=allowed_difficulty_ids,
        ).exclude(
            # Neck movements stay coach-only: they are never picked
            # automatically, but remain available for manual addition.
            body_part_id__in=auto_excluded_body_part_ids,
        )
        candidate_rows = list(queryset)
        exercises = []
        excluded_by_equipment = 0
        excluded_by_restriction = 0
        excluded_targets = defaultdict(set)
        excluded_target_signatures = defaultdict(set)
        abnormality_ids = {item.pk for item in abnormalities}
        for exercise in candidate_rows:
            if exercise.body_part_needs_review:
                continue
            target_keys = []
            if exercise.primary_muscle_id:
                target_keys.append(("muscle", exercise.primary_muscle_id))
            if exercise.movement_type_id:
                target_keys.append(("pattern", exercise.movement_type_id))
            body_part_target_keys = []
            if exercise.body_part_id in body_part_targets:
                body_part_target_keys.append(exercise.body_part_id)
            if exercise.body_part.parent_id in body_part_targets:
                body_part_target_keys.append(exercise.body_part.parent_id)
            target_keys.extend(("body_part", body_part_id) for body_part_id in body_part_target_keys)
            signature = (exercise.primary_muscle_id, exercise.movement_type_id)
            required_equipment = {item.pk for item in exercise.required_equipment_types.all()}
            if not required_equipment and exercise.equipment_type_id:
                if not self._is_bodyweight_equipment(exercise.equipment_type):
                    required_equipment = {exercise.equipment_type_id}
            if filter_by_equipment and required_equipment - selected_equipment_ids:
                excluded_by_equipment += 1
                for key in target_keys:
                    excluded_targets[key].add("equipment")
                    if all(signature):
                        excluded_target_signatures[key].add(signature)
                continue
            if exercise.pk in preferences["pain"]:
                excluded_by_restriction += 1
                for key in target_keys:
                    excluded_targets[key].add("pain")
                    if all(signature):
                        excluded_target_signatures[key].add(signature)
                continue
            blocked_ids = {item.pk for item in exercise.excluded_abnormalities.all()}
            if blocked_ids.intersection(abnormality_ids):
                excluded_by_restriction += 1
                for key in target_keys:
                    excluded_targets[key].add("restriction")
                    if all(signature):
                        excluded_target_signatures[key].add(signature)
                continue
            exercises.append(exercise)

        # If every exercise in a requested section is filtered, allow a strict
        # substitute only when it trains the same primary muscle through the
        # same movement pattern and still passes all equipment/health filters.
        fallback_by_target = defaultdict(list)
        fallback_query = Q()
        for (target_kind, _target_id), signatures in excluded_target_signatures.items():
            if target_kind == "muscle":
                for muscle_id, pattern_id in signatures:
                    fallback_query |= Q(primary_muscle_id=muscle_id, movement_type_id=pattern_id)
        if fallback_query:
            fallback_rows = Exercise.objects.select_related(
                "primary_muscle", "body_part", "joint_type", "power_type", "equipment_type",
                "body_part__parent",
                "difficulty_level", "movement_type", "sport_type", "pressure_type",
            ).prefetch_related(
                "required_equipment_types",
                "excluded_abnormalities",
                "discouraged_abnormalities",
                "suitable_abnormalities",
            ).filter(
                fallback_query,
                difficulty_level_id__in=allowed_difficulty_ids,
                body_part_needs_review=False,
            ).exclude(
                body_part_id__in=auto_excluded_body_part_ids,
            )
            eligible_fallbacks = []
            for exercise in fallback_rows:
                required_equipment = {item.pk for item in exercise.required_equipment_types.all()}
                if not required_equipment and exercise.equipment_type_id:
                    if not self._is_bodyweight_equipment(exercise.equipment_type):
                        required_equipment = {exercise.equipment_type_id}
                if filter_by_equipment and required_equipment - selected_equipment_ids:
                    continue
                if exercise.pk in preferences["pain"]:
                    continue
                if {item.pk for item in exercise.excluded_abnormalities.all()}.intersection(abnormality_ids):
                    continue
                eligible_fallbacks.append(exercise)
            for target_key, signatures in excluded_target_signatures.items():
                if target_key[0] != "muscle":
                    continue
                for exercise in eligible_fallbacks:
                    signature = (exercise.primary_muscle_id, exercise.movement_type_id)
                    if signature in signatures and exercise.primary_muscle_id != target_key[1]:
                        fallback_by_target[target_key].append(exercise)
            exercises.extend(
                exercise for exercise in eligible_fallbacks
                if exercise.pk not in {item.pk for item in exercises}
            )
        suitable_exercise_ids = {
            exercise.pk
            for exercise in exercises
            if abnormality_ids.intersection(
                abnormality.pk for abnormality in exercise.suitable_abnormalities.all()
            )
        }
        discouraged_exercise_ids = {
            exercise.pk
            for exercise in exercises
            if abnormality_ids.intersection(
                abnormality.pk for abnormality in exercise.discouraged_abnormalities.all()
            )
        }
        effective_importance_by_exercise = {
            exercise.pk: effective_importance(
                exercise.importance_factor,
                suitable=exercise.pk in suitable_exercise_ids,
                discouraged=exercise.pk in discouraged_exercise_ids,
            )
            for exercise in exercises
        }
        by_target = defaultdict(list)
        preferred_by_target = defaultdict(list)
        for exercise in exercises:
            if exercise.primary_muscle_id:
                key = ("muscle", exercise.primary_muscle_id)
                by_target[key].append(exercise)
                if exercise.difficulty_level_id == difficulty_id:
                    preferred_by_target[key].append(exercise)
            if exercise.movement_type_id:
                key = ("pattern", exercise.movement_type_id)
                by_target[key].append(exercise)
                if exercise.difficulty_level_id == difficulty_id:
                    preferred_by_target[key].append(exercise)
            for body_part_id in {
                exercise.body_part_id,
                exercise.body_part.parent_id,
            } & body_part_targets.keys():
                key = ("body_part", body_part_id)
                by_target[key].append(exercise)
                if exercise.difficulty_level_id == difficulty_id:
                    preferred_by_target[key].append(exercise)

        priority_day_indexes = self._priority_session_indexes(sessions, priority_sessions) if priority_body_part else []
        body_part_roots = {}
        for body_part in body_part_targets.values():
            root = body_part.parent if body_part.parent_id else body_part
            body_part_roots[root.pk] = root
        if priority_body_part:
            body_part_roots[priority_body_part.pk] = priority_body_part
        planned_volume_targets_by_id = {
            root_id: self._select_weekly_volume_start(
                self._weekly_volume_target(
                    mapped_training_goal or goal,
                    profile,
                    body_part=root,
                    training_goal=selected_training_goal,
                    experience_band=effective_experience_band,
                ),
                readiness=readiness,
                adherence=generation_adherence,
                fatigue=fatigue,
            )
            for root_id, root in body_part_roots.items()
        }
        automatic_rows = [
            entry
            for session in session_muscle_targets or []
            if isinstance(session, dict)
            for entry in session.get("body_parts", [])
            if isinstance(entry, dict) and entry.get("mode") == "auto"
        ]
        sets_per_movement = self._typical_sets_per_movement(prescription_catalogs["sets"])
        if automatic_rows and sets_per_movement <= 0:
            raise ValidationError({
                "session_muscle_targets_json": _(
                    "برای محاسبهٔ تعداد خودکار حرکت، مقدار عددی ست در کتابخانهٔ هدف برنامه لازم است."
                )
            })
        automatic_body_part_counts, body_part_set_caps = self._automatic_body_part_movement_counts(
            session_muscle_targets,
            body_part_targets,
            planned_volume_targets_by_id,
            sets_per_movement=sets_per_movement,
            priority_root_id=priority_body_part.pk if priority_body_part else None,
            priority_session_indexes=priority_day_indexes,
            priority_movements=priority_movements,
            full_body_sessions=sessions if program_type == WorkoutProgram.ProgramType.FULL_BODY else 0,
        )
        session_plans = self._session_plans(
            sessions=sessions,
            selected_ids=selected_ids,
            muscle_counts=muscle_counts,
            session_muscle_targets=session_muscle_targets,
            muscle_map=muscle_map,
            pattern_type_map=pattern_type_map,
            body_part_map=body_part_targets,
            automatic_body_part_counts=automatic_body_part_counts,
        )
        days = []
        movement_budget_warnings = []
        agonist_pair_warnings = []
        movement_allocation_metadata = []
        weekly_direct_sets = defaultdict(lambda: [0, 0])
        weekly_direct_muscle_names = {}
        has_explicit_session_targets = bool(session_muscle_targets)
        exercise_by_id = {exercise.pk: exercise for exercise in exercises}
        somatotype_session_rule = None
        if somatotype_detection.get("complete") and somatotype_detection.get("dominant") in {
            "endomorphy",
            "mesomorphy",
            "ectomorphy",
        }:
            somatotype_session_rule = self._somatotype_rule_for(
                somatotype=somatotype_detection["dominant"],
                goal=goal,
                method="",
                experience_band=age_rule_experience_band,
            )
        somatotype_rules_used = {}
        somatotype_warnings = []
        somatotype_reasons = []
        exposure_counts = defaultdict(int)
        rotation_cursors = defaultdict(int)
        substitution_count = 0
        applied_progression_ids = set()
        applied_deload_ids = set()
        duration_warnings = []
        has_explicit_movement_counts = isinstance(muscle_counts, dict)
        for day_index, session_plan in enumerate(session_plans):
            day_number = day_index + 1
            items = []
            session_used_exercise_ids = set()
            shortages = []
            muscle_slots = [
                ("muscle", movement_type_id, count, False)
                for movement_type_id, count in session_plan["muscles"]
            ]
            body_part_slots = [
                ("body_part", body_part_id, count, mode == "auto")
                for body_part_id, count, mode in session_plan["body_parts"]
            ]
            pattern_slots = [
                ("pattern", movement_type_id, count, mode == "auto")
                for movement_type_id, count, mode in session_plan["patterns"]
            ]
            primary_pattern_slots = [
                slot for slot in pattern_slots
                if not self._is_core_or_lower_back_movement_type(pattern_type_map[slot[1]])
            ]
            finishing_pattern_slots = [
                slot for slot in pattern_slots
                if self._is_core_or_lower_back_movement_type(pattern_type_map[slot[1]])
            ]
            primary_muscle_slots = [
                slot for slot in muscle_slots
                if not self._is_core_or_lower_back_movement_type(muscle_map[slot[1]])
            ]
            finishing_muscle_slots = [
                slot for slot in muscle_slots
                if self._is_core_or_lower_back_movement_type(muscle_map[slot[1]])
            ]
            # PPL patterns and primary split sections stay ahead of abdominal
            # and lower-back work, regardless of how the target rows are stored.
            priority_slots = []
            if day_index in priority_day_indexes:
                base_count, remainder = divmod(priority_movements, max(1, len(priority_muscle_ids)))
                for muscle_index, muscle_id in enumerate(priority_muscle_ids):
                    count = base_count + (1 if muscle_index < remainder else 0)
                    if count:
                        priority_slots.append(("muscle", muscle_id, count, False))
                remaining_priority = priority_movements
                for slot_index, (kind, target_id, count, auto) in enumerate(body_part_slots):
                    body_part = body_part_targets.get(target_id)
                    root_id = body_part.parent_id if body_part and body_part.parent_id else target_id
                    if root_id != priority_body_part.pk or remaining_priority <= 0:
                        continue
                    overlap = min(count, remaining_priority)
                    body_part_slots[slot_index] = (kind, target_id, count - overlap, auto)
                    remaining_priority -= overlap
                if remaining_priority:
                    priority_counts = {muscle_id: count for _kind, muscle_id, count, _auto in priority_slots}
                    for slot_index, (kind, target_id, count, auto) in enumerate(muscle_slots):
                        overlap = min(count, priority_counts.get(target_id, 0), remaining_priority)
                        if overlap:
                            muscle_slots[slot_index] = (kind, target_id, count - overlap, auto)
                            priority_counts[target_id] -= overlap
                            remaining_priority -= overlap
                        if remaining_priority <= 0:
                            break
            slots = (
                priority_slots
                + primary_pattern_slots
                + body_part_slots
                + primary_muscle_slots
                + finishing_muscle_slots
                + finishing_pattern_slots
            )
            requested_slot_count = sum(count for _kind, _target_id, count, _auto in slots)
            slots, budget_warnings = self._fit_session_slots(slots, int(movements), day_number)
            movement_budget_warnings.extend(budget_warnings)
            movement_allocation_metadata.append({
                "session": day_number,
                "requested": requested_slot_count,
                "planned": sum(count for _kind, _target_id, count, _auto in slots),
                "generated": 0,
                "limit": int(movements),
                "minimum": MIN_MOVEMENTS_PER_SESSION,
                "maximum": MAX_MOVEMENTS_PER_SESSION,
                "automatic_body_parts": {
                    str(body_part_id): count
                    for body_part_id, count, mode in session_plan["body_parts"]
                    if mode == "auto"
                },
            })
            for target_order, (target_kind, movement_type_id, count, _auto) in enumerate(slots):
                target_key = (target_kind, movement_type_id)
                preferred_pool = preferred_by_target.get(target_key, [])
                pool = by_target.get(target_key, [])
                target_label = (
                    muscle_map[movement_type_id].name
                    if target_kind == "muscle" and movement_type_id in muscle_map
                    else pattern_type_map[movement_type_id].name
                    if target_kind == "pattern" and movement_type_id in pattern_type_map
                    else str(body_part_targets[movement_type_id])
                )
                slot_max_sets = None
                if target_kind == "body_part":
                    slot_body_part = body_part_targets.get(movement_type_id)
                    if slot_body_part:
                        slot_max_sets = body_part_set_caps.get(
                            slot_body_part.parent_id or slot_body_part.pk
                        )
                added = 0
                for offset in range(count):
                    if len(items) >= int(movements):
                        shortages.append(f"{target_label}: {count - added}")
                        break
                    if not pool:
                        shortages.append(f"{target_label}: {count - added}")
                        break
                    exercise = self._pick_varied_exercise(
                        preferred_pool=preferred_pool,
                        pool=pool,
                        exposure_counts=exposure_counts,
                        session_used_ids=session_used_exercise_ids,
                        cursor=rotation_cursors[target_key],
                        seed_offset=seed_offset,
                        fatigue_scores=fatigue_scores,
                        favorite_ids=preferences["favorite"],
                        avoided_ids=preferences["avoid"],
                        suitable_ids=suitable_exercise_ids,
                        importance_scores=effective_importance_by_exercise,
                    )
                    used_substitute = False
                    if exercise is None:
                        substitute_pool = fallback_by_target.get(target_key, [])
                        exercise = self._pick_varied_exercise(
                            preferred_pool=[item for item in substitute_pool if item.difficulty_level_id == difficulty_id],
                            pool=substitute_pool,
                            exposure_counts=exposure_counts,
                            session_used_ids=session_used_exercise_ids,
                            cursor=rotation_cursors[target_key],
                            seed_offset=seed_offset,
                            fatigue_scores=fatigue_scores,
                            favorite_ids=preferences["favorite"],
                            avoided_ids=preferences["avoid"],
                            suitable_ids=suitable_exercise_ids,
                            importance_scores=effective_importance_by_exercise,
                        )
                        used_substitute = exercise is not None
                    if exercise is None:
                        shortages.append(f"{target_label}: {count - added}")
                        break
                    rotation_cursors[target_key] += 1
                    exposure_counts[exercise.pk] += 1
                    session_used_exercise_ids.add(exercise.pk)
                    prescription = self._prescription_for_index(
                        prescription_catalogs,
                        len(items),
                        method=ExerciseTrainingMethod.NORMAL,
                        time_based=self._movement_is_time_based(exercise),
                        max_sets=slot_max_sets,
                    )
                    reason = self._selection_reason(
                        exercise=exercise,
                        target_label=target_label,
                        exact_difficulty=exercise.difficulty_level_id == difficulty_id,
                        equipment_known=bool(selected_equipment_ids),
                        profile=profile,
                    )
                    if exercise.pk in suitable_exercise_ids:
                        reason += " " + str(_("برای حرکت، برچسب تناسب با یکی از ناهنجاری‌های انتخاب‌شده ثبت شده است و به‌عنوان اولویت استفاده شد؛ بازبینی مربی همچنان لازم است."))
                    if exercise.pk in discouraged_exercise_ids:
                        reason += " " + str(_("حرکت برای یکی از ناهنجاری‌های ثبت‌شده نامطلوب است؛ طبق قواعد اولویت با کاهش ضریب اهمیت ارزیابی شد و نیازمند بازبینی مربی است."))
                    effective_factor = effective_importance_by_exercise.get(exercise.pk, exercise.importance_factor)
                    if effective_factor != exercise.importance_factor:
                        reason += " " + str(_("ضریب اهمیت مؤثر پس از بررسی ناهنجاری‌ها %(factor)s است.") % {"factor": effective_factor})
                    elif effective_factor >= 4:
                        reason += " " + str(_("ضریب اهمیت ثبت‌شدهٔ حرکت %(factor)s از ۵ است.") % {"factor": exercise.importance_factor})
                    if used_substitute:
                        substitution_count += 1
                        reason += " " + str(_("جایگزین هم‌عضله و هم‌الگوی حرکت انتخاب شد؛ حرکت اصلی این بخش با محدودیت تجهیزات یا ناهنجاری روبه‌رو بود."))
                    elif excluded_targets.get(target_key):
                        reason += " " + str(_("این حرکت از گزینه‌های مجاز همین هدف انتخاب شد؛ گزینه‌های دیگر به‌دلیل تجهیزات یا محدودیت ثبت‌شده کنار گذاشته شدند."))
                    if exercise.pk in preferences["favorite"]:
                        reason += " " + str(_("این حرکت در ترجیحات ورزشکار محبوب ثبت شده است."))
                    if exercise.pk in preferences["avoid"]:
                        reason += " " + str(_("حرکت در فهرست اجتناب ثبت شده بود؛ به‌دلیل کمبود جایگزین هم‌هدف نگه داشته شد و بازبینی مربی لازم است."))
                    progression = approved_loads.get(exercise.pk)
                    deload = approved_deloads.get(exercise.pk)
                    if progression and not deload:
                        reason += " " + str(_("بار %(load)s کیلوگرم از پیشنهاد پیشرفتِ تأییدشده توسط مربی در تاریخ %(date)s استفاده شد.") % {
                            "load": progression.reviewed_load_kg,
                            "date": timezone.localtime(progression.reviewed_at).strftime("%Y-%m-%d") if progression.reviewed_at else "—",
                        })
                    items.append(
                        {
                            "_target_order": target_order,
                            "exercise": exercise.pk,
                            "generated_exercise": exercise.pk,
                            "exercise_name": exercise.name,
                            "goal": goal,
                            "superset_exercise": "",
                            "third_exercise": "",
                            "sets": prescription["sets"],
                            "reps": prescription["reps"],
                            "rest": prescription["rest"],
                            "superset_sets": prescription["sets"],
                            "superset_reps": prescription["reps"],
                            "superset_rest": prescription["rest"],
                            "third_sets": prescription["sets"],
                            "third_reps": prescription["reps"],
                            "third_rest": prescription["rest"],
                            "note": "",
                            "training_method": ExerciseTrainingMethod.NORMAL,
                            "selection_reason": reason,
                            "selection_score": min(
                                100 if not used_substitute else 74,
                                75
                                + (15 if exercise.difficulty_level_id == difficulty_id else 5)
                                + (10 if selected_equipment_ids else 0),
                            ),
                            "target_load_kg": str(progression.reviewed_load_kg) if progression else "",
                            "target_load_percent_1rm": "",
                            "target_rpe": 8 if progression else "",
                            "target_rir": 2 if progression else "",
                            "warmup_sets": [],
                            "previous_performance": last_performance.get(exercise.pk, {}),
                            "weekly_set_targets": {},
                        }
                    )
                    if progression:
                        applied_progression_ids.add(progression.pk)
                    if deload:
                        applied_progression_ids.add(deload.pk)

            companion_budget = max(0, int(movements) - len(items))
            available_methods = [
                method
                for method in requested_methods
                if method_catalogs.get(method)
                or fixed_method_prescription(method, goal, random.Random(seed_value)) is not None
            ]
            if available_methods and items:
                special_count = rng.randint(1, min(2, len(items)))
                for item_index in rng.sample(range(len(items)), special_count):
                    method_choices = [
                        method for method in available_methods
                        if method not in {ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}
                        or (method == ExerciseTrainingMethod.SUPER_SET and companion_budget >= 1)
                        or (method == ExerciseTrainingMethod.TRISET and companion_budget >= 2)
                    ]
                    if not method_choices:
                        continue
                    method = rng.choice(method_choices)
                    item = items[item_index]
                    main_exercise = exercise_by_id.get(int(item.get("exercise") or 0))
                    main_time_based = main_exercise is not None and self._movement_is_time_based(main_exercise)
                    method_max_sets = None
                    if main_exercise is not None and main_exercise.body_part_id:
                        method_max_sets = body_part_set_caps.get(
                            main_exercise.body_part.parent_id or main_exercise.body_part_id
                        )
                    prescription = fixed_method_prescription(method, goal, rng)
                    if prescription is None:
                        if method in {ExerciseTrainingMethod.SUPER_SLOW, ExerciseTrainingMethod.NEGATIVE,
                                      ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                            prescription = {key: item[key] for key in ("sets", "reps", "rest")}
                        elif method in method_catalogs:
                            prescription = self._prescription_for_index(
                                method_catalogs[method],
                                item_index,
                                method=method,
                                time_based=main_time_based,
                                max_sets=method_max_sets,
                            )
                        else:
                            continue
                    if main_time_based and "ثانیه" not in str(prescription.get("reps") or ""):
                        seconds_values = self._seconds_repetition_values(prescription_catalogs)
                        if seconds_values:
                            prescription["reps"] = seconds_values[item_index % len(seconds_values)]

                    companion_ids = []
                    if method in {ExerciseTrainingMethod.SUPER_SET, ExerciseTrainingMethod.TRISET}:
                        if not main_exercise:
                            continue
                        main_root = main_exercise.body_part.parent_id or main_exercise.body_part_id
                        companion_pool = [
                            candidate for candidate in exercises
                            if candidate.pk != main_exercise.pk
                            and candidate.pk not in session_used_exercise_ids
                            and (candidate.body_part.parent_id or candidate.body_part_id) == main_root
                        ]
                        required_companions = 2 if method == ExerciseTrainingMethod.TRISET else 1
                        if len(companion_pool) < required_companions:
                            continue
                        rng.shuffle(companion_pool)
                        companion_pool.sort(key=lambda candidate: exposure_counts.get(candidate.pk, 0))
                        companion_ids = [candidate.pk for candidate in companion_pool[:required_companions]]
                        companion_budget -= required_companions
                        for companion_id in companion_ids:
                            session_used_exercise_ids.add(companion_id)
                            exposure_counts[companion_id] += 1

                    item.update(
                        {
                            "sets": prescription["sets"],
                            "reps": prescription["reps"],
                            "rest": prescription["rest"],
                            "superset_sets": prescription["sets"],
                            "superset_reps": prescription["reps"],
                            "superset_rest": prescription["rest"],
                            "third_sets": prescription["sets"],
                            "third_reps": prescription["reps"],
                            "third_rest": prescription["rest"],
                            "note": self.METHOD_NOTES[method],
                            "training_method": method,
                        }
                    )
                    if "target_load_percent_1rm" in prescription:
                        percent = Decimal(str(prescription["target_load_percent_1rm"]))
                        estimate = strength_estimates.get(int(item.get("exercise") or 0))
                        load_kg = None
                        if estimate:
                            increment = Decimal(str(main_exercise.equipment_type.load_increment_kg or "0.5")) if main_exercise and main_exercise.equipment_type_id else Decimal("0.5")
                            raw_load = Decimal(str(estimate)) * percent / Decimal(100)
                            load_kg = (raw_load / increment).quantize(Decimal("1"), rounding=ROUND_DOWN) * increment
                        item["target_load_percent_1rm"] = str(percent)
                        item["target_load_kg"] = str(load_kg.quantize(Decimal("0.01"))) if load_kg and load_kg > 0 else ""
                    if companion_ids:
                        item["superset_exercise"] = companion_ids[0]
                        item["superset_exercise_name"] = exercise_by_id[companion_ids[0]].name
                    if method == ExerciseTrainingMethod.TRISET and len(companion_ids) > 1:
                        item["third_exercise"] = companion_ids[1]
                        item["third_exercise_name"] = exercise_by_id[companion_ids[1]].name
            if program_type != WorkoutProgram.ProgramType.NORMAL or session_plan.get("agonist_pairs"):
                items = self._order_session_items(
                    items,
                    exercise_by_id,
                    agonist_pairs=session_plan.get("agonist_pairs", []),
                    priority_body_part_id=(
                        priority_body_part.pk
                        if priority_body_part and day_index in priority_day_indexes
                        else None
                    ),
                    body_part_map=body_part_targets,
                )
            if priority_body_part and day_index in priority_day_indexes:
                priority_items = [
                    item for item in items
                    if (exercise := exercise_by_id.get(int(item.get("exercise") or 0)))
                    and exercise.body_part_id in priority_leaf_ids
                ]
                if len(priority_items) < priority_movements:
                    priority_warnings.append(
                        _("جلسهٔ %(day)s برای دستهٔ اولویت‌دار حرکت کافی نداشت؛ %(available)s حرکت از %(requested)s حرکت پیدا شد.")
                        % {"day": day_number, "available": len(priority_items), "requested": priority_movements}
                    )
                if not (
                    program_type == WorkoutProgram.ProgramType.AGONIST_ANTAGONIST
                    and session_plan.get("agonist_pairs")
                ):
                    priority_ids = {item.get("exercise") for item in priority_items[:priority_movements]}
                    items = priority_items[:priority_movements] + [
                        item for item in items if item.get("exercise") not in priority_ids
                    ]
            for item in items:
                exercise_id = int(item.get("exercise") or 0)
                recommendation = approved_rep_progressions.get(exercise_id)
                if recommendation is None or exercise_id in approved_loads:
                    continue
                evidence = recommendation.evidence if isinstance(recommendation.evidence, dict) else {}
                target_reps = evidence.get("next_rep_target")
                rep_values = [
                    int(value)
                    for value in re.findall(r"\d+", normalize_digits(item.get("reps") or ""))
                ]
                if (
                    not isinstance(target_reps, int)
                    or len(rep_values) < 2
                    or not rep_values[0] < target_reps <= 15
                ):
                    continue
                item["reps_min"] = rep_values[0]
                item["reps_max"] = target_reps
                previous = item.get("previous_performance") or {}
                base_load = recommendation.reviewed_load_kg or recommendation.baseline_load_kg or previous.get("load_kg")
                if base_load:
                    item["target_load_kg"] = str(base_load)
                item["selection_reason"] = " ".join(filter(None, (
                    item.get("selection_reason", ""),
                    str(_("پیشنهاد تکرار تأییدشده توسط مربی اعمال شد؛ بار فعلی حفظ و سقف تکرار به %(target)s رسید.") % {"target": target_reps}),
                )))
                item["note"] = " ".join(filter(None, (
                    item.get("note", ""),
                    str(_("بار فعلی را حفظ کنید و هر ست را تا %(target)s تکرار پیش ببرید.") % {"target": target_reps}),
                )))
                applied_progression_ids.add(recommendation.pk)
            first_compound = next(
                (item for item in items if self._is_compound_exercise(exercise_by_id[item["exercise"]])),
                None,
            )
            if first_compound:
                exercise = exercise_by_id[first_compound["exercise"]]
                previous = first_compound.get("previous_performance") or {}
                working_load = Decimal(str(first_compound.get("target_load_kg") or previous.get("load_kg") or "0"))
                increment = exercise.equipment_type.load_increment_kg if exercise.equipment_type_id else None
                increment = Decimal(str(increment or "0.5"))
                if working_load > 0:
                    warmup = []
                    for percent in (50, 70, 85):
                        load = ((working_load * Decimal(percent) / Decimal(100)) / increment).quantize(
                            Decimal("1"), rounding=ROUND_DOWN
                        ) * increment
                        if load > 0:
                            warmup.append({"percent": percent, "load_kg": str(load.quantize(Decimal("0.1"))), "reps": 5})
                    first_compound["warmup_sets"] = warmup
            if readiness.get("low"):
                for item in items:
                    for field in ("sets", "superset_sets", "third_sets"):
                        if item.get(field):
                            item[field] = self._reduce_sets(item[field], decrement=1)
                    if item.get("target_load_kg"):
                        reduced_load = Decimal(str(item["target_load_kg"])) * Decimal("0.95")
                        item["target_load_kg"] = str(reduced_load.quantize(Decimal("0.1"), rounding=ROUND_DOWN))
                    item["target_rpe"] = 7
                    item["target_rir"] = 3
                    item["selection_reason"] = " ".join(filter(None, (
                        item.get("selection_reason", ""),
                        str(_("آمادگی و خواب دو یا چند ثبت اخیر پایین بود؛ ست‌ها یک پله کم و بار هدف حداکثر ۵٪ سبک‌تر شد.")),
                    )))
            deloaded_muscle_ids = {
                int(recommendation.evidence.get("muscle_id"))
                for recommendation in approved_deloads.values()
                if isinstance(recommendation.evidence, dict) and recommendation.evidence.get("muscle_id")
            }
            deload_ids_used_today = set()
            for item in items:
                exercise = exercise_by_id[item["exercise"]]
                recommendation = approved_deloads.get(exercise.pk)
                muscle_ids = {exercise.primary_muscle_id, exercise.secondary_muscle_id} - {None}
                if muscle_ids.intersection(deloaded_muscle_ids):
                    for field in ("sets", "superset_sets", "third_sets"):
                        if item.get(field):
                            item[field] = self._reduce_sets(item[field], factor=Decimal("0.5"))
                    item["target_rpe"] = 7
                    item["target_rir"] = 3
                    item["selection_reason"] = " ".join(filter(None, (item.get("selection_reason", ""), str(_("مربی پس از افت پایدار e1RM هفته سبک را تأیید کرد؛ ست‌های این عضله ۵۰٪ کاهش یافتند.")))))
                    for approved in approved_deloads.values():
                        if isinstance(approved.evidence, dict) and approved.evidence.get("muscle_id") in muscle_ids:
                            deload_ids_used_today.add(approved.pk)
                if recommendation:
                    reviewed_load = recommendation.reviewed_load_kg or recommendation.suggested_load_kg
                    if reviewed_load:
                        item["target_load_kg"] = str(reviewed_load)
                    deload_ids_used_today.add(recommendation.pk)
                    item["selection_reason"] = " ".join(filter(None, (item.get("selection_reason", ""), str(_("بار حرکت لنگر با تأیید مربی ۱۰٪ کاهش یافت.")))))
            if any(fatigue_scores.get(exercise_by_id[item["exercise"]].primary_muscle_id, 0) >= 75 for item in items):
                for item in items:
                    exercise = exercise_by_id[item["exercise"]]
                    fatigue_value = fatigue_scores.get(exercise.primary_muscle_id, 0)
                    if fatigue_value >= 75:
                        item["sets"] = self._reduce_sets(item["sets"], decrement=1)
                        item["selection_reason"] = " ".join(filter(None, (item.get("selection_reason", ""), str(_("خستگی عضلهٔ هدف از تمرین‌های اخیر بالا بود؛ یک ست کم شد.")))))
            applied_deload_ids.update(deload_ids_used_today)
            if somatotype_session_rule is not None:
                day_somatotype = self._apply_somatotype_training_rules(
                    items,
                    exercise_by_id,
                    detection=somatotype_detection,
                    session_rule=somatotype_session_rule,
                    experience_band=age_rule_experience_band,
                )
                somatotype_rules_used.update(day_somatotype["rules_used"])
                somatotype_warnings.extend(day_somatotype["warnings"])
                somatotype_reasons.extend(day_somatotype["reasons"])
            duration_cap = profile.session_duration_minutes if profile else None
            if somatotype_session_rule and somatotype_session_rule.session_duration_max_minutes:
                duration_cap = min(
                    value
                    for value in (duration_cap, somatotype_session_rule.session_duration_max_minutes)
                    if value
                )
            items, estimated_minutes, day_duration_warnings = self._fit_session_duration(
                items,
                maximum_minutes=duration_cap,
                exercises_by_id=exercise_by_id,
            )
            duration_warnings.extend(day_duration_warnings)
            # Lumbar (کمر) movements always close the session, even when the
            # duration fit removed some of the other movements.
            lumbar_items = []
            for item in items:
                movement_keys = ("exercise", "superset_exercise", "third_exercise")
                for movement_key in movement_keys:
                    if movement_key == "exercise" and str(item.get("exercise_type") or "strength").lower() == "cardio":
                        continue
                    try:
                        movement = exercise_by_id.get(int(item.get(movement_key) or 0))
                    except (TypeError, ValueError):
                        movement = None
                    if movement is not None and self._is_lumbar_body_part(movement.body_part):
                        lumbar_items.append(item)
                        break
            if lumbar_items:
                lumbar_item_ids = {id(item) for item in lumbar_items}
                items = [
                    item for item in items
                    if id(item) not in lumbar_item_ids
                ] + lumbar_items
            seconds_values = self._seconds_repetition_values(prescription_catalogs)
            for item_index, item in enumerate(items):
                for exercise_key, reps_key in (
                    ("exercise", "reps"),
                    ("superset_exercise", "superset_reps"),
                    ("third_exercise", "third_reps"),
                ):
                    try:
                        movement = exercise_by_id.get(int(item.get(exercise_key) or 0))
                    except (TypeError, ValueError):
                        movement = None
                    if (
                        movement is not None
                        and self._movement_is_time_based(movement)
                        and "ثانیه" not in str(item.get(reps_key) or "")
                        and seconds_values
                    ):
                        item[reps_key] = seconds_values[(item_index + day_index) % len(seconds_values)]
                self._annotate_movement_rules(item, exercise_by_id)
            pair_coverage = self._agonist_pair_coverage(
                items,
                session_plan.get("agonist_pairs", []),
            )
            movement_allocation_metadata[day_index]["agonist_pairs"] = pair_coverage
            for pair in pair_coverage:
                if not pair["complete"] or pair["catalog_missing_sides"]:
                    missing = pair["catalog_missing_sides"]
                    if not missing:
                        missing = [
                            side for side, count in (
                                ("agonist", pair["agonist_movements"]),
                                ("antagonist", pair["antagonist_movements"]),
                            ) if not count
                        ]
                    agonist_pair_warnings.append(
                        _("روز %(day)s جفت %(pair)s کامل نشد؛ سمت فاقد حرکت: %(sides)s.")
                        % {
                            "day": day_number,
                            "pair": pair["id"],
                            "sides": "، ".join(missing),
                        }
                    )
            for item in items:
                exercise = exercise_by_id[item["exercise"]]
                if exercise.primary_muscle_id:
                    minimum_sets, maximum_sets = self._set_count(item.get("sets"))
                    weekly_direct_sets[exercise.primary_muscle_id][0] += minimum_sets
                    weekly_direct_sets[exercise.primary_muscle_id][1] += maximum_sets
                    weekly_direct_muscle_names[exercise.primary_muscle_id] = (
                        exercise.primary_muscle.name
                    )
            movement_allocation_metadata[day_index]["generated"] = sum(
                1 + bool(item.get("superset_exercise")) + bool(item.get("third_exercise"))
                for item in items
            )
            movement_allocation_metadata[day_index]["generated_by_body_part"] = self._generated_movement_counts_by_body_part(
                items,
                exercise_by_id,
            )
            day_notes = f"تنظیمات هدف «{goal}»؛ قابل ویرایش توسط ادمین."
            day_notes += f" برآورد مدت: {estimated_minutes} دقیقه."
            if agonist_pair_warnings:
                day_notes += " " + " ".join(
                    str(warning) for warning in agonist_pair_warnings
                    if f"روز {day_number} " in str(warning)
                )
            if not items:
                day_notes += " برای هدف‌های این جلسه حرکت قابل‌تولید پیدا نشد؛ مربی می‌تواند در پیش‌نمایش حرکت اضافه کند."
            if shortages:
                day_notes += " تعداد حرکت قابل‌تأمین نبود: " + "، ".join(shortages)
                movement_budget_warnings.append(_(
                    "روز %(day)s فقط %(actual)s حرکت واجد شرایط از %(planned)s حرکت هدف پیدا کرد؛ کمبود: %(shortages)s. مربی می‌تواند حرکت‌های واجد شرایط را دستی اضافه کند."
                ) % {
                    "day": day_number,
                    "actual": len(items),
                    "planned": movement_allocation_metadata[day_index]["planned"],
                    "shortages": "، ".join(shortages),
                })
            if profile and profile.session_duration_minutes:
                day_notes += f" سقف زمان ثبت‌شده: {profile.session_duration_minutes} دقیقه."
            days.append(
                {
                    "name": session_plan["name"] or f"روز {day_number}",
                    "notes": day_notes,
                    "estimated_duration_minutes": estimated_minutes,
                    "items": items,
                    "_fatigue_sort": sum(
                        fatigue_scores.get(exercise_by_id[item["exercise"]].primary_muscle_id, 0)
                        for item in items
                    ) / max(1, len(items)),
                }
            )

        if len(days) > 1 and not has_explicit_session_targets:
            # Keep generation metadata aligned with the final preview order.
            ordered_days = sorted(
                zip(days, movement_allocation_metadata),
                key=lambda pair: pair[0].get("_fatigue_sort", 0),
            )
            days = [day for day, _allocation in ordered_days]
            movement_allocation_metadata = [allocation for _day, allocation in ordered_days]
            for day in days:
                day.pop("_fatigue_sort", None)
        else:
            for day in days:
                day.pop("_fatigue_sort", None)
        applied_progression_ids.update(applied_deload_ids)

        for day, allocation in zip(days, movement_allocation_metadata):
            generated_count = int(allocation.get("generated", 0) or 0)
            movement_limit = min(MAX_MOVEMENTS_PER_SESSION, int(allocation.get("limit", MAX_MOVEMENTS_PER_SESSION)))
            allocation["within_movement_range"] = (
                MIN_MOVEMENTS_PER_SESSION <= generated_count <= movement_limit
            )
            if generated_count < MIN_MOVEMENTS_PER_SESSION or generated_count > movement_limit:
                warning = _(
                    "تعداد حرکت روز %(day)s برابر %(actual)s است؛ بازهٔ مجاز این برنامه %(minimum)s تا %(maximum)s حرکت است. "
                    "محدودیت حجم، زمان یا گزینه‌های کتابخانه می‌تواند تعداد واقعی را کاهش دهد."
                ) % {
                    "day": allocation["session"],
                    "actual": generated_count,
                    "minimum": MIN_MOVEMENTS_PER_SESSION,
                    "maximum": movement_limit,
                }
                movement_budget_warnings.append(warning)
                day["notes"] += " " + str(warning)

        corrective_items = []
        abnormality_ids = [item.pk for item in abnormalities]
        corrective_qs = CorrectiveExercise.objects.select_related("abnormality_type").filter(
            abnormality_type_id__in=abnormality_ids
        )
        for index, corrective in enumerate(corrective_qs[: min(len(abnormality_ids) * 2, 12)], start=1):
            corrective_items.append(
                {
                    "corrective_exercise": corrective.pk,
                    "corrective_exercise_name": corrective.name,
                    "phase": "warmup" if index % 2 else "cooldown",
                    "sets": "2",
                    "reps": "10-12",
                    "note": corrective.abnormality_type.name if corrective.abnormality_type else "",
                }
            )
        volume_warnings = []
        profile_warnings = []
        if profile is None:
            profile_warnings.append(_("پروفایل تمرینی ورزشکار پیدا نشد؛ انتخاب تجهیزات و سطح تجربه با اطمینان پایین انجام شد."))
        elif not selected_equipment_ids:
            profile_warnings.append(_("تجهیزاتی انتخاب نشده است؛ سازگاری حرکت‌ها با امکانات ورزشکار قابل تأیید نیست."))
        if selected_training_goal:
            profile_goal_alias = self.program_goal_for_training_goal(selected_training_goal)
            if profile_goal_alias and not self._label_contains(goal, self.GOAL_ALIASES.get(profile_goal_alias, (profile_goal_alias,))):
                profile_warnings.append(_("هدف برنامه با هدف اصلی انتخاب‌شده فرق دارد؛ بازبینی مربی پیشنهاد می‌شود."))
        if profile:
            if has_profile_experience and difficulty_band and profile_band != difficulty_band:
                band_labels = dict(MuscleVolumeLandmark.ExperienceBand.choices)
                profile_warnings.append(_(
                    "سابقهٔ ثبت‌شدهٔ ورزشکار با سطح «%(profile_band)s» هم‌خوانی است، "
                    "اما سطح دشواری انتخاب‌شده به سطح «%(difficulty_band)s» اشاره می‌کند؛ "
                    "حجم هفتگی بر اساس سطح دشواری محاسبه شد و مربی پیش از انتشار بررسی کند."
                ) % {
                    "profile_band": band_labels.get(profile_band, profile_band),
                    "difficulty_band": band_labels.get(difficulty_band, difficulty_band),
                })
            if profile.sessions_per_week and profile.sessions_per_week != sessions:
                profile_warnings.append(_("تعداد جلسه‌های این برنامه با تعداد ثبت‌شده در پروفایل تفاوت دارد؛ این انتخاب ادمین را بازبینی کنید."))
        if abnormality_ids:
            profile_warnings.append(_("محدودیت‌های ثبت‌شده فقط با مواردی که مربی در کتابخانه به حرکت پیوند داده فیلتر شدند؛ بازبینی مربی لازم است."))
        if excluded_by_equipment:
            profile_warnings.append(_("%(count)s حرکت به‌دلیل تجهیزات در دسترس حذف شد.") % {"count": excluded_by_equipment})
        if excluded_by_restriction:
            profile_warnings.append(_("%(count)s حرکت به‌دلیل محدودیت نشانه‌گذاری‌شده در کتابخانه حذف شد.") % {"count": excluded_by_restriction})
        weekly_muscle_volume = self._weekly_muscle_volume(days, exercise_by_id)
        body_parts_by_name = {}
        for exercise in exercise_by_id.values():
            if exercise.body_part_id:
                body_part = exercise.body_part.parent if exercise.body_part.parent_id else exercise.body_part
                body_parts_by_name[body_part.name] = body_part
        weekly_volume_targets = {
            body_part_name: self._select_weekly_volume_start(
                self._weekly_volume_target(
                    mapped_training_goal or goal,
                    profile,
                    body_part=body_parts_by_name.get(body_part_name),
                    training_goal=selected_training_goal,
                    experience_band=effective_experience_band,
                ),
                readiness=readiness,
                adherence=adherence,
                fatigue=fatigue,
            )
            for body_part_name in weekly_muscle_volume
        }
        for root_id, root in body_part_roots.items():
            weekly_volume_targets[root.name] = planned_volume_targets_by_id[root_id]
        omitted_agonist_pair_ids = sorted(
            {
                str(pair_id)
                for plan in session_plans
                for pair_id in plan.get("omitted_agonist_pairs", [])
            }
        )
        if omitted_agonist_pair_ids:
            agonist_pair_warnings.append(
                _(
                    "به‌دلیل سقف هفتگی در برنامهٔ %(sessions)s جلسه‌ای، این جفت‌های بالاتنه در این چرخه پوشش داده نشدند؛ "
                    "با بذر بعدی می‌توان چرخششان را تغییر داد: %(pairs)s."
                ) % {
                    "sessions": sessions,
                    "pairs": "، ".join(omitted_agonist_pair_ids),
                }
            )
        cycle_weeks = template.weeks if template else 4
        if template is None and somatotype_session_rule and somatotype_session_rule.deload_cycle_weeks:
            cycle_weeks = somatotype_session_rule.deload_cycle_weeks
        self._apply_weekly_volume_progression(
            days,
            exercise_by_id,
            weekly_muscle_volume,
            weekly_volume_targets,
            cycle_weeks=cycle_weeks,
            allow_ramp=not bool(
                readiness.get("low")
                or generation_adherence.get("low")
                or any(float(item.get("fatigue", 0) or 0) >= 75 for item in fatigue.values())
            ),
        )
        weekly_muscle_volume_by_week = {
            str(week): self._weekly_muscle_volume(days, exercise_by_id, week=week)
            for week in range(1, cycle_weeks + 1)
        }
        for body_part_name, volumes in weekly_muscle_volume.items():
            volume_target = weekly_volume_targets[body_part_name]
            lower, upper = volumes["weighted_total_sets"]
            if upper < volume_target["minimum"] or lower > volume_target["maximum"]:
                volume_warnings.append(
                    _("حجم هفتگی «%(body_part)s» در شروع چرخه حدود %(sets)s ست است؛ مرزهای ثبت‌شده برای این هدف MEV=%(minimum)s، MAV=%(optimum)s و MRV=%(maximum)s ست هستند.")
                    % {
                        "body_part": body_part_name,
                        "sets": self._format_set_range(int(lower), int(upper)),
                        "minimum": volume_target["minimum"],
                        "optimum": volume_target["optimum"],
                        "maximum": volume_target["maximum"],
                    }
                )
        for root_id, target in planned_volume_targets_by_id.items():
            if target.get("source") == "fallback":
                root = body_part_roots[root_id]
                volume_warnings.append(
                    _("برای «%(body_part)s» در کتابخانهٔ حجم هفتگی ردیف هدف برای هدف «%(goal)s» و سطح «%(experience)s» پیدا نشد؛ دامنهٔ جایگزین نشان داده شده است.")
                    % {
                        "body_part": root.name,
                        "goal": target.get("goal_band"),
                        "experience": target.get("experience_band"),
                    }
                )
        if body_part_set_caps:
            caps_by_value = defaultdict(list)
            for root_id, cap in body_part_set_caps.items():
                root = body_part_roots.get(root_id)
                caps_by_value[cap].append(root.name if root else str(root_id))
            for cap in sorted(caps_by_value):
                volume_warnings.append(
                    _(
                        "این بخش‌ها در همهٔ %(sessions)s جلسهٔ هفته تمرین داده می‌شوند؛ برای حفظ مرز بازیافت هفتگی، سقف ست هر حرکتشان به %(cap)s ست تنظیم شد: %(body_parts)s."
                    ) % {
                        "sessions": sessions,
                        "cap": cap,
                        "body_parts": "، ".join(caps_by_value[cap]),
                    }
                )
        if adherence.get("low"):
            if adherence_override_confirmed:
                profile_warnings.append(_("پایبندی ۳۰روزه %(percent)s٪ است؛ با تأیید مربی یا ادمین، هر %(requested)s جلسهٔ درخواستی تولید شد. بازبینی برنامه لازم است.") % {
                    "percent": adherence["percent"],
                    "requested": requested_sessions,
                })
            else:
                profile_warnings.append(_("پایبندی ۳۰روزه %(percent)s٪ است؛ تعداد جلسه‌ها از %(requested)s به %(effective)s کاهش یافت تا برنامه قابل اجرا بماند.") % {
                    "percent": adherence["percent"],
                    "requested": requested_sessions,
                    "effective": sessions,
                })
        if readiness.get("low"):
            profile_warnings.append(_("امتیاز ترکیبی آمادگی، خواب، خستگی و کوفتگی در حداقل دو ثبت هفتهٔ اخیر پایین بوده؛ حجم و شدت هدف محافظه‌کارانه تعدیل شد و بازبینی مربی لازم است."))
        elif readiness.get("samples") == 1:
            profile_warnings.append(_("برای تعدیل ریکاوری، دست‌کم دو ثبت وضعیت در هفت روز اخیر لازم است؛ یک ثبت منفرد مبنای تغییر برنامه نشد."))
        age_rule_context = self._apply_age_training_rules(
            days,
            exercise_by_id,
            athlete=athlete,
            experience_band=age_rule_experience_band,
            readiness=readiness,
        )
        cap_warnings, cap_adjustments, cap_removed_items = self._apply_one_sided_repetition_cap(
            days,
            exercise_by_id,
        )
        profile_warnings.extend(age_rule_context["review_warnings"])
        profile_warnings.extend(cap_warnings)
        profile_warnings.extend(somatotype_warnings)
        review_warnings = list(dict.fromkeys(
            str(warning)
            for warning in (
                *age_rule_context["review_warnings"],
                *cap_warnings,
                *somatotype_warnings,
            )
        ))
        if cap_removed_items:
            movement_budget_warnings.append(_(
                "%(count)s حرکت به‌دلیل نبود نسخهٔ کتابخانه‌ای سازگار با سقف ۱۵ از پیش‌نمایش کنار گذاشته شد."
            ) % {"count": cap_removed_items})
        schedule = list(profile.preferred_days or []) if profile else []
        valid_days = [day for day in schedule if day in WorkoutProgramDay.Weekday.values]
        if profile and valid_days and len(valid_days) < len(days):
            profile_warnings.append(_("برای همه جلسه‌ها روز ترجیحی کافی ثبت نشده است؛ روزهای باقی‌مانده بدون زمان‌بندی نگه داشته شدند."))
        weekday_labels = dict(WorkoutProgramDay.Weekday.choices)
        for index, day in enumerate(days):
            if index < len(valid_days):
                day["scheduled_weekday"] = valid_days[index]
                day["schedule_label"] = str(weekday_labels[valid_days[index]])
        library_fingerprint = self._library_fingerprint(candidate_rows)
        somatotype_notes = []
        if somatotype_session_rule is not None:
            dominant_label = somatotype_detection.get("dominant_label")
            min_sessions = somatotype_session_rule.recommended_sessions_min
            max_sessions = somatotype_session_rule.recommended_sessions_max
            if min_sessions and requested_sessions < min_sessions:
                somatotype_notes.append(str(_(
                    "برای تیپ %(type)s، دست‌کم %(count)s جلسه در هفته پیشنهاد می‌شود؛ تعداد فعلی کمتر است."
                ) % {"type": dominant_label, "count": min_sessions}))
            if max_sessions and requested_sessions > max_sessions:
                somatotype_notes.append(str(_(
                    "برای تیپ %(type)s، حداکثر %(count)s جلسه در هفته پیشنهاد می‌شود؛ تعداد فعلی بیشتر است."
                ) % {"type": dominant_label, "count": max_sessions}))
            if somatotype_session_rule.recommended_cardio_sessions:
                somatotype_notes.append(str(_(
                    "برای این تیپ، %(count)s جلسه کاردیو در هفته پیشنهاد می‌شود؛ در برنامهٔ هوازی جداگانه اعمال کنید."
                ) % {"count": somatotype_session_rule.recommended_cardio_sessions}))
            if somatotype_session_rule.compound_ratio:
                somatotype_notes.append(str(_(
                    "سهم پیشنهادی حرکات ترکیبی برای این تیپ حدود %(ratio)s٪ است."
                ) % {"ratio": somatotype_session_rule.compound_ratio}))
        profile_warnings.extend(somatotype_notes)
        somatotype_applied = [
            {
                "id": rule.pk,
                "somatotype": rule.somatotype,
                "version": rule.rule_version,
                "goal": rule.goal or None,
                "method": rule.method or None,
                "experience_band": rule.experience_band,
                "selection_reason": rule.selection_reason,
                "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
                "sets_min": rule.sets_min,
                "sets_max": rule.sets_max,
                "reps_min": rule.reps_min,
                "reps_max": rule.reps_max,
                "rest_seconds_min": rule.rest_seconds_min,
                "rest_seconds_max": rule.rest_seconds_max,
                "target_rpe": rule.target_rpe,
                "target_rir": rule.target_rir,
                "session_duration_max_minutes": rule.session_duration_max_minutes,
                "deload_cycle_weeks": rule.deload_cycle_weeks,
                "allow_advanced_methods": rule.allow_advanced_methods,
            }
            for rule in somatotype_rules_used.values()
        ]
        somatotype_recommendations = {}
        if somatotype_session_rule is not None:
            somatotype_recommendations = {
                "sessions_per_week": [
                    somatotype_session_rule.recommended_sessions_min,
                    somatotype_session_rule.recommended_sessions_max,
                ],
                "cardio_sessions": somatotype_session_rule.recommended_cardio_sessions,
                "compound_ratio": somatotype_session_rule.compound_ratio,
                "session_duration_max_minutes": somatotype_session_rule.session_duration_max_minutes,
                "deload_cycle_weeks": somatotype_session_rule.deload_cycle_weeks,
                "notes": somatotype_notes,
            }
        somatotype_metadata = {
            **somatotype_detection,
            "applied": bool(somatotype_applied),
            "used_for_prescription": bool(somatotype_applied),
            "rule_versions": list(dict.fromkeys(
                rule.rule_version for rule in somatotype_rules_used.values()
            )) or ["default"],
            "applied_rules": somatotype_applied,
            "selection_reason": "؛ ".join(dict.fromkeys(somatotype_reasons)) or str(_(
                "قاعدهٔ تیپ بدنی اعمال نشد؛ ارزیابی کامل یا منطبق در دسترس نبود."
            )),
            "review_warnings": list(dict.fromkeys(str(warning) for warning in somatotype_warnings)),
            "recommendations": somatotype_recommendations,
        }
        metadata = {
            "algorithm_version": self.ALGORITHM_VERSION,
            "somatotype": somatotype_metadata,
            "age": age_rule_context["age"],
            "age_group": age_rule_context["age_group"],
            "age_rule_experience_band": age_rule_experience_band,
            "age_rule_versions": age_rule_context["rule_versions"],
            "age_rules_applied": age_rule_context["applied_rules"],
            "age_rule_selection_reason": age_rule_context["selection_reason"],
            "review_warnings": review_warnings,
            "one_sided_repetition_cap": {
                "maximum_repetitions_per_set": 15,
                "adjusted_prescriptions": cap_adjustments,
                "removed_items": cap_removed_items,
            },
            "seed": seed_value,
            "athlete_id": athlete_id,
            "profile_updated_at": profile.updated_at.isoformat() if profile else None,
            "profile_goal": profile.primary_goal if profile else None,
            "program_goal": goal,
            "program_type": program_type,
            "priority_system": {
                "enabled": bool(priority_body_part),
                "body_part_id": priority_body_part.pk if priority_body_part else None,
                "body_part": priority_body_part.name if priority_body_part else None,
                "session_numbers": [index + 1 for index in priority_day_indexes],
                "movements_per_session": priority_movements or None,
            },
            "selected_training_goal": selected_training_goal,
            "training_goal_source": training_goal_source or ("admin" if training_goal else "program_goal"),
            "experience_years": profile.experience_years if profile else None,
            "experience_months": profile.experience_months if profile else None,
            "experience_band": effective_experience_band,
            "experience_band_source": (
                "difficulty" if difficulty_band
                else "athlete_profile" if has_profile_experience
                else None
            ),
            "difficulty_rank": difficulty_rank,
            "profile_experience_band": profile_band if has_profile_experience else None,
            "session_duration_minutes": profile.session_duration_minutes if profile else None,
            "preferred_days": valid_days,
            "readiness": readiness,
            "adherence": {
                **adherence,
                "requested_sessions": requested_sessions,
                "effective_sessions": sessions,
                "override_confirmed": adherence_override_confirmed,
            },
            "muscle_fatigue": [
                {"muscle_id": muscle_id, **values}
                for muscle_id, values in sorted(fatigue.items(), key=lambda row: row[1]["name"])
            ],
            "exercise_preference_counts": {key: len(value) for key, value in preferences.items()},
            "template": {
                "id": template.pk,
                "title": template.title,
                "updated_at": template.updated_at.isoformat(),
                "weeks": template.weeks,
            } if template else None,
            "equipment_ids": sorted(selected_equipment_ids),
            "equipment_filter_applied": True,
            "equipment_source": (
                "explicit" if equipment_ids is not None
                else "athlete_profile" if profile_equipment_ids
                else "none_registered"
            ),
            "selected_exercise_ids": [item["exercise"] for day in days for item in day["items"]],
            "eligible_exercise_count": len(exercises),
            "excluded_equipment_count": excluded_by_equipment,
            "excluded_restriction_count": excluded_by_restriction,
            "substitution_count": substitution_count,
            "progression_recommendations_applied": len(applied_progression_ids),
            "progression_recommendation_ids": sorted(applied_progression_ids),
            "weekly_muscle_volume": weekly_muscle_volume,
            "weekly_muscle_volume_by_week": weekly_muscle_volume_by_week,
            "weekly_body_part_volume": weekly_muscle_volume,
            "weekly_body_part_volume_by_week": weekly_muscle_volume_by_week,
            "weekly_volume_targets": weekly_volume_targets,
            "weekly_set_caps": {
                (body_part_roots[root_id].name if root_id in body_part_roots else str(root_id)): cap
                for root_id, cap in body_part_set_caps.items()
            },
            "movement_allocation": movement_allocation_metadata,
            "movement_allocation_method": "selected_mev_or_mav_distributed_by_library_sets_and_exposure_count",
            "movement_count_range": {
                "minimum": MIN_MOVEMENTS_PER_SESSION,
                "maximum": MAX_MOVEMENTS_PER_SESSION,
                "scope": "main_and_superset_or_triset_exercises; excludes_warmups_and_correctives",
            },
            "agonist_antagonist_schedule": {
                "sessions": [
                    {
                        "session": allocation["session"],
                        "pairs": [pair["id"] for pair in allocation.get("agonist_pairs", [])],
                        "coverage": allocation.get("agonist_pairs", []),
                    }
                    for allocation in movement_allocation_metadata
                    if allocation.get("agonist_pairs")
                ],
                "omitted_pairs": omitted_agonist_pair_ids,
                "rotation": next(
                    (
                        plan.get("agonist_pair_rotation")
                        for plan in session_plans
                        if plan.get("agonist_pair_rotation") is not None
                    ),
                    None,
                ),
            } if program_type == WorkoutProgram.ProgramType.AGONIST_ANTAGONIST else None,
            "weekly_volume_target": self._weekly_volume_target(
                mapped_training_goal or goal,
                profile,
                training_goal=selected_training_goal,
                experience_band=effective_experience_band,
            ),
            "periodization": {
                "cycle_weeks": cycle_weeks,
                "deload_week": cycle_weeks if cycle_weeks > 1 else None,
                "deload_sets_multiplier": 0.5,
                "volume_progression": "MEV_to_MAV_capped_at_MRV",
                "selected_start_landmark": next(
                    (target.get("selected_landmark") for target in planned_volume_targets_by_id.values()),
                    "MEV",
                ),
                "mrv_is_hard_cap": True,
                "description": (
                    str(_("ست‌های هر دستهٔ اصلی بدن از MEV به‌تدریج به MAV نزدیک می‌شوند و هفتهٔ %(week)s با نصف‌کردن حجم سبک‌تر اجرا می‌شود. پیشنهاد هفتهٔ سبک زودتر پس از افت عملکرد فقط با تأیید مربی اعمال می‌شود.") % {"week": cycle_weeks})
                    if cycle_weeks > 1
                    else str(_("چرخه یک‌هفته‌ای است؛ حجم از حداقل مؤثر هدف تعیین می‌شود و هفتهٔ سبک دوره‌ای اعمال نمی‌شود."))
                ),
            },
            "library_fingerprint": library_fingerprint,
            "human_review_required": bool(abnormality_ids) or not selected_equipment_ids or bool(readiness.get("low")) or bool(adherence.get("low")) or any(value["fatigue"] >= 75 for value in fatigue.values()) or bool(duration_warnings) or bool(substitution_count) or bool(priority_warnings) or bool(movement_budget_warnings) or bool(agonist_pair_warnings) or bool(review_warnings),
        }
        return {
            "days": days,
            "correctives": corrective_items,
            "warnings": list(dict.fromkeys(str(warning) for warning in (
                volume_warnings + profile_warnings + duration_warnings + priority_warnings + movement_budget_warnings + agonist_pair_warnings
            ))),
            "metadata": metadata,
        }

    @staticmethod
    def _set_count(value: Any) -> tuple[int, int]:
        """Return a safe weekly-volume estimate for an exact or ranged set count."""
        return parse_set_prescription(value) or (0, 0)

    @staticmethod
    def _format_set_range(minimum: int, maximum: int) -> str:
        return str(minimum) if minimum == maximum else f"{minimum}–{maximum}"

    @classmethod
    def _prescription_catalogs(cls, goal: str, method: str) -> dict[str, list[str]]:
        catalogs = {
            "sets": cls._ordered_catalog(
                cls._lookup_values(ExerciseSetType, "set_count", goal, method)
            ),
            "reps": cls._ordered_catalog(
                cls._lookup_values(ExerciseRepetitionType, "reps", goal, method)
            ),
            "rest": cls._ordered_catalog(
                cls._lookup_values(ExerciseRestType, "rest_time", goal, method)
            ),
        }
        if method in {
            ExerciseTrainingMethod.PYRAMID,
            ExerciseTrainingMethod.REVERSE_PYRAMID,
            ExerciseTrainingMethod.TWENTY_ONE_REPS,
            ExerciseTrainingMethod.LOW_TO_HIGH,
            ExerciseTrainingMethod.HIGH_TO_LOW,
        }:
            catalogs["reps"] = [
                value
                for value in catalogs["reps"]
                if cls._valid_repetition_sequence(value, method)
            ]
        if any(not values for values in catalogs.values()):
            method_label = dict(ExerciseTrainingMethod.choices).get(method, method)
            raise ValidationError(
                _("برای هدف «%(goal)s» و روش «%(method)s» باید ست، تکرار و استراحت در کتابخانه ثبت شود.")
                % {"goal": goal, "method": method_label}
            )
        return catalogs

    @classmethod
    def _is_cardio_goal(cls, goal: str) -> bool:
        normalized = " ".join(str(goal or "").casefold().replace("_", " ").split())
        return normalized in {alias.casefold() for alias in cls.GOAL_ALIASES["cardio"]}

    @classmethod
    def _generate_cardio(
        cls,
        *,
        sessions: int,
        goal: str,
        profile: AthleteTrainingProfile | None,
        equipment_ids: set[int],
        filter_by_equipment: bool,
        rng: random.Random,
        seed_value: str,
        readiness: Mapping[str, Any] | None = None,
        adherence: Mapping[str, Any] | None = None,
        training_goal: str | None = None,
        training_goal_source: str | None = None,
        age: int | None = None,
        experience_band: str | None = None,
    ) -> dict[str, Any]:
        readiness = readiness or {"score": None, "samples": 0, "low": False}
        adherence = adherence or {"available": False, "percent": None, "low": False}
        cardio_exercises = list(
            CardioExercise.objects.prefetch_related("required_equipment_types").all()
        )
        unclassified_equipment = 0
        if filter_by_equipment:
            eligible = []
            for exercise in cardio_exercises:
                required = {item.pk for item in exercise.required_equipment_types.all()}
                if required and required - equipment_ids:
                    continue
                if not required:
                    unclassified_equipment += 1
                eligible.append(exercise)
            cardio_exercises = eligible
        if not cardio_exercises:
            raise ValidationError(_("با تجهیزات ثبت‌شده حرکت هوازی سازگار پیدا نشد؛ کتابخانه یا تجهیزات ورزشکار را بررسی کنید."))

        try:
            session_count = max(1, min(7, int(sessions)))
        except (TypeError, ValueError):
            session_count = 1

        days = []
        unused = list(cardio_exercises)
        rng.shuffle(unused)
        for day_number in range(1, session_count + 1):
            if not unused:
                unused = list(cardio_exercises)
                rng.shuffle(unused)
            cardio_exercise = unused.pop()
            is_interval = cardio_exercise.performance_type == "interval"
            intervals = 6 if is_interval else None
            work_seconds = 60 if is_interval else None
            recovery_seconds = 90 if is_interval else None
            duration_seconds = intervals * (work_seconds + recovery_seconds) if is_interval else 1200
            if profile and profile.session_duration_minutes:
                maximum_duration = max(300, profile.session_duration_minutes * 60 - 5 * 60)
                if is_interval:
                    intervals = max(1, min(intervals, maximum_duration // (work_seconds + recovery_seconds)))
                    duration_seconds = intervals * (work_seconds + recovery_seconds)
                else:
                    duration_seconds = min(duration_seconds, maximum_duration)
            if readiness.get("low"):
                duration_seconds = max(300, int(duration_seconds * 0.9))
                if is_interval:
                    intervals = max(1, duration_seconds // (work_seconds + recovery_seconds))
                    duration_seconds = intervals * (work_seconds + recovery_seconds)
            estimated_minutes = max(1, (duration_seconds + 5 * 60 + 59) // 60)
            days.append(
                {
                    "name": f"روز {day_number}",
                    "notes": f"نسخهٔ عمومی برای بازبینی مربی؛ مدت برآوردی با گرم‌کردن: {estimated_minutes} دقیقه.",
                    "estimated_duration_minutes": estimated_minutes,
                    "items": [
                        {
                            "exercise": cardio_exercise.pk,
                            "exercise_type": "cardio",
                            "exercise_name": cardio_exercise.name,
                            "body_part_filter": "cardio",
                            "goal": goal,
                            "superset_exercise": "",
                            "third_exercise": "",
                            "sets": "1",
                            "reps": "",
                            "rest": "",
                            "superset_sets": "",
                            "superset_reps": "",
                            "superset_rest": "",
                            "third_sets": "",
                            "third_reps": "",
                            "third_rest": "",
                            "note": str(cardio_exercise.get_performance_type_display()),
                            "training_method": ExerciseTrainingMethod.NORMAL,
                            "cardio_duration_seconds": duration_seconds,
                            "cardio_interval_count": intervals,
                            "cardio_work_seconds": work_seconds,
                            "cardio_recovery_seconds": recovery_seconds,
                            "target_rpe": 6 if is_interval else 5,
                            "selection_reason": (
                                _("نوع اجرای حرکت با نسخهٔ هوازی %(type)s هماهنگ است.")
                                % {"type": cardio_exercise.get_performance_type_display()}
                            ),
                            "selection_score": 85 if equipment_ids else 75,
                        }
                    ],
                }
            )
        valid_days = [day for day in (profile.preferred_days or []) if day in WorkoutProgramDay.Weekday.values] if profile else []
        weekday_labels = dict(WorkoutProgramDay.Weekday.choices)
        for index, day in enumerate(days):
            if index < len(valid_days):
                day["scheduled_weekday"] = valid_days[index]
                day["schedule_label"] = str(weekday_labels[valid_days[index]])
        warnings = []
        if not profile or not equipment_ids:
            warnings.append(_("اطلاعات پروفایل یا تجهیزات کامل نیست؛ پیشنهاد هوازی را مربی بازبینی کند."))
        if unclassified_equipment:
            warnings.append(_("تجهیزات %(count)s حرکت هوازی در کتابخانه مشخص نشده است.") % {"count": unclassified_equipment})
        if readiness.get("low"):
            warnings.append(_("آمادگی و خواب هفتهٔ اخیر پایین است؛ مدت هوازی ۱۰٪ کم شد و مربی باید آن را بازبینی کند."))
        if adherence.get("low"):
            if adherence.get("override_confirmed"):
                warnings.append(_("پایبندی ۳۰روزه %(percent)s٪ است؛ با تأیید مربی یا ادمین، هر %(effective)s جلسهٔ درخواستی هوازی تولید شد. بازبینی برنامه لازم است.") % {
                    "percent": adherence.get("percent"),
                    "effective": adherence.get("effective_sessions", sessions),
                })
            else:
                warnings.append(_("پایبندی ۳۰روزه %(percent)s٪ است و تعداد جلسه‌های هوازی برای اجراپذیری به %(effective)s کاهش یافت.") % {
                    "percent": adherence.get("percent"),
                    "effective": adherence.get("effective_sessions", sessions),
                })
        cardio_library_payload = [
            (
                item.pk,
                item.name,
                item.name_en,
                item.performance_type,
                tuple(sorted(required.pk for required in item.required_equipment_types.all())),
            )
            for item in CardioExercise.objects.prefetch_related("required_equipment_types").order_by("pk")
        ]
        cardio_library_fingerprint = hashlib.sha256(
            json.dumps(cardio_library_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return {
            "days": days,
            "correctives": [],
            "warnings": warnings,
            "metadata": {
                "algorithm_version": cls.ALGORITHM_VERSION,
                "age": age,
                "age_group": "general" if age is None else "youth" if age < 18 else "older_adult" if age >= 65 else "adult",
                "age_rule_experience_band": experience_band,
                "age_rule_versions": ["default"],
                "age_rules_applied": [],
                "age_rule_selection_reason": str(_("نسخهٔ هوازی با توجه به آمادگی و مدت جلسه تنظیم شد؛ قواعد ست و تکرار قدرتی به آن اعمال نمی‌شوند.")),
                "review_warnings": [],
                "seed": seed_value,
                "athlete_id": profile.user_id if profile else None,
                "profile_updated_at": profile.updated_at.isoformat() if profile else None,
                "profile_goal": profile.primary_goal if profile else None,
                "program_goal": goal,
                "selected_training_goal": training_goal,
                "training_goal_source": training_goal_source or ("admin" if training_goal else "program_goal"),
                "session_duration_minutes": profile.session_duration_minutes if profile else None,
                "readiness": readiness,
                "adherence": adherence,
                "preferred_days": valid_days,
                "equipment_ids": sorted(equipment_ids),
                "eligible_exercise_count": len(cardio_exercises),
                "library_fingerprint": cardio_library_fingerprint,
                "human_review_required": (
                    not bool(profile and equipment_ids)
                    or bool(readiness.get("low"))
                    or bool(adherence.get("low"))
                ),
            },
        }

    @classmethod
    def _valid_repetition_sequence(cls, value: str, method: str) -> bool:
        return is_valid_repetition_prescription(value, method)

    @staticmethod
    def _pick_varied_exercise(
        *,
        preferred_pool: Sequence[Exercise],
        pool: Sequence[Exercise],
        exposure_counts: Mapping[int, int],
        session_used_ids: set[int],
        cursor: int,
        seed_offset: int,
        fatigue_scores: Mapping[int, float] | None = None,
        favorite_ids: set[int] | None = None,
        avoided_ids: set[int] | None = None,
        suitable_ids: set[int] | None = None,
        importance_scores: Mapping[int, int] | None = None,
    ) -> Exercise | None:
        """Prefer recovered, favored, and less-used exercises without duplicates."""
        fatigue_scores = fatigue_scores or {}
        favorite_ids = favorite_ids or set()
        avoided_ids = avoided_ids or set()
        suitable_ids = suitable_ids or set()
        importance_scores = importance_scores or {}

        def rank(items):
            available = [item for item in items if item.pk not in session_used_ids]
            if not available:
                return None
            def score(item):
                return (
                    -importance_scores.get(item.pk, int(item.importance_factor or 3)),
                    0 if item.pk in suitable_ids else 1,
                    exposure_counts.get(item.pk, 0),
                    fatigue_scores.get(item.primary_muscle_id, 0.0),
                    1 if item.pk in avoided_ids else 0,
                    0 if item.pk in favorite_ids else 1,
                )

            best = min(score(item) for item in available)
            preferred = [item for item in available if score(item) == best]
            return preferred[(cursor + seed_offset) % len(preferred)]

        return rank(preferred_pool) or rank(pool)

    @staticmethod
    def _ordered_catalog(values: Sequence[str]) -> list[str]:
        """Keep unique catalog values in priority order for repeatable variation."""
        return list(dict.fromkeys(value for value in values if value))

    @classmethod
    def _prescription_for_index(
        cls,
        catalogs: Mapping[str, Sequence[str]],
        index: int,
        previous: Mapping[str, str] | None = None,
        method: str = ExerciseTrainingMethod.NORMAL,
        time_based: bool = False,
        max_sets: int | None = None,
    ) -> dict[str, str]:
        """Choose a goal-specific prescription with set-matched rep sequences.

        ``max_sets`` caps the set choice for bodies with many weekly exposures:
        catalog values within the cap are preferred and otherwise the smallest
        available catalog value is used, so the per-movement volume tracks the
        weekly recovery budget instead of the default catalog order.
        """
        previous = previous or {}
        prescription = {}

        set_values = list(catalogs.get("sets", []))
        if max_sets is not None and set_values:
            sized = [(value, cls._set_count(value)) for value in set_values]
            sized = [
                (value, (low, high))
                for value, (low, high) in sized
                if low > 0 and high >= low
            ]
            within_cap = [value for value, (_low, high) in sized if high <= max_sets]
            if within_cap:
                set_values = within_cap
            elif sized:
                smallest_high = min(high for _value, (_low, high) in sized)
                set_values = [value for value, (_low, high) in sized if high == smallest_high]
        repetition_values = list(catalogs.get("reps", []))
        if time_based:
            # Pressure types that include زمان get second-based repetitions.
            seconds_values = [
                value for value in repetition_values
                if "ثانیه" in str(value or "")
            ]
            if seconds_values:
                repetition_values = seconds_values
        else:
            repetition_values = [
                value for value in repetition_values
                if "ثانیه" not in str(value or "")
            ]
        if set_values and repetition_values:
            compatible_sets = [
                (set_value, cls._repetitions_compatible_with_sets(repetition_values, set_value, method))
                for set_value in set_values
            ]
            compatible_sets = [entry for entry in compatible_sets if entry[1]]
            if not compatible_sets:
                method_label = dict(ExerciseTrainingMethod.choices).get(method, method)
                raise ValidationError(
                    _(
                        "برای روش «%(method)s» در کتابخانه، نسخهٔ تکراری هم‌اندازه با تعداد ست‌های موجود ثبت نشده است."
                    ) % {"method": method_label}
                )

            set_index = index % len(compatible_sets)
            if (
                compatible_sets[set_index][0] == previous.get("sets")
                and len(compatible_sets) > 1
            ):
                set_index = (set_index + 1) % len(compatible_sets)
            selected_set, compatible_repetitions = compatible_sets[set_index]

            repetition_index = index % len(compatible_repetitions)
            if (
                compatible_repetitions[repetition_index] == previous.get("reps")
                and len(compatible_repetitions) > 1
            ):
                repetition_index = (repetition_index + 1) % len(compatible_repetitions)
            prescription["sets"] = selected_set
            prescription["reps"] = compatible_repetitions[repetition_index]

        for field, values in catalogs.items():
            if field in {"sets", "reps"} or not values:
                continue
            selected = values[index % len(values)]
            if selected == previous.get(field) and len(values) > 1:
                selected = values[(index + 1) % len(values)]
            prescription[field] = selected
        return prescription

    @classmethod
    def _repetitions_compatible_with_sets(
        cls,
        repetition_values: Sequence[str],
        set_value: str,
        method: str,
    ) -> list[str]:
        """Match sequence-based prescriptions to the number of selected sets."""
        if method not in cls.SET_MATCHED_REPETITION_METHODS:
            return list(repetition_values)

        minimum_sets, maximum_sets = cls._set_count(set_value)
        if minimum_sets < 1:
            # Preserve older, custom lookup labels that are not numeric counts.
            return list(repetition_values)

        return [
            value
            for value in repetition_values
            if minimum_sets
            <= len(re.findall(r"\d+", normalize_digits(value)))
            <= maximum_sets
        ]

    @classmethod
    def _order_session_items(
        cls,
        items: Sequence[dict[str, Any]],
        exercise_by_id: Mapping[int, Exercise],
        *,
        agonist_pairs: Sequence[dict[str, Any]] = (),
        priority_body_part_id: int | None = None,
        body_part_map: Mapping[int, ExerciseBodyPart] | None = None,
    ) -> list[dict[str, Any]]:
        """Preserve target order and keep antagonist pair members adjacent."""
        body_part_order = {}
        indexed_items = []
        has_target_order = any("_target_order" in item for item in items)

        pair_groups = []
        for pair in agonist_pairs:
            if not isinstance(pair, dict) or not pair.get("id"):
                continue
            try:
                first_ids = {int(value) for value in pair.get("first_body_parts", [])}
                second_ids = {int(value) for value in pair.get("second_body_parts", [])}
            except (TypeError, ValueError):
                continue
            if first_ids or second_ids:
                pair_groups.append({"id": str(pair["id"]), "first": first_ids, "second": second_ids})

        priority_root_id = int(priority_body_part_id) if priority_body_part_id else None
        if priority_root_id and pair_groups:
            body_part_map = body_part_map or {}

            def includes_priority(pair):
                for body_part_id in pair["first"] | pair["second"]:
                    body_part = body_part_map.get(body_part_id)
                    if (
                        body_part_id == priority_root_id
                        or (body_part and body_part.parent_id == priority_root_id)
                    ):
                        return True
                return False

            priority_index = next(
                (
                    index for index, pair in enumerate(pair_groups)
                    if includes_priority(pair)
                ),
                None,
            )
            if priority_index not in (None, 0):
                pair_groups.insert(0, pair_groups.pop(priority_index))

        pair_side_counts = defaultdict(int)
        for item_index, item in enumerate(items):
            exercise = exercise_by_id[item["exercise"]]
            body_part_order.setdefault(exercise.body_part_id, item_index)
            exercise_root_id = exercise.body_part.parent_id or exercise.body_part_id
            pair_id = None
            pair_side = None
            pair_round = 0
            for pair in pair_groups:
                if exercise.body_part_id in pair["first"] or exercise_root_id in pair["first"]:
                    pair_id, pair_side = pair["id"], "agonist"
                    break
                if exercise.body_part_id in pair["second"] or exercise_root_id in pair["second"]:
                    pair_id, pair_side = pair["id"], "antagonist"
                    break
            if pair_id:
                pair_round = pair_side_counts[(pair_id, pair_side)]
                pair_side_counts[(pair_id, pair_side)] += 1
                item["agonist_pair_id"] = pair_id
                item["agonist_pair_side"] = pair_side
                item["_pair_round"] = pair_round
            indexed_items.append((item_index, item, exercise))

        if pair_groups:
            pair_rank = {pair["id"]: index for index, pair in enumerate(pair_groups)}
            indexed_items.sort(
                key=lambda entry: (
                    (pair_rank[entry[1]["agonist_pair_id"]],
                     int(entry[1].get("_pair_round", 0)),
                     0 if entry[1]["agonist_pair_side"] == "agonist" else 1)
                    if entry[1].get("agonist_pair_id")
                    else (len(pair_rank), 0, 0),
                    entry[1].get("_target_order", entry[0]) if has_target_order else 0,
                    0 if cls._is_power_exercise(entry[2]) else 1,
                    0 if cls._is_compound_exercise(entry[2]) else 1,
                    body_part_order[entry[2].body_part_id],
                    entry[0],
                )
            )
        else:
            indexed_items.sort(
                key=lambda entry: (
                    entry[1].get("_target_order", entry[0]) if has_target_order else 0,
                    0 if cls._is_power_exercise(entry[2]) else 1,
                    0 if cls._is_compound_exercise(entry[2]) else 1,
                    body_part_order[entry[2].body_part_id],
                    entry[0],
                )
            )
        ordered_items = [item for _item_index, item, _exercise in indexed_items]
        for item in ordered_items:
            item.pop("_target_order", None)
            item.pop("_pair_round", None)
        return ordered_items

    @staticmethod
    def _agonist_pair_coverage(
        items: Sequence[dict[str, Any]],
        pair_groups: Sequence[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        movement_counts = defaultdict(int)
        for item in items:
            pair_id = item.get("agonist_pair_id")
            side = item.get("agonist_pair_side")
            if pair_id and side:
                movement_counts[(pair_id, side)] += (
                    1 + bool(item.get("superset_exercise")) + bool(item.get("third_exercise"))
                )
        return [
            {
                "id": str(pair.get("id") or ""),
                "agonist_movements": movement_counts[(str(pair.get("id") or ""), "agonist")],
                "antagonist_movements": movement_counts[(str(pair.get("id") or ""), "antagonist")],
                "complete": bool(
                    movement_counts[(str(pair.get("id") or ""), "agonist")]
                    and movement_counts[(str(pair.get("id") or ""), "antagonist")]
                ),
                "catalog_missing_sides": list(pair.get("catalog_missing_sides", [])),
            }
            for pair in pair_groups
            if isinstance(pair, dict) and pair.get("id")
        ]

    @classmethod
    def _is_power_exercise(cls, exercise: Exercise) -> bool:
        """Return whether an exercise has the catalogued explosive-power type."""
        return cls._label_contains(exercise.power_type, cls.POWER_TYPE_ALIASES)

    @classmethod
    def _is_compound_exercise(cls, exercise: Exercise) -> bool:
        """Return whether an exercise targets multiple joints."""
        return cls._label_contains(exercise.joint_type, cls.COMPOUND_JOINT_ALIASES)

    @classmethod
    def _label_contains(cls, value: Any, aliases: Sequence[str]) -> bool:
        text = cls._normalized_label(value)
        return any(cls._normalized_label(alias) in text for alias in aliases)

    @staticmethod
    def _normalized_label(value: Any) -> str:
        if value is None:
            return ""
        if hasattr(value, "name") or hasattr(value, "name_en"):
            parts = (getattr(value, "name", ""), getattr(value, "name_en", ""))
            value = " ".join(str(part) for part in parts if part)
        return (
            str(value)
            .casefold()
            .replace("ي", "ی")
            .replace("ى", "ی")
            .replace("ك", "ک")
            .replace("\u200c", "")
            .replace("-", "")
            .replace(" ", "")
        )

    @classmethod
    def _allowed_difficulty_level_ids(cls, difficulty: ExerciseDifficultyLevel | int) -> list[int]:
        """Return the selected level and all easier levels.

        The lookup table is user-editable and historically contains both Persian
        and English labels, so the rule is intentionally based on normalized
        labels rather than hard-coded database primary keys.
        """

        difficulty_id = getattr(difficulty, "pk", difficulty)
        selected_level = (
            difficulty
            if isinstance(difficulty, ExerciseDifficultyLevel)
            else ExerciseDifficultyLevel.objects.filter(pk=difficulty_id).first()
        )
        selected_rank = cls._difficulty_rank(selected_level)
        if selected_rank is None:
            return [difficulty_id]
        return [
            level.pk
            for level in ExerciseDifficultyLevel.objects.all()
            if (level_rank := cls._difficulty_rank(level)) is not None
            and level_rank <= selected_rank
        ] or [difficulty_id]

    @classmethod
    def _difficulty_rank(cls, difficulty_level: ExerciseDifficultyLevel | None) -> int | None:
        """Map a catalog difficulty label to its ordered 0-4 rank."""
        if not difficulty_level:
            return None
        text = " ".join(
            value
            for value in (
                getattr(difficulty_level, "name", ""),
                getattr(difficulty_level, "name_en", ""),
            )
            if value
        ).casefold()
        text = text.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
        if 0 <= getattr(difficulty_level, "sort_order", -1) <= 4:
            return int(difficulty_level.sort_order)
        for rank in range(4, -1, -1):
            if any(alias.casefold() in text for alias in cls.DIFFICULTY_ALIASES[rank]):
                return rank
        return None

    @classmethod
    def _experience_band_for_rank(cls, rank: int | None) -> str | None:
        """Map each catalog difficulty rank to its matching volume band."""
        if rank is None:
            return None
        return {
            0: MuscleVolumeLandmark.ExperienceBand.BEGINNER,
            1: MuscleVolumeLandmark.ExperienceBand.NOVICE,
            2: MuscleVolumeLandmark.ExperienceBand.INTERMEDIATE,
            3: MuscleVolumeLandmark.ExperienceBand.EXPERIENCED,
            4: MuscleVolumeLandmark.ExperienceBand.VERY_ADVANCED,
        }.get(rank)

    @staticmethod
    def _profile_experience_band(profile: AthleteTrainingProfile | None) -> str:
        """Resolve the athlete's volume band from exact months when available."""
        months = profile.experience_months if profile else None
        if months is None and profile and profile.experience_years is not None:
            months = profile.experience_years * 12
        if months is None:
            return MuscleVolumeLandmark.ExperienceBand.UNSPECIFIED
        if months < 5:
            return MuscleVolumeLandmark.ExperienceBand.BEGINNER
        if months < 24:
            return MuscleVolumeLandmark.ExperienceBand.NOVICE
        if months < 48:
            return MuscleVolumeLandmark.ExperienceBand.INTERMEDIATE
        if months < 72:
            return MuscleVolumeLandmark.ExperienceBand.EXPERIENCED
        return MuscleVolumeLandmark.ExperienceBand.VERY_ADVANCED

    @staticmethod
    def _primary_muscles(
        ids: Sequence[int],
    ) -> QuerySet[Muscle]:
        """Load selected primary muscles that have eligible catalog exercises."""
        return Muscle.objects.filter(pk__in=ids, primary_exercises__isnull=False)

    @classmethod
    def _selected_muscle_ids(
        cls,
        muscle_counts: Mapping[Any, Any] | Sequence[Any] | None,
        session_muscle_targets: Sequence[dict[str, Any]] | None,
    ) -> list[int]:
        """Normalize row-based muscle targets to primary keys."""
        selected_ids = []

        def add(value):
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                return
            if parsed > 0 and parsed not in selected_ids:
                selected_ids.append(parsed)

        if isinstance(muscle_counts, dict):
            for muscle_id in muscle_counts:
                add(muscle_id)
        elif isinstance(muscle_counts, (list, tuple)):
            for muscle_id in muscle_counts:
                add(muscle_id)

        if isinstance(session_muscle_targets, list):
            for session_target in session_muscle_targets:
                if not isinstance(session_target, dict):
                    continue
                target_entries = cls._session_target_entries(session_target)
                if target_entries is not None:
                    for muscle_id, _count in target_entries:
                        add(muscle_id)
                    continue
                muscles = session_target.get("muscles")
                if muscles is None:
                    muscles = (session_target.get("counts") or {}).keys()
                for muscle_id in muscles or []:
                    add(muscle_id)

        return selected_ids

    @staticmethod
    def _selected_pattern_ids(
        session_muscle_targets: Sequence[dict[str, Any]] | None,
    ) -> list[int]:
        selected_ids = []
        for session in session_muscle_targets or []:
            if not isinstance(session, dict):
                continue
            for entry in session.get("patterns", []):
                if not isinstance(entry, dict):
                    continue
                try:
                    pattern_id = int(entry.get("movement_pattern", entry.get("id", 0)))
                except (TypeError, ValueError):
                    continue
                if pattern_id > 0 and pattern_id not in selected_ids:
                    selected_ids.append(pattern_id)
        return selected_ids

    @staticmethod
    def _session_body_part_target_entries(
        session_target: dict[str, Any],
    ) -> list[tuple[int, int, str]]:
        entries = session_target.get("body_parts", []) if isinstance(session_target, dict) else []
        if not isinstance(entries, list):
            return []
        normalized = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                body_part_id = int(entry.get("body_part", entry.get("body_part_id", 0)))
                count = max(0, min(20, int(entry.get("count", entry.get("movement_count", 0)))))
            except (TypeError, ValueError):
                continue
            if body_part_id > 0:
                mode = "auto" if entry.get("mode") == "auto" else "manual"
                normalized.append((body_part_id, count, mode))
        return normalized

    @classmethod
    def _selected_body_part_ids(
        cls,
        session_muscle_targets: Sequence[dict[str, Any]] | None,
    ) -> list[int]:
        selected_ids = []
        for session in session_muscle_targets or []:
            if not isinstance(session, dict):
                continue
            for body_part_id, _count, _mode in cls._session_body_part_target_entries(session):
                if body_part_id not in selected_ids:
                    selected_ids.append(body_part_id)
        return selected_ids

    @classmethod
    def _session_plans(
        cls,
        *,
        sessions: int,
        selected_ids: Sequence[int],
        muscle_counts: Mapping[Any, Any] | Sequence[Any] | None,
        session_muscle_targets: Sequence[dict[str, Any]] | None,
        muscle_map: Mapping[int, Any],
        pattern_type_map: Mapping[int, Any],
        body_part_map: Mapping[int, ExerciseBodyPart],
        automatic_body_part_counts: Mapping[tuple[int, int], int] | None = None,
    ) -> list[dict[str, Any]]:
        """Build an ordered movement/count plan for each training session."""
        session_count = max(1, int(sessions))
        fallback_counts = (
            muscle_counts
            if isinstance(muscle_counts, dict)
            else {}
        )
        automatic_body_part_counts = automatic_body_part_counts or {}
        plans = []
        for index in range(session_count):
            target = (
                session_muscle_targets[index]
                if isinstance(session_muscle_targets, list)
                and index < len(session_muscle_targets)
                and isinstance(session_muscle_targets[index], dict)
                else None
            )
            if target is None:
                muscles = list(selected_ids)
                counts = fallback_counts
            else:
                target_entries = cls._session_target_entries(target)
                if target_entries is not None:
                    muscles = [muscle_id for muscle_id, _count in target_entries]
                    counts = {
                        str(muscle_id): count
                        for muscle_id, count in target_entries
                    }
                else:
                    muscles = target.get("muscles")
                    counts = target.get("counts") or {}
                    if muscles is None:
                        muscles = list(counts.keys())
            muscle_plan = []
            for muscle_id in cls._ordered_muscle_ids(muscles, muscle_map):
                count = counts.get(
                    str(muscle_id),
                    counts.get(muscle_id, 1),
                ) if isinstance(counts, dict) else 1
                try:
                    count = max(0, min(20, int(count or 0)))
                except (TypeError, ValueError):
                    count = 1
                if count:
                    muscle_plan.append((muscle_id, count))

            pattern_plan = []
            if isinstance(target, dict):
                for pattern_id, count, mode in cls._pattern_target_entries(target):
                    try:
                        pattern_id = int(pattern_id)
                        count = max(0, min(20, int(count or 0)))
                    except (TypeError, ValueError):
                        continue
                    if pattern_id in pattern_type_map and count:
                        pattern_plan.append((pattern_id, count, mode))

            body_part_plan = []
            for body_part_id, count, mode in cls._session_body_part_target_entries(target or {}):
                if body_part_id not in body_part_map:
                    continue
                if mode == "auto":
                    count = automatic_body_part_counts.get((index, body_part_id), count)
                if count:
                    body_part_plan.append((body_part_id, count, mode))

            plans.append(
                {
                    "name": str(target.get("name") or "") if isinstance(target, dict) else "",
                    "muscles": muscle_plan,
                    "patterns": pattern_plan,
                    "body_parts": body_part_plan,
                    "agonist_pairs": list(target.get("agonist_pairs", [])) if isinstance(target, dict) and isinstance(target.get("agonist_pairs"), list) else [],
                    "omitted_agonist_pairs": list(target.get("omitted_agonist_pairs", [])) if isinstance(target, dict) and isinstance(target.get("omitted_agonist_pairs"), list) else [],
                    "agonist_pair_rotation": target.get("agonist_pair_rotation") if isinstance(target, dict) else None,
                    "agonist_catalog_shortages": list(target.get("agonist_catalog_shortages", [])) if isinstance(target, dict) and isinstance(target.get("agonist_catalog_shortages"), list) else [],
                }
            )
        return plans

    @staticmethod
    def _session_target_entries(
        session_target: dict[str, Any],
    ) -> list[tuple[Any, Any]] | None:
        """Return row-based session targets as ``(muscle_id, count)`` pairs.

        The editor stores each session as separate target rows. The older
        ``muscles``/``counts`` shape remains supported for saved payloads
        and callers that use the service directly.
        """

        if not isinstance(session_target, dict) or "targets" not in session_target:
            return None
        entries = session_target.get("targets")
        if not isinstance(entries, list):
            return []
        normalized: list[tuple[Any, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            muscle_id = entry.get("muscle")
            count = entry.get(
                "count",
                entry.get("movement_count", entry.get("movements", 0)),
            )
            normalized.append((muscle_id, count))
        return normalized

    @staticmethod
    def _pattern_target_entries(
        session_target: dict[str, Any],
    ) -> list[tuple[Any, Any, str]]:
        entries = session_target.get("patterns", [])
        if not isinstance(entries, list):
            return []
        normalized = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            pattern_id = entry.get("movement_pattern", entry.get("id"))
            normalized.append((pattern_id, entry.get("count", 0), "auto" if entry.get("mode") == "auto" else "manual"))
        return normalized

    @classmethod
    def _ordered_muscle_ids(
        cls,
        ids: Sequence[Any] | None,
        muscle_map: Mapping[int, Any],
    ) -> list[int]:
        """Preserve requested order while placing core and lower-back work last."""
        ordered = []
        for value in ids or []:
            try:
                muscle_id = int(value)
            except (TypeError, ValueError):
                continue
            if muscle_id in muscle_map and muscle_id not in ordered:
                ordered.append(muscle_id)
        return sorted(
            ordered,
            key=lambda muscle_id: (
                cls._is_core_or_lower_back_movement_type(muscle_map[muscle_id]),
                ordered.index(muscle_id),
            ),
        )

    @staticmethod
    def _is_abdominal_movement_type(movement_type: Any) -> bool:
        """Return whether a movement section represents abdominal work."""
        text = " ".join(
            value
            for value in (
                getattr(movement_type, "name", ""),
                getattr(movement_type, "name_en", ""),
            )
            if value
        ).casefold()
        return any(
            token in text
            for token in ("شکم", "abdomen", "abdominal", "abs")
        )

    @classmethod
    def _is_core_or_lower_back_movement_type(cls, movement_type: Any) -> bool:
        """Return whether a section is abdominal or targets the lower back."""
        if cls._is_abdominal_movement_type(movement_type):
            return True
        text = cls._normalized_label(" ".join(
            value
            for value in (
                getattr(movement_type, "name", ""),
                getattr(movement_type, "name_en", ""),
            )
            if value
        ))
        return any(
            cls._normalized_label(token) in text
            for token in (
                "lower back",
                "low back",
                "lumbar",
                "core",
                "central",
                "بخش پایینی پشت",
                "کمر",
                "مرکزی بدن",
                "فیله",
                "راست کننده ستون فقرات",
                "erector spinae",
            )
        )

    @staticmethod
    def _auto_excluded_body_part_ids() -> set[int]:
        """Body parts never picked automatically (neck stays coach-only)."""
        return set(
            ExerciseBodyPart.objects.filter(
                Q(name__icontains="گردن", parent__name__icontains="پشت")
                | Q(name_en__icontains="neck", parent__name_en__icontains="upper back")
            ).values_list("pk", flat=True)
        )

    @staticmethod
    def _is_lumbar_body_part(body_part: Any) -> bool:
        """Return whether a body part is the lumbar (کمر) leaf of the lower back."""
        name = str(getattr(body_part, "name", "") or "")
        name_en = str(getattr(body_part, "name_en", "") or "").casefold()
        parent = getattr(body_part, "parent", None)
        parent_name = str(getattr(parent, "name", "") or "")
        parent_name_en = str(getattr(parent, "name_en", "") or "").casefold()
        return (
            "کمر" in name or name_en == "lumbar"
        ) and (
            "بخش پایینی پشت" in parent_name or parent_name_en == "lower back"
        )

    @staticmethod
    def _movement_is_time_based(exercise: Any) -> bool:
        """Second-based prescriptions for pressure types that include زمان."""
        return ExercisePressureService.includes_time(exercise)

    @staticmethod
    def _seconds_repetition_values(catalogs: Mapping[str, Sequence[str]]) -> list[str]:
        return [
            value
            for value in catalogs.get("reps", [])
            if "ثانیه" in str(value or "")
        ]

    @staticmethod
    def _repetition_bounds(value: Any) -> tuple[int, int] | None:
        """Parse reps per set, counting multi-part prescriptions as one set total."""
        text = normalize_digits(str(value or "")).casefold().strip()
        if not text or any(token in text for token in ("ثانیه", "دقیقه", "second", "minute", " sec", " min")):
            return None
        numbers = [int(number) for number in re.findall(r"\d+", text)]
        if not numbers:
            return None
        if re.search(r"[+<>.]", text):
            total = sum(numbers)
            return total, total
        if len(numbers) == 1:
            return numbers[0], numbers[0]
        if re.search(r"(?:-|–|—|تا|\bto\b)", text):
            return min(numbers), max(numbers)
        return None

    @classmethod
    def _name_key(cls, value: Any) -> str:
        normalized = ExercisePressureService.normalize_name(value)
        return re.sub(r"[^\w]", "", normalized, flags=re.UNICODE)

    @classmethod
    def _movement_rep_cap_ids(cls, exercises: Iterable[Exercise]) -> set[int]:
        """Resolve the built-in aliases, editable aliases, and manual feature tags."""
        exercises = list(exercises)
        tagged_features = list(
            ExerciseMovementFeature.objects.filter(is_active=True, enforces_repetition_cap=True)
        )
        feature_terms = [
            cls._name_key(term)
            for feature in tagged_features
            for term in (feature.match_terms or [])
            if str(term or "").strip()
        ]
        active_feature_ids = {feature.pk for feature in tagged_features}
        capped = set()
        for exercise in exercises:
            name = f"{exercise.name} {exercise.name_en}"
            name_key = cls._name_key(name)
            try:
                assigned = {
                    feature.pk
                    for feature in exercise.movement_features.all()
                    if feature.is_active and feature.enforces_repetition_cap
                }
            except (AttributeError, ValueError):
                assigned = set()
            if (
                assigned
                or ExercisePressureService.is_unilateral_name(name)
                or any(term and term in name_key for term in feature_terms)
            ):
                capped.add(exercise.pk)
        return capped

    @classmethod
    def _age_rule_for(
        cls,
        *,
        age: int,
        goal: str,
        method: str,
        experience_band: str,
        readiness_low: bool,
    ) -> AgeTrainingRule | None:
        readiness_query = Q(readiness_band=AgeTrainingRule.ReadinessBand.ANY)
        if readiness_low:
            readiness_query |= Q(readiness_band=AgeTrainingRule.ReadinessBand.LOW)
        candidates = AgeTrainingRule.objects.filter(is_active=True).filter(
            Q(age_min__isnull=True) | Q(age_min__lte=age),
            Q(age_max__isnull=True) | Q(age_max__gte=age),
        ).filter(
            Q(goal="") | Q(goal=canonical_goal_key(goal)),
            Q(method="") | Q(method=method),
            Q(experience_band=AgeTrainingRule.ExperienceBand.ANY) | Q(experience_band=experience_band),
            readiness_query,
        )

        def specificity(rule):
            age_width = (
                (rule.age_max - rule.age_min)
                if rule.age_min is not None and rule.age_max is not None
                else 10_000
            )
            return (
                bool(rule.goal),
                bool(rule.method),
                rule.readiness_band != AgeTrainingRule.ReadinessBand.ANY,
                rule.experience_band != AgeTrainingRule.ExperienceBand.ANY,
                rule.age_min is not None or rule.age_max is not None,
                -age_width,
                -rule.pk,
            )

        return max(candidates, key=specificity, default=None)

    @classmethod
    def _somatotype_rule_for(
        cls,
        *,
        somatotype: str,
        goal: str,
        method: str,
        experience_band: str,
    ) -> SomatotypeTrainingRule | None:
        candidates = SomatotypeTrainingRule.objects.filter(
            is_active=True,
            somatotype=somatotype,
        ).filter(
            Q(goal="") | Q(goal=canonical_goal_key(goal)),
            Q(method="") | Q(method=method),
            Q(experience_band=AgeTrainingRule.ExperienceBand.ANY)
            | Q(experience_band=experience_band),
        )

        def specificity(rule):
            return (
                bool(rule.goal),
                bool(rule.method),
                rule.experience_band != AgeTrainingRule.ExperienceBand.ANY,
                -rule.pk,
            )

        return max(candidates, key=specificity, default=None)

    @classmethod
    def somatotype_context(
        cls,
        *,
        athlete: Any,
        goal: str,
        experience_band: str,
    ) -> dict[str, Any]:
        detection = dominant_somatotype(latest_somatotype_assessment(athlete))
        session_rule = None
        if detection.get("complete") and detection.get("dominant") in {
            "endomorphy",
            "mesomorphy",
            "ectomorphy",
        }:
            session_rule = cls._somatotype_rule_for(
                somatotype=detection["dominant"],
                goal=goal,
                method="",
                experience_band=experience_band,
            )
        return {"detection": detection, "session_rule": session_rule}

    @classmethod
    def _downgrade_advanced_method(cls, item: dict[str, Any], *, method: str) -> None:
        advanced = {
            ExerciseTrainingMethod.TWENTY_ONE_REPS,
            ExerciseTrainingMethod.DROP_SET,
            ExerciseTrainingMethod.TRISET,
            ExerciseTrainingMethod.SUPER_SET,
            ExerciseTrainingMethod.GVT,
            ExerciseTrainingMethod.FST_7,
            ExerciseTrainingMethod.EXPRESS_CIRCUITS,
            ExerciseTrainingMethod.SUPER_SLOW,
            ExerciseTrainingMethod.NEGATIVE,
            ExerciseTrainingMethod.REST_PAUSE,
        }
        if method not in advanced:
            return
        old_note = cls.METHOD_NOTES.get(method, "")
        if old_note:
            item["note"] = str(item.get("note") or "").replace(old_note, "").strip(" —–-")
        item["training_method"] = ExerciseTrainingMethod.NORMAL
        if method in {
            ExerciseTrainingMethod.SUPER_SET,
            ExerciseTrainingMethod.TRISET,
            ExerciseTrainingMethod.EXPRESS_CIRCUITS,
        }:
            for key in (
                "superset_exercise",
                "superset_exercise_name",
                "superset_sets",
                "superset_reps",
                "superset_rest",
                "third_exercise",
                "third_exercise_name",
                "third_sets",
                "third_reps",
                "third_rest",
            ):
                item.pop(key, None)
        reason = str(_("تیپ بدنی اجازهٔ تکنیک پیشرفته در این مرحله را نمی‌دهد؛ روش معمولی جایگزین شد."))
        item["selection_reason"] = " ".join(
            filter(None, (str(item.get("selection_reason") or ""), reason))
        )

    @classmethod
    def _apply_somatotype_training_rules(
        cls,
        items: list[dict[str, Any]],
        exercise_by_id: Mapping[int, Exercise],
        *,
        detection: Mapping[str, Any],
        session_rule: SomatotypeTrainingRule | None,
        experience_band: str,
    ) -> dict[str, Any]:
        empty = {"rules_used": {}, "warnings": [], "reasons": []}
        dominant = detection.get("dominant")
        if not detection.get("complete") or dominant not in {
            "endomorphy",
            "mesomorphy",
            "ectomorphy",
        }:
            return empty
        rules_used: dict[int, SomatotypeTrainingRule] = {}
        warnings: list[str] = []
        reasons: list[str] = []
        capped_ids = cls._movement_rep_cap_ids(exercise_by_id.values())
        warned_catalog_mismatch = set()
        allow_advanced = bool(session_rule.allow_advanced_methods) if session_rule else True

        for item in items:
            method = str(item.get("training_method") or ExerciseTrainingMethod.NORMAL)
            goal = canonical_goal_key(item.get("goal") or "general") or "general"
            if not allow_advanced and method != ExerciseTrainingMethod.NORMAL:
                cls._downgrade_advanced_method(item, method=method)
                method = str(item.get("training_method") or ExerciseTrainingMethod.NORMAL)
            rule = cls._somatotype_rule_for(
                somatotype=dominant,
                goal=goal,
                method=method,
                experience_band=experience_band,
            ) or session_rule
            if rule is None:
                continue
            rules_used[rule.pk] = rule
            if rule.selection_reason and rule.selection_reason not in reasons:
                reasons.append(rule.selection_reason)
            if rule.review_warning and rule.review_warning not in warnings:
                warnings.append(rule.review_warning)

            for field in ("sets", "superset_sets", "third_sets"):
                current = str(item.get(field) or "")
                if not current:
                    continue
                bounds = cls._set_count(current)
                if bounds and rule.sets_min <= bounds[0] <= bounds[1] <= rule.sets_max:
                    continue
                options = [
                    value
                    for value in cls._lookup_values(ExerciseSetType, "set_count", goal, method)
                    if (value_bounds := cls._set_count(value))
                    and rule.sets_min <= value_bounds[0] <= value_bounds[1] <= rule.sets_max
                ]
                if options:
                    item[field] = options[0]
                else:
                    warning_key = (rule.pk, "sets", method)
                    if warning_key not in warned_catalog_mismatch:
                        warnings.append(_(
                            "برای روش انتخاب‌شده، ست سازگار با بازهٔ قاعدهٔ تیپ بدنی در کتابخانه موجود نیست؛ مربی مقدار ست را بازبینی کند."
                        ))
                        warned_catalog_mismatch.add(warning_key)

            for exercise_key, reps_key, sets_key in (
                ("exercise", "reps", "sets"),
                ("superset_exercise", "superset_reps", "superset_sets"),
                ("third_exercise", "third_reps", "third_sets"),
            ):
                try:
                    exercise = exercise_by_id.get(int(item.get(exercise_key) or 0))
                except (TypeError, ValueError):
                    exercise = None
                if exercise is None or cls._movement_is_time_based(exercise):
                    continue
                cap = 15 if exercise.pk in capped_ids else None
                options = cls._catalog_repetitions(
                    goal=goal,
                    method=method,
                    set_value=str(item.get(sets_key) or item.get("sets") or ""),
                    cap=cap,
                    rule=rule,
                )
                current = str(item.get(reps_key) or item.get("reps") or "")
                if current in options:
                    continue
                if options:
                    item[reps_key] = options[0]
                    bounds = cls._repetition_bounds(options[0])
                    if reps_key == "reps" and bounds:
                        item["reps_min"], item["reps_max"] = bounds
                elif not cap:
                    warning_key = (rule.pk, "reps", method)
                    if warning_key not in warned_catalog_mismatch:
                        warnings.append(_(
                            "برای روش انتخاب‌شده، تکرار سازگار با بازهٔ قاعدهٔ تیپ بدنی در کتابخانه موجود نیست؛ نسخهٔ کتابخانه حفظ و بازبینی مربی پیشنهاد می‌شود."
                        ))
                        warned_catalog_mismatch.add(warning_key)

            for field in ("rest", "superset_rest", "third_rest"):
                current = str(item.get(field) or "")
                if not current:
                    continue
                bounds = cls._rest_bounds(current)
                if bounds and rule.rest_seconds_min <= bounds[0] <= bounds[1] <= rule.rest_seconds_max:
                    continue
                options = [
                    value
                    for value in cls._lookup_values(ExerciseRestType, "rest_time", goal, method)
                    if (value_bounds := cls._rest_bounds(value))
                    and rule.rest_seconds_min <= value_bounds[0] <= value_bounds[1] <= rule.rest_seconds_max
                ]
                if options:
                    item[field] = options[0]
                else:
                    warning_key = (rule.pk, "rest", method)
                    if warning_key not in warned_catalog_mismatch:
                        warnings.append(_(
                            "برای روش انتخاب‌شده، استراحت سازگار با بازهٔ قاعدهٔ تیپ بدنی در کتابخانه موجود نیست؛ مربی استراحت را بازبینی کند."
                        ))
                        warned_catalog_mismatch.add(warning_key)

            if rule.target_rpe is not None:
                item["target_rpe"] = rule.target_rpe
            if rule.target_rir is not None:
                item["target_rir"] = rule.target_rir
            item["somatotype_rule_id"] = rule.pk
            if rule.selection_reason:
                existing_reason = str(item.get("selection_reason") or "")
                if rule.selection_reason not in existing_reason:
                    item["selection_reason"] = " ".join(
                        filter(None, (existing_reason, rule.selection_reason))
                    )

        return {"rules_used": rules_used, "warnings": warnings, "reasons": reasons}

    @classmethod
    def apply_somatotype_rules_to_days(
        cls,
        days: list[dict[str, Any]],
        exercise_by_id: Mapping[int, Exercise],
        *,
        athlete: Any,
        goal: str,
        experience_band: str,
    ) -> dict[str, Any]:
        context = cls.somatotype_context(
            athlete=athlete,
            goal=goal,
            experience_band=experience_band,
        )
        detection = context["detection"]
        session_rule = context["session_rule"]
        rules_used: dict[int, SomatotypeTrainingRule] = {}
        warnings: list[str] = []
        reasons: list[str] = []
        if session_rule is not None:
            for day in days:
                result = cls._apply_somatotype_training_rules(
                    day.get("items", []),
                    exercise_by_id,
                    detection=detection,
                    session_rule=session_rule,
                    experience_band=experience_band,
                )
                rules_used.update(result["rules_used"])
                warnings.extend(result["warnings"])
                reasons.extend(result["reasons"])
        return {
            "detection": detection,
            "session_rule": session_rule,
            "rules_used": rules_used,
            "warnings": list(dict.fromkeys(str(warning) for warning in warnings)),
            "reasons": list(dict.fromkeys(str(reason) for reason in reasons)),
        }

    @classmethod
    def _catalog_repetitions(
        cls,
        *,
        goal: str,
        method: str,
        set_value: str,
        cap: int | None = None,
        rule: Any = None,
    ) -> list[str]:
        values = cls._lookup_values(ExerciseRepetitionType, "reps", goal, method)
        values = cls._repetitions_compatible_with_sets(values, set_value, method)
        allowed = []
        for value in values:
            if "ثانیه" in str(value or "") or re.search(r"\b(?:sec|second|min|minute)s?\b", str(value), re.I):
                continue
            bounds = cls._repetition_bounds(value)
            if not bounds:
                continue
            low, high = bounds
            if cap is not None and high > cap:
                continue
            if rule and (low < rule.reps_min or high > rule.reps_max):
                continue
            allowed.append(value)
        return cls._ordered_catalog(allowed)

    @classmethod
    def _apply_one_sided_repetition_cap(
        cls,
        days: list[dict[str, Any]],
        exercise_by_id: Mapping[int, Exercise],
    ) -> tuple[list[str], int, int]:
        """Keep one-sided movements at 15 reps or fewer in every generated set."""
        capped_ids = cls._movement_rep_cap_ids(exercise_by_id.values())
        warnings = []
        adjusted = 0
        removed = 0
        for day in days:
            safe_items = []
            for item in day.get("items", []):
                movement_fields = []
                for exercise_key, reps_key, sets_key in (
                    ("exercise", "reps", "sets"),
                    ("superset_exercise", "superset_reps", "superset_sets"),
                    ("third_exercise", "third_reps", "third_sets"),
                ):
                    if exercise_key == "exercise" and str(item.get("exercise_type") or "strength").lower() == "cardio":
                        continue
                    try:
                        exercise = exercise_by_id.get(int(item.get(exercise_key) or 0))
                    except (TypeError, ValueError):
                        exercise = None
                    if exercise is not None:
                        movement_fields.append((exercise, exercise_key, reps_key, sets_key))
                capped_fields = [field for field in movement_fields if field[0].pk in capped_ids]
                if not capped_fields:
                    safe_items.append(item)
                    continue

                goal = canonical_goal_key(item.get("goal") or "general") or "general"
                original_method = str(item.get("training_method") or ExerciseTrainingMethod.NORMAL)
                methods = [original_method]
                if original_method != ExerciseTrainingMethod.NORMAL:
                    methods.append(ExerciseTrainingMethod.NORMAL)
                selected_method = None
                selected_by_field = {}
                for method in methods:
                    tentative = {}
                    valid = True
                    for exercise, _exercise_key, reps_key, sets_key in capped_fields:
                        if cls._movement_is_time_based(exercise):
                            continue
                        options = cls._catalog_repetitions(
                            goal=goal,
                            method=method,
                            set_value=str(item.get(sets_key) or item.get("sets") or ""),
                            cap=15,
                        )
                        current = str(item.get(reps_key) or item.get("reps") or "")
                        if current in options:
                            tentative[reps_key] = current
                        elif options:
                            tentative[reps_key] = options[0]
                        else:
                            valid = False
                            break
                    if valid:
                        selected_method = method
                        selected_by_field = tentative
                        break

                if selected_method is None:
                    removed += 1
                    warnings.append(_(
                        "حرکت یک‌طرفه از روز «%(day)s» کنار گذاشته شد؛ در کتابخانه برای آن نسخهٔ تکرار سازگار با سقف ۱۵ ثبت نشده است."
                    ) % {"day": day.get("name") or ""})
                    continue

                if selected_method != original_method:
                    old_note = cls.METHOD_NOTES.get(original_method, "")
                    if old_note:
                        item["note"] = str(item.get("note") or "").replace(old_note, "").strip(" —–-")
                    item["training_method"] = selected_method
                    item["selection_reason"] = " ".join(filter(None, (
                        str(item.get("selection_reason") or ""),
                        str(_("روش چندبخشی با سقف ۱۵ تکرار سازگار نبود؛ نسخهٔ معمولی انتخاب شد.")),
                    )))
                    warnings.append(_(
                        "برای حرکت یک‌طرفه در روز «%(day)s»، روش چندبخشی با سقف ۱۵ سازگار نبود و نسخهٔ معمولی جایگزین شد."
                    ) % {"day": day.get("name") or ""})

                for exercise, _exercise_key, reps_key, sets_key in movement_fields:
                    if cls._movement_is_time_based(exercise):
                        continue
                    value = selected_by_field.get(reps_key)
                    if value is None and selected_method != original_method:
                        options = cls._catalog_repetitions(
                            goal=goal,
                            method=selected_method,
                            set_value=str(item.get(sets_key) or item.get("sets") or ""),
                            cap=15 if exercise.pk in capped_ids else None,
                        )
                        value = options[0] if options else None
                    if value is not None:
                        if str(item.get(reps_key) or "") != value:
                            adjusted += 1
                        item[reps_key] = value
                        bounds = cls._repetition_bounds(value)
                        if reps_key == "reps" and bounds:
                            item["reps_min"], item["reps_max"] = bounds
                safe_items.append(item)
            day["items"] = safe_items
        return list(dict.fromkeys(str(warning) for warning in warnings)), adjusted, removed

    @staticmethod
    def _rest_bounds(value: Any) -> tuple[int, int] | None:
        text = normalize_digits(str(value or "")).casefold()
        numbers = [int(number) for number in re.findall(r"\d+", text)]
        if not numbers:
            return None
        multiplier = 60 if any(term in text for term in ("دقیقه", "minute", " min")) else 1
        return min(numbers) * multiplier, max(numbers) * multiplier

    @classmethod
    def _apply_age_training_rules(
        cls,
        days: list[dict[str, Any]],
        exercise_by_id: Mapping[int, Exercise],
        *,
        athlete: Any,
        experience_band: str,
        readiness: Mapping[str, Any],
    ) -> dict[str, Any]:
        age = getattr(athlete, "age", None)
        if age is None:
            return {
                "age": None,
                "age_group": "general",
                "rule_versions": ["default"],
                "applied_rules": [],
                "selection_reason": str(_("سن در پروفایل ثبت نشده است؛ نسخهٔ پیش‌فرض برنامه استفاده شد.")),
                "review_warnings": [],
            }
        age_group = "youth" if age < 18 else "older_adult" if age >= 65 else "adult"
        rules_used = {}
        warnings = []
        reasons = []
        readiness_low = bool(readiness.get("low"))
        capped_ids = cls._movement_rep_cap_ids(exercise_by_id.values())
        warned_catalog_mismatch = set()

        for day in days:
            for item in day.get("items", []):
                method = str(item.get("training_method") or ExerciseTrainingMethod.NORMAL)
                goal = canonical_goal_key(item.get("goal") or "general") or "general"
                rule = cls._age_rule_for(
                    age=age,
                    goal=goal,
                    method=method,
                    experience_band=experience_band,
                    readiness_low=readiness_low,
                )
                if rule is None:
                    continue
                main_set_bounds = cls._set_count(item.get("sets"))
                main_set_fits = bool(
                    main_set_bounds
                    and rule.sets_min <= main_set_bounds[0] <= main_set_bounds[1] <= rule.sets_max
                )
                method_sets = [
                    value for value in cls._lookup_values(ExerciseSetType, "set_count", goal, method)
                    if (bounds := cls._set_count(value))
                    and rule.sets_min <= bounds[0] <= bounds[1] <= rule.sets_max
                ]
                if not main_set_fits and not method_sets and method != ExerciseTrainingMethod.NORMAL:
                    normal_sets = [
                        value for value in cls._lookup_values(ExerciseSetType, "set_count", goal, ExerciseTrainingMethod.NORMAL)
                        if (bounds := cls._set_count(value))
                        and rule.sets_min <= bounds[0] <= bounds[1] <= rule.sets_max
                    ]
                    if normal_sets:
                        previous_method = method
                        old_note = cls.METHOD_NOTES.get(previous_method, "")
                        if old_note:
                            item["note"] = str(item.get("note") or "").replace(old_note, "").strip(" —–-")
                        item["training_method"] = ExerciseTrainingMethod.NORMAL
                        method = ExerciseTrainingMethod.NORMAL
                        item["sets"] = normal_sets[0]
                        reason = str(_("نسخهٔ روش انتخابی با حجم قاعدهٔ سنی هماهنگ نبود؛ روش معمولی جایگزین شد."))
                        item["selection_reason"] = " ".join(filter(None, (str(item.get("selection_reason") or ""), reason)))
                        warnings.append(reason)
                        normal_rule = cls._age_rule_for(
                            age=age,
                            goal=goal,
                            method=method,
                            experience_band=experience_band,
                            readiness_low=readiness_low,
                        )
                        if normal_rule is not None:
                            rule = normal_rule
                rules_used[rule.pk] = rule
                if rule.selection_reason and rule.selection_reason not in reasons:
                    reasons.append(rule.selection_reason)
                if rule.review_warning and rule.review_warning not in warnings:
                    warnings.append(rule.review_warning)

                set_fields = ("sets", "superset_sets", "third_sets")
                for field in set_fields:
                    current = str(item.get(field) or "")
                    if not current:
                        continue
                    current_bounds = cls._set_count(current)
                    if current_bounds and rule.sets_min <= current_bounds[0] <= current_bounds[1] <= rule.sets_max:
                        continue
                    options = []
                    for value in cls._lookup_values(ExerciseSetType, "set_count", goal, method):
                        bounds = cls._set_count(value)
                        if bounds and rule.sets_min <= bounds[0] <= bounds[1] <= rule.sets_max:
                            options.append(value)
                    if options:
                        item[field] = options[0]
                    else:
                        warning_key = (rule.pk, "sets", method)
                        if warning_key not in warned_catalog_mismatch:
                            warnings.append(_("برای روش انتخاب‌شده، ست سازگار با بازهٔ قاعدهٔ سنی در کتابخانه موجود نیست؛ مربی مقدار ست را بازبینی کند."))
                            warned_catalog_mismatch.add(warning_key)

                for exercise_key, reps_key, sets_key in (
                    ("exercise", "reps", "sets"),
                    ("superset_exercise", "superset_reps", "superset_sets"),
                    ("third_exercise", "third_reps", "third_sets"),
                ):
                    try:
                        exercise = exercise_by_id.get(int(item.get(exercise_key) or 0))
                    except (TypeError, ValueError):
                        exercise = None
                    if exercise is None or cls._movement_is_time_based(exercise):
                        continue
                    cap = 15 if exercise.pk in capped_ids else None
                    options = cls._catalog_repetitions(
                        goal=goal,
                        method=method,
                        set_value=str(item.get(sets_key) or item.get("sets") or ""),
                        cap=cap,
                        rule=rule,
                    )
                    current = str(item.get(reps_key) or item.get("reps") or "")
                    if current in options:
                        continue
                    if options:
                        item[reps_key] = options[0]
                        bounds = cls._repetition_bounds(options[0])
                        if reps_key == "reps" and bounds:
                            item["reps_min"], item["reps_max"] = bounds
                    elif not cap:
                        warning_key = (rule.pk, "reps", method)
                        if warning_key not in warned_catalog_mismatch:
                            warnings.append(_("برای روش انتخاب‌شده، تکرار سازگار با بازهٔ قاعدهٔ سنی در کتابخانه موجود نیست؛ نسخهٔ کتابخانه حفظ و بازبینی مربی پیشنهاد می‌شود."))
                            warned_catalog_mismatch.add(warning_key)

                for field in ("rest", "superset_rest", "third_rest"):
                    current = str(item.get(field) or "")
                    if not current:
                        continue
                    current_bounds = cls._rest_bounds(current)
                    if current_bounds and rule.rest_seconds_min <= current_bounds[0] <= current_bounds[1] <= rule.rest_seconds_max:
                        continue
                    options = []
                    for value in cls._lookup_values(ExerciseRestType, "rest_time", goal, method):
                        bounds = cls._rest_bounds(value)
                        if bounds and rule.rest_seconds_min <= bounds[0] <= bounds[1] <= rule.rest_seconds_max:
                            options.append(value)
                    if options:
                        item[field] = options[0]
                    else:
                        warning_key = (rule.pk, "rest", method)
                        if warning_key not in warned_catalog_mismatch:
                            warnings.append(_("برای روش انتخاب‌شده، استراحت سازگار با بازهٔ قاعدهٔ سنی در کتابخانه موجود نیست؛ مربی استراحت را بازبینی کند."))
                            warned_catalog_mismatch.add(warning_key)

                if rule.target_rpe is not None:
                    item["target_rpe"] = rule.target_rpe
                if rule.target_rir is not None:
                    item["target_rir"] = rule.target_rir
                item["age_training_rule_id"] = rule.pk
                if rule.selection_reason:
                    existing_reason = str(item.get("selection_reason") or "")
                    if rule.selection_reason not in existing_reason:
                        item["selection_reason"] = " ".join(filter(None, (existing_reason, rule.selection_reason)))

        if age_group in {"youth", "older_adult"} and not rules_used:
            warnings.append(_("قاعدهٔ فعال و منطبق برای این گروه سنی پیدا نشد؛ نسخهٔ پیش‌فرض برنامه استفاده شد و بازبینی مربی لازم است."))
        if age_group in {"youth", "older_adult"} and readiness_low:
            warnings.append(_("آمادگی ثبت‌شده پایین است؛ کاهش حجم و شدت در کنار نسخهٔ سنی اعمال شد."))

        applied = [
            {
                "id": rule.pk,
                "age_group": rule.age_group,
                "version": rule.rule_version,
                "goal": rule.goal or None,
                "method": rule.method or None,
                "experience_band": rule.experience_band,
                "readiness_band": rule.readiness_band,
                "selection_reason": rule.selection_reason,
                "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
                "sets_min": rule.sets_min,
                "sets_max": rule.sets_max,
                "reps_min": rule.reps_min,
                "reps_max": rule.reps_max,
                "rest_seconds_min": rule.rest_seconds_min,
                "rest_seconds_max": rule.rest_seconds_max,
                "target_rpe": rule.target_rpe,
                "target_rir": rule.target_rir,
            }
            for rule in rules_used.values()
        ]
        return {
            "age": age,
            "age_group": next(iter(rules_used.values())).age_group if rules_used else age_group,
            "rule_versions": list(dict.fromkeys(rule.rule_version for rule in rules_used.values())) or ["default"],
            "applied_rules": applied,
            "selection_reason": "؛ ".join(dict.fromkeys(reasons)) or str(_("قاعدهٔ سنی اختصاصی اعمال نشد؛ نسخهٔ پیش‌فرض برنامه استفاده شد.")),
            "review_warnings": list(dict.fromkeys(str(warning) for warning in warnings)),
        }

    @classmethod
    def _annotate_movement_rules(
        cls,
        item: dict[str, Any],
        exercise_by_id: Mapping[int, Exercise],
    ) -> None:
        """Append per-side and pause-hold guidance to the movement note."""
        movements = []
        for key in ("exercise", "superset_exercise", "third_exercise"):
            if key == "exercise" and str(item.get("exercise_type") or "strength").strip().lower() == "cardio":
                continue
            try:
                exercise = exercise_by_id.get(int(item.get(key) or 0))
            except (TypeError, ValueError):
                exercise = None
            if exercise is not None:
                movements.append(exercise)
        if not movements:
            return
        unilateral_text = str(_("تکرار برای هر طرف است."))
        pause_text = str(_("هشدار: مدت مکث این حرکت را در توضیحات بیان کنید."))
        note = str(item.get("note") or "")
        note = note.replace(unilateral_text, "").replace(unilateral_text.rstrip("."), "")
        note = note.replace(pause_text, "")
        note = re.sub(r"\s+", " ", note).strip(" —–-")
        note_parts = [note]
        capped_ids = cls._movement_rep_cap_ids(movements)
        if any(movement.pk in capped_ids for movement in movements if movement.pk):
            note_parts.append(unilateral_text)
        if any(
            ExercisePressureService.is_isometric_name(f"{movement.name} {movement.name_en}")
            for movement in movements
        ):
            note_parts.append(pause_text)
        item["note"] = " ".join(part for part in note_parts if part).strip()

    @classmethod
    def _lookup_values(
        cls,
        model: Any,
        field: str,
        goal: str,
        method: str = ExerciseTrainingMethod.NORMAL,
    ) -> list[str]:
        """Load catalog values matching the requested goal and training method."""
        aliases = goal_lookup_aliases(goal)
        value_records = []
        for alias in aliases:
            value_records.extend(
                (item.pk, getattr(item, field))
                for item in model.objects.filter(goal__iexact=alias, method=method).order_by("-pk")
            )

        # General programs commonly use the intentionally blank catalog goal.
        if not value_records and goal == "general":
            value_records.extend(
                (item.pk, getattr(item, field))
                for item in model.objects.filter(goal="", method=method).order_by("pk")
            )
        value_records.sort(key=lambda entry: entry[0], reverse=True)
        return list(dict.fromkeys(value for _pk, value in value_records if value))

    @classmethod
    def _lookup_value(cls, model: Any, field: str, goal: str, fallback: str) -> str:
        """Resolve the first goal-specific prescription text with a fallback."""
        values = cls._lookup_values(model, field, goal)
        return values[0] if values else fallback
