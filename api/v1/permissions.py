from functools import wraps

from api.responses import error
from account.access_control import has_admin_permission, has_coach_capability


def api_admin_required(view):
    """Require the existing site administrator role after bearer authentication."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = getattr(request, "user", None)
        if not has_admin_permission(user, "access_admin_portal"):
            return error("permission_denied", "Administrator access is required.", status=403)
        return view(request, *args, **kwargs)

    return wrapped


def api_admin_permission_required(codename):
    """Require an administrator role and one domain permission."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = getattr(request, "user", None)
            if not has_admin_permission(user, codename):
                return error("permission_denied", "Administrator permission is required.", status=403)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def api_coach_required(view):
    """Require a separately granted coach role; coaches do not inherit admin access."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = getattr(request, "user", None)
        if not getattr(user, "is_authenticated", False) or not getattr(user, "is_coach", False):
            return error("permission_denied", "Coach access is required.", status=403)
        return view(request, *args, **kwargs)

    return wrapped


def api_coach_capability_required(codename):
    """Require a configurable capability on top of the coach role."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = getattr(request, "user", None)
            if not has_coach_capability(user, codename):
                return error("permission_denied", "Coach capability is required.", status=403)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def api_coach_feature_required(feature):
    """Require a current subscription entitlement for a coach-only feature."""
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            user = getattr(request, "user", None)
            if not getattr(user, "has_coach_feature", lambda _feature: False)(feature):
                return error("subscription_required", "The current coach subscription does not include this feature.", status=403)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
