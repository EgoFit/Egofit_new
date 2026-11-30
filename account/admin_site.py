from django.contrib import admin
from django.contrib.admin import AdminSite


class FullAdminSite(AdminSite):
    """Django Admin is reserved for active full administrators."""

    site_header = "EgoFit full administration"
    site_title = "EgoFit administration"
    index_title = "Full administrator control panel"

    def has_permission(self, request):
        user = request.user
        return bool(
            user.is_active
            and user.is_admin
            and user.is_superuser
        )


full_admin_site = FullAdminSite(name="admin")

# Existing app modules register models on Django's default site during app
# autodiscovery. Reuse those registrations so the existing admin screens stay
# available behind the stricter full-administrator gate.
for registered_model, model_admin in admin.site._registry.items():
    full_admin_site.register(registered_model, model_admin.__class__)
