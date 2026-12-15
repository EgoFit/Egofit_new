from __future__ import annotations

from dataclasses import dataclass

import jdatetime
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from account.models import (
    CoachApplication,
    CoachPlanPayment,
    CoachSubscription,
    CoachSubscriptionPlan,
    User,
)
from cart.exceptions import PaymentProviderException, PaymentVerificationException
from cart.providers.zarinpal_provider import ZarinPalPaymentProvider


@dataclass(frozen=True)
class CoachPaymentStart:
    payment: CoachPlanPayment
    redirect_url: str


@dataclass(frozen=True)
class CoachPaymentResult:
    payment: CoachPlanPayment | None
    state: str
    ref_id: str | None = None
    message: str | None = None


class CoachSubscriptionService:
    FEATURE_KEYS = ("blog", "movement_suggestions", "auto_workout", "auto_nutrition")

    def __init__(self, provider: ZarinPalPaymentProvider | None = None):
        self.provider = provider or ZarinPalPaymentProvider()

    @staticmethod
    def active_plans():
        return CoachSubscriptionPlan.objects.filter(is_active=True).order_by("sort_order", "duration_months", "pk")

    @classmethod
    def default_admin_grant_plan(cls):
        plans = cls.active_plans()
        return plans.filter(duration_months=12).first() or plans.first()

    @staticmethod
    def get_active_subscription(user, *, now=None):
        now = now or timezone.now()
        return (
            CoachSubscription.objects.filter(user=user, revoked_at__isnull=True, starts_at__lte=now, expires_at__gt=now)
            .select_related("plan")
            .order_by("-expires_at", "-pk")
            .first()
        )

    def has_feature(self, user, feature: str) -> bool:
        if feature not in self.FEATURE_KEYS or not getattr(user, "is_active", False):
            return False
        subscription = self.get_active_subscription(user)
        return bool(subscription and subscription.has_feature(feature))

    @staticmethod
    def _latest_expiry(user):
        return user.coach_subscriptions.filter(revoked_at__isnull=True, expires_at__gt=timezone.now()).aggregate(value=Max("expires_at"))["value"]

    @transaction.atomic
    def initiate_payment(self, *, user, plan: CoachSubscriptionPlan, callback_url: str) -> CoachPaymentStart:
        user = User.objects.select_for_update().get(pk=user.pk)
        plan = CoachSubscriptionPlan.objects.get(pk=plan.pk, is_active=True)
        if not user.is_coach:
            application = user.coach_applications.order_by("-created_at").first()
            if not application or application.status != CoachApplication.Status.APPROVED:
                raise ValueError("An approved coach application is required before purchase.")

        payment = (
            CoachPlanPayment.objects.select_for_update()
            .filter(user=user, plan=plan, status=CoachPlanPayment.Status.INITIATED)
            .order_by("-created_at")
            .first()
        )
        if payment is None:
            payment = CoachPlanPayment.objects.create(
                user=user,
                plan=plan,
                plan_name_snapshot=plan.name,
                duration_months=plan.duration_months,
                features_snapshot=plan.feature_snapshot(),
                amount_toman=plan.price_toman,
            )
        if payment.authority:
            return CoachPaymentStart(
                payment=payment,
                redirect_url=self.provider.build_startpay_url(payment.authority),
            )

        result = self.provider.request_payment(
            amount=payment.amount_toman,
            callback_url=callback_url,
            description=f"اشتراک پنل مربی: {payment.plan_name_snapshot}",
            mobile=user.phone,
            email=user.email or None,
        )
        payment.authority = result.authority
        payment.save(update_fields=["authority", "updated_at"])
        return CoachPaymentStart(payment=payment, redirect_url=result.redirect_url)

    @transaction.atomic
    def verify_payment(self, *, authority: str, status: str) -> CoachPaymentResult:
        user_id = CoachPlanPayment.objects.filter(authority=authority).values_list("user_id", flat=True).first()
        if user_id is None:
            return CoachPaymentResult(payment=None, state="missing", message="Payment was not found.")
        User.objects.select_for_update().get(pk=user_id)
        payment = CoachPlanPayment.objects.select_for_update().select_related("user", "plan").get(authority=authority)
        if payment.status == CoachPlanPayment.Status.PAID:
            return CoachPaymentResult(payment=payment, state="already_paid", ref_id=payment.ref_id)
        if payment.status != CoachPlanPayment.Status.INITIATED:
            return CoachPaymentResult(payment=payment, state="failed", message="Payment is not active.")
        if status != "OK":
            payment.status = CoachPlanPayment.Status.FAILED
            payment.save(update_fields=["status", "updated_at"])
            return CoachPaymentResult(payment=payment, state="failed")

        try:
            verified = self.provider.verify_payment(amount=payment.amount_toman, authority=authority)
        except PaymentVerificationException as exc:
            payment.status = CoachPlanPayment.Status.FAILED
            payment.save(update_fields=["status", "updated_at"])
            return CoachPaymentResult(payment=payment, state="failed", message=str(exc))
        if not verified.success:
            payment.status = CoachPlanPayment.Status.FAILED
            payment.save(update_fields=["status", "updated_at"])
            return CoachPaymentResult(payment=payment, state="failed", message=verified.message)

        payment.status = CoachPlanPayment.Status.PAID
        payment.ref_id = verified.ref_id or ""
        payment.paid_at = timezone.now()
        payment.save(update_fields=["status", "ref_id", "paid_at", "updated_at"])
        self._grant_locked_user(
            user=payment.user,
            duration_months=payment.duration_months,
            features=payment.features_snapshot,
            plan=payment.plan,
            source=CoachSubscription.Source.PAYMENT,
            payment=payment,
        )
        if not payment.user.is_coach:
            payment.user.is_coach = True
            payment.user.save(update_fields=["is_coach"])
        return CoachPaymentResult(payment=payment, state="paid", ref_id=payment.ref_id)

    @transaction.atomic
    def grant_free(self, *, user, plan: CoachSubscriptionPlan, actor, reason: str) -> CoachSubscription:
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("A reason is required for a free coach subscription grant.")
        user = User.objects.select_for_update().get(pk=user.pk)
        plan = CoachSubscriptionPlan.objects.get(pk=plan.pk, is_active=True)
        subscription = self._grant_locked_user(
            user=user,
            duration_months=plan.duration_months,
            features=plan.feature_snapshot(),
            plan=plan,
            source=CoachSubscription.Source.ADMIN_GRANT,
            granted_by=actor,
            reason=reason,
        )
        if not user.is_coach:
            user.is_coach = True
            user.save(update_fields=["is_coach"])
        return subscription

    @transaction.atomic
    def revoke_active_subscriptions(self, user):
        now = timezone.now()
        revoked = CoachSubscription.objects.filter(
            user=user,
            revoked_at__isnull=True,
            expires_at__gt=now,
        ).update(revoked_at=now)
        CoachPlanPayment.objects.filter(user=user, status=CoachPlanPayment.Status.INITIATED).update(
            status=CoachPlanPayment.Status.FAILED,
            updated_at=now,
        )
        return revoked

    def _grant_locked_user(
        self,
        *,
        user,
        duration_months: int,
        features: dict,
        plan=None,
        source: str,
        payment=None,
        granted_by=None,
        reason: str = "",
    ) -> CoachSubscription:
        now = timezone.now()
        latest_expiry = self._latest_expiry(user)
        starts_at = latest_expiry if latest_expiry and latest_expiry > now else now
        expires_at = add_solar_months(starts_at, duration_months)
        return CoachSubscription.objects.create(
            user=user,
            plan=plan,
            payment=payment,
            source=source,
            duration_months=duration_months,
            features_snapshot={key: bool(features.get(key, False)) for key in self.FEATURE_KEYS},
            starts_at=starts_at,
            expires_at=expires_at,
            granted_by=granted_by,
            grant_reason=reason,
        )


def add_solar_months(moment, months: int):
    """Add Solar Hijri calendar months while preserving local time and clamping day."""
    if months < 1:
        raise ValueError("months must be positive")
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, timezone.get_current_timezone())
    local = timezone.localtime(moment, timezone.get_current_timezone())
    solar = jdatetime.datetime.fromgregorian(datetime=local.replace(tzinfo=None))
    month_index = solar.year * 12 + solar.month - 1 + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    if month <= 6:
        last_day = 31
    elif month <= 11:
        last_day = 30
    else:
        try:
            jdatetime.date(year, 12, 30)
            last_day = 30
        except ValueError:
            last_day = 29
    target = jdatetime.datetime(
        year,
        month,
        min(solar.day, last_day),
        solar.hour,
        solar.minute,
        solar.second,
        solar.microsecond,
    )
    return timezone.make_aware(target.togregorian(), timezone=local.tzinfo)


def solar_datetime_label(moment) -> str:
    local = timezone.localtime(moment, timezone.get_current_timezone())
    return jdatetime.datetime.fromgregorian(datetime=local.replace(tzinfo=None)).strftime("%Y/%m/%d %H:%M")
