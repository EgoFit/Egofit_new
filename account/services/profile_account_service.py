from __future__ import annotations

from typing import Any, Callable

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.exceptions import AuthenticationException, PasswordResetException, PhoneAlreadyExistsException
from account.models import BodyCircumferenceMeasurement, MeasurementMethod, MeasurementSource, User
from account.repositories.user_repository import UserRepository
from account.selectors.course_selector import CourseSelector
from account.selectors.user_selector import UserSelector
from account.services.notification_service import NotificationService
from account.services.otp_service import OTPService
from account.services.password_service import PasswordService
from account.services.session_service import SessionService


class ProfileAccountService:
    """Account mutations and profile-related read selectors."""

    def __init__(
        self,
        *,
        otp_service: OTPService,
        session_service: SessionService,
        user_repository: UserRepository,
        notification_service: NotificationService,
        password_service: PasswordService,
    ):
        self.otp_service = otp_service
        self.session_service = session_service
        self.user_repository = user_repository
        self.notification_service = notification_service
        self.password_service = password_service

    def get_learning_courses(self, user: Any):
        """Return courses currently available to the user."""
        return UserSelector.get_learning_courses(user)

    def get_paid_orders(self, user: Any):
        """Return paid orders belonging to the user."""
        return UserSelector.get_paid_orders(user)

    def get_orders(self, user: Any, *, start_date=None, end_date=None, status: str = ""):
        """Return the user's orders with optional date and payment-status filters."""
        return UserSelector.get_orders(
            user,
            start_date=start_date,
            end_date=end_date,
            status=status,
        )

    def get_order_summary(self, user: Any, *, start_date=None, end_date=None) -> dict:
        """Summarize the user's orders for a date range, independent of list filters."""
        return UserSelector.get_order_summary(user, start_date=start_date, end_date=end_date)

    def get_comments(self, user: Any):
        """Return the user's course comments."""
        return UserSelector.get_user_comments(user)

    def get_notifications_feed(self, user: Any):
        """Return notifications for the profile notifications page."""
        return self.notification_service.get_profile_notifications(user)

    def dismiss_profile_notification(self, *, user: Any, notification_key: str) -> bool:
        """Hide a notification from the user's profile feed."""
        return self.notification_service.dismiss_profile_notification(user, notification_key)

    def request_phone_change(
        self,
        *,
        user: Any,
        new_phone: str,
        session: Any,
        otp_creator: Callable[[str], str] | None = None,
    ) -> str:
        """Create an OTP-backed pending phone change without mutating the user."""
        if self.user_repository.phone_exists(new_phone, exclude_user_id=user.pk):
            raise PhoneAlreadyExistsException(_("این شماره تماس قبلا ثبت شده است."))

        if otp_creator is None:
            from account.services import create_and_send_otp as otp_creator

        token = otp_creator(new_phone)
        self.session_service.set_pending_phone_change(session, token=token, phone=new_phone)
        return token

    def confirm_phone_change(
        self,
        *,
        user: Any,
        token: str,
        code: int,
        session: Any,
        ip_address: str | None = None,
        user_agent: str = "",
    ):
        """Validate the pending OTP and atomically update the user's phone."""
        pending_token, pending_phone = self.session_service.get_pending_phone_change(session)
        if token != pending_token or not pending_phone:
            raise AuthenticationException(_("درخواست تغییر شماره معتبر نیست."))

        otp = self.otp_service.validate_otp(
            token=token,
            code=code,
            consume=True,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if otp.phone != pending_phone or self.user_repository.phone_exists(pending_phone, exclude_user_id=user.pk):
            raise PhoneAlreadyExistsException(_("شماره تماس جدید معتبر نیست."))

        user.phone = pending_phone
        user.save(update_fields=["phone"])
        self.session_service.clear_pending_phone_change(session)
        return user

    def request_password_reset(
        self,
        *,
        phone: str,
        session: Any,
        otp_creator: Callable[[str], str] | None = None,
    ) -> str:
        """Create a password-reset OTP only for an existing account."""
        try:
            self.user_repository.get_by_phone(phone)
        except User.DoesNotExist as exc:
            raise PasswordResetException(_("حسابی با این شماره تماس پیدا نشد.")) from exc
        if otp_creator is None:
            from account.services import create_and_send_otp as otp_creator

        token = otp_creator(phone)
        self.session_service.set_password_reset_token(session, token=token)
        return token

    def confirm_password_reset(
        self,
        *,
        token: str,
        code: int,
        new_password: str,
        session: Any,
        ip_address: str | None = None,
        user_agent: str = "",
    ):
        """Validate the reset OTP, set the new password, and clear its session token."""
        session_token = self.session_service.get_password_reset_token(session)
        if token != session_token:
            raise AuthenticationException(_("درخواست بازیابی رمز عبور معتبر نیست."))

        otp = self.otp_service.validate_otp(
            token=token,
            code=code,
            consume=True,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        try:
            user = self.user_repository.get_by_phone(otp.phone)
        except User.DoesNotExist as exc:
            raise PasswordResetException(_("حساب کاربری یافت نشد.")) from exc
        self.password_service.reset_password(user=user, new_password=new_password)
        self.session_service.clear_password_reset_token(session)
        return user

    @transaction.atomic
    def update_profile(self, *, form: Any):
        """Persist a validated profile form."""
        return form.save()

    @transaction.atomic
    def update_profile_metric(
        self,
        *,
        user: Any,
        field_name: str,
        value: Any,
        measured_at: Any = None,
        measurement_method: str | None = None,
        protocol_version: str = "",
    ):
        """Persist one allowlisted profile metric selected by the view."""
        if field_name in {"weight_kg", "height_cm"}:
            from account.services.measurement_service import MeasurementService

            payload = {
                field_name: value,
                "measurement_method": measurement_method or MeasurementMethod.SELF_REPORTED,
                "protocol_version": protocol_version,
            }
            if measured_at:
                payload["measured_at"] = measured_at.isoformat() if hasattr(measured_at, "isoformat") else str(measured_at)
            MeasurementService.create(
                user=user,
                payload=payload,
                kind="circumference",
                source=MeasurementSource.SELF_REPORTED,
                actor=user,
            )
            return user
        setattr(user, field_name, value)
        user.save(update_fields=[field_name])
        return user

    @transaction.atomic
    def add_free_course_to_profile(self, *, user: Any, series_id: int, series: Any = None):
        """Grant a free course to a user idempotently."""
        from home.models import UserCourse

        series = series or CourseSelector.get_free_series(series_id)
        if series is None:
            raise AuthenticationException(_("دوره مورد نظر یافت نشد."))
        return UserCourse.objects.get_or_create(user=user, series=series)

    def create_course_request_notification(self, *, user: Any, course: Any):
        """Create the notification generated by a course request."""
        return self.notification_service.create_course_request_notification(user=user, course_title=course.title)
