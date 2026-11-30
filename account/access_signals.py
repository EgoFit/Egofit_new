from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from account.models import PortalPermissionGroup, User


@receiver(pre_save, sender=User)
def remember_portal_roles(sender, instance, raw=False, **kwargs):
    if raw:
        return
    if not instance.pk:
        instance._previous_is_coach = False
        instance._previous_is_admin = False
        return
    previous = sender.objects.filter(pk=instance.pk).values("is_coach", "is_admin").first() or {}
    instance._previous_is_coach = previous.get("is_coach", False)
    instance._previous_is_admin = previous.get("is_admin", False)


@receiver(post_save, sender=User)
def sync_portal_access_groups(sender, instance, created=False, raw=False, **kwargs):
    if raw:
        return
    previous_is_coach = getattr(instance, "_previous_is_coach", False)
    previous_is_admin = getattr(instance, "_previous_is_admin", False)

    if instance.is_admin and (created or not previous_is_admin):
        base_group = PortalPermissionGroup.objects.filter(
            kind=PortalPermissionGroup.Kind.ADMIN,
            title="مدیر پایه پنل",
        ).select_related("group").first()
        if base_group:
            instance.groups.add(base_group.group)
    elif previous_is_admin and not instance.is_admin:
        group_ids = PortalPermissionGroup.objects.filter(
            kind=PortalPermissionGroup.Kind.ADMIN
        ).values_list("group_id", flat=True)
        instance.groups.remove(*group_ids)

    if instance.is_coach and (created or not previous_is_coach):
        base_group = PortalPermissionGroup.objects.filter(
            kind=PortalPermissionGroup.Kind.COACH,
            title="مربی پایه",
        ).select_related("group").first()
        if base_group:
            instance.groups.add(base_group.group)
    elif previous_is_coach and not instance.is_coach:
        group_ids = PortalPermissionGroup.objects.filter(
            kind=PortalPermissionGroup.Kind.COACH
        ).values_list("group_id", flat=True)
        instance.groups.remove(*group_ids)
