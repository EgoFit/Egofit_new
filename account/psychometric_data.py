"""Public-domain psychometric self-test instruments (Persian content).

Single source of truth for PHQ-9, GAD-7, PSS-10 and ASRS v1.1 Part A.
Persian wording follows the published validated translations of each
instrument; the raw instruments themselves are public domain (PHQ:
Pfizer free-use license, PSS: Carnegie Mellon University, ASRS: WHO).

This module intentionally imports nothing from ``account.models`` so
Django migrations can serialize model choices without pulling in test
content. Model choices live inline in ``account.models`` and a unit
test keeps both key sets in sync.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

# Shared Likert option sets.
PHQ_GAD_OPTIONS = (
    {"value": 0, "label": _("اصلاً")},
    {"value": 1, "label": _("چند روز")},
    {"value": 2, "label": _("بیش از نیمی از روزها")},
    {"value": 3, "label": _("تقریباً هر روز")},
)
PSS_OPTIONS = (
    {"value": 0, "label": _("هرگز")},
    {"value": 1, "label": _("تقریباً هرگز")},
    {"value": 2, "label": _("گاهی")},
    {"value": 3, "label": _("نسبتاً زیاد")},
    {"value": 4, "label": _("بسیار زیاد")},
)
ASRS_OPTIONS = (
    {"value": 0, "label": _("هرگز")},
    {"value": 1, "label": _("به‌ندرت")},
    {"value": 2, "label": _("گاهی")},
    {"value": 3, "label": _("اغلب")},
    {"value": 4, "label": _("بسیار اغلب")},
)

PHQ_INTRO = _("طی دو هفته گذشته، هر چند وقت یکبار از مشکلات زیر رنجیده‌اید؟ نزدیک‌ترین گزینه به تجربه خودتان را انتخاب کنید.")

PSYCH_TESTS = {
    "phq9": {
        "key": "phq9",
        "short_title": "PHQ-9",
        "title": _("آزمون سلامت روان PHQ-9 (افسردگی)"),
        "description": _("غربالگری استاندارد ۹ سؤالی برای سنجش شدت علائم افسردگی طی دو هفته گذشته."),
        "instructions": PHQ_INTRO,
        "question_count": 9,
        "duration_minutes": 3,
        "suggestible": True,
        "options": PHQ_GAD_OPTIONS,
        "items": (
            {"text": _("بی‌علاقگی یا لذت نبردن از انجام کارها")},
            {"text": _("احساس ناراحتی، افسردگی یا ناامیدی")},
            {"text": _("اختلال در به خواب رفتن یا خواب ماندن یا خوابیدن بیش از حد")},
            {"text": _("احساس خستگی یا بی‌حالی")},
            {"text": _("بی‌اشتهایی یا افراط در غذا خوردن")},
            {"text": _("احساس بدبختی نسبت به خودتان؛ یا اینکه شکست خورده‌اید یا خود و خانواده‌تان را ناامید کرده‌اید")},
            {"text": _("اختلال در تمرکز روی کارها، مثل خواندن روزنامه یا تماشای تلویزیون")},
            {"text": _("حرکت یا صحبت کردن به قدری آهسته که دیگران متوجه شده باشند؛ یا برعکس، بی‌قراری زیاد و حرکت بیشتر از حالت همیشگی")},
            {"text": _("اندیشیدن به اینکه بهتر است از بین بروید یا به شکلی به خودتان آسیب برسانید"), "critical": True},
        ),
        "scoring": {
            "max_item": 3,
            "reverse_items": (),
            "critical_items": (9,),
            "asrs_thresholds": None,
            "screen_positive_count": None,
        },
        "bands": (
            {"key": "minimal", "label": _("حداقل"), "tone": "ok", "rank": 0, "min": 0, "max": 4},
            {"key": "mild", "label": _("خفیف"), "tone": "info", "rank": 1, "min": 5, "max": 9},
            {"key": "moderate", "label": _("متوسط"), "tone": "warning", "rank": 2, "min": 10, "max": 14},
            {"key": "moderately_severe", "label": _("متوسط تا شدید"), "tone": "error", "rank": 3, "min": 15, "max": 19},
            {"key": "severe", "label": _("شدید"), "tone": "error", "rank": 4, "min": 20, "max": 27},
        ),
        "band_kind": "score",
        "concerning_rank": 2,
    },
    "gad7": {
        "key": "gad7",
        "short_title": "GAD-7",
        "title": _("آزمون سلامت روان GAD-7 (اضطراب)"),
        "description": _("غربالگری استاندارد ۷ سؤالی برای سنجش شدت علائم اضطراب طی دو هفته گذشته."),
        "instructions": PHQ_INTRO,
        "question_count": 7,
        "duration_minutes": 2,
        "suggestible": True,
        "options": PHQ_GAD_OPTIONS,
        "items": (
            {"text": _("احساس عصبانیت، اضطراب یا بی‌قراری")},
            {"text": _("ناتوانی در توقف یا کنترل نگرانی")},
            {"text": _("نگرانی زیاد درباره چیزهای مختلف")},
            {"text": _("مشکل در آسودگی و آرام شدن")},
            {"text": _("بی‌قراری به قدری که سخت می‌توانید بی‌حرکت بمانید")},
            {"text": _("آسان عصبانی شدن یا زودرنجی")},
            {"text": _("احساس ترس از اینکه اتفاق بدی ممکن است رخ دهد")},
        ),
        "scoring": {
            "max_item": 3,
            "reverse_items": (),
            "critical_items": (),
            "asrs_thresholds": None,
            "screen_positive_count": None,
        },
        "bands": (
            {"key": "minimal", "label": _("حداقل"), "tone": "ok", "rank": 0, "min": 0, "max": 4},
            {"key": "mild", "label": _("خفیف"), "tone": "info", "rank": 1, "min": 5, "max": 9},
            {"key": "moderate", "label": _("متوسط"), "tone": "warning", "rank": 2, "min": 10, "max": 14},
            {"key": "severe", "label": _("شدید"), "tone": "error", "rank": 3, "min": 15, "max": 21},
        ),
        "band_kind": "score",
        "concerning_rank": 2,
    },
    "pss10": {
        "key": "pss10",
        "short_title": "PSS-10",
        "title": _("مقیاس استرس ادراک‌شده PSS-10"),
        "description": _("۱۰ سؤال درباره میزان استرس ادراک‌شده در ماه گذشته."),
        "instructions": _("طی ماه گذشته، هر چند وقت یکبار چنین احساس یا فکری داشته‌اید؟"),
        "question_count": 10,
        "duration_minutes": 4,
        "suggestible": True,
        "options": PSS_OPTIONS,
        "items": (
            {"text": _("به خاطر اتفاقاتی که خارج از کنترل شما بودند، ناراحت شده‌اید")},
            {"text": _("احساس ناتوانی در کنترل چیزهای مهم زندگی")},  # noqa: RUF001 - Persian punctuation
            {"text": _("احساس عصبانیت و استرس")},
            {"text": _("با اطمینان درباره توانایی خود در رویارویی با مشکلات شخصی")},  # reverse
            {"text": _("احساس اینکه کارها طبق میل شما پیش می‌رود")},  # reverse
            {"text": _("ناتوانی در مقابله با همه کارهایی که باید انجام می‌دادید")},
            {"text": _("توان کنترل عصبانیت‌های خود")},  # reverse
            {"text": _("احساس تسلط بر امور و کارهای خود")},  # reverse
            {"text": _("عصبانی شدن از اتفاقاتی که خارج از کنترل شما بودند")},
            {"text": _("احساس اینکه مشکلات انباشته شده‌اند به قدری که نمی‌توانید بر آن‌ها غلبه کنید")},
        ),
        "scoring": {
            "max_item": 4,
            "reverse_items": (4, 5, 7, 8),
            "critical_items": (),
            "asrs_thresholds": None,
            "screen_positive_count": None,
        },
        "bands": (
            {"key": "low", "label": _("کم"), "tone": "ok", "rank": 0, "min": 0, "max": 13},
            {"key": "moderate", "label": _("متوسط"), "tone": "info", "rank": 1, "min": 14, "max": 26},
            {"key": "high", "label": _("زیاد"), "tone": "warning", "rank": 2, "min": 27, "max": 40},
        ),
        "band_kind": "score",
        "concerning_rank": 2,
    },
    "asrs": {
        "key": "asrs",
        "short_title": "ASRS",
        "title": _("غربالگری ASRS (اختلال توجه — بزرگسالان)"),
        "description": _("۶ سؤال غربالگری سازمان جهانی بهداشت برای علائم بی‌توجهی و بی‌قراری در بزرگسالان."),
        "instructions": _("سؤالات زیر درباره شیوه انجام کارها و تجربه‌های روزمره شماست. برای هر سؤال بهترین پاسخ را انتخاب کنید."),
        "question_count": 6,
        "duration_minutes": 2,
        "suggestible": False,
        "options": ASRS_OPTIONS,
        "items": (
            {"text": _("هر چند وقت یکبار در به پایان رساندن جزئیات پایانی یک کار، پس از انجام بخش‌های دشوار آن، مشکل دارید؟")},
            {"text": _("هر چند وقت یکبار در مرتب کردن کارهایی که نیازمند نظم و برنامه‌ریزی است، مشکل دارید؟")},
            {"text": _("قرارها و تعهدات خود را هر چند وقت یکبار فراموش می‌کنید؟")},
            {"text": _("وقتی کاری نیازمند فکر زیاد است، هر چند وقت یکبار از شروع آن طفره می‌روید یا آن را به تعویق می‌اندازید؟")},
            {"text": _("وقتی باید مدتی طولانی بنشینید، هر چند وقت یکبار دست و پایتان بی‌قرار است؟")},
            {"text": _("هر چند وقت یکبار احساس فعالیت بیش از حد یا نیاز شدید به انجام کارها می‌کنید، انگار توسط موتوری هدایت می‌شوید؟")},
        ),
        # WHO ASRS v1.1 Part A shaded boxes: items 1-2 at "Sometimes"+,
        # items 3-5 at "Often"+, item 6 at "Very Often" only.
        "scoring": {
            "max_item": 4,
            "reverse_items": (),
            "critical_items": (),
            "asrs_thresholds": (2, 2, 3, 3, 3, 4),
            "screen_positive_count": 4,
        },
        "bands": (
            {"key": "negative", "label": _("غربالگری منفی"), "tone": "ok", "rank": 0, "min": 0, "max": 24},
            {"key": "positive", "label": _("غربالگری مثبت"), "tone": "warning", "rank": 1, "min": 0, "max": 24},
        ),
        "band_kind": "screen",
        "concerning_rank": 1,
    },
}


def get_definition(key: str) -> dict | None:
    return PSYCH_TESTS.get(key)


def get_definitions() -> dict:
    return PSYCH_TESTS
