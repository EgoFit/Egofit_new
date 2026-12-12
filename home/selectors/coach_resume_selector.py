from django.db.models import Q

from account.models import User


def active_public_resume_users_queryset():
    return (
        User.objects.filter(is_active=True)
        .filter(
            Q(is_coach=True, is_admin=False)
            | Q(is_admin=True, public_resume__isnull=False)
        )
        .select_related("public_resume")
        .order_by("fullname", "pk")
    )


def get_active_public_resume_users_queryset():
    return active_public_resume_users_queryset().prefetch_related("public_resume__entries")
