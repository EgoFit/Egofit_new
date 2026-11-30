from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views import View

from account.access_forms import PortalPermissionGroupForm
from account.models import PortalPermissionGroup
from account.portal_mixins import AdminRequiredMixin


class FullAdminRequiredMixin(AdminRequiredMixin):
    admin_permission_required = "manage_access_groups"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.is_superuser:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class AdminAccessGroupsView(FullAdminRequiredMixin, View):
    template_name = "admin_portal/access_groups.html"

    def get(self, request):
        form = PortalPermissionGroupForm(initial={"kind": PortalPermissionGroup.Kind.ADMIN})
        return self._render(request, form)

    def post(self, request):
        form = PortalPermissionGroupForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                group = form.save()
            messages.success(request, _("گروه دسترسی «%(name)s» ذخیره شد.") % {"name": group.title})
            return redirect("register:admin_access_groups")
        return self._render(request, form)

    def _render(self, request, form):
        groups = PortalPermissionGroup.objects.select_related("group").prefetch_related(
            "group__permissions",
            "group__user_set",
        )
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "groups": groups,
                "page_title": _("گروه‌های دسترسی"),
                "active_section": "access",
                "portal_role": "admin",
                "is_coach_only": False,
            },
        )


class AdminAccessGroupEditView(FullAdminRequiredMixin, View):
    template_name = "admin_portal/access_group_form.html"

    def _group(self, group_id):
        return get_object_or_404(
            PortalPermissionGroup.objects.select_related("group"),
            pk=group_id,
        )

    def get(self, request, group_id):
        group = self._group(group_id)
        return render(
            request,
            self.template_name,
            {
                "form": PortalPermissionGroupForm(instance=group),
                "group": group,
                "page_title": group.title,
                "active_section": "access",
                "portal_role": "admin",
                "is_coach_only": False,
            },
        )

    def post(self, request, group_id):
        group = self._group(group_id)
        form = PortalPermissionGroupForm(request.POST, instance=group)
        if form.is_valid():
            with transaction.atomic():
                group = form.save()
            messages.success(request, _("گروه دسترسی به‌روزرسانی شد."))
            return redirect("register:admin_access_groups")
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "group": group,
                "page_title": group.title,
                "active_section": "access",
                "portal_role": "admin",
                "is_coach_only": False,
            },
        )
