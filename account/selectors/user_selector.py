from __future__ import annotations

from datetime import datetime, time, timedelta

from django.conf import settings
from django.db.models import Count, Prefetch, Q, Sum
from django.utils import timezone

from account.models import User
from cart.models import Order
from home.models import CommentSectionModel
from account.selectors.course_selector import CourseSelector


class UserSelector:
    @staticmethod
    def _filter_orders_by_date(queryset, *, start_date=None, end_date=None):
        local_timezone = timezone.get_current_timezone()
        if start_date:
            start_at = datetime.combine(start_date, time.min)
            if settings.USE_TZ:
                start_at = timezone.make_aware(start_at, local_timezone)
            queryset = queryset.filter(created_at__gte=start_at)
        if end_date:
            end_exclusive = datetime.combine(end_date + timedelta(days=1), time.min)
            if settings.USE_TZ:
                end_exclusive = timezone.make_aware(end_exclusive, local_timezone)
            queryset = queryset.filter(created_at__lt=end_exclusive)
        return queryset

    @staticmethod
    def _exclude_expired_unpaid_orders(queryset):
        expiration_cutoff = timezone.now() - timedelta(days=7)
        return queryset.exclude(
            Q(
                is_paid=False,
                status__in=(
                    Order.PaymentStatus.PENDING,
                    Order.PaymentStatus.PAYMENT_INITIATED,
                ),
                created_at__lt=expiration_cutoff,
            )
        )

    @staticmethod
    def search_clients(queryset, query: str):
        query = (query or "").strip()
        if not query:
            return queryset
        filters = Q(fullname__icontains=query) | Q(phone__icontains=query) | Q(display_name__icontains=query)
        if query.isdigit():
            filters |= Q(pk=int(query))
        return queryset.filter(filters)

    @staticmethod
    def get_learning_courses(user: User):
        return CourseSelector.get_learning_courses(user)

    @staticmethod
    def get_learning_courses_count(user: User) -> int:
        return CourseSelector.get_learning_courses(user).count()

    @staticmethod
    def get_paid_orders(user: User):
        return (
            Order.objects.filter(user=user, is_paid=True)
            .select_related("course", "applied_discount_code")
            .prefetch_related("items__product")
            .order_by("-created_at")
        )

    @staticmethod
    def get_paid_orders_count(user: User) -> int:
        return Order.objects.filter(user=user, is_paid=True).count()

    @staticmethod
    def get_orders(user: User, *, start_date=None, end_date=None, status: str = ""):
        queryset = UserSelector._filter_orders_by_date(
            Order.objects.filter(user=user),
            start_date=start_date,
            end_date=end_date,
        )
        queryset = UserSelector._exclude_expired_unpaid_orders(queryset)
        if status in dict(Order.PaymentStatus.choices):
            queryset = queryset.filter(status=status)
        return (
            queryset.select_related("course", "applied_discount_code")
            .prefetch_related("items__product")
            .order_by("-created_at", "-pk")
        )

    @staticmethod
    def get_order_summary(user: User, *, start_date=None, end_date=None) -> dict:
        queryset = UserSelector._filter_orders_by_date(
            Order.objects.filter(user=user),
            start_date=start_date,
            end_date=end_date,
        )
        queryset = UserSelector._exclude_expired_unpaid_orders(queryset)

        summary = queryset.aggregate(
            total_orders=Count("pk"),
            paid_orders=Count("pk", filter=Q(is_paid=True)),
            paid_total=Sum("total_price", filter=Q(is_paid=True)),
            pending_orders=Count("pk", filter=Q(status=Order.PaymentStatus.PENDING)),
            initiated_orders=Count("pk", filter=Q(status=Order.PaymentStatus.PAYMENT_INITIATED)),
            failed_orders=Count("pk", filter=Q(status=Order.PaymentStatus.FAILED)),
        )
        summary["paid_total"] = summary["paid_total"] or 0
        summary["awaiting_orders"] = summary["pending_orders"] + summary["initiated_orders"]
        return summary

    @staticmethod
    def get_user_comments(user: User):
        return (
            CommentSectionModel.objects.filter(user=user)
            .select_related("series")
            .prefetch_related(Prefetch("replies", queryset=CommentSectionModel.objects.none()))
            .order_by("-created_at")
        )

    @staticmethod
    def get_user_comments_count(user: User) -> int:
        return CommentSectionModel.objects.filter(user=user).count()

    @staticmethod
    def get_active_sms_recipients():
        return (
            User.objects.filter(is_active=True)
            .exclude(phone__isnull=True)
            .exclude(phone="")
            .only("id", "phone", "fullname")
            .order_by("id")
        )
