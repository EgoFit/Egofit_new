from django.db import migrations


# Products listed under the Darukade "soothing anti-anxiety / anti-depressant"
# and "sleep" collections. They are added to the library so coaches can select
# them manually; only a curated subset is tagged for the mood page.
MOOD_PRODUCTS = [
    # ---- soothing / anti-anxiety / mood -----------------------------------
    {"name": "کالم اکتیو", "active_ingredient": "ترکیب گیاهی آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "مود پلاس", "active_ingredient": "ترکیب حمایت‌کنندهٔ خلق‌وخو؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "قطره گل سرخ باریج", "active_ingredient": "عصارهٔ گل سرخ", "form": "liquid"},
    {"name": "کالم انرژی", "active_ingredient": "ترکیب آرام‌بخش و انرژی‌زا؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "نروکسین", "active_ingredient": "ویتامین‌های گروه B و مواد معدنی؛ ترکیب نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "تریمولس", "active_ingredient": "ترکیب گیاهی آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "آدومدز", "active_ingredient": "ترکیب مکمل آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "نوراگل", "active_ingredient": "ترکیب ویتامین‌های نوروتروپیک؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "نوراگل فورت", "active_ingredient": "ترکیب ویتامین‌های نوروتروپیک؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ال تریپتوفان پلاس ب6 و ب3", "active_ingredient": "ال-تریپتوفان با ویتامین B6 و B3", "form": "tablet"},
    {"name": "دپروهرب", "active_ingredient": "ترکیب گیاهی؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "سی بی دی 10 میلی گرم", "active_ingredient": "کانابیدیول (CBD)", "form": "other"},
    {"name": "پرفوران", "active_ingredient": "ترکیب گیاهی؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ریلکس هرب", "active_ingredient": "ترکیب گیاهان آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "لا وی کنورت 30 میلی لیتر", "active_ingredient": "ترکیب مایع آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "liquid"},
    {"name": "5 اچ تی پی 60 عدد", "active_ingredient": "5-هیدروکسی‌تریپتوفان (5-HTP)", "form": "capsule"},
    {"name": "برین بریکس", "active_ingredient": "ترکیب حمایت‌کنندهٔ عملکرد شناختی؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "شربت سنبل الطیب", "active_ingredient": "سنبل الطیب (والرین)", "form": "liquid"},
    {"name": "قطره پاسی پی", "active_ingredient": "گل ساعتی (پشن‌فلاور)", "form": "liquid"},
    {"name": "قطره هایپیران", "active_ingredient": "علف چای/هایپریکوم (Hypericum)", "form": "liquid"},
    {"name": "اطریفل اسطوخودوسی", "active_ingredient": "اسطوخودوس (لاوندر)", "form": "other"},
    {"name": "سافرومنتال", "active_ingredient": "زعفران (Crocus sativus)", "form": "capsule"},
    {"name": "نرون و اینر روهه", "active_ingredient": "ترکیب گیاهی آرام‌بخش؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "قطره خوراکی اسطوخودوس", "active_ingredient": "اسطوخودوس (لاوندر)", "form": "liquid"},
    # ---- sleep ------------------------------------------------------------
    {"name": "نورم اسلیپیا", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "ترانکی وال", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ملاتونین رازک 3 میلی گرم", "active_ingredient": "ملاتونین (۳ میلی‌گرم)", "form": "tablet"},
    {"name": "والی فلور", "active_ingredient": "ترکیب خواب‌آور گیاهی؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "قطره اسطوخودوس", "active_ingredient": "اسطوخودوس (لاوندر)", "form": "liquid"},
    {"name": "واناتونین سیلور", "active_ingredient": "ملاتونین و ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "واناتونین گلد", "active_ingredient": "ملاتونین و ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ملاتونین پلاس 30 عددی", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "سدامین", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ملاتومکس", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "واناتونین ملاتونین 3 میلی گرمی", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "ملاتونین ویتاول 30 عددی", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "ملاتونین مکس", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "کورکتیا", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "ملاتونین حکیم 3", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "های اسلیپ", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "والتونین", "active_ingredient": "ملاتونین و ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "منیزیم و گابا و ملاتونین", "active_ingredient": "منیزیم، گابا و ملاتونین", "form": "capsule"},
    {"name": "سداسر 60 عددی", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "اسپری دهانی ملاتونین ملوپاف", "active_ingredient": "ملاتونین (اسپری دهانی)", "form": "liquid"},
    {"name": "سداسر", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "tablet"},
    {"name": "ام جی ام اسلیپ", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
    {"name": "ملاتونین 3 میلی گرمی جالینوس", "active_ingredient": "ملاتونین", "form": "tablet"},
    {"name": "گوته نخت", "active_ingredient": "ترکیب خواب‌آور؛ اجزا نیازمند بررسی برچسب", "form": "capsule"},
]


# Curated subset surfaced on the mood page, keyed by concern.
MOOD_CONCERNS = {
    "ال تریپتوفان پلاس ب6 و ب3": ["mood", "stress_anxiety", "sleep"],
    "5 اچ تی پی 60 عدد": ["mood", "stress_anxiety", "sleep"],
    "سافرومنتال": ["mood", "stress_anxiety"],
    "مود پلاس": ["mood", "stress_anxiety"],
    "نروکسین": ["stress_anxiety", "fatigue"],
    "ریلکس هرب": ["stress_anxiety", "sleep"],
    "شربت سنبل الطیب": ["stress_anxiety", "sleep"],
    "قطره پاسی پی": ["stress_anxiety", "sleep"],
    "کالم اکتیو": ["stress_anxiety"],
    "برین بریکس": ["mood", "fatigue"],
    "کالم انرژی": ["mood", "fatigue"],
    "ملاتونین رازک 3 میلی گرم": ["sleep"],
    "ملاتونین پلاس 30 عددی": ["sleep"],
    "ملاتومکس": ["sleep"],
    "واناتونین ملاتونین 3 میلی گرمی": ["sleep"],
    "منیزیم و گابا و ملاتونین": ["sleep", "fatigue"],
    "سداسر": ["sleep"],
    "های اسلیپ": ["sleep"],
    "قطره اسطوخودوس": ["sleep", "stress_anxiety"],
    "والی فلور": ["sleep"],
    "والتونین": ["sleep"],
}


# Products listed under the Darukade mass-gain / creatine / protein and
# amino-acid / fat-loss collections.
SPORTS_PRODUCTS = [
    "گین آپ بزرگسالان", "گینر دوبیس 1000 گرم", "کراتین 100 درصد گلد کر", "کربومس 2",
    "کراتین سی ام 3", "گینر 6804 گرم فانتوم", "پودر گین 3000 گرم", "کربوشارژ",
    "سولید مس", "رئال گین", "کراتین مونوهیدرات ویثر", "گینر 4540 گرم فانتوم",
    "کراتین بتا آلانین", "کربو ویتارگو", "فست گین 3000 فارماپلاس 2270 گرمی",
    "گینر 1818 گرمی فانتوم", "ماسل مس 3000", "کربو انرژی پروداکشن 2000 گرم",
    "کراتین مونوهیدرات ویثر 300 گرم", "نوتری مس", "کراتین 250 گرمی",
    "کراتین مونوهیدرات ساپلند", "کراتین فارما پلاس 400 گرمی", "کراتین مونوهیدرات 300 گرم",
    "وی پروتئین کامپلکس", "وی پروتئین 100 درصد 1800 گرمی", "ال آرژنین 1000 میلی گرم 90 عددی",
    "گلدن وی", "ابستاپ", "ال کارنیتین 1000 کارن", "برنینگ فت", "ال کارنیتین 500 کارن",
    "ویال ال کارنیتین 1000 میلی گرم", "ال آرژینین 1000 یورو ویتال",
    "ال آرژنین 500 میلی گرم 90 عددی", "سی ال ای یوروویتال 1000 میلی گرم",
    "ال آرژنین 1000 میلی گرم هلث اید", "ال کارنیتین بی اس کی 3000",
    "ال کارنیتین بی اس کی 2000", "وی پرو 1000 گرم", "گرین لس", "پروتئین وی کنسانتره",
    "اونسن فت برنر", "ایزو وی 1500 گرم شکلات", "سی ال ای کارن 1600 میلی گرم",
    "دلیشس وی", "پودر پیور پروتئین", "پروتئین وی 650 گرم",
]


PERFORMANCE_KEYS = (
    "کراتین", "آرژنین", "آرژینین", "کارنیتین", "سی ال ای", "برن", "فت برنر",
    "ابستاپ", "گرین لس", "بتا آلانین",
)
PROTEIN_KEYS = ("گین", "مس", "کربو", "وی", "پروتئین")


def _infer_sports_fields(name):
    form = "powder"
    if any(token in name for token in ("قطره", "شربت", "اسپری", "ویال")):
        form = "liquid"
    elif "عدد" in name or "کپسول" in name:
        form = "capsule"
    elif "قرص" in name:
        form = "tablet"
    if any(token in name for token in PERFORMANCE_KEYS):
        return "performance", "performance", form
    if any(token in name for token in PROTEIN_KEYS):
        return "protein", "sports_food", form
    return "other", "sports_food", form


def seed_supplements(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    database = schema_editor.connection.alias
    listing_note = (
        "در فهرست فروشگاه داروکده مشاهده شده است. درج در فروشگاه به‌تنهایی اصالت، "
        "گواهی ضد دوپینگ، تأیید هر بچ یا اثربخشی محصول را اثبات نمی‌کند. "
        "منبع فهرست فروش: https://darukade.com/"
    )
    safety_note = (
        "ترکیب، مقدار مصرف، هشدارها و تداخل‌ها پیش از هر توصیه باید از برچسب معتبر "
        "محصول و منابع علمی بررسی شوند."
    )
    mood_safety_note = (
        safety_note
        + " مکمل‌های مرتبط با خلق‌وخو و خواب ممکن است با داروهای اعصاب تداخل داشته باشند؛ "
        "مصرف بدون هماهنگی با پزشک توصیه نمی‌شود."
    )
    mood_contraindications = "بارداری، شیردهی و مصرف هم‌زمان با داروهای اعصاب نیازمند بررسی پزشک است."

    for product in MOOD_PRODUCTS:
        concerns = MOOD_CONCERNS.get(product["name"], [])
        defaults = {
            "name_en": "",
            "active_ingredient": product["active_ingredient"],
            "category": "other",
            "use_family": "dietary",
            "ais_group": "unclassified",
            "form": product.get("form", "capsule"),
            "evidence_level": "insufficient",
            "product_verification": listing_note,
            "safety_notes": mood_safety_note if concerns else safety_note,
            "contraindications": mood_contraindications if concerns else "",
            "mood_support_concerns": concerns,
            "is_active": True,
            "is_reviewed": False,
        }
        item, created = Supplement.objects.using(database).get_or_create(
            name=product["name"],
            defaults=defaults,
        )
        if not created and concerns and not item.mood_support_concerns:
            item.mood_support_concerns = concerns
            item.save(update_fields=["mood_support_concerns"])

    for name in SPORTS_PRODUCTS:
        category, use_family, form = _infer_sports_fields(name)
        Supplement.objects.using(database).get_or_create(
            name=name,
            defaults={
                "name_en": "",
                "active_ingredient": "ترکیب محصول باید با برچسب بررسی شود",
                "category": category,
                "use_family": use_family,
                "ais_group": "unclassified",
                "form": form,
                "evidence_level": "insufficient",
                "product_verification": listing_note,
                "safety_notes": safety_note,
                "is_active": True,
                "is_reviewed": False,
            },
        )


def unseed_supplements(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    database = schema_editor.connection.alias
    names = [product["name"] for product in MOOD_PRODUCTS] + SPORTS_PRODUCTS
    Supplement.objects.using(database).filter(
        name__in=names,
        product_verification__startswith="در فهرست فروشگاه داروکده",
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0152_supplementcatalogitem_mood_support_concerns"),
    ]

    operations = [
        migrations.RunPython(seed_supplements, unseed_supplements),
    ]
