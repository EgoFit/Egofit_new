from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from functools import wraps

from account.access_control import has_admin_permission, has_coach_capability


def get_post_login_redirect_url(user) -> str:
    if getattr(user, "is_admin", False):
        return reverse("register:admin_search")
    if getattr(user, "is_coach", False):
        # Coaches land on their own dashboard rather than the public site.
        return reverse("register:coach_dashboard")
    return reverse("register:profile")


class AdminRequiredMixin(LoginRequiredMixin):
    login_url = "/accounts/register/"
    admin_permission_required = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.is_admin:
            if getattr(request.user, "is_coach", False):
                return redirect("register:coach_dashboard")
            return redirect("register:profile")
        permission = getattr(self, "admin_permission_required", None)
        if permission and not has_admin_permission(request.user, permission):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class UserPortalRequiredMixin(LoginRequiredMixin):
    login_url = "/accounts/register/"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.user.is_admin:
            return redirect("register:admin_search")
        if request.user.is_coach:
            return redirect("register:coach_dashboard")
        return super().dispatch(request, *args, **kwargs)


def user_portal_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('register:register')}?next={request.path}")
        if request.user.is_admin:
            return redirect("register:admin_search")
        if request.user.is_coach:
            return redirect("register:coach_dashboard")
        return view_func(request, *args, **kwargs)

    return _wrapped_view


class StaffRequiredMixin(LoginRequiredMixin):
    """Allow administrators *and* coaches into the staff portal.

    Coaches share most of the admin portal scaffolding (athlete hub, analysis,
    measurements, programs) but must never reach library CRUD, role management
    or automatic programming. Views that are admin-only keep using
    ``AdminRequiredMixin``; views a coach may use while browsing their own
    athletes use this mixin together with an ownership-scoped queryset.
    """

    login_url = "/accounts/register/"
    admin_permission_required = None
    coach_capability_required = None
    allow_coach_fallback = False

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if (
            request.user.is_coach
            and not request.user.is_admin
            and getattr(request, "portal_access_mode", None) != "coach"
        ):
            return redirect_legacy_coach_route(request, kwargs)
        if not (request.user.is_admin or request.user.is_coach):
            return redirect("register:profile")
        if getattr(request, "portal_access_mode", None) == "coach" and request.user.is_coach:
            capability = getattr(self, "coach_capability_required", None)
            if capability and getattr(request, "_coach_capability_checked", None) != capability:
                if not has_coach_capability(request.user, capability):
                    raise PermissionDenied
                request._coach_capability_checked = capability
        elif request.user.is_admin:
            permission = getattr(self, "admin_permission_required", None)
            if permission and not has_admin_permission(request.user, permission):
                raise PermissionDenied
            else:
                request.portal_access_mode = "admin"
        elif getattr(self, "coach_capability_required", None):
            if not has_coach_capability(request.user, self.coach_capability_required):
                raise PermissionDenied
            request.portal_access_mode = "coach"
        else:
            request.portal_access_mode = "coach"
        return super().dispatch(request, *args, **kwargs)


class CoachPortalRequiredMixin(StaffRequiredMixin):
    """Require the coach role and its capability on coach-owned routes.

    An account may also be an administrator; that role does not replace the
    coach capability check when the account enters the coach portal.
    """

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.is_coach:
            if request.user.is_admin:
                return redirect("register:admin_search")
            return redirect("register:profile")
        request.portal_access_mode = "coach"
        return super().dispatch(request, *args, **kwargs)


def is_coach_only(user) -> bool:
    """True when the user is a coach who is *not* also an administrator."""
    return bool(getattr(user, "is_coach", False) and not getattr(user, "is_admin", False))


def staff_portal_role(user) -> str:
    """Return ``"admin"`` or ``"coach"`` for template chrome decisions."""
    return "admin" if getattr(user, "is_admin", False) else "coach"


def coach_roster_queryset(coach):
    """Active, non-staff athletes assigned to ``coach``."""
    from account.models import User

    return User.objects.filter(coach=coach, is_active=True, is_admin=False, is_coach=False)


COACH_ROUTE_ALIASES = {
    "admin_search": ("coach_athlete_search", ()),
    "admin_nutrition_planner": ("coach_nutrition_planner", ()),
    "admin_nutrition_planner_search": ("coach_nutrition_planner_search", ()),
    "admin_nutrition_planner_user": ("coach_nutrition_planner_user", ("user_id",)),
    "admin_user_hub": ("coach_athlete_hub", ("user_id",)),
    "admin_personal_info": ("coach_athlete_personal", ("user_id",)),
    "admin_health": ("coach_athlete_health", ("user_id",)),
    "admin_health_edit": ("coach_athlete_health_edit", ("user_id", "pk")),
    "admin_health_delete": ("coach_athlete_health_delete", ("user_id", "pk")),
    "admin_health_audio": ("coach_athlete_health_audio", ("user_id", "audio_id")),
    "admin_circumference": ("coach_athlete_circumference", ("user_id",)),
    "admin_circumference_edit": ("coach_athlete_circumference_edit", ("user_id", "pk")),
    "admin_caliper": ("coach_athlete_caliper", ("user_id",)),
    "admin_caliper_edit": ("coach_athlete_caliper_edit", ("user_id", "pk")),
    "admin_measurement_history": ("coach_athlete_measurements", ("user_id",)),
    "admin_user_analysis": ("coach_athlete_analysis", ("user_id",)),
    "admin_nutrition_plan": ("coach_athlete_nutrition", ("user_id",)),
    "admin_somatotype": ("coach_athlete_somatotype", ("user_id",)),
    "admin_somatotype_edit": ("coach_athlete_somatotype_edit", ("user_id", "pk")),
    "admin_upload": ("coach_athlete_upload", ("user_id",)),
    "admin_user_files": ("coach_athlete_files", ("user_id",)),
    "admin_user_file_delete": ("coach_athlete_file_delete", ("user_id", "file_kind", "pk")),
    "admin_user_coach_requests_read": ("coach_athlete_requests_read", ("user_id",)),
    "admin_user_coach_request_delete": ("coach_athlete_request_delete", ("user_id", "pk")),
    "admin_coach_request_handled": ("coach_request_handled", ("pk",)),
    "admin_training_recommendations": ("coach_training_recommendations", ()),
    "training_recommendation_queue_review": ("coach_training_recommendation_review", ("recommendation_id",)),
    "training_recommendation_review": ("coach_athlete_training_recommendation_review", ("user_id", "recommendation_id")),
    "admin_automatic_programming": ("coach_automatic_programming", ()),
    "admin_program_templates": ("coach_program_templates", ()),
    "admin_program_template_add": ("coach_program_template_add", ()),
    "admin_program_template_edit": ("coach_program_template_edit", ("pk",)),
    "admin_program_list": ("coach_athlete_programs", ("user_id",)),
    "admin_program_add": ("coach_athlete_program_add", ("user_id",)),
    "admin_program_edit": ("coach_athlete_program_edit", ("user_id", "pk")),
    "admin_program_copy": ("coach_athlete_program_copy", ("user_id", "pk")),
    "admin_program_delete": ("coach_athlete_program_delete", ("user_id", "pk")),
    "admin_program_pdf": ("coach_athlete_program_pdf", ("user_id", "pk")),
    "health_alert_review": ("coach_health_alert_review", ("pk",)),
    "admin_password_change": ("coach_password_change", ()),
}


def redirect_legacy_coach_route(request, route_kwargs):
    """Keep old coach bookmarks working while moving them to coach URLs."""
    from django.http import HttpResponseRedirect

    route_name = getattr(getattr(request, "resolver_match", None), "url_name", None)
    alias = COACH_ROUTE_ALIASES.get(route_name)
    if alias is None:
        return redirect("register:coach_dashboard")

    target_name, required_kwargs = alias
    values = {key: route_kwargs[key] for key in required_kwargs if key in route_kwargs}
    target = reverse(f"register:{target_name}", kwargs=values or None)
    query = request.META.get("QUERY_STRING")
    if query:
        target = f"{target}?{query}"
    if request.method in {"GET", "HEAD"}:
        return HttpResponseRedirect(target)
    response = HttpResponse(status=307)
    response["Location"] = target
    return response
