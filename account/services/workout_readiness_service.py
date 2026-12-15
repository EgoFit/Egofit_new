from __future__ import annotations

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.models import DailyMoodEntry, WorkoutDayReadinessDecision
from account.services.gym_program_service import GymProgramService
from account.services.training_periodization_service import TrainingPeriodizationService


class WorkoutReadinessService:
    """Apply a same-day, athlete-approved set reduction without editing a prescription."""

    @staticmethod
    def is_mood_eligible(user, *, on_date=None) -> bool:
        entry_date = on_date or timezone.localdate()
        entry = DailyMoodEntry.objects.filter(
            user=user,
            entry_date=entry_date,
        ).only(
            "anxiety_score",
            "fatigue_score",
            "sleep_quality_score",
            "motivation_score",
        ).first()
        if entry is None:
            return False
        scores = (
            entry.anxiety_score,
            entry.fatigue_score,
            entry.sleep_quality_score,
            entry.motivation_score,
        )
        if any(score is None for score in scores):
            return False
        return (
            entry.anxiety_score > 7
            and entry.fatigue_score > 7
            and entry.sleep_quality_score < 6
            and entry.motivation_score < 6
        )

    @staticmethod
    def get_decision(day, *, on_date=None):
        decision_date = on_date or timezone.localdate()
        return WorkoutDayReadinessDecision.objects.filter(
            day=day,
            decision_date=decision_date,
        ).first()

    @classmethod
    def record_decision(cls, *, user, day, decision, on_date=None):
        decision_date = on_date or timezone.localdate()
        valid_decisions = {choice for choice, _label in WorkoutDayReadinessDecision.Decision.choices}
        if decision not in valid_decisions:
            raise ValidationError({"decision": _("انتخاب ثبت‌شده معتبر نیست.")})
        if day.program.user_id != user.pk:
            raise ValidationError({"day": _("این جلسه برای حساب شما در دسترس نیست.")})
        existing = cls.get_decision(day, on_date=decision_date)
        if existing is not None:
            if existing.decision == decision:
                return existing
            raise ValidationError({"decision": _("انتخاب شما برای این جلسه و امروز قبلاً ثبت شده است.")})
        if not cls.is_mood_eligible(user, on_date=decision_date):
            raise ValidationError({"decision": _("برای امروز پیشنهاد تعدیل برنامه‌ای وجود ندارد.")})
        saved, created = WorkoutDayReadinessDecision.objects.get_or_create(
            day=day,
            decision_date=decision_date,
            defaults={"decision": decision},
        )
        if not created and saved.decision != decision:
            raise ValidationError({"decision": _("انتخاب شما برای این جلسه و امروز قبلاً ثبت شده است.")})
        return saved

    @staticmethod
    def raw_sets(item, slot):
        if slot == "main":
            return item.sets
        if slot == "superset":
            return item.superset_sets or item.sets
        if slot == "third":
            return item.third_sets or item.sets
        raise ValueError("Unknown workout movement slot")

    @classmethod
    def effective_sets(cls, program, item, slot, *, decision=None, at=None):
        effective_date = at or timezone.localdate()
        sets_value = TrainingPeriodizationService.active_sets(
            program,
            cls.raw_sets(item, slot),
            item=item,
            at=effective_date,
        )
        if not (
            decision
            and decision.decision == WorkoutDayReadinessDecision.Decision.ACCEPTED
            and decision.decision_date == effective_date
        ):
            return str(sets_value or "")

        low, high = GymProgramService._range_from_text(sets_value)
        if low is None or high is None:
            return str(sets_value or "")
        reduction = 2 if high >= 4 else 1 if low >= 2 else 0
        if reduction == 0:
            return str(sets_value or "")
        reduced_low = max(1, low - reduction)
        reduced_high = max(reduced_low, high - reduction)
        return str(reduced_low) if reduced_low == reduced_high else f"{reduced_low}–{reduced_high}"
