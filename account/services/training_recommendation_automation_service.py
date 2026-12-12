from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP

from account.models import AthleteExercisePreference, TrainingAdjustmentRecommendation, WorkoutSession
from account.services.exercise_pressure_service import ExercisePressureService


class TrainingRecommendationAutomationService:
    """Conservative eligibility rules for automatically approving load increases."""

    POLICY_VERSION = "load-autopilot-v1"
    MIN_EXPOSURES = 3
    MAX_LOAD_INCREASE_RATIO = Decimal("0.05")

    @classmethod
    def is_eligible(cls, recommendation: TrainingAdjustmentRecommendation) -> bool:
        if recommendation.status != TrainingAdjustmentRecommendation.Status.PENDING:
            return False
        if recommendation.decision_source != TrainingAdjustmentRecommendation.DecisionSource.PENDING:
            return False
        if recommendation.recommendation_type != TrainingAdjustmentRecommendation.RecommendationType.INCREASE_LOAD:
            return False
        if recommendation.confidence != TrainingAdjustmentRecommendation.Confidence.HIGH:
            return False
        if recommendation.applied_to_program_id or recommendation.reviewed_at:
            return False
        if recommendation.source_session_id is None or recommendation.exercise_id is None:
            return False

        evidence = recommendation.evidence if isinstance(recommendation.evidence, dict) else {}
        if evidence.get("needs_substitution"):
            return False
        if evidence.get("progression_strategy") != "increase_load":
            return False
        if evidence.get("performance_target") != "repetitions":
            return False
        if evidence.get("load_increment_known") is not True:
            return False

        outcomes = evidence.get("outcomes")
        if not isinstance(outcomes, list) or len(outcomes) < cls.MIN_EXPOSURES:
            return False
        try:
            raw_exposure_count = evidence.get("exposure_count")
            if isinstance(raw_exposure_count, bool):
                return False
            exposure_count = int(raw_exposure_count)
            if raw_exposure_count != exposure_count:
                return False
        except (OverflowError, TypeError, ValueError):
            return False
        if exposure_count < cls.MIN_EXPOSURES or exposure_count != len(outcomes) or not isinstance(outcomes[0], dict):
            return False
        if outcomes[0].get("session_id") != recommendation.source_session_id:
            return False

        for outcome in outcomes[:2]:
            if not isinstance(outcome, dict):
                return False
            if outcome.get("outcome") != "completed_at_target_effort":
                return False
            if outcome.get("all_sets_completed") is not True:
                return False
            if outcome.get("all_completed_sets_have_effort") is not True:
                return False
            if outcome.get("all_sets_effort_within_auto_target") is not True:
                return False
            if outcome.get("all_sets_have_actual_load") is not True:
                return False
            if outcome.get("actual_load_consistent") is not True:
                return False

        session = recommendation.source_session
        if session is None or session.status != WorkoutSession.Status.COMPLETED:
            return False
        if not isinstance(session.notes, str) or session.notes.strip():
            return False

        exercise = recommendation.exercise
        if exercise is None or exercise.pressure_type_id is None or exercise.equipment_type_id is None:
            return False
        movement_kind = ExercisePressureService.kind(exercise)
        if movement_kind not in {
            ExercisePressureService.LOAD,
            ExercisePressureService.BODYWEIGHT_PLUS_LOAD,
        }:
            return False

        if AthleteExercisePreference.objects.filter(
            user_id=recommendation.user_id,
            exercise_id=recommendation.exercise_id,
            status__in=(
                AthleteExercisePreference.Status.PAIN,
                AthleteExercisePreference.Status.AVOID,
            ),
        ).exists():
            return False

        try:
            baseline = Decimal(str(recommendation.baseline_load_kg))
            suggested = Decimal(str(recommendation.suggested_load_kg))
        except (InvalidOperation, TypeError, ValueError):
            return False
        if not baseline.is_finite() or not suggested.is_finite() or baseline <= 0 or suggested <= baseline:
            return False
        increase_ratio = (suggested - baseline) / baseline
        if increase_ratio > cls.MAX_LOAD_INCREASE_RATIO:
            return False

        try:
            increment = Decimal(str(evidence.get("load_increment_kg")))
            configured_increment = Decimal(str(exercise.equipment_type.load_increment_kg))
        except (InvalidOperation, TypeError, ValueError):
            return False
        if (
            not increment.is_finite()
            or not configured_increment.is_finite()
            or increment <= 0
            or configured_increment <= 0
            or increment != configured_increment
        ):
            return False

        expected_suggested = (
            (baseline / increment).to_integral_value(rounding=ROUND_DOWN) + 1
        ) * increment
        expected_suggested = expected_suggested.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return suggested == expected_suggested
