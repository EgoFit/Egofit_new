"""Shared vocabulary and helpers for nutrition dietary patterns.

The web UI presents vegetarian and vegan as one "plant-based" option with a
sub-choice, while the database keeps the existing ``vegetarian``/``vegan``
values so stored preferences and the API stay backward compatible.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _


PLANT_BASED_UI_VALUE = "plant_based"
PLANT_BASED_STORED_VALUES = ("vegetarian", "vegan")

PLANT_BASED_VARIANT_CHOICES = (
    ("vegetarian", _("گیاه‌خواری (لبنیات و تخم‌مرغ مجاز)")),
    ("vegan", _("وگان (بدون محصولات حیوانی)")),
)

UI_PATTERN_LABELS = {
    "none": _("بدون الگوی خاص"),
    "omnivore": _("همه‌چیزخوار"),
    PLANT_BASED_UI_VALUE: _("گیاه‌خواری/وگان"),
    "pescatarian": _("پسکتارین"),
    "ketogenic": _("کتوژنیک"),
    "mediterranean": _("مدیترانه‌ای"),
    "high_protein": _("پروتئین بالا"),
    "paleo": _("پالئو"),
    "other": _("سایر"),
}

UI_PATTERN_ORDER = (
    "none",
    "omnivore",
    PLANT_BASED_UI_VALUE,
    "pescatarian",
    "ketogenic",
    "mediterranean",
    "high_protein",
    "paleo",
    "other",
)


def ui_pattern_choices(*, include_none: bool = True, include_other: bool = True):
    """Return the pattern choices shown in the planner, library and profile UI."""
    return tuple(
        (value, UI_PATTERN_LABELS[value])
        for value in UI_PATTERN_ORDER
        if (include_none or value != "none") and (include_other or value != "other")
    )


def normalize_plant_based(pattern, variant=None) -> str:
    """Map the UI-only plant-based option back to a stored pattern value."""
    pattern = str(pattern or "").strip()
    if pattern == PLANT_BASED_UI_VALUE:
        variant = str(variant or "").strip()
        return variant if variant in PLANT_BASED_STORED_VALUES else ""
    return pattern


def plant_based_form_state(pattern) -> tuple[str, str]:
    """Return ``(ui_pattern, variant)`` for rendering a stored pattern."""
    pattern = str(pattern or "").strip()
    if pattern in PLANT_BASED_STORED_VALUES:
        return PLANT_BASED_UI_VALUE, pattern
    return pattern, ""
