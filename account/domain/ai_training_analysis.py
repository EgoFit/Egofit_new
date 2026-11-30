from __future__ import annotations

from datetime import timedelta
from statistics import mean


def analyze_training_timeline(sessions, *, weekly_target=None, health_restrictions=0, now=None):
    """Explainable training summary; inputs are normalized session dictionaries."""
    from django.utils import timezone

    now = now or timezone.now()
    start_30 = now - timedelta(days=30)
    start_14 = now - timedelta(days=14)
    start_28 = now - timedelta(days=28)
    session_rows = []
    working_effort = []
    for session in sessions:
        sets = [row for row in session.get("sets", []) if not row.get("is_warmup")]
        volume = sum(
            float(row.get("load_kg") or 0) * int(row.get("reps") or 0)
            for row in sets
            if row.get("completed", True) and row.get("load_kg") is not None
        )
        groups = {}
        for row in sets:
            key = (row.get("program_exercise_id"), row.get("slot"))
            group = groups.setdefault(key, {"expected": 0, "completed": 0})
            group["expected"] = max(group["expected"], int(row.get("planned_sets_max") or row.get("planned_sets_min") or 0))
            group["completed"] += bool(row.get("completed", True))
            if row.get("completed", True) and (row.get("rpe") is not None or row.get("rir") is not None):
                rpe = row.get("rpe")
                rir = row.get("rir")
                working_effort.append({"at": session["started_at"], "rpe": rpe, "rir": rir})
        expected_sets = sum(item["expected"] for item in groups.values())
        actual_sets = sum(item["completed"] for item in groups.values())
        planned_complete = not expected_sets or actual_sets >= expected_sets
        session_rows.append(
            {
                "id": session["id"],
                "started_at": session["started_at"],
                "status": session["status"],
                "duration_seconds": session.get("duration_seconds"),
                "difficulty": session.get("difficulty"),
                "volume_kg_reps": round(volume, 2),
                "completed_sets": actual_sets,
                "expected_sets": expected_sets,
                "complete": session["status"] == "completed" and planned_complete,
                "average_heart_rate_bpm": _mean_or_none(
                    [row["average_heart_rate_bpm"] for row in sets if row.get("average_heart_rate_bpm") is not None]
                ),
            }
        )

    try:
        import numpy as np
        import pandas as pd

        frame = pd.DataFrame(session_rows)
        recent = frame[frame["started_at"] >= start_30] if not frame.empty else frame
        recent_14 = frame[frame["started_at"] >= start_14] if not frame.empty else frame
        prior_14 = frame[(frame["started_at"] >= start_28) & (frame["started_at"] < start_14)] if not frame.empty else frame
        completed_30 = int(recent["complete"].sum()) if not recent.empty else 0
        volume_14 = float(np.nansum(recent_14["volume_kg_reps"].to_numpy(dtype=float))) if not recent_14.empty else 0.0
        volume_prior = float(np.nansum(prior_14["volume_kg_reps"].to_numpy(dtype=float))) if not prior_14.empty else 0.0
        backend = "numpy-pandas"
    except ImportError:
        recent = [row for row in session_rows if row["started_at"] >= start_30]
        recent_14 = [row for row in session_rows if row["started_at"] >= start_14]
        prior_14 = [row for row in session_rows if start_28 <= row["started_at"] < start_14]
        completed_30 = sum(row["complete"] for row in recent)
        volume_14 = sum(row["volume_kg_reps"] for row in recent_14)
        volume_prior = sum(row["volume_kg_reps"] for row in prior_14)
        backend = "python-fallback"

    planned_30 = (weekly_target or 0) * 30 / 7
    adherence = min(1.0, completed_30 / planned_30) if planned_30 > 0 else None
    volume_delta_pct = ((volume_14 - volume_prior) / volume_prior * 100) if volume_prior > 0 else None
    volume_delta = round(volume_14 - volume_prior, 2)
    recent_effort = [item for item in working_effort if item["at"] >= start_14]
    high_effort_count = sum(
        (item["rpe"] is not None and item["rpe"] >= 8) or (item["rir"] is not None and item["rir"] <= 2)
        for item in recent_effort
    )
    fatigue_signal = len(recent_effort) >= 4 and high_effort_count / len(recent_effort) >= 0.5

    observations = []
    if adherence is not None and adherence < 0.6:
        observations.append({"key": "low_adherence", "severity": "review", "value": round(adherence, 3)})
    if volume_prior > 0 and volume_delta_pct <= -20:
        observations.append({"key": "volume_drop", "severity": "review", "value": round(volume_delta_pct, 1)})
    elif volume_prior > 0 and volume_delta_pct >= 30:
        observations.append({"key": "volume_rise", "severity": "monitor", "value": round(volume_delta_pct, 1)})
    elif volume_prior == 0 and volume_14 > 0:
        observations.append({"key": "volume_baseline_started", "severity": "info", "value": volume_delta})
    if fatigue_signal:
        observations.append({"key": "high_effort_cluster", "severity": "review", "value": high_effort_count})
    if health_restrictions:
        observations.append({"key": "active_health_restrictions", "severity": "context", "value": health_restrictions})

    return {
        "algorithm_version": "training-rules-v1",
        "calculation_backend": backend,
        "period_days": 30,
        "completed_sessions": completed_30,
        "recorded_sessions": len([row for row in session_rows if row["started_at"] >= start_30]),
        "adherence_ratio": round(adherence, 3) if adherence is not None else None,
        "weekly_target": weekly_target,
        "volume_last_14_days": round(volume_14, 2),
        "volume_previous_14_days": round(volume_prior, 2),
        "volume_change": volume_delta,
        "volume_change_percent": round(volume_delta_pct, 1) if volume_delta_pct is not None else None,
        "fatigue_signal": fatigue_signal,
        "observations": observations,
        "timeline": session_rows,
        "disclaimer": "این گزارش آموزشی است و تشخیص پزشکی یا تغییر خودکار برنامه نیست.",
    }


def _mean_or_none(values):
    return round(mean(values), 1) if values else None
