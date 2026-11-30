"""Pure rules used by automatic workout generation and its editor."""

from __future__ import annotations

import re
import math
import hashlib
from typing import Any


PROGRAM_SESSION_COUNTS = {
    "normal": frozenset(range(1, 8)),
    "full_body": frozenset(range(1, 8)),
    "push_pull": frozenset({2, 4, 6}),
    "split": frozenset({4, 5, 6}),
    "push_pull_legs": frozenset({3, 4}),
    "push_leg_pull_leg": frozenset({4}),
    "agonist_antagonist": frozenset(range(1, 8)),
}

SESSION_COUNT_ERRORS = {
    "push_pull": "Push/Pull فقط برای ۲، ۴ یا ۶ جلسه در هفته قابل استفاده است.",
    "split": "Split فقط برای ۴، ۵ یا ۶ جلسه در هفته قابل استفاده است.",
    "push_pull_legs": "Push/Pull/Leg فقط برای ۳ یا ۴ جلسه در هفته قابل استفاده است.",
    "push_leg_pull_leg": "Push/Leg/Pull/Leg فقط برای ۴ جلسه در هفته قابل استفاده است.",
}

MIN_MOVEMENTS_PER_SESSION = 5
MAX_MOVEMENTS_PER_SESSION = 12

# Body-part keys resolve through the exercise library's hierarchical category
# records. Keeping schedules in this module makes the requested day order
# explicit and independently testable.
SPLIT_DAY_PARTS = {
    4: (
        ("chest", "upper_back", "biceps", "abs"),
        ("lower_back", "triceps", "forearm", "abs"),
        ("legs", "glutes", "calves"),
        ("shoulders", "arms", "abs"),
    ),
    5: (
        ("chest", "biceps", "abs"),
        ("lower_back", "triceps", "abs"),
        ("legs", "glutes", "calves"),
        ("shoulders", "arms", "abs"),
        ("upper_back", "forearm", "lumbar"),
    ),
    6: (
        ("chest", "abs"),
        ("lower_back", "abs"),
        ("legs", "glutes", "calves"),
        ("shoulders", "lumbar"),
        ("upper_back", "forearm", "lumbar"),
        ("biceps", "triceps"),
    ),
}

FULL_BODY_PART_ORDER = (
    "legs", "glutes", "calves", "chest", "lats", "upper_back",
    "lower_back", "arms", "abs",
)

AGONIST_ANTAGONIST_PAIRS = (
    ("chest", "upper_back"),
    ("lats_lower_traps", "shoulders"),
    ("biceps", "triceps"),
    ("abs", "lumbar"),
    ("quadriceps", "hamstrings"),
    ("adductors", "glutes_abductors"),
    ("calves", "tibialis_anterior"),
)
AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES = (4, 5, 6)


def agonist_antagonist_week_schedule(
    sessions: Any,
    *,
    seed: Any = None,
) -> tuple[list[list[int]], list[int]]:
    """Distribute antagonist pairs over the week, prioritizing all leg pairs.

    One-session plans retain all lower-body pairs and rotate one upper-body
    pair by seed. With two or more sessions, all seven pairs are scheduled and
    balanced across days. The second return value lists pairs omitted from
    this week's schedule.
    """
    try:
        session_count = int(sessions)
    except (TypeError, ValueError):
        return [], list(range(len(AGONIST_ANTAGONIST_PAIRS)))
    if not 1 <= session_count <= 7:
        return [], list(range(len(AGONIST_ANTAGONIST_PAIRS)))

    if seed in (None, ""):
        rotation = 0
    else:
        digest = hashlib.sha256(str(seed).encode("utf-8")).hexdigest()
        rotation = int(digest[:8], 16) % (len(AGONIST_ANTAGONIST_PAIRS) - len(AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES))
    upper_indexes = tuple(
        index for index in range(len(AGONIST_ANTAGONIST_PAIRS))
        if index not in AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES
    )
    if session_count == 1:
        scheduled_upper = [upper_indexes[rotation]]
        omitted = [index for index in upper_indexes if index not in scheduled_upper]
    else:
        scheduled_upper = [upper_indexes[(rotation + offset) % len(upper_indexes)] for offset in range(len(upper_indexes))]
        omitted = []

    days: list[list[int]] = [[] for _ in range(session_count)]
    # Spread the three lower-body pairs first. For 3+ sessions this guarantees
    # that each lower-body pair appears on a separate day.
    for pair_offset, pair_index in enumerate(AGONIST_ANTAGONIST_LOWER_BODY_PAIR_INDEXES):
        day_index = pair_offset % session_count
        days[day_index].append(pair_index)

    # Fill the currently least-loaded day; seed rotation resolves ties without
    # changing the coverage requirement.
    for pair_index in scheduled_upper:
        least_load = min(len(day) for day in days)
        candidates = [index for index, day in enumerate(days) if len(day) == least_load]
        day_index = candidates[rotation % len(candidates)]
        days[day_index].append(pair_index)

    return days, omitted


def valid_session_counts(program_type: Any) -> frozenset[int]:
    return PROGRAM_SESSION_COUNTS.get(str(program_type or "normal"), frozenset())


def session_count_error(program_type: Any, sessions: Any) -> str | None:
    try:
        session_count = int(sessions)
    except (TypeError, ValueError):
        return SESSION_COUNT_ERRORS.get(str(program_type or ""))
    if session_count in valid_session_counts(program_type):
        return None
    return SESSION_COUNT_ERRORS.get(
        str(program_type or ""),
        "تعداد جلسه باید بین ۱ تا ۷ باشد.",
    )


def effective_importance(
    importance: Any,
    *,
    suitable: bool = False,
    discouraged: bool = False,
) -> int:
    """Apply soft abnormality adjustments without changing the stored factor."""
    try:
        score = int(importance or 3)
    except (TypeError, ValueError):
        score = 3
    if discouraged and score > 2:
        score -= 2
    if suitable and score < 5:
        score += 1
    return max(1, min(6, score))


def movement_count_from_weekly_volume(
    weekly_sets: Any,
    weekly_exposures: Any,
    sets_per_movement: Any,
) -> int:
    """Estimate movements per exposure from a weekly set target.

    This is a distribution calculation, not an additional training-volume
    recommendation: the weekly set target and the set prescription remain the
    controlling inputs.
    """
    try:
        target_sets = float(weekly_sets)
        exposures = int(weekly_exposures)
        sets = float(sets_per_movement)
    except (TypeError, ValueError):
        return 0
    if target_sets <= 0 or exposures <= 0 or sets <= 0:
        return 0
    return max(1, min(20, math.ceil(target_sets / (exposures * sets))))


def fixed_method_prescription(method: str, goal: str, rng) -> dict[str, Any] | None:
    """Return the exact user-requested fixed prescriptions, seeded by ``rng``."""
    normalized_goal = " ".join(str(goal or "").casefold().replace("_", " ").split())
    if method == "gvt":
        if any(value in normalized_goal for value in ("hypertrophy", "volume", "حجم", "عضلانی")):
            return {"sets": "10", "reps": str(rng.randint(10, 12)), "rest": str(rng.randint(60, 90)), "target_load_percent_1rm": "60"}
        if any(value in normalized_goal for value in ("strength", "قدرت")):
            return {"sets": "8", "reps": str(rng.randint(1, 4)), "rest": str(rng.randint(90, 160)), "target_load_percent_1rm": "85"}
        return None
    if method == "fst_7":
        return {"sets": "7", "reps": str(rng.randint(8, 10)), "rest": "30"}
    if method == "express_circuits":
        return {"sets": "1", "reps": str(rng.randint(10, 15)), "rest": str(rng.randint(15, 30))}
    if method == "rest_pause":
        return {"sets": str(rng.choice((1, 2))), "reps": str(rng.randint(8, 10)), "rest": str(rng.randint(60, 180))}
    return None


def _range(value: Any) -> tuple[int, int] | None:
    digits = str(value or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    matches = re.findall(r"\d+", digits)
    if not matches:
        return None
    low = int(matches[0])
    high = int(matches[1]) if len(matches) > 1 else low
    return (low, high) if high >= low else None


def validate_fixed_method_prescription(
    method: str,
    goal: str,
    item: dict[str, Any],
    *,
    allow_timed_reps: bool = False,
) -> str | None:
    """Return an error key if a fixed-method prescription falls outside its rule."""
    normalized_goal = " ".join(str(goal or "").casefold().replace("_", " ").split())
    if method == "gvt":
        if any(value in normalized_goal for value in ("hypertrophy", "volume", "حجم", "عضلانی")):
            expected = (10, (10, 12), (60, 90), 60)
        elif any(value in normalized_goal for value in ("strength", "قدرت")):
            expected = (8, (1, 4), (90, 160), 85)
        else:
            return "gvt_goal"
        set_count = _range(item.get("sets"))
        reps = _range(item.get("reps"))
        rest = _range(item.get("rest"))
        try:
            percent = float(item.get("target_load_percent_1rm"))
        except (TypeError, ValueError):
            return "gvt_percent"
        if (
            set_count != (expected[0], expected[0])
            or (not allow_timed_reps and not _within(reps, expected[1]))
            or not _within(rest, expected[2])
            or percent != expected[3]
        ):
            return "gvt_prescription"
    elif method == "fst_7":
        if (
            _range(item.get("sets")) != (7, 7)
            or (not allow_timed_reps and not _within(_range(item.get("reps")), (8, 10)))
            or not _within(_range(item.get("rest")), (30, 30))
        ):
            return "fst_7_prescription"
    elif method == "express_circuits":
        if (
            _range(item.get("sets")) != (1, 1)
            or (not allow_timed_reps and not _within(_range(item.get("reps")), (10, 15)))
            or not _within(_range(item.get("rest")), (15, 30))
        ):
            return "express_circuits_prescription"
    elif method == "rest_pause":
        if (
            _range(item.get("sets")) not in {(1, 1), (2, 2)}
            or (not allow_timed_reps and not _within(_range(item.get("reps")), (8, 10)))
            or not _within(_range(item.get("rest")), (60, 180))
        ):
            return "rest_pause_prescription"
    return None


def _within(value: tuple[int, int] | None, allowed: tuple[int, int]) -> bool:
    return value is not None and allowed[0] <= value[0] <= value[1] <= allowed[1]
