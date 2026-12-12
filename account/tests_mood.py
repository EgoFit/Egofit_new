from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from datetime import timedelta

from account.models import (
    DailyHeartRateEntry,
    DailyMoodEntry,
    SupplementCatalogItem,
    SupplementRecommendationRule,
    User,
    UserHealthRecord,
)
from account.services.mood_supplement_service import MoodSupplementService


class MoodAndHealthPortalTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(phone="09120000101", fullname="mood_admin", is_admin=True, is_superuser=True)
        self.user = User.objects.create(phone="09120000102", fullname="mood_client")

    def test_user_can_create_and_update_daily_mood(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("register:profile_mood"))
        self.assertEqual(response.status_code, 200)
        entry_date = timezone.localdate().isoformat()
        payload = {
            "entry_date": entry_date,
            "anxiety_score": 4,
            "motivation_score": 8,
            "sleep_quality_score": 7,
            "training_satisfaction_score": 9,
            "training_readiness_score": 8,
            "fatigue_score": 2,
            "muscle_soreness_score": 1,
            "resting_heart_rate_bpm": 68,
        }
        response = self.client.post(reverse("register:profile_mood"), payload)
        self.assertRedirects(response, reverse("register:profile_mood"))
        payload["anxiety_score"] = 2
        self.client.post(reverse("register:profile_mood"), payload)
        self.assertEqual(DailyMoodEntry.objects.filter(user=self.user).count(), 1)
        self.assertEqual(DailyMoodEntry.objects.get(user=self.user).anxiety_score, 2)
        self.assertEqual(DailyMoodEntry.objects.get(user=self.user).training_readiness_score, 8)
        self.assertEqual(DailyMoodEntry.objects.get(user=self.user).fatigue_score, 2)
        self.assertEqual(DailyMoodEntry.objects.get(user=self.user).muscle_soreness_score, 1)
        self.assertEqual(DailyHeartRateEntry.objects.get(user=self.user).bpm, 68)

    def test_admin_can_crud_health_records_and_follow_mood(self):
        DailyMoodEntry.objects.create(
            user=self.user,
            entry_date=timezone.localdate(),
            anxiety_score=3,
            motivation_score=8,
            sleep_quality_score=7,
            training_satisfaction_score=9,
        )
        DailyHeartRateEntry.objects.create(user=self.user, entry_date=timezone.localdate(), bpm=68)
        self.client.force_login(self.admin)
        health_url = reverse("register:admin_health", args=[self.user.pk])
        response = self.client.get(health_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.status_code, 200)
        response = self.client.post(health_url, {"category": "injury", "title": "زانو", "details": "درد خفیف", "recorded_at": timezone.localdate().isoformat()})
        self.assertRedirects(response, health_url)
        record = UserHealthRecord.objects.get(user=self.user)
        edit_url = reverse("register:admin_health_edit", args=[self.user.pk, record.pk])
        self.client.post(edit_url, {"category": "medication", "title": "ویتامین", "details": "روزانه", "recorded_at": "2026-09-24"})
        record.refresh_from_db()
        self.assertEqual(record.category, "medication")
        delete_url = reverse("register:admin_health_delete", args=[self.user.pk, record.pk])
        self.client.post(delete_url)
        self.assertFalse(UserHealthRecord.objects.filter(pk=record.pk).exists())


class MoodSupplementSuggestionTests(TestCase):
    def setUp(self):
        SupplementRecommendationRule.objects.all().delete()
        SupplementCatalogItem.objects.all().delete()
        self.user = User.objects.create(phone="09120000199", fullname="mood_supp_user")
        self.anxiety_item = SupplementCatalogItem.objects.create(
            name="مکمل آرام‌بخش تست",
            active_ingredient="عصارهٔ گیاهی",
            mood_support_concerns=["stress_anxiety", "mood"],
            is_active=True,
        )
        self.sleep_item = SupplementCatalogItem.objects.create(
            name="مکمل خواب تست",
            active_ingredient="ملاتونین",
            mood_support_concerns=["sleep"],
            is_active=True,
        )
        self.inactive_item = SupplementCatalogItem.objects.create(
            name="مکمل غیرفعال تست",
            mood_support_concerns=["stress_anxiety"],
            is_active=False,
        )

    def _entry(self, *, anxiety=3, motivation=8, sleep=8, fatigue=2, days_ago=0):
        return DailyMoodEntry.objects.create(
            user=self.user,
            entry_date=timezone.localdate() - timedelta(days=days_ago),
            anxiety_score=anxiety,
            motivation_score=motivation,
            sleep_quality_score=sleep,
            training_satisfaction_score=8,
            fatigue_score=fatigue,
        )

    def test_high_anxiety_suggests_stress_supplement(self):
        self._entry(anxiety=8)
        service = MoodSupplementService()
        self.assertEqual(service.active_concerns(self.user), ["stress_anxiety"])
        names = [item["name"] for item in service.get_suggestions(self.user)]
        self.assertIn("مکمل آرام‌بخش تست", names)
        self.assertNotIn("مکمل خواب تست", names)
        self.assertNotIn("مکمل غیرفعال تست", names)
        suggestion = next(item for item in service.get_suggestions(self.user) if item["name"] == "مکمل آرام‌بخش تست")
        self.assertIn("استرس و اضطراب", suggestion["concern_labels"])

    def test_poor_sleep_suggests_sleep_supplement(self):
        self._entry(sleep=2)
        service = MoodSupplementService()
        self.assertIn("sleep", service.active_concerns(self.user))
        names = [item["name"] for item in service.get_suggestions(self.user)]
        self.assertIn("مکمل خواب تست", names)

    def test_healthy_scores_return_no_suggestions(self):
        self._entry(anxiety=2, motivation=9, sleep=9, fatigue=1)
        service = MoodSupplementService()
        self.assertEqual(service.active_concerns(self.user), [])
        self.assertEqual(service.get_suggestions(self.user), [])

    def test_stale_entry_does_not_trigger_suggestions(self):
        self._entry(anxiety=9, days_ago=30)
        service = MoodSupplementService()
        self.assertEqual(service.get_suggestions(self.user), [])

    def test_mood_page_renders_supplement_card(self):
        self._entry(anxiety=8)
        self.client.force_login(self.user)
        response = self.client.get(reverse("register:profile_mood"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "mood-supplement-card")
        self.assertContains(response, "مکمل آرام‌بخش تست")
        self.assertNotContains(response, "مکمل خواب تست")
