from collections import defaultdict

from account.domain.ai_training_analysis import analyze_training_timeline
from account.selectors.ai_selector import AISelector


class AIWorkoutService:
    def analyze(self, user):
        snapshot = AISelector.workout_snapshot(user)
        result = analyze_training_timeline(
            snapshot["sessions"],
            weekly_target=snapshot["weekly_target"],
            health_restrictions=snapshot["health_restrictions"],
        )
        grouped = defaultdict(list)
        for estimate in snapshot["strength_estimates"]:
            grouped[estimate["exercise_id"]].append(estimate)

        trends = []
        for samples in grouped.values():
            if len(samples) < 6:
                continue
            previous = [float(item["e1rm_kg"]) for item in samples[-6:-3]]
            recent = [float(item["e1rm_kg"]) for item in samples[-3:]]
            baseline = sum(previous) / len(previous)
            current = sum(recent) / len(recent)
            change = ((current - baseline) / baseline * 100) if baseline > 0 else None
            trend = {
                "exercise_id": samples[-1]["exercise_id"],
                "exercise_name": samples[-1]["exercise__name"],
                "baseline_e1rm_kg": round(baseline, 2),
                "recent_e1rm_kg": round(current, 2),
                "change_percent": round(change, 1) if change is not None else None,
            }
            trends.append(trend)
            if change is not None and change <= -5:
                result["observations"].append(
                    {"key": "performance_drop", "severity": "review", "value": trend}
                )
        result["strength_trends"] = trends
        return result
