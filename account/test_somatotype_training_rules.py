from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from account.models import (
    AgeTrainingRule,
    Exercise,
    ExerciseBodyPart,
    ExerciseDifficultyLevel,
    ExerciseEquipmentType,
    ExerciseJointType,
    ExerciseMovementType,
    ExercisePowerType,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseSetType,
    ExerciseTrainingMethod,
    Muscle,
    SomatotypeAssessment,
    SomatotypeTrainingRule,
    User,
)
from account.services.automatic_program_service import AutomaticProgramService
from account.services.gym_program_service import GymProgramService
from account.services.somatotype_service import dominant_somatotype
from copy import deepcopy


def assessment_stub(endo, meso, ecto, *, status="complete"):
    return SimpleNamespace(
        pk=1,
        measured_on=date(2026, 1, 1),
        status=status,
        endomorphy=Decimal(str(endo)) if endo is not None else None,
        mesomorphy=Decimal(str(meso)) if meso is not None else None,
        ectomorphy=Decimal(str(ecto)) if ecto is not None else None,
    )


class DominantSomatotypeTests(SimpleTestCase):
    def test_unique_maximum_wins(self):
        detection = dominant_somatotype(assessment_stub(2, 3, 6))
        self.assertTrue(detection["complete"])
        self.assertEqual(detection["dominant"], "ectomorphy")

    def test_close_scores_are_balanced(self):
        detection = dominant_somatotype(assessment_stub(4.0, 4.3, 4.1))
        self.assertEqual(detection["dominant"], "balanced")

    def test_tied_maximum_is_balanced(self):
        detection = dominant_somatotype(assessment_stub(2, 5, 5))
        self.assertEqual(detection["dominant"], "balanced")

    def test_incomplete_assessment_has_no_type(self):
        detection = dominant_somatotype(assessment_stub(2, 5, 1, status="incomplete"))
        self.assertFalse(detection["complete"])
        self.assertIsNone(detection["dominant"])

    def test_missing_assessment_has_no_type(self):
        detection = dominant_somatotype(None)
        self.assertFalse(detection["complete"])
        self.assertIsNone(detection["dominant"])


class SomatotypeTrainingRuleServiceTests(TestCase):
    def setUp(self):
        SomatotypeTrainingRule.objects.all().delete()
        self.athlete = User.objects.create(phone="09129990001", fullname="Soma athlete", age=30)
        self.admin = User.objects.create(
            phone="09129990002", fullname="Soma admin", is_admin=True, is_superuser=True
        )
        self.muscle = Muscle.objects.create(name="Soma muscle", name_en="Soma muscle")
        self.body_root = ExerciseBodyPart.objects.create(name="Soma chest", name_en="Soma chest")
        self.body_leaf = ExerciseBodyPart.objects.create(
            name="Soma chest leaf", name_en="Soma chest leaf", parent=self.body_root
        )
        self.pattern = ExerciseMovementType.objects.create(name="Soma push", name_en="Soma push")
        self.difficulty = ExerciseDifficultyLevel.objects.create(
            name="Soma beginner", name_en="beginner", sort_order=0
        )
        self.equipment = ExerciseEquipmentType.objects.create(name="Soma dumbbell", name_en="Soma dumbbell")
        self.joint = ExerciseJointType.objects.create(name="Soma multi-joint", name_en="Soma multi-joint")
        self.power = ExercisePowerType.objects.create(name="Soma strength", name_en="Soma strength")
        ExerciseSetType.objects.all().delete()
        ExerciseRepetitionType.objects.all().delete()
        ExerciseRestType.objects.all().delete()
        for value in ("3", "4"):
            ExerciseSetType.objects.create(set_count=value, goal="general", method=ExerciseTrainingMethod.NORMAL)
        for value in ("6-10", "10-12", "12-15", "3-5"):
            ExerciseRepetitionType.objects.create(reps=value, goal="general", method=ExerciseTrainingMethod.NORMAL)
        for value in ("60", "120", "180"):
            ExerciseRestType.objects.create(rest_time=value, goal="general", method=ExerciseTrainingMethod.NORMAL)
        self.exercises = [
            self._make_exercise(f"Soma exercise {index}") for index in range(6)
        ]
        self.exercise_by_id = {exercise.pk: exercise for exercise in self.exercises}
        self.ectomorph = self._make_rule(
            "ectomorphy", sets=(3, 4), reps=(6, 10), rest=(120, 180),
            session_duration=60, deload=8, allow_advanced=True,
            sessions=(2, 3), cardio=2, compound=80,
        )
        self.ectomorph_beginner = self._make_rule(
            "ectomorphy", sets=(3, 4), reps=(6, 10), rest=(120, 180),
            session_duration=60, deload=8, allow_advanced=False,
            sessions=(2, 3), cardio=2, compound=80, experience_band="beginner",
        )
        self.mesomorph = self._make_rule(
            "mesomorphy", sets=(3, 4), reps=(5, 15), rest=(60, 90),
            session_duration=75, deload=4, allow_advanced=True,
            sessions=(4, 5), cardio=3, compound=70,
        )
        self.endomorph = self._make_rule(
            "endomorphy", sets=(3, 4), reps=(12, 20), rest=(30, 60),
            session_duration=75, deload=4, allow_advanced=True,
            sessions=(5, 6), cardio=3, compound=80,
        )

    def _make_exercise(self, name):
        return Exercise.objects.create(
            name=name,
            primary_muscle=self.muscle,
            body_part=self.body_leaf,
            movement_type=self.pattern,
            joint_type=self.joint,
            power_type=self.power,
            difficulty_level=self.difficulty,
            importance_factor=3,
            equipment_type=self.equipment,
        )

    def _make_rule(
        self,
        somatotype,
        *,
        sets,
        reps,
        rest,
        session_duration,
        deload,
        allow_advanced,
        sessions,
        cardio,
        compound,
        experience_band="any",
        goal="",
        method="",
    ):
        return SomatotypeTrainingRule.objects.create(
            somatotype=somatotype,
            goal=goal,
            method=method,
            experience_band=experience_band,
            sets_min=sets[0],
            sets_max=sets[1],
            reps_min=reps[0],
            reps_max=reps[1],
            rest_seconds_min=rest[0],
            rest_seconds_max=rest[1],
            session_duration_max_minutes=session_duration,
            deload_cycle_weeks=deload,
            allow_advanced_methods=allow_advanced,
            recommended_sessions_min=sessions[0],
            recommended_sessions_max=sessions[1],
            recommended_cardio_sessions=cardio,
            compound_ratio=compound,
            selection_reason=f"{somatotype} rule",
        )

    def _make_assessment(self, endo, meso, ecto, *, status="complete"):
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measurement_source="admin",
            recorded_by=self.admin,
        )
        SomatotypeAssessment.objects.filter(pk=assessment.pk).update(
            status=status,
            endomorphy=Decimal(str(endo)) if endo is not None else None,
            mesomorphy=Decimal(str(meso)) if meso is not None else None,
            ectomorphy=Decimal(str(ecto)) if ecto is not None else None,
        )
        assessment.refresh_from_db()
        return assessment

    def _item(self, **overrides):
        item = {
            "exercise": self.exercises[0].pk,
            "goal": "general",
            "training_method": ExerciseTrainingMethod.NORMAL,
            "sets": "5",
            "reps": "12-15",
            "rest": "60",
        }
        item.update(overrides)
        return item

    def _apply(self, items, *, dominant, experience_band="intermediate", session_rule=None):
        detection = dominant_somatotype(assessment_stub(
            *{"endomorphy": (6, 2, 2), "mesomorphy": (2, 6, 2), "ectomorphy": (2, 2, 6)}[dominant]
        ))
        if session_rule is None:
            session_rule = self._rule_for(dominant, experience_band)
        return AutomaticProgramService._apply_somatotype_training_rules(
            items,
            self.exercise_by_id,
            detection=detection,
            session_rule=session_rule,
            experience_band=experience_band,
        )

    def _rule_for(self, dominant, experience_band):
        return AutomaticProgramService._somatotype_rule_for(
            somatotype=dominant,
            goal="general",
            method="",
            experience_band=experience_band,
        )

    def test_ectomorph_band_is_applied(self):
        item = self._item()
        self._apply([item], dominant="ectomorphy")
        self.assertIn(item["sets"], {"3", "4"})
        low, high = AutomaticProgramService._repetition_bounds(item["reps"])
        self.assertGreaterEqual(low, 6)
        self.assertLessEqual(high, 10)
        low_rest, high_rest = AutomaticProgramService._rest_bounds(item["rest"])
        self.assertGreaterEqual(low_rest, 120)
        self.assertLessEqual(high_rest, 180)
        self.assertEqual(item["somatotype_rule_id"], self.ectomorph.pk)

    def test_mesomorph_band_is_applied(self):
        item = self._item(reps="3-5", rest="120")
        self._apply([item], dominant="mesomorphy")
        low, high = AutomaticProgramService._repetition_bounds(item["reps"])
        self.assertGreaterEqual(low, 5)
        self.assertLessEqual(high, 15)
        low_rest, high_rest = AutomaticProgramService._rest_bounds(item["rest"])
        self.assertGreaterEqual(low_rest, 60)
        self.assertLessEqual(high_rest, 90)

    def test_endomorph_band_is_applied(self):
        item = self._item(reps="6-10", rest="120")
        self._apply([item], dominant="endomorphy")
        low, high = AutomaticProgramService._repetition_bounds(item["reps"])
        self.assertGreaterEqual(low, 12)
        self.assertLessEqual(high, 20)
        low_rest, high_rest = AutomaticProgramService._rest_bounds(item["rest"])
        self.assertGreaterEqual(low_rest, 30)
        self.assertLessEqual(high_rest, 60)

    def test_advanced_method_is_downgraded_for_ectomorph_beginner(self):
        item = self._item(training_method=ExerciseTrainingMethod.DROP_SET)
        self._apply([item], dominant="ectomorphy", experience_band="beginner")
        self.assertEqual(item["training_method"], ExerciseTrainingMethod.NORMAL)

    def test_superset_companions_are_cleared_when_downgraded(self):
        item = self._item(
            training_method=ExerciseTrainingMethod.SUPER_SET,
            superset_exercise=self.exercises[1].pk,
            superset_sets="3",
            superset_reps="8-12",
            superset_rest="60",
        )
        self._apply([item], dominant="ectomorphy", experience_band="beginner")
        self.assertNotIn("superset_exercise", item)
        self.assertNotIn("superset_sets", item)

    def test_advanced_method_is_kept_for_mesomorph(self):
        item = self._item(training_method=ExerciseTrainingMethod.DROP_SET)
        self._apply([item], dominant="mesomorphy")
        self.assertEqual(item["training_method"], ExerciseTrainingMethod.DROP_SET)

    def test_goal_specific_rule_is_preferred(self):
        specific = self._make_rule(
            "ectomorphy", sets=(3, 4), reps=(5, 8), rest=(120, 180),
            session_duration=60, deload=8, allow_advanced=True,
            sessions=(2, 3), cardio=2, compound=80, goal="strength",
        )
        rule = AutomaticProgramService._somatotype_rule_for(
            somatotype="ectomorphy", goal="strength", method="", experience_band="intermediate"
        )
        self.assertEqual(rule.pk, specific.pk)

    def test_age_rule_wins_after_somatotype(self):
        self.athlete.age = 15
        self.athlete.save(update_fields=["age"])
        AgeTrainingRule.objects.create(
            age_group="youth",
            age_min=10,
            age_max=17,
            goal="",
            method="",
            experience_band=AgeTrainingRule.ExperienceBand.ANY,
            readiness_band=AgeTrainingRule.ReadinessBand.ANY,
            sets_min=3,
            sets_max=4,
            reps_min=3,
            reps_max=5,
            rest_seconds_min=120,
            rest_seconds_max=180,
        )
        item = self._item()
        self._apply([item], dominant="ectomorphy")
        AutomaticProgramService._apply_age_training_rules(
            [{"items": [item]}],
            self.exercise_by_id,
            athlete=self.athlete,
            experience_band="intermediate",
            readiness={},
        )
        low, high = AutomaticProgramService._repetition_bounds(item["reps"])
        self.assertGreaterEqual(low, 3)
        self.assertLessEqual(high, 5)

    def test_balanced_assessment_skips_rules(self):
        self._make_assessment(4.0, 4.2, 4.1)
        context = AutomaticProgramService.somatotype_context(
            athlete=self.athlete, goal="general", experience_band="intermediate"
        )
        self.assertEqual(context["detection"]["dominant"], "balanced")
        self.assertIsNone(context["session_rule"])

    def _generate(self):
        return AutomaticProgramService().generate(
            difficulty=self.difficulty,
            gender=None,
            abnormalities=[],
            sessions=3,
            movements=5,
            goal="general",
            session_muscle_targets=[
                {"patterns": [{"movement_pattern": self.pattern.pk, "count": 5}]}
            ],
            athlete=self.athlete,
            seed="soma",
            equipment_ids={self.equipment.pk},
        )

    def test_generate_metadata_reports_applied_rules(self):
        self._make_assessment(2, 3, 6)
        preview = self._generate()
        metadata = preview["metadata"]["somatotype"]
        self.assertTrue(metadata["applied"])
        self.assertTrue(metadata["used_for_prescription"])
        self.assertEqual(metadata["dominant"], "ectomorphy")
        self.assertEqual(preview["metadata"]["periodization"]["cycle_weeks"], 8)
        self.assertTrue(any(
            item.get("somatotype_rule_id")
            for day in preview["days"]
            for item in day["items"]
        ))

    def test_generate_without_assessment_does_not_apply_rules(self):
        preview = self._generate()
        metadata = preview["metadata"]["somatotype"]
        self.assertFalse(metadata["applied"])
        self.assertFalse(metadata["used_for_prescription"])
        self.assertFalse(any(
            item.get("somatotype_rule_id")
            for day in preview["days"]
            for item in day["items"]
        ))

    def test_generate_with_incomplete_assessment_does_not_apply_rules(self):
        self._make_assessment(None, None, None, status="incomplete")
        preview = self._generate()
        self.assertFalse(preview["metadata"]["somatotype"]["applied"])

    def test_save_path_accepts_matching_somatotype_metadata(self):
        self._make_assessment(2, 3, 6)
        preview = self._generate()
        GymProgramService._apply_automatic_movement_rules(
            deepcopy(preview["days"]),
            self.exercise_by_id,
            athlete=self.athlete,
            generation_metadata=preview["metadata"],
        )

    def test_save_path_rejects_stale_somatotype_rule(self):
        self._make_assessment(2, 3, 6)
        preview = self._generate()
        self.ectomorph.rule_version = "2"
        self.ectomorph.save(update_fields=["rule_version"])
        self.ectomorph_beginner.rule_version = "2"
        self.ectomorph_beginner.save(update_fields=["rule_version"])
        with self.assertRaises(ValidationError):
            GymProgramService._apply_automatic_movement_rules(
                deepcopy(preview["days"]),
                self.exercise_by_id,
                athlete=self.athlete,
                generation_metadata=preview["metadata"],
            )

    def test_admin_library_requires_admin(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("register:admin_somatotype_training_rules"))
        self.assertEqual(response.status_code, 200)

        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:admin_somatotype_training_rules"))
        self.assertIn(response.status_code, {302, 403})
