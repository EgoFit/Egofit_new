from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from account.models import (
    NutritionPlanSupplement,
    NutritionPreferenceProfile,
    NutritionRecommendationPlan,
    SomatotypeAssessment,
    SupplementCatalogItem,
    SupplementRecommendationRule,
    User,
    UserHealthRecord,
    WorkoutProgram,
    WorkoutProgramSupplement,
)
from account.admin_forms import SupplementCatalogItemForm
from account.services.gym_program_service import GymProgramService
from account.services.nutrition_guidance_service import NutritionGuidanceService
from account.services.nutrition_plan_service import NutritionPlanService
from account.services.somatotype_service import FORMULA_VERSION, program_somatotype_metadata
from account.services.supplement_service import SupplementRecommendationService


SAFETY_TEXT = {
    "safety_notes": "در دوز پیشنهادی برای بزرگسالان سالم ایمن است.",
    "contraindications": "ندارد؛ در بیماری کلیوی با پزشک بررسی شود.",
    "drug_interactions": "ندارد؛ مصرف هم‌زمان با داروهای خاص نیازمند بررسی است.",
    "product_verification": "فقط محصول دارای برچسب و آزمون مستقل پذیرفته شود.",
}


class SupplementServiceTests(TestCase):
    def setUp(self):
        SupplementRecommendationRule.objects.all().delete()
        SupplementCatalogItem.objects.all().delete()
        self.athlete = User.objects.create_user(
            fullname="athlete-89",
            phone="09121110089",
            password="StrongPass123",
            age=25,
            weight_kg=Decimal("75.0"),
            height_cm=Decimal("175.0"),
        )
        self.admin = User.objects.create_user(
            fullname="supplement-admin",
            phone="09121110090",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.preferences = NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
            food_preferences="تخم‌مرغ آب‌پز را ترجیح می‌دهم.",
            dietary_exclusions="بدون شیر و لبنیات",
        )
        self.item = SupplementCatalogItem.objects.create(
            name="کراتین مونوهیدرات",
            active_ingredient="creatine monohydrate",
            category=SupplementCatalogItem.Category.PERFORMANCE,
            use_family=SupplementCatalogItem.UseFamily.PERFORMANCE,
            ais_group=SupplementCatalogItem.AISGroup.A,
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد متاآنالیز برای افزایش قدرت و توده عضلانی.",
            evidence_sources="ISSN position stand",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self.rule = SupplementRecommendationRule.objects.create(
            supplement=self.item,
            goal=SupplementRecommendationRule.Goal.PERFORMANCE,
            dose_min=Decimal("3"),
            dose_max=Decimal("5"),
            suggested_dose=Decimal("5"),
            dose_unit=SupplementRecommendationRule.DoseUnit.G,
            frequency="روزانه",
            timing="بعد از تمرین",
            rationale="هدف عملکرد ورزشی و شواهد کافی ثبت شده است.",
            age_min=18,
            is_auto_suggested=True,
            is_active=True,
        )

    def test_auto_suggestion_is_catalog_backed_and_requires_confirmation(self):
        result = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual([item["rule_id"] for item in result["items"]], [self.rule.pk])
        item = result["items"][0]
        self.assertFalse(item["confirmed"])
        self.assertTrue(item["safety_data_complete"])
        self.assertEqual(item["dose"], "5.000")
        self.assertIn("پرهیز", result["warnings"][0])

    def test_missing_safety_data_blocks_auto_suggestion(self):
        self.item.drug_interactions = ""
        self.item.save(update_fields=["drug_interactions"])
        result = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual(result["items"], [])
        self.assertTrue(any("ایمنی" in warning for warning in result["warnings"]))

    def test_dietary_pattern_and_goal_mismatch_do_not_suggest(self):
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.VEGAN
        self.preferences.save(update_fields=["dietary_pattern"])
        result = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual(result["items"], [])

    def test_mediterranean_pattern_accepts_all_compatible_catalog_sources(self):
        self.preferences.dietary_pattern = NutritionPreferenceProfile.Pattern.MEDITERRANEAN
        self.preferences.save(update_fields=["dietary_pattern"])
        compatible = (
            SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            SupplementCatalogItem.DietaryCompatibility.PESCATARIAN,
            SupplementCatalogItem.DietaryCompatibility.VEGETARIAN,
            SupplementCatalogItem.DietaryCompatibility.VEGAN,
        )
        self.assertTrue(all(
            SupplementRecommendationService.dietary_pattern_matches(
                NutritionPreferenceProfile.Pattern.MEDITERRANEAN,
                item_pattern,
            )
            for item_pattern in compatible
        ))

    def test_free_text_food_exclusion_is_preserved_not_interpreted(self):
        result = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(self.preferences.dietary_exclusions, "بدون شیر و لبنیات")
        self.assertTrue(any("تفسیر نشدند" in warning for warning in result["warnings"]))

    def test_under_18_and_active_health_record_disable_auto_suggestion(self):
        self.athlete.age = 17
        self.athlete.save(update_fields=["age"])
        underage = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual(underage["items"], [])

        self.athlete.age = 25
        self.athlete.save(update_fields=["age"])
        UserHealthRecord.objects.create(
            user=self.athlete,
            category=UserHealthRecord.CategoryChoices.MEDICATION,
            title="داروی فشار خون",
            status=UserHealthRecord.Status.ACTIVE,
        )
        health = SupplementRecommendationService.suggestions_for_athlete(
            athlete=self.athlete,
            goals=("performance",),
        )
        self.assertEqual(health["items"], [])
        self.assertTrue(any("بازبینی" in warning for warning in health["warnings"]))

    def test_payload_requires_confirmation_and_dose_inside_library_range(self):
        base = {
            "rule_id": self.rule.pk,
            "dose": "5",
            "dose_unit": "g",
            "confirmed": True,
            "source": WorkoutProgramSupplement.Source.MANUAL,
        }
        normalized = SupplementRecommendationService.normalize_program_payload(
            [base],
            athlete=self.athlete,
            actor=self.admin,
        )
        self.assertEqual(normalized[0]["dose"], Decimal("5"))

        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [{**base, "confirmed": False}],
                athlete=self.athlete,
                actor=self.admin,
            )
        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [{**base, "dose": "99"}],
                athlete=self.athlete,
                actor=self.admin,
            )

    def test_catalog_edit_and_deactivation_preserve_saved_snapshot(self):
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            title="برنامه ذخیره‌شده",
            prescribed_by=self.admin,
        )
        SupplementRecommendationService.save_program_supplements(
            program=program,
            payload=[{
                "rule_id": self.rule.pk,
                "dose": "5",
                "dose_unit": "g",
                "confirmed": True,
                "source": WorkoutProgramSupplement.Source.MANUAL,
            }],
            athlete=self.athlete,
            actor=self.admin,
        )
        saved = program.supplement_items.get()
        original_name = saved.name_snapshot

        self.item.name = "نام ویرایش‌شده در کتابخانه"
        self.item.is_active = False
        self.item.save(update_fields=["name", "is_active"])

        saved.refresh_from_db()
        self.assertEqual(saved.name_snapshot, original_name)
        self.assertIn("rule:", saved.rule_snapshot)
        self.assertEqual(saved.prescribed_by_snapshot, self.admin.display_name or self.admin.fullname)

    def test_under_18_manual_prescription_requires_review_note(self):
        self.athlete.age = 17
        self.athlete.save(update_fields=["age"])
        self.rule.age_min = 12
        self.rule.save(update_fields=["age_min"])
        base = {
            "rule_id": self.rule.pk,
            "dose": "5",
            "dose_unit": "g",
            "confirmed": True,
            "source": WorkoutProgramSupplement.Source.MANUAL,
        }
        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [base],
                athlete=self.athlete,
                actor=self.admin,
            )
        normalized = SupplementRecommendationService.normalize_program_payload(
            [{**base, "review_note": "بازبینی متخصص تغذیه ورزشی انجام شد."}],
            athlete=self.athlete,
            actor=self.admin,
        )
        self.assertEqual(normalized[0]["review_note"], "بازبینی متخصص تغذیه ورزشی انجام شد.")

    def test_copy_program_keeps_supplement_snapshots_independent(self):
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            title="برنامه مبدأ",
            prescribed_by=self.admin,
        )
        SupplementRecommendationService.save_program_supplements(
            program=program,
            payload=[{
                "rule_id": self.rule.pk,
                "dose": "5",
                "dose_unit": "g",
                "confirmed": True,
                "source": WorkoutProgramSupplement.Source.MANUAL,
            }],
            athlete=self.athlete,
            actor=self.admin,
        )
        cloned = GymProgramService().copy_program(
            program=program,
            target_user=self.athlete,
            prescribed_by=self.admin,
        )
        original = program.supplement_items.get()
        copied = cloned.supplement_items.get()
        self.assertNotEqual(original.pk, copied.pk)
        self.assertEqual(copied.name_snapshot, original.name_snapshot)
        self.assertEqual(copied.rule_snapshot, original.rule_snapshot)
        self.assertEqual(copied.review_note, original.review_note)

        self.item.name = "نام تازه در کتابخانه"
        self.item.save(update_fields=["name"])
        copied.refresh_from_db()
        self.assertEqual(copied.name_snapshot, "کراتین مونوهیدرات")

    def test_reviewed_catalog_form_requires_safety_fields(self):
        incomplete = SupplementCatalogItemForm(data={
            "name": "مکمل بدون ایمنی",
            "active_ingredient": "test",
            "category": SupplementCatalogItem.Category.PERFORMANCE,
            "form": SupplementCatalogItem.Form.POWDER,
            "dietary_compatibility": SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            "evidence_level": SupplementCatalogItem.EvidenceLevel.HIGH,
            "evidence_summary": "شواهد",
            "evidence_sources": "ISSN",
            "is_active": "on",
            "is_reviewed": "on",
        })
        self.assertFalse(incomplete.is_valid())
        self.assertIn("safety_notes", incomplete.errors)
        self.assertIn("contraindications", incomplete.errors)
        self.assertIn("drug_interactions", incomplete.errors)
        self.assertIn("product_verification", incomplete.errors)

        complete = SupplementCatalogItemForm(data={
            "name": "مکمل کامل",
            "active_ingredient": "test",
            "category": SupplementCatalogItem.Category.PERFORMANCE,
            "form": SupplementCatalogItem.Form.POWDER,
            "use_family": SupplementCatalogItem.UseFamily.PERFORMANCE,
            "ais_group": SupplementCatalogItem.AISGroup.A,
            "dietary_compatibility": SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            "evidence_level": SupplementCatalogItem.EvidenceLevel.HIGH,
            "evidence_summary": "شواهد",
            "evidence_sources": "ISSN",
            "is_active": "on",
            "is_reviewed": "on",
            **SAFETY_TEXT,
        })
        self.assertTrue(complete.is_valid(), complete.errors)

    def test_ketogenic_product_data_keeps_unknown_serving_carbohydrates_blank(self):
        form = SupplementCatalogItemForm(data={
            "name": "پودر نمونه کتو",
            "active_ingredient": "sample",
            "category": SupplementCatalogItem.Category.PERFORMANCE,
            "use_family": SupplementCatalogItem.UseFamily.PERFORMANCE,
            "ais_group": SupplementCatalogItem.AISGroup.UNCLASSIFIED,
            "form": SupplementCatalogItem.Form.POWDER,
            "dietary_compatibility": SupplementCatalogItem.DietaryCompatibility.ANY,
            "ketogenic_compatibility": SupplementCatalogItem.KetogenicCompatibility.UNKNOWN,
            "serving_description": "هر پیمانه ۳۰ گرم",
            "net_carbs_g_per_serving": "",
            "evidence_level": SupplementCatalogItem.EvidenceLevel.INSUFFICIENT,
            "is_active": "on",
        })
        self.assertTrue(form.is_valid(), form.errors)
        item = form.save()
        self.assertEqual(item.ketogenic_compatibility, SupplementCatalogItem.KetogenicCompatibility.UNKNOWN)
        self.assertIsNone(item.net_carbs_g_per_serving)
        self.assertEqual(item.serving_description, "هر پیمانه ۳۰ گرم")

    def test_nutrition_guidance_preserves_all_scores_and_free_text(self):
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2025, 4, 18),
            measurement_source="coach",
            recorded_by=self.admin,
            protocol_confirmed=True,
            status=SomatotypeAssessment.Status.COMPLETE,
            height_cm=175,
            weight_kg=75,
            triceps_skinfold_mm=12,
            subscapular_skinfold_mm=15,
            supraspinale_skinfold_mm=14,
            medial_calf_skinfold_mm=10,
            humerus_breadth_cm=6.5,
            femur_breadth_cm=9.5,
            flexed_arm_girth_cm=34,
            calf_girth_cm=37,
            formula_version=FORMULA_VERSION,
        )
        SomatotypeAssessment.objects.filter(pk=assessment.pk).update(
            endomorphy=Decimal("5.2"),
            mesomorphy=Decimal("5.2"),
            ectomorphy=Decimal("2.0"),
        )
        assessment.refresh_from_db()
        guidance = NutritionGuidanceService.build(self.athlete, somatotype=assessment)

        self.assertEqual(guidance["foods"][0]["name"], "تخم‌مرغ آب‌پز")
        self.assertIn("۱۰۰ گرم", guidance["foods"][0]["amount"])
        self.assertEqual(guidance["foods"][0]["protein_g"], 12.6)
        self.assertEqual(guidance["preferences_text"], self.preferences.food_preferences)
        self.assertEqual(guidance["exclusions_text"], self.preferences.dietary_exclusions)
        self.assertEqual(guidance["somatotype"]["scores"], {
            "endomorphy": "5.2",
            "mesomorphy": "5.2",
            "ectomorphy": "2.0",
        })
        self.assertTrue(guidance["somatotype"]["complete"])
        self.assertIn("متعادل", guidance["somatotype"]["note"])
        self.assertFalse(program_somatotype_metadata(self.athlete)["used_for_prescription"])


class SupplementLibraryViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            fullname="library-admin",
            phone="09121110100",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.active = SupplementCatalogItem.objects.create(
            name="مکمل تست فیلتر 9QZ",
            active_ingredient="whey",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self.inactive = SupplementCatalogItem.objects.create(
            name="مکمل غیرفعال",
            active_ingredient="inactive",
            is_active=False,
        )
        self.client.force_login(self.admin)

    def test_library_filters_by_query_and_status(self):
        response = self.client.get(
            reverse("register:admin_supplement_list"),
            {"q": "9QZ", "status": "active"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مکمل تست فیلتر 9QZ")
        self.assertEqual([item.pk for item in response.context["items"]], [self.active.pk])

    def test_library_removes_informed_sport_panel_and_product_filter(self):
        response = self.client.get(reverse("register:admin_supplement_list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Informed Sport")
        self.assertNotContains(response, "product_status")
        self.assertNotContains(response, "admin_supplement_registry_sync")
        self.assertNotContains(response, "محصول‌های برند مرتبط")

    def test_supplement_form_groups_evidence_and_safety_fields(self):
        response = self.client.get(reverse("register:admin_supplement_add"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "شواهد و منابع")
        self.assertContains(response, "ایمنی و کنترل کیفیت محصول")
        self.assertContains(response, "وضعیت نمایش و بازبینی")

    def test_catalog_list_exposes_evidence_and_safety_review_state(self):
        self.active.evidence_summary = "ارزیابی متخصص"
        self.active.evidence_sources = "مرجع بازبینی"
        self.active.save(update_fields=["evidence_summary", "evidence_sources"])
        response = self.client.get(reverse("register:admin_supplement_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مرجع بازبینی")
        self.assertContains(response, "ارزیابی متخصص")

    def test_profile_analysis_shows_combined_scores_and_verbatim_preferences(self):
        athlete = User.objects.create_user(
            fullname="analysis-athlete-89",
            phone="09121110101",
            password="StrongPass123",
            age=25,
            weight_kg=75,
        )
        NutritionPreferenceProfile.objects.create(
            user=athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
            food_preferences="تخم‌مرغ آب‌پز",
            dietary_exclusions="بدون شیر و لبنیات",
        )
        assessment = SomatotypeAssessment.objects.create(
            user=athlete,
            measured_on=date(2025, 4, 18),
            measurement_source="coach",
            recorded_by=self.admin,
            protocol_confirmed=True,
            status=SomatotypeAssessment.Status.COMPLETE,
            height_cm=175,
            weight_kg=75,
            triceps_skinfold_mm=12,
            subscapular_skinfold_mm=15,
            supraspinale_skinfold_mm=14,
            medial_calf_skinfold_mm=10,
            humerus_breadth_cm=6.5,
            femur_breadth_cm=9.5,
            flexed_arm_girth_cm=34,
            calf_girth_cm=37,
            formula_version=FORMULA_VERSION,
        )
        SomatotypeAssessment.objects.filter(pk=assessment.pk).update(
            endomorphy=Decimal("5.2"),
            mesomorphy=Decimal("5.2"),
            ectomorphy=Decimal("2.0"),
        )
        self.client.force_login(athlete)
        response = self.client.get(reverse("register:profile_analysis"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["somatotype_assessment"].endomorphy, Decimal("5.2"))
        self.assertEqual(response.context["somatotype_assessment"].mesomorphy, Decimal("5.2"))
        self.assertEqual(response.context["somatotype_assessment"].ectomorphy, Decimal("2.0"))
        self.assertContains(response, "2025/04/18")
        self.assertContains(response, "تخم‌مرغ آب‌پز")
        self.assertNotContains(response, "بدون شیر و لبنیات")
        self.assertContains(response, "پروتئین")

    def test_automatic_programming_page_renders_supplement_editor(self):
        athlete = User.objects.create_user(
            fullname="automatic-page-athlete",
            phone="09121110102",
            password="StrongPass123",
            age=25,
        )
        response = self.client.get(
            reverse("register:admin_automatic_programming"),
            {"user": athlete.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "automatic-supplement-editor")
        self.assertContains(response, "automatic-program-supplements.js")
        self.assertContains(response, "supplements_json")

    def test_admin_analysis_page_shows_all_scores_and_verbatim_exclusion(self):
        athlete = User.objects.create_user(
            fullname="admin-analysis-athlete",
            phone="09121110103",
            password="StrongPass123",
            age=25,
            weight_kg=75,
        )
        NutritionPreferenceProfile.objects.create(
            user=athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
            food_preferences="تخم‌مرغ آب‌پز",
            dietary_exclusions="بدون شیر و لبنیات",
        )
        assessment = SomatotypeAssessment.objects.create(
            user=athlete,
            measured_on=date(2025, 4, 18),
            measurement_source="coach",
            protocol_confirmed=True,
            status=SomatotypeAssessment.Status.COMPLETE,
            height_cm=175,
            weight_kg=75,
            triceps_skinfold_mm=12,
            subscapular_skinfold_mm=15,
            supraspinale_skinfold_mm=14,
            medial_calf_skinfold_mm=10,
            humerus_breadth_cm=6.5,
            femur_breadth_cm=9.5,
            flexed_arm_girth_cm=34,
            calf_girth_cm=37,
            formula_version=FORMULA_VERSION,
        )
        SomatotypeAssessment.objects.filter(pk=assessment.pk).update(
            endomorphy=Decimal("5.2"),
            mesomorphy=Decimal("5.2"),
            ectomorphy=Decimal("2.0"),
            recorded_by=self.admin,
            status=SomatotypeAssessment.Status.COMPLETE,
        )
        response = self.client.get(
            reverse("register:admin_user_analysis", kwargs={"user_id": athlete.pk}),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "5.2")
        self.assertContains(response, "2.0")
        self.assertContains(response, "2025/04/18")
        self.assertContains(response, "بدون شیر و لبنیات")


class ManualSupplementSelectionTests(TestCase):
    def setUp(self):
        self.athlete = User.objects.create_user(
            fullname="manual-athlete",
            phone="09121110201",
            password="StrongPass123",
            age=25,
            weight_kg=Decimal("75.0"),
        )
        self.admin = User.objects.create_user(
            fullname="manual-admin",
            phone="09121110202",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
        )
        self.reviewed = SupplementCatalogItem.objects.create(
            name="مکمل بازبینی‌شده",
            active_ingredient="creatine",
            ais_group=SupplementCatalogItem.AISGroup.A,
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self.unreviewed = SupplementCatalogItem.objects.create(
            name="مکمل بازبینی‌نشده",
            active_ingredient="unknown",
            ais_group=SupplementCatalogItem.AISGroup.A,
            is_active=True,
            is_reviewed=False,
        )
        self.group_d = SupplementCatalogItem.objects.create(
            name="مکمل گروه D",
            active_ingredient="banned",
            ais_group=SupplementCatalogItem.AISGroup.D,
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self.inactive = SupplementCatalogItem.objects.create(
            name="مکمل غیرفعال",
            active_ingredient="inactive",
            ais_group=SupplementCatalogItem.AISGroup.A,
            is_active=False,
        )

    def test_manual_catalog_includes_active_and_excludes_group_d(self):
        catalog = SupplementRecommendationService.manual_catalog_for_athlete(self.athlete)
        ids = {item["supplement_id"] for item in catalog}
        self.assertIn(self.reviewed.pk, ids)
        self.assertIn(self.unreviewed.pk, ids)
        self.assertNotIn(self.group_d.pk, ids)
        self.assertNotIn(self.inactive.pk, ids)
        unreviewed = next(item for item in catalog if item["supplement_id"] == self.unreviewed.pk)
        self.assertTrue(unreviewed["review_required"])
        self.assertIsNone(unreviewed["rule_id"])
        self.assertTrue(unreviewed["dose_unit_options"])

    def test_ruleless_manual_payload_requires_review_note(self):
        base = {
            "supplement_id": self.unreviewed.pk,
            "dose": "1",
            "dose_unit": "serving",
            "frequency": "روزانه",
            "confirmed": True,
            "source": WorkoutProgramSupplement.Source.MANUAL,
        }
        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [base], athlete=self.athlete, actor=self.admin
            )
        normalized = SupplementRecommendationService.normalize_program_payload(
            [{**base, "review_note": "بازبینی دستی توسط مربی انجام شد."}],
            athlete=self.athlete,
            actor=self.admin,
        )
        self.assertIsNone(normalized[0]["rule"])
        self.assertEqual(normalized[0]["dose"], Decimal("1"))
        self.assertTrue(normalized[0]["rule_snapshot"].startswith("manual"))

    def test_ruleless_payload_rejects_group_d(self):
        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [{
                    "supplement_id": self.group_d.pk,
                    "dose": "1",
                    "dose_unit": "serving",
                    "frequency": "روزانه",
                    "confirmed": True,
                    "review_note": "بررسی شد.",
                }],
                athlete=self.athlete,
                actor=self.admin,
            )

    def test_ruleless_payload_rejects_inactive_supplement(self):
        with self.assertRaises(ValidationError):
            SupplementRecommendationService.normalize_program_payload(
                [{
                    "supplement_id": self.inactive.pk,
                    "dose": "1",
                    "dose_unit": "serving",
                    "frequency": "روزانه",
                    "confirmed": True,
                    "review_note": "بررسی شد.",
                }],
                athlete=self.athlete,
                actor=self.admin,
            )


class NutritionPlanSupplementTests(TestCase):
    def setUp(self):
        self.athlete = User.objects.create_user(
            fullname="nutrition-supplement-athlete",
            phone="09121110301",
            password="StrongPass123",
            age=25,
            weight_kg=Decimal("75.0"),
        )
        self.admin = User.objects.create_user(
            fullname="nutrition-supplement-admin",
            phone="09121110302",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
        )
        self.item = SupplementCatalogItem.objects.create(
            name="کراتین تغذیه",
            active_ingredient="creatine monohydrate",
            ais_group=SupplementCatalogItem.AISGroup.A,
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )

    def _save(self):
        return NutritionPlanService.save_plan(
            user=self.athlete,
            actor=self.admin,
            data={
                "title": "برنامه تغذیه مکمل",
                "items": [{
                    "name": "سینه مرغ",
                    "meal": "lunch",
                    "calories_kcal": 250,
                    "protein_g": 46,
                    "carbs_g": 0,
                    "fat_g": 5,
                }],
                "supplements": [{
                    "supplement_id": self.item.pk,
                    "dose": "5",
                    "dose_unit": "g",
                    "frequency": "روزانه",
                    "timing": "بعد از تمرین",
                    "confirmed": True,
                    "source": WorkoutProgramSupplement.Source.MANUAL,
                }],
                "days_count": 1,
            },
        )

    def test_plan_saves_supplements_without_changing_food_macros(self):
        plan = self._save()
        self.assertEqual(plan.supplement_items.count(), 1)
        saved = plan.supplement_items.get()
        self.assertEqual(saved.name_snapshot, self.item.name)
        self.assertEqual(saved.dose, Decimal("5.000"))
        self.assertEqual(plan.total_calories_kcal, Decimal("250.0"))
        self.assertEqual(plan.total_protein_g, Decimal("46.0"))

    def test_published_plan_exposes_supplements_in_guidance(self):
        plan = self._save()
        NutritionPlanService.publish(plan=plan, actor=self.admin)
        guidance = NutritionGuidanceService.build(self.athlete)
        self.assertIsNotNone(guidance["manual_plan"])
        supplements = guidance["manual_plan"]["supplements"]
        self.assertEqual(len(supplements), 1)
        self.assertEqual(supplements[0]["name"], self.item.name)
        self.assertEqual(supplements[0]["dose"], "5.000")
        self.assertEqual(supplements[0]["dose_unit_label"], "گرم")

    def test_profile_analysis_page_lists_published_plan_supplements(self):
        plan = self._save()
        NutritionPlanService.publish(plan=plan, actor=self.admin)
        self.client.force_login(self.athlete)
        response = self.client.get(reverse("register:profile_analysis"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.item.name)
        self.assertContains(response, "مکمل‌های تجویز‌شده در این برنامه")
