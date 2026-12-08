"""Pure helpers for validating daily time-restricted eating schedules."""

from datetime import time


EATING_WINDOW_MINUTES = {
    "14:10": 10 * 60,
    "16:8": 8 * 60,
    "18:6": 6 * 60,
}


def minutes_since_midnight(value):
    if not isinstance(value, time):
        raise TypeError("A datetime.time value is required.")
    return value.hour * 60 + value.minute


def window_duration_minutes(start, end):
    """Return the daily eating-window duration, supporting midnight wrap."""
    if start is None or end is None:
        return None
    return (minutes_since_midnight(end) - minutes_since_midnight(start)) % (24 * 60)


def validate_fasting_window(protocol, start, end, *, allow_missing=False):
    """Return an error code when a protocol and its optional times disagree."""
    if not protocol:
        return "window_without_protocol" if start is not None or end is not None else None
    expected = EATING_WINDOW_MINUTES.get(protocol)
    if expected is None:
        return "invalid_protocol"
    if allow_missing and start is None and end is None:
        return None
    if start is None or end is None:
        return "missing_window"
    duration = window_duration_minutes(start, end)
    if duration == 0 or duration != expected:
        return "duration_mismatch"
    return None


def time_in_eating_window(value, start, duration):
    if value is None or start is None or duration is None:
        return False
    offset = (minutes_since_midnight(value) - minutes_since_midnight(start)) % (24 * 60)
    return 0 <= offset < duration


def eating_window_offset(value, start):
    return (minutes_since_midnight(value) - minutes_since_midnight(start)) % (24 * 60)
