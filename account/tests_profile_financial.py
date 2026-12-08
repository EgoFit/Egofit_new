from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import User
from cart.models import Order


class ProfileFinancialPageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(phone="09120000001", fullname="financial_owner")
        self.other_user = User.objects.create(phone="09120000002", fullname="other_owner")
        self.client.force_login(self.user)

    def create_order(self, *, user=None, status=Order.PaymentStatus.PENDING, paid=False, price=0, age_days=0):
        order = Order.objects.create(
            user=user or self.user,
            status=status,
            is_paid=paid,
            total_price=price,
        )
        if age_days:
            Order.objects.filter(pk=order.pk).update(
                created_at=timezone.now() - timedelta(days=age_days)
            )
        return order

    def test_financial_page_filters_owned_orders_and_keeps_range_summary_unfiltered_by_status(self):
        today = timezone.localdate()
        paid = self.create_order(status=Order.PaymentStatus.PAID, paid=True, price=125000)
        pending = self.create_order(status=Order.PaymentStatus.PENDING, price=50000)
        failed = self.create_order(status=Order.PaymentStatus.FAILED, price=25000)
        old_paid = self.create_order(
            status=Order.PaymentStatus.PAID,
            paid=True,
            price=90000,
            age_days=12,
        )
        outside_owner = self.create_order(
            user=self.other_user,
            status=Order.PaymentStatus.PAID,
            paid=True,
            price=700000,
        )

        response = self.client.get(
            reverse("register:profile_financial"),
            {
                "from_date": (today - timedelta(days=1)).isoformat(),
                "to_date": (today + timedelta(days=1)).isoformat(),
                "status": Order.PaymentStatus.PENDING,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [order.pk for order in response.context["orders"]],
            [pending.pk],
        )
        self.assertEqual(response.context["order_summary"]["total_orders"], 3)
        self.assertEqual(response.context["order_summary"]["paid_orders"], 1)
        self.assertEqual(response.context["order_summary"]["paid_total"], 125000)
        self.assertEqual(response.context["order_summary"]["failed_orders"], 1)
        self.assertNotContains(response, outside_owner.order_number)
        self.assertNotContains(response, old_paid.order_number)
        self.assertContains(response, "تاریخچهٔ سفارش‌ها")
        self.assertContains(response, "اعمال فیلتر")

    def test_financial_page_shows_all_statuses_and_pagination_preserves_filters(self):
        for _ in range(13):
            self.create_order(status=Order.PaymentStatus.PAYMENT_INITIATED)

        response = self.client.get(
            reverse("register:profile_financial"),
            {"status": Order.PaymentStatus.PAYMENT_INITIATED, "page": "2"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["orders_page"].number, 2)
        self.assertEqual(len(response.context["orders"]), 1)
        self.assertContains(response, 'name="status" value="payment_initiated"')
        self.assertContains(response, 'name="page" value="1"')

    def test_financial_page_exposes_every_payment_status(self):
        statuses = [value for value, _label in Order.PaymentStatus.choices]
        for status in statuses:
            self.create_order(
                status=status,
                paid=status == Order.PaymentStatus.PAID,
            )

        response = self.client.get(reverse("register:profile_financial"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual({order.status for order in response.context["orders"]}, set(statuses))
        self.assertEqual(
            {value for value, _label in response.context["order_status_choices"]},
            set(statuses),
        )

    def test_invalid_filters_fall_back_safely_and_report_errors(self):
        order = self.create_order(status=Order.PaymentStatus.FAILED)

        response = self.client.get(
            reverse("register:profile_financial"),
            {"from_date": "not-a-date", "status": "unknown"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item.pk for item in response.context["orders"]], [order.pk])
        self.assertEqual(len(response.context["order_filter_errors"]), 2)

    def test_financial_page_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("register:profile_financial"))

        self.assertEqual(response.status_code, 302)
