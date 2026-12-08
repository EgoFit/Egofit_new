from __future__ import annotations

import logging
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.models import AthleteHealthAlert, PsychTestSuggestionState, PsychologicalTestResult
from account.models import DailyMoodEntry
from account.psychometric_data import PSYCH_TESTS, get_definition
from account.services.health_alert_service import HealthAlertService


logger = logging.getLogger(__name__)


class PsychTestService:
    """Validate, score and share the standardized psychometric self-tests."""

    # Suggest a recurring test when the last submission is older than this.
    SUGGESTION_INTERVAL_DAYS = 30
    # "Not now" hides the suggestion for two weeks.
    SUGGESTION_MUTE_DAYS = 14
    # Mirror trend alerts: don't re-notify the same recipient within this window.
    ALERT_REPEAT_DAYS = 14
    MOOD_SIGNAL_DAYS = 7
    MOOD_SIGNAL_MIN_ENTRIES = 3
    MOOD_BURDEN_MIN_SIGNS_PER_DAY = 3

    # ---------------------------------------------------------------- scoring

    def score(self, definition: dict, answers: list[int]) -> dict:
        """Compute total score, band, screen and follow-up flags for raw answers."""
        scoring = definition["scoring"]
        max_item = scoring["max_item"]
        reverse_items = set(scoring["reverse_items"])
        critical_items = set(scoring["critical_items"])

        total = 0
        for index, value in enumerate(answers, start=1):
            total += (max_item - value) if index in reverse_items else value
        critical_flag = any(answers[index - 1] > 0 for index in critical_items)

        if definition["band_kind"] == "screen":
            thresholds = scoring["asrs_thresholds"] or ()
            positive_count = sum(1 for value, threshold in zip(answers, thresholds) if value >= threshold)
            screen_positive = positive_count >= (scoring["screen_positive_count"] or 0)
            band_key = "positive" if screen_positive else "negative"
            band = next(band for band in definition["bands"] if band["key"] == band_key)
        else:
            screen_positive = None
            band = next(band for band in definition["bands"] if band["min"] <= total <= band["max"])

        is_concerning = band["rank"] >= definition["concerning_rank"] or critical_flag
        return {
            "total_score": total,
            "max_score": max_item * len(answers),
            "band": band,
            "screen_positive": screen_positive,
            "critical_flag": critical_flag,
            "is_concerning": is_concerning,
        }

    # -------------------------------------------------------------- validation

    def clean_answers(self, definition: dict, raw_answers) -> list[int]:
        """Coerce submitted answer values to ints and validate them in order."""
        max_item = definition["scoring"]["max_item"]
        if not isinstance(raw_answers, (list, tuple)) or len(raw_answers) != definition["question_count"]:
            raise ValidationError(_("لطفاً به همهٔ سؤال‌ها پاسخ دهید."))
        answers: list[int] = []
        for position, raw in enumerate(raw_answers, start=1):
            try:
                value = int(str(raw).strip())
            except (TypeError, ValueError):
                raise ValidationError(_("پاسخ سؤال {position} معتبر نیست.").format(position=position))
            if not 0 <= value <= max_item:
                raise ValidationError(
                    _("پاسخ سؤال {position} باید بین ۰ و {max_item} باشد.").format(
                        position=position, max_item=max_item
                    )
                )
            answers.append(value)
        return answers

    # -------------------------------------------------------------- submission

    def submit(self, user, test_key: str, raw_answers) -> PsychologicalTestResult:
        """Score and store a submission; alert staff when the result is concerning."""
        definition = get_definition(test_key)
        if definition is None:
            raise ValidationError(_("آزمون مورد نظر یافت نشد."))
        answers = self.clean_answers(definition, raw_answers)
        scored = self.score(definition, answers)
        band = scored["band"]
        with transaction.atomic():
            result = PsychologicalTestResult.objects.create(
                user=user,
                test_key=test_key,
                answers=answers,
                total_score=scored["total_score"],
                max_score=scored["max_score"],
                band_key=band["key"],
                band_label=str(band["label"]),
                screen_positive=scored["screen_positive"],
                critical_flag=scored["critical_flag"],
                is_concerning=scored["is_concerning"],
            )
            if result.is_concerning:
                self._share_result(user, result, definition)
        return result

    def _share_result(self, athlete, result: PsychologicalTestResult, definition: dict) -> None:
        """Notify admins/coach about a concerning result (deduplicated per window)."""
        changes = [
            {
                "test_key": result.test_key,
                "label": definition["short_title"],
                "score": result.total_score,
                "max_score": result.max_score,
                "band_label": result.band_label,
                "critical": result.critical_flag,
                "screen_positive": result.screen_positive,
                "taken_at": result.taken_at.isoformat(),
            }
        ]
        recipients = HealthAlertService.collect_recipients(athlete)
        today = timezone.localdate()
        cutoff = timezone.now() - timedelta(days=self.ALERT_REPEAT_DAYS)
        for recipient in recipients:
            recent_alert = (
                AthleteHealthAlert.objects.filter(
                    recipient=recipient,
                    athlete=athlete,
                    source=result.test_key,
                    created_at__gte=cutoff,
                )
                .order_by("-created_at", "-id")
                .first()
            )
            if recent_alert is not None:
                if recent_alert.changes != changes:
                    recent_alert.changes = changes
                    recent_alert.save(update_fields=["changes"])
                continue
            alert, created = AthleteHealthAlert.objects.get_or_create(
                recipient=recipient,
                athlete=athlete,
                observed_date=today,
                source=result.test_key,
                defaults={"changes": changes},
            )
            if not created and alert.changes != changes:
                alert.changes = changes
                alert.save(update_fields=["changes"])
            elif created:
                transaction.on_commit(lambda alert_id=alert.pk: HealthAlertService.schedule_push(alert_id))

    # ------------------------------------------------------------- suggestions

    def get_suggestions(self, user, *, mood_only=False) -> list[dict]:
        """Suggest tests from repeated mood signals, respecting history and dismissals."""
        today = timezone.localdate()
        muted = {
            state.test_key: state.muted_until
            for state in PsychTestSuggestionState.objects.filter(user=user)
            if state.muted_until and state.muted_until >= today
        }
        latest_dates = {
            row["test_key"]: row["latest"]
            for row in PsychologicalTestResult.objects.filter(user=user)
            .values("test_key")
            .annotate(latest=Max("observed_date"))
        }
        window_start = today - timedelta(days=self.MOOD_SIGNAL_DAYS - 1)
        recent_mood = list(
            DailyMoodEntry.objects.filter(user=user, entry_date__gte=window_start, entry_date__lte=today)
            .order_by("-entry_date", "-id")[:self.MOOD_SIGNAL_DAYS]
        )
        anxiety_signal = sum(entry.anxiety_score >= 7 for entry in recent_mood) >= self.MOOD_SIGNAL_MIN_ENTRIES

        def has_high_burden(entry):
            signs = (
                entry.anxiety_score >= 7,
                entry.fatigue_score is not None and entry.fatigue_score >= 7,
                entry.sleep_quality_score <= 3,
                entry.motivation_score <= 3,
                entry.training_satisfaction_score <= 3,
                entry.training_readiness_score is not None and entry.training_readiness_score <= 3,
                entry.muscle_soreness_score is not None and entry.muscle_soreness_score >= 7,
            )
            return sum(signs) >= self.MOOD_BURDEN_MIN_SIGNS_PER_DAY

        depression_signal = sum(has_high_burden(entry) for entry in recent_mood) >= self.MOOD_SIGNAL_MIN_ENTRIES
        signal_reasons = {}
        if anxiety_signal:
            signal_reasons["gad7"] = _("امتیاز اضطراب در چند ثبت اخیر بالا بوده است؛ این غربالگری کوتاه می‌تواند به بررسی دقیق‌تر کمک کند.")
        if depression_signal:
            signal_reasons["phq9"] = _("در چند ثبت اخیر، چند شاخص مانند اضطراب، خستگی، خواب و آمادگی هم‌زمان وضعیت نامطلوبی داشته‌اند؛ این غربالگری کوتاه می‌تواند به بررسی دقیق‌تر کمک کند.")

        suggestions = []
        for test_key, definition in PSYCH_TESTS.items():
            if not definition["suggestible"] or test_key in muted:
                continue
            if mood_only and test_key not in signal_reasons:
                continue
            latest_date = latest_dates.get(test_key)
            if latest_date is not None and (today - latest_date).days < self.SUGGESTION_INTERVAL_DAYS:
                continue
            suggestion = dict(definition)
            suggestion["reason"] = signal_reasons.get(test_key) or (
                _("آخرین نتیجهٔ شما بیش از یک ماه گذشته است؛ یک بار دیگر امتحان کنید.")
                if latest_date is not None
                else _("برای شناخت بهتر وضعیت خود، این آزمون کوتاه را انجام دهید.")
            )
            suggestion["mood_triggered"] = test_key in signal_reasons
            suggestions.append(suggestion)
        return suggestions

    def mute_suggestion(self, user, test_key: str) -> PsychTestSuggestionState:
        """Hide a test suggestion for the mute window."""
        definition = get_definition(test_key)
        if definition is None:
            raise ValidationError(_("آزمون مورد نظر یافت نشد."))
        state, _ = PsychTestSuggestionState.objects.update_or_create(
            user=user,
            test_key=test_key,
            defaults={"muted_until": timezone.localdate() + timedelta(days=self.SUGGESTION_MUTE_DAYS)},
        )
        return state

    # ---------------------------------------------------------------- contexts

    def get_latest_results(self, user) -> dict[str, PsychologicalTestResult]:
        latest: dict[str, PsychologicalTestResult] = {}
        for result in PsychologicalTestResult.objects.filter(user=user).order_by("-taken_at", "-id"):
            latest.setdefault(result.test_key, result)
        return latest

    def get_results_for_admin(self, user, *, limit: int = 12):
        return list(PsychologicalTestResult.objects.filter(user=user).order_by("-taken_at", "-id")[:limit])

    def get_dashboard_context(self, user) -> dict:
        latest_results = self.get_latest_results(user)
        tests = []
        for test_key, definition in PSYCH_TESTS.items():
            test = dict(definition)
            test["latest_result"] = latest_results.get(test_key)
            tests.append(test)
        return {
            "psych_tests": tests,
            "psych_history": list(
                PsychologicalTestResult.objects.filter(user=user).order_by("-taken_at", "-id")[:20]
            ),
            "psych_suggestions": self.get_suggestions(user),
        }
