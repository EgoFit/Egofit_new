from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.models import TrainingAdjustmentRecommendation
from account.portal_mixins import is_coach_only


class TrainingRecommendationReviewService:
    """Queries and audited decisions for coach progression recommendations."""

    APPROVED_STATUSES = (
        TrainingAdjustmentRecommendation.Status.ACCEPTED,
        TrainingAdjustmentRecommendation.Status.EDITED,
    )

    @staticmethod
    def visible_queryset(staff_user, *, coach_scope=None):
        queryset = TrainingAdjustmentRecommendation.objects.all()
        coach_scope = is_coach_only(staff_user) if coach_scope is None else coach_scope
        if coach_scope:
            queryset = queryset.filter(
                user__coach=staff_user,
                user__is_active=True,
                user__is_admin=False,
                user__is_coach=False,
            )
        return queryset

    @classmethod
    def pending_group_queryset(cls, staff_user, *, coach_scope=None):
        """Return one latest pending row for each athlete/exercise/slot group."""
        pending = cls.visible_queryset(staff_user, coach_scope=coach_scope).filter(
            status=TrainingAdjustmentRecommendation.Status.PENDING
        )
        latest_in_group = pending.filter(
            user_id=OuterRef("user_id"),
            exercise_id=OuterRef("exercise_id"),
            slot=OuterRef("slot"),
            recommendation_type=OuterRef("recommendation_type"),
        ).order_by("-created_at", "-pk")
        count_in_group = (
            pending.filter(
                user_id=OuterRef("user_id"),
                exercise_id=OuterRef("exercise_id"),
                slot=OuterRef("slot"),
                recommendation_type=OuterRef("recommendation_type"),
            )
            .order_by()
            .values("user_id")
            .annotate(group_count=Count("pk"))
            .values("group_count")[:1]
        )
        return (
            pending.annotate(
                latest_group_id=Subquery(latest_in_group.values("pk")[:1]),
                group_pending_count=Subquery(count_in_group),
            )
            .filter(pk=F("latest_group_id"))
            .select_related("user", "exercise", "source_session", "reviewed_by")
            .order_by("-created_at", "-pk")
        )

    @classmethod
    def pending_group_records(cls, staff_user, recommendation, *, coach_scope=None):
        return (
            cls.visible_queryset(staff_user, coach_scope=coach_scope)
            .filter(
                status=TrainingAdjustmentRecommendation.Status.PENDING,
                user_id=recommendation.user_id,
                exercise_id=recommendation.exercise_id,
                slot=recommendation.slot,
                recommendation_type=recommendation.recommendation_type,
            )
            .select_related("user", "exercise", "source_session", "reviewed_by")
            .order_by("-created_at", "-pk")
        )

    @classmethod
    @transaction.atomic
    def review(
        cls,
        *,
        staff_user,
        recommendation_id,
        status,
        reviewed_load,
        coach_note,
        coach_scope=None,
    ):
        allowed = {
            TrainingAdjustmentRecommendation.Status.ACCEPTED,
            TrainingAdjustmentRecommendation.Status.EDITED,
            TrainingAdjustmentRecommendation.Status.REJECTED,
        }
        if status not in allowed:
            raise ValidationError({"status": _("وضعیت بازبینی معتبر نیست.")})

        recommendation = (
            cls.visible_queryset(staff_user, coach_scope=coach_scope)
            .select_for_update()
            .filter(pk=recommendation_id)
            .first()
        )
        if recommendation is None:
            raise TrainingAdjustmentRecommendation.DoesNotExist
        is_automatic_override = (
            recommendation.decision_source == TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION
            and recommendation.status in cls.APPROVED_STATUSES
            and recommendation.applied_to_program_id is None
        )
        if recommendation.status != TrainingAdjustmentRecommendation.Status.PENDING and not is_automatic_override:
            raise ValidationError({"status": _("این پیشنهاد قبلاً از صف بازبینی خارج شده است.")})
        if is_automatic_override and status == TrainingAdjustmentRecommendation.Status.ACCEPTED:
            raise ValidationError({"status": _("برای تغییر تأیید خودکار، بار را اصلاح یا پیشنهاد را رد کنید.")})

        if is_automatic_override:
            pending_group = [recommendation]
        else:
            pending_group = list(
                cls.pending_group_records(staff_user, recommendation, coach_scope=coach_scope)
                .select_for_update()
            )
            if not pending_group or pending_group[0].pk != recommendation.pk:
                raise ValidationError({"status": _("پیشنهاد جدیدتری برای این حرکت وجود دارد؛ صف را تازه‌سازی کنید.")})

        is_deload = recommendation.recommendation_type == TrainingAdjustmentRecommendation.RecommendationType.DELOAD
        is_rep_progression = (
            isinstance(recommendation.evidence, dict)
            and recommendation.evidence.get("progression_strategy") == "add_reps_before_load"
        )
        load_optional = is_deload or (
            is_rep_progression and status == TrainingAdjustmentRecommendation.Status.ACCEPTED
        )
        if status == TrainingAdjustmentRecommendation.Status.EDITED and reviewed_load is None and not is_deload:
            raise ValidationError({"reviewed_load_kg": _("برای ثبت نسخهٔ اصلاح‌شده، بار موردنظر را وارد کنید.")})
        if status == TrainingAdjustmentRecommendation.Status.ACCEPTED and reviewed_load is None:
            reviewed_load = recommendation.suggested_load_kg
        if status in cls.APPROVED_STATUSES and not load_optional and (reviewed_load is None or reviewed_load <= 0):
            raise ValidationError({"reviewed_load_kg": _("برای استفاده در برنامهٔ بعدی، بار نهایی باید بیشتر از صفر باشد.")})
        if is_deload and status in cls.APPROVED_STATUSES and reviewed_load is None:
            reviewed_load = recommendation.suggested_load_kg
        if status == TrainingAdjustmentRecommendation.Status.REJECTED:
            reviewed_load = None
        if len(coach_note) > 2000:
            raise ValidationError({"coach_note": _("یادداشت مربی نباید بیشتر از ۲۰۰۰ نویسه باشد.")})

        reviewed_at = timezone.now()
        recommendation.status = status
        recommendation.reviewed_load_kg = reviewed_load
        recommendation.reviewed_by = staff_user
        recommendation.reviewed_at = reviewed_at
        recommendation.coach_note = coach_note
        recommendation.decision_source = (
            TrainingAdjustmentRecommendation.DecisionSource.STAFF_OVERRIDE
            if is_automatic_override
            else TrainingAdjustmentRecommendation.DecisionSource.STAFF
        )
        recommendation.save(
            update_fields=[
                "status",
                "reviewed_load_kg",
                "reviewed_by",
                "reviewed_at",
                "coach_note",
                "decision_source",
            ]
        )

        older_ids = [item.pk for item in pending_group[1:]]
        if older_ids:
            cls.visible_queryset(staff_user, coach_scope=coach_scope).filter(pk__in=older_ids).update(
                status=TrainingAdjustmentRecommendation.Status.SUPERSEDED,
                superseded_by=recommendation,
                reviewed_by=staff_user,
                reviewed_at=reviewed_at,
                decision_source=TrainingAdjustmentRecommendation.DecisionSource.STAFF,
            )
        return recommendation, len(older_ids)

    @classmethod
    @transaction.atomic
    def auto_approve(cls, *, recommendation_id):
        from account.services.training_recommendation_automation_service import (
            TrainingRecommendationAutomationService,
        )

        recommendation = (
            TrainingAdjustmentRecommendation.objects.select_for_update()
            .select_related(
                "user",
                "exercise",
                "exercise__equipment_type",
                "exercise__pressure_type",
                "source_session",
            )
            .filter(pk=recommendation_id)
            .first()
        )
        if recommendation is None or not TrainingRecommendationAutomationService.is_eligible(recommendation):
            return False

        pending_group = list(
            TrainingAdjustmentRecommendation.objects.select_for_update()
            .filter(
                status=TrainingAdjustmentRecommendation.Status.PENDING,
                user_id=recommendation.user_id,
                exercise_id=recommendation.exercise_id,
                slot=recommendation.slot,
                recommendation_type=recommendation.recommendation_type,
            )
            .order_by("-created_at", "-pk")
        )
        if not pending_group or pending_group[0].pk != recommendation.pk:
            return False

        now = timezone.now()
        recommendation.status = TrainingAdjustmentRecommendation.Status.ACCEPTED
        recommendation.reviewed_load_kg = recommendation.suggested_load_kg
        recommendation.reviewed_by = None
        recommendation.reviewed_at = now
        recommendation.auto_approved_at = now
        recommendation.auto_approval_policy_version = TrainingRecommendationAutomationService.POLICY_VERSION
        recommendation.decision_source = TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION
        recommendation.coach_note = _(
            "این افزایش بار به‌صورت خودکار با قواعد محافظه‌کارانهٔ %(policy)s تأیید شد؛ "
            "پیش از مصرف در برنامهٔ بعدی امکان اصلاح یا رد آن وجود دارد."
        ) % {"policy": TrainingRecommendationAutomationService.POLICY_VERSION}
        recommendation.save(
            update_fields=[
                "status",
                "reviewed_load_kg",
                "reviewed_by",
                "reviewed_at",
                "auto_approved_at",
                "auto_approval_policy_version",
                "decision_source",
                "coach_note",
            ]
        )

        older_ids = [item.pk for item in pending_group[1:]]
        if older_ids:
            TrainingAdjustmentRecommendation.objects.filter(pk__in=older_ids).update(
                status=TrainingAdjustmentRecommendation.Status.SUPERSEDED,
                superseded_by=recommendation,
                reviewed_by=None,
                reviewed_at=now,
                decision_source=TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION,
                auto_approval_policy_version=TrainingRecommendationAutomationService.POLICY_VERSION,
            )
        return True

    @classmethod
    @transaction.atomic
    def review_session(
        cls,
        *,
        staff_user,
        recommendation_id,
        decisions,
        coach_note,
        coach_scope=None,
    ):
        """Save every current movement decision from one workout as one transaction."""
        anchor = (
            cls.visible_queryset(staff_user, coach_scope=coach_scope)
            .select_for_update()
            .filter(pk=recommendation_id)
            .first()
        )
        if anchor is None:
            raise TrainingAdjustmentRecommendation.DoesNotExist
        if anchor.status != TrainingAdjustmentRecommendation.Status.PENDING:
            raise ValidationError({"status": _("این جلسه قبلاً از صف بازبینی خارج شده است؛ صف را تازه‌سازی کنید.")})

        session_recommendations = list(
            cls.pending_group_queryset(staff_user, coach_scope=coach_scope)
            .filter(user_id=anchor.user_id, source_session_id=anchor.source_session_id)
            .order_by("pk")
        )
        current_ids = {item.pk for item in session_recommendations}
        submitted_ids = {int(pk) for pk in decisions}
        if anchor.pk not in current_ids or submitted_ids != current_ids:
            raise ValidationError({"status": _("پیشنهادهای این جلسه تغییر کرده‌اند؛ صفحه را تازه‌سازی و دوباره بازبینی کنید.")})

        results = []
        merged_count = 0
        for item in session_recommendations:
            decision = decisions[item.pk]
            action = decision.get("action")
            reviewed_load = decision.get("reviewed_load")
            if action == "reject":
                status = TrainingAdjustmentRecommendation.Status.REJECTED
                reviewed_load = None
            elif action == "approve":
                suggested = item.suggested_load_kg
                expected_load = suggested if suggested is not None else item.baseline_load_kg
                status = (
                    TrainingAdjustmentRecommendation.Status.ACCEPTED
                    if reviewed_load == expected_load
                    else TrainingAdjustmentRecommendation.Status.EDITED
                )
            else:
                raise ValidationError({"status": _("تصمیم یکی از حرکت‌های جلسه معتبر نیست.")})

            reviewed, merged = cls.review(
                staff_user=staff_user,
                recommendation_id=item.pk,
                status=status,
                reviewed_load=reviewed_load,
                coach_note=coach_note,
                coach_scope=coach_scope,
            )
            results.append(reviewed)
            merged_count += merged
        return results, merged_count

    @classmethod
    def lock_applicable_recommendations(cls, *, athlete, recommendation_ids, program=None):
        """Lock and validate approved recommendations embedded in a signed preview."""
        ids = list(dict.fromkeys(int(value) for value in recommendation_ids))
        if not ids:
            return []
        queryset = TrainingAdjustmentRecommendation.objects.select_for_update().filter(
            pk__in=ids,
            user=athlete,
            status__in=cls.APPROVED_STATUSES,
        )
        if program and program.pk:
            queryset = queryset.filter(Q(applied_to_program__isnull=True) | Q(applied_to_program=program))
        else:
            queryset = queryset.filter(applied_to_program__isnull=True)
        rows = list(queryset.order_by("pk"))
        if len(rows) != len(ids):
            raise ValidationError(
                _("یکی از پیشنهادهای تأییدشدهٔ پیش‌نمایش تغییر کرده یا قبلاً در برنامه‌ای مصرف شده است؛ برنامه را دوباره تولید کنید.")
            )
        if any(
            item.recommendation_type != TrainingAdjustmentRecommendation.RecommendationType.DELOAD
            and not (
                isinstance(item.evidence, dict)
                and item.evidence.get("progression_strategy") == "add_reps_before_load"
            )
            and (item.reviewed_load_kg is None or item.reviewed_load_kg <= 0)
            for item in rows
        ):
            raise ValidationError(_("بار تأییدشدهٔ یکی از پیشنهادها معتبر نیست؛ برنامه را دوباره تولید کنید."))
        return rows

    @staticmethod
    def mark_applied(*, recommendations, program):
        pending_ids = [item.pk for item in recommendations if item.applied_to_program_id is None]
        if not pending_ids:
            return 0
        return TrainingAdjustmentRecommendation.objects.filter(
            pk__in=pending_ids,
            applied_to_program__isnull=True,
        ).update(
            applied_to_program=program,
            applied_at=timezone.now(),
            applied_program_revision=program.revision,
        )
