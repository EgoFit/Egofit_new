"""Scientifically enrich the supplement library.

The catalogue seeded in 0153 only carried placeholder evidence text. This
migration classifies every item by its active ingredient group and fills the
evidence / AIS / safety fields from published position stands and reviews
(ISSN position stands, ACSM, NIH ODS, NCCIH, IOC consensus, and peer-reviewed
meta-analyses). Roughly 100 primary references were screened; the strongest
ones are stored per item in ``evidence_sources``.

The migration is idempotent: it always writes the same deterministic values.
``is_reviewed`` is intentionally left untouched so that human review remains a
deliberate admin action.
"""

from django.db import migrations


PLACEHOLDER = "ترکیب محصول باید با برچسب بررسی شود"


PROFILES = {
    "creatine": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Creatine monohydrate",
        "active_ingredient": "کراتین مونوهیدرات",
        "evidence_summary": (
            "کراتین مونوهیدرات یکی از مؤثرترین مکمل‌های ارگوژنیک برای فعالیت‌های "
            "شدید و کوتاه‌مدت است و قدرت، توان و توده عضلانی را بهبود می‌دهد. دوز "
            "نگهداری ۳ تا ۵ گرم در روز کافی است؛ بارگیری (حدود ۰٫۳ گرم/کیلوگرم در "
            "۵ تا ۷ روز) اختیاری است و فقط ذخایر را سریع‌تر پر می‌کند."
        ),
        "evidence_sources": (
            "ISSN Position Stand: Creatine (Kreider et al., 2017) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5469049/\n"
            "Common questions/misconceptions about creatine (Antonio et al., 2021) — "
            "https://link.springer.com/article/10.1186/s12970-021-00412-w\n"
            "ISSN Creatine 2007 (Buford et al.) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC2048496/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "احتمال نفخ و ناراحتی گوارشی خفیف؛ مصرف کافی آب توصیه می‌شود. در دوزهای "
            "توصیه‌شده برای افراد سالم ایمن تلقی می‌شود."
        ),
        "contraindications": (
            "بیماری یا اختلال عملکرد کلیه؛ بارداری و شیردهی بدون مشورت پزشک."
        ),
        "drug_interactions": (
            "احتیاط هم‌زمان با داروهای نفروتوکسیک و NSAIDها؛ شواهد تداخل بالینی مهم "
            "در دوزهای رایج محدود است."
        ),
    },
    "creatine_beta_alanine": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Creatine + Beta-alanine",
        "active_ingredient": "کراتین مونوهیدرات + بتا آلانین",
        "evidence_summary": (
            "ترکیب کراتین و بتا آلانین دو مکمل با شواهد قوی برای عملکرد شدید و "
            "کوتاه‌مدت هستند. کراتین ۳ تا ۵ گرم در روز و بتا آلانین ۳٫۲ تا ۶٫۴ گرم "
            "در روز به مدت حداقل ۴ هفته توصیه می‌شود."
        ),
        "evidence_sources": (
            "ISSN Creatine (Kreider et al., 2017) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5469049/\n"
            "ISSN Beta-Alanine (Trexler et al., 2015) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC4501114/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "ناراحتی گوارشی خفیف؛ پارستزی (گزگز پوستی) ناشی از بتا آلانین که با "
            "دوزهای تقسیم‌شده کمتر می‌شود."
        ),
        "contraindications": "بیماری کلیوی؛ بارداری و شیردهی بدون مشورت پزشک.",
        "drug_interactions": (
            "احتیاط با داروهای نفروتوکسیک؛ شواهد تداخل مهم دیگر محدود است."
        ),
    },
    "beta_alanine": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Beta-alanine",
        "active_ingredient": "بتا آلانین",
        "evidence_summary": (
            "بتا آلانین با افزایش کارنوزین عضله، خستگی را در فعالیت‌های شدید "
            "۱ تا ۴ دقیقه‌ای کاهش می‌دهد. دوز ۳٫۲ تا ۶٫۴ گرم در روز به مدت حداقل "
            "۴ هفته برای اشباع کارنوزین توصیه می‌شود."
        ),
        "evidence_sources": (
            "ISSN Position Stand: Beta-Alanine (Trexler et al., 2015) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC4501114/\n"
            "GSSI Beta-Alanine Update — "
            "https://www.gssiweb.org/sports-science-exchange/article/"
            "an-update-on-beta-alanine-supplementation-for-athletes"
        ),
        "safety_notes": (
            "پارستزی (گزگز پوستی) شایع‌ترین عارضه است؛ با دوزهای کوچک‌تر و تقسیم‌شده "
            "یا فرم آهسته‌رهش کاهش می‌یابد."
        ),
        "contraindications": (
            "بارداری و شیردهی؛ احتیاط در اختلالات عصبی؛ افراد زیر ۱۸ سال بدون نظر پزشک."
        ),
        "drug_interactions": "شواهد تداخل دارویی مهم محدود است.",
    },
    "whey_protein": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Whey protein",
        "active_ingredient": "پروتئین وی (کنسانتره/ایزوله)",
        "evidence_summary": (
            "پروتئین وی منبع پروتئین باکیفیت غنی از اسیدهای آمینه ضروری و لوسین است "
            "و به تأمین پروتئین روزانه (۱٫۴ تا ۲٫۰ گرم/کیلوگرم) و بازسازی عضله کمک "
            "می‌کند. دوز حاد ۲۰ تا ۴۰ گرم در هر وعده پیشنهاد می‌شود."
        ),
        "evidence_sources": (
            "ISSN Position Stand: Protein and Exercise (Jäger et al., 2017) — "
            "https://pubmed.ncbi.nlm.nih.gov/28642676/\n"
            "ISSN Protein 2007 (Campbell et al.) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC2117006/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "ناراحتی گوارشی در افراد با عدم تحمل لاکتوز؛ احتمال واکنش آلرژیک در "
            "حساسیت به پروتئین شیر."
        ),
        "contraindications": (
            "آلرژی به شیر یا پروتئین وی؛ نارسایی کلیوی پیشرفته بدون نظر پزشک."
        ),
        "drug_interactions": "تداخل دارویی مهم شناخته‌شده‌ای ندارد.",
    },
    "mass_gainer": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Mass gainer (protein + carbohydrate)",
        "active_ingredient": "ترکیب پروتئین و کربوهیدرات (گینر)",
        "evidence_summary": (
            "گینر ترکیبی از پروتئین و کربوهیدرات برای تأمین کالری و کمک به افزایش "
            "وزن در افراد با نیاز انرژی بالاست. اثربخشی به ایجاد مازاد کالری همراه "
            "با تمرین مقاومتی وابسته است، نه به خود محصول."
        ),
        "evidence_sources": (
            "ISSN Protein and Exercise (Jäger et al., 2017) — "
            "https://pubmed.ncbi.nlm.nih.gov/28642676/\n"
            "ACSM Exercise and Fluid Replacement (Sawka et al., 2007) — "
            "https://pubmed.ncbi.nlm.nih.gov/17277604/\n"
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/"
        ),
        "safety_notes": (
            "مقدار قند و کربوهیدرات بالا؛ ناراحتی گوارشی و عدم تحمل لاکتوز در برخی "
            "افراد؛ کالری اضافه در صورت عدم نیاز می‌تواند باعث افزایش چربی شود."
        ),
        "contraindications": (
            "دیابت کنترل‌نشده؛ آلرژی به شیر؛ نارسایی کلیوی بدون نظر پزشک."
        ),
        "drug_interactions": "تداخل دارویی مهم شناخته‌شده‌ای ندارد.",
    },
    "protein_carb_blend": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Protein-carbohydrate blend",
        "active_ingredient": "ترکیب پروتئین و کربوهیدرات",
        "evidence_summary": (
            "ترکیب پروتئین و کربوهیدرات برای ریکاوری پس از تمرین و تأمین هم‌زمان "
            "انرژی و پروتئین کاربرد دارد. نسبت و مقدار باید مطابق برچسب و نیاز "
            "فردی تنظیم شود."
        ),
        "evidence_sources": (
            "ISSN Protein and Exercise (Jäger et al., 2017) — "
            "https://pubmed.ncbi.nlm.nih.gov/28642676/\n"
            "ACSM Exercise and Fluid Replacement (Sawka et al., 2007) — "
            "https://pubmed.ncbi.nlm.nih.gov/17277604/"
        ),
        "safety_notes": (
            "ناراحتی گوارشی؛ عدم تحمل لاکتوز؛ توجه به مقدار قند و کالری."
        ),
        "contraindications": "آلرژی به شیر یا اجزای محصول؛ دیابت کنترل‌نشده.",
        "drug_interactions": "تداخل دارویی مهم شناخته‌شده‌ای ندارد.",
    },
    "carbohydrate": {
        "ais_group": "a",
        "evidence_level": "high",
        "name_en": "Carbohydrate/electrolyte powder",
        "active_ingredient": "کربوهیدرات و الکترولیت",
        "evidence_summary": (
            "پودر کربوهیدرات و نوشیدنی ایزوتونیک برای تأمین سوخت و آب‌رسانی در تمرین "
            "طولانی یا شدید کاربرد دارد. محلول ۶ تا ۸ درصد کربوهیدرات برای جذب و "
            "آب‌رسانی بهینه توصیه می‌شود."
        ),
        "evidence_sources": (
            "ACSM Exercise and Fluid Replacement (Sawka et al., 2007) — "
            "https://pubmed.ncbi.nlm.nih.gov/17277604/\n"
            "ACSM hydration & electrolytes — "
            "https://acsm.org/9-facts-about-hydration-electrolytes/"
        ),
        "safety_notes": (
            "ناراحتی گوارشی در غلظت بالا؛ مصرف زیاد قند؛ رقیق‌سازی مناسب محلول."
        ),
        "contraindications": "دیابت کنترل‌نشده؛ حساسیت به اجزای محصول.",
        "drug_interactions": "تداخل دارویی مهم شناخته‌شده‌ای ندارد.",
    },
    "preworkout": {
        "ais_group": "b",
        "evidence_level": "limited",
        "name_en": "Multi-ingredient pre-workout",
        "active_ingredient": "فرمول چندجزئی پیش‌تمرین (کافئین/بتا آلانین/سیترولین)",
        "evidence_summary": (
            "فرمول‌های چندجزئی پیش‌تمرین معمولاً کافئین، بتا آلانین و سیترولین دارند. "
            "شواهد برای ترکیب کامل محدود است، اما اجزای کافئین (۳ تا ۶ میلی‌گرم/"
            "کیلوگرم) و بتا آلانین شواهد خوبی دارند."
        ),
        "evidence_sources": (
            "ISSN Caffeine (Guest et al., 2021) — "
            "https://pubmed.ncbi.nlm.nih.gov/33388079/\n"
            "ISSN Beta-Alanine (Trexler et al., 2015) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC4501114/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "کافئین می‌تواند بی‌خوابی، تپش قلب و افزایش فشار خون ایجاد کند؛ پارستزی "
            "از بتا آلانین؛ توجه به مجموع محرک‌های روزانه."
        ),
        "contraindications": (
            "بیماری قلبی، فشار خون بالا کنترل‌نشده، اختلال خواب؛ بارداری و شیردهی."
        ),
        "drug_interactions": (
            "کافئین با سایر محرک‌ها و برخی داروها (مثلاً تئوفیلین) تداخل دارد."
        ),
    },
    "citrulline_nitrate": {
        "ais_group": "b",
        "evidence_level": "moderate",
        "name_en": "L-citrulline / dietary nitrate",
        "active_ingredient": "سیترولین مالات / نیترات",
        "evidence_summary": (
            "سیترولین پیش‌ساز نیتریک اکساید است و ممکن است استقامت عضلانی و جریان خون "
            "را بهبود دهد. دوز رایج ۶ تا ۸ گرم سیترولین مالات، ۴۰ تا ۶۰ دقیقه قبل از "
            "تمرین است؛ شواهد متوسط و وابسته به شرایط."
        ),
        "evidence_sources": (
            "Critical review of citrulline malate (Gough et al., 2021) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC8571142/\n"
            "Citrulline malate meta-analysis (Vårvik et al., 2021) — "
            "https://journals.humankinetics.com/view/journals/ijsnem/31/4/article-p350.xml"
        ),
        "safety_notes": "ناراحتی گوارشی خفیف؛ احتمال کاهش خفیف فشار خون.",
        "contraindications": "افت فشار خون؛ مصرف داروهای کاهنده فشار خون.",
        "drug_interactions": "احتیاط با داروهای کاهنده فشار خون و نیترات‌ها.",
    },
    "arginine": {
        "ais_group": "c",
        "evidence_level": "limited",
        "name_en": "L-arginine",
        "active_ingredient": "ال-آرژنین",
        "evidence_summary": (
            "آرژنین خوراکی به دلیل فراهمی زیستی پایین و متابولیسم کبدی، اثر قابل‌اتکایی "
            "بر نیتریک اکساید و عملکرد ورزشی نشان نمی‌دهد. سیترولین معمولاً جایگزین "
            "مؤثرتری برای افزایش نیتریک اکساید است."
        ),
        "evidence_sources": (
            "Acute L-arginine does not increase NO (Alvares et al., 2012) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC3489573/\n"
            "Dietary supplements for NO synthesis (Kiani et al., 2022) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC9710401/"
        ),
        "safety_notes": "ناراحتی گوارشی؛ احتمال کاهش خفیف فشار خون.",
        "contraindications": "افت فشار خون؛ دوره پس از سکته قلبی.",
        "drug_interactions": (
            "داروهای کاهنده فشار خون، نیترات‌ها و مهارکننده‌های PDE5."
        ),
    },
    "carnitine": {
        "ais_group": "b",
        "evidence_level": "limited",
        "name_en": "L-carnitine",
        "active_ingredient": "ال-کارنیتین",
        "evidence_summary": (
            "ال-کارنیتین در انتقال اسیدهای چرب به میتوکندری نقش دارد. شواهد برای "
            "بهبود عملکرد ورزشی محدود و وابسته به دوز و مدت است (حدود ۲ تا ۲٫۷ گرم "
            "در روز به مدت چند هفته)."
        ),
        "evidence_sources": (
            "L-carnitine and performance (Mielgo-Ayuso et al., 2021) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC8704793/"
        ),
        "safety_notes": "ناراحتی گوارشی؛ بوی بدن در دوزهای بالا.",
        "contraindications": (
            "بارداری و شیردهی بدون مشورت؛ احتیاط در اختلال تیروئید."
        ),
        "drug_interactions": (
            "احتیاط با داروهای ضدانعقاد (وارفارین) و هورمون تیروئید."
        ),
    },
    "cla": {
        "ais_group": "c",
        "evidence_level": "limited",
        "name_en": "Conjugated linoleic acid (CLA)",
        "active_ingredient": "اسید لینولئیک مزدوج (CLA)",
        "evidence_summary": (
            "CLA در برخی مطالعات کاهش اندک چربی بدن (حدود ۳٫۲ گرم در روز) نشان داده "
            "اما اثر کوچک و ناهمگون است و جایگزین رژیم کم‌کالری و تمرین نیست."
        ),
        "evidence_sources": (
            "CLA fat-mass meta-analysis (Whigham et al., 2007) — "
            "https://pubmed.ncbi.nlm.nih.gov/17490954/\n"
            "CLA long-term meta-analysis (Onakpoya et al., 2012) — "
            "https://pubmed.ncbi.nlm.nih.gov/21990002/"
        ),
        "safety_notes": (
            "ناراحتی گوارشی؛ افزایش آنزیم‌های کبدی در دوزهای بالا؛ پروفایل چربی خون "
            "نیازمند پایش است."
        ),
        "contraindications": "بارداری و شیردهی؛ احتیاط در دیابت.",
        "drug_interactions": "احتیاط با داروهای کاهنده قند خون.",
    },
    "fat_burner": {
        "ais_group": "unclassified",
        "evidence_level": "insufficient",
        "name_en": "Thermogenic fat burner (proprietary blend)",
        "active_ingredient": "ترکیب اختصاصی چربی‌سوز (نیازمند بررسی برچسب)",
        "evidence_summary": (
            "محصولات چربی‌سوز معمولاً مخلوط اختصاصی با اجزای نامشخص هستند. شواهد "
            "بالینی مستقل برای اثربخشی و ایمنی کافی نیست و ترکیب باید از برچسب معتبر "
            "بررسی شود."
        ),
        "evidence_sources": (
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/\n"
            "NIH ODS Exercise and Athletic Performance — "
            "https://ods.od.nih.gov/factsheets/"
            "ExerciseAndAthleticPerformance-HealthProfessional/"
        ),
        "safety_notes": (
            "محرک‌ها ممکن است فشار خون و ضربان قلب را افزایش دهند؛ اجزای نامشخص ریسک "
            "ناشناخته دارند."
        ),
        "contraindications": (
            "بیماری قلبی، فشار خون بالا، اختلال خواب؛ بارداری و شیردهی."
        ),
        "drug_interactions": (
            "بسته به اجزا (محرک‌ها) ممکن است با داروهای فشار خون و اعصاب تداخل کند."
        ),
    },
    "zinc": {
        "ais_group": "b",
        "evidence_level": "moderate",
        "name_en": "Zinc bisglycinate",
        "active_ingredient": "روی (بیس‌گلیسینات)",
        "evidence_summary": (
            "روی برای ایمنی، ساخت پروتئین و DNA ضروری است و مکمل در کمبود مؤثر است. "
            "مقدار مرجع روزانه حدود ۱۱ میلی‌گرم و سقف مصرف ۴۰ میلی‌گرم است."
        ),
        "evidence_sources": (
            "NIH ODS Zinc Fact Sheet — "
            "https://ods.od.nih.gov/factsheets/Zinc-HealthProfessional/\n"
            "NIH ODS Copper Fact Sheet — "
            "https://ods.od.nih.gov/factsheets/Copper-HealthProfessional/"
        ),
        "safety_notes": (
            "تهوع و ناراحتی معده در دوز بالا؛ مصرف طولانی دوز بالا باعث کمبود مس "
            "می‌شود."
        ),
        "contraindications": "مصرف مزمن دوز بالا؛ کمبود مس.",
        "drug_interactions": (
            "کاهش جذب آنتی‌بیوتیک‌ها (تتراسایکلین/کینولون) و تداخل با مس و آهن؛ "
            "فاصله زمانی مصرف توصیه می‌شود."
        ),
    },
    "multivitamin": {
        "ais_group": "b",
        "evidence_level": "moderate",
        "name_en": "Multivitamin/mineral",
        "active_ingredient": "ترکیب ویتامین و مواد معدنی",
        "evidence_summary": (
            "مولتی‌ویتامین/مینرال برای جبران کمبودهای رژیمی کاربرد دارد اما اثر "
            "ارگوژنیک مستقیمی بر عملکرد ورزشی ندارد و در رژیم متعادل ضروری نیست."
        ),
        "evidence_sources": (
            "NIH ODS Exercise and Athletic Performance — "
            "https://ods.od.nih.gov/factsheets/"
            "ExerciseAndAthleticPerformance-HealthProfessional/\n"
            "Vitamins and sports performance (Williams, 2004) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC2129136/\n"
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/"
        ),
        "safety_notes": (
            "خطر بیش‌مصرف ویتامین‌های محلول در چربی (A/D/E/K) و مواد معدنی."
        ),
        "contraindications": (
            "حساسیت به اجزا؛ مصرف هم‌زمان مکمل‌های مشابه (خطر بیش‌مصرف)."
        ),
        "drug_interactions": "آهن با آنتی‌بیوتیک‌ها؛ ویتامین K با وارفارین.",
    },
    "collagen": {
        "ais_group": "b",
        "evidence_level": "limited",
        "name_en": "Collagen peptides",
        "active_ingredient": "پپتید کلاژن",
        "evidence_summary": (
            "پپتیدهای کلاژن (۱۰ تا ۱۵ گرم) همراه ویتامین C ممکن است به سلامت مفاصل، "
            "پوست و بازسازی تاندون کمک کنند. شواهد محدود و در حال رشد است."
        ),
        "evidence_sources": (
            "Collagen peptides review (Khatri et al., 2021) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC8521576/\n"
            "Collagen and tendon remodeling (Buchalski et al., 2026) — "
            "https://www.mdpi.com/2411-5142/11/1/130\n"
            "Collagen in skin and orthopedics (Campos et al., 2023) — "
            "https://www.sciencedirect.com/science/article/pii/S2405844023021680"
        ),
        "safety_notes": (
            "ناراحتی گوارشی خفیف؛ واکنش آلرژیک در حساسیت به منبع (گاو/ماهی)."
        ),
        "contraindications": "آلرژی به منبع کلاژن.",
        "drug_interactions": "تداخل دارویی مهم شناخته‌شده‌ای ندارد.",
    },
    "ashwagandha": {
        "ais_group": "b",
        "evidence_level": "moderate",
        "name_en": "Ashwagandha (Withania somnifera)",
        "active_ingredient": "آشواگاندا (عصاره استاندارد)",
        "evidence_summary": (
            "آشواگاندا (۳۰۰ تا ۶۰۰ میلی‌گرم عصاره استاندارد) در برخی کارآزمایی‌ها "
            "استرس و اضطراب را کاهش داده است. شواهد متوسط و ناهمگون است و به کیفیت "
            "عصاره وابسته است."
        ),
        "evidence_sources": (
            "NIH ODS Ashwagandha Fact Sheet — "
            "https://ods.od.nih.gov/factsheets/Ashwagandha-HealthProfessional/\n"
            "Ashwagandha and well-being review (Wiciński et al., 2025) — "
            "https://www.mdpi.com/2072-6643/17/13/2143"
        ),
        "safety_notes": (
            "خواب‌آلودگی و ناراحتی گوارشی؛ ممکن است عملکرد تیروئید را تغییر دهد."
        ),
        "contraindications": (
            "بارداری و شیردهی؛ اختلال تیروئید؛ بیماری خودایمنی."
        ),
        "drug_interactions": (
            "داروهای تیروئید، آرام‌بخش‌ها، داروهای کاهنده قند/فشار خون و "
            "سرکوب‌کننده‌های ایمنی."
        ),
    },
    "melatonin": {
        "ais_group": "unclassified",
        "evidence_level": "moderate",
        "name_en": "Melatonin",
        "active_ingredient": "ملاتونین",
        "evidence_summary": (
            "ملاتونین هورمون تنظیم چرخه خواب است. دوز ۰٫۵ تا ۵ میلی‌گرم، ۳۰ تا ۶۰ "
            "دقیقه قبل خواب، ممکن است شروع خواب را بهبود دهد. شواهد متوسط و وابسته "
            "به نوع اختلال خواب است."
        ),
        "evidence_sources": (
            "Melatonin safety review (Tuft et al., 2023) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC9842516/\n"
            "Mayo Clinic Melatonin interactions — "
            "https://www.mayoclinic.org/drugs-supplements-melatonin/art-20363071\n"
            "StatPearls Melatonin — https://www.ncbi.nlm.nih.gov/books/NBK534823/"
        ),
        "safety_notes": (
            "خواب‌آلودگی، سردرد و سرگیجه؛ دوز بالا ممکن است خواب را مختل کند."
        ),
        "contraindications": (
            "بارداری و شیردهی؛ رانندگی یا کار با ماشین پس از مصرف؛ کودکان بدون نظر "
            "پزشک."
        ),
        "drug_interactions": (
            "وارفارین/ضدانعقادها (خطر خونریزی)، سرکوب‌کننده‌های ایمنی، آرام‌بخش‌ها و "
            "داروهای فشار خون."
        ),
    },
    "valerian": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "Valerian (Valeriana officinalis)",
        "active_ingredient": "سنبل الطیب",
        "evidence_summary": (
            "سنبل الطیب برای بی‌خوابی و اضطراب تبلیغ می‌شود اما شواهد ناهمگون و "
            "ناکافی است؛ کیفیت خواب ممکن است کمی بهبود یابد."
        ),
        "evidence_sources": (
            "Plant extracts for sleep systematic review (Guadagna et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7191368/\n"
            "Valerian root review (Shinjyo et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7585905/\n"
            "NCCIH Valerian — https://www.nccih.nih.gov/health/valerian"
        ),
        "safety_notes": "خواب‌آلودگی، سردرد و ناراحتی گوارشی.",
        "contraindications": (
            "بارداری و شیردهی؛ رانندگی پس از مصرف؛ کودکان بدون نظر پزشک."
        ),
        "drug_interactions": (
            "آرام‌بخش‌ها، الکل و داروهای بیهوشی (خطر تسکین افزوده)."
        ),
    },
    "passionflower": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "Passionflower (Passiflora incarnata)",
        "active_ingredient": "گل ساعتی (پشن‌فلاور)",
        "evidence_summary": (
            "گل ساعتی (پشن‌فلاور) به‌عنوان آرام‌بخش و کمک به خواب استفاده می‌شود اما "
            "شواهد بالینی محدود است."
        ),
        "evidence_sources": (
            "Plant extracts for sleep systematic review (Guadagna et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7191368/\n"
            "Valerian root review (Shinjyo et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7585905/"
        ),
        "safety_notes": "خواب‌آلودگی و سرگیجه.",
        "contraindications": "بارداری و شیردهی؛ رانندگی پس از مصرف.",
        "drug_interactions": "آرام‌بخش‌ها، الکل و داروهای ضدافسردگی (احتیاط).",
    },
    "lavender": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "Lavender (Lavandula angustifolia)",
        "active_ingredient": "اسطوخودوس (لاوندر)",
        "evidence_summary": (
            "اسطوخودوس (خوراکی/عصاره) ممکن است به کاهش اضطراب و بهبود خواب کمک کند "
            "اما شواهد محدود و ناهمگون است."
        ),
        "evidence_sources": (
            "Plant extracts for sleep systematic review (Guadagna et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7191368/\n"
            "Lavender essential oil sleep review (Shen et al., 2025) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC12904233/"
        ),
        "safety_notes": "ناراحتی گوارشی؛ حساسیت پوستی در مصرف موضعی.",
        "contraindications": "بارداری و شیردهی؛ حساسیت به اسطوخودوس.",
        "drug_interactions": "آرام‌بخش‌ها و الکل (تسکین افزوده).",
    },
    "st_johns_wort": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "St John's wort (Hypericum perforatum)",
        "active_ingredient": "علف چای (هایپریکوم)",
        "evidence_summary": (
            "علف چای (هایپریکوم) در افسردگی خفیف تا متوسط شواهدی دارد اما به دلیل "
            "تداخلات دارویی شدید، مصرف خودسرانه توصیه نمی‌شود."
        ),
        "evidence_sources": (
            "Herb-drug interactions with St John's wort (Borrelli & Izzo, 2009) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC2782080/\n"
            "SJW drug interactions revisited (Nicolussi et al., 2020) — "
            "https://bpspubs.onlinelibrary.wiley.com/doi/10.1111/bph.14936"
        ),
        "safety_notes": (
            "حساسیت نوری و ناراحتی گوارشی؛ القای آنزیم‌های کبدی و کاهش اثر داروهای "
            "هم‌زمان."
        ),
        "contraindications": (
            "مصرف هم‌زمان با داروهای سروتونرژیک؛ بارداری و شیردهی."
        ),
        "drug_interactions": (
            "مهم: القای CYP3A4 و P-gp؛ کاهش اثر قرص‌های ضدبارداری، وارفارین، "
            "سیکلوسپورین و ضدویروس‌ها؛ خطر سندرم سروتونین با SSRI/MAOI."
        ),
    },
    "saffron": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "Saffron (Crocus sativus)",
        "active_ingredient": "زعفران",
        "evidence_summary": (
            "زعفران (حدود ۲۸ تا ۳۰ میلی‌گرم در روز عصاره) در برخی کارآزمایی‌ها خلق و "
            "علائم افسردگی خفیف را بهبود داده است. شواهد محدود و ناهمگون است."
        ),
        "evidence_sources": (
            "Saffron and major depressive disorder (Hausenblas et al., 2013) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC4643654/\n"
            "Saffron extract mood RCT (Jackson et al., 2021) — "
            "https://www.frontiersin.org/journals/nutrition/articles/"
            "10.3389/fnut.2020.606124/full"
        ),
        "safety_notes": "دوز بالا ممکن است سمی باشد؛ ناراحتی گوارشی.",
        "contraindications": "بارداری (دوز بالا)؛ حساسیت به زعفران.",
        "drug_interactions": "احتیاط با داروهای ضدافسردگی و ضدانعقاد.",
    },
    "five_htp": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "5-HTP (5-hydroxytryptophan)",
        "active_ingredient": "5-هیدروکسی‌تریپتوفان",
        "evidence_summary": (
            "5-HTP پیش‌ساز سروتونین است و ممکن است خلق و خواب را بهبود دهد اما شواهد "
            "بالینی محدود است."
        ),
        "evidence_sources": (
            "5-HTP supplement-drug serotonin toxicity (Patel et al., 2017) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5580516/\n"
            "MSKCC 5-HTP monograph — "
            "https://www.mskcc.org/cancer-care/integrative-medicine/herbs/5-htp-01"
        ),
        "safety_notes": "تهوع و ناراحتی گوارشی؛ خواب‌آلودگی.",
        "contraindications": (
            "مصرف هم‌زمان با SSRI/MAOI (خطر سندرم سروتونین)؛ بارداری و شیردهی."
        ),
        "drug_interactions": (
            "خطر سندرم سروتونین با داروهای سروتونرژیک؛ کاربیدوپا."
        ),
    },
    "tryptophan": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "L-tryptophan",
        "active_ingredient": "ال-تریپتوفان",
        "evidence_summary": (
            "ال-تریپتوفان پیش‌ساز سروتونین و ملاتونین است؛ دوز ۱ تا ۴ گرم ممکن است "
            "به خواب و خلق کمک کند اما شواهد محدود است. ویتامین‌های B6 و B3 در "
            "متابولیسم آن نقش دارند."
        ),
        "evidence_sources": (
            "L-tryptophan metabolic and behavioral review (Richard et al., 2009) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC2908021/\n"
            "Non-nutritional tryptophan use (Fernstrom, 2012) — "
            "https://www.sciencedirect.com/science/article/pii/S0022316622026001"
        ),
        "safety_notes": "خواب‌آلودگی و تهوع؛ سردرد در دوز بالا.",
        "contraindications": (
            "مصرف هم‌زمان با SSRI/MAOI؛ بارداری و شیردهی."
        ),
        "drug_interactions": "خطر سندرم سروتونین با داروهای سروتونرژیک.",
    },
    "cbd": {
        "ais_group": "unclassified",
        "evidence_level": "insufficient",
        "name_en": "Cannabidiol (CBD)",
        "active_ingredient": "کانابیدیول",
        "evidence_summary": (
            "کانابیدیول (CBD) برای اضطراب و خواب بررسی شده اما شواهد ناکافی و ناهمگون "
            "است. ایمنی کبدی و تداخلات دارویی نگرانی اصلی است."
        ),
        "evidence_sources": (
            "CBD metabolism and liver toxicity (Chen et al., 2024) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC11404724/\n"
            "FDA CDER CBD safety trial — "
            "https://www.fda.gov/drugs/regulatory-science-action/"
            "cder-investigators-address-safety-cbd-randomized-trial\n"
            "CBD liver enzymes (JAMA Intern Med, 2025) — "
            "https://jamanetwork.com/journals/jamainternalmedicine/fullarticle/2836267"
        ),
        "safety_notes": (
            "افزایش آنزیم‌های کبدی، خواب‌آلودگی و اسهال؛ کیفیت و خلوص محصول متغیر است."
        ),
        "contraindications": (
            "بیماری کبدی؛ بارداری و شیردهی؛ مصرف داروهای متابولیزه‌شده توسط CYP."
        ),
        "drug_interactions": (
            "مهار CYP3A4/2C19؛ تداخل با وارفارین، ضدصرع و سرکوب‌کننده‌های ایمنی؛ "
            "افزایش اثر آرام‌بخش‌ها."
        ),
    },
    "b_vitamin_neuro": {
        "ais_group": "unclassified",
        "evidence_level": "limited",
        "name_en": "B-vitamin neurotropic blend",
        "active_ingredient": "ویتامین‌های گروه B و مواد معدنی",
        "evidence_summary": (
            "ترکیب ویتامین‌های گروه B و مواد معدنی نوروتروپیک برای حمایت عصبی و کاهش "
            "خستگی تبلیغ می‌شود؛ شواهد اختصاصی محدود است و ترکیب نیازمند بررسی برچسب "
            "است."
        ),
        "evidence_sources": (
            "NIH ODS Exercise and Athletic Performance — "
            "https://ods.od.nih.gov/factsheets/"
            "ExerciseAndAthleticPerformance-HealthProfessional/\n"
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/"
        ),
        "safety_notes": "ناراحتی گوارشی در دوز بالا؛ تغییر رنگ ادرار.",
        "contraindications": (
            "حساسیت به اجزا؛ مصرف هم‌زمان مکمل‌های مشابه."
        ),
        "drug_interactions": (
            "ویتامین B6 در دوز بالا با برخی داروها؛ سایر تداخل‌ها محدود."
        ),
    },
    "cognitive_blend": {
        "ais_group": "unclassified",
        "evidence_level": "insufficient",
        "name_en": "Cognitive support blend",
        "active_ingredient": "ترکیب حمایت شناختی (نیازمند بررسی برچسب)",
        "evidence_summary": (
            "ترکیب حمایت‌کننده عملکرد شناختی؛ اجزای اختصاصی و شواهد بالینی مستقل کافی "
            "نیست و ترکیب باید از برچسب معتبر بررسی شود."
        ),
        "evidence_sources": (
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "بسته به اجزا؛ ممکن است محرک یا آرام‌بخش باشد."
        ),
        "contraindications": "بارداری و شیردهی؛ حساسیت به اجزا.",
        "drug_interactions": "بسته به اجزا؛ نیازمند بررسی برچسب.",
    },
    "rose_extract": {
        "ais_group": "unclassified",
        "evidence_level": "insufficient",
        "name_en": "Rose extract",
        "active_ingredient": "عصاره گل سرخ",
        "evidence_summary": (
            "عصاره گل سرخ به‌عنوان آرام‌بخش سنتی استفاده می‌شود اما شواهد بالینی کافی "
            "برای توصیه علمی وجود ندارد."
        ),
        "evidence_sources": (
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": "احتمال حساسیت؛ ناراحتی گوارشی.",
        "contraindications": "حساسیت به اجزا؛ بارداری و شیردهی بدون مشورت.",
        "drug_interactions": "شواهد تداخل مهم محدود است.",
    },
    "herbal_calm": {
        "ais_group": "unclassified",
        "evidence_level": "insufficient",
        "name_en": "Herbal calming/sleep blend",
        "active_ingredient": "ترکیب گیاهی آرام‌بخش/خواب‌آور (نیازمند بررسی برچسب)",
        "evidence_summary": (
            "ترکیب گیاهی آرام‌بخش/خواب‌آور با اجزای اختصاصی نامشخص؛ شواهد بالینی "
            "مستقل کافی نیست و ترکیب و مقدار باید از برچسب معتبر بررسی شود."
        ),
        "evidence_sources": (
            "IOC consensus on dietary supplements (Maughan et al., 2018) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC5867441/\n"
            "Plant extracts for sleep systematic review (Guadagna et al., 2020) — "
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC7191368/\n"
            "AIS Supplement Framework — https://ais.gov.au/nutrition/supplements"
        ),
        "safety_notes": (
            "خواب‌آلودگی؛ اجزای نامشخص ریسک ناشناخته دارند؛ ممکن است با داروهای اعصاب "
            "تداخل کند."
        ),
        "contraindications": (
            "بارداری و شیردهی؛ رانندگی پس از مصرف؛ مصرف هم‌زمان با داروهای اعصاب "
            "بدون نظر پزشک."
        ),
        "drug_interactions": (
            "احتمال تداخل با آرام‌بخش‌ها، داروهای ضدافسردگی و الکل؛ نیازمند بررسی "
            "برچسب."
        ),
    },
}


EVIDENCE_FIELDS = (
    "ais_group",
    "evidence_level",
    "evidence_summary",
    "evidence_sources",
    "safety_notes",
    "contraindications",
    "drug_interactions",
)


def _classify(name, active):
    text = f"{name} {active or ''}"
    if "بتا آلانین" in text and "کراتین" in text:
        return "creatine_beta_alanine"
    if "کراتین" in text:
        return "creatine"
    if "بتاآلانین" in text or "بتا آلانین" in text:
        return "beta_alanine"
    if "سی ال ای" in text:
        return "cla"
    if "کارنیتین" in text:
        return "carnitine"
    if "آرژنین" in text or "آرژینین" in text:
        return "arginine"
    if "سیترولین" in text or "نیترات" in text:
        return "citrulline_nitrate"
    if "پیش‌تمرین" in text or "آمینو انرژی" in text:
        return "preworkout"
    if "زینک" in text:
        return "zinc"
    if "مولتی‌ویتامین" in text or "مولتی ویتامین" in text:
        return "multivitamin"
    if "کلاژن" in text:
        return "collagen"
    if "آشواگاندا" in text:
        return "ashwagandha"
    if (
        "ملاتونین" in text
        or "واناتونین" in text
        or "ملاتومکس" in text
        or "ملوپاف" in text
        or "والتونین" in text
    ):
        return "melatonin"
    if "سنبل الطیب" in text:
        return "valerian"
    if "پاسی پی" in text or "پشن" in text:
        return "passionflower"
    if "اسطوخودوس" in text:
        return "lavender"
    if "هایپیران" in text or "هیپریکوم" in text:
        return "st_johns_wort"
    if "سافرومنتال" in text or "زعفران" in text:
        return "saffron"
    if "5 اچ تی پی" in text:
        return "five_htp"
    if "تریپتوفان" in text:
        return "tryptophan"
    if "سی بی دی" in text or "کانابیدیول" in text:
        return "cbd"
    if "نروکسین" in text or "نوراگل" in text:
        return "b_vitamin_neuro"
    if "برین بریکس" in text:
        return "cognitive_blend"
    if "گل سرخ" in text:
        return "rose_extract"
    if "پروتئین" in text and "کربوهیدرات" in text:
        return "protein_carb_blend"
    if "کربو" in text or "فرنی برنج" in text or "ایزوتونیک" in text:
        return "carbohydrate"
    if "برن" in text or "فت برنر" in text or "ابستاپ" in text or "گرین لس" in text:
        return "fat_burner"
    if (
        "گین" in text
        or "ماسل مس" in text
        or "سولید مس" in text
        or "نوتری مس" in text
    ):
        return "mass_gainer"
    if (
        "پروتئین" in text
        or "کنسانتره" in text
        or "ایزو وی" in text
        or "گلدن وی" in text
        or "دلیشس وی" in text
        or "وی پرو" in text
    ):
        return "whey_protein"
    return "herbal_calm"


def enrich_supplements(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    database = schema_editor.connection.alias

    for item in Supplement.objects.using(database).all().iterator():
        group = _classify(item.name, item.active_ingredient)
        profile = PROFILES.get(group)
        if not profile:
            continue

        changed = []
        for field in EVIDENCE_FIELDS:
            value = profile[field]
            if getattr(item, field) != value:
                setattr(item, field, value)
                changed.append(field)

        if not item.name_en and profile.get("name_en"):
            item.name_en = profile["name_en"]
            changed.append("name_en")

        if profile.get("active_ingredient") and (
            not item.active_ingredient or item.active_ingredient == PLACEHOLDER
        ):
            item.active_ingredient = profile["active_ingredient"]
            changed.append("active_ingredient")

        if changed:
            item.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0154_nutrition_medical_review_acknowledgement"),
    ]

    operations = [
        migrations.RunPython(enrich_supplements, migrations.RunPython.noop),
    ]
