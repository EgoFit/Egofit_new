from django.db import migrations


PRODUCTS = [
    {
        "name": "پروتئین وی ترکیبی Applied Critical",
        "name_en": "Applied Critical Whey Protein",
        "active_ingredient": "پروتئین وی؛ ترکیب محصول باید با برچسب بررسی شود",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "گینر افزایش وزن Applied Mass Gainer",
        "name_en": "Applied Mass Gainer",
        "active_ingredient": "ترکیب پروتئین و کربوهیدرات؛ نسبت‌ها نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "گینر افزایش وزن Rule 1",
        "name_en": "Rule 1 Mass Gainer",
        "active_ingredient": "ترکیب پروتئین و کربوهیدرات؛ نسبت‌ها نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "پروتئین وی USN Whey Premium Plus",
        "name_en": "USN Whey Premium Plus",
        "active_ingredient": "پروتئین وی؛ نوع دقیق نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "بتاآلانین آهسته‌رهش Coren",
        "name_en": "Coren Slow Release Beta Alanine",
        "active_ingredient": "بتاآلانین",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "ترکیب کراتین MuscleTech Cell-Tech",
        "name_en": "MuscleTech Cell-Tech Creatine Complex",
        "active_ingredient": "کراتین؛ سایر اجزای ترکیب نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "پیش‌تمرین نیترات و سیترولین Coren",
        "name_en": "Coren Nitrate and Citrulline Pre-Workout",
        "active_ingredient": "نیترات و سیترولین؛ مقدار و شکل شیمیایی نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "پروتئین وی Kinetica",
        "name_en": "Kinetica Whey Protein",
        "active_ingredient": "پروتئین وی؛ نوع دقیق نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "زینک بیس‌گلیسینات Body Attack",
        "name_en": "Body Attack Zinc Bisglycinate",
        "active_ingredient": "روی (زینک) به شکل بیس‌گلیسینات",
        "category": "micronutrient",
        "use_family": "dietary",
    },
    {
        "name": "پیش‌تمرین Optimum Gold Standard",
        "name_en": "Optimum Gold Standard Pre-Workout",
        "active_ingredient": "فرمول چندجزئی پیش‌تمرین؛ اجزا و مقادیر نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "کراتین Optimum",
        "name_en": "Optimum Creatine",
        "active_ingredient": "کراتین؛ شکل دقیق نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "آشواگاندا Per4m",
        "name_en": "Ashwagandha Per4m",
        "active_ingredient": "آشواگاندا (Withania somnifera)؛ عصاره و استانداردسازی نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
    {
        "name": "فرنی برنج Applied Cream of Rice",
        "name_en": "Applied Cream of Rice",
        "active_ingredient": "فرآورده کربوهیدراتی بر پایه برنج؛ ترکیبات نیازمند بررسی برچسب",
        "category": "other",
        "use_family": "sports_food",
    },
    {
        "name": "پودر نوشیدنی ایزوتونیک Cron",
        "name_en": "Cron Isotonic Powder",
        "active_ingredient": "کربوهیدرات و الکترولیت؛ مقادیر نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "sports_food",
    },
    {
        "name": "پروتئین وی Cron",
        "name_en": "Cron Whey Protein",
        "active_ingredient": "پروتئین وی؛ نوع دقیق نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "کراتین Creapure Kinetica",
        "name_en": "Kinetica Creapure Creatine",
        "active_ingredient": "کراتین مونوهیدرات؛ مشخصات و خلوص نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "کنسانتره پروتئین وی Rule 1",
        "name_en": "Rule 1 Whey Protein Concentrate",
        "active_ingredient": "کنسانتره پروتئین وی",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "آمینو انرژی Optimum",
        "name_en": "Optimum Amino Energy",
        "active_ingredient": "ترکیب آمینواسیدی و انرژی‌زا؛ اجزا نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "کراتین Power Play",
        "name_en": "Power Play Creatine",
        "active_ingredient": "کراتین؛ شکل دقیق نیازمند بررسی برچسب",
        "category": "performance",
        "use_family": "performance",
    },
    {
        "name": "مکمل پروتئین و کربوهیدرات SIS",
        "name_en": "SIS Protein Carbohydrate Supplement",
        "active_ingredient": "ترکیب پروتئین و کربوهیدرات؛ اجزا و مقادیر نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "sports_food",
    },
    {
        "name": "ترکیب پروتئین وی Grenade",
        "name_en": "Grenade Whey Blend",
        "active_ingredient": "ترکیب پروتئین وی؛ انواع و نسبت‌ها نیازمند بررسی برچسب",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "پروتئین وی ایزوله Body Attack",
        "name_en": "Body Attack Whey Isolate",
        "active_ingredient": "ایزوله پروتئین وی",
        "category": "protein",
        "use_family": "sports_food",
    },
    {
        "name": "مولتی‌ویتامین ورزشی Olimp Sport",
        "name_en": "Olimp Sport Multivitamin",
        "active_ingredient": "ترکیب ویتامین‌ها و مواد معدنی؛ مقادیر نیازمند بررسی برچسب",
        "category": "micronutrient",
        "use_family": "dietary",
    },
    {
        "name": "کلاژن Optimum",
        "name_en": "Optimum Collagen",
        "active_ingredient": "کلاژن؛ نوع و مقدار نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
    {
        "name": "کلاژن Almax",
        "name_en": "Almax Collagen",
        "active_ingredient": "کلاژن؛ نوع و مقدار نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
    {
        "name": "کلاژن Coren",
        "name_en": "Coren Collagen",
        "active_ingredient": "کلاژن؛ نوع و مقدار نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
    {
        "name": "قرص کلاژن Prozis",
        "name_en": "Prozis Collagen Tablets",
        "active_ingredient": "کلاژن؛ نوع و مقدار نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
        "form": "tablet",
    },
    {
        "name": "کلاژن Yamamoto",
        "name_en": "Yamamoto Collagen",
        "active_ingredient": "کلاژن؛ نوع و مقدار نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
    {
        "name": "کلاژن نارگیل MyVitamins",
        "name_en": "MyVitamins Coconut Collagen",
        "active_ingredient": "محصول کلاژن با عنوان نارگیل؛ ترکیبات نیازمند بررسی برچسب",
        "category": "recovery",
        "use_family": "dietary",
    },
]


def seed_products(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    database = schema_editor.connection.alias
    listing_note = (
        "در فهرست فروشگاه Muscle Edit مشاهده شده است. درج در فروشگاه به‌تنهایی "
        "اصالت، گواهی ضد دوپینگ، تأیید هر بچ یا اثربخشی محصول را اثبات نمی‌کند. "
        "منبع فهرست فروش: https://muscleeditshopp.ir/"
    )
    safety_note = "ترکیب، مقدار مصرف، هشدارها و تداخل‌ها پیش از هر توصیه باید از برچسب معتبر محصول و منابع علمی بررسی شوند."

    for product in PRODUCTS:
        defaults = {
            **product,
            "ais_group": "unclassified",
            "form": product.get("form", "powder"),
            "evidence_level": "insufficient",
            "product_verification": listing_note,
            "safety_notes": safety_note,
            "is_active": True,
            "is_reviewed": False,
        }
        Supplement.objects.using(database).get_or_create(
            name=product["name"],
            defaults=defaults,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0137_workoutprogramsupplement_ais_group_snapshot_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_products, migrations.RunPython.noop),
    ]
