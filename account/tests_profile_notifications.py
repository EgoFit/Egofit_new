from datetime import timedelta
from unittest.mock import patch

from django.test import Client
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from account.models import Notification, NotificationDismissal, User
from account.services.notification_service import NotificationService
from account.services.profile_dashboard_service import ProfileDashboardService


class ProfileNotificationDismissalTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(phone="09123334444", fullname="notification_user")
        self.client.force_login(self.user)
        self.notification = Notification.objects.create(
            user=self.user,
            title="Test notification",
            message="Notification body",
        )
        self.url = reverse("register:profile_notifications")
        self.dashboard_url = reverse("register:profile")

    def test_profile_notifications_render_a_dismiss_button(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "profile-notification__dismiss")
        self.assertContains(response, f"notification:{self.notification.pk}")

    def test_dismissing_notification_hides_it_for_the_current_user(self):
        response = self.client.post(
            self.url,
            {"notification_key": f"notification:{self.notification.pk}"},
        )

        self.assertRedirects(response, self.url)
        self.assertTrue(
            NotificationDismissal.objects.filter(
                user=self.user,
                notification_key=f"notification:{self.notification.pk}",
            ).exists()
        )
        self.assertTrue(Notification.objects.filter(pk=self.notification.pk).exists())
        self.assertNotContains(self.client.get(self.url), "Test notification")

    def test_dashboard_badge_matches_visible_notifications_and_hides_zero(self):
        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.context["notifications_count"], 1)
        self.assertContains(response, f'<strong class="dashboard-overview-card__value">۱</strong>', html=True)

        self.client.post(
            self.url,
            {"notification_key": f"notification:{self.notification.pk}"},
        )
        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.context["notifications_count"], 0)
        html = response.content.decode()
        card_start = html.index("dashboard-overview-card--notifications")
        card_end = html.index("</a>", card_start)
        self.assertNotIn("dashboard-overview-card__value", html[card_start:card_end])

    def test_dashboard_dismissal_hides_old_messages_until_a_new_one_arrives(self):
        older = Notification.objects.create(
            user=self.user,
            title="Older notification",
            message="This must not replace a dismissed dashboard message.",
        )
        Notification.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=2))

        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "Test notification")
        self.assertContains(response, f'value="notification:{self.notification.pk}"')

        dismissed = self.client.post(
            self.dashboard_url,
            {"notification_key": f"notification:{self.notification.pk}"},
        )
        self.assertRedirects(dismissed, self.dashboard_url)
        self.assertTrue(
            NotificationDismissal.objects.filter(
                user=self.user,
                notification_key=f"notification:{self.notification.pk}",
            ).exists()
        )
        response = self.client.get(self.dashboard_url)
        self.assertNotContains(response, "Test notification")
        self.assertNotContains(response, "Older notification")

        newer = Notification.objects.create(
            user=self.user,
            title="New notification",
            message="A newer message should be shown.",
        )
        response = self.client.get(self.dashboard_url)
        self.assertContains(response, "New notification")
        self.assertContains(response, f'value="notification:{newer.pk}"')

    def test_dashboard_dismissal_rejects_another_users_notification(self):
        other_user = User.objects.create(phone="09123334445", fullname="another_user")
        foreign = Notification.objects.create(
            user=other_user,
            title="Private notification",
            message="Not for this user.",
        )

        response = self.client.post(
            self.dashboard_url,
            {"notification_key": f"notification:{foreign.pk}"},
        )

        self.assertRedirects(response, self.dashboard_url)
        self.assertFalse(
            NotificationDismissal.objects.filter(
                user=self.user,
                notification_key=f"notification:{foreign.pk}",
            ).exists()
        )

    def test_dashboard_dismissal_post_requires_csrf(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)

        response = csrf_client.post(
            self.dashboard_url,
            {"notification_key": f"notification:{self.notification.pk}"},
        )

        self.assertEqual(response.status_code, 403)

    def test_dashboard_notification_content_is_html_escaped(self):
        self.notification.title = "<script>alert(1)</script>"
        self.notification.message = "<img src=x onerror=alert(1)>"
        self.notification.save(update_fields=["title", "message"])

        response = self.client.get(self.dashboard_url)

        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertContains(response, "&lt;img src=x onerror=alert(1)&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_dismissing_birthday_hides_it_and_allows_a_new_news_message(self):
        dashboard_service = ProfileDashboardService(notification_service=NotificationService())
        with patch("account.services.profile_dashboard_service.is_birthday_today", return_value=True):
            birthday_feed = dashboard_service.get_dashboard_feed(self.user, recent_notifications=[])

        self.assertEqual(birthday_feed["kind"], "birthday")
        self.assertTrue(birthday_feed["key"].startswith("birthday:"))
        self.assertTrue(
            NotificationService().dismiss_profile_notification(self.user, birthday_feed["key"])
        )

        with patch("account.services.profile_dashboard_service.is_birthday_today", return_value=True):
            news_feed = dashboard_service.get_dashboard_feed(
                self.user,
                recent_notifications=[self.notification],
            )

        self.assertEqual(news_feed["kind"], "news")
        self.assertEqual(news_feed["key"], f"notification:{self.notification.pk}")
