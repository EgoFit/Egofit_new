import random

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from account.domain.automatic_program_rules import (
    AGONIST_ANTAGONIST_PAIRS,
    AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES,
    FULL_BODY_PART_ORDER,
    MAX_MOVEMENTS_PER_SESSION,
    MIN_MOVEMENTS_PER_SESSION,
    PROGRAM_SESSION_COUNTS,
    SPLIT_DAY_PARTS,
    agonist_antagonist_week_schedule,
    effective_importance,
    fixed_method_prescription,
    movement_count_from_weekly_volume,
    session_count_error,
    validate_fixed_method_prescription,
)
from account.models import (
    Exercise,
    ExerciseBodyPart,
    ExerciseDifficultyLevel,
    ExerciseEquipmentType,
    ExerciseGoal,
    ExerciseJointType,
    ExerciseMovementType,
    ExercisePowerType,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseSetType,
    ExerciseTrainingMethod,
    ExerciseAbnormalityType,
    Muscle,
    ProgramTemplate,
    User,
    WorkoutProgram,
    WorkoutProgramDay,
    WorkoutProgramExercise,
)
from account.services.automatic_program_service import AutomaticProgramService
from account.services.gym_program_service import GymProgramService


class AutomaticProgramRuleMatrixTests(SimpleTestCase):
    """The loops below exercise more than 100 distinct rule inputs."""

    def test_session_count_matrix_covers_each_program_type_and_weekly_count(self):
        # 7 program types × 7 weekly session counts = 49 cases.
        for program_type, allowed in PROGRAM_SESSION_COUNTS.items():
            for sessions in range(1, 8):
                with self.subTest(program_type=program_type, sessions=sessions):
                    error = session_count_error(program_type, sessions)
                    self.assertEqual(error is None, sessions in allowed)

    def test_importance_adjustment_matrix_covers_all_factors_and_anomaly_labels(self):
        # 5 factors × 4 suitable/discouraged combinations = 20 cases.
        for factor in range(1, 6):
            for suitable, discouraged in ((False, False), (True, False), (False, True), (True, True)):
                expected = factor
                if discouraged and expected > 2:
                    expected -= 2
                if suitable and expected < 5:
                    expected += 1
                expected = max(1, min(6, expected))
                with self.subTest(factor=factor, suitable=suitable, discouraged=discouraged):
                    self.assertEqual(
                        effective_importance(factor, suitable=suitable, discouraged=discouraged),
                        expected,
                    )

    def test_fixed_method_prescriptions_are_seeded_and_stay_inside_each_range(self):
        cases = [
            ("gvt", "hypertrophy", 5),
            ("gvt", "strength", 5),
            ("fst_7", "general", 5),
            ("express_circuits", "general", 5),
            ("rest_pause", "general", 5),
        ]
        # 25 prescriptions and 25 same-seed replays.
        for method, goal, seed_count in cases:
            for seed in range(seed_count):
                with self.subTest(method=method, goal=goal, seed=seed):
                    first = fixed_method_prescription(method, goal, random.Random(f"{method}:{goal}:{seed}"))
                    replay = fixed_method_prescription(method, goal, random.Random(f"{method}:{goal}:{seed}"))
                    self.assertEqual(first, replay)
                    self.assertIsNone(validate_fixed_method_prescription(method, goal, first))
                    if method == "gvt":
                        self.assertEqual(first["sets"], "10" if goal == "hypertrophy" else "8")
                        self.assertEqual(first["target_load_percent_1rm"], "60" if goal == "hypertrophy" else "85")
                        low, high = ((10, 12) if goal == "hypertrophy" else (1, 4))
                        self.assertIn(int(first["reps"]), range(low, high + 1))
                        rest_range = range(60, 91) if goal == "hypertrophy" else range(90, 161)
                        self.assertIn(int(first["rest"]), rest_range)
                    elif method == "fst_7":
                        self.assertEqual(first["sets"], "7")
                        self.assertIn(int(first["reps"]), range(8, 11))
                        self.assertEqual(first["rest"], "30")
                    elif method == "express_circuits":
                        self.assertEqual(first["sets"], "1")
                        self.assertIn(int(first["reps"]), range(10, 16))
                        self.assertIn(int(first["rest"]), range(15, 31))
                    else:
                        self.assertIn(first["sets"], {"1", "2"})
                        self.assertIn(int(first["reps"]), range(8, 11))
                        self.assertIn(int(first["rest"]), range(60, 181))

    def test_fixed_method_validation_rejects_out_of_range_values(self):
        invalid_cases = [
            ("gvt", "hypertrophy", {"sets": "9", "reps": "10", "rest": "60", "target_load_percent_1rm": "60"}),
            ("gvt", "strength", {"sets": "8", "reps": "5", "rest": "90", "target_load_percent_1rm": "85"}),
            ("gvt", "power", {"sets": "8", "reps": "2", "rest": "90", "target_load_percent_1rm": "85"}),
            ("fst_7", "general", {"sets": "6", "reps": "8", "rest": "30"}),
            ("express_circuits", "general", {"sets": "1", "reps": "16", "rest": "15"}),
            ("rest_pause", "general", {"sets": "3", "reps": "8", "rest": "60"}),
        ]
        # Five distinct malformed method prescriptions.
        for method, goal, item in invalid_cases:
            with self.subTest(method=method, item=item):
                self.assertIsNotNone(validate_fixed_method_prescription(method, goal, item))

    def test_weekly_volume_movement_count_matrix_covers_exposures_and_set_prescriptions(self):
        # 20 weekly set targets × 7 exposure counts × 5 goal-catalog set sizes = 700 cases.
        for weekly_sets in range(1, 21):
            for exposures in range(1, 8):
                for sets_per_movement in range(1, 6):
                    with self.subTest(
                        weekly_sets=weekly_sets,
                        exposures=exposures,
                        sets_per_movement=sets_per_movement,
                    ):
                        actual = movement_count_from_weekly_volume(
                            weekly_sets,
                            exposures,
                            sets_per_movement,
                        )
                        expected = min(20, (weekly_sets + exposures * sets_per_movement - 1) // (exposures * sets_per_movement))
                        self.assertEqual(actual, expected)
                        self.assertGreaterEqual(actual, 1)
                        self.assertLessEqual(actual, 20)

    def test_weekly_volume_count_returns_zero_for_no_target_or_invalid_exposure(self):
        for weekly_sets, exposures, sets_per_movement in (
            (0, 2, 3),
            (8, 0, 3),
            (8, 2, 0),
            (-1, 2, 3),
        ):
            with self.subTest(weekly_sets=weekly_sets, exposures=exposures):
                self.assertEqual(
                    movement_count_from_weekly_volume(weekly_sets, exposures, sets_per_movement),
                    0,
                )

    def test_antagonist_week_schedule_prioritizes_legs_and_balances_all_session_counts(self):
        pair_count = len(AGONIST_ANTAGONIST_PAIRS)
        lower_pairs = set(AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES)
        # 7 session counts × 20 stable seeds gives 140 scheduling cases.
        for sessions in range(1, 8):
            for seed_index in range(20):
                schedule, omitted = agonist_antagonist_week_schedule(
                    sessions,
                    seed=f"week-{seed_index}",
                )
                flattened = [pair_index for day in schedule for pair_index in day]
                with self.subTest(sessions=sessions, seed=seed_index):
                    self.assertEqual(len(schedule), sessions)
                    self.assertTrue(lower_pairs.issubset(flattened))
                    self.assertEqual(len(flattened), len(set(flattened)))
                    self.assertTrue(all(0 <= pair_index < pair_count for pair_index in flattened))
                    if sessions == 1:
                        self.assertEqual(len(flattened), 4)
                        self.assertEqual(len(omitted), 3)
                        self.assertEqual(set(omitted), set(range(pair_count)) - set(flattened))
                    else:
                        self.assertEqual(set(flattened), set(range(pair_count)))
                        self.assertEqual(omitted, [])
                        day_sizes = [len(day) for day in schedule]
                        self.assertLessEqual(max(day_sizes) - min(day_sizes), 1)
                    if sessions >= 3:
                        lower_day_indexes = [
                            next(index for index, day in enumerate(schedule) if pair_index in day)
                            for pair_index in AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES
                        ]
                        self.assertEqual(len(lower_day_indexes), len(set(lower_day_indexes)))

    def test_one_session_upper_pair_rotation_is_seeded_and_does_not_drop_leg_pairs(self):
        observed = set()
        for seed_index in range(200):
            schedule, omitted = agonist_antagonist_week_schedule(1, seed=f"cycle-{seed_index}")
            observed.update(set(schedule[0]) - set(AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES))
            self.assertEqual(
                omitted,
                [index for index in range(len(AGONIST_ANTAGONIST_PAIRS)) if index not in schedule[0]],
            )
        self.assertEqual(len(observed), 4)

    def test_session_movement_budget_preserves_manual_slots_and_fits_auto_slots(self):
        # Sweep session caps against mixed manual and automatic allocations.
        for movement_limit in range(1, 11):
            for first_count in range(1, 4):
                for second_count in range(1, 5):
                    if 1 + first_count + second_count < movement_limit:
                        continue
                    slots = [
                        ("muscle", 100, 1, False),
                        ("body_part", 200, first_count, True),
                        ("pattern", 300, second_count, True),
                    ]
                    with self.subTest(limit=movement_limit, first=first_count, second=second_count):
                        if movement_limit < 3:
                            with self.assertRaises(ValidationError):
                                AutomaticProgramService._fit_session_slots(slots, movement_limit, 1)
                            continue
                        fitted, _warnings = AutomaticProgramService._fit_session_slots(
                            slots,
                            movement_limit,
                            1,
                        )
                        self.assertLessEqual(sum(slot[2] for slot in fitted), movement_limit)
                        self.assertEqual(fitted[0][2], 1)
                        self.assertTrue(all(slot[2] >= 1 for slot in fitted))

    def test_session_movement_budget_rejects_manual_overflow(self):
        with self.assertRaises(ValidationError):
            AutomaticProgramService._fit_session_slots(
                [("pattern", 1, 3, False)],
                2,
                1,
            )

    def test_all_training_method_choices_have_a_rule_or_are_normal(self):
        methods = {value for value, _label in ExerciseTrainingMethod.choices}
        self.assertEqual(len(methods), 15)
        self.assertIn("normal", methods)
        for method in methods - {"normal"}:
            with self.subTest(method=method):
                self.assertIn(method, AutomaticProgramService.METHOD_NOTES)


class AutomaticProgramIntegrationRuleTests(TestCase):
    def setUp(self):
        self.athlete = User.objects.create(phone="09128880001", fullname="Rule athlete")
        self.coach = User.objects.create(phone="09128880002", fullname="Rule coach", is_admin=True)
        self.muscle = Muscle.objects.create(name="Rule muscle", name_en="Rule muscle")
        self.body_root = ExerciseBodyPart.objects.create(name="Rule chest", name_en="Rule chest")
        self.body_leaf = ExerciseBodyPart.objects.create(
            name="Rule chest leaf",
            name_en="Rule chest leaf",
            parent=self.body_root,
        )
        self.pattern = ExerciseMovementType.objects.create(name="Rule pull", name_en="Rule pull")
        self.difficulty = ExerciseDifficultyLevel.objects.create(name="Rule beginner", name_en="beginner", sort_order=0)
        self.equipment_a = ExerciseEquipmentType.objects.create(name="Rule dumbbell", name_en="Rule dumbbell")
        self.equipment_b = ExerciseEquipmentType.objects.create(name="Rule cable", name_en="Rule cable")
        self.bodyweight = ExerciseEquipmentType.objects.create(name="Bodyweight", name_en="Bodyweight")
        self.joint = ExerciseJointType.objects.create(name="Rule multi-joint", name_en="Rule multi-joint")
        self.power = ExercisePowerType.objects.create(name="Rule strength", name_en="Rule strength")
        self.abnormality = ExerciseAbnormalityType.objects.create(name="Rule posture")
        if not ExerciseSetType.objects.filter(set_count="3", goal="", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseSetType.objects.create(set_count="3", goal="", method=ExerciseTrainingMethod.NORMAL)
        if not ExerciseRepetitionType.objects.filter(reps="8-12", goal="", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseRepetitionType.objects.create(reps="8-12", goal="", method=ExerciseTrainingMethod.NORMAL)
        if not ExerciseRestType.objects.filter(rest_time="60", goal="", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseRestType.objects.create(rest_time="60", goal="", method=ExerciseTrainingMethod.NORMAL)
        if not ExerciseSetType.objects.filter(set_count="3", goal="strength", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseSetType.objects.create(set_count="3", goal="strength", method=ExerciseTrainingMethod.NORMAL)
        if not ExerciseRepetitionType.objects.filter(reps="4-6", goal="strength", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseRepetitionType.objects.create(reps="4-6", goal="strength", method=ExerciseTrainingMethod.NORMAL)
        if not ExerciseRestType.objects.filter(rest_time="120", goal="strength", method=ExerciseTrainingMethod.NORMAL).exists():
            ExerciseRestType.objects.create(rest_time="120", goal="strength", method=ExerciseTrainingMethod.NORMAL)

    def make_exercise(self, name, equipment, *, importance=3, difficulty=None, body_part=None):
        return Exercise.objects.create(
            name=name,
            primary_muscle=self.muscle,
            body_part=body_part or self.body_leaf,
            movement_type=self.pattern,
            joint_type=self.joint,
            power_type=self.power,
            difficulty_level=difficulty or self.difficulty,
            importance_factor=importance,
            equipment_type=equipment,
        )

    def _body_part_id(self, key):
        aliases = {
            "lats_lower_traps": ("lats", "lower_traps"),
            "glutes_abductors": ("glutes", "abductors"),
        }.get(key, (key,))
        matching_ids = []
        for part_key in aliases:
            normalized = {
                AutomaticProgramService._normalized_label(alias)
                for alias in AutomaticProgramService.BODY_PART_KEY_ALIASES[part_key]
            }
            part = next(
                (
                    row for row in ExerciseBodyPart.objects.order_by("pk")
                    if AutomaticProgramService._normalized_label(row.name) in normalized
                    or AutomaticProgramService._normalized_label(row.name_en) in normalized
                ),
                None,
            )
            self.assertIsNotNone(part, f"Missing catalog body-part alias for {part_key}")
            matching_ids.append(part.pk)
        return matching_ids

    def test_full_body_split_and_antagonist_layouts_resolve_in_requested_order(self):
        service = AutomaticProgramService()

        full_body, _ = service.build_session_targets(program_type="full_body", sessions=2)
        full_body_ids = [int(item["body_part"]) for item in full_body[0]["body_parts"]]
        self.assertEqual(full_body_ids, [part_id for key in FULL_BODY_PART_ORDER for part_id in self._body_part_id(key)])
        self.assertEqual(full_body_ids, [int(item["body_part"]) for item in full_body[1]["body_parts"]])

        for sessions, expected_days in SPLIT_DAY_PARTS.items():
            days, _ = service.build_session_targets(program_type="split", sessions=sessions)
            self.assertEqual(len(days), sessions)
            for index, expected_keys in enumerate(expected_days):
                expected_ids = [
                    part_id
                    for key in expected_keys
                    for part_id in self._body_part_id(key)
                ]
                self.assertEqual(
                    [int(item["body_part"]) for item in days[index]["body_parts"]],
                    expected_ids,
                    f"Split {sessions} day {index + 1}",
                )

        lower_pair_ids = {
            f"{AGONIST_ANTAGONIST_PAIRS[index][0]}:{AGONIST_ANTAGONIST_PAIRS[index][1]}"
            for index in AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES
        }
        for sessions in range(1, 8):
            antagonist_days, _ = service.build_session_targets(
                program_type="agonist_antagonist",
                sessions=sessions,
                seed="layout-test",
            )
            scheduled_ids = [
                pair["id"]
                for day in antagonist_days
                for pair in day["agonist_pairs"]
            ]
            self.assertTrue(lower_pair_ids.issubset(scheduled_ids))
            if sessions == 1:
                self.assertEqual(len(scheduled_ids), 4)
                self.assertEqual(len(antagonist_days[0]["omitted_agonist_pairs"]), 3)
            else:
                self.assertEqual(
                    set(scheduled_ids),
                    {
                        f"{first}:{second}"
                        for first, second in AGONIST_ANTAGONIST_PAIRS
                    },
                )
            for day_index, day in enumerate(antagonist_days):
                expected_ids = [
                    int(body_part_id)
                    for pair in day["agonist_pairs"]
                    for side in ("first_body_parts", "second_body_parts")
                    for body_part_id in pair[side]
                ]
                self.assertEqual(
                    [int(item["body_part"]) for item in day["body_parts"]],
                    expected_ids,
                    f"Agonist/antagonist session {sessions}, day {day_index + 1}",
                )
                self.assertEqual(
                    [entry["mode"] for entry in day["body_parts"]],
                    ["auto"] * len(day["body_parts"]),
                )

    def test_movement_split_patterns_follow_session_order(self):
        # Create the named movement categories if this isolated test database
        # does not have the seeded library rows.
        for name in ("هل دادن", "کشیدن", "پا", "بازو", "مرکزی بدن"):
            ExerciseMovementType.objects.get_or_create(name=name)
        service = AutomaticProgramService()

        push_pull, _ = service.build_session_targets(program_type="push_pull", sessions=4)
        self.assertEqual(
            [[AutomaticProgramService._lookup_pattern(key).pk for key in (
                "legs", "push" if index % 2 == 0 else "pull", "arms", "core"
            )] for index in range(4)],
            [[int(item["movement_pattern"]) for item in day["patterns"]] for day in push_pull],
        )
        for program_type, sessions, expected in (
            ("push_pull_legs", 3, (("pull", "arms", "core"), ("legs", "core"), ("push", "arms", "core"))),
            ("push_pull_legs", 4, (("pull",), ("legs", "core"), ("push",), ("arms",))),
            ("push_leg_pull_leg", 4, (("pull", "arms"), ("legs", "core"), ("push", "arms"), ("legs", "core"))),
        ):
            days, _ = service.build_session_targets(program_type=program_type, sessions=sessions)
            self.assertEqual(
                [[AutomaticProgramService._lookup_pattern(key).pk for key in keys] for keys in expected],
                [[int(item["movement_pattern"]) for item in day["patterns"]] for day in days],
                f"{program_type} with {sessions} sessions",
            )

    def test_priority_session_placement_matrix_and_fixed_method_save_validation(self):
        for sessions in range(1, 8):
            for priority_count in range(1, 4):
                with self.subTest(sessions=sessions, priority_count=priority_count):
                    indexes = AutomaticProgramService._priority_session_indexes(sessions, priority_count)
                    self.assertEqual(len(indexes), min(sessions, priority_count))
                    self.assertEqual(indexes, sorted(set(indexes)))
                    self.assertTrue(all(0 <= index < sessions for index in indexes))

        exercise = self.make_exercise("Fixed method saved", self.equipment_a)
        program_form = type(
            "ProgramFormStub",
            (),
            {"save": lambda _self, commit=False: WorkoutProgram(title="Fixed method program")},
        )()
        saved = GymProgramService().save_program(
            program_form=program_form,
            target_user=self.athlete,
            prescribed_by=self.coach,
            days_payload=[{
                "name": "Day 1",
                "items": [{
                    "exercise": exercise.pk,
                    "goal": "hypertrophy",
                    "training_method": ExerciseTrainingMethod.GVT,
                    "sets": "10",
                    "reps": "11",
                    "rest": "75",
                    "target_load_percent_1rm": "60",
                    "target_load_kg": "",
                }],
            }],
            generation_metadata={"algorithm_version": "rules-test", "seed": "save-seed"},
        )
        saved_item = saved.days.get().items.get()
        self.assertEqual(saved.generation_seed, "save-seed")
        self.assertEqual(saved_item.training_method, ExerciseTrainingMethod.GVT)
        self.assertEqual(str(saved_item.target_load_percent_1rm), "60.00")
        self.assertFalse(saved_item.target_load_kg)
        self.assertIn("GVT", saved_item.note)

        invalid_form = type(
            "ProgramFormStub",
            (),
            {"save": lambda _self, commit=False: WorkoutProgram(title="Invalid fixed method")},
        )()
        with self.assertRaises(ValidationError):
            GymProgramService().save_program(
                program_form=invalid_form,
                target_user=self.athlete,
                prescribed_by=self.coach,
                days_payload=[{
                    "name": "Day 1",
                    "items": [{
                        "exercise": exercise.pk,
                        "goal": "hypertrophy",
                        "training_method": ExerciseTrainingMethod.GVT,
                        "sets": "9",
                        "reps": "11",
                        "rest": "75",
                        "target_load_percent_1rm": "60",
                    }],
                }],
            )

        missing_catalog_form = type(
            "ProgramFormStub",
            (),
            {"save": lambda _self, commit=False: WorkoutProgram(title="Missing method catalog")},
        )()
        with self.assertRaises(ValidationError):
            GymProgramService().save_program(
                program_form=missing_catalog_form,
                target_user=self.athlete,
                prescribed_by=self.coach,
                days_payload=[{
                    "name": "Day 1",
                    "items": [{
                        "exercise": exercise.pk,
                        "goal": "unmapped-rule-goal",
                        "training_method": ExerciseTrainingMethod.PYRAMID,
                        "sets": "3",
                        "reps": "12+10+8+10",
                        "rest": "90",
                    }],
                }],
            )

    def generate(self, *, seed="stable", equipment_ids=None, abnormalities=None, template=None, training_goal=None):
        return AutomaticProgramService().generate(
            difficulty=self.difficulty,
            gender=None,
            abnormalities=abnormalities or [],
            sessions=1,
            movements=5,
            goal="general",
            session_muscle_targets=[{"patterns": [{"movement_pattern": self.pattern.pk, "count": 1}]}],
            athlete=self.athlete,
            seed=seed,
            equipment_ids=equipment_ids,
            template=template,
            training_goal=training_goal,
        )

    def test_explicit_equipment_filter_keeps_only_available_or_bodyweight_exercises(self):
        available = self.make_exercise("Available", self.equipment_a)
        available.required_equipment_types.add(self.equipment_a)
        unavailable = self.make_exercise("Unavailable", self.equipment_b)
        unavailable.required_equipment_types.add(self.equipment_b)
        bodyweight = self.make_exercise("Bodyweight", self.bodyweight)

        preview = self.generate(equipment_ids={self.equipment_a.pk})
        eligible = preview["metadata"]["eligible_exercise_count"]
        self.assertEqual(eligible, 2)
        self.assertIn(preview["days"][0]["items"][0]["exercise"], {available.pk, bodyweight.pk})
        self.assertNotEqual(preview["days"][0]["items"][0]["exercise"], unavailable.pk)

    def test_empty_equipment_selection_never_expands_to_equipped_movements(self):
        self.make_exercise("Needs dumbbell", self.equipment_a)
        bodyweight = self.make_exercise("No equipment", self.bodyweight)

        preview = self.generate(equipment_ids=set())

        self.assertEqual(preview["metadata"]["eligible_exercise_count"], 1)
        self.assertEqual(preview["days"][0]["items"][0]["exercise"], bodyweight.pk)

    def test_discouraged_and_suitable_anomaly_labels_change_the_selected_priority(self):
        discouraged = self.make_exercise("Discouraged high importance", self.equipment_a, importance=4)
        discouraged.discouraged_abnormalities.add(self.abnormality)
        suitable = self.make_exercise("Suitable", self.equipment_a, importance=3)
        suitable.suitable_abnormalities.add(self.abnormality)
        ordinary = self.make_exercise("Ordinary", self.equipment_a, importance=3)

        preview = self.generate(equipment_ids={self.equipment_a.pk}, abnormalities=[self.abnormality])

        self.assertEqual(preview["days"][0]["items"][0]["exercise"], suitable.pk)
        self.assertIn("ناهنجاری", preview["days"][0]["items"][0]["selection_reason"])
        self.assertTrue(ordinary.pk)
        self.assertTrue(discouraged.pk)

    def test_explicit_hard_exclusion_is_still_a_veto(self):
        blocked = self.make_exercise("Blocked", self.equipment_a, importance=5)
        blocked.excluded_abnormalities.add(self.abnormality)
        allowed = self.make_exercise("Allowed", self.equipment_a, importance=1)

        preview = self.generate(equipment_ids={self.equipment_a.pk}, abnormalities=[self.abnormality])

        self.assertEqual(preview["days"][0]["items"][0]["exercise"], allowed.pk)

    def test_template_goal_is_used_when_no_explicit_training_goal_is_given(self):
        template = ProgramTemplate.objects.create(
            owner=self.coach,
            title="Strength template",
            training_goal="strength",
            difficulty=self.difficulty,
            days_per_week=1,
            weeks=4,
        )
        self.make_exercise("Strength candidate", self.equipment_a)

        preview = self.generate(
            equipment_ids={self.equipment_a.pk},
            template=template,
            training_goal="hypertrophy",
        )

        self.assertEqual(preview["metadata"]["selected_training_goal"], "strength")
        self.assertEqual(preview["metadata"]["training_goal_source"], "template")
        self.assertEqual(preview["metadata"]["program_goal"], "strength")

    def test_same_seed_repeats_selection_and_different_seed_can_change_a_tie(self):
        candidates = [self.make_exercise(f"Tie {index}", self.equipment_a) for index in range(6)]
        same_seed_a = self.generate(seed="repeatable", equipment_ids={self.equipment_a.pk})
        same_seed_b = self.generate(seed="repeatable", equipment_ids={self.equipment_a.pk})
        self.assertEqual(same_seed_a["days"][0]["items"][0]["exercise"], same_seed_b["days"][0]["items"][0]["exercise"])
        selections = {
            self.generate(seed=f"seed-{index}", equipment_ids={self.equipment_a.pk})["days"][0]["items"][0]["exercise"]
            for index in range(12)
        }
        self.assertGreater(len(selections), 1)
        self.assertTrue(selections.issubset({item.pk for item in candidates}))

    def test_generated_items_keep_each_agonist_antagonist_pair_adjacent(self):
        antagonist_root = ExerciseBodyPart.objects.create(
            name="Rule hamstrings",
            name_en="Rule hamstrings",
        )
        first_a = self.make_exercise("Pair agonist one", self.equipment_a, body_part=self.body_root)
        second_a = self.make_exercise("Pair agonist two", self.equipment_a, body_part=self.body_root)
        antagonist = self.make_exercise("Pair antagonist", self.equipment_a, body_part=antagonist_root)
        priority_root = ExerciseBodyPart.objects.create(name="Rule priority leg")
        priority_first = ExerciseBodyPart.objects.create(
            name="Rule priority hamstring",
            parent=priority_root,
        )
        priority_second = ExerciseBodyPart.objects.create(name="Rule priority quadriceps")
        second_pair_first = self.make_exercise("Second pair first", self.equipment_a, body_part=priority_first)
        second_pair_second = self.make_exercise("Second pair second", self.equipment_a, body_part=priority_second)
        exercises = {
            item.pk: item
            for item in (first_a, second_a, antagonist, second_pair_first, second_pair_second)
        }

        ordered = AutomaticProgramService._order_session_items(
            [
                {"exercise": antagonist.pk, "_target_order": 0},
                {"exercise": first_a.pk, "_target_order": 1},
                {"exercise": second_a.pk, "_target_order": 2},
                {"exercise": second_pair_second.pk, "_target_order": 3},
                {"exercise": second_pair_first.pk, "_target_order": 4},
            ],
            exercises,
            agonist_pairs=[{
                "id": "quadriceps:hamstrings",
                "first_body_parts": [str(self.body_root.pk)],
                "second_body_parts": [str(antagonist_root.pk)],
            }, {
                "id": "hamstrings:quadriceps",
                "first_body_parts": [str(priority_first.pk)],
                "second_body_parts": [str(priority_second.pk)],
            }],
            priority_body_part_id=priority_root.pk,
            body_part_map={priority_first.pk: priority_first},
        )

        self.assertEqual(
            [item["exercise"] for item in ordered],
            [second_pair_first.pk, second_pair_second.pk, first_a.pk, antagonist.pk, second_a.pk],
        )
        self.assertEqual(
            [(item["agonist_pair_id"], item["agonist_pair_side"]) for item in ordered],
            [
                ("hamstrings:quadriceps", "agonist"),
                ("hamstrings:quadriceps", "antagonist"),
                ("quadriceps:hamstrings", "agonist"),
                ("quadriceps:hamstrings", "antagonist"),
                ("quadriceps:hamstrings", "agonist"),
            ],
        )

    def test_preview_reports_missing_antagonist_side_and_below_range_movement_count(self):
        antagonist_root = ExerciseBodyPart.objects.create(
            name="Rule unserved side",
            name_en="Rule unserved side",
        )
        exercise = self.make_exercise("Only agonist candidate", self.equipment_a, body_part=self.body_root)
        preview = AutomaticProgramService().generate(
            difficulty=self.difficulty,
            gender=None,
            abnormalities=[],
            sessions=1,
            movements=8,
            goal="general",
            session_muscle_targets=[{
                "name": "Paired day",
                "body_parts": [
                    {"body_part": str(self.body_root.pk), "count": 1, "mode": "manual"},
                    {"body_part": str(antagonist_root.pk), "count": 1, "mode": "manual"},
                ],
                "agonist_pairs": [{
                    "id": "quadriceps:hamstrings",
                    "first_body_parts": [str(self.body_root.pk)],
                    "second_body_parts": [str(antagonist_root.pk)],
                }],
            }],
            athlete=self.athlete,
            seed="missing-pair",
            equipment_ids={self.equipment_a.pk},
        )

        allocation = preview["metadata"]["movement_allocation"][0]
        self.assertEqual([item["exercise"] for item in preview["days"][0]["items"]], [exercise.pk])
        self.assertFalse(allocation["agonist_pairs"][0]["complete"])
        self.assertEqual(allocation["agonist_pairs"][0]["antagonist_movements"], 0)
        self.assertFalse(allocation["within_movement_range"])
        self.assertEqual(allocation["minimum"], MIN_MOVEMENTS_PER_SESSION)
        self.assertEqual(allocation["maximum"], MAX_MOVEMENTS_PER_SESSION)
        self.assertTrue(any("جفت quadriceps:hamstrings کامل نشد" in str(warning) for warning in preview["warnings"]))
        self.assertTrue(any("فقط 1 حرکت واجد شرایط" in str(warning) for warning in preview["warnings"]))

    def test_service_rejects_movement_cap_above_product_maximum(self):
        with self.assertRaises(ValidationError):
            AutomaticProgramService().generate(
                difficulty=self.difficulty,
                gender=None,
                abnormalities=[],
                sessions=1,
                movements=MAX_MOVEMENTS_PER_SESSION + 1,
                goal="general",
                athlete=self.athlete,
                equipment_ids=set(),
            )

    def test_saved_program_copy_preserves_seed_metadata_and_edited_prescriptions(self):
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            prescribed_by=self.coach,
            title="Original",
            algorithm_version="rule-v1",
            generation_seed="source-seed",
            generation_metadata={"algorithm_version": "rule-v1", "seed": "source-seed", "edited": True},
        )
        day = WorkoutProgramDay.objects.create(program=program, name="Day", order=1, notes="same day note")
        exercise = self.make_exercise("Copied exercise", self.equipment_a)
        WorkoutProgramExercise.objects.create(
            day=day,
            exercise=exercise,
            goal="hypertrophy",
            training_method=ExerciseTrainingMethod.FST_7,
            sets="7",
            reps="9",
            rest="30",
            note="coach edit",
            target_load_percent_1rm="60",
        )

        copied = GymProgramService().copy_program(
            program=program,
            target_user=self.athlete,
            prescribed_by=self.coach,
        )

        copied_item = copied.days.get().items.get()
        self.assertNotEqual(copied.pk, program.pk)
        self.assertEqual(copied.user_id, self.athlete.pk)
        self.assertEqual(copied.generation_seed, "source-seed")
        self.assertEqual(copied.algorithm_version, "rule-v1")
        self.assertEqual(copied.generation_metadata["copied_from_program_id"], program.pk)
        self.assertEqual(copied.generation_metadata["copied_from_seed"], "source-seed")
        self.assertEqual(copied_item.training_method, ExerciseTrainingMethod.FST_7)
        self.assertEqual(copied_item.sets, "7")
        self.assertEqual(copied_item.reps, "9")
        self.assertEqual(copied_item.rest, "30")
        self.assertEqual(copied_item.note, "coach edit")
        self.assertEqual(str(copied_item.target_load_percent_1rm), "60.00")
