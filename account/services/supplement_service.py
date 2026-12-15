from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from account.models import (
    NutritionPlanSupplement,
    NutritionPreferenceProfile,
    SupplementCatalogItem,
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
            NutritionPreferenceProfile.Pattern.KETOGENIC: {"omnivore", "pescatarian", "vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.HIGH_PROTEIN: {"omnivore", "pescatarian", "vegetarian", "vegan"},
            NutritionPreferenceProfile.Pattern.PALEO: {"omnivore", "pescatarian", "vegetarian", "vegan"},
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
        ).select_related("supplement")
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
    def manual_catalog_for_athlete(cls, athlete):
        """Return active supplements a coach may select manually.

        Auto-suggestion remains stricter. Manual selection allows unreviewed
        items, but flags every safety gap so the caller can require a review
        note before saving.
        """
        age = cls.athlete_age(athlete)
        if age is None:
            return []
        age_review_required = age < 18
        health_review_required = UserHealthRecord.objects.filter(
            user=athlete,
            status=UserHealthRecord.Status.ACTIVE,
            category__in=cls.HEALTH_REVIEW_CATEGORIES,
        ).exists()
        nutrition = NutritionPreferenceProfile.objects.filter(user=athlete).first()
        goal_keys = cls.normalize_goals(getattr(nutrition, "goal", ""))
        items = (
            SupplementCatalogItem.objects.filter(is_active=True)
            .exclude(ais_group=SupplementCatalogItem.AISGroup.D)
            .prefetch_related("recommendation_rules")
            .order_by("name", "pk")
        )
        result = []
        for item in items:
            rules = [
                rule for rule in item.recommendation_rules.all()
                if rule.is_active
                and rule.age_min <= age
                and (rule.age_max is None or rule.age_max >= age)
            ]
            rules.sort(key=lambda rule: (
                0 if rule.goal in goal_keys else 1 if rule.goal == SupplementRecommendationRule.Goal.ANY else 2,
                rule.pk,
            ))
            best_rule = rules[0] if rules else None
            entry = (
                cls.serialize_rule(best_rule, source=WorkoutProgramSupplement.Source.MANUAL)
                if best_rule is not None
                else cls.serialize_supplement(item)
            )
            review_reasons = list(entry.get("review_reasons") or [])
            if not item.is_reviewed:
                review_reasons.append(str(_("بازبینی علمی این مکمل ثبت نشده است.")))
            if item.ais_group == SupplementCatalogItem.AISGroup.UNCLASSIFIED:
                review_reasons.append(str(_("گروه شواهد AIS این مکمل طبقه‌بندی نشده است.")))
            if age_review_required:
                review_reasons.append(str(_("برای افراد زیر ۱۸ سال، بازبینی متخصص الزامی است.")))
            if health_review_required:
                review_reasons.append(str(_("سابقهٔ بیماری، دارو یا حساسیت فعال ثبت شده؛ پیش از تجویز بررسی شود.")))
            entry["review_reasons"] = list(dict.fromkeys(review_reasons))
            entry["review_required"] = bool(
                entry.get("review_required")
                or not item.is_reviewed
                or item.ais_group == SupplementCatalogItem.AISGroup.UNCLASSIFIED
                or age_review_required
                or health_review_required
            )
            entry["is_reviewed"] = item.is_reviewed
            entry["dose_unit_options"] = [
                [value, str(label)] for value, label in SupplementRecommendationRule.DoseUnit.choices
            ]
            result.append(entry)
        return result

    @classmethod
    def serialize_supplement(cls, item):
        safety_missing = cls.safety_missing_fields(item)
        review_reasons = []
        if item.ais_group in (
            SupplementCatalogItem.AISGroup.UNCLASSIFIED,
            SupplementCatalogItem.AISGroup.B,
            SupplementCatalogItem.AISGroup.C,
        ):
            review_reasons.append(
                str(_("این مکمل در گروه %(group)s است و فقط با بازبینی و یادداشت مربی قابل افزودن است."))
                % {"group": item.get_ais_group_display()}
            )
        if safety_missing:
            review_reasons.append(
                str(_("اطلاعات ایمنی ناقص است: %(fields)s")) % {"fields": "، ".join(safety_missing)}
            )
        return {
            "rule_id": None,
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
            "dose": "",
            "dose_min": None,
            "dose_max": None,
            "dose_unit": SupplementRecommendationRule.DoseUnit.SERVING,
            "dose_unit_label": str(SupplementRecommendationRule.DoseUnit.SERVING.label),
            "frequency": "",
            "timing": "",
            "duration": "",
            "monitoring_notes": "",
            "goal": "",
            "goal_label": "",
            "rationale": "",
            "safety_notes": item.safety_notes,
            "contraindications": item.contraindications,
            "drug_interactions": item.drug_interactions,
            "product_verification": item.product_verification,
            "source": WorkoutProgramSupplement.Source.MANUAL,
            "safety_data_complete": not safety_missing,
            "review_required": bool(review_reasons),
            "review_reasons": review_reasons,
            "confirmed": False,
        }

    @classmethod
    def serialize_rule(cls, rule, *, source=WorkoutProgramSupplement.Source.MANUAL):
        item = rule.supplement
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

    @classmethod
    def normalize_program_payload(cls, payload, *, athlete, actor):
        """Validate a mixed rule-based or rule-less manual supplement payload.

        Manual selection allows any active supplement except AIS group D.
        Rule-less items are accepted when the coach supplies a positive dose,
        a valid unit and a frequency, and a review note whenever the item is
        unreviewed, unclassified, in group B/C, missing safety data, or the
        athlete is a minor or has an active health record.
        """
        if not isinstance(payload, list):
            raise ValidationError({"supplements": _("فهرست مکمل‌های برنامه معتبر نیست.")})
        if len(payload) > cls.MAX_ITEMS_PER_PROGRAM:
            raise ValidationError({"supplements": _("تعداد مکمل‌های یک برنامه از حد مجاز بیشتر است.")})

        age = cls.athlete_age(athlete)
        if payload and age is None:
            raise ValidationError({"supplements": _("برای ثبت مکمل، سن ورزشکار باید مشخص باشد.")})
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
            rule = None
            supplement = None
            rule_id_raw = raw.get("rule_id")
            supplement_id_raw = raw.get("supplement_id")
            if rule_id_raw not in (None, ""):
                rule_id = cls._positive_int(rule_id_raw, f"{field}.rule_id")
                rule = SupplementRecommendationRule.objects.select_related("supplement").filter(
                    pk=rule_id,
                    is_active=True,
                    supplement__is_active=True,
                ).first()
                if rule is None:
                    raise ValidationError({field: _("قاعده انتخاب‌شده فعال نیست یا مکمل آن غیرفعال شده است.")})
                supplement = rule.supplement
            elif supplement_id_raw not in (None, ""):
                supplement_id = cls._positive_int(supplement_id_raw, f"{field}.supplement_id")
                supplement = SupplementCatalogItem.objects.filter(pk=supplement_id).first()
                if supplement is None:
                    raise ValidationError({field: _("مکمل انتخاب‌شده پیدا نشد.")})
            else:
                raise ValidationError({field: _("شناسهٔ مکمل یا قاعدهٔ انتخاب الزامی است.")})

            if not supplement.is_active:
                raise ValidationError({field: _("مکمل انتخاب‌شده غیرفعال است.")})
            if supplement.ais_group == SupplementCatalogItem.AISGroup.D:
                raise ValidationError({field: _("مکمل‌های گروه D برای افزودن به برنامه مجاز نیستند.")})
            if supplement.pk in seen:
                raise ValidationError({field: _("یک مکمل را فقط یک بار می‌توان به برنامه افزود.")})
            seen.add(supplement.pk)

            if rule is not None and (age < rule.age_min or (rule.age_max is not None and age > rule.age_max)):
                raise ValidationError({field: _("این قاعده برای سن ورزشکار مجاز نیست.")})

            raw_dose = raw.get("dose")
            if rule is not None and raw_dose in (None, ""):
                raw_dose = rule.suggested_dose
            if raw_dose in (None, ""):
                raise ValidationError({f"{field}.dose": _("مقدار مصرف را وارد کنید.")})
            try:
                dose = Decimal(normalize_digits(str(raw_dose)).strip())
            except (InvalidOperation, TypeError, ValueError):
                raise ValidationError({f"{field}.dose": _("مقدار مصرف معتبر نیست.")})
            if dose <= 0:
                raise ValidationError({f"{field}.dose": _("مقدار مصرف باید بزرگ‌تر از صفر باشد.")})
            if rule is not None and (dose < rule.dose_min or dose > rule.dose_max):
                raise ValidationError({f"{field}.dose": _("مقدار مصرف باید در بازهٔ %(minimum)s تا %(maximum)s %(unit)s باشد.") % {
                    "minimum": rule.dose_min,
                    "maximum": rule.dose_max,
                    "unit": rule.get_dose_unit_display(),
                }})
            if rule is not None:
                unit = str(raw.get("dose_unit") or rule.dose_unit)
                if unit != rule.dose_unit:
                    raise ValidationError({f"{field}.dose_unit": _("واحد مقدار باید با واحد قاعدهٔ کتابخانه یکسان باشد.")})
            else:
                unit = str(raw.get("dose_unit") or SupplementRecommendationRule.DoseUnit.SERVING)
                if unit not in SupplementRecommendationRule.DoseUnit.values:
                    raise ValidationError({f"{field}.dose_unit": _("واحد مقدار معتبر نیست.")})

            source = str(raw.get("source") or WorkoutProgramSupplement.Source.MANUAL)
            if source not in WorkoutProgramSupplement.Source.values:
                raise ValidationError({f"{field}.source": _("منبع مکمل معتبر نیست.")})
            if raw.get("confirmed") is not True:
                raise ValidationError({f"{field}.confirmed": _("پیش از ذخیره، افزودن این مکمل را تأیید کنید.")})
            if source == WorkoutProgramSupplement.Source.AUTO:
                if rule is None:
                    raise ValidationError({field: _("پیشنهاد خودکار باید به یک قاعدهٔ کتابخانه متصل باشد.")})
                goals = raw.get("goals") or [rule.goal]
                suggested = cls.suggestions_for_athlete(athlete=athlete, goals=goals)["items"]
                if not any(item["rule_id"] == rule.pk for item in suggested):
                    raise ValidationError({field: _("این مکمل دیگر واجد شرایط پیشنهاد خودکار نیست؛ برنامه را دوباره بررسی کنید.")})

            review_note = str(raw.get("review_note") or "").strip()
            safety_missing = cls.safety_missing_fields(supplement)
            review_required = bool(
                not supplement.is_reviewed
                or supplement.ais_group in (
                    SupplementCatalogItem.AISGroup.UNCLASSIFIED,
                    SupplementCatalogItem.AISGroup.B,
                    SupplementCatalogItem.AISGroup.C,
                )
                or safety_missing
                or (rule is not None and rule.requires_human_review)
                or (age is not None and age < 18)
                or health_review_required
            )
            if review_required and not review_note:
                raise ValidationError({f"{field}.review_note": _("برای این مکمل یادداشت بازبینی انسانی الزامی است.")})

            frequency = str(raw.get("frequency") or (rule.frequency if rule else "")).strip()
            timing = str(raw.get("timing") or (rule.timing if rule else "")).strip()
            if not frequency or len(frequency) > 120:
                raise ValidationError({f"{field}.frequency": _("دفعات مصرف را با حداکثر ۱۲۰ نویسه وارد کنید.")})
            if len(timing) > 120 or len(review_note) > 2000:
                raise ValidationError({field: _("زمان مصرف یا یادداشت بازبینی بیش از حد طولانی است.")})

            normalized.append({
                "supplement": supplement,
                "rule": rule,
                "dose": dose,
                "dose_unit": unit,
                "frequency": frequency,
                "timing": timing,
                "duration_snapshot": rule.duration if rule else "",
                "monitoring_notes_snapshot": rule.monitoring_notes if rule else "",
                "goal_snapshot": rule.goal if rule else "",
                "rationale_snapshot": rule.rationale if rule else "",
                "rule_snapshot": cls.rule_snapshot(rule) if rule else f"manual | supplement:{supplement.pk}",
                "source": source,
                "human_reviewed": True,
                "review_note": review_note,
                "brand_product": None,
                "brand_product_snapshot": "",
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
                duration_snapshot=item["duration_snapshot"],
                monitoring_notes_snapshot=item["monitoring_notes_snapshot"],
                goal_snapshot=item["goal_snapshot"],
                rationale_snapshot=item["rationale_snapshot"],
                safety_notes_snapshot=item["supplement"].safety_notes,
                rule_snapshot=item["rule_snapshot"],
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

    @classmethod
    @transaction.atomic
    def save_nutrition_supplements(cls, *, plan, payload, athlete, actor):
        if payload is None:
            return
        normalized = cls.normalize_program_payload(payload, athlete=athlete, actor=actor)
        plan.supplement_items.all().delete()
        NutritionPlanSupplement.objects.bulk_create([
            NutritionPlanSupplement(
                plan=plan,
                supplement=item["supplement"],
                rule=item["rule"],
                name_snapshot=item["supplement"].name,
                active_ingredient_snapshot=item["supplement"].active_ingredient,
                use_family_snapshot=item["supplement"].use_family,
                ais_group_snapshot=item["supplement"].ais_group,
                dose=item["dose"],
                dose_unit=item["dose_unit"],
                frequency=item["frequency"],
                timing=item["timing"],
                duration_snapshot=item["duration_snapshot"],
                monitoring_notes_snapshot=item["monitoring_notes_snapshot"],
                goal_snapshot=item["goal_snapshot"],
                rationale_snapshot=item["rationale_snapshot"],
                safety_notes_snapshot=item["supplement"].safety_notes,
                rule_snapshot=item["rule_snapshot"],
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
    def serialize_nutrition_items(plan):
        goal_labels = dict(SupplementRecommendationRule.Goal.choices)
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
                "dose_unit_label": item.get_dose_unit_display(),
                "dose_unit_options": [
                    [value, str(label)] for value, label in SupplementRecommendationRule.DoseUnit.choices
                ],
                "frequency": item.frequency,
                "timing": item.timing,
                "duration": item.duration_snapshot,
                "monitoring_notes": item.monitoring_notes_snapshot,
                "goal": item.goal_snapshot,
                "goal_label": goal_labels.get(item.goal_snapshot, ""),
                "rationale": item.rationale_snapshot,
                "safety_notes": item.safety_notes_snapshot,
                "rule_snapshot": item.rule_snapshot,
                "prescribed_by": item.prescribed_by_snapshot,
                "source": item.source,
                "human_reviewed": item.human_reviewed,
                "review_note": item.review_note,
                "confirmed": True,
            }
            for item in plan.supplement_items.all()
        ]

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
                "confirmed": True,
            }
            for item in program.supplement_items.all()
        ]


def models_q_for_age_max(age):
    from django.db.models import Q

    return Q(age_max__isnull=True) | Q(age_max__gte=age)
