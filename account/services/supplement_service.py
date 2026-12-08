from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _

from account.models import (
    NutritionPreferenceProfile,
    SupplementCatalogItem,
    SupplementBrandProduct,
    SupplementRecommendationRule,
    UserHealthRecord,
    WorkoutProgramSupplement,
)
from account.utils import calculate_age_from_jalali, normalize_digits


class SupplementRecommendationService:
    """Build reviewable supplement suggestions and validate saved selections."""

    MAX_ITEMS_PER_PROGRAM = 20
    REQUIRED_SAFETY_FIELDS = (
        ("safety_notes", _("هشدارهای ایمنی")),
        ("contraindications", _("موارد منع مصرف")),
        ("drug_interactions", _("تداخل دارویی")),
    )
    HEALTH_REVIEW_CATEGORIES = (
        UserHealthRecord.CategoryChoices.DISEASE,
        UserHealthRecord.CategoryChoices.MEDICATION,
        UserHealthRecord.CategoryChoices.ALLERGY,
    )

    @staticmethod
    def athlete_age(athlete):
        age = getattr(athlete, "age", None)
        if age is not None:
            return age
        return calculate_age_from_jalali(getattr(athlete, "birth_date_jalali", None))

    @staticmethod
    def normalize_goals(*goals):
        aliases = {
            "general_fitness": "general",
            "sport_performance": "performance",
            "athletic_performance": "performance",
            "muscle_gain": "hypertrophy",
            "muscle_hypertrophy": "hypertrophy",
        }
        normalized = set()
        for goal in goals:
            value = str(goal or "").strip().lower().replace(" ", "_")
            if value:
                normalized.add(aliases.get(value, value))
        return normalized

    @staticmethod
    def dietary_pattern_matches(user_pattern, item_pattern):
        if not user_pattern or item_pattern == SupplementCatalogItem.DietaryCompatibility.ANY:
            return True
        allowed = {
            NutritionPreferenceProfile.Pattern.VEGAN: {"vegan"},
            NutritionPreferenceProfile.Pattern.VEGETARIAN: {"vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.PESCATARIAN: {"pescatarian", "vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.OMNIVORE: {"omnivore", "pescatarian", "vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.MEDITERRANEAN: {"omnivore", "pescatarian", "vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.OTHER: set(),
        }
        if user_pattern == NutritionPreferenceProfile.Pattern.NO_PREFERENCE:
            return True
        return item_pattern in allowed.get(user_pattern, set())

    @classmethod
    def safety_missing_fields(cls, item):
        return [
            str(label)
            for field, label in cls.REQUIRED_SAFETY_FIELDS
            if not str(getattr(item, field, "") or "").strip()
        ]

    @classmethod
    def safety_data_complete(cls, item):
        return not cls.safety_missing_fields(item)

    @classmethod
    def suggestions_for_athlete(cls, *, athlete, goals=()):
        """Return catalog-backed suggestions only when basic eligibility is known."""
        warnings = []
        age = cls.athlete_age(athlete)
        if age is None:
            return {"items": [], "warnings": [str(_("سن ورزشکار مشخص نیست؛ پیشنهاد خودکار مکمل ساخته نشد."))]}
        if age < 18:
            return {"items": [], "warnings": [str(_("برای افراد زیر ۱۸ سال پیشنهاد خودکار مکمل ارائه نمی‌شود."))]}

        has_review_record = UserHealthRecord.objects.filter(
            user=athlete,
            status=UserHealthRecord.Status.ACTIVE,
            category__in=cls.HEALTH_REVIEW_CATEGORIES,
        ).exists()
        if has_review_record:
            return {
                "items": [],
                "warnings": [str(_("سابقهٔ فعال بیماری، دارو یا حساسیت ثبت شده است؛ انتخاب مکمل باید با بازبینی انسانی انجام شود."))],
            }

        nutrition = NutritionPreferenceProfile.objects.filter(user=athlete).first()
        if nutrition is None:
            return {
                "items": [],
                "warnings": [str(_("هدف و الگوی غذایی ساختاریافته ثبت نشده است؛ پیشنهاد خودکار مکمل ساخته نشد."))],
            }
        goal_keys = cls.normalize_goals(
            *(goals if isinstance(goals, (list, tuple, set)) else (goals,)),
            getattr(nutrition, "goal", ""),
        )
        rules = SupplementRecommendationRule.objects.filter(
            is_active=True,
            is_auto_suggested=True,
            requires_human_review=False,
            supplement__is_active=True,
            supplement__is_reviewed=True,
            supplement__ais_group=SupplementCatalogItem.AISGroup.A,
            age_min__lte=age,
        ).filter(
            models_q_for_age_max(age)
        ).select_related("supplement").prefetch_related(cls._verified_brand_products_prefetch())
        if goal_keys:
            rules = rules.filter(goal__in=goal_keys | {SupplementRecommendationRule.Goal.ANY})
        else:
            rules = rules.filter(goal=SupplementRecommendationRule.Goal.ANY)

        result = []
        seen_supplements = set()
        skipped_for_safety = 0
        for rule in rules.order_by("supplement__name", "pk"):
            if rule.supplement_id in seen_supplements:
                continue
            if not cls.dietary_pattern_matches(
                getattr(nutrition, "dietary_pattern", ""),
                rule.supplement.dietary_compatibility,
            ):
                continue
            if rule.supplement.evidence_level == SupplementCatalogItem.EvidenceLevel.INSUFFICIENT:
                continue
            if not cls.safety_data_complete(rule.supplement):
                skipped_for_safety += 1
                continue
            seen_supplements.add(rule.supplement_id)
            result.append(cls.serialize_rule(rule, source=WorkoutProgramSupplement.Source.AUTO))

        if skipped_for_safety:
            warnings.append(str(_("برخی مکمل‌های واجد شرایط به دلیل نبود اطلاعات ایمنی کافی از پیشنهاد خودکار کنار گذاشته شدند.")))
        if nutrition and nutrition.dietary_exclusions:
            warnings.append(str(_("موارد پرهیز غذایی به‌صورت متن آزاد ثبت شده‌اند و برای تطبیق خودکار تفسیر نشدند؛ پیش از تأیید بررسی شوند.")))
        return {"items": result, "warnings": warnings}

    @classmethod
    def catalog_rules_for_athlete(cls, athlete):
        age = cls.athlete_age(athlete)
        if age is None:
            return []
        age_review_required = age < 18
        health_review_required = UserHealthRecord.objects.filter(
            user=athlete,
            status=UserHealthRecord.Status.ACTIVE,
            category__in=cls.HEALTH_REVIEW_CATEGORIES,
        ).exists()
        rules = SupplementRecommendationRule.objects.filter(
            is_active=True,
            supplement__is_active=True,
            supplement__is_reviewed=True,
            supplement__ais_group__in=(
                SupplementCatalogItem.AISGroup.A,
                SupplementCatalogItem.AISGroup.B,
                SupplementCatalogItem.AISGroup.C,
            ),
            age_min__lte=age,
        ).filter(models_q_for_age_max(age)).select_related("supplement").prefetch_related(
            cls._verified_brand_products_prefetch()
        )
        result = []
        for rule in rules.order_by("supplement__name", "pk"):
            item = cls.serialize_rule(rule, source=WorkoutProgramSupplement.Source.MANUAL)
            item["review_required"] = bool(item["review_required"] or age_review_required or health_review_required)
            if age_review_required:
                item["review_reasons"].append(str(_("برای افراد زیر ۱۸ سال، بازبینی متخصص الزامی است.")))
            if health_review_required:
                item["review_reasons"].append(str(_("سابقهٔ بیماری، دارو یا حساسیت فعال ثبت شده؛ پیش از تجویز بررسی شود.")))
            result.append(item)
        return result

    @classmethod
    def serialize_rule(cls, rule, *, source=WorkoutProgramSupplement.Source.MANUAL):
        item = rule.supplement
        brand_products = getattr(item, "verified_brand_products", None)
        if brand_products is None:
            brand_products = item.brand_products.filter(
                registry_status=SupplementBrandProduct.RegistryStatus.VERIFIED
            ).select_related("brand").order_by("brand__name", "name_en")
        safety_missing = cls.safety_missing_fields(item)
        review_reasons = []
        if item.ais_group in (SupplementCatalogItem.AISGroup.B, SupplementCatalogItem.AISGroup.C):
            review_reasons.append(str(_("این مکمل در گروه %(group)s است و فقط با بازبینی و یادداشت مربی قابل افزودن است.")) % {
                "group": item.get_ais_group_display(),
            })
        if rule.requires_human_review:
            review_reasons.append(str(_("قاعده برای این مورد بازبینی انسانی الزامی کرده است.")))
        if safety_missing:
            review_reasons.append(
                str(_("اطلاعات ایمنی ناقص است: %(fields)s")) % {"fields": "، ".join(safety_missing)}
            )
        return {
            "rule_id": rule.pk,
            "supplement_id": item.pk,
            "name": item.name,
            "active_ingredient": item.active_ingredient,
            "category": item.category,
            "category_label": item.get_category_display(),
            "use_family": item.use_family,
            "use_family_label": item.get_use_family_display(),
            "ais_group": item.ais_group,
            "ais_group_label": item.get_ais_group_display(),
            "evidence_level": item.evidence_level,
            "evidence_level_label": item.get_evidence_level_display(),
            "evidence_summary": item.evidence_summary,
            "evidence_sources": item.evidence_sources,
            "dose": str(rule.suggested_dose),
            "dose_min": str(rule.dose_min),
            "dose_max": str(rule.dose_max),
            "dose_unit": rule.dose_unit,
            "dose_unit_label": rule.get_dose_unit_display(),
            "frequency": rule.frequency,
            "timing": rule.timing,
            "duration": rule.duration,
            "monitoring_notes": rule.monitoring_notes,
            "goal": rule.goal,
            "goal_label": rule.get_goal_display(),
            "rationale": rule.rationale,
            "safety_notes": item.safety_notes,
            "contraindications": item.contraindications,
            "drug_interactions": item.drug_interactions,
            "product_verification": item.product_verification,
            "source": source,
            "safety_data_complete": not safety_missing,
            "review_required": bool(
                rule.requires_human_review
                or safety_missing
                or item.ais_group in (SupplementCatalogItem.AISGroup.B, SupplementCatalogItem.AISGroup.C)
            ),
            "review_reasons": review_reasons,
            "brand_products": [
                {
                    "id": product.pk,
                    "brand": product.brand.name,
                    "name": product.name_fa or product.name_en,
                    "name_en": product.name_en,
                    "product_type_label": product.get_product_type_display() if product.product_type else "",
                    "registry_month": product.registry_month,
                }
                for product in brand_products
            ],
            "confirmed": False,
        }

    @staticmethod
    def rule_snapshot(rule):
        return (
            f"rule:{rule.pk} | supplement:{rule.supplement_id} | "
            f"goal:{rule.goal} | dose:{rule.dose_min}-{rule.dose_max} {rule.dose_unit} | "
            f"frequency:{rule.frequency} | timing:{rule.timing} | "
            f"duration:{rule.duration} | monitoring:{rule.monitoring_notes}"
        )

    @staticmethod
    def _verified_brand_products_prefetch():
        return Prefetch(
            "supplement__brand_products",
            queryset=SupplementBrandProduct.objects.filter(
                registry_status=SupplementBrandProduct.RegistryStatus.VERIFIED
            ).select_related("brand").order_by("brand__name", "name_en"),
            to_attr="verified_brand_products",
        )

    @classmethod
    def normalize_program_payload(cls, payload, *, athlete, actor):
        if not isinstance(payload, list):
            raise ValidationError({"supplements": _("فهرست مکمل‌های برنامه معتبر نیست.")})
        if len(payload) > cls.MAX_ITEMS_PER_PROGRAM:
            raise ValidationError({"supplements": _("تعداد مکمل‌های یک برنامه از حد مجاز بیشتر است.")})

        age = cls.athlete_age(athlete)
        if payload and age is None:
            raise ValidationError({"supplements": _("برای ثبت مکمل، سن ورزشکار باید مشخص باشد.")})
        if payload and age < 18 and any(not str(item.get("review_note") or "").strip() for item in payload if isinstance(item, dict)):
            raise ValidationError({"supplements": _("برای ثبت دستی مکمل برای فرد زیر ۱۸ سال، یادداشت بازبینی متخصص الزامی است.")})
        health_review_required = bool(payload) and UserHealthRecord.objects.filter(
            user=athlete,
            status=UserHealthRecord.Status.ACTIVE,
            category__in=cls.HEALTH_REVIEW_CATEGORIES,
        ).exists()

        normalized = []
        seen = set()
        for index, raw in enumerate(payload):
            field = f"supplements[{index}]"
            if not isinstance(raw, dict):
                raise ValidationError({field: _("هر مکمل باید یک شیء معتبر باشد.")})
            rule_id = cls._positive_int(raw.get("rule_id"), f"{field}.rule_id")
            rule = SupplementRecommendationRule.objects.select_related("supplement").filter(
                pk=rule_id,
                is_active=True,
                supplement__is_active=True,
                supplement__is_reviewed=True,
            ).first()
            if rule is None:
                raise ValidationError({field: _("قاعده یا مکمل انتخاب‌شده فعال و بازبینی‌شده نیست.")})
            if rule.supplement.ais_group in (
                SupplementCatalogItem.AISGroup.UNCLASSIFIED,
                SupplementCatalogItem.AISGroup.D,
            ):
                raise ValidationError({field: _("مکمل‌های طبقه‌بندی‌نشده یا گروه D برای افزودن به برنامه مجاز نیستند.")})
            if age < rule.age_min or (rule.age_max is not None and age > rule.age_max):
                raise ValidationError({field: _("این قاعده برای سن ورزشکار مجاز نیست.")})
            if rule.supplement_id in seen:
                raise ValidationError({field: _("یک مکمل را فقط یک بار می‌توان به برنامه افزود.")})
            seen.add(rule.supplement_id)

            try:
                dose = Decimal(normalize_digits(str(raw.get("dose", rule.suggested_dose))).strip())
            except (InvalidOperation, TypeError, ValueError):
                raise ValidationError({f"{field}.dose": _("مقدار مصرف معتبر نیست.")})
            if dose < rule.dose_min or dose > rule.dose_max:
                raise ValidationError({f"{field}.dose": _("مقدار مصرف باید در بازهٔ %(minimum)s تا %(maximum)s %(unit)s باشد.") % {
                    "minimum": rule.dose_min,
                    "maximum": rule.dose_max,
                    "unit": rule.get_dose_unit_display(),
                }})
            unit = str(raw.get("dose_unit") or rule.dose_unit)
            if unit != rule.dose_unit:
                raise ValidationError({f"{field}.dose_unit": _("واحد مقدار باید با واحد قاعدهٔ کتابخانه یکسان باشد.")})

            source = str(raw.get("source") or WorkoutProgramSupplement.Source.MANUAL)
            if source not in WorkoutProgramSupplement.Source.values:
                raise ValidationError({f"{field}.source": _("منبع مکمل معتبر نیست.")})
            if raw.get("confirmed") is not True:
                raise ValidationError({f"{field}.confirmed": _("پیش از ذخیره، افزودن این مکمل را تأیید کنید.")})
            if source == WorkoutProgramSupplement.Source.AUTO:
                goals = raw.get("goals") or [rule.goal]
                suggested = cls.suggestions_for_athlete(athlete=athlete, goals=goals)["items"]
                if not any(item["rule_id"] == rule.pk for item in suggested):
                    raise ValidationError({field: _("این مکمل دیگر واجد شرایط پیشنهاد خودکار نیست؛ برنامه را دوباره بررسی کنید.")})

            review_note = str(raw.get("review_note") or "").strip()
            if rule.supplement.ais_group in (
                SupplementCatalogItem.AISGroup.B,
                SupplementCatalogItem.AISGroup.C,
            ) and not review_note:
                raise ValidationError({f"{field}.review_note": _("برای مکمل گروه B یا C، یادداشت بازبینی انسانی الزامی است.")})
            safety_missing = cls.safety_missing_fields(rule.supplement)
            if (rule.requires_human_review or health_review_required or safety_missing) and not review_note:
                raise ValidationError({f"{field}.review_note": _("برای این مکمل یادداشت بازبینی الزامی است.")})
            frequency = str(raw.get("frequency") or rule.frequency).strip()
            timing = str(raw.get("timing") or rule.timing).strip()
            if not frequency or len(frequency) > 120:
                raise ValidationError({f"{field}.frequency": _("دفعات مصرف را با حداکثر ۱۲۰ نویسه وارد کنید.")})
            if len(timing) > 120 or len(review_note) > 2000:
                raise ValidationError({field: _("زمان مصرف یا یادداشت بازبینی بیش از حد طولانی است.")})

            brand_product = None
            brand_product_snapshot = ""
            raw_product_id = raw.get("brand_product_id")
            if raw_product_id not in (None, ""):
                product_id = cls._positive_int(raw_product_id, f"{field}.brand_product_id")
                brand_product = SupplementBrandProduct.objects.select_related("brand").filter(
                    pk=product_id,
                    registry_status=SupplementBrandProduct.RegistryStatus.VERIFIED,
                    supplements=rule.supplement,
                ).first()
                if brand_product is None:
                    raise ValidationError({f"{field}.brand_product_id": _("محصول برند انتخاب‌شده در فهرست جاری تأیید نشده یا به این مکمل مرتبط نیست.")})
                brand_product_snapshot = f"{brand_product.brand.name} · {brand_product.name_fa or brand_product.name_en}"[:240]

            normalized.append({
                "supplement": rule.supplement,
                "rule": rule,
                "dose": dose,
                "dose_unit": rule.dose_unit,
                "frequency": frequency,
                "timing": timing,
                "source": source,
                "human_reviewed": True,
                "review_note": review_note,
                "brand_product": brand_product,
                "brand_product_snapshot": brand_product_snapshot,
                "added_by": actor,
            })
        return normalized

    @staticmethod
    def _positive_int(value, field):
        try:
            result = int(value)
        except (TypeError, ValueError):
            raise ValidationError({field: _("شناسه معتبر نیست.")})
        if result < 1:
            raise ValidationError({field: _("شناسه معتبر نیست.")})
        return result

    @classmethod
    @transaction.atomic
    def save_program_supplements(cls, *, program, payload, athlete, actor):
        if payload is None:
            return
        normalized = cls.normalize_program_payload(payload, athlete=athlete, actor=actor)
        program.supplement_items.all().delete()
        WorkoutProgramSupplement.objects.bulk_create([
            WorkoutProgramSupplement(
                program=program,
                supplement=item["supplement"],
                brand_product=item["brand_product"],
                rule=item["rule"],
                name_snapshot=item["supplement"].name,
                active_ingredient_snapshot=item["supplement"].active_ingredient,
                use_family_snapshot=item["supplement"].use_family,
                ais_group_snapshot=item["supplement"].ais_group,
                brand_product_snapshot=item["brand_product_snapshot"],
                dose=item["dose"],
                dose_unit=item["dose_unit"],
                frequency=item["frequency"],
                timing=item["timing"],
                duration_snapshot=item["rule"].duration,
                monitoring_notes_snapshot=item["rule"].monitoring_notes,
                goal_snapshot=item["rule"].goal,
                rationale_snapshot=item["rule"].rationale,
                safety_notes_snapshot=item["supplement"].safety_notes,
                rule_snapshot=cls.rule_snapshot(item["rule"]),
                prescribed_by_snapshot=(
                    getattr(actor, "display_name", "") or getattr(actor, "fullname", "") or ""
                )[:150],
                source=item["source"],
                human_reviewed=item["human_reviewed"],
                review_note=item["review_note"],
                added_by=actor,
            )
            for item in normalized
        ])

    @staticmethod
    def serialize_program_items(program):
        return [
            {
                "id": item.pk,
                "supplement_id": item.supplement_id,
                "rule_id": item.rule_id,
                "name": item.name_snapshot,
                "active_ingredient": item.active_ingredient_snapshot,
                "use_family": item.use_family_snapshot,
                "use_family_label": item.get_use_family_snapshot_display() if item.use_family_snapshot else "",
                "ais_group": item.ais_group_snapshot,
                "ais_group_label": item.get_ais_group_snapshot_display() if item.ais_group_snapshot else "",
                "dose": str(item.dose),
                "dose_unit": item.dose_unit,
                "frequency": item.frequency,
                "timing": item.timing,
                "duration": item.duration_snapshot,
                "monitoring_notes": item.monitoring_notes_snapshot,
                "brand_product_id": item.brand_product_id,
                "brand_product": item.brand_product_snapshot,
                "goal": item.goal_snapshot,
                "rationale": item.rationale_snapshot,
                "safety_notes": item.safety_notes_snapshot,
                "rule_snapshot": item.rule_snapshot,
                "prescribed_by": item.prescribed_by_snapshot,
                "source": item.source,
                "human_reviewed": item.human_reviewed,
                "review_note": item.review_note,
            }
            for item in program.supplement_items.all()
        ]


def models_q_for_age_max(age):
    from django.db.models import Q

    return Q(age_max__isnull=True) | Q(age_max__gte=age)
