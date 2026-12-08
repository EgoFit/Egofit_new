from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from account.models import PsychologicalTestResult, User
from account.psychometric_data import get_definition
from account.services.psych_test_service import PsychTestService


def answers_with_total(total, question_count, max_item=3):
    """Build a deterministic raw answer vector with the requested sum."""
    answers = []
    for _ in range(question_count):
        value = min(max_item, total)
        answers.append(value)
        total -= value
    if total:
        raise AssertionError("Requested total exceeds the instrument maximum.")
    return answers


def answer_payload(values):
    """Match the independent radio-group field names rendered by the quiz."""
    return {f"answer_{index}": str(value) for index, value in enumerate(values)}


class PHQ9ScoringScenarios(SimpleTestCase):
    def test_ten_phq9_score_profiles(self):
        definition = get_definition("phq9")
        scenarios = (
            (0, "minimal"),
            (4, "minimal"),
            (5, "mild"),
            (9, "mild"),
            (10, "moderate"),
            (14, "moderate"),
            (15, "moderately_severe"),
            (19, "moderately_severe"),
            (20, "severe"),
            (27, "severe"),
        )
        for expected_score, expected_band in scenarios:
            with self.subTest(score=expected_score):
                result = PsychTestService().score(
                    definition, answers_with_total(expected_score, definition["question_count"])
                )
                self.assertEqual(result["total_score"], expected_score)
                self.assertEqual(result["max_score"], 27)
                self.assertEqual(result["band"]["key"], expected_band)
                self.assertEqual(result["critical_flag"], expected_score == 27)
                self.assertEqual(result["is_concerning"], expected_score >= 10)

    def test_phq9_self_harm_item_sets_critical_flag_without_changing_sum_logic(self):
        answers = [0] * 8 + [1]
        result = PsychTestService().score(get_definition("phq9"), answers)
        self.assertEqual(result["total_score"], 1)
        self.assertEqual(result["band"]["key"], "minimal")
        self.assertTrue(result["critical_flag"])
        self.assertTrue(result["is_concerning"])


class GAD7ScoringScenarios(SimpleTestCase):
    def test_ten_gad7_score_profiles(self):
        definition = get_definition("gad7")
        scenarios = (
            (0, "minimal"),
            (4, "minimal"),
            (5, "mild"),
            (7, "mild"),
            (9, "mild"),
            (10, "moderate"),
            (12, "moderate"),
            (14, "moderate"),
            (15, "severe"),
            (21, "severe"),
        )
        for expected_score, expected_band in scenarios:
            with self.subTest(score=expected_score):
                result = PsychTestService().score(
                    definition, answers_with_total(expected_score, definition["question_count"])
                )
                self.assertEqual(result["total_score"], expected_score)
                self.assertEqual(result["max_score"], 21)
                self.assertEqual(result["band"]["key"], expected_band)
                self.assertFalse(result["critical_flag"])
                self.assertEqual(result["is_concerning"], expected_score >= 10)


class PsychTestSubmissionFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(phone="09120000441", fullname="psych_test_user")
        self.client.force_login(self.user)

    def test_phq9_page_renders_nine_questions_and_submission_is_scored_and_saved(self):
        response = self.client.get(reverse("register:profile_psych_test_take", args=["phq9"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-question-count="9"')
        self.assertContains(response, "psych-test-take.js")
        self.assertEqual(response.content.decode().count("data-quiz-question"), 9)
        for index in range(9):
            self.assertIn(f'name="answer_{index}"', response.content.decode())

        response = self.client.post(
            reverse("register:profile_psych_test_take", args=["phq9"]),
            answer_payload([1] * 9),
        )
        self.assertRedirects(response, reverse("register:profile_psych_tests"))
        result = PsychologicalTestResult.objects.get(user=self.user, test_key="phq9")
        self.assertEqual((result.total_score, result.max_score, result.band_key), (9, 27, "mild"))

    def test_gad7_page_renders_seven_questions_and_submission_is_scored_and_saved(self):
        response = self.client.get(reverse("register:profile_psych_test_take", args=["gad7"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-question-count="7"')
        self.assertEqual(response.content.decode().count("data-quiz-question"), 7)

        response = self.client.post(
            reverse("register:profile_psych_test_take", args=["gad7"]),
            answer_payload([2] * 7),
        )
        self.assertRedirects(response, reverse("register:profile_psych_tests"))
        result = PsychologicalTestResult.objects.get(user=self.user, test_key="gad7")
        self.assertEqual((result.total_score, result.max_score, result.band_key), (14, 21, "moderate"))

    def test_indexed_form_answers_submit_and_save_for_all_four_instruments(self):
        for test_key in ("asrs", "phq9", "gad7", "pss10"):
            with self.subTest(test_key=test_key):
                definition = get_definition(test_key)
                values = ["0"] * definition["question_count"]
                response = self.client.post(
                    reverse("register:profile_psych_test_take", args=[test_key]),
                    answer_payload(values),
                )

                self.assertRedirects(response, reverse("register:profile_psych_tests"))
                result = PsychologicalTestResult.objects.get(user=self.user, test_key=test_key)
                self.assertEqual(result.answers, [0] * definition["question_count"])

    def test_missing_answers_are_rejected_without_creating_a_result(self):
        response = self.client.post(
            reverse("register:profile_psych_test_take", args=["gad7"]),
            answer_payload([1] * 6),
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form_errors"])
        self.assertEqual(response.context["submitted_answers"], ["1"] * 6 + [""])
        self.assertFalse(PsychologicalTestResult.objects.filter(user=self.user).exists())

    def test_out_of_range_answers_are_rejected(self):
        with self.assertRaises(ValidationError):
            PsychTestService().submit(self.user, "phq9", ["4"] + ["0"] * 8)
        self.assertFalse(PsychologicalTestResult.objects.filter(user=self.user).exists())

    def test_dashboard_shows_all_available_tests_and_empty_history(self):
        response = self.client.get(reverse("register:profile_psych_tests"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="psych-dashboard"')
        for test_key in ("phq9", "gad7", "pss10", "asrs"):
            self.assertContains(response, f'data-testid="psych-test-card-{test_key}"')
        self.assertContains(response, 'data-testid="psych-history-empty"')
        self.assertContains(response, "انجام آزمون")

    def test_dashboard_renders_saved_score_band_and_history(self):
        PsychTestService().submit(self.user, "gad7", ["2"] * 7)

        response = self.client.get(reverse("register:profile_psych_tests"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="psych-test-card-gad7"')
        self.assertContains(response, "14")
        self.assertContains(response, "21")
        self.assertContains(response, "متوسط")
        self.assertContains(response, "آخرین نتیجه")
        self.assertContains(response, "تاریخچه نتایج")
        self.assertNotContains(response, "پیگیری فوری")
        self.assertNotContains(response, 'data-testid="psych-history-empty"')

    def test_phq9_and_gad7_first_questions_render_as_readable_legend_content(self):
        expected_first_questions = {
            "phq9": "بی‌علاقگی یا لذت نبردن از انجام کارها",
            "gad7": "احساس عصبانیت، اضطراب یا بی‌قراری",
        }
        for test_key, first_question in expected_first_questions.items():
            with self.subTest(test_key=test_key):
                response = self.client.get(
                    reverse("register:profile_psych_test_take", args=[test_key])
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'class="psych-question__text"')
                self.assertContains(response, first_question)
