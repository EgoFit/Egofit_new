from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from account.models import DailyMoodEntry, SupplementCatalogItem
from account.services.supplement_service import SupplementRecommendationService


class MoodSupplementService:
    """Suggest library supplements from the athlete's latest mood report.

    The suggestion is informational only and never replaces a medical or
    dietitian review; every returned item keeps its safety/review flags.
    """

    SIGNAL_WINDOW_DAYS = 7
    PER_CONCERN_LIMIT = 3
    MAX_SUGGESTIONS = 10

    # concern key -> (model field, comparison, threshold, label)
    SIGNALS = {
        "mood": ("motivation_score", "lte", 4, _("خلق‌وخو و انگیزه")),
        "stress_anxiety": ("anxiety_score", "gte", 6, _("استرس و اضطراب")),
        "fatigue": ("fatigue_score", "gte", 6, _("خستگی")),
        "sleep": ("sleep_quality_score", "lte", 4, _("کیفیت خواب")),
    }

    def _latest_entry(self, user):
        window_start = timezone.localdate() - timedelta(days=self.SIGNAL_WINDOW_DAYS - 1)
        return (
            DailyMoodEntry.objects.filter(user=user, entry_date__gte=window_start)
            .order_by("-entry_date", "-id")
            .first()
        )

    def active_concerns(self, user) -> list[str]:
        entry = self._latest_entry(user)
        if entry is None:
            return []
        concerns = []
        for key, (field, comparison, threshold, _label) in self.SIGNALS.items():
            value = getattr(entry, field, None)
            if value is None:
                continue
            if comparison == "gte" and value >= threshold:
                concerns.append(key)
            elif comparison == "lte" and value <= threshold:
                concerns.append(key)
        return concerns

    def get_suggestions(self, user) -> list[dict]:
        concerns = self.active_concerns(user)
        if not concerns:
            return []
        concern_set = set(concerns)
        per_concern = {key: [] for key in concerns}
        for item in SupplementCatalogItem.objects.filter(is_active=True).order_by("name", "pk"):
            overlap = set(item.mood_support_concerns or []) & concern_set
            for key in overlap:
                per_concern[key].append(item)
        # Prefer items dedicated to a single concern before broad multi-concern
        # blends, so a poor-sleep report surfaces a sleep-specific option.
        for key in per_concern:
            per_concern[key].sort(key=lambda candidate: (len(candidate.mood_support_concerns or []), candidate.name))
        # Round-robin across concerns so every active concern gets representation
        # even when the overall list is capped.
        selected = {}
        for offset in range(self.PER_CONCERN_LIMIT):
            for key in concerns:
                bucket = per_concern[key]
                if offset < len(bucket):
                    item = bucket[offset]
                    selected.setdefault(item.pk, item)
        ordered_items = list(selected.values())[: self.MAX_SUGGESTIONS]
        suggestions = []
        for item in ordered_items:
            overlap = set(item.mood_support_concerns or []) & concern_set
            entry = SupplementRecommendationService.serialize_supplement(item)
            ordered_keys = [key for key in self.SIGNALS if key in overlap]
            entry["concern_keys"] = ordered_keys
            entry["concern_labels"] = [str(self.SIGNALS[key][3]) for key in ordered_keys]
            entry["form_label"] = str(item.get_form_display())
            entry["is_reviewed"] = item.is_reviewed
            if not item.is_reviewed:
                entry["review_reasons"] = list(entry.get("review_reasons") or []) + [
                    str(_("بازبینی علمی این مکمل ثبت نشده است."))
                ]
                entry["review_required"] = True
            suggestions.append(entry)
        return suggestions
