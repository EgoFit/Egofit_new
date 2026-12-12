"""Safety and failure-containment scenarios for automatic load approvals."""

from __future__ import annotations

from copy import copy
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from account.models import (
    AthleteExercisePreference,
    Exercise,
    ExerciseBodyPart,
    ExerciseEquipmentType,
    ExerciseJointType,
    ExerciseMovementType,
    ExercisePowerType,
    ExercisePressureType,
    Muscle,
    TrainingAdjustmentRecommendation,
    User,
    WorkoutProgram,
    WorkoutSession,
    WorkoutSetResult,
)
from account.services.training_recommendation_automation_service import (
    TrainingRecommendationAutomationService,
)
from account.services.training_recommendation_review_service import (
    TrainingRecommendationReviewService,
)


class TrainingRecommendationAutomationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            fullname="automation_test_admin",
            phone="09120009991",
            password="test-pass-123",
            is_admin=True,
            is_superuser=True,
        )
        cls.athlete = User.objects.create_user(
            fullname="automation_test_athlete",
            phone="09120009992",
            password="test-pass-123",
        )
        cls.muscle = Muscle.objects.create(name="Automation test muscle")
        cls.body_part = ExerciseBodyPart.objects.create(name="Automation test body part")
        cls.movement_type = ExerciseMovementType.objects.create(name="Automation test movement")
        cls.joint_type = ExerciseJointType.objects.create(name="Automation test joint")
        cls.power_type = ExercisePowerType.objects.create(name="Automation test power")
        cls.equipment = ExerciseEquipmentType.objects.create(
            name="Automation test barbell",
            load_increment_kg=Decimal("1.00"),
        )
        cls.pressure = ExercisePressureType.objects.create(name="وزنه")
        cls.bodyweight_pressure = ExercisePressureType.objects.create(name="وزن بدن")
        cls.bodyweight_load_pressure = ExercisePressureType.objects.create(name="وزن بدن وزنه")
        cls.time_pressure = ExercisePressureType.objects.create(name="زمان")
        cls.assisted_pressure = ExercisePressureType.objects.create(name="وزنه کمکی")
        cls.exercise = Exercise.objects.create(
            name="Automation test lift",
            primary_muscle=cls.muscle,
            body_part=cls.body_part,
            movement_type=cls.movement_type,
            joint_type=cls.joint_type,
            power_type=cls.power_type,
            equipment_type=cls.equipment,
            pressure_type=cls.pressure,
        )

    def setUp(self):
        self.session = WorkoutSession.objects.create(
            user=self.athlete,
            status=WorkoutSession.Status.COMPLETED,
            notes="",
        )

    @staticmethod
    def _make_outcome(session_id):
        return {
            "session_id": session_id,
            "outcome": "completed_at_target_effort",
            "all_sets_completed": True,
            "all_completed_sets_have_effort": True,
            "all_sets_effort_within_auto_target": True,
            "all_sets_have_actual_load": True,
            "actual_load_consistent": True,
        }

    def _evidence(self, session=None, *, increment="1.00"):
        session = session or self.session
        return {
            "exposure_count": 3,
            "progression_strategy": "increase_load",
            "performance_target": "repetitions",
            "load_increment_known": True,
            "load_increment_kg": increment,
            "outcomes": [
                self._make_outcome(session.pk),
                self._make_outcome(session.pk - 1),
                self._make_outcome(session.pk - 2),
            ],
        }

    def _candidate(self, **overrides):
        values = {
            "user_id": self.athlete.pk,
            "source_session": copy(self.session),
            "exercise": copy(self.exercise),
            "movement_name": self.exercise.name,
            "recommendation_type": TrainingAdjustmentRecommendation.RecommendationType.INCREASE_LOAD,
            "confidence": TrainingAdjustmentRecommendation.Confidence.HIGH,
            "baseline_load_kg": Decimal("40.00"),
            "suggested_load_kg": Decimal("41.00"),
            "rationale": "scenario test",
            "evidence": self._evidence(),
        }
        values.update(overrides)
        return TrainingAdjustmentRecommendation(**values)

    def _saved_recommendation(self, *, session=None, exercise=None, evidence=None):
        session = session or self.session
        exercise = exercise or self.exercise
        return TrainingAdjustmentRecommendation.objects.create(
            user=self.athlete,
            source_session=session,
            exercise=exercise,
            movement_name=exercise.name,
            recommendation_type=TrainingAdjustmentRecommendation.RecommendationType.INCREASE_LOAD,
            confidence=TrainingAdjustmentRecommendation.Confidence.HIGH,
            baseline_load_kg=Decimal("40.00"),
            suggested_load_kg=Decimal("41.00"),
            rationale="scenario test",
            evidence=evidence or self._evidence(session),
        )

    def test_77_eligibility_scenarios_fail_closed(self):
        def set_attr(name, value):
            return lambda candidate: setattr(candidate, name, value)

        def edit_evidence(key, value):
            return lambda candidate: candidate.evidence.__setitem__(key, value)

        def edit_outcome(index, key, value):
            return lambda candidate: candidate.evidence["outcomes"][index].__setitem__(key, value)

        def edit_session(name, value):
            return lambda candidate: setattr(candidate.source_session, name, value)

        def set_pressure(pressure):
            return lambda candidate: setattr(candidate.exercise, "pressure_type", pressure)

        scenarios = [
            ("ordinary load step", None, None, True),
            ("exact five percent ceiling", lambda c: (setattr(c, "suggested_load_kg", Decimal("42")), setattr(c, "evidence", {**c.evidence, "load_increment_kg": "2"}), setattr(c.exercise.equipment_type, "load_increment_kg", Decimal("2"))), None, True),
            ("fractional load and baseline", lambda c: (setattr(c, "baseline_load_kg", Decimal("40.25")), setattr(c, "suggested_load_kg", Decimal("40.50")), c.evidence.__setitem__("load_increment_kg", "0.50"), setattr(c.exercise.equipment_type, "load_increment_kg", Decimal("0.50"))), None, True),
            ("bodyweight exercise with external load", set_pressure(self.bodyweight_load_pressure), None, True),
            ("whitespace-only session note", edit_session("notes", "  \t  "), None, True),
            ("already accepted", set_attr("status", TrainingAdjustmentRecommendation.Status.ACCEPTED), None, False),
            ("already edited", set_attr("status", TrainingAdjustmentRecommendation.Status.EDITED), None, False),
            ("already rejected", set_attr("status", TrainingAdjustmentRecommendation.Status.REJECTED), None, False),
            ("already superseded", set_attr("status", TrainingAdjustmentRecommendation.Status.SUPERSEDED), None, False),
            ("human decision source", set_attr("decision_source", TrainingAdjustmentRecommendation.DecisionSource.STAFF), None, False),
            ("automation decision source", set_attr("decision_source", TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION), None, False),
            ("staff override decision source", set_attr("decision_source", TrainingAdjustmentRecommendation.DecisionSource.STAFF_OVERRIDE), None, False),
            ("hold recommendation", set_attr("recommendation_type", TrainingAdjustmentRecommendation.RecommendationType.HOLD), None, False),
            ("review recommendation", set_attr("recommendation_type", TrainingAdjustmentRecommendation.RecommendationType.REVIEW), None, False),
            ("deload recommendation", set_attr("recommendation_type", TrainingAdjustmentRecommendation.RecommendationType.DELOAD), None, False),
            ("low confidence", set_attr("confidence", TrainingAdjustmentRecommendation.Confidence.LOW), None, False),
            ("medium confidence", set_attr("confidence", TrainingAdjustmentRecommendation.Confidence.MEDIUM), None, False),
            ("already applied to a program", set_attr("applied_to_program_id", 999), None, False),
            ("already reviewed", set_attr("reviewed_at", object()), None, False),
            ("evidence is not an object", set_attr("evidence", []), None, False),
            ("substitution required", edit_evidence("needs_substitution", True), None, False),
            ("wrong progression strategy", edit_evidence("progression_strategy", "add_reps_before_load"), None, False),
            ("time target", edit_evidence("performance_target", "duration"), None, False),
            ("equipment step marked unknown", edit_evidence("load_increment_known", False), None, False),
            ("equipment step flag missing", lambda c: c.evidence.pop("load_increment_known"), None, False),
            ("outcomes missing", lambda c: c.evidence.pop("outcomes"), None, False),
            ("outcomes are not a list", edit_evidence("outcomes", {}), None, False),
            ("no exposure outcomes", edit_evidence("outcomes", []), None, False),
            ("fewer than three outcomes", edit_evidence("outcomes", [self._make_outcome(self.session.pk), self._make_outcome(self.session.pk - 1)]), None, False),
            ("evidence exposure count below policy", edit_evidence("exposure_count", 2), None, False),
            ("exposure count differs from evidence", edit_evidence("exposure_count", 4), None, False),
            ("non-integral exposure count", edit_evidence("exposure_count", 3.5), None, False),
            ("boolean exposure count", edit_evidence("exposure_count", True), None, False),
            ("infinite exposure count", edit_evidence("exposure_count", float("inf")), None, False),
            ("malformed newest outcome", edit_evidence("outcomes", [None, self._make_outcome(1), self._make_outcome(2)]), None, False),
            ("newest outcome belongs to another session", edit_outcome(0, "session_id", -1), None, False),
            ("newest session did not meet target", edit_outcome(0, "outcome", "mixed_or_effort_missing"), None, False),
            ("newest session has an incomplete set", edit_outcome(0, "all_sets_completed", False), None, False),
            ("newest session lacks explicit effort", edit_outcome(0, "all_completed_sets_have_effort", False), None, False),
            ("newest session exceeded effort target", edit_outcome(0, "all_sets_effort_within_auto_target", False), None, False),
            ("newest session lacks actual load", edit_outcome(0, "all_sets_have_actual_load", False), None, False),
            ("newest session actual loads vary", edit_outcome(0, "actual_load_consistent", False), None, False),
            ("previous session did not meet target", edit_outcome(1, "outcome", "below_target_or_high_effort"), None, False),
            ("previous session has an incomplete set", edit_outcome(1, "all_sets_completed", False), None, False),
            ("previous session lacks explicit effort", edit_outcome(1, "all_completed_sets_have_effort", False), None, False),
            ("previous session exceeded effort target", edit_outcome(1, "all_sets_effort_within_auto_target", False), None, False),
            ("previous session lacks actual load", edit_outcome(1, "all_sets_have_actual_load", False), None, False),
            ("previous session actual loads vary", edit_outcome(1, "actual_load_consistent", False), None, False),
            ("session is incomplete", edit_session("status", WorkoutSession.Status.PARTIAL), None, False),
            ("session has a note", edit_session("notes", "درد شانه"), None, False),
            ("session note is malformed", edit_session("notes", None), None, False),
            ("bodyweight-only exercise", set_pressure(self.bodyweight_pressure), None, False),
            ("time-based exercise", set_pressure(self.time_pressure), None, False),
            ("assisted exercise", set_pressure(self.assisted_pressure), None, False),
            ("exercise pressure type missing", lambda c: setattr(c.exercise, "pressure_type_id", None), None, False),
            ("equipment type missing", lambda c: setattr(c.exercise, "equipment_type_id", None), None, False),
            ("athlete reports pain", None, AthleteExercisePreference.Status.PAIN, False),
            ("athlete avoids exercise", None, AthleteExercisePreference.Status.AVOID, False),
            ("baseline missing", set_attr("baseline_load_kg", None), None, False),
            ("baseline is zero", set_attr("baseline_load_kg", Decimal("0")), None, False),
            ("baseline is negative", set_attr("baseline_load_kg", Decimal("-1")), None, False),
            ("baseline is malformed", set_attr("baseline_load_kg", "bad"), None, False),
            ("baseline is not finite", set_attr("baseline_load_kg", Decimal("NaN")), None, False),
            ("suggested load missing", set_attr("suggested_load_kg", None), None, False),
            ("suggestion equals baseline", set_attr("suggested_load_kg", Decimal("40")), None, False),
            ("suggestion below baseline", set_attr("suggested_load_kg", Decimal("39")), None, False),
            ("suggestion exceeds five percent", set_attr("suggested_load_kg", Decimal("43")), None, False),
            ("suggested load malformed", set_attr("suggested_load_kg", "bad"), None, False),
            ("suggested load is not finite", set_attr("suggested_load_kg", Decimal("NaN")), None, False),
            ("equipment increment missing", lambda c: c.evidence.pop("load_increment_kg"), None, False),
            ("equipment increment malformed", edit_evidence("load_increment_kg", "bad"), None, False),
            ("equipment increment is NaN", edit_evidence("load_increment_kg", "NaN"), None, False),
            ("equipment increment is infinite", edit_evidence("load_increment_kg", "Infinity"), None, False),
            ("equipment increment is zero", edit_evidence("load_increment_kg", "0"), None, False),
            ("equipment increment is negative", edit_evidence("load_increment_kg", "-1"), None, False),
            ("evidence equipment step is stale", edit_evidence("load_increment_kg", "2"), None, False),
            ("suggestion does not match equipment step", set_attr("suggested_load_kg", Decimal("40.50")), None, False),
        ]

        self.assertEqual(len(scenarios), 77)
        for name, mutate, preference_status, expected in scenarios:
            with self.subTest(scenario=name):
                candidate = self._candidate()
                candidate.exercise.equipment_type = copy(self.equipment)
                if mutate:
                    mutate(candidate)
                preference = None
                if preference_status:
                    preference = AthleteExercisePreference.objects.create(
                        user=self.athlete,
                        exercise=self.exercise,
                        status=preference_status,
                    )
                try:
                    self.assertEqual(
                        TrainingRecommendationAutomationService.is_eligible(candidate),
                        expected,
                    )
                finally:
                    if preference:
                        preference.delete()

    def test_automatic_approval_is_audited_and_idempotent(self):
        recommendation = self._saved_recommendation()

        self.assertTrue(
            TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)
        )
        recommendation.refresh_from_db()
        first_decision_at = recommendation.auto_approved_at
        self.assertEqual(recommendation.status, TrainingAdjustmentRecommendation.Status.ACCEPTED)
        self.assertEqual(recommendation.decision_source, TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION)
        self.assertEqual(recommendation.reviewed_load_kg, Decimal("41.00"))
        self.assertEqual(recommendation.auto_approval_policy_version, TrainingRecommendationAutomationService.POLICY_VERSION)
        self.assertIsNone(recommendation.reviewed_by_id)
        self.assertIsNotNone(first_decision_at)

        self.assertFalse(
            TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)
        )
        recommendation.refresh_from_db()
        self.assertEqual(recommendation.auto_approved_at, first_decision_at)

    def test_policy_failure_leaves_saved_recommendation_pending(self):
        evidence = self._evidence()
        evidence["outcomes"][0]["all_sets_completed"] = False
        recommendation = self._saved_recommendation(evidence=evidence)

        self.assertFalse(
            TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)
        )
        recommendation.refresh_from_db()
        self.assertEqual(recommendation.status, TrainingAdjustmentRecommendation.Status.PENDING)
        self.assertEqual(recommendation.decision_source, TrainingAdjustmentRecommendation.DecisionSource.PENDING)
        self.assertIsNone(recommendation.auto_approved_at)

    def _record_progression_exposure(self, session, *, effort_recorded=True):
        WorkoutSetResult.objects.create(
            session=session,
            exercise=self.exercise,
            slot=WorkoutSetResult.Slot.MAIN,
            set_number=1,
            planned_reps_min=8,
            planned_reps_max=10,
            actual_reps=10,
            planned_load_kg=Decimal("40.00"),
            actual_load_kg=Decimal("40.00"),
            rpe=7 if effort_recorded else None,
            completed=True,
        )

    def test_completed_set_evidence_flows_through_generator_into_auto_approval(self):
        from account.services.progression_recommendation_service import ProgressionRecommendationService

        now = timezone.now()
        older_sessions = [
            WorkoutSession.objects.create(
                user=self.athlete,
                status=WorkoutSession.Status.COMPLETED,
                started_at=now - timedelta(days=days_ago),
            )
            for days_ago in (2, 1)
        ]
        for session in [*older_sessions, self.session]:
            self._record_progression_exposure(session)

        recommendations = ProgressionRecommendationService.create_for_session(self.session)

        self.assertEqual(len(recommendations), 1)
        recommendation = recommendations[0]
        recommendation.refresh_from_db()
        self.assertEqual(recommendation.status, TrainingAdjustmentRecommendation.Status.ACCEPTED)
        self.assertEqual(recommendation.decision_source, TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION)
        self.assertEqual(recommendation.suggested_load_kg, Decimal("41.00"))
        self.assertEqual(recommendation.reviewed_load_kg, Decimal("41.00"))

    def test_missing_set_effort_flows_through_generator_and_stays_pending(self):
        from account.services.progression_recommendation_service import ProgressionRecommendationService

        now = timezone.now()
        older_sessions = [
            WorkoutSession.objects.create(
                user=self.athlete,
                status=WorkoutSession.Status.COMPLETED,
                started_at=now - timedelta(days=days_ago),
            )
            for days_ago in (2, 1)
        ]
        for session in older_sessions:
            self._record_progression_exposure(session)
        self._record_progression_exposure(self.session, effort_recorded=False)

        recommendations = ProgressionRecommendationService.create_for_session(self.session)

        self.assertEqual(len(recommendations), 1)
        recommendation = recommendations[0]
        self.assertEqual(recommendation.status, TrainingAdjustmentRecommendation.Status.PENDING)
        self.assertEqual(recommendation.decision_source, TrainingAdjustmentRecommendation.DecisionSource.PENDING)
        self.assertIsNone(recommendation.auto_approved_at)

    def test_only_newest_pending_recommendation_is_auto_approved(self):
        older_session = self.session
        newer_session = WorkoutSession.objects.create(user=self.athlete, status=WorkoutSession.Status.COMPLETED)
        older = self._saved_recommendation(session=older_session)
        newer = self._saved_recommendation(session=newer_session)

        self.assertFalse(TrainingRecommendationReviewService.auto_approve(recommendation_id=older.pk))
        self.assertTrue(TrainingRecommendationReviewService.auto_approve(recommendation_id=newer.pk))

        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(older.status, TrainingAdjustmentRecommendation.Status.SUPERSEDED)
        self.assertEqual(older.superseded_by_id, newer.pk)
        self.assertEqual(older.decision_source, TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION)
        self.assertEqual(newer.status, TrainingAdjustmentRecommendation.Status.ACCEPTED)

    def test_staff_can_override_unapplied_automatic_decision_with_an_audit_trail(self):
        recommendation = self._saved_recommendation()
        TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)
        recommendation.refresh_from_db()
        original_auto_approved_at = recommendation.auto_approved_at

        updated, merged_count = TrainingRecommendationReviewService.review(
            staff_user=self.admin,
            recommendation_id=recommendation.pk,
            status=TrainingAdjustmentRecommendation.Status.EDITED,
            reviewed_load=Decimal("40.50"),
            coach_note="بار پیش از برنامهٔ بعدی اصلاح شد.",
            coach_scope=False,
        )

        self.assertEqual(merged_count, 0)
        self.assertEqual(updated.status, TrainingAdjustmentRecommendation.Status.EDITED)
        self.assertEqual(updated.reviewed_load_kg, Decimal("40.50"))
        self.assertEqual(updated.decision_source, TrainingAdjustmentRecommendation.DecisionSource.STAFF_OVERRIDE)
        self.assertEqual(updated.auto_approved_at, original_auto_approved_at)
        self.assertEqual(updated.auto_approval_policy_version, TrainingRecommendationAutomationService.POLICY_VERSION)

    def test_staff_can_reject_unapplied_automatic_decision(self):
        recommendation = self._saved_recommendation()
        TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)

        updated, _ = TrainingRecommendationReviewService.review(
            staff_user=self.admin,
            recommendation_id=recommendation.pk,
            status=TrainingAdjustmentRecommendation.Status.REJECTED,
            reviewed_load=None,
            coach_note="نیاز به بررسی حضوری دارد.",
            coach_scope=False,
        )

        self.assertEqual(updated.status, TrainingAdjustmentRecommendation.Status.REJECTED)
        self.assertEqual(updated.decision_source, TrainingAdjustmentRecommendation.DecisionSource.STAFF_OVERRIDE)
        self.assertIsNone(updated.reviewed_load_kg)

    def test_applied_automatic_decision_cannot_be_changed(self):
        recommendation = self._saved_recommendation()
        TrainingRecommendationReviewService.auto_approve(recommendation_id=recommendation.pk)
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            prescribed_by=self.admin,
            title="Automation override guard",
        )
        recommendation.refresh_from_db()
        recommendation.applied_to_program = program
        recommendation.save(update_fields=["applied_to_program"])

        with self.assertRaises(ValidationError):
            TrainingRecommendationReviewService.review(
                staff_user=self.admin,
                recommendation_id=recommendation.pk,
                status=TrainingAdjustmentRecommendation.Status.EDITED,
                reviewed_load=Decimal("40.50"),
                coach_note="تلاش برای تغییر پس از اعمال",
                coach_scope=False,
            )

    def test_review_batch_rolls_back_all_movements_when_one_decision_is_invalid(self):
        second_exercise = copy(self.exercise)
        second_exercise.pk = None
        second_exercise._state.adding = True
        second_exercise.name = "Automation test second lift"
        second_exercise.save()
        first = self._saved_recommendation()
        second = self._saved_recommendation(exercise=second_exercise)

        with self.assertRaises(ValidationError):
            TrainingRecommendationReviewService.review_session(
                staff_user=self.admin,
                recommendation_id=first.pk,
                decisions={
                    first.pk: {"action": "approve", "reviewed_load": Decimal("41.00")},
                    second.pk: {"action": "unexpected"},
                },
                coach_note="ثبت گروهی",
                coach_scope=False,
            )

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, TrainingAdjustmentRecommendation.Status.PENDING)
        self.assertEqual(second.status, TrainingAdjustmentRecommendation.Status.PENDING)
        self.assertEqual(first.decision_source, TrainingAdjustmentRecommendation.DecisionSource.PENDING)
        self.assertEqual(second.decision_source, TrainingAdjustmentRecommendation.DecisionSource.PENDING)
