from django.db import migrations


RULES = [
    {
        "somatotype": "ectomorphy",
        "rule_version": "1",
        "goal": "",
        "method": "",
        "experience_band": "any",
        "sets_min": 3,
        "sets_max": 4,
        "reps_min": 6,
        "reps_max": 10,
        "rest_seconds_min": 120,
        "rest_seconds_max": 180,
        "target_rpe": None,
        "target_rir": None,
        "session_duration_max_minutes": 60,
        "deload_cycle_weeks": 8,
        "allow_advanced_methods": True,
        "recommended_sessions_min": 2,
        "recommended_sessions_max": 3,
        "recommended_cardio_sessions": 2,
        "compound_ratio": 80,
        "selection_reason": "اکتومورف: حجم پایین، شدت بالا، استراحت کامل و تمرکز بر حرکات ترکیبی سنگین.",
        "review_warning": "برای اکتومورف تازه‌کار تکنیک‌های شدت پیشرفته را اضافه نکنید.",
    },
    {
        "somatotype": "ectomorphy",
        "rule_version": "1",
        "goal": "",
        "method": "",
        "experience_band": "beginner",
        "sets_min": 3,
        "sets_max": 4,
        "reps_min": 6,
        "reps_max": 10,
        "rest_seconds_min": 120,
        "rest_seconds_max": 180,
        "target_rpe": None,
        "target_rir": None,
        "session_duration_max_minutes": 60,
        "deload_cycle_weeks": 8,
        "allow_advanced_methods": False,
        "recommended_sessions_min": 2,
        "recommended_sessions_max": 3,
        "recommended_cardio_sessions": 2,
        "compound_ratio": 80,
        "selection_reason": "اکتومورف مبتدی: پرهیز از دراپ‌ست و سوپرست تا تثبیت قدرت پایه.",
        "review_warning": "در آغاز کار، تکنیک‌های شدت پیشرفته ریکاوری اکتومورف را مختل می‌کنند.",
    },
    {
        "somatotype": "mesomorphy",
        "rule_version": "1",
        "goal": "",
        "method": "",
        "experience_band": "any",
        "sets_min": 3,
        "sets_max": 4,
        "reps_min": 5,
        "reps_max": 15,
        "rest_seconds_min": 60,
        "rest_seconds_max": 90,
        "target_rpe": None,
        "target_rir": None,
        "session_duration_max_minutes": 75,
        "deload_cycle_weeks": 4,
        "allow_advanced_methods": True,
        "recommended_sessions_min": 4,
        "recommended_sessions_max": 5,
        "recommended_cardio_sessions": 3,
        "compound_ratio": 70,
        "selection_reason": "مزومورف: ترکیب ترکیبی/ایزوله ۷۰/۳۰، حجم متوسط تا بالا و استراحت ۶۰–۹۰ ثانیه.",
        "review_warning": "",
    },
    {
        "somatotype": "endomorphy",
        "rule_version": "1",
        "goal": "",
        "method": "",
        "experience_band": "any",
        "sets_min": 3,
        "sets_max": 4,
        "reps_min": 12,
        "reps_max": 20,
        "rest_seconds_min": 30,
        "rest_seconds_max": 60,
        "target_rpe": None,
        "target_rir": None,
        "session_duration_max_minutes": 75,
        "deload_cycle_weeks": 4,
        "allow_advanced_methods": True,
        "recommended_sessions_min": 5,
        "recommended_sessions_max": 6,
        "recommended_cardio_sessions": 3,
        "compound_ratio": 80,
        "selection_reason": "اندومورف: تراکم تمرین بالا، استراحت کوتاه، تکرار بالاتر و کاردیو HIIT به‌عنوان مکمل.",
        "review_warning": "",
    },
]


def seed_rules(apps, schema_editor):
    SomatotypeTrainingRule = apps.get_model("account", "SomatotypeTrainingRule")
    for rule in RULES:
        SomatotypeTrainingRule.objects.update_or_create(
            somatotype=rule["somatotype"],
            goal=rule["goal"],
            method=rule["method"],
            experience_band=rule["experience_band"],
            rule_version=rule["rule_version"],
            defaults=rule,
        )


def unseed_rules(apps, schema_editor):
    SomatotypeTrainingRule = apps.get_model("account", "SomatotypeTrainingRule")
    for rule in RULES:
        SomatotypeTrainingRule.objects.filter(
            somatotype=rule["somatotype"],
            goal=rule["goal"],
            method=rule["method"],
            experience_band=rule["experience_band"],
            rule_version=rule["rule_version"],
        ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0132_somatotypetrainingrule"),
    ]

    operations = [
        migrations.RunPython(seed_rules, unseed_rules),
    ]
