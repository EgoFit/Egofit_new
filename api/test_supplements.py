from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from django.urls import reverse

from account.models import (
    Exercise,
    ExerciseDifficultyLevel,
    ExerciseBodyPart,
    ExerciseEquipmentType,
    ExerciseGoal,
    ExerciseJointType,
    ExerciseMovementType,
    ExercisePowerType,
    ExerciseRepetitionType,
    ExerciseRestType,
    ExerciseSetType,
    ExerciseTrainingMethod,
    Muscle,
    NutritionPreferenceProfile,
    SomatotypeAssessment,
    SupplementCatalogItem,
    SupplementRecommendationRule,
    User,
    WorkoutProgram,
    WorkoutProgramSupplement,
)
from account.services.somatotype_service import FORMULA_VERSION
from account.services.supplement_service import SupplementRecommendationService
from api.auth import issue_token_pair
from api.tests_shared import ApiTestCase


SAFETY_TEXT = {
    "safety_notes": "در دوز پیشنهادی برای بزرگسالان سالم ایمن است.",
    "contraindications": "ندارد؛ در بیماری کلیه با پزشک بررسی شود.",
    "drug_interactions": "ندارد؛ مصرف هم‌زمان با داروهای خاص نیازمند بررسی است.",
    "product_verification": "فقط محصول دارای برچسب و آزمون مستقل پذیرفته شود.",
}


class SupplementManagementApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            fullname="supplement-api-admin",
            phone="09122220001",
            password="StrongPass123",
            is_admin=True,
            is_superuser=True,
        )
        self.coach = User.objects.create_user(
            fullname="supplement-api-coach",
            phone="09122220002",
            password="StrongPass123",
            is_coach=True,
            can_use_automatic_programming=True,
        )
        self.athlete = User.objects.create_user(
            fullname="supplement-api-athlete",
            phone="09122220003",
            password="StrongPass123",
            age=25,
            weight_kg=Decimal("75.0"),
            height_cm=Decimal("175.0"),
            coach=self.coach,
        )
        self.admin_headers = self._headers(self.admin)
        self.coach_headers = self._headers(self.coach)
        self.athlete_headers = self._headers(self.athlete)

    @staticmethod
    def _headers(user):
        tokens = issue_token_pair(user=user, name="supplement-api-tests")
        return {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}

    def _catalog_payload(self, **overrides):
        payload = {
            "name": "کراتین مونوهیدرات",
            "active_ingredient": "creatine monohydrate",
            "category": "performance",
            "use_family": "performance",
            "ais_group": "a",
            "form": "powder",
            "dietary_compatibility": "omnivore",
            "evidence_level": "high",
            "evidence_summary": "شواهد متاآنالیز برای قدرت و توده عضلانی.",
            "evidence_sources": "ISSN position stand",
            "is_active": True,
            "is_reviewed": True,
            **SAFETY_TEXT,
        }
        payload.update(overrides)
        return payload

    def _create_rule(self, item, *, goal="performance", active=True):
        if item.ais_group == SupplementCatalogItem.AISGroup.UNCLASSIFIED:
            item.ais_group = SupplementCatalogItem.AISGroup.A
            item.use_family = SupplementCatalogItem.UseFamily.PERFORMANCE
            item.save(update_fields=["ais_group", "use_family"])
        return SupplementRecommendationRule.objects.create(
            supplement=item,
            goal=goal,
            dose_min=Decimal("3"),
            dose_max=Decimal("5"),
            suggested_dose=Decimal("5"),
            dose_unit=SupplementRecommendationRule.DoseUnit.G,
            frequency="روزانه",
            timing="بعد از تمرین",
            rationale="هدف عملکرد ورزشی و شواهد کافی.",
            age_min=18,
            is_auto_suggested=True,
            is_active=active,
        )

    def _seed_training_catalog(self):
        """Create the smallest exercise catalog the generator needs."""
        difficulty = ExerciseDifficultyLevel.objects.create(name="سطح تست مکمل")
        muscle = Muscle.objects.create(name="عضله تست مکمل", name_en="supplement test muscle")
        body_root = ExerciseBodyPart.objects.create(name="بخش تست مکمل", name_en="supplement test chest")
        body_leaf = ExerciseBodyPart.objects.create(
            name="زیربخش تست مکمل",
            name_en="supplement test chest leaf",
            parent=body_root,
        )
        pattern = ExerciseMovementType.objects.create(name="الگوی تست مکمل", name_en="supplement test pull")
        equipment = ExerciseEquipmentType.objects.create(name="تجهیز تست مکمل", name_en="Bodyweight")
        joint = ExerciseJointType.objects.create(name="مفصل تست مکمل", name_en="supplement test joint")
        power = ExercisePowerType.objects.create(name="قدرت تست مکمل", name_en="supplement test strength")
        for goal in ("", "performance"):
            ExerciseSetType.objects.create(
                set_count="3", goal=goal, method=ExerciseTrainingMethod.NORMAL
            )
            ExerciseRepetitionType.objects.create(
                reps="8-12", goal=goal, method=ExerciseTrainingMethod.NORMAL
            )
            ExerciseRestType.objects.create(
                rest_time="60", goal=goal, method=ExerciseTrainingMethod.NORMAL
            )
        Exercise.objects.create(
            name="حرکت تست مکمل",
            primary_muscle=muscle,
            body_part=body_leaf,
            movement_type=pattern,
            joint_type=joint,
            power_type=power,
            difficulty_level=difficulty,
            importance_factor=3,
            equipment_type=equipment,
        )
        return difficulty, pattern

    @staticmethod
    def _targets_payload(pattern):
        return [{
            "body_parts": [],
            "patterns": [{
                "movement_pattern": pattern.pk,
                "count": 1,
                "mode": "manual",
            }],
            "agonist_pairs": [],
            "omitted_agonist_pairs": [],
        }]

    def test_admin_crud_and_role_permissions(self):
        created = self.post_json(
            "api:admin_supplements",
            self._catalog_payload(
                ketogenic_compatibility="compatible",
                serving_description="هر وعده ۳۰ گرم",
                net_carbs_g_per_serving="1.25",
            ),
            **self.admin_headers,
        )
        self.assertEqual(created.status_code, 201, created.content)
        item = created.json()["data"]["item"]
        self.assertTrue(item["is_reviewed"])
        self.assertEqual(item["contraindications"], SAFETY_TEXT["contraindications"])
        self.assertEqual(item["ketogenic_compatibility"], "compatible")
        self.assertEqual(item["serving_description"], "هر وعده ۳۰ گرم")
        self.assertEqual(Decimal(item["net_carbs_g_per_serving"]), Decimal("1.25"))

        detail_url = reverse("api:admin_supplement_detail", kwargs={"supplement_id": item["id"]})
        updated = self.client.patch(
            detail_url,
            data=json.dumps({"safety_notes": "هشدار ویرایش‌شده"}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(updated.json()["data"]["item"]["safety_notes"], "هشدار ویرایش‌شده")

        denied = self.client.get(reverse("api:admin_supplements"), **self.coach_headers)
        self.assertEqual(denied.status_code, 403)

        deleted = self.client.delete(detail_url, **self.admin_headers)
        self.assertEqual(deleted.status_code, 200, deleted.content)
        self.assertTrue(deleted.json()["data"]["deactivated"])
        self.assertFalse(SupplementCatalogItem.objects.get(pk=item["id"]).is_active)

    def test_coach_catalog_only_exposes_active_reviewed_items(self):
        active = SupplementCatalogItem.objects.create(
            name="وی پروتئین",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد کافی",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self._create_rule(active)
        inactive = SupplementCatalogItem.objects.create(
            name="مکمل غیرفعال",
            is_active=False,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self._create_rule(inactive)
        unreviewed = SupplementCatalogItem.objects.create(
            name="مکمل بازبینی‌نشده",
            is_active=True,
            is_reviewed=False,
            **SAFETY_TEXT,
        )
        self._create_rule(unreviewed)

        response = self.client.get(reverse("api:coach_supplements"), **self.coach_headers)
        self.assertEqual(response.status_code, 200, response.content)
        names = {row["supplement"]["name"] for row in response.json()["data"]["items"]}
        self.assertEqual(names, {"وی پروتئین"})

        athlete_denied = self.client.get(reverse("api:coach_supplements"), **self.athlete_headers)
        self.assertEqual(athlete_denied.status_code, 403)

    def test_program_patch_preserves_missing_items_and_empty_list_clears(self):
        item = SupplementCatalogItem.objects.create(
            name="کراتین",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        rule = self._create_rule(item)
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            title="برنامه API",
            prescribed_by=self.admin,
        )
        SupplementRecommendationService.save_program_supplements(
            program=program,
            payload=[{
                "rule_id": rule.pk,
                "dose": "5",
                "dose_unit": "g",
                "confirmed": True,
                "source": WorkoutProgramSupplement.Source.MANUAL,
            }],
            athlete=self.athlete,
            actor=self.admin,
        )
        url = reverse(
            "api:admin_user_program_detail",
            kwargs={"user_id": self.athlete.pk, "program_id": program.pk},
        )

        preserved = self.client.patch(
            url,
            data=json.dumps({"notes": "ignored"}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(preserved.status_code, 400)
        self.assertEqual(program.supplement_items.count(), 1)

        preserved = self.client.patch(
            url,
            data=json.dumps({}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(preserved.status_code, 200, preserved.content)
        self.assertEqual(len(preserved.json()["data"]["program"]["supplements"]), 1)

        cleared = self.client.patch(
            url,
            data=json.dumps({"supplements": []}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertEqual(cleared.json()["data"]["program"]["supplements"], [])

    def test_program_patch_rejects_out_of_range_dose_and_inactive_item(self):
        item = SupplementCatalogItem.objects.create(
            name="بتاآلانین",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.MODERATE,
            evidence_summary="شواهد",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        rule = self._create_rule(item)
        program = WorkoutProgram.objects.create(
            user=self.athlete,
            title="برنامه دوز",
            prescribed_by=self.admin,
        )
        url = reverse(
            "api:admin_user_program_detail",
            kwargs={"user_id": self.athlete.pk, "program_id": program.pk},
        )
        bad_dose = self.client.patch(
            url,
            data=json.dumps({"supplements": [{
                "rule_id": rule.pk,
                "dose": "99",
                "dose_unit": "g",
                "confirmed": True,
            }]}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(bad_dose.status_code, 400)
        self.assertEqual(program.supplement_items.count(), 0)

        item.is_active = False
        item.save(update_fields=["is_active"])
        inactive = self.client.patch(
            url,
            data=json.dumps({"supplements": [{
                "rule_id": rule.pk,
                "dose": "5",
                "dose_unit": "g",
                "confirmed": True,
            }]}),
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(inactive.status_code, 400)

    def test_program_snapshot_is_not_changed_by_catalog_edit(self):
        item = SupplementCatalogItem.objects.create(
            name="نام اولیه",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        rule = self._create_rule(item)
        program = WorkoutProgram.objects.create(user=self.athlete, title="نسخه ثابت", prescribed_by=self.admin)
        SupplementRecommendationService.save_program_supplements(
            program=program,
            payload=[{
                "rule_id": rule.pk,
                "dose": "5",
                "dose_unit": "g",
                "confirmed": True,
            }],
            athlete=self.athlete,
            actor=self.admin,
        )
        item.name = "نام جدید"
        item.is_active = False
        item.save(update_fields=["name", "is_active"])

        response = self.client.get(
            reverse(
                "api:admin_user_program_detail",
                kwargs={"user_id": self.athlete.pk, "program_id": program.pk},
            ),
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        supplement = response.json()["data"]["program"]["supplements"][0]
        self.assertEqual(supplement["name"], "نام اولیه")
        self.assertIn("rule:", supplement["rule_snapshot"])

    def test_analysis_api_returns_nutrition_guidance_and_all_scores(self):
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
            food_preferences="تخم‌مرغ آب‌پز",
            dietary_exclusions="بدون شیر و لبنیات",
        )
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2025, 4, 18),
            measurement_source="coach",
            recorded_by=self.admin,
            protocol_confirmed=True,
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

        response = self.client.get(reverse("api:analysis_me"), **self.athlete_headers)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["somatotype_assessments"][0]["scores"], {
            "endomorphy": "5.2",
            "mesomorphy": "5.2",
            "ectomorphy": "2.0",
        })
        guidance = data["nutrition_guidance"]
        self.assertEqual(guidance["foods"][0]["name"], "تخم‌مرغ آب‌پز")
        self.assertEqual(guidance["exclusions_text"], "بدون شیر و لبنیات")
        self.assertTrue(guidance["somatotype"]["complete"])
        self.assertIn("متعادل", guidance["somatotype"]["note"])

    def test_automatic_preview_returns_reviewable_supplement_and_somatotype_metadata(self):
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
            food_preferences="تخم‌مرغ آب‌پز",
            dietary_exclusions="بدون شیر",
        )
        item = SupplementCatalogItem.objects.create(
            name="کراتین پیش‌نمایش",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        self._create_rule(item)
        assessment = SomatotypeAssessment.objects.create(
            user=self.athlete,
            measured_on=date(2025, 4, 18),
            measurement_source="coach",
            protocol_confirmed=True,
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
        difficulty, pattern = self._seed_training_catalog()
        goal, _ = ExerciseGoal.objects.get_or_create(
            name="عملکرد ورزشی",
            defaults={"name_en": "performance"},
        )
        response = self.post_json(
            "api:admin_automatic_program",
            {
                "action": "preview",
                "user": self.athlete.pk,
                "difficulty": difficulty.pk,
                "sessions_per_week": 3,
                "movements_per_session": 5,
                "goal": goal.name_en,
                "program_type": "normal",
                "muscle_counts_json": {},
                "session_muscle_targets_json": self._targets_payload(pattern),
            },
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        preview = response.json()["data"]["preview"]
        self.assertEqual(preview["supplement_suggestions"][0]["name"], "کراتین پیش‌نمایش")
        self.assertFalse(preview["supplement_suggestions"][0]["confirmed"])
        self.assertEqual(preview["supplement_suggestions"][0]["dose"], "5.000")
        self.assertTrue(preview["supplement_suggestions"][0]["rationale"])
        self.assertIn("پرهیز", preview["supplement_warnings"][0])
        self.assertEqual(preview["metadata"]["somatotype"]["scores"], {
            "endomorphy": "5.2",
            "mesomorphy": "5.2",
            "ectomorphy": "2.0",
        })
        self.assertFalse(preview["metadata"]["somatotype"]["used_for_prescription"])

    def test_automatic_save_persists_only_confirmed_supplements(self):
        NutritionPreferenceProfile.objects.create(
            user=self.athlete,
            goal=NutritionPreferenceProfile.Goal.PERFORMANCE,
            dietary_pattern=NutritionPreferenceProfile.Pattern.OMNIVORE,
        )
        item = SupplementCatalogItem.objects.create(
            name="کراتین ذخیره خودکار",
            dietary_compatibility=SupplementCatalogItem.DietaryCompatibility.OMNIVORE,
            evidence_level=SupplementCatalogItem.EvidenceLevel.HIGH,
            evidence_summary="شواهد",
            evidence_sources="ISSN",
            is_active=True,
            is_reviewed=True,
            **SAFETY_TEXT,
        )
        rule = self._create_rule(item)
        difficulty, pattern = self._seed_training_catalog()
        goal, _ = ExerciseGoal.objects.get_or_create(
            name="عملکرد ورزشی",
            defaults={"name_en": "performance"},
        )
        base_payload = {
            "action": "save",
            "user": self.athlete.pk,
            "difficulty": difficulty.pk,
            "sessions_per_week": 1,
            "movements_per_session": 5,
            "goal": goal.name_en,
            "program_type": "normal",
            "muscle_counts_json": {},
            "session_muscle_targets_json": self._targets_payload(pattern),
        }
        unconfirmed = self.post_json(
            "api:admin_automatic_program",
            {
                **base_payload,
                "supplements": [{
                    "rule_id": rule.pk,
                    "dose": "5",
                    "dose_unit": "g",
                    "source": "auto",
                    "confirmed": False,
                }],
            },
            **self.admin_headers,
        )
        self.assertEqual(unconfirmed.status_code, 400, unconfirmed.content)
        self.assertEqual(WorkoutProgramSupplement.objects.count(), 0)

        saved = self.post_json(
            "api:admin_automatic_program",
            {
                **base_payload,
                "supplements": [{
                    "rule_id": rule.pk,
                    "dose": "4",
                    "dose_unit": "g",
                    "source": "auto",
                    "confirmed": True,
                }],
            },
            **self.admin_headers,
        )
        self.assertEqual(saved.status_code, 201, saved.content)
        supplements = saved.json()["data"]["program"]["supplements"]
        self.assertEqual(len(supplements), 1)
        self.assertEqual(supplements[0]["dose"], "4.000")
        self.assertEqual(supplements[0]["name"], "کراتین ذخیره خودکار")
        self.assertEqual(supplements[0]["source"], "auto")
        self.assertTrue(supplements[0]["human_reviewed"])
