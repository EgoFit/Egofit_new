from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import jdatetime
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.froms import CoachApplicationForm
from account.models import (
    CoachApplication,
    CoachPlanPayment,
    CoachSubscription,
    CoachSubscriptionPlan,
    User,
)
from account.services.coach_application_service import CoachApplicationService
from account.services.coach_subscription_service import CoachSubscriptionService, add_solar_months
from api.auth import issue_token_pair
from cart.exceptions import PaymentProviderException
from cart.providers.base import PaymentVerificationResult


class FakeCoachPaymentProvider:
    def __init__(self, *, success=True, initiation_error=False):
        self.success = success
        self.initiation_error = initiation_error
        self.verification_calls = []
        self.initiation_calls = []

    def request_payment(self, **kwargs):
        self.initiation_calls.append(kwargs)
        if self.initiation_error:
            raise PaymentProviderException("gateway unavailable")
        return SimpleNamespace(authority="COACH-AUTH-1", redirect_url="https://pay.example/COACH-AUTH-1")

    def build_startpay_url(self, authority):
        return f"https://pay.example/{authority}"

    def verify_payment(self, *, amount, authority):
        self.verification_calls.append((amount, authority))
        return PaymentVerificationResult(
            success=self.success,
            ref_id="COACH-REF-1" if self.success else None,
            message=None if self.success else "amount mismatch",
            raw_response={},
        )


class CoachSubscriptionScenarios(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.athlete = User.objects.create_user(
            fullname="Subscription Athlete", phone="09120000001", password="test-pass-123"
        )
        cls.admin = User.objects.create_user(
            fullname="Subscription Admin",
            phone="09120000002",
            password="test-pass-123",
            is_admin=True,
            is_superuser=True,
        )
        cls.coach = User.objects.create_user(
            fullname="Subscription Coach", phone="09120000003", password="test-pass-123", is_coach=True
        )
        cls.plan_2 = CoachSubscriptionPlan.objects.create(
            name="Test Base",
            description="Base tier",
            price_toman=1_000_000,
            duration_months=2,
            includes_blog=True,
            includes_movement_suggestions=True,
        )
        cls.plan_6 = CoachSubscriptionPlan.objects.create(
            name="Test Professional",
            description="Workout tier",
            price_toman=3_000_000,
            duration_months=6,
            includes_blog=True,
            includes_movement_suggestions=True,
            includes_auto_workout=True,
        )
        cls.plan_12 = CoachSubscriptionPlan.objects.create(
            name="Test Complete",
            description="All tiers",
            price_toman=6_000_000,
            duration_months=12,
            includes_blog=True,
            includes_movement_suggestions=True,
            includes_auto_workout=True,
            includes_auto_nutrition=True,
        )

    def setUp(self):
        self.provider = FakeCoachPaymentProvider()
        self.service = CoachSubscriptionService(provider=self.provider)

    def approved_application(self, user=None):
        user = user or self.athlete
        application = CoachApplication.objects.create(
            user=user,
            full_name=user.fullname,
            phone=user.phone,
            biography="رزومه مربیگری",
            status=CoachApplication.Status.APPROVED,
            reviewed_by=self.admin,
            reviewed_at=timezone.now(),
        )
        return application

    def test_01_migration_seeds_the_three_initial_offers(self):
        self.assertTrue(
            CoachSubscriptionPlan.objects.filter(duration_months=2, price_toman=1_000_000).exists()
        )
        self.assertTrue(
            CoachSubscriptionPlan.objects.filter(duration_months=6, price_toman=3_000_000).exists()
        )
        self.assertTrue(
            CoachSubscriptionPlan.objects.filter(duration_months=12, price_toman=6_000_000).exists()
        )

    def test_02_admin_approval_does_not_promote_without_payment(self):
        application = CoachApplication.objects.create(
            user=self.athlete,
            full_name=self.athlete.fullname,
            phone=self.athlete.phone,
            biography="رزومه",
        )
        CoachApplicationService().approve(application=application, actor=self.admin)
        self.athlete.refresh_from_db()
        self.assertEqual(application.status, CoachApplication.Status.APPROVED)
        self.assertFalse(self.athlete.is_coach)
        self.assertFalse(CoachSubscription.objects.filter(user=self.athlete).exists())

    def test_03_rejection_reason_is_visible_on_application_page(self):
        application = CoachApplication.objects.create(
            user=self.athlete,
            full_name=self.athlete.fullname,
            phone=self.athlete.phone,
            biography="رزومه",
            status=CoachApplication.Status.REJECTED,
            rejection_reason="مدرک سابقه کاری کامل نیست",
        )
        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_coach_application"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, application.rejection_reason)
        self.assertContains(response, "ارسال درخواست")

    def test_04_rejected_application_can_be_resubmitted_as_a_new_pending_record(self):
        CoachApplication.objects.create(
            user=self.athlete,
            full_name=self.athlete.fullname,
            phone=self.athlete.phone,
            biography="درخواست قبلی",
            status=CoachApplication.Status.REJECTED,
            rejection_reason="مدارک ناقص",
        )
        form = CoachApplicationForm(
            data={"full_name": self.athlete.fullname, "phone": self.athlete.phone, "biography": "رزومه تکمیل‌شده"}
        )
        self.assertTrue(form.is_valid(), form.errors)
        submitted = CoachApplicationService().submit(user=self.athlete, form=form)
        self.assertEqual(submitted.status, CoachApplication.Status.PENDING)
        self.assertEqual(self.athlete.coach_applications.count(), 2)

    def test_05_pending_application_edits_update_the_existing_record(self):
        current = CoachApplication.objects.create(
            user=self.athlete,
            full_name=self.athlete.fullname,
            phone=self.athlete.phone,
            biography="نسخه اول",
        )
        form = CoachApplicationForm(
            data={"full_name": self.athlete.fullname, "phone": self.athlete.phone, "biography": "نسخه ویرایش‌شده"}
        )
        self.assertTrue(form.is_valid(), form.errors)
        updated = CoachApplicationService().submit(user=self.athlete, form=form)
        self.assertEqual(updated.pk, current.pk)
        self.assertEqual(self.athlete.coach_applications.count(), 1)
        self.assertEqual(updated.biography, "نسخه ویرایش‌شده")

    def test_06_unapproved_applicant_cannot_start_checkout(self):
        with self.assertRaises(ValueError):
            self.service.initiate_payment(user=self.athlete, plan=self.plan_2, callback_url="https://site.test/callback")
        self.assertFalse(CoachPlanPayment.objects.filter(user=self.athlete).exists())

    def test_07_checkout_snapshots_price_duration_and_permissions(self):
        self.approved_application()
        result = self.service.initiate_payment(user=self.athlete, plan=self.plan_6, callback_url="https://site.test/callback")
        self.plan_6.price_toman = 4_000_000
        self.plan_6.duration_months = 8
        self.plan_6.includes_auto_nutrition = True
        self.plan_6.save()
        result.payment.refresh_from_db()
        self.assertEqual(result.redirect_url, "https://pay.example/COACH-AUTH-1")
        self.assertEqual(result.payment.amount_toman, 3_000_000)
        self.assertEqual(result.payment.duration_months, 6)
        self.assertFalse(result.payment.features_snapshot["auto_nutrition"])

    def test_08_gateway_start_error_does_not_leave_an_active_payment(self):
        self.approved_application()
        self.service = CoachSubscriptionService(provider=FakeCoachPaymentProvider(initiation_error=True))
        with self.assertRaises(PaymentProviderException):
            self.service.initiate_payment(user=self.athlete, plan=self.plan_2, callback_url="https://site.test/callback")
        self.assertFalse(CoachPlanPayment.objects.filter(user=self.athlete).exists())

    def test_09_cancelled_gateway_callback_marks_payment_failed(self):
        self.approved_application()
        payment = self.service.initiate_payment(user=self.athlete, plan=self.plan_2, callback_url="https://site.test/callback").payment
        result = self.service.verify_payment(authority=payment.authority, status="NOK")
        payment.refresh_from_db()
        self.assertEqual(result.state, "failed")
        self.assertEqual(payment.status, CoachPlanPayment.Status.FAILED)
        self.assertFalse(self.athlete.coach_subscriptions.exists())

    def test_10_gateway_verification_failure_never_activates_access(self):
        self.approved_application()
        payment = self.service.initiate_payment(user=self.athlete, plan=self.plan_2, callback_url="https://site.test/callback").payment
        self.service = CoachSubscriptionService(provider=FakeCoachPaymentProvider(success=False))
        result = self.service.verify_payment(authority=payment.authority, status="OK")
        self.athlete.refresh_from_db()
        self.assertEqual(result.state, "failed")
        self.assertFalse(self.athlete.is_coach)
        self.assertFalse(self.athlete.coach_subscriptions.exists())

    def test_11_successful_payment_promotes_and_creates_subscription(self):
        self.approved_application()
        payment = self.service.initiate_payment(user=self.athlete, plan=self.plan_12, callback_url="https://site.test/callback").payment
        result = self.service.verify_payment(authority=payment.authority, status="OK")
        self.athlete.refresh_from_db()
        subscription = CoachSubscription.objects.get(user=self.athlete)
        self.assertEqual(result.state, "paid")
        self.assertTrue(self.athlete.is_coach)
        self.assertEqual(subscription.source, CoachSubscription.Source.PAYMENT)
        self.assertTrue(subscription.has_feature("auto_nutrition"))
        self.assertGreater(subscription.expires_at, subscription.starts_at)

    def test_12_repeated_success_callback_is_idempotent(self):
        self.approved_application()
        payment = self.service.initiate_payment(user=self.athlete, plan=self.plan_2, callback_url="https://site.test/callback").payment
        first = self.service.verify_payment(authority=payment.authority, status="OK")
        second = self.service.verify_payment(authority=payment.authority, status="OK")
        self.assertEqual(first.state, "paid")
        self.assertEqual(second.state, "already_paid")
        self.assertEqual(CoachSubscription.objects.filter(user=self.athlete).count(), 1)
        self.assertEqual(len(self.provider.verification_calls), 1)

    def test_13_unknown_authority_is_reported_without_side_effects(self):
        result = self.service.verify_payment(authority="UNKNOWN", status="OK")
        self.assertEqual(result.state, "missing")
        self.assertEqual(CoachPlanPayment.objects.count(), 0)

    def test_14_two_month_plan_grants_blog_and_movement_only(self):
        subscription = self.service.grant_free(user=self.coach, plan=self.plan_2, actor=self.admin, reason="test")
        self.assertTrue(subscription.has_feature("blog"))
        self.assertTrue(subscription.has_feature("movement_suggestions"))
        self.assertFalse(subscription.has_feature("auto_workout"))
        self.assertFalse(subscription.has_feature("auto_nutrition"))

    def test_15_six_month_plan_adds_automatic_workout_but_not_nutrition(self):
        subscription = self.service.grant_free(user=self.coach, plan=self.plan_6, actor=self.admin, reason="test")
        self.assertTrue(subscription.has_feature("auto_workout"))
        self.assertFalse(subscription.has_feature("auto_nutrition"))

    def test_16_twelve_month_plan_includes_all_paid_features(self):
        subscription = self.service.grant_free(user=self.coach, plan=self.plan_12, actor=self.admin, reason="test")
        self.assertTrue(all(subscription.has_feature(key) for key in self.service.FEATURE_KEYS))

    def test_17_solar_month_addition_clamps_day_to_target_month(self):
        solar_start = jdatetime.datetime(1404, 6, 31, 12, 30)
        gregorian = timezone.make_aware(solar_start.togregorian(), timezone.get_current_timezone())
        result = add_solar_months(gregorian, 1)
        solar_result = jdatetime.datetime.fromgregorian(datetime=timezone.localtime(result).replace(tzinfo=None))
        self.assertEqual((solar_result.year, solar_result.month, solar_result.day), (1404, 7, 30))
        self.assertEqual((solar_result.hour, solar_result.minute), (12, 30))

    def test_18_renewal_paid_before_expiry_starts_after_current_period(self):
        now = timezone.now()
        current_end = add_solar_months(now, 2)
        CoachSubscription.objects.create(
            user=self.coach,
            plan=self.plan_2,
            source=CoachSubscription.Source.PAYMENT,
            duration_months=2,
            features_snapshot=self.plan_2.feature_snapshot(),
            starts_at=now,
            expires_at=current_end,
        )
        with patch("account.services.coach_subscription_service.timezone.now", return_value=now):
            queued = self.service.grant_free(user=self.coach, plan=self.plan_6, actor=self.admin, reason="renewal test")
        self.assertEqual(queued.starts_at, current_end)
        self.assertEqual(queued.expires_at, add_solar_months(current_end, 6))

    def test_19_admin_api_grant_works_without_an_application_and_is_auditable(self):
        tokens = issue_token_pair(user=self.admin, name="coach-subscription-test")
        response = self.client.post(
            reverse("api:admin_grant_coach_subscription", kwargs={"user_id": self.athlete.pk}),
            data={"plan_id": self.plan_6.pk, "reason": "تایید سوابق خارج از سامانه"},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.athlete.refresh_from_db()
        subscription = CoachSubscription.objects.get(user=self.athlete)
        self.assertTrue(self.athlete.is_coach)
        self.assertEqual(subscription.source, CoachSubscription.Source.ADMIN_GRANT)
        self.assertEqual(subscription.granted_by, self.admin)
        self.assertEqual(subscription.grant_reason, "تایید سوابق خارج از سامانه")

    def test_20_expired_entitlements_block_web_and_api_and_keep_renewal_available(self):
        now = timezone.now()
        CoachSubscription.objects.create(
            user=self.coach,
            plan=self.plan_2,
            source=CoachSubscription.Source.PAYMENT,
            duration_months=2,
            features_snapshot=self.plan_2.feature_snapshot(),
            starts_at=now - timedelta(days=90),
            expires_at=now - timedelta(days=1),
        )
        self.client.force_login(self.coach)
        response = self.client.get(reverse("register:coach_blog"))
        self.assertRedirects(response, reverse("register:coach_subscription_renewal"))
        renewal = self.client.get(reverse("register:coach_subscription_renewal"))
        self.assertEqual(renewal.status_code, 200)
        self.assertContains(renewal, "دوره اشتراک شما به پایان رسیده است")

        tokens = issue_token_pair(user=self.coach, name="expired-coach-test")
        api_response = self.client.get(
            reverse("api:coach_articles"),
            HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}",
        )
        self.assertEqual(api_response.status_code, 403)
