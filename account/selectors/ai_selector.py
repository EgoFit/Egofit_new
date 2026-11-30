from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from account.models import ExerciseStrengthEstimate, UserHealthRecord, WorkoutSession


class AISelector:
    """Load the minimum owner-scoped data needed for workout insights."""

    @staticmethod
    def workout_snapshot(user):
        cutoff = timezone.now() - timedelta(days=30)
        sessions = []
        queryset = (
            WorkoutSession.objects.filter(user_id=user.pk, started_at__gte=cutoff)
            .prefetch_related("sets")
            .order_by("started_at", "pk")
        )
        for session in queryset:
            sets = [
                {
                    "program_exercise_id": row.program_exercise_id,
                    "slot": row.slot,
                    "planned_sets_min": row.planned_sets_min,
                    "planned_sets_max": row.planned_sets_max,
                    "load_kg": row.actual_load_kg,
                    "reps": row.actual_reps,
                    "completed": row.completed,
                    "is_warmup": row.is_warmup,
                    "rpe": row.rpe,
                    "rir": row.rir,
                    "average_heart_rate_bpm": row.average_heart_rate_bpm,
                }
                for row in session.sets.all()
            ]
            sessions.append(
                {
                    "id": session.pk,
                    "started_at": session.started_at,
                    "status": session.status,
                    "duration_seconds": session.duration_seconds,
                    "difficulty": session.difficulty,
                    "sets": sets,
                }
            )

        estimate_groups = defaultdict(list)
        estimates = (
            ExerciseStrengthEstimate.objects.filter(user_id=user.pk)
            .select_related("exercise")
            .order_by("exercise_id", "-measured_on", "-pk")
        )
        for estimate in estimates.iterator(chunk_size=200):
            group = estimate_groups[estimate.exercise_id]
            if len(group) < 6:
                group.append(
                    {
                        "exercise_id": estimate.exercise_id,
                        "exercise__name": estimate.exercise.name,
                        "e1rm_kg": estimate.e1rm_kg,
                        "measured_on": estimate.measured_on,
                    }
                )
        strength_estimates = []
        for group in estimate_groups.values():
            strength_estimates.extend(reversed(group))

        profile = getattr(user, "training_profile", None)
        return {
            "sessions": sessions,
            "weekly_target": profile.sessions_per_week if profile else None,
            "health_restrictions": UserHealthRecord.objects.filter(
                user_id=user.pk,
                status=UserHealthRecord.Status.ACTIVE,
                training_restriction=True,
            ).count(),
            "strength_estimates": strength_estimates,
        }
