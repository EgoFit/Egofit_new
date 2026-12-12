"""Shared meal-name rules for training-aware automatic nutrition plans."""

from __future__ import annotations


MAIN_MEAL_NAMES = ("breakfast", "lunch", "dinner", "meal_4", "meal_5", "meal_6")
SNACK_MEAL_NAMES = ("snack", "snack_2", "snack_3")
SNACK_MEAL_SET = frozenset((*SNACK_MEAL_NAMES, "pre_workout", "post_workout"))

# Index is one-based: this configured snack is replaced by a pre/post pair.
TRAINING_SNACK_INDEX = {
    "morning": 1,
    "noon": 1,
    "afternoon": 2,
    "evening": 2,
    "night": 3,
}


def training_snack_index(training_time: str | None) -> int | None:
    """Return the configured snack position used around this training period."""
    return TRAINING_SNACK_INDEX.get(str(training_time or "").strip().lower())


def meal_names_for_counts(main_meals: int, snacks: int, training_time: str | None = None) -> list[str]:
    """Build the requested meals, splitting only the configured workout snack."""
    names = list(MAIN_MEAL_NAMES[:main_meals])
    snack_names = list(SNACK_MEAL_NAMES[:snacks])
    split_index = training_snack_index(training_time)
    if split_index is not None and snacks >= split_index:
        position = split_index - 1
        snack_names[position:position + 1] = ["pre_workout", "post_workout"]
    return names + snack_names


def is_snack_meal(meal: str) -> bool:
    return meal in SNACK_MEAL_SET or str(meal or "").startswith("snack_")
