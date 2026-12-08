from __future__ import annotations

import re


class ExercisePressureService:
    """Classify exercises by their pressure type for logging and generation."""

    BODYWEIGHT = "bodyweight"
    BODYWEIGHT_PLUS_LOAD = "bodyweight_plus_load"
    TIME = "time"
    ASSISTED = "assisted"
    LOAD = "load"

    _KIND_LABELS = {
        BODYWEIGHT: "وزن بدن",
        BODYWEIGHT_PLUS_LOAD: "وزن بدن به‌همراه وزنه",
        TIME: "زمان",
        ASSISTED: "وزنه کمکی",
        LOAD: "وزنه",
    }

    @staticmethod
    def normalize_name(name) -> str:
        normalized = (
            str(name or "")
            .casefold()
            .replace("ي", "ی")
            .replace("ك", "ک")
            .replace("‌", "")
            .replace("‍", "")
        )
        normalized = re.sub(r"\s+", "", normalized)
        return normalized.replace("／", "/").replace("﹨", "/")

    @staticmethod
    def pressure_name(exercise_or_name) -> str:
        pressure_type = getattr(exercise_or_name, "pressure_type", None)
        if pressure_type is not None:
            return str(getattr(pressure_type, "name", "") or "")
        return str(exercise_or_name or "")

    @classmethod
    def includes_time(cls, exercise_or_name) -> bool:
        normalized = cls.normalize_name(cls.pressure_name(exercise_or_name))
        return "زمان" in normalized or "time" in normalized

    @classmethod
    def includes_body_weight(cls, exercise_or_name) -> bool:
        normalized = cls.normalize_name(cls.pressure_name(exercise_or_name))
        return "وزنبدن" in normalized or "bodyweight" in normalized

    @classmethod
    def includes_external_load(cls, exercise_or_name) -> bool:
        normalized = cls.normalize_name(cls.pressure_name(exercise_or_name))
        without_body_weight = normalized.replace("وزنبدن", "").replace("bodyweight", "")
        return any(token in without_body_weight for token in ("وزنه", "weight", "load"))

    @classmethod
    def is_assisted(cls, exercise_or_name) -> bool:
        normalized = cls.normalize_name(cls.pressure_name(exercise_or_name))
        return "کمکی" in normalized or "assisted" in normalized

    @classmethod
    def kind_from_name(cls, name) -> str:
        name = cls.pressure_name(name)
        normalized = cls.normalize_name(name)
        if not normalized:
            return cls.LOAD
        if cls.is_assisted(name):
            return cls.ASSISTED
        has_bodyweight = cls.includes_body_weight(name)
        has_load = cls.includes_external_load(name)
        if has_bodyweight and has_load:
            return cls.BODYWEIGHT_PLUS_LOAD
        if has_bodyweight:
            return cls.BODYWEIGHT
        if has_load:
            return cls.LOAD
        if "زمان" in normalized or "time" in normalized:
            return cls.TIME
        return cls.LOAD

    @classmethod
    def kind(cls, exercise) -> str:
        return cls.kind_from_name(cls.pressure_name(exercise))

    @classmethod
    def kind_label(cls, kind: str) -> str:
        return cls._KIND_LABELS.get(kind, cls._KIND_LABELS[cls.LOAD])

    @classmethod
    def uses_body_weight(cls, kind: str) -> bool:
        return kind in {cls.BODYWEIGHT, cls.BODYWEIGHT_PLUS_LOAD, cls.ASSISTED}

    @classmethod
    def uses_seconds(cls, kind: str) -> bool:
        if isinstance(kind, str) and kind in {
            cls.BODYWEIGHT,
            cls.BODYWEIGHT_PLUS_LOAD,
            cls.TIME,
            cls.ASSISTED,
            cls.LOAD,
        }:
            return kind == cls.TIME
        return cls.includes_time(kind)

    @classmethod
    def effective_load(cls, exercise, entered_load, body_weight):
        """Return the effective load to store for the exercise pressure type."""
        kind = cls.kind(exercise)
        if kind == cls.BODYWEIGHT:
            return body_weight
        if kind == cls.BODYWEIGHT_PLUS_LOAD:
            if entered_load is None:
                return None
            return body_weight + entered_load
        if kind == cls.ASSISTED:
            if entered_load is None:
                return None
            return max(body_weight - entered_load, 0)
        if kind == cls.LOAD:
            return entered_load
        if cls.includes_external_load(exercise):
            return entered_load
        return None

    @staticmethod
    def is_unilateral_name(name) -> bool:
        """Names describing one-side-at-a-time movements need per-side reps."""
        normalized = ExercisePressureService.normalize_name(name)
        normalized = re.sub(r"[^\w]", "", normalized, flags=re.UNICODE)
        keywords = (
            "تناوبی",
            "متناوب",
            "تکدست",
            "تکپا",
            "یکطرفه",
            "چرخشی",
            "پهلو",
            "چپوراست",
            "جانبی",
            "راهرفتن",
            "اسپلیت",
            "لانگز",
            "لانج",
            "بلغاری",
            "ساید",
            "unilateral",
            "alternately",
            "alternating",
            "singlearm",
            "onearm",
            "singlehand",
            "onehand",
            "singleleg",
            "oneleg",
            "singlefoot",
            "onefoot",
            "onehanded",
            "lunge",
            "bulgarian",
            "side",
            "lateral",
            "sidetoside",
            "walking",
            "split",
            "rotational",
            "rotation",
        )
        return any(keyword in normalized for keyword in keywords)

    @staticmethod
    def is_isometric_name(name) -> bool:
        """Pause/hold movements need the coach to state the hold duration."""
        normalized = ExercisePressureService.normalize_name(name)
        keywords = (
            "مکثدار",
            "ایستا",
            "ایزومتریک",
            "ثابت",
            "isometric",
            "pause",
            "hold",
        )
        return any(keyword in normalized for keyword in keywords)
