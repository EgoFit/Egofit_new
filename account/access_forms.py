from django import forms
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from account.access_control import ADMIN_PERMISSION_CODENAMES, COACH_PERMISSION_CODENAMES
from account.models import PortalPermissionGroup, User


class PortalPermissionGroupForm(forms.Form):
    kind = forms.ChoiceField(label=_("نوع گروه"), choices=PortalPermissionGroup.Kind.choices)
    title = forms.CharField(label=_("نام گروه"), max_length=100)
    description = forms.CharField(label=_("توضیحات"), max_length=240, required=False)
    permissions = forms.ModelMultipleChoiceField(
        label=_("مجوزها"),
        queryset=Permission.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    members = forms.ModelMultipleChoiceField(
        label=_("اعضا"),
        queryset=User.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 10}),
    )

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance = instance
        self.fields["kind"].choices = PortalPermissionGroup.Kind.choices
        if instance:
            self.fields["kind"].initial = instance.kind
            self.fields["kind"].disabled = True

        kind = instance.kind if instance else self.data.get("kind") or self.initial.get("kind")
        if kind == PortalPermissionGroup.Kind.COACH:
            codenames = COACH_PERMISSION_CODENAMES
            members = User.objects.filter(is_active=True, is_coach=True)
        else:
            codenames = ADMIN_PERMISSION_CODENAMES
            members = User.objects.filter(is_active=True, is_admin=True)

        self.fields["permissions"].queryset = Permission.objects.filter(
            content_type__app_label="account",
            codename__in=tuple(codenames),
        ).order_by("name", "codename")
        self.fields["members"].queryset = members.order_by("fullname", "pk")

        if instance and not self.is_bound:
            self.initial.update(
                {
                    "title": instance.title,
                    "description": instance.description,
                    "permissions": instance.group.permissions.all(),
                    "members": instance.group.user_set.filter(pk__in=members.values("pk")),
                }
            )

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if not title:
            raise ValidationError(_("نام گروه را وارد کنید."))
        duplicate = PortalPermissionGroup.objects.filter(kind=self.cleaned_data.get("kind"), title=title)
        if self.instance:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise ValidationError(_("گروهی با این نام در همین بخش وجود دارد."))
        group = Group.objects.filter(name=title)
        if self.instance:
            group = group.exclude(pk=self.instance.group_id)
        if group.exists():
            raise ValidationError(_("این نام قبلاً برای یک گروه دسترسی دیگر استفاده شده است."))
        return title

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("kind")
        if kind not in PortalPermissionGroup.Kind.values:
            return cleaned
        allowed = ADMIN_PERMISSION_CODENAMES if kind == PortalPermissionGroup.Kind.ADMIN else COACH_PERMISSION_CODENAMES
        selected_permissions = cleaned.get("permissions") or ()
        if any(permission.codename not in allowed for permission in selected_permissions):
            self.add_error("permissions", _("مجوز انتخاب‌شده با نوع گروه هم‌خوانی ندارد."))
        if (
            kind == PortalPermissionGroup.Kind.ADMIN
            and not any(permission.codename == "access_admin_portal" for permission in selected_permissions)
        ):
            self.add_error("permissions", _("هر گروه ادمین باید دسترسی پایه به پنل ادمین را داشته باشد."))
        return cleaned

    def save(self):
        if not self.is_valid():
            raise ValueError("Call save() only after the form validates.")

        title = self.cleaned_data["title"]
        if self.instance:
            group = self.instance.group
            group.name = title
            group.save(update_fields=["name"])
            portal_group = self.instance
            portal_group.title = title
            portal_group.description = self.cleaned_data["description"]
            portal_group.save(update_fields=["title", "description"])
        else:
            group = Group.objects.create(name=title)
            portal_group = PortalPermissionGroup.objects.create(
                group=group,
                kind=self.cleaned_data["kind"],
                title=title,
                description=self.cleaned_data["description"],
            )

        group.permissions.set(self.cleaned_data["permissions"])
        selected_members = self.cleaned_data["members"]
        member_filter = {"is_admin": True} if portal_group.kind == PortalPermissionGroup.Kind.ADMIN else {"is_coach": True}
        current_members = group.user_set.filter(**member_filter)
        selected_ids = selected_members.values_list("pk", flat=True)
        for user in current_members.exclude(pk__in=selected_ids).distinct():
            user.groups.remove(group)

        for user in selected_members:
            user.groups.add(group)
        return portal_group
