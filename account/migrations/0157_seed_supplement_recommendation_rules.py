"""Seed evidence-based recommendation rules for AIS group A and B supplements.

Every catalogue item in group A (strong evidence) and group B (emerging
evidence) gets one or more ``SupplementRecommendationRule`` rows whose dose
ranges follow published position stands and reviews. Group A rules are marked
auto-suggestable; group B rules stay manual (``is_auto_suggested=False`` and
``requires_human_review=True``) because the model forbids auto-suggestion for
non-A items and their evidence is still emerging.

The migration is idempotent: ``get_or_create`` keyed on (supplement, goal)
never duplicates rows and never overwrites an existing rule.
"""

from decimal import Decimal
from importlib import import_module

from django.db import migrations


enrich = import_module("account.migrations.0155_enrich_supplement_evidence")


# Dose templates per ingredient group. Ranges and rationales follow the
# evidence stored on each item (ISSN position stands, ACSM, NIH ODS, etc.).
DOSE_PROFILES = {
    "creatine": {
        "goals": ("any", "strength", "hypertrophy", "performance"),
        "dose_min": "3",
        "dose_max": "5",
        "suggested_dose": "5",
        "dose_unit": "g",
        "frequency": "روزانه؛ شامل روزهای استراحت",
        "timing": "هر زمان از روز، همراه با وعده غذایی یا مایع",
        "rationale": (
            "دوز نگهداری ۳ تا ۵ گرم در روز طبق بیانیهٔ ISSN 2017 (Kreider et al.) "
            "ذخایر کراتین را حفظ می‌کند؛ بارگیری (۰٫۳ گرم/کیلوگرم به مدت ۵ تا ۷ روز) "
            "اختیاری است و فقط اشباع را سریع‌تر می‌کند."
        ),
        "duration": "مصرف مداوم؛ بازبینی هر ۶ ماه",
        "monitoring_notes": "عملکرد ورزشی، وزن بدن و در افراد پرخطر عملکرد کلیه.",
    },
    "creatine_beta_alanine": {
        "goals": ("any", "performance", "strength"),
        "dose_min": "3.2",
        "dose_max": "10",
        "suggested_dose": "5",
        "dose_unit": "g",
        "frequency": "روزانه در ۲ تا ۴ دوز منقسم",
        "timing": "همراه غذا برای کاهش پارستزی",
        "rationale": (
            "ترکیب کراتین (۳ تا ۵ گرم) و بتا آلانین (۳٫۲ تا ۶٫۴ گرم) طبق بیانیه‌های "
            "ISSN 2017 و ISSN 2015؛ مجموع دوز روزانه در بازهٔ ذکرشده تنظیم شود."
        ),
        "duration": "حداقل ۴ هفته برای اثر بتا آلانین",
        "monitoring_notes": "پارستزی خفیف بتا آلانین و پاسخ عملکردی.",
    },
    "beta_alanine": {
        "goals": ("any", "endurance", "performance"),
        "dose_min": "3.2",
        "dose_max": "6.4",
        "suggested_dose": "4.8",
        "dose_unit": "g",
        "frequency": "روزانه در ۲ تا ۴ دوز منقسم",
        "timing": "همراه غذا",
        "rationale": (
            "بیانیهٔ ISSN 2015 (Trexler et al.) دوز ۴ تا ۶ گرم در روز به مدت حداقل "
            "۲ تا ۴ هفته را برای افزایش کارنوزین عضلانی و ظرفیت بافری توصیه می‌کند."
        ),
        "duration": "حداقل ۴ هفته",
        "monitoring_notes": "پارستزی؛ در صورت آزاردهنده بودن دوزها کوچک‌تر شود.",
    },
    "whey_protein": {
        "goals": ("any", "hypertrophy", "body_composition", "recovery"),
        "dose_min": "20",
        "dose_max": "40",
        "suggested_dose": "30",
        "dose_unit": "g",
        "frequency": "۱ تا ۲ وعده در روز",
        "timing": "پس از تمرین یا بین وعده‌ها",
        "rationale": (
            "بیانیهٔ ISSN 2017 (Jäger et al.) دریافت ۱٫۴ تا ۲٫۰ گرم پروتئین به ازای "
            "هر کیلوگرم وزن بدن در روز و ۲۰ تا ۴۰ گرم پروتئین باکیفیت در هر وعده را "
            "برای حمایت از تودهٔ عضلانی توصیه می‌کند."
        ),
        "duration": "مصرف مداوم بر اساس هدف پروتئین روزانه",
        "monitoring_notes": "کل پروتئین روزانه، تحمل گوارشی و وزن بدن.",
    },
    "mass_gainer": {
        "goals": ("any", "hypertrophy", "body_composition"),
        "dose_min": "1",
        "dose_max": "2",
        "suggested_dose": "1",
        "dose_unit": "serving",
        "frequency": "۱ تا ۲ وعده در روز",
        "timing": "بین وعده‌ها یا پس از تمرین",
        "rationale": (
            "گینرها ابزار تأمین کالری و پروتئین اضافی برای مازاد انرژی هستند؛ مقدار "
            "وعده بر اساس برچسب و نیاز کالری روزانه تنظیم شود (ISSN protein 2017)."
        ),
        "duration": "تا رسیدن به هدف وزن؛ بازبینی ماهانه",
        "monitoring_notes": "وزن، ترکیب بدنی و دریافت کالری کل.",
    },
    "protein_carb_blend": {
        "goals": ("any", "recovery", "endurance"),
        "dose_min": "1",
        "dose_max": "2",
        "suggested_dose": "1",
        "dose_unit": "serving",
        "frequency": "۱ تا ۲ وعده در روز",
        "timing": "پس از تمرین یا حین فعالیت طولانی",
        "rationale": (
            "ترکیب پروتئین و کربوهیدرات برای تأمین هم‌زمان انرژی و اسیدهای آمینه پس از "
            "تمرین؛ مقدار بر اساس برچسب و نیاز روزانه تنظیم شود."
        ),
        "duration": "بر اساس دورهٔ تمرینی",
        "monitoring_notes": "تحمل گوارشی، وزن و دریافت کالری.",
    },
    "carbohydrate": {
        "goals": ("any", "endurance", "performance"),
        "dose_min": "30",
        "dose_max": "60",
        "suggested_dose": "60",
        "dose_unit": "g",
        "frequency": "بر اساس مدت و شدت تمرین",
        "timing": "حین یا پس از تمرین",
        "rationale": (
            "راهنمای تغذیهٔ ورزشی (ACSM/ISSN) برای فعالیت‌های استقامتی طولانی، دریافت "
            "۳۰ تا ۶۰ گرم کربوهیدرات در ساعت را توصیه می‌کند."
        ),
        "duration": "بر اساس مدت رویداد",
        "monitoring_notes": "تحمل گوارشی و قند خون در افراد حساس.",
    },
    "preworkout": {
        "goals": ("any", "performance"),
        "dose_min": "1",
        "dose_max": "1",
        "suggested_dose": "1",
        "dose_unit": "serving",
        "frequency": "۱ وعده، حداکثر یک بار در روز",
        "timing": "۳۰ تا ۶۰ دقیقه پیش از تمرین",
        "rationale": (
            "اثر اصلی پیش‌تمرین‌ها از کافئین (۳ تا ۶ میلی‌گرم/کیلوگرم) می‌آید؛ چون "
            "ترکیبات اختصاصی برچسب نامشخص است، مقدار بر اساس برچسب و محتوای کافئین "
            "بررسی شود (ISSN caffeine 2021)."
        ),
        "duration": "مصرف موردی؛ پرهیز از مصرف دیرهنگام",
        "monitoring_notes": "ضربان قلب، فشار خون، اضطراب و کیفیت خواب.",
    },
    "citrulline_nitrate": {
        "goals": ("any", "performance"),
        "dose_min": "6",
        "dose_max": "8",
        "suggested_dose": "8",
        "dose_unit": "g",
        "frequency": "۱ بار در روز",
        "timing": "۶۰ دقیقه پیش از تمرین",
        "rationale": (
            "مرور Gough et al. 2021 دوز ۶ تا ۸ گرم سیترولین مالات را برای بهبود "
            "جریان خون و عملکرد تمرینی مطرح می‌کند؛ شواهد در حال رشد است."
        ),
        "duration": "مصرف موردی یا دوره‌ای",
        "monitoring_notes": "فشار خون و تحمل گوارشی.",
    },
    "carnitine": {
        "goals": ("any", "endurance"),
        "dose_min": "1",
        "dose_max": "3",
        "suggested_dose": "2",
        "dose_unit": "g",
        "frequency": "روزانه",
        "timing": "همراه با وعدهٔ کربوهیدرات‌دار",
        "rationale": (
            "مرور Mielgo-Ayuso et al. 2021 دوز ۱ تا ۳ گرم کارنیتین در روز را بررسی "
            "کرده است؛ شواهد عملکردی محدود و وابسته به زمینه است."
        ),
        "duration": "دوره‌ای؛ بازبینی هر ۸ تا ۱۲ هفته",
        "monitoring_notes": "تحمل گوارشی و پاسخ عملکردی.",
    },
    "zinc": {
        "goals": ("any",),
        "dose_min": "10",
        "dose_max": "25",
        "suggested_dose": "15",
        "dose_unit": "mg",
        "frequency": "روزانه",
        "timing": "همراه غذا",
        "rationale": (
            "برگهٔ NIH ODS برای روی، دریافت روزانهٔ ۱۰ تا ۲۵ میلی‌گرم را در محدودهٔ "
            "ایمن می‌داند؛ سقف تحمل ۴۰ میلی‌گرم در روز است."
        ),
        "duration": "دوره‌ای؛ پرهیز از مصرف طولانی دوز بالا",
        "monitoring_notes": "مس دریافتی، تهوع و تداخل با آنتی‌بیوتیک‌ها.",
    },
    "multivitamin": {
        "goals": ("any",),
        "dose_min": "1",
        "dose_max": "1",
        "suggested_dose": "1",
        "dose_unit": "serving",
        "frequency": "روزانه",
        "timing": "همراه وعده غذایی",
        "rationale": (
            "مولتی‌ویتامین برای پوشش کمبودهای ریز‌مغذی؛ دوز یک وعدهٔ روزانه مطابق برچسب "
            "و بدون تکرار سایر مکمل‌های مشابه."
        ),
        "duration": "مصرف مداوم با بازبینی سالانه",
        "monitoring_notes": "هم‌پوشانی ویتامین‌ها/مواد معدنی با سایر مکمل‌ها.",
    },
    "collagen": {
        "goals": ("any", "recovery"),
        "dose_min": "10",
        "dose_max": "15",
        "suggested_dose": "15",
        "dose_unit": "g",
        "frequency": "روزانه",
        "timing": "۳۰ تا ۶۰ دقیقه پیش از تمرین یا همراه ویتامین C",
        "rationale": (
            "مطالعات پپتید کلاژن دوز ۱۰ تا ۱۵ گرم در روز را برای سلامت مفصل و تاندون "
            "بررسی کرده‌اند؛ شواهد محدود و در حال رشد است."
        ),
        "duration": "حداقل ۱۲ هفته برای ارزیابی اثر",
        "monitoring_notes": "درد مفصل و تحمل گوارشی.",
    },
    "ashwagandha": {
        "goals": ("any",),
        "dose_min": "300",
        "dose_max": "600",
        "suggested_dose": "600",
        "dose_unit": "mg",
        "frequency": "روزانه",
        "timing": "همراه غذا، ترجیحاً عصر",
        "rationale": (
            "کارآزمایی‌ها و برگهٔ NIH ODS دوز ۳۰۰ تا ۶۰۰ میلی‌گرم عصارهٔ استاندارد "
            "آشواگاندا را برای استرس و خواب بررسی کرده‌اند؛ شواهد در حال بررسی است."
        ),
        "duration": "دوره‌ای؛ بازبینی هر ۸ تا ۱۲ هفته",
        "monitoring_notes": "عملکرد کبد، تیروئید و تحمل گوارشی.",
    },
}


def seed_rules(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    Rule = apps.get_model("account", "SupplementRecommendationRule")
    database = schema_editor.connection.alias

    items = Supplement.objects.using(database).filter(ais_group__in=["a", "b"])
    for item in items.iterator():
        group = enrich._classify(item.name, "")
        profile = DOSE_PROFILES.get(group)
        if not profile:
            continue

        is_group_a = item.ais_group == "a"
        for goal in profile["goals"]:
            Rule.objects.using(database).get_or_create(
                supplement=item,
                goal=goal,
                defaults={
                    "dose_min": Decimal(profile["dose_min"]),
                    "dose_max": Decimal(profile["dose_max"]),
                    "suggested_dose": Decimal(profile["suggested_dose"]),
                    "dose_unit": profile["dose_unit"],
                    "frequency": profile["frequency"],
                    "timing": profile["timing"],
                    "rationale": profile["rationale"],
                    "duration": profile["duration"],
                    "monitoring_notes": profile["monitoring_notes"],
                    "age_min": 18,
                    "age_max": None,
                    "requires_human_review": not is_group_a,
                    "is_auto_suggested": is_group_a,
                    "is_active": True,
                },
            )


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0156_review_group_a_supplements"),
    ]

    operations = [
        migrations.RunPython(seed_rules, migrations.RunPython.noop),
    ]
