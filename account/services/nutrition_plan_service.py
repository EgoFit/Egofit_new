from __future__ import annotations

from datetime import time
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from account.domain.nutrition_timing import (
    EATING_WINDOW_MINUTES,
    eating_window_offset,
    time_in_eating_window,
)
from account.models import (
    NutritionFoodItem,
    NutritionRecommendationItem,
    NutritionRecommendationPlan,
)


class NutritionPlanService:
    """Persist, publish and read manually curated nutrition plans.

    All totals are calculated server-side from the item rows so that a client
    cannot inflate or deflate the reported macros. Item values are snapshotted
    so later library edits never mutate a saved plan.
    """

    ITEM_FIELDS = {
        "food_id", "name", "amount", "meal", "meal_time", "calories_kcal", "protein_g",
        "carbs_g", "fat_g", "fiber_g", "sugar_alcohols_g", "note",
    }

    @classmethod
    def get_or_create_draft(cls, user, *, created_by=None):
        draft = (
            NutritionRecommendationPlan.objects.filter(
                user=user,
                status=NutritionRecommendationPlan.Status.DRAFT,
            )
            .order_by("-updated_at", "-pk")
            .first()
        )
        if draft is not None:
            return draft
        return NutritionRecommendationPlan.objects.create(
            user=user,
            title=_("برنامه تغذیه %(name)s") % {"name": user.fullname},
            created_by=created_by,
        )

    @classmethod
    def latest_published(cls, user):
        return (
            NutritionRecommendationPlan.objects.filter(
                user=user,
                status=NutritionRecommendationPlan.Status.PUBLISHED,
            )
            .prefetch_related("items")
            .order_by("-published_at", "-pk")
            .first()
        )

    @classmethod
    def save_plan(cls, *, user, data, instance=None, actor=None):
        """Create or update a draft plan from a validated payload."""
        with transaction.atomic():
            plan = instance or cls.get_or_create_draft(user, created_by=actor)
            if plan.status == NutritionRecommendationPlan.Status.ARCHIVED:
                raise ValidationError(_("برنامه بایگانی‌شده قابل ویرایش نیست؛ یک پیش‌نویس جدید بسازید."))
            plan.title = (data.get("title") or plan.title or "").strip() or plan.title
            ketogenic_protocol = data.get("ketogenic_protocol", plan.ketogenic_protocol) or ""
            if ketogenic_protocol not in NutritionRecommendationPlan.KetogenicProtocol.values:
                raise ValidationError({"ketogenic_protocol": _("پروتکل کتوژنیک معتبر نیست.")})
            plan.ketogenic_protocol = ketogenic_protocol
            fasting_protocol = data.get("fasting_protocol", plan.fasting_protocol) or ""
            if fasting_protocol not in NutritionRecommendationPlan.FastingProtocol.values:
                raise ValidationError({"fasting_protocol": _("پروتکل فستینگ معتبر نیست.")})
            plan.fasting_protocol = fasting_protocol
            if "fasting_protocol" in data and not fasting_protocol:
                if "eating_window_start" not in data:
                    plan.eating_window_start = None
                if "eating_window_end" not in data:
                    plan.eating_window_end = None
            plan.eating_window_start = cls._optional_time(
                data.get("eating_window_start", plan.eating_window_start), "eating_window_start"
            )
            plan.eating_window_end = cls._optional_time(
                data.get("eating_window_end", plan.eating_window_end), "eating_window_end"
            )
            plan.workout_time = cls._optional_time(
                data.get("workout_time", plan.workout_time), "workout_time"
            )
            plan.athlete_note = data.get("athlete_note", plan.athlete_note) or ""
            plan.internal_note = data.get("internal_note", plan.internal_note) or ""
            plan.valid_from = data.get("valid_from", plan.valid_from) or None
            plan.valid_to = data.get("valid_to", plan.valid_to) or None
            if actor is not None and plan.created_by_id is None:
                plan.created_by = actor
            plan.full_clean()
            plan.save()
            if "items" in data:
                cls._replace_items(plan, data.get("items") or [])
            plan.recalculate_totals()
            return plan

    @classmethod
    def _replace_items(cls, plan, items):
        plan.items.all().delete()
        created = []
        for index, raw in enumerate(items):
            if not isinstance(raw, dict):
                raise ValidationError(_("ساختار ردیف‌های برنامه نامعتبر است."))
            unknown = set(raw) - cls.ITEM_FIELDS
            if unknown:
                raise ValidationError({"items": _("فیلدهای ردیف برنامه پشتیبانی نمی‌شوند: %(fields)s") % {
                    "fields": ", ".join(sorted(unknown)),
                }})
            name = (raw.get("name") or "").strip()
            meal = (raw.get("meal") or "").strip()
            if not name:
                raise ValidationError(_("نام غذا برای هر ردیف الزامی است."))
            if not meal:
                raise ValidationError(_("وعده برای هر ردیف الزامی است."))
            food = None
            food_id = raw.get("food_id")
            if food_id not in (None, ""):
                food = NutritionFoodItem.objects.filter(pk=food_id).first()
            carbs_g = cls._non_negative(raw.get("carbs_g"), "carbs_g")
            fiber_value = raw.get("fiber_g", getattr(food, "fiber_g", None))
            sugar_alcohols_value = raw.get("sugar_alcohols_g", getattr(food, "sugar_alcohols_g", None))
            fiber_g = cls._optional_non_negative(fiber_value, "fiber_g")
            sugar_alcohols_g = cls._optional_non_negative(sugar_alcohols_value, "sugar_alcohols_g")
            if fiber_g is not None and sugar_alcohols_g is not None and fiber_g + sugar_alcohols_g > carbs_g:
                raise ValidationError(_("مجموع فیبر و الکل‌های قندی یک ردیف نباید از کربوهیدرات کل بیشتر باشد."))
            created.append(
                NutritionRecommendationItem(
                    plan=plan,
                    food=food,
                    name_snapshot=name[:160],
                    amount_text=(raw.get("amount") or "")[:160],
                    meal=meal[:24],
                    meal_time=cls._optional_time(raw.get("meal_time"), "meal_time"),
                    calories_kcal=cls._non_negative(raw.get("calories_kcal"), "calories_kcal"),
                    protein_g=cls._non_negative(raw.get("protein_g"), "protein_g"),
                    carbs_g=carbs_g,
                    fat_g=cls._non_negative(raw.get("fat_g"), "fat_g"),
                    fiber_g=fiber_g,
                    sugar_alcohols_g=sugar_alcohols_g,
                    note=(raw.get("note") or "")[:240],
                    sort_order=index,
                )
            )
        if not created:
            raise ValidationError(_("برنامه باید حداقل یک ردیف غذایی داشته باشد."))
        NutritionRecommendationItem.objects.bulk_create(created)

    @staticmethod
    def _non_negative(value, field):
        if value in (None, ""):
            return Decimal("0")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError(_("مقدار %(field)s نامعتبر است.") % {"field": field})
        if number < 0:
            raise ValidationError(_("مقدار %(field)s نمی‌تواند منفی باشد.") % {"field": field})
        return number

    @staticmethod
    def _optional_non_negative(value, field):
        if value in (None, ""):
            return None
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError(_("مقدار %(field)s نامعتبر است.") % {"field": field})
        if number < 0:
            raise ValidationError(_("مقدار %(field)s نمی‌تواند منفی باشد.") % {"field": field})
        return number

    @staticmethod
    def _optional_time(value, field):
        if value in (None, ""):
            return None
        if isinstance(value, time):
            if value.tzinfo is not None:
                raise ValidationError({field: _("ساعت باید بدون منطقهٔ زمانی و به‌صورت ساعت محلی ثبت شود.")})
            return value.replace(second=0, microsecond=0)
        try:
            parsed = time.fromisoformat(str(value))
        except (TypeError, ValueError):
            raise ValidationError({field: _("ساعت واردشده معتبر نیست.")})
        if parsed.tzinfo is not None:
            raise ValidationError({field: _("ساعت باید بدون منطقهٔ زمانی و به‌صورت ساعت محلی ثبت شود.")})
        return parsed.replace(second=0, microsecond=0)

    @classmethod
    def _validate_fasting_schedule(cls, plan):
        if not plan.fasting_protocol:
            return
        duration = EATING_WINDOW_MINUTES[plan.fasting_protocol]
        items = list(plan.items.all())
        if not items:
            raise ValidationError(_("برنامهٔ فستینگ باید دست‌کم یک وعدهٔ زمان‌دار داشته باشد."))
        previous_offset = -1
        for item in items:
            if item.meal_time is None:
                raise ValidationError({"items": _("برای انتشار برنامهٔ فستینگ، ساعت هر وعده را وارد کنید.")})
            if not time_in_eating_window(item.meal_time, plan.eating_window_start, duration):
                raise ValidationError({"items": _("ساعت همهٔ وعده‌ها باید داخل پنجرهٔ غذا باشد.")})
            offset = eating_window_offset(item.meal_time, plan.eating_window_start)
            if offset < previous_offset:
                raise ValidationError({"items": _("وعده‌ها باید به ترتیب زمانی ثبت شوند.")})
            previous_offset = offset

    @classmethod
    def publish(cls, *, plan, actor):
        with transaction.atomic():
            plan = NutritionRecommendationPlan.objects.select_for_update().get(pk=plan.pk)
            if not plan.items.exists():
                raise ValidationError(_("برنامه بدون ردیف غذایی قابل انتشار نیست."))
            plan.full_clean()
            cls._validate_fasting_schedule(plan)
            plan.recalculate_totals(save=False)
            NutritionRecommendationPlan.objects.filter(
                user=plan.user,
                status=NutritionRecommendationPlan.Status.PUBLISHED,
            ).exclude(pk=plan.pk).update(status=NutritionRecommendationPlan.Status.ARCHIVED)
            plan.status = NutritionRecommendationPlan.Status.PUBLISHED
            plan.published_by = actor
            plan.published_at = timezone.now()
            plan.save(update_fields=[
                "status", "published_by", "published_at", "updated_at",
                "total_calories_kcal", "total_protein_g", "total_carbs_g", "total_fat_g",
                "total_fiber_g", "total_net_carbs_g",
            ])
            return plan

    @classmethod
    def archive(cls, *, plan):
        plan.status = NutritionRecommendationPlan.Status.ARCHIVED
        plan.save(update_fields=["status", "updated_at"])
        return plan
