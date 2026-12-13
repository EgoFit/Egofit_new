from __future__ import annotations

from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from account.models import (
    NutritionFoodItem,
    NutritionPreferenceProfile,
    NutritionRecommendationPlan,
)
from account.domain.body_composition.calculator import calculate_protein_range
from account.services.somatotype_service import dominant_somatotype


class NutritionGuidanceService:
    """Build transparent, reviewable food guidance from structured preferences.

    The food catalogue lives in the database (``NutritionFoodItem``) so that
    administrators can grow the library over time. Only active and
    scientifically reviewed rows feed automatic suggestions. Free-text
    exclusions are surfaced for review but are never auto-interpreted; only the
    structured exclusion keys are used to hard-filter foods.
    """

    GOAL_LABELS = {
        "general": _("سلامت عمومی"),
        "performance": _("عملکرد ورزشی"),
        "muscle_gain": _("عضله‌سازی"),
        "body_composition": _("ترکیب بدنی"),
        "habits": _("بهبود عادت‌های غذایی"),
    }

    MEDITERRANEAN_GUIDANCE = {
        "label": _("محتوای ارائه‌شده از سوی کاربر؛ بازبینی علمی‌نشده"),
        "items": (
            _("متن ارسالی بر سبزیجات، حبوبات، میوه، غلات کامل، مغزها و روغن زیتون تأکید دارد."),
            _("ماهی، تخم‌مرغ و لبنیات تخمیری در همان متن به‌عنوان گزینه‌های غذایی مطرح شده‌اند."),
            _("متن کاربر بازهٔ ۱٫۸ تا ۲٫۲ گرم پروتئین به‌ازای هر کیلوگرم و نمونهٔ ۳۰۰۰ تا ۳۱۰۰ کیلوکالری برای ورزشکار فرضی ۸۰ کیلوگرمی را مطرح می‌کند؛ این اعداد هدف خودکار این سامانه نیستند."),
            _("ادعاهای متن دربارهٔ پلی‌فنول‌ها، التهاب و افزایش عملکرد ورزشی بازبینی نشده‌اند و به‌عنوان نتیجهٔ تضمینی استفاده نمی‌شوند."),
            _("مقدار و ترکیب وعده‌ها را بر اساس داده‌های فرد، هدف انرژی، تمرین و برنامهٔ بازبینی‌شده تنظیم کنید؛ بخش مکمل متن به‌صورت خودکار دوز یا توصیه تولید نمی‌کند."),
        ),
        "note": _("این خلاصه توصیهٔ پزشکی یا تجویز مکمل نیست؛ ادعاهای عملکردی و عددی متن تا بازبینی متخصص تأییدشده محسوب نمی‌شوند."),
    }

    SOMATOTYPE_LABELS = {
        "endomorphy": _("اندومورف"),
        "mesomorphy": _("مزومورف"),
        "ectomorphy": _("اکتومورف"),
        "balanced": _("متعادل"),
    }

    MAX_FOODS_BASE = 8
    MAX_FOODS_WITH_SOMATOTYPE = 12
    BALANCED_THRESHOLD = 0.5

    @classmethod
    def build(
        cls,
        user,
        *,
        body_composition=None,
        goal=None,
        somatotype=None,
    ):
        preferences = NutritionPreferenceProfile.objects.filter(user=user).first()
        pattern = getattr(preferences, "dietary_pattern", "") or NutritionPreferenceProfile.Pattern.NO_PREFERENCE
        goal_key = goal or getattr(preferences, "goal", "") or "general"
        if goal_key not in cls.GOAL_LABELS:
            goal_key = "general"

        weight = cls._number(getattr(user, "weight_kg", None))
        protein_min, protein_max = cls._protein_range(
            weight,
            body_composition,
            nutrition_goal=goal_key,
            energy_goal=getattr(preferences, "energy_goal", "") if preferences else "",
            training_time=getattr(preferences, "training_time", "") if preferences else "",
        )
        somatotype_context = cls._somatotype_context(somatotype)
        dominant = somatotype_context["dominant"] if somatotype_context else None

        calories = cls._calorie_target(
            body_composition,
            preferences=preferences,
        )
        supported_energy_goals = {
            NutritionPreferenceProfile.EnergyGoal.LOSS,
            NutritionPreferenceProfile.EnergyGoal.MAINTAIN,
            NutritionPreferenceProfile.EnergyGoal.GAIN,
        }
        if calories is not None:
            calories_basis = _("برآورد بر پایهٔ هدف انتخاب‌شده و دادهٔ آنالیز فعلی")
        elif getattr(preferences, "energy_goal", "") not in supported_energy_goals:
            calories_basis = _(
                "برای نمایش کالری، هدف انرژی را روی کاهش وزن، حفظ وزن یا افزایش وزن تنظیم کنید."
            )
        else:
            calories_basis = _(
                "برای برآورد کالری، وزن، قد، سن و جنسیت ثبت‌شده در پروفایل را کامل کنید."
            )

        manual_plan = cls._manual_plan(user)
        manual_food_names = cls._manual_food_names(manual_plan)
        fasting_preference = getattr(preferences, "fasting_protocol", "") or ""
        fasting_context = {
            "available": bool(fasting_preference or (manual_plan and manual_plan["fasting_protocol"])),
            "preference_protocol": fasting_preference,
            "preference_protocol_label": (
                preferences.get_fasting_protocol_display() if preferences and fasting_preference else ""
            ),
            "preferred_window_start": (
                preferences.preferred_eating_window_start.strftime("%H:%M")
                if preferences and preferences.preferred_eating_window_start else None
            ),
            "preferred_window_end": (
                preferences.preferred_eating_window_end.strftime("%H:%M")
                if preferences and preferences.preferred_eating_window_end else None
            ),
            "coach_approved": bool(manual_plan and manual_plan["fasting_protocol"]),
            "plan": manual_plan if manual_plan and manual_plan["fasting_protocol"] else None,
        }

        foods = cls._select_foods(
            pattern=pattern,
            goal=goal_key,
            preferences=preferences,
            dominant=dominant,
            excluded_names=manual_food_names,
            limit=cls.MAX_FOODS_WITH_SOMATOTYPE if somatotype_context and somatotype_context["complete"] else cls.MAX_FOODS_BASE,
        )
        total_protein = round(sum(item["protein_g"] for item in foods), 1)
        total_calories = round(sum(item["calories_kcal"] for item in foods))

        warnings = []
        if getattr(preferences, "dietary_exclusions", "").strip():
            warnings.append(
                _("متن پرهیز غذایی همان‌طور که ثبت شده نمایش داده می‌شود و برای حذف خودکار غذاها تفسیر نشده است؛ پیش از اجرا آن را با ورزشکار بررسی کنید.")
            )
        if not preferences:
            warnings.append(
                _("هدف و الگوی غذایی ثبت نشده است؛ این فهرست فقط یک نمونهٔ عمومی است.")
            )
        elif not preferences.goal:
            warnings.append(_("هدف غذایی ثبت نشده است؛ پیشنهادها با هدف عمومی ساخته شده‌اند."))
        if calories is None:
            warnings.append(_("کالری هدف نمایش داده نمی‌شود؛ هدف انرژی مشخص و دادهٔ آنالیز کافی لازم است."))
        if fasting_preference and not fasting_context["coach_approved"]:
            warnings.append(_("ترجیح فستینگ ثبت شده اما هنوز در برنامهٔ مربی تأیید و زمان‌بندی نشده است؛ آن را برنامهٔ اجرایی تلقی نکنید."))
        if fasting_context["available"]:
            warnings.append(_("فستینگ برای همه مناسب نیست. در صورت بیماری، داروی نیازمند مصرف با غذا، سابقهٔ اختلال خوردن یا افت عملکرد و ریکاوری، پیش از اجرا با متخصص مشورت کنید."))
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and not manual_plan:
            warnings.append(_("الگوی کتوژنیک ثبت شده است؛ پروتکل و برنامهٔ وعده‌ای باید توسط مربی تنظیم و بازبینی شود. مقدار پروتئین همچنان بر پایهٔ وزن و هدف تمرینی برآورد می‌شود."))
        if (
            pattern == NutritionPreferenceProfile.Pattern.KETOGENIC
            and manual_plan
            and not manual_plan["ketogenic_protocol"]
        ):
            warnings.append(_("پروتکل کتوژنیک هنوز در برنامه ثبت نشده است؛ پیش از اجرا با مربی هماهنگ کنید."))
        if (
            pattern == NutritionPreferenceProfile.Pattern.KETOGENIC
            and manual_plan
            and manual_plan["totals"]["net_carbs_g"] is None
        ):
            warnings.append(_("کربوهیدرات خالص برنامه کامل محاسبه نشده است؛ دست‌کم یک ردیف مقدار فیبر یا الکل قندی ثبت‌شده ندارد."))
        if preferences and preferences.structured_exclusions_list:
            warnings.append(
                _("غذاهای دارای تگ پرهیز ساختاریافته (%(items)s) به‌صورت خودکار حذف شده‌اند.")
                % {"items": "، ".join(preferences.structured_exclusions_list)}
            )
        if pattern == NutritionPreferenceProfile.Pattern.MEDITERRANEAN and not foods:
            warnings.append(
                _("هنوز غذای فعال و بازبینی‌شده‌ای با برچسب الگوی مدیترانه‌ای در کتابخانه نیست؛ از این ترجیح برنامهٔ خودکار ساخته نشده است.")
            )
        if pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
            warnings.append(
                _("رژیم پروتئین بالا برای افراد با بیماری کلیوی، نقرس یا محدودیت پزشکی بدون تأیید متخصص مناسب نیست.")
            )
        if pattern == NutritionPreferenceProfile.Pattern.PALEO:
            warnings.append(
                _("رژیم پالئو ممکن است کلسیم، فیبر و ویتامین D کافی تأمین نکند؛ مکمل خودکار تجویز نمی‌شود.")
            )

        return {
            "available": bool(foods) or bool(manual_plan) or pattern in {
                NutritionPreferenceProfile.Pattern.KETOGENIC,
                NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
                NutritionPreferenceProfile.Pattern.HIGH_PROTEIN,
                NutritionPreferenceProfile.Pattern.PALEO,
            } or fasting_context["available"],
            "goal": goal_key,
            "goal_label": cls.GOAL_LABELS[goal_key],
            "pattern": pattern,
            "pattern_label": dict(NutritionPreferenceProfile.Pattern.choices).get(pattern, pattern),
            "is_ketogenic": pattern == NutritionPreferenceProfile.Pattern.KETOGENIC,
            "pattern_guidance": (
                {
                    **cls.MEDITERRANEAN_GUIDANCE,
                    "available": True,
                }
                if pattern == NutritionPreferenceProfile.Pattern.MEDITERRANEAN
                else {"available": False}
            ),
            "targets": {
                "calories_kcal": calories,
                "protein_min_g": protein_min,
                "protein_max_g": protein_max,
                "water_ml": None,
                "calories_status": "estimated" if calories is not None else "not_set",
                "calories_basis": calories_basis,
            },
            "foods": foods,
            "meal_groups": cls._meal_groups(foods),
            "totals": {
                "calories_kcal": total_calories,
                "protein_g": total_protein,
            },
            "manual_plan": manual_plan,
            "fasting": fasting_context,
            "future_changes": cls._future_changes(goal_key, protein_min, protein_max, weight, pattern=pattern),
            "preferences_text": getattr(preferences, "food_preferences", "") or "",
            "exclusions_text": getattr(preferences, "dietary_exclusions", "") or "",
            "warnings": warnings,
            "somatotype": somatotype_context,
        }

    # -- numeric helpers -------------------------------------------------
    @staticmethod
    def _number(value):
        if value in (None, ""):
            return None
        try:
            return float(Decimal(str(value)))
        except (TypeError, ValueError, ArithmeticError):
            return None

    @classmethod
    def _protein_range(
        cls,
        weight,
        body_composition,
        *,
        nutrition_goal=None,
        energy_goal=None,
        training_time=None,
    ):
        if body_composition:
            low = body_composition.get("protein_min_g")
            high = body_composition.get("protein_max_g")
            if low is not None and high is not None:
                return round(float(low)), round(float(high))
            age_years = body_composition.get("age_years")
        else:
            age_years = None
        return calculate_protein_range(
            weight,
            age_years=age_years,
            nutrition_goal=nutrition_goal,
            energy_goal=energy_goal,
            training_time=training_time,
        )

    @classmethod
    def _calorie_target(cls, body_composition, *, preferences=None):
        if not body_composition or preferences is None:
            return None
        energy_goal = getattr(preferences, "energy_goal", "") or ""
        target_key = {
            NutritionPreferenceProfile.EnergyGoal.LOSS: "calories_for_loss",
            NutritionPreferenceProfile.EnergyGoal.MAINTAIN: "tdee",
            NutritionPreferenceProfile.EnergyGoal.GAIN: "calories_for_gain",
        }.get(energy_goal)
        if not target_key:
            return None
        value = body_composition.get(target_key)
        if value in (None, ""):
            return None
        try:
            return round(float(Decimal(str(value))))
        except (TypeError, ValueError, ArithmeticError):
            return None

    # -- selection -------------------------------------------------------
    @classmethod
    def _eligible_foods(cls):
        return NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("pk")

    @classmethod
    def _select_foods(cls, *, pattern, goal, preferences, dominant, excluded_names, limit):
        exclusions = set(preferences.structured_exclusions_list) if preferences else set()
        cuisine_preferences = set(preferences.cuisine_preferences_list) if preferences else set()
        selected = []
        for item in cls._eligible_foods():
            if not cls.food_matches_pattern(item, pattern):
                continue
            goal_tags = item.goal_tags or []
            acceptable_goal_tags = {goal}
            if goal == "muscle_gain":
                acceptable_goal_tags.update({"performance", "body_composition"})
            if goal != "general" and goal_tags and not acceptable_goal_tags.intersection(goal_tags):
                continue
            if exclusions and set(item.exclusion_tags or []) & exclusions:
                continue
            if excluded_names and item.name in excluded_names:
                continue
            multiplier = cls._serving_multiplier(item, dominant)
            cuisine_match = bool(cuisine_preferences.intersection(item.cuisine_tags or []))
            selected.append((cuisine_match, cls._serialize_food(item, multiplier)))

        if cuisine_preferences:
            # Keep the catalogue's stable order within each group, while making
            # tagged cuisine matches visible before fallback foods.
            selected.sort(key=lambda row: not row[0])
        return [food for _matches_cuisine, food in selected[:limit]]

    @classmethod
    def _serving_multiplier(cls, item, dominant):
        # Somatotype scores remain part of the analysis display; they do not
        # change food amounts or energy targets in automatic nutrition guidance.
        return Decimal("1.00")

    @staticmethod
    def food_matches_pattern(item, pattern):
        if pattern in {"", NutritionPreferenceProfile.Pattern.NO_PREFERENCE, NutritionPreferenceProfile.Pattern.OTHER}:
            return True
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
            # Compatibility is an explicit, reviewed food-library tag. Keep the
            # food visible when the source does not report sugar alcohols, but
            # leave its net-carbohydrate value unknown in the serialized data.
            return pattern in (item.dietary_patterns or [])
        return pattern in (item.dietary_patterns or [])

    @classmethod
    def _serialize_food(cls, item, multiplier):
        calories = Decimal(str(item.calories_kcal)) * multiplier
        protein = Decimal(str(item.protein_g)) * multiplier
        carbs = Decimal(str(item.carbs_g)) * multiplier
        fat = Decimal(str(item.fat_g)) * multiplier
        amount = str(item.serving_description or "")
        if multiplier != Decimal("1.00"):
            amount = _("%(amount)s (ضریب %(mult)s)") % {
                "amount": amount,
                "mult": f"{multiplier:.2f}",
            }
        return {
            "key": f"food-{item.pk}",
            "food_id": item.pk,
            "name": item.name,
            "amount": amount,
            "calories_kcal": round(float(calories), 1),
            "protein_g": round(float(protein), 1),
            "carbs_g": round(float(carbs), 1),
            "fiber_g": round(float(item.fiber_g) * float(multiplier), 1),
            "sugar_alcohols_g": (
                round(float(item.sugar_alcohols_g) * float(multiplier), 2)
                if item.sugar_alcohols_g is not None else None
            ),
            "net_carbs_g": (
                round(float(item.net_carbs_g) * float(multiplier), 2)
                if item.net_carbs_g is not None else None
            ),
            "fat_g": round(float(fat), 1),
            "meal": cls._meal_label(item),
            "meal_slots": list(item.meal_slots or []),
            "note": item.note,
            "serving_multiplier": float(multiplier),
        }

    @staticmethod
    def _meal_label(item):
        slots = item.meal_slots or []
        if not slots:
            return _("میان‌وعده")
        labels = {
            "breakfast": _("صبحانه"),
            "lunch": _("ناهار"),
            "dinner": _("شام"),
            "snack": _("میان‌وعده"),
            "pre_workout": _("قبل از تمرین"),
            "post_workout": _("بعد از تمرین"),
        }
        return "، ".join(labels.get(slot, slot) for slot in slots)

    @classmethod
    def _meal_groups(cls, foods):
        groups = {}
        for food in foods:
            groups.setdefault(food["meal"], []).append(food["name"])
        return [
            {"meal": meal, "foods": names}
            for meal, names in groups.items()
        ]

    # -- manual plan -----------------------------------------------------
    @classmethod
    def _manual_plan(cls, user):
        today = timezone.localdate()
        plan = (
            NutritionRecommendationPlan.objects.filter(
                user=user,
                status=NutritionRecommendationPlan.Status.PUBLISHED,
            )
            .filter(Q(valid_from__isnull=True) | Q(valid_from__lte=today))
            .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
            .prefetch_related("items", "supplement_items")
            .order_by("-published_at", "-pk")
            .first()
        )
        if plan is None:
            return None
        item_rows = []
        daily_totals = {}
        for item in plan.items.all():
            row = {
                "day_number": item.day_number,
                "name": item.name_snapshot,
                "amount": item.amount_text,
                "meal": item.meal,
                "meal_time": item.meal_time.strftime("%H:%M") if item.meal_time else None,
                "calories_kcal": float(item.calories_kcal),
                "protein_g": float(item.protein_g),
                "carbs_g": float(item.carbs_g),
                "fat_g": float(item.fat_g),
                "fiber_g": float(item.fiber_g) if item.fiber_g is not None else None,
                "sugar_alcohols_g": float(item.sugar_alcohols_g) if item.sugar_alcohols_g is not None else None,
                "net_carbs_g": (
                    float(item.carbs_g - item.fiber_g - item.sugar_alcohols_g)
                    if item.fiber_g is not None and item.sugar_alcohols_g is not None else None
                ),
                "net_carbs_known": item.fiber_g is not None and item.sugar_alcohols_g is not None,
                "note": item.note,
            }
            item_rows.append(row)
            total = daily_totals.setdefault(item.day_number, {key: 0.0 for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g")})
            for key in total:
                total[key] += row[key]
        day_numbers = sorted(daily_totals)
        today_day = 1
        if plan.valid_from:
            today_day = min(plan.days_count, max(1, (today - plan.valid_from).days + 1))
        days = [{"day_number": day, "totals": daily_totals[day]} for day in day_numbers]
        from account.services.supplement_service import SupplementRecommendationService

        supplements = SupplementRecommendationService.serialize_nutrition_items(plan)
        return {
            "id": plan.pk,
            "title": plan.title,
            "athlete_note": plan.athlete_note,
            "valid_from": plan.valid_from.isoformat() if plan.valid_from else None,
            "valid_to": plan.valid_to.isoformat() if plan.valid_to else None,
            "published_at": plan.published_at.isoformat() if plan.published_at else None,
            "days_count": plan.days_count,
            "today_day_number": today_day,
            "days": days,
            "ketogenic_protocol": plan.ketogenic_protocol,
            "ketogenic_protocol_label": plan.get_ketogenic_protocol_display(),
            "fasting_protocol": plan.fasting_protocol,
            "fasting_protocol_label": plan.get_fasting_protocol_display(),
            "eating_window_start": plan.eating_window_start.strftime("%H:%M") if plan.eating_window_start else None,
            "eating_window_end": plan.eating_window_end.strftime("%H:%M") if plan.eating_window_end else None,
            "workout_time": plan.workout_time.strftime("%H:%M") if plan.workout_time else None,
            "totals": {
                "calories_kcal": float(plan.total_calories_kcal),
                "protein_g": float(plan.total_protein_g),
                "carbs_g": float(plan.total_carbs_g),
                "fat_g": float(plan.total_fat_g),
                "fiber_g": float(plan.total_fiber_g) if plan.total_fiber_g is not None else None,
                "net_carbs_g": float(plan.total_net_carbs_g) if plan.total_net_carbs_g is not None else None,
                "net_carbs_known": plan.total_net_carbs_g is not None,
            },
            "items": item_rows,
            "supplements": supplements,
        }

    @staticmethod
    def _manual_food_names(manual_plan):
        if not manual_plan:
            return set()
        return {item["name"] for item in manual_plan["items"]}

    # -- narrative -------------------------------------------------------
    @staticmethod
    def _future_changes(goal, protein_min, protein_max, weight, *, pattern=""):
        protein_text = (
            _("%(min)s تا %(max)s گرم پروتئین در روز") % {"min": protein_min, "max": protein_max}
            if protein_min is not None and protein_max is not None
            else _("دریافت پروتئین را با مربی یا متخصص تغذیه تعیین کنید")
        )
        changes = [
            {
                "timeframe": _("همین هفته"),
                "title": _("یک منبع پروتئین به هر وعده اضافه کنید"),
                "action": protein_text,
            },
            {
                "timeframe": _("۲ تا ۴ هفته آینده"),
                "title": _("وعده‌های اطراف تمرین را ثابت کنید"),
                "action": (
                    _("زمان‌بندی کربوهیدرات را فقط بر پایهٔ پروتکل کتوژنیک ثبت‌شده و بازبینی مربی تنظیم کنید؛ آب را در طول روز پخش کنید.")
                    if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC
                    else _("کربوهیدرات و پروتئین را در وعدهٔ قبل یا بعد از تمرین بگنجانید و آب را در طول روز پخش کنید.")
                ),
            },
            {
                "timeframe": _("۴ تا ۶ هفته آینده"),
                "title": _("پاسخ بدن را دوباره اندازه بگیرید"),
                "action": _("وزن، دور کمر و کیفیت تمرین را ثبت کنید؛ کالری را بر اساس روند واقعی و نه برچسب سوماتوتیپ تنظیم کنید."),
            },
            {
                "timeframe": _("۸ تا ۱۲ هفته آینده"),
                "title": _("پایبندی و تنوع غذایی را بازبینی کنید"),
                "action": _("غذاهای قابل‌تکرار و در دسترس را انتخاب کنید و ترجیحات و پرهیزهای ثبت‌شده را با ورزشکار دوباره مرور کنید."),
            },
        ]
        return changes

    @classmethod
    def _somatotype_context(cls, somatotype):
        if not somatotype:
            return None
        detection = dominant_somatotype(somatotype)
        complete = detection["complete"]
        dominant = detection["dominant"]
        if dominant == "balanced":
            note = _("امتیازها متعادل‌اند و فقط برای نمایش روند نگه داشته شده‌اند؛ در این راهنما کالری یا مقدار غذا تغییر نمی‌کند.")
        else:
            note = _("امتیازهای سوماتوتیپ برای نمایش روند ثبت شده‌اند و در این راهنما کالری یا مقدار غذا را تغییر نمی‌دهند.")
        return {
            "assessment_id": somatotype.pk,
            "measured_on": somatotype.measured_on.isoformat(),
            "complete": complete,
            "dominant": dominant,
            "dominant_label": cls.SOMATOTYPE_LABELS.get(dominant, _("نامشخص")),
            "scores": detection["scores"],
            "note": note,
        }
