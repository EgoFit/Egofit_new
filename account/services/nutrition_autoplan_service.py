from __future__ import annotations

import hashlib
import random
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from account.domain.body_composition.calculator import (
    activity_factor_for_level,
    calculate_bmi,
    calculate_bmr_mifflin_st_jeor,
    calculate_tdee,
)
from account.domain.nutrition_timing import EATING_WINDOW_MINUTES, eating_window_offset, time_in_eating_window
from account.domain.nutrition_food_tags import slots_for_meal
from account.domain.nutrition_patterns import (
    PLANT_BASED_UI_VALUE,
    normalize_plant_based,
)
from account.domain.nutrition_meal_schedule import (
    MAIN_MEAL_NAMES,
    is_snack_meal,
    meal_names_for_counts,
    training_snack_index,
)
from account.models import (
    NutritionFoodItem,
    NutritionPreferenceProfile,
    NutritionRecommendationItem,
    NutritionRecommendationPlan,
    User,
    UserHealthRecord,
)
from account.services.profile_analysis_service import ProfileAnalysisService
from account.services.somatotype_service import dominant_somatotype


class NutritionAutoPlanService:
    """Build editable, catalog-backed nutrition plan drafts for staff review."""

    CALORIE_ADJUSTMENTS = {
        "none": ("none", 0),
        "minus_500": ("absolute", -500),
        "minus_1000": ("absolute", -1000),
        "minus_20": ("percent", -20),
        "plus_500": ("absolute", 500),
        "plus_1000": ("absolute", 1000),
        "plus_20": ("percent", 20),
    }
    GOAL_DEFAULT_ADJUSTMENT = {"loss": "minus_500", "gain": "plus_500", "maintain": "none"}
    MEAL_LABELS = {
        "breakfast": _("صبحانه"), "lunch": _("ناهار"), "dinner": _("شام"),
        "snack": _("میان‌وعده"), "snack_2": _("میان‌وعدهٔ دوم"), "snack_3": _("میان‌وعدهٔ سوم"),
        "meal_4": _("وعدهٔ چهارم"), "meal_5": _("وعدهٔ پنجم"), "meal_6": _("وعدهٔ ششم"),
        "pre_workout": _("قبل از تمرین"),
        "post_workout": _("بعد از تمرین"),
    }
    MEAL_TIMES = {
        "morning": time(7), "noon": time(12), "afternoon": time(16),
        "evening": time(19), "night": time(21), "variable": time(12), "none": None,
    }
    MAX_SERVING_MULTIPLIER = 3.0
    MIN_SNACK_SERVING_MULTIPLIER = 0.25
    ALLOCATION_POLICY_VERSION = 3
    SNACK_TO_MAIN_CALORIE_RATIO = 0.225
    SNACK_TO_MAIN_CALORIE_MIN = 0.15
    SNACK_TO_MAIN_CALORIE_MAX = 0.30
    MEDICAL_REVIEW_CATEGORIES = {
        UserHealthRecord.CategoryChoices.DISEASE,
        UserHealthRecord.CategoryChoices.ABNORMALITY,
        UserHealthRecord.CategoryChoices.MEDICATION,
        UserHealthRecord.CategoryChoices.ALLERGY,
    }

    @classmethod
    def current_medical_review_fingerprint(cls, user):
        """Return a privacy-preserving digest of active health records requiring review."""
        records = UserHealthRecord.objects.filter(
            user=user,
            status=UserHealthRecord.Status.ACTIVE,
        ).filter(
            Q(category__in=cls.MEDICAL_REVIEW_CATEGORIES)
            | Q(category=UserHealthRecord.CategoryChoices.INJURY, training_restriction=True)
        ).order_by("pk").values_list("pk", "category", "training_restriction", "updated_at")
        values = [
            f"{pk}:{category}:{int(training_restriction)}:{updated_at.isoformat()}"
            for pk, category, training_restriction, updated_at in records
        ]
        if not values:
            return ""
        return hashlib.sha256("|".join(values).encode("utf-8")).hexdigest()

    @classmethod
    def medical_review_status(cls, user, plan=None):
        fingerprint = cls.current_medical_review_fingerprint(user)
        acknowledged = bool(
            fingerprint
            and plan is not None
            and plan.medical_review_acknowledged_at
            and plan.medical_review_fingerprint == fingerprint
        )
        return {"required": bool(fingerprint), "acknowledged": acknowledged, "fingerprint": fingerprint}

    @classmethod
    def _protein_target(cls, *, weight_kg, energy_goal, nutrition_goal, active, reliable_lean_mass=False, pattern=""):
        """Choose a deterministic, goal-based daily protein target in g/kg body weight."""
        if pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
            rate = 2.2 if energy_goal == "loss" else 2.0
            target = min(weight_kg * 3.3, max(weight_kg, weight_kg * rate))
            return round(target, 1), round(target / weight_kg, 2), "high_protein_pattern"
        training_goals = {
            NutritionPreferenceProfile.Goal.PERFORMANCE,
            NutritionPreferenceProfile.Goal.MUSCLE_GAIN,
            NutritionPreferenceProfile.Goal.BODY_COMPOSITION,
        }
        trained = nutrition_goal in training_goals
        if energy_goal == "loss":
            rate = 2.2 if trained and reliable_lean_mass else 2.0 if trained else 1.6
        elif trained:
            rate = 1.8
        else:
            rate = 1.4 if active else 1.2
        target = min(weight_kg * 3.3, max(weight_kg, weight_kg * rate))
        return round(target, 1), round(target / weight_kg, 2), (
            "body_weight_and_reliable_lean_mass" if energy_goal == "loss" and trained and reliable_lean_mass
            else "body_weight"
        )

    @classmethod
    def resolve_targets(cls, user: User, settings: dict | None = None) -> dict:
        settings = dict(settings or {})
        nutrition_goal = settings.get("goal") or ""
        energy_goal_override = settings.get("energy_goal") or ""
        raw_pattern = settings.get("dietary_pattern") or ""
        dietary_pattern = normalize_plant_based(raw_pattern, settings.get("plant_based_variant"))
        if raw_pattern == PLANT_BASED_UI_VALUE and not dietary_pattern:
            raise ValidationError({"plant_based_variant": _("نوع گیاه‌خواری/وگان را انتخاب کنید.")})
        settings["dietary_pattern"] = dietary_pattern
        if nutrition_goal and nutrition_goal not in NutritionPreferenceProfile.Goal.values:
            raise ValidationError({"goal": _("هدف غذایی معتبر نیست.")})
        if energy_goal_override and energy_goal_override not in NutritionPreferenceProfile.EnergyGoal.values:
            raise ValidationError({"energy_goal": _("هدف انرژی معتبر نیست.")})
        if dietary_pattern and dietary_pattern not in (*NutritionPreferenceProfile.Pattern.values, "fasting"):
            raise ValidationError({"dietary_pattern": _("الگوی غذایی معتبر نیست.")})
        missing = []
        weight = cls._positive_number(user.weight_kg)
        height = cls._positive_number(user.height_cm)
        age = ProfileAnalysisService._resolve_age(user)
        gender = user.gender
        if weight is None:
            missing.append(str(_("وزن")))
        if height is None:
            missing.append(str(_("قد")))
        if age is None:
            missing.append(str(_("سن")))
        if gender not in User.GenderChoices.values:
            missing.append(str(_("جنسیت")))
        if missing:
            raise ValidationError({"profile": _("برای برآورد هدف‌ها، این داده‌های پروفایل لازم است: %(fields)s") % {
                "fields": "، ".join(missing),
            }})
        if age < 18:
            raise ValidationError({"profile": _("تولید خودکار برنامه برای افراد زیر ۱۸ سال غیرفعال است و به بازبینی متخصص نیاز دارد.")})

        bmr = calculate_bmr_mifflin_st_jeor(
            weight_kg=weight, height_cm=height, age=age, gender=gender,
        )
        tdee = calculate_tdee(bmr, activity_factor_for_level(user.activity_level))
        if not tdee:
            raise ValidationError({"profile": _("کالری پایه با اطلاعات فعلی قابل محاسبه نیست.")})

        preferences = NutritionPreferenceProfile.objects.filter(user=user).first()
        analysis_context = ProfileAnalysisService().get_analysis_context(user)
        analysis_goal = analysis_context.get("analysis_smart_goal", {})
        staff_goal = settings.get("energy_goal") or ""
        athlete_goal = getattr(preferences, "energy_goal", "") or ""
        inferred_goal = {
            "loss": "loss", "gain": "gain", "maintain": "maintain", "recomposition": "maintain",
        }.get(analysis_goal.get("goal_type"), "maintain")
        goal = cls._normalize_goal(staff_goal or athlete_goal or inferred_goal)
        basis = "staff" if staff_goal else "athlete" if athlete_goal else "analysis"
        adjustment = settings.get("calorie_adjustment") or cls.GOAL_DEFAULT_ADJUSTMENT[goal]
        if adjustment not in cls.CALORIE_ADJUSTMENTS:
            raise ValidationError({"calorie_adjustment": _("تعدیل کالری انتخاب‌شده معتبر نیست.")})
        kind, amount = cls.CALORIE_ADJUSTMENTS[adjustment]
        if kind == "percent":
            requested_calories = round(tdee * (1 + amount / 100))
        elif kind == "absolute":
            requested_calories = tdee + amount
        else:
            requested_calories = tdee
        if requested_calories <= 0:
            raise ValidationError({"calorie_adjustment": _("تعدیل انتخاب‌شده هدف کالری مثبت ایجاد نمی‌کند؛ تعدیل ملایم‌تری انتخاب کنید.")})
        target_calories = min(requested_calories, tdee)

        warnings = []
        if requested_calories > tdee:
            warnings.append(str(_("هدف انتخاب‌شده (%(requested)s کیلوکالری) از TDEE بیشتر است؛ سقف تولید روی TDEE یعنی %(ceiling)s کیلوکالری قرار گرفت.") % {
                "requested": requested_calories, "ceiling": target_calories,
            }))
        calorie_acknowledgement_required = False
        minimum = max(bmr, 1200 if gender == User.GenderChoices.FEMALE else 1500)
        if target_calories < minimum:
            calorie_acknowledgement_required = True
            warnings.append(str(_("کالری انتخابی (%(target)s) از آستانهٔ برنامه‌ریزی (%(minimum)s) کمتر است؛ انتشار نیازمند تأیید صریح است.") % {
                "target": target_calories, "minimum": minimum,
            }))
        if goal == "loss" and tdee > target_calories:
            weekly_loss_rate = ((tdee - target_calories) * 7 / 7700) / weight
            if weekly_loss_rate > 0.01:
                calorie_acknowledgement_required = True
                warnings.append(str(_("کاهش وزن برآوردی بیش از ۱٪ وزن بدن در هفته است؛ انتشار نیازمند تأیید صریح است.")))

        pattern = settings.get("dietary_pattern") or getattr(preferences, "dietary_pattern", "") or "none"
        if pattern == "fasting":
            pattern = normalize_plant_based(
                settings.get("fasting_base_pattern") or "none",
                settings.get("plant_based_variant"),
            ) or "none"
        body_composition = analysis_context.get("analysis_body_composition", {})
        lean_mass = cls._positive_number(body_composition.get("lean_mass_kg"))
        body_fat = 100 * (1 - lean_mass / weight) if lean_mass is not None and weight else None
        bmi = calculate_bmi(weight, height)
        nutrition_goal = nutrition_goal or getattr(preferences, "goal", "") or NutritionPreferenceProfile.Goal.GENERAL
        active = user.activity_level != User.ActivityLevelChoices.SEDENTARY
        reliable_lean_mass = lean_mass is not None and body_fat is not None and 0 < body_fat < 70
        protein_g, protein_rate, protein_basis = cls._protein_target(
            weight_kg=weight,
            energy_goal=goal,
            nutrition_goal=nutrition_goal,
            active=active,
            reliable_lean_mass=reliable_lean_mass,
            pattern=pattern,
        )

        fat_rate = 0.35 if pattern in {
            NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
            NutritionPreferenceProfile.Pattern.PALEO,
        } else 0.25
        keto_protocol = settings.get("ketogenic_protocol") or getattr(preferences, "ketogenic_protocol", "") or "skd"
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
            carb_g = 30
            if keto_protocol == NutritionRecommendationPlan.KetogenicProtocol.TKD:
                carb_g = 60 if settings.get("training_time") in {
                    "morning", "noon", "afternoon", "evening", "night",
                } else 30
            fat_g = max(0, round((target_calories - protein_g * 4 - carb_g * 4) / 9))
        else:
            fat_g = min(round(target_calories * fat_rate / 9), max(0, round((target_calories - protein_g * 4) / 9)))
            carb_g = max(0, round((target_calories - protein_g * 4 - fat_g * 9) / 4))
        if nutrition_goal == NutritionPreferenceProfile.Goal.PERFORMANCE and carb_g < weight * 3:
            warnings.append(str(_("کربوهیدرات برآوردی از ۳ گرم به‌ازای هر کیلوگرم برای هدف عملکرد پایین‌تر است.")))

        assessments = user.somatotype_assessments.order_by("-measured_on", "-pk")
        assessment = assessments.first()
        somatotype = None
        if assessment:
            result = dominant_somatotype(assessment)
            somatotype = {
                "assessment_id": assessment.pk,
                "measured_on": assessment.measured_on.isoformat(),
                "dominant": result.get("dominant"),
                "scores": result.get("scores"),
                "affects_targets": False,
            }
        return {
            "bmr_kcal": bmr,
            "tdee_kcal": tdee,
            "requested_calories_kcal": requested_calories,
            "calories_kcal": target_calories,
            "minimum_calories_kcal": minimum,
            "protein_g": protein_g,
            "protein_rate_g_per_kg": protein_rate,
            "protein_min_g": round(weight, 1),
            "protein_max_g": round(weight * 3.3, 1),
            "protein_policy_version": 1,
            "weight_kg": weight,
            "protein_basis": protein_basis,
            "carbs_g": carb_g,
            "fat_g": fat_g,
            "body_fat_percent": body_fat,
            "bmi": round(bmi, 1) if bmi else None,
            "somatotype": somatotype,
            "energy_goal": goal,
            "energy_goal_source": basis,
            "nutrition_goal": nutrition_goal,
            "dietary_pattern": pattern,
            "ketogenic_protocol": keto_protocol,
            "calorie_adjustment": adjustment,
            "warnings": warnings,
            "calorie_acknowledgement_required": calorie_acknowledgement_required,
            "medical_review_required": bool(cls.current_medical_review_fingerprint(user)),
        }

    @classmethod
    def generate(cls, *, user: User, settings: dict, actor: User):
        settings = dict(settings or {})
        # Exact workout clocks remain available in manual plans. Automatic
        # placement uses the athlete's broad training period only.
        settings.pop("workout_time", None)
        raw_pattern = settings.get("dietary_pattern") or ""
        normalized_pattern = normalize_plant_based(raw_pattern, settings.get("plant_based_variant"))
        if raw_pattern == PLANT_BASED_UI_VALUE and not normalized_pattern:
            raise ValidationError({"plant_based_variant": _("نوع گیاه‌خواری/وگان را انتخاب کنید.")})
        settings["dietary_pattern"] = normalized_pattern or raw_pattern
        title = str(settings.get("title") or "").strip()
        if len(title) > 160:
            raise ValidationError({"title": _("عنوان برنامه نمی‌تواند بیشتر از ۱۶۰ نویسه باشد.")})
        allowed_days = {7, 14, 21}
        try:
            days_count = int(settings.get("days_count", 7))
            meals_per_day = int(settings.get("meals_per_day", 3))
            snacks_per_day = int(settings.get("snacks_per_day", 1))
        except (TypeError, ValueError):
            raise ValidationError({"settings": _("تعداد روز، وعده و میان‌وعده معتبر نیست.")})
        if days_count not in allowed_days:
            raise ValidationError({"days_count": _("طول برنامه باید ۷، ۱۴ یا ۲۱ روز باشد.")})
        only_day = settings.get("only_day")
        if only_day not in (None, ""):
            try:
                only_day = int(only_day)
            except (TypeError, ValueError):
                raise ValidationError({"day_number": _("شماره روز برای بازتولید معتبر نیست.")})
            if only_day < 1 or only_day > days_count:
                raise ValidationError({"day_number": _("شماره روز برای بازتولید خارج از محدودهٔ برنامه است.")})
        if meals_per_day not in range(2, 7) or snacks_per_day not in range(0, 4):
            raise ValidationError({"meals_per_day": _("تعداد وعده یا میان‌وعده خارج از محدوده مجاز است.")})
        preferences = NutritionPreferenceProfile.objects.filter(user=user).first()
        training_time = settings.get("training_time")
        if training_time in (None, ""):
            training_time = getattr(preferences, "training_time", "") or "none"
        valid_training_times = {value for value, _label in NutritionPreferenceProfile.TrainingTime.choices}
        if training_time not in valid_training_times:
            raise ValidationError({"training_time": _("زمان کلی تمرین معتبر نیست.")})
        settings["training_time"] = training_time
        targets = cls.resolve_targets(user, settings)
        pattern = targets["dietary_pattern"]
        fasting_protocol = settings.get("fasting_protocol") or ""
        if pattern == "fasting":
            pattern = normalize_plant_based(
                settings.get("fasting_base_pattern") or "none",
                settings.get("plant_based_variant"),
            ) or "none"
            targets["dietary_pattern"] = pattern
        if pattern not in NutritionPreferenceProfile.Pattern.values:
            raise ValidationError({"fasting_base_pattern": _("الگوی پایهٔ فستینگ معتبر نیست.")})
        if fasting_protocol and fasting_protocol not in EATING_WINDOW_MINUTES:
            raise ValidationError({"fasting_protocol": _("پروتکل فستینگ معتبر نیست.")})
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and targets["ketogenic_protocol"] not in NutritionRecommendationPlan.KetogenicProtocol.values:
            raise ValidationError({"ketogenic_protocol": _("پروتکل کتوژنیک معتبر نیست.")})
        meal_names = cls._meal_names(meals_per_day, snacks_per_day, training_time)
        total_eating_events = len(meal_names)
        selected_pattern = settings.get("_ui_pattern") or settings.get("dietary_pattern") or getattr(NutritionPreferenceProfile.objects.filter(user=user).first(), "dietary_pattern", "") or "none"
        if selected_pattern == PLANT_BASED_UI_VALUE:
            selected_pattern = normalize_plant_based(
                selected_pattern, settings.get("plant_based_variant")
            ) or selected_pattern
        if selected_pattern == "fasting" and not fasting_protocol:
            raise ValidationError({"fasting_protocol": _("برای الگوی فستینگ، پنجرهٔ ۱۴:۱۰، ۱۶:۸ یا ۱۸:۶ را انتخاب کنید.")})
        if fasting_protocol and selected_pattern != "fasting":
            raise ValidationError({"dietary_pattern": _("پروتکل زمان‌بندی فستینگ فقط همراه الگوی فستینگ قابل استفاده است.")})
        budget_level = settings.get("budget_level") or ""
        if budget_level and budget_level not in NutritionPreferenceProfile.BudgetLevel.values:
            raise ValidationError({"budget_level": _("سطح بودجه معتبر نیست.")})
        fasting_event_limit = 3 if fasting_protocol == "18:6" else 4 if fasting_protocol else None
        if fasting_protocol and total_eating_events > fasting_event_limit:
            raise ValidationError({"snacks_per_day": _("با تفکیک میان‌وعدهٔ تمرین، مجموع نوبت‌های غذا به %(events)s می‌رسد و از سقف %(limit)s نوبت این پروتکل بیشتر است؛ تعداد وعده یا میان‌وعده را کم کنید.") % {"events": total_eating_events, "limit": fasting_event_limit}})
        if fasting_protocol and total_eating_events < 2:
            raise ValidationError({"meals_per_day": _("برای فستینگ دست‌کم دو نوبت غذا لازم است.")})
        settings = {
            **settings,
            "_ui_pattern": selected_pattern,
            "dietary_pattern": pattern,
            "ketogenic_protocol": targets["ketogenic_protocol"],
        }
        foods = cls._eligible_foods(pattern=pattern, preferences=preferences, settings=settings)
        roles = {food.plan_role for food in foods}
        required_roles = {NutritionFoodItem.PlanRole.PROTEIN}
        if pattern in {
            NutritionPreferenceProfile.Pattern.KETOGENIC,
            NutritionPreferenceProfile.Pattern.HIGH_PROTEIN,
        }:
            required_roles.add(NutritionFoodItem.PlanRole.FAT)
        elif pattern == NutritionPreferenceProfile.Pattern.PALEO:
            required_roles.update({
                NutritionFoodItem.PlanRole.CARBOHYDRATE,
                NutritionFoodItem.PlanRole.FAT,
            })
        else:
            required_roles.add(NutritionFoodItem.PlanRole.CARBOHYDRATE)
        if not required_roles.issubset(roles):
            raise ValidationError({"foods": _("برای این الگو غذای تأییدشدهٔ کافی وجود ندارد؛ کتابخانه را بازبینی کنید.")})

        warnings = list(targets["warnings"])
        if settings.get("_budget_fallback"):
            warnings.append(str(_("به‌دلیل نبود غذای اقتصادی برای یکی از نقش‌های لازم، محدودیت بودجه برای حفظ کامل بودن برنامه برداشته شد.")))
        if preferences and preferences.dietary_exclusions:
            warnings.append(str(_("پرهیزهای متنی ورزشکار به‌صورت خودکار تفسیر نشده‌اند و باید پیش از انتشار بررسی شوند.")))
        if pattern == NutritionPreferenceProfile.Pattern.VEGAN:
            warnings.append(str(_("رژیم وگان می‌تواند به برنامه‌ریزی منبع ویتامین B12 نیاز داشته باشد؛ مکمل به‌طور خودکار تجویز نمی‌شود.")))
        if pattern == NutritionPreferenceProfile.Pattern.VEGETARIAN:
            warnings.append(str(_("رژیم گیاه‌خواری باید آهن، روی و امگا-۳ را از منابع گیاهی متنوع تأمین کند؛ مکمل خودکار تجویز نمی‌شود.")))
        if pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
            warnings.append(str(_("رژیم پروتئین بالا برای افراد با بیماری کلیوی، نقرس یا محدودیت پزشکی بدون تأیید متخصص مناسب نیست.")))
        if pattern == NutritionPreferenceProfile.Pattern.PALEO:
            warnings.append(str(_("رژیم پالئو ممکن است کلسیم، فیبر و ویتامین D کافی تأمین نکند؛ مکمل خودکار تجویز نمی‌شود.")))
        if fasting_protocol:
            warnings.append(str(_("فستینگ برای افراد باردار، دیابتی، مصرف‌کننده داروهای نیازمند غذا یا با سابقه اختلال خوردن بدون تأیید متخصص مناسب نیست.")))
        if settings.get("_fasting_food_filter_applied"):
            warnings.append(str(_("برخی میان‌وعده‌ها یا نوشیدنی‌های پرکربوهیدرات و کم‌فیبر برای برنامه فستینگ حذف شدند.")))
        if not roles.intersection({NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.FRUIT}):
            warnings.append(str(_("غذای تأییدشدهٔ سبزی یا میوه در مخزن فعلی موجود نیست.")))
        if len(foods) < 8:
            warnings.append(str(_("تنوع مخزن غذا محدود است؛ ممکن است بعضی غذاها تکرار شوند.")))
        warnings.append(str(_("پیش‌فرض ماکرو و ترکیب وعده‌ها برآورد برنامه‌ریزی است و باید توسط مربی یا متخصص بازبینی شود.")))
        cls._preflight_coverage(
            pattern=pattern,
            foods=foods,
            meal_names=meal_names,
            fasting_protocol=fasting_protocol,
            training_time=training_time,
        )

        start_time = cls._parse_time(settings.get("eating_window_start"))
        end_time = cls._parse_time(settings.get("eating_window_end"))
        if fasting_protocol:
            duration = EATING_WINDOW_MINUTES[fasting_protocol]
            if start_time is None:
                start_time = cls.MEAL_TIMES.get(settings.get("training_time"), time(9)) or time(9)
            end_time = (datetime.combine(timezone.localdate(), start_time) + timedelta(minutes=duration)).time()
            settings["eating_window_start"] = start_time.isoformat(timespec="minutes")
            settings["eating_window_end"] = end_time.isoformat(timespec="minutes")
        elif settings.get("fasting_protocol"):
            raise ValidationError({"eating_window_start": _("برای برنامه فستینگ ساعت شروع پنجره را وارد کنید.")})
        if not fasting_protocol and settings.get("eating_window_start"):
            raise ValidationError({"fasting_protocol": _("برای ثبت پنجرهٔ غذا، پروتکل فستینگ انتخاب کنید.")})

        split_index = training_snack_index(training_time)
        has_workout_pair = split_index is not None and snacks_per_day >= split_index
        if training_time == "variable":
            warnings.append(str(_("زمان تمرین متغیر است؛ میان‌وعده‌ها به‌صورت معمول چیده شدند و تفکیک قبل/بعد از تمرین انجام نشد.")))
        elif split_index is not None and not has_workout_pair:
            warnings.append(str(_("برای چیدن قبل و بعد از تمرین در بازهٔ انتخابی، میان‌وعدهٔ شمارهٔ %(number)s لازم است؛ چون تعداد انتخاب‌شده کمتر است، ساختار وعده‌ها تغییر نکرد.")) % {"number": split_index})
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and targets["ketogenic_protocol"] == NutritionRecommendationPlan.KetogenicProtocol.TKD and not has_workout_pair:
            warnings.append(str(_("در پروتکل هدفمند کتوژنیک، میان‌وعدهٔ پیش از تمرین برای زمان انتخاب‌شده در دسترس نیست؛ کربوهیدرات تکمیلی اطراف تمرین در چیدمان اعمال نمی‌شود.")))
        if fasting_protocol and has_workout_pair:
            duration = EATING_WINDOW_MINUTES[fasting_protocol]
            nominal_minutes = cls._nominal_event_minutes(meal_names, training_time)
            nominal_pair = [
                (datetime.combine(timezone.localdate(), time.min) + timedelta(minutes=nominal_minutes[meal])).time()
                for meal in ("pre_workout", "post_workout")
            ]
            if not all(time_in_eating_window(value, start_time, duration) for value in nominal_pair):
                warnings.append(str(_("زمان‌بندی کلی تمرین با پنجرهٔ فستینگ هم‌پوشانی کامل ندارد؛ وعده‌ها و میان‌وعده‌های تمرینی داخل پنجرهٔ مجاز پخش شدند.")))
        allocations = cls._meal_allocations(meal_names, targets["calories_kcal"])
        policy = {
            "version": cls.ALLOCATION_POLICY_VERSION,
            "snack_to_main_ratio": cls.SNACK_TO_MAIN_CALORIE_RATIO,
            "snack_to_main_ratio_min": cls.SNACK_TO_MAIN_CALORIE_MIN,
            "snack_to_main_ratio_max": cls.SNACK_TO_MAIN_CALORIE_MAX,
            "rounding_reserve_kcal": cls._rounding_reserve_kcal(len(meal_names), targets["calories_kcal"]),
            "main_meals_per_day": meals_per_day,
            "snacks_per_day": snacks_per_day,
            "effective_snack_events_per_day": sum(1 for meal, _when in meal_names if cls._is_snack_meal(meal)),
            "effective_eating_events_per_day": len(meal_names),
            "training_time": training_time,
            "expected_meals": [meal for meal, _when in meal_names],
            "requested_calories_kcal": targets["requested_calories_kcal"],
            "effective_calorie_ceiling_kcal": targets["calories_kcal"],
            "meal_calorie_targets_kcal": allocations,
        }
        targets["allocation_policy"] = policy
        targets["_meal_calorie_targets_kcal"] = allocations
        settings["allocation_policy"] = policy
        with transaction.atomic():
            # Serialize first-time generation too, when there is no draft row
            # that select_for_update can lock yet.
            User.objects.select_for_update().get(pk=user.pk)
            draft = NutritionRecommendationPlan.objects.select_for_update().filter(
                user=user, status=NutritionRecommendationPlan.Status.DRAFT,
                source=NutritionRecommendationPlan.Source.AUTOMATIC,
            ).order_by("-updated_at", "-pk").first()
            if draft is None:
                draft = NutritionRecommendationPlan(user=user, created_by=actor)
            draft.status = NutritionRecommendationPlan.Status.DRAFT
            draft.title = settings.get("title") or str(_("برنامه تغذیه خودکار %(name)s") % {"name": user.fullname})
            draft.created_by = draft.created_by or actor
            draft.source = NutritionRecommendationPlan.Source.AUTOMATIC
            draft.days_count = days_count
            draft.generation_settings = settings
            draft.targets_snapshot = {
                key: value for key, value in targets.items()
                if key not in {"warnings", "medical_review_required"} and not key.startswith("_")
            }
            draft.generation_warnings = warnings
            draft.ketogenic_protocol = targets["ketogenic_protocol"] if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC else ""
            draft.fasting_protocol = fasting_protocol
            draft.eating_window_start = start_time if fasting_protocol else None
            draft.eating_window_end = end_time if fasting_protocol else None
            draft.workout_time = None
            draft.athlete_note = settings.get("athlete_note", "")
            draft.internal_note = settings.get("internal_note", "")
            draft.valid_from = timezone.localdate()
            draft.valid_to = draft.valid_from + timedelta(days=days_count - 1)
            draft.published_by = None
            draft.published_at = None
            draft.safety_acknowledged_by = None
            draft.safety_acknowledged_at = None
            draft.medical_review_fingerprint = ""
            draft.medical_review_acknowledged_by = None
            draft.medical_review_acknowledged_at = None
            draft.save()
            if only_day is None:
                draft.items.all().delete()
                days_to_build = range(1, days_count + 1)
            else:
                draft.items.filter(day_number=only_day).delete()
                days_to_build = (only_day,)
            rows = []
            weekly_usage = {}
            previous_day_proteins = set()
            if only_day is not None:
                week_start = ((only_day - 1) // 7) * 7 + 1
                existing_items = draft.items.filter(
                    day_number__gte=week_start,
                    day_number__lte=min(days_count, week_start + 6),
                    food_id__isnull=False,
                ).select_related("food")
                for existing in existing_items:
                    weekly_usage[existing.food_id] = weekly_usage.get(existing.food_id, 0) + 1
                if only_day > 1:
                    previous_day_proteins = set(draft.items.filter(
                        day_number=only_day - 1,
                        food__plan_role=NutritionFoodItem.PlanRole.PROTEIN,
                    ).values_list("food_id", flat=True))
            variety_state = {"relaxed": False}
            for day_number in days_to_build:
                if only_day is None and (day_number - 1) % 7 == 0:
                    weekly_usage = {}
                seed = hashlib.sha256(f"{user.pk}:{day_number}:{settings.get('dietary_pattern')}".encode()).hexdigest()
                day_rng = random.Random(seed)
                day_targets = dict(targets)
                if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and targets["ketogenic_protocol"] == NutritionRecommendationPlan.KetogenicProtocol.CKD:
                    if day_number % 7 in (6, 0):
                        day_targets["_ckd_refeed"] = True
                        refeed_carb_cap = max(0, round((targets["calories_kcal"] - targets["protein_g"] * 4) * 0.65 / 4))
                        day_targets["carbs_g"] = min(round(float(user.weight_kg) * 5), refeed_carb_cap)
                    else:
                        day_targets["carbs_g"] = 30
                    day_targets["fat_g"] = max(0, round((targets["calories_kcal"] - day_targets["protein_g"] * 4 - day_targets["carbs_g"] * 4) / 9))
                day_rows = cls._build_day(
                    foods=foods,
                    settings=settings,
                    targets=day_targets,
                    preferences=preferences,
                    meal_names=meal_names,
                    day_number=day_number,
                    rng=day_rng,
                    fasting_protocol=fasting_protocol,
                    start_time=start_time,
                    training_time=training_time,
                    weekly_usage=weekly_usage,
                    previous_day_proteins=previous_day_proteins,
                    variety_state=variety_state,
                )
                totals_for_day = cls._macro_totals(day_rows)
                cls._validate_generated_day(
                    day_rows,
                    targets=targets,
                    allocations=allocations,
                    day_number=day_number,
                )
                if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
                    net_carbs = sum(max(
                        0,
                        float(row["carbs_g"]) - float(row["fiber_g"]) - float(row["sugar_alcohols_g"] or 0),
                    ) for row in day_rows)
                    keto_limit = day_targets.get("carbs_g", 50)
                    if net_carbs > keto_limit:
                        warnings.append(str(_("کربوهیدرات خالص روز %(day)s از سقف برنامهٔ کتوژنیک بیشتر است و باید پیش از انتشار اصلاح شود.")) % {"day": day_number})
                if totals_for_day["fiber_g"] < totals_for_day["calories_kcal"] * 0.014:
                    warnings.append(str(_("فیبر روز %(day)s ممکن است از ۱۴ گرم به‌ازای هر ۱۰۰۰ کیلوکالری کمتر باشد.")) % {"day": day_number})
                for row in day_rows:
                    row.pop("source_meal", None)
                    row.pop("_max_serving_multiplier", None)
                    rows.append(NutritionRecommendationItem(plan=draft, **row))
                previous_day_proteins = {
                    row["food"].pk for row in day_rows
                    if row["food"].plan_role == NutritionFoodItem.PlanRole.PROTEIN
                }
            if variety_state["relaxed"]:
                warnings.append(str(_("برای حفظ تنوع، قید حداکثر چهار بار مصرف هفتگی یا پرهیز از تکرار پروتئین روز قبل در بخشی از برنامه شل شد.")))
            NutritionRecommendationItem.objects.bulk_create(rows)
            draft.generation_warnings = list(dict.fromkeys(warnings))
            draft.save(update_fields=["generation_warnings", "updated_at"])
            draft.recalculate_totals()
        return draft

    @classmethod
    def _meal_allocations(cls, meal_names, daily_calorie_ceiling):
        main_meals = [meal for meal, _meal_time in meal_names if not cls._is_snack_meal(meal)]
        snack_meals = [meal for meal, _meal_time in meal_names if cls._is_snack_meal(meal)]
        denominator = len(main_meals) + cls.SNACK_TO_MAIN_CALORIE_RATIO * len(snack_meals)
        if not main_meals or denominator <= 0:
            raise ValidationError({"meals_per_day": _("برای تخصیص کالری دست‌کم دو وعدهٔ اصلی لازم است.")})
        # Reserve one kcal so per-row 0.1 g/macronutrient rounding cannot push
        # the persisted sum over the hard daily ceiling.
        allocation_budget = max(0, daily_calorie_ceiling - cls._rounding_reserve_kcal(len(meal_names), daily_calorie_ceiling))
        main_target = allocation_budget / denominator
        snack_target = main_target * cls.SNACK_TO_MAIN_CALORIE_RATIO
        return {
            **{meal: round(main_target, 2) for meal in main_meals},
            **{meal: round(snack_target, 2) for meal in snack_meals},
        }

    @staticmethod
    def _rounding_reserve_kcal(event_count, daily_calorie_ceiling):
        """Leave a small event-scaled buffer for persisted 0.1-unit rounding."""
        event_reserve = max(1.0, int(event_count) * 0.5)
        ceiling_reserve = max(1.0, float(daily_calorie_ceiling) * 0.005)
        return min(event_reserve, ceiling_reserve)

    @classmethod
    def _validate_generated_day(cls, rows, *, targets, allocations, day_number):
        totals = cls._macro_totals(rows)
        ceiling = float(targets["calories_kcal"])
        protein_floor = float(targets["protein_g"])
        protein_ceiling = float(targets["weight_kg"]) * 3.3
        if totals["calories_kcal"] > ceiling + 0.001:
            raise ValidationError({"foods": _("کالری روز %(day)s برابر %(actual)s است و از سقف %(ceiling)s کیلوکالری عبور می‌کند؛ مقدارها قابل تنظیم نیستند.") % {
                "day": day_number, "actual": round(totals["calories_kcal"], 1), "ceiling": round(ceiling),
            }})
        if totals["calories_kcal"] < ceiling * 0.95:
            raise ValidationError({"foods": _("کالری روز %(day)s برابر %(actual)s است و به حداقل ۹۵٪ سقف %(ceiling)s کیلوکالری نمی‌رسد؛ تنوع یا مقدار غذای کتابخانه را بازبینی کنید.") % {
                "day": day_number, "actual": round(totals["calories_kcal"], 1), "ceiling": round(ceiling),
            }})
        if totals["protein_g"] + 0.001 < protein_floor:
            raise ValidationError({"foods": _("پروتئین روز %(day)s به هدف %(target)s گرم نمی‌رسد؛ منبع یا تنوع غذاهای پروتئینی را بازبینی کنید.") % {
                "day": day_number, "target": round(protein_floor),
            }})
        if totals["protein_g"] > protein_ceiling + 0.001:
            raise ValidationError({"foods": _("پروتئین روز %(day)s از سقف ۳٫۳ گرم به‌ازای هر کیلوگرم وزن بدن بیشتر است.") % {"day": day_number}})

        event_totals = {}
        for row in rows:
            event_totals[row["meal"]] = event_totals.get(row["meal"], 0) + float(row["calories_kcal"])
        if set(event_totals) != set(allocations):
            raise ValidationError({"foods": _("تعداد وعده‌های روز %(day)s با تخصیص کالری هماهنگ نیست.") % {"day": day_number}})
        mains = [value for meal, value in event_totals.items() if not cls._is_snack_meal(meal)]
        snacks = [value for meal, value in event_totals.items() if cls._is_snack_meal(meal)]
        if snacks:
            main_average = sum(mains) / len(mains)
            for meal, snack_calories in event_totals.items():
                if not cls._is_snack_meal(meal):
                    continue
                ratio = snack_calories / max(main_average, 0.1)
                if not cls.SNACK_TO_MAIN_CALORIE_MIN - 0.001 <= ratio <= cls.SNACK_TO_MAIN_CALORIE_MAX + 0.001:
                    raise ValidationError({"foods": _("کالری میان‌وعدهٔ %(meal)s در روز %(day)s، %(ratio)s٪ میانگین وعدهٔ اصلی است؛ نسبت هر میان‌وعده باید بین ۱۵ تا ۳۰٪ باشد.") % {
                        "day": day_number, "meal": cls.MEAL_LABELS.get(meal, meal),
                        "ratio": round(ratio * 100, 1),
                    }})

    @classmethod
    def _eligible_foods(cls, *, pattern, preferences, settings):
        foods = list(NutritionFoodItem.objects.filter(
            is_active=True,
            is_reviewed=True,
            auto_plan_status=NutritionFoodItem.AutoPlanStatus.APPROVED,
        ).exclude(plan_role__in=("", NutritionFoodItem.PlanRole.EXCLUDED)).order_by("pk"))
        preferred_ids = set(preferences.preferred_foods.values_list("pk", flat=True)) if preferences else set()
        disliked_ids = set(preferences.disliked_food_items.values_list("pk", flat=True)) if preferences else set()
        def read_ids(field_name):
            values = settings.get(field_name, []) or []
            if not isinstance(values, (list, tuple, set)):
                raise ValidationError({field_name: _("شناسه‌های غذا باید به‌صورت فهرست ارسال شوند.")})
            result = set()
            for value in values:
                try:
                    food_id = int(value)
                except (TypeError, ValueError):
                    raise ValidationError({field_name: _("یکی از شناسه‌های غذا معتبر نیست.")})
                if food_id < 1:
                    raise ValidationError({field_name: _("شناسهٔ غذا باید مثبت باشد.")})
                result.add(food_id)
            return result

        selected_preferred = read_ids("preferred_food_ids") | preferred_ids
        selected_disliked = read_ids("disliked_food_ids") | disliked_ids
        exclusions = set(preferences.structured_exclusions_list) if preferences else set()
        goal = str(settings.get("goal") or getattr(preferences, "goal", "") or "").strip()
        allowed_goals = set()
        if goal and goal != NutritionPreferenceProfile.Goal.GENERAL:
            allowed_goals.add(goal)
            if goal == NutritionPreferenceProfile.Goal.MUSCLE_GAIN:
                allowed_goals.update({
                    NutritionPreferenceProfile.Goal.PERFORMANCE,
                    NutritionPreferenceProfile.Goal.BODY_COMPOSITION,
                })
        cuisine_preferences = set(preferences.cuisine_preferences_list) if preferences else set()
        selected = []
        for food in foods:
            if food.pk in selected_disliked:
                continue
            if exclusions.intersection(food.exclusion_tags or []):
                continue
            if allowed_goals and food.goal_tags and not allowed_goals.intersection(food.goal_tags):
                continue
            if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
                if food.plan_role == NutritionFoodItem.PlanRole.CARBOHYDRATE and settings.get("ketogenic_protocol") in {
                    NutritionRecommendationPlan.KetogenicProtocol.TKD,
                    NutritionRecommendationPlan.KetogenicProtocol.CKD,
                }:
                    selected.append(food)
                    continue
                net = cls._nutrients_per_100g(food)["net_carbs_g"]
                if net is None or net > 8:
                    continue
                if food.plan_role not in {
                    NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.FAT,
                    NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.DAIRY,
                    NutritionFoodItem.PlanRole.SNACK,
                }:
                    continue
            elif pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
                nutrient = cls._nutrients_per_100g(food)
                if food.plan_role in {
                    NutritionFoodItem.PlanRole.VEGETABLE,
                    NutritionFoodItem.PlanRole.FAT,
                    NutritionFoodItem.PlanRole.FRUIT,
                }:
                    selected.append(food)
                    continue
                if food.plan_role == NutritionFoodItem.PlanRole.DAIRY and nutrient["protein_g"] >= 8:
                    selected.append(food)
                    continue
                if "high_protein" in (food.dietary_patterns or []):
                    selected.append(food)
                    continue
                continue
            elif pattern == NutritionPreferenceProfile.Pattern.PALEO:
                food_exclusions = set(food.exclusion_tags or [])
                if {"dairy", "grains", "legumes", "soy", "added_sugar"} & food_exclusions:
                    continue
                if food.category in {
                    NutritionFoodItem.Category.DAIRY,
                    NutritionFoodItem.Category.LEGUME,
                }:
                    continue
                if food.plan_role not in {
                    NutritionFoodItem.PlanRole.PROTEIN,
                    NutritionFoodItem.PlanRole.CARBOHYDRATE,
                    NutritionFoodItem.PlanRole.VEGETABLE,
                    NutritionFoodItem.PlanRole.FRUIT,
                    NutritionFoodItem.PlanRole.FAT,
                }:
                    continue
            elif pattern not in ("", "none", NutritionPreferenceProfile.Pattern.NO_PREFERENCE, "other"):
                compatible = set(food.dietary_patterns or [])
                if pattern not in compatible:
                    continue
            selected.append(food)
        if settings.get("fasting_protocol"):
            filtered = []
            for food in selected:
                if food.plan_role in {
                    NutritionFoodItem.PlanRole.SNACK,
                    NutritionFoodItem.PlanRole.BEVERAGE,
                }:
                    nutrient = cls._nutrients_per_100g(food)
                    net_carbs = nutrient["net_carbs_g"]
                    if net_carbs is not None and net_carbs > 20 and nutrient["fiber_g"] < 2:
                        continue
                filtered.append(food)
            if len(filtered) != len(selected):
                settings["_fasting_food_filter_applied"] = True
            selected = filtered
        settings["_preferred_food_ids"] = list(selected_preferred)
        settings["_cuisine_preferences"] = sorted(cuisine_preferences)
        selected.sort(key=lambda food: (food.pk not in selected_preferred, food.pk))
        budget = settings.get("budget_level") or getattr(preferences, "budget_level", "") or ""
        if budget == NutritionPreferenceProfile.BudgetLevel.LOW:
            low = [food for food in selected if food.cost_tier != NutritionFoodItem.CostTier.HIGH]
            required_roles = {NutritionFoodItem.PlanRole.PROTEIN}
            if pattern in {
                NutritionPreferenceProfile.Pattern.KETOGENIC,
                NutritionPreferenceProfile.Pattern.HIGH_PROTEIN,
            }:
                required_roles.add(NutritionFoodItem.PlanRole.FAT)
            elif pattern == NutritionPreferenceProfile.Pattern.PALEO:
                required_roles.update({
                    NutritionFoodItem.PlanRole.CARBOHYDRATE,
                    NutritionFoodItem.PlanRole.FAT,
                })
            else:
                required_roles.add(NutritionFoodItem.PlanRole.CARBOHYDRATE)
            if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and settings.get("ketogenic_protocol") in {
                NutritionRecommendationPlan.KetogenicProtocol.TKD,
                NutritionRecommendationPlan.KetogenicProtocol.CKD,
            }:
                required_roles.add(NutritionFoodItem.PlanRole.CARBOHYDRATE)
            if low and required_roles.issubset({food.plan_role for food in low}):
                selected = low
            elif low:
                settings["_budget_fallback"] = True
        return selected

    @staticmethod
    def _nutrients_per_100g(food):
        values = {
            "calories_kcal": float(food.calories_kcal),
            "protein_g": float(food.protein_g),
            "carbs_g": float(food.carbs_g),
            "fat_g": float(food.fat_g),
            "fiber_g": float(food.fiber_g or 0),
            "sugar_alcohols_g": float(food.sugar_alcohols_g) if food.sugar_alcohols_g is not None else None,
        }
        if food.nutrition_basis == NutritionFoodItem.NutritionBasis.PER_SERVING:
            serving = float(food.serving_grams or 0)
            if serving <= 0:
                return {**values, "net_carbs_g": None}
            scale = 100 / serving
            for key, value in values.items():
                if value is not None:
                    values[key] = value * scale
        if values["sugar_alcohols_g"] is None:
            net_carbs = max(0, values["carbs_g"] - values["fiber_g"])
        else:
            net_carbs = max(0, values["carbs_g"] - values["fiber_g"] - values["sugar_alcohols_g"])
        return {**values, "net_carbs_g": net_carbs}

    @classmethod
    def food_is_pattern_compatible(cls, food, pattern, *, ketogenic_protocol=""):
        """Return whether a library food is allowed by a dietary pattern."""
        pattern = str(pattern or "")
        if pattern in {
            "",
            "none",
            "other",
            NutritionPreferenceProfile.Pattern.NO_PREFERENCE,
            NutritionPreferenceProfile.Pattern.OTHER,
        }:
            return True
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
            if food.plan_role == NutritionFoodItem.PlanRole.CARBOHYDRATE and ketogenic_protocol in {
                NutritionRecommendationPlan.KetogenicProtocol.TKD,
                NutritionRecommendationPlan.KetogenicProtocol.CKD,
            }:
                return True
            net_carbs = cls._nutrients_per_100g(food)["net_carbs_g"]
            return (
                net_carbs is not None
                and net_carbs <= 8
                and food.plan_role in {
                    NutritionFoodItem.PlanRole.PROTEIN,
                    NutritionFoodItem.PlanRole.FAT,
                    NutritionFoodItem.PlanRole.VEGETABLE,
                    NutritionFoodItem.PlanRole.DAIRY,
                    NutritionFoodItem.PlanRole.SNACK,
                }
            )
        if pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
            nutrient = cls._nutrients_per_100g(food)
            if food.plan_role in {
                NutritionFoodItem.PlanRole.VEGETABLE,
                NutritionFoodItem.PlanRole.FAT,
                NutritionFoodItem.PlanRole.FRUIT,
            }:
                return True
            if food.plan_role == NutritionFoodItem.PlanRole.DAIRY and nutrient["protein_g"] >= 8:
                return True
            return "high_protein" in (food.dietary_patterns or [])
        if pattern == NutritionPreferenceProfile.Pattern.PALEO:
            exclusions = set(food.exclusion_tags or [])
            if {"dairy", "grains", "legumes", "soy", "added_sugar"} & exclusions:
                return False
            if food.category in {
                NutritionFoodItem.Category.DAIRY,
                NutritionFoodItem.Category.LEGUME,
            }:
                return False
            return food.plan_role in {
                NutritionFoodItem.PlanRole.PROTEIN,
                NutritionFoodItem.PlanRole.CARBOHYDRATE,
                NutritionFoodItem.PlanRole.VEGETABLE,
                NutritionFoodItem.PlanRole.FRUIT,
                NutritionFoodItem.PlanRole.FAT,
            }
        return pattern in (food.dietary_patterns or [])

    @classmethod
    def _meal_role_plan(cls, *, pattern, meal, first_event=False):
        """Return the food roles requested for a main meal under a pattern."""
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
            roles = (
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.FAT]
                if meal == "breakfast" else
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.VEGETABLE,
                 NutritionFoodItem.PlanRole.FAT]
            )
        elif pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN:
            roles = (
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.FRUIT,
                 NutritionFoodItem.PlanRole.FAT]
                if meal == "breakfast" else
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.VEGETABLE,
                 NutritionFoodItem.PlanRole.FAT]
            )
        elif pattern == NutritionPreferenceProfile.Pattern.PALEO:
            roles = (
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                 NutritionFoodItem.PlanRole.FRUIT, NutritionFoodItem.PlanRole.FAT]
                if meal == "breakfast" else
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                 NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.FAT]
            )
        else:
            roles = (
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                 NutritionFoodItem.PlanRole.FAT]
                if meal == "breakfast" else
                [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                 NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.FAT]
            )
        if first_event:
            if NutritionFoodItem.PlanRole.VEGETABLE not in roles:
                roles.append(NutritionFoodItem.PlanRole.VEGETABLE)
        return roles

    @staticmethod
    def _pattern_requires_fat(pattern):
        return pattern in {
            NutritionPreferenceProfile.Pattern.KETOGENIC,
            NutritionPreferenceProfile.Pattern.HIGH_PROTEIN,
            NutritionPreferenceProfile.Pattern.PALEO,
        }

    @classmethod
    def _meal_candidates(cls, roles, role, meal):
        candidates = roles.get(role, [])
        if not candidates:
            return []
        meal_slots = slots_for_meal(meal)
        return [
            food for food in candidates
            if not food.meal_slots or meal_slots.intersection({
                str(slot).strip().lower()
                for slot in (food.meal_slots or [])
                if slot
            })
        ]

    @classmethod
    def _first_eating_event(cls, meal_names, training_time):
        minutes = cls._nominal_event_minutes(meal_names, training_time)
        return min(
            (meal for meal, _meal_time in meal_names),
            key=lambda meal: minutes.get(meal, 12 * 60),
        )

    @classmethod
    def _preflight_coverage(cls, *, pattern, foods, meal_names, fasting_protocol, training_time):
        roles = {
            role: [food for food in foods if food.plan_role == role]
            for role in NutritionFoodItem.PlanRole.values
        }
        first_event = cls._first_eating_event(meal_names, training_time) if fasting_protocol else None
        missing = []
        for meal, _meal_time in meal_names:
            if cls._is_snack_meal(meal):
                snack_roles = (
                    NutritionFoodItem.PlanRole.PROTEIN,
                    NutritionFoodItem.PlanRole.FAT,
                    NutritionFoodItem.PlanRole.DAIRY,
                    NutritionFoodItem.PlanRole.SNACK,
                    NutritionFoodItem.PlanRole.FRUIT,
                )
                if not any(cls._meal_candidates(roles, role, meal) for role in snack_roles):
                    missing.append((meal, "snack"))
                continue
            for role in cls._meal_role_plan(
                pattern=pattern,
                meal=meal,
                first_event=(meal == first_event),
            ):
                if role in {
                    NutritionFoodItem.PlanRole.VEGETABLE,
                    NutritionFoodItem.PlanRole.FRUIT,
                }:
                    continue
                if role == NutritionFoodItem.PlanRole.FAT and not cls._pattern_requires_fat(pattern):
                    continue
                if not cls._meal_candidates(roles, role, meal):
                    missing.append((meal, role))
        if missing:
            details = "، ".join(
                "%(meal)s: %(role)s" % {
                    "meal": cls.MEAL_LABELS.get(meal, meal),
                    "role": dict(NutritionFoodItem.PlanRole.choices).get(role, role),
                }
                for meal, role in missing
            )
            raise ValidationError({"foods": _("کتابخانه برای این الگو غذای کافی ندارد: %(details)s") % {
                "details": details,
            }})

    @classmethod
    def _build_day(cls, *, foods, settings, targets, preferences, meal_names, day_number, rng,
                   fasting_protocol, start_time, training_time, weekly_usage=None,
                   previous_day_proteins=None, variety_state=None):
        weekly_usage = weekly_usage if weekly_usage is not None else {}
        previous_day_proteins = previous_day_proteins or set()
        variety_state = (
            variety_state
            if variety_state is not None
            else {"relaxed": False}
        )
        pattern = settings.get("dietary_pattern")
        roles = {
            role: [food for food in foods if food.plan_role == role]
            for role in NutritionFoodItem.PlanRole.values
        }
        mains = [name for name, _time in meal_names if not cls._is_snack_meal(name)]
        rows = []
        previous_protein_by_meal = {}
        first_event = (
            cls._first_eating_event(meal_names, training_time)
            if fasting_protocol else None
        )
        for index, (meal, meal_time) in enumerate(meal_names):
            main_meal = not cls._is_snack_meal(meal)
            if not main_meal:
                current_protein = sum(float(row["protein_g"]) for row in rows)
                snack_roles = (
                    [NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.FAT,
                     NutritionFoodItem.PlanRole.DAIRY, NutritionFoodItem.PlanRole.SNACK,
                     NutritionFoodItem.PlanRole.FRUIT]
                    if current_protein < targets["protein_g"] - 2 else
                    [NutritionFoodItem.PlanRole.FAT, NutritionFoodItem.PlanRole.SNACK,
                     NutritionFoodItem.PlanRole.FRUIT, NutritionFoodItem.PlanRole.DAIRY,
                     NutritionFoodItem.PlanRole.PROTEIN]
                )
                snack_role = next((role for role in snack_roles if roles[role]), None)
                requested_roles = [snack_role] if snack_role else []
                if meal == "pre_workout" and pattern == NutritionPreferenceProfile.Pattern.KETOGENIC and targets.get("ketogenic_protocol") == NutritionRecommendationPlan.KetogenicProtocol.TKD:
                    requested_roles.append(NutritionFoodItem.PlanRole.CARBOHYDRATE)
            else:
                requested_roles = cls._meal_role_plan(
                    pattern=pattern,
                    meal=meal,
                    first_event=(meal == first_event),
                )
                if targets.get("_ckd_refeed"):
                    requested_roles.append(NutritionFoodItem.PlanRole.CARBOHYDRATE)
            if not requested_roles:
                raise ValidationError({"foods": _("برای میان‌وعده غذای تأییدشده‌ای با نقش سازگار وجود ندارد.")})
            for role in requested_roles:
                candidates = roles.get(role, [])
                if not candidates:
                    if role in {
                        NutritionFoodItem.PlanRole.VEGETABLE,
                        NutritionFoodItem.PlanRole.FRUIT,
                    }:
                        continue
                    if role == NutritionFoodItem.PlanRole.FAT and not cls._pattern_requires_fat(pattern):
                        continue
                    raise ValidationError({"foods": _("برای نقش %(role)s غذای تأییدشده‌ای در این الگو وجود ندارد.") % {"role": role}})
                meal_candidates = cls._meal_candidates(roles, role, meal)
                if meal_candidates:
                    candidates = meal_candidates
                elif role in {
                    NutritionFoodItem.PlanRole.VEGETABLE,
                    NutritionFoodItem.PlanRole.FRUIT,
                }:
                    continue
                else:
                    raise ValidationError({
                        "foods": _("برای وعدهٔ %(meal)s غذای برچسب‌خورده و سازگار در کتابخانه پیدا نشد؛ برچسب وعدهٔ غذاها را بازبینی کنید.") % {
                            "meal": cls.MEAL_LABELS.get(meal, meal),
                        }
                    })
                if role == NutritionFoodItem.PlanRole.PROTEIN:
                    desired = targets["protein_g"] / max(1, len(mains)) if main_meal else max(
                        1,
                        targets["protein_g"] - sum(float(row["protein_g"]) for row in rows),
                    )
                    ranked = sorted(
                        candidates,
                        key=lambda candidate: (
                            cls._nutrients_per_100g(candidate)["calories_kcal"] /
                            max(cls._nutrients_per_100g(candidate)["protein_g"], 0.1),
                            -cls._nutrients_per_100g(candidate)["protein_g"],
                        ),
                    )
                    viable = [candidate for candidate in ranked if (
                        cls._nutrients_per_100g(candidate)["protein_g"]
                        * float(candidate.serving_grams or 100) * cls.MAX_SERVING_MULTIPLIER / 100
                        >= desired * 0.95
                    )]
                    ranked_pool = viable or ranked
                    best_efficiency = (
                        cls._nutrients_per_100g(ranked_pool[0])["calories_kcal"] /
                        max(cls._nutrients_per_100g(ranked_pool[0])["protein_g"], 0.1)
                    )
                    efficient = [candidate for candidate in ranked_pool if (
                        cls._nutrients_per_100g(candidate)["calories_kcal"] /
                        max(cls._nutrients_per_100g(candidate)["protein_g"], 0.1)
                        <= best_efficiency * 1.2
                    )]
                    candidates = efficient[: max(1, min(3, len(efficient)))]
                food = cls._choose_food(
                    candidates,
                    rng,
                    avoid_ids=(previous_day_proteins if role == NutritionFoodItem.PlanRole.PROTEIN else set())
                    | ({previous_protein_by_meal[meal]} if role == NutritionFoodItem.PlanRole.PROTEIN and meal in previous_protein_by_meal else set()),
                    preferred_ids=set(settings.get("_preferred_food_ids", [])),
                    cuisine_preferences=set(settings.get("_cuisine_preferences", [])),
                    weekly_usage=weekly_usage,
                    variety_state=variety_state,
                )
                if role == NutritionFoodItem.PlanRole.PROTEIN:
                    previous_protein_by_meal[meal] = food.pk
                weekly_usage[food.pk] = weekly_usage.get(food.pk, 0) + 1
                nutrient = cls._nutrients_per_100g(food)
                if main_meal and role == NutritionFoodItem.PlanRole.PROTEIN:
                    desired_protein = targets["protein_g"] / max(1, len(mains))
                    grams = desired_protein * 100 / max(nutrient["protein_g"], 0.1)
                elif role == NutritionFoodItem.PlanRole.CARBOHYDRATE:
                    desired_carbs = 30 if (
                        pattern == NutritionPreferenceProfile.Pattern.KETOGENIC
                        and targets.get("ketogenic_protocol") == NutritionRecommendationPlan.KetogenicProtocol.TKD
                    ) else targets["carbs_g"] / max(1, len(mains))
                    grams = desired_carbs * 100 / max(nutrient["carbs_g"], 0.1)
                elif role == NutritionFoodItem.PlanRole.FAT:
                    desired_fat = targets["fat_g"] / max(1, len(mains))
                    grams = desired_fat * 100 / max(nutrient["fat_g"], 0.1)
                elif role == NutritionFoodItem.PlanRole.VEGETABLE:
                    grams = 120
                else:
                    grams = float(food.serving_grams or 100)
                serving = float(food.serving_grams or 100)
                max_multiplier = 5.0 if targets.get("_ckd_refeed") and role == NutritionFoodItem.PlanRole.CARBOHYDRATE else cls.MAX_SERVING_MULTIPLIER
                grams = max(serving * 0.5, min(serving * max_multiplier, grams))
                if not main_meal and role != NutritionFoodItem.PlanRole.CARBOHYDRATE:
                    grams = max(serving * 0.5, min(serving * 1.5, serving))
                grams = round(grams / 5) * 5
                scale = grams / 100
                amount = f"{grams:g} گرم"
                if food.serving_grams and food.serving_description:
                    servings = grams / float(food.serving_grams)
                    amount = f"{grams:g} گرم · {servings:.1f} × {food.serving_description}"
                rows.append({
                    "day_number": day_number,
                    "source_meal": meal,
                    "food": food,
                    "name_snapshot": food.name,
                    "amount_text": amount,
                    "grams": Decimal(str(grams)),
                    "meal": meal,
                    "meal_time": meal_time,
                    "calories_kcal": Decimal(str(round(nutrient["calories_kcal"] * scale, 1))),
                    "protein_g": Decimal(str(round(nutrient["protein_g"] * scale, 1))),
                    "carbs_g": Decimal(str(round(nutrient["carbs_g"] * scale, 1))),
                    "fat_g": Decimal(str(round(nutrient["fat_g"] * scale, 1))),
                    "fiber_g": Decimal(str(round(nutrient["fiber_g"] * scale, 1))),
                    "sugar_alcohols_g": (
                        Decimal(str(round(nutrient["sugar_alcohols_g"] * scale, 2)))
                        if nutrient["sugar_alcohols_g"] is not None else Decimal("0")
                    ),
                    "note": str(_("کربوهیدرات خالص بر اساس کربوهیدرات منهای فیبر برآورد شده است."))
                    if nutrient["sugar_alcohols_g"] is None and pattern == NutritionPreferenceProfile.Pattern.KETOGENIC else "",
                    "sort_order": len(rows),
                    "_max_serving_multiplier": max_multiplier,
                })
        cls._tune_day(rows, targets, pattern)
        if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
            cls._enforce_keto_net_carbs(rows, targets.get("carbs_g", 50))
        rows[:] = [row for row in rows if float(row["grams"]) >= 1]
        cls._assign_times(rows, meal_names, fasting_protocol, start_time, training_time)
        return rows

    @classmethod
    def _tune_day(cls, rows, targets, pattern):
        allocations = targets.get("_meal_calorie_targets_kcal") or {}
        protein_floor = float(targets["protein_g"])
        protein_ceiling = float(targets["weight_kg"]) * 3.3
        protein_rows = [row for row in rows if row["food"].plan_role == NutritionFoodItem.PlanRole.PROTEIN]

        # Protein is set first, before energy is allocated among the meals.
        for row in protein_rows:
            totals = cls._macro_totals(rows)
            need = protein_floor - totals["protein_g"]
            if need <= 0:
                break
            nutrient = cls._nutrients_per_100g(row["food"])
            density = nutrient["protein_g"]
            if density <= 0:
                continue
            serving = float(row["food"].serving_grams or 100)
            current = float(row["grams"])
            cls._set_row_grams(row, current + need * 100 / density)
        if cls._macro_totals(rows)["protein_g"] > protein_ceiling:
            for row in reversed(protein_rows):
                totals = cls._macro_totals(rows)
                excess = totals["protein_g"] - protein_ceiling
                if excess <= 0:
                    break
                density = cls._nutrients_per_100g(row["food"])["protein_g"]
                if density <= 0:
                    continue
                current = float(row["grams"])
                cls._set_row_grams(row, current - excess * 100 / density)

        for meal, calorie_target in allocations.items():
            meal_rows = [row for row in rows if row["meal"] == meal]
            if not meal_rows:
                continue
            current_kcal = sum(float(row["calories_kcal"]) for row in meal_rows)
            if current_kcal > calorie_target:
                order = (
                    [NutritionFoodItem.PlanRole.SNACK, NutritionFoodItem.PlanRole.FRUIT,
                     NutritionFoodItem.PlanRole.DAIRY, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                     NutritionFoodItem.PlanRole.FAT, NutritionFoodItem.PlanRole.VEGETABLE,
                     NutritionFoodItem.PlanRole.PROTEIN]
                    if cls._is_snack_meal(meal) else
                    [NutritionFoodItem.PlanRole.FAT, NutritionFoodItem.PlanRole.CARBOHYDRATE,
                     NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.PROTEIN]
                )
                for role in order:
                    for row in meal_rows:
                        if current_kcal <= calorie_target:
                            break
                        if row["food"].plan_role != role:
                            continue
                        nutrient = cls._nutrients_per_100g(row["food"])
                        kcal_density = nutrient["calories_kcal"] / 100
                        if kcal_density <= 0:
                            continue
                        current = float(row["grams"])
                        serving = float(row["food"].serving_grams or 100)
                        min_grams = (
                            serving * cls.MIN_SNACK_SERVING_MULTIPLIER
                            if cls._is_snack_meal(meal) else
                            serving * 0.5
                            if role == NutritionFoodItem.PlanRole.PROTEIN else
                            0
                        )
                        available_reduction = max(0, current - min_grams)
                        protein_density = nutrient["protein_g"] / 100
                        if protein_density > 0:
                            protein_slack = max(0, cls._macro_totals(rows)["protein_g"] - protein_floor)
                            available_reduction = min(available_reduction, protein_slack / protein_density)
                        reduction = min(available_reduction, (current_kcal - calorie_target) / kcal_density)
                        if reduction <= 0:
                            continue
                        old_kcal = float(row["calories_kcal"])
                        cls._set_row_grams(row, current - reduction, minimum_grams=min_grams)
                        current_kcal += float(row["calories_kcal"]) - old_kcal
            else:
                if cls._is_snack_meal(meal):
                    roles = [NutritionFoodItem.PlanRole.FAT, NutritionFoodItem.PlanRole.SNACK,
                             NutritionFoodItem.PlanRole.FRUIT, NutritionFoodItem.PlanRole.DAIRY,
                             NutritionFoodItem.PlanRole.PROTEIN, NutritionFoodItem.PlanRole.CARBOHYDRATE]
                elif pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
                    roles = [NutritionFoodItem.PlanRole.FAT]
                    if targets.get("_ckd_refeed"):
                        roles.append(NutritionFoodItem.PlanRole.CARBOHYDRATE)
                    roles.append(NutritionFoodItem.PlanRole.PROTEIN)
                else:
                    roles = [NutritionFoodItem.PlanRole.CARBOHYDRATE, NutritionFoodItem.PlanRole.FAT,
                             NutritionFoodItem.PlanRole.VEGETABLE, NutritionFoodItem.PlanRole.PROTEIN]
                cls._increase_meal_calories(
                    rows, meal, meal_rows, calorie_target, roles, targets, protein_ceiling, pattern
                )

        totals = cls._macro_totals(rows)
        if totals["protein_g"] < protein_floor - 0.1:
            raise ValidationError({"foods": _("کتابخانهٔ غذا برای رساندن پروتئین روزانه به هدف کافی نیست.")})
        if totals["protein_g"] > protein_ceiling + 0.1:
            raise ValidationError({"foods": _("افزایش کالری وعده‌ها، پروتئین را از سقف ۳٫۳ گرم به‌ازای هر کیلوگرم بالاتر می‌برد.")})

    @classmethod
    def _increase_meal_calories(cls, rows, meal, meal_rows, calorie_target, roles, targets, protein_ceiling, pattern):
        for role in roles:
            for row in meal_rows:
                current_kcal = sum(float(item["calories_kcal"]) for item in meal_rows)
                needed = calorie_target - current_kcal
                day_totals = cls._macro_totals(rows)
                if needed <= 0 or day_totals["calories_kcal"] >= targets["calories_kcal"]:
                    break
                if row["food"].plan_role != role:
                    continue
                nutrient = cls._nutrients_per_100g(row["food"])
                kcal_density = nutrient["calories_kcal"] / 100
                if kcal_density <= 0:
                    continue
                serving = float(row["food"].serving_grams or 100)
                current = float(row["grams"])
                headroom = max(0, serving * cls.MAX_SERVING_MULTIPLIER - current)
                calorie_headroom = max(0, float(targets["calories_kcal"]) - day_totals["calories_kcal"])
                headroom = min(headroom, calorie_headroom / kcal_density)
                protein_density = nutrient["protein_g"] / 100
                if protein_density > 0:
                    protein_headroom = max(0, protein_ceiling - day_totals["protein_g"])
                    headroom = min(headroom, protein_headroom / protein_density)
                if pattern == NutritionPreferenceProfile.Pattern.KETOGENIC:
                    carbs_density = max(0, nutrient["net_carbs_g"] or 0) / 100
                    if carbs_density > 0:
                        keto_headroom = max(0, float(targets.get("carbs_g", 50)) - sum(
                            max(0, float(item["carbs_g"]) - float(item["fiber_g"]) - float(item["sugar_alcohols_g"] or 0))
                            for item in rows
                        ))
                        headroom = min(headroom, keto_headroom / carbs_density)
                if headroom <= 0:
                    continue
                old_kcal = float(row["calories_kcal"])
                cls._set_row_grams(row, current + min(headroom, needed / kcal_density))
                if float(row["calories_kcal"]) <= old_kcal:
                    continue

    @classmethod
    def _set_row_grams(cls, row, grams, *, minimum_grams=None):
        food = row["food"]
        serving = float(food.serving_grams or 100)
        minimum_grams = serving * 0.5 if minimum_grams is None else minimum_grams
        max_multiplier = float(row.get("_max_serving_multiplier", cls.MAX_SERVING_MULTIPLIER))
        new_grams = min(serving * max_multiplier, max(minimum_grams, float(grams)))
        new_grams = round(new_grams, 1)
        nutrient = cls._nutrients_per_100g(food)
        scale = new_grams / 100
        row["calories_kcal"] = Decimal(str(round(nutrient["calories_kcal"] * scale, 1)))
        row["protein_g"] = Decimal(str(round(nutrient["protein_g"] * scale, 1)))
        row["carbs_g"] = Decimal(str(round(nutrient["carbs_g"] * scale, 1)))
        row["fat_g"] = Decimal(str(round(nutrient["fat_g"] * scale, 1)))
        row["fiber_g"] = Decimal(str(round(nutrient["fiber_g"] * scale, 1)))
        row["sugar_alcohols_g"] = Decimal(str(round((nutrient["sugar_alcohols_g"] or 0) * scale, 2)))
        row["grams"] = Decimal(str(new_grams))
        row["amount_text"] = f"{new_grams:g} گرم"
        if food.serving_grams and food.serving_description:
            servings = new_grams / float(food.serving_grams)
            row["amount_text"] = f"{new_grams:g} گرم · {servings:.1f} × {food.serving_description}"

    @classmethod
    def _scale_row(cls, row, factor):
        cls._set_row_grams(row, float(row["grams"]) * float(factor))

    @staticmethod
    def _macro_totals(rows):
        return {
            key: sum(float(row[key]) for row in rows)
            for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")
        }

    @classmethod
    def _enforce_keto_net_carbs(cls, rows, limit):
        def net_total():
            return sum(max(0, float(row["carbs_g"]) - float(row["fiber_g"]) - float(row["sugar_alcohols_g"] or 0)) for row in rows)

        for row in sorted(rows, key=lambda item: max(0, float(item["carbs_g"]) - float(item["fiber_g"])), reverse=True):
            if net_total() <= limit:
                break
            food = row["food"]
            minimum = float(food.serving_grams or 100) * 0.5
            if float(row["grams"]) <= minimum:
                continue
            old_grams = float(row["grams"])
            new_grams = max(minimum, old_grams - 5)
            ratio = new_grams / old_grams
            for key in ("calories_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sugar_alcohols_g"):
                row[key] = Decimal(str(round(float(row[key]) * ratio, 2)))
            row["grams"] = Decimal(str(new_grams))
            row["amount_text"] = f"{new_grams:g} گرم"

    @staticmethod
    def _ordered_meals(rows):
        ordered = []
        for row in sorted(rows, key=lambda item: item["sort_order"]):
            if row["meal"] not in ordered:
                ordered.append(row["meal"])
        return ordered

    @staticmethod
    def _choose_food(candidates, rng, avoid_id=None, avoid_ids=None, preferred_ids=None,
                     cuisine_preferences=None, weekly_usage=None, variety_state=None):
        avoid_ids = set(avoid_ids or [])
        if avoid_id is not None:
            avoid_ids.add(avoid_id)
        available = [food for food in candidates if food.pk not in avoid_ids]
        if not available:
            available = list(candidates)
            if avoid_ids and variety_state is not None:
                variety_state["relaxed"] = True
        weekly_usage = weekly_usage or {}
        under_weekly_limit = [food for food in available if weekly_usage.get(food.pk, 0) < 4]
        if under_weekly_limit:
            available = under_weekly_limit
        elif available:
            if variety_state is not None:
                variety_state["relaxed"] = True
        preferred_ids = preferred_ids or set()
        weighted = [food for food in available if food.pk in preferred_ids]
        if weighted:
            return rng.choice(weighted)
        cuisine_preferences = cuisine_preferences or set()
        if cuisine_preferences:
            cuisine_matches = [
                food for food in available
                if cuisine_preferences.intersection(food.cuisine_tags or [])
            ]
            if cuisine_matches:
                return rng.choice(cuisine_matches)
        return rng.choice(available)

    @classmethod
    def _meal_names(cls, meals, snacks, training_time):
        return [(meal, None) for meal in meal_names_for_counts(meals, snacks, training_time)]

    @staticmethod
    def _is_snack_meal(meal):
        return is_snack_meal(meal)

    @classmethod
    def _nominal_event_minutes(cls, meal_names, training_time):
        meals = [meal for meal, _meal_time in meal_names]
        minutes = {
            "breakfast": 7 * 60,
            "snack": 10 * 60,
            "lunch": 12 * 60,
            "snack_2": 15 * 60,
            "snack_3": 17 * 60,
            "dinner": 19 * 60,
            "meal_4": 21 * 60,
            "meal_5": 22 * 60,
            "meal_6": 23 * 60,
        }
        minutes = {meal: minutes.get(meal, 12 * 60) for meal in meals}
        anchors = {"morning": 9, "noon": 12, "afternoon": 16, "evening": 19, "night": 21}
        split_index = training_snack_index(training_time)
        if split_index is None or not {"pre_workout", "post_workout"}.issubset(meals):
            return minutes

        anchor = anchors[training_time] * 60
        minutes["pre_workout"] = anchor - 90
        minutes["post_workout"] = anchor + 90
        pre, post = minutes["pre_workout"], minutes["post_workout"]
        snack_names = [meal for meal in meals if cls._is_snack_meal(meal) and meal not in {"pre_workout", "post_workout"}]
        original_snack_minutes = {meal: minutes[meal] for meal in snack_names}
        for meal in snack_names:
            if pre < minutes[meal] < post:
                minutes[meal] = pre - 30 if minutes[meal] <= anchor else post + 30

        downstream = "lunch" if training_time in {"morning", "noon"} else "dinner"
        main_names = [meal for meal in MAIN_MEAL_NAMES if meal in meals]
        if downstream in main_names:
            downstream_index = main_names.index(downstream)
            downstream_base = minutes[downstream]
            shifted_snacks = [
                minutes[meal] + 30
                for meal in snack_names
                if original_snack_minutes[meal] < downstream_base and minutes[meal] > downstream_base
            ]
            earliest = max([post + 30, *shifted_snacks])
            for index, meal in enumerate(main_names[downstream_index:]):
                if index == 0:
                    minutes[meal] = max(minutes[meal], earliest)
                else:
                    previous = main_names[downstream_index + index - 1]
                    minutes[meal] = max(minutes[meal], minutes[previous] + 45)
        return minutes

    @classmethod
    def _assign_times(cls, rows, meal_names, fasting_protocol, start_time, training_time):
        meals = [meal for meal, _meal_time in meal_names]
        nominal_minutes = cls._nominal_event_minutes(meal_names, training_time)
        if fasting_protocol and start_time:
            duration = EATING_WINDOW_MINUTES[fasting_protocol]
            event_count = len(meals)
            interval = duration / event_count
            ordered_meals = sorted(meals, key=lambda meal: nominal_minutes[meal])
            meal_times = {
                meal: (datetime.combine(timezone.localdate(), start_time) + timedelta(minutes=round((index + 0.5) * interval))).time()
                for index, meal in enumerate(ordered_meals)
            }
        else:
            meal_times = {
                meal: (datetime.combine(timezone.localdate(), time.min) + timedelta(minutes=nominal_minutes[meal])).time()
                for meal in meals
            }
        for row in rows:
            row["meal_time"] = meal_times.get(row["meal"], time(12))
        event_times = {}
        for row in rows:
            event_times.setdefault(row["meal"], row["meal_time"] or time(12))
        if fasting_protocol and start_time:
            ordered_events = sorted(
                event_times,
                key=lambda meal: eating_window_offset(event_times[meal], start_time),
            )
        else:
            ordered_events = sorted(event_times, key=lambda meal: nominal_minutes.get(meal, 12 * 60))
        sort_order = 0
        for meal in ordered_events:
            for row in rows:
                if row["meal"] == meal:
                    row["sort_order"] = sort_order
                    sort_order += 1

    @staticmethod
    def _parse_time(value):
        if isinstance(value, time):
            return value.replace(second=0, microsecond=0)
        if not value:
            return None
        try:
            return time.fromisoformat(str(value))
        except (TypeError, ValueError):
            raise ValidationError({"time": _("ساعت واردشده معتبر نیست.")})

    @staticmethod
    def _positive_number(value):
        try:
            number = float(Decimal(str(value)))
        except (TypeError, ValueError, ArithmeticError):
            return None
        return number if number > 0 else None

    @staticmethod
    def _normalize_goal(value):
        return {
            "loss": "loss", "gain": "gain", "maintain": "maintain", "unsure": "maintain",
        }.get(value, "maintain")
