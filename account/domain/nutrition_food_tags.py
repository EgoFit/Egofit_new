"""Canonical vocabularies for nutrition food-item compatibility tags.

These lists are the single source of truth shared by the admin food form and the
automatic food-labeling rule engine so the two never drift apart.
"""

from __future__ import annotations


MEAL_SLOT_CHOICES = (
    ("breakfast", "صبحانه"),
    ("lunch", "ناهار"),
    ("dinner", "شام"),
    ("snack", "میان‌وعده"),
    ("pre_workout", "قبل از تمرین"),
    ("post_workout", "بعد از تمرین"),
)

GOAL_TAG_CHOICES = (
    ("general", "سلامت عمومی"),
    ("performance", "عملکرد ورزشی"),
    ("muscle_gain", "عضله‌سازی"),
    ("body_composition", "ترکیب بدنی"),
    ("habits", "بهبود عادت‌های غذایی"),
)

DIETARY_PATTERN_TAG_CHOICES = (
    ("omnivore", "همه‌چیزخوار"),
    ("vegetarian", "گیاه‌خواری"),
    ("vegan", "وگان"),
    ("pescatarian", "پسکتارین"),
    ("ketogenic", "کتوژنیک"),
    ("mediterranean", "مدیترانه‌ای"),
    ("high_protein", "پروتئین بالا"),
    ("paleo", "پالئو"),
)

EXCLUSION_TAG_CHOICES = (
    ("dairy", "لبنیات"),
    ("gluten", "گلوتن"),
    ("grains", "غلات"),
    ("nuts", "مغزها"),
    ("shellfish", "صدف"),
    ("fish", "ماهی"),
    ("eggs", "تخم‌مرغ"),
    ("soy", "سویا"),
    ("red_meat", "گوشت قرمز"),
    ("poultry", "مرغ و پرندگان"),
    ("legumes", "حبوبات"),
    ("pork", "گوشت خوک"),
    ("added_sugar", "قند افزوده"),
)

CUISINE_TAG_CHOICES = (
    ("persian", "ایرانی"),
    ("mediterranean", "مدیترانه‌ای"),
    ("asian", "آسیایی"),
    ("international", "بین‌المللی"),
    ("western", "غربی"),
    ("other", "سایر"),
)

SOMATOTYPE_TAG_CHOICES = (
    ("endomorphy", "اندومورفی"),
    ("mesomorphy", "مزومورفی"),
    ("ectomorphy", "اکتومورفی"),
)


def _keys(choices):
    return tuple(value for value, _label in choices)


MEAL_SLOT_KEYS = _keys(MEAL_SLOT_CHOICES)
GOAL_TAG_KEYS = _keys(GOAL_TAG_CHOICES)
DIETARY_PATTERN_TAG_KEYS = _keys(DIETARY_PATTERN_TAG_CHOICES)
EXCLUSION_TAG_KEYS = _keys(EXCLUSION_TAG_CHOICES)
CUISINE_TAG_KEYS = _keys(CUISINE_TAG_CHOICES)
SOMATOTYPE_TAG_KEYS = _keys(SOMATOTYPE_TAG_CHOICES)

MAIN_MEAL_SLOTS = frozenset({"lunch", "dinner"})

# A food must carry the exact slot for the meal it is used in. The only
# exceptions are the planner's extra main-meal and snack aliases, which have no
# separate library checkbox.
MEAL_COMPATIBLE_SLOTS = {
    "breakfast": frozenset({"breakfast"}),
    "lunch": frozenset({"lunch"}),
    "dinner": frozenset({"dinner"}),
    "snack": frozenset({"snack"}),
    "snack_2": frozenset({"snack"}),
    "snack_3": frozenset({"snack"}),
    "pre_workout": frozenset({"snack", "pre_workout"}),
    "post_workout": frozenset({"snack", "post_workout"}),
    "meal_4": MAIN_MEAL_SLOTS,
    "meal_5": MAIN_MEAL_SLOTS,
    "meal_6": MAIN_MEAL_SLOTS,
}

MEAL_NAME_SLOTS = MEAL_COMPATIBLE_SLOTS


def slots_for_meal(meal_name: str) -> frozenset:
    """Return the meal-slot keys a food may declare to be served in ``meal_name``."""
    return MEAL_NAME_SLOTS.get(str(meal_name or ""), frozenset())


def label_for(choices, value):
    return dict(choices).get(value, value) if value else ""
