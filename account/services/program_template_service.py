from django.db.models import Q

from account.access_control import has_admin_permission, has_coach_capability
from account.models import ProgramTemplate


class ProgramTemplateService:
    @staticmethod
    def accessible_to(user):
        queryset = ProgramTemplate.objects.select_related("difficulty", "owner").prefetch_related("shared_with")
        if has_admin_permission(user, "manage_training_programs"):
            return queryset
        if not getattr(user, "is_coach", False) or not has_coach_capability(
            user, "coach_use_automatic_programming"
        ):
            return queryset.none()
        return queryset.filter(
            Q(owner=user)
            | Q(shared_with=user)
            | Q(is_shared_with_enabled_coaches=True)
        ).distinct()

    @staticmethod
    def generation_payload(template):
        payload = template.payload if isinstance(template.payload, dict) else {}
        return {
            "session_muscle_targets": payload.get("session_muscle_targets") or [],
            "target_muscle_ids": payload.get("target_muscle_ids") or [],
            "muscle_counts": payload.get("muscle_counts") or {},
        }
