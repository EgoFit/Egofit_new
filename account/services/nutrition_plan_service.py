from __future__ import annotations

from datetime import time
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from account.domain.nutrition_food_tags import (
    MEAL_COMPATIBLE_SLOTS as DOMAIN_MEAL_COMPATIBLE_SLOTS,
)
from account.domain.nutrition_meal_schedule import is_snack_meal, meal_names_for_counts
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
        "food_id", "name", "amount", "grams", "day_number", "meal", "meal_time", "calories_kcal", "protein_g",
        "carbs_g", "fat_g", "fiber_g", "sugar_alcohols_g", "note", "macros_source",
    }

    MEAL_GROUPS = ("breakfast", "lunch", "dinner", "snack")
    MEAL_VALUES = (
        "breakfast", "lunch", "dinner", "snack", "snack_2", "snack_3",
        "pre_workout", "post_workout",
    )
    MEAL_COMPATIBLE_SLOTS = DOMAIN_MEAL_COMPATIBLE_SLOTS
    MEAL_SLOT_GROUPS = {
        "breakfast": frozenset({"breakfast"}),
        "lunch": frozenset({"lunch"}),
        "dinner": frozenset({"dinner"}),
        "snack": frozenset({"snack", "pre_workout", "post_workout", "snack_2", "snack_3"}),
    }
    FOOD_ROLE_ORDER = {
        "breakfast": ("carb_main", "protein_main", "dairy", "fruit", "fat", "vegetable", "snack", "beverage"),
        "lunch": ("protein_main", "carb_main", "vegetable", "fat", "fruit", "dairy", "beverage", "snack"),
        "dinner": ("protein_main", "vegetable", "carb_main", "fat", "fruit", "dairy", "beverage", "snack"),
        "snack": ("snack", "fruit", "dairy", "protein_main", "carb_main", "fat", "beverage", "vegetable"),
    }

    MACRO_FIELDS = {
        "calories_kcal": "calories_kcal",
        "protein_g": "protein_g",
        "carbs_g": "carbs_g",
        "fat_g": "fat_g",
        "fiber_g": "fiber_g",
        "sugar_alcohols_g": "sugar_alcohols_g",
    }

    @classmethod
    def meal_group_for_value(cls, meal):
        """Map a saved meal value to one of the four planner sections."""
        value = str(meal or "").strip().lower()
        if value in cls.MEAL_GROUPS:
            return value
        if value.startswith("snack_") or value in {"pre_workout", "post_workout"}:
            return "snack"
        return "other"

    @classmethod
    def meal_groups_for_food(cls, food):
        """Return meal sections compatible with a library food's slot tags.

        Meal-specific tags stay in their matching section. A generic snack tag
        also appears in both workout snack sections.
        """
        raw_slots = getattr(food, "meal_slots", None) or []
        if not isinstance(raw_slots, (list, tuple, set)):
            raw_slots = [raw_slots]
        slots = {str(value).strip().lower() for value in raw_slots if value}
        if not slots:
            return []
        return [
            group for group in cls.MEAL_GROUPS
            if slots.intersection(cls.MEAL_SLOT_GROUPS[group])
        ]

    @classmethod
    def meal_values_for_food(cls, food):
        """Return exact planner meal values allowed by a food's library tags.

        Untagged foods and unknown legacy tags are not usable in the manual
        editor. Generic snack tags allow both workout snack slots, while an
        explicit pre/post tag remains directional.
        """
        raw_slots = getattr(food, "meal_slots", None) or []
        if not isinstance(raw_slots, (list, tuple, set)):
            raw_slots = [raw_slots]
        slots = {str(value).strip().lower() for value in raw_slots if value}
        if not slots:
            return []
        return [
            meal for meal in cls.MEAL_VALUES
            if slots.intersection(cls.MEAL_COMPATIBLE_SLOTS.get(meal, frozenset()))
        ]

    @classmethod
    def default_meal_for_food(cls, food):
        """Choose a useful initial meal for quick-add and starter selections."""
        raw_slots = getattr(food, "meal_slots", None) or []
        if not isinstance(raw_slots, (list, tuple, set)):
            raw_slots = [raw_slots]
        slots = {str(value).strip().lower() for value in raw_slots if value}
        allowed_meals = cls.meal_values_for_food(food)
        if not allowed_meals:
            return ""
        role = getattr(food, "plan_role", "")
        if "pre_workout" in slots:
            return "pre_workout"
        if "post_workout" in slots:
            return "post_workout"
        if role in {NutritionFoodItem.PlanRole.SNACK, NutritionFoodItem.PlanRole.FRUIT,
                    NutritionFoodItem.PlanRole.DAIRY} and "snack" in allowed_meals:
            return "snack"
        for preferred in ("breakfast", "lunch", "dinner", "snack", "pre_workout", "post_workout"):
            if preferred in allowed_meals:
                return preferred
        return allowed_meals[0]

    @classmethod
    def compatible_meal_for_food(cls, food, requested_meal):
        """Keep a requested meal when compatible; otherwise choose a tagged slot."""
        if food is None:
            return requested_meal
        allowed_meals = cls.meal_values_for_food(food)
        if requested_meal in allowed_meals:
            return requested_meal
        default_meal = cls.default_meal_for_food(food)
        return default_meal if default_meal in allowed_meals else (allowed_meals[0] if allowed_meals else requested_meal)

    @classmethod
    def food_role_rank(cls, food, meal):
        """Rank a food's library role for the selected meal section."""
        group = cls.meal_group_for_value(meal)
        order = cls.FOOD_ROLE_ORDER.get(group, cls.FOOD_ROLE_ORDER["lunch"])
        try:
            return order.index(getattr(food, "plan_role", ""))
        except ValueError:
            return len(order)

    @classmethod
    def scale_food_nutrients(cls, food, grams):
        """Scale library nutrition values to the requested serving weight.

        Return ``None`` if a per-serving food has no usable serving weight so
        callers can keep the editor's current values intact.
        """
        try:
            grams = Decimal(str(grams))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if grams < 0:
            raise ValidationError({"grams": _("وزن غذا نمی‌تواند منفی باشد.")})

        if food.nutrition_basis == NutritionFoodItem.NutritionBasis.PER_100_G:
            divisor = Decimal("100")
        else:
            divisor = food.serving_grams
            if divisor is None or divisor <= 0:
                return None

        ratio = grams / divisor
        scaled = {}
        for item_field, food_field in cls.MACRO_FIELDS.items():
            value = getattr(food, food_field, None)
            scaled[item_field] = value * ratio if value is not None else None
        return scaled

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
            plan.source = data.get("source", plan.source or NutritionRecommendationPlan.Source.MANUAL)
            if plan.source not in NutritionRecommendationPlan.Source.values:
                raise ValidationError({"source": _("منبع برنامه معتبر نیست.")})
            try:
                plan.days_count = int(data.get("days_count", plan.days_count or 1))
            except (TypeError, ValueError):
                raise ValidationError({"days_count": _("طول برنامه معتبر نیست.")})
            if plan.days_count not in NutritionRecommendationPlan.DaysCount.values:
                raise ValidationError({"days_count": _("طول برنامه باید ۱، ۷، ۱۴ یا ۲۱ روز باشد.")})
            plan.generation_settings = data.get("generation_settings", plan.generation_settings or {})
            plan.targets_snapshot = data.get("targets_snapshot", plan.targets_snapshot or {})
            plan.generation_warnings = data.get("generation_warnings", plan.generation_warnings or [])
            # Any edit requires the staff member to review the current health
            # record again before publishing this version of the plan.
            plan.medical_review_fingerprint = ""
            plan.medical_review_acknowledged_by = None
            plan.medical_review_acknowledged_at = None
            if data.get("safety_acknowledged"):
                plan.safety_acknowledged_by = actor
                plan.safety_acknowledged_at = timezone.now()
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
            if "supplements" in data:
                from account.services.supplement_service import SupplementRecommendationService

                SupplementRecommendationService.save_nutrition_supplements(
                    plan=plan,
                    payload=data.get("supplements") or [],
                    athlete=plan.user,
                    actor=actor,
                )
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
            name_value = raw.get("name") or ""
            meal_value = raw.get("meal") or ""
            amount_value = raw.get("amount") or ""
            note_value = raw.get("note") or ""
            if not all(isinstance(value, str) for value in (name_value, meal_value, amount_value, note_value)):
                raise ValidationError({"items": _("نام، وعده، مقدار و یادداشت هر ردیف باید متن باشند.")})
            name = name_value.strip()
            meal = meal_value.strip()
            try:
                day_number = int(raw.get("day_number", 1))
            except (TypeError, ValueError):
                raise ValidationError({"items": _("شماره روز برنامه معتبر نیست.")})
            if day_number < 1 or day_number > plan.days_count:
                raise ValidationError({"items": _("شماره روز باید داخل بازهٔ طول برنامه باشد.")})
            if not name:
                raise ValidationError(_("نام غذا برای هر ردیف الزامی است."))
            if not meal:
                raise ValidationError(_("وعده برای هر ردیف الزامی است."))
            food = None
            food_id = raw.get("food_id")
            if food_id not in (None, ""):
                try:
                    food_id = int(food_id)
                    if food_id < 1:
                        raise ValueError
                    food = NutritionFoodItem.objects.filter(pk=food_id).first()
                except (TypeError, ValueError, OverflowError):
                    raise ValidationError({"items": _("شناسهٔ غذای کتابخانه معتبر نیست.")})
            meal = cls.compatible_meal_for_food(food, meal)
            grams = cls._optional_non_negative(raw.get("grams"), "grams")
            macros_source = raw.get("macros_source", "manual")
            if macros_source in (None, ""):
                macros_source = "manual"
            if not isinstance(macros_source, str) or macros_source not in {"auto", "manual"}:
                raise ValidationError({"items": _("منبع محاسبهٔ ماکرو معتبر نیست.")})
            scaled = (
                cls.scale_food_nutrients(food, grams)
                if macros_source == "auto" and food is not None and grams is not None
                else None
            )
            def macro_value(field, food_field=None):
                if scaled is not None:
                    return scaled[field]
                if field in raw:
                    return raw.get(field)
                return getattr(food, food_field or field, None)

            carbs_g = cls._non_negative(macro_value("carbs_g"), "carbs_g")
            fiber_value = macro_value("fiber_g")
            sugar_alcohols_value = macro_value("sugar_alcohols_g")
            fiber_g = cls._optional_non_negative(fiber_value, "fiber_g")
            sugar_alcohols_g = cls._optional_non_negative(sugar_alcohols_value, "sugar_alcohols_g")
            if fiber_g is not None and sugar_alcohols_g is not None and fiber_g + sugar_alcohols_g > carbs_g:
                raise ValidationError(_("مجموع فیبر و الکل‌های قندی یک ردیف نباید از کربوهیدرات کل بیشتر باشد."))
            created.append(
                NutritionRecommendationItem(
                    plan=plan,
                    day_number=day_number,
                    food=food,
                    name_snapshot=name[:160],
                    amount_text=amount_value[:160],
                    grams=grams,
                    meal=meal[:24],
                    meal_time=cls._optional_time(raw.get("meal_time"), "meal_time"),
                    calories_kcal=cls._non_negative(macro_value("calories_kcal"), "calories_kcal"),
                    protein_g=cls._non_negative(macro_value("protein_g"), "protein_g"),
                    carbs_g=carbs_g,
                    fat_g=cls._non_negative(macro_value("fat_g"), "fat_g"),
                    fiber_g=fiber_g,
                    sugar_alcohols_g=sugar_alcohols_g,
                    note=note_value[:240],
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
        for day_number in range(1, plan.days_count + 1):
            day_items = [item for item in items if item.day_number == day_number]
            if not day_items:
                raise ValidationError({"items": _("برای هر روز برنامه دست‌کم یک وعده لازم است.")})
            previous_offset = -1
            for item in day_items:
                if item.meal_time is None:
                    raise ValidationError({"items": _("برای انتشار برنامهٔ فستینگ، ساعت هر وعده را وارد کنید.")})
                if not time_in_eating_window(item.meal_time, plan.eating_window_start, duration):
                    raise ValidationError({"items": _("ساعت همهٔ وعده‌ها باید داخل پنجرهٔ غذا باشد.")})
                offset = eating_window_offset(item.meal_time, plan.eating_window_start)
                if offset < previous_offset:
                    raise ValidationError({"items": _("وعده‌ها باید به ترتیب زمانی ثبت شوند.")})
                previous_offset = offset

    @classmethod
    def _validate_pattern_compatibility(cls, plan):
        settings = plan.generation_settings or {}
        pattern = str(settings.get("dietary_pattern") or "").strip()
        if pattern in {"", "none", "other"}:
            return
        from account.services.nutrition_autoplan_service import NutritionAutoPlanService

        incompatible = [
            item.food.name
            for item in plan.items.select_related("food")
            if item.food_id and not NutritionAutoPlanService.food_is_pattern_compatible(
                item.food,
                pattern,
                ketogenic_protocol=plan.ketogenic_protocol or "",
            )
        ]
        if incompatible:
            raise ValidationError({"items": _("این غذاها با الگوی غذایی برنامه سازگار نیستند: %(names)s") % {
                "names": "، ".join(dict.fromkeys(incompatible)),
            }})

    @classmethod
    def publish(
        cls,
        *,
        plan,
        actor,
        medical_review_acknowledged=False,
        medical_review_fingerprint="",
    ):
        with transaction.atomic():
            plan = NutritionRecommendationPlan.objects.select_for_update().get(pk=plan.pk)
            if not plan.items.exists():
                raise ValidationError(_("برنامه بدون ردیف غذایی قابل انتشار نیست."))
            if plan.items.values("day_number").distinct().count() != plan.days_count:
                raise ValidationError(_("برای همهٔ روزهای برنامه باید وعده ثبت شود."))
            requires_safety_ack = bool((plan.targets_snapshot or {}).get("calorie_acknowledgement_required"))
            if requires_safety_ack and not plan.safety_acknowledged_at:
                raise ValidationError({"safety_acknowledged": _("کالری برنامه زیر کف برآوردشده است؛ برای انتشار، تأیید صریح مسئولیت لازم است.")})
            from account.services.nutrition_autoplan_service import NutritionAutoPlanService

            medical_fingerprint = NutritionAutoPlanService.current_medical_review_fingerprint(plan.user)
            medical_ack_is_current = bool(
                medical_fingerprint
                and plan.medical_review_acknowledged_at
                and plan.medical_review_fingerprint == medical_fingerprint
            )
            if medical_fingerprint and medical_review_acknowledged:
                if actor is None:
                    raise ValidationError({"medical_review_acknowledged": _("برای تأیید بازبینی سلامت، کاربر مسئول لازم است.")})
                if medical_review_fingerprint != medical_fingerprint:
                    raise ValidationError({
                        "medical_review_acknowledged": _(
                            "پروندهٔ سلامت پس از نمایش صفحه تغییر کرده است؛ صفحه را تازه‌سازی و سابقه را دوباره بررسی کنید."
                        )
                    })
                plan.medical_review_fingerprint = medical_fingerprint
                plan.medical_review_acknowledged_by = actor
                plan.medical_review_acknowledged_at = timezone.now()
                plan.save(update_fields=[
                    "medical_review_fingerprint", "medical_review_acknowledged_by",
                    "medical_review_acknowledged_at", "updated_at",
                ])
                medical_ack_is_current = True
            if medical_fingerprint and not medical_ack_is_current:
                raise ValidationError({
                    "medical_review_acknowledged": _(
                        "برای انتشار، سابقهٔ سلامت فعال را بررسی و تأیید کنید. اگر سابقه تازه تغییر کرده، صفحه را تازه‌سازی و دوباره بررسی کنید."
                    )
                })
            if not medical_fingerprint and plan.medical_review_acknowledged_at:
                plan.medical_review_fingerprint = ""
                plan.medical_review_acknowledged_by = None
                plan.medical_review_acknowledged_at = None
            if plan.source == NutritionRecommendationPlan.Source.AUTOMATIC:
                cls._validate_automatic_allocation(plan)
            plan.full_clean()
            cls._validate_fasting_schedule(plan)
            cls._validate_pattern_compatibility(plan)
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
                "medical_review_fingerprint", "medical_review_acknowledged_by",
                "medical_review_acknowledged_at",
            ])
            return plan

    @classmethod
    def _validate_automatic_allocation(cls, plan):
        targets = plan.targets_snapshot or {}
        policy = targets.get("allocation_policy") or (plan.generation_settings or {}).get("allocation_policy") or {}
        policy_version = policy.get("version")
        if policy_version not in {2, 3}:
            raise ValidationError({"items": _("این پیش‌نویس خودکار با قواعد فعلی تخصیص ساخته نشده است؛ پیش از انتشار برنامه را دوباره تولید کنید.")})
        try:
            calorie_ceiling = float(policy["effective_calorie_ceiling_kcal"])
            protein_target = float(targets["protein_g"])
            weight_kg = float(targets["weight_kg"])
            tdee = float(targets["tdee_kcal"])
            snapshot_calories = float(targets["calories_kcal"])
            expected_mains = int(policy["main_meals_per_day"])
            configured_snacks = int(policy["snacks_per_day"])
            policy_snack_ratio = float(policy["snack_to_main_ratio"])
            minimum_snack_ratio = float(policy["snack_to_main_ratio_min"])
            maximum_snack_ratio = float(policy["snack_to_main_ratio_max"])
            if policy_version == 3:
                training_time = str(policy["training_time"])
                expected_meals = meal_names_for_counts(expected_mains, configured_snacks, training_time)
                stored_expected_meals = policy["expected_meals"]
                if stored_expected_meals != expected_meals:
                    raise ValueError("expected meal structure does not match settings")
                expected_snacks = sum(1 for meal in expected_meals if is_snack_meal(meal))
                if int(policy["effective_snack_events_per_day"]) != expected_snacks:
                    raise ValueError("effective snack count does not match settings")
                if int(policy["effective_eating_events_per_day"]) != len(expected_meals):
                    raise ValueError("effective event count does not match settings")
            else:
                expected_snacks = configured_snacks
                expected_meals = None
        except (KeyError, TypeError, ValueError):
            raise ValidationError({"items": _("اطلاعات تخصیص برنامهٔ خودکار ناقص است؛ برنامه را دوباره تولید کنید.")})
        if (
            calorie_ceiling <= 0 or weight_kg <= 0 or expected_mains < 1 or expected_snacks < 0
            or abs(snapshot_calories - calorie_ceiling) > 0.1 or calorie_ceiling > tdee + 0.1
            or abs(policy_snack_ratio - 0.225) > 0.0001
            or abs(minimum_snack_ratio - 0.15) > 0.0001
            or abs(maximum_snack_ratio - 0.30) > 0.0001
            or protein_target < weight_kg - 0.001
            or protein_target > weight_kg * 3.3 + 0.001
        ):
            raise ValidationError({"items": _("اطلاعات تخصیص برنامهٔ خودکار معتبر نیست؛ برنامه را دوباره تولید کنید.")})
        protein_ceiling = weight_kg * 3.3
        snack_meals = {"snack", "snack_2", "snack_3", "pre_workout", "post_workout"}
        items = list(plan.items.all())
        for day_number in range(1, plan.days_count + 1):
            day_items = [item for item in items if item.day_number == day_number]
            if not day_items:
                raise ValidationError({"items": _("برای هر روز برنامه باید وعده ثبت شود.")})
            main_events = {item.meal for item in day_items if item.meal not in snack_meals and not item.meal.startswith("snack_")}
            snack_events = {item.meal for item in day_items if item.meal in snack_meals or item.meal.startswith("snack_")}
            if (
                len(main_events) != expected_mains
                or len(snack_events) != expected_snacks
                or (expected_meals is not None and {item.meal for item in day_items} != set(expected_meals))
            ):
                raise ValidationError({"items": _("تعداد وعده‌ها یا میان‌وعده‌های روز %(day)s با قواعد تولید برنامه هماهنگ نیست.") % {"day": day_number}})
            calories = sum(float(item.calories_kcal or 0) for item in day_items)
            protein = sum(float(item.protein_g or 0) for item in day_items)
            if calories > calorie_ceiling + 0.001:
                raise ValidationError({"items": _("کالری روز %(day)s از سقف %(ceiling)s کیلوکالری بیشتر است.") % {"day": day_number, "ceiling": round(calorie_ceiling)}})
            if calories < calorie_ceiling * 0.95:
                raise ValidationError({"items": _("کالری روز %(day)s باید دست‌کم ۹۵٪ سقف برنامه باشد.") % {"day": day_number}})
            if protein + 0.001 < protein_target:
                raise ValidationError({"items": _("پروتئین روز %(day)s از هدف %(target)s گرم کمتر است.") % {"day": day_number, "target": round(protein_target)}})
            if protein > protein_ceiling + 0.001:
                raise ValidationError({"items": _("پروتئین روز %(day)s از سقف ۳٫۳ گرم به‌ازای هر کیلوگرم وزن بدن بیشتر است.") % {"day": day_number}})
            if snack_events:
                meal_calories = {}
                for item in day_items:
                    meal_calories[item.meal] = meal_calories.get(item.meal, 0) + float(item.calories_kcal or 0)
                main_average = sum(meal_calories[meal] for meal in main_events) / len(main_events)
                for meal in snack_events:
                    ratio = meal_calories[meal] / max(main_average, 0.1)
                    if not minimum_snack_ratio - 0.001 <= ratio <= maximum_snack_ratio + 0.001:
                        raise ValidationError({"items": _("کالری هر میان‌وعدهٔ روز %(day)s باید بین ۱۵ تا ۳۰ درصد میانگین وعده‌های اصلی باشد.") % {"day": day_number}})

    @classmethod
    def archive(cls, *, plan):
        plan.status = NutritionRecommendationPlan.Status.ARCHIVED
        plan.save(update_fields=["status", "updated_at"])
        return plan
